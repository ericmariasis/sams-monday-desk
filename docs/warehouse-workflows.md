# More to try on Sam’s desk

[Return to the README and local setup](../README.md#run-locally-with-iris)

## Check a packing promise

Use a fresh full desk started with `python -B start_warehouse.py` for this comparison. In **Shipping plan**, leave **Include backlog** selected. With no extra packs, Friday’s plan covers 92 of 200 orders. Check **Show Dec 14–20 only**. Earlier orders keep their stock. Sam can cover 37 of the 77 orders on screen.

Find **Hearthside Gifts**, December 16, order ending **71a3**. It needs one more candy cane pack. Switch to **Week only**. The same ticket is covered because earlier orders no longer compete for that stock. The worksheet covers 59 of 77. Select **Check this order with the backlog** before answering the store. For the current practice shift, use **Find a store ticket** and check dispatch separately.

**At receiving**, the selected scope changes how the queue ranks each truck. Saving a receipt affects the whole warehouse. If a date moves the forecast past the December 17 pickup, review how many trucks would move and whether Golden Oven’s two dates can still be compared. A date after December 28 moves every pending truck beyond the planning period. The preview leaves the receipt unsaved. Choose **Go back and edit** to keep the draft, or confirm only after checking the delivery date.

To repeat the browser check on a fresh, disposable installation, run `node verify_monday_decisions.cjs <local-desk-URL> <evidence-folder>` with Playwright and Chromium installed. This test records partial deliveries, a December 21 receipt and an intentionally late receipt. End that practice shift afterward.

## Compare Golden Oven’s truck dates

Start a fresh full desk with `python -B start_warehouse.py`. On Sam’s Monday desk, open **Compare Golden Oven’s truck dates**, beside the peppermint-bark supplier calls. Choose December 17 or 18, predict a supplier, then select **Check my call**. Select a shipment to compare its orders, or choose **Move Golden Oven from December 17 to 18** and open a dated ticket. The forecast uses current IRIS stock, receipts, inspection holds and saved promises. Sam can compare both offers before recording a delivery.

For a call about an existing shipment, use its estimated arrival in the December 11 snapshot. Cocoa Ridge leads the shipments already expected. Prairie Crunch leads the two expected December 12. For historic performance, compare each recorded delivery with its supplier commitment. [Check the two supplier calls](../README.md#check-the-two-supplier-calls).

## Follow the inspection to Hilltop

On the full desk, each A3 lot shows its decision for this inspection and the number of packs the warehouse can pick. Another inspection can still hold stock from the same bin. Read the contributing issue IDs beside the lot before promising it to a store. If another operator saves first, the desk shows the decision that was saved so you can review it before making another change.

Open the warehouse address printed by the launcher. Under **Inspect aisle A3**, choose **Open inspection and shift handoff**. Aisle A3 has two peppermint-bark lots. B01 expires January 9. B02 expires January 27. After checking the packaging, choose **Can ship** or **Hold** beside the full lot number. To take the next shift, open the same running warehouse address in a fresh browser profile. Open the handoff and match each saved decision to its bin and lot number. The pick on the opening screen reflects any holds. The offline replay stores practice decisions in the same browser only.

For the film’s starting point, run the launcher with `--reader-review`. Open **How much of this lot should Sam hold?**. Record the number supported by the first report. Open Hilltop General Store’s December 19 ticket and read **Current ticket**. After reading the crew count, make a prediction, record the new quantity and open the same ticket again. The order number ends in **b3079987**. Changing availability never dispatches the order.

## Save Main Street

Open the [rescue film and challenge](../demo/Save-Main-Street.html). Cocoa Ridge’s signed receipt shows 84 packs with a January 11 expiry and four with a January 12 expiry. Choose **Try this rescue**, compare Golden Oven’s labels and check the affected pick tickets. The practice case follows Main Street’s order through receiving, dispatch and two signatures. Cocoa Ridge’s original receipt remains on file throughout.

## Open the SCO Workbench dashboard

**From a judge invitation**, open a store’s dispatch record and choose **Open warehouse dashboard** for the read-only gauges in that warehouse. Follow the outdoor humidity gauge’s **Open A3 inspection** link to see the saved B02 decision and crew records for the same shift.

Use the **SCO Workbench** address printed alongside the warehouse desk. Its three gauges show the share of expiring stock, supplier on-time delivery and the latest recorded outdoor humidity. In the contest replay the rounded readings are **53%**, **60%** and **89%**. The [dashboard definition](../analytics/warehouse-dashboard.json) is included.

On the outdoor humidity gauge, choose **Open A3 inspection**. Read the crew’s observations and the saved decision for bin B02, then choose **View Hilltop’s December 19 pick ticket** beside its lot number. With the whole lot on hold, the current ticket is one peppermint bark short. After Sam records the counted release on the warehouse desk, follow the same dashboard link again. The ready ticket shows one B02 pack expiring January 27, with 39 days left against the 22-day minimum. Both dashboard views are read-only.

To trace the weather episode that opened the inspection, choose **Data Integration**, then **KCXY outdoor humidity**. The [station archive and class descriptions](../data/weather/README.md) explain the file service, field mapping and native process.

## REST endpoints

Append these read-only paths to the warehouse address, replacing its trailing `/warehouse`. The port changes each time the launcher starts.

| Question | Path |
| --- | --- |
| Which bark lot qualifies on December 14? | `/csp/holiday/items/PART002/next-lot?shipDate=2026-12-14` |
| How many Peppermint Lovers Baskets can be packed for the forecast? | `/csp/holiday/baskets/PROD002/capacity` |
| Which bark shipments have no recorded arrival, and when were they expected? | `/csp/holiday/items/PART002/incoming-stock` |
| Which suppliers had late deliveries? | `/csp/holiday/suppliers/on-time` |
| Which supplier call covers the most orders on each of Golden Oven’s two proposed dates? | `/csp/holiday/receiving/call-comparison` |
| What triggered the latest humidity inspection? | `/csp/holiday/warehouse/humidity` |

The inspection sheet at `/csp/holiday/warehouse/inspections/{issueUid}/lots` returns the decision for each assigned lot, its revision, and the held and available quantities across all inspections. To save a lot decision, include the revision you read in the JSON body, for example `{"lotId":"…","decision":"hold","revision":0}`, and the existing `X-Holiday-Inspection: 1` header. A competing edit returns HTTP 409 with the current sheet. Review that decision before saving again. Replaying the same accepted change immediately is safe. After the crew documents a damaged pack, an ordinary **Can ship** decision cannot clear that pack. It stays held pending disposition. The app does not record a disposition yet, so a resolution note, closing the inspection, reopening it or restarting the warehouse leaves the pack held. Closing the inspection also stops further decisions on its lots.

On upgrade, the full-desk installer and the IPM shift opener check every B02 **Can ship** decision that followed a crew count. This covers older blanket clearances and RC29 releases saved after a resolution field was written. If the lot still has the stock quantity the crew examined, the warehouse restores the documented counted hold, whether the inspection is open or closed. The crew reports are kept, and running the upgrade again changes nothing. If the count and stock differ, the sheet flags that lot for supervisor review and holds its current balance. Other warehouse work can continue.

For repeatable checks in their own temporary databases, run `python -B verify_counted_hold.py` for the two crew reports and tickets, or `python -B verify_rest.py --workbench` for the broader warehouse and all three gauges. To check that the counted broken-seal pack stays out of picks, run `python -B verify_broken_seal.py`. It saves the crew count, then writes a resolution note, closes, reopens and restarts the inspection. It records an RC29-style **Can ship** release, upgrades twice and finally holds the whole lot. After each step the A3 sheet, crew record, next-lot picker, recovery board, basket and IRIS must agree on 1,530 physical, 1 held and 1,529 available, and 1,530 held with the next-lot lookup answering HTTP 404 `no_eligible_lot` after the whole-lot Hold. Add `--legacy-module <RC29 inspection_iris.py>` to make the release through RC29's own HTTP path. Any other status, service error or lost connection fails the check.

With Node.js and Playwright Chromium available, run `python -B verify_inspection_stock.py` to exercise two independent shifts against a fresh full desk. The check opens the read-only A3 inspection through Workbench, compares the lots with the dated pick tickets, and saves its browser and IRIS evidence in `output/inspection-stock/`.
