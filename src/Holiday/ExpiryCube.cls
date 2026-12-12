Class Holiday.ExpiryCube Extends %DeepSee.CubeDefinition [ DependsOn = Holiday.ExpiryLotSource ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="HolidayInventoryExpiry" displayName="Warehouse inventory by expiration window" sourceClass="Holiday.ExpiryLotSource">
  <dimension name="Expiry" type="data">
    <hierarchy name="H1">
      <level name="Band" sourceProperty="ExpiryBand" factNumber="1"/>
    </hierarchy>
  </dimension>
  <dimension name="Warehouse" type="data">
    <hierarchy name="H1">
      <level name="Code" sourceProperty="WarehouseCode" factNumber="2"/>
    </hierarchy>
  </dimension>
  <dimension name="Product" type="data">
    <hierarchy name="H1">
      <level name="Code" sourceProperty="ProductCode" factNumber="3"/>
    </hierarchy>
  </dimension>
  <measure name="Units" displayName="On-hand units" sourceProperty="OnHandUnits" aggregate="SUM" type="number"/>
</cube>
}

}
