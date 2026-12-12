# Practice inspection map

The two lot IDs come from CrunchCo's [December 11 inventory](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/productInventory.csv). The product names match the [product data](https://github.com/isc-chlangle/sc-developer-contest-setup/blob/90f15b90705043aab2cd79092db925acc3604a62/dataset/products.csv). Aisle A3 and bins B01 and B02 are illustrative locations invented for this practice inspection. The contest data does not identify actual bins or observed damage.

The live inspection looks up each mapped lot and its product in SCO and records the shift's decision against the native humidity issue and the lot ID. A new issue has its own sheet. Each lot starts pending until someone records **Can ship** or **Hold**. An outdoor humidity observation alone cannot clear or condemn a lot.

## Indoor crew reports

[crew-reports.json](crew-reports.json) contains two original, **synthetic** reports for the same Monday shift, the same humidity inspection and the same B02 peppermint bark lot. The stock count of 1,530 individual 8 oz packs, lot ID and January 27 expiry come from the December 11 contest inventory. The times, location within the warehouse, packaging observations, affected quantity and clearance are fictional. The reports are separate from the [archived outdoor weather](../weather/README.md). They do not describe real damage at the weather station or warehouse.

| Crew report | Inside B02 | Sam’s decision |
| --- | --- | --- |
| December 14, 6:45 a.m. EST | Wet outer carton. The crew has yet to examine any individual packs. The damaged quantity is unknown. | Hold all 1,530 until the count is complete. |
| December 14, 7:30 a.m. EST | The crew examined all 1,530 packs, set one with a broken seal aside, and explicitly cleared the remaining 1,529. | Hold one. The other 1,529 may be picked if they also meet the order’s ordinary stock and shelf-life rules. |

### Fields and units

| Field | Meaning |
| --- | --- |
| `reportId` | Stable identifier for the report. `precaution` precedes `counted`. |
| `lotId`, `aisle`, `bin` | Inventory lot and its practice location. The running warehouse assigns the reports to its own native issue ID. |
| `inspectedAt` | Time of the fictional indoor report, with its UTC offset. Separate from the time Sam records a decision in IRIS. |
| `finding`, `source` | What the crew observed, and an explicit synthetic-source label. |
| `examinedUnits` | Number of individual 8 oz peppermint bark packs examined. One unit is one pack, regardless of how many cartons were present. |
| `affectedUnits` | Number confirmed damaged. A JSON `null` means the count was unknown. |
| `remainderCleared` | Whether the crew explicitly checked and released all remaining individual packs. |
| `heldUnits` | Number to retain from this report for this lot. The second report supersedes the first report’s quantity for the same inspection. Other inspections’ holds still apply. |

The physical stock count remains 1,530 in both cases. Inspecting the effect on pick tickets creates no receipt or shipment. A store drops off this inspection’s call list only when the recalculated dated order can ship again or no longer has a new shortage attributable to this hold.

### Provenance and reuse

The upstream inventory identifiers and quantities retain the terms in the [contest data license](../LICENSE). The project’s original synthetic crew observations and practice map are covered by the [application’s MIT license](../../LICENSE).
