# Sam’s Monday Desk

**TL;DR** · Hilltop is one peppermint bark pack short. Can Sam save the order without leaving another store short? Check the wet carton, save the count in IRIS and find out who needs a call.

**[Try the live warehouse](https://samdesk.careercodepro.com/)** · Choose **Try it**. Compare two lots, predict Hilltop’s pick and check dispatch before you promise shipment. No sign-in or installation.

**[Take the 30-second Golden Oven challenge](https://ericmariasis.github.io/sams-monday-desk/media/Golden-Oven-30s.mp4)** · Would you turn down an extra pack of candy canes? [Try the offers yourself](https://ericmariasis.github.io/sams-monday-desk/v1.0.8/demo/Golden-Oven.html) before watching if you want to decide first. The recorded IRIS forecast starts with 12 versus 13 and works even when both shifts are busy.

**[Watch the three-minute walkthrough](https://ericmariasis.github.io/sams-monday-desk/v1.0.8/demo/Sams-Monday.html)** · English captions · [Play on phone](https://ericmariasis.github.io/sams-monday-desk/v1.0.8/demo/Sams-Monday-phone.mp4) · [Read the transcript](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/demo/Sams-Monday-transcript.md)

[Download the v1.0.8 ZIP](https://github.com/ericmariasis/sams-monday-desk/releases/download/v1.0.8/Sams-Monday-Desk.zip) · [Install with Docker](https://github.com/ericmariasis/sams-monday-desk#get-the-project) · [See the bonus evidence](https://github.com/ericmariasis/sams-monday-desk#technology-bonus-table)

**Returning to your shift?** Reopen the desk in the same browser. Two 30-minute shifts are available at a time through December 27, 2026 (Eastern). Choose **Full desk** for the other decisions.

**Checking the forecast?** [Verify the Golden Oven picks](https://github.com/ericmariasis/sams-monday-desk#verify-the-golden-oven-picks) with `python -B verify_evergreen_offer.py` after setup. [See startup times and recovery steps](https://github.com/ericmariasis/sams-monday-desk#run-locally-with-iris) for the desk and Workbench.

**A store on the phone?** Choose **Find a store ticket** on the desk or in **Shipping plan**. Enter the store and ship date. Match the basket, quantity and last eight characters of the order ID. Open **Check dispatch record** before confirming a shipment.

![Sam’s Monday desk before the count. With Friday’s backlog still waiting, 82 of 200 orders are ready across ten stores. The crew needs to inspect aisle A3.](https://raw.githubusercontent.com/ericmariasis/sams-monday-desk/v1.0.8/docs/evidence/incoming-desk.png)

## Get the project

[Download the v1.0.8 ZIP](https://github.com/ericmariasis/sams-monday-desk/releases/download/v1.0.8/Sams-Monday-Desk.zip). Extract the ZIP to a writable folder. Start Docker with Linux containers. With Python 3.10 or newer, run this command from the folder containing `start_warehouse.py`. First setup needs internet access.

```powershell
python -B start_warehouse.py --reader-review
```

Open the **Warehouse desk** address as soon as it appears. Leave the terminal open while SCO Workbench builds. This practice shift starts with B01 cleared and B02 on hold. [Setup, timings and recovery](https://github.com/ericmariasis/sams-monday-desk#run-locally-with-iris)

**For a guided start**, choose **Open Hilltop’s wet carton in B02** on that desk. Select B01 or B02 to compare the labels against Hilltop’s ship date. Follow the crew reports. After the count, open the dated ticket and check dispatch before promising shipment. Use **Full desk** to return to the other decisions.

**To start from the full desk instead**, follow the call list through the inspection.

1. Under **Inspect aisle A3**, choose **Open inspection and shift handoff**. Open **Stores to call** and select **View pick ticket** for Hilltop General Store on December 19. What is missing?
2. Choose **How much of this lot should Sam hold?** Read the first report and save the precautionary hold. Read the indoor count, make your prediction and save the counted hold.
3. Select **Recheck for Monday**. Compare the B02 count with the whole lot held. Open the gained orders and find Hilltop. Which order loses a pack, and which earlier tickets explain why?

**Handing over the shift** · If Friday’s backlog is still waiting, use Monday’s total and call list. The Friday comparison applies the same stock count to an earlier shipping date. Match the last eight characters of the lot on the crew report and pick ticket.

The outdoor station recorded the weather in November. The indoor crew reports follow the December 14 practice shift. IRIS records the actual time you saved each decision, which can fall on a different date.

<details>
<summary>Check the count and the call</summary>

One of 1,530 packs has a broken seal. Leave it on hold and clear the other 1,529. Hilltop can pick the January 27 B02 lot. Its 39 days on December 19 clear the 22-day minimum. Ready to pick tells Sam what can be packed. Check dispatch before confirming shipment.

**Why are there two totals?** Use **91 ready** for Monday. The 92 ready in Friday’s comparison is what the same count would allow if the backlog could still ship on December 11. On December 14 some lots have too little shelf life. Earlier orders take replacement stock, leaving one more order short. The commitments, receipts and priority rules stay the same.

| Earliest dispatch | All B02 held | After the count | Newly ready | No longer ready |
| --- | ---: | ---: | ---: | ---: |
| Monday, December 14 | 82 | 91 | 10 | 1 |
| Friday, December 11 | 82 | 92 | 10 | 0 |

After the count, 22 tickets need a shelf-life recheck. They are part of the 54 tickets that change picks between those dates. For example, a January 2 bark lot has 22 days left on Friday and just 19 on Monday. The January 9 replacement has 26.

**Call Evergreen Grocers about December 27.** On Monday, releasing the dry B02 packs lets nine earlier orders use 19 more eligible gingerbread packs than when all of B02 was held. That leaves two when Evergreen’s tray needs three. Check ticket `78b20833` and expand the nine earlier orders. The December 25 ticket `7f837de8` is ready. [See the saved-count comparison](docs/evidence/evergreen-recheck.png)

</details>

**Next case** · [Compare Golden Oven’s truck dates](https://github.com/ericmariasis/sams-monday-desk#compare-golden-ovens-truck-dates) on a separate fresh desk. Evergreen can fill 11 of 19 orders either way. See which four tickets change.

**Without Docker** · Watch the three-minute narrated film above or open [Golden Oven’s early delivery](https://ericmariasis.github.io/sams-monday-desk/v1.0.8/demo/Golden-Oven.html) in your browser. For the other browser replays, run `python -B prepare_replay.py` with Python 3.10+ and internet access, then open `demo/Corner-Pantry-walkthrough.html` or `demo/Save-Main-Street.html`.

[Four warehouse tasks](https://github.com/ericmariasis/sams-monday-desk#four-warehouse-tasks) · [Technology bonus evidence](https://github.com/ericmariasis/sams-monday-desk#technology-bonus-table) · [Separate Hilltop shift with Docker Compose](https://github.com/ericmariasis/sams-monday-desk#start-with-hilltop)

## Compare Golden Oven’s truck dates

Use a fresh full desk without the incoming shift’s B02 hold. Golden Oven can unload on December 17 or December 18. Sam has one call to make. With the later truck, whom would you call, and what changes for a store?

1. Extract the complete project ZIP or clone the repository. Start Docker in Linux container mode. With Python 3.10 or newer, run the following command from the folder containing `start_warehouse.py`. The first setup needs internet access for the contest data and images.

   ```powershell
   python -B start_warehouse.py
   ```

2. Keep the terminal open. As soon as it prints **Warehouse desk**, open the address on that line. On **Sam’s Monday desk**, choose **Compare Golden Oven’s truck dates**.
3. Select **December 18**, read the competing offers, and choose your prediction. Select **Check my call** to compare your choice with the orders IRIS says each truck can fill.
4. Find **Evergreen Grocers**. The ready count stays the same. Which ship date should Sam call about? Pick a date and open each of the four order numbers to check your answer. Use **Back to Evergreen** to return to the table.
5. Open **Review Evergreen call sheet**. **Print Evergreen call sheet** asks IRIS to check stock, incoming shipments, receipts and saved promises again. If anything changed, use **Refresh the truck comparison** and review the dated orders. Use the page button for the one-page handoff.
6. Expand **Why are there more cookies for Christmas?** Follow the packs that move to other orders when the truck arrives a day later.
7. Select **Open a changed store ticket**. Read the store name and ship date, then compare the two outcomes. Can the crew pick that order under each arrival date? If a pack is missing, which one and how many?

<details>
<summary>Check your answer</summary>

Sam is choosing which supplier to call under each of Golden Oven’s two possible truck dates. On a fresh full desk:

- **December 17:** Golden Oven is the best call. It covers **156 of 200 orders**. The best alternative covers 155.
- **December 18:** no single call wins. **Six shipments across three suppliers tie at 155 of 200**: two Harvest Hollow shipments, three Cocoa Ridge shipments and one Prairie Crunch shipment. Picking any of those suppliers, or **Several suppliers tie**, matches the desk.

**Evergreen needs a call about December 17.** Orders ending in `adbe` and `1a39` lose their candy cane packs. Two December 25 orders gain cookies and become ready. Evergreen still has **11 of 19** ready, but different customers are waiting. Across all stores, the later Golden Oven truck covers **152** orders instead of **156**. These are forecasts. Checking a call leaves stock and supplier promises unchanged.

These are separate from the two calls about shipments that are already on the way, in [Check the two supplier calls](https://github.com/ericmariasis/sams-monday-desk#check-the-two-supplier-calls): Cocoa Ridge about bark already past its estimated arrival, and Prairie Crunch about the December 12 trucks.

</details>

The desk compares plans using the recorded stock. The same terminal prints the **SCO Workbench** address when the gauges are ready. Press **Enter** at the ready prompt when you finish. See [full desk setup](https://github.com/ericmariasis/sams-monday-desk#run-locally-with-iris) for startup and recovery details.

### What if Golden Oven can send part of the load early?

[Open the recorded Golden Oven exercise](https://ericmariasis.github.io/sams-monday-desk/v1.0.8/demo/Golden-Oven.html) in a browser. No setup is needed. Protect Evergreen’s two December 17 orders and try to add Lakeview without losing a single order covered by the original offer. When Golden Oven calls back with an extra pack, decide whether to accept. Check the affected tickets before you answer.

### Verify the Golden Oven picks

Open a terminal in the extracted folder with Python 3.10 or newer. Run the first command once with internet access if setup has not already prepared the pinned data.

```powershell
python -B contest_fixtures.py
python -B verify_evergreen_offer.py
```

Look for **431 splits**, **200 orders per split** and **16 handoff rows**. The check recomputes the picks with one damaged B02 pack held. It checks the supplier request and the seven shortages, quantities and minimum expiry dates in the one-page PDF. This is a forecast. It records no agreement, receipt or shipment.

[Run the release checks](docs/release-checks.md) to verify the shelf-life cutoff, Monday’s store handoff and all 431 offers against the pinned contest data. Run `python -B check_release.py` from the extracted folder. [See the automated checks](https://github.com/ericmariasis/sams-monday-desk/actions/workflows/release.yml).

## Start with Hilltop

This shorter Compose exercise has its own database and a guided pack choice. It applies the crew count to Friday’s December 11 shipping plan. To check the backlog on Monday, December 14 and see all three gauges, use the [incoming shift](https://github.com/ericmariasis/sams-monday-desk#get-the-project).

**Joining by invitation?** Open the invitation in your browser. Choose **Find a store ticket** before the crew count and follow steps 3–6 below. Your practice shift is separate from other invitees. After choosing a pack for Hilltop, look for **Pack choice saved in IRIS** and **View saved B02 decision**. The installation steps are for running a local copy.

1. Download and extract the complete repository ZIP, or clone the repository. Open a terminal in the folder containing `compose.yaml`. You’ll need Docker running in Linux container mode and a version of Docker Compose that supports `--wait`. On first install, the container needs HTTPS access to download the organizer’s pinned dataset from GitHub, even if the Docker image is cached. No host Python installation or API key is needed for this exercise.
2. Start the warehouse.

   ```powershell
   docker compose up -d --wait
   ```

   **Earlier Compose timings.** On an Ubuntu VM with 2 CPUs, 4 GiB of RAM and an empty Docker image cache, Hilltop’s ticket opened **6 min 54 sec** after the command above. Docker spent 4 min 34 sec downloading and unpacking the image. Once the container started, the warehouse took 2 min 11 sec to report healthy. Another cold run took 8 min 42 sec to open the ticket, including 6 min 57 sec for the image. Your network and disk speed will affect the wait.

   If Docker reports **all predefined address pools have been fully subnetted** before it creates the warehouse, run `python -B start_hilltop_network.py` from the same folder. With Python 3.10 or newer, this selects an unused Docker subnet for a new practice project. Keep the generated `compose.override.yaml` in this folder. Compose reuses that network when the warehouse reopens. Other projects and Docker settings stay unchanged.

   **If startup fails**, run this in the same folder to see the last 80 lines of the warehouse log.

   ```powershell
   docker compose logs --tail=80 warehouse
   ```

   If the image download failed before the container was created, the warehouse log will be empty. Check the error from the launch command above.

3. When Compose reports healthy, open [Hilltop’s local pick ticket](http://127.0.0.1:8765/). If you joined by invitation, stay in your browser tab. Choose **Find a store ticket**. Search for **Riverbend Pharmacy** with ship date **December 20, 2026**. Open **1 × Chocolate Deluxe Basket** (order ending `a23e`). Can Sam pack it? Has it left? Compare **What to tell the store** with the packing and dispatch evidence. Open **Check the dispatch record** for that order.
4. Choose **Back to dated store ticket**, then **Review the wet carton in B02**. On Hilltop’s shift, read the crew report and record the precautionary hold. After the crew counts the packs, make your prediction and save how many must stay on hold.
5. Before choosing a label for Hilltop, use **Find a store ticket** again. Reopen Riverbend’s same order. Which lot can Sam pick, and how many days will it have left on December 20? Check the dispatch record again. Only a recorded departure can confirm shipment here. To review the shift, follow **Open warehouse dashboard** and **Open A3 inspection** beside the outdoor humidity gauge.
6. Return to the B02 inspection shift and choose between the January 9 and January 27 labels. Open **See dated pick ticket** to compare the date calculation with the assignment. After **Pack choice saved in IRIS** appears, choose **View saved B02 decision**. Check the two crew reports and expand **IRIS inspection ID**. The practice shift uses December 14. IRIS also records the actual time you saved each report.
7. In **Who changed the hold?**, select **Packs held** and **Report applied**. In Compose, the desk label identifies a practice browser. On a private invitation, it follows the saved inspection. Open the affected orders and check Riverbend’s ticket. [See the field history and two-desk example](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/docs/evidence/b02-history.md).
8. From the dashboard in this shift, select **Compare promises and estimates** beside the supplier gauge. Does the same supplier lead on both measures? Expand the split delivery to trace the November 27 promise to the last receipt.

All tabs share one practice warehouse on this computer. Use `docker compose stop` to pause it and `docker compose start --wait` to reopen the saved shift in the same folder. If your Compose version lacks that option, use `docker compose start warehouse` and wait for `docker compose ps` to show healthy. Use `docker compose down --volumes` when you want to discard the case. If port 8765 is busy, set `$env:HILLTOP_PORT = '8766'` in PowerShell before launching and open `http://127.0.0.1:8766/`.

If you host private invitations or have an existing practice shift, see [preserving saved shifts during an upgrade](hosting/README.md).

## Four warehouse tasks

The full desk uses InterSystems IRIS for Supply Chain Orchestrator (SCO). The overview covers all stores through December 28. In **Recheck for Monday**, expand **Compare all stores and shortages** to see each store’s ready count and the items missing across the warehouse. A single order can lack more than one item.

| Sam’s question | Where to look on the full desk | A result to check |
| --- | --- | --- |
| Who should I call? | Start with **Check weekend receipts** on Monday. The two comparisons below use the Friday snapshot. [Check the two supplier calls](https://github.com/ericmariasis/sams-monday-desk#check-the-two-supplier-calls). | To trace a shipment already expected by December 11, call **Cocoa Ridge** (700 units). To confirm the December 12 trucks, call **Prairie Crunch** (340 units) before Harvest Hollow (280). |
| Which lot should I pack? | [Look up peppermint bark for three ship dates](https://github.com/ericmariasis/sams-monday-desk#look-up-a-peppermint-bark-lot) on the running full desk. | Corner Pantry can take the January 9 lot on December 14. It has 26 days left and the order needs at least 22. |
| Where should I inspect? | Under **Inspect aisle A3**, choose **Open inspection and shift handoff**. Check the packaging in B01 and B02. Mark **Can ship** or **Hold** beside each lot number. When a hold changes Corner Pantry’s pick, the confirmation gives the new bin and expiry. | Open the same running desk in a fresh browser profile to check both saved decisions. The November weather prompted the inspection. The December crew reports determine which stock to release. [Weather, inspection and save times](https://github.com/ericmariasis/sams-monday-desk#when-did-the-weather-inspection-and-save-happen) |
| What needs attention across the warehouse? | Open the printed [SCO Workbench dashboard](docs/warehouse-workflows.md#open-the-sco-workbench-dashboard). Choose **Open A3 inspection** to read the indoor crew reports. | The three gauges show 53% of inventory units expiring within the window, 60% supplier on-time delivery and 89% outdoor humidity. [When was the humidity measured?](https://github.com/ericmariasis/sams-monday-desk#when-did-the-weather-inspection-and-save-happen) |

## Check the two supplier calls

**On Monday, December 14, check the dock log first.** Open **Check weekend receipts**. Enter the total received from each December 12 truck, including units already saved in the receiving queue. Use **None** for a confirmed zero. Leave the field blank if you don't know. Sam sees a range until the missing quantity is known.

Try the following on a fresh desk with Friday’s older shipments still open. Set Prairie Crunch to zero, then change Harvest Hollow's quantity.

| Monday scenario | First call by unconfirmed units |
| --- | --- |
| Neither Saturday load arrived | Harvest Hollow leads with 610 + 280 = **890** of 2,860 units. |
| Harvest delivered 100 | Harvest Hollow still owes 610 + 180 = **790** units. |
| Harvest delivered 190 | Harvest Hollow and Cocoa Ridge tie at **700** units each. |
| Harvest delivered 191 | Cocoa Ridge leads with **700** units. Harvest has 610 + 89 = **699** left. |
| Harvest Hollow’s 280 arrived in full | Cocoa Ridge leads with **700** of 2,580 units. Harvest has 610 left. |

This forecast never posts inventory or confirms a departure. **Refresh saved receipts** checks practice lots dated through December 14. The Power BI report and film use Friday’s cutoff. See [how to check a packing promise and correct a date before saving](docs/warehouse-workflows.md#check-a-packing-promise).

### Friday’s two calls

The December 11, 2026 snapshot shows ten inbound peppermint-bark lines with blank arrival records at CrunchCo. Start with what Sam needs to know.

| Sam’s call | What the shipment lines show |
| --- | --- |
| **“We expected this bark already. Where are the shipments?”** | Eight lines totaling **2,240 units** are past their estimated arrival. **Cocoa Ridge** accounts for **700**, the largest share. Its 370 units were expected December 8 and another 330 on December 10. Ask about both loads. |
| **“Will tomorrow’s truck arrive as planned?”** | Two lines totaling **620 units** are expected **December 12**. Call **Prairie Crunch** first about its **340** units, then Harvest Hollow about **280**. Prairie was on time for **57.3%** of its scored receipts, compared with **61.8%** for Harvest. |

Across all ten lines, **Harvest Hollow** has the most units awaiting a recorded arrival (**890 of 2,860**), with 610 past estimate and 280 expected December 12. An empty arrival field tells Sam what to confirm. The historical on-time rate compares a completed delivery with the supplier’s **committed delivery date**. [Power BI supplier report](analytics/supplier-calls/README.md) · [Shipment data and fields](data/incoming/README.md)

To check the ten lines in your own IRIS warehouse, replace `/warehouse` in the printed full-desk address with `/csp/holiday/items/PART002/incoming-stock`. Match each shipment’s estimated arrival, supplier and quantity to Sam’s call.

## Look up a peppermint bark lot

Open [Peppermint bark lot lookups](docs/bark-lot-lookups.html) from the extracted folder in a browser. All three live links are on this one page. The table shows a fresh desk without inspection holds. On the incoming shift, B02 is unavailable until the crew clears packs. Paste the full **Warehouse desk** address printed by `start_warehouse.py`, including its port and `/warehouse`. Select **Show lookup links**, then open any of the three links to read the live IRIS response. Each looks up item `PART002` (8 oz peppermint bark). IRIS selects the earliest expiry with at least 22 days left on the ship date and reports how many packs are available from that lot.

| Lookup | Ship date in 2026 | First eligible expiry in 2027 | Days left | Packs available on a fresh full desk |
| --- | --- | --- | ---: | ---: |
| **Item alone** (omit `shipDate`) | December 11, the contest snapshot date | January 2 | 22 | 1,560 |
| **Corner Pantry** | December 14 | January 9 | 26 | 880 |
| **Hilltop** | December 19 | January 27 | 39 | 1,530 |

You can also open the responses directly in your browser. In the printed desk address, replace `/warehouse` with `/csp/holiday/items/PART002/next-lot` for the item alone. Append `?shipDate=2026-12-14` for Corner Pantry or `?shipDate=2026-12-19` for Hilltop.

To check the count on the incoming shift, open **Inspect aisle A3** on the same running full desk whose address you pasted into the lookup helper. On a desk with no prior decisions, first mark B01 **Can ship** and B02 **Hold**. Save the precautionary hold and the crew’s final count there, then reopen Hilltop’s lookup. The January 27 lot still has 1,530 packs on hand. One pack has a broken seal and stays on hold, so the lookup returns **1,529** available. The separate Hilltop Compose exercise saves decisions in its own database. [REST endpoints](docs/warehouse-workflows.md#rest-endpoints) · [Verified Hilltop ticket](docs/evidence/ipm-hilltop.md)

## Technology bonus table

| Bonus Title | Proof | Added |
| --- | --- | --- |
| Build Your Own Dataset | I linked [two original synthetic crew reports](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/data/inspection/crew-reports.json) to [one contest inventory lot](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/data/inspection/README.md#indoor-crew-reports). IRIS [saves and reads them](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/ipm/registry/python/crunchco_hilltop_v1/inspection_iris.py#L127-L152) in the new [InspectionReportEvent table](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/ipm/registry/src/cls/Holiday/InspectionReportEvent.cls#L1-L14). Releasing 1,529 packs [changes which orders can be picked](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/ipm/registry/python/crunchco_hilltop_v1/runtime.py#L166-L192). | + |
| Business Intelligence Visualization | [Compare Cocoa Ridge’s past estimates with the December 12 trucks in Power BI](analytics/supplier-calls/README.md). Trace a supplier’s historical on-time rate to a dated receipt. | + |
| Embedded Python | In IRIS, [`EvaluateMainStreet`](src/Holiday/LotAPI.cls#L70-L74) runs as Embedded Python. It calls [`receiving_iris.main_street`](receiving_iris.py#L87-L104) to read stock and shipments, then [`challenge_report`](main_street_challenge.py#L87-L100) checks whether the replacement pack recovers Main Street’s order. | + |
| Docker Container Usage | The [Compose configuration](compose.yaml) starts the contest SCO image. [Start with Hilltop](https://github.com/ericmariasis/sams-monday-desk#start-with-hilltop) gives the launch command and shows how to check the store’s ticket after the crew counts the wet carton. | + |
| Find a Bug in Supply Chain Orchestrator | [SCO #51](https://github.com/intersystems-community/sco-bug-reports/issues/51) · Updating a shipment with no lines requires an empty `lineItems` array. [SCO #60](https://github.com/intersystems-community/sco-bug-reports/issues/60) · Looking up one shipment returns an object where the API specification promises an array. Both reports include steps to reproduce. | + |
| IPM Package Deployment | [Install the Hilltop component](docs/evidence/ipm-registry.md) in a fresh SCO `SC` namespace. Save the B02 count and pick, then reopen the ticket. This guided exercise uses Friday’s shipping plan (82 → 92 ready). The full desk also checks Monday’s backlog (82 → 91). | + |
| Online Demo | [Open Sam’s live warehouse](https://samdesk.careercodepro.com/) without a sign-in. Save the B02 count, then follow the 89% gauge in **Open warehouse dashboard** to A3 and Hilltop’s pick ticket. The Power BI report runs separately in Power BI Desktop. | + |
| Implement an InterSystems Community Idea | I adapted [DPI-I-978](https://ideas.intersystems.com/ideas/DPI-I-978) to three B02 fields in SCO. [Compare two practice desks](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/docs/evidence/b02-history.md) by browser label, IRIS save time and crew finding. [Inspect the old and new values](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/ipm/registry/python/crunchco_hilltop_v1/audit.py#L6-L53) for packs held, packs available and report applied, then open Riverbend’s ticket. | + |
| Complete the Survey | [Participation recorded December 12, 2026](docs/evidence/survey.md) | + |
| First Article on Developer Community | [Which supplier should I call first?](https://community.intersystems.com/post/which-supplier-should-i-call-first-measuring-time-delivery-intersystems-supply-chain) Compare the two December 12 bark shipments and trace a split delivery in Power BI and IRIS. | + |
| Second Article on Developer Community | [What a wet carton means for Hilltop’s pick ticket](https://community.intersystems.com/post/what-wet-carton-means-hilltop%E2%80%99s-pick-ticket-intersystems-iris) Predict the outcome, then open the B02 handoff to see which orders became ready and check dispatch. | + |
| Video | [Watch Sam’s Monday at CrunchCo with English captions](https://ericmariasis.github.io/sams-monday-desk/v1.0.8/demo/Sams-Monday.html) · [Play on phone](https://ericmariasis.github.io/sams-monday-desk/v1.0.8/demo/Sams-Monday-phone.mp4) (3 min, narrated). Follow the supplier call, Corner Pantry’s lot pick, and the wet-carton count that gets Hilltop ready to ship. To play from a downloaded ZIP, extract it and open `demo/Sams-Monday.html`. | + |

## Run locally with IRIS

For the **full desk and Workbench**, use Docker with Linux containers and Python 3.10 or newer. On first install, allow HTTPS access to GitHub for the contest dataset and Workbench source, as well as the Docker image registries. The project uses the SCO Community Edition image `containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3`.

**One ZIP is enough.** This release builds Workbench from upstream revision `552b3cc1b62d53aa243974c37907c635479b2d9f`. The full desk and the shorter Hilltop Compose exercise start separate warehouses. Their saved shifts are independent.

For the first visit, follow [the incoming shift](https://github.com/ericmariasis/sams-monday-desk#get-the-project). For the **separate Golden Oven forecast**, run the following command from the writable project folder.

```powershell
python -B start_warehouse.py
```

Use the command above on a fresh desk for the Evergreen comparison. The incoming shift starts with different stock on hold, so its forecast differs.

For a separate run of the incoming inspection shift with the outgoing crew’s B01 release and B02 hold already saved, use `python -B start_warehouse.py --reader-review`.

**How long should I allow?** In a v1.0.8 test with two CPU cores, 4 GiB of RAM and an empty Docker cache, Hilltop opened in **8m 51s**, the supplier forecast in **8m 58s** and all three gauges in **17m 49s**. The clock started at the README command and included downloads. Download speed and other work on the host affect setup time.

At the desk, open **Stores to call** once. If IRIS is busy reading the inspection, leave the list open while it retries. When Hilltop appears, choose **View pick ticket** to see what the December 19 order still needs.

Open the **Warehouse desk** address as soon as the terminal prints it. You can use Hilltop and the supplier forecast while Workbench starts. Use the separate **SCO Workbench** address once it appears. Keep the terminal open during the review. When you’re finished, press **Enter** at the ready prompt to remove this practice session. If Workbench fails, the desk stays available. Type `retry` at the prompt to try Workbench again, or `stop` to close the session.

**If the terminal closed or the launcher stopped unexpectedly.** Keep Docker running and repeat the original command from the project folder. Use `python -B start_warehouse.py --reader-review` for the incoming shift or `python -B start_warehouse.py` for the truck forecast. Before it starts a new warehouse, it removes the containers and network that an earlier, exited launcher on this computer left behind, and prints one **Recovered an interrupted desk session** line for each. It recognizes them by the `org.crunchco.desk.*` labels it gives everything it creates. It leaves desks whose launcher is still running, other Docker projects, and unlabeled resources. To recover without starting a new desk, run `python -B start_warehouse.py --cleanup`. It reports any older unlabeled `holiday-rest-*` networks it left in place.

**If Docker reports that its address pools are full.** No extra step is needed. When Docker answers `all predefined address pools have been fully subnetted`, the launcher prints **Docker's default address pools are fully allocated** and creates this session's network on the first unused `/28` in the reserved `198.18.0.0/15` test range. It checks the subnets of every existing Docker network each time, so it never relies on a subnet from an earlier run. Docker's settings and other networks are unchanged.

For an independent check, run `python -B verify_rest.py --workbench`. It creates a fresh warehouse and exits after testing it. Look for **35 Peppermint Lovers Baskets for a forecast of 80** and the **53%, 60%, 89%** Workbench gauges. To refresh Power BI Desktop, set `WarehouseOrigin` to the full desk’s printed address with the trailing `/warehouse` removed.

## Where the contest data comes from

Setup downloads the [organizer’s December 11 snapshot](https://github.com/isc-chlangle/sc-developer-contest-setup/tree/90f15b90705043aab2cd79092db925acc3604a62/dataset) and checks each of the 16 input files against its [pinned SHA-256](data/contest-lock.json) before using it. A mismatch stops the load. Setup builds and verifies the 14 warehouse CSVs locally. The two indoor crew reports and the archived outdoor weather sample are shipped separately.

To repeat the data check without starting IRIS, run `python -B contest_fixtures.py`. The host keeps verified downloads in `.contest-cache/`; Compose keeps its own local installation. Offline browser replays are generated from the same verified records. Source CSVs and generated replay files do not belong in the release.

## Install Hilltop with IPM

On a fresh SCO practice instance with IPM in `SC` and a registry serving this version, run the following in the IRIS terminal.

```objectscript
zn "SC"
zpm "install crunchco-hilltop 1.0.3"
zpm "list"
write ##class(CrunchCo.Hilltop).PrepareData(),!
do ##class(CrunchCo.HilltopCheck).Show()
```

Look for version 1.0.3 and Hilltop’s one-pack shortage with 82 of 200 orders ready. [Save the crew count and verify the reopened ticket](docs/evidence/ipm-registry.md). The IPM installation provides the terminal component. For the full browser experience use [Compose](https://github.com/ericmariasis/sams-monday-desk#start-with-hilltop) or the [warehouse desk](https://github.com/ericmariasis/sams-monday-desk#run-locally-with-iris).

With Python and Docker available, run `python -B install_hilltop.py` for the terminal exercise. It loads the bundled `crunchco-hilltop` 1.0.3 archive into namespace `SC`. To save the result from a fresh instance, run `python -B install_hilltop.py --verify --evidence hilltop-proof.json`. See the [package installation guide](ipm/README.md).

## Check Hilltop’s ticket

The [verified pick ticket](docs/evidence/ipm-hilltop.md) records both reports. The first puts all 1,530 B02 packs on hold. The count leaves one damaged pack on hold and releases 1,529. On December 19 the January 9 B01 pack has 21 days left. The January 27 B02 pack has 39, so Hilltop can pick one. Both reports stay on file. Hilltop is ready to ship, and no shipment has been recorded.

Choose **Which 10 orders became ready?** beside the warehouse totals after you choose a pack. In the guided exercise, Friday’s plan goes from **82 to 92 of 200** ready through December 28. If the backlog is still waiting on Monday, use **91**. [Recheck for Monday on the full desk](https://github.com/ericmariasis/sams-monday-desk#get-the-project) to see why Evergreen needs a call. The December 14 crew report establishes how much stock is usable. The shipping date determines which lots have enough shelf life. The separate weekly forecast covers **77 orders** originally committed for December 14–20. Open a dated ticket to see what it lacked before the count and which pack IRIS assigned afterward. Two of the ten newly ready orders belong to Riverbend Pharmacy, one scheduled for December 19 and one for December 20. The finder lists three Riverbend orders scheduled for December 20.

The warehouse uses the [December 11, 2026 contest snapshot](data/incoming/README.md) and [archived outdoor weather](data/weather/README.md). The bins and crew findings are practice data. For a second case, open `demo/Save-Main-Street.html` from the extracted project and [follow Main Street to its signed delivery](docs/warehouse-workflows.md#save-main-street).

### When did the weather, inspection and save happen?

The outdoor readings come from November 29–30, 2026, at the KCXY airport station. The 86% observation at 11:56 p.m. Eastern on November 29 opened the current inspection. The archive ends at 12:56 a.m. Eastern on November 30 with the 89% reading shown on the dashboard. [Weather archive](data/weather/README.md)

The practice crew inspected B02 indoors on December 14. At **6:45 a.m. Eastern** they found a wet outer carton and held the entire lot pending a count. By **7:30 a.m. Eastern** they had examined all the packs, set aside the one with the broken seal and cleared the rest. Each report carries its observation time in `inspectedAt`. When you save a decision, IRIS also records the actual save time in UTC as `recordedAt`. [Crew reports](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/data/inspection/crew-reports.json) · [How IRIS saves each report](https://github.com/ericmariasis/sams-monday-desk/blob/v1.0.8/inspection_iris.py)

## License and credits

The original application uses the [MIT License](LICENSE). See [data, media and third-party notices](THIRD-PARTY-NOTICES.md) for the sources and terms of bundled materials. Sam’s Monday Desk has English narration and captions. Save Main Street has on-screen English captions.
