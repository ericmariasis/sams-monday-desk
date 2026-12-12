"""Calculate offline basket capacity for the December 15 Peppermint Lovers forecast."""

import csv
import json
from datetime import date
from decimal import Decimal

from expiry_risk import AS_OF
from pick_lot import EXCLUSION_DAYS, ROOT


def read_rows(relative_path):
    with (ROOT / "data" / relative_path).open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def plan():
    """Read the official forecast and its component requirements for the native and offline demos."""
    forecast, = read_rows("basket/forecast.csv")
    components = [
        {"productId": row["ItemId"], "perBasket": int(row["Quantity"])}
        for row in read_rows("basket/recipe.csv") if row["ProductId"] == forecast["Product"]
    ]
    return {
        "basketId": forecast["Product"],
        "basketName": "Peppermint Lovers Basket",
        "warehouse": forecast["Location"],
        "asOf": AS_OF,
        "shipDate": forecast["StartDate"][:10],
        "forecastUnits": int(forecast["Quantity"]),
        "periodDays": int(forecast["PeriodLength"]),
        "components": sorted(components, key=lambda part: part["productId"]),
    }


def lot_reason(units, expires_on, ship_date):
    if units <= 0:
        return "no_stock"
    if not expires_on:
        return "undated"
    days_remaining = (date.fromisoformat(expires_on) - ship_date).days
    if days_remaining < 0:
        return "expired"
    if days_remaining <= EXCLUSION_DAYS:
        return "short_shelf_life"
    return "eligible"


def json_number(units):
    return int(units) if units == int(units) else float(units)


def snapshot():
    result = plan()
    ship_date = date.fromisoformat(result["shipDate"])
    names = {row["uid"]: row["name"] for row in read_rows("incoming/Product.csv")}
    inventory = read_rows("productInventory.csv")
    capacities = []
    for part in result["components"]:
        product_id = part["productId"]
        lots = []
        eligible = Decimal(0)
        for row in inventory:
            if row["ProductId"] != product_id or row["LocationId"] != result["warehouse"]:
                continue
            units = Decimal(row["Quantity"])
            expires_on = row["ExpirationDate"][:10]
            reason = lot_reason(units, expires_on, ship_date)
            if reason == "eligible":
                eligible += units
            lots.append({"lotId": row["id"], "expiresOn": expires_on, "units": json_number(units),
                         "reason": reason})
        lots.sort(key=lambda lot: (not lot["expiresOn"], lot["expiresOn"], lot["lotId"]))
        needed = result["forecastUnits"] * part["perBasket"]
        part.update(productName=names[product_id], eligibleUnits=json_number(eligible),
                    shortfallUnits=json_number(max(0, needed - eligible)), lots=lots)
        capacities.append(int(eligible // part["perBasket"]))
    result["capacity"] = min(capacities)
    return result


if __name__ == "__main__":
    print(json.dumps(snapshot(), indent=2))
