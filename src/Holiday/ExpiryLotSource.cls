/// One fact per positive, individually counted lot in the December 11 snapshot.
Class Holiday.ExpiryLotSource Extends %DeepSee.DataConnector
{

XData SourceQuery [ XMLNamespace = "http://www.intersystems.com/deepsee/connector/query" ]
{
<sql>
SELECT lotId AS InventoryLot, warehouseCode AS WarehouseCode,
       productId AS ProductCode, riskBand AS ExpiryBand, quantity AS OnHandUnits
FROM SC_Data.HolidayExpiryLots
</sql>
}

XData Output [ XMLNamespace = "http://www.intersystems.com/deepsee/connector/output" ]
{
<connector>
  <property name="%ID" sourceProperty="InventoryLot" idKey="true"/>
  <property name="WarehouseCode" sourceProperty="WarehouseCode"/>
  <property name="ProductCode" sourceProperty="ProductCode"/>
  <property name="ExpiryBand" sourceProperty="ExpiryBand"/>
  <property name="OnHandUnits" sourceProperty="OnHandUnits" type="%Library.Numeric"/>
</connector>
}

}
