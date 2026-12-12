"""Deliver station CSVs to SCO's file service and collect the corresponding BPL receipts."""

import csv
import io
import math
from datetime import datetime
from pathlib import Path
import tempfile
import time
import uuid

from humidity_weather import STATION_ID, WAREHOUSE
from pick_lot import ROOT
from verify_iris import literal

BASE = "/tmp/holiday-weather"
HEADER = ("batch", "rowNumber", "warehouse", "stationId", "observedAtUTC", "relativeHumidityPct")
CLASSES = ("WeatherFileRow", "WeatherImportReceipt", "WeatherMapping", "WeatherProcess", "WeatherFileService")


def csv_for_delivery(batch, samples):
    if len(batch) != 32 or any(c not in "0123456789abcdef" for c in batch):
        raise ValueError("Invalid weather delivery identifier")
    target = io.StringIO(newline="")
    writer = csv.writer(target, lineterminator="\n")
    writer.writerow(HEADER)
    for index, row in enumerate(samples, 1):
        stamp, pct = row["observedAt"], row["relativeHumidityPct"]
        if row["stationId"] != STATION_ID or row["warehouse"] != WAREHOUSE:
            raise ValueError("Unexpected weather station or warehouse")
        if datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").strftime("%Y-%m-%dT%H:%M:%SZ") != stamp:
            raise ValueError("Expected a UTC weather timestamp")
        if type(pct) not in (int, float) or not math.isfinite(pct) or not 0 <= pct <= 100:
            raise ValueError("Invalid outdoor relative humidity")
        # All station inputs are simple numeric observations. Never change their precision silently.
        percent = format(pct, ".8f").rstrip("0").rstrip(".")
        if float(percent) != pct:
            raise ValueError("Weather percentage exceeds supported station precision")
        writer.writerow((batch, index, WAREHOUSE, STATION_ID, stamp, percent))
    return target.getvalue()


def install_native_weather(sco):
    from humidity_run import native
    from verify_rest import checked, docker
    docker("exec", sco, "mkdir", "-p", BASE + "/inbox")
    commands = []
    for name in CLASSES:
        target = f"/tmp/Holiday.{name}.cls"
        docker("cp", str(ROOT / f"src/Holiday/{name}.cls"), f"{sco}:{target}")
        commands += checked(f'$system.OBJ.Load("{target}","ck")')
    commands += checked("##class(Holiday.WeatherFileService).InstallHosts()")
    native(sco, commands, "native file adapter, DTL and BPL installation")


def ingest_native_weather(sco, samples):
    from humidity_run import native
    from verify_rest import docker
    if not samples:
        return []
    batch = uuid.uuid4().hex
    content = csv_for_delivery(batch, samples)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / (batch + ".csv")
        path.write_text(content, encoding="ascii", newline="\n")
        incoming = BASE + "/inbox/" + path.name
        staged = BASE + "/" + path.name
        docker("cp", str(path), f"{sco}:{staged}")
        docker("exec", sco, "mv", staged, incoming)
    # Match the business receipt to a real persisted production request and its original CSV row.
    # A direct call to the rule class or BPL helper cannot satisfy this check.
    sql = ("SELECT receipt.RowNumber, receipt.ObservedAt, receipt.RelativeHumidity, receipt.Outcome, receipt.IssueUid "
           "FROM Holiday.WeatherImportReceipt receipt JOIN Holiday.WeatherFileRow rowmsg "
           "ON rowmsg.Batch=receipt.Batch AND rowmsg.RowNumber=receipt.RowNumber "
           "JOIN Ens.MessageHeader h ON h.MessageBodyId=rowmsg.ID "
           "WHERE receipt.Batch=? AND h.SourceConfigName='Holiday.WeatherFileService' "
           "AND h.TargetConfigName='Holiday.WeatherProcess' AND h.MessageBodyClassName='Holiday.WeatherFileRow' "
           "ORDER BY receipt.RowNumber")
    query = [
        "set rs=##class(%SQL.Statement).%ExecDirect(," + literal(sql) + "," + literal(batch) + ")",
        'if rs.%SQLCODE<0 write rs.%Message,! halt',
        'while rs.%Next() { write !,"HUMIDITY_DATA|",rs.%GetData(1),"|",rs.%GetData(2),"|",rs.%GetData(3),"|",rs.%GetData(4),"|",rs.%GetData(5),! }',
        'if rs.%SQLCODE<0 write rs.%Message,! halt',
    ]
    deadline = time.monotonic() + 45
    while True:
        receipts = native(sco, query, "native weather file receipt lookup")
        if len(receipts) == len(samples):
            break
        if time.monotonic() >= deadline:
            logs = native(sco, [
                'set r=##class(%SQL.Statement).%ExecDirect(,"SELECT TOP 5 ConfigName, Text FROM Ens_Util.Log WHERE Type=1 ORDER BY ID DESC")',
                'if r.%SQLCODE=0 { while r.%Next() { write !,"HUMIDITY_DATA|",r.%GetData(1)," ",$extract(r.%GetData(2),1,400),! } }',
            ], "weather production event log")
            raise RuntimeError(f"Weather CSV {batch} returned {len(receipts)}/{len(samples)} BPL receipts. "
                               f"Inspect the weather production Event Log. Latest errors: {logs!r}")
        time.sleep(.4)
    results = []
    for index, (receipt, wanted) in enumerate(zip(receipts, samples), 1):
        n, stamp, percent, outcome, issue = receipt.split("|")
        if (int(n), stamp, float(percent)) != (index, wanted["observedAt"], wanted["relativeHumidityPct"]):
            raise RuntimeError("The native DTL output does not match the delivered station observation")
        results.append({"action": outcome, "issueId": issue or None})
    print(f"Native weather CSV {batch}: {len(results)} mapped rows via Holiday.WeatherMapping and Holiday.WeatherProcess.", flush=True)
    return results
