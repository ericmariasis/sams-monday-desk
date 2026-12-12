"""Plan complete customer orders against a fresh copy of the December 11 stock."""

from collections import defaultdict
from datetime import date, timedelta


AS_OF = "2026-12-11"
RECEIPT_DATE = "2026-12-15"
MIN_SHELF_DAYS = 22
WINDOWS = {"week": ("2026-12-14", "2026-12-20"), "extended": ("", "2026-12-28")}


def lot_pick(lot, name, qty):
    pick = {"part": lot["part"], "name": name, "lotId": lot["id"], "expiry": lot["expiry"],
            "qty": qty, "simulated": bool(lot.get("projected"))}
    if "shipmentId" in lot:
        pick.update(shipmentId=lot["shipmentId"], lineId=lot["lineId"], receivedOn=lot["arrival"])
    return pick


def reserve_promises(source, promises):
    """Hold eligible exact lots first, then use qualifying deliveries for outstanding claims.

    All saved promises participate, including orders outside the visible date filter.
    Within each pass, the first saved promise has first claim on a contested quantity.
    Partial physical holds stay allocated while the rest of the order awaits stock.
    """
    lots = {lot["id"]: dict(lot) for lot in source["lots"]}
    deliveries = sorted((lot for lot in lots.values() if "shipmentId" in lot),
                        key=lambda lot: (lot["expiry"], lot["id"]))
    held = {}
    pending = []
    for promise in promises:
        order_id = promise["orderId"]
        state = {"shipDate": promise["shipDate"], "picks": [], "shortages": [], "unmetClaims": []}
        held[order_id] = state
        cutoff = (date.fromisoformat(promise["shipDate"]) + timedelta(days=MIN_SHELF_DAYS)).isoformat()
        for claim in promise["picks"]:
            need = claim["qty"]
            lot = lots.get(claim["lotId"])
            if (not claim["simulated"] and lot and lot["part"] == claim["part"]
                    and lot["expiry"] >= cutoff and lot.get("arrival", "") <= promise["shipDate"]):
                take = min(need, max(0, lot["qty"]))
                if take:
                    state["picks"].append(lot_pick(lot, claim["name"], take))
                    lot["qty"] -= take
                    need -= take
            if need:
                pending.append((state, cutoff, claim, need))

    for state, cutoff, claim, need in pending:
        candidates = [lot for lot in deliveries if lot["part"] == claim["part"] and lot["qty"] > 0
                      and lot["expiry"] >= cutoff and lot["arrival"] <= state["shipDate"]]
        # Physical receipts precede forecasts; prefer the line Sam actually called.
        candidates.sort(key=lambda lot: (bool(lot.get("projected")), lot["lineId"] != claim.get("lineId")))
        for lot in candidates:
            take = min(need, lot["qty"])
            state["picks"].append(lot_pick(lot, claim["name"], take))
            lot["qty"] -= take
            need -= take
            if not need:
                break
        if need:
            state["unmetClaims"].append(claim)
            prior = next((s for s in state["shortages"] if s["part"] == claim["part"]), None)
            if prior:
                prior["qty"] += need
            else:
                state["shortages"].append({"part": claim["part"], "name": claim["name"], "qty": need})
    return {**source, "lots": list(lots.values())}, held


def plan_with_promises(source, promises, window="week", packs=0, protect="", earlier=""):
    if not promises:
        return plan(source, window, packs, protect, earlier)
    stock, held = reserve_promises(source, promises)
    return plan(stock, window, packs, protect, earlier, held=held)


def plan(source, window="week", packs=0, protect="", earlier="", *, held=None):
    """Allocate eligible lots once per scenario. Overdue dispatches start at the snapshot date.

    The optional protected order picks first. Remaining orders pick by effective ship date,
    original committed date, and order ID. A moved order uses its customer's requested date.
    Simulated packs are assumed eligible through this window and available from December 15.
    """
    if not isinstance(window, str) or window not in WINDOWS:
        raise ValueError("Unknown planning window.")
    if isinstance(packs, str) and packs.isascii() and packs.isdecimal() and len(packs) <= 2:
        value = int(packs)
        if str(value) == packs:
            packs = value
    if type(packs) is not int or not 0 <= packs <= 90:
        raise ValueError("Enter a whole number of hypothetical packs from 0 to 90.")
    start, end = WINDOWS[window]
    cohort = {order["id"]: order for order in source["orders"]
              if order["committed"] and start <= order["committed"] <= end}
    for chosen in (protect, earlier):
        if not isinstance(chosen, str) or (chosen and chosen not in cohort):
            raise ValueError("Select an order in the planning window.")
    if earlier and not AS_OF <= cohort[earlier]["requested"] < cohort[earlier]["committed"]:
        raise ValueError("Choose an order with a requested ship date before commitment and on or after December 11.")
    held = held or {}
    if earlier in held:
        raise ValueError("This order has a saved ship date.")

    def ship_date(order):
        return order["requested"] if order["id"] == earlier else max(AS_OF, order["committed"])

    queue = sorted(cohort.values(), key=lambda o: (o["id"] != protect, ship_date(o), o["committed"], o["id"]))
    lots_by_part = defaultdict(list)
    available = {}
    for lot in source["lots"]:
        if lot["qty"] > 0 and lot["expiry"]:
            lots_by_part[lot["part"]].append(lot)
            available[lot["id"]] = lot["qty"]
    for lots in lots_by_part.values():
        lots.sort(key=lambda lot: (lot["expiry"], lot["id"]))

    simulated_left = packs
    reports = []
    names = source["names"]
    for order in queue:
        dispatch = ship_date(order)
        first_expiry = (date.fromisoformat(dispatch) + timedelta(days=MIN_SHELF_DAYS)).isoformat()
        needs = defaultdict(int)
        lines = []
        for line in order["lines"]:
            product = line["product"]
            lines.append({"product": product, "name": names[product], "qty": line["qty"]})
            for ingredient in source["recipes"][product]:
                needs[ingredient["part"]] += line["qty"] * ingredient["qty"]

        if order["id"] in held:
            record = held[order["id"]]
            ready = not record["shortages"]
            reports.append({"id": order["id"], "customer": order["customer"], "requested": order["requested"],
                            "committed": order["committed"], "shipDate": record["shipDate"], "ready": ready,
                            "lines": lines, "shortages": record["shortages"], "picks": record["picks"] if ready else [],
                            "promised": True})
            continue

        picks = []
        shortages = []
        for part, needed in sorted(needs.items()):
            for lot in lots_by_part[part]:
                if lot.get("arrival", "") > dispatch or lot["expiry"] < first_expiry or available[lot["id"]] <= 0:
                    continue
                qty = min(needed, available[lot["id"]])
                picks.append(lot_pick(lot, names[part], qty))
                needed -= qty
                if needed == 0:
                    break
            if needed > 0 and part == "PART001" and dispatch >= RECEIPT_DATE and simulated_left:
                qty = min(needed, simulated_left)
                picks.append({"part": part, "name": names[part], "lotId": "", "expiry": "",
                              "qty": qty, "simulated": True})
                needed -= qty
            if needed > 0:
                shortages.append({"part": part, "name": names[part], "qty": needed})

        if shortages:
            picks = []
        else:
            for pick in picks:
                if not pick["lotId"]:
                    simulated_left -= pick["qty"]
                else:
                    available[pick["lotId"]] -= pick["qty"]
        reports.append({"id": order["id"], "customer": order["customer"], "requested": order["requested"],
                        "committed": order["committed"], "shipDate": dispatch, "ready": not shortages,
                        "lines": lines, "shortages": shortages, "picks": picks})
    return {"window": window, "packs": packs, "protect": protect, "earlier": earlier,
            "total": len(reports), "ready": sum(order["ready"] for order in reports), "orders": reports}


if __name__ == "__main__":
    import argparse
    import json

    from recovery_data import source

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window", choices=WINDOWS, default="week")
    parser.add_argument("--packs", default=0, help="Eligible candy-cane packs received on December 15 (0–90)")
    parser.add_argument("--protect", default="", help="Give this order the first pick")
    parser.add_argument("--earlier", default="", help="Use this order's earlier requested ship date")
    options = parser.parse_args()
    try:
        report = plan(source(), **vars(options))
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
