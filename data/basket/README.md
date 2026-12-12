# Peppermint Lovers Basket

The contest forecast calls for 80 Peppermint Lovers Baskets (PROD002) over seven days starting December 15, 2026. The packing desk takes the start of that period as its proposed ship date and checks the December 11 warehouse snapshot. This calculation assumes the eligible stock is available before other orders receive allocations.

| Fixture | Upstream rows |
| --- | --- |
| `recipe.csv` (created during setup) | All four PROD002 rows from the [contest bill of materials](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/BOM.csv) |
| `forecast.csv` (created during setup) | The December 15 PROD002 row for LOC-WARE-001 from the [contest demand plan](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/demandPlan.csv) |

The upstream [product catalog](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/products.csv) provides the basket name. Quantities use the packaged product as the unit. One basket uses two 12-count candy-cane packs, one pack of bark, one pack of cocoa, and one basket and wrap set. The [inventory snapshot](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/productInventory.csv) supplies each lot's quantity, expiration, and warehouse. See the [contest data license](../LICENSE).
