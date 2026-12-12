"""Keep the counted broken-seal B02 pack out of picks through the inspection's full life, in a new disposable SCO.

Over the full-desk HTTP path: crew count, resolution note, closure, reopening, a warehouse restart, an upgrade of a
warehouse where RC29 had already saved "Can ship", a repeated upgrade, and a later whole-lot Hold. After every step
the A3 sheet, the crew record, the next-lot picker, the recovery board, the basket and native SQL must agree.
Pass --legacy-module with RC29's inspection_iris.py to make the bad save through RC29's own HTTP path first.
Never accepts a live desk URL.
"""
import argparse
import json
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

from expiry_kpi import install_expiry_analytics
from humidity_run import native
from order_recovery import plan
from recovery_data import source
from start_warehouse import initialize_weather, prepare_reader_handoff
from supplier_analytics import create_analytics_access, install_supplier_analytics
from verify_inspection_handoff import B02, HEADER, save_lot_decision, stock_and_shipments
from verify_iris import literal
from verify_rest import (BASKET_ROUTE, RECOVERY_ROUTE, ROUTE, docker, post_json, start_warehouse_services,
                         wait_for_warehouse_namespace)

ROOT = Path(__file__).resolve().parent
MODULE = "/usr/irissys/mgr/python/inspection_iris.py"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def signature(t):
    return (t["ready"], sorted((p["part"], p["lotId"], p["qty"], p["expiry"]) for p in t["picks"]),
            sorted((s["part"], s["qty"]) for s in t["shortages"]))


def run(legacy_module=None):
    with ExitStack() as cleanup:
        network, sco, password, _, origin = start_warehouse_services(cleanup)
        auth = create_analytics_access(cleanup, network, sco, password)
        install_supplier_analytics(sco, auth)
        install_expiry_analytics(sco, auth)
        issue = initialize_weather(sco, auth)["issueUid"]
        base = "/csp/holiday/warehouse/inspections/" + issue
        route = base + "/crew-report"

        def read(path):
            with build_opener(ProxyHandler({})).open(origin + path, timeout=30) as r:
                return json.load(r)

        def sql(query, *args, stage="read the inspection record"):
            params = "".join("," + literal(a) for a in args)
            return native(sco, [f"set r=##class(%SQL.Statement).%ExecDirect(,{literal(query)}{params})",
                                'if r.%SQLCODE<0 write r.%Message,! halt',
                                'while r.%Next() { set l="" for i=1:1:r.%ResultColumnCount { set l=l_$select(i>1:"|",1:"")_r.%GetData(i) } '
                                'write !,"HUMIDITY_DATA|",l,! }'], stage)

        def issue_fields(assignments, stage):
            sql("UPDATE SC_Data.Issue SET " + assignments + " WHERE uid=?", issue, stage=stage)

        def b02():
            return next(lot for lot in read(base + "/lots")["lots"] if lot["lotId"] == B02)

        def can_ship(expected_error):
            slot = b02()
            code, body = post_json(origin, base + "/lots", {"lotId": B02, "decision": "can_ship",
                                   "revision": slot["revision"]}, None, headers=HEADER)
            check(code == 409 and body["error"] == expected_error,
                  f"Can ship on the counted lot returned {code} {body.get('error')}, expected {expected_error}.")

        def evidence():
            rows = sql("SELECT reportId, heldUnits FROM Holiday.InspectionReportEvent WHERE issueUid=? AND lotId=? ORDER BY ID",
                       issue, B02)
            check(rows == ["precaution|1530", "counted|1"], f"Crew evidence changed: {rows}")
            history = read(route)["history"]
            check([(h["reportId"], h["heldUnits"]) for h in history] == [("precaution", 1530), ("counted", 1)],
                  "Reopened crew history changed.")

        def agree(held, step):
            """A3, crew record, picker, board, basket and native SQL must all show the same B02 stock."""
            available = 1530 - held
            slot = b02()
            check((slot["physicalUnits"], slot["effectiveHeldUnits"], slot["availableUnits"], slot["quarantinedUnits"])
                  == (1530, held, available, 1), f"{step}: A3 shows {slot}")
            state = read(route)
            check((state["physicalUnits"], state["heldUnits"], state["availableUnits"]) == (1530, held, available),
                  f"{step}: crew record shows {state['heldUnits']} held, {state['availableUnits']} available.")
            native_rows = sql("SELECT i.quantity, p.quantity FROM SC_Data.ProductInventory i "
                              "LEFT JOIN SC_Data.HolidayPickableInventory p ON p.uid=i.uid WHERE i.uid=?", B02)
            check(native_rows == [f"1530|{available or ''}"], f"{step}: IRIS physical|pickable is {native_rows}")
            book = source()
            next(l for l in book["lots"] if l["id"] == B02)["qty"] -= held
            expected = {r["id"]: r for r in plan(book, "extended")["orders"]}
            board = {r["id"]: r for r in read(RECOVERY_ROUTE + "?window=extended")["orders"]}
            check(set(board) == set(expected) and all(signature(t) == signature(expected[i]) for i, t in board.items()),
                  f"{step}: the recovery board disagrees with an independent allocation.")
            bark = next(p for p in read(BASKET_ROUTE)["components"] if p["productId"] == "PART002")
            check(bark["eligibleUnits"] == 880 + available, f"{step}: basket counts {bark['eligibleUnits']} bark.")
            # Only the documented 404 counts as "no lot". Any other status or a connection error fails the run.
            try:
                code, picked = 200, read(ROUTE + "?shipDate=2026-12-19")
            except HTTPError as error:
                code, body = error.code, error.read()
                try:
                    picked = json.loads(body)
                except ValueError:
                    picked = {"body": body[:200]}
            if available:
                check(code == 200 and (picked.get("lotId"), picked.get("quantity")) == (B02, available),
                      f"{step}: next lot returned HTTP {code} {picked}")
            else:
                check(code == 404 and picked.get("error") == "no_eligible_lot",
                      f"{step}: next lot returned HTTP {code} {picked}, expected 404 no_eligible_lot.")
            ready = sum(1 for r in board.values() if r["ready"])
            print(f"{step}: A3, crew record, picker, board, basket and IRIS agree - B02 physical 1530, held {held}, "
                  f"available {available}; {ready}/200 orders ready.", flush=True)

        def restart(step):
            docker("restart", sco)
            wait_for_warehouse_namespace(sco)
            # The gateway may answer 502/503 or drop the connection while it reconnects. Nothing else is retried,
            # and a desk that has not recovered within two minutes fails the run with the last error.
            deadline, last = time.monotonic() + 120, None
            while time.monotonic() < deadline:
                try:
                    read(base + "/lots")
                    return
                except HTTPError as error:
                    if error.code not in (502, 503):
                        raise
                    last = f"HTTP {error.code}"
                except (URLError, ConnectionError) as error:
                    last = repr(error)
                time.sleep(3)
            raise RuntimeError(f"{step}: the desk did not return after restarting IRIS ({last}).")

        def install_module(path, step):
            docker("cp", str(path), f"{sco}:{MODULE}")
            restart(step)

        baseline = stock_and_shipments(sco)
        prepare_reader_handoff(origin, issue)
        for key, units in (("precaution", 1530), ("counted", 1)):
            post_json(origin, route, {"reportId": key, "heldUnits": units}, 200, headers=HEADER)
        evidence(); agree(1, "Crew count saved")

        issue_fields("resolutionNote='Seal pack: awaiting QA'", "write a resolution note")
        can_ship("damaged_pack_held"); agree(1, "Resolution note written")

        issue_fields("status='closed', closeTime='2026-12-14 16:00:00', resolutionType='manual', resolutionUser='shift-lead', "
                     "resolutionNote='Humidity recovered; inspection closed'", "close the inspection")
        can_ship("inspection_issue_closed")
        post_json(origin, route, {"reportId": "counted", "heldUnits": 1}, 409, headers=HEADER)
        agree(1, "Inspection closed")

        issue_fields("status='open'", "reopen the inspection")
        can_ship("damaged_pack_held"); agree(1, "Inspection reopened")

        restart("Next shift"); evidence(); agree(1, "Next shift after restart")

        # An existing RC29 warehouse: "Can ship" was accepted after a resolution field had been written.
        if legacy_module:
            install_module(legacy_module, "Install RC29")
            slot = b02()
            post_json(origin, base + "/lots", {"lotId": B02, "decision": "can_ship", "revision": slot["revision"]},
                      200, headers=HEADER)
            how = "RC29 accepted Can ship over HTTP"
        else:
            sql("UPDATE Holiday.InspectionDecision SET decision='can_ship', activeCrewReport=NULL, countedHoldUnits=NULL, "
                "decisionRevision=decisionRevision+1 WHERE issueUid=? AND lotId=?", issue, B02,
                stage="record the RC29 release")
            how = "RC29 release recorded natively"
        released = b02()
        check((released["decision"], released["availableUnits"]) == ("can_ship", 1530), f"RC29 state not reproduced: {released}")
        check(sql("SELECT quantity FROM SC_Data.HolidayPickableInventory WHERE uid=?", B02) == ["1530"],
              "RC29 state did not make the broken-seal pack pickable.")
        print(f"{how}: before the upgrade the broken-seal pack was pickable (1530 of 1530).", flush=True)

        def upgrade(expected):
            repaired = native(sco, ['write !,"HUMIDITY_DATA|",##class(Holiday.InspectionAPI).ReconcileLegacy(),!'],
                              "reconcile on upgrade")
            check(repaired == [str(expected)], f"Upgrade repaired {repaired}, expected {expected}.")

        docker("cp", str(ROOT / "inspection_iris.py"), f"{sco}:{MODULE}")
        upgrade(1)
        restart("Upgrade")
        evidence(); agree(1, "First read after upgrade")
        upgrade(0)
        evidence(); agree(1, "Repeated upgrade")

        save_lot_decision(origin, base + "/lots", B02, "hold")
        can_ship("damaged_pack_held")
        upgrade(0)
        evidence(); agree(1530, "Explicit whole-lot Hold")
        check(stock_and_shipments(sco) == baseline, "Physical inventory or shipment count changed.")
        print("PASS. The counted broken-seal pack stayed out of picks after a resolution note, closure, reopening and "
              "restart. The upgrade re-held an RC29 release once, kept both crew reports, and a whole-lot Hold left "
              "zero available. No physical stock or shipment changed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy-module", type=Path, help="RC29 inspection_iris.py, to save the release through RC29.")
    run(parser.parse_args().legacy_module)
