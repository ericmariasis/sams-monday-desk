"""Persistable store commitments and shipment comparisons for the CrunchCo shipping desk."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from math import ceil

from order_recovery import WINDOWS, plan, plan_with_promises, reserve_promises
from receiving_queue import ASSUMED_EXPIRY, RECEIPT_FIELDS, ReceiptConflict, confirm, projected_shipments, rank, with_receipts


class PromiseConflict(ValueError):
    """The requested order cannot be promised on the specified stock."""


def recovery(source, receipts, promises, window="week", packs=0, protect="", earlier=""):
    return plan_with_promises(with_receipts(source, receipts), promises, window, packs, protect, earlier)


def order_ref(order):
    return {key: order[key] for key in ("id", "customer", "shipDate")}


def commitment(order, window, shipment_id):
    picks = [{**pick, "lotId": ""} if pick["simulated"] else dict(pick) for pick in order["picks"]]
    return {"orderId": order["id"], "customer": order["customer"], "shipDate": order["shipDate"],
            "window": window, "shipmentId": shipment_id, "picks": picks}


def save(source, shipments, receipts, promises, payload):
    if (not isinstance(payload, dict) or set(payload) != {"orderId", "window", "shipmentId"}
            or any(not isinstance(value, str) for value in payload.values())
            or not payload["orderId"] or payload["window"] not in WINDOWS):
        raise ValueError("Choose a store order, shipping window and source for the promise.")
    order_id, window, shipment_id = (payload[key] for key in ("orderId", "window", "shipmentId"))
    for prior in promises:
        if prior["orderId"] == order_id:
            if prior["shipmentId"] != shipment_id or prior["window"] != window:
                raise PromiseConflict("This order already has a saved promise with different details.")
            return {"promise": prior, "duplicate": True}

    if window == "week":
        raise PromiseConflict("Week only excludes earlier orders. Review this promise with the backlog included.")
    stock = with_receipts(source, receipts)
    physical = plan_with_promises(stock, promises, window)
    order = next((o for o in physical["orders"] if o["id"] == order_id), None)
    if not order:
        raise ValueError("Choose an order in the selected shipping window.")
    if shipment_id:
        if order["ready"]:
            raise PromiseConflict("This order can already be promised from recorded stock.")
        projection = next((lots for s, lots in projected_shipments(shipments, receipts) if s["id"] == shipment_id), None)
        if projection is None:
            raise PromiseConflict("This shipment has no remaining units to support the promise.")
        report = plan_with_promises({**stock, "lots": stock["lots"] + projection}, promises, window)
        order = next(o for o in report["orders"] if o["id"] == order_id)
        if not order["ready"] or not any(p["simulated"] for p in order["picks"]):
            raise PromiseConflict("This order has no complete allocation backed by the selected shipment.")
    elif not order["ready"]:
        raise PromiseConflict("Recorded stock cannot cover every component of this order.")
    return {"promise": commitment(order, window, shipment_id), "duplicate": False}


def changes(report, before):
    covered, gained, lost = [], [], []
    for order in report["orders"]:
        if order["ready"]:
            ref = order_ref(order)
            covered.append(ref)
            if order["id"] not in before:
                gained.append(ref)
        elif order["id"] in before:
            lost.append({**order_ref(order), "shortages": order["shortages"]})
    return {"ready": report["ready"], "covered": covered, "gained": gained, "lost": lost}


def promise_status(stock, receipts, promises, pending):
    _, held = reserve_promises(stock, promises)
    pending_by_id = {s["id"]: (s,lots) for s, lots in pending}
    projections = {}

    def can_cover(shipment_id, lots, order_id):
        if shipment_id not in projections:
            _, possible = reserve_promises({**stock, "lots": stock["lots"] + lots}, promises)
            projections[shipment_id] = possible
        return not projections[shipment_id][order_id]["shortages"]

    statuses = []
    for saved in promises:
        lock = held[saved["orderId"]]
        state, reason = "covered", "Recorded lots cover all components for the promised ship date."
        if lock["shortages"]:
            claims = lock["unmetClaims"]
            lines = {p["lineId"] for p in claims if p["simulated"]}
            observed = [r for r in receipts if r["lineId"] in lines]
            inbound = pending_by_id.get(saved["shipmentId"])
            cutoff = (date.fromisoformat(saved["shipDate"]) + timedelta(days=22)).isoformat()
            if (inbound and not observed and all(p["simulated"] for p in claims)
                    and can_cover(saved["shipmentId"], inbound[1], saved["orderId"])):
                state, reason = "awaiting", "The supporting shipment still needs to be received."
            else:
                state, reason = "atRisk", "Recorded lots are short of eligible units for the promised ship date."
                if observed and all(r["receivedOn"] > saved["shipDate"] for r in observed):
                    reason = "The supporting delivery arrived after the promised ship date."
                elif observed and all(r["expiry"] < cutoff for r in observed):
                    reason = "The received lots have fewer than 22 days of shelf life on the promised ship date."
                elif observed:
                    reason = "The received quantities do not cover all eligible units promised to this store."
                elif inbound and inbound[0]["availableOn"] > saved["shipDate"] and lines:
                    reason = "The remaining shipment is expected after the promised ship date."
        statuses.append({**saved, "status": state, "reason": reason, "shortages": lock["shortages"],
                         "picks": lock["picks"], "alternatives": []})

    missing = [s for s in statuses if s["shortages"]]
    if missing:
        for shipment, lots in sorted(pending, key=lambda pair: (pair[0]["availableOn"], pair[0]["eta"], pair[0]["id"])):
            useful = [s for s in missing if s["shipmentId"] != shipment["id"] and len(s["alternatives"]) < 3
                      and shipment["availableOn"] <= s["shipDate"]]
            if not useful:
                continue
            for status in useful:
                if can_cover(shipment["id"], lots, status["orderId"]):
                    status["alternatives"].append({k: shipment[k] for k in ("id", "supplier", "eta", "availableOn")})
    return statuses


def compare(source, shipments, receipts, promises, window="extended", shipment_id=""):
    if not isinstance(window, str) or window not in WINDOWS or not isinstance(shipment_id, str):
        raise ValueError("Choose a valid shipping window and incoming shipment.")
    stock = with_receipts(source, receipts)
    pending = list(projected_shipments(shipments, receipts))
    original = known_shipment(shipments, receipts, promises, shipment_id) if shipment_id else None
    if not shipment_id and pending:
        shipment_id = rank(source, shipments, receipts, window, promises)["shipments"][0]["id"]
    selected = next(((s, lots) for s, lots in pending if s["id"] == shipment_id), None)
    projected = selected[1] if selected else []
    candidate = {**stock, "lots": stock["lots"] + projected}
    baseline = plan_with_promises(stock, promises, window)
    before = {o["id"] for o in baseline["orders"] if o["ready"]}
    saved_ids = {p["orderId"] for p in promises}
    physical = [o for o in baseline["orders"] if o["ready"] and o["id"] not in saved_ids]
    freeze = list(promises) + [commitment(o, window, "") for o in physical]

    dispatch = plan(candidate, window)
    keep_saved = plan_with_promises(candidate, promises, window) if promises else dispatch
    keep_all = plan_with_promises(candidate, freeze, window)
    conditional = [order_ref(o) for o in keep_saved["orders"]
                   if o["ready"] and o["id"] not in before and o["id"] not in saved_ids
                   and any(p["simulated"] for p in o["picks"])]
    options = [{k: s[k] for k in ("id", "supplier", "eta")} for s, _ in pending]
    if shipment_id and not selected:
        options.append({"id": shipment_id, "supplier": original["supplier"], "eta": original["eta"], "pending": False})
    return {"window": window, "total": baseline["total"], "baselineReady": len(before), "shipmentId": shipment_id,
            "availableOn": selected[0]["availableOn"] if selected else "",
            "assumedExpiry": ASSUMED_EXPIRY,
            "shipments": options,
            "dispatch": changes(dispatch, before), "keepAll": changes(keep_all, before),
            "keepSaved": changes(keep_saved, before), "promises": promise_status(stock, receipts, promises, pending),
            "eligible": {"physical": [order_ref(o) for o in physical], "conditional": conditional}}


def known_shipment(shipments, receipts, promises, shipment_id):
    original = next((s for s in shipments if s["id"] == shipment_id), None)
    if original is not None:
        return original
    if any(r["shipmentId"] == shipment_id for r in receipts) or any(p["shipmentId"] == shipment_id for p in promises):
        return {"id": shipment_id, "supplier": "Recorded shipment", "eta": ""}
    raise ValueError("Choose a shipment in this warehouse.")


def recovery_shipment(shipment):
    lines = [{k: line[k] for k in ("id", "part", "name", "remaining")} for line in shipment["lines"]
             if line["remaining"] > 0 and line["unit"].lower() == "each"]
    return {"id": shipment["id"], "supplier": shipment["supplier"], "availableOn": shipment["availableOn"], "lines": lines}


def allocate_projected(stock, lots, promises, window):
    free, held = reserve_promises({**stock, "lots": stock["lots"] + lots}, promises)
    return plan(free, window, held=held), held


def saved_deficits(held):
    return {(uid, s["part"]): s["qty"] for uid, allocation in held.items() for s in allocation["shortages"]}


def worsened_promises(promises, baseline_deficits, held):
    affected = {uid for (uid, part), qty in saved_deficits(held).items()
                if qty > baseline_deficits.get((uid, part), 0)}
    return [{"id": p["orderId"], "customer": p["customer"], "shipDate": p["shipDate"]}
            for p in promises if p["orderId"] in affected]


def find_order_recovery(source, shipments, receipts, promises, window, shipment_id, order_id):
    """Find an additional open shipment that covers this store while honoring saved promises."""
    if (not all(isinstance(value, str) and value for value in (window, shipment_id, order_id)) or window not in WINDOWS):
        raise ValueError("Choose a shipping window, incoming shipment and store order.")
    original = known_shipment(shipments, receipts, promises, shipment_id)
    stock = with_receipts(source, receipts)
    physical = plan_with_promises(stock, promises, window)
    target = next((row for row in physical["orders"] if row["id"] == order_id), None)
    if target is None:
        raise ValueError("Choose an order in the selected shipping window.")

    pending = {s["id"]: (s, lots) for s, lots in projected_shipments(shipments, receipts)}
    primary, primary_lots = pending.get(shipment_id, ({**original, "availableOn": "", "lines": []}, []))

    def project(extra):
        forecast, held = allocate_projected(stock, primary_lots + extra, promises, window)
        return forecast, saved_deficits(held)

    primary_plan, original_deficits = project([])
    before = {row["id"] for row in primary_plan["orders"] if row["ready"]}
    primary_target = next(row for row in primary_plan["orders"] if row["id"] == order_id)
    result = {"window": window, "order": order_ref(target), "total": physical["total"],
              "stockReady": physical["ready"], "stockCovered": target["ready"],
              "primary": {**recovery_shipment(primary), "pending": bool(primary_lots)},
              "primaryReady": primary_plan["ready"], "primaryCovered": primary_target["ready"],
              "shortages": primary_target["shortages"], "assumedExpiry": ASSUMED_EXPIRY, "options": []}
    if primary_target["ready"]:
        return result

    options = []
    for shipment, lots in pending.values():
        if shipment["id"] == shipment_id or shipment["availableOn"] > target["shipDate"]:
            continue
        combined, deficits = project(lots)
        after = {row["id"] for row in combined["orders"] if row["ready"]}
        if order_id not in after or any(qty > original_deficits.get(key, 0) for key, qty in deficits.items()):
            continue
        gained = [order_ref(row) for row in combined["orders"] if row["ready"] and row["id"] not in before]
        lost = [order_ref(row) for row in combined["orders"] if not row["ready"] and row["id"] in before]
        options.append({**recovery_shipment(shipment), "combinedReady": combined["ready"], "gained": gained, "lost": lost})

    options.sort(key=lambda row: (len(row["lost"]), -row["combinedReady"], row["availableOn"], row["supplier"], row["id"]))
    for option in options[:3]:
        _, lots = pending[option["id"]]
        alone = plan_with_promises({**stock, "lots": stock["lots"] + lots}, promises, window)
        alone_covered = any(row["id"] == order_id and row["ready"] for row in alone["orders"])
        result["options"].append({**option, "aloneReady": alone["ready"], "aloneCovered": alone_covered})
    return result


def delivery_targets(source, shipments, receipts, promises, window, shipment_id, additional_id, order_id):
    """Reduce two inbound trucks to a replayed set of quantities that sustains their full forecast."""
    if (not all(isinstance(value, str) and value for value in (window, shipment_id, additional_id, order_id))
            or window not in WINDOWS or shipment_id == additional_id):
        raise ValueError("Choose a shipping window, two different shipments and a store order.")
    for uid in (shipment_id, additional_id):
        known_shipment(shipments, receipts, promises, uid)
    stock = with_receipts(source, receipts)
    physical = plan_with_promises(stock, promises, window)
    target = next((row for row in physical["orders"] if row["id"] == order_id), None)
    if target is None:
        raise ValueError("Choose an order in the selected shipping window.")

    pending = {s["id"]: (s, lots) for s, lots in projected_shipments(shipments, receipts)}
    lots = []
    lines = []
    for uid in (shipment_id, additional_id):
        if uid not in pending:
            continue
        shipment, remaining_lots = pending[uid]
        lots.extend(remaining_lots)
        for line in recovery_shipment(shipment)["lines"]:
            lines.append({**line, "shipmentId": uid, "supplier": shipment["supplier"], "availableOn": shipment["availableOn"]})

    def replay(quantities):
        projected = [{**lot, "qty": q} for lot, q in zip(lots, quantities) if q > 0]
        return allocate_projected(stock, projected, promises, window)

    full_amounts = [line["remaining"] for line in lines]
    full, full_held = replay(full_amounts)
    goal = {row["id"] for row in full["orders"] if row["ready"]}
    deficits = saved_deficits(full_held)

    def preserves_goal(quantities):
        report, held = replay(quantities)
        return (goal.issubset(row["id"] for row in report["orders"] if row["ready"])
                and all(qty <= deficits.get(key, 0) for key, qty in saved_deficits(held).items()))

    # Saved holdings include eligible partial claims and promises outside this calendar window.
    used = Counter()
    demand = defaultdict(Counter)
    allocations = [r for r in full["orders"] if r["ready"] and r["id"] not in full_held]
    for allocation in [*allocations, *full_held.values()]:
        for pick in allocation["picks"]:
            demand[pick["part"]][allocation["shipDate"]] += pick["qty"]
            if pick["simulated"]:
                used[pick["lineId"]] += pick["qty"]
    amounts = [min(line["remaining"], ceil(used[line["id"]])) for line in lines]
    if not preserves_goal(amounts):
        amounts = full_amounts.copy()

    def lower_bound(index):
        # Any group shipping on or after a date needs this part from lots that could
        # serve at least one of those orders. Including every such lot overestimates
        # other available stock, so this floor never skips a feasible quantity.
        needed = demand[lines[index]["part"]]
        if not needed:
            return 0
        latest = max(needed)
        others = [(lot, lot["qty"]) for lot in stock["lots"]]
        others.extend((lot, qty) for i, (lot, qty) in enumerate(zip(lots, amounts)) if i != index)
        supply = [(lot["expiry"], qty) for lot, qty in others if lot["part"] == lines[index]["part"]
                  and qty > 0 and lot["expiry"] and lot.get("arrival", "") <= latest]
        required = floor = 0
        for day in sorted(needed, reverse=True):
            required += needed[day]
            expiry = (date.fromisoformat(day) + timedelta(days=22)).isoformat()
            floor = max(floor, required - sum(qty for expires, qty in supply if expires >= expiry))
        return ceil(floor)

    # Coverage can drop when more of a line is supplied. Check candidate amounts
    # in increasing order, revisiting earlier lines if another line was reduced.
    changed = True
    while changed:
        changed = False
        for i, previous in enumerate(amounts):
            for q in range(lower_bound(i), previous):
                amounts[i] = q
                if preserves_goal(amounts):
                    changed = True
                    break
            else:
                amounts[i] = previous

    final, final_held = replay(amounts)
    final_ready = {row["id"] for row in final["orders"] if row["ready"]}
    final_deficits = saved_deficits(final_held)
    for i, (line, qty) in enumerate(zip(lines, amounts)):
        one_less_count, lost, affected = None, [], []
        if qty:
            less = amounts.copy()
            less[i] -= 1
            report, held = replay(less)
            one_less_count = report["ready"]
            lost = [order_ref(row) for row in report["orders"] if not row["ready"] and row["id"] in final_ready]
            affected = worsened_promises(promises, final_deficits, held)
        line.update(required=qty, oneLessReady=one_less_count, oneLessLost=lost, oneLessAffectedPromises=affected)
    return {"window": window, "order": order_ref(target), "total": physical["total"],
            "stockReady": physical["ready"], "stockCovered": target["ready"],
            "fullReady": full["ready"], "fullCovered": order_id in goal, "targetReady": final["ready"],
            "targetCovered": order_id in final_ready,
            "assumedExpiry": ASSUMED_EXPIRY, "lines": lines}


def preview_lot_id(source, receipts, promises, exclude=""):
    used = {lot["id"].lower() for lot in source["lots"]}
    used.update(r["lotId"].lower() for r in receipts)
    used.update(pick["lotId"].lower() for p in promises for pick in p["picks"] if pick["lotId"])
    used.add(exclude.lower())
    suffix = 1
    while f"preview-{suffix}" in used:
        suffix += 1
    return f"PREVIEW-{suffix}"


def pallet_context(source, shipments, receipts, promises, payload):
    """Validate the receiving draft and fix the other checklist assumptions for every replay."""
    context_fields = {"primaryId", "additionalId", "orderId"}
    required = (RECEIPT_FIELDS - {"lotId"}) | {"window"}
    if (not isinstance(payload, dict) or not required <= payload.keys()
            or payload.keys() - (required | context_fields | {"lotId"})
            or not isinstance(payload["window"], str) or payload["window"] not in WINDOWS):
        raise ValueError("Choose a shipping window and enter the pallet's receiving details.")
    context = payload.keys() & context_fields
    if context and (context != context_fields
                    or not all(isinstance(payload[key], str) and payload[key] for key in context_fields)
                    or payload["shipmentId"] not in (payload["primaryId"], payload["additionalId"])):
        raise ValueError("Choose a pallet line from one of the two shipments in this order's checklist.")
    window = payload["window"]
    draft = {key: payload[key] for key in RECEIPT_FIELDS if key in payload}
    if draft.get("lotId", "") == "":
        draft["lotId"] = preview_lot_id(source, receipts, promises)
    result = confirm(source, shipments, receipts, draft)
    if result["duplicate"]:
        raise ReceiptConflict("This lot is already recorded. Check its receipt in the register.")
    receipt = result["receipt"]
    order = None
    other_lines = []
    projected = []
    if context:
        checklist = delivery_targets(source, shipments, receipts, promises, window,
                                     payload["primaryId"], payload["additionalId"], payload["orderId"])
        order = checklist["order"]
        stock_ready = checklist["stockReady"]
        # Fix the other lines at their current targets. Filling the selected line's
        # remaining units from a forecast would conceal a short-dated pallet.
        amounts = {}
        for line in checklist["lines"]:
            key = (line["shipmentId"], line["id"])
            if not line["required"] or key == (receipt["shipmentId"], receipt["lineId"]):
                continue
            amounts[key] = line["required"]
            other_lines.append({"shipmentId": line["shipmentId"], "supplier": line["supplier"], "lineId": line["id"],
                                "part": line["part"], "name": line["name"], "qty": line["required"],
                                "availableOn": line["availableOn"]})
        for shipment, lots in projected_shipments(shipments, receipts):
            for lot in lots:
                key = (shipment["id"], lot["lineId"])
                if key in amounts:
                    projected.append({**lot, "qty": amounts[key]})
    else:
        stock_ready = recovery(source, receipts, promises, window)["ready"]

    context = {"window": window, "mode": "checklist" if context else "pallet", "stockReady": stock_ready,
               "order": order, "otherLines": other_lines}
    return receipt, projected, context


def preview_pallet_expiry(source, shipments, receipts, promises, payload):
    """Replay the same offered receipt at its label expiry and the receiving forecast expiry."""
    receipt, projected, context = pallet_context(source, shipments, receipts, promises, payload)
    window, order = context["window"], context["order"]
    offered_stock = with_receipts(source, [*receipts, receipt])
    offered, offered_held = allocate_projected(offered_stock, projected, promises, window)
    if receipt["expiry"] == ASSUMED_EXPIRY:
        reference, reference_held = offered, offered_held
    else:
        reference_stock = with_receipts(source, [*receipts, {**receipt, "expiry": ASSUMED_EXPIRY}])
        reference, reference_held = allocate_projected(reference_stock, projected, promises, window)
    after_receipt = plan_with_promises(offered_stock, promises, window)["ready"] if projected else offered["ready"]
    before = {o["id"] for o in reference["orders"] if o["ready"]}
    impact = changes(offered, before)
    return {**context, "total": offered["total"], "afterReceiptReady": after_receipt,
            "referenceReady": reference["ready"], "offeredReady": offered["ready"], "referenceExpiry": ASSUMED_EXPIRY,
            "expiry": receipt["expiry"], "qty": receipt["qty"], "receivedOn": receipt["receivedOn"], "order": order,
            "referenceCovered": order["id"] in before if order else None,
            "offeredCovered": any(o["id"] == order["id"] for o in impact["covered"]) if order else None,
            "lost": [order_ref(o) for o in impact["lost"]], "gained": impact["gained"],
            "affectedPromises": worsened_promises(promises, saved_deficits(reference_held), offered_held)}


def trace_pack(receipt, later_lot, name, weaker, stronger, *, mark_offers=True):
    """Follow one added unit only when consecutive changes in actual ticket allocations balance."""
    part = receipt["part"]
    before, prior_holds = weaker
    after, new_holds = stronger
    base = {"part": part, "name": name, "status": "unlinked", "reason": "noSinglePath", "steps": []}
    for uid, held in prior_holds.items():
        if any(held[key] != new_holds[uid][key] for key in ("picks", "shortages")):
            return {**base, "reason": "savedHoldsChanged"}

    def lot_source(pick):
        if mark_offers and pick["lotId"] == later_lot:
            return "laterOffer"
        if mark_offers and pick["lotId"] == receipt["lotId"]:
            return "printedOffer"
        return "checklist" if pick["simulated"] else "warehouse"

    def component_snapshot(order):
        lots = {}
        for pick in order["picks"]:
            if pick["part"] == part:
                lot = lots.setdefault(pick["lotId"], {"lotId": pick["lotId"], "expiry": pick["expiry"],
                                                       "qty": 0, "source": lot_source(pick)})
                lot["qty"] += pick["qty"]
        return {"ready": order["ready"], "picks": list(lots.values()),
                "shortages": sum(s["qty"] for s in order["shortages"] if s["part"] == part)}

    def full_ticket(order):
        picks = [{**{k: v for k, v in pick.items() if k != "simulated"}, "source": lot_source(pick)}
                 for pick in order["picks"]]
        return {"lines": order["lines"], "promised": bool(order.get("promised")), "picks": picks}

    carried = later_lot
    steps = []
    # Both replays use the same dispatch queue. Intervening unchanged picks need
    # no inferred handoff. Every link must consume exactly the unit just released.
    for old, new in zip(before["orders"], after["orders"]):
        old_part, new_part = component_snapshot(old), component_snapshot(new)
        delta = Counter({p["lotId"]: p["qty"] for p in new_part["picks"]})
        delta.subtract({p["lotId"]: p["qty"] for p in old_part["picks"]})
        gained, released = +delta, -delta
        if old["ready"] == new["ready"] and not gained and not released:
            continue
        if not carried or not new["ready"] or gained != {carried: 1}:
            return base
        taken = next(p for p in new_part["picks"] if p["lotId"] == carried)
        release = None
        if old["ready"]:
            if list(released.values()) != [1]:
                return base
            carried = next(iter(released))
            release = next(p for p in old_part["picks"] if p["lotId"] == carried)
        else:
            if released or len(old["shortages"]) != 1 or old_part["shortages"] != 1:
                return base
            carried = None
        steps.append({"order": order_ref(new), "before": old_part, "after": new_part,
                      "takes": {**taken, "qty": 1}, "releases": {**release, "qty": 1} if release else None,
                      "ticket": full_ticket(new)})
    if carried is not None:
        return base
    return {**base, "status": "linked", "reason": None, "steps": steps}


def supplier_counteroffer(source, shipments, receipts, promises, payload):
    """Find the smallest later-dated portion that preserves the forecast's orders and saved holdings."""
    if not isinstance(payload, dict):
        raise ValueError("Enter a second expiry later than the printed expiry.")
    later = payload.get("laterExpiry")
    try:
        valid = date.fromisoformat(later).isoformat() == later
    except (TypeError, ValueError):
        valid = False
    if not valid or not isinstance(payload.get("expiry"), str) or later <= payload["expiry"]:
        raise ValueError("Enter a second expiry later than the printed expiry.")
    draft = {key: value for key, value in payload.items() if key != "laterExpiry"}
    receipt, projected, context = pallet_context(source, shipments, receipts, promises, draft)
    window, qty = context["window"], receipt["qty"]
    stock = with_receipts(source, receipts)
    later_lot = preview_lot_id(source, receipts, promises, receipt["lotId"])

    def replay(portions):
        return allocate_projected(with_receipts(stock, portions), projected, promises, window)

    reference, held = replay([{**receipt, "expiry": ASSUMED_EXPIRY}])
    goal = {o["id"] for o in reference["orders"] if o["ready"]}
    deficits = saved_deficits(held)

    def scenario(later_qty):
        portions = []
        if later_qty < qty:
            portions.append({**receipt, "qty": qty - later_qty})
        if later_qty:
            portions.append({**receipt, "lotId": later_lot, "qty": later_qty, "expiry": later})
        board, holds = replay(portions)
        impact = changes(board, goal)
        summary = {"printedQty": qty - later_qty, "laterQty": later_qty, "ready": board["ready"],
                   "lost": [order_ref(o) for o in impact["lost"]], "gained": impact["gained"],
                   "affectedPromises": worsened_promises(promises, deficits, holds)}
        return summary, (board, holds)

    printed, printed_run = scenario(0)
    all_later, later_run = scenario(qty)
    saved_orders = [{"id": p["orderId"], "customer": p["customer"], "shipDate": p["shipDate"]} for p in promises]
    result = {**context, "total": reference["total"], "referenceReady": reference["ready"],
              "referenceExpiry": ASSUMED_EXPIRY, "qty": qty, "receivedOn": receipt["receivedOn"],
              "expiry": receipt["expiry"], "laterExpiry": later, "savedOrders": saved_orders,
              "baselineLotIds": sorted(r["lotId"] for r in receipts if r["shipmentId"] == draft["shipmentId"]
                                       and r["lineId"] == draft["lineId"]),
              "printed": printed, "allLater": all_later, "split": None, "oneFewer": None, "trace": None}
    if not printed["lost"] and not printed["affectedPromises"]:
        return {**result, "status": "alreadyCovered", "split": printed}

    # Both hypothetical lots have identical availability once each has enough units
    # for every possible pick of this part. Skip only that flat interval on large
    # pallets. Outside it, dispatch and saved holds can make coverage nonmonotonic.
    part = receipt["part"]
    needed = sum(pick["qty"] for p in promises for pick in p["picks"] if pick["part"] == part)
    for order in reference["orders"]:
        if order["id"] not in held:
            for line in order["lines"]:
                needed += sum(item["qty"] * line["qty"] for item in source["recipes"][line["product"]]
                              if item["part"] == part)
    demand = ceil(needed)
    intervals = (range(1, min(qty, demand) + 1), range(max(demand + 1, qty - demand + 1), qty + 1))
    previous, previous_run = printed, printed_run
    for interval in intervals:
        for n in interval:
            candidate, candidate_run = (all_later, later_run) if n == qty else scenario(n)
            if not candidate["lost"] and not candidate["affectedPromises"]:
                if previous["laterQty"] != n - 1:
                    previous, previous_run = scenario(n - 1)
                path = trace_pack(receipt, later_lot, source["names"][part], previous_run, candidate_run)
                return {**result, "status": "possible", "split": candidate, "oneFewer": previous, "trace": path}
            previous, previous_run = candidate, candidate_run
    return {**result, "status": "unavailable"}
