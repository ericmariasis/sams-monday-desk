"""Exercise a new humidity issue in the disposable IRIS verifier and restore its pending state."""

import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from urllib.request import ProxyHandler, build_opener

from pick_lot import ROOT
from verify_iris import literal
from verify_rest import BASKET_ROUTE, ROUTE, check_json, post_json


B01 = "a19888ce-e9a9-4f0a-8783-a5829e81bd03"
B02 = "bc683e3b-468c-4cfb-856b-35bcf96d5adb"
LOTS = [B01, B02]
HEADER = {"X-Holiday-Inspection": "1"}


def expect_sheet(sheet, issue, decisions):
    if sheet.get("issueUid") != issue or not isinstance(sheet.get("lots"), list):
        raise RuntimeError("Inspection sheet was missing or belonged to a different issue.")
    rows = sheet["lots"]
    actual = sorted((row["lotId"], row["aisle"], row["bin"], row["decision"]) for row in rows)
    expected = sorted((lot, "A3", where, result) for lot, where, result
                      in zip(LOTS, ("B01", "B02"), decisions))
    if actual != expected or any("peppermint bark" not in row["productName"].lower() for row in rows):
        raise RuntimeError(f"Incorrect location, inventory lot, or saved decision on {issue}: {actual!r}")


def read_sheet(origin, route, issue, decisions):
    # Reopen through a separate HTTP client, with no cookies or state from the first shift.
    sheet = check_json(build_opener(ProxyHandler({})), origin, route, 200, {}, log_body=False)
    expect_sheet(sheet, issue, decisions)
    return sheet


def save_lot_decision(origin, route, lot, decision):
    sheet = check_json(build_opener(ProxyHandler({})), origin, route, 200, {}, log_body=False)
    revision = next(row["revision"] for row in sheet["lots"] if row["lotId"] == lot)
    body = {"lotId": lot, "decision": decision, "revision": revision}
    return post_json(origin, route, body, 200, headers=HEADER)[1]


def stored(sco, issue):
    """Use a new IRIS session independent of both the browser and the REST implementation."""
    from humidity_run import native

    query = "SELECT lotId,decision FROM Holiday.InspectionDecision WHERE issueUid=? ORDER BY lotId"
    commands = [
        f"set r=##class(%SQL.Statement).%ExecDirect(,{literal(query)},{literal(issue)})",
        'if r.%SQLCODE<0 write "Inspection lookup failed: ",r.%Message,! halt',
        'while r.%Next() { write !,"HUMIDITY_DATA|",r.%GetData(1),"|",r.%GetData(2),! }',
        'if r.%SQLCODE<0 write "Inspection fetch failed: ",r.%Message,! halt',
    ]
    return [tuple(line.split("|")) for line in native(sco, commands, "independent inspection SQL lookup")]


def stock_and_shipments(sco):
    from humidity_run import native

    inventory = "SELECT uid,quantity FROM SC_Data.ProductInventory WHERE uid IN (?,?) ORDER BY uid"
    args = ",".join(literal(lot) for lot in LOTS)
    history = "SELECT COUNT(*) FROM SC_Data.SalesShipment"
    commands = [
        f"set r=##class(%SQL.Statement).%ExecDirect(,{literal(inventory)},{args})",
        'if r.%SQLCODE<0 write r.%Message,! halt',
        'while r.%Next() { write !,"HUMIDITY_DATA|",r.%GetData(1),"|",+r.%GetData(2),! }',
        'if r.%SQLCODE<0 write r.%Message,! halt',
        f"set r=##class(%SQL.Statement).%ExecDirect(,{literal(history)})",
        'if r.%SQLCODE<0 write r.%Message,! halt',
        'if r.%Next() write !,"HUMIDITY_DATA|shipments|",r.%GetData(1),!',
    ]
    result = native(sco, commands, "physical stock and shipment check")
    if len(result) != 3 or result[:2] != [B01+"|880", B02+"|1530"] or not result[-1].startswith("shipments|"):
        raise RuntimeError(f"Expected original stock for both inspection lots and a shipment count, got {result!r}")
    return result


def check_packing(origin, eligible):
    client = build_opener(ProxyHandler({}))
    expected_lot = {"lotId": eligible[0]} if eligible else {"error": "no_eligible_lot"}
    check_json(client, origin, ROUTE + "?shipDate=2026-12-14", 200 if eligible else 404, expected_lot,
               log_body=False)
    basket = check_json(client, origin, BASKET_ROUTE, 200, {"capacity": 35 if eligible else 0}, log_body=False)
    part, = [p for p in basket["components"] if p["productId"] == "PART002"]
    pickable = [lot["lotId"] for lot in part["lots"] if lot["reason"] == "eligible"]
    units = sum(880 if lot == B01 else 1530 for lot in eligible)
    if sorted(pickable) != sorted(eligible) or part["eligibleUnits"] != units:
        raise RuntimeError(f"Basket allocation still included held stock: {part!r}")


def clear_test_rows(sco, issue):
    from humidity_run import native

    query = "DELETE FROM Holiday.InspectionDecision WHERE issueUid=? AND lotId IN (?,?)"
    args = ",".join(literal(value) for value in [issue, *LOTS])
    native(sco, [f"set r=##class(%SQL.Statement).%ExecDirect(,{literal(query)},{args})",
                 'if r.%SQLCODE<0 write "Inspection cleanup failed: ",r.%Message,! halt'],
           "cleanup of inspection verifier records")


def verify_overlaps_and_conflicts(sco, origin, earlier, issue):
    """Check ordinary shift saves and their effective stock in this fresh verifier's two issues."""
    client = build_opener(ProxyHandler({}))
    route = "/csp/holiday/warehouse/inspections/" + issue + "/lots"
    earlier_route = route.replace(issue, earlier)
    slot = lambda sheet, lot: next(row for row in sheet["lots"] if row["lotId"] == lot)
    try:
        save_lot_decision(origin, earlier_route, B01, "hold")
        current = save_lot_decision(origin, route, B01, "can_ship")
        bark = slot(current, B01)
        if ((bark["decision"], bark["physicalUnits"], bark["effectiveHeldUnits"], bark["availableUnits"])
                != ("can_ship", 880, 880, 0) or [h["issueUid"] for h in bark["holdSources"]] != [earlier]):
            raise RuntimeError("The handoff did not surface the earlier whole-lot hold.")
        check_packing(origin, [B02])
        impact = check_json(client, origin, route.removesuffix("/lots") + "/ticket-impact", 200, {}, log_body=False)
        picks = [p["lotId"] for p in impact["spotlight"]["after"]["picks"] if p["part"] == "PART002"]
        if picks != [B02]:
            raise RuntimeError("Corner Pantry's pick did not agree with the A3 hold sources.")
        both = slot(save_lot_decision(origin, route, B01, "hold"), B01)
        if {h["issueUid"] for h in both["holdSources"]} != {earlier, issue} or both["effectiveHeldUnits"] != 880:
            raise RuntimeError("The handoff must list both holds and cap them at physical stock.")

        def decide(choice):
            return post_json(origin, route, {"lotId": B02, "decision": choice, "revision": 0}, headers=HEADER)

        choices = ("hold", "can_ship")
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(decide, choices))
        if sorted(code for code, result in replies) != [200, 409]:
            raise RuntimeError("Two competing decisions must yield one accepted save and one conflict.")
        accepted = next(choice for choice, (code, _) in zip(choices, replies) if code == 200)
        conflict = next(result for code, result in replies if code == 409)
        reread = read_sheet(origin, route, issue, ("hold", accepted))
        if conflict["error"] != "stale_inspection_decision" or conflict["lots"] != reread["lots"]:
            raise RuntimeError("The conflict must return the same accepted decision a new shift sees.")
        code, retry = decide(accepted)
        if code != 200 or retry != reread or slot(retry, B02)["revision"] != 1:
            raise RuntimeError("An identical retry changed the saved decision or revision.")
        print("A3, lot lookup and Corner Pantry agree on the two-issue stock. "
              "One opposing decision succeeded and one conflicted. Retry and reopen preserved the winner.", flush=True)
    finally:
        clear_test_rows(sco, earlier)
        clear_test_rows(sco, issue)


def verify_inspection_handoff(sco, origin, earlier, issue):
    route_for = lambda uid: "/csp/holiday/warehouse/inspections/" + uid + "/lots"
    route = route_for(issue)
    pending = ("pending", "pending")
    final = ("can_ship", "hold")
    read_sheet(origin, route, issue, pending)
    read_sheet(origin, route_for(earlier), earlier, pending)
    if issue == earlier or stored(sco, issue) or stored(sco, earlier):
        raise RuntimeError("The handoff verifier requires two fresh, distinct test issues.")
    before = stock_and_shipments(sco)
    check_packing(origin, LOTS)

    def save(lot, decision, expected):
        result = save_lot_decision(origin, route, lot, decision)
        expect_sheet(result, issue, expected)

    try:
        unknown = route_for("00000000-0000-0000-0000-000000000000")
        check_json(build_opener(ProxyHandler({})), origin, unknown, 404,
                   {"error": "unknown_inspection_issue"}, log_body=False)
        for target, lot, decision, headers, code, reason in (
            (route, B01, "can_ship", {}, 403, "inspection_header_required"),
            (unknown, B01, "can_ship", HEADER, 404, "unknown_inspection_issue"),
            (route, "00000000-0000-0000-0000-000000000001", "hold", HEADER, 404, "unknown_inspection_lot"),
            (route, B01, "unknown", HEADER, 400, "invalid_inspection_decision"),
        ):
            _, failure = post_json(origin, target, {"lotId": lot, "decision": decision, "revision": 0}, code, headers=headers)
            if failure.get("error") != reason:
                raise RuntimeError(f"Expected {reason}, received {failure!r}")
        if stored(sco, issue):
            raise RuntimeError("A rejected decision wrote an inspection finding.")
        verify_overlaps_and_conflicts(sco, origin, earlier, issue)
        if os.environ.get("HOLIDAY_IMPACT_BROWSER") == "1":
            subprocess.run(["node", str(ROOT / "verify_ticket_comparison.cjs"), origin + "/warehouse",
                            str(ROOT / "output/inspection-ticket-impact"), "--disposable"], check=True, timeout=180)
        elif os.environ.get("HOLIDAY_HANDOFF_BROWSER") == "1":
            subprocess.run(["node", str(ROOT / "verify_inspection_handoff.cjs"), origin + "/warehouse",
                            str(ROOT / "output/inspection-handoff"), "--disposable"], check=True, timeout=180)
        else:
            save(B01, "can_ship", ("can_ship", "pending"))
            save(B02, "hold", final)
        read_sheet(origin, route, issue, final)
        expected_rows = [(B01, "can_ship"), (B02, "hold")]
        if stored(sco, issue) != expected_rows:
            raise RuntimeError(f"Separate SQL session did not find both shift decisions on {issue}.")
        check_packing(origin, [B01])
        # Retry a save, correct it, and restore it. The other lot and the earlier issue stay untouched.
        save(B02, "hold", final)
        save(B02, "can_ship", ("can_ship", "can_ship"))
        save(B01, "hold", ("hold", "can_ship"))
        check_packing(origin, [B02])
        save(B02, "hold", ("hold", "hold"))
        check_packing(origin, [])
        save(B01, "can_ship", final)
        save(B02, "hold", final)
        check_packing(origin, [B01])
        read_sheet(origin, route, issue, final)
        read_sheet(origin, route_for(earlier), earlier, pending)
        if stored(sco, issue) != expected_rows or stored(sco, earlier):
            raise RuntimeError("Retry, correction, or issue isolation failed in the native table.")
        if stock_and_shipments(sco) != before:
            raise RuntimeError("Inspection decisions unexpectedly changed stock or created shipments.")
        print(f"Verified inspection shift handoff on IRIS: issue {issue}; aisle A3, bin B01, lot {B01}: "
              f"Can ship; aisle A3, bin B02, lot {B02}: Hold. Reopened with a fresh HTTP client. Independent "
              "SQL confirmed exactly two saved rows. Rejected inputs, retries, correction and isolation passed.",
              flush=True)
        print("Verified December 14 lot lookup and December 15 basket eligibility: with B02 held, B01 "
              "provides 880 units. With B01 held, B02 provides 1,530. Holding both leaves no eligible "
              "peppermint bark. IRIS inventory quantities and outbound shipment count stayed unchanged.", flush=True)
    finally:
        clear_test_rows(sco, issue)
    read_sheet(origin, route, issue, pending)
    if stored(sco, issue):
        raise RuntimeError("The verifier left saved inspection decisions in the demo.")
    check_packing(origin, LOTS)
    print("Restored both inspection lots to awaiting inspection for the next reviewer.", flush=True)
