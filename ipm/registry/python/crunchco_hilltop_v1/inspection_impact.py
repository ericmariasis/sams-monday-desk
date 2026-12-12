"""Compare the same order book with and without the holds from one inspection."""

from collections.abc import Mapping

from .order_recovery import WINDOWS, plan_with_promises
from .receiving_queue import with_receipts


CORNER_ORDER = "953db1af-53fc-4d23-820d-e4f49c054027"
BARK = "PART002"
INSPECTION_ORDERS = (
    "3760cbee-dbec-426d-b4cf-cfc5b3079987",  # Hilltop General Store, December 19
    "5ee33ea8-8903-4e61-adf3-0bf496fd4991",  # Riverbend Pharmacy, December 19
)


def combine_holds(*holds_by_issue):
    """Accumulate separate counted holds. A full-lot hold from any issue takes precedence."""
    result = {}
    for holds in holds_by_issue:
        # The original whole-lot callers pass a collection of lot IDs.
        if isinstance(holds, str):
            raise ValueError("Pass a collection of lot IDs or an issue hold mapping.")
        entries = holds.items() if isinstance(holds, Mapping) else ((lot, None) for lot in holds)
        for lot, count in entries:
            if not isinstance(lot, str) or not lot:
                raise ValueError("A hold needs a lot ID.")
            if count is not None and (type(count) is not int or count < 1):
                raise ValueError("A counted hold needs a positive whole number of units.")
            if count is None or (lot in result and result[lot] is None):
                result[lot] = None
            else:
                result[lot] = result.get(lot, 0) + count
    return result


def pickable_lots(lots, holds):
    """Return a picking view. Held units stay in physical stock and cannot be reserved."""
    available = []
    for lot in lots:
        count = holds.get(lot["id"], 0)
        if count is None:
            continue
        if count == 0:
            available.append(lot)
        elif count < lot["qty"]:
            available.append({**lot, "qty": lot["qty"] - count})
        # Independent holds covering the entire quantity leave zero pickable units.
    return available


def build_impact(source, receipts, promises, issue_holds, other_holds, *, prior_issue_holds=None):
    """All inputs are read-only. Both plans keep all other issues' holds in effect."""
    stock = with_receipts(source, receipts)
    original_orders = stock["orders"]
    corner = next(o for o in original_orders if o["id"] == CORNER_ORDER)
    req = corner["requested"]
    projected_orders = [{**o, "committed": req} if o["id"] == CORNER_ORDER else o for o in original_orders]
    # In the requested-date example, recheck any exact lot promises on the modeled day as well.
    projected_promises = [{**p, "shipDate": req} if p["orderId"] == CORNER_ORDER else p for p in promises]

    def run(holds, orders, commitments):
        usable = pickable_lots(stock["lots"], holds)
        return plan_with_promises({**stock, "lots": usable, "orders": orders}, commitments, "extended")

    other = combine_holds(other_holds)
    active = combine_holds(other, issue_holds)
    before = run(other, original_orders, promises)
    after = before if active == other else run(active, original_orders, promises)
    before_projection = run(other, projected_orders, projected_promises)
    after_projection = before_projection if active == other else run(active, projected_orders, projected_promises)

    def ticket(old, new, view="changes"):
        # Compare allocated quantities, and keep only the changed assignments on ordinary tickets.
        # Include the bark assignment even if unchanged on the featured order.
        def assignments(order):
            result = {}
            for p in order["picks"]:
                key = (p["part"], p["lotId"])
                if key in result:
                    result[key]["qty"] += p["qty"]
                else:
                    result[key] = {k: p[k] for k in ("part", "lotId", "expiry", "qty", "name")}
            return result
        left, right = assignments(old), assignments(new)
        changes = {key for key in left.keys() | right.keys() if left.get(key) != right.get(key)}
        if view == "changes" and not changes and old["ready"] == new["ready"]:
            return None
        def side(order, picks):
            return {"ready": order["ready"], "shortages": order["shortages"],
                    "picks": [p for key, p in picks.items() if view == "full"
                              or (key[0] == BARK if view == "corner" else key in changes)]}
        return {"orderId": new["id"], "customer": new["customer"], "shipDate": new["shipDate"],
                "committed": corner["committed"] if view == "corner" else new["committed"], "requested": new["requested"],
                "lines": new["lines"], "before": side(old, left), "after": side(new, right)}

    old_by_id = {o["id"]: o for o in before["orders"]}
    new_by_id = {o["id"]: o for o in after["orders"]}
    changes = [t for o in after["orders"] if (t := ticket(old_by_id[o["id"]], o)) is not None]
    def featured(plan):
        return next(o for o in plan["orders"] if o["id"] == CORNER_ORDER)
    result = {"through": WINDOWS["extended"][1], "total": after["total"],
            "beforeReady": before["ready"], "afterReady": after["ready"], "changedCount": len(changes),
            "changes": changes, "spotlight": ticket(featured(before_projection), featured(after_projection), "corner"),
            "inspectionTickets": [ticket(old_by_id[uid], new_by_id[uid], "full")
                                  for uid in INSPECTION_ORDERS if uid in old_by_id and uid in new_by_id]}
    if prior_issue_holds is not None:
        # Replan the saved precautionary hold with the same stock, orders and other holds.
        prior = run(combine_holds(other, prior_issue_holds), original_orders, promises)
        prior_by_id = {o["id"]: o for o in prior["orders"]}
        gained = [ticket(prior_by_id[o["id"]], o, "full") for o in after["orders"]
                  if o["ready"] and not prior_by_id[o["id"]]["ready"]]
        result["releaseComparison"] = {
            "beforeReady": prior["ready"], "afterReady": after["ready"], "total": after["total"],
            "lostReady": sum(o["ready"] and not new_by_id[o["id"]]["ready"] for o in prior["orders"]),
            "tickets": gained,
        }
    return result
