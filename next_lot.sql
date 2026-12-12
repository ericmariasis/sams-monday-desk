SELECT uid, expirationDate, quantity, quantityUom
FROM SC_Data.ProductInventory
WHERE productId = ?
  AND siteLocationId = ?
  AND quantity > 0
  AND expirationDate >= ?
ORDER BY expirationDate, uid
LIMIT 1
