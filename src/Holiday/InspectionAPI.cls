/// Only the issue's assigned lots can be marked by this nested local application.
Class Holiday.InspectionAPI Extends %CSP.REST
{

Parameter CONTENTTYPE = "application/json";

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
  <Route Url="/:issueUid/lots" Method="GET" Call="Sheet" />
  <Route Url="/:issueUid/lots" Method="POST" Call="Sheet" />
  <Route Url="/:issueUid/ticket-impact" Method="GET" Call="TicketImpact" />
  <Route Url="/:issueUid/monday-recheck" Method="GET" Call="MondayRecheck" />
  <Route Url="/:issueUid/crew-report" Method="GET" Call="CrewReport" />
  <Route Url="/:issueUid/crew-report" Method="POST" Call="CrewReport" />
</Routes>
}

/// One consistent read of decisions, receipts and promises. No shipment or hold is posted here.
ClassMethod MondayRecheck(issueUid As %String) As %Status
{
    set %response.ContentType="application/json"
    do %response.SetHeader("Cache-Control","no-store")
    if $length(issueUid)'=36 { return ..Fail("404 Not Found","unknown_inspection_issue") }
    set key=$zconvert(issueUid,"U")
    lock +^Holiday.ReceivingGate("LOC-WARE-001")#"S":5
    if '$test { return ..Fail("503 Service Unavailable","receiving_busy") }
    lock +^Holiday.InspectionGate(key):5
    if '$test {
        lock -^Holiday.ReceivingGate("LOC-WARE-001")#"S"
        return ..Fail("503 Service Unavailable","inspection_busy")
    }
    try {
        set reply=..CompareMonday(issueUid,^Holiday.Config("openOrderSnapshot"))
    } catch ex {
        lock -^Holiday.InspectionGate(key)
        lock -^Holiday.ReceivingGate("LOC-WARE-001")#"S"
        do ##class(%SYS.System).WriteToConsoleLog("Monday comparison: "_$extract(ex.DisplayString(),1,1200),0,1)
        return ..Fail("500 Internal Server Error","comparison_unavailable")
    }
    lock -^Holiday.InspectionGate(key)
    lock -^Holiday.ReceivingGate("LOC-WARE-001")#"S"
    if reply="" { return ..Fail("404 Not Found","unknown_inspection_issue") }
    write reply
    return 1
}

ClassMethod CompareMonday(issueUid As %String, snapshot As %String) As %String [ Language = python, Private ]
{
    from monday_recheck import from_iris
    return from_iris(issueUid, snapshot)
}

ClassMethod TicketImpact(issueUid As %String) As %Status
{
    return ..Sheet(issueUid,1)
}

ClassMethod CrewReport(issueUid As %String) As %Status
{
    return ..Sheet(issueUid,2)
}

ClassMethod Sheet(issueUid As %String, mode As %Integer = 0) As %Status
{
    set %response.ContentType="application/json"
    do %response.SetHeader("Cache-Control","no-store")
    if $length(issueUid)'=36 { return ..Fail("404 Not Found","unknown_inspection_issue") }
    set saving=(%request.Method="POST"),body=""
    if saving {
        if $get(%request.CgiEnvs("HTTP_X_HOLIDAY_INSPECTION"))'="1" { return ..Fail("403 Forbidden","inspection_header_required") }
        set origin=$get(%request.CgiEnvs("HTTP_ORIGIN")),host=$get(%request.CgiEnvs("HTTP_HOST"))
        set scheme=$select($zconvert($get(%request.CgiEnvs("HTTPS")),"L")="on":"https",1:"http")
        if (origin'="")&&(origin'=(scheme_"://"_host)) { return ..Fail("403 Forbidden","foreign_origin") }
        if $zconvert($piece(%request.ContentType,";",1),"L")'="application/json" { return ..Fail("415 Unsupported Media Type","json_required") }
        if '%request.Content { return ..Fail("400 Bad Request","invalid_inspection_decision") }
        if %request.Content.Size>4096 { return ..Fail("413 Payload Too Large","decision_too_large") }
        set body=%request.Content.Read(4096)
        if body="" { return ..Fail("400 Bad Request","invalid_inspection_decision") }
    }
    set key=$zconvert(issueUid,"U")
    lock +^Holiday.InspectionGate(key):5
    if '$test { return ..Fail("503 Service Unavailable","inspection_busy") }
    set level=$tlevel
    try {
        if saving { tstart }
        if mode=2 {
            set reply=..Crew(issueUid,^Holiday.Config("crewReports"),body)
        } elseif mode=1 {
            set reply=..Impact(issueUid,^Holiday.Config("openOrderSnapshot"))
        } else {
            set reply=..Evaluate(issueUid,^Holiday.Config("inspectionPlan"),body)
        }
        set data=##class(%DynamicObject).%FromJSON(reply)
        if data.%IsDefined("error") {
            if saving { trollback 1 }
            set code=data.error
            set conflict=(code="inspection_issue_closed")!(code="handoff_required")!(code="precaution_required")!(code="inventory_changed")!(code="stale_crew_report")!(code="stale_inspection_decision")!(code="damaged_pack_held")!(code="inspection_reconciliation_required")
            set %response.Status=$select((code="unknown_inspection_issue")!(code="unknown_inspection_lot"):"404 Not Found",conflict:"409 Conflict",1:"400 Bad Request")
        } elseif saving { tcommit }
    } catch ex {
        if $tlevel>level { trollback 1 }
        lock -^Holiday.InspectionGate(key)
        do ##class(%SYS.System).WriteToConsoleLog("Holiday inspection: "_$extract(ex.DisplayString(),1,1500),0,1)
        return ..Fail("500 Internal Server Error","inspection_unavailable")
    }
    lock -^Holiday.InspectionGate(key)
    write reply
    return 1
}

ClassMethod Crew(issueUid As %String, reports As %String, body As %String) As %String [ Language = python, Private ]
{
    from inspection_iris import crew_report
    return crew_report(issueUid, reports, body or None)
}

ClassMethod Evaluate(issueUid As %String, plan As %String, body As %String) As %String [ Language = python, Private ]
{
    from inspection_iris import inspection_sheet
    return inspection_sheet(issueUid, plan, body or None)
}

ClassMethod Impact(issueUid As %String, snapshot As %String) As %String [ Language = python, Private ]
{
    from inspection_iris import inspection_ticket_impact
    return inspection_ticket_impact(issueUid, snapshot)
}

/// Before exposing the upgraded full desk, reconcile older, undisposed broken-seal clearances.
ClassMethod ReconcileLegacy() As %Integer [ Language = python ]
{
    from inspection_iris import reconcile_legacy_counted_releases
    return reconcile_legacy_counted_releases()
}

ClassMethod Fail(httpStatus As %String, code As %String) As %Status [ Private ]
{
    set %response.Status=httpStatus,body={}
    set body.error=code
    write body.%ToJSON()
    return 1
}

}
