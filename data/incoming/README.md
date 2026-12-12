# CrunchCo inbound shipments and purchase orders

Setup generates these local CSVs after verifying the [pinned organizer inputs](../contest-lock.json). The release ZIP does not contain them. This extract includes every shipment header and line in the organizers’ December 11 snapshot, along with their purchase orders and reference data. Each CSV uses the column names of its native SCO table.

The source includes 1,777 shipments, of which 1,667 were delivered and 110 were still in transit. The 2,786 shipment lines link each shipment to a purchase order from the shipping supplier. Of the completed deliveries, 994 arrived on or before the supplier’s committed calendar date. This gives the warehouse an overall on-time rate of 59.63%.

For peppermint bark (`PART002`) at the CrunchCo Distribution Center (`LOC-WARE-001`), ten inbound lines totaling 2,860 units have an empty delivery timestamp in the December 11 snapshot. Eight are past their estimated arrival and total 2,240 units. Cocoa Ridge has the largest share of those eight, at 700. The other two are expected December 12 at 09:00, with 340 from Prairie Crunch and 280 from Harvest Hollow. Across all ten lines Harvest has the largest total, at 890. A blank delivery timestamp leaves physical arrival unconfirmed. To score a completed delivery, compare its delivery date with the supplier’s committed date.

## Reproducing the fixture

Use the CSVs in the [pinned contest dataset](https://github.com/isc-chlangle/sc-developer-contest-setup/tree/90f15b90705043aab2cd79092db925acc3604a62/dataset).

1. Include every row from `supplyShipments.csv`, `supplyShipmentLines.csv`, and `suppliers.csv`.
2. Use the shipment lines' `OrderId` and `OrderLineId` to select referenced rows from `purchaseOrders.csv` and `purchaseOrderLines.csv`. Include each referenced record once. This produces 1,360 purchase orders and 2,649 order lines.
3. Include all products referenced by shipment lines and order lines, all carriers referenced by shipments, and all locations referenced by supplier primary location, shipment origin or destination, or purchase order destination. This produces 16 products, three carriers, and seven locations.
4. Project the source fields in the order below into their corresponding native CSV headers. Sort each file by source ID ascending. Empty values represent SQL NULL.

| Native fixture | Source CSV | Source columns in fixture order |
| --- | --- | --- |
| Location | locations.csv | ID, Name, Type, Status, Street, City, State, Country, Zip, Coordinates |
| Product | products.csv | ID, Name, Type, Category, Family |
| Carrier | carriers.csv | ID, Name, Type, Status |
| Supplier | suppliers.csv | ID, Name, Type, Status, PrimaryLocation |
| PurchaseOrder | purchaseOrders.csv | ID, SupplierId, Status, PlacedDate, ShipTo, OrderValue, ValueCurrency, RequestShipDate, RequestedDeliveryDate |
| PurchaseOrderLine | purchaseOrderLines.csv | ID, OrderId, lineNumber, ProductId, Quantity, UoM, Status, Value, Currency |
| SupplyShipment | supplyShipments.csv | ID, SupplierId, Status, CarrierID, OriginId, DestinationId, ShipDate, ETA, DeliveryDate, RequestedDeliveryDate, CommittedDeliveryDate |
| SupplyShipmentLine | supplyShipmentLines.csv | ID, ShipmentId, lineNumber, OrderLineId, OrderId, OrderLineNumber, ProductId, Quantity, UoM |

The [SCO Workbench schema fixture](https://github.com/intersystems-community/sco-workbench/blob/552b3cc1b62d53aa243974c37907c635479b2d9f/backend/test/unit/helpers/fake-sc-data-iris.ts#L119-L147) lists the native column names. The [dataset license](../LICENSE) covers the extracts.
