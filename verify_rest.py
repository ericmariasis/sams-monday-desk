"""Run the native Holiday REST endpoint in a disposable SCO database and Web Gateway."""

import argparse
import json
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from contextlib import ExitStack, closing
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import partial
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from basket_capacity import plan as basket_plan, snapshot as basket_snapshot
from expiry_risk import detail, load_expiry_snapshot, summary
from main_street_challenge import LAKEVIEW_ORDER, build_main_street_case
from pick_lot import QUERY, ROOT
from order_recovery import plan as recovery_plan
from promise_engine import recovery as promised_recovery
from receiving_queue import confirm, rank as receiving_rank
from recovery_data import inbound_shipments, order_snapshot, source as recovery_source
from supplier_fixtures import incoming_snapshot
from sync_basket_demo import challenge_page
from verify_iris import (
    EXPECTED, IMAGE, WAREHOUSE, execute_sql, incoming_fixture_statements, literal, session,
)


GATEWAY_IMAGE = "containers.intersystems.com/intersystems/webgateway:2026.1"
ROUTE = "/csp/holiday/items/PART002/next-lot"
INCOMING_ROUTE = "/csp/holiday/items/PART002/incoming-stock"
SUPPLIER_ROUTE = "/csp/holiday/suppliers/on-time"
HUMIDITY_ROUTE = "/csp/holiday/warehouse/humidity"
EXPIRY_ROUTE = "/csp/holiday/warehouse/expiry-risk"
BASKET_ROUTE = "/csp/holiday/baskets/PROD002/capacity"
RECOVERY_ROUTE = "/csp/holiday/recovery/plan"
QUEUE_ROUTE = "/csp/holiday/receiving/queue"
RECEIPTS_ROUTE = "/csp/holiday/receiving/receipts"
PROMISES_ROUTE = "/csp/holiday/receiving/promises"
ORDER_RECOVERY_ROUTE = "/csp/holiday/receiving/recovery"
TARGETS_ROUTE = "/csp/holiday/receiving/targets"
PALLET_PREVIEW_ROUTE = "/csp/holiday/receiving/expiry-preview"
COUNTEROFFER_ROUTE = "/csp/holiday/receiving/counteroffer"
AGREEMENTS_ROUTE = "/csp/holiday/receiving/agreements"
PAGE_ROUTE = "/warehouse"
PAGE_FILE = ROOT / "warehouse.html"
A3_PAGE_FILE = ROOT / "a3_inspection.html"
CHALLENGE_PAGE = "/save-main-street"
CHALLENGE_VIDEO = ROOT / "demo" / "Save-Main-Street.mp4"
CHALLENGE_ROUTE = "/csp/holiday/challenge/main-street"

# Derived from the official sco-community-setup-example/webgateway configuration.
APACHE_CONF = """CSPModulePath "${ISC_PACKAGE_INSTALLDIR}/bin/"
CSPConfigPath "${ISC_PACKAGE_INSTALLDIR}/bin/"
<Location "/">
    Require all denied
</Location>
AliasMatch "^/warehouse$" "/tmp/holiday-warehouse.html"
AliasMatch "^/inspection/a3$" "/tmp/holiday-a3-inspection.html"
<LocationMatch "^/inspection/a3$">
    Require method GET
    ForceType text/html
</LocationMatch>
AliasMatch "^/save-main-street$" "/tmp/holiday-main-street.html"
<LocationMatch "^/(warehouse|save-main-street)$">
    Require all granted
    ForceType text/html
</LocationMatch>
AliasMatch "^/Save-Main-Street[.]mp4$" "/tmp/Save-Main-Street.mp4"
<LocationMatch "^/Save-Main-Street[.]mp4$">
    Require all granted
    ForceType video/mp4
</LocationMatch>
<Location "/csp/holiday/items/">
    Require all granted
    CSP On
</Location>
<LocationMatch "^/csp/holiday/baskets/[^/]+/capacity$">
    Require all granted
    CSP On
</LocationMatch>
<LocationMatch "^/csp/holiday/(recovery/plan|challenge/main-street(/(rematch|dispatch|receiving/counteroffer|departure/(manifest|delivery|case-summary)))?)$">
    Require all granted
    CSP On
</LocationMatch>
<LocationMatch "^/csp/holiday/receiving/(queue|call-comparison|receipts|promises|recovery|targets|expiry-preview|counteroffer|agreements)$">
    Require all granted
    CSP On
</LocationMatch>
<LocationMatch "^/csp/holiday/suppliers/on-time$">
    Require all granted
    CSP On
</LocationMatch>
<LocationMatch "^/csp/holiday/warehouse/(humidity|expiry-risk)$">
    Require all granted
    CSP On
</LocationMatch>
<LocationMatch "^/csp/holiday/warehouse/inspections/[a-zA-Z0-9-]+/(lots|ticket-impact|crew-report|monday-recheck)$">
    Require all granted
    CSP On
</LocationMatch>
"""
GATEWAY_INI = """[SYSTEM]
IRISCONNECT_LIBRARY_PATH=/opt/webgateway/bin
Default_Server=LOCAL
[SYSTEM_INDEX]
LOCAL=Enabled
[LOCAL]
Ip_Address=sco
TCP_Port=1972
Minimum_Server_Connections=1
Maximum_Session_Connections=4
Username=CSPSystem
Password={password}
[APP_PATH_INDEX]
/csp/holiday=Enabled
[APP_PATH:/csp/holiday]
Default_Server=LOCAL
Alternative_Server_0=1~~~~~~LOCAL
"""


def http_health(probe):
    """A short, anonymous local read. Keep administration disabled on both gateways."""
    return ("--health-cmd", probe, "--health-interval", "10s", "--health-timeout", "5s",
            "--health-start-period", "20s", "--health-retries", "3")


DESK_PROBE = ("curl --noproxy '*' --fail --silent --show-error --max-time 4 "
              "http://127.0.0.1/warehouse | grep -F 'id=\"monday-desk\"' >/dev/null")


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def container(cleanup, network, image, *options):
    from desk_session import labels_for
    # Ownership labels are written at creation, so a later launch can recover this container
    # even if this process is killed before its own cleanup runs.
    identifier = docker("create", "--network", network, *labels_for(network), *options, image)
    cleanup.callback(subprocess.run, ["docker", "rm", "-fv", identifier],
                     check=False, stdout=subprocess.DEVNULL)
    return identifier


def start_warehouse_services(cleanup):
    """Own every resource on a new, per-run network through the caller's ExitStack."""
    from contest_fixtures import prepare_contest_data
    import desk_session
    prepare_contest_data()
    session = desk_session.DeskSession()
    # Registered first, so the session's claim is released only after its resources are removed.
    cleanup.callback(session.close)
    desk_session.recover(exclude=session.id)
    network = session.network
    desk_session.create_network(session)
    cleanup.callback(subprocess.run, ["docker", "network", "rm", network],
                     check=False, stdout=subprocess.DEVNULL)
    print("Starting the contest SCO database...", flush=True)
    sco = container(cleanup, network, IMAGE, "--network-alias", "sco")
    docker("start", sco)
    password = secrets.token_urlsafe(32)
    install(sco, password)
    print("Starting the Web Gateway. Its first run downloads the gateway image.", flush=True)
    gateway, origin = start_gateway(cleanup, network, password)
    return network, sco, password, gateway, origin


def checked(expression):
    return [
        "set status=" + expression,
        "if status'=1 do $system.Status.DisplayError(status) halt",
    ]


def sql_text(filename):
    return " ".join((ROOT / filename).read_text(encoding="utf-8").strip().rstrip(";").split())


def wait_for_warehouse_namespace(sco):
    deadline = time.monotonic() + 180
    last_response = ""
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            probe = session(sco, 'write "SC_READY|",$namespace,!\nhalt\n', timeout=min(30, remaining))
        except subprocess.TimeoutExpired:
            last_response = "The last readiness check timed out."
        else:
            last_response = probe.stdout
            if probe.returncode == 0 and "SC_READY|SC" in last_response:
                return
        time.sleep(max(0, min(2, deadline - time.monotonic())))
    raise RuntimeError("SCO did not open namespace SC. " + last_response)


def install(sco, password):
    wait_for_warehouse_namespace(sco)
    for module in ("order_recovery.py", "receiving_queue.py", "promise_engine.py", "agreement_engine.py",
                   "main_street_challenge.py", "receiving_iris.py", "inspection_iris.py", "inspection_impact.py",
                   "monday_recheck.py"):
        docker("cp", str(ROOT / module), f"{sco}:/usr/irissys/mgr/python/{module}")
    with tempfile.TemporaryDirectory() as directory:
        snapshot_file = Path(directory) / "open-orders.json"
        snapshot_file.write_text(json.dumps(order_snapshot(), separators=(",", ":")), encoding="utf-8")
        docker("cp", str(snapshot_file), f"{sco}:/tmp/holiday-open-orders.json")
    lines = []
    for name in ("ReceivingReceipt", "StorePromise", "SupplierAgreement", "PracticeDeparture", "DeliverySignature",
                 "PracticeCounteroffer", "PracticeReceiptCorrection", "LotAPI", "ReceivingAPI", "DepartureAPI",
                 "PracticeReceivingAPI", "InspectionDecision", "InspectionReportEvent", "InspectionAPI"):
        dest = f"/tmp/Holiday.{name}.cls"
        docker("cp", str(ROOT / "src/Holiday" / f"{name}.cls"), f"{sco}:{dest}")
        lines += checked(f'$system.OBJ.Load("{dest}","ck")')
    inventory = "SC_Data.ProductInventory"
    snapshot_inventory = "SC_Data.HolidaySnapshotInventory"
    pickable_inventory = "SC_Data.HolidayPickableInventory"
    lines += [
        'if \'##class(%Dictionary.CompiledClass).%ExistsId("Holiday.LotAPI") write "Dispatch class missing in SC",! halt',
        'set ^Holiday.Config("inspectionPlan")=' + literal(json.dumps(
            json.loads((ROOT / "data/inspection/lots.json").read_text(encoding="utf-8")), separators=(",", ":"))),
        'set ^Holiday.Config("crewReports")=' + literal(json.dumps(
            json.loads((ROOT / "data/inspection/crew-reports.json").read_text(encoding="utf-8")), separators=(",", ":"))),
        'set ^Holiday.Config("nextLotSQL")=' + literal(" ".join(QUERY.split()).replace(inventory, pickable_inventory)),
        'set ^Holiday.Config("incomingStockSQL")=' + literal(sql_text("incoming_stock.sql")),
        'set ^Holiday.Config("supplierPerformanceSQL")=' + literal(sql_text("supplier_performance.sql")),
        'set ^Holiday.Config("supplierLateReceiptSQL")=' + literal(sql_text("supplier_late_receipts.sql")),
        'set ^Holiday.Config("expirySummarySQL")=' + literal(sql_text("expiry_products.sql")),
        'set ^Holiday.Config("expiryLotsSQL")=' + literal(sql_text("expiry_detail.sql")),
        'set ^Holiday.Config("basketLotsSQL")=' + literal(sql_text("basket_lots.sql").replace(inventory, pickable_inventory)),
        'set ^Holiday.Config("basketPlan")=' + literal(json.dumps(basket_plan(), separators=(",", ":"))),
        'set orders=##class(%Stream.FileCharacter).%New()',
        *checked('orders.LinkToFile("/tmp/holiday-open-orders.json")'),
        'set snapshot=""',
        "while 'orders.AtEnd { set snapshot=snapshot_orders.Read(32000) }",
        'set ^Holiday.Config("openOrderSnapshot")=snapshot',
    ]
    # The packing desk and expiry cube explicitly describe the Dec 11 snapshot.
    # Later physical receipts belong to native stock and the forward-looking shipping plan.
    for view, query in (
        ("HolidaySnapshotInventory", "SELECT i.uid, i.productId, i.siteLocationId, i.quantity, i.quantityUom, "
         "i.expirationDate FROM SC_Data.ProductInventory i WHERE NOT EXISTS "
         "(SELECT 1 FROM Holiday.ReceivingReceipt r WHERE r.lotId=i.uid)"),
        ("HolidayHeldInventory", "SELECT h.lotId, SUM(CASE WHEN h.countedHoldUnits IS NULL THEN 1 ELSE 0 END) AS fullHolds, "
         "SUM(COALESCE(h.countedHoldUnits,0)) AS heldUnits FROM Holiday.InspectionDecision h "
         "WHERE h.decision='hold' GROUP BY h.lotId"),
        ("HolidayPickableInventory", "SELECT i.uid, i.productId, i.siteLocationId, "
         "(i.quantity-COALESCE(h.heldUnits,0)) AS quantity, i.quantityUom, i.expirationDate "
         "FROM SC_Data.HolidaySnapshotInventory i LEFT JOIN SC_Data.HolidayHeldInventory h ON h.lotId=i.uid "
         "WHERE h.lotId IS NULL OR (h.fullHolds=0 AND h.heldUnits<i.quantity)"),
        ("HolidaySupplierReceipts", sql_text("supplier_receipts.sql")),
        ("HolidayExpiryLots", sql_text("expiry_lots.sql").replace(inventory, snapshot_inventory)),
    ):
        ddl = "CREATE VIEW SC_Data." + view + " AS " + query
        lines += [
            'set ddl=##class(%SQL.Statement).%ExecDirect(,' + literal(ddl) + ')',
            f'if ddl.%SQLCODE<0 write "{view} creation failed: ",ddl.%Message,! halt',
        ]
    lines += [
        "tstart", "set stmt=##class(%SQL.Statement).%New(),stmt.%SelectMode=1",
        *incoming_fixture_statements(sco),
        'set repaired=##class(Holiday.InspectionAPI).ReconcileLegacy()',
        'if repaired write "Restored counted quarantines on ",repaired," legacy inspection decisions.",!',
        "tcommit",
        'zn "%SYS"',
        'do ##class(%SYS.Namespace).GetAllNSInfo("SC",.ns)',
        'set g=ns("GlobalDB","Resource"),r=ns("RoutineDB","Resource"),resources=g_":R"',
        'if r\'=g set resources=resources_","_r_":R"',
    ]
    lines += checked('##class(Security.Roles).Create("HolidayPackingDesk","Holiday planning and receiving",resources,"")')
    lines += checked('##class(Security.Roles).Create("HolidayReceiptWriter","Record confirmed SCO receipts",g_":RW","HolidayPackingDesk")')
    lines += checked('##class(Security.Roles).Create("HolidayDepartureWriter","Record rehearsal shipment lines",g_":RW","HolidayPackingDesk")')
    lines += checked('##class(Security.Roles).Create("HolidayPracticeReceiver","Record rehearsal receiving checks",g_":RW","HolidayPackingDesk")')
    lines += checked('##class(Security.Roles).Create("HolidayInspector","Record warehouse lot inspection decisions",g_":RW","HolidayPackingDesk")')
    lines += [
        # IRIS resolves the dispatch class under the gateway login, before applying app roles.
        'set gatewayRole="HolidayGatewayDispatch"',
        *checked('##class(Security.Roles).Create(gatewayRole,"Read Holiday REST class",r_":R","")'),
        'set user("Password")=' + literal(password) + ',user("ChangePassword")=0',
        *checked('##class(Security.Users).Modify("CSPSystem",.user)'),
        *checked('##class(Security.Users).AddRoles("CSPSystem",.gatewayRole)'),
        'set app("NameSpace")="SC",app("DispatchClass")="Holiday.LotAPI",app("Enabled")=1',
        'set app("AutheEnabled")=64,app("MatchRoles")=":HolidayPackingDesk",app("CSPZENEnabled")=1',
        *checked('##class(Security.Applications).Create("/csp/holiday",.app)'),
        *checked('##class(Security.Applications).Get("/csp/holiday",.actual)'),
        'if \'$get(actual("CSPZENEnabled")) write "Web dispatch disabled for /csp/holiday",! halt',
        'if ($zconvert($get(actual("NameSpace")),"U")\'="SC")!($get(actual("DispatchClass"))\'="Holiday.LotAPI")!(\'$get(actual("Enabled"))) write "Invalid REST app registration",! halt',
        'set app("DispatchClass")="Holiday.ReceivingAPI",app("MatchRoles")=":HolidayReceiptWriter"',
        *checked('##class(Security.Applications).Create("/csp/holiday/receiving",.app)'),
        'set app("DispatchClass")="Holiday.DepartureAPI",app("MatchRoles")=":HolidayDepartureWriter"',
        *checked('##class(Security.Applications).Create("/csp/holiday/challenge/main-street/departure",.app)'),
        'set app("DispatchClass")="Holiday.PracticeReceivingAPI",app("MatchRoles")=":HolidayPracticeReceiver"',
        *checked('##class(Security.Applications).Create("/csp/holiday/challenge/main-street/receiving",.app)'),
        'set app("DispatchClass")="Holiday.InspectionAPI",app("MatchRoles")=":HolidayInspector"',
        *checked('##class(Security.Applications).Create("/csp/holiday/warehouse/inspections",.app)'),
        'set ^%ISCLOG=2',
        'zn "SC"',
    ]
    grants = ["SELECT ON SC_Data." + table for table in (
        "Product", "ProductInventory", "SupplyShipment", "SupplyShipmentLine", "Supplier",
        "HolidaySupplierReceipts", "HolidayExpiryLots", "HolidaySnapshotInventory", "HolidayPickableInventory",
        "SalesShipment", "SalesShipmentLine", "SalesOrderLine")]
    grants.extend(("SELECT ON Holiday.ReceivingReceipt", "SELECT ON Holiday.StorePromise", "SELECT ON Holiday.SupplierAgreement"))
    statements = [f"GRANT {grant} TO HolidayPackingDesk" for grant in grants]
    statements.append("GRANT SELECT ON Holiday.InspectionDecision TO HolidayPackingDesk")
    statements.append("GRANT SELECT ON SC_Data.HolidayHeldInventory TO HolidayPackingDesk")
    statements.append("GRANT SELECT, INSERT ON Holiday.InspectionReportEvent TO HolidayInspector")
    statements.append("GRANT SELECT ON SC_Data.Issue TO HolidayInspector")
    statements.append("GRANT INSERT, UPDATE ON Holiday.InspectionDecision TO HolidayInspector")
    statements.extend(f"GRANT INSERT ON {table} TO HolidayReceiptWriter"
                      for table in ("SC_Data.ProductInventory", "Holiday.ReceivingReceipt", "Holiday.StorePromise", "Holiday.SupplierAgreement"))
    statements.append("GRANT SELECT ON Holiday.PracticeDeparture TO HolidayDepartureWriter")
    statements.append("GRANT SELECT, INSERT, UPDATE ON Holiday.PracticeCounteroffer TO HolidayPracticeReceiver")
    statements.append("GRANT SELECT, INSERT ON Holiday.PracticeReceiptCorrection TO HolidayPracticeReceiver")
    statements.append("GRANT SELECT, INSERT ON Holiday.DeliverySignature TO HolidayDepartureWriter")
    statements.extend(f"GRANT INSERT ON {table} TO HolidayDepartureWriter"
                      for table in ("Holiday.PracticeDeparture", "SC_Data.SalesOrder", "SC_Data.SalesShipment", "SC_Data.SalesShipmentLine"))
    for grant in statements:
        lines += [
            'set grant=##class(%SQL.Statement).%ExecDirect(,' + literal(grant) + ')',
            'if grant.%SQLCODE<0 write "Grant failed: ",grant.%Message,! halt',
        ]
    lines += ['write "HOLIDAY_READY|",$namespace,!', "halt"]
    print("Loading the warehouse's 120 inventory lots, purchase orders and 1,777 inbound shipments...", flush=True)
    result = session(sco, "\n".join(lines) + "\n", timeout=300)
    output = result.stdout.replace(password, "[redacted]")
    if (result.returncode or "HOLIDAY_READY|SC" not in output
            or re.search(r"<(?:UNDEFINED|SYNTAX|OBJECT DISPATCH|PROTECT|INVALID OREF|METHOD DOES NOT EXIST)>", output)):
        raise RuntimeError("REST installation failed.\n" + output[-8000:])


def start_gateway(cleanup, network, password):
    gateway = container(cleanup, network, GATEWAY_IMAGE, "--init", *http_health(DESK_PROBE),
                        "-p", "127.0.0.1::80",
                        "-e", "ISC_CSP_CONF_FILE=/tmp/holiday-CSP.conf",
                        "-e", "ISC_CSP_INI_FILE=/tmp/holiday-CSP.ini")
    with tempfile.TemporaryDirectory() as directory:
        for name, data in [("CSP.conf", APACHE_CONF), ("CSP.ini", GATEWAY_INI.format(password=password))]:
            file = Path(directory) / name
            file.write_text(data, encoding="utf-8", newline="\n")
            docker("cp", str(file), f"{gateway}:/tmp/holiday-{name}")
        challenge_file = Path(directory) / "main-street.html"
        challenge_file.write_text(challenge_page(), encoding="utf-8", newline="\n")
        docker("cp", str(challenge_file), f"{gateway}:/tmp/holiday-main-street.html")
    docker("cp", str(PAGE_FILE), f"{gateway}:/tmp/holiday-warehouse.html")
    docker("cp", str(A3_PAGE_FILE), f"{gateway}:/tmp/holiday-a3-inspection.html")
    docker("cp", str(CHALLENGE_VIDEO), f"{gateway}:/tmp/{CHALLENGE_VIDEO.name}")
    docker("start", gateway)
    port = docker("port", gateway, "80/tcp").split(":")[-1]
    return gateway, f"http://127.0.0.1:{int(port)}"


def report_routing_error(sco, gateway, password):
    """Collect the disposable instance's routing messages before the containers are removed."""
    server_log = subprocess.run(
        ["docker", "exec", sco, "tail", "-n", "200", "/usr/irissys/mgr/messages.log"],
        capture_output=True, text=True, timeout=10,
    )
    for line in server_log.stdout.splitlines():
        if any(marker in line for marker in ("Holiday supplier scorecard [", "Holiday inventory expiry query:",
                                              "Holiday basket capacity:", "Holiday recovery plan:")):
            print(line.replace(password, "[redacted]")[:1600], flush=True)
    score_probe = [
        'set q=##class(%SQL.Statement).%New(),q.%SelectMode=1',
        'set sc=q.%Prepare(^Holiday.Config("supplierPerformanceSQL"))',
        'if sc\'=1 write "SCORE_PROBE|prepare: ",$system.Status.GetErrorText(sc),! halt',
        'set rs=q.%Execute("LOC-WARE-001","2026-12-12 00:00:00")',
        'if rs.%SQLCODE<0 write "SCORE_PROBE|execute: ",rs.%SQLCODE," ",rs.%Message,! halt',
        'set n=0 for  quit:\'rs.%Next()  set n=n+1',
        'write "SCORE_PROBE|admin fetch: ",rs.%SQLCODE," ",rs.%Message,"; supplier rows=",n,!', "halt",
    ]
    probe = session(sco, "\n".join(score_probe) + "\n")
    for line in probe.stdout.splitlines():
        if line.startswith("SCORE_PROBE|"):
            print(line.replace(password, "[redacted]")[:1500], flush=True)
    sql = ("SELECT TOP 15 Category, Message FROM %Library.SysLogTable "
           "WHERE Category LIKE 'CSP%' ORDER BY ID DESC")
    commands = ['zn "%SYS"', 'set rs=##class(%SQL.Statement).%ExecDirect(,' + literal(sql) + ')',
                'while rs.%Next() { write "CSP_LOG|",rs.%GetData(1),"|",rs.%GetData(2),! }', "halt"]
    result = session(sco, "\n".join(commands) + "\n")
    messages = [line for line in result.stdout.splitlines() if line.startswith("CSP_LOG|")]
    if messages:
        print("IRIS CSP messages, newest first:", flush=True)
    else:
        print("No IRIS CSP messages were available for this request.", flush=True)
    gateway_log = subprocess.run(["docker", "exec", gateway, "tail", "-n", "25",
                                  "/opt/webgateway/bin/CSP.log"], capture_output=True, text=True, timeout=10)
    gateway_lines = [line for line in gateway_log.stdout.splitlines()
                     if re.search(r"error|fail|denied|disabled|cannot|unable", line, re.I)]
    for line in messages + gateway_lines:
        if not re.search(r"authorization|cookie|password\s*[:=]", line, re.I):
            print(line.replace(password, "[redacted]")[:500], flush=True)


def read_response(client, url, *, timeout=5):
    try:
        response = client.open(url, timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        return response.status, response.headers.get_content_type(), response.read()


def request_when_ready(client, url):
    deadline = time.monotonic() + 90
    while True:
        try:
            status, content_type, body = read_response(client, url)
            if status not in (502, 503, 504) or time.monotonic() >= deadline:
                return status, content_type, body
        except (URLError, TimeoutError, ConnectionError):
            if time.monotonic() >= deadline:
                raise
        time.sleep(1)


def check_json(client, origin, path, expected_status, expected_fields, *, log_body=True):
    status, content_type, body = request_when_ready(client, origin + path)
    if status != expected_status or content_type != "application/json":
        raise RuntimeError(f"GET {path} expected JSON HTTP {expected_status}, "
                           f"received {status} {content_type}: {body[:500]!r}")
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise RuntimeError(f"GET {path} expected a JSON object, got {type(payload).__name__}.")
    for field, expected in expected_fields.items():
        if field not in payload:
            raise RuntimeError(f"GET {path} is missing field {field}.")
        actual = payload[field]
        if actual == expected:
            continue
        if isinstance(expected, list) and isinstance(actual, list):
            if len(expected) != len(actual):
                raise RuntimeError(f"GET {path} expected {len(expected)} {field} entries, received {len(actual)}.")
            index = next(i for i in range(len(expected)) if expected[i] != actual[i])
            field, expected, actual = f"{field}[{index}]", expected[index], actual[index]
        raise RuntimeError(f"GET {path} field {field} expected {repr(expected)[:320]}, got {repr(actual)[:320]}.")
    print(f"HTTP {status} {path}", flush=True)
    if log_body:
        print(json.dumps(payload), flush=True)
    return payload


def verify_recovery(client, origin):
    source = recovery_source()
    cases = [
        ("week", 0, "", "", 59, 77),
        ("week", 30, "", "", 72, 77),
        ("week", 45, "", "", 76, 77),
        ("week", 46, "", "", 77, 77),
        ("week", 90, "", "", 77, 77),
        ("week", 0, "fc94b526-da28-40a7-94d3-beedbe5f10e9", "", 58, 77),
        ("extended", 0, "", "", 92, 200),
        ("extended", 0, "", "88632401-7018-4dd3-ae68-ba87e11a1e37", 93, 200),
    ]
    for window, packs, protect, earlier, ready, total in cases:
        route = RECOVERY_ROUTE + f"?window={window}&packs={packs}&protect={protect}&earlier={earlier}"
        expected = recovery_plan(source, window, packs, protect, earlier)
        result = check_json(client, origin, route, 200, expected, log_body=False)
        if (result["ready"], result["total"]) != (ready, total):
            raise RuntimeError(f"{route} expected {ready}/{total} orders ready.")
    for invalid in ("window=unknown", "packs=-1", "packs=91", "protect=missing", "earlier=missing"):
        check_json(client, origin, RECOVERY_ROUTE + "?" + invalid, 400, {"error": "invalid_recovery_scenario"})
    print("Verified order recovery on IRIS: 59/77 orders packable from stock; 72/77 with 30 simulated "
          "packs, 76/77 with 45 and 77/77 with 46; priority trade-off 58/77; "
          "dispatch change 92/200 to 93/200.", flush=True)


def post_json(origin, path, payload, status=None, *, headers=None):
    envelope = {"Content-Type": "application/json", "X-Holiday-Receiving": "1", "Origin": origin}
    if headers is not None:
        envelope.update(headers)
    request = Request(origin + path, json.dumps(payload).encode(), headers=envelope, method="POST")
    # Practice writes can wait for another request to finish recording the same attempt.
    timeout = 30 if path.startswith((CHALLENGE_ROUTE + "/departure/", CHALLENGE_ROUTE + "/receiving/")) else 5
    code, content_type, data = read_response(build_opener(ProxyHandler({})), request, timeout=timeout)
    if content_type != "application/json" or (status is not None and code != status):
        raise RuntimeError(f"POST {path} expected {status}, got {code} {content_type}: {data[:300]!r}")
    return code, json.loads(data)


def remove_verification_rows(sco, rows):
    """Restore only the test's inserted keys before using the disposable demo."""
    commands = ["tstart"]
    for table, key, ids in rows:
        params = ",".join("?" for _ in ids)
        args = ",".join(literal(value) for value in ids)
        query = f"DELETE FROM {table} WHERE {key} IN ({params})"
        commands += [f"set del=##class(%SQL.Statement).%ExecDirect(,{literal(query)},{args})",
                     f'if (del.%SQLCODE<0)!(del.%ROWCOUNT\'={len(ids)}) trollback write "Test cleanup failed: ",del.%Message,! halt']
    commands += ['tcommit', 'write "VERIFICATION_ROWS_REMOVED",!', 'halt']
    cleared = session(sco, "\n".join(commands) + "\n")
    if cleared.returncode or "VERIFICATION_ROWS_REMOVED" not in cleared.stdout.splitlines():
        raise RuntimeError("Could not restore the disposable fixture: " + cleared.stdout[-1000:])


def verify_receiving(sco, origin):
    """Write only uniquely named verification lots to this disposable instance."""
    client = build_opener(ProxyHandler({}))
    source, inbound = recovery_source(), inbound_shipments()
    for window, metrics in (("week", (59, 77, 10)), ("extended", (92, 200, 26))):
        expected = receiving_rank(source, inbound, [], window)
        result = check_json(client, origin, QUEUE_ROUTE + "?window=" + window, 200, expected, log_body=False)
        if len(result["shipments"]) != 110 or (result["ready"], result["total"], result["improving"]) != metrics:
            raise RuntimeError(f"Unexpected receiving rank for {window}.")
    check_json(client, origin, QUEUE_ROUTE + "?window=unknown", 400, {"error": "invalid_receiving_window"})
    shipment = "313fe7b5-b269-44cf-b499-28260d37ac9b"
    prefix = "VERIFY-" + uuid.uuid4().hex[:10] + "-"
    eligible = {"shipmentId": shipment, "lineId": shipment + "-20", "lotId": prefix + "GOOD", "qty": 46,
                "receivedOn": "2026-12-15", "expiry": "2028-12-15"}

    post = partial(post_json, origin, RECEIPTS_ROUTE)
    post(eligible, 403, headers={"Origin": "https://foreign.invalid"})
    post(eligible, 403, headers={"X-Holiday-Receiving": ""})
    post(eligible, 415, headers={"Content-Type": "text/plain"})
    post({**eligible, "qty": 0}, 400)
    post({**eligible, "lotId": source["lots"][0]["id"]}, 409)
    outside = {**eligible, "lotId": prefix + "OUTSIDE", "qty": 1, "receivedOn": "2027-01-15"}
    post(outside, 400)
    post({**outside, "confirmReceivedOn": "2027-01-14"}, 400)
    check_json(client, origin, QUEUE_ROUTE + "?window=extended", 200,
               {"ready": 92, "improving": 26, "receipts": []}, log_body=False)
    short = {**eligible, "lotId": prefix + "SHORT", "expiry": "2027-01-05"}
    late = {**eligible, "lotId": prefix + "LATE", "qty": 1, "receivedOn": "2026-12-21"}
    post(short, 201)
    post(late, 400)
    post({**late, "confirmReceivedOn": "2026-12-18"}, 400)
    post({**late, "confirmReceivedOn": late["receivedOn"], "reviewedReceiptCount": 0}, 409)
    check_json(client, origin, QUEUE_ROUTE, 200, {"assumedReceiptFloor": "2026-12-15"}, log_body=False)
    post({**late, "confirmReceivedOn": late["receivedOn"], "reviewedReceiptCount": 1}, 201)
    post(late, 200)
    check_json(client, origin, QUEUE_ROUTE, 200, {"assumedReceiptFloor": late["receivedOn"]}, log_body=False)
    check_json(client, origin, RECOVERY_ROUTE, 200, {"ready": 59, "total": 77}, log_body=False)
    with ThreadPoolExecutor(2) as workers:
        responses = list(workers.map(post, (eligible, eligible)))
    if sorted((s, r.get("duplicate")) for s, r in responses) != [(200, True), (201, False)]:
        raise RuntimeError(f"Concurrent confirmation did not record the lot exactly once: {responses!r}")
    if any(r.get("receipt") != {**eligible, "part": "PART001"} for _, r in responses):
        raise RuntimeError("Receipt response lost the recorded shipment line or lot details.")
    post({**eligible, "qty": 47}, 409)
    final = check_json(client, origin, RECOVERY_ROUTE, 200, {"ready": 77, "total": 77}, log_body=False)
    snowcap = next(o for o in final["orders"] if o["id"] == "ed886607-4d04-42a2-9acd-e4cfc6964f7e")
    cane = next(p for p in snowcap["picks"] if p["part"] == "PART001")
    if (not snowcap["ready"] or cane["lotId"] != eligible["lotId"] or cane["qty"] != 1 or cane["simulated"]
            or cane["lineId"] != eligible["lineId"] or cane["shipmentId"] != shipment):
        raise RuntimeError(f"Snowcap did not receive its traceable physical candy-cane pick: {cane!r}")

    # Two different lots compete for the final quantity on the same line.
    remaining = 160 - (short["qty"] + late["qty"] + eligible["qty"])
    contenders = [{**eligible, "qty": remaining, "lotId": prefix + suffix} for suffix in ("LAST-A", "LAST-B")]
    with ThreadPoolExecutor(2) as workers:
        races = list(workers.map(post, contenders))
    if sorted(code for code, _ in races) != [201, 409]:
        raise RuntimeError(f"Concurrent receipts exceeded the shipment line: {races!r}")
    stored = [short, late, eligible, next(resp["receipt"] for code, resp in races if code == 201)]
    confirmed = [{**r, "part": "PART001"} for r in stored]
    check_json(client, origin, QUEUE_ROUTE, 200, receiving_rank(source, inbound, confirmed), log_body=False)
    post(eligible, 200)
    # Snapshot endpoints still describe the recorded December 11 stock.
    check_json(client, origin, BASKET_ROUTE, 200, {"capacity": 35}, log_body=False)
    check_json(client, origin, EXPIRY_ROUTE, 200, {"onHandUnits": 122783}, log_body=False)

    lot_ids = [r["lotId"] for r in stored]
    remove_verification_rows(sco, [("SC_Data.ProductInventory", "uid", lot_ids),
                                   ("Holiday.ReceivingReceipt", "lotId", lot_ids)])
    check_json(client, origin, QUEUE_ROUTE, 200, {"ready": 59, "receipts": []}, log_body=False)
    print("Verified receiving queue on IRIS: 10/110 improve weekly coverage; 26/110 improve the extended plan. "
          "Short-dated and late receipts kept 59/77; 46 eligible physical packs covered 77/77 including Snowcap. "
          "Concurrent retries recorded one native lot; competing partial receipts respected the 160-pack line. "
          "Verification receipts removed from the demo.", flush=True)


def verify_promises(sco, origin):
    """Exercise both saved physical lots and commitments awaiting an inbound shipment."""
    client = build_opener(ProxyHandler({}))
    golden = "a4d7b9fc-95b6-4c94-b1f9-dbc8a34f44d0"
    hilltop_id = "acae8c74-591d-42b8-9944-dbdf97470e04"
    comparison = PROMISES_ROUTE + "?window=extended&shipmentId=" + golden
    baseline = check_json(client, origin, comparison, 200,
                          {"baselineReady": 92, "total": 200, "promises": []}, log_body=False)
    for policy, targets in (("dispatch", (157, 74, 9)), ("keepAll", (148, 56, 0))):
        row = baseline[policy]
        if (row["ready"], len(row["gained"]), len(row["lost"])) != targets:
            raise RuntimeError(f"Unexpected Golden Oven {policy} comparison.")
    if hilltop_id not in {row["id"] for row in baseline["dispatch"]["lost"]}:
        raise RuntimeError("Dispatch comparison omitted Hilltop's displaced December 24 order.")
    post = partial(post_json, origin, PROMISES_ROUTE)
    physical = {"orderId": hilltop_id, "window": "extended", "shipmentId": ""}
    post(physical, 403, headers={"X-Holiday-Receiving": ""})
    post({**physical, "window": "unknown"}, 400)
    post({**physical, "window": "week"}, 409)
    with ThreadPoolExecutor(2) as workers:
        saves = list(workers.map(post, (physical, physical)))
    outcomes = [(code, value.get("duplicate"), value.get("error")) for code, value in saves]
    if {(code, duplicate) for code, duplicate, _ in outcomes} != {(200, True), (201, False)}:
        raise RuntimeError(f"Concurrent requests did not create exactly one store promise: {outcomes!r}")
    hilltop = saves[0][1]["promise"]
    if hilltop != saves[1][1]["promise"] or not hilltop["picks"] or hilltop["shipDate"] != "2026-12-24":
        raise RuntimeError("Hilltop's saved promise lost its original date or lot assignments.")
    post({**physical, "shipmentId": golden}, 409)

    # Hilltop's December 24 picks must remain reserved in the shorter planning window too.
    week = check_json(client, origin, RECOVERY_ROUTE, 200, {}, log_body=False)
    usage = Counter()
    for order in [hilltop, *week["orders"]]:
        for pick in order["picks"]:
            usage[pick["lotId"]] += pick["qty"]
    if any(usage[lot["id"]] > lot["qty"] for lot in recovery_source()["lots"]):
        raise RuntimeError("The weekly plan reused stock reserved for Hilltop.")

    protected = check_json(client, origin, comparison, 200, {}, log_body=False)
    if hilltop_id in {o["id"] for o in protected["keepSaved"]["lost"]}:
        raise RuntimeError("The protected plan displaced a saved promise.")
    conditional_id = "15e652b1-23b2-48c8-b05b-d64a0c9def4e"  # Main Street Market, December 17
    if conditional_id not in {o["id"] for o in protected["eligible"]["conditional"]}:
        raise RuntimeError("Golden Oven's projected candy-cane line should cover Main Street Market.")
    conditional = {"orderId": conditional_id, "window": "extended", "shipmentId": golden}
    post({**conditional, "shipmentId": ""}, 409)
    _, result = post(conditional, 201)
    if post(conditional, 200)[1]["promise"] != result["promise"]:
        raise RuntimeError("Retry of a shipment-backed promise changed its saved assignments.")

    def promise_status(dashboard, order_id):
        return next(row for row in dashboard["promises"] if row["orderId"] == order_id)

    initial = check_json(client, origin, comparison, 200, {}, log_body=False)
    if promise_status(initial, conditional_id)["status"] != "awaiting":
        raise RuntimeError("A commitment backed by an unconfirmed shipment must await receiving.")
    receipt_post = partial(post_json, origin, RECEIPTS_ROUTE)
    lot_ids = []
    prefix = "PROMISE-VERIFY-" + uuid.uuid4().hex[:10]

    def receive(shipment, line, qty, suffix, expiry):
        lot_id = prefix + suffix
        receipt_post({"shipmentId": shipment, "lineId": line, "lotId": lot_id,
                      "qty": qty, "receivedOn": "2026-12-15", "expiry": expiry}, 201)
        lot_ids.append(lot_id)

    receive(golden, golden + "-10", 1, "-SHORT", "2026-12-17")
    incomplete = check_json(client, origin, comparison, 200, {}, log_body=False)
    risk = promise_status(incomplete, conditional_id)
    if risk["status"] != "atRisk" or not any(s["part"] == "PART001" and s["qty"] == 2 for s in risk["shortages"]):
        raise RuntimeError(f"A partial short-dated receipt needs a named shortage and alternative: {risk!r}")
    receive(golden, golden + "-10", 1, "-FIRST", "2027-02-01")
    risk = promise_status(check_json(client, origin, comparison, 200, {}, log_body=False), conditional_id)
    if risk["status"] != "atRisk" or not any(s["part"] == "PART001" and s["qty"] == 1 for s in risk["shortages"]):
        raise RuntimeError("One eligible pack must reduce Main Street's shortage to a single candy-cane pack.")
    alternate_id = risk["alternatives"][0]["id"]
    alternate = next(s for s in inbound_shipments() if s["id"] == alternate_id)
    alternate_line = next(line["id"] for line in alternate["lines"] if line["part"] == "PART001")
    receive(alternate_id, alternate_line, 1, "-ALTERNATE", "2027-02-01")
    complete = check_json(client, origin, PROMISES_ROUTE + "?window=extended", 200, {}, log_body=False)
    if len(complete["promises"]) != 2 or any(p["status"] != "covered" for p in complete["promises"]):
        raise RuntimeError("Both store promises should have physical coverage after the eligible delivery.")
    board = check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {}, log_body=False)
    tickets = {o["id"]: o for o in board["orders"]}
    if tickets[hilltop_id]["picks"] != hilltop["picks"]:
        raise RuntimeError("Receiving changed Hilltop's original physical pick ticket.")
    ticket = tickets[conditional_id]
    if (not ticket["ready"] or any(p["simulated"] for p in ticket["picks"])
            or {p["lotId"] for p in ticket["picks"] if p["part"] == "PART001"} != set(lot_ids[1:])):
        raise RuntimeError("A resolved shipment-backed promise needs a traceable warehouse pick ticket.")
    remove_verification_rows(sco, [("Holiday.StorePromise", "orderId", [hilltop_id, conditional_id]),
                                   ("SC_Data.ProductInventory", "uid", lot_ids),
                                   ("Holiday.ReceivingReceipt", "lotId", lot_ids)])
    check_json(client, origin, comparison, 200, {"promises": [], "baselineReady": 92}, log_body=False)
    print("Verified saved store promises on IRIS: Golden Oven dispatch 157/200 (+74, -9); "
          "keep all current picks 148/200 (+56, -0). Hilltop retained its December 24 lots across windows. "
          "A shipment-backed promise showed risk after a short-dated partial delivery and a physical pick "
          "after qualifying stock arrived. Concurrent saves stored one promise. Demo fixture restored.", flush=True)


def verify_order_recovery(sco, origin):
    client = build_opener(ProxyHandler({}))
    golden = "a4d7b9fc-95b6-4c94-b1f9-dbc8a34f44d0"
    cocoa = "99571a54-2447-4517-bc51-04cd31d803c3"
    hilltop = "acae8c74-591d-42b8-9944-dbdf97470e04"
    northpoint = "e7ffbddd-8c73-447b-bf22-59daada08ebb"
    path = ORDER_RECOVERY_ROUTE + f"?window=extended&shipmentId={golden}&orderId={northpoint}"
    check_json(client, origin, ORDER_RECOVERY_ROUTE, 400, {"error": "invalid_order_recovery"})
    _, saved = post_json(origin, PROMISES_ROUTE, {"orderId": hilltop, "window": "extended", "shipmentId": ""}, 201)
    report = check_json(client, origin, path, 200,
                        {"stockReady": 92, "stockCovered": True, "primaryReady": 157, "primaryCovered": False},
                        log_body=False)
    alternative = report["options"][0]
    if (alternative["id"] != cocoa or alternative["aloneReady"] != 92 or not alternative["aloneCovered"]
            or alternative["combinedReady"] != 200 or alternative["lost"] or len(alternative["gained"]) != 43
            or northpoint not in {order["id"] for order in alternative["gained"]}
            or [(s["part"], s["qty"]) for s in report["shortages"]] != [("PART004", 1)]):
        raise RuntimeError("Northpoint's two-shipment forecast did not recover the order and retain Hilltop.")
    if [(line["part"], line["remaining"]) for line in alternative["lines"]] != [("PART004", 460)]:
        raise RuntimeError("Northpoint's recovery did not identify the 460-unit Cocoa Ridge cookie line.")
    check_json(client, origin, QUEUE_ROUTE, 200, {"receipts": []}, log_body=False)

    prefix = "NORTHPOINT-" + uuid.uuid4().hex[:8]
    lot_ids = []
    def receive(shipment, line, quantity, suffix):
        lot_id = prefix + suffix
        post_json(origin, RECEIPTS_ROUTE,
                  {"shipmentId": shipment, "lineId": line, "qty": quantity, "lotId": lot_id,
                   "receivedOn": "2026-12-15", "expiry": "2027-02-01"}, 201)
        lot_ids.append(lot_id)

    for line in report["primary"]["lines"]:
        receive(golden, line["id"], line["remaining"], "-" + line["part"])
    physical = check_json(client, origin, path, 200,
                          {"stockReady": 157, "stockCovered": False, "primaryReady": 157}, log_body=False)
    if physical["primary"]["pending"] or physical["options"][0]["combinedReady"] != 200:
        raise RuntimeError("The recovery forecast counted the received Golden Oven shipment twice.")
    line_id = alternative["lines"][0]["id"]
    receive(cocoa, line_id, 1, "-COOKIE-ONE")
    check_json(client, origin, path, 200, {"stockCovered": True, "primaryCovered": True, "options": []},
               log_body=False)
    receive(cocoa, line_id, 459, "-COOKIE-BALANCE")
    check_json(client, origin, path, 200,
               {"stockReady": 200, "stockCovered": True, "primaryReady": 200, "options": []}, log_body=False)
    board = check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"ready": 200}, log_body=False)
    tickets = {order["id"]: order["picks"] for order in board["orders"]}
    cookie_lots = {p["lotId"] for p in tickets[northpoint] if p["part"] == "PART004"}
    if (not cookie_lots.intersection(lot_ids[-2:]) or any(p["simulated"] for p in tickets[northpoint])
            or tickets[hilltop] != saved["promise"]["picks"]):
        raise RuntimeError("Recovery did not retain Hilltop's lots and trace Northpoint to a confirmed cookie lot.")
    remove_verification_rows(sco, [("Holiday.StorePromise", "orderId", [hilltop]),
                                   ("SC_Data.ProductInventory", "uid", lot_ids),
                                   ("Holiday.ReceivingReceipt", "lotId", lot_ids)])
    check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"ready": 92}, log_body=False)
    print("Verified Northpoint recovery on IRIS: recorded stock 92/200, Golden Oven alone 157/200, "
          "Cocoa Ridge alone 92/200, both projected 200/200 (+43, none displaced). After Golden Oven was "
          "received, one eligible Cocoa Ridge unit recovered Northpoint; receiving the balance covered "
          "200/200 from physical lots and retained Hilltop's original picks. Demo fixture restored.", flush=True)


def verify_delivery_targets(sco, origin):
    client = build_opener(ProxyHandler({}))
    golden = "a4d7b9fc-95b6-4c94-b1f9-dbc8a34f44d0"
    cocoa = "99571a54-2447-4517-bc51-04cd31d803c3"
    hilltop = "acae8c74-591d-42b8-9944-dbdf97470e04"
    northpoint = "e7ffbddd-8c73-447b-bf22-59daada08ebb"
    path = TARGETS_ROUTE + f"?window=extended&shipmentId={golden}&additionalId={cocoa}&orderId={northpoint}"
    check_json(client, origin, path.replace(cocoa, golden), 400, {"error": "invalid_delivery_targets"})
    _, saved = post_json(origin, PROMISES_ROUTE, {"orderId": hilltop, "window": "extended", "shipmentId": ""}, 201)

    def targets(physical_ready, expected):
        result = check_json(client, origin, path, 200,
                            {"total": 200, "stockReady": physical_ready, "fullReady": 200,
                             "targetReady": 200, "targetCovered": True}, log_body=False)
        lines = {line["part"]: line for line in result["lines"]}
        measured = {part: (line["remaining"], line["required"]) for part, line in lines.items()}
        if measured != expected:
            raise RuntimeError(f"Unexpected remaining / required delivery quantities: {measured!r}")
        return lines

    lines = targets(92, {"PART001": (430, 224), "PART011": (220, 3), "PART004": (460, 88)})
    expected_loss = {"PART001": "Main Street Market", "PART011": "Riverbend Pharmacy", "PART004": "Main Street Market"}
    for part, line in lines.items():
        if line["oneLessReady"] != 199 or [row["customer"] for row in line["oneLessLost"]] != [expected_loss[part]]:
            raise RuntimeError(f"Reducing the {part} target by one did not identify the displaced order.")
    check_json(client, origin, QUEUE_ROUTE, 200, {"receipts": []}, log_body=False)
    prefix = "TARGET-" + uuid.uuid4().hex[:8]
    lot_ids = []

    def receive(part, quantity, suffix, expiry="2027-02-01"):
        lot_id = prefix + suffix
        post_json(origin, RECEIPTS_ROUTE,
                  {"shipmentId": lines[part]["shipmentId"], "lineId": lines[part]["id"], "qty": quantity,
                   "lotId": lot_id, "receivedOn": "2026-12-15", "expiry": expiry}, 201)
        lot_ids.append(lot_id)

    receive("PART001", 1, "-SHORT", "2026-12-17")
    targets(92, {"PART001": (429, 224), "PART011": (220, 3), "PART004": (460, 88)})
    receive("PART001", 224, "-CANDY")
    receive("PART011", 3, "-CASHEW")
    receive("PART004", 87, "-COOKIE")
    targets(199, {"PART001": (205, 0), "PART011": (217, 0), "PART004": (373, 1)})
    receive("PART004", 1, "-LAST")
    targets(200, {"PART001": (205, 0), "PART011": (217, 0), "PART004": (372, 0)})
    board = check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"ready": 200}, log_body=False)
    tickets = {order["id"]: order["picks"] for order in board["orders"]}
    if (tickets[hilltop] != saved["promise"]["picks"] or not tickets[northpoint]
            or any(p["simulated"] for picks in tickets.values() for p in picks)
            or not any(p["lotId"] in lot_ids[-2:] for p in tickets[northpoint])):
        raise RuntimeError("The partial receiving targets did not produce physical tickets with Hilltop's lots intact.")
    remove_verification_rows(sco, [("Holiday.StorePromise", "orderId", [hilltop]),
                                   ("SC_Data.ProductInventory", "uid", lot_ids),
                                   ("Holiday.ReceivingReceipt", "lotId", lot_ids)])
    check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"ready": 92}, log_body=False)
    print("Verified partial delivery targets on IRIS: 224/430 candy-cane packs, 3/220 cashew packs, "
          "88/460 cookie packs. One less on each line projected 199/200. A short-dated receipt did not "
          "reduce the target. At 87 eligible cookie packs the recorded plan covered 199; the last pack "
          "made it 200/200 with Northpoint covered and Hilltop's saved lots intact. Demo fixture restored.", flush=True)


def verify_pallet_expiry(sco, origin):
    client = build_opener(ProxyHandler({}))
    golden = "a4d7b9fc-95b6-4c94-b1f9-dbc8a34f44d0"
    cocoa = "99571a54-2447-4517-bc51-04cd31d803c3"
    hilltop = "acae8c74-591d-42b8-9944-dbdf97470e04"
    northpoint = "e7ffbddd-8c73-447b-bf22-59daada08ebb"
    _, saved = post_json(origin, PROMISES_ROUTE, {"orderId": hilltop, "window": "extended", "shipmentId": ""}, 201)
    context = {"primaryId": golden, "additionalId": cocoa, "orderId": northpoint}
    draft = {"shipmentId": cocoa, "lineId": cocoa + "-10", "qty": 88, "receivedOn": "2026-12-15", "expiry": "2027-01-11"}
    def preview(fields, expected=200, **kwargs):
        return post_json(origin, PALLET_PREVIEW_ROUTE, {"window": "extended", **fields}, expected, **kwargs)[1]

    preview(draft, 403, headers={"X-Holiday-Receiving": ""})
    preview({**draft, "orderId": northpoint}, 400)
    preview({**draft, "qty": 461}, 409)
    short = preview({**draft, **context})
    expected_stores = {"Hearthside Gifts", "Evergreen Grocers", "Giftly Online", "Main Street Market"}
    if ((short["stockReady"], short["afterReceiptReady"], short["offeredReady"], short["referenceReady"]) != (92, 92, 196, 200)
            or len(short["lost"]) != 4 or {o["customer"] for o in short["lost"]} != expected_stores
            or {o["shipDate"] for o in short["lost"]} != {"2026-12-28"} or not short["offeredCovered"]
            or short["affectedPromises"] or sorted(row["qty"] for row in short["otherLines"]) != [3, 224]):
        raise RuntimeError("Cookie pallet label did not identify the four displaced orders or the outstanding Golden Oven lines.")
    later = preview({**draft, **context, "expiry": "2027-01-12"})
    if (later["offeredReady"], later["referenceReady"], later["lost"]) != (200, 200, []):
        raise RuntimeError("The later cookie label should retain all orders under the same checklist assumptions.")
    standalone = preview(draft)
    if (standalone["mode"], standalone["offeredReady"], standalone["otherLines"]) != ("pallet", 92, []):
        raise RuntimeError("A preview from ordinary receiving unexpectedly forecast another shipment.")
    check_json(client, origin, QUEUE_ROUTE, 200, {"receipts": []}, log_body=False)

    prefix = "EXPIRY-" + uuid.uuid4().hex[:8]
    ids = [prefix + suffix for suffix in ("-CANDY", "-NUTS", "-COOKIES")]
    for line, qty, lot in [("-10", 224, ids[0]), ("-20", 3, ids[1])]:
        post_json(origin, RECEIPTS_ROUTE, {"shipmentId": golden, "lineId": golden + line, "qty": qty,
                  "lotId": lot, "receivedOn": "2026-12-15", "expiry": "2027-02-01"}, 201)
    draft["lotId"] = ids[2]
    before = preview({**draft, **context})
    if (before["stockReady"], before["afterReceiptReady"], before["offeredReady"], before["otherLines"]) != (157, 196, 196, []):
        raise RuntimeError("The preview counted already received Golden Oven quantities twice.")
    changed = preview({**draft, **context, "expiry": "2027-01-12"})
    if changed["afterReceiptReady"] != 200:
        raise RuntimeError("Changing only the date on the pallet label should recover all 200 orders.")
    # Confirm the shorter label and check its preview against the actual physical allocation.
    post_json(origin, RECEIPTS_ROUTE, draft, 201)
    preview(draft, 409)
    board = check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"ready": 196}, log_body=False)
    missed = {o["id"] for o in board["orders"] if not o["ready"]}
    ticket = next(o for o in board["orders"] if o["id"] == hilltop)
    if missed != {o["id"] for o in before["lost"]} or ticket["picks"] != saved["promise"]["picks"]:
        raise RuntimeError("The recorded cookie receipt disagrees with the preview or changed Hilltop's saved lots.")
    queue = check_json(client, origin, QUEUE_ROUTE, 200, {}, log_body=False)
    if [r["lotId"] for r in queue["receipts"] if r["lotId"] == ids[2]] != [ids[2]] or len(queue["receipts"]) != 3:
        raise RuntimeError("Previewing the draft must never create a warehouse receipt.")
    remove_verification_rows(sco, [("Holiday.StorePromise", "orderId", [hilltop]),
                                   ("SC_Data.ProductInventory", "uid", ids),
                                   ("Holiday.ReceivingReceipt", "lotId", ids)])
    check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"ready": 92}, log_body=False)
    print("Verified pallet expiry preview on IRIS: 88 cookie packs expiring Jan 11 covered 196/200 with the "
          "checklist; Jan 12 covered 200/200. Preview alone recorded no inventory. Confirming Jan 11 "
          "reproduced the four named December 28 short orders and retained Hilltop's lots. Demo fixture restored.", flush=True)


def check_cookie_trace(trace, first_source="laterOffer"):
    expected = [("Lakeview Supermarket", "2026-12-21", "2027-01-12", "2027-01-14"),
                ("Northpoint Foods", "2026-12-23", "2027-01-14", "2027-01-24"),
                ("Evergreen Grocers", "2026-12-27", "2027-01-24", "2027-01-27"),
                ("Main Street Market", "2026-12-28", "2027-01-27", None)]
    if trace["status"] != "linked" or trace["part"] != "PART004" or len(trace["steps"]) != len(expected):
        raise RuntimeError("Expected a four-ticket trace for the fifth gingerbread cookie pack.")
    previous_lot = None
    for step, (store, day, takes_expiry, frees_expiry) in zip(trace["steps"], expected):
        take, release = step["takes"], step["releases"]
        if ((step["order"]["customer"], step["order"]["shipDate"]) != (store, day)
                or take["qty"] != 1 or take["expiry"] != takes_expiry
                or take["source"] != ("warehouse" if previous_lot else first_source)
                or (previous_lot and take["lotId"] != previous_lot)
                or (release and (release["qty"] != 1 or release["source"] != "warehouse"))
                or (release["expiry"] if release else None) != frees_expiry):
            raise RuntimeError(f"The cookie lot exchange on the {store} ticket is incorrect: {step!r}")
        previous_lot = release["lotId"] if release else None


def compare_trace_to_recorded_tickets(trace, board, state, lot_ids=None):
    orders = {row["id"]: row for row in board["orders"]}
    # The two draft lot IDs are placeholders until the receiving clerk scans the labels.
    labels = {"printedOffer": lot_ids[0], "laterOffer": lot_ids[1]} if lot_ids else {}

    def quantities(rows):
        result = Counter()
        for pick in rows:
            lot_id = labels.get(pick.get("source"), pick["lotId"])
            result[(lot_id, pick["expiry"])] += pick["qty"]
        return result

    for step in trace["steps"]:
        live = orders[step["order"]["id"]]
        snapshot = step[state]
        picks = [p for p in live["picks"] if p["part"] == trace["part"]]
        missing = sum(p["qty"] for p in live["shortages"] if p["part"] == trace["part"])
        if (live["ready"] != snapshot["ready"] or missing != snapshot["shortages"]
                or quantities(picks) != quantities(snapshot["picks"])):
            raise RuntimeError(f"The {state} trace differs from {live['customer']}'s recorded cookie picks.")
        if state == "after":
            ticket = step["ticket"]
            parts = {p["part"] for p in live["picks"] + ticket["picks"]}
            if (ticket["lines"] != live["lines"] or
                    any(quantities([p for p in live["picks"] if p["part"] == part]) !=
                        quantities([p for p in ticket["picks"] if p["part"] == part]) for part in parts)):
                raise RuntimeError(f"The full projected ticket differs from {live['customer']}'s recorded ticket.")


def save_test_agreement(client, origin, draft, report):
    step = report["trace"]["steps"][-1]
    expected = {"printedQty": 83, "laterQty": 5, "ready": 200, "orderId": step["order"]["id"],
                "ticket": step["ticket"], "otherLines": report["otherLines"], "baselineLotIds": report["baselineLotIds"]}
    intent = {"id": str(uuid.uuid4()), "draft": draft, "expected": expected}
    verify_path = AGREEMENTS_ROUTE + "?id=" + intent["id"]
    check_json(client, origin, AGREEMENTS_ROUTE, 200, {"agreements": []}, log_body=False)
    check_json(client, origin, verify_path, 404, {"error": "unknown_agreement"}, log_body=False)
    post_json(origin, AGREEMENTS_ROUTE, intent, 403, headers={"X-Holiday-Receiving": ""})
    post_json(origin, AGREEMENTS_ROUTE, {**intent, "expected": {**expected, "laterQty": 4}}, 409)
    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(lambda _: post_json(origin, AGREEMENTS_ROUTE, intent), range(2)))
    if sorted((code, reply["duplicate"]) for code, reply in results) != [(200, True), (201, False)]:
        raise RuntimeError("Concurrent agreement acceptance did not save the terms exactly once.")
    agreement = results[0][1]["agreement"]
    if agreement != results[1][1]["agreement"] or agreement["expected"] != expected or agreement["order"] != step["order"]:
        raise RuntimeError("The agreement does not preserve the projected Main Street ticket and the terms Sam reviewed.")
    check_json(client, origin, AGREEMENTS_ROUTE, 200, {"agreements": [agreement]}, log_body=False)
    check_json(client, origin, verify_path, 200, {"agreement": agreement, "receivedQty": 0, "status": "awaiting",
               "actualReady": 92}, log_body=False)
    return intent, verify_path


def verify_dispatch_evidence(sco, client, origin, path, order_id, prefix, agreement_status="met"):
    shipment = prefix + "-OUT"
    line_ids = [shipment + "-10", shipment + "-20"]
    # The packing fixture imports the open-order snapshot but not the native sales order header.
    header = session(sco, 'set r=##class(%SQL.Statement).%ExecDirect(,"SELECT COUNT(*) FROM SC_Data.SalesOrder WHERE uid=?",'
                     + literal(order_id) + ')\ndo r.%Next()\nwrite "ORDER_COUNT=",r.%GetData(1),!\nhalt\n')
    created_order = "ORDER_COUNT=0" in header.stdout.splitlines()
    if not created_order and "ORDER_COUNT=1" not in header.stdout.splitlines():
        raise RuntimeError("Could not establish the native sales order fixture.")
    for index, (line, product) in enumerate((("10", "PROD003"), ("20", "PROD004"))):
        commands = ["tstart", "set stmt=##class(%SQL.Statement).%New(),stmt.%SelectMode=1"]
        if index == 0:
            if created_order:
                commands += execute_sql("INSERT INTO SC_Data.SalesOrder (uid) VALUES (?)", [order_id])
            commands += execute_sql("INSERT INTO SC_Data.SalesShipment (uid,originLocationId,actualShipDate,status) "
                                    "VALUES (?,?,?,?)", [shipment, WAREHOUSE, "2026-12-28 09:00:00", "Shipped"])
        if index == 0:
            commands += execute_sql("INSERT INTO SC_Data.SalesShipmentLine "
                                    "(uid,salesShipmentId,lineNumber,salesOrderId,salesOrderLineNumber,productId,quantityShipped,unitOfMeasure) "
                                    "VALUES (?,?,?,?,?,?,?,?)", [line_ids[index], shipment, line, order_id, line, product, "1", "Each"])
        else:
            native_line_id = prefix + "-ORDER-LINE"
            commands += execute_sql("INSERT INTO SC_Data.SalesOrderLine (uid,salesOrderId,lineNumber,productId) VALUES (?,?,?,?)",
                                    [native_line_id, order_id, line, product])
            commands += execute_sql("INSERT INTO SC_Data.SalesShipmentLine "
                                    "(uid,salesShipmentId,lineNumber,salesOrderId,salesOrderLineId,productId,quantityShipped,unitOfMeasure) "
                                    "VALUES (?,?,?,?,?,?,?,?)", [line_ids[index], shipment, line, order_id, native_line_id, product, "1", "Each"])
        commands += ["tcommit", 'write "TEST_DISPATCH_RECORDED",!', "halt"]
        written = session(sco, "\n".join(commands) + "\n")
        if "TEST_DISPATCH_RECORDED" not in written.stdout.splitlines():
            details = [line for line in written.stdout.splitlines() if "SQL error" in line or "ERROR #" in line]
            raise RuntimeError("Could not load the disposable sales shipment: " + (" ".join(details) or written.stdout[-1200:]))
        report = check_json(client, origin, path, 200, {"status": agreement_status}, log_body=False)
        outbound = report["dispatch"]
        if ((outbound["status"], outbound["shippedQty"], outbound["orderedQty"]) !=
                (("partial" if index == 0 else "shipped"), index + 1, 2)
                or outbound["shipments"] != [{"id": shipment, "shippedOn": "2026-12-28"}]):
            raise RuntimeError(f"Main Street's matching outbound order lines were not reconciled: {outbound!r}")
        if agreement_status == "variance":
            check_json(client, origin, path + "&view=recovery", 200,
                       {"status": "partialDispatch" if index == 0 else "shipped", "options": []}, log_body=False)
    remove_verification_rows(sco, [("SC_Data.SalesShipmentLine", "uid", line_ids), ("SC_Data.SalesShipment", "uid", [shipment]),
                                   ("SC_Data.SalesOrderLine", "uid", [native_line_id])])
    if created_order:
        remove_verification_rows(sco, [("SC_Data.SalesOrder", "uid", [order_id])])


def verify_missing_pack_recovery(sco, client, origin, path, before, prefix, saved_promise):
    agreement = before["agreement"]
    query = path + "&view=recovery"
    check_json(client, origin, AGREEMENTS_ROUTE + "?view=recovery", 400, {"error": "invalid_agreement_view"})
    register = check_json(client, origin, QUEUE_ROUTE, 200, {}, log_body=False)["receipts"]
    options = check_json(client, origin, query, 200, {"status": "options", "stockReady": 199, "evidence": []}, log_body=False)
    golden = options["options"][0]
    shipment = "30228a6f-5df6-4847-82c6-0dafcf16a7b4"
    if ((golden["shipmentId"], golden["lineId"], golden["qty"], golden["remaining"], golden["projectedReady"])
            != (shipment, shipment + "-10", 1, 120, 200) or "Golden Oven" not in golden["supplier"]):
        raise RuntimeError(f"Expected a single available Golden Oven cookie pack: {golden!r}")
    check_json(client, origin, QUEUE_ROUTE, 200, {"receipts": register}, log_body=False)
    pack = {"shipmentId": shipment, "lineId": golden["lineId"], "lotId": prefix + "-RESCUE", "qty": 1,
            "receivedOn": "2026-12-15", "expiry": "2027-02-01", "recoveryAgreementId": agreement["id"]}
    post_json(origin, RECEIPTS_ROUTE, {**pack, "shipmentId": agreement["shipmentId"], "lineId": agreement["lineId"]}, 409)
    # Rehearse a different printed expiry, then restore the short-order fixture.
    short_pack = {**pack, "lotId": prefix + "-SHORT-DATE", "expiry": "2026-12-17"}
    post_json(origin, RECEIPTS_ROUTE, short_pack, 201)
    short = check_json(client, origin, path, 200, {"actualReady": 199, "receipts": before["receipts"]}, log_body=False)
    trial = short["recoveryReceipts"]
    if (len(trial) != 1 or trial[0]["lotId"] != short_pack["lotId"] or trial[0]["orderRecovered"]
            or trial[0]["directPick"] or short["actualOrder"]["ready"]):
        raise RuntimeError("A short-dated backup was incorrectly credited with covering Main Street.")
    remove_verification_rows(sco, [("SC_Data.ProductInventory", "uid", [short_pack["lotId"]]),
                                   ("Holiday.ReceivingReceipt", "lotId", [short_pack["lotId"]])])
    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(lambda _: post_json(origin, RECEIPTS_ROUTE, pack), range(2)))
    if sorted((code, data["duplicate"]) for code, data in results) != [(200, True), (201, False)]:
        raise RuntimeError("Concurrent confirmation of the Golden Oven pack did not record it exactly once.")
    after = check_json(client, origin, path, 200, {"agreement": agreement, "receipts": before["receipts"],
                       "status": "variance", "printedQty": 84, "laterQty": 4, "receivedQty": 88,
                       "laterShort": 1, "actualReady": 200, "dispatch": before["dispatch"]}, log_body=False)
    evidence = {"lotId": pack["lotId"], "shipmentId": shipment, "lineId": pack["lineId"], "supplier": golden["supplier"],
                "qty": 1, "receivedOn": pack["receivedOn"], "expiry": pack["expiry"], "readyBefore": 199,
                "readyAfter": 200, "orderRecovered": True, "directPick": True}
    order = after["actualOrder"]
    if (not order["ready"] or order["id"] != agreement["order"]["id"] or after["recoveryReceipts"] != [evidence]
            or [p["lotId"] for p in order["picks"] if p["part"] == agreement["part"]] != [pack["lotId"]]):
        raise RuntimeError("The recovered Main Street pick ticket did not identify the confirmed Golden Oven lot.")
    check_json(client, origin, query, 200, {"status": "alreadyCovered", "options": [], "evidence": [evidence]}, log_body=False)
    post_json(origin, RECEIPTS_ROUTE, {**pack, "lotId": prefix + "-EXTRA"}, 409)
    board = check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"ready": 200}, log_body=False)
    hilltop = next(o for o in board["orders"] if o["id"] == saved_promise["orderId"])
    if hilltop["picks"] != saved_promise["picks"]:
        raise RuntimeError("Recovering Main Street changed Hilltop's saved lot assignments.")
    verify_dispatch_evidence(sco, client, origin, path, order["id"], prefix, "variance")
    remove_verification_rows(sco, [("SC_Data.ProductInventory", "uid", [pack["lotId"]]),
                                   ("Holiday.ReceivingReceipt", "lotId", [pack["lotId"]])])
    print("Verified missing pack recovery on IRIS: Cocoa Ridge's original 84/4 lots and agreement stayed intact. "
          "Main Street's Dec 28 pick ticket used the separate Golden Oven cookie lot. Coverage rose "
          "from 199/200 to 200/200 and Hilltop kept its saved picks. Two native outbound "
          "lines confirmed full shipment in the disposable fixture.", flush=True)


def verify_judge_pack_tickets(sco, client, origin, before):
    choices = before["packChoices"]
    if before["packTrace"] is not None or len(choices) != 2:
        raise RuntimeError("The challenge must present two labels before revealing a trace.")
    first, second = choices
    golden = before["recovery"]["options"][0]
    if ([(p["lotId"], p["expiry"]) for p in choices] != [("GO-JAN11", "2027-01-11"), ("GO-JAN12", "2027-01-12")]
            or any((p["qty"], p["shipmentId"], p["lineId"], p["receivedOn"]) !=
                   (1, golden["shipmentId"], golden["lineId"], "2026-12-15") for p in choices)):
        raise RuntimeError("The labels must offer one pack from the same Golden Oven shipment on December 15.")
    _, losing = post_json(origin, CHALLENGE_ROUTE, first, 200)
    _, winning = post_json(origin, CHALLENGE_ROUTE, second, 200)
    for result, pack, ready in [(losing, first, 199), (winning, second, 200)]:
        v = result["verification"]
        if (v["actualReady"] != ready or v["actualOrder"]["ready"] != (ready == 200)
                or v["receipts"] != before["verification"]["receipts"] or v["agreement"] != before["verification"]["agreement"]
                or v["status"] != "variance" or v["dispatch"]["status"] != "none" or result["confirmed"]["lotId"] != pack["lotId"]):
            raise RuntimeError("The predicted pack, order coverage and original Cocoa Ridge receipts disagree.")
    trace = winning["packTrace"]
    check_cookie_trace(trace, first_source="warehouse")
    if losing["packTrace"] is not None or trace["steps"][0]["takes"]["lotId"] != second["lotId"]:
        raise RuntimeError("Only the coverable choice should open the path from Golden Oven’s January 12 lot.")
    check_json(client, origin, QUEUE_ROUTE, 200, {"receipts": []}, log_body=False)
    # Independently replay both labels at the ordinary receiving desk in this disposable IRIS instance.
    # Compare the challenge's trace with the actual allocation returned by the warehouse HTTP endpoint.
    case = build_main_street_case(recovery_source(), inbound_shipments())
    hold = case["promises"][0]
    post_json(origin, PROMISES_ROUTE, {key: hold[key] for key in ("orderId", "window", "shipmentId")}, 201)
    receipt_fields = ("shipmentId", "lineId", "qty", "lotId", "receivedOn", "expiry")
    for row in case["receipts"]:
        post_json(origin, RECEIPTS_ROUTE, {key: row[key] for key in receipt_fields}, 201)
    for pack, state, ready in [(first, "before", 199), (second, "after", 200)]:
        post_json(origin, RECEIPTS_ROUTE, pack, 201)
        board = check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"ready": ready}, log_body=False)
        compare_trace_to_recorded_tickets(trace, board, state)
        remove_verification_rows(sco, [("SC_Data.ProductInventory", "uid", [pack["lotId"]]),
                                       ("Holiday.ReceivingReceipt", "lotId", [pack["lotId"]])])
    originals = [row["lotId"] for row in case["receipts"]]
    remove_verification_rows(sco, [("Holiday.StorePromise", "orderId", [hold["orderId"]]),
                                   ("SC_Data.ProductInventory", "uid", originals), ("Holiday.ReceivingReceipt", "lotId", originals)])
    print("Verified two Golden Oven packs on IRIS: Jan 11 covered 199/200; Jan 12 covered 200/200. "
          "Lakeview picked GO-JAN12, Northpoint picked the Jan 14 lot, Evergreen picked the Jan 24 lot, "
          "and Main Street picked the Jan 27 lot. All four tickets matched both native receiving replays. "
          "Cocoa Ridge remained at 84/4 against 83/5. No outbound shipment recorded.", flush=True)


def verify_lakeview_rematch(sco, origin):
    path = CHALLENGE_ROUTE + "/rematch"
    post_json(origin, path, {}, 400)
    post_json(origin, path, {"prediction": "no"}, 400)
    _, no = post_json(origin, path, {"prediction": False}, 200)
    _, yes = post_json(origin, path, {"prediction": True}, 200)
    if (no["prediction"] is not False or no["correct"] is not True or no["packSavedOrder"] is not False
            or yes != {**no, "prediction": True, "correct": False}):
        raise RuntimeError("The rematch must score both predictions against the same independently allocated tickets.")
    if (no["pack"] != {"lotId": "GO-JAN11", "expiry": "2027-01-11"}
            or (no["originalDays"], no["rematchDays"], no["minimumDays"]) != (21, 22, 22)
            or no["supplier"] != {"agreedPrinted": 83, "agreedLater": 5, "receivedPrinted": 84, "receivedLater": 4}):
        raise RuntimeError("The rematch changed the Golden Oven label, shelf-life rule or Cocoa Ridge receipt.")
    original, moved, added = (no[key] for key in ("original", "dateOnly", "withPack"))
    for trial, day, count, missing in [(original, "2026-12-21", 199, 1), (moved, "2026-12-20", 200, 0),
                                        (added, "2026-12-20", 200, 0)]:
        lake, main = trial["lakeview"], trial["mainStreet"]
        if ((trial["ready"], trial["total"]) != (count, 200)
                or (lake["id"], lake["shipDate"]) != ("95043434-89e2-4c7c-8ab4-4c76c5d72501", day)
                or (main["id"], main["shipDate"], main["ready"], main["shortQty"]) !=
                   ("fc4c3b97-87a8-4956-ae0f-fd45d35fc7b0", "2026-12-28", missing == 0, missing)):
            raise RuntimeError(f"Unexpected rematch allocation for Lakeview's {day} ticket or Main Street's order.")
    if (moved["lakeview"] != added["lakeview"] or moved["mainStreet"] != added["mainStreet"]
            or moved["lakeview"]["picks"] != [{"lotId": "COCOA-JAN11", "qty": 3, "expiry": "2027-01-11"}]
            or moved["mainStreet"]["picks"] != [{"lotId": "dc6f93ce-da61-45e7-badb-731c83143546",
                                                 "qty": 1, "expiry": "2027-01-27"}]
            or original["packRecipient"] is not None or moved["packRecipient"] is not None
            or added["packRecipient"] != {"id": "e0bd01df-9f27-43bd-940b-2bed2b83e026",
                                          "customer": "Lakeview Supermarket", "shipDate": "2026-12-20"}):
        raise RuntimeError("Golden Oven's receipt was credited to the wrong ticket in the Lakeview rematch.")
    print("Verified Lakeview rematch on IRIS: Dec 21 + GO-JAN11 = 199/200. Dec 20 alone = 200/200. "
          "Dec 20 + GO-JAN11 = 200/200. The moved ticket picked three COCOA-JAN11 packs; a different "
          "Lakeview ticket picked GO-JAN11. Main Street kept the Jan 27 lot. Cocoa Ridge delivered 84/4 "
          "against 83/5. Both predictions scored correctly.", flush=True)
    verify_damaged_pack_rematch(sco, origin, no)


def verify_damaged_pack_rematch(sco, origin, lakeview):
    path = CHALLENGE_ROUTE + "/rematch"
    request = {"scenario": "damaged-pack", "prediction": True}
    post_json(origin, path, {**request, "receivedQty": 83}, 400)
    _, yes = post_json(origin, path, request, 200)
    _, no = post_json(origin, path, {**request, "prediction": False}, 200)
    if (yes["scenario"] != request["scenario"] or yes["prediction"] is not True
            or yes["correct"] is not True or yes["packSavedOrder"] is not True
            or no != {**yes, "prediction": False, "correct": False}):
        raise RuntimeError("The damaged-pack predictions did not score against the same three plans.")
    if (yes["damage"] != {"lotId": "COCOA-JAN11", "expiry": "2027-01-11", "receivedQty": 84,
                          "unavailableQty": 1, "availableQty": 83}
            or yes["supplier"] != lakeview["supplier"] or yes["intact"] != lakeview["dateOnly"]
            or yes["pack"] != lakeview["pack"]):
        raise RuntimeError("The damage trial changed the signed receipt, the backup label or the intact control.")
    intact, short, saved = (yes[key] for key in ("intact", "withoutPack", "withPack"))
    if ([(trial["ready"], trial["total"]) for trial in (intact, short, saved)] != [(200, 200), (199, 200), (200, 200)]
            or not short["lakeview"] == saved["lakeview"] == intact["lakeview"]
            or short["mainStreet"] != {**intact["mainStreet"], "picks": [], "shortQty": 1, "ready": False}
            or saved["mainStreet"] != intact["mainStreet"] or short["packRecipient"] is not None
            or saved["packRecipient"] != {"id": "c9929157-74a2-4a07-85c2-b34524b5a281",
                                          "customer": "Hilltop General Store", "shipDate": "2026-12-20"}):
        raise RuntimeError("The damaged-pack allocations did not reconcile with Hilltop and Main Street's tickets.")
    _, replay = post_json(origin, path, {"prediction": False}, 200)
    if replay != lakeview:
        raise RuntimeError("The damaged practice pack affected a fresh Lakeview rematch.")
    changed_tickets = verify_second_damage(origin, yes)
    verify_counteroffer_receiving(sco, origin, yes["supplier"])
    verify_damage_tickets(yes["rescueTrace"], changed_tickets)
    print("Verified damaged-pack rematch on IRIS: Cocoa Ridge signed 84/4; one COCOA-JAN11 unavailable, "
          "83/4 usable. Dec 20 control = 200/200, damaged = 199/200, damaged + GO-JAN11 = 200/200. "
          "Hilltop picked GO-JAN11; Main Street's Dec 28 ticket regained its Jan 27 lot. "
          "Yes and No scored against the same allocation. Original rematch restored.", flush=True)
    verify_dispatch_labels(sco, origin, yes)


def verify_stored_counteroffer(sco, attempt_id, receipt):
    """Read the promise and physical carton independently from the REST response."""
    sql = """SELECT attemptId,supplier,arrivalDate,minimumExpiry,promisedQty,
                    receiptId,receivedLot,receivedExpiry,receivedQty,receivedOn
             FROM Holiday.PracticeCounteroffer WHERE attemptId=?"""
    commands = ["set stmt=##class(%SQL.Statement).%New(),stmt.%SelectMode=1"]
    commands += execute_sql(sql, [attempt_id])
    fields = ',$char(9),'.join(f'result.%GetData({i})' for i in range(1, 11))
    commands += ['while result.%Next() { write "DOCK|",' + fields + ',! }', 'halt']
    query = session(sco, "\n".join(commands) + "\n")
    rows = [line[5:].split("\t") for line in query.stdout.splitlines() if line.startswith("DOCK|")]
    expected = [attempt_id, "Golden Oven Bakery", "2026-12-21", "2027-01-12", "1"]
    expected += ([receipt["id"], receipt["lotId"], receipt["expiry"], "1", "2026-12-21"]
                 if receipt else [""] * 5)
    if query.returncode or rows != [expected]:
        raise RuntimeError(f"Stored counteroffer differs from the receiving record: expected {expected}, got {rows}.")


def verify_counteroffer_receiving(sco, origin, cocoa):
    path = CHALLENGE_ROUTE + "/receiving/counteroffer"
    commitment = {"supplier": "Golden Oven Bakery", "arrivalDate": "2026-12-21",
                  "minimumExpiry": "2027-01-12", "qty": 1}
    receipt_ids = set()
    for day, other_day, matched in (("11", "12", False), ("12", "11", True)):
        attempt_id = str(uuid.uuid4())
        request = {"attemptId": attempt_id}
        lot_id = "GO-REPLACEMENT-JAN" + day
        expiry = "2027-01-" + day
        scan = {**request, "action": "scan", "lotId": lot_id}
        post_json(origin, path, scan, 404)
        _, pending = post_json(origin, path, {**request, "action": "save"}, 200)
        expected = {"attemptId": attempt_id, "commitment": commitment, "status": "awaiting",
                    "receipt": None, "allocation": None}
        if pending != expected or post_json(origin, path, {**request, "action": "read"}, 200)[1] != expected:
            raise RuntimeError(f"Saving the counteroffer must leave the actual receipt and picks empty: {pending!r}")
        verify_stored_counteroffer(sco, attempt_id, None)
        with ThreadPoolExecutor(2) as workers:
            scans = [workers.submit(post_json, origin, path, scan, 200) for _ in range(2)]
            first, retry = [job.result()[1] for job in scans]
        receipt = first["receipt"]
        if (first != retry or first["attemptId"] != attempt_id or first["commitment"] != commitment
                or first["status"] != ("matched" if matched else "missed")
                or not receipt["id"] or receipt["id"] in receipt_ids
                or receipt != {"id": receipt["id"], "lotId": lot_id, "expiry": expiry,
                               "receivedOn": commitment["arrivalDate"], "qty": 1}):
            raise RuntimeError(f"Golden Oven's recorded carton or agreement changed on retry: {first!r}")
        receipt_ids.add(receipt["id"])
        _, forecast = post_json(origin, CHALLENGE_ROUTE + "/rematch",
                                {"scenario": "supplier-call", "arrivalDate": commitment["arrivalDate"],
                                 "replacementExpiry": expiry}, 200)
        report = first["allocation"]
        outcome = report["outcome"]
        recipient = {"id": "43e61343-38eb-4295-8bc8-62b2f82bbb4a", "customer": "Evergreen Grocers",
                     "shipDate": "2026-12-21"} if matched else None
        picks = [{"lotId": "dc6f93ce-da61-45e7-badb-731c83143546", "expiry": "2027-01-27",
                  "qty": 1}] if matched else []
        if (report != forecast or report["supplier"] != cocoa or outcome["ready"] != (200 if matched else 199)
                or outcome["total"] != 200 or outcome["packRecipient"] != recipient
                or outcome["mainStreet"]["picks"] != picks or outcome["mainStreet"]["shortQty"] != int(not matched)):
            raise RuntimeError(f"Allocation for scanned carton {lot_id} disagrees with the dated pick tickets.")
        _, conflict = post_json(origin, path, {**scan, "lotId": "GO-REPLACEMENT-JAN" + other_day}, 409)
        if conflict.get("error") != "receipt_conflict":
            raise RuntimeError(f"Second carton on the same receipt must conflict: {conflict!r}")
        for action in ("read", "save"):
            if post_json(origin, path, {**request, "action": action}, 200)[1] != first:
                raise RuntimeError("Reopening the practice receiving record changed the first carton.")
        verify_stored_counteroffer(sco, attempt_id, receipt)
        print(f"Verified Golden Oven receiving in IRIS: {lot_id}, receipt {receipt['id']}, "
              f"{first['status']}, {outcome['ready']}/200 ready. Stored Dec 21 commitment and carton "
              "reopened independently in SQL. Cocoa Ridge signed 84/4 against agreed 83/5.", flush=True)
        if matched:
            _, refused = post_json(origin, path, {**request, "action": "resolve", "receiptId": receipt["id"],
                                                  "arrivalDate": "2026-12-21"}, 409)
            if refused.get("error") != "exception_not_applicable":
                raise RuntimeError("Only a missed receiving commitment can have a corrective receipt.")
            post_json(origin, path, {**request, "action": "deadline", "receiptId": receipt["id"]}, 409)
            post_json(origin, path, {**request, "action": "later-offer", "receiptId": receipt["id"],
                                     "expiry": "2027-01-13"}, 409)
        else:
            verify_receiving_exception(sco, origin, first)


def verify_recovery_deadline(sco, origin, missed):
    path = CHALLENGE_ROUTE + "/receiving/counteroffer"
    attempt = {"attemptId": missed["attemptId"]}
    request = {**attempt, "action": "deadline", "receiptId": missed["receipt"]["id"]}
    post_json(origin, path, {**request, "receiptId": str(uuid.uuid4())}, 404)
    post_json(origin, path, {**request, "arrivalDate": "2026-12-22"}, 400)
    _, reply = post_json(origin, path, request, 200)
    plan = reply["deadline"]
    terms = (plan["qty"], plan["minimumExpiry"], plan["latestArrival"], plan["minimumDays"])
    if reply != {**missed, "deadline": plan} or terms != (1, "2027-01-12", "2026-12-21", 22):
        raise RuntimeError(f"Unexpected supplier request or change to the original receipt: {terms!r}")
    outcomes = {"withoutPack": (None, None, 0, 199), "onTime": ("2026-12-21", "2027-01-12", 1, 200),
                "earlierExpiry": ("2026-12-21", "2027-01-11", 1, 199),
                "laterArrival": ("2026-12-22", "2027-01-12", 1, 199)}
    for key, (day, expiry, qty, ready) in outcomes.items():
        if plan["tests"][key] != {"arrivalDate": day, "expiry": expiry, "qty": qty,
                                  "ready": ready, "total": 200, "mainStreetReady": ready == 200}:
            raise RuntimeError(f"Recovery deadline boundary {key} did not match the pick tickets: {plan['tests'][key]!r}")
    expected = [
        ("Main Street Market", "fc4c3b97-87a8-4956-ae0f-fd45d35fc7b0", "2026-12-28", "dc6f93ce-da61-45e7-badb-731c83143546", "2027-01-27"),
        ("Evergreen Grocers", "5575a133-3da2-4822-90f4-8a4243429d87", "2026-12-27", "2ab86b85-ed69-4148-91e5-8062711331f0", "2027-01-24"),
        ("Northpoint Foods", "e7ffbddd-8c73-447b-bf22-59daada08ebb", "2026-12-23", "258f96f8-0007-4008-9ec4-00623a2778ea", "2027-01-14"),
        ("Evergreen Grocers", "43e61343-38eb-4295-8bc8-62b2f82bbb4a", "2026-12-21", "GO-CORRECTION-JAN12", "2027-01-12"),
    ]
    prior_pick = None
    if len(plan["backwardTrace"]) != len(expected):
        raise RuntimeError("Expected four dated pick tickets between Main Street and the replacement.")
    for step, (store, order, day, lot, expiry) in zip(plan["backwardTrace"], expected):
        pick = {"lotId": lot, "expiry": expiry, "qty": 1}
        if (step["order"] != {"id": order, "customer": store, "shipDate": day}
                or step["takes"] != pick or step["releases"] != prior_pick):
            raise RuntimeError(f"Break in the backward ticket trace at {store} on {day}: {step!r}")
        prior_pick = pick
    if post_json(origin, path, request, 200)[1] != reply or post_json(origin, path, {**attempt, "action": "read"}, 200)[1] != missed:
        raise RuntimeError("Rechecking the deadline changed the projected terms or the underlying missed receipt.")
    verify_unresolved_receipt(sco, missed)
    print("Verified Find the recovery deadline in IRIS: 1 pack expiring Jan 12 or later, at the dock before "
          "Evergreen's Dec 21 pickup. Main Street Dec 28, Evergreen Dec 27, Northpoint Dec 23, Evergreen Dec 21 "
          "linked by four projected pick tickets. Zero packs, Jan 11 expiry, or Dec 22 arrival each left 199/200; "
          "the requested terms projected 200/200. Original missed receipt and zero corrective receipts verified in SQL.",
          flush=True)
    return plan


def verify_unresolved_receipt(sco, missed):
    verify_stored_counteroffer(sco, missed["attemptId"], missed["receipt"])
    sql = "SELECT COUNT(*) FROM Holiday.PracticeReceiptCorrection WHERE attemptId=?"
    commands = ["set stmt=##class(%SQL.Statement).%New()"] + execute_sql(sql, [missed["attemptId"]])
    commands += ['if result.%Next() write "CORRECTIONS=",result.%GetData(1),!', 'halt']
    rows = session(sco, "\n".join(commands) + "\n")
    if rows.returncode or "CORRECTIONS=0" not in rows.stdout.splitlines():
        raise RuntimeError("Planning a replacement must leave the correction register empty.")


def verify_later_offer(sco, origin, missed, deadline):
    path = CHALLENGE_ROUTE + "/receiving/counteroffer"
    request = {"attemptId": missed["attemptId"], "receiptId": missed["receipt"]["id"], "action": "later-offer"}
    post_json(origin, path, {**request, "expiry": "2027-01-14"}, 400)
    post_json(origin, path, {**request, "expiry": "2027-01-13", "arrivalDate": "2026-12-21"}, 400)
    post_json(origin, path, {**request, "expiry": "2027-01-13", "receiptId": str(uuid.uuid4())}, 404)
    earlier_route = list(reversed(deadline["backwardTrace"]))
    early_order = earlier_route[0]["order"]
    pickup = {"id": "2bd26664-35ec-440a-9db9-e65e31628121", "customer": "Evergreen Grocers", "shipDate": "2026-12-22"}
    jan14 = earlier_route[0]["releases"]
    prior = missed["allocation"]["outcome"]
    for day, eligible in (("12", False), ("13", True)):
        expiry = "2027-01-" + day
        _, reply = post_json(origin, path, {**request, "expiry": expiry}, 200)
        offer = reply["laterOffer"]
        if reply != {**missed, "laterOffer": offer}:
            raise RuntimeError("Comparing Golden Oven's offer changed the actual receipt or its allocation.")
        carton = {"lotId": "GO-CORRECTION-JAN" + day, "expiry": expiry, "qty": 1}
        terms = (offer["arrivalDate"], offer["expiry"], offer["lotId"], offer["qty"], offer["shelfLifeDays"], offer["minimumDays"])
        if terms != ("2026-12-22", expiry, carton["lotId"], 1, 22 if eligible else 21, 22):
            raise RuntimeError(f"Wrong terms for Golden Oven's later offer: {terms!r}")
        evergreen = [{**order, "ready": True, "shortQty": 0, "picks": [pick]}
                     for order, pick in ((early_order, jan14), (pickup, carton if eligible else jan14))]
        outcome = offer["outcome"]
        expected_main = {**prior["mainStreet"], "ready": eligible, "shortQty": 0 if eligible else 1,
                         "picks": [earlier_route[-1]["takes"]] if eligible else []}
        expected_trace = [{**earlier_route[0], "order": pickup, "takes": carton}, *earlier_route[1:]] if eligible else []
        if (offer["evergreenTickets"] != evergreen or outcome["packRecipient"] != (pickup if eligible else None)
                or outcome["mainStreet"] != expected_main or outcome["total"] != 200
                or outcome["ready"] != (200 if eligible else 199) or offer["trace"] != expected_trace):
            raise RuntimeError(f"The December 22 offer expiring {expiry} disagreed with the dated tickets: {offer!r}")
    if post_json(origin, path, {"action": "read", "attemptId": missed["attemptId"]}, 200)[1] != missed:
        raise RuntimeError("The later offer became a recorded shipment or changed Golden Oven's missed receipt.")
    verify_unresolved_receipt(sco, missed)
    print("Verified Check a later offer in IRIS: one pack on the Dec 22 truck. Jan 12: 21 days, no pick, "
          "Main Street one short, 199/200. Jan 13: 22 days, Evergreen Dec 22 ticket 2bd26664 picks it; "
          "Northpoint Dec 23 picks Jan 14, Evergreen Dec 27 picks Jan 24, Main Street Dec 28 picks Jan 27, "
          "200/200. Evergreen Dec 21 ticket 43e61343 kept its Jan 14 lot in both replays. Original missed "
          "receipt and zero corrective receipts independently verified in SQL.", flush=True)


def verify_receiving_exception(sco, origin, missed):
    path = CHALLENGE_ROUTE + "/receiving/counteroffer"
    deadline = verify_recovery_deadline(sco, origin, missed)
    verify_later_offer(sco, origin, missed, deadline)
    late_attempt = {"attemptId": str(uuid.uuid4())}
    post_json(origin, path, {**late_attempt, "action": "save"}, 200)
    _, late_miss = post_json(origin, path, {**late_attempt, "action": "scan", "lotId": "GO-REPLACEMENT-JAN11"}, 200)
    correction_ids = set()
    for original, arrival, in_time in ((missed, "2026-12-21", True), (late_miss, "2026-12-22", False)):
        attempt = {"attemptId": original["attemptId"]}
        receipt_id = original["receipt"]["id"]
        resolve = {**attempt, "action": "resolve", "receiptId": receipt_id, "arrivalDate": arrival}
        other_original = late_miss if in_time else missed
        post_json(origin, path, {**resolve, "receiptId": other_original["receipt"]["id"]}, 404)
        with ThreadPoolExecutor(2) as workers:
            retries = [workers.submit(post_json, origin, path, resolve, 200) for _ in range(2)]
            recorded, retry = [job.result()[1] for job in retries]
        resolution = recorded["resolution"]
        correction = resolution["receipt"]
        if (recorded != retry or recorded != {**original, "resolution": resolution}
                or not correction["id"] or correction["id"] in correction_ids | {receipt_id}
                or correction != {"id": correction["id"], "originalReceiptId": receipt_id, "qty": 1,
                                  "receivedOn": arrival, "lotId": "GO-CORRECTION-JAN12", "expiry": "2027-01-12"}):
            raise RuntimeError(f"Original receipt or its linked correction changed on retry: {correction!r}")
        correction_ids.add(correction["id"])
        outcome = resolution["outcome"]
        projected = deadline["tests"]["onTime" if in_time else "laterArrival"]
        if (outcome["ready"], outcome["mainStreet"]["ready"]) != (projected["ready"], projected["mainStreetReady"]):
            raise RuntimeError("The recorded arrival did not reproduce the deadline projection.")
        post_json(origin, path, {**attempt, "action": "deadline", "receiptId": receipt_id}, 409)
        post_json(origin, path, {**attempt, "action": "later-offer", "receiptId": receipt_id, "expiry": "2027-01-13"}, 409)
        evergreen = resolution["evergreen"]
        evergreen_order = {"id": "43e61343-38eb-4295-8bc8-62b2f82bbb4a", "customer": "Evergreen Grocers",
                           "shipDate": "2026-12-21"}
        evergreen_pick = {"lotId": correction["lotId"] if in_time else "258f96f8-0007-4008-9ec4-00623a2778ea",
                          "expiry": correction["expiry"] if in_time else "2027-01-14", "qty": 1}
        main_pick = {"lotId": "dc6f93ce-da61-45e7-badb-731c83143546", "expiry": "2027-01-27", "qty": 1}
        original_outcome = original["allocation"]["outcome"]
        if (resolution["inTime"] is not in_time or original_outcome["ready"] != 199
                or outcome["ready"] != (200 if in_time else 199) or outcome["total"] != 200
                or outcome["packRecipient"] != (evergreen_order if in_time else None)
                or evergreen != {**evergreen_order, "ready": True, "shortQty": 0, "picks": [evergreen_pick]}
                or outcome["mainStreet"] != {**original_outcome["mainStreet"], "ready": in_time,
                                             "shortQty": 0 if in_time else 1, "picks": [main_pick] if in_time else []}):
            raise RuntimeError(f"Incorrect dated tickets for the correction arriving {arrival}: {resolution!r}")
        opposite = "2026-12-22" if in_time else "2026-12-21"
        _, conflict = post_json(origin, path, {**resolve, "arrivalDate": opposite}, 409)
        if conflict.get("error") != "correction_conflict" or post_json(origin, path, {**attempt, "action": "read"}, 200)[1] != recorded:
            raise RuntimeError("A second arrival changed the linked correction or the original receipt.")
        verify_stored_counteroffer(sco, attempt["attemptId"], original["receipt"])
        verify_stored_correction(sco, attempt["attemptId"], correction)
        main_result = "picked its Jan 27 lot" if in_time else "one cookie pack short"
        print(f"Verified Resolve the receiving exception in IRIS: original missed Jan 11 receipt {receipt_id}; "
              f"linked Jan 12 correction {correction['id']} received {arrival}. Evergreen Dec 21 picked "
              f"{evergreen_pick['lotId']} (expires {evergreen_pick['expiry']}); Main Street Dec 28 {main_result}; "
              f"{outcome['ready']}/200 ready. SQL receipt link and idempotent retries verified.", flush=True)


def verify_stored_correction(sco, attempt_id, correction):
    sql = """SELECT r.receiptId,c.receiptId,c.originalReceiptId,c.receivedOn,c.lotId,c.expiry,c.qty
             FROM Holiday.PracticeReceiptCorrection c JOIN Holiday.PracticeCounteroffer r
               ON r.attemptId=c.attemptId AND r.receiptId=c.originalReceiptId
             WHERE c.attemptId=?"""
    commands = ["set stmt=##class(%SQL.Statement).%New(),stmt.%SelectMode=1"]
    commands += execute_sql(sql, [attempt_id])
    fields = ',$char(9),'.join(f'result.%GetData({i})' for i in range(1, 8))
    commands += ['while result.%Next() { write "CORRECTION|",' + fields + ',! }', 'halt']
    query = session(sco, "\n".join(commands) + "\n")
    rows = [line.removeprefix("CORRECTION|").split("\t") for line in query.stdout.splitlines()
            if line.startswith("CORRECTION|")]
    expected = [correction["originalReceiptId"], correction["id"], correction["originalReceiptId"],
                correction["receivedOn"], correction["lotId"], correction["expiry"], "1"]
    if query.returncode or rows != [expected]:
        raise RuntimeError(f"Expected one linked correction in IRIS for {attempt_id}, got {rows!r}")


def verify_dispatch_labels(sco, origin, damaged):
    path = CHALLENGE_ROUTE + "/dispatch"
    steps = damaged["rescueTrace"]["steps"]
    hilltop, main = steps[0], steps[-1]
    for payload in ({}, {"lotId": "COCOA-JAN12"}, {"lotId": "GO-JAN11", "accepted": True}):
        _, invalid = post_json(origin, path, payload, 400)
        if invalid.get("error") != "invalid_dispatch_label":
            raise RuntimeError(f"Unexpected dispatch label error for {payload!r}: {invalid!r}")

    for step, accepted, expiry in ((hilltop, False, "2027-01-11"), (main, True, "2027-01-27")):
        lot_id = step["takes"]["lotId"]
        _, result = post_json(origin, path, {"lotId": lot_id}, 200)
        if (result["accepted"] is not accepted or result["assignedOrder"] != step["order"]
                or result["targetOrder"] != main["order"] or result["lot"] != {"lotId": lot_id, "expiry": expiry}):
            raise RuntimeError(f"Dispatch verdict for {lot_id} disagreed with the dated handoff: {result!r}")
    _, replay = post_json(origin, CHALLENGE_ROUTE + "/rematch", {"scenario": "damaged-pack", "prediction": True}, 200)
    if replay != damaged:
        raise RuntimeError("Checking a label changed the signed receipt, damage count or warehouse allocation.")
    verify_original_order_unshipped(sco, main["order"]["id"])
    print(f"Verified Check at dispatch on IRIS: {hilltop['takes']['lotId']} flagged for Hilltop (Dec 20). "
          f"Main Street's Jan 27 lot {main['takes']['lotId']} accepted for Dec 28. Signed receipt 84/4, usable 83/4, "
          "200/200 ready. Zero outbound lines for Main Street since the snapshot.", flush=True)
    verify_truck_departure(sco, origin, damaged)


def verify_original_order_unshipped(sco, order_id):
    query = ("SELECT COUNT(*) FROM SC_Data.SalesShipmentLine ln JOIN SC_Data.SalesShipment s "
             "ON ln.salesShipmentId=s.uid WHERE ln.salesOrderId=? AND s.actualShipDate >= ?")
    lines = session(sco, 'set r=##class(%SQL.Statement).%ExecDirect(,' + literal(query) + ','
                    + literal(order_id) + ',"2026-12-12")\n'
                    'if r.%SQLCODE<0 write r.%Message,! halt\n'
                    'if r.%Next() write "OUTBOUND_LINES=",r.%GetData(1),!\nhalt\n')
    if lines.returncode or "OUTBOUND_LINES=0" not in lines.stdout.splitlines():
        raise RuntimeError("Could not confirm zero new outbound lines for Main Street's original order. "
                           + lines.stdout[-800:])


def verify_native_manifest(sco, manifest, recorded):
    """Read committed outbound rows in a separate IRIS session from the API that wrote them."""
    sql = """SELECT m.sourceOrderId,m.practiceOrderId,m.shipmentId,m.lotId,
                    s.uid,s.originLocationId,s.actualShipDate,s.status,
                    ln.uid,ln.salesOrderId,ln.lineNumber,ln.salesOrderLineNumber,ln.productId,
                    ln.quantityShipped,ln.unitOfMeasure
             FROM Holiday.PracticeDeparture m
             LEFT JOIN SC_Data.SalesShipment s ON s.uid=m.shipmentId
             LEFT JOIN SC_Data.SalesShipmentLine ln ON ln.salesShipmentId=s.uid
             WHERE m.attemptId=? ORDER BY ln.lineNumber"""
    commands = ["set stmt=##class(%SQL.Statement).%New(),stmt.%SelectMode=1"]
    commands += execute_sql(sql, [manifest["attemptId"]])
    fields = ',$char(9),'.join(f'result.%GetData({i})' for i in range(1, 16))
    commands += ['while result.%Next() { write "MANIFEST|",' + fields + ',! }',
                 'write "MANIFEST_READ",!', 'halt']
    query = session(sco, "\n".join(commands) + "\n")
    output = query.stdout.splitlines()
    rows = [row.removeprefix("MANIFEST|").split("\t") for row in output if row.startswith("MANIFEST|")]
    if query.returncode or "MANIFEST_READ" not in output or len(rows) != len(recorded):
        raise RuntimeError("IRIS returned unexpected stored manifest rows: " + query.stdout[-1200:])
    if not rows:
        return
    practice_order = rows[0][1]
    if not practice_order or practice_order == manifest["order"]["id"]:
        raise RuntimeError("The rehearsal shipment must have its own sales order.")
    products = {10: "PROD003", 20: "PROD004"}
    for row, number in zip(rows, sorted(recorded)):
        source, practice, mapped_shipment, lot, shipment, warehouse, departed, status = row[:8]
        line_id, line_order, line, order_line, product, qty, unit = row[8:]
        if ((source, practice, mapped_shipment, lot) !=
                (manifest["order"]["id"], practice_order, manifest["shipmentId"], manifest["lotId"])
                or (shipment, warehouse, departed[:10], status) !=
                (manifest["shipmentId"], WAREHOUSE, manifest["order"]["shipDate"], "Shipped")
                or not line_id or (line_order, line, order_line, product, float(qty), unit) !=
                (practice_order, str(number), str(number), products[number], 1, "Each")):
            raise RuntimeError(f"The committed outbound row for line {number} disagrees with the manifest: {row!r}")
    if len({row[8] for row in rows}) != len(rows):
        raise RuntimeError("The outbound shipment lines have duplicate identities.")


def verify_truck_departure(sco, origin, damaged):
    path = CHALLENGE_ROUTE + "/departure/manifest"
    target = damaged["rescueTrace"]["steps"][-1]
    lot = target["takes"]["lotId"]
    first, other = ({"attemptId": str(uuid.uuid4()), "lotId": lot} for _ in range(2))
    headers = {"X-Holiday-Departure": "1"}

    def manifest(attempt, recorded, number=None):
        payload = attempt if number is None else {**attempt, "lineNumber": number}
        _, result = post_json(origin, path, payload, 200, headers=headers)
        expected = [(10, "PROD003", 1, int(10 in recorded)), (20, "PROD004", 1, int(20 in recorded))]
        lines = [(ln["lineNumber"], ln["product"], ln["qty"], ln["shippedQty"]) for ln in result["lines"]]
        if (result["attemptId"] != attempt["attemptId"] or result["lotId"] != lot
                or result["order"] != target["order"] or lines != expected
                or (result["status"], result["shippedQty"], result["orderedQty"]) !=
                (("ready", "partial", "shipped")[len(recorded)], len(recorded), 2)
                or bool(result["shipmentId"]) != bool(recorded)):
            raise RuntimeError(f"Unexpected truck manifest after recording lines {recorded}: {result!r}")
        return result

    post_json(origin, path, {**first, "lineNumber": 10}, 403)
    for invalid in ({**first, "lineNumber": 99}, {**first, "lotId": "GO-JAN11", "lineNumber": 10}):
        post_json(origin, path, invalid, 400, headers=headers)
    verify_native_manifest(sco, manifest(first, []), [])
    with ThreadPoolExecutor(2) as workers:
        one, retry = workers.map(lambda _: manifest(first, [10], 10), range(2))
    if one != retry or manifest(first, [10]) != one:
        raise RuntimeError("A retry of line 10 changed the partially shipped manifest.")
    verify_native_manifest(sco, one, [10])
    verify_native_manifest(sco, manifest(other, []), [])
    separate = manifest(other, [20], 20)
    if separate["shipmentId"] == one["shipmentId"] or manifest(first, [10]) != one:
        raise RuntimeError("Two judges shared a departure record.")
    verify_native_manifest(sco, separate, [20])
    full = manifest(first, [10, 20], 20)
    if (full["shipmentId"] != one["shipmentId"] or manifest(first, [10, 20], 20) != full
            or manifest(first, [10, 20]) != full or manifest(other, [20]) != separate):
        raise RuntimeError("The completed shipment failed replay or attempt isolation.")
    verify_native_manifest(sco, full, [10, 20])
    print(f"Verified Confirm truck departure on IRIS: native SC_Data.SalesShipment {full['shipmentId']}. "
          "Line 10 PROD003 x1 = partially shipped (1/2); line 20 PROD004 x1 = shipped (2/2). "
          "Both native outbound lines matched the dated practice order. Concurrent retry and separate judge "
          "verified. Cocoa Ridge signed 84/4, usable 83/4.", flush=True)
    verify_store_delivery(sco, origin, full, separate)
    verify_original_order_unshipped(sco, target["order"]["id"])
    _, replay = post_json(origin, CHALLENGE_ROUTE + "/rematch", {"scenario": "damaged-pack", "prediction": True}, 200)
    if replay != damaged:
        raise RuntimeError("The shipment or its proof of delivery changed the original receipt or rescue allocation.")


def verify_store_delivery(sco, origin, manifest, partial_shipment):
    path = CHALLENGE_ROUTE + "/departure/delivery"
    summary_path = CHALLENGE_ROUTE + "/departure/case-summary"
    headers = {"X-Holiday-Departure": "1"}
    receipt = {key: manifest[key] for key in ("attemptId", "shipmentId")}
    other = {key: partial_shipment[key] for key in receipt}
    products = [(10, "PROD003", "Chocolate Deluxe Basket"), (20, "PROD004", "Gingerbread House Kit Basket")]

    def read():
        return post_json(origin, path, receipt, 200, headers=headers)[1]

    def check(proof, signed, status):
        if (any(proof[key] != receipt[key] for key in receipt) or proof["order"] != manifest["order"]
                or (proof["status"], proof["signedQty"], proof["totalQty"]) != (status, len(signed), 2)
                or proof["missingLines"] != [n for n, _, _ in products if n not in signed]):
            raise RuntimeError(f"Store delivery totals or missing lines disagree after signing {signed}: {proof!r}")
        lines = [(ln["lineNumber"], ln["product"], ln["name"], ln["qty"]) for ln in proof["lines"]]
        if lines != [(n, product, name, 1) for n, product, name in products]:
            raise RuntimeError("The receiver's basket lines did not match Main Street's outbound manifest.")
        signed_rows = []
        for line in proof["lines"]:
            number, signer, stamp = line["lineNumber"], line["signedBy"], line["signedAt"]
            if signer != signed.get(number) or (stamp is None) != (number not in signed):
                raise RuntimeError(f"Incorrect delivery signature for line {number}: {line!r}")
            if signer is not None:
                instant = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if instant.utcoffset() is None or instant.utcoffset().total_seconds() != 0:
                    raise RuntimeError(f"Line {number} lacks a UTC signing time.")
                signed_rows.append([str(number), line["product"], signer, stamp])
        verify_stored_signatures(sco, receipt, signed_rows)

    sign_kit = {**receipt, "lineNumber": 20, "signedBy": "Morgan"}
    post_json(origin, path, sign_kit, 403)
    post_json(origin, path, other, 409, headers=headers)
    post_json(origin, path, {**sign_kit, "attemptId": other["attemptId"]}, 404, headers=headers)
    post_json(origin, path, {**sign_kit, "lineNumber": 99}, 400, headers=headers)
    post_json(origin, path, {**sign_kit, "signedBy": " "}, 400, headers=headers)
    check(read(), {}, "awaiting")
    for payload, code, error in ((receipt, 409, "incomplete_delivery"), (other, 409, "incomplete_shipment"),
                                 ({**receipt, "attemptId": other["attemptId"]}, 404, "unknown_shipment")):
        _, blocked = post_json(origin, summary_path, payload, code, headers=headers)
        if blocked.get("error") != error:
            raise RuntimeError(f"Unexpected case-summary guard for a shipment: {blocked!r}")

    with ThreadPoolExecutor(2) as workers:
        first, retry = workers.map(lambda _: post_json(origin, path, sign_kit, 200, headers=headers)[1], range(2))
    check(first, {20: "Morgan"}, "partial")
    _, incomplete = post_json(origin, summary_path, receipt, 409, headers=headers)
    if incomplete.get("error") != "incomplete_delivery":
        raise RuntimeError("A case with one unsigned basket must remain open.")
    post_json(origin, path, {**sign_kit, "signedBy": "Jamie"}, 409, headers=headers)
    if retry != first or read() != first:
        raise RuntimeError("Retrying a delivery signature or reopening the shipment changed the partial receipt.")

    sign_chocolate = {**receipt, "lineNumber": 10, "signedBy": "Jamie"}
    _, full = post_json(origin, path, sign_chocolate, 200, headers=headers)
    check(full, {10: "Jamie", 20: "Morgan"}, "delivered")
    if full["lines"][1] != first["lines"][1] or read() != full:
        raise RuntimeError("The completed proof of delivery failed to preserve the first signature or survive reopening.")
    verify_native_manifest(sco, manifest, [10, 20])
    verify_stored_signatures(sco, other, [])
    print(f"Verified proof of delivery on IRIS: shipment {receipt['shipmentId']}. "
          "Line 20 Gingerbread House Kit Basket signed by Morgan; line 10 Chocolate Deluxe Basket still missing. "
          "Line 10 signed by Jamie; both baskets delivered. Both signatures and UTC signing times matched "
          "the stored proof linked to native outbound line IDs. Duplicate signing and judge isolation verified.", flush=True)
    verify_closed_case(sco, origin, full, manifest)


def verify_closed_case(sco, origin, full_proof, manifest):
    path = CHALLENGE_ROUTE + "/departure/case-summary"
    headers = {"X-Holiday-Departure": "1"}
    receipt = {key: full_proof[key] for key in ("attemptId", "shipmentId")}
    post_json(origin, path, receipt, 403)
    _, forged = post_json(origin, path, {**receipt, "signedBy": "Override"}, 400, headers=headers)
    if forged.get("error") != "invalid_case_summary":
        raise RuntimeError("The case summary must only accept the two lookup IDs.")
    _, summary = post_json(origin, path, receipt, 200, headers=headers)
    _, reopened = post_json(origin, path, receipt, 200, headers=headers)
    if summary != reopened or summary["delivery"] != full_proof:
        raise RuntimeError("Closing or reopening the case changed the signed shipment proof.")

    client = build_opener(ProxyHandler({}))
    original = check_json(client, origin, CHALLENGE_ROUTE, 200, {"confirmed": None}, log_body=False)["verification"]
    agreement = original["agreement"]
    lots = sorted((row["expiry"], row["lotId"], row["qty"]) for row in original["receipts"])
    if (lots != [("2027-01-11", "COCOA-JAN11", 84), ("2027-01-12", "COCOA-JAN12", 4)]
            or (agreement["printedQty"], agreement["laterQty"]) != (83, 5)):
        raise RuntimeError("Cocoa Ridge's original dated agreement or signed receipts changed.")
    supplier = summary["supplier"]
    if (supplier["supplier"] != agreement["supplier"] or supplier["agreementId"] != agreement["id"]
            or supplier["shipmentId"] != agreement["shipmentId"] or supplier["status"] != "variance"
            or (supplier["expiry"], supplier["laterExpiry"]) != (lots[0][0], lots[1][0])
            or (supplier["agreedPrinted"], supplier["agreedLater"]) != (agreement["printedQty"], agreement["laterQty"])
            or (supplier["receivedPrinted"], supplier["receivedLater"]) != (lots[0][2], lots[1][2])
            or supplier["laterShort"] != 1):
        raise RuntimeError(f"The closed case disagreed with Cocoa Ridge's own receipt or agreement: {supplier!r}")

    verify_native_manifest(sco, manifest, [10, 20])
    signatures = [[str(line["lineNumber"]), line["product"], line["signedBy"], line["signedAt"]]
                  for line in summary["delivery"]["lines"]]
    verify_stored_signatures(sco, receipt, signatures)
    print(f"Verified Close the case on IRIS: shipment {receipt['shipmentId']}. "
          "Main Street received both signed baskets; line 10 signed by Jamie and line 20 by Morgan. "
          "Cocoa Ridge agreed 83/5 and signed for 84/4, one Jan 12 pack short. "
          "Reopening matched both native outbound lines, stored signatures and original supplier evidence.", flush=True)


def verify_stored_signatures(sco, receipt, expected):
    """Read the committed signature records through a separate SQL session and identify their native shipment lines."""
    sql = """SELECT sig.lineNumber, ln.productId, sig.signedBy, sig.signedAt, sig.shipmentLineId, ln.uid,
                    ln.salesShipmentId, ln.salesOrderLineNumber, sig.signedQty, ln.quantityShipped, m.attemptId
             FROM Holiday.DeliverySignature sig
             LEFT JOIN SC_Data.SalesShipmentLine ln ON sig.shipmentLineId=ln.uid
             LEFT JOIN Holiday.PracticeDeparture m ON m.shipmentId=ln.salesShipmentId AND m.practiceOrderId=ln.salesOrderId
             WHERE sig.shipmentId=? ORDER BY sig.lineNumber"""
    commands = ["set stmt=##class(%SQL.Statement).%New(),stmt.%SelectMode=1"]
    commands += execute_sql(sql, [receipt["shipmentId"]])
    fields = ',$char(9),'.join(f'result.%GetData({i})' for i in range(1, 12))
    commands += ['while result.%Next() { write "SIGNATURE|",' + fields + ',! }', 'write "PROOF_READ",!', 'halt']
    query = session(sco, "\n".join(commands) + "\n")
    output = query.stdout.splitlines()
    rows = [row.removeprefix("SIGNATURE|").split("\t") for row in output if row.startswith("SIGNATURE|")]
    if query.returncode or "PROOF_READ" not in output or [row[:4] for row in rows] != expected:
        raise RuntimeError("IRIS delivery signatures disagree with the receipt. " + query.stdout[-1200:])
    for row in rows:
        stored_line, native_line, shipment, line_number, qty, shipped, attempt = row[4:]
        if (not stored_line or stored_line != native_line or shipment != receipt["shipmentId"] or line_number != row[0]
                or float(qty) != 1 or float(shipped) != 1 or attempt != receipt["attemptId"]):
            raise RuntimeError(f"Delivery signature did not match its native outbound basket: {row!r}")


def verify_second_damage(origin, one):
    path = CHALLENGE_ROUTE + "/rematch"
    request = {"scenario": "damaged-pack", "damageCount": 2, "prediction": False}
    _, no = post_json(origin, path, request, 200)
    _, yes = post_json(origin, path, {**request, "prediction": True}, 200)
    post_json(origin, path, {**request, "damageCount": 3}, 400)
    if (not no["correct"] or no["packSavedOrder"] or no["rescueTrace"] is not None
            or yes != {**no, "prediction": True, "correct": False}):
        raise RuntimeError("Two damaged packs must score either prediction against the same uncovered order.")
    comparison = no["damageComparison"]
    without, with_pack = no["withoutPack"], no["withPack"]
    if (no["damage"] != {**one["damage"], "unavailableQty": 2, "availableQty": 82}
            or no["supplier"] != one["supplier"] or no["pack"] != one["pack"]
            or comparison["oneDamagedWithPack"] != one["withPack"]
            or [(trial["ready"], trial["total"]) for trial in (without, with_pack)] != [(198, 200), (199, 200)]
            or with_pack["packRecipient"]["id"] != LAKEVIEW_ORDER
            or with_pack["mainStreet"]["ready"] or with_pack["mainStreet"]["shortQty"] != 1):
        raise RuntimeError("The second damage trial did not match the signed receipt, backup or shipping totals.")
    _, restored = post_json(origin, path, {**request, "damageCount": 1, "prediction": True}, 200)
    if restored != one:
        raise RuntimeError("Switching back failed to restore the original one-pack rescue.")
    verify_supplier_call(origin, no)
    return comparison["changedTickets"]


def verify_supplier_call(origin, two_damaged):
    path = CHALLENGE_ROUTE + "/rematch"
    request = {"scenario": "supplier-call"}
    post_json(origin, path, {**request, "arrivalDate": "2026-12-19"}, 400)
    baseline = two_damaged["withPack"]
    backup = {**two_damaged["pack"], "qty": 1, "receivedOn": "2026-12-15"}
    hilltop = {"id": "c9929157-74a2-4a07-85c2-b34524b5a281", "customer": "Hilltop General Store",
               "shipDate": "2026-12-20"}
    evergreen = {"id": "43e61343-38eb-4295-8bc8-62b2f82bbb4a", "customer": "Evergreen Grocers",
                 "shipDate": "2026-12-21"}
    main_lot = {"lotId": "dc6f93ce-da61-45e7-badb-731c83143546", "qty": 1, "expiry": "2027-01-27"}
    calls = [
        ({"arrivalDate": "2026-12-20"}, "GO-REPLACEMENT-JAN11", 22, hilltop),
        ({"arrivalDate": "2026-12-21"}, "GO-REPLACEMENT-JAN11", 21, None),
        ({"arrivalDate": "2026-12-21", "replacementExpiry": "2027-01-12"}, "GO-REPLACEMENT-JAN12", 22, evergreen),
        ({"arrivalDate": "2026-12-21", "replacementExpiry": "2027-01-11"}, "GO-REPLACEMENT-JAN11", 21, None),
    ]
    for terms, lot_id, days_left, recipient in calls:
        _, report = post_json(origin, path, {**request, **terms}, 200)
        outcome = report["outcome"]
        covered = recipient is not None
        replacement = {**backup, "lotId": lot_id, "receivedOn": terms["arrivalDate"],
                       "expiry": terms.get("replacementExpiry", backup["expiry"])}
        if (report["baseline"] != baseline or report["damage"] != two_damaged["damage"]
                or report["supplier"] != two_damaged["supplier"] or report["originalBackup"] != backup
                or report["replacement"] != replacement or report["minimumDays"] != 22
                or report["shelfLifeDays"] != days_left):
            raise RuntimeError(f"The supplier call for {terms} changed the receipt, offer or starting plan.")
        if (outcome["ready"] != (200 if covered else 199) or outcome["total"] != 200
                or outcome["packRecipient"] != recipient or outcome["lakeview"] != baseline["lakeview"]
                or outcome["mainStreet"] != {**baseline["mainStreet"], "ready": covered,
                                             "shortQty": 0 if covered else 1, "picks": [main_lot] if covered else []}):
            raise RuntimeError(f"The supplier call for {terms} returned unexpected replacement or Main Street picks.")
    print("Verified Call Golden Oven on IRIS: same two-damage baseline (199/200), same separate Jan 11 replacement. "
          "Dec 20 arrival: 22 days left, Hilltop takes it, Main Street picks Jan 27, 200/200 ready. "
          "Dec 21: 21 days left, replacement unused, Main Street one short, 199/200 ready. "
          "Lakeview keeps the first backup. Cocoa Ridge's signed 84/4 and agreed 83/5 match both trials.", flush=True)
    print("Verified Golden Oven counteroffer on IRIS: one replacement on the Dec 21 truck. Jan 11 is unused "
          "(21 days, 199/200); Jan 12 meets the 22-day rule, Evergreen's Dec 21 ticket 43e61343 picks "
          "GO-REPLACEMENT-JAN12, and Main Street's Dec 28 ticket picks its Jan 27 lot (200/200). "
          "Rechecking Jan 11 restored 199/200; Cocoa Ridge signed 84/4 against agreed 83/5.", flush=True)


def verify_damage_tickets(trace, changed_tickets):
    """Compare the live one-pack rescue and second-damage result with ordinary warehouse allocations."""
    jan14 = "258f96f8-0007-4008-9ec4-00623a2778ea"
    jan24 = "2ab86b85-ed69-4148-91e5-8062711331f0"
    jan27 = "dc6f93ce-da61-45e7-badb-731c83143546"
    expected = [
        ("c9929157-74a2-4a07-85c2-b34524b5a281", "Hilltop General Store", "2026-12-20", "GO-JAN11", "COCOA-JAN12"),
        ("43e61343-38eb-4295-8bc8-62b2f82bbb4a", "Evergreen Grocers", "2026-12-21", "COCOA-JAN12", jan14),
        ("e7ffbddd-8c73-447b-bf22-59daada08ebb", "Northpoint Foods", "2026-12-23", jan14, jan24),
        ("5575a133-3da2-4822-90f4-8a4243429d87", "Evergreen Grocers", "2026-12-27", jan24, jan27),
        ("fc4c3b97-87a8-4956-ae0f-fd45d35fc7b0", "Main Street Market", "2026-12-28", jan27, None),
    ]
    if not trace or trace["status"] != "linked" or trace["part"] != "PART004" or len(trace["steps"]) != len(expected):
        raise RuntimeError("IRIS did not return a linked five-ticket gingerbread rescue.")
    for step, (uid, store, date, taken, freed) in zip(trace["steps"], expected):
        if step["order"] != {"id": uid, "customer": store, "shipDate": date}:
            raise RuntimeError(f"The rescue trace identified the wrong {store} ticket for {date}.")
        for field, lot in (("takes", taken), ("releases", freed)):
            pick = step[field]
            if lot is None and pick is None:
                continue
            if not pick or (pick["lotId"], pick["qty"], pick["source"]) != (lot, 1, "warehouse"):
                raise RuntimeError(f"Unexpected {field} on {store}'s {date} ticket: {pick!r}")

    stock, inbound = recovery_source(), inbound_shipments()
    case = build_main_street_case(stock, inbound)
    schedule = {**stock, "orders": [{**o, "committed": "2026-12-20"} if o["id"] == LAKEVIEW_ORDER else o
                                    for o in stock["orders"]]}
    damaged = [{**r, "onHand": 83} if r["lotId"] == "COCOA-JAN11" else r for r in case["receipts"]]
    backup = confirm(stock, inbound, damaged, case["packChoices"][0])["receipt"]
    for state, receipts, ready in (("before", damaged, 199), ("after", [*damaged, backup], 200)):
        board = promised_recovery(schedule, receipts, case["promises"], "extended")
        if (board["ready"], board["total"]) != (ready, 200):
            raise RuntimeError(f"The {state} reference plan did not reproduce the damaged-stock scenario.")
        compare_trace_to_recorded_tickets(trace, board, state)
    print("Verified Trace the rescue on IRIS: five pick tickets matched the before/after warehouse replays. "
          "Hilltop Dec 20 (GO-JAN11), Evergreen Dec 21 (COCOA-JAN12), Northpoint Dec 23 (Jan 14), "
          "Evergreen Dec 27 (Jan 24), Main Street Dec 28 (Jan 27, short 1 to 0).", flush=True)
    twice = [{**r, "onHand": 82} if r["lotId"] == "COCOA-JAN11" else r for r in damaged]
    second_board = promised_recovery(schedule, [*twice, backup], case["promises"], "extended")

    def cookie_lines(ticket):
        picks = [{k: p[k] for k in ("lotId", "qty", "expiry")} for p in ticket["picks"] if p["part"] == trace["part"]]
        missing = sum(s["qty"] for s in ticket["shortages"] if s["part"] == trace["part"])
        return {"picks": picks, "ready": ticket["ready"], "shortQty": missing}

    expected_changes = []
    for original, second in zip(board["orders"], second_board["orders"], strict=True):
        if original["id"] != second["id"]:
            raise RuntimeError("Damage changed the reference shipping schedule.")
        before, after = cookie_lines(original), cookie_lines(second)
        if before != after:
            expected_changes.append({"order": {k: original[k] for k in ("id", "customer", "shipDate")},
                                     "oneDamaged": before, "twoDamaged": after})
    if len(expected_changes) != 6 or expected_changes != changed_tickets:
        raise RuntimeError("The two-damage ticket evidence differed from the independent shipping plans.")
    print("Verified second damaged pack on IRIS: Cocoa Ridge signed 84/4 against 83/5; 82/4 usable. "
          "Two damaged: 198/200 without backup, 199/200 with GO-JAN11. Lakeview picks the backup; "
          "Main Street stays one pack short. All six dated ticket changes reconciled, both predictions "
          "scored correctly, and switching back restored 200/200.", flush=True)


def verify_main_street_challenge(sco, origin):
    client = build_opener(ProxyHandler({}))
    status, content_type, body = request_when_ready(client, origin + CHALLENGE_PAGE)
    if status != 200 or content_type != "text/html" or body != challenge_page().encode("utf-8"):
        raise RuntimeError("The one-click challenge page did not match the live release.")
    video_request = Request(f"{origin}/{CHALLENGE_VIDEO.name}", headers={"Range": "bytes=0-31"})
    with client.open(video_request, timeout=10) as video, CHALLENGE_VIDEO.open("rb") as original:
        if (video.status != 206 or video.headers.get_content_type() != "video/mp4"
                or video.headers.get("Content-Range") != f"bytes 0-31/{CHALLENGE_VIDEO.stat().st_size}"
                or video.read() != original.read(32)):
            raise RuntimeError("The live gateway did not serve the requested byte range of the captioned demo.")
    print("Verified the captioned Save Main Street video on the live gateway: video/mp4 with HTTP 206 byte-range playback.", flush=True)
    before = check_json(client, origin, CHALLENGE_ROUTE, 200, {"confirmed": None}, log_body=False)
    initial = before["verification"]
    if (initial["agreement"]["printedQty"], initial["agreement"]["laterQty"], initial["printedQty"],
            initial["laterQty"], initial["actualReady"], initial["total"], initial["actualOrder"]["ready"]) != (83, 5, 84, 4, 199, 200, False):
        raise RuntimeError("The challenge did not open at Main Street's one-pack discrepancy.")
    golden = before["recovery"]["options"][0]
    if (golden["supplier"], golden["remaining"]) != ("Golden Oven Bakery", 120):
        raise RuntimeError("The challenge did not identify Golden Oven's 120-pack line.")
    verify_judge_pack_tickets(sco, client, origin, before)
    verify_lakeview_rematch(sco, origin)
    pack = {"shipmentId": golden["shipmentId"], "lineId": golden["lineId"], "qty": 1, "lotId": "GO-JUDGE-120",
            "receivedOn": golden["availableOn"], "expiry": golden["expiry"]}
    post_json(origin, CHALLENGE_ROUTE, {**pack, "qty": 2}, 409)
    _, short = post_json(origin, CHALLENGE_ROUTE, {**pack, "expiry": "2026-12-17"}, 200)
    if short["verification"]["actualOrder"]["ready"] or short["confirmed"]["recovery"]["orderRecovered"]:
        raise RuntimeError("The short-dated challenge pack incorrectly covered the order.")
    _, result = post_json(origin, CHALLENGE_ROUTE, pack, 200)
    outcome = result["verification"]
    if (not outcome["actualOrder"]["ready"] or outcome["actualReady"] != 200 or outcome["status"] != "variance"
            or outcome["agreement"] != initial["agreement"] or outcome["receipts"] != initial["receipts"]
            or outcome["dispatch"]["status"] != "none" or result["confirmed"]["lotId"] != pack["lotId"]
            or not any(p["lotId"] == pack["lotId"] for p in outcome["actualOrder"]["picks"])):
        raise RuntimeError("The challenge verdict did not reconcile with Main Street's ticket and Cocoa Ridge's receipts.")
    check_json(client, origin, CHALLENGE_ROUTE, 200, before, log_body=False)
    check_json(client, origin, QUEUE_ROUTE, 200, {"receipts": []}, log_body=False)
    check_json(client, origin, AGREEMENTS_ROUTE, 200, {"agreements": []}, log_body=False)
    print("Verified Save Main Street challenge on IRIS: opens at 84/4 and 199/200. Golden Oven's one-pack "
          "receipt put its lot on Main Street's ticket and restored 200/200. Cocoa Ridge missed the 83/5 agreement. "
          "No outbound shipment. A fresh attempt restored 199/200. Warehouse registers stayed empty.", flush=True)


def verify_supplier_counteroffer(sco, origin):
    client = build_opener(ProxyHandler({}))
    golden = "a4d7b9fc-95b6-4c94-b1f9-dbc8a34f44d0"
    cocoa = "99571a54-2447-4517-bc51-04cd31d803c3"
    hilltop = "acae8c74-591d-42b8-9944-dbdf97470e04"
    context = {"primaryId": golden, "additionalId": cocoa, "orderId": "e7ffbddd-8c73-447b-bf22-59daada08ebb"}
    _, saved = post_json(origin, PROMISES_ROUTE, {"orderId": hilltop, "window": "extended", "shipmentId": ""}, 201)
    cookie = {"shipmentId": cocoa, "lineId": cocoa + "-10", "receivedOn": "2026-12-15"}
    offer = {**cookie, "window": "extended", "qty": 88, "expiry": "2027-01-11", "laterExpiry": "2027-01-12"}
    post_json(origin, COUNTEROFFER_ROUTE, offer, 403, headers={"X-Holiday-Receiving": ""})
    post_json(origin, COUNTEROFFER_ROUTE, {**offer, "laterExpiry": offer["expiry"]}, 400)
    post_json(origin, COUNTEROFFER_ROUTE, {**offer, "qty": 461}, 409)

    def check_offer(fields, stock_ready, assumptions):
        _, report = post_json(origin, COUNTEROFFER_ROUTE, fields, 200)
        split, fewer = report["split"], report["oneFewer"]
        if (report["status"] != "possible" or report["printed"]["ready"] != 196
                or report["referenceReady"] != 200 or report["stockReady"] != stock_ready
                or sorted(row["qty"] for row in report["otherLines"]) != assumptions
                or (split["printedQty"], split["laterQty"], split["ready"]) != (83, 5, 200)
                or split["lost"] or split["affectedPromises"]
                or [p["id"] for p in report["savedOrders"]] != [hilltop]
                or (fewer["printedQty"], fewer["laterQty"], fewer["ready"]) != (84, 4, 199)
                or [(o["customer"], o["shipDate"]) for o in fewer["lost"]] != [("Main Street Market", "2026-12-28")]):
            raise RuntimeError(f"Supplier counteroffer did not preserve the expected orders: {report!r}")
        check_cookie_trace(report["trace"])
        return report

    draft = {**offer, **context}
    initial = check_offer(draft, 92, [3, 224])
    intent, verification = save_test_agreement(client, origin, draft, initial)
    check_json(client, origin, QUEUE_ROUTE, 200, {"receipts": []}, log_body=False)
    prefix = "OFFER-" + uuid.uuid4().hex[:8]
    gold_lots = [prefix + "-CANDY", prefix + "-NUTS"]
    for suffix, qty, lot in [("-10", 224, gold_lots[0]), ("-20", 3, gold_lots[1])]:
        post_json(origin, RECEIPTS_ROUTE, {"shipmentId": golden, "lineId": golden + suffix, "lotId": lot,
                  "qty": qty, "receivedOn": "2026-12-15", "expiry": "2027-02-01"}, 201)
    report = check_offer(offer, 157, [])
    check_offer({**offer, **context}, 157, [])
    for key in ("oneFewer", "split"):
        mix = report[key]
        lot_ids = []
        for qty, expiry, suffix in [(mix["printedQty"], offer["expiry"], "-PRINT"), (mix["laterQty"], offer["laterExpiry"], "-LATER")]:
            lot = prefix + "-" + str(mix["laterQty"]) + suffix
            post_json(origin, RECEIPTS_ROUTE, {**cookie, "qty": qty, "lotId": lot, "expiry": expiry}, 201)
            lot_ids.append(lot)
            if len(lot_ids) == 1:
                check_json(client, origin, verification, 200, {"status": "partial", "receivedQty": qty, "laterQty": 0}, log_body=False)
        queue = check_json(client, origin, QUEUE_ROUTE, 200, {}, log_body=False)
        if {r["lotId"] for r in queue["receipts"]} != set(gold_lots + lot_ids):
            raise RuntimeError("Only the four confirmed lots should appear in the register.")
        board = check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"ready": mix["ready"]}, log_body=False)
        missed = {o["id"] for o in board["orders"] if not o["ready"]}
        tickets = {o["id"]: o["picks"] for o in board["orders"]}
        picked = {p["lotId"] for picks in tickets.values() for p in picks}
        if (missed != {o["id"] for o in mix["lost"]} or tickets[hilltop] != saved["promise"]["picks"]
                or not set(lot_ids) <= picked or any(p["simulated"] for picks in tickets.values() for p in picks)):
            raise RuntimeError("The recorded split did not reproduce the counteroffer on physical pick tickets.")
        compare_trace_to_recorded_tickets(report["trace"], board, "before" if key == "oneFewer" else "after", lot_ids)
        matched = key == "split"
        comparison = check_json(client, origin, verification, 200, {
            "status": "met" if matched else "variance", "printedQty": mix["printedQty"], "laterQty": mix["laterQty"],
            "receivedQty": 88, "actualReady": 200 if matched else 199, "laterShort": 0 if matched else 1}, log_body=False)
        terminal = next(o for o in board["orders"] if o["id"] == intent["expected"]["orderId"])
        if (comparison["actualOrder"] != terminal or comparison["agreement"]["expected"] != intent["expected"]
                or [r["lotId"] for r in comparison["receipts"]] != lot_ids or comparison["dispatch"]["status"] != "none"):
            raise RuntimeError("The receipt verification report disagrees with the actual lots, pick ticket or dispatch records.")
        _, retry = post_json(origin, AGREEMENTS_ROUTE, intent, 200)
        if not retry["duplicate"] or retry["agreement"] != comparison["agreement"]:
            raise RuntimeError("A retried save changed the agreement after unloading.")
        if matched:
            verify_dispatch_evidence(sco, client, origin, verification, terminal["id"], prefix)
        else:
            verify_missing_pack_recovery(sco, client, origin, verification, comparison, prefix, saved["promise"])
        remove_verification_rows(sco, [("SC_Data.ProductInventory", "uid", lot_ids), ("Holiday.ReceivingReceipt", "lotId", lot_ids)])
    remove_verification_rows(sco, [("Holiday.SupplierAgreement", "agreementKey", [intent["id"]]),
                                   ("Holiday.StorePromise", "orderId", [hilltop]),
                                   ("SC_Data.ProductInventory", "uid", gold_lots), ("Holiday.ReceivingReceipt", "lotId", gold_lots)])
    check_json(client, origin, RECOVERY_ROUTE + "?window=extended", 200, {"ready": 92}, log_body=False)
    print("Verified supplier counteroffer on IRIS: of 88 cookie packs, 83 expiring Jan 11 and 5 expiring Jan 12 "
          "covered 200/200; 84 and 4 covered 199/200, leaving Main Street Market short on Dec 28. "
          "Both physical splits matched the forecast and kept Hilltop's saved lots. Demo fixture restored.", flush=True)
    print("Verified pack trace on IRIS: Lakeview Dec 21 takes the fifth Jan 12 pack; the Jan 14, Jan 24 and Jan 27 "
          "lots continue through Northpoint Dec 23, Evergreen Dec 27 and Main Street Dec 28. "
          "All four tickets matched the recorded allocations at four and five later-dated packs.", flush=True)
    print("Verified against receipts on IRIS: saved 83/5 once; actual 84/4 left Main Street short one cookie pack "
          "(199/200), actual 83/5 covered Main Street from the Jan 27 warehouse lot (200/200). "
          "Inbound receipts alone showed no dispatch; the two test outbound lines then showed partial and full shipment. "
          "Demo fixture restored.", flush=True)


def verify_incoming(payload):
    rows = payload.get("shipments")
    if not isinstance(rows, list) or len(rows) != 10:
        raise RuntimeError(f"Expected 10 open peppermint-bark shipments, received {rows!r}")
    for row in rows:
        if (not isinstance(row, dict) or row.get("receiptStatus") != "unconfirmed"
                or row.get("shelfLifeStatus") != "unknown" or row.get("unit") != "Each"
                or not isinstance(row.get("quantity"), (float, int))):
            raise RuntimeError(f"Unexpected incoming shipment: {row!r}")
    if sum(row["quantity"] for row in rows) != 2860:
        raise RuntimeError("Incoming stock did not add up to 2,860 units.")
    first = rows[0]
    expected_first = {"shipmentId": "311be9a4-af9e-48b9-bca2-cd1cd3b9449c",
                      "supplier": "Harvest Hollow Nut Co.", "status": "Shipped", "quantity": 170}
    if any(first.get(k) != v for k, v in expected_first.items()):
        raise RuntimeError(f"Unexpected first incoming shipment: {first!r}")
    for key, expected in (("shippedDate", datetime(2026, 12, 4, 9)),
                          ("estimatedArrival", datetime(2026, 12, 7, 9))):
        stamp = first.get(key)
        if not isinstance(stamp, str) or "T" not in stamp or datetime.fromisoformat(stamp) != expected:
            raise RuntimeError(f"Unexpected {key} on the first incoming shipment: {stamp!r}")


def verify_expiry(client, origin):
    """Compare the native summary and drill-downs with the bundled snapshot."""
    with closing(sqlite3.connect(":memory:")) as reference:
        load_expiry_snapshot(reference)
        expected = summary(reference)
        result = check_json(client, origin, EXPIRY_ROUTE, 200, expected)
        if (result["onHandUnits"], result["expiringUnits"], result["expiredUnits"]) != (122783, 64569, 5091):
            raise RuntimeError("The inventory totals disagree with the December 11 warehouse snapshot.")
        first = result["products"][0]
        if (first["productId"], first["expiringUnits"], first["expiringLotCount"]) != ("PART003", 18894, 5):
            raise RuntimeError(f"Expected five at-risk Butter Sugar Cookie lots, received {first!r}.")
        # Exercise the leader, January 1 afternoon expirations, empty stock risk, and an unknown item.
        for product in ("PART003", "PART007", "PART001", "NO-SUCH-ITEM"):
            path = f"/csp/holiday/items/{product}/expiry-risk"
            check_json(client, origin, path, 200, detail(reference, product))
        warehouse = "NO-SUCH-WAREHOUSE"
        check_json(client, origin, EXPIRY_ROUTE + "?warehouse=" + warehouse, 200, summary(reference, warehouse))
        path = "/csp/holiday/items/PART003/expiry-risk"
        check_json(client, origin, path + "?warehouse=" + warehouse, 200, detail(reference, "PART003", warehouse))
        for blank in (EXPIRY_ROUTE, path):
            check_json(client, origin, blank + "?warehouse=", 400, {"error": "invalid_warehouse"})
    print("Verified warehouse expiry drill-down: 64,569 of 122,783 units; "
          "Butter Sugar Cookies lead with 18,894 units across five lots.", flush=True)


def verify(origin):
    client = build_opener(ProxyHandler({}))
    cases = [
        ("?shipDate=2026-12-14", 200, {"productId": "PART002", "warehouse": "LOC-WARE-001",
                                       "shipDate": "2026-12-14", "lotId": EXPECTED[0],
                                       "expirationDate": "2027-01-09", "quantity": 880,
                                       "unit": "Each", "daysRemaining": 26}),
        ("", 200, {"shipDate": "2026-12-11", "lotId": "1c9129bd-4003-4e36-a232-46e49e7400e1",
                   "expirationDate": "2027-01-02", "quantity": 1560, "daysRemaining": 22}),
        ("?shipDate=2026-02-30", 400, {"error": "invalid_ship_date"}),
    ]
    for parameters, expected_status, expected_fields in cases:
        check_json(client, origin, ROUTE + parameters, expected_status, expected_fields)
    fallback = check_json(client, origin, ROUTE + "?shipDate=2027-01-20", 404,
                          {"error": "no_eligible_lot"})
    link = fallback.get("incomingStockUrl")
    if not isinstance(link, str):
        raise RuntimeError("The no-lot response is missing its incoming stock link.")
    parts = urlsplit(link)
    if (parts.scheme or parts.netloc or parts.fragment or parts.path != INCOMING_ROUTE
            or parse_qs(parts.query, keep_blank_values=True) != {"warehouse": [WAREHOUSE]}):
        raise RuntimeError(f"Unexpected incoming stock link: {link!r}")
    snapshot = {"productId": "PART002", "warehouse": WAREHOUSE, "asOf": "2026-12-11"}
    verify_incoming(check_json(client, origin, link, 200, snapshot))
    check_json(client, origin, INCOMING_ROUTE + "?warehouse=NO-SUCH-WAREHOUSE", 200,
               {**snapshot, "warehouse": "NO-SUCH-WAREHOUSE", "shipments": []})
    check_json(client, origin, INCOMING_ROUTE + "?warehouse=", 400, {"error": "invalid_warehouse"})

    suppliers = [
        ("SUP-0001", "North Pole Confections", 169, 304),
        ("SUP-0002", "Golden Oven Bakery", 165, 292),
        ("SUP-0003", "Cocoa Ridge Chocolatiers", 185, 276),
        ("SUP-0004", "Harvest Hollow Nut Co.", 160, 259),
        ("SUP-0005", "Prairie Crunch Snacks", 153, 267),
        ("SUP-0006", "Ribbon & Box Packaging", 162, 269),
    ]
    for path, warehouse in ((SUPPLIER_ROUTE, WAREHOUSE),
                            (SUPPLIER_ROUTE + "?warehouse=NO-SUCH-WAREHOUSE", "NO-SUCH-WAREHOUSE")):
        expected_rows = []
        for uid, name, on_time, received in suppliers:
            if warehouse != WAREHOUSE:
                on_time = received = 0
            expected_rows.append({"supplierId": uid, "supplierName": name, "onTime": on_time,
                                  "totalReceived": received, "late": received - on_time})
        check_json(client, origin, path, 200,
                   {"warehouse": warehouse, "asOf": "2026-12-11", "suppliers": expected_rows})
    check_json(client, origin, SUPPLIER_ROUTE + "?warehouse=", 400, {"error": "invalid_warehouse"})
    check_json(client, origin, SUPPLIER_ROUTE + "?view=unknown", 400, {"error": "unknown_supplier_view"})
    late = check_json(client, origin, SUPPLIER_ROUTE + "?view=late-receipts", 200, {"warehouse": WAREHOUSE},
                      log_body=False)["receipts"]
    if (len(late) != 673 or len({r["shipmentId"] for r in late}) != 673
            or any((datetime.fromisoformat(r["arrivalDate"])-datetime.fromisoformat(r["promisedDate"])).days
                   != r["daysLate"] or r["daysLate"] <= 0 for r in late)):
        raise RuntimeError("The supplier report did not return 673 distinct, dated late receipts.")
    check_json(client, origin, SUPPLIER_ROUTE + "?view=late-receipts&warehouse=NO-SUCH-WAREHOUSE", 200,
               {"receipts": []}, log_body=False)
    verify_expiry(client, origin)
    basket = check_json(client, origin, BASKET_ROUTE, 200, basket_snapshot())
    check_json(client, origin, "/csp/holiday/baskets/UNKNOWN/capacity", 404, {"error": "unknown_basket"})
    print(f"Verified basket capacity on IRIS: {basket['capacity']} Peppermint Lovers Baskets "
          f"for a forecast of {basket['forecastUnits']}.", flush=True)
    incoming = check_json(client, origin, "/csp/holiday/items/PART001/incoming-stock?warehouse=" + WAREHOUSE,
                          200, incoming_snapshot("PART001", WAREHOUSE, basket["asOf"]))
    next_day = [(row["supplier"], row["quantity"]) for row in incoming["shipments"]
                if row["estimatedArrival"] == "2026-12-12T09:00:00"]
    line_count = len(incoming["shipments"])
    if line_count != 10 or next_day != [("Cocoa Ridge Chocolatiers", 160), ("Prairie Crunch Snacks", 260)]:
        raise RuntimeError(f"Expected 10 candy-cane lines and two December 12 deliveries, "
                           f"received {line_count} lines and {next_day!r}.")
    print("Verified candy-cane shipments on IRIS: 10 open lines, including 160 packs from Cocoa Ridge "
          "and 260 from Prairie Crunch due December 12. Receipt and shelf life are unconfirmed.", flush=True)
    verify_recovery(client, origin)
    check_json(client, origin, HUMIDITY_ROUTE, 200, {"enabled": False})

    status, content_type, body = request_when_ready(client, origin + PAGE_ROUTE)
    if status != 200 or content_type != "text/html" or body != PAGE_FILE.read_bytes():
        raise RuntimeError(f"The warehouse page was not served correctly: HTTP {status} {content_type}.")
    print(f"HTTP {status} {PAGE_ROUTE} (warehouse page)", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true",
                        help="Keep the warehouse page and API available after checking them")
    parser.add_argument("--supplier-analytics", action="store_true",
                        help="Build the supplier Analytics Cube and verify the native SCO Business KPI")
    parser.add_argument("--humidity-alerts", action="store_true",
                        help="Replay station observations and verify native warehouse inspection issues and humidity KPI")
    parser.add_argument("--dashboard", action="store_true",
                        help="Verify the warehouse dashboard with expiry, supplier and humidity Business KPIs")
    parser.add_argument("--workbench", action="store_true",
                        help="Also build and open the SCO Workbench dashboard (includes --dashboard)")
    parser.add_argument("--check-rescue-link", metavar="PDF_DIR", type=Path,
                        help="Follow Try this rescue in Chromium against live IRIS and write the verified handoff and case PDFs")
    args = parser.parse_args()
    dashboard = args.dashboard or args.workbench
    suppliers = args.supplier_analytics or dashboard
    humidity = args.humidity_alerts or dashboard
    with ExitStack() as cleanup:
        network, sco, password, gateway, origin = start_warehouse_services(cleanup)
        try:
            verify(origin)
            verify_main_street_challenge(sco, origin)
            verify_receiving(sco, origin)
            verify_promises(sco, origin)
            verify_order_recovery(sco, origin)
            verify_delivery_targets(sco, origin)
            verify_pallet_expiry(sco, origin)
            verify_supplier_counteroffer(sco, origin)
        except (OSError, RuntimeError, ValueError):
            try:
                report_routing_error(sco, gateway, password)
            except (OSError, subprocess.SubprocessError) as error:
                print(f"Routing diagnostics unavailable: {error}", flush=True)
            raise
        print("Verified on IRIS over HTTP.", flush=True)
        if suppliers or humidity:
            from supplier_analytics import create_analytics_access, verify_supplier_analytics

            authorization = create_analytics_access(cleanup, network, sco, password)
            if suppliers:
                verify_supplier_analytics(sco, authorization)
            if dashboard:
                from expiry_kpi import verify_expiry_analytics

                verify_expiry_analytics(sco, authorization)
            if humidity:
                from humidity_run import verify_humidity_alerts

                verify_humidity_alerts(sco, authorization, origin)
        if args.serve:
            print(f"Open {origin}{PAGE_ROUTE}", flush=True)
        if args.workbench:
            from warehouse_dashboard import start_workbench

            try:
                workbench_origin = start_workbench(cleanup, network, authorization, sco=sco, desk_origin=origin)
                if args.serve:
                    print(f"Open {workbench_origin}/workbench?view=dashboard", flush=True)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                if not args.serve:
                    raise
                print(f"Workbench setup failed: {error}", flush=True)
                retry_origin = getattr(error, "origin", None)
                if retry_origin:
                    print(f"To retry the Workbench layout in a second terminal, run "
                          f"python -B warehouse_dashboard.py {retry_origin}", flush=True)
                print(f"The verified warehouse packing desk is still running at {origin}{PAGE_ROUTE}.", flush=True)
        if args.check_rescue_link is not None:
            subprocess.run(["node", str(ROOT / "verify_shift_handoff.cjs"), origin + CHALLENGE_PAGE,
                            str(args.check_rescue_link)], check=True)
        if args.serve:
            if humidity:
                print(f"To ingest the latest KCXY observation in another terminal, run "
                      f"python -B humidity_run.py --live {sco}", flush=True)
            input("Press Enter when finished to stop the demo. ")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Demo stopped.")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
