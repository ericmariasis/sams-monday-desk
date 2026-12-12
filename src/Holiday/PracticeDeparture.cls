/// Links a judge's dated pick ticket and accepted lot to an isolated, native SCO outbound shipment.
Class Holiday.PracticeDeparture Extends %Persistent
{

Property attemptId As %String(MAXLEN = 36) [ Required ];
Property sourceOrderId As %String(MAXLEN = 36) [ Required ];
Property practiceOrderId As %String(MAXLEN = 36) [ Required ];
Property shipmentId As %String(MAXLEN = 36) [ Required ];
Property lotId As %String(MAXLEN = 64) [ Required ];

Index Attempt On attemptId [ Unique ];
Index NativeShipment On shipmentId [ Unique ];
Index NativeOrder On practiceOrderId [ Unique ];

}
