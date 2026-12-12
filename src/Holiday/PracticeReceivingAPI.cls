/// The rehearsal receiving desk can write its own commitment and carton record.
Class Holiday.PracticeReceivingAPI Extends Holiday.LotAPI
{

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
  <Route Url="/counteroffer" Method="POST" Call="ReceiveCounteroffer" />
</Routes>
}

}
