"""Show supplier on-time delivery rates from the bundled CrunchCo snapshot."""

import argparse
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from supplier_fixtures import load_supplier_snapshot


SNAPSHOT = date(2026, 12, 11)
QUERY_FILE = Path(__file__).with_name("supplier_performance.sql")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warehouse", default="LOC-WARE-001", help="Destination warehouse ID")
    args = parser.parse_args()

    with closing(sqlite3.connect(":memory:")) as db:
        load_supplier_snapshot(db)
        db.row_factory = sqlite3.Row
        cutoff = (SNAPSHOT + timedelta(days=1)).isoformat() + " 00:00:00"
        rows = db.execute(QUERY_FILE.read_text(encoding="utf-8"), (args.warehouse, cutoff)).fetchall()

    width = max([len("All suppliers")] + [len(row["supplierName"]) for row in rows])
    print(f"Supplier delivery performance | {args.warehouse} | Through {SNAPSHOT}")
    print("On time means received by the supplier's committed calendar date.")
    print()
    print(f"{'Supplier':<{width}}  {'On time':>8}  {'Late':>8}  {'Scored receipts':>15}  {'On-time rate':>12}")

    def show_row(name, on_time, late, received):
        rate = f"{on_time / received:.1%}" if received else "N/A"
        print(f"{name:<{width}}  {on_time:>8,}  {late:>8,}  {received:>15,}  {rate:>12}")

    for row in rows:
        show_row(row["supplierName"], row["onTime"], row["late"], row["totalReceived"])
    print()
    show_row("All suppliers", sum(row["onTime"] for row in rows), sum(row["late"] for row in rows),
             sum(row["totalReceived"] for row in rows))


if __name__ == "__main__":
    main()
