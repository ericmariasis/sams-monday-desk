"""Issue-scoped humidity inspection decisions in the local SCO namespace."""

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


def inspection_ticket_impact(issue_uid, snapshot):
    """Replan without writing decisions, dates, inventory, promises or shipments."""
    import iris
    from inspection_impact import build_impact
    from order_recovery import MIN_SHELF_DAYS
    from receiving_iris import holdings, saved_promises

    issue = _issue_record(issue_uid)
    if not issue:
        return json.dumps({"error": "unknown_inspection_issue"})
    uid, _ = issue
    this_issue, elsewhere = {}, {}
    for issue_id, lot_id, units in iris.sql.exec(
            "SELECT issueUid, lotId, countedHoldUnits FROM Holiday.InspectionDecision WHERE decision='hold'"):
        group = this_issue if issue_id.upper() == uid.upper() else elsewhere
        previous = group.get(lot_id, 0)
        group[lot_id] = None if previous is None or units in (None, "") else previous + int(units)
    source, receipts = holdings(snapshot, honor_inspections=False)
    impact = build_impact(source, receipts, saved_promises(), this_issue, elsewhere)
    bins = {B01: "B01", B02: "B02"}
    labels = sorted(({"bin": bins[l["id"]], "lotId": l["id"], "expiry": l["expiry"]}
                     for l in source["lots"] if l["id"] in bins and l["part"] == "PART002"),
                    key=lambda label: label["bin"])
    return json.dumps({"issueUid": uid, "packLabels": labels, "minimumShelfDays": MIN_SHELF_DAYS,
                       **impact}, separators=(",", ":"))


def inspection_sheet(issue_uid, plan, body=None):
    """Read canonical IRIS rows, or change one assigned lot inside the caller's transaction."""
    import iris

    def error(code):
        return json.dumps({"error": code})

    issue = _issue_record(issue_uid)
    if not issue:
        return error("unknown_inspection_issue")
    uid, status = issue
    assigned = json.loads(plan)

    def rows():
        results = []
        for place in assigned:
            # Read the issue decision and all stock restrictions on this lot in the same query.
            joined = [tuple(row) for row in iris.sql.exec("""
                SELECT i.uid, p.name, d.decision, d.activeCrewReport, d.countedHoldUnits, i.quantity,
                       d.decisionRevision, (SELECT MAX(e.heldUnits) FROM Holiday.InspectionReportEvent e
                         WHERE e.issueUid=? AND e.lotId=i.uid AND e.reportId='counted'), d.reviewRequired,
                       h.issueUid, h.countedHoldUnits, h.activeCrewReport, h.reviewRequired
                FROM SC_Data.ProductInventory i JOIN SC_Data.Product p ON p.uid=i.productId
                LEFT JOIN Holiday.InspectionDecision d ON d.lotId=i.uid AND d.issueUid=?
                LEFT JOIN Holiday.InspectionDecision h ON h.lotId=i.uid AND h.decision='hold'
                WHERE i.uid=? AND i.siteLocationId=?
                ORDER BY h.issueUid
            """, uid, uid, place["lotId"], WAREHOUSE)]
            if not joined:
                raise ValueError("Assigned inspection lot missing from SCO")
            lot_id, product_name, decision, report, counted, physical, revision, damaged, review = joined[0][:9]
            total = float(physical)
            if total.is_integer():
                total = int(total)
            sources = []
            for row in joined:
                source_issue, units, source_report, source_review = row[9:]
                if source_issue:
                    whole_lot = units in (None, "")
                    sources.append({"issueUid": source_issue, "wholeLot": whole_lot,
                                    "heldUnits": total if whole_lot else int(units),
                                    "activeReport": source_report or None, "reviewRequired": bool(int(source_review or 0))})
            held = min(total, sum(source["heldUnits"] for source in sources))
            slot = {"lotId": lot_id, "productName": product_name, "aisle": place["aisle"],
                    "bin": place["bin"], "decision": decision or "pending",
                    "revision": int(revision or (1 if decision else 0)), "physicalUnits": total,
                    "quarantinedUnits": int(damaged or 0), "holdSources": sources, "reviewRequired": bool(int(review or 0)),
                    "effectiveHeldUnits": held, "availableUnits": total - held}
            if report:
                slot.update(activeReport=report, heldUnits=int(total if counted in (None, "") else counted))
            results.append(slot)
        return results

    lots = rows()
    if body is not None:
        if status != "open":
            return error("inspection_issue_closed")
        try:
            payload = json.loads(body)
        except (ValueError, TypeError):
            return error("invalid_inspection_decision")
        if (type(payload) is not dict or set(payload) != {"lotId", "decision", "revision"}
                or type(payload["revision"]) is not int or payload["revision"] < 0
                or not isinstance(payload["lotId"], str) or payload["decision"] not in ("can_ship", "hold")):
            return error("invalid_inspection_decision")
        slot = next((r for r in lots if r["lotId"] == payload["lotId"]), None)
        if not slot:
            return error("unknown_inspection_lot")
        identical = slot["decision"] == payload["decision"] and not slot.get("activeReport")
        if (payload["revision"] != slot["revision"]
                and not (identical and payload["revision"] + 1 == slot["revision"])):
            return json.dumps({"error": "stale_inspection_decision", "issueUid": uid, "lots": lots})
        if payload["decision"] == "can_ship" and slot["reviewRequired"]:
            return json.dumps({"error": "inspection_reconciliation_required", "issueUid": uid, "lots": lots})
        if payload["decision"] == "can_ship" and slot["quarantinedUnits"]:
            return json.dumps({"error": "damaged_pack_held", "issueUid": uid, "lots": lots})
        if slot["decision"] == "pending":
            iris.sql.exec("INSERT INTO Holiday.InspectionDecision (issueUid,lotId,decision,decisionRevision) VALUES (?,?,?,1)",
                          uid, slot["lotId"], payload["decision"])
        elif not identical:
            # Pressing the ordinary Hold control always means the whole lot. A later Hold must never
            # revive an old clearance. The crew evidence remains available in the append-only history.
            iris.sql.exec("UPDATE Holiday.InspectionDecision SET decision=?, countedHoldUnits=NULL, "
                          "activeCrewReport=NULL,decisionRevision=? WHERE issueUid=? AND lotId=?",
                          payload["decision"], slot["revision"] + 1, uid, slot["lotId"])
        lots = rows()
    return json.dumps({"issueUid": uid, "lots": lots}, separators=(",", ":"))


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
