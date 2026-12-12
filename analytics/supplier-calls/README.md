# Which peppermint bark supplier should Sam call?

![Two supplier calls in the December 11 snapshot. Cocoa Ridge leads past estimated arrivals with 700 units. For December 12, Prairie has 340 units and a 57.3% historical on-time rate. Harvest has 280 and 61.8%. Prairie’s selected receipt arrived seven days after its promise.](prairie-selected.png)

The December 11 warehouse snapshot has ten peppermint bark shipment lines with no recorded arrival. Which supplier Sam calls depends on the question.

| Question | What the warehouse records show | Sam’s call |
| --- | --- | --- |
| Which past estimated arrival needs follow-up? | Eight lines totaling 2,240 units had an estimated arrival by the end of December 11. Cocoa Ridge accounts for 700 units, the largest supplier total in this group. | Ask **Cocoa Ridge** where those units are and check whether receiving has a dock record. |
| Which truck expected December 12 should Sam confirm first? | Two lines total 620 units. Prairie Crunch Snacks has 340 and Harvest Hollow Nut Co. has 280. Prairie was on time for 153 of 267 earlier scored receipts (57.3%). Harvest was on time for 160 of 259 (61.8%). | Call **Prairie Crunch** first to confirm tomorrow’s truck. |

Across all ten open lines, Harvest has the most units (890 of 2,860). That total combines the past estimates and tomorrow’s trucks. The two comparisons use estimated arrival to group open shipments. Historical on-time rates use the supplier’s committed date and the warehouse’s recorded arrival.

## Open the report

1. From the extracted project root, run `python -B start_warehouse.py --reader-review` and leave it running. Open [Supplier calls.pbip](<Supplier calls.pbip>) in Power BI Desktop. Keep the adjacent report and semantic model folders together.
2. Choose **Home → Transform data → Edit parameters**. Set **WarehouseOrigin** to the printed warehouse address, including the port and omitting `/warehouse`. Choose **Refresh**. If asked, use **Anonymous** for this loopback address and **Private** for its privacy level.
3. Select **Prairie Crunch Snacks** from the supplier list. The receipt promised November 27 and recorded December 4 was seven days late. The heading names Prairie and both date groups stay visible. To see Harvest alone, clear Prairie’s checkbox and select **Harvest Hollow Nut Co.**. Clear Harvest before returning to **Prairie**. Selecting multiple checkboxes combines their receipt histories. With keyboard focus on the list, use **Ctrl+Right** to enter, arrow keys to move and **Space** to select.

The [source audit](verify-source.py) matches all ten inbound lines by ID, supplier, estimated arrival, quantity and date group. It also checks 1,667 scored receipts and all 673 late receipt IDs against the organizer’s original records. After starting the warehouse, run `python -B verify-source.py http://127.0.0.1:PORT` from this guide’s folder, replacing `PORT` with the current warehouse port.
