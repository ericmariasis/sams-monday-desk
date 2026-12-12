/// Native BPL maps each message, applies the existing episode rules, and records its outcome.
Class Holiday.WeatherProcess Extends Ens.BusinessProcessBPL [ ClassType = persistent ]
{
XData BPL [ XMLNamespace = "http://www.intersystems.com/bpl" ]
{
<process language='objectscript' request='Holiday.WeatherFileRow' response='Ens.Response' height='1000' width='1000'>
<sequence xend='200' yend='400'>
  <code name='Map outdoor observation and apply inspection rules' xpos='200' ypos='250'><![CDATA[
    Set status = ##class(Holiday.WeatherProcess).Apply(request)
    If $$$ISERR(status) { Throw ##class(%Exception.StatusException).CreateFromStatus(status) }
  ]]></code>
</sequence>
</process>
}

ClassMethod Apply(row As Holiday.WeatherFileRow) As %Status
{
    set target = ##class(Holiday.HumidityReading).%New()
    set sc = ##class(Holiday.WeatherMapping).Transform(row,.target)
    if $$$ISERR(sc) { return sc }
    set receipt = ##class(Holiday.WeatherImportReceipt).DeliveryOpen(row.Batch,row.RowNumber)
    if $isobject(receipt) {
        if (receipt.ObservedAt'=target.ObservedAt)!(receipt.RelativeHumidity'=target.RelativeHumidity) { return $$$ERROR($$$GeneralError,"Conflicting weather file delivery") }
        return $$$OK
    }
    // The humidity service owns the observation/issue transaction. Write the delivery receipt after success.
    set obs = {}, obs.warehouse = target.Warehouse, obs.stationId = target.Station, obs.observedAt = target.ObservedAt
    do obs.%Set("relativeHumidityPct",target.RelativeHumidity,"number")
    set sc = ##class(Holiday.HumidityService).Ingest(obs,.reply)
    if $$$ISERR(sc) { return sc }
    set receipt = ##class(Holiday.WeatherImportReceipt).%New()
    set receipt.Batch = row.Batch, receipt.RowNumber = row.RowNumber
    set receipt.ObservedAt = target.ObservedAt, receipt.RelativeHumidity = target.RelativeHumidity
    set receipt.Outcome = reply.action, receipt.IssueUid = reply.%Get("issueId")
    return receipt.%Save()
}
}
