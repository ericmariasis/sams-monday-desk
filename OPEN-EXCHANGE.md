# Sam’s Monday Desk

**Hilltop is one peppermint bark pack short. The carton in bin B02 is wet. How much can Sam release?**

Run the incoming shift at CrunchCo’s holiday warehouse. Read two crew reports, record the hold in InterSystems IRIS and check Hilltop’s December 19 pick ticket. Then see which store needs a call if Friday’s backlog waits until Monday.

**A store on the phone?** Choose **Find a store ticket** on the desk or in **Shipping plan**. Enter the store and a date such as `Dec 21`, or choose **Ship date**. Match the baskets, quantities and last eight characters of the order ID. **Check dispatch record** reads the shipment lines for that order in IRIS. After the crew count, reopen the same ticket and compare the two plans.

**[Start the incoming shift](#get-the-project)** · [Watch with English captions](demo/Sams-Monday.html) · [Play on phone](demo/Sams-Monday-phone.mp4) · [Read the transcript](demo/Sams-Monday-transcript.md)

![Sam’s Monday desk before the count. With Friday’s backlog still waiting, 82 of 200 orders are ready across ten stores. The crew needs to inspect aisle A3.](docs/evidence/incoming-desk.png)

## Get the project

Select **Get the project** on Open Exchange or download the project ZIP from GitHub. Extract the ZIP to a writable folder. Start Docker with Linux containers. With Python 3.10 or newer, run this command from the folder containing `start_warehouse.py`. First setup needs internet access.

```powershell
python -B start_warehouse.py --reader-review
```

Open the **Warehouse desk** address as soon as it appears. Leave the terminal open while SCO Workbench builds. This practice shift starts with B01 cleared and B02 on hold. [Setup, timings and recovery](README.md#run-locally-with-iris)

1. Under **Inspect aisle A3**, choose **Open inspection and shift handoff**. Open **Stores to call** and select **View pick ticket** for Hilltop General Store on December 19. What is missing?
2. Choose **How much of this lot should Sam hold?** Read the first report and save the precautionary hold. Read the indoor count, make your prediction and save the counted hold.
3. Select **Recheck for Monday**. Compare the B02 count with the whole lot held. Open the gained orders and find Hilltop. Which order loses a pack, and which earlier tickets explain why?

**Handing over the shift** · If Friday’s backlog is still waiting, use Monday’s total and call list. The Friday comparison applies the same stock count to an earlier shipping date. Match the last eight characters of the lot on the crew report and pick ticket.

The outdoor station recorded the weather in November. The indoor crew reports follow the December 14 practice shift. IRIS records the actual time you saved each decision, which can fall on a different date.

[Check the results in the README](README.md#get-the-project) · [Compare Golden Oven’s truck dates next](README.md#compare-golden-ovens-truck-dates)

**Without Docker** · Watch the three-minute film above or open `demo/Golden-Oven.html` from the extracted ZIP. The other browser replays need `python -B prepare_replay.py` first.

## Four warehouse tasks

To see the **full warehouse desk and Supply Chain Orchestrator (SCO) Workbench**, start Docker Desktop with Linux containers and run `python -B start_warehouse.py --reader-review` from the project folder in PowerShell. Use Python 3.10 or newer and allow internet access for the first build. Open the two addresses printed in the terminal. Press **Enter** at the ready prompt when finished. The [full setup and verifier](README.md#run-locally-with-iris) include the incoming inspection shift and expected results.

| Sam’s question | What judges can check |
| --- | --- |
| Who should I call? | At the December 11 snapshot, call **Cocoa Ridge** to trace 700 bark units past their estimated arrival. To confirm the two trucks expected **December 12**, start with **Prairie Crunch** (340 units), then Harvest Hollow (280). [See the shipment totals and historical on-time rates](README.md#check-the-two-supplier-calls). |
| Which lot should I pack? | Open [all three lot lookups](docs/bark-lot-lookups.html) in the extracted ZIP. The lot API finds a January 9 pack for Corner Pantry’s December 14 order. Its 26 days of shelf life clear the 22-day minimum. |
| Where should I inspect? | An 86% outdoor reading opened a native SCO issue and a later 89% reading continued it. Follow the [weather data](data/weather/README.md) to the issue, then use the indoor report for aisle A3, bin B02 to decide what can ship. |
| What needs attention across the warehouse? | The [Workbench dashboard](docs/warehouse-workflows.md#open-the-sco-workbench-dashboard) shows 53% expiring inventory, 60% supplier on-time delivery and the recorded outdoor humidity of 89%. **Open A3 inspection** leads to the crew’s indoor findings. |

## Technology bonus table

| Bonus Title | Proof | Added |
| --- | --- | --- |
| Build Your Own Dataset | [Two original indoor crew reports](data/inspection/crew-reports.json) supply the observations and counts that Sam records. [Dataset notes](data/inspection/README.md) distinguish those synthetic findings from contest inventory. | + |
| Business Intelligence Visualization | [Compare Cocoa Ridge’s past estimates with the December 12 trucks in Power BI](analytics/supplier-calls/README.md). Trace a supplier’s historical on-time rate to a dated receipt. | + |
| Embedded Python | In IRIS, [`EvaluateMainStreet`](src/Holiday/LotAPI.cls#L70-L74) runs as Embedded Python. It calls [`receiving_iris.main_street`](receiving_iris.py#L87-L104) to read stock and shipments, then [`challenge_report`](main_street_challenge.py#L87-L100) checks whether the replacement pack recovers Main Street’s order. | + |
| Docker Container Usage | The [Compose configuration](compose.yaml) starts the contest SCO image. [Start with Hilltop](README.md#start-with-hilltop) gives the launch command and shows how to check the store’s ticket after the crew counts the wet carton. | + |
| Find a Bug in Supply Chain Orchestrator | [SCO #51](https://github.com/intersystems-community/sco-bug-reports/issues/51) · Updating a shipment with no lines requires an empty `lineItems` array. [SCO #60](https://github.com/intersystems-community/sco-bug-reports/issues/60) · Looking up one shipment returns an object where the API specification promises an array. Both reports include steps to reproduce. | + |
| IPM Package Deployment | [Install the Hilltop component](docs/evidence/ipm-registry.md) in a fresh SCO `SC` namespace. Save the B02 count and pick, then reopen the ticket. This guided exercise uses Friday’s shipping plan (82 → 92 ready). The full desk also checks Monday’s backlog (82 → 91). | + |
| Implement an InterSystems Community Idea | [DPI-I-978](https://ideas.intersystems.com/ideas/DPI-I-978) · [See the B02 field changes, two practice desks and affected orders](docs/evidence/b02-history.md). | + |
| Complete the Survey | [Participation recorded December 12, 2026](docs/evidence/survey.md) | + |
| First Article on Developer Community | [Which supplier should I call first?](https://community.intersystems.com/post/which-supplier-should-i-call-first-measuring-time-delivery-intersystems-supply-chain) Compare the two December 12 bark shipments and trace a split delivery in Power BI and IRIS. | + |
| Second Article on Developer Community | [What a wet carton means for Hilltop’s pick ticket](https://community.intersystems.com/post/what-wet-carton-means-hilltop%E2%80%99s-pick-ticket-intersystems-iris) Predict the outcome, then open the B02 handoff to see which orders became ready and check dispatch. | + |
| Video | [Watch Sam’s Monday at CrunchCo with English captions](demo/Sams-Monday.html) · [Play on phone](demo/Sams-Monday-phone.mp4) (3 min, narrated). Follow the supplier call, Corner Pantry’s lot pick, and the wet-carton count that gets Hilltop ready to ship. To play from a downloaded ZIP, extract it and open `demo/Sams-Monday.html`. | + |

## License and credits

The original application uses the [MIT License](LICENSE). See [data, media and third-party notices](THIRD-PARTY-NOTICES.md) for the sources and terms of bundled materials. Sam’s Monday Desk has English narration and captions. Save Main Street has on-screen English captions.
