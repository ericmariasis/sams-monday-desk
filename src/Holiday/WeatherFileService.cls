/// The SCO production polls the private inbox. It sends rows in file order to the BPL process.
Class Holiday.WeatherFileService Extends Ens.BusinessService
{
Parameter ADAPTER = "EnsLib.File.InboundAdapter";

Method OnInit() As %Status
{
    set ..Adapter.FilePath = "/tmp/holiday-weather/inbox", ..Adapter.FileSpec = "*.csv"
    set ..Adapter.CallInterval = 1, ..Adapter.FileAccessTimeout = 1
    return $$$OK
}

Method OnProcessInput(pInput As %FileCharacterStream, Output pOutput As %RegisteredObject) As %Status
{
    set header = $zstrip(pInput.ReadLine(),"<>W")
    if header'="batch,rowNumber,warehouse,stationId,observedAtUTC,relativeHumidityPct" { return $$$ERROR($$$GeneralError,"Unexpected weather CSV header") }
    set number = 0, batch = ""
    while 'pInput.AtEnd {
        set line = $zstrip(pInput.ReadLine(),"<>W")
        continue:line=""
        set number = number+1
        if $length(line,",")'=6 { return $$$ERROR($$$GeneralError,"Expected six weather CSV columns") }
        set row = ##class(Holiday.WeatherFileRow).%New()
        set row.Batch=$piece(line,",",1), row.RowNumber=$piece(line,",",2)
        if (row.Batch'?32AN)!(row.RowNumber'=number) { return $$$ERROR($$$GeneralError,"Invalid weather delivery key") }
        if batch="" { set batch=row.Batch }
        if row.Batch'=batch { return $$$ERROR($$$GeneralError,"Multiple batch IDs in one weather file") }
        set row.WarehouseId=$piece(line,",",3), row.StationId=$piece(line,",",4)
        set row.ObservedAtUTC=$piece(line,",",5), pct=$piece(line,",",6)
        if (pct'?1.3N)&&(pct'?1.3N1"."1.8N) { return $$$ERROR($$$GeneralError,"Invalid humidity percentage") }
        set row.RelativeHumidityPct=+pct
        set sc = ..SendRequestSync("Holiday.WeatherProcess",row,.reply,30)
        if $$$ISERR(sc) { return sc }
    }
    return $$$OK
}

/// Add only project-owned items to the disposable instance's active production.
ClassMethod InstallHosts() As %Status
{
    set sc = ##class(Ens.Director).GetProductionStatus(.name,.state)
    if $$$ISERR(sc) { return sc }
    if state'=$$$eProductionStateRunning { return $$$ERROR($$$GeneralError,"Weather integration needs a running production") }
    for host="Holiday.WeatherProcess","Holiday.WeatherFileService" {
        set prod = ##class(Ens.Config.Production).%OpenId(name)
        set item = prod.FindItemByConfigName(host)
        if $isobject(item) {
            if item.ClassName'=host { return $$$ERROR($$$GeneralError,"Conflicting weather production item") }
        } else {
            set item = ##class(Ens.Config.Item).%New()
            set item.Name=host, item.ClassName=host, item.Enabled=1, item.PoolSize=1
            set sc=prod.Items.Insert(item)
            if $$$ISERR(sc) { return sc }
            set sc=prod.SaveToClass(item)
            if $$$ISERR(sc) { return sc }
            set sc=prod.%Save()
            if $$$ISERR(sc) { return sc }
        }
    }
    return ##class(Ens.Director).UpdateProduction()
}
}
