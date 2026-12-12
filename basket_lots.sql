SELECT product.name, stock.uid, stock.expirationDate, stock.quantity,
       CASE WHEN stock.quantity <= 0 THEN 'no_stock'
            WHEN stock.expirationDate IS NULL THEN 'undated'
            WHEN stock.expirationDate < ? THEN 'expired'
            WHEN stock.expirationDate < ? THEN 'short_shelf_life'
            ELSE 'eligible' END AS lotReason,
       stock.quantityUom
FROM SC_Data.Product AS product
LEFT JOIN SC_Data.ProductInventory AS stock
  ON stock.productId = product.uid AND stock.siteLocationId = ?
WHERE product.uid = ?
ORDER BY CASE WHEN stock.expirationDate IS NULL THEN 1 ELSE 0 END,
         DATE(stock.expirationDate), stock.uid
