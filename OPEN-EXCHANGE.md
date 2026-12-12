# Sam’s Monday Desk

**TL;DR** Sam runs CrunchCo’s holiday basket warehouse. Compare two arrival dates for Golden Oven’s truck, decide which supplier to call, and see what a day’s delay does to a store’s pick ticket in InterSystems IRIS. On the inspection shift, use lot dates and a crew count to decide whether Hilltop’s December 19 order can ship.

**Prefer to watch first?**\
[Watch with English captions](demo/Sams-Monday.html) · [Play on phone](demo/Sams-Monday-phone.mp4) (3 min, narrated). [Read the transcript](demo/Sams-Monday-transcript.md).

**Try the supplier call.** Golden Oven can unload on December 17 or December 18. With the later truck, whom should Sam call? Download and extract the project, then use the walkthrough to make your prediction and check a store’s dated pick ticket.

[Get the project](README.md#get-the-project) · [Follow the README to compare the truck dates](README.md#compare-golden-ovens-truck-dates)

<details>
<summary>Check your answer</summary>

Sam is choosing which supplier to call under each of Golden Oven’s two possible truck dates. On a fresh full desk:

- **December 17:** Golden Oven is the best call. It covers **156 of 200 orders**. The best alternative covers 155.
- **December 18:** no single call wins. **Six shipments across three suppliers tie at 155 of 200**: two Harvest Hollow shipments, three Cocoa Ridge shipments and one Prairie Crunch shipment. Picking any of those suppliers, or **Several suppliers tie**, matches the desk.

These are separate from the two calls about shipments that are already on the way, in [Check the two supplier calls](README.md#check-the-two-supplier-calls): Cocoa Ridge about bark already past its estimated arrival, and Prairie Crunch about the December 12 trucks.

</details>

Hilltop General Store is one peppermint bark pack short. A wet outer carton has put the entire lot on hold. You take the incoming shift. How much can you release once the crew has examined every pack? The pick ticket gives you a way to check your decision, and the next shift can reopen both original reports.

## Start with Hilltop

**Joining by invitation?** Open the invitation in your browser. Choose **Find a store ticket** before the crew count and follow steps 3–6 below. Your practice shift is separate from other invitees. After choosing a pack for Hilltop, look for **Pack choice saved in IRIS** and **View saved B02 decision**. The installation steps are for running a local copy.

1. Use the repository link on this listing to download and extract the complete project, or clone it. Open a terminal in the folder containing `compose.yaml`. You’ll need Docker running in Linux container mode and a version of Docker Compose that supports `--wait`. Allow the first run to download the contest image if needed. On every new installation, allow HTTPS access to GitHub. Setup fetches the organizer’s pinned revision and checks all 16 input files against the [SHA-256 manifest](data/contest-lock.json) before loading the warehouse.
2. Run the warehouse on your computer.

   ```powershell
   docker compose up -d --wait
   ```

3. When Compose reports healthy, open [Hilltop’s local pick ticket](http://127.0.0.1:8765/). If you joined by invitation, stay in your browser tab. Choose **Find a store ticket**. Search for **Riverbend Pharmacy** with ship date **December 20, 2026**. Open **1 × Chocolate Deluxe Basket** (order ending `a23e`). Can Sam pack it? Has it left? Compare **What to tell the store** with the packing and dispatch evidence. Open **Check the dispatch record** for that order.
4. Choose **Back to dated store ticket**, then **Review the wet carton in B02**. On Hilltop’s shift, read the crew report and record the precautionary hold. After the crew counts the packs, make your prediction and save how many must stay on hold.
5. Before choosing a label for Hilltop, use **Find a store ticket** again. Reopen Riverbend’s same order. Which lot can Sam pick, and how many days will it have left on December 20? Check the dispatch record again. Only a recorded departure can confirm shipment here. To review the shift, follow **Open warehouse dashboard** and **Open A3 inspection** beside the outdoor humidity gauge.
6. Return to Hilltop’s shift and choose between the January 9 and January 27 labels. Open **See dated pick ticket** to compare the date calculation with the assignment. After **Pack choice saved in IRIS** appears, choose **View saved B02 decision**. Check the two crew reports and expand **IRIS inspection ID**. The practice shift uses December 14. IRIS also records the actual time you saved each report.

Use `docker compose stop` to pause, `docker compose start --wait` to resume the saved case, and `docker compose down --volumes` to discard it.

## Four warehouse tasks

To see the **full warehouse desk and Supply Chain Orchestrator (SCO) Workbench**, start Docker Desktop with Linux containers and run `python -B start_warehouse.py` from the project folder in PowerShell. Use Python 3.10 or newer and allow internet access for the first build. Open the two addresses printed in the terminal. Press **Enter** at the ready prompt when finished. The [full setup and verifier](README.md#run-locally-with-iris) include the incoming inspection shift and expected results.

| Sam’s question | What judges can check |
| --- | --- |
| Who should I call? | At the December 11 snapshot, call **Cocoa Ridge** to trace 700 bark units past their estimated arrival. To confirm the two trucks expected **December 12**, start with **Prairie Crunch** (340 units), then Harvest Hollow (280). [See the shipment totals and historical on-time rates](README.md#check-the-two-supplier-calls). |
| Which lot should I pack? | The [lot API](docs/warehouse-workflows.md#rest-endpoints) finds a January 9 pack for Corner Pantry’s December 14 order. Its 26 days of shelf life clear the 22-day minimum. |
| Where should I inspect? | An 86% outdoor reading opened a native SCO issue and a later 89% reading continued it. Follow the [weather data](data/weather/README.md) to the issue, then use the indoor report for aisle A3, bin B02 to decide what can ship. |
| What needs attention across the warehouse? | The [Workbench dashboard](docs/warehouse-workflows.md#open-the-sco-workbench-dashboard) shows 53% expiring inventory, 60% supplier on-time delivery and the recorded outdoor humidity of 89%. **Open A3 inspection** leads to the crew’s indoor findings. |

## Technology bonus table

| Bonus Title | Proof | Added |
| --- | --- | --- |
| Build Your Own Dataset | [Two original indoor crew reports](data/inspection/crew-reports.json) supply the observations and counts that Sam records. [Dataset notes](data/inspection/README.md) distinguish those synthetic findings from contest inventory. | + |
| Business Intelligence Visualization | [Compare Cocoa Ridge’s past estimates with the December 12 trucks in Power BI](analytics/supplier-calls/README.md). Trace a supplier’s historical on-time rate to a dated receipt. | + |
| Embedded Python | In IRIS, [`EvaluateMainStreet`](src/Holiday/LotAPI.cls#L70-L74) runs as Embedded Python. It calls [`receiving_iris.main_street`](receiving_iris.py#L87-L104) to read stock and shipments, then [`challenge_report`](main_street_challenge.py#L87-L100) checks whether the replacement pack recovers Main Street’s order. | + |
| Docker Container Usage | The [Compose configuration](compose.yaml) starts the contest SCO image. [Start with Hilltop](README.md#start-with-hilltop) gives the launch command and shows how to check the store’s ticket after the crew counts the wet carton. | + |
| Find a Bug in Supply Chain Orchestrator | [SCO issue #51](https://github.com/intersystems-community/sco-bug-reports/issues/51) reproduces a shipment update that requires `lineItems` even when the shipment has no lines. The published API schema marks the field optional. | + |
| IPM Package Deployment | [Install the Hilltop component](docs/evidence/ipm-registry.md) in a fresh SCO `SC` namespace. Save the B02 count and pick, then reopen the ticket and check whether 82 ready orders become 92. | + |
| Implement an InterSystems Community Idea | [DPI-I-978](https://ideas.intersystems.com/ideas/DPI-I-978) · [See the B02 field changes, two practice desks and affected orders](docs/evidence/b02-history.md). | + |
| Complete the Survey | [Participation recorded December 12, 2026](docs/evidence/survey.md) | + |
| First Article on Developer Community | [Which supplier should I call first?](https://community.intersystems.com/post/which-supplier-should-i-call-first-measuring-time-delivery-intersystems-supply-chain) Compare the two December 12 bark shipments and trace a split delivery in Power BI and IRIS. | + |
| Second Article on Developer Community | [What a wet carton means for Hilltop’s pick ticket](https://community.intersystems.com/post/what-wet-carton-means-hilltop%E2%80%99s-pick-ticket-intersystems-iris) Predict the outcome, then open the B02 handoff to see which orders became ready and check dispatch. | + |
| Video | [Watch Sam’s Monday at CrunchCo with English captions](demo/Sams-Monday.html) · [Play on phone](demo/Sams-Monday-phone.mp4) (3 min, narrated). Follow the supplier call, Corner Pantry’s lot pick, and the wet-carton count that gets Hilltop ready to ship. To play from a downloaded ZIP, extract it and open `demo/Sams-Monday.html`. | + |

The warehouse, supplier and order records come from the December 11, 2026 contest snapshot. The bins and indoor crew findings are practice data. For a terminal-only review, the [local IPM exercise](README.md#install-hilltop-with-ipm) lets you verify Hilltop’s allocation in a fresh contest IRIS database.

## License and credits

The original application uses the [MIT License](LICENSE). See [data, media and third-party notices](THIRD-PARTY-NOTICES.md) for the sources and terms of bundled materials. Sam’s Monday Desk has English narration and captions. Save Main Street has on-screen English captions.
