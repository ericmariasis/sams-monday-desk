/// The customer, ship date and component assignments Sam saved for a single order.
Class Holiday.StorePromise Extends %Persistent
{

Property orderId As %String(MAXLEN = 100) [ Required ];
Property customer As %String(MAXLEN = 250) [ Required ];
Property shipDate As %String(MAXLEN = 10) [ Required ];
Property planWindow As %String(MAXLEN = 16) [ Required ];
Property shipmentId As %String(MAXLEN = 100);
Property lotAssignments As %String(MAXLEN = 200000) [ Required ];

Index PromisedOrder On orderId [ Unique ];

}
