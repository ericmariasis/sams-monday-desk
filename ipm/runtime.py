"""Native Hilltop case. All stock, saved holds and report history are read from SCO."""
import json
import hashlib
import subprocess
from decimal import Decimal
from pathlib import Path

from .inspection_impact import build_impact, combine_holds, pickable_lots, INSPECTION_ORDERS
from .inspection_iris import crew_report, WAREHOUSE, B01, B02
from .order_recovery import MIN_SHELF_DAYS, plan_with_promises
from .bootstrap.prepare import SHIFT_SHA256


def prepare_data(verify_receipts=False):
    """Run the packaged standard-library bootstrap without modifying IRIS until verification succeeds."""
    script = Path(__file__).with_name("bootstrap") / "prepare.py"
    command = ["python3","-B",str(script)]
    if verify_receipts:
        command.append("--verify-receipts")
    result = subprocess.run(command,stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,text=True,timeout=600)
    if result.returncode:
        raise RuntimeError("Hilltop data setup failed.\n"+result.stdout[-3000:])
    return result.stdout


def fixture():
    path = Path(__file__).with_name("local-data") / "shift.json"
    blob = path.read_bytes()
    if hashlib.sha256(blob).hexdigest() != SHIFT_SHA256:
        raise ValueError("The Hilltop snapshot no longer matches its verified SHA-256")
    return json.loads(blob)


def seed_stock():
    """Insert missing snapshot rows inside OpenShift's transaction. Never update any existing row."""
    import iris
    f = fixture()
    for table, cols, rows in (
        ("Location", ["uid","name","type","status","street","city","stateProvince","country","postalCode","coordinates"], [f["location"]]),
        ("Product", ["uid","name","type","productCategory","productFamily"], f["products"]),
    ):
        for item in rows:
            existing = next(iter(iris.sql.exec(f"SELECT name FROM SC_Data.{table} WHERE uid=?", item["uid"])),None)
            if existing:
                if existing[0] != item["name"]:
                    raise ValueError("Existing native record differs from the practice snapshot: "+item["uid"])
                continue
            occupied = [k for k in cols if item.get(k) not in (None,"")]
            iris.sql.exec(f"INSERT INTO SC_Data.{table} ({','.join(occupied)}) VALUES ({','.join('?' for _ in occupied)})",
                          *(item[k] for k in occupied))
    for row in f["inventory"]:
        lot,part,site,qty,unit,expiry=row
        existing = next(iter(iris.sql.exec("SELECT productId,siteLocationId,quantity,quantityUom,expirationDate FROM SC_Data.ProductInventory WHERE uid=?",lot)),None)
        if existing:
            if (existing[0],existing[1],Decimal(str(existing[2])),str(existing[3]).lower(),str(existing[4])[:19]) != (
                    part,site,Decimal(qty),unit.lower(),expiry[:19]):
                raise ValueError("Existing native inventory differs from the practice snapshot: "+lot)
            continue
        iris.sql.exec("INSERT INTO SC_Data.ProductInventory (uid,productId,siteLocationId,quantity,quantityUom,expirationDate) VALUES (?,?,?,?,?,?)",
                      lot,part,site,qty,unit,expiry)


def handoff(issue):
    import iris
    for lot,decision in [(B01,"can_ship"),(B02,"hold")]:
        iris.sql.exec("INSERT INTO Holiday.InspectionDecision (issueUid,lotId,decision) VALUES (?,?,?)",issue,lot,decision)


def dispatch(order_id):
    """Return actual outbound shipment lines for one dated order at this warehouse."""
    import iris
    book = fixture()["orderBook"]
    order = next((order for order in book["orders"] if order["id"] == order_id), None)
    if order is None:
        return json.dumps({"error": "unknown_dispatch_order"})
    rows = iris.sql.exec("""
        SELECT s.uid, s.actualShipDate, line.productId, line.quantityShipped, line.unitOfMeasure
        FROM SC_Data.SalesShipmentLine line
        JOIN SC_Data.SalesShipment s ON s.uid = line.salesShipmentId
        LEFT JOIN SC_Data.SalesOrderLine ol ON ol.uid = line.salesOrderLineId
        WHERE (line.salesOrderId = ? OR (NULLIF(line.salesOrderId, '') IS NULL AND ol.salesOrderId = ?))
          AND (ol.uid IS NULL OR (ol.salesOrderId = ? AND ol.productId = line.productId
               AND (NULLIF(line.salesOrderLineNumber, '') IS NULL OR ol.lineNumber = line.salesOrderLineNumber)))
          AND s.originLocationId = ? AND s.actualShipDate IS NOT NULL AND s.cancelledDateTime IS NULL
          AND UPPER(s.status) IN ('SHIPPED','DELIVERED') AND line.quantityShipped > 0
        ORDER BY s.actualShipDate, s.uid, line.lineNumber, line.uid
        """, order_id, order_id, order_id, WAREHOUSE)
    departures = []
    for shipment_id, when, product, quantity, unit in rows:
        amount = Decimal(str(quantity))
        departures.append({"shipmentId": shipment_id, "departedAt": str(when),
                           "product": product, "productName": book["names"].get(product, product),
                           "quantity": int(amount) if amount == int(amount) else float(amount), "unit": unit or ""})
    return json.dumps({"orderId": order_id, "customer": order["customer"], "departures": departures},
                      separators=(",", ":"))


def warehouse_stock_and_holds(issue, f):
    import iris
    stock = []
    native_ids = {r[0] for r in f["inventory"]}
    for lot,part,qty,unit,expiry in iris.sql.exec("SELECT uid,productId,quantity,quantityUom,expirationDate FROM SC_Data.ProductInventory WHERE siteLocationId=?",WAREHOUSE):
        if lot not in native_ids:
            raise ValueError("Additional inventory at the practice warehouse; use a fresh contest SCO instance")
        if str(unit).lower()!="each":
            raise ValueError("Unsupported inventory unit")
        n=Decimal(str(qty))
        stock.append({"id":lot,"part":part,"qty":int(n) if n==int(n) else float(n),"expiry":str(expiry)[:10]})
    if len(stock)!=len(native_ids):
        raise ValueError("A practice inventory row is missing")
    holds,others={},{}
    for uid,lot,held in iris.sql.exec("SELECT issueUid,lotId,countedHoldUnits FROM Holiday.InspectionDecision WHERE decision='hold'"):
        group=holds if uid.upper()==issue.upper() else others
        previous=group.get(lot,0)
        group[lot]=None if previous is None or held in (None,"") else previous+int(held)
    return stock, holds, others


def precautionary_holds(crew, current):
    if crew.get("activeReport") != "counted":
        return None
    for report in reversed(crew["history"]):
        if report["reportId"] == "precaution":
            return {**current, B02: report["heldUnits"]}
    raise ValueError("The saved count has no preceding precautionary report.")


def store_tickets(issue, order_id):
    """Read the current allocation without saving a crew report or pack choice."""
    f = fixture()
    stock, holds, others = warehouse_stock_and_holds(issue, f)
    def orders_with(issue_holds):
        available = pickable_lots(stock, combine_holds(issue_holds, others))
        return plan_with_promises({**f["orderBook"], "lots": available}, [], "extended")["orders"]

    rows = orders_with(holds)
    if not order_id:
        tickets = [{"orderId": row["id"], "customer": row["customer"], "shipDate": row["shipDate"],
                    "lines": row["lines"], "ready": row["ready"], "shortages": row["shortages"]}
                   for row in rows]
        return json.dumps({"issueUid": issue, "tickets": tickets}, separators=(",", ":"))
    row = next((r for r in rows if r["id"] == order_id), None)
    if row is None:
        return json.dumps({"error": "unknown_store_order"})
    bins = {B01: "B01", B02: "B02"}
    picks = []
    for pick in row["picks"]:
        item = {k: pick[k] for k in ("part", "name", "lotId", "expiry", "qty")}
        if pick["lotId"] in bins:
            item["bin"] = bins[pick["lotId"]]
        picks.append(item)
    detail = {k: row[k] for k in ("customer", "shipDate", "ready", "lines", "shortages")}
    crew = json.loads(crew_report(issue, json.dumps(f["reports"])))
    if "error" in crew:
        return json.dumps(crew)
    prior_holds = precautionary_holds(crew, holds)
    if prior_holds is not None:
        # Re-evaluate both saved holds against identical orders, stock and other inspections.
        prior = next(r for r in orders_with(prior_holds) if r["id"] == order_id)
        detail["beforeCount"] = {"ready": prior["ready"], "shortages": prior["shortages"]}
    return json.dumps({"issueUid": issue, "ticket": {**detail, "orderId": order_id, "picks": picks}},
                      separators=(",", ":"))


def ticket(issue, action, report_id, units, station=""):
    from .audit import record_edit
    f = fixture()
    body = json.dumps({"reportId":report_id,"heldUnits":int(units)}) if action=="save" else None
    previous = json.loads(crew_report(issue, json.dumps(f["reports"]))) if body else None
    crew = json.loads(crew_report(issue,json.dumps(f["reports"]),body))
    if "error" in crew:
        return json.dumps(crew)
    stock, holds, others = warehouse_stock_and_holds(issue, f)
    prior_holds = precautionary_holds(crew, holds)
    impact=build_impact({**f["orderBook"],"lots":stock}, [], [], holds, others, prior_issue_holds=prior_holds)
    order=next(t for t in impact["inspectionTickets"] if t["orderId"]==INSPECTION_ORDERS[0])
    pick=next((p for p in order["after"]["picks"] if p["part"]=="PART002"),None)
    original=next(p for p in order["before"]["picks"] if p["part"]=="PART002")
    bins={B01:"B01",B02:"B02"}
    labels=sorted(({"bin":bins[s["id"]],"lotId":s["id"],"expiry":s["expiry"]} for s in stock if s["id"] in bins),key=lambda x:x["bin"])
    if prior_holds is not None:
        comparison = impact["releaseComparison"]
        rows = []
        for t in comparison["tickets"]:
            released_pick = next((p for p in t["after"]["picks"] if p["lotId"] == B02), None)
            rows.append({"orderId": t["orderId"], "customer": t["customer"], "shipDate": t["shipDate"],
                         "lines": t["lines"], "beforeShortages": t["before"]["shortages"],
                         "releasedPick": {**released_pick, "bin": bins[B02]} if released_pick else None})
        crew["releaseImpact"] = {**comparison, "tickets": rows}
    if body:
        record_edit(previous, crew, station)
    return json.dumps({**crew,"history":[{k:r[k] for k in ("reportId","heldUnits","recordedAt")} for r in crew["history"]],
                       "orderId":order["orderId"],"shipDate":order["shipDate"],"ready":order["after"]["ready"],
                       "totalOrders":impact["total"],"readyOrders":impact["afterReady"],"barkPick":pick,"expiry":original["expiry"],
                       "shortBarkUnits":sum(s["qty"] for s in order["after"]["shortages"] if s["part"]=="PART002"),
                       "minimumShelfDays":MIN_SHELF_DAYS,"packLabels":labels},separators=(",",":"))
