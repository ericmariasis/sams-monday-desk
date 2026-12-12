"""Read the pinned open-order evidence and warehouse lots used in the private replay."""

import csv
from decimal import Decimal
from pathlib import Path

from order_recovery import AS_OF

DATA = Path(__file__).resolve().parent / "data"
WAREHOUSE = "LOC-WARE-001"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def order_snapshot(data_dir=None):
    folder = (DATA if data_dir is None else data_dir) / "recovery"
    names = {row["id"]: row["name"] for row in rows(folder / "names.csv")}
    recipes = {}
    for row in rows(folder / "recipes.csv"):
        recipes.setdefault(row["product"], []).append({"part": row["part"], "qty": int(row["qty"])})

    orders = {}
    for row in rows(folder / "order_lines.csv"):
        order = orders.setdefault(row["order"], {
            "id": row["order"], "customer": names[row["customer"]],
            "requested": row["requested"], "committed": row["committed"], "lines": [],
        })
        order["lines"].append({"product": row["product"], "qty": int(row["remaining"]), "lineNumber": int(row["line"])})
    return {"orders": list(orders.values()), "recipes": recipes, "names": names}


def inbound_shipments():
    """Return in-transit shipments to CrunchCo at the end of the inventory snapshot day."""
    folder = DATA / "incoming"
    suppliers = {row["uid"]: row["name"] for row in rows(folder / "Supplier.csv")}
    products = {row["uid"]: row["name"] for row in rows(folder / "Product.csv")}
    shipments = {}
    for row in rows(folder / "SupplyShipment.csv"):
        shipped = row["actualShipDate"][:10]
        if (row["destinationLocationId"] == WAREHOUSE and row["status"] == "Shipped"
                and not row["actualTimeOfArrival"] and shipped and shipped <= AS_OF):
            uid = row["uid"]
            shipments[uid] = {"id": uid, "supplier": suppliers[row["supplierId"]],
                              "eta": row["estimatedTimeOfArrival"][:10], "shippedOn": shipped, "lines": []}
    shipment_lines = sorted(rows(folder / "SupplyShipmentLine.csv"), key=lambda row: int(row["lineNumber"]))
    for row in shipment_lines:
        shipment = shipments.get(row["supplyShipmentId"])
        if shipment is not None:
            part = row["productId"]
            shipment["lines"].append({"id": row["uid"], "part": part, "name": products[part],
                                      "qty": int(row["quantityShipped"]), "unit": row["unitOfMeasure"]})
    return sorted(shipments.values(), key=lambda shipment: shipment["id"])


def source():
    """Load the offline replay. The live endpoint supplies its own lots from SCO SQL."""
    data = order_snapshot()
    lots = []
    for row in rows(DATA / "productInventory.csv"):
        if row["LocationId"] == WAREHOUSE:
            if row["UoM"].lower() != "each":
                raise ValueError(f"Unsupported inventory unit for lot {row['id']}")
            qty = Decimal(row["Quantity"])
            lots.append({"id": row["id"], "part": row["ProductId"],
                         "qty": int(qty) if qty == int(qty) else float(qty),
                         "expiry": row["ExpirationDate"][:10]})
    data["lots"] = lots
    return data
