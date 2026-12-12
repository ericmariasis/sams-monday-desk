"""Install the warehouse's 14 deterministic contest extracts from verified upstream records."""
import argparse
import csv
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import tempfile

from contest_fetch import fetch_verified


ROOT = Path(__file__).resolve().parent


def extract_recovery(dataset):
    # The packaged IRIS Python environment can already have an unrelated top-level "data" module.
    filename = ROOT / "data/recovery/extract.py"
    spec = importlib.util.spec_from_file_location("_crunchco_recovery_extract", filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.extract(dataset)

# SHA-256 of the working CSV bytes in the previously rehearsed warehouse.
# All generated text is UTF-8 without BOM, with LF line endings.
OUTPUT_SHA256 = {
    "data/basket/forecast.csv": "27ccc6499e47d1708856af8def8f716f15bd01159a27ac3bb2961e31801fcc76",
    "data/basket/recipe.csv": "3ca9f41c6798730bd35d1e0ee62e4a79728110db8360eaa50530ae35d109f17a",
    "data/incoming/Carrier.csv": "1c364ae58508ee3eb02c38f22fe3eaa12742330c650ce6e9ef04ba5fe6acf942",
    "data/incoming/Location.csv": "02e7c9d849bdbf26ce63f5efab47a7426cdb34e766bdd6c5ce05f3d04b8a1ab4",
    "data/incoming/Product.csv": "ba17998f533093cbecf62cbf8af848abb7f35bff88a5b46d1c74944504f4cfc2",
    "data/incoming/PurchaseOrder.csv": "20a3ecc0de5030e34f601b1c2bd9c7a2026376dd9cd64c27451cc410de37bb95",
    "data/incoming/PurchaseOrderLine.csv": "d7ab94de9d567e2416c7162efe91b02a2617bb496d4061b3b1601d83d1bf5803",
    "data/incoming/Supplier.csv": "b1534f8634c0055ad66b8a3e2b53c0ebe74d8158696a4bf2ca9e94004583b6a0",
    "data/incoming/SupplyShipment.csv": "9eb17d7755fe2ee279dae74bda3d104e1eee0cc5bb31c30f003bb0eee8141d65",
    "data/incoming/SupplyShipmentLine.csv": "48eed9db8fc053cf832d533492b69aa5fe1d027b8aa3864844d27c76e231cce9",
    "data/productInventory.csv": "57f328f84737b6dcaad56af8bbd47c6694c1ad11b371316742082e1d2cc4e8b3",
    "data/recovery/names.csv": "1b5d8d538a4f0c706f32e60012a318145287f8907dfd596ee8c02d82c93bf356",
    "data/recovery/order_lines.csv": "9e22d231b7eafaef55accf3d80bc108e50d388ce4826f106f6fcc4937e7d87b9",
    "data/recovery/recipes.csv": "ddb6f5eacb4a1d44f85a387d407a58bdcc9f6f23853bc21a35d45672a90e297b",
}

# Upstream columns project onto the native SCO columns in the same order.
INCOMING = {
    "Carrier": ("carriers", "ID Name Type Status", "uid name type status"),
    "Location": ("locations", "ID Name Type Status Street City State Country Zip Coordinates",
                 "uid name type status street city stateProvince country postalCode coordinates"),
    "Product": ("products", "ID Name Type Category Family", "uid name type productCategory productFamily"),
    "Supplier": ("suppliers", "ID Name Type Status PrimaryLocation", "uid name type status primaryLocationId"),
    "PurchaseOrder": ("purchaseOrders", "ID SupplierId Status PlacedDate ShipTo OrderValue ValueCurrency RequestShipDate RequestedDeliveryDate",
                      "uid supplierId orderStatus orderPlacedDate shipToLocationId orderValue orderCurrency requestedShipDate requestedDeliveryDate"),
    "PurchaseOrderLine": ("purchaseOrderLines", "ID OrderId lineNumber ProductId Quantity UoM Status Value Currency",
                          "uid purchaseOrderId lineNumber productId quantity unitOfMeasure status value valueCurrency"),
    "SupplyShipment": ("supplyShipments", "ID SupplierId Status CarrierID OriginId DestinationId ShipDate ETA DeliveryDate RequestedDeliveryDate CommittedDeliveryDate",
                       "uid supplierId status carrierId originLocationId destinationLocationId actualShipDate estimatedTimeOfArrival actualTimeOfArrival requestedTimeOfArrival committedTimeOfArrival"),
    "SupplyShipmentLine": ("supplyShipmentLines", "ID ShipmentId lineNumber OrderLineId OrderId OrderLineNumber ProductId Quantity UoM",
                           "uid supplyShipmentId lineNumber purchaseOrderLineId purchaseOrderId purchaseOrderLineNumber productId quantityShipped unitOfMeasure"),
}


def csv_bytes(header, rows):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def records(dataset, stem):
    with (dataset / (stem + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def project(rows, columns):
    return ([row[key] for key in columns] for row in rows)


def make_outputs(dataset):
    sources = {table: records(dataset, spec[0]) for table, spec in INCOMING.items()}
    shipments, lines = sources["SupplyShipment"], sources["SupplyShipmentLine"]
    order_ids = {r["OrderId"] for r in lines}
    order_line_ids = {r["OrderLineId"] for r in lines}
    orders = sources["PurchaseOrder"] = [r for r in sources["PurchaseOrder"] if r["ID"] in order_ids]
    order_lines = sources["PurchaseOrderLine"] = [r for r in sources["PurchaseOrderLine"] if r["ID"] in order_line_ids]
    location_ids = ({r["OriginId"] for r in shipments} | {r["DestinationId"] for r in shipments}
                    | {r["ShipTo"] for r in orders} | {r["PrimaryLocation"] for r in sources["Supplier"]})
    carrier_ids = {r["CarrierID"] for r in shipments}
    product_ids = {r["ProductId"] for r in lines} | {r["ProductId"] for r in order_lines}
    for table, identifiers in (("Location", location_ids), ("Carrier", carrier_ids), ("Product", product_ids)):
        sources[table] = [r for r in sources[table] if r["ID"] in identifiers]
    out = {}
    for table, (_, columns, native) in INCOMING.items():
        out["data/incoming/" + table + ".csv"] = csv_bytes(
            native.split(), project(sorted(sources[table], key=lambda r: r["ID"]), columns.split()))
    inventory = records(dataset, "productInventory")
    inv_header = ["id", "LocationId", "ProductId", "Quantity", "UoM", "ExpirationDate"]
    out["data/productInventory.csv"] = csv_bytes(inv_header, project(inventory, inv_header))
    forecast_header = "ID Product Location StartDate PeriodLength Quantity QuantityUOM".split()
    forecast = [r for r in records(dataset, "demandPlan") if (r["Product"], r["Location"], r["StartDate"][:10])
                == ("PROD002", "LOC-WARE-001", "2026-12-15")]
    out["data/basket/forecast.csv"] = csv_bytes(forecast_header, project(forecast, forecast_header))
    recipe_header = ["bomid","ProductId","ItemId","Parent Item Id","Quantity","Unit of Measure","Is Alternate","SubstituteFor"]
    recipe = [r for r in records(dataset, "BOM") if r["ProductId"] == "PROD002"]
    out["data/basket/recipe.csv"] = csv_bytes(recipe_header, project(recipe, recipe_header))
    for name, (header, rows) in extract_recovery(dataset).items():
        out["data/recovery/" + name] = csv_bytes(header, rows)
    return out


def checked_path(root, relative):
    path = root / relative
    if path.resolve() != path or path.is_symlink():
        raise ValueError(f"Refusing a linked destination for {relative}")
    return path


def prepare_contest_data(root=None):
    """Verify the cached inputs and install the same bytes as the accepted warehouse fixtures."""
    root = Path(root or ROOT).resolve(strict=True)
    dataset = fetch_verified(checked_path(root, ".contest-cache"))
    pending = []
    for name, digest in OUTPUT_SHA256.items():
        path = checked_path(root, name)
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            pending.append(name)
    if pending:
        generated = make_outputs(dataset)
        if generated.keys() != OUTPUT_SHA256.keys():
            raise ValueError("Generated contest file list differs from the expected file list")
        for name, data in generated.items():
            if hashlib.sha256(data).hexdigest() != OUTPUT_SHA256[name]:
                raise ValueError(f"Generated SHA-256 mismatch for {name}; no warehouse files installed")
        for name in pending:
            dest = checked_path(root, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".contest-", delete=False) as tmp:
                    tmp_path = Path(tmp.name)
                    tmp.write(generated[name])
                os.replace(tmp_path, dest)
            finally:
                if tmp_path is not None:
                    tmp_path.unlink(missing_ok=True)
    print(f"Verified {len(OUTPUT_SHA256)} warehouse CSV checksums; installed {len(pending)}.", flush=True)
    return root / "data"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Existing release directory to populate")
    args = parser.parse_args()
    prepare_contest_data(args.root)
