"""Check the inspection report against the separate operational shipping-board endpoint in disposable IRIS."""

from urllib.request import ProxyHandler, build_opener

from verify_inspection_handoff import B01, B02, clear_test_rows, read_sheet, save_lot_decision, stock_and_shipments, stored
from verify_rest import RECOVERY_ROUTE, check_json


def verify_ticket_impact(sco, origin, issue):
    """Drive both lot labels on a clean issue, compare actual shipping plans, then restore pending."""
    root = "/csp/holiday/warehouse/inspections/" + issue
    sheet = root + "/lots"
    client = build_opener(ProxyHandler({}))
    read_sheet(origin, sheet, issue, ("pending", "pending"))
    if stored(sco, issue):
        raise RuntimeError("Ticket impact check requires a fresh issue.")
    fact = stock_and_shipments(sco)

    def board():
        data = check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"total": 200}, log_body=False)
        return {o["id"]: o for o in data["orders"]}

    def assignments(order):
        return sorted((p["part"], p["lotId"], p["qty"], p["expiry"]) for p in order["picks"])

    original = board()
    corner = "953db1af-53fc-4d23-820d-e4f49c054027"
    source_order = original[corner]
    if (source_order["customer"], source_order["shipDate"], source_order["requested"]) != (
            "Corner Pantry", "2026-12-13", "2026-12-14"):
        raise RuntimeError("The source Corner Pantry order must distinguish commitment from requested day.")

    def check(expected_ready, count, expected_bark):
        expected_rows = stored(sco, issue)
        data = check_json(client, origin, root + "/ticket-impact", 200, {
            "issueUid": issue, "beforeReady": 92, "afterReady": expected_ready, "total": 200,
            "changedCount": count, "through": "2026-12-28"}, log_body=False)
        actual = board()
        changed = {i for i, o in actual.items() if o["ready"] != original[i]["ready"]
                   or assignments(o) != assignments(original[i])}
        reported = {t["orderId"]: t for t in data["changes"]}
        if (set(reported) != changed or len(data["changes"]) != len(changed)
                or sum(o["ready"] for o in actual.values()) != expected_ready):
            raise RuntimeError("Ticket IDs or readiness disagree with the separately fetched shipping board.")
        for order_id in changed:
            ticket = reported[order_id]
            old, new = original[order_id], actual[order_id]
            if ticket["shipDate"] != new["shipDate"] or ticket["lines"] != new["lines"]:
                raise RuntimeError("Reported changed ticket has the wrong date or order lines.")
            old_picks, new_picks = set(assignments(old)), set(assignments(new))
            for side, src, diff in (("before", old, old_picks-new_picks), ("after", new, new_picks-old_picks)):
                record = ticket[side]
                if (record["ready"] != src["ready"] or set(assignments(record)) != diff
                        or record["shortages"] != src["shortages"]):
                    raise RuntimeError("Reported changed lot, units, readiness or shortage disagrees with the board.")
        featured = data["spotlight"]
        if (featured["orderId"] != corner or featured["shipDate"] != source_order["requested"]
                or featured["committed"] != source_order["shipDate"] or featured["requested"] != source_order["requested"]
                or featured["lines"] != source_order["lines"] or len(featured["lines"]) != 2):
            raise RuntimeError("The requested-day projection is mislabeled or does not use the complete source order.")
        dates = {B01: "2027-01-09", B02: "2027-01-27"}
        for side, lot in (("before", B01), ("after", expected_bark)):
            record = featured[side]
            wanted = [] if not lot else [("PART002", lot, 1, dates[lot])]
            short = [(s["part"], s["qty"]) for s in record["shortages"]]
            if (assignments(record) != wanted or record["ready"] != bool(lot)
                    or short != ([] if lot else [("PART002", 1)])):
                raise RuntimeError("Requested-day bark pick, missing units or entire-order outcome was incorrect.")
        if stored(sco, issue) != expected_rows:
            raise RuntimeError("Reading the comparison changed a saved inspection decision.")
        print(f"Verified ticket impact on IRIS: {count} changed committed-date tickets, {expected_ready}/200 ready. "
              f"Corner Pantry Dec 14 requested-day projection: {expected_bark or 'one bark short'}.", flush=True)

    def mark(lot, decision):
        save_lot_decision(origin, sheet, lot, decision)

    try:
        check(92, 0, B01)
        mark(B01, "hold")
        check(92, 20, B02)
        mark(B02, "hold")
        check(83, 66, None)
        mark(B01, "can_ship")
        check(82, 14, B01)
        if stock_and_shipments(sco) != fact:
            raise RuntimeError("Ticket comparisons changed the physical stock or outbound shipment count.")
    finally:
        clear_test_rows(sco, issue)
    read_sheet(origin, sheet, issue, ("pending", "pending"))
    print("Verified all four inspection states against the operational board's actual changed ticket IDs, "
          "pick quantities, expiry dates, shortages and readiness. Restored the original inspection.", flush=True)
