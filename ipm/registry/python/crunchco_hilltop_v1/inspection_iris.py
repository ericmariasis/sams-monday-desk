import json

from datetime import datetime, timezone

from decimal import Decimal

from uuid import UUID

WAREHOUSE = "LOC-WARE-001"

B01 = "a19888ce-e9a9-4f0a-8783-a5829e81bd03"

B02 = "bc683e3b-468c-4cfb-856b-35bcf96d5adb"

def _issue_record(issue_uid):
    import iris

    try:
        normalized = str(UUID(issue_uid))
        if normalized != issue_uid.lower():
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        return None
    return next(iter(iris.sql.exec("""
        SELECT uid, status FROM SC_Data.Issue WHERE uid=? AND issueCategory='WarehouseHumidityInspection'
        AND impactedObjectType='Location' AND impactedObjectId=?
    """, normalized.upper(), WAREHOUSE)), None)

def reconcile_legacy_counted_releases():
    """Re-hold a counted broken-seal pack that an earlier release cleared with the rest of B02.

    The app records no pack disposition yet, so issue status, closure and resolution text never release it.
    This covers RC20 blanket clearances and RC29 "Can ship" saves made after a resolution field was written.
    Only rows still marked can_ship match, so running the upgrade again changes nothing.
    """
    import iris

    candidates = iris.sql.exec("""
        SELECT d.issueUid, e.heldUnits, e.reportJson, stock.quantity
        FROM Holiday.InspectionDecision d
        JOIN SC_Data.Issue i ON i.uid=d.issueUid
        JOIN Holiday.InspectionReportEvent e ON e.issueUid=d.issueUid AND e.lotId=d.lotId
        JOIN SC_Data.ProductInventory stock ON stock.uid=d.lotId AND stock.siteLocationId=?
        WHERE d.lotId=? AND d.decision='can_ship'
          AND d.activeCrewReport IS NULL AND d.countedHoldUnits IS NULL AND e.reportId='counted'
          AND i.issueCategory='WarehouseHumidityInspection' AND i.impactedObjectType='Location'
          AND i.impactedObjectId=?
        ORDER BY e.ID DESC
    """, WAREHOUSE, B02, WAREHOUSE)
    latest = {}
    for issue, units, evidence, physical in candidates:
        if issue not in latest:
            latest[issue] = (int(units), evidence, Decimal(str(physical)))
    for issue, (units, evidence, physical) in latest.items():
        try:
            report = json.loads(evidence)
        except (ValueError, TypeError):
            report = None
        if (isinstance(report, dict) and report.get("lotId") == B02 and report.get("remainderCleared") is True
                and report.get("affectedUnits") == report.get("heldUnits") == units and units > 0
                and physical == report.get("examinedUnits")):
            iris.sql.exec("""UPDATE Holiday.InspectionDecision
                SET decision='hold', activeCrewReport='counted', countedHoldUnits=?,
                    decisionRevision=COALESCE(decisionRevision,1)+1
                WHERE issueUid=? AND lotId=? AND decision='can_ship'
            """, units, issue, B02)
        else:
            iris.sql.exec("""UPDATE Holiday.InspectionDecision
                SET decision='hold', activeCrewReport=NULL, countedHoldUnits=NULL, reviewRequired=1,
                    decisionRevision=COALESCE(decisionRevision,1)+1
                WHERE issueUid=? AND lotId=? AND decision='can_ship'
            """, issue, B02)
    return len(latest)

def crew_report(issue_uid, reports_json, body=None):
    """The gateway holds the native issue lock and wraps every write in one transaction."""
    import iris

    def error(code):
        return json.dumps({"error": code})

    issue = _issue_record(issue_uid)
    if not issue:
        return error("unknown_inspection_issue")
    uid, status = issue
    reports = json.loads(reports_json)
    by_id = {r["reportId"]: r for r in reports}
    original = by_id["precaution"]
    total_expected = original["heldUnits"]
    row = next(iter(iris.sql.exec(
        "SELECT quantity FROM SC_Data.ProductInventory WHERE uid=? AND siteLocationId=?", B02, WAREHOUSE)), None)
    if not row:
        return error("unknown_inspection_lot")
    physical = Decimal(str(row[0]))
    match = physical == total_expected
    decisions = {lot: (decision, active, counted, bool(int(review or 0))) for lot, decision, active, counted, review in iris.sql.exec(
        "SELECT lotId,decision,activeCrewReport,countedHoldUnits,reviewRequired FROM Holiday.InspectionDecision WHERE issueUid=?", uid)}
    b02, active, counted, review = decisions.get(B02, (None, None, None, False))
    if counted == "":
        counted = None  # Embedded SQL can return a missing numeric field as an empty string.
    eligible = status == "open" and not review and match and decisions.get(B01, (None,))[0] == "can_ship" and b02 == "hold"
    if body is not None:
        try:
            data = json.loads(body)
        except (ValueError, TypeError):
            return error("invalid_crew_report")
        if (type(data) is not dict or data.keys() != {"reportId", "heldUnits"}
                or type(data["reportId"]) is not str or data["reportId"] not in by_id
                or type(data["heldUnits"]) is not int):
            return error("invalid_crew_report")
        key, units = data["reportId"], data["heldUnits"]
        report = by_id[key]
        if units != report["heldUnits"]:
            return error("quantity_does_not_match_report")
        if status != "open":
            return error("inspection_issue_closed")
        if review:
            return error("inspection_reconciliation_required")
        if not match:
            return error("inventory_changed")
        if not eligible:
            return error("handoff_required")
        if key == "counted" and active not in ("precaution", "counted"):
            return error("precaution_required")
        if key == "precaution" and active == "counted":
            return error("stale_crew_report")
        if key != active:
            counted = units if report["remainderCleared"] is True else None
            iris.sql.exec("INSERT INTO Holiday.InspectionReportEvent "
                          "(issueUid,lotId,reportId,heldUnits,recordedAt,reportJson) VALUES (?,?,?,?,?,?)",
                          uid, B02, key, units, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          json.dumps(report, separators=(",", ":")))
            if counted is None:
                iris.sql.exec("UPDATE Holiday.InspectionDecision SET activeCrewReport=?, countedHoldUnits=NULL, "
                              "decisionRevision=COALESCE(decisionRevision,1)+1 WHERE issueUid=? AND lotId=?", key, uid, B02)
            else:
                iris.sql.exec("UPDATE Holiday.InspectionDecision SET activeCrewReport=?, countedHoldUnits=?, "
                              "decisionRevision=COALESCE(decisionRevision,1)+1 WHERE issueUid=? AND lotId=?", key, counted, uid, B02)
            active = key
    history = []
    for event_id, evidence, stamp in iris.sql.exec(
            "SELECT ID,reportJson,recordedAt FROM Holiday.InspectionReportEvent "
            "WHERE issueUid=? AND lotId=? ORDER BY ID", uid, B02):
        history.append({**json.loads(evidence), "eventId": int(event_id), "recordedAt": stamp})
    # Report what this issue controls. The operational board separately honors every other issue.
    total = float(physical)
    if total.is_integer():
        total = int(total)
    held = 0 if b02 != "hold" else total if counted is None else min(total, int(counted))
    return json.dumps({"issueUid": uid, "lotId": B02, "physicalUnits": total,
                       "eligible": eligible, "activeReport": active or None, "heldUnits": held,
                       "availableUnits": total-held, "reports": reports, "history": history}, separators=(",", ":"))
