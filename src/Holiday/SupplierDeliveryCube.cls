Class Holiday.SupplierDeliveryCube Extends %DeepSee.CubeDefinition [ DependsOn = Holiday.SupplierReceiptSource ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="HolidaySupplierDeliveries" displayName="Holiday supplier deliveries" sourceClass="Holiday.SupplierReceiptSource">
  <dimension name="Supplier" type="data">
    <hierarchy name="H1">
      <level name="Code" sourceProperty="SupplierCode" factNumber="1"/>
    </hierarchy>
  </dimension>
  <dimension name="Warehouse" type="data">
    <hierarchy name="H1">
      <level name="Code" sourceProperty="WarehouseCode" factNumber="2"/>
    </hierarchy>
  </dimension>
  <dimension name="Delivery" type="data">
    <hierarchy name="H1">
      <level name="Outcome" sourceProperty="DeliveryOutcome" factNumber="3"/>
    </hierarchy>
  </dimension>
  <measure name="Receipts" displayName="Received shipments" sourceExpression="1" aggregate="SUM" type="integer"/>
</cube>
}

}
