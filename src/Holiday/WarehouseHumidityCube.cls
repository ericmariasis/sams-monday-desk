Class Holiday.WarehouseHumidityCube Extends %DeepSee.CubeDefinition [ DependsOn = Holiday.LatestHumiditySource ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="HolidayOutdoorHumidity" displayName="Latest warehouse-area outdoor humidity" sourceClass="Holiday.LatestHumiditySource">
  <dimension name="Warehouse" type="data">
    <hierarchy name="H1">
      <level name="Code" sourceProperty="WarehouseCode" factNumber="1"/>
    </hierarchy>
  </dimension>
  <measure name="RelativeHumidity" displayName="Outdoor relative humidity (%)" sourceProperty="HumidityPercent" aggregate="MAX" type="number"/>
</cube>
}

}
