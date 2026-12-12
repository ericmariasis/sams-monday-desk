"""Find the first shippable lot in the CrunchCo snapshot or a loaded SCO instance."""

import argparse
import csv
import os
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from getpass import getpass
from pathlib import Path


ROOT = Path(__file__).resolve().parent
QUERY = (ROOT / "next_lot.sql").read_text(encoding="utf-8")
EXCLUSION_DAYS = 21


def load_snapshot(connection):
    connection.execute("ATTACH DATABASE ':memory:' AS SC_Data")
    connection.execute("""
        CREATE TABLE SC_Data.ProductInventory (
            uid TEXT PRIMARY KEY, siteLocationId TEXT, productId TEXT,
            quantity NUMERIC, quantityUom TEXT, expirationDate TEXT
        )
    """)
    with (ROOT / "data" / "productInventory.csv").open(encoding="utf-8-sig", newline="") as source:
        connection.executemany("""
            INSERT INTO SC_Data.ProductInventory
                (uid, siteLocationId, productId, quantity, quantityUom, expirationDate)
            VALUES (:id, :LocationId, :ProductId, :Quantity, :UoM, NULLIF(:ExpirationDate, ''))
        """, csv.DictReader(source))


def next_lot(connection, product, warehouse, ship_date):
    # An expiration anywhere on day 21 still falls within the next three weeks.
    first_eligible_date = ship_date + timedelta(days=EXCLUSION_DAYS + 1)
    with closing(connection.cursor()) as cursor:
        cursor.execute(QUERY, (product, warehouse, first_eligible_date.isoformat()))
        return cursor.fetchone()


def connect_to_iris():
    try:
        from iris import dbapi
    except ImportError:
        raise SystemExit("Install the driver with: python -m pip install intersystems-irispython")
    username = os.environ.get("IRIS_USERNAME") or input("IRIS username: ")
    password = os.environ.get("IRIS_PASSWORD") or getpass("IRIS password: ")
    return dbapi.connect(os.getenv("IRIS_HOST", "localhost"), int(os.getenv("IRIS_PORT", "1972")),
                         os.getenv("IRIS_NAMESPACE", "SC"), username, password)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", help="Product ID, e.g. PART002 for peppermint bark")
    parser.add_argument("ship_date", type=date.fromisoformat, metavar="YYYY-MM-DD")
    parser.add_argument("--warehouse", default="LOC-WARE-001")
    parser.add_argument("--iris", action="store_true", help="Read live SCO inventory via IRIS DB-API")
    args = parser.parse_args()

    with closing(connect_to_iris() if args.iris else sqlite3.connect(":memory:")) as connection:
        if not args.iris:
            load_snapshot(connection)
        lot = next_lot(connection, args.product, args.warehouse, args.ship_date)

    print(f"{args.product} | {args.warehouse} | Ship {args.ship_date}")
    if lot is None:
        print("No eligible in-stock lot. Check incoming stock.")
        return
    uid, expiration, quantity, unit = lot
    expires_on = date.fromisoformat(str(expiration)[:10])
    days_left = (expires_on - args.ship_date).days
    print(f"Pick lot {uid}")
    print(f"Expires {expires_on} | {quantity} {unit} on hand | {days_left} days remaining")


if __name__ == "__main__":
    main()
