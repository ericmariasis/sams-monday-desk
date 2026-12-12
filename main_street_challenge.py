"""Rehearse the December 28 Main Street order against the pinned warehouse snapshot."""

from datetime import date, timedelta
from uuid import UUID

from agreement_engine import agreement_recovery, confirm_recovery, save_agreement, verify_agreement
from order_recovery import MIN_SHELF_DAYS
from promise_engine import allocate_projected, order_ref, save, supplier_counteroffer, trace_pack
from receiving_queue import confirm, with_receipts


HILLTOP_ORDER = "acae8c74-591d-42b8-9944-dbdf97470e04"
LAKEVIEW_ORDER = "95043434-89e2-4c7c-8ab4-4c76c5d72501"
LAKEVIEW_PICKUP = "2026-12-20"
EVERGREEN_PICKUP_ORDER = "43e61343-38eb-4295-8bc8-62b2f82bbb4a"
EVERGREEN_LATER_PICKUP_ORDER = "2bd26664-35ec-440a-9db9-e65e31628121"
NORTHPOINT_ORDER = "e7ffbddd-8c73-447b-bf22-59daada08ebb"
MAIN_STREET_ORDER = "fc4c3b97-87a8-4956-ae0f-fd45d35fc7b0"
GOLDEN_INGREDIENT_SHIPMENT = "a4d7b9fc-95b6-4c94-b1f9-dbc8a34f44d0"
GOLDEN_COOKIE_SHIPMENT = "30228a6f-5df6-4847-82c6-0dafcf16a7b4"
GOLDEN_REPLACEMENT_LOTS = {"2027-01-11": "GO-REPLACEMENT-JAN11", "2027-01-12": "GO-REPLACEMENT-JAN12"}
GOLDEN_SCAN_EXPIRIES = {lot: expiry for expiry, lot in GOLDEN_REPLACEMENT_LOTS.items()}
GOLDEN_CORRECTION_LOT = "GO-CORRECTION-JAN12"
GOLDEN_CORRECTION_EXPIRY = "2027-01-12"
LATER_OFFER_ARRIVAL = "2026-12-22"
LATER_OFFER_LOTS = {GOLDEN_CORRECTION_EXPIRY: GOLDEN_CORRECTION_LOT, "2027-01-13": "GO-CORRECTION-JAN13"}
CORRECTION_ARRIVALS = ("2026-12-21", "2026-12-22")
COCOA_COOKIE_SHIPMENT = "99571a54-2447-4517-bc51-04cd31d803c3"
CHALLENGE_AGREEMENT = "a8746648-19b0-44a5-aa3e-09f2cc834502"


def build_main_street_case(source, shipments):
    """Reconstruct the agreed split, then record the four labeled lots in a private ledger."""
    receipts = []
    promise = save(source, shipments, receipts, [],
                   {"orderId": HILLTOP_ORDER, "window": "extended", "shipmentId": ""})["promise"]
    promises = [promise]
    draft = {"window": "extended", "shipmentId": COCOA_COOKIE_SHIPMENT, "lineId": COCOA_COOKIE_SHIPMENT + "-10",
             "qty": 88, "expiry": "2027-01-11", "laterExpiry": "2027-01-12", "receivedOn": "2026-12-15",
             "primaryId": GOLDEN_INGREDIENT_SHIPMENT, "additionalId": COCOA_COOKIE_SHIPMENT, "orderId": NORTHPOINT_ORDER}
    offer = supplier_counteroffer(source, shipments, receipts, promises, draft)
    split, trace = offer["split"], offer["trace"]
    if (not split or (split["printedQty"], split["laterQty"]) != (83, 5)
            or not trace or trace["status"] != "linked" or trace["steps"][-1]["order"]["id"] != MAIN_STREET_ORDER):
        raise ValueError("The challenge snapshot could not reproduce Main Street’s agreed 83/5 split.")
    terminal = trace["steps"][-1]
    expected = {"printedQty": split["printedQty"], "laterQty": split["laterQty"], "ready": split["ready"],
                "orderId": MAIN_STREET_ORDER, "ticket": terminal["ticket"], "otherLines": offer["otherLines"],
                "baselineLotIds": offer["baselineLotIds"]}
    agreement = save_agreement(source, shipments, receipts, promises, [],
                               {"id": CHALLENGE_AGREEMENT, "draft": draft, "expected": expected})["agreement"]

    for shipment, line, label, qty, expiry in [
        (GOLDEN_INGREDIENT_SHIPMENT, "-10", "GO-CANDY", 224, "2027-02-01"),
        (GOLDEN_INGREDIENT_SHIPMENT, "-20", "GO-CASHEWS", 3, "2027-02-01"),
        (COCOA_COOKIE_SHIPMENT, "-10", "COCOA-JAN11", 84, "2027-01-11"),
        (COCOA_COOKIE_SHIPMENT, "-10", "COCOA-JAN12", 4, "2027-01-12"),
    ]:
        fields = {"shipmentId": shipment, "lineId": shipment + line, "lotId": label, "qty": qty,
                  "receivedOn": "2026-12-15", "expiry": expiry}
        receipts.append(confirm(source, shipments, receipts, fields)["receipt"])
    pack_line = {"shipmentId": GOLDEN_COOKIE_SHIPMENT, "lineId": GOLDEN_COOKIE_SHIPMENT + "-10",
                 "qty": 1, "receivedOn": "2026-12-15"}
    choices = [{**pack_line, "lotId": "GO-JAN11", "expiry": "2027-01-11"},
               {**pack_line, "lotId": "GO-JAN12", "expiry": "2027-01-12"}]
    return {"agreement": agreement, "promises": promises, "receipts": receipts, "packChoices": choices}


def _trace_to_order(agreement, pack, before, after):
    trace = trace_pack(pack, pack["lotId"], agreement["name"], before, after, mark_offers=False)
    if trace["status"] == "linked" and trace["steps"] and trace["steps"][-1]["order"]["id"] == agreement["order"]["id"]:
        return trace
    return None


def _trace_challenge_pack(source, shipments, case, confirmed):
    """Compare two independent receipts against the original 84/4 ledger and its saved holds."""
    agreement, promises, initial = case["agreement"], case["promises"], case["receipts"]
    early = confirm_recovery(source, shipments, initial, promises, agreement, case["packChoices"][0])["receipt"]
    if early["recovery"]["orderRecovered"]:
        return None
    runs = [allocate_projected(with_receipts(source, [*initial, row]), [], promises, agreement["window"])
            for row in (early, confirmed)]
    return _trace_to_order(agreement, confirmed, *runs)


def challenge_report(source, shipments, case, receipt=None):
    """Evaluate a judge's scan in memory. Each run starts from the same receiving ledger."""
    agreement, promises, receipts = case["agreement"], case["promises"], case["receipts"]
    confirmed = trace = None
    if receipt is not None:
        result = confirm_recovery(source, shipments, receipts, promises, agreement, receipt)
        confirmed = result["receipt"]
        if not result["duplicate"]:
            receipts = [*receipts, confirmed]
        if receipt == case["packChoices"][1] and confirmed["recovery"]["orderRecovered"]:
            trace = _trace_challenge_pack(source, shipments, case, confirmed)
    return {"verification": verify_agreement(source, receipts, promises, agreement),
            "recovery": agreement_recovery(source, shipments, receipts, promises, agreement),
            "confirmed": confirmed, "packChoices": case["packChoices"], "packTrace": trace}


def _cookie_allocation(order, part):
    picks = [{key: pick[key] for key in ("lotId", "qty", "expiry")}
             for pick in order["picks"] if pick["part"] == part]
    short = sum(row["qty"] for row in order["shortages"] if row["part"] == part)
    return {"ready": order["ready"], "shortQty": short, "picks": picks}


def _rematch_scenario(board, agreement, backup):
    orders = {order["id"]: order for order in board["orders"]}

    def cookie_ticket(order_id):
        order = orders[order_id]
        return {**order_ref(order), **_cookie_allocation(order, agreement["part"])}

    recipient = next((order_ref(order) for order in board["orders"]
                      if any(p["lotId"] == backup["lotId"] for p in order["picks"])), None)
    return {"ready": board["ready"], "total": board["total"], "lakeview": cookie_ticket(LAKEVIEW_ORDER),
            "mainStreet": cookie_ticket(agreement["order"]["id"]), "packRecipient": recipient}


def _changed_cookie_tickets(one_damaged, two_damaged, part):
    earlier = {order["id"]: order for order in one_damaged["orders"]}
    changed = []
    for order in two_damaged["orders"]:
        one = _cookie_allocation(earlier[order["id"]], part)
        two = _cookie_allocation(order, part)
        if one["picks"] != two["picks"] or one["shortQty"] != two["shortQty"]:
            changed.append({"order": order_ref(order), "oneDamaged": one, "twoDamaged": two})
    return changed


def rematch_report(source, shipments, case, payload):
    """Measure the backup's contribution against a control with the same pickup date and stock condition."""
    if isinstance(payload, dict) and payload.get("scenario") == "supplier-call":
        arrival = payload.get("arrivalDate")
        if set(payload) - {"scenario", "arrivalDate", "replacementExpiry"} or arrival not in (LAKEVIEW_PICKUP, "2026-12-21"):
            raise ValueError("Choose December 20 or December 21 for the replacement pack.")
        expiry = payload.get("replacementExpiry", case["packChoices"][0]["expiry"])
        if "replacementExpiry" in payload and (arrival != "2026-12-21" or
                                               not isinstance(expiry, str) or expiry not in GOLDEN_REPLACEMENT_LOTS):
            raise ValueError("Choose the January 11 or January 12 label for the December 21 truck.")
        return _supplier_call(source, shipments, case, arrival, expiry)
    if not isinstance(payload, dict) or type(payload.get("prediction")) is not bool:
        raise ValueError("Choose yes or no before checking the January 11 pack.")
    damage_count = 0
    if payload.get("scenario") == "damaged-pack" and set(payload) <= {"prediction", "scenario", "damageCount"}:
        damage_count = payload.get("damageCount", 1)
        if type(damage_count) is not int or damage_count not in (1, 2):
            raise ValueError("Set aside one or two January 11 packs.")
    elif set(payload) != {"prediction"}:
        raise ValueError("Choose one of the available rematches.")
    result = _rematch_allocation(source, shipments, case, damage_count)
    return {**result, "prediction": payload["prediction"], "correct": payload["prediction"] == result["packSavedOrder"]}


def counteroffer_receiving_request(payload):
    """Validate the fields for a carton scan, replacement projection or receiving correction."""
    if not isinstance(payload, dict) or payload.get("action") not in ("save", "read", "scan", "resolve", "deadline", "later-offer"):
        raise ValueError("Choose a counteroffer receiving action.")
    fields = {"action", "attemptId"}
    if payload["action"] == "scan":
        fields.add("lotId")
        lot = payload.get("lotId")
        if not isinstance(lot, str) or lot not in GOLDEN_SCAN_EXPIRIES:
            raise ValueError("Scan one of the two Golden Oven replacement labels.")
    if payload["action"] in ("deadline", "later-offer", "resolve"):
        fields.add("receiptId")
        receipt_id = payload.get("receiptId")
        if not isinstance(receipt_id, str) or len(receipt_id) != 36 or str(UUID(receipt_id)) != receipt_id:
            raise ValueError("Open the missed receipt to plan or record a replacement.")
    if payload["action"] == "later-offer":
        fields.add("expiry")
        expiry = payload.get("expiry")
        if not isinstance(expiry, str) or expiry not in LATER_OFFER_LOTS:
            raise ValueError("Choose the January 12 or January 13 label for the December 22 truck.")
    if payload["action"] == "resolve":
        fields.add("arrivalDate")
        if payload.get("arrivalDate") not in CORRECTION_ARRIVALS:
            raise ValueError("Choose the December 21 or December 22 arrival for the corrective carton.")
    if set(payload) != fields:
        raise ValueError("Use the saved counteroffer and the label on the carton.")
    attempt = payload["attemptId"]
    if not isinstance(attempt, str) or len(attempt) != 36 or str(UUID(attempt)) != attempt:
        raise ValueError("Use a valid rehearsal ID.")
    return payload


def counteroffer_commitment():
    return {"supplier": "Golden Oven Bakery", "arrivalDate": "2026-12-21", "minimumExpiry": "2027-01-12", "qty": 1}


def counteroffer_receiving_report(source, shipments, case, attempt_id, commitment, receipt, correction=None):
    report = {"attemptId": attempt_id, "commitment": commitment, "status": "awaiting", "receipt": receipt,
              "allocation": None}
    if receipt is None:
        if correction is not None:
            raise ValueError("A correction needs a missed receipt.")
        return report
    allocation = _supplier_call(source, shipments, case, receipt["receivedOn"], GOLDEN_SCAN_EXPIRIES[receipt["lotId"]])
    if any(receipt[field] != value for field, value in allocation["replacement"].items()):
        raise ValueError("The recorded carton does not match the lot used for allocation.")
    matched = (receipt["receivedOn"] == commitment["arrivalDate"] and receipt["qty"] == commitment["qty"]
               and receipt["expiry"] >= commitment["minimumExpiry"])
    report.update(status="matched" if matched else "missed", allocation=allocation)
    if correction is not None:
        if matched or correction["originalReceiptId"] != receipt["id"] or correction["id"] == receipt["id"]:
            raise ValueError("The corrective carton must link to its own missed receipt.")
        if (correction["lotId"] != GOLDEN_CORRECTION_LOT or correction["expiry"] != GOLDEN_CORRECTION_EXPIRY
                or correction["qty"] != 1 or correction["receivedOn"] not in CORRECTION_ARRIVALS):
            raise ValueError("The corrective carton must match the offered January 12 replacement.")
        report["resolution"] = _receiving_resolution(source, shipments, case, receipt, correction)
    return report


def dispatch_report(source, shipments, case, payload):
    """Match a dock label to the physical pick ticket in the damaged-pack handoff."""
    if not isinstance(payload, dict) or set(payload) != {"lotId"} or not isinstance(payload["lotId"], str):
        raise ValueError("Choose one of the two lot labels at dispatch.")
    result = _rematch_allocation(source, shipments, case, damage_count=1)
    trace = result["rescueTrace"]
    if not trace:
        raise ValueError("There is no completed rescue on this handoff.")
    first, last = trace["steps"][0], trace["steps"][-1]
    for step in (first, last):
        lot = step["takes"]
        if lot["lotId"] == payload["lotId"]:
            return {"lot": {"lotId": lot["lotId"], "expiry": lot["expiry"]},
                    "assignedOrder": step["order"], "targetOrder": last["order"],
                    "accepted": step["order"]["id"] == last["order"]["id"]}
    raise ValueError("Choose one of the two lot labels at dispatch.")


def departure_manifest(source, shipments, case, payload):
    """Reconstruct the two sales lines and verify the physical lot before any write."""
    required = {"attemptId", "lotId"}
    if not isinstance(payload, dict) or set(payload) not in (required, required | {"lineNumber"}):
        raise ValueError("Send the rehearsal ID, the accepted lot and the manifest line to record.")
    attempt = payload["attemptId"]
    if not isinstance(attempt, str) or len(attempt) != 36 or str(UUID(attempt)) != attempt:
        raise ValueError("Use a valid rehearsal ID.")
    verdict = dispatch_report(source, shipments, case, {"lotId": payload["lotId"]})
    if not verdict["accepted"]:
        raise ValueError("Choose the lot on Main Street's pick ticket before recording a departure.")
    order = verdict["targetOrder"]
    record = next(o for o in source["orders"] if o["id"] == order["id"])
    lines = [{**line, "name": source["names"][line["product"]], "shippedQty": 0} for line in record["lines"]]
    if "lineNumber" in payload and (type(payload["lineNumber"]) is not int or
                                    not any(line["lineNumber"] == payload["lineNumber"] for line in lines)):
        raise ValueError("Choose a line on Main Street's manifest.")
    return {"attemptId": attempt, "order": order, "lotId": verdict["lot"]["lotId"], "shipmentId": None,
            "status": "ready", "shippedQty": 0, "orderedQty": sum(line["qty"] for line in lines), "lines": lines}


def delivery_request(payload):
    """An unsigned lookup takes only the shipment and the judge's rehearsal ID."""
    ids = {"attemptId", "shipmentId"}
    if not isinstance(payload, dict) or set(payload) not in (ids, ids | {"lineNumber", "signedBy"}):
        raise ValueError("Open a shipment or sign one of its lines with the receiver’s name.")
    for field in ("attemptId", "shipmentId"):
        value = payload[field]
        if not isinstance(value, str) or len(value) != 36 or str(UUID(value)) != value:
            raise ValueError("Use the shipment ID and rehearsal ID from the truck manifest.")
    if "lineNumber" not in payload:
        return payload
    if type(payload["lineNumber"]) is not int:
        raise ValueError("Choose a basket line on this shipment.")
    name = payload["signedBy"].strip() if isinstance(payload["signedBy"], str) else ""
    if not name or len(name) > 80 or not name.isprintable():
        raise ValueError("Enter a receiver name of up to 80 printable characters.")
    return {**payload, "signedBy": name}


def delivery_proof(payload, order, lines):
    """Consolidate the signed and outstanding lines of a fully dispatched order."""
    missing = [line["lineNumber"] for line in lines if line["signedAt"] is None]
    total = sum(line["qty"] for line in lines)
    signed = sum(line["qty"] for line in lines if line["signedAt"] is not None)
    return {"attemptId": payload["attemptId"], "shipmentId": payload["shipmentId"],
            "order": {"id": order["id"], "customer": order["customer"], "shipDate": order["committed"]},
            "lines": lines, "missingLines": missing, "signedQty": signed, "totalQty": total,
            "status": "delivered" if not missing else "partial" if signed else "awaiting"}


def case_supplier_report(source, case):
    """Read the original agreement and its signed inbound quantities for the case summary."""
    agreement = case["agreement"]
    actual = verify_agreement(source, case["receipts"], case["promises"], agreement)
    return {"supplier": agreement["supplier"], "agreementId": agreement["id"], "shipmentId": agreement["shipmentId"],
            "expiry": agreement["expiry"], "laterExpiry": agreement["laterExpiry"],
            "agreedPrinted": agreement["printedQty"], "agreedLater": agreement["laterQty"],
            "receivedPrinted": actual["printedQty"], "receivedLater": actual["laterQty"],
            "status": actual["status"], "laterShort": actual["laterShort"]}


def _reschedule_lakeview(source):
    lakeview = next((order for order in source["orders"] if order["id"] == LAKEVIEW_ORDER), None)
    if lakeview is None or lakeview["committed"] != "2026-12-21":
        raise RuntimeError("The rematch requires Lakeview's original December 21 order.")
    moved = {**lakeview, "committed": LAKEVIEW_PICKUP}
    return {**source, "orders": [moved if order["id"] == LAKEVIEW_ORDER else order for order in source["orders"]]}


def _set_aside(receipts, count):
    """Reduce usable stock in a projected receipt ledger while preserving signed quantities."""
    lot = next((row for row in receipts if row["lotId"] == "COCOA-JAN11"), None)
    on_hand = lot.get("onHand", lot["qty"]) if lot else 0
    if on_hand < count:
        required = "one available COCOA-JAN11 pack" if count == 1 else "two available COCOA-JAN11 packs"
        raise RuntimeError(f"The damaged-pack rematch needs {required}.")
    usable = on_hand - count
    ledger = [{**row, "onHand": usable} if row is lot else row for row in receipts]
    return ledger, {"lotId": lot["lotId"], "expiry": lot["expiry"], "receivedQty": lot["qty"],
                    "unavailableQty": count, "availableQty": usable}


def _allocate_rematch(stock, ledger, case):
    return allocate_projected(with_receipts(stock, ledger), [], case["promises"], case["agreement"]["window"])


def _supplier_split(stock, ledger, case):
    agreement = case["agreement"]
    delivery = verify_agreement(stock, ledger, case["promises"], agreement)
    return {"agreedPrinted": agreement["printedQty"], "agreedLater": agreement["laterQty"],
            "receivedPrinted": delivery["printedQty"], "receivedLater": delivery["laterQty"]}


def _golden_receipt_ledger(source, shipments, case, arrival, expiry):
    receipts, damage = _set_aside(case["receipts"], 2)
    offer = case["packChoices"][0]
    backup = confirm(source, shipments, receipts, offer)["receipt"]
    with_backup = [*receipts, backup]
    replacement = confirm(source, shipments, with_backup,
                          {**offer, "lotId": GOLDEN_REPLACEMENT_LOTS[expiry], "receivedOn": arrival, "expiry": expiry})["receipt"]
    return with_backup, replacement, damage


def _supplier_call(source, shipments, case, arrival, expiry):
    schedule = _reschedule_lakeview(source)
    with_backup, replacement, damage = _golden_receipt_ledger(source, shipments, case, arrival, expiry)
    backup = with_backup[-1]
    with_replacement = [*with_backup, replacement]
    before, _ = _allocate_rematch(schedule, with_backup, case)
    after, _ = _allocate_rematch(schedule, with_replacement, case)
    fields = ("lotId", "qty", "expiry", "receivedOn")
    return {"replacement": {k: replacement[k] for k in fields}, "originalBackup": {k: backup[k] for k in fields},
            "baseline": _rematch_scenario(before, case["agreement"], backup),
            "outcome": _rematch_scenario(after, case["agreement"], replacement),
            "damage": damage, "supplier": _supplier_split(schedule, with_replacement, case),
            "shelfLifeDays": (date.fromisoformat(replacement["expiry"]) - date.fromisoformat(arrival)).days,
            "minimumDays": MIN_SHELF_DAYS}


def _missed_carton_ledger(source, shipments, case, missed):
    with_backup, original, _ = _golden_receipt_ledger(source, shipments, case, missed["receivedOn"], missed["expiry"])
    return [*with_backup, original]


def _receiving_resolution(source, shipments, case, missed, correction):
    ledger = _missed_carton_ledger(source, shipments, case, missed)
    carton = {**case["packChoices"][0], **{field: correction[field] for field in ("qty", "receivedOn", "lotId", "expiry")}}
    replacement = confirm(source, shipments, ledger, carton)["receipt"]
    board, _ = _allocate_rematch(_reschedule_lakeview(source), [*ledger, replacement], case)
    outcome = _rematch_scenario(board, case["agreement"], replacement)
    order = next(row for row in board["orders"] if row["id"] == EVERGREEN_PICKUP_ORDER)
    evergreen = {**order_ref(order), **_cookie_allocation(order, case["agreement"]["part"])}
    return {"receipt": correction, "evergreen": evergreen, "inTime": replacement["receivedOn"] <= evergreen["shipDate"],
            "outcome": outcome}


def _ticket_handoffs(steps):
    def lot(pick):
        return {key: pick[key] for key in ("lotId", "expiry", "qty")} if pick else None

    return [{"order": step["order"], "takes": lot(step["takes"]), "releases": lot(step["releases"])} for step in steps]


def later_offer(source, shipments, case, missed, expiry):
    """Project one selected label on the December 22 truck from the same missed receiving record."""
    arrival = LATER_OFFER_ARRIVAL
    lot_id = LATER_OFFER_LOTS[expiry]
    agreement = case["agreement"]
    ledger = _missed_carton_ledger(source, shipments, case, missed)
    carton = {**case["packChoices"][0], "lotId": lot_id, "receivedOn": arrival, "expiry": expiry}
    pack = confirm(source, shipments, ledger, carton)["receipt"]
    schedule = _reschedule_lakeview(source)
    before = _allocate_rematch(schedule, ledger, case)
    after = _allocate_rematch(schedule, [*ledger, pack], case)
    board, _ = after
    orders = {order["id"]: order for order in board["orders"]}
    tickets = [{**order_ref(orders[uid]), **_cookie_allocation(orders[uid], agreement["part"])}
               for uid in (EVERGREEN_PICKUP_ORDER, EVERGREEN_LATER_PICKUP_ORDER)]
    trace = _trace_to_order(agreement, pack, before, after)
    return {"arrivalDate": arrival, "expiry": expiry, "qty": pack["qty"], "lotId": lot_id,
            "minimumDays": MIN_SHELF_DAYS, "shelfLifeDays": (date.fromisoformat(expiry) - date.fromisoformat(arrival)).days,
            "evergreenTickets": tickets, "outcome": _rematch_scenario(board, agreement, pack),
            "trace": _ticket_handoffs(trace["steps"]) if trace else []}


def recovery_deadline(source, shipments, case, missed):
    """Find the last dock date for the shortest offered expiry that restores Main Street and all orders."""
    schedule = _reschedule_lakeview(source)
    ledger = _missed_carton_ledger(source, shipments, case, missed)
    before = _allocate_rematch(schedule, ledger, case)
    agreement = case["agreement"]
    order_id = agreement["order"]["id"]
    offer = case["packChoices"][0]
    first_day = date.fromisoformat(missed["receivedOn"])
    one_day = timedelta(days=1)

    def summary(run, arrival, expiry, qty):
        board, _ = run
        main = next(order for order in board["orders"] if order["id"] == order_id)
        return {"arrivalDate": arrival, "expiry": expiry, "qty": qty, "ready": board["ready"], "total": board["total"],
                "mainStreetReady": main["ready"]}

    def trial(day, expiry):
        carton = {**offer, "lotId": GOLDEN_CORRECTION_LOT, "receivedOn": day.isoformat(), "expiry": expiry}
        pack = confirm(source, shipments, ledger, carton)["receipt"]
        run = _allocate_rematch(schedule, [*ledger, pack], case)
        return summary(run, carton["receivedOn"], expiry, carton["qty"]), run, pack

    def restores(result):
        return result["mainStreetReady"] and result["ready"] == result["total"]

    without_pack = summary(before, None, None, 0)
    if without_pack["mainStreetReady"]:
        return None
    for expiry in sorted({choice["expiry"] for choice in case["packChoices"]}):
        first_trial = trial(first_day, expiry)
        if restores(first_trial[0]):
            break
    else:
        return None

    # Hold the expiry guarantee fixed while working back from Main Street's ship date.
    main_order = next(order for order in before[0]["orders"] if order["id"] == order_id)
    day = date.fromisoformat(main_order["committed"])
    while day >= first_day:
        on_time, after, pack = first_trial if day == first_day else trial(day, expiry)
        if restores(on_time):
            break
        day -= one_day
    else:
        return None
    trace = _trace_to_order(agreement, pack, before, after)
    if not trace:
        return None

    backward = _ticket_handoffs(reversed(trace["steps"]))
    earlier_expiry = (date.fromisoformat(expiry) - one_day).isoformat()
    return {"qty": pack["qty"], "minimumExpiry": expiry, "latestArrival": day.isoformat(),
            "minimumDays": MIN_SHELF_DAYS, "backwardTrace": backward,
            "tests": {"withoutPack": without_pack, "onTime": on_time, "earlierExpiry": trial(day, earlier_expiry)[0],
                      "laterArrival": trial(day + one_day, expiry)[0]}}


def _rematch_allocation(source, shipments, case, damage_count):
    schedule = _reschedule_lakeview(source)
    receipts = case["receipts"]
    backup = confirm(source, shipments, receipts, case["packChoices"][0])["receipt"]
    agreement = case["agreement"]

    if damage_count:
        board, _ = _allocate_rematch(schedule, receipts, case)
        intact = _rematch_scenario(board, agreement, backup)
        receipts, damage = _set_aside(receipts, damage_count)
        evidence = {"scenario": "damaged-pack", "intact": intact, "damage": damage}
    else:
        board, _ = _allocate_rematch(source, [*receipts, backup], case)
        original = _rematch_scenario(board, agreement, backup)
        expiry = date.fromisoformat(backup["expiry"])
        evidence = {"original": original, "minimumDays": MIN_SHELF_DAYS,
                    "originalDays": (expiry - date.fromisoformat(original["lakeview"]["shipDate"])).days,
                    "rematchDays": (expiry - date.fromisoformat(LAKEVIEW_PICKUP)).days}

    before = _allocate_rematch(schedule, receipts, case)
    without_pack = _rematch_scenario(before[0], agreement, backup)
    evidence["withoutPack" if damage_count else "dateOnly"] = without_pack
    with_backup = [*receipts, backup]
    after = _allocate_rematch(schedule, with_backup, case)
    with_pack = _rematch_scenario(after[0], agreement, backup)
    saved = not without_pack["mainStreet"]["ready"] and with_pack["mainStreet"]["ready"]
    if damage_count:
        evidence["rescueTrace"] = _trace_to_order(agreement, backup, before, after) if saved else None
        if damage_count == 2:
            one_damaged_receipts, _ = _set_aside(case["receipts"], 1)
            one_damaged, _ = _allocate_rematch(schedule, [*one_damaged_receipts, backup], case)
            evidence["damageComparison"] = {
                "oneDamagedWithPack": _rematch_scenario(one_damaged, agreement, backup),
                "changedTickets": _changed_cookie_tickets(one_damaged, after[0], agreement["part"]),
            }
    return {**evidence, "packSavedOrder": saved, "pack": {"lotId": backup["lotId"], "expiry": backup["expiry"]},
            "withPack": with_pack, "supplier": _supplier_split(schedule, with_backup, case)}
