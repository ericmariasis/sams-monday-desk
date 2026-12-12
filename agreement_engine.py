"""Keep an agreed supplier split and compare its delivery with physical pick tickets."""

from copy import deepcopy
from uuid import UUID

from promise_engine import allocate_projected, preview_lot_id, recovery, saved_deficits, supplier_counteroffer, worsened_promises
from receiving_queue import ReceiptConflict, confirm, projected_shipments, with_receipts


class AgreementConflict(ValueError):
    """The receipt ledger or supplier agreement has changed since the offer was shown."""


def _batch(agreement, receipts):
    """Consume new lots in confirmation order, including the entire lot crossing the agreed total."""
    baseline = set(agreement["baselineLotIds"])
    total = 0
    for receipt in receipts:
        if (receipt["shipmentId"] != agreement["shipmentId"] or receipt["lineId"] != agreement["lineId"]
                or receipt["lotId"] in baseline):
            continue
        yield receipt
        total += receipt["qty"]
        if total >= agreement["qty"]:
            break


def save_agreement(source, shipments, receipts, promises, agreements, payload):
    """Accept only the terms Sam reviewed. The caller serializes this check and the insert."""
    if not isinstance(payload, dict) or set(payload) != {"id", "draft", "expected"}:
        raise ValueError("Choose a current counteroffer to save.")
    uid, draft, expected = (payload[key] for key in ("id", "draft", "expected"))
    try:
        valid_id = isinstance(uid, str) and str(UUID(uid)) == uid
    except ValueError:
        valid_id = False
    if not valid_id:
        raise ValueError("Supply a valid agreement ID.")
    fields = {"printedQty", "laterQty", "ready", "orderId", "ticket", "baselineLotIds", "otherLines"}
    if (not isinstance(draft, dict) or not isinstance(expected, dict) or set(expected) != fields
            or not all(type(expected[key]) is int for key in ("printedQty", "laterQty", "ready"))):
        raise ValueError("Include the split, order and ticket shown in the counteroffer.")
    for agreement in agreements:
        if agreement["id"] == uid:
            if agreement["draft"] == draft and agreement["expected"] == expected:
                return {"agreement": agreement, "duplicate": True}
            raise AgreementConflict("This agreement ID has already been used for different terms.")
    for agreement in agreements:
        if (agreement["shipmentId"] == draft.get("shipmentId") and agreement["lineId"] == draft.get("lineId")
                and sum(r["qty"] for r in _batch(agreement, receipts)) < agreement["qty"]):
            if agreement["draft"] == draft and agreement["expected"] == expected:
                return {"agreement": agreement, "duplicate": True}
            raise AgreementConflict("This shipment line already has an agreement awaiting receipts.")

    report = supplier_counteroffer(source, shipments, receipts, promises, draft)
    trace = report["trace"]
    if not trace or trace["status"] != "linked":
        raise AgreementConflict("Calculate a current split with a traced order before saving.")
    terminal = trace["steps"][-1]
    split = report["split"]
    terms = {"printedQty": split["printedQty"], "laterQty": split["laterQty"], "ready": split["ready"],
             "orderId": terminal["order"]["id"], "ticket": terminal["ticket"],
             "baselineLotIds": report["baselineLotIds"], "otherLines": report["otherLines"]}
    if terms != expected:
        raise AgreementConflict("The receiving plan has changed. Calculate the counteroffer again.")

    shipment = next(s for s in shipments if s["id"] == draft["shipmentId"])
    saved = {"id": uid, "shipmentId": draft["shipmentId"], "lineId": draft["lineId"], "supplier": shipment["supplier"],
             "part": trace["part"], "name": trace["name"], "window": report["window"], "qty": report["qty"],
             "printedQty": split["printedQty"], "laterQty": split["laterQty"], "expiry": report["expiry"],
             "laterExpiry": report["laterExpiry"], "receivedOn": report["receivedOn"], "order": terminal["order"],
             "expectedTicket": terminal["ticket"], "expectedReady": split["ready"], "total": report["total"],
             "otherLines": report["otherLines"], "baselineLotIds": report["baselineLotIds"],
             "draft": deepcopy(draft), "expected": terms}
    return {"agreement": saved, "duplicate": False}


def _dispatch_status(source, agreement, outbound):
    """Count confirmed outbound units against each uniquely identified snapshot order line."""
    target = next((o for o in source["orders"] if o["id"] == agreement["order"]["id"]), None)
    lines = target["lines"] if target else agreement["expectedTicket"]["lines"]
    ordered = sum(line["qty"] for line in lines)
    remaining = {}
    for line in lines:
        if line.get("lineNumber") is not None:
            key = (line["lineNumber"], line["product"])
            remaining[key] = 0 if key in remaining else line["qty"]
    shipped = 0
    evidence = {}
    for row in sorted(outbound, key=lambda r: (r["shippedOn"], r["id"])):
        key = (row["lineNumber"], row["product"])
        qty = min(row["qty"], remaining.get(key, 0))
        if qty > 0:
            shipped += qty
            remaining[key] -= qty
            evidence[row["id"]] = {"id": row["id"], "shippedOn": row["shippedOn"]}
    status = "none" if not shipped else "shipped" if shipped == ordered else "partial"
    return {"status": status, "shippedQty": shipped, "orderedQty": ordered, "shipments": list(evidence.values())}


def verify_agreement(source, receipts, promises, agreement, outbound=()):
    """Check the immutable delivery batch, and independently read the current warehouse allocation."""
    board = recovery(source, receipts, promises, agreement["window"])
    return _receipt_comparison(source, receipts, agreement, outbound, board)


def _receipt_comparison(source, receipts, agreement, outbound, board):
    rows = []
    totals = {"printed": 0, "later": 0, "shortDated": 0}
    late_qty = on_time_usable = on_time_later = 0
    for receipt in _batch(agreement, receipts):
        row = {key: receipt[key] for key in ("lotId", "qty", "expiry", "receivedOn")}
        if row["expiry"] >= agreement["laterExpiry"]:
            tier = "later"
        elif row["expiry"] >= agreement["expiry"]:
            tier = "printed"
        else:
            tier = "shortDated"
        late = row["receivedOn"] > agreement["receivedOn"]
        qty = row["qty"]
        totals[tier] += qty
        if late:
            late_qty += qty
        elif tier != "shortDated":
            on_time_usable += qty
            if tier == "later":
                on_time_later += qty
        rows.append({**row, "tier": tier, "late": late})
    received = sum(totals.values())
    target = agreement["qty"]
    later_short = max(0, agreement["laterQty"] - on_time_later)
    if not received:
        status = "awaiting"
    elif received < target:
        status = "partial"
    elif received > target or later_short or on_time_usable < target:
        status = "variance"
    else:
        status = "met"
    order = next((o for o in board["orders"] if o["id"] == agreement["order"]["id"]), None)
    picked = {pick["lotId"] for pick in order["picks"]} if order else set()
    recovery_receipts = []
    for receipt in receipts:
        context = receipt.get("recovery")
        if context and context["agreementId"] == agreement["id"]:
            row = {key: receipt[key] for key in ("lotId", "shipmentId", "lineId", "qty", "expiry", "receivedOn")}
            recovery_receipts.append({**row, **{key: context[key] for key in ("supplier", "readyBefore", "readyAfter", "orderRecovered")},
                                      "directPick": receipt["lotId"] in picked})
    return {"agreement": agreement, "status": status, "receivedQty": received,
            "printedQty": totals["printed"], "laterQty": totals["later"], "shortDatedQty": totals["shortDated"],
            "lateQty": late_qty, "missingQty": max(0, target - received), "excessQty": max(0, received - target),
            "laterShort": later_short, "receipts": rows, "actualReady": board["ready"], "total": board["total"],
            "dispatch": _dispatch_status(source, agreement, outbound),
            "actualOrder": order, "recoveryReceipts": recovery_receipts}


def agreement_recovery(source, shipments, receipts, promises, agreement, outbound=()):
    """Find independent single-pack backup receipts for the named order after a closed delivery variance."""
    window, part = agreement["window"], agreement["part"]
    stock = with_receipts(source, receipts)
    baseline, held = allocate_projected(stock, [], promises, window)
    comparison = _receipt_comparison(source, receipts, agreement, outbound, baseline)
    order = comparison["actualOrder"]
    options = []
    result = {"agreementId": agreement["id"], "agreementStatus": comparison["status"], "laterShort": comparison["laterShort"],
              "order": agreement["order"], "part": part, "name": agreement["name"], "stockReady": baseline["ready"],
              "total": baseline["total"], "options": options, "evidence": comparison["recoveryReceipts"]}
    if comparison["status"] != "variance":
        return {**result, "status": "awaitingVariance"}
    if comparison["dispatch"]["status"] == "shipped":
        return {**result, "status": "shipped"}
    if comparison["dispatch"]["status"] == "partial":
        return {**result, "status": "partialDispatch"}
    if order and order["ready"]:
        return {**result, "status": "alreadyCovered"}
    if not order or [(s["part"], s["qty"]) for s in order["shortages"]] != [(part, 1)]:
        return {**result, "status": "notOnePackShort"}

    covered = {o["id"] for o in baseline["orders"] if o["ready"]}
    required = covered | {order["id"]}
    deficits = saved_deficits(held)
    lot_id = preview_lot_id(source, receipts, promises)
    for shipment, lots in projected_shipments(shipments, receipts):
        if (shipment["id"] == agreement["shipmentId"]
                or shipment["supplier"].strip().lower() == agreement["supplier"].strip().lower()):
            continue
        for lot in lots:
            if lot["part"] != part or lot["qty"] < 1 or lot["arrival"] > order["shipDate"]:
                continue
            # Treat the draft pack as a single scanned physical lot. Forecasting an
            # entire remaining line would let other units or assumed holds mask a shortage.
            candidate = {"part": part, "lotId": lot_id, "shipmentId": shipment["id"], "lineId": lot["lineId"],
                         "qty": 1, "expiry": lot["expiry"], "receivedOn": lot["arrival"]}
            proposed, proposed_holds = allocate_projected(with_receipts(stock, [candidate]), [], promises, window)
            next_covered = {o["id"] for o in proposed["orders"] if o["ready"]}
            if required <= next_covered and not worsened_promises(promises, deficits, proposed_holds):
                options.append({"shipmentId": shipment["id"], "lineId": lot["lineId"], "supplier": shipment["supplier"],
                                "eta": shipment["eta"], "availableOn": lot["arrival"], "expiry": lot["expiry"],
                                "qty": 1, "remaining": lot["qty"], "part": part, "name": agreement["name"],
                                "projectedReady": proposed["ready"], "order": agreement["order"]})
    options.sort(key=lambda row: (row["availableOn"], row["supplier"], row["eta"], row["shipmentId"], row["lineId"]))
    return {**result, "status": "options" if options else "noOptions"}


def confirm_recovery(source, shipments, receipts, promises, agreement, payload, outbound=()):
    """Confirm the scanned backup lot and capture its effect before any other warehouse write."""
    result = confirm(source, shipments, receipts, payload)
    receipt = result["receipt"]
    if result["duplicate"]:
        prior = next(r for r in receipts if r["lotId"] == receipt["lotId"])
        context = prior.get("recovery")
        if not context or context["agreementId"] != agreement["id"]:
            raise ReceiptConflict("That lot is already recorded outside this agreement's recovery.")
        return {"receipt": {**receipt, "recovery": context}, "duplicate": True}
    if receipt["qty"] != 1:
        raise ReceiptConflict("This recovery calls for one pack. Check the received quantity.")
    report = agreement_recovery(source, shipments, receipts, promises, agreement, outbound)
    option = next((o for o in report["options"] if o["shipmentId"] == receipt["shipmentId"]
                   and o["lineId"] == receipt["lineId"]), None)
    if not option:
        raise ReceiptConflict("This line is no longer a one-pack recovery for the order. Verify the agreement again.")
    after = recovery(source, [*receipts, receipt], promises, agreement["window"])
    target = next(o for o in after["orders"] if o["id"] == agreement["order"]["id"])
    context = {"agreementId": agreement["id"], "supplier": option["supplier"], "readyBefore": report["stockReady"],
               "readyAfter": after["ready"], "orderRecovered": target["ready"]}
    return {"receipt": {**receipt, "recovery": context}, "duplicate": False}
