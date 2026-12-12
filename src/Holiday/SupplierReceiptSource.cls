/// One fact per received, purchase-order-linked shipment in the contest snapshot.
Class Holiday.SupplierReceiptSource Extends %DeepSee.DataConnector
{

XData SourceQuery [ XMLNamespace = "http://www.intersystems.com/deepsee/connector/query" ]
{
<sql>
SELECT shipmentId AS ReceiptId, supplierId AS SupplierCode,
       destinationLocationId AS WarehouseCode,
       CASE WHEN onTime = 1 THEN 'OnTime' ELSE 'Late' END AS DeliveryOutcome
FROM SC_Data.HolidaySupplierReceipts
WHERE destinationLocationId = 'LOC-WARE-001'
  AND actualTimeOfArrival &lt; '2026-12-12 00:00:00'
</sql>
}

XData Output [ XMLNamespace = "http://www.intersystems.com/deepsee/connector/output" ]
{
<connector>
  <property name="%ID" sourceProperty="ReceiptId" idKey="true"/>
  <property name="SupplierCode" sourceProperty="SupplierCode"/>
  <property name="WarehouseCode" sourceProperty="WarehouseCode"/>
  <property name="DeliveryOutcome" sourceProperty="DeliveryOutcome"/>
</connector>
}

}
