import csv
from pathlib import Path
DATA=Path(__file__).parent/'data'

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
