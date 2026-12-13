"""Read-only shelf-life recheck. All three plans share one captured order book."""
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
import json

from inspection_iris import B01, B02
from order_recovery import AS_OF, MIN_SHELF_DAYS, WINDOWS, plan, reserve_promises
from receiving_queue import with_receipts

MONDAY = "2026-12-14"


def _picks(row):
    return sorted((p["lotId"], p["qty"]) for p in row["picks"])


def _run(stock, promises, earliest):
    # Revalidate reserved lots on the simulated shipping day, keeping the original
    # promise priority. Never mutate the shared order book or the module-wide date.
    dated = [{**p, "shipDate": max(earliest, p["shipDate"])} for p in promises]
    remaining, reserved = reserve_promises(stock, dated)
    # The shared planner sorts by ship day, original commitment, then ID. For
    # overdue orders with the same new dispatch day, preserve the latter two
    # fields together as a local sort key. No projected key leaves this function.
    if earliest == AS_OF:
        report = plan(remaining, "extended", held=reserved)
    else:
        schedule, claims = [], {}
        for order in remaining["orders"]:
            due, uid = order["committed"], order["id"]
            if not due:
                continue
            key = (due, uid)
            schedule.append({**order, "committed": max(due, earliest), "id": key})
            if uid in reserved:
                claims[key] = reserved[uid]
        report = plan({**remaining, "orders": schedule}, "extended", held=claims)
        for row in report["orders"]:
            row["committed"], row["id"] = row["id"]
    return {"stock": remaining["lots"], "ready": report["ready"],
            "orders": {o["id"]: o for o in report["orders"]}}


def _balance(run, target, part):
    """Reconcile eligible stock at this queue position, after promise reservations."""
    ticket = run["orders"][target]
    day = ticket["shipDate"]
    cutoff = (date.fromisoformat(day) + timedelta(days=MIN_SHELF_DAYS)).isoformat()
    lots = {lot["id"]: lot["qty"] for lot in run["stock"]
            if lot["part"] == part and lot["expiry"] >= cutoff and lot.get("arrival", "") <= day}
    consumed = []
    for uid, other in run["orders"].items():
        if uid == target:
            break
        if other.get("promised"):
            continue  # Already deducted by reserve_promises, including partial reservations.
        qty = sum(p["qty"] for p in other["picks"] if p["lotId"] in lots)
        if qty:
            consumed.append({"id": uid, "qty": qty})
    return {"stock": sum(lots.values()), "used": consumed,
            "left": sum(lots.values()) - sum(row["qty"] for row in consumed)}


def _trace(before, after, ticket):
    traces = []
    if ticket.get("promised"):
        return traces  # An exact-lot claim is distinct from an open-stock shortage.
    for missing in ticket["shortages"]:
        uid, part = ticket["id"], missing["part"]
        left = _balance(before, uid, part)
        right = _balance(after, uid, part)
        quantities = {r["id"]: r["qty"] for r in left["used"]}
        diff = []
        for row in right["used"]:
            change = row["qty"] - quantities.pop(row["id"], 0)
            if change:
                diff.append({"id": row["id"], "change": change})
        diff.extend({"id": k, "change": -q} for k, q in quantities.items())
        traces.append({"name": missing["name"], "beforeStock": left["stock"],
                       "afterStock": right["stock"], "beforeLeft": left["left"],
                       "afterLeft": right["left"], "need": right["left"] + missing["qty"],
                       "changes": diff})
    return traces


def _side(row):
    return {"day": row["shipDate"], "ready": row["ready"], "missing": row["shortages"],
            "picks": [{"part": p["part"], "name": p["name"], "lot": p["lotId"],
                       "bin": {B01: "B01", B02: "B02"}.get(p["lotId"]),
                       "expires": p["expiry"], "qty": p["qty"]} for p in row["picks"]]}


def _outcome(before, after):
    if before["ready"] == after["ready"]:
        return ""
    return "gained" if after["ready"] else "lost"


def compare(source, receipts=(), promises=(), *, counted=False):
    """Input already excludes actual holds. Never assume a crew count or add stock."""
    stock = with_receipts(source, receipts)
    friday = _run(stock, promises, AS_OF)
    monday = _run(stock, promises, MONDAY)
    previous = None
    if counted:
        # Only B02 changes. All other holds, receipts and commitments stay in effect.
        prior = {**stock, "lots": [lot for lot in stock["lots"] if lot["id"] != B02]}
        previous = _run(prior, promises, MONDAY)
    tickets = []
    shortages = Counter()
    for uid, new in monday["orders"].items():
        old = friday["orders"][uid]
        shortages.update({gap["name"] for gap in old["shortages"]})
        limit = date.fromisoformat(new["shipDate"]) + timedelta(days=MIN_SHELF_DAYS)
        risk = [p["lotId"] for p in old["picks"] if date.fromisoformat(p["expiry"]) < limit]
        row = {"id": uid, "store": new["customer"], "lines": new["lines"],
               "committed": new["committed"], "promised": new.get("promised", False),
               "friday": _side(old), "monday": _side(new), "atRisk": risk,
               "changed": _picks(new) != _picks(old), "dateResult": _outcome(old, new)}
        if row["dateResult"] == "lost":
            row["dateTrace"] = _trace(friday, monday, new)
        if previous:
            prior = previous["orders"][uid]
            row["countResult"] = _outcome(prior, new)
            if row["countResult"] or _picks(prior) != _picks(new) or prior["shortages"] != new["shortages"]:
                row["held"] = _side(prior)
            if row["countResult"] == "lost":
                row["countTrace"] = _trace(previous, monday, new)
        tickets.append(row)
    return {"snapshot": AS_OF, "monday": MONDAY, "through": WINDOWS["extended"][1],
            "minimum": MIN_SHELF_DAYS, "total": len(tickets), "fridayReady": friday["ready"],
            "mondayReady": monday["ready"], "heldReady": previous["ready"] if previous else None,
            "risk": sum(bool(t["atRisk"]) for t in tickets),
            "changed": sum(t["changed"] for t in tickets),
            "shortages": [{"name": n, "orders": q} for n, q in shortages.most_common()],
            "tickets": tickets}


def _match_dispatch(ticket, entries):
    """A planning shortage says nothing about a truck. Reconcile actual basket quantities."""
    if not entries:
        return {"status": "empty", "lines": []}
    ordered, shipped = Counter(), Counter()
    for line in ticket["lines"]:
        ordered[line["product"]] += line["qty"]
    bad = False
    for line in entries:
        amount = Decimal(line["quantity"])
        if (line["unit"].strip().upper() != "EACH" or not amount.is_finite()
                or amount <= 0 or amount != int(amount) or not line["matched"]):
            bad = True
        else:
            shipped[line["product"]] += int(amount)
    status = "full" if shipped == ordered else "partial"
    if bad or shipped - ordered:
        status = "unreconciled"
    return {"status": status, "lines": entries}


def _add_dispatch(tickets, execute, warehouse):
    """One read for the open order book. Ignore shipments from other sites and practice copies."""
    by_id = {ticket["id"]: [] for ticket in tickets}
    try:
        rows = execute("""
            SELECT ln.salesOrderId, ol.salesOrderId, ln.salesOrderLineNumber, ol.lineNumber,
                   ln.productId, ol.productId, s.uid, s.actualShipDate,
                   ln.quantityShipped, ln.unitOfMeasure
            FROM SC_Data.SalesShipmentLine ln
            JOIN SC_Data.SalesShipment s ON s.uid = ln.salesShipmentId
            LEFT JOIN SC_Data.SalesOrderLine ol ON ol.uid = ln.salesOrderLineId
            WHERE s.originLocationId = ? AND s.actualShipDate IS NOT NULL
              AND s.cancelledDateTime IS NULL AND UPPER(s.status) IN ('SHIPPED','DELIVERED')
              AND ln.quantityShipped > 0
            ORDER BY s.actualShipDate, s.uid, ln.lineNumber, ln.uid
        """, warehouse)
        for direct, linked, number, linked_number, product, linked_product, shipment, when, qty, unit in rows:
            uid = direct or linked
            if uid not in by_id:
                continue
            matched = not linked or (uid == linked and product == linked_product
                                     and (number in (None, "") or str(number) == str(linked_number)))
            by_id[uid].append({"shipment": shipment, "date": str(when)[:10], "product": product,
                               "quantity": str(qty), "unit": unit or "", "matched": matched})
        records = {t["id"]: _match_dispatch(t, by_id[t["id"]]) for t in tickets}
    except Exception:
        # A failed or interrupted read is never proof of an empty dispatch record.
        records = {uid: {"status": "unavailable"} for uid in by_id}
    for ticket in tickets:
        ticket["dispatch"] = records[ticket["id"]]


def from_iris(issue_uid, snapshot):
    """Called with the issue lock and the shared receiving lock held by InspectionAPI."""
    import iris
    from inspection_iris import _issue_record
    from receiving_iris import holdings, saved_promises, WAREHOUSE
    issue = _issue_record(issue_uid)
    if not issue:
        return ""
    uid, status = issue
    source, receipts = holdings(snapshot)
    decision = next(iter(iris.sql.exec("""
        SELECT decision, activeCrewReport, countedHoldUnits, reviewRequired
        FROM Holiday.InspectionDecision WHERE issueUid=? AND lotId=?""", uid, B02)), None)
    state = "pending"
    if decision:
        choice, active, held, review = decision
        state = choice
        if choice == "hold" and not int(review or 0) and held not in (None, "") and active == "counted":
            history = {r: int(n) for r, n in iris.sql.exec("""
                SELECT reportId, heldUnits FROM Holiday.InspectionReportEvent
                WHERE issueUid=? AND lotId=? ORDER BY ID""", uid, B02)}
            if history.get("counted") == int(held) and history.get("precaution", 0) > int(held):
                state = "counted"
    result = compare(source, receipts, saved_promises(), counted=state == "counted")
    _add_dispatch(result["tickets"], iris.sql.exec, WAREHOUSE)
    result.update(issueUid=uid, b02=state, issueOpen=status == "open")
    return json.dumps(result, separators=(",", ":"))

