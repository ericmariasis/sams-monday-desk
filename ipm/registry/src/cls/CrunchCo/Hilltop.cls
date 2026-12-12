/// Private terminal exercise for the contest SCO database. Public methods return JSON.
Class CrunchCo.Hilltop Extends %RegisteredObject
{

/// Run once after IPM load and again on startup to verify the persisted shift.
ClassMethod PrepareData() As %String(MAXLEN = "")
{
    set ready=$get(^CrunchCo.HilltopCase("receipts20261211"))
    set result=..PrepareFiles('ready)
    if ready { return result }
    lock +^CrunchCo.HilltopCase("gate"):120
    if '$test { return "The warehouse is busy preparing its receipt records." }
    set level=$tlevel
    try {
        if '$get(^CrunchCo.HilltopCase("receipts20261211")) {
            tstart
            do ..SeedReceipts()
            set ^CrunchCo.HilltopCase("receipts20261211")=1
            tcommit
        }
    } catch ex {
        if $tlevel>level { trollback 1 }
        lock -^CrunchCo.HilltopCase("gate")
        throw ex
    }
    lock -^CrunchCo.HilltopCase("gate")
    return result
}

ClassMethod PrepareFiles(verifyReceipts As %Boolean) As %String(MAXLEN = "") [ Language = python, Private ]
{
    from crunchco_hilltop_v1.runtime import prepare_data
    return prepare_data(int(verifyReceipts))
}

/// First call creates a practice case. Later calls reopen it without changing saved decisions.
ClassMethod OpenShift() As %String
{
    return ..Run("open","","","")
}

ClassMethod State(issueUid As %String) As %String
{
    return ..Run("read",issueUid,"","")
}

/// Open the dated order index or read one current allocation in this shift.
ClassMethod StoreTickets(issueUid As %String, orderId As %String = "") As %String(MAXLEN = "")
{
    return ..Run("lookup",issueUid,orderId,"")
}

/// Read the dated KPI source rows and B02 disposition for this installation's owned issue.
ClassMethod Dashboard(issueUid As %String) As %String(MAXLEN = "")
{
    return ..Run("dashboard",issueUid,"","")
}

/// Read recorded outbound lines for an order in this warehouse's practice order book.
ClassMethod Dispatch(orderId As %String) As %String(MAXLEN = "") [ Language = python ]
{
    from crunchco_hilltop_v1.runtime import dispatch
    return dispatch(orderId)
}

ClassMethod Save(issueUid As %String, reportId As %String, heldUnits As %String, station As %String = "") As %String
{
    if (heldUnits'?1.N)||($length(heldUnits)>7) { return "{""error"":""invalid_crew_report""}" }
    if (station'="") {
        if '$match(station,"^[A-F0-9]{8}$") { return "{""error"":""invalid_desk""}" }
    }
    return ..Run("save",issueUid,reportId,heldUnits,station)
}

/// Record the judge's first label separately from the warehouse's actual pick.
ClassMethod ChoosePack(issueUid As %String, bin As %String) As %String(MAXLEN = "")
{
    if (bin'="B01")&&(bin'="B02") { return "{""error"":""invalid_label""}" }
    return ..Run("choose",issueUid,bin,"")
}

/// Called inside the same inspection lock and transaction as the live ticket read.
ClassMethod WithChoice(owned As %String, reply As %String(MAXLEN = ""), bin As %String) As %String(MAXLEN = "") [ Private ]
{
    set state=##class(%DynamicObject).%FromJSON(reply)
    if state.%IsDefined("error") { return reply }
    set order=state.orderId
    set saved=$get(^CrunchCo.HilltopCase("packChoice",owned,order))
    if bin'="" {
        if state.activeReport'="counted" { return "{""error"":""count_required""}" }
        if (saved'="")&&(saved'=bin) { return "{""error"":""label_already_saved""}" }
        if saved="" {
            set ^CrunchCo.HilltopCase("packChoice",owned,order)=bin
            set saved=bin
        }
    }
    if saved="" { return reply }
    do state.%Set("savedPackBin",saved)
    return state.%ToJSON()
}

ClassMethod Run(action As %String, issueUid As %String, reportId As %String, units As %String, station As %String = "") As %String [ Private ]
{
    if $namespace'="SC" { return "{""error"":""use_sc_namespace""}" }
    lock +^CrunchCo.HilltopCase("gate"):15
    if '$test { return "{""error"":""case_busy""}" }
    set level=$tlevel
    try {
        tstart
        set owned=$get(^CrunchCo.HilltopCase("issueUid"))
        if (action="open")&&(owned="") {
            do ..SeedStock()
            set sc=##class(Holiday.HumidityIssue).OpenInspection("LOC-WARE-001","KCXY","2026-11-30T04:56:00Z",86,.owned)
            $$$ThrowOnError(sc)
            do ..Handoff(owned)
            set ^CrunchCo.HilltopCase("issueUid")=owned
        }
        if action="open" {
            do ..ReconcileLegacy()
            if '$get(^CrunchCo.HilltopCase("weatherArchive",owned)) {
                do ..SeedWeather(owned)
                set ^CrunchCo.HilltopCase("weatherArchive",owned)=1
            }
        }
        if (owned="")||((action'="open")&&($zconvert(issueUid,"U")'=$zconvert(owned,"U"))) {
            set reply="{""error"":""unknown_inspection_issue""}"
        } elseif action="lookup" {
            set reply=..ReadStoreTickets(owned,reportId)
        } elseif action="dashboard" {
            set reply=..ReadDashboard(owned)
        } else {
            if action="choose" {
                set reply=..WithChoice(owned,..Ticket(owned,"read","",""),reportId)
            } else {
                set reply=..WithChoice(owned,..Ticket(owned,action,reportId,units,station),"")
            }
        }
        set result=##class(%DynamicObject).%FromJSON(reply)
        if result.%IsDefined("error") { trollback 1 } else { tcommit }
    } catch ex {
        if $tlevel>level { trollback 1 }
        lock -^CrunchCo.HilltopCase("gate")
        throw ex
    }
    lock -^CrunchCo.HilltopCase("gate")
    return reply
}

ClassMethod SeedStock() [ Language = python, Private ]
{
    from crunchco_hilltop_v1.runtime import seed_stock
    seed_stock()
}

ClassMethod SeedReceipts() [ Language = python, Private ]
{
    from crunchco_hilltop_v1.dashboard import seed_receipts
    seed_receipts()
}

ClassMethod SeedWeather(issueUid As %String) [ Language = python, Private ]
{
    from crunchco_hilltop_v1.dashboard import seed_weather
    seed_weather(issueUid)
}

ClassMethod ReadDashboard(issueUid As %String) As %String(MAXLEN = "") [ Language = python, Private ]
{
    from crunchco_hilltop_v1.dashboard import read_dashboard
    return read_dashboard(issueUid)
}

ClassMethod Handoff(issueUid As %String) [ Language = python, Private ]
{
    from crunchco_hilltop_v1.runtime import handoff
    handoff(issueUid)
}

ClassMethod ReconcileLegacy() [ Language = python, Private ]
{
    from crunchco_hilltop_v1.inspection_iris import reconcile_legacy_counted_releases
    reconcile_legacy_counted_releases()
}

ClassMethod ReadStoreTickets(issueUid As %String, orderId As %String) As %String(MAXLEN = "") [ Language = python, Private ]
{
    from crunchco_hilltop_v1.runtime import store_tickets
    return store_tickets(issueUid, orderId)
}

ClassMethod Ticket(issueUid As %String, action As %String, reportId As %String, units As %String, station As %String = "") As %String [ Language = python, Private ]
{
    from crunchco_hilltop_v1.runtime import ticket
    return ticket(issueUid, action, reportId, units, station)
}
}
