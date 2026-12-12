/// One fact representing the newest observation at the warehouse's outdoor station.
Class Holiday.LatestHumiditySource Extends %DeepSee.DataConnector
{

XData SourceQuery [ XMLNamespace = "http://www.intersystems.com/deepsee/connector/query" ]
{
<sql>
SELECT TOP 1 r.ID AS ReadingId, r.Warehouse AS WarehouseCode,
       r.RelativeHumidity AS HumidityPercent
FROM Holiday.HumidityReading AS r
WHERE r.Warehouse = 'LOC-WARE-001' AND r.Station = 'KCXY'
ORDER BY r.ObservedAt DESC
</sql>
}

XData Output [ XMLNamespace = "http://www.intersystems.com/deepsee/connector/output" ]
{
<connector>
  <property name="%ID" sourceProperty="ReadingId" idKey="true"/>
  <property name="WarehouseCode" sourceProperty="WarehouseCode"/>
  <property name="HumidityPercent" sourceProperty="HumidityPercent" type="%Library.Numeric"/>
</connector>
}

}
