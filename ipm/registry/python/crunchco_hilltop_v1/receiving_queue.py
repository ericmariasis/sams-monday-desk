"""Rank independent inbound shipments and reconcile warehouse lot receipts."""

from collections import defaultdict
from datetime import date
import hashlib
import json
import re

from .order_recovery import AS_OF, RECEIPT_DATE, plan_with_promises


ASSUMED_EXPIRY = "2027-02-01"
GOLDEN_CALL_SHIPMENT = "a4d7b9fc-95b6-4c94-b1f9-dbc8a34f44d0"
GOLDEN_CALL_DATES = ("2026-12-17", "2026-12-18")
RECEIPT_FIELDS = {"shipmentId", "lineId", "lotId", "qty", "receivedOn", "expiry"}
LOT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class ReceiptConflict(ValueError):
    """The received lot or remaining shipment quantity conflicts with this entry."""


def with_receipts(source, receipts):
    """Combine the base warehouse lots with the current balance of each confirmed lot."""
    lots = list(source["lots"])
    for receipt in receipts:
        lots.append({"id": receipt["lotId"], "part": receipt["part"],
                     "qty": receipt.get("onHand", receipt["qty"]), "expiry": receipt["expiry"],
                     "arrival": receipt["receivedOn"], "shipmentId": receipt["shipmentId"],
                     "lineId": receipt["lineId"]})
    return {**source, "lots": lots}


def confirm(source, shipments, receipts, payload):
    """Check one immutable lot receipt. Call under the same transaction lock as its insert."""
    if not isinstance(payload, dict) or payload.keys() != RECEIPT_FIELDS:
        raise ValueError("Enter the shipment, line, lot ID, quantity, date received and expiry.")
    if not isinstance(payload["lotId"], str) or not LOT_ID.fullmatch(payload["lotId"]):
        raise ValueError("Use a lot ID of 1–64 letters, digits, periods, underscores or hyphens, starting with a letter or digit.")
    if type(payload["qty"]) is not int or payload["qty"] <= 0:
        raise ValueError("Enter a positive whole number of units received.")
    for field in ("receivedOn", "expiry"):
        value = payload[field]
        try:
            day = date.fromisoformat(value)
        except (TypeError, ValueError):
            raise ValueError(f"Enter a valid {field} date in YYYY-MM-DD format.") from None
        if day.isoformat() != value:
            raise ValueError(f"Enter a valid {field} date in YYYY-MM-DD format.")

    lot_key = payload["lotId"].lower()
    for receipt in receipts:
        if receipt["lotId"].lower() == lot_key:
            if all(receipt[field] == payload[field] for field in RECEIPT_FIELDS):
                return {"receipt": {**payload, "part": receipt["part"]}, "duplicate": True}
            raise ReceiptConflict("This lot ID already has a different receipt.")
    shipment = next((entry for entry in shipments if entry["id"] == payload["shipmentId"]), None)
    if shipment is None:
        raise ValueError("Choose an inbound shipment from the receiving queue.")
    line = next((entry for entry in shipment["lines"] if entry["id"] == payload["lineId"]), None)
    if line is None or line["unit"].lower() != "each":
        raise ValueError("Choose a line on this shipment with units measured in Each.")
    if payload["receivedOn"] <= AS_OF or payload["receivedOn"] < shipment["shippedOn"]:
        raise ValueError("The receipt must follow the December 11 snapshot and be on or after shipment.")
    if any(lot["id"].lower() == lot_key for lot in source["lots"]):
        raise ReceiptConflict("This lot ID already exists in warehouse inventory.")
    received = sum(r["qty"] for r in receipts if r["shipmentId"] == shipment["id"] and r["lineId"] == line["id"])
    if payload["qty"] > line["qty"] - received:
        raise ReceiptConflict("Quantity exceeds the units remaining on this shipment line.")
    return {"receipt": {**payload, "part": line["part"]}, "duplicate": False}


def earliest_arrival(receipts):
    return max([RECEIPT_DATE] + [r["receivedOn"] for r in receipts])


def projected_shipments(shipments, receipts):
    """Yield each pending shipment alongside its independent forecast lots."""
    floor = earliest_arrival(receipts)
    by_shipment = defaultdict(list)
    received = defaultdict(int)
    for receipt in sorted(receipts, key=lambda row: (row["receivedOn"], row["lotId"])):
        by_shipment[receipt["shipmentId"]].append(receipt)
        received[receipt["lineId"]] += receipt["qty"]

    for shipment in shipments:
        lines = []
        projected = []
        available_on = max(floor, shipment["eta"])
        for line in shipment["lines"]:
            count = received[line["id"]]
            remaining = line["qty"] - count
            lines.append({**line, "received": count, "remaining": remaining})
            if remaining > 0 and line["unit"].lower() == "each":
                projected.append({"id": "projected:" + line["id"], "part": line["part"], "qty": remaining,
                                  "arrival": available_on, "expiry": ASSUMED_EXPIRY, "projected": True,
                                  "shipmentId": shipment["id"], "lineId": line["id"]})
        if projected:
            yield {**shipment, "availableOn": available_on, "lines": lines, "receipts": by_shipment[shipment["id"]]}, projected


def rank(source, shipments, receipts, window="week", promises=()):
    """Measure each pending shipment individually against the same confirmed-stock plan."""
    physical = with_receipts(source, receipts)
    baseline = plan_with_promises(physical, promises, window)
    ready_ids = {order["id"] for order in baseline["orders"] if order["ready"]}
    ranked = []
    for shipment, projected in projected_shipments(shipments, receipts):
        candidate = plan_with_promises({**physical, "lots": physical["lots"] + projected}, promises, window)
        gained, lost = [], []
        for order in candidate["orders"]:
            if order["ready"] != (order["id"] in ready_ids):
                stores = gained if order["ready"] else lost
                stores.append({key: order[key] for key in ("id", "customer", "shipDate")})
        ranked.append({**shipment, "gain": len(gained) - len(lost), "gained": gained, "lost": lost})
    ranked.sort(key=lambda shipment: (-shipment["gain"], shipment["eta"], shipment["id"]))
    return {"window": window, "ready": baseline["ready"], "total": baseline["total"],
            "improving": sum(shipment["gain"] > 0 for shipment in ranked), "assumedReceiptFloor": earliest_arrival(receipts),
            "assumedExpiry": ASSUMED_EXPIRY, "shipments": ranked,
            "receipts": sorted(receipts, key=lambda row: (row["receivedOn"], row["lotId"]))}


def forecast_revision(source, shipments, receipts, promises):
    """Identify the actual inputs even if a change leaves the ready count unchanged."""
    # IRIS can return inventory in any order. Stock availability and expiry still matter.
    inventory = sorted(source["lots"], key=lambda row: row["id"])
    snapshot = [{**source, "lots": inventory}, shipments, receipts, promises,
                GOLDEN_CALL_DATES, ASSUMED_EXPIRY]
    encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def call_date_comparison(source, shipments, receipts, promises=()):
    """Compare one truck's two offers with independent calls on every other pending shipment."""
    floor = earliest_arrival(receipts)
    if floor > GOLDEN_CALL_DATES[0]:
        return {"status": "unavailable", "message": "The warehouse has recorded a receipt after December 17. The two offered dates can no longer be compared as future arrivals."}
    pending = dict((truck["id"], (truck, lots)) for truck, lots in projected_shipments(shipments, receipts))
    if GOLDEN_CALL_SHIPMENT not in pending:
        return {"status": "unavailable", "message": "Golden Oven’s candy-cane and cashew shipment has no pending units to compare."}
    if len(pending) == 1:
        return {"status": "unavailable", "message": "The receiving queue has no other pending shipment to compare with Golden Oven."}

    physical = with_receipts(source, receipts)
    baseline = plan_with_promises(physical, promises, "extended")
    def forecast(lots):
        return plan_with_promises({**physical, "lots": physical["lots"] + lots}, promises, "extended")

    def shortages(report):
        return {o["id"]: [{"name": s["name"], "qty": s["qty"]} for s in o["shortages"]] for o in report["orders"]}

    # Only Golden Oven changes. Calculate every fixed offer once, retaining tickets for all ties.
    states = {"stock": shortages(baseline)}
    fixed = []
    best_gain = None
    best_states = {}
    for truck_id, (truck, lots) in pending.items():
        if truck_id == GOLDEN_CALL_SHIPMENT:
            continue
        report = forecast(lots)
        gain = report["ready"] - baseline["ready"]
        fixed.append({"id": truck_id, "eta": truck["eta"], "gain": gain})
        if best_gain is None or gain > best_gain:
            best_gain = gain
            best_states.clear()
        if gain == best_gain:
            best_states[truck_id] = shortages(report)
    states.update(best_states)

    dates = {}
    # A signed change in projected picks, never a receipt or a stock adjustment.
    # Reuse the two complete forecasts and combine split lots of the same item.
    pick_deltas = defaultdict(lambda: defaultdict(int))
    for day in GOLDEN_CALL_DATES:
        report = forecast([{**lot, "arrival": day} for lot in pending[GOLDEN_CALL_SHIPMENT][1]])
        states[day] = shortages(report)
        direction = -1 if day == GOLDEN_CALL_DATES[0] else 1
        for order in report["orders"]:
            for pick in order["picks"]:
                pick_deltas[order["id"]][pick["name"]] += direction * pick["qty"]
        offers = fixed + [{"id": GOLDEN_CALL_SHIPMENT, "eta": day, "gain": report["ready"] - baseline["ready"]}]
        offers.sort(key=lambda offer: (-offer["gain"], offer["eta"], offer["id"]))
        dates[day] = {"ranking": [{"id": offer["id"], "gain": offer["gain"]} for offer in offers]}

    return {"status": "available", "golden": GOLDEN_CALL_SHIPMENT, "assumedReceiptFloor": floor,
            "forecastRevision": forecast_revision(source, shipments, receipts, promises),
            "assumedExpiry": ASSUMED_EXPIRY, "baseline": baseline["ready"], "total": baseline["total"],
            "shipments": [{key: truck[key] for key in ("id", "supplier", "availableOn", "lines")}
                          for truck, _ in pending.values()],
            "tickets": {o["id"]: {key: o[key] for key in ("id", "customer", "shipDate")} for o in baseline["orders"]},
            "dates": dates, "states": states,
            "pickDeltas": {uid: {name: n for name, n in items.items() if n}
                           for uid, items in pick_deltas.items() if any(items.values())}}
