/// Store receiver attestation for an individual line of a rehearsal shipment.
Class Holiday.DeliverySignature Extends %Persistent
{

Property shipmentId As %String(MAXLEN = 36) [ Required ];
Property shipmentLineId As %String(MAXLEN = 36) [ Required ];
Property lineNumber As %Integer [ Required ];
Property signedQty As %Integer(MINVAL = 1) [ Required ];
Property signedBy As %String(MAXLEN = 80) [ Required ];
/// UTC instant at which the receiver signed during the rehearsal.
Property signedAt As %String(MAXLEN = 24) [ Required ];

Index NativeLine On shipmentLineId [ Unique ];
Index ShipmentLine On (shipmentId, lineNumber) [ Unique ];

}
