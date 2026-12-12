SELECT lotId, expirationDate, quantity, unit
FROM SC_Data.HolidayExpiryLots
WHERE warehouseCode = ? AND productId = ? AND riskBand = 'Expiring'
ORDER BY expirationDate, lotId
