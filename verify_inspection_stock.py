"""Check two shifts' A3 handoff against real tickets and native stock in a fresh warehouse."""
from argparse import ArgumentParser
from contextlib import ExitStack
from pathlib import Path
import json
import subprocess

from humidity_run import native, read_issues
from pick_lot import ROOT
from start_warehouse import (check_desk, create_analytics_access, initialize_weather,
                             install_expiry_analytics, install_supplier_analytics)
from verify_inspection_handoff import B01, B02, stock_and_shipments, stored
from verify_iris import literal
from verify_rest import start_warehouse_services
from warehouse_dashboard import start_workbench


def rows(sco, sql, description, columns):
    commands = [
        'set rs=##class(%SQL.Statement).%ExecDirect(,' + literal(sql) + ')',
        'if rs.%SQLCODE<0 write rs.%Message,! halt',
        f'while rs.%Next() {{ set a=[] for i=1:1:{columns} {{ do a.%Push(rs.%GetData(i),"string") }} '
        'write !,"HUMIDITY_DATA|",a.%ToJSON(),! }',
        'if rs.%SQLCODE<0 write rs.%Message,! halt',
    ]
    return [json.loads(line) for line in native(sco, commands, description)]


def run(evidence):
    evidence.mkdir(parents=True, exist_ok=True)
    with ExitStack() as cleanup:
        network, sco, password, _, origin = start_warehouse_services(cleanup)
        auth = create_analytics_access(cleanup, network, sco, password)
        install_supplier_analytics(sco, auth)
        install_expiry_analytics(sco, auth)
        weather = initialize_weather(sco, auth)
        check_desk(origin, weather)
        current = weather["issueUid"]
        issues = read_issues(sco)
        assert len(issues) == 2 and all(status == "open" for _, status, _ in issues)
        earlier, = [uid for uid, _, _ in issues if uid != current]
        assert stored(sco, current) == [] and stored(sco, earlier) == []
        stock_before = stock_and_shipments(sco)
        workbench = start_workbench(cleanup, network, auth, sco, desk_origin=origin)
        subprocess.run(["node", str(ROOT / "verify_inspection_stock.cjs"), origin, workbench, current,
                        earlier, str(evidence.resolve()), "--disposable"], check=True, timeout=240)

        accepted = json.loads((evidence / "inspection-browser.json").read_text(encoding="utf8"))
        assert stored(sco, current) == [(B01, "can_ship"), (B02, "hold")]
        assert stored(sco, earlier) == [(B01, "can_ship"), (B02, "can_ship")]
        assert stock_and_shipments(sco) == stock_before
        quantities = rows(sco, f"SELECT uid,quantity FROM SC_Data.HolidayPickableInventory "
                           f"WHERE uid IN ('{B01}','{B02}') ORDER BY uid", "effective pickable stock", 2)
        assert [(uid, int(float(qty))) for uid, qty in quantities] == [(B01, 880), (B02, 1529)]
        events = rows(sco, "SELECT ID,reportId,heldUnits FROM Holiday.InspectionReportEvent "
                      f"WHERE issueUid='{current}' AND lotId='{B02}' ORDER BY ID", "crew evidence", 3)
        assert [[int(seq), key, int(qty)] for seq, key, qty in events] == accepted["crewHistory"]
        assert [event[1:] for event in accepted["crewHistory"]] == [["precaution", 1530], ["counted", 1]]
        with (evidence / "inspection-native.json").open("w", encoding="utf8") as out:
            json.dump({"currentIssue": current, "earlierIssue": earlier, "crewEvents": events,
                       "physicalStockAndDeparturesBeforeAndAfter": stock_before,
                       "pickableAfterHandoff": quantities}, out, indent=2)
        print("PASS. Independent IRIS readback: both inspections retained; B01 880 available; B02 "
              "1,530 physical, one held, 1,529 available. Two crew events. Physical stock and outbound count unchanged.",
              flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, default=ROOT / "output/inspection-stock")
    run(parser.parse_args().evidence)
