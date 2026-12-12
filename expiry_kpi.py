"""Build the lot-level expiry cube and verify the native SCO Business KPI."""

import json
import math
import sqlite3
from contextlib import closing

from expiry_risk import load_expiry_snapshot, summary
from pick_lot import ROOT
from supplier_analytics import API, get_values, request
from verify_iris import session
from verify_rest import checked, docker


def install_expiry_analytics(sco, authorization):
    definition = json.loads((ROOT / "analytics/expiry-risk.json").read_text(encoding="utf-8"))
    cube = definition["deepseeKpiSpec"]["cube"]
    commands = []
    for name in ("ExpiryLotSource", "ExpiryCube"):
        dest = f"/tmp/Holiday.{name}.cls"
        docker("cp", str(ROOT / f"src/Holiday/{name}.cls"), f"{sco}:{dest}")
        commands += checked(f'$system.OBJ.Load("{dest}","ck")')
    commands += checked(f'##class(%DeepSee.Utils).%BuildCube("{cube}",0,1,0)')
    commands += ['write !,"HOLIDAY_EXPIRY_READY",!', "halt"]
    run = session(sco, "\n".join(commands) + "\n", timeout=180)
    if run.returncode or "HOLIDAY_EXPIRY_READY" not in run.stdout.splitlines():
        raise RuntimeError("Expiry cube build failed.\n" + run.stdout[-4000:])

    status, body = request(sco, authorization, API + "/definitions", definition)
    if status not in (200, 201, 204):
        raise RuntimeError(f"Expiry Business KPI creation returned HTTP {status}: {body[:800]}")
    return definition


def verify_expiry_analytics(sco, authorization):
    definition = install_expiry_analytics(sco, authorization)
    with closing(sqlite3.connect(":memory:")) as db:
        load_expiry_snapshot(db)
        expected = summary(db)
    values = get_values(sco, authorization, API + "/values/" + definition["name"])
    if len(values) != 1 or not isinstance(values[0], dict):
        raise RuntimeError(f"Expected one expiry KPI value, received {values!r}")
    row = values[0]
    details = row.get("details")
    expiring, on_hand = expected["expiringUnits"], expected["onHandUnits"]
    percent = 100 * expiring / on_hand
    shown = row.get("value")
    if (not isinstance(details, dict) or details.get("rawValue") != expiring
            or details.get("baseValue") != on_hand or type(shown) not in (int, float)
            or not math.floor(percent) <= shown <= math.ceil(percent)):
        raise RuntimeError(f"Expected expiry KPI {expiring}/{on_hand} ({percent:.1f}%), received {row!r}")
    print(f"Verified SCO Business KPI {definition['name']}: {expiring:,}/{on_hand:,} on-hand units "
          f"expire within 21 days ({percent:.1f}%).", flush=True)
