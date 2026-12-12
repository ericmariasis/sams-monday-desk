"""Additional views of the same SCO supplier evidence. Never redefine the Workbench gauge."""
from datetime import date
from decimal import Decimal
from pathlib import Path

SUPPLIERS = ("Prairie Crunch Snacks", "Harvest Hollow Nut Co.")
LINE = "ef7e8486-5d9b-46f2-8157-289dcc878b64-10"


def supplier_views(query, scored_sql, warehouse, cutoff):
    # Require one paired record for each promise and estimate being compared.
    sql = """SELECT p.name, COUNT(*), SUM(r.onTime), COUNT(s.estimatedTimeOfArrival),
             SUM(CASE WHEN DATE(s.actualTimeOfArrival)<=DATE(s.estimatedTimeOfArrival) THEN 1 ELSE 0 END),
             SUM(CASE WHEN r.onTime=1 AND DATE(s.actualTimeOfArrival)>DATE(s.estimatedTimeOfArrival)
                    THEN 1 ELSE 0 END)
             FROM (""" + scored_sql + """) r
             JOIN SC_Data.Supplier p ON p.uid=r.supplierId
             JOIN SC_Data.SupplyShipment s ON r.shipmentId=s.uid
             WHERE r.destinationLocationId=? AND r.actualTimeOfArrival<? AND p.name IN (?,?)
             GROUP BY p.name"""
    # GROUP BY on IRIS may project a collation key in uppercase. Keep the display labels.
    labels = {s.casefold(): s for s in SUPPLIERS}
    stats = {labels[name.casefold()]: dict(total=int(n), promised=int(on), estimated=int(est), missedOnlyEstimate=int(missed))
             for name,n,on,known,est,missed in query(sql,warehouse,cutoff,*SUPPLIERS)
             if int(known)==int(n) and int(n)>0}
    if set(stats) != set(SUPPLIERS):
        return None
    shipment_sql = (Path(__file__).parent/"incoming_stock.sql").read_text(encoding="utf8")
    next_day = {}
    for row in query(shipment_sql, cutoff, "2026-12-13 00:00:00","PART002",warehouse,cutoff):
        if row[10]=="due_next_day":
            label = labels.get(row[1].casefold(),row[1])
            next_day[label] = next_day.get(label,0) + int(row[5])
    if set(stats)!=set(next_day):
        return None
    for name in stats:
        stats[name]["packs"] = next_day[name]
    # One purchase-order line can occur on multiple receipts. Never sum the repeated order quantity.
    lines = list(query("""SELECT po.quantity, ln.quantityShipped, s.committedTimeOfArrival, s.actualTimeOfArrival, s.uid
       FROM SC_Data.PurchaseOrderLine po
       JOIN SC_Data.SupplyShipmentLine ln ON ln.purchaseOrderLineId=po.uid
       JOIN SC_Data.SupplyShipment s ON ln.supplyShipmentId=s.uid
       WHERE po.uid=? AND s.destinationLocationId=? AND s.status='Delivered'
       AND s.actualTimeOfArrival<? ORDER BY s.actualTimeOfArrival""", LINE, warehouse, cutoff))
    result={"suppliers":[dict(name=name,**stats[name]) for name in SUPPLIERS]}
    if (len(lines)!=2 or len({x[4] for x in lines})!=2 or not all(x[2] and x[3] for x in lines)
        or len({str(x[2])[:10] for x in lines})!=1 or len({x[0] for x in lines})!=1
        or Decimal(str(lines[0][0]))!=sum(Decimal(str(x[1])) for x in lines) or any(int(x[1])<=0 for x in lines)):
        return result
    promise = date.fromisoformat(str(lines[0][2])[:10])
    days=[(date.fromisoformat(str(x[3])[:10])-promise).days for x in lines]
    result["split"]={"ordered":int(lines[0][0]),"early":sum(d<=0 for d in days),
         "onTimeQty":sum(int(x[1]) for x,d in zip(lines,days) if d<=0), "days":days[-1],
         "promised":str(promise),"completed":str(lines[-1][3])[:10],"line":LINE}
    return result

