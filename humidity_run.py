"""Verify the humidity inspection workflow, or ingest live KCXY weather into a running demo."""

import argparse
import re
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

from humidity_kpi import install_humidity_kpi, refresh_humidity_kpi, verify_humidity_kpi
from humidity_weather import fetch_latest, load_replay
from pick_lot import ROOT
from verify_iris import WAREHOUSE, literal, session
from verify_rest import HUMIDITY_ROUTE, check_json, checked, docker


def native(sco, commands, stage):
    """Run a checked batch in SC, retaining native SQL and production errors on failure."""
    commands = [*commands, 'write !,"HUMIDITY_DONE",!', "halt"]
    result = session(sco, "\n".join(commands) + "\n", timeout=150)
    lines = result.stdout.splitlines()
    failed_command = re.search(r"<(?:UNDEFINED|SYNTAX|PROTECT|INVALID OREF|METHOD DOES NOT EXIST)>", result.stdout)
    if result.returncode or "HUMIDITY_DONE" not in lines or failed_command:
        raise RuntimeError(f"Humidity {stage} failed.\n{result.stdout[-5500:]}")
    return [line.partition("|")[2] for line in lines if line.startswith("HUMIDITY_DATA|")]


def install_service(sco):
    commands = []
    for name in ("HumidityIssue", "HumidityReading", "HumidityService", "HumidityProduction"):
        target = f"/tmp/Holiday.{name}.cls"
        docker("cp", str(ROOT / f"src/Holiday/{name}.cls"), f"{sco}:{target}")
        commands += checked(f'$system.OBJ.Load("{target}","ck")')
    commands += checked("##class(Holiday.HumidityService).EnsureProduction()")
    native(sco, commands, "production installation")
    from native_weather import install_native_weather
    install_native_weather(sco)


def ingest(sco, samples):
    from native_weather import ingest_native_weather
    return ingest_native_weather(sco, samples)


def read_issues(sco):
    # Read the vendor's issue table independently of the service's current state.
    sql = ("SELECT uid, status, impactedObjectId FROM SC_Data.Issue "
           "WHERE issueCategory='WarehouseHumidityInspection' ORDER BY uid")
    commands = [
        "set rs=##class(%SQL.Statement).%ExecDirect(," + literal(sql) + ")",
        'if rs.%SQLCODE<0 write "Issue query failed: ",rs.%Message,! halt',
        'while rs.%Next() { write !,"HUMIDITY_DATA|",rs.%GetData(1),"|",rs.%GetData(2),"|",rs.%GetData(3),! }',
        'if rs.%SQLCODE<0 write "Issue fetch failed: ",rs.%Message,! halt',
    ]
    return [tuple(value.split("|")) for value in native(sco, commands, "SCO issue lookup")]


def verify_humidity_alerts(sco, authorization, origin):
    print("Replaying KCXY weather observations through the IRIS production...", flush=True)
    samples = load_replay()
    client = build_opener(ProxyHandler({}))
    install_service(sco)
    first = ingest(sco, [samples[0]])[0]
    if first["action"] != "normal" or read_issues(sco):
        raise RuntimeError(f"The first normal reading unexpectedly opened an inspection: {first!r}")
    install_humidity_kpi(sco, authorization)
    verify_humidity_kpi(sco, authorization, samples[0]["relativeHumidityPct"])
    native(sco, ['set ^Holiday.Config("humidityEnabled")=1'], "status activation")

    def status_at(index, active, uid=None):
        sample = samples[index]
        expected = {"enabled": True, **sample, "highEpisode": active, "highThresholdPct": 85,
                    "resetThresholdPct": 75}
        if active:
            expected["issueUid"] = uid
        return check_json(client, origin, HUMIDITY_ROUTE, 200, expected)

    status_at(0, False)
    # Deliver the second archived observation late, while episode one is already active.
    batch = ingest(sco, [samples[i] for i in (2, 2, 1, 3)])
    first_uid = batch[0]["issueId"]
    if ([row["action"] for row in batch] != ["opened", "duplicate", "historical", "continuing"]
            or not first_uid or batch[-1]["issueId"] != first_uid):
        raise RuntimeError(f"Unexpected first humidity episode or duplicate handling: {batch!r}")
    status_at(3, True, first_uid)
    issues = read_issues(sco)
    if issues != [(first_uid, "open", WAREHOUSE)]:
        raise RuntimeError(f"Expected one open SCO warehouse inspection, got {issues!r}")
    refresh_humidity_kpi(sco)
    verify_humidity_kpi(sco, authorization, samples[3]["relativeHumidityPct"])
    print(f"Verified sustained high humidity, duplicate delivery and late data: one SCO issue {first_uid}.",
          flush=True)
    recovery = ingest(sco, [samples[4]])[0]
    if recovery["action"] != "recovered" or read_issues(sco) != issues:
        raise RuntimeError(f"Recovery failed to preserve the inspection for human follow-up: {recovery!r}")
    status_at(4, False)
    refresh_humidity_kpi(sco)
    verify_humidity_kpi(sco, authorization, samples[4]["relativeHumidityPct"])

    batch = ingest(sco, [samples[i] for i in (5, 6, 7, 7)])
    second_uid = batch[1]["issueId"]
    if ([row["action"] for row in batch] != ["normal", "opened", "continuing", "duplicate"]
            or not second_uid or second_uid == first_uid or batch[2]["issueId"] != second_uid):
        raise RuntimeError(f"Unexpected second humidity episode: {batch!r}")
    records = read_issues(sco)
    if sorted(records) != sorted([*issues, (second_uid, "open", WAREHOUSE)]):
        raise RuntimeError(f"Expected exactly two open SCO inspection issues, got {records!r}")
    reading_counts = native(sco, [
        'set rs=##class(%SQL.Statement).%ExecDirect(,"SELECT COUNT(*) FROM Holiday.HumidityReading")',
        'if rs.%SQLCODE<0 write rs.%Message,! halt',
        'if rs.%Next() write !,"HUMIDITY_DATA|",rs.%GetData(1),!',
    ], "stored observation count")
    if reading_counts != [str(len(samples))]:
        raise RuntimeError(f"Unexpected persisted observation count: {reading_counts!r}")
    refresh_humidity_kpi(sco)
    verify_humidity_kpi(sco, authorization, samples[-1]["relativeHumidityPct"])
    status_at(7, True, second_uid)
    print(f"Verified humidity alerts on SCO: {len(samples)} unique weather observations, "
          f"2 inspection issues; active episode issue {second_uid}.", flush=True)

    from verify_inspection_handoff import verify_inspection_handoff
    from verify_ticket_impact import verify_ticket_impact
    from verify_weather_trace import verify_weather_trace

    verify_inspection_handoff(sco, origin, first_uid, second_uid)
    verify_ticket_impact(sco, origin, second_uid)
    verify_weather_trace(sco, authorization, origin, second_uid, samples)


def live(sco, watch):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", sco):
        raise ValueError("Expected the SCO container ID printed by the running demo.")
    native(sco, ['if \'$get(^Holiday.Config("humidityEnabled")) write "Humidity demo is not initialized",! halt'],
           "live connection")
    while True:
        try:
            reading = fetch_latest()
        except (OSError, ValueError) as error:
            if not watch:
                raise
            print(f"Weather fetch skipped: {error}. Retrying in 15 minutes.", file=sys.stderr, flush=True)
        else:
            reply = ingest(sco, [reading])[0]
            # Refresh even on a replay so an interrupted previous refresh can be retried safely.
            refresh_humidity_kpi(sco)
            print(f"{reading['stationId']} {reading['observedAt']} | {reading['relativeHumidityPct']:g}% RH "
                  f"| {reply['action']} | inspection {reply.get('issueId') or 'none'}", flush=True)
        if not watch:
            return
        time.sleep(15 * 60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", metavar="SCO_CONTAINER", required=True,
                        help="Ingest the latest NOAA observation into an initialized, running humidity demo")
    parser.add_argument("--watch", action="store_true",
                        help="Keep polling NOAA every 15 minutes until interrupted")
    options = parser.parse_args()
    try:
        live(options.live, options.watch)
    except KeyboardInterrupt:
        sys.exit("Weather polling stopped.")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
