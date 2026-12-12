"""Run the Corner Pantry example inside a disposable, port-free SCO database."""

import csv
import re
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from pick_lot import EXCLUSION_DAYS, QUERY, ROOT
from supplier_fixtures import fixture_tables


IMAGE = "containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3"
WAREHOUSE = "LOC-WARE-001"
PRODUCT = "PART002"
SHIP_DATE = date(2026, 12, 14)
EXPECTED = ("a19888ce-e9a9-4f0a-8783-a5829e81bd03", date(2027, 1, 9), 880, 26)


def literal(value):
    """Quote a single-line ObjectScript string for the native IRIS session."""
    if "\n" in value or "\r" in value:
        raise ValueError("Expected a single-line value")
    return '"' + value.replace('"', '""') + '"'


def execute_sql(sql, values):
    args = ",".join(literal(value) for value in values)
    return [
        "set status=stmt.%Prepare(" + literal(" ".join(sql.split())) + ")",
        "if status'=1 do $SYSTEM.Status.DisplayError(status) halt",
        "set result=stmt.%Execute(" + args + ")",
        'if result.%SQLCODE<0 write "SQL error ",result.%SQLCODE,": ",result.%Message,! halt',
    ]


def fixture_statements():
    """Load the six official peppermint-bark lots using the caller's statement and transaction."""
    lines = execute_sql(
        "INSERT OR UPDATE INTO SC_Data.Location (uid,name,type,status,street,city,stateProvince,"
        "country,postalCode,coordinates) VALUES (?,?,?,?,?,?,?,?,?,?)",
        [WAREHOUSE, "CrunchCo Distribution Center", "Warehouse", "Active", "1500 Sweetwater Rd",
         "Harrisburg", "PA", "USA", "17111", "40.264070, -76.795410"],
    )
    lines += execute_sql(
        "INSERT OR UPDATE INTO SC_Data.Product (uid,name,type,productCategory,productFamily) "
        "VALUES (?,?,?,?,?)",
        [PRODUCT, "Peppermint Bark (8 oz)", "Part", "Candy", "Peppermint"],
    )
    with (ROOT / "data" / "productInventory.csv").open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            if row["ProductId"] == PRODUCT and row["LocationId"] == WAREHOUSE:
                lines += execute_sql(
                    "INSERT OR UPDATE INTO SC_Data.ProductInventory "
                    "(uid,siteLocationId,productId,quantity,quantityUom,expirationDate) "
                    "VALUES (?,?,?,?,?,?)",
                    [row[key] for key in ("id", "LocationId", "ProductId", "Quantity", "UoM", "ExpirationDate")],
                )
    return lines


def warehouse_fixture_tables():
    """Yield the existing shipment tables, then the full inventory with its native SCO columns."""
    yield from fixture_tables()
    headers = ("id", "LocationId", "ProductId", "Quantity", "UoM", "ExpirationDate")
    columns = ("uid", "siteLocationId", "productId", "quantity", "quantityUom", "expirationDate")
    with (ROOT / "data" / "productInventory.csv").open(encoding="utf-8-sig", newline="") as source:
        rows = [tuple(row[key] for key in headers) for row in csv.DictReader(source)]
    yield "ProductInventory", columns, rows


def incoming_fixture_statements(container):
    """Stream shipment and stock fixtures into SCO after their parent records in the same transaction."""
    destination = "/tmp/holiday-shipment-fixture.tsv"
    lines = [
        "set source=##class(%Stream.FileCharacter).%New()",
        "set status=source.LinkToFile(" + literal(destination) + ")",
        "if status'=1 do $system.Status.DisplayError(status) halt",
    ]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "fixture.tsv"
        with path.open("w", encoding="utf-8", newline="\n") as output:
            for table, columns, rows in warehouse_fixture_tables():
                # Reuse one statement per set of non-NULL columns. The stream keeps the
                # data separate from the ObjectScript commands sent to the IRIS session.
                groups = {}
                for row in rows:
                    present = tuple(i for i, value in enumerate(row) if value != "")
                    groups.setdefault(present, []).append(row)
                for present, group in groups.items():
                    placeholders = ",".join("?" if i in present else "NULL" for i in range(len(columns)))
                    sql = f"INSERT OR UPDATE INTO SC_Data.{table} ({','.join(columns)}) VALUES ({placeholders})"
                    arguments = ",".join(f"$piece(rec,$char(9),{i+1})" for i in range(len(present)))
                    lines += [
                        "set status=stmt.%Prepare(" + literal(sql) + ")",
                        "if status'=1 do $system.Status.DisplayError(status) halt",
                        f"for n=1:1:{len(group)} {{ set rec=source.ReadLine(,.sc) "
                        f"if (sc'=1)!($length(rec,$char(9))'={len(present)}) "
                        f'{{ write "Invalid {table} fixture record ",n,! halt }} '
                        f"set result=stmt.%Execute({arguments}) "
                        f'if result.%SQLCODE<0 {{ write "{table} ",$piece(rec,$char(9),1),": ",result.%Message,! halt }} }}',
                    ]
                    for row in group:
                        if any(any(char in row[i] for char in "\t\r\n") for i in present):
                            raise ValueError(f"Unexpected line break or tab in {table} record {row[0]}")
                        output.write("\t".join(row[i] for i in present) + "\n")
        subprocess.run(["docker", "cp", str(path), f"{container}:{destination}"], check=True)
    return lines


def query_session():
    # All fixture writes occur in a transaction in this run's private container.
    lines = [
        'write "IRIS engine: ",$zversion," | Namespace: ",$namespace,!',
        "tstart",
        "set stmt=##class(%SQL.Statement).%New(),stmt.%SelectMode=1",
    ]
    lines += fixture_statements()
    cutoff = SHIP_DATE + timedelta(days=EXCLUSION_DAYS + 1)
    lines += execute_sql(QUERY, [PRODUCT, WAREHOUSE, cutoff.isoformat()])
    lines += [
        'if \'result.%Next() write "No eligible lot returned",! halt',
        'write "IRIS_RESULT|",result.%GetData(1),"|",result.%GetData(2),"|",result.%GetData(3),!',
        "trollback 1",
        "halt",
    ]
    return "\n".join(lines) + "\n"


def session(container, commands, timeout=30):
    return subprocess.run(
        ["docker", "exec", "-i", container, "iris", "session", "IRIS", "-U", "SC"],
        input=commands, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
    )


def main():
    from contest_fixtures import prepare_contest_data
    prepare_contest_data()
    print("Starting the official SCO image. The first run downloads it.", flush=True)
    container = subprocess.check_output(["docker", "run", "--rm", "-d", IMAGE], text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{64}", container):
        raise RuntimeError(f"Docker returned an unexpected container ID: {container}")
    try:
        deadline = time.monotonic() + 150
        while True:
            probe = session(container, 'write "SC_READY|",$namespace,!\nhalt\n')
            if probe.returncode == 0 and re.search(r"SC_READY\|SC\s", probe.stdout):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("SCO did not open namespace SC. Last response:\n" + probe.stdout)
            time.sleep(2)
        result = session(container, query_session())
        print(result.stdout)
        match = re.search(r"IRIS_RESULT\|([0-9a-f-]{36})\|(\d{4}-\d\d-\d\d)[^|\r\n]*\|([\d.]+)", result.stdout)
        if result.returncode or not match:
            raise RuntimeError("IRIS did not return a lot. See the native session output above.")
        uid, expiration, quantity = match.groups()
        expires_on = date.fromisoformat(expiration)
        days_left = (expires_on - SHIP_DATE).days
        if (uid, expires_on, Decimal(quantity), days_left) != EXPECTED:
            raise RuntimeError(f"Unexpected IRIS result: {uid}, {expiration}, {quantity}, {days_left} days")
        print(f"Verified on IRIS: {PRODUCT} | expires {expiration} | {quantity} units | {days_left} days remaining")
    finally:
        subprocess.run(["docker", "stop", container], check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
