# CrunchCo open-order snapshot

The extract contains 200 open sales orders and 425 active, outstanding sales lines known by the end of December 11, 2026. Each line calls for one finished basket or tray. It also contains the eight basket recipes and the names of their parts and customers. The locally prepared walkthrough reads this extract and the verified inventory. The live REST endpoint installs the same orders and recipes in IRIS, queries the SCO inventory table for each request, and allocates stock in Embedded Python.

## Reproduce the extract

Check out the organizers' dataset at revision `90f15b90705043aab2cd79092db925acc3604a62`. From this project's directory, run the following with the location of that checkout. The check compares all three local CSVs with the freshly derived contents. Omit `--check` to regenerate them. [Pinned contest dataset](https://github.com/isc-chlangle/sc-developer-contest-setup/tree/90f15b90705043aab2cd79092db925acc3604a62/dataset) · [Data license](../LICENSE)

```console
python -B data/recovery/extract.py /path/to/sc-developer-contest-setup/dataset --check
```

| File | Source and selection |
| --- | --- |
| `order_lines.csv` | Start with headers whose status is `Open`, placed on or before December 11, with a committed ship date on or before December 28. Include active lines with positive remaining quantity. Retain the original order ID and line number for lookup. Requested and committed dates are **ship dates**. [Sales orders](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/salesOrders.csv) · [Sales order lines](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/salesOrderLines.csv) |
| `recipes.csv` | Each row records the quantity of a packaged component consumed by one finished product. [Bill of materials](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/BOM.csv) |
| `names.csv` | Identifiers and display names for customers, finished products and component parts. [Customers](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/customers.csv) · [Products](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/products.csv) |

The extractor subtracts quantities already dispatched by the cutoff. It joins each outbound line to its shipment header by shipment ID, checks for a recorded ship date through December 11 with status `Shipped` or `Delivered`, and matches the order, order-line and product IDs to the sales line. The source contains 4,204 outbound headers and 6,625 outbound lines. Zero qualifying outbound lines matched these 200 explicitly open orders. Orders with header status `PartialShip`, `FullShip`, or `Closed` fall outside this board's cohort. [Outbound shipments](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/salesShipments.csv) · [Outbound lines](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/salesShipmentLines.csv)

The weekly view selects 77 orders originally committed December 14–20. The extended view includes all 200 selected orders, including earlier backlog. The earliest modeled dispatch is December 11. Physical stock starts with the warehouse's 120 recorded inventory lots and their actual expiration dates. [December 11 warehouse inventory](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/productInventory.csv)
