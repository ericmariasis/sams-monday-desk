/// Nested CSP application with the SC data write privilege needed to post a physical lot.
Class Holiday.ReceivingAPI Extends Holiday.LotAPI
{

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
  <Route Url="/queue" Method="GET" Call="ReceivingQueue" />
  <Route Url="/call-comparison" Method="GET" Call="CompareCallDates" />
  <Route Url="/receipts" Method="POST" Call="Receive" />
  <Route Url="/promises" Method="GET" Call="ComparePromises" />
  <Route Url="/promises" Method="POST" Call="RecordPromise" />
  <Route Url="/recovery" Method="GET" Call="FindOrderRecovery" />
  <Route Url="/targets" Method="GET" Call="DeliveryTargets" />
  <Route Url="/expiry-preview" Method="POST" Call="PreviewPallet" />
  <Route Url="/counteroffer" Method="POST" Call="SupplierCounteroffer" />
  <Route Url="/agreements" Method="GET" Call="SupplierAgreements" />
  <Route Url="/agreements" Method="POST" Call="RecordAgreement" />
</Routes>
}

}
