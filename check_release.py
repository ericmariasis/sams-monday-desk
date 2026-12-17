"""Prepare verified contest data, run every test and optionally build a disposable SCO desk."""
import argparse
from pathlib import Path
import subprocess
import sys
from time import monotonic
import unittest

import contest_fetch
from contest_fixtures import checked_path, prepare_contest_data

ROOT = Path(__file__).resolve().parent
# These tests must actually finish. A successful discovery of fewer tests isn't sufficient.
REQUIRED = {
    "test_basket_capacity.BasketCapacityTests.test_lot_evidence_uses_the_ship_date_boundary",
    "test_monday_recheck.VerifiedWarehouse.test_backlog_dates_and_count_are_separate",
    "test_monday_decisions.ReceiptDateTest.test_comparison_date_requires_confirmation_before_writes",
    "test_evergreen_offer.GoldenOven.test_all_splits_and_handoff",
    "test_release_checks.RecordedOffers.test_only_fourteen_protects_the_twelve_pack_plan_and_adds_lakeview",
}


class ReleaseResults(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = set()

    def addSuccess(self, test):
        self.passed.add(test.id())
        super().addSuccess(test)


def require_coverage(result):
    if not result.wasSuccessful() or result.skipped or result.expectedFailures:
        raise RuntimeError("Every discovered test must pass. Review failures, errors and skips above.")
    missing = REQUIRED - result.passed
    if missing:
        raise RuntimeError("Required tests did not pass: " + ", ".join(sorted(missing)))


def seed_cache(cache):
    """Import only the pinned bytes, without downloading into or modifying the supplied cache."""
    revision = contest_fetch.REV
    source = cache.resolve(strict=True) / revision
    local = checked_path(ROOT, ".contest-cache/" + revision)
    local.mkdir(parents=True, exist_ok=True)
    for name, pin in contest_fetch.manifest().items():
        data = (source / name).read_bytes()
        contest_fetch.validate(data, name, pin)
        target = checked_path(local, name)
        if not target.exists():
            with target.open("xb") as out:
                out.write(data)


def check_workbench():
    start = monotonic()
    command = [sys.executable, "-B", "-u", "-X", "utf8", "verify_rest.py", "--workbench"]
    with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, encoding="utf-8") as proc:
        basket = gauges = ""
        for line in proc.stdout:
            print(line, end="", flush=True)
            if line.startswith("Verified basket capacity on IRIS:"):
                basket = line.strip()
            if line.startswith("Verified SCO Workbench gauges:"):
                gauges = line.strip()
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, command)
    if basket != "Verified basket capacity on IRIS: 35 Peppermint Lovers Baskets for a forecast of 80.":
        raise RuntimeError("No verified IRIS result for 35 of 80 baskets")
    for expected in ("HolidayExpiringInventory 53%", "HolidaySupplierOnTime 60%", "HolidayWarehouseHumidity 89%"):
        if expected not in gauges:
            raise RuntimeError("Missing Workbench result: " + expected)
    print(f"PASS disposable IRIS and Workbench in {monotonic()-start:.1f}s, 35/80 baskets, gauges 53% 60% 89%")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cache", type=Path, help="Read the 16 verified source files from another .contest-cache directory")
    cli.add_argument("--workbench", action="store_true", help="Also run the fresh Docker installation and HTTP checks")
    args = cli.parse_args()
    start = monotonic()
    if args.cache:
        seed_cache(args.cache)
    # Discovery imports the fixture-dependent test classes, so preparation must happen first.
    prepare_contest_data()
    print(f"PASS 16 source files and 14 generated CSVs, revision {contest_fetch.REV}")
    suite = unittest.defaultTestLoader.discover(str(ROOT))
    result = unittest.TextTestRunner(verbosity=2, resultclass=ReleaseResults).run(suite)
    require_coverage(result)
    print(f"PASS {result.testsRun} tests, none skipped, data and tests in {monotonic()-start:.1f}s")
    print("PASS 21 days rejected and 22 accepted, Monday 82 to 91 of 200, Evergreen 0833 short one")
    print("PASS receipt dates that change the comparison require confirmation before either write")
    print("PASS 431 offers x 200 orders, only 14 keeps the 12-pack commitments and adds Lakeview")
    if args.workbench:
        check_workbench()


if __name__ == "__main__":
    main()
