/// Adapterless inbound business service for warehouse weather observations.
Class Holiday.HumidityService Extends Ens.BusinessService
{

Parameter ADAPTER = "";
Parameter WAREHOUSE = "LOC-WARE-001";
Parameter STATION = "KCXY";
Parameter HIGHTHRESHOLD = 85;
Parameter RESETTHRESHOLD = 75;

/// Configure only this service in the disposable contest environment.
ClassMethod EnsureProduction() As %Status
{
    set sc = ##class(Ens.Director).GetProductionStatus(.name,.state)
    if $$$ISERR(sc) { return sc }
    if state = $$$eProductionStateStopped {
        return ##class(Ens.Director).StartProduction("Holiday.HumidityProduction")
    }
    if state '= $$$eProductionStateRunning {
        return $$$ERROR($$$GeneralError,"Cannot configure humidity ingestion while the production is suspended or troubled")
    }
    set prod = ##class(Ens.Config.Production).%OpenId(name)
    if '$isobject(prod) { return $$$ERROR($$$GeneralError,"Could not open running production "_name) }
    set serviceName = "Holiday.HumidityService"
    set item = prod.FindItemByConfigName(serviceName)
    if $isobject(item) {
        if item.ClassName '= serviceName { return $$$ERROR($$$GeneralError,"Humidity service name already in use") }
        return ##class(Ens.Director).EnableConfigItem(name_"||"_serviceName,1,1)
    }
    set item = ##class(Ens.Config.Item).%New()
    set item.Name = serviceName, item.ClassName = serviceName, item.PoolSize = 0, item.Enabled = 1
    set sc = prod.Items.Insert(item)
    if $$$ISERR(sc) { return sc }
    set sc = prod.SaveToClass(item)
    if $$$ISERR(sc) { return sc }
    set sc = prod.%Save()
    if $$$ISERR(sc) { return sc }
    return ##class(Ens.Director).UpdateProduction()
}

ClassMethod Ingest(input As %DynamicObject, Output result As %DynamicObject) As %Status
{
    set sc = ##class(Ens.Director).CreateBusinessService("Holiday.HumidityService",.service)
    if $$$ISERR(sc) { return sc }
    return service.ProcessInput(input,.result)
}

Method OnProcessInput(pInput As %RegisteredObject, Output pOutput As %RegisteredObject, ByRef pHint As %String) As %Status
{
    #dim observation As %DynamicObject
    if '$isobject(pInput) { return $$$ERROR($$$GeneralError,"Expected a weather observation object") }
    if 'pInput.%IsA("%Library.DynamicObject") { return $$$ERROR($$$GeneralError,"Expected a weather observation object") }
    set observation = pInput
    if (observation.%Get("warehouse") '= ..#WAREHOUSE)!(observation.%Get("stationId") '= ..#STATION) {
        return $$$ERROR($$$GeneralError,"Unknown warehouse or weather station")
    }
    set stamp = observation.%Get("observedAt")
    if stamp'?4N1"-"2N1"-"2N1"T"2N1":"2N1":"2N1"Z" {
        return $$$ERROR($$$GeneralError,"observedAt must use UTC YYYY-MM-DDTHH:MM:SSZ")
    }
    set day = $zdateh($extract(stamp,1,10),3,,,,,,,"")
    if (day="")!($extract(stamp,12,13)>23)!($extract(stamp,15,16)>59)!($extract(stamp,18,19)>59) {
        return $$$ERROR($$$GeneralError,"Invalid UTC observation time")
    }
    if observation.%GetTypeOf("relativeHumidityPct") '= "number" {
        return $$$ERROR($$$GeneralError,"relativeHumidityPct must be a JSON number")
    }
    set humidity = observation.%Get("relativeHumidityPct")
    if (humidity<0)!(humidity>100) {
        return $$$ERROR($$$GeneralError,"Relative humidity must be between 0 and 100 percent")
    }

    lock +^Holiday.HumidityLock(..#WAREHOUSE):10
    if '$test { return $$$ERROR($$$GeneralError,"Could not lock warehouse humidity state") }
    set level = $tlevel
    try {
        tstart
        set sc = ..StoreReading(stamp,humidity,.pOutput)
        if $$$ISERR(sc) {
            trollback 1
        } else {
            tcommit
        }
    } catch ex {
        if $tlevel > level { trollback 1 }
        set sc = ex.AsStatus()
    }
    lock -^Holiday.HumidityLock(..#WAREHOUSE)
    return sc
}

ClassMethod StoreReading(stamp As %String, humidity As %Numeric, Output result As %DynamicObject) As %Status [ Private ]
{
    set warehouse = ..#WAREHOUSE, station = ..#STATION
    &sql(SELECT RelativeHumidity, IssueUid INTO :previousRH, :previousUid
         FROM Holiday.HumidityReading
         WHERE Warehouse = :warehouse AND Station = :station AND ObservedAt = :stamp)
    if SQLCODE = 0 {
        if (+previousRH) '= (+humidity) {
            return $$$ERROR($$$GeneralError,"Conflicting humidity for this station and observation time")
        }
        set result = ..Result("duplicate",previousUid)
        return 1
    }
    if SQLCODE '= 100 {
        return $$$ERROR($$$GeneralError,"Reading lookup failed: "_SQLCODE_" "_$get(%msg))
    }

    set state = $get(^Holiday.HumidityState(warehouse))
    set latest = $listget(state,1), active = +$listget(state,3)
    set lastUid = $listget(state,4), started = $listget(state,5), uid = ""
    if latest]stamp {
        // Keep the measurement for analytics; an older sample cannot change today's episode.
        set action = "historical"
    } elseif active {
        set uid = lastUid
        if humidity <= ..#RESETTHRESHOLD {
            set active = 0, started = "", action = "recovered"
        } else {
            set action = "continuing"
        }
    } elseif humidity >= ..#HIGHTHRESHOLD {
        set sc = ##class(Holiday.HumidityIssue).OpenInspection(warehouse,station,stamp,humidity,.uid)
        if $$$ISERR(sc) { return sc }
        set active = 1, started = stamp, lastUid = uid, action = "opened"
    } else {
        set action = "normal"
    }
    set reading = ##class(Holiday.HumidityReading).%New()
    set reading.Warehouse = warehouse, reading.Station = station, reading.ObservedAt = stamp
    set reading.RelativeHumidity = humidity, reading.IsHigh = (humidity >= ..#HIGHTHRESHOLD), reading.IssueUid = uid
    set sc = reading.%Save()
    if $$$ISERR(sc) { return sc }
    if action '= "historical" {
        set ^Holiday.HumidityState(warehouse) = $listbuild(stamp,humidity,active,lastUid,started)
    }
    set result = ..Result(action,uid)
    return 1
}

ClassMethod Result(action As %String, uid As %String) As %DynamicObject [ Private ]
{
    set result = {}
    set result.action = action
    if uid = "" {
        do result.%Set("issueId","","null")
    } else {
        set result.issueId = uid
    }
    return result
}

/// Link the latest reading to the reading that opened its active native issue.
ClassMethod Status() As %DynamicObject
{
    set state = $get(^Holiday.HumidityState(..#WAREHOUSE))
    set body = {}
    do body.%Set("enabled",1,"boolean")
    set body.warehouse = ..#WAREHOUSE, body.stationId = ..#STATION
    do body.%Set("highThresholdPct",..#HIGHTHRESHOLD,"number")
    do body.%Set("resetThresholdPct",..#RESETTHRESHOLD,"number")
    do body.%Set("highEpisode",+$listget(state,3),"boolean")
    if $listget(state,1) '= "" {
        set body.observedAt = $listget(state,1)
        do body.%Set("relativeHumidityPct",$listget(state,2),"number")
    } else {
        do body.%Set("observedAt","","null")
        do body.%Set("relativeHumidityPct","","null")
    }
    if $listget(state,4) = "" {
        do body.%Set("issueUid","","null")
    } else {
        set body.issueUid = $listget(state,4)
    }
    if $listget(state,5) = "" {
        do body.%Set("episodeStartedAt","","null")
    } else {
        set body.episodeStartedAt = $listget(state,5)
        set started = body.episodeStartedAt, uid = body.issueUid, warehouse = ..#WAREHOUSE, station = ..#STATION
        &sql(SELECT RelativeHumidity INTO :openingRH FROM Holiday.HumidityReading
             WHERE Warehouse = :warehouse AND Station = :station AND ObservedAt = :started AND IssueUid = :uid)
        if SQLCODE = 0 { do body.%Set("episodeOpeningHumidityPct",openingRH,"number") }
    }
    return body
}

}
