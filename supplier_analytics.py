"""Build the Analytics Cube and verify the SCO Business KPI in the disposable demo."""

import base64
import json
import math
import re
import secrets
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from pick_lot import ROOT
from supplier_fixtures import load_supplier_snapshot
from supplier_scorecard import QUERY_FILE
from verify_iris import WAREHOUSE, literal, session
from verify_rest import GATEWAY_IMAGE, GATEWAY_INI, checked, container, docker, http_health


API = "/api/sc/scbi/v1/kpi"
KPI_FILE = ROOT / "analytics/supplier-on-time.json"
ANALYST = "HolidayKpiVerifier"


def compile_cube(sco):
    commands = []
    for name in ("SupplierReceiptSource", "SupplierDeliveryCube"):
        dest = f"/tmp/Holiday.{name}.cls"
        docker("cp", str(ROOT / f"src/Holiday/{name}.cls"), f"{sco}:{dest}")
        commands += checked(f'$system.OBJ.Load("{dest}","ck")')
    commands += checked('##class(%DeepSee.Utils).%BuildCube("HolidaySupplierDeliveries",0,1,0)')
    commands += ['write "HOLIDAY_CUBE_READY",!', "halt"]
    result = session(sco, "\n".join(commands) + "\n", timeout=240)
    if (result.returncode or "HOLIDAY_CUBE_READY" not in result.stdout
            or re.search(r"<(?:UNDEFINED|SYNTAX|PROTECT|INVALID OREF|METHOD DOES NOT EXIST)>", result.stdout)):
        raise RuntimeError("Supplier cube build failed.\n" + result.stdout[-6000:])


def private_gateway(cleanup, network, gateway_password):
    """Keep the vendor's KPI configuration endpoint off the host's published ports."""
    # No host port and no credentials in Docker inspect. This read reaches the KPI gateway's
    # own SCO route. A fresh backend may require authentication before returning its version.
    version_probe = (
        "code=$(curl --noproxy '*' --silent --show-error --max-time 4 -o /dev/null -w '%{http_code}' "
        "http://127.0.0.1/api/sc/scdata/v1/backend-version) && "
        '{ [ "$code" = 200 ] || [ "$code" = 401 ]; }')
    gateway = container(cleanup, network, GATEWAY_IMAGE, "--init", *http_health(version_probe),
                        "--network-alias", "holiday-kpi",
                        "-e", "ISC_CSP_CONF_FILE=/tmp/holiday-kpi.conf",
                        "-e", "ISC_CSP_INI_FILE=/tmp/holiday-kpi.ini")
    conf = ('CSPModulePath "${ISC_PACKAGE_INSTALLDIR}/bin/"\n'
            'CSPConfigPath "${ISC_PACKAGE_INSTALLDIR}/bin/"\n'
            '<Location "/">\nRequire all denied\n</Location>\n'
            f'<Location "{API}/">\nRequire all granted\nCSP On\n</Location>\n'
            '<LocationMatch "^/api/sc/scdata/v1/backend-version$">\nRequire all granted\nCSP On\n</LocationMatch>\n')
    ini = GATEWAY_INI.replace("/csp/holiday", "/api/sc").format(password=gateway_password)
    with tempfile.TemporaryDirectory() as directory:
        for name, content in (("holiday-kpi.conf", conf), ("holiday-kpi.ini", ini)):
            path = Path(directory) / name
            path.write_text(content, encoding="utf-8", newline="\n")
            docker("cp", str(path), f"{gateway}:/tmp/{name}")
    docker("start", gateway)


def request(sco, authorization, path, definition=None):
    commands = [
        'set req=##class(%Net.HttpRequest).%New(),req.Server="holiday-kpi",req.Port=80,req.Timeout=15',
        'do req.SetHeader("Authorization",' + literal(authorization) + ')',
        'do req.SetHeader("Accept","application/json")',
    ]
    method = "Get"
    if definition is not None:
        method = "Post"
        commands += ['set req.ContentType="application/json"',
                     "do req.EntityBody.Write(" + literal(json.dumps(definition)) + ")"]
    commands += [
        f"set sc=req.{method}({literal(path)})",
        'if sc\'=1 do $system.Status.DisplayError(sc) halt',
        'write !,"KPI_HTTP|",req.HttpResponse.StatusCode,"|",! '
        'if $isobject(req.HttpResponse.Data) { do req.HttpResponse.Data.OutputToDevice() } '
        'write !,"KPI_END",!', "halt",
    ]
    result = session(sco, "\n".join(commands) + "\n", timeout=30)
    match = re.search(r"KPI_HTTP\|(\d+)\|[^\S\n]*\n(.*?)\nKPI_END", result.stdout, re.S)
    if not match:
        raise ConnectionError(result.stdout.replace(authorization, "[redacted]")[-1000:])
    return int(match[1]), match[2].strip()


def get_values(sco, auth, path):
    status, content = request(sco, auth, path)
    if status != 200:
        raise RuntimeError(f"KPI values returned HTTP {status}: {content[:800]}")
    body = json.loads(content)
    if not isinstance(body, dict) or not isinstance(body.get("values"), list):
        raise RuntimeError(f"KPI endpoint returned no values: {content[:800]}")
    return body["values"]


def check_receipt_counts(row, on_time, total):
    details = row.get("details") if isinstance(row, dict) else None
    if not isinstance(details, dict):
        raise RuntimeError(f"Missing KPI receipt counts for {row!r}")
    for name, expected in (("rawValue", on_time), ("baseValue", total)):
        count = details.get(name)
        if type(count) not in (int, float) or count != expected:
            raise RuntimeError(f"Expected KPI {name} of {expected}, got {row!r}")
    value = row.get("value")
    # SCO displays a whole percentage. The exact numerator and denominator above
    # distinguish two sets of receipts even if their displayed rates coincide.
    rate = 100 * on_time / total
    if type(value) not in (int, float) or not math.floor(rate) <= value <= math.ceil(rate):
        raise RuntimeError(f"Unexpected displayed KPI percentage for {on_time}/{total}: {row!r}")


def check_values(values, expected):
    remaining = expected.copy()
    for row in values:
        supplier = row.get("label") if isinstance(row, dict) else None
        if not isinstance(supplier, str) or supplier not in remaining:
            raise RuntimeError(f"Unexpected or duplicate KPI supplier in {row!r}")
        check_receipt_counts(row, *remaining.pop(supplier))
    if remaining:
        raise RuntimeError(f"Missing KPI suppliers: {', '.join(remaining)}")


def create_analytics_access(cleanup, network, sco, gateway_password):
    """Create one private analytics gateway and account for this disposable instance."""
    password = secrets.token_urlsafe(32)
    commands = ['zn "%SYS"']
    commands += checked(
        f'##class(Security.Users).Create("{ANALYST}","SC_SC_Data_Analyst",'
        f'{literal(password)},"Holiday KPI verification","SC",,,0,1)'
    )
    commands += ['write "HOLIDAY_ANALYST_READY",!', "halt"]
    result = session(sco, "\n".join(commands) + "\n")
    if result.returncode or "HOLIDAY_ANALYST_READY" not in result.stdout:
        raise RuntimeError("Analytics account setup failed.\n"
                           + result.stdout.replace(password, "[redacted]")[-3000:])
    private_gateway(cleanup, network, gateway_password)
    auth = "Basic " + base64.b64encode(f"{ANALYST}:{password}".encode()).decode("ascii")
    # A read-only probe is safe to retry during gateway startup. Create exactly once.
    deadline = time.monotonic() + 75
    while True:
        try:
            status, body = request(sco, auth, API + "/definitions")
            if status == 200:
                break
            if status not in (502, 503, 504) or time.monotonic() >= deadline:
                raise RuntimeError(f"KPI API returned HTTP {status}: {body[:800]}")
        except ConnectionError:
            if time.monotonic() >= deadline:
                raise
        time.sleep(1)
    return auth


def install_supplier_analytics(sco, auth):
    compile_cube(sco)
    definition = json.loads(KPI_FILE.read_text(encoding="utf-8"))
    status, body = request(sco, auth, API + "/definitions", definition)
    if status not in (200, 201, 204):
        raise RuntimeError(f"KPI creation returned HTTP {status}: {body[:800]}")
    return definition


def verify_supplier_analytics(sco, auth):
    print("Building the supplier receipt cube and testing the SCO Business KPI...", flush=True)
    definition = install_supplier_analytics(sco, auth)
    path = API + "/values/" + definition["name"]
    with closing(sqlite3.connect(":memory:")) as db:
        load_supplier_snapshot(db)
        db.row_factory = sqlite3.Row
        expected = list(db.execute(QUERY_FILE.read_text(encoding="utf-8"),
                                   (WAREHOUSE, "2026-12-12 00:00:00")))
    scores = {row["supplierId"]: (row["onTime"], row["totalReceived"])
              for row in expected if row["totalReceived"]}
    check_values(get_values(sco, auth, path + "?expandDimension=supplier"), scores)
    on_time = sum(row["onTime"] for row in expected)
    total = sum(row["totalReceived"] for row in expected)
    scalar = get_values(sco, auth, path)
    if len(scalar) != 1:
        raise RuntimeError(f"Expected one overall KPI value, got {scalar!r}")
    check_receipt_counts(scalar[0], on_time, total)
    print(f"Verified SCO Business KPI {definition['name']}: {on_time:,}/{total:,} on time "
          f"({100 * on_time / total:.1f}%), matching all {len(scores)} suppliers.", flush=True)
