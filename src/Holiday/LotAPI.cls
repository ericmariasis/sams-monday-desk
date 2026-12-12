Class Holiday.LotAPI Extends %CSP.REST
{

Parameter CONTENTTYPE = "application/json";

Parameter SNAPSHOTDATE = "2026-12-11";

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
  <Route Url="/items/:productId/next-lot" Method="GET" Call="NextLot" />
  <Route Url="/items/:productId/incoming-stock" Method="GET" Call="IncomingStock" />
  <Route Url="/suppliers/on-time" Method="GET" Call="SupplierPerformance" />
  <Route Url="/warehouse/humidity" Method="GET" Call="HumidityStatus" />
  <Route Url="/warehouse/expiry-risk" Method="GET" Call="ExpiryRisk" />
  <Route Url="/items/:productId/expiry-risk" Method="GET" Call="ExpiryRisk" />
  <Route Url="/baskets/:basketId/capacity" Method="GET" Call="BasketCapacity" />
  <Route Url="/recovery/plan" Method="GET" Call="RecoveryPlan" />
  <Route Url="/challenge/main-street" Method="GET" Call="MainStreetChallenge" />
  <Route Url="/challenge/main-street" Method="POST" Call="MainStreetChallenge" />
  <Route Url="/challenge/main-street/rematch" Method="POST" Call="MainStreetRematch" />
  <Route Url="/challenge/main-street/dispatch" Method="POST" Call="MainStreetDispatch" />
</Routes>
}

/// Evaluate an isolated exercise using the read-only warehouse application role.
ClassMethod MainStreetChallenge() As %Status
{
    return ..ServeMainStreet("challenge")
}

ClassMethod MainStreetRematch() As %Status
{
    return ..ServeMainStreet("rematch")
}

ClassMethod MainStreetDispatch() As %Status
{
    return ..ServeMainStreet("dispatch")
}

ClassMethod ServeMainStreet(action As %String) As %Status [ Private ]
{
    set %response.ContentType="application/json",body=""
    do %response.SetHeader("Cache-Control","no-store")
    if %request.Method="POST" {
        if $zconvert($piece(%request.ContentType,";",1),"L")'="application/json" { return ..ErrorReply("415 Unsupported Media Type","json_required") }
        set invalid=$select(action="dispatch":"invalid_dispatch_label",action="rematch":"invalid_prediction",1:"invalid_challenge_receipt")
        if '%request.Content { return ..ErrorReply("400 Bad Request",invalid) }
        if %request.Content.Size>4096 {
            set error=$select(action="dispatch":"label_too_large",action="rematch":"prediction_too_large",1:"receipt_too_large")
            return ..ErrorReply("413 Payload Too Large",error)
        }
        set body=%request.Content.Read(4096)
        if body="" { return ..ErrorReply("400 Bad Request",invalid) }
    }
    try {
        set reply=..EvaluateMainStreet(^Holiday.Config("openOrderSnapshot"),body,action)
        set result=##class(%DynamicObject).%FromJSON(reply)
        if result.%IsDefined("error") {
            set %response.Status=$select(result.error="receipt_conflict":"409 Conflict",1:"400 Bad Request")
        }
        write reply
    } catch ex {
        return ..RecoveryFailure(ex.DisplayString())
    }
    return 1
}

ClassMethod EvaluateMainStreet(snapshot As %String, body As %String, action As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import main_street
    return main_street(snapshot, body, action)
}

ClassMethod ConfirmDeparture() As %Status
{
    return ..ServeShipment("manifest")
}

ClassMethod VerifyDelivery() As %Status
{
    return ..ServeShipment("delivery")
}

ClassMethod CaseSummary() As %Status
{
    return ..ServeShipment("case-summary")
}

ClassMethod ReceiveCounteroffer() As %Status
{
    return ..ServeShipment("counteroffer")
}

ClassMethod ServeShipment(action As %String) As %Status [ Private ]
{
    set %response.ContentType="application/json"
    set receiving=(action="counteroffer"),header=$select(receiving:"HTTP_X_HOLIDAY_RECEIVING",1:"HTTP_X_HOLIDAY_DEPARTURE")
    set invalidCode=$select(receiving:"invalid_counteroffer_receiving",action="delivery":"invalid_delivery",action="case-summary":"invalid_case_summary",1:"invalid_departure")
    do %response.SetHeader("Cache-Control","no-store")
    if $get(%request.CgiEnvs(header))'="1" { return ..ErrorReply("403 Forbidden",$select(receiving:"receiving_header_required",1:"departure_header_required")) }
    set origin=$get(%request.CgiEnvs("HTTP_ORIGIN")),host=$get(%request.CgiEnvs("HTTP_HOST"))
    set scheme=$select($zconvert($get(%request.CgiEnvs("HTTPS")),"L")="on":"https",1:"http")
    if (origin'="")&&(origin'=(scheme_"://"_host)) { return ..ErrorReply("403 Forbidden","foreign_origin") }
    if $zconvert($piece(%request.ContentType,";",1),"L")'="application/json" { return ..ErrorReply("415 Unsupported Media Type","json_required") }
    if '%request.Content { return ..ErrorReply("400 Bad Request",invalidCode) }
    if %request.Content.Size>4096 { return ..ErrorReply("413 Payload Too Large",$select(receiving:"receipt_too_large",1:"manifest_too_large")) }
    set body=%request.Content.Read(4096)
    try {
        set input=##class(%DynamicObject).%FromJSON(body),attempt=input.%Get("attemptId")
        if $length(attempt)'=36 { return ..ErrorReply("400 Bad Request",invalidCode) }
    } catch invalid {
        return ..ErrorReply("400 Bad Request",invalidCode)
    }
    lock +^Holiday.DepartureGate(attempt):20
    if '$test { return ..ErrorReply("503 Service Unavailable",$select(receiving:"receiving_busy",1:"departure_busy")) }
    set initial=$tlevel
    try {
        tstart
        set reply=..ShipmentResponse(^Holiday.Config("openOrderSnapshot"),body,action)
        set result=##class(%DynamicObject).%FromJSON(reply)
        if result.%IsDefined("error") {
            trollback 1
            set code=result.error
            if (code="unknown_shipment")!(code="unknown_commitment")!(code="unknown_receipt") {
                set %response.Status="404 Not Found"
            } elseif (code="incomplete_shipment")!(code="incomplete_delivery")!(code="line_already_signed")!(code="receipt_conflict")!(code="exception_not_applicable")!(code="correction_conflict") {
                set %response.Status="409 Conflict"
            } else {
                set %response.Status="400 Bad Request"
            }
        } else {
            tcommit
        }
    } catch ex {
        if $tlevel>initial { trollback 1 }
        lock -^Holiday.DepartureGate(attempt)
        return ..RecoveryFailure(ex.DisplayString())
    }
    lock -^Holiday.DepartureGate(attempt)
    write reply
    return 1
}

ClassMethod ShipmentResponse(snapshot As %String, body As %String, action As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import read_case_summary, receive_counteroffer, record_delivery, record_departure
    if action == "counteroffer":
        return receive_counteroffer(snapshot, body)
    if action == "case-summary":
        return read_case_summary(snapshot, body)
    if action == "delivery":
        return record_delivery(snapshot, body)
    return record_departure(snapshot, body)
}

ClassMethod RecoveryPlan() As %Status
{
    set %response.ContentType = "application/json"
    lock +^Holiday.ReceivingGate("LOC-WARE-001")#"S":5
    if '$test { return ..ErrorReply("503 Service Unavailable","receiving_busy") }
    try {
        set window = $get(%request.Data("window",1),"week"),packs = $get(%request.Data("packs",1),"0")
        set protect = $get(%request.Data("protect",1)),earlier = $get(%request.Data("earlier",1))
        do %response.SetHeader("Cache-Control","no-store")
        set body = ..AllocateOrders(^Holiday.Config("openOrderSnapshot"),window,packs,protect,earlier)
        lock -^Holiday.ReceivingGate("LOC-WARE-001")#"S"
        if body = "" { return ..ErrorReply("400 Bad Request","invalid_recovery_scenario") }
        write body
    } catch exception {
        lock -^Holiday.ReceivingGate("LOC-WARE-001")#"S"
        return ..RecoveryFailure(exception.DisplayString())
    }
    return 1
}

ClassMethod AllocateOrders(snapshot As %String, window As %String, packs As %String, protect As %String, earlier As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import recovery
    return recovery(snapshot, window, packs, protect, earlier)
}

ClassMethod RankInbound(snapshot As %String, window As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import queue
    return queue(snapshot, window)
}

ClassMethod SaveReceipt(snapshot As %String, body As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import receive
    return receive(snapshot, body)
}

ClassMethod PromiseComparison(snapshot As %String, window As %String, shipment As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import compare_promises
    return compare_promises(snapshot, window, shipment)
}

ClassMethod RecoveryOptions(snapshot As %String, window As %String, shipment As %String, orderId As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import order_recovery_options
    return order_recovery_options(snapshot, window, shipment, orderId)
}

ClassMethod CalculateTargets(snapshot As %String, window As %String, shipment As %String, additional As %String, orderId As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import partial_delivery_targets
    return partial_delivery_targets(snapshot, window, shipment, additional, orderId)
}

ClassMethod SaveStorePromise(snapshot As %String, body As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import save_promise
    return save_promise(snapshot, body)
}

ClassMethod ReceivingQueue() As %Status
{
    return ..ReceivingRead("queue")
}

ClassMethod CompareCallDates() As %Status
{
    return ..ReceivingRead("call-comparison")
}

ClassMethod CompareCallForecasts(snapshot As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import call_comparison
    return call_comparison(snapshot)
}

ClassMethod SupplierAgreements() As %Status
{
    set view=$get(%request.Data("view",1))
    if (view'="")&&((view'="recovery")!($get(%request.Data("id",1))="")) {
        set %response.ContentType="application/json"
        return ..ErrorReply("400 Bad Request","invalid_agreement_view")
    }
    return ..ReceivingRead("agreements")
}

ClassMethod ReadAgreements(snapshot As %String, agreementId As %String, view As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import read_agreements
    return read_agreements(snapshot, agreementId, view)
}

ClassMethod SaveAgreement(snapshot As %String, body As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import record_agreement
    return record_agreement(snapshot, body)
}

ClassMethod ComparePromises() As %Status
{
    return ..ReceivingRead("promises")
}

ClassMethod FindOrderRecovery() As %Status
{
    return ..ReceivingRead("recovery")
}

ClassMethod DeliveryTargets() As %Status
{
    return ..ReceivingRead("targets")
}

ClassMethod ReceivingRead(view As %String) As %Status [ Private ]
{
    set %response.ContentType = "application/json"
    do %response.SetHeader("Cache-Control","no-store")
    lock +^Holiday.ReceivingGate("LOC-WARE-001")#"S":5
    if '$test { return ..ErrorReply("503 Service Unavailable","receiving_busy") }
    try {
        if view="agreements" {
            set body=..ReadAgreements(^Holiday.Config("openOrderSnapshot"),$get(%request.Data("id",1)),$get(%request.Data("view",1)))
            set invalid="unknown_agreement"
        } elseif view="queue" {
            set body = ..RankInbound(^Holiday.Config("openOrderSnapshot"),$get(%request.Data("window",1),"week"))
            set invalid="invalid_receiving_window"
        } elseif view="call-comparison" {
            set body=..CompareCallForecasts(^Holiday.Config("openOrderSnapshot"))
            set invalid="call_comparison_unavailable"
        } else {
            set window=$get(%request.Data("window",1),"extended"),shipment=$get(%request.Data("shipmentId",1))
            if view="recovery" {
                set body = ..RecoveryOptions(^Holiday.Config("openOrderSnapshot"),window,shipment,$get(%request.Data("orderId",1)))
                set invalid="invalid_order_recovery"
            } elseif view="targets" {
                set body = ..CalculateTargets(^Holiday.Config("openOrderSnapshot"),window,shipment,$get(%request.Data("additionalId",1)),$get(%request.Data("orderId",1)))
                set invalid="invalid_delivery_targets"
            } else {
                set body = ..PromiseComparison(^Holiday.Config("openOrderSnapshot"),window,shipment)
                set invalid="invalid_promise_comparison"
            }
        }
        lock -^Holiday.ReceivingGate("LOC-WARE-001")#"S"
        if body="" { return ..ErrorReply($select(view="agreements":"404 Not Found",1:"400 Bad Request"),invalid) }
        write body
    } catch ex {
        lock -^Holiday.ReceivingGate("LOC-WARE-001")#"S"
        return ..RecoveryFailure(ex.DisplayString())
    }
    return 1
}

ClassMethod Receive() As %Status
{
    return ..ReceivingPost("receipt")
}

ClassMethod RecordPromise() As %Status
{
    return ..ReceivingPost("promise")
}

ClassMethod PreviewPallet() As %Status
{
    return ..ReceivingPost("expiry_preview")
}

ClassMethod SupplierCounteroffer() As %Status
{
    return ..ReceivingPost("counteroffer")
}

ClassMethod RecordAgreement() As %Status
{
    return ..ReceivingPost("agreement")
}

ClassMethod ReceivingPost(action As %String) As %Status [ Private ]
{
    set %response.ContentType = "application/json"
    do %response.SetHeader("Cache-Control","no-store")
    if $get(%request.CgiEnvs("HTTP_X_HOLIDAY_RECEIVING"))'="1" { return ..ErrorReply("403 Forbidden","receiving_header_required") }
    set origin=$get(%request.CgiEnvs("HTTP_ORIGIN")),host=$get(%request.CgiEnvs("HTTP_HOST"))
    set scheme=$select($zconvert($get(%request.CgiEnvs("HTTPS")),"L")="on":"https",1:"http")
    if (origin'="")&&(origin'=(scheme_"://"_host)) { return ..ErrorReply("403 Forbidden","foreign_origin") }
    if $zconvert($piece(%request.ContentType,";",1),"L")'="application/json" { return ..ErrorReply("415 Unsupported Media Type","json_required") }
    if '%request.Content { return ..ErrorReply("400 Bad Request","invalid_"_action) }
    set maxBody=$select(action="agreement":262144,1:4096)
    if %request.Content.Size>maxBody { return ..ErrorReply("413 Payload Too Large",action_"_too_large") }
    set body=%request.Content.Read(maxBody)
    if (action="expiry_preview")!(action="counteroffer") { return ..ReadPalletPreview(action,body) }
    lock +^Holiday.ReceivingGate("LOC-WARE-001"):5
    if '$test { return ..ErrorReply("503 Service Unavailable","receiving_busy") }
    set initial=$tlevel
    try {
        tstart
        if action="agreement" {
            set reply=..SaveAgreement(^Holiday.Config("openOrderSnapshot"),body)
        } elseif action="promise" {
            set reply=..SaveStorePromise(^Holiday.Config("openOrderSnapshot"),body)
        } else {
            set reply=..SaveReceipt(^Holiday.Config("openOrderSnapshot"),body)
        }
        set result=##class(%DynamicObject).%FromJSON(reply)
        if result.%IsDefined("error") {
            trollback 1
            set %response.Status=$select((result.error="receipt_conflict")!(result.error="promise_conflict")!(result.error="agreement_conflict"):"409 Conflict",1:"400 Bad Request")
        } else {
            tcommit
            set %response.Status=$select(result.duplicate:"200 OK",1:"201 Created")
        }
    } catch ex {
        if $tlevel>initial { trollback 1 }
        lock -^Holiday.ReceivingGate("LOC-WARE-001")
        return ..RecoveryFailure(ex.DisplayString())
    }
    lock -^Holiday.ReceivingGate("LOC-WARE-001")
    write reply
    return 1
}

ClassMethod ReadPalletPreview(action As %String, body As %String) As %Status [ Private ]
{
    lock +^Holiday.ReceivingGate("LOC-WARE-001")#"S":5
    if '$test { return ..ErrorReply("503 Service Unavailable","receiving_busy") }
    try {
        set reply=..EvaluatePallet(^Holiday.Config("openOrderSnapshot"),body,action)
        set result=##class(%DynamicObject).%FromJSON(reply)
        if result.%IsDefined("error") {
            set %response.Status=$select(result.error="receipt_conflict":"409 Conflict",1:"400 Bad Request")
        }
    } catch ex {
        lock -^Holiday.ReceivingGate("LOC-WARE-001")#"S"
        return ..RecoveryFailure(ex.DisplayString())
    }
    lock -^Holiday.ReceivingGate("LOC-WARE-001")#"S"
    write reply
    return 1
}

ClassMethod EvaluatePallet(snapshot As %String, body As %String, action As %String) As %String [ Language = python, Private ]
{
    from receiving_iris import pallet_preview
    return pallet_preview(snapshot, body, action)
}

ClassMethod RecoveryFailure(detail As %String) As %Status [ Private ]
{
    do ##class(%SYS.System).WriteToConsoleLog("Holiday recovery plan: "_$extract(detail,1,1500),0,1)
    return ..ErrorReply("500 Internal Server Error","recovery_plan_failed")
}

ClassMethod BasketCapacity(basketId As %String) As %Status
{
    set %response.ContentType = "application/json"
    try {
        // Only the recipe and forecast are installed. Every request reads lots from SCO.
        set body = ##class(%DynamicObject).%FromJSON(^Holiday.Config("basketPlan"))
        if basketId '= body.basketId {
            return ..ErrorReply("404 Not Found","unknown_basket")
        }
        set stmt = ##class(%SQL.Statement).%New()
        set stmt.%SelectMode = 1
        set status = stmt.%Prepare(^Holiday.Config("basketLotsSQL"))
        if $system.Status.IsError(status) {
            return ..BasketFailure($system.Status.GetErrorText(status))
        }
        set firstEligible = $zdate($zdateh(body.shipDate,3)+22,3)
        set components = body.components
        for index = 0:1:(components.%Size()-1) {
            set part = components.%Get(index)
            set part.productName = part.productId
            set lots = [],eligible = 0
            set rows = stmt.%Execute(body.shipDate,firstEligible,body.warehouse,part.productId)
            if rows.%SQLCODE < 0 { return ..BasketFailure(rows.%Message) }
            while rows.%Next() {
                set part.productName = rows.%GetData(1)
                if rows.%GetData(2) = "" { continue }
                if $zconvert(rows.%GetData(6),"U") '= "EACH" {
                    return ..BasketFailure("Expected inventory measured in Each for "_part.productId)
                }
                set lot = {}
                set lot.lotId = rows.%GetData(2)
                set lot.expiresOn = $extract(rows.%GetData(3),1,10)
                do lot.%Set("units",rows.%GetData(4),"number")
                set lot.reason = rows.%GetData(5)
                if lot.reason = "eligible" { set eligible = eligible+lot.units }
                do lots.%Push(lot)
            }
            if rows.%SQLCODE < 0 { return ..BasketFailure(rows.%Message) }
            set part.lots = lots
            do part.%Set("eligibleUnits",eligible,"number")
            set shortage = body.forecastUnits*part.perBasket-eligible
            do part.%Set("shortfallUnits",$select(shortage>0:shortage,1:0),"number")
            set buildable = eligible\part.perBasket
            if (index=0)!(buildable<$get(capacity)) { set capacity = buildable }
        }
        do body.%Set("capacity",capacity,"number")
        write body.%ToJSON()
    } catch exception {
        return ..BasketFailure(exception.DisplayString())
    }
    return 1
}

ClassMethod BasketFailure(detail As %String) As %Status [ Private ]
{
    set message = "Holiday basket capacity: "_$translate(detail,$char(9,10,13),"   ")
    do ##class(%SYS.System).WriteToConsoleLog($extract(message,1,1500),0,1)
    return ..ErrorReply("500 Internal Server Error","basket_query_failed")
}

ClassMethod ExpiryRisk(productId As %String = "") As %Status
{
    set %response.ContentType = "application/json"
    try {
        set warehouse = $get(%request.Data("warehouse",1),"LOC-WARE-001")
        if warehouse = "" {
            return ..ErrorReply("400 Bad Request","invalid_warehouse")
        }
        set queryKey = $select(productId = "":"expirySummarySQL",1:"expiryLotsSQL")
        set stmt = ##class(%SQL.Statement).%New()
        set stmt.%SelectMode = 1
        set status = stmt.%Prepare($get(^Holiday.Config(queryKey)))
        if $system.Status.IsError(status) {
            return ..ExpiryFailure($system.Status.GetErrorText(status))
        }
        set body = {}
        do body.%Set("warehouse",warehouse,"string")
        set body.asOf = ..#SNAPSHOTDATE
        set body.windowEnd = $zdate($zdateh(..#SNAPSHOTDATE,3)+21,3)
        if productId = "" {
            set result = stmt.%Execute(warehouse)
        } else {
            set result = stmt.%Execute(warehouse,productId)
        }
        if result.%SQLCODE < 0 {
            return ..ExpiryFailure(result.%Message)
        }
        if productId = "" {
            set products = []
            set onHand = 0,expiring = 0,expired = 0,undated = 0
            while result.%Next() {
                set product = {}
                do product.%Set("productId",result.%GetData(1),"string")
                do product.%Set("productName",result.%GetData(2),"string")
                do product.%Set("onHandUnits",result.%GetData(3),"number")
                do product.%Set("expiringUnits",result.%GetData(4),"number")
                do product.%Set("expiredUnits",result.%GetData(5),"number")
                do product.%Set("undatedUnits",result.%GetData(6),"number")
                do product.%Set("expiringLotCount",result.%GetData(7),"number")
                set onHand = onHand+product.onHandUnits,expiring = expiring+product.expiringUnits
                set expired = expired+product.expiredUnits,undated = undated+product.undatedUnits
                do products.%Push(product)
            }
            set body.products = products
            do body.%Set("onHandUnits",onHand,"number")
            do body.%Set("expiringUnits",expiring,"number")
            do body.%Set("expiredUnits",expired,"number")
            do body.%Set("undatedUnits",undated,"number")
        } else {
            set lots = []
            while result.%Next() {
                set lot = {}
                do lot.%Set("lotId",result.%GetData(1),"string")
                set lot.expirationDate = $extract(result.%GetData(2),1,10)
                do lot.%Set("quantity",result.%GetData(3),"number")
                do lot.%Set("unit",result.%GetData(4),"string")
                do lots.%Push(lot)
            }
            do body.%Set("productId",productId,"string")
            set body.lots = lots
        }
        if result.%SQLCODE < 0 {
            return ..ExpiryFailure(result.%Message)
        }
        write body.%ToJSON()
    } catch exception {
        return ..ExpiryFailure(exception.DisplayString())
    }
    return 1
}

ClassMethod ExpiryFailure(detail As %String) As %Status [ Private ]
{
    set message = "Holiday inventory expiry query: "_$translate(detail,$char(9,10,13),"   ")
    do ##class(%SYS.System).WriteToConsoleLog($extract(message,1,1500),0,1)
    return ..ErrorReply("500 Internal Server Error","expiry_query_failed")
}

ClassMethod HumidityStatus() As %Status
{
    set %response.ContentType = "application/json"
    try {
        if $get(^Holiday.Config("humidityEnabled")) {
            // The base packing desk can run without installing the weather service.
            set body = $classmethod("Holiday.HumidityService","Status")
        } else {
            set body = {}
            do body.%Set("enabled",0,"boolean")
        }
        write body.%ToJSON()
    } catch exception {
        return ..ErrorReply("500 Internal Server Error","humidity_status_unavailable")
    }
    return 1
}

ClassMethod NextLot(productId As %String) As %Status
{
    set %response.ContentType = "application/json"
    try {
        set warehouse = $get(%request.Data("warehouse",1),"LOC-WARE-001")
        set shipDate = $get(%request.Data("shipDate",1),..#SNAPSHOTDATE)
        if warehouse = "" {
            return ..ErrorReply("400 Bad Request","invalid_warehouse")
        }
        if shipDate'?4N1"-"2N1"-"2N {
            return ..ErrorReply("400 Bad Request","invalid_ship_date")
        }
        set shipDay = $zdateh(shipDate,3,,,,,,,"")
        if shipDay = "" {
            return ..ErrorReply("400 Bad Request","invalid_ship_date")
        }
        // Expirations through day 21, including their time of day, are excluded.
        if (shipDay + 22) > $zdateh("9999-12-31",3) {
            return ..NoEligibleLot(productId,warehouse)
        }
        set firstEligible = $zdate(shipDay + 22,3)
        set stmt = ##class(%SQL.Statement).%New()
        set stmt.%SelectMode = 1
        // Installed from next_lot.sql, the same query used by the command-line picker.
        set status = stmt.%Prepare($get(^Holiday.Config("nextLotSQL")))
        if $system.Status.IsError(status) {
            return ..ErrorReply("500 Internal Server Error","inventory_query_failed")
        }
        set result = stmt.%Execute(productId,warehouse,firstEligible)
        if result.%SQLCODE < 0 {
            return ..ErrorReply("500 Internal Server Error","inventory_query_failed")
        }
        if 'result.%Next() {
            if result.%SQLCODE < 0 {
                return ..ErrorReply("500 Internal Server Error","inventory_query_failed")
            }
            return ..NoEligibleLot(productId,warehouse)
        }

        set expirationDate = $extract(result.%GetData(2),1,10)
        set lot = {}
        do lot.%Set("productId",productId,"string")
        do lot.%Set("warehouse",warehouse,"string")
        set lot.shipDate = shipDate
        set lot.lotId = result.%GetData(1)
        set lot.expirationDate = expirationDate
        do lot.%Set("quantity",result.%GetData(3),"number")
        set lot.unit = result.%GetData(4)
        do lot.%Set("daysRemaining",$zdateh(expirationDate,3)-shipDay,"number")
        write lot.%ToJSON()
    } catch exception {
        return ..ErrorReply("500 Internal Server Error","inventory_query_failed")
    }
    return 1
}

ClassMethod IncomingStock(productId As %String) As %Status
{
    set %response.ContentType = "application/json"
    try {
        set warehouse = $get(%request.Data("warehouse",1),"LOC-WARE-001")
        if warehouse = "" {
            return ..ErrorReply("400 Bad Request","invalid_warehouse")
        }
        set stmt = ##class(%SQL.Statement).%New()
        set stmt.%SelectMode = 1
        set status = stmt.%Prepare($get(^Holiday.Config("incomingStockSQL")))
        if $system.Status.IsError(status) {
            return ..ErrorReply("500 Internal Server Error","incoming_stock_query_failed")
        }
        set cutoff = ..SnapshotCutoff()
        set following = $zdate($zdateh(..#SNAPSHOTDATE,3)+2,3)_" 00:00:00"
        set result = stmt.%Execute(cutoff,following,productId,warehouse,cutoff)
        if result.%SQLCODE < 0 {
            return ..ErrorReply("500 Internal Server Error","incoming_stock_query_failed")
        }
        set shipments = []
        while result.%Next() {
            set shipment = {}
            do shipment.%Set("shipmentId",result.%GetData(1),"string")
            set shipment.supplier = result.%GetData(2)
            set shipment.status = result.%GetData(3)
            set shipment.shippedDate = $translate(result.%GetData(4)," ","T")
            set eta = result.%GetData(5)
            if eta = "" {
                do shipment.%Set("estimatedArrival","","null")
            } else {
                set shipment.estimatedArrival = $translate(eta," ","T")
            }
            do shipment.%Set("quantity",result.%GetData(6),"number")
            set shipment.unit = result.%GetData(7)
            do shipment.%Set("shipmentLineId",result.%GetData(8),"string")
            do shipment.%Set("supplierId",result.%GetData(9),"string")
            set commitment = result.%GetData(10)
            if commitment = "" {
                do shipment.%Set("committedArrival","","null")
            } else {
                set shipment.committedArrival = $translate(commitment," ","T")
            }
            set shipment.arrivalWindow = result.%GetData(11)
            set shipment.receiptStatus = "unconfirmed"
            set shipment.shelfLifeStatus = "unknown"
            do shipments.%Push(shipment)
        }
        if result.%SQLCODE < 0 {
            return ..ErrorReply("500 Internal Server Error","incoming_stock_query_failed")
        }
        set body = {}
        do body.%Set("productId",productId,"string")
        do body.%Set("warehouse",warehouse,"string")
        set body.asOf = ..#SNAPSHOTDATE
        set body.shipments = shipments
        write body.%ToJSON()
    } catch exception {
        return ..ErrorReply("500 Internal Server Error","incoming_stock_query_failed")
    }
    return 1
}

ClassMethod SnapshotCutoff() As %String [ Private ]
{
    return $zdate($zdateh(..#SNAPSHOTDATE,3)+1,3)_" 00:00:00"
}

ClassMethod SupplierPerformance() As %Status
{
    set %response.ContentType = "application/json"
    set phase = "prepare"
    try {
        set warehouse = $get(%request.Data("warehouse",1),"LOC-WARE-001")
        if warehouse = "" {
            return ..ErrorReply("400 Bad Request","invalid_warehouse")
        }
        set view = $get(%request.Data("view",1),"")
        if (view'="")&&(view'="late-receipts") { return ..ErrorReply("400 Bad Request","unknown_supplier_view") }
        set detail = (view="late-receipts")
        set stmt = ##class(%SQL.Statement).%New()
        set stmt.%SelectMode = 1
        set status = stmt.%Prepare($get(^Holiday.Config($select(detail:"supplierLateReceiptSQL",1:"supplierPerformanceSQL"))))
        if $system.Status.IsError(status) {
            return ..SupplierFailure(phase,$system.Status.GetErrorText(status))
        }
        set phase = "execute"
        set result = stmt.%Execute(warehouse,..SnapshotCutoff())
        if result.%SQLCODE < 0 {
            return ..SupplierFailure(phase,result.%SQLCODE_" "_result.%Message)
        }
        set suppliers = []
        set phase = "fetch"
        while result.%Next() {
            set phase = "read row"
            if detail {
                set receipt = {}, receipt.shipmentId = result.%GetData(1), receipt.supplierId = result.%GetData(2)
                set receipt.supplierName = result.%GetData(3)
                set receipt.promisedDate = $extract(result.%GetData(4),1,10), receipt.arrivalDate = $extract(result.%GetData(5),1,10)
                do receipt.%Set("daysLate",$zdateh(receipt.arrivalDate,3)-$zdateh(receipt.promisedDate,3),"number")
                do suppliers.%Push(receipt)
                set phase = "fetch"
                continue
            }
            set supplier = {}
            do supplier.%Set("supplierId",result.%GetData(1),"string")
            do supplier.%Set("supplierName",result.%GetData(2),"string")
            do supplier.%Set("onTime",result.%GetData(3),"number")
            do supplier.%Set("totalReceived",result.%GetData(4),"number")
            do supplier.%Set("late",result.%GetData(5),"number")
            do suppliers.%Push(supplier)
            set phase = "fetch"
        }
        if result.%SQLCODE < 0 {
            return ..SupplierFailure(phase,result.%SQLCODE_" "_result.%Message)
        }
        set phase = "serialize"
        set body = {}
        do body.%Set("warehouse",warehouse,"string")
        set body.asOf = ..#SNAPSHOTDATE
        if detail { set body.receipts = suppliers } else { set body.suppliers = suppliers }
        write body.%ToJSON()
    } catch exception {
        return ..SupplierFailure(phase,exception.DisplayString())
    }
    return 1
}

ClassMethod SupplierFailure(phase As %String, detail As %String) As %Status [ Private ]
{
    set message = "Holiday supplier scorecard ["_phase_"] "_$translate(detail,$char(9,10,13),"   ")
    do ##class(%SYS.System).WriteToConsoleLog($extract(message,1,1500),0,1)
    return ..ErrorReply("500 Internal Server Error","supplier_query_failed")
}

ClassMethod NoEligibleLot(productId As %String, warehouse As %String) As %Status [ Private ]
{
    set app = $zstrip(%request.Application,">","/")
    set product = $replace(##class(%CSP.Page).EscapeURL(productId,"UTF8"),"/","%2F")
    set location = $replace(##class(%CSP.Page).EscapeURL(warehouse,"UTF8"),"/","%2F")
    set incomingStockUrl = app_"/items/"_product_"/incoming-stock?warehouse="_location
    return ..ErrorReply("404 Not Found","no_eligible_lot",incomingStockUrl)
}

ClassMethod ErrorReply(httpStatus As %String, code As %String, incomingStockUrl As %String = "") As %Status [ Private ]
{
    set %response.Status = httpStatus
    set body = {}
    set body.error = code
    if incomingStockUrl '= "" {
        set body.incomingStockUrl = incomingStockUrl
    }
    write body.%ToJSON()
    return 1
}

}
