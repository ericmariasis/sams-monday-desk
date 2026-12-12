/// Creates the warehouse inspection as a native SCO issue in the observation transaction.
Class Holiday.HumidityIssue Extends %RegisteredObject
{

ClassMethod OpenInspection(warehouse As %String, station As %String, observedAtUtc As %String, relativeHumidity As %Numeric, Output issueUid As %String) As %Status
{
    set issueUid = ""
    set issue = ##class(SC.Data.Issue).%New()
    set issue.uid = $system.Util.CreateGUID()
    set issue.issueCategory = "WarehouseHumidityInspection"
    set issue.triggerType = "API"
    set issue.impactedObjectType = "Location"
    set issue.impactedObjectId = warehouse
    set issue.severity = 2
    set issue.status = "open"
    set issue.description = "Outdoor relative humidity "_relativeHumidity_"% at "_station_" on "_observedAtUtc_". Check indoor humidity and inspect exposed stock for moisture."
    set status = issue.%Save()
    if '$system.Status.IsError(status) {
        set issueUid = issue.uid
    }
    return status
}

}
