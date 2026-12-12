"""Prove the CSV, native production route, observation and issue counts in a fresh private SCO."""

import re
import subprocess
import time

from humidity_run import ingest, install_service, native, read_issues
from humidity_weather import load_replay
from verify_iris import IMAGE, literal, session
from verify_rest import docker


def count(sco, select):
    result = native(sco, [
        "set rs=##class(%SQL.Statement).%ExecDirect(," + literal(select) + ")",
        'if rs.%SQLCODE<0 write rs.%Message,! halt',
        'if rs.%Next() write !,"HUMIDITY_DATA|",rs.%GetData(1),!',
    ], "independent count")
    if len(result) != 1:
        raise RuntimeError("Missing native verification count")
    return int(result[0])


def verify(sco):
    samples = load_replay()
    install_service(sco)
    replies = ingest(sco, samples)
    if [x["action"] for x in replies] != ["normal","normal","opened","continuing","recovered","normal","opened","continuing"]:
        raise RuntimeError("Incorrect episode transitions")
    first_issue, current = replies[2]["issueId"], replies[6]["issueId"]
    if not current or not first_issue or current == first_issue or replies[7]["issueId"] != current:
        raise RuntimeError("Expected two distinct native issue IDs")
    issues = sorted(read_issues(sco))
    if issues != sorted([(first_issue,"open",samples[0]["warehouse"]), (current,"open",samples[0]["warehouse"])]):
        raise RuntimeError("Native SCO issues disagree with the episode results")
    query = ("SELECT COUNT(*) FROM Ens.MessageHeader h JOIN Holiday.WeatherFileRow msg ON h.MessageBodyId=msg.ID "
             "WHERE h.MessageBodyClassName='Holiday.WeatherFileRow' AND h.SourceConfigName='Holiday.WeatherFileService' "
             "AND h.TargetConfigName='Holiday.WeatherProcess'")
    before = count(sco, query)
    replay = ingest(sco, samples[-2:])
    after = count(sco, query)
    counts = (count(sco, "SELECT COUNT(*) FROM Holiday.HumidityReading"),
              count(sco, "SELECT COUNT(*) FROM Holiday.WeatherImportReceipt"))
    if (before,after,counts) != (8,10,(8,10)) or sorted(read_issues(sco)) != issues:
        raise RuntimeError("Message, receipt, observation or issue counts changed unexpectedly")
    if replay != [{"action":"duplicate","issueId":current}] * 2:
        raise RuntimeError("The 86% and 89% duplicates did not point to the existing issue")
    print(f"Verified native SCO Data Integration from CSV. Eight source records traversed the file adapter, "
          f"DTL and BPL. 86% opened inspection {current}; 89% continued it. Two subsequent file deliveries "
          f"for those times returned duplicate against the same issue. Totals: {after} native request messages, "
          f"{counts[1]} delivery receipts, {counts[0]} unique weather observations, {len(issues)} native SCO issues.",
          flush=True)


if __name__ == "__main__":
    sco = docker("run", "--rm", "-d", "--network", "none", IMAGE)
    if not re.fullmatch(r"[0-9a-f]{64}", sco):
        raise RuntimeError("Docker did not return a new container ID")
    try:
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            if "NS=SC" in session(sco, 'write "NS=",$namespace,!\nhalt\n').stdout:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Fresh private SC namespace did not start")
        verify(sco)
    finally:
        subprocess.run(["docker", "stop", sco], check=True, stdout=subprocess.DEVNULL)
