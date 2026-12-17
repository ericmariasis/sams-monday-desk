"""Embedded Python adapter for the single-warehouse receiving desk in namespace SC."""

import json
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import iris

from agreement_engine import AgreementConflict, agreement_recovery, confirm_recovery, save_agreement, verify_agreement
from main_street_challenge import (GOLDEN_CORRECTION_EXPIRY, GOLDEN_CORRECTION_LOT, GOLDEN_SCAN_EXPIRIES,
                                   MAIN_STREET_ORDER, build_main_street_case,
                                   case_supplier_report, challenge_report, counteroffer_commitment,
                                   counteroffer_receiving_report, counteroffer_receiving_request,
                                   delivery_proof, delivery_request, departure_manifest, dispatch_report,
                                   later_offer, recovery_deadline, rematch_report)
from order_recovery import AS_OF, WINDOWS
from promise_engine import (PromiseConflict, compare, delivery_targets, find_order_recovery,
                            preview_pallet_expiry, recovery as promised_recovery, save, supplier_counteroffer)
from receiving_queue import GOLDEN_CALL_DATES, ReceiptConflict, call_date_comparison, confirm, earliest_arrival, rank


WAREHOUSE = "LOC-WARE-001"


def shipments():
    rows = iris.sql.exec("""
        SELECT s.uid, COALESCE(sup.name, s.supplierId), s.estimatedTimeOfArrival,
               s.actualShipDate, ln.uid, ln.productId, p.name, ln.quantityShipped, ln.unitOfMeasure
        FROM SC_Data.SupplyShipment s
        JOIN SC_Data.SupplyShipmentLine ln ON ln.supplyShipmentId = s.uid
        JOIN SC_Data.Product p ON p.uid = ln.productId
        LEFT JOIN SC_Data.Supplier sup ON sup.uid = s.supplierId
        WHERE s.destinationLocationId = ? AND s.status = 'Shipped'
          AND s.actualTimeOfArrival IS NULL AND s.actualShipDate < '2026-12-12'
        ORDER BY s.uid, ln.lineNumber, ln.uid
    """, WAREHOUSE)
    grouped = {}
    for shipment, supplier, eta, shipped, line, part, name, qty, unit in rows:
        header = grouped.setdefault(shipment, {
            "id": shipment, "supplier": supplier, "eta": str(eta)[:10] if eta else "",
            "shippedOn": str(shipped)[:10], "lines": [],
        })
        header["lines"].append({"id": line, "part": part, "name": name, "qty": int(qty), "unit": unit})
    return list(grouped.values())


def snapshot_stock(snapshot, *, honor_inspections=False):
    source = json.loads(snapshot)
    source["lots"] = []
    # Keep the historical challenge reproducible. Operational picks exclude any lot on hold.
    view = "SC_Data.HolidayPickableInventory" if honor_inspections else "SC_Data.HolidaySnapshotInventory"
    rows = iris.sql.exec(f"""
        SELECT uid, productId, quantity, expirationDate, quantityUom
        FROM {view} WHERE siteLocationId = ?
    """, WAREHOUSE)
    for lot, part, qty, expiry, unit in rows:
        if unit.lower() != "each":
            raise RuntimeError("Unsupported inventory unit")
        number = float(qty)
        source["lots"].append({"id": lot, "part": part, "qty": int(number) if number.is_integer() else number,
                               "expiry": str(expiry)[:10] if expiry else ""})
    return source


def holdings(snapshot, *, honor_inspections=True):
    source = snapshot_stock(snapshot, honor_inspections=honor_inspections)
    rows = iris.sql.exec("""
        SELECT r.shipmentId, r.lineId, r.lotId, r.qty, r.receivedOn, r.expiry, r.part,
               COALESCE(i.quantity, 0), COALESCE(r.recoveryDetails, '{}')
        FROM Holiday.ReceivingReceipt r
        LEFT JOIN SC_Data.ProductInventory i ON i.uid = r.lotId AND i.siteLocationId = ?
        ORDER BY r.ID
    """, WAREHOUSE)
    receipts = []
    for shipment, line, lot, qty, received, expiry, part, on_hand, recovery_details in rows:
        receipt = {"shipmentId": shipment, "lineId": line, "lotId": lot, "qty": int(qty),
                   "receivedOn": received, "expiry": expiry, "part": part}
        if on_hand != qty:
            receipt["onHand"] = float(on_hand)
        context = json.loads(recovery_details)
        if context:
            receipt["recovery"] = context
        receipts.append(receipt)
    return source, receipts


def main_street(snapshot, body, action="challenge"):
    invalid = {"challenge": "invalid_challenge_receipt", "rematch": "invalid_prediction",
               "dispatch": "invalid_dispatch_label"}[action]
    try:
        payload = json.loads(body) if body else None
    except ValueError:
        return json.dumps({"error": invalid, "message": "Send a valid JSON object."})
    source, inbound = snapshot_stock(snapshot), shipments()
    case = build_main_street_case(source, inbound)
    try:
        if action == "dispatch":
            report = dispatch_report(source, inbound, case, payload)
        elif action == "rematch":
            report = rematch_report(source, inbound, case, payload)
        else:
            if body and not isinstance(payload, dict):
                raise ValueError("Supply the six fields on the pack receipt.")
            report = challenge_report(source, inbound, case, payload)
    except ReceiptConflict as error:
        return json.dumps({"error": "receipt_conflict", "message": str(error)})
    except ValueError as error:
        return json.dumps({"error": invalid, "message": str(error)})
    return json.dumps(report, separators=(",", ":"))


def stored_correction(attempt_id, receipt_id):
    rows = iris.sql.exec("""
        SELECT receiptId, originalReceiptId, receivedOn, lotId, expiry, qty
        FROM Holiday.PracticeReceiptCorrection WHERE attemptId = ? AND originalReceiptId = ?
    """, attempt_id, receipt_id)
    row = next(iter(rows), None)
    if row:
        correction_id, original_id, received_on, lot_id, expiry, qty = row
        return {"id": correction_id, "originalReceiptId": original_id, "receivedOn": received_on,
                "lotId": lot_id, "expiry": expiry, "qty": int(qty)}
    return None


def receive_counteroffer(snapshot, body):
    """Save or reopen one practice carton inside the REST handler's locked transaction."""
    try:
        payload = counteroffer_receiving_request(json.loads(body))
    except ValueError as error:
        return json.dumps({"error": "invalid_counteroffer_receiving", "message": str(error)})

    attempt_id, action = payload["attemptId"], payload["action"]
    def stored_record():
        rows = iris.sql.exec("""
            SELECT supplier, arrivalDate, minimumExpiry, promisedQty, receiptId, receivedLot, receivedExpiry,
                   receivedQty, receivedOn
            FROM Holiday.PracticeCounteroffer WHERE attemptId = ?
        """, attempt_id)
        return next(iter(rows), None)

    record = stored_record()
    if record is None:
        if action != "save":
            return json.dumps({"error": "unknown_commitment", "message": "Save Golden Oven's commitment before receiving the carton."})
        terms = counteroffer_commitment()
        iris.sql.exec("""
            INSERT INTO Holiday.PracticeCounteroffer (attemptId, supplier, arrivalDate, minimumExpiry, promisedQty)
            VALUES (?, ?, ?, ?, ?)
        """, attempt_id, terms["supplier"], terms["arrivalDate"], terms["minimumExpiry"], terms["qty"])
        record = stored_record()
    elif action == "scan":
        lot = payload["lotId"]
        receipt_id, scanned_lot = record[4], record[5]
        if receipt_id and scanned_lot != lot:
            return json.dumps({"error": "receipt_conflict", "message": "This carton's first scan is already recorded."})
        if not receipt_id:
            # This rehearsal's truck delivers one physical carton on December 21.
            iris.sql.exec("""
                UPDATE Holiday.PracticeCounteroffer SET receiptId = ?, receivedLot = ?, receivedExpiry = ?,
                       receivedQty = ?, receivedOn = ? WHERE attemptId = ? AND receiptId IS NULL
            """, str(uuid4()), lot, GOLDEN_SCAN_EXPIRIES[lot], 1, "2026-12-21", attempt_id)
            record = stored_record()

    if record is None:
        raise RuntimeError("The saved counteroffer could not be read back.")
    supplier, arrival, minimum, promised_qty, receipt_id, lot, expiry, received_qty, received_on = record
    if action == "scan" and (not receipt_id or lot != payload["lotId"]):
        raise RuntimeError("The receiving scan could not be verified against its stored carton.")
    commitment = {"supplier": supplier, "arrivalDate": arrival, "minimumExpiry": minimum, "qty": int(promised_qty)}
    if action in ("resolve", "deadline", "later-offer"):
        if not receipt_id or receipt_id != payload["receiptId"]:
            return json.dumps({"error": "unknown_receipt", "message": "Open the original carton receipt for this attempt."})
        if lot != "GO-REPLACEMENT-JAN11":
            return json.dumps({"error": "exception_not_applicable", "message": "This carton met Golden Oven's commitment."})

    receipt = correction = None
    source = inbound = case = None
    if receipt_id:
        receipt = {"id": receipt_id, "lotId": lot, "expiry": expiry, "qty": int(received_qty), "receivedOn": received_on}
        correction = stored_correction(attempt_id, receipt_id)
        if action in ("deadline", "later-offer") and correction is not None:
            return json.dumps({"error": "exception_not_applicable", "message": "The replacement is already recorded. Reopen the receipt to see its pick tickets."})
        if action == "resolve":
            correction_date = payload["arrivalDate"]
            if correction and correction["receivedOn"] != correction_date:
                return json.dumps({"error": "correction_conflict",
                                   "message": "A replacement arrival has already been recorded against this receipt."})
            if correction is None:
                iris.sql.exec("""
                    INSERT INTO Holiday.PracticeReceiptCorrection
                        (attemptId, originalReceiptId, receiptId, receivedOn, lotId, expiry, qty)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, attempt_id, receipt_id, str(uuid4()), correction_date, GOLDEN_CORRECTION_LOT, GOLDEN_CORRECTION_EXPIRY, 1)
                correction = stored_correction(attempt_id, receipt_id)
                if correction is None:
                    raise RuntimeError("The linked replacement receipt could not be read back.")
        source, inbound = snapshot_stock(snapshot), shipments()
        case = build_main_street_case(source, inbound)
    report = counteroffer_receiving_report(source, inbound, case, attempt_id, commitment, receipt, correction)
    if action == "deadline":
        report["deadline"] = recovery_deadline(source, inbound, case, receipt)
    elif action == "later-offer":
        report["laterOffer"] = later_offer(source, inbound, case, receipt, payload["expiry"])
    return json.dumps(report, separators=(",", ":"))


def saved_promises():
    rows = iris.sql.exec("""
        SELECT orderId, customer, shipDate, planWindow, shipmentId, lotAssignments
        FROM Holiday.StorePromise ORDER BY ID
    """)
    return [{"orderId": order, "customer": customer, "shipDate": day, "window": window,
             "shipmentId": shipment or "", "picks": json.loads(picks)}
            for order, customer, day, window, shipment, picks in rows]


def recovery(snapshot, window, packs, protect, earlier):
    source, receipts = holdings(snapshot)
    try:
        result = promised_recovery(source, receipts, saved_promises(), window, packs, protect, earlier)
    except ValueError:
        return ""
    return json.dumps(result, separators=(",", ":"))


def queue(snapshot, window):
    if window not in ("week", "extended"):
        return ""
    source, receipts = holdings(snapshot)
    return json.dumps(rank(source, shipments(), receipts, window, promises=saved_promises()), separators=(",", ":"))


def call_comparison(snapshot):
    source, receipts = holdings(snapshot)
    result = call_date_comparison(source, shipments(), receipts, saved_promises())
    return json.dumps(result, separators=(",", ":"))


def compare_promises(snapshot, window, shipment_id):
    source, receipts = holdings(snapshot)
    try:
        comparison = compare(source, shipments(), receipts, saved_promises(), window, shipment_id)
    except ValueError:
        return ""
    return json.dumps(comparison, separators=(",", ":"))


def order_recovery_options(snapshot, window, shipment_id, order_id):
    source, receipts = holdings(snapshot)
    try:
        report = find_order_recovery(source, shipments(), receipts, saved_promises(), window, shipment_id, order_id)
    except ValueError:
        return ""
    return json.dumps(report, separators=(",", ":"))


def partial_delivery_targets(snapshot, window, shipment_id, additional_id, order_id):
    source, receipts = holdings(snapshot)
    try:
        report = delivery_targets(source, shipments(), receipts, saved_promises(), window, shipment_id, additional_id, order_id)
    except ValueError:
        return ""
    return json.dumps(report, separators=(",", ":"))


def pallet_preview(snapshot, body, action="expiry_preview"):
    source, receipts = holdings(snapshot)
    calculate = supplier_counteroffer if action == "counteroffer" else preview_pallet_expiry
    try:
        report = calculate(source, shipments(), receipts, saved_promises(), json.loads(body))
    except ReceiptConflict as error:
        return json.dumps({"error": "receipt_conflict", "message": str(error)})
    except ValueError as error:
        return json.dumps({"error": "invalid_" + action, "message": str(error)})
    return json.dumps(report, separators=(",", ":"))


def saved_agreements():
    rows = iris.sql.exec("SELECT agreementJson FROM Holiday.SupplierAgreement ORDER BY ID")
    return [json.loads(row[0]) for row in rows]


def outbound_shipments(order_id):
    # Snapshot order quantities already exclude dispatches through December 11.
    first_day = (date.fromisoformat(AS_OF) + timedelta(days=1)).isoformat()
    rows = iris.sql.exec("""
        SELECT s.uid, s.actualShipDate, COALESCE(NULLIF(ln.salesOrderLineNumber,''), ol.lineNumber),
               ln.productId, ln.quantityShipped
        FROM SC_Data.SalesShipment s
        JOIN SC_Data.SalesShipmentLine ln ON ln.salesShipmentId = s.uid
        LEFT JOIN SC_Data.SalesOrderLine ol ON ol.uid = ln.salesOrderLineId
        WHERE ln.salesOrderId = ? AND s.originLocationId = ? AND s.actualShipDate >= ?
          AND s.cancelledDateTime IS NULL AND UPPER(s.status) IN ('SHIPPED', 'DELIVERED')
          AND UPPER(ln.unitOfMeasure) = 'EACH' AND ln.quantityShipped > 0
          AND (ol.uid IS NULL OR (ol.salesOrderId = ln.salesOrderId AND ol.productId = ln.productId
               AND (NULLIF(ln.salesOrderLineNumber,'') IS NULL OR ol.lineNumber = ln.salesOrderLineNumber)))
        ORDER BY s.actualShipDate, s.uid, ln.lineNumber
    """, order_id, WAREHOUSE, first_day)
    return [{"id": uid, "shippedOn": str(day)[:10], "lineNumber": int(line), "product": part, "qty": float(qty)}
            for uid, day, line, part, qty in rows if line is not None and str(line).isdigit()]


def record_departure(snapshot, body):
    """The CSP caller holds a per-attempt lock and a transaction over the native shipment and its lines."""
    source, inbound = snapshot_stock(snapshot), shipments()
    try:
        payload = json.loads(body)
        manifest = departure_manifest(source, inbound, build_main_street_case(source, inbound), payload)
    except ValueError as error:
        return json.dumps({"error": "invalid_departure", "message": str(error)})

    attempt, order, lot_id = manifest["attemptId"], manifest["order"], manifest["lotId"]
    number = payload.get("lineNumber")
    mapping = next(iter(iris.sql.exec("""
        SELECT practiceOrderId, shipmentId, sourceOrderId, lotId
        FROM Holiday.PracticeDeparture WHERE attemptId = ?
    """, attempt)), None)
    if mapping is None:
        if number is None:
            return json.dumps(manifest)
        practice_order, shipment = str(uuid4()), str(uuid4())
        # A separate native order keeps every practice shipment off the operational ticket.
        iris.sql.exec("INSERT INTO SC_Data.SalesOrder (uid) VALUES (?)", practice_order)
        iris.sql.exec("""INSERT INTO SC_Data.SalesShipment (uid,originLocationId,actualShipDate,status)
                         VALUES (?,?,?,'Shipped')""", shipment, WAREHOUSE, order["shipDate"] + " 09:00:00")
        iris.sql.exec("""INSERT INTO Holiday.PracticeDeparture (attemptId,sourceOrderId,practiceOrderId,shipmentId,lotId)
                         VALUES (?,?,?,?,?)""", attempt, order["id"], practice_order, shipment, lot_id)
    else:
        practice_order, shipment, source_id, saved_lot = mapping
        if source_id != order["id"] or saved_lot != lot_id:
            raise RuntimeError("The outbound record refers to a different pick ticket.")

    def shipped_lines():
        return {(row["lineNumber"], row["product"]): row["qty"] for row in outbound_shipments(practice_order)
                if row["id"] == shipment}

    quantities = shipped_lines()
    if number is not None:
        line = next(line for line in manifest["lines"] if line["lineNumber"] == number)
        if (number, line["product"]) not in quantities:
            iris.sql.exec("""INSERT INTO SC_Data.SalesShipmentLine
                (uid,salesShipmentId,lineNumber,salesOrderId,salesOrderLineNumber,productId,quantityShipped,unitOfMeasure)
                VALUES (?,?,?,?,?,?,?,'Each')""", str(uuid4()), shipment, str(number), practice_order,
                          str(number), line["product"], line["qty"])
            quantities = shipped_lines()
            if quantities.get((number, line["product"])) != line["qty"]:
                raise RuntimeError("The posted line could not be verified in the outbound shipment.")
    manifest["shipmentId"] = shipment
    for line in manifest["lines"]:
        line["shippedQty"] = quantities.get((line["lineNumber"], line["product"]), 0)
    shipped = sum(line["shippedQty"] for line in manifest["lines"])
    manifest["shippedQty"] = shipped
    manifest["status"] = "shipped" if shipped == manifest["orderedQty"] else "partial" if shipped else "ready"
    return json.dumps(manifest, separators=(",", ":"))


def record_delivery(snapshot, body):
    """Read or attest a native outbound line under the same transaction and attempt lock as departure."""
    try:
        payload = delivery_request(json.loads(body))
    except ValueError as error:
        return json.dumps({"error": "invalid_delivery", "message": str(error)})
    return json.dumps(_shipment_delivery(snapshot, payload), separators=(",", ":"))


def read_case_summary(snapshot, body):
    """Join a completed shipment's stored proof to the receiving desk's original practice ledger."""
    try:
        payload = delivery_request(json.loads(body))
        if "lineNumber" in payload:
            raise ValueError("Open the case using only the shipment ID and rehearsal ID.")
    except ValueError as error:
        return json.dumps({"error": "invalid_case_summary", "message": str(error)})
    proof = _shipment_delivery(snapshot, payload)
    if "error" in proof:
        return json.dumps(proof)
    if proof["status"] != "delivered":
        return json.dumps({"error": "incomplete_delivery", "message": "Sign for both baskets before closing the case."})
    stock = snapshot_stock(snapshot)
    case = build_main_street_case(stock, shipments())
    return json.dumps({"delivery": proof, "supplier": case_supplier_report(stock, case)}, separators=(",", ":"))


def _shipment_delivery(snapshot, payload):
    shipment = payload["shipmentId"]
    mapping = next(iter(iris.sql.exec("""
        SELECT m.practiceOrderId FROM Holiday.PracticeDeparture m
        JOIN SC_Data.SalesShipment s ON s.uid = m.shipmentId
        WHERE m.attemptId = ? AND m.shipmentId = ? AND m.sourceOrderId = ?
          AND s.originLocationId = ? AND s.cancelledDateTime IS NULL
          AND UPPER(s.status) IN ('SHIPPED', 'DELIVERED')
    """, payload["attemptId"], shipment, MAIN_STREET_ORDER, WAREHOUSE)), None)
    if mapping is None:
        return {"error": "unknown_shipment", "message": "This shipment does not belong to this rehearsal."}
    source = json.loads(snapshot)
    order = next(o for o in source["orders"] if o["id"] == MAIN_STREET_ORDER)
    expected = [(line["lineNumber"], line["product"], line["qty"]) for line in order["lines"]]
    native = list(iris.sql.exec("""
        SELECT ln.uid, ln.lineNumber, ln.productId, ln.quantityShipped
        FROM SC_Data.SalesShipmentLine ln
        WHERE ln.salesShipmentId = ? AND ln.salesOrderId = ? AND ln.salesOrderLineNumber = ln.lineNumber
          AND UPPER(ln.unitOfMeasure) = 'EACH'
        ORDER BY ln.lineNumber
    """, shipment, mapping[0]))
    if [(int(number), product, float(qty)) for _, number, product, qty in native] != sorted(expected):
        return {"error": "incomplete_shipment", "message": "Record both outbound lines before opening delivery."}

    def signatures():
        return {uid: (str(name), str(stamp)) for uid, name, stamp in iris.sql.exec("""
            SELECT shipmentLineId, signedBy, signedAt FROM Holiday.DeliverySignature WHERE shipmentId = ?
        """, shipment)}

    signed = signatures()
    if "lineNumber" in payload:
        number, name = payload["lineNumber"], payload["signedBy"]
        line = next((row for row in native if int(row[1]) == number), None)
        if line is None:
            return {"error": "invalid_delivery", "message": "Choose a basket line on this shipment."}
        uid = line[0]
        if uid in signed and signed[uid][0] != name:
            return {"error": "line_already_signed", "message": "This line already has a receiver signature."}
        if uid not in signed:
            stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            iris.sql.exec("""INSERT INTO Holiday.DeliverySignature
                (shipmentId,shipmentLineId,lineNumber,signedQty,signedBy,signedAt) VALUES (?,?,?,?,?,?)""",
                          shipment, uid, number, int(line[3]), name, stamp)
            signed = signatures()
            if signed.get(uid) != (name, stamp):
                raise RuntimeError("The signature could not be verified on the outbound line.")

    lines = []
    for uid, number, product, qty in native:
        name, stamp = signed.get(uid, (None, None))
        lines.append({"lineNumber": int(number), "product": product, "name": source["names"][product], "qty": int(qty),
                      "signedBy": name, "signedAt": stamp})
    return delivery_proof(payload, order, lines)


def find_agreement(agreement_id):
    rows = iris.sql.exec("SELECT agreementJson FROM Holiday.SupplierAgreement WHERE agreementKey = ?", agreement_id)
    return next((json.loads(row[0]) for row in rows), None)


def read_agreements(snapshot, agreement_id, view=""):
    if not agreement_id:
        return json.dumps({"agreements": saved_agreements()}, separators=(",", ":"))
    agreement = find_agreement(agreement_id)
    if agreement is None:
        return ""
    source, receipts = holdings(snapshot)
    outbound = outbound_shipments(agreement["order"]["id"])
    if view == "recovery":
        report = agreement_recovery(source, shipments(), receipts, saved_promises(), agreement, outbound)
    else:
        report = verify_agreement(source, receipts, saved_promises(), agreement, outbound)
    return json.dumps(report, separators=(",", ":"))


def record_agreement(snapshot, body):
    source, receipts = holdings(snapshot)
    try:
        result = save_agreement(source, shipments(), receipts, saved_promises(), saved_agreements(), json.loads(body))
    except (AgreementConflict, ReceiptConflict) as error:
        return json.dumps({"error": "agreement_conflict", "message": str(error)})
    except ValueError as error:
        return json.dumps({"error": "invalid_agreement", "message": str(error)})
    if not result["duplicate"]:
        row = result["agreement"]
        iris.sql.exec("INSERT INTO Holiday.SupplierAgreement (agreementKey,agreementJson) VALUES (?,?)",
                      row["id"], json.dumps(row, separators=(",", ":")))
    return json.dumps(result, separators=(",", ":"))


def save_promise(snapshot, body):
    source, receipts = holdings(snapshot)
    try:
        result = save(source, shipments(), receipts, saved_promises(), json.loads(body))
    except PromiseConflict as error:
        return json.dumps({"error": "promise_conflict", "message": str(error)})
    except ValueError as error:
        return json.dumps({"error": "invalid_promise", "message": str(error)})
    if not result["duplicate"]:
        row = result["promise"]
        # The dispatch class serializes this read/validate/write cycle with receipt writes.
        iris.sql.exec("""INSERT INTO Holiday.StorePromise
            (orderId,customer,shipDate,planWindow,shipmentId,lotAssignments) VALUES (?,?,?,?,?,?)""",
            row["orderId"], row["customer"], row["shipDate"], row["window"], row["shipmentId"],
            json.dumps(row["picks"], separators=(",", ":")))
    return json.dumps(result, separators=(",", ":"))


def receive(snapshot, body):
    source, receipts = holdings(snapshot)
    inbound = shipments()
    try:
        payload = json.loads(body)
        # Bind confirmation to the date under the receiving lock. Never store it as lot data.
        acknowledged = reviewed_count = None
        if isinstance(payload, dict) and "confirmReceivedOn" in payload:
            acknowledged = payload.pop("confirmReceivedOn")
            if not isinstance(acknowledged, str) or acknowledged != payload.get("receivedOn"):
                raise ValueError("The receipt date changed. Check it again before saving.")
            # The web review is based on an append-only ledger. A later receipt can
            # change both the number of pending trucks and the comparison status.
            if "reviewedReceiptCount" in payload:
                reviewed_count = payload.pop("reviewedReceiptCount")
                if type(reviewed_count) is not int or reviewed_count < 0:
                    raise ValueError("Check the receipt preview again.")
        if isinstance(payload, dict) and "recoveryAgreementId" in payload:
            key = payload.pop("recoveryAgreementId")
            if not isinstance(key, str) or len(key) != 36:
                raise ValueError("A recovery receipt requires the saved agreement ID.")
            agreement = find_agreement(key)
            if agreement is None:
                raise AgreementConflict("The recovery agreement could not be found.")
            result = confirm_recovery(source, inbound, receipts, saved_promises(), agreement, payload,
                                      outbound_shipments(agreement["order"]["id"]))
        else:
            result = confirm(source, inbound, receipts, payload)
        if not result["duplicate"]:
            day = result["receipt"]["receivedOn"]
            if reviewed_count is not None and reviewed_count != len(receipts):
                raise ReceiptConflict("Another receipt was saved. Refresh the queue and review this date again.")
            if not acknowledged:
                if day > WINDOWS["extended"][1]:
                    raise ValueError("Confirm the date after December 28. It puts every pending truck outside the plan.")
                if day > max(earliest_arrival(receipts), GOLDEN_CALL_DATES[0]):
                    raise ValueError("Confirm the date before moving the forecast past December 17. "
                                     "Golden Oven’s December 17 and 18 offers cannot both be future arrivals.")
    except AgreementConflict as error:
        return json.dumps({"error": "agreement_conflict", "message": str(error)})
    except ReceiptConflict as error:
        return json.dumps({"error": "receipt_conflict", "message": str(error)})
    except ValueError as error:
        return json.dumps({"error": "invalid_receipt", "message": str(error)})
    if not result["duplicate"]:
        row = result["receipt"]
        # The caller owns the warehouse lock and transaction spanning both inserts.
        iris.sql.exec("""INSERT INTO SC_Data.ProductInventory
            (uid,siteLocationId,productId,quantity,quantityUom,expirationDate)
            VALUES (?,?,?,?,?,?)""", row["lotId"], WAREHOUSE, row["part"], row["qty"], "Each",
            row["expiry"] + " 00:00:00")
        iris.sql.exec("""INSERT INTO Holiday.ReceivingReceipt
            (shipmentId,lineId,lotId,qty,receivedOn,expiry,part,recoveryDetails) VALUES (?,?,?,?,?,?,?,?)""",
            row["shipmentId"], row["lineId"], row["lotId"], row["qty"],
            row["receivedOn"], row["expiry"], row["part"],
            json.dumps(row.get("recovery", {}), separators=(",", ":")))
    return json.dumps(result, separators=(",", ":"))
