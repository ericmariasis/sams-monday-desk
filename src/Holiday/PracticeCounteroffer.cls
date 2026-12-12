/// One Golden Oven rehearsal commitment and the single carton observed against it.
Class Holiday.PracticeCounteroffer Extends %Persistent
{

Property attemptId As %String(MAXLEN = 36) [ Required ];
Property supplier As %String(MAXLEN = 100) [ Required ];
Property arrivalDate As %String(MAXLEN = 10) [ Required ];
Property minimumExpiry As %String(MAXLEN = 10) [ Required ];
Property promisedQty As %Integer(MINVAL = 1) [ Required ];

Property receiptId As %String(MAXLEN = 36);
Property receivedLot As %String(MAXLEN = 64);
Property receivedExpiry As %String(MAXLEN = 10);
Property receivedQty As %Integer(MINVAL = 1);
Property receivedOn As %String(MAXLEN = 10);

Index Attempt On attemptId [ Unique ];

}
