"""Read the contest shipment and purchase-order extract for SQLite and SCO."""

import csv
import re
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parent
TABLES = ("Location", "Product", "Carrier", "Supplier", "PurchaseOrder",
          "PurchaseOrderLine", "SupplyShipment", "SupplyShipmentLine")


def fixture_tables():
    """Yield each native table's columns and CSV records, parents first."""
    for table in TABLES:
        path = ROOT / "data" / "incoming" / f"{table}.csv"
        with path.open(encoding="utf-8-sig", newline="") as source:
            records = csv.reader(source)
            columns = next(records)
            if not columns or columns[0] != "uid" or any(
                not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", column) for column in columns
            ):
                raise ValueError(f"Invalid SCO column names in {path.name}")
            rows = list(records)
            if any(len(row) != len(columns) for row in rows):
                raise ValueError(f"Invalid CSV row in {path.name}")
            yield table, columns, rows


def load_supplier_snapshot(connection):
    """Load the full shipment fixture and the shared fact view into a fresh SQLite connection."""
    connection.execute("ATTACH DATABASE ':memory:' AS SC_Data")
    numeric = {"quantity", "quantityShipped", "orderValue", "value", "lineNumber", "purchaseOrderLineNumber"}
    for table, columns, rows in fixture_tables():
        definitions = ["uid TEXT PRIMARY KEY"]
        definitions += [column + (" NUMERIC" if column in numeric else " TEXT") for column in columns[1:]]
        connection.execute(f"CREATE TABLE SC_Data.{table} ({','.join(definitions)})")
        placeholders = ",".join("?" for _ in columns)
        connection.executemany(
            f"INSERT INTO SC_Data.{table} VALUES ({placeholders})",
            ([value or None for value in row] for row in rows),
        )
    connection.execute("CREATE INDEX SC_Data.shipment_line_header ON SupplyShipmentLine(supplyShipmentId)")
    view_select = (ROOT / "supplier_receipts.sql").read_text(encoding="utf-8")
    connection.execute("CREATE VIEW SC_Data.HolidaySupplierReceipts AS " + view_select)


def incoming_snapshot(product_id, warehouse, as_of):
    """Build the incoming-stock API payload from the bundled shipment records."""
    tomorrow = date.fromisoformat(as_of) + timedelta(days=1)
    cutoff = tomorrow.isoformat() + " 00:00:00"
    following = (tomorrow + timedelta(days=1)).isoformat() + " 00:00:00"
    query = (ROOT / "incoming_stock.sql").read_text(encoding="utf-8")
    with closing(sqlite3.connect(":memory:")) as db:
        load_supplier_snapshot(db)
        rows = db.execute(query, (cutoff, following, product_id, warehouse, cutoff))
        shipments = [
            {"shipmentId": uid, "supplier": supplier, "status": status,
             "shippedDate": shipped.replace(" ", "T"), "estimatedArrival": eta.replace(" ", "T") if eta else None,
             "quantity": quantity, "unit": unit, "receiptStatus": "unconfirmed", "shelfLifeStatus": "unknown",
             "shipmentLineId": line_id, "supplierId": supplier_id, "arrivalWindow": window,
             "committedArrival": commitment.replace(" ", "T") if commitment else None}
            for uid, supplier, status, shipped, eta, quantity, unit, line_id, supplier_id, commitment, window in rows
        ]
    return {"productId": product_id, "warehouse": warehouse, "asOf": as_of, "shipments": shipments}
