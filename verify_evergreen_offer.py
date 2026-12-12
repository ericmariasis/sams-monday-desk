"""Check every recorded early-delivery split with the pinned warehouse data and the release allocator."""
from pathlib import Path
import json
from inspection_impact import pickable_lots
from inspection_iris import B02
from order_recovery import plan_with_promises
from receiving_queue import ASSUMED_EXPIRY, GOLDEN_CALL_SHIPMENT
from recovery_data import source, inbound_shipments

EARLY, LATE = "2026-12-17", "2026-12-18"
TRACK = {"adbe", "1a39", "a302", "7de8"}


def simulate(stock, truck, early):
    incoming = []
    for day, units, idx in [(EARLY, early, 0), (LATE, 430-early, 0), (LATE, 220, 1)]:
        if units == 0:
            continue
        line = truck["lines"][idx]
        split = 0 < early < 430 and not idx
        incoming.append({"id": "projected:" + line["id"] + (":"+day if split else ""),
                         "part": line["part"], "qty": units, "arrival": day,
                         "expiry": ASSUMED_EXPIRY, "projected": True, "shipmentId": truck["id"],
                         "lineId": line["id"]})
    return plan_with_promises({**stock, "lots": stock["lots"] + incoming}, [], "extended")["orders"]


def shortage(order):
    return " · ".join(str(s["qty"])+" × "+s["name"] for s in order["shortages"])


def detail(orders, baseline):
    changes, picks, watch = [], [], {}
    for order in orders:
        ticket = order["id"][-4:]
        previous = baseline[order["id"]]
        if ticket in TRACK:
            watch[ticket] = shortage(order)
        if order["ready"] != previous["ready"]:
            changes.append([ticket, order["customer"], int(order["shipDate"][-2:]),
                            int(order["ready"]), shortage(previous) or shortage(order)])
        for pick in order["picks"]:
            if pick.get("shipmentId") == GOLDEN_CALL_SHIPMENT and pick.get("receivedOn") == EARLY:
                picks.append([ticket, order["customer"], pick["qty"]])
    wins = sum(change[3] for change in changes)
    return dict(gained=wins, lost=len(changes)-wins, ready=sum(o["ready"] for o in orders),
                store=sum(o["ready"] for o in orders if o["customer"]=="Evergreen Grocers"),
                changed=changes, watch=watch, picks=picks)


def verify():
    page = Path(__file__).with_name("demo") / "Golden-Oven.html"
    records = json.loads(page.read_text(encoding="utf8").split("const data=",1)[1].split(";\nconst el=",1)[0])
    stock = source()
    stock["lots"] = pickable_lots(stock["lots"], {B02: 1})
    truck = next(t for t in inbound_shipments() if t["id"] == GOLDEN_CALL_SHIPMENT)
    if [(line["part"], line["qty"]) for line in truck["lines"]] != [("PART001",430), ("PART011",220)]:
        raise ValueError("Shipment lines differ from the recorded exercise.")
    control = {o["id"]: o for o in simulate(stock, truck, 0)}
    if len(control) != 200 or len({k[-4:] for k in control}) != 200 or len(records["index"]) != 431:
        raise ValueError("Ticket count, short IDs or offer count changed.")
    for n in range(431):
        current = detail(simulate(stock, truck, n), control)
        if current != records["plans"][records["index"][n]]:
            raise ValueError(f"The replay differs at {n} early packs.")
    print("Verified 431 splits, 200 orders per split, all four Evergreen tickets, gains, losses and early picks.")


if __name__ == "__main__":
    verify()

