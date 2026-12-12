/// Immutable receiving journal. LotId is the uid of the corresponding SCO inventory lot.
Class Holiday.ReceivingReceipt Extends %Persistent
{

Property shipmentId As %String(MAXLEN = 100) [ Required ];
Property lineId As %String(MAXLEN = 100) [ Required ];
Property lotId As %String(MAXLEN = 64) [ Required ];
Property qty As %Integer(MINVAL = 1) [ Required ];
Property receivedOn As %String(MAXLEN = 10) [ Required ];
Property expiry As %String(MAXLEN = 10) [ Required ];
Property part As %String(MAXLEN = 100) [ Required ];
/// Agreement and stock coverage at the time this replacement lot was confirmed.
Property recoveryDetails As %String(MAXLEN = 4096);

Index PhysicalLot On lotId [ Unique ];
Index ShipmentLine On (shipmentId, lineId);

}
