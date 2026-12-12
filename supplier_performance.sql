SELECT supplier.uid AS supplierId,
       supplier.name AS supplierName,
       COALESCE(totals.onTime, 0) AS onTime,
       COALESCE(totals.totalReceived, 0) AS totalReceived,
       COALESCE(totals.totalReceived - totals.onTime, 0) AS late
FROM SC_Data.Supplier AS supplier
LEFT JOIN (
    SELECT supplierId, SUM(onTime) AS onTime, COUNT(*) AS totalReceived
    FROM SC_Data.HolidaySupplierReceipts
    WHERE destinationLocationId = ?
      AND actualTimeOfArrival < ?
    GROUP BY supplierId
) AS totals ON totals.supplierId = supplier.uid
ORDER BY supplier.uid
