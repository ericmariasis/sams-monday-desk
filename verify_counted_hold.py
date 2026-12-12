"""Run the quantity-hold challenge in a new disposable SCO database. Never accepts a live desk URL."""
import argparse
import json
import subprocess
from contextlib import ExitStack
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from order_recovery import plan
from recovery_data import source
from start_warehouse import initialize_weather, prepare_reader_handoff
from supplier_analytics import create_analytics_access, install_supplier_analytics
from expiry_kpi import install_expiry_analytics
from verify_inspection_handoff import B02, HEADER, save_lot_decision, stock_and_shipments
from verify_rest import BASKET_ROUTE, RECOVERY_ROUTE, ROUTE, post_json, start_warehouse_services
from verify_store_calls import FIRST_CALLS
from humidity_run import native
from verify_iris import literal

ROOT = Path(__file__).resolve().parent


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def signature(t):
    return (t["ready"], sorted((p["part"], p["lotId"], p["qty"], p["expiry"]) for p in t["picks"]),
            sorted((s["part"], s["qty"]) for s in t["shortages"]))


def run(screenshots=None):
    fixture = json.loads((ROOT / "data/inspection/crew-reports.json").read_text(encoding="utf-8"))
    with ExitStack() as cleanup:
        network, sco, password, _, origin = start_warehouse_services(cleanup)
        def diagnostic(exc_type, _exc, _tb):
            if exc_type:
                out = subprocess.run(["docker","exec",sco,"tail","-n","120","/usr/irissys/mgr/messages.log"],
                                     capture_output=True,text=True)
                for line in out.stdout.splitlines():
                    if "Holiday inspection:" in line:
                        print(line,flush=True)
            return False
        cleanup.push(diagnostic)
        auth = create_analytics_access(cleanup, network, sco, password)
        install_supplier_analytics(sco, auth)
        install_expiry_analytics(sco, auth)
        issue = initialize_weather(sco, auth)["issueUid"]
        base = "/csp/holiday/warehouse/inspections/" + issue
        route = base + "/crew-report"

        def read(path):
            with build_opener(ProxyHandler({})).open(origin + path, timeout=30) as r:
                return json.load(r)

        def write(key, units, status=200, **extra):
            return post_json(origin, route, {"reportId": key, "heldUnits": units, **extra},
                             status, headers=HEADER)[1]

        def history(entries):
            actual = read(route)
            check(actual["reports"] == fixture and [r["reportId"] for r in actual["history"]] == entries,
                  "Reopened crew evidence/history mismatch.")
            for event in actual["history"]:
                report = next(r for r in fixture if r["reportId"] == event["reportId"])
                check(all(event[k] == v for k,v in report.items()), "Historical crew evidence changed.")
            sql = ("SELECT reportId, heldUnits FROM Holiday.InspectionReportEvent WHERE issueUid=? "
                   "AND lotId=? ORDER BY ID")
            rows = native(sco, [f'set r=##class(%SQL.Statement).%ExecDirect(,{literal(sql)},{literal(issue)},{literal(B02)})',
                                'if r.%SQLCODE<0 write r.%Message,! halt',
                                'while r.%Next() { write !,"HUMIDITY_DATA|",r.%GetData(1),"|",r.%GetData(2),! }'],
                          "read persisted crew report history")
            check(rows == [k+"|"+("1530" if k=="precaution" else "1") for k in entries], "Native SQL audit mismatch.")

        def compare_board(held):
            book = source()
            next(l for l in book["lots"] if l["id"] == B02)["qty"] -= held
            expected = {r["id"]:r for r in plan(book, "extended")["orders"]}
            board = read(RECOVERY_ROUTE + "?window=extended")
            actual = {r["id"]:r for r in board["orders"]}
            check(len(actual) == 200 and set(expected) == set(actual) and
                  all(signature(t)==signature(expected[i]) for i,t in actual.items()),
                  "Independent allocation disagrees with an operational ticket.")
            impact = read(base+"/ticket-impact")
            full = held == 1530
            ready, changed, calls = (82,14,10) if full else (92,0,0)
            check((board["ready"],impact["afterReady"],impact["changedCount"]) == (ready,ready,changed), "Wrong totals.")
            lost = {t["orderId"] for t in impact["changes"] if t["before"]["ready"] and not t["after"]["ready"]}
            check(len(lost) == calls and (set(FIRST_CALLS) <= lost if full else not lost), "Wrong store call list.")
            featured = {t["orderId"]:t for t in impact["inspectionTickets"]}
            check(set(featured) == set(FIRST_CALLS), "Dated tickets missing.")
            for i, customer in FIRST_CALLS.items():
                t = featured[i]
                check((t["shipDate"],t["customer"]) == ("2026-12-19",customer)
                      and signature(t["after"]) == signature(actual[i]), "Wrong ticket or evidence.")
                bark = lambda side: [(p["lotId"],p["qty"]) for p in side["picks"] if p["part"]=="PART002"]
                check(bark(t["before"]) == [(B02,1)] and (t["after"]["ready"] is (not full))
                      and bark(t["after"]) == ([] if full else [(B02,1)]), "Wrong eligible bark pick.")
            state = read(route)
            check((state["physicalUnits"],state["heldUnits"],state["availableUnits"]) == (1530,held,1530-held),
                  "Crew record has wrong physical or available stock.")
            basket = read(BASKET_ROUTE)
            bark = next(p for p in basket["components"] if p["productId"]=="PART002")
            check(bark["eligibleUnits"] == 880 + 1530-held, "Basket inventory disagrees with hold.")
            if not full:
                # On Dec 19 the Jan 9 lot no longer clears the 22-day minimum.
                picked = read(ROUTE+"?shipDate=2026-12-19")
                check((picked["lotId"],picked["quantity"]) == (B02,1529), "Next-lot API ignored or double-counted hold.")
            print(f"IRIS: B02 physical 1530, held {held}, pickable {1530-held}; {ready}/200 ready; "
                  f"{changed} changed tickets, {calls} newly short orders. Both Dec 19 tickets "
                  + ("short one bark." if full else "pick one eligible B02 bark and can ship."), flush=True)

        baseline = stock_and_shipments(sco)
        history([])
        write("counted", 1, 409)
        prepare_reader_handoff(origin, issue)
        write("counted", 1, 409)
        write("precaution", 1, 400)
        history([])
        prefix = []
        if screenshots:
            subprocess.run(["node",str(ROOT/"verify_counted_hold.cjs"),origin+"/warehouse",
                            str(screenshots.resolve()),"--disposable"], check=True, timeout=220)
            prefix = ["precaution","counted"]
            history(prefix)
            compare_board(1)
            write("precaution",1530,409)
            save_lot_decision(origin, base+"/lots", B02, "hold")
        write("precaution",1530); write("precaution",1530)
        history(prefix+["precaution"]); compare_board(1530)
        write("counted",0,400); write("counted",1531,400); write("counted",True,400)
        write("counted",1,400,remainderCleared=True)
        write("counted",1); write("counted",1)
        sequence = prefix + ["precaution","counted"]
        write("precaution",1530,409)
        history(sequence); compare_board(1)
        check(stock_and_shipments(sco) == baseline, "Physical inventory or shipment count changed.")
        # A later ordinary whole-lot hold must not inherit a prior counted clearance.
        def assert_quarantine():
            slot = next(lot for lot in read(base+"/lots")["lots"] if lot["lotId"] == B02)
            _, conflict = post_json(origin, base+"/lots", {"lotId": B02, "decision": "can_ship",
                                    "revision": slot["revision"]}, 409, headers=HEADER)
            check(conflict["error"] == "damaged_pack_held" and slot["quarantinedUnits"] == 1,
                  "An ordinary release failed to protect the saved broken-seal pack.")
            check(next(r for r in conflict["lots"] if r["lotId"] == B02) == slot,
                  "A refused ordinary release must preserve the saved hold and revision.")
        assert_quarantine()
        save_lot_decision(origin, base+"/lots", B02, "hold")
        assert_quarantine()
        check(read(route)["activeReport"] is None, "Old report was reactivated after a new full hold.")
        write("counted",1,409)
        history(sequence); compare_board(1530)
        check(stock_and_shipments(sco) == baseline,"Manual hold changed physical stock or outbound records.")
        print("PASS. Native SQL retained both original crew findings on reload. Invalid quantities, out-of-order "
              "saves and duplicate retries produced no extra rows. Manual re-hold preserved the audit. "
              "All 200 tickets reconciled in each state. No physical stock or shipment changed.",flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots",type=Path, help="Also exercise the live browser in this disposable warehouse.")
    run(parser.parse_args().screenshots)
