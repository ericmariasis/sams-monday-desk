/// A second Golden Oven carton linked to the first, short-dated carton in this rehearsal.
Class Holiday.PracticeReceiptCorrection Extends %Persistent
{

Property attemptId As %String(MAXLEN = 36) [ Required ];
Property originalReceiptId As %String(MAXLEN = 36) [ Required ];
Property receiptId As %String(MAXLEN = 36) [ Required ];
Property receivedOn As %String(MAXLEN = 10) [ Required ];
Property lotId As %String(MAXLEN = 64) [ Required ];
Property expiry As %String(MAXLEN = 10) [ Required ];
Property qty As %Integer(MINVAL = 1) [ Required ];

Index Attempt On attemptId [ Unique ];
Index OriginalReceipt On originalReceiptId [ Unique ];
Index Receipt On receiptId [ Unique ];

}
