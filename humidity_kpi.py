"""Install and verify the SCO Business KPI for the newest warehouse-area observation."""

import json
import math

from pick_lot import ROOT
from supplier_analytics import API, get_values, request
from verify_iris import session
from verify_rest import checked, docker


DEFINITION = ROOT / "analytics/warehouse-humidity.json"
CUBE = "HolidayOutdoorHumidity"


def run_native(sco, commands, marker):
    commands += [f'write !,"{marker}",!', "halt"]
    run = session(sco, "\n".join(commands) + "\n", timeout=180)
    if run.returncode or marker not in run.stdout.splitlines():
        raise RuntimeError("Humidity analytics setup failed.\n" + run.stdout[-4000:])


def install_humidity_kpi(sco, authorization):
    """Register the cube and native Business KPI once in the disposable deployment."""
    commands = []
    for name in ("LatestHumiditySource", "WarehouseHumidityCube"):
        destination = f"/tmp/Holiday.{name}.cls"
        docker("cp", str(ROOT / f"src/Holiday/{name}.cls"), f"{sco}:{destination}")
        commands += checked(f'$system.OBJ.Load("{destination}","ck")')
    run_native(sco, commands, "HUMIDITY_CUBE_COMPILED")
    refresh_humidity_kpi(sco)
    definition = json.loads(DEFINITION.read_text(encoding="utf-8"))
    status, body = request(sco, authorization, API + "/definitions", definition)
    if status not in (200, 201, 204):
        raise RuntimeError(f"Humidity Business KPI creation returned HTTP {status}: {body[:800]}")


def refresh_humidity_kpi(sco):
    """Rebuild the one-fact KPI snapshot after a committed ingestion batch."""
    # A slower rebuild must not publish an older reading after a newer rebuild.
    # The private IRIS job holds this cube-specific lock only while building.
    lock_name = f'^Holiday.HumidityRefresh("{CUBE}")'
    commands = [
        f'lock +{lock_name}:30 if \'$test {{ write !,"Timed out waiting to refresh {CUBE}",! halt }}',
        'set buildStatus=0',
        f'try {{ set buildStatus=##class(%DeepSee.Utils).%BuildCube("{CUBE}",0,1,0) }} '
        'catch exception { set buildStatus=exception.AsStatus() }',
        f'lock -{lock_name}',
        "if buildStatus'=1 do $system.Status.DisplayError(buildStatus) halt",
    ]
    run_native(sco, commands, "HUMIDITY_CUBE_REFRESHED")


def verify_humidity_kpi(sco, authorization, expected_rh):
    """Read the native KPI without rebuilding it, so stale values fail verification."""
    definition = json.loads(DEFINITION.read_text(encoding="utf-8"))
    values = get_values(sco, authorization, API + "/values/" + definition["name"])
    if len(values) != 1 or not isinstance(values[0], dict):
        raise RuntimeError(f"Expected one warehouse humidity KPI value, received {values!r}")
    row = values[0]
    shown = row.get("value")
    details = row.get("details")
    actual = details.get("rawValue", shown) if isinstance(details, dict) else shown
    expected = float(expected_rh)
    if (type(actual) not in (int, float) or not math.isclose(actual, expected, abs_tol=1e-6)
            or type(shown) not in (int, float) or not math.floor(expected) <= shown <= math.ceil(expected)):
        raise RuntimeError(f"Expected outdoor relative humidity {expected:g}%, received {row!r}")
    print(f"Verified SCO Business KPI {definition['name']}: {actual:g}% outdoor relative humidity.",
          flush=True)
