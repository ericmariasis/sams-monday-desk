/// Only this rehearsal URL receives permission to create an outbound shipment.
Class Holiday.DepartureAPI Extends Holiday.LotAPI
{

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
  <Route Url="/manifest" Method="POST" Call="ConfirmDeparture" />
  <Route Url="/delivery" Method="POST" Call="VerifyDelivery" />
  <Route Url="/case-summary" Method="POST" Call="CaseSummary" />
</Routes>
}

}
