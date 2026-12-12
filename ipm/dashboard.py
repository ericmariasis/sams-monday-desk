"""Read the invited warehouse's own KPI facts and saved inspection."""
import csv
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path

from .inspection_iris import B02, WAREHOUSE, crew_report
from .runtime import fixture


HERE = Path(__file__).resolve().parent
STATION = "KCXY"
HIGH_THRESHOLD = 85
RESET_THRESHOLD = 75
AS_OF = "2026-12-11"
CUTOFF = "2026-12-12 00:00:00"


def insert_missing_records(table, records, existing, statement_class):
    columns = next(records)
    if columns[0] != "uid" or not all(c.isascii() and c.isalnum() for c in columns):
        raise ValueError("Invalid columns in verified " + table + " extract")
    statements = {}
    for row in records:
        if row[0] in existing:
            continue
        if len(row) != len(columns):
            raise ValueError("Invalid field count in verified " + table + " extract")
        present = tuple(value != "" for value in row)
        if present not in statements:
            placeholders = ",".join("?" if populated else "NULL" for populated in present)
            sql = f"INSERT INTO SC_Data.{table} ({','.join(columns)}) VALUES ({placeholders})"
            statement = statement_class._New()
            statement._SelectMode = 1  # The pinned extract uses ODBC dates and timestamps.
            if statement._Prepare(sql) != 1:
                raise ValueError("Could not prepare import for " + table)
            statements[present] = statement
        result = statements[present]._Execute(*(value for value in row if value != ""))
        if result._SQLCODE < 0:
            raise ValueError(f"Failed to import {table} {row[0]}: {result._Message}")
        existing.add(row[0])


def seed_receipts():
    """Load the verified incoming extracts in parent order, within the install transaction."""
    import iris
    for table in ("Location", "Product", "Carrier", "Supplier", "PurchaseOrder",
                  "PurchaseOrderLine", "SupplyShipment", "SupplyShipmentLine"):
        # Reinstalling an older shift must preserve any existing or corrected native record.
        existing = {row[0] for row in iris.sql.exec(f"SELECT uid FROM SC_Data.{table}")}
        with (HERE / "local-data/data/incoming" / (table + ".csv")).open(encoding="utf-8-sig", newline="") as source:
            insert_missing_records(table, csv.reader(source), existing, iris.cls("%SQL.Statement"))


def seed_weather(issue):
    """Restore the station archive and associate its final high-humidity episode with Hilltop."""
    import iris
    archive = json.loads((HERE / "KCXY.json").read_text(encoding="utf-8"))
    episode = None
    samples = []
    for row in archive:
        stamp, humidity = row["observedAtUTC"], int(row["relativeHumidityPct"])
        if humidity <= RESET_THRESHOLD:
            episode = None
        elif humidity >= HIGH_THRESHOLD and episode is None:
            episode = stamp
        samples.append((stamp, humidity, episode))
    if not episode:
        raise ValueError("The weather archive has no final high-humidity episode")
    existing = {stamp: float(value) for stamp, value in iris.sql.exec(
        "SELECT ObservedAt, RelativeHumidity FROM Holiday.HumidityReading WHERE Warehouse=? AND Station=?",
        WAREHOUSE, STATION)}
    for stamp, humidity, started in samples:
        if stamp in existing:
            if existing[stamp] != humidity:
                raise ValueError("Existing KCXY reading differs from the archive at " + stamp)
            continue
        args = (WAREHOUSE, STATION, stamp, humidity, int(humidity >= HIGH_THRESHOLD))
        if started == episode:
            iris.sql.exec("""INSERT INTO Holiday.HumidityReading
                (Warehouse,Station,ObservedAt,RelativeHumidity,IsHigh,IssueUid) VALUES (?,?,?,?,?,?)""", *args, issue)
        else:
            iris.sql.exec("""INSERT INTO Holiday.HumidityReading
                (Warehouse,Station,ObservedAt,RelativeHumidity,IsHigh) VALUES (?,?,?,?,?)""", *args)


def percentage(row):
    numerator, denominator = (Decimal(str(x or 0)) for x in row)
    percent = int((100 * numerator / denominator).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if denominator else None
    return {"value": percent, "numerator": float(numerator), "denominator": float(denominator)}


def read_dashboard(issue):
    import iris
    # These two shared SQL definitions also supply the full Workbench KPI cubes.
    expiry_source = (HERE / "expiry_lots.sql").read_text(encoding="utf-8")
    receipt_source = (HERE / "supplier_receipts.sql").read_text(encoding="utf-8")
    expiry = next(iter(iris.sql.exec(
        "SELECT SUM(CASE WHEN riskBand='Expiring' THEN quantity ELSE 0 END), SUM(quantity) FROM ("
        + expiry_source + ") lots WHERE warehouseCode=?", WAREHOUSE)))
    supplier = next(iter(iris.sql.exec(
        "SELECT SUM(onTime), COUNT(*) FROM (" + receipt_source +
        ") receipts WHERE destinationLocationId=? AND actualTimeOfArrival<?", WAREHOUSE, CUTOFF)))
    reading_sql = "SELECT ObservedAt, RelativeHumidity FROM Holiday.HumidityReading WHERE Warehouse=? AND Station=?"
    latest = next(iter(iris.sql.exec(reading_sql + " ORDER BY ObservedAt DESC", WAREHOUSE, STATION)), None)
    opened = next(iter(iris.sql.exec(reading_sql + " AND IssueUid=? ORDER BY ObservedAt", WAREHOUSE, STATION, issue)), None)
    humidity = {"value": float(latest[1]) if latest else None, "stationId": STATION,
                "observedAt": latest[0] if latest else None, "highThresholdPct": HIGH_THRESHOLD,
                "episodeStartedAt": opened[0] if opened else None,
                "episodeOpeningHumidityPct": float(opened[1]) if opened else None}

    reports = fixture()["reports"]
    crew = json.loads(crew_report(issue, json.dumps(reports)))
    if "error" in crew:
        return json.dumps(crew)
    decision = next(iter(iris.sql.exec("SELECT decision FROM Holiday.InspectionDecision WHERE issueUid=? AND lotId=?",
                                       issue, B02)), None)
    lot = next(iter(iris.sql.exec("SELECT expirationDate FROM SC_Data.ProductInventory WHERE uid=? AND siteLocationId=?",
                                  B02, WAREHOUSE)))
    from .audit import audit_rows
    crew["edits"] = audit_rows(crew)
    crew.update(aisle=reports[0]["aisle"], bin=reports[0]["bin"], expiry=str(lot[0])[:10],
                decision=decision[0] if decision else "pending")
    from .score import supplier_views
    try:
        # Resolve the Embedded Python SQL proxy on each call in this process.
        views = supplier_views(lambda sql, *args: list(iris.sql.exec(sql, *args)), receipt_source, WAREHOUSE, CUTOFF)
    except Exception as exc:
        # A secondary explanation must never prevent a shift from reading its stock hold.
        views = {"unavailable": type(exc).__name__}
    return json.dumps({"issueUid": issue, "supplierViews": views, "asOf": AS_OF, "gauges": {"expiry": percentage(expiry),
                      "supplier": percentage(supplier), "humidity": humidity}, "inspection": crew}, separators=(",", ":"))
