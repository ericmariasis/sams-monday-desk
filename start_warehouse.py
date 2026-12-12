"""Start a fresh private warehouse desk and native SCO Workbench on this computer."""

import signal
import subprocess
import sys
import time
from contextlib import ExitStack
from urllib.request import ProxyHandler, build_opener

from expiry_kpi import install_expiry_analytics
from humidity_kpi import install_humidity_kpi
from humidity_run import ingest, install_service, native
from humidity_weather import load_replay
from supplier_analytics import create_analytics_access, install_supplier_analytics
from verify_iris import EXPECTED, WAREHOUSE
from verify_rest import (HUMIDITY_ROUTE, PAGE_FILE, PAGE_ROUTE, ROUTE, SUPPLIER_ROUTE,
                         check_json, request_when_ready, start_warehouse_services)
from warehouse_dashboard import start_workbench


def prepare_reader_handoff(origin, issue):
    """Set up the starting state for a first-time reader on this launcher's new database."""
    from verify_inspection_handoff import B01, B02, read_sheet, save_lot_decision

    path = "/csp/holiday/warehouse/inspections/" + issue + "/lots"
    read_sheet(origin, path, issue, ("pending", "pending"))
    for lot, decision in ((B01, "can_ship"), (B02, "hold")):
        save_lot_decision(origin, path, lot, decision)
    read_sheet(origin, path, issue, ("can_ship", "hold"))


def initialize_weather(sco, authorization):
    """Seed the dated station archive once. No live feed or rehearsal receipts are needed."""
    samples = load_replay()
    if not samples:
        raise ValueError("The archived KCXY readings are missing.")
    install_service(sco)
    results = ingest(sco, samples)
    issue = results[-1].get("issueId")
    if not issue:
        raise RuntimeError("The last archived KCXY reading has no open inspection.")
    install_humidity_kpi(sco, authorization)
    native(sco, ['set ^Holiday.Config("humidityEnabled")=1'], "status activation")
    return {**samples[-1], "enabled": True, "highEpisode": True, "issueUid": issue}


def check_desk(origin, weather):
    """Wait for the actual page and its decision data before offering the URL."""
    client = build_opener(ProxyHandler({}))
    status, content_type, body = request_when_ready(client, origin + PAGE_ROUTE)
    if status != 200 or content_type != "text/html" or body != PAGE_FILE.read_bytes():
        raise RuntimeError(f"The warehouse screen did not load correctly (HTTP {status}).")
    check_json(client, origin, ROUTE + "?shipDate=2026-12-14", 200,
               {"lotId": EXPECTED[0], "quantity": 880, "daysRemaining": 26}, log_body=False)
    scorecard = check_json(client, origin, SUPPLIER_ROUTE, 200,
                           {"warehouse": WAREHOUSE, "asOf": "2026-12-11"}, log_body=False)
    if not any(row.get("supplierName") == "Prairie Crunch Snacks"
               and (row.get("onTime"), row.get("totalReceived")) == (153, 267)
               for row in scorecard.get("suppliers", [])):
        raise RuntimeError("The supplier scorecard did not return the expected Prairie Crunch receipts.")
    check_json(client, origin, HUMIDITY_ROUTE, 200, weather, log_body=False)


def start_workbench_for_desk(cleanup, network, authorization, sco, desk_origin=None):
    """Keep the running desk outside the lifetime of any one Workbench attempt."""
    while True:
        try:
            with ExitStack() as attempt:
                url = start_workbench(attempt, network, authorization, sco=sco, desk_origin=desk_origin)
                cleanup.callback(attempt.pop_all().close)
                return url
        except KeyboardInterrupt:
            reason = "Startup was interrupted."
        except subprocess.CalledProcessError as error:
            # Docker's complete command can contain configuration. Its exit status is enough here.
            reason = f"The Workbench command exited with status {error.returncode}."
        except subprocess.TimeoutExpired:
            reason = "Startup timed out."
        except Exception as error:
            # Keep failures in this optional service out of the warehouse's cleanup scope.
            reason = str(error) if isinstance(error, (RuntimeError, ValueError, OSError)) else type(error).__name__

        print(f"Workbench is offline. {reason}", flush=True)
        print("Sam's desk stays open at the same address. You can keep working on the inspection.", flush=True)
        while True:
            print("Type retry to start just Workbench, or stop to close the desk and discard this practice session.", flush=True)
            try:
                action = input().strip().lower()
            except EOFError:
                return None
            if action == "retry":
                print("Retrying Workbench with the current warehouse.", flush=True)
                break
            if action == "stop":
                return None


def stop_on_signal():
    """Run the normal cleanup when the terminal closes or the process is asked to stop.

    A forced kill cannot run any cleanup. The next launch recovers that session instead.
    """
    def interrupt(signum, frame):
        for name in names:
            signal.signal(getattr(signal, name), signal.SIG_IGN)  # Let cleanup finish.
        raise KeyboardInterrupt

    names = [name for name in ("SIGTERM", "SIGHUP", "SIGBREAK") if hasattr(signal, name)]
    for name in names:
        signal.signal(getattr(signal, name), interrupt)


def main(*, reader_review=False):
    started = time.monotonic()
    with ExitStack() as cleanup:
        network, sco, password, _, origin = start_warehouse_services(cleanup)
        if (PAGE_FILE.parent / "demo/desk-template.html.in").is_file():
            from prepare_replay import build_verified_pages
            build_verified_pages()
        print("Preparing the supplier and inventory gauges...", flush=True)
        authorization = create_analytics_access(cleanup, network, sco, password)
        install_supplier_analytics(sco, authorization)
        install_expiry_analytics(sco, authorization)
        print("Loading the archived KCXY weather readings and opening the inspection in SCO...", flush=True)
        weather = initialize_weather(sco, authorization)
        check_desk(origin, weather)
        if reader_review:
            prepare_reader_handoff(origin, weather["issueUid"])
        print(f"Warehouse desk: {origin}{PAGE_ROUTE}", flush=True)
        print("You can open Sam's desk now. Keep this terminal open while Workbench starts.", flush=True)
        workbench = start_workbench_for_desk(cleanup, network, authorization, sco, origin)
        if workbench is None:
            return
        print(f"SCO Workbench: {workbench}/workbench?view=dashboard", flush=True)
        print(f"Ready in {time.monotonic() - started:.1f} seconds.", flush=True)
        print("Keep this terminal open. Press Enter or Ctrl+C to stop and discard this practice session.", flush=True)
        try:
            input()
        except EOFError:
            pass


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader-review", action="store_true",
                        help="Prepare an incoming shift's saved inspection in a fresh private warehouse.")
    parser.add_argument("--cleanup", action="store_true",
                        help="Remove desk sessions left by a closed terminal, then exit. Running desks are kept.")
    arguments = parser.parse_args()
    if arguments.cleanup:
        from desk_session import cleanup_main
        cleanup_main()
        sys.exit(0)
    stop_on_signal()
    try:
        main(reader_review=arguments.reader_review)
    except KeyboardInterrupt:
        print("Warehouse desk stopped.")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Warehouse startup failed: {error}")
