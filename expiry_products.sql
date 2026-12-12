SELECT stock.productId, COALESCE(product.name, stock.productId) AS productName,
       stock.onHandUnits, stock.expiringUnits, stock.expiredUnits,
       stock.undatedUnits, stock.expiringLotCount
FROM (
    SELECT productId, SUM(quantity) AS onHandUnits,
           SUM(CASE WHEN riskBand = 'Expiring' THEN quantity ELSE 0 END) AS expiringUnits,
           SUM(CASE WHEN riskBand = 'Expired' THEN quantity ELSE 0 END) AS expiredUnits,
           SUM(CASE WHEN riskBand = 'Undated' THEN quantity ELSE 0 END) AS undatedUnits,
           SUM(CASE WHEN riskBand = 'Expiring' THEN 1 ELSE 0 END) AS expiringLotCount
    FROM SC_Data.HolidayExpiryLots
    WHERE warehouseCode = ?
    GROUP BY productId
) AS stock
LEFT JOIN SC_Data.Product AS product ON product.uid = stock.productId
ORDER BY stock.expiringUnits DESC, stock.productId
