SELECT shipment.uid AS shipmentId,
       shipment.supplierId,
       shipment.destinationLocationId,
       shipment.actualTimeOfArrival,
       CASE WHEN DATE(shipment.actualTimeOfArrival) <= DATE(shipment.committedTimeOfArrival)
            THEN 1 ELSE 0 END AS onTime
FROM SC_Data.SupplyShipment AS shipment
WHERE shipment.status = 'Delivered'
  AND shipment.actualTimeOfArrival IS NOT NULL
  AND shipment.committedTimeOfArrival IS NOT NULL
  AND EXISTS (
      SELECT 1
      FROM SC_Data.SupplyShipmentLine AS shipmentLine
      JOIN SC_Data.PurchaseOrder AS purchaseOrder
        ON purchaseOrder.uid = shipmentLine.purchaseOrderId
      WHERE shipmentLine.supplyShipmentId = shipment.uid
        AND purchaseOrder.supplierId = shipment.supplierId
  )
