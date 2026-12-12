"""Read the December 11 warehouse expiry snapshot used by the dashboard."""

import csv

from pick_lot import ROOT, load_snapshot


AS_OF = "2026-12-11"
WINDOW_END = "2027-01-01"
WAREHOUSE = "LOC-WARE-001"
VIEW_SQL = (ROOT / "expiry_lots.sql").read_text(encoding="utf-8")
SUMMARY_SQL = (ROOT / "expiry_products.sql").read_text(encoding="utf-8")
DETAIL_SQL = (ROOT / "expiry_detail.sql").read_text(encoding="utf-8")
UNIT_COUNTS = ("onHandUnits", "expiringUnits", "expiredUnits", "undatedUnits")


def load_expiry_snapshot(db):
    """Load the contest inventory, product names and lot-level fact view into SQLite."""
    load_snapshot(db)
    db.execute("CREATE TABLE SC_Data.Product (uid TEXT PRIMARY KEY, name TEXT)")
    with (ROOT / "data/incoming/Product.csv").open(encoding="utf-8-sig", newline="") as source:
        db.executemany("INSERT INTO SC_Data.Product VALUES (:uid,:name)", csv.DictReader(source))
    db.execute("CREATE VIEW SC_Data.HolidayExpiryLots AS " + VIEW_SQL)


def summary(db, warehouse=WAREHOUSE):
    cursor = db.execute(SUMMARY_SQL, (warehouse,))
    names = [column[0] for column in cursor.description]
    products = [dict(zip(names, row)) for row in cursor]
    totals = {key: sum(row[key] for row in products) for key in UNIT_COUNTS}
    return {"warehouse": warehouse, "asOf": AS_OF, "windowEnd": WINDOW_END,
            **totals, "products": products}


def detail(db, product_id, warehouse=WAREHOUSE):
    lots = [{"lotId": lot_id, "expirationDate": expires[:10], "quantity": quantity, "unit": unit}
            for lot_id, expires, quantity, unit in db.execute(DETAIL_SQL, (warehouse, product_id))]
    return {"warehouse": warehouse, "asOf": AS_OF, "windowEnd": WINDOW_END,
            "productId": product_id, "lots": lots}
