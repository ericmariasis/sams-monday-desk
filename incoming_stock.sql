SELECT shp.uid, COALESCE(sup.name, shp.supplierId) AS supplierName,
       shp.status, shp.actualShipDate, shp.estimatedTimeOfArrival,
       ln.quantityShipped, ln.unitOfMeasure, ln.uid, shp.supplierId, shp.committedTimeOfArrival,
       CASE WHEN shp.estimatedTimeOfArrival IS NULL THEN 'unknown'
            WHEN shp.estimatedTimeOfArrival < ? THEN 'past_eta'
            WHEN shp.estimatedTimeOfArrival < ? THEN 'due_next_day'
            ELSE 'other' END AS arrivalWindow
FROM SC_Data.SupplyShipmentLine AS ln
JOIN SC_Data.SupplyShipment AS shp ON shp.uid = ln.supplyShipmentId
LEFT JOIN SC_Data.Supplier AS sup ON sup.uid = shp.supplierId
WHERE ln.productId = ?
  AND shp.destinationLocationId = ?
  AND shp.actualShipDate < ?
  AND shp.status = 'Shipped'
  AND shp.actualTimeOfArrival IS NULL
  AND ln.quantityShipped > 0
ORDER BY CASE WHEN shp.estimatedTimeOfArrival IS NULL THEN 1 ELSE 0 END,
         shp.estimatedTimeOfArrival, shp.uid, ln.uid
