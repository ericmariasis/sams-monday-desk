"""Check the saved lot decisions and the downstream ticket while replaying a weather observation.

Called only by the verifier, which owns a fresh database. No warehouse URL is accepted on the CLI.
"""
from urllib.request import ProxyHandler, build_opener

from humidity_kpi import verify_humidity_kpi
from inspection_impact import CORNER_ORDER
from verify_inspection_handoff import B01, B02, clear_test_rows, read_sheet, save_lot_decision, stock_and_shipments, stored
from verify_rest import HUMIDITY_ROUTE, check_json


HILLTOP = "3760cbee-dbec-426d-b4cf-cfc5b3079987"


def check_orders(report):
    corner = report["spotlight"]
    if (corner["orderId"] != CORNER_ORDER or corner["shipDate"] != "2026-12-14"
            or not corner["after"]["ready"]
            or [(p["part"], p["qty"], p["lotId"]) for p in corner["after"]["picks"]] != [("PART002", 1, B01)]):
        raise RuntimeError("The featured Corner Pantry ticket did not retain one bark from B01.")
    hilltop, = [t for t in report["changes"] if t["orderId"] == HILLTOP]
    was_bark = [(p["lotId"], p["qty"]) for p in hilltop["before"]["picks"] if p["part"] == "PART002"]
    shortage = [(s["part"], s["qty"]) for s in hilltop["after"]["shortages"]]
    if (hilltop["customer"] != "Hilltop General Store" or hilltop["shipDate"] != "2026-12-19"
            or not hilltop["before"]["ready"] or hilltop["after"]["ready"]
            or was_bark != [(B02, 1)] or shortage != [("PART002", 1)]):
        raise RuntimeError("Hilltop did not go from a B02 pick to exactly one missing peppermint bark.")


def verify_weather_trace(sco, authorization, origin, issue, samples):
    from humidity_run import ingest, native, read_issues

    client = build_opener(ProxyHandler({}))
    root = "/csp/holiday/warehouse/inspections/" + issue
    sheet = root + "/lots"
    if stored(sco, issue):
        raise RuntimeError("Weather trace verification requires an untouched verifier fixture.")
    records = read_issues(sco)
    physical = stock_and_shipments(sco)
    def report():
        return check_json(client, origin, root + "/ticket-impact", 200,
                          {"issueUid": issue, "changedCount": 14, "total": 200, "beforeReady": 92,
                           "afterReady": 82}, log_body=False)
    def readings():
        return native(sco, ['set r=##class(%SQL.Statement).%ExecDirect(,"SELECT COUNT(*) FROM Holiday.HumidityReading")',
                            'if r.%SQLCODE<0 write r.%Message,! halt',
                            'if r.%Next() write !,"HUMIDITY_DATA|",r.%GetData(1),!'], "weather trace replay count")
    try:
        for lot, decision in ((B01, "can_ship"), (B02, "hold")):
            save_lot_decision(origin, sheet, lot, decision)
        original_report = report()
        check_orders(original_report)
        # Replay both the opening report and the later high reading after the crew signed off.
        duplicates = ingest(sco, samples[-2:])
        if [(r["action"], r.get("issueId")) for r in duplicates] != [("duplicate", issue)] * 2:
            raise RuntimeError("Replaying the opening and continuing observations did not retain the same issue.")
        if readings() != ["8"] or read_issues(sco) != records or len(records) != 2:
            raise RuntimeError("Replaying weather changed the stored observation or native issue counts.")
        if stored(sco, issue) != [(B01, "can_ship"), (B02, "hold")] or stock_and_shipments(sco) != physical:
            raise RuntimeError("Replaying weather changed the crew's decisions, inventory or shipment count.")
        read_sheet(origin, sheet, issue, ("can_ship", "hold"))
        check_json(client, origin, HUMIDITY_ROUTE, 200, {
            "highEpisode": True, "issueUid": issue, "episodeOpeningHumidityPct": 86,
            "episodeStartedAt": "2026-11-30T04:56:00Z", "relativeHumidityPct": 89,
            "observedAt": "2026-11-30T05:56:00Z"}, log_body=False)
        verify_humidity_kpi(sco, authorization, 89)
        if report() != original_report:
            raise RuntimeError("Replaying the weather changed one or more dated tickets.")
        print(f"Verified weather-to-ticket trace for SCO issue {issue}: 86% opened the issue, 89% continued it. "
              "Replaying both left 8 unique readings, 2 issues and the B01/B02 decisions intact. "
              "Corner Pantry can ship from B01. Hilltop Dec 19 is short one peppermint bark from B02. "
              "14/200 tickets changed with the hold, 92 to 82 ready.", flush=True)
    finally:
        clear_test_rows(sco, issue)


def main():
    import argparse
    import subprocess
    from contextlib import ExitStack
    from pathlib import Path

    from expiry_kpi import verify_expiry_analytics
    from humidity_run import verify_humidity_alerts
    from pick_lot import ROOT
    from supplier_analytics import create_analytics_access, verify_supplier_analytics
    from verify_rest import BASKET_ROUTE, start_warehouse_services
    from warehouse_dashboard import start_workbench

    parser = argparse.ArgumentParser(description="Replay weather in a new local SCO warehouse and check the affected orders.")
    parser.add_argument("--screenshots", type=Path, help="Also run the local Playwright desk check and save screenshots.")
    parser.add_argument("--check-bi", action="store_true", help="Also check the supplier report source against this fresh SCO instance.")
    args = parser.parse_args()
    with ExitStack() as cleanup:
        network, sco, password, _, origin = start_warehouse_services(cleanup)
        auth = create_analytics_access(cleanup, network, sco, password)
        verify_supplier_analytics(sco, auth)
        verify_expiry_analytics(sco, auth)
        verify_humidity_alerts(sco, auth, origin)
        check_json(build_opener(ProxyHandler({})), origin, BASKET_ROUTE, 200,
                   {"capacity": 35, "forecastUnits": 80}, log_body=False)
        print("Verified basket capacity on IRIS: 35 Peppermint Lovers Baskets for a forecast of 80.", flush=True)
        workbench = start_workbench(cleanup, network, auth, sco=sco, desk_origin=origin)
        if args.check_bi:
            import sys
            subprocess.run([sys.executable, "-B", str(ROOT / "analytics/supplier-calls/verify-source.py"),
                            origin], check=True)
        if args.screenshots:
            subprocess.run(["node", str(ROOT / "verify_monday_desk.cjs"), origin+"/warehouse",
                            str(args.screenshots.resolve())], check=True)
            subprocess.run(["node", str(ROOT / "verify_weather_case.cjs"), workbench,
                            str(args.screenshots.resolve())], check=True)
        from start_warehouse import prepare_reader_handoff
        status = check_json(build_opener(ProxyHandler({})), origin, HUMIDITY_ROUTE, 200, {"enabled": True}, log_body=False)
        prepare_reader_handoff(origin, status["issueUid"])
        print("Verified the private first-reader starting state on this new database.", flush=True)
    print("Weather trace verification passed. Closed the isolated warehouse.", flush=True)


if __name__ == "__main__":
    main()
