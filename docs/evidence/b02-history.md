# Which B02 decision changed Riverbend’s order?

The December 20 Chocolate Deluxe Basket was one peppermint bark pack short. Before calling Riverbend back, Sam needs to know which report released the stock and whether a truck actually left.

The [field history idea, DPI-I-978](https://ideas.intersystems.com/ideas/DPI-I-978), inspired a way to check individual fields directly from Sam’s warehouse screen. In this SCO implementation Sam chooses a **field** and sees its previous and current values, the practice desk, IRIS save time, and the crew finding behind the change.

![Two practice desks applied the wet-carton hold and the crew count. Packs held fell from 1,530 to one. Ten linked orders became ready, including Riverbend a23e.](b02-history.png)

## Repeat this in a practice warehouse

1. [Start Hilltop with Compose](../../README.md#start-with-hilltop). Open the same local address in two different browser profiles to represent two desks. One browser also works if you are reviewing alone.
2. Use the first desk to record the wet-carton precaution. On the second desk, reload, make your prediction, then save the crew count. Choose the pack with enough shelf life for Hilltop.
3. From **View saved B02 decision**, open **Packs held**, **Packs available** and **Report applied**. Alternatively, open **Open warehouse dashboard** from a dispatch record and follow **Open A3 inspection** beside the outdoor humidity reading. Outdoor humidity prompted a check. The indoor inspection determined which stock to release.
4. Under **Which 10 orders became ready?**, open Riverbend Pharmacy’s December 20 order ending in `a23e`. Check the assigned pack and then the dispatch record. Refresh the handoff to compare the inspection ID and both records.

<details>
<summary>What should Sam find?</summary>

One broken seal kept one pack on hold. The dry packs moved availability from zero to 1,529. A second report replaced the precaution. On Friday’s December 11 shipping plan, IRIS could assign all required packs to 92 orders, up from 82. In the [incoming shift](../../README.md#get-the-project), the same count leaves 91 ready if Friday’s backlog waits until Monday. Evergreen’s December 27 tray comes up one pack of gingerbread short. Riverbend’s January 27 B02 pack has 38 days remaining on December 20. No departure is recorded for this order, so Sam can confirm that it can be packed and cannot confirm shipment.

</details>

## What the record establishes

The crew’s observations belong to the December 14 practice shift. IRIS records the actual save time separately. Compose gives each practice browser its own desk label. Private invitations use one label per inspection, including after a restart. These labels do not identify individual employees. A terminal save is labeled **IRIS terminal**. Older reports without attribution stay unassigned. The first hold leaves the already unavailable lot unavailable, so only the applied report changes then.

This covers the three B02 fields above in the Compose exercise. The original idea concerns HealthShare. Here the record lives in the SCO warehouse, and no HealthShare installation is needed. The saved impact describes the moment of release. Linked tickets and dispatch records show their current state.

[IRIS change class](../../ipm/registry/src/cls/Holiday/InspectionChange.cls) · [How a change is recorded](../../ipm/registry/python/crunchco_hilltop_v1/audit.py) · [How the crew finding and affected orders appear](../../compose/history.py) · [IPM component](../../module.xml)

