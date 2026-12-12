SELECT inventory.uid AS lotId,
       inventory.siteLocationId AS warehouseCode,
       inventory.productId,
       inventory.quantity,
       inventory.quantityUom AS unit,
       inventory.expirationDate,
       CASE
           WHEN inventory.expirationDate IS NULL THEN 'Undated'
           WHEN inventory.expirationDate < '2026-12-11' THEN 'Expired'
           WHEN inventory.expirationDate < '2027-01-02' THEN 'Expiring'
           ELSE 'Later'
       END AS riskBand
FROM SC_Data.ProductInventory AS inventory
WHERE inventory.quantity > 0 AND inventory.quantityUom = 'Each'
