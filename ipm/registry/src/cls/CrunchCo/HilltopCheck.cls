/// Show the live December 19 ticket in the SC practice namespace.
Class CrunchCo.HilltopCheck Extends %RegisteredObject
{
/// Open the practice shift if needed. Saves no crew decision or pick.
ClassMethod Show()
{
    if $namespace'="SC" { write !,"Open the SC practice namespace.",! quit }
    if '$get(^CrunchCo.HilltopCase("receipts20261211")) {
        write !,"Prepare the practice data first with w ##class(CrunchCo.Hilltop).PrepareData()",!
        quit
    }
    set state=##class(%DynamicObject).%FromJSON(##class(CrunchCo.Hilltop).OpenShift())
    if state.%IsDefined("error") { write !,state.error,! quit }
    write !,"Hilltop General Store | ",state.shipDate,!
    if state.ready {
        set pick=state.barkPick
        if pick.lotId=state.lotId {
            write "Ready to ship. Pick ",pick.qty," peppermint bark pack from B02, expiring ",pick.expiry,".",!
        } else {
            write "Ready to ship. Check the pick ticket for lot ",pick.lotId,".",!
        }
    } else {
        if state.shortBarkUnits=1 {
            write "One peppermint bark pack short.",!
        } else {
            write "Cannot pack yet. Missing peppermint bark packs: ",state.shortBarkUnits,!
        }
    }
    write "B02 | ",state.heldUnits," held | ",state.availableUnits," available",!
    write "Warehouse | ",state.readyOrders," of ",state.totalOrders," orders ready",!
    set record=##class(%DynamicObject).%FromJSON(##class(CrunchCo.Hilltop).Dispatch(state.orderId))
    if record.%IsDefined("departures") {
        set departures=record.departures
        if departures.%Size()=0 {
            write "No departure recorded. Shipment unconfirmed.",!
        } else {
            write "Departure records: ",departures.%Size(),". Check the dispatch record.",!
        }
    } else {
        write "Dispatch could not be verified.",!
    }
}
}

