"""Read-only audit of the private SCO supplier report against the organizer's original rows."""

from collections import Counter
import csv
from datetime import date
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler

INCOMING = Path(__file__).resolve().parents[2] / "data" / "incoming"
CUTOFF = "2026-12-11"
STORE = "LOC-WARE-001"
SUPPLIER = "/csp/holiday/suppliers/on-time"
PENDING = "/csp/holiday/items/PART002/incoming-stock"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def require(value, message):
    if not value:
        raise ValueError(message)


def rows(table):
    with (INCOMING / (table + ".csv")).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def independent_reference():
    suppliers = {r["uid"]: r["name"] for r in rows("Supplier")}
    shipments = {r["uid"]: r for r in rows("SupplyShipment")}
    purchase_supplier = {r["uid"]: r["supplierId"] for r in rows("PurchaseOrder")}
    backed = set()
    pending = Counter()
    for line in rows("SupplyShipmentLine"):
        s = shipments[line["supplyShipmentId"]]
        if purchase_supplier.get(line["purchaseOrderId"]) == s["supplierId"]:
            backed.add(s["uid"])
        if (s["destinationLocationId"] == STORE and s["status"] == "Shipped"
                and s["actualShipDate"] and s["actualShipDate"][:10] <= CUTOFF
                and not s["actualTimeOfArrival"]
                and line["productId"] == "PART002" and int(line["quantityShipped"]) > 0):
            eta = s["estimatedTimeOfArrival"][:10]
            if not eta:
                window = "unknown"
            elif eta <= CUTOFF:
                window = "past_eta"
            elif eta == "2026-12-12":
                window = "due_next_day"
            else:
                window = "other"
            pending[(line["uid"], s["uid"], suppliers[s["supplierId"]], eta, window)] += int(line["quantityShipped"])
    totals, on_time, late = Counter(), Counter(), {}
    for uid in backed:
        s = shipments[uid]
        received, promised = s["actualTimeOfArrival"][:10], s["committedTimeOfArrival"][:10]
        if s["destinationLocationId"] != STORE or s["status"] != "Delivered" or not received or not promised or received > CUTOFF:
            continue
        supplier = s["supplierId"]
        totals[supplier] += 1
        delay = (date.fromisoformat(received) - date.fromisoformat(promised)).days
        if delay <= 0:
            on_time[supplier] += 1
        else:
            late[uid] = supplier, promised, received, delay
    return suppliers, totals, on_time, late, pending


def audit_suppliers(origin):
    u = urlsplit(origin)
    require(u.scheme == "http" and u.hostname in ("127.0.0.1","localhost","::1") and u.port
            and not u.username and not u.password and u.path in ("","/") and not u.query and not u.fragment,
            "Pass the HTTP loopback origin printed by the private warehouse launcher")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    def get(path):
        with opener.open(origin.rstrip("/") + path, timeout=25) as resp:
            require(resp.getcode() == 200 and resp.headers.get_content_type() == "application/json",
                    "Unexpected live supplier source response")
            raw = resp.read(2_000_001)
            require(len(raw) <= 2_000_000, "Report response exceeded expected size")
            return json.loads(raw)

    names, totals, on_time, late, pending = independent_reference()
    history, inbound, details = get(SUPPLIER), get(PENDING), get(SUPPLIER + "?view=late-receipts")
    for fact in (history, inbound):
        require((fact["warehouse"], fact["asOf"]) == (STORE,CUTOFF), "Warehouse or snapshot mismatch")
    actual = {r["supplierId"]:(r["supplierName"],r["totalReceived"],r["onTime"],r["late"])
              for r in history["suppliers"]}
    expected = {s:(n,totals[s],on_time[s],totals[s]-on_time[s]) for s,n in names.items()}
    require(len(history["suppliers"]) == len(names) and actual == expected, "Supplier history disagrees with original shipments/POs")
    current = Counter()
    for r in inbound["shipments"]:
        require(r["receiptStatus"] == "unconfirmed", "Unexpected receipt status in open shipments")
        key = (r["shipmentLineId"], r["shipmentId"], r["supplier"], (r["estimatedArrival"] or "")[:10], r["arrivalWindow"])
        require(key not in current, "Duplicate pending shipment line: " + key[0])
        current[key] = r["quantity"]
    require(current == pending, "Incoming line IDs, arrival windows or quantities disagree with the organizer's original rows")
    assert_details(details, late, names)
    print(f"Matched {sum(totals.values()):,} scored shipments, {sum(on_time.values()):,} on time, and all {len(late):,} unique late receipt IDs.")
    for window, caption in (("past_eta", "Past estimated arrival"), ("due_next_day", "Expected Dec 12"), (None, "All open lines")):
        lines = [(key, qty) for key,qty in pending.items() if window is None or key[-1] == window]
        vendors = Counter()
        for (_, _, name, _, _), qty in lines:
            vendors[name] += qty
        print(f"{caption} as of {CUTOFF}: {len(lines)} lines, {sum(vendors.values()):,} units. " +
              ", ".join(f"{name} {qty:,}" for name, qty in vendors.most_common()))


def assert_details(details, late, names):
    require((details["warehouse"], details["asOf"]) == (STORE,CUTOFF), "Detail source date/warehouse mismatch")
    seen = set()
    for r in details["receipts"]:
        uid = r["shipmentId"]
        require(uid not in seen and uid in late, "Duplicate or unexpected late receipt ID: " + uid)
        seen.add(uid)
        supplier, promise, arrived, days = late[uid]
        require(r["supplierId"] == supplier and r["supplierName"] == names[supplier], "Wrong supplier on receipt " + uid)
        require((r["promisedDate"][:10],r["arrivalDate"][:10],r["daysLate"]) == (promise,arrived,days),
                "Wrong vendor promise, arrival, or days late on receipt " + uid)
    require(seen == set(late), f"Late details returned {len(seen)} of {len(late)} expected receipt IDs")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -B verify-source.py http://127.0.0.1:PORT")
    audit_suppliers(sys.argv[1])
