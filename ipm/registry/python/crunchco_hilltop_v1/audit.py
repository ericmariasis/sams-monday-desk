"""Audit only committed edits. Old crew rows do not imply a known operator."""
import json
import re


def changes(before, after):
    return {name: [before[name], after[name]]
            for name in ("activeReport", "heldUnits", "availableUnits")
            if before[name] != after[name]}


def record_edit(before, after, station):
    import iris
    if not before or "error" in before:
        raise ValueError("Cannot capture the previous state")
    if len(after["history"]) == len(before["history"]):
        return   # idempotent save
    history = after["history"]
    if len(history) != len(before["history"]) + 1 or history[:-1] != before["history"]:
        raise ValueError("Inspection changed during the count")
    diff = changes(before, after)
    event = history[-1]
    if event["lotId"] != after["lotId"] or event["reportId"] != after["activeReport"] or not diff:
        raise ValueError("Crew evidence does not identify this edit")
    if station and not re.fullmatch("[A-F0-9]{8}", station):
        raise ValueError("Invalid practice desk")
    origin = "Practice desk " + station if station else "IRIS terminal"
    values = {"changes": diff}
    if "releaseImpact" in after:
        impact = after["releaseImpact"]
        values["impact"] = {k: impact[k] for k in ("beforeReady", "afterReady", "total", "lostReady")}
        values["impact"]["orders"] = [
            {key: row[key] for key in ("orderId", "customer", "shipDate")}
            for row in impact["tickets"]]
    # Use a long string for complete ticket sets, fail closed if the size ever exceeds the schema.
    data = json.dumps(values, separators=(",", ":"))
    if len(data) > 16000:
        raise ValueError("The inspection change exceeds the audit limit")
    iris.sql.exec("INSERT INTO Holiday.InspectionChange "
                  "(issueUid,lotId,reportEventId,deskLabel,changesJson) VALUES (?,?,?,?,?)",
                  after["issueUid"], after["lotId"], event["eventId"], origin, data)


def audit_rows(crew):
    import iris
    records = {}
    for event_id, actor, payload in iris.sql.exec(
            "SELECT reportEventId,deskLabel,changesJson FROM Holiday.InspectionChange "
            "WHERE issueUid=? AND lotId=? ORDER BY reportEventId", crew["issueUid"], crew["lotId"]):
        records[int(event_id)] = {**json.loads(payload), "actor": actor}
    return [{**records.get(e["eventId"], {"actor": None, "changes": {}}),
             "eventId": e["eventId"], "recordedAt": e["recordedAt"], "reportId": e["reportId"],
             "finding": e["finding"]} for e in crew["history"]]

