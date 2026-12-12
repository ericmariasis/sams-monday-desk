"""Read a private reader-review desk and check the orders that became short after its B02 hold."""

import argparse
import json
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from uuid import UUID

from order_recovery import plan
from recovery_data import source
from verify_inspection_handoff import B02, expect_sheet


FIRST_CALLS = {
    "3760cbee-dbec-426d-b4cf-cfc5b3079987": "Hilltop General Store",
    "5ee33ea8-8903-4e61-adf3-0bf496fd4991": "Riverbend Pharmacy",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def picks(record):
    result = Counter()
    for p in record["picks"]:
        result[p["part"], p["lotId"], p["expiry"]] += p["qty"]
    return result


def shortages(record):
    return sorted((s["part"], s["name"], s["qty"]) for s in record["shortages"])


def reconcile(before, board, impact):
    """Compare original snapshot allocations and live shipping-board rows by exact order ID."""
    prior = {r["id"]: r for r in before["orders"]}
    now = {r["id"]: r for r in board["orders"]}
    rows = {r["orderId"]: r for r in impact["changes"]}
    require(prior.keys() == now.keys() and len(prior) == len(before["orders"]) == len(board["orders"]) == 200,
            "The reader fixture must contain the same 200 distinct dated orders on both boards.")
    require((impact["beforeReady"], impact["afterReady"]) ==
            (sum(r["ready"] for r in prior.values()), sum(r["ready"] for r in now.values())) == (92, 82),
            "Warehouse ready counts disagree with the two boards.")
    changed = {i for i, r in now.items() if r["ready"] != prior[i]["ready"] or picks(r) != picks(prior[i])}
    require(changed == rows.keys() and len(changed) == len(impact["changes"]) == impact["changedCount"] == 14,
            "Inspection ticket changes disagree with the two boards.")
    call_ids = {i for i, r in now.items() if prior[i]["ready"] and not r["ready"]}
    require({i for i, t in rows.items() if t["before"]["ready"] and not t["after"]["ready"]} == call_ids
            and len(call_ids) == 10, "The list must contain exactly the ten tickets that became short.")
    for i in changed:
        t, old, new = rows[i], prior[i], now[i]
        require((t["customer"], t["shipDate"], t["lines"]) == (new["customer"], new["shipDate"], new["lines"]),
                f"Wrong customer, ship day or order lines on {i}.")
        left, right = picks(old), picks(new)
        keys = {k for k in left.keys() | right.keys() if left[k] != right[k]}
        for side, record, full in (("before", old, left), ("after", new, right)):
            require(t[side]["ready"] == record["ready"] and shortages(t[side]) == shortages(record)
                    and picks(t[side]) == {k: full[k] for k in keys if k in full},
                    f"Wrong {side} readiness, shortage or changed picks on {i}.")
    ordered = sorted((now[i] for i in call_ids), key=lambda t: (t["shipDate"], t["customer"], t["id"]))
    earliest = {r["id"]: r["customer"] for r in ordered if r["shipDate"] == ordered[0]["shipDate"]}
    require(ordered[0]["shipDate"] == "2026-12-19" and earliest == FIRST_CALLS,
            "The earliest ship date must include both Hilltop and Riverbend.")
    for r in ordered:
        require(shortages(r) == [("PART002", "Peppermint Bark (8 oz)", 1)]
                and picks(prior[r["id"]])[("PART002", B02, "2027-01-27")] == 1,
                "Expected one originally allocated B02 bark and one now missing on " + r["id"])
    return ordered


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def verify(origin):
    parsed = urlsplit(origin)
    require(parsed.hostname == "127.0.0.1" and parsed.scheme == "http" and parsed.path in ("", "/")
            and not any((parsed.query, parsed.fragment, parsed.username, parsed.password)),
            "Supply the running reader-review desk's local origin, for example http://127.0.0.1:56946.")
    client = build_opener(ProxyHandler({}), NoRedirect())

    def read(route):
        with client.open(origin.rstrip("/") + "/csp/holiday/" + route, timeout=30) as result:
            return json.load(result)

    issue = read("warehouse/humidity")["issueUid"]
    UUID(issue)
    root = "warehouse/inspections/" + issue
    sheet = read(root + "/lots")
    expect_sheet(sheet, issue, ("can_ship", "hold"))
    impact = read(root + "/ticket-impact")
    require(impact["issueUid"] == issue, "Wrong inspection on the returned pick tickets.")
    board = read("recovery/plan?window=extended")
    before = plan(source(), "extended")  # Pinned order lines, recipes and inventory without the issue's hold.
    calls = reconcile(before, board, impact)
    require(read(root + "/lots") == sheet, "Saved decisions changed during the read-only check.")
    print(datetime.now().astimezone().isoformat(timespec="seconds"), "Private IRIS Stores to call check")
    print("Compared all 200 dated sales orders from the original warehouse snapshot with the live shipping board.")
    print("Matched all 14 changed ticket IDs and both sides of their pick and shortage records.")
    for t in calls:
        print(t["shipDate"], t["customer"], t["id"], "| short 1 x Peppermint Bark (8 oz)")
    print("10 orders newly short; excluded 4 changed orders still ready and 108 orders already short.")
    print("PASS. Both December 19 orders are present. All warehouse requests were GET; the two saved decisions remain unchanged.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="Local warehouse origin printed by start_warehouse.py --reader-review.")
    verify(parser.parse_args().origin)
