"""Check every recorded early-delivery split with the pinned warehouse data and the release allocator."""
from pathlib import Path
from datetime import date, timedelta
import base64
import hashlib
import json
import re
import zlib
from inspection_impact import pickable_lots
from inspection_iris import B02
from order_recovery import MIN_SHELF_DAYS, plan_with_promises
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


PAGE = Path(__file__).with_name("demo") / "Golden-Oven.html"
# Pin the reviewed layout as well as checking its actual text against the allocations.
PDF_SHA256 = "c7266bd6c91bb937f8d3cd858f6a727cbeb079ee55eabd5c313d30e04b846531"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def page_value(page, name):
    """Each embedded record occupies one JSON line, including the PDF's base64 string."""
    matches = re.findall(r"^const " + name + r"=(.+);$", page, re.MULTILINE)
    require(len(matches) == 1, "Expected one embedded " + name)
    return json.loads(matches[0])


def trace_tickets(stock, orders, keys):
    """Recount eligible gingerbread at the moment each ticket gets a turn."""
    lots = {lot["id"]: lot for lot in stock["lots"] if lot["part"] == "PART004"}
    left = {k: lot["qty"] for k, lot in lots.items()}
    result = {}
    for order in orders:
        ticket = order["id"][-4:]
        ship = order["shipDate"]
        expiry = (date.fromisoformat(ship) + timedelta(days=MIN_SHELF_DAYS)).isoformat()
        picks = [p for p in order["picks"] if p["part"] == "PART004"]
        if ticket in keys:
            available = sum(left[k] for k, lot in lots.items()
                            if lot["expiry"] >= expiry and lot.get("arrival", "") <= ship)
            need = sum(line["qty"] * ingredient["qty"] for line in order["lines"]
                       for ingredient in stock["recipes"][line["product"]] if ingredient["part"] == "PART004")
            result[ticket] = dict(due=ship, customer=order["customer"], ready=order["ready"],
                                  need=need, eligible=available, firstExpiry=expiry,
                                  cookiePicks=[[p["qty"], p["expiry"]] for p in picks],
                                  missing=max(0, need-available), short=shortage(order))
        for pick in picks:
            left[pick["lotId"]] -= pick["qty"]
    return result


def replay():
    """Return independently computed results, without consulting the browser payload."""
    stock = source()
    stock["lots"] = pickable_lots(stock["lots"], {B02: 1})
    truck = next(t for t in inbound_shipments() if t["id"] == GOLDEN_CALL_SHIPMENT)
    if [(line["part"], line["qty"]) for line in truck["lines"]] != [("PART001",430), ("PART011",220)]:
        raise ValueError("Shipment lines differ from the recorded exercise.")
    control = {o["id"]: o for o in simulate(stock, truck, 0)}
    require(len(control) == len({k[-4:] for k in control}) == 200, "Expected 200 unique short ticket IDs")
    plans, coverage, selected = [], [], {}
    for n in range(431):
        orders = simulate(stock, truck, n)
        require(len(orders) == 200 and {o["id"] for o in orders} == control.keys(), f"Ticket set changed at {n}")
        plans.append(detail(orders, control))
        coverage.append({o["id"][-4:] for o in orders if o["ready"]})
        if n in (0, 12, 13, 14, 15, 16, 22):
            selected[n] = orders
    # Preserve every order ready at 12 and add Lakeview. A minimum protects only the Evergreen pair.
    qualifying = [n for n, ids in enumerate(coverage) if coverage[12] | {"7bf2"} <= ids]
    require(qualifying == [14], "14 must be the only offer keeping all 12-pack promises and adding Lakeview")
    fixed = qualifying[0]
    pair = {"adbe", "1a39"}
    minimum = 1 + max(n for n, ids in enumerate(coverage) if not pair <= ids)
    require(fixed == 14 and minimum == 16 and pair <= coverage[12] and not pair <= coverage[13],
            "The fixed, fallback or minimum supplier request changed")
    require(coverage[13]-coverage[12] == {"7bf2", "0e04"} and coverage[12]-coverage[13] == {"1a39", "c3b3"}
            and coverage[14] == coverage[12] | {"7bf2"}, "Ticket switches changed")
    require(coverage[0]-coverage[14] == coverage[0]-coverage[12], "Different Christmas tickets need calls")
    require(coverage[15]-coverage[14] == {"4408", "a534"} and coverage[14]-coverage[15] == {"1a39"}
            and plans[15]["ready"] == 155, "The extra pack must cover two Riverbend tickets and cost Evergreen one")
    require(plans[15]["picks"][:-1] == plans[14]["picks"][:-1]
            and plans[15]["picks"][-1] == ["4408", "Riverbend Pharmacy", 2],
            "The 15-pack pick order changed")
    keys = (coverage[fixed] ^ coverage[0]) | {"c3b3", "4408"}
    traces = {str(n): trace_tickets(stock, orders, keys) for n, orders in selected.items()}
    require(traces["14"]["4408"]["short"] == "1 × Candy Canes (12 ct)"
            and traces["15"]["1a39"]["short"] == "1 × Candy Canes (12 ct)"
            and traces["14"]["a534"]["short"] == "1 × Gingerbread Cookies (10 ct)"
            and traces["15"]["a534"]["due"] == "2026-12-25"
            and traces["15"]["a534"]["eligible"] == 1,
            "The candy cane and gingerbread trade changed")
    return plans, traces


def handoff_rows(plan, tickets):
    """ReportLab draws expiry before quantity even though expiry is the last printed column."""
    rows = []
    for ticket, store, day, gain, reason in plan["changed"]:
        expiry = date.fromisoformat(tickets[ticket]["firstExpiry"])
        units, product = reason.split(" × ")
        item = {"Candy Canes (12 ct)": "candy cane", "Gingerbread Cookies (10 ct)": "gingerbread"}[product]
        qty = f"{units} {item} pack" + ("" if units == "1" else "s") + ("" if gain else " short")
        rows.append([f"Dec {day}", store, ticket, "Ready" if gain else "Short",
                     f"Jan {expiry.day}, {expiry.year}", qty])
    return rows


def validate_rows(lines, rows):
    require(len(rows) == 16 and len(lines) == 6 * len(rows), "Expected 16 handoff rows")
    for i, expected in enumerate(rows):
        require(lines[6*i:6*i+6] == expected, f"Wrong handoff row for {expected[2]}")


def check_pdf(pdf, rows):
    # Decode only this known, single-page ReportLab layout. Reject any other bytes before inflation.
    require(hashlib.sha256(pdf).hexdigest() == PDF_SHA256, "Unexpected supplier PDF or damaged download")
    stream = pdf.split(b"stream\n", 1)[1].split(b"endstream", 1)[0].strip()
    content = zlib.decompress(base64.a85decode(stream, adobe=True))
    lines = [s.decode("ascii") for s in re.findall(rb"Tm \((.*?)\) Tj", content)]
    first = lines.index("MIN. EXPIRY")+1
    validate_rows(lines[first:lines.index("Why the Christmas orders lose cookies")], rows)
    for claim in ("Deliver exactly 14 candy cane packs", "Leave 416 for December 18",
                  "Keep all 220 cashew packs", "Take 12 for Evergreen", "at least 16",
                  "Both cover 153 orders", "154 OF 200 READY", "152 TO 154 READY",
                  "short 12 gingerbread packs"):
        require(any(claim in line for line in lines), "PDF is missing " + claim)


def check_page(page, replayed):
    plans, traces = replayed
    records = page_value(page, "data")
    require(len(records["index"]) == len(plans), "Expected 431 recorded offers")
    for n, current in enumerate(plans):
        i = records["index"][n]
        require(type(i) is int and 0 <= i < len(records["plans"]) and current == records["plans"][i],
                f"The replay differs at {n} early packs.")
    trace = page_value(page, "trace")
    plan = plans[14]
    require(trace["cases"] == traces and trace["changed"] == plan["changed"], "Ticket evidence differs")
    require(sum(qty for _, _, qty in plan["picks"][:6]) == 9 and
            [(k, q) for k, _, q in plan["picks"][6:]] == [("adbe", 2), ("7bf2", 2), ("1a39", 1)],
            "Pick order or early candy cane quantities changed")
    cookie_orders = [traces["14"][k]["cookiePicks"] for k, _, _, gain, _ in plan["changed"]
                     if gain and traces["14"][k]["cookiePicks"]]
    require(len(cookie_orders) == 6 and sum(q for picks in cookie_orders for q, _ in picks) == 16,
            "Earlier orders consumed different gingerbread quantities")
    lost = [r for r in plan["changed"] if not r[3]]
    require((plans[0]["ready"], plans[12]["ready"], plans[13]["ready"], plan["ready"], plan["store"])
            == (152, 153, 153, 154, 11), "Readiness totals changed")
    require(plan["gained"] == 9 and len(lost) == 7 and len({r[1] for r in lost}) == 6
            and sum(traces["14"][r[0]]["missing"] for r in lost) == 12, "Shortage summary changed")
    require(re.findall(r"<blockquote>(.*?)</blockquote>", page, re.S) == [
        "“Can you get exactly 14 candy cane packs here before the December 17 picks? "
        "Leave the other 416 and all 220 cashew packs on the December 18 truck.”"
    ], "Incorrect supplier request")
    for claim in ("430 candy cane packs</b>", "418 on Dec 18", "417 on Dec 18",
                  "Six earlier tickets take nine packs.", "First six · 9", "16</b>cookie packs picked",
                  "Ask for exactly 14 packs.", "153 → 154 ready", "At 15, Riverbend <code>4408</code>",
                  "Would you take 15?", "Keep 14</button>", "Take 15</button>",
                  "Riverbend’s Christmas Day order <code>a534</code>",
                  "152 → 154 ready", "Take 12 to protect both Evergreen orders",
                  "at least 16</strong>", "Nine orders gain stock. Seven Christmas orders",
                  "ask for at least 16 to protect both Evergreen orders. At 15, Riverbend 4408",
                  "ask for exactly 14 candy cane packs. Leave 416", "152 to 154 ready. Nine orders become ready.",
                  "12 gingerbread packs</b> across seven orders", "Ask for 14 early packs",
                  "Leave 416 and all 220 cashew packs for December 18", "153 ready both ways",
                  "Seven at six stores lack 12 gingerbread packs", "154 of 200 ready, including 11 of 19"):
        require(claim in page, "Missing or incorrect decision text: " + claim)
    rows = handoff_rows(plan, traces["14"])
    check_pdf(base64.b64decode(page_value(page, "pdf"), validate=True), rows)


def verify():
    check_page(PAGE.read_text(encoding="utf8"), replay())
    print("Verified 431 splits, 200 orders per split, the supplier request and 16 handoff rows, "
          "including seven shortages and their minimum expiry dates.")


if __name__ == "__main__":
    verify()

