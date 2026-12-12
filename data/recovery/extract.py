"""Rebuild the recovery extract from the organizers' pinned dataset directory."""

import argparse
import csv
import io
from collections import defaultdict
from decimal import Decimal
from pathlib import Path


CUTOFF = "2026-12-11"
THROUGH = "2026-12-28"


def records(dataset, name):
    with (dataset / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def each(row):
    qty = Decimal(row["Quantity"])
    if row["UoM"].lower() != "each" or qty < 0 or qty != int(qty):
        raise ValueError(f"Invalid packaged-unit quantity for {row['ID']}")
    return int(qty)


def extract(dataset):
    orders = {r["ID"]: r for r in records(dataset, "salesOrders") if r["Status"] == "Open"
              and r["PlacedDate"] <= CUTOFF and r["CommittedShipDate"] and r["CommittedShipDate"] <= THROUGH}
    departed = {r["ID"] for r in records(dataset, "salesShipments")
                if r["Status"] in {"Shipped", "Delivered"} and r["ShipDate"] and r["ShipDate"][:10] <= CUTOFF}
    shipped = defaultdict(int)
    for r in records(dataset, "salesShipmentLines"):
        if r["OrderId"] in orders and r["ShipmentId"] in departed:
            shipped[(r["OrderId"], r["OrderLineId"], r["ProductId"])] += each(r)

    lines = []
    for r in records(dataset, "salesOrderLines"):
        if r["OrderId"] in orders and r["Status"] == "Active":
            order = orders[r["OrderId"]]
            remaining = each(r) - shipped.pop((r["OrderId"], r["ID"], r["ProductId"]), 0)
            if remaining < 0:
                raise ValueError(f"Shipped quantity exceeds sales line {r['ID']}")
            if remaining:
                lines.append((order["ID"], order["CustomerId"], order["RequestShipDate"],
                              order["CommittedShipDate"], int(r["lineNumber"]), r["ProductId"], remaining))
    if shipped:
        raise ValueError("Open-order shipment quantities could not be matched to active sales lines.")
    recipes = []
    for r in records(dataset, "BOM"):
        if r["Is Alternate"] != "NO" or r["Parent Item Id"] or r["Unit of Measure"].lower() != "each":
            raise ValueError(f"Unexpected recipe structure for {r['bomid']}")
        recipes.append((r["ProductId"], r["ItemId"], int(r["Quantity"])))
    names = [(r["ID"], r["Name"]) for file in ("customers", "products") for r in records(dataset, file)]
    return {
        "order_lines.csv": (("order", "customer", "requested", "committed", "line", "product", "remaining"),
                            sorted(lines, key=lambda row: (row[0], row[4]))),
        "recipes.csv": (("product", "part", "qty"), sorted(recipes)),
        "names.csv": (("id", "name"), sorted(names)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="Path to the organizers' dataset/ directory")
    parser.add_argument("--check", action="store_true", help="Compare the source with the bundled extract.")
    args = parser.parse_args()
    for name, (head, rows) in extract(args.dataset).items():
        output = io.StringIO(newline="")
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(head)
        writer.writerows(rows)
        target = Path(__file__).with_name(name)
        if args.check:
            if target.read_text(encoding="utf-8") != output.getvalue():
                raise SystemExit(f"{name} differs from source")
        else:
            target.write_text(output.getvalue(), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
