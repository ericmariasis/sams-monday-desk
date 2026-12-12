SELECT f.shipmentId, f.supplierId, s.name, h.committedTimeOfArrival, f.actualTimeOfArrival
FROM SC_Data.HolidaySupplierReceipts f
JOIN SC_Data.Supplier s ON s.uid = f.supplierId
JOIN SC_Data.SupplyShipment h ON h.uid = f.shipmentId
WHERE f.destinationLocationId = ? AND f.actualTimeOfArrival < ? AND f.onTime = 0
ORDER BY f.supplierId, f.actualTimeOfArrival, f.shipmentId
