"""Play or verify the private Hilltop case installed by IPM in a local SCO container."""
import argparse
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import re
import subprocess
import sys
from uuid import UUID


B01 = "a19888ce-e9a9-4f0a-8783-a5829e81bd03"
B02 = "bc683e3b-468c-4cfb-856b-35bcf96d5adb"
HILLTOP = "3760cbee-dbec-426d-b4cf-cfc5b3079987"
PHASES = {None: [], "precaution": [("precaution", 1530)],
          "counted": [("precaution", 1530), ("counted", 1)]}


def require(value, why):
    if not value:
        raise ValueError(why)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def quote(s):
    return '"' + s.replace('"', '""') + '"'


class Installed:
    """Every call opens a separate SC terminal session. No source is copied into IRIS."""
    def __init__(self, container):
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", container), "Invalid Docker container identifier.")
        self.container = container

    def run(self, commands):
        result = subprocess.run(["docker", "exec", "-i", self.container, "iris", "session", "IRIS", "-U", "SC"],
            input="\n".join([*commands, 'write !,"HILLTOP_END",!', "halt", ""]).encode(), capture_output=True, timeout=90)
        out = result.stdout.decode("utf-8", "replace").splitlines()
        if result.returncode or "HILLTOP_END" not in out or any("SQL_ERROR|" in x for x in out):
            diag = result.stderr.decode("utf-8", "replace") if result.returncode else "\n".join(out)
            raise RuntimeError("IRIS could not produce the requested evidence.\n"+diag[-1500:])
        return out

    def api(self, method, issue=None, report=None, units=None):
        require(method in {"OpenShift", "State", "Save"}, "Unsupported package method.")
        args = []
        if method != "OpenShift":
            args.append(quote(str(UUID(issue)).upper()))
        if method=="Save":
            require(report in ("precaution","counted") and type(units) is int, "Invalid crew decision.")
            args += [quote(report), str(units)]
        # Set first: if the call fails there must be no apparent successful JSON result.
        lines = self.run(["set answer=##class(CrunchCo.Hilltop)."+method+"("+",".join(args)+")",
                          'write !,"HILLTOP_JSON|",answer,!'])
        values = [v.partition("|")[2] for v in lines if v.startswith("HILLTOP_JSON|")]
        require(len(values)==1 and values[0], method+" returned no JSON.")
        value = json.loads(values[0])
        require(isinstance(value,dict) and "error" not in value, method+" did not return a successful shift record.")
        return value

    def native(self, issue, ship_date):
        issue = str(UUID(issue)).upper()
        ship_date=date.fromisoformat(ship_date).isoformat()
        where = " WHERE issueUid='"+issue+"'"
        qs = [
          ("issue", "SELECT uid FROM SC_Data.Issue WHERE uid='"+issue+"'", 1),
          ("stock", "SELECT uid,quantity,TO_CHAR(expirationDate,'YYYY-MM-DD'),DATEDIFF('day',{d '"+ship_date+"'},expirationDate) FROM SC_Data.ProductInventory WHERE uid IN ('"+B01+"','"+B02+"') ORDER BY uid", 4),
          ("decisions", "SELECT lotId,decision,activeCrewReport,countedHoldUnits FROM Holiday.InspectionDecision"+where+" ORDER BY lotId", 4),
          ("reports", "SELECT ID,reportId,heldUnits,recordedAt,reportJson FROM Holiday.InspectionReportEvent"+where+" AND lotId='"+B02+"' ORDER BY ID", 5),
          ("shipments","SELECT COUNT(*) FROM SC_Data.SalesShipment",1)]
        code = []
        for tag,q,n in qs:
            fields = ',"|",'.join("rs.%GetData("+str(i)+")" for i in range(1,n+1))
            code.extend(["set rs=##class(%SQL.Statement).%ExecDirect(,"+quote(q)+")",
                'if rs.%SQLCODE<0 write !,"SQL_ERROR|",rs.%Message,! halt',
                'while rs.%Next() { write !,"NATIVE|'+tag+'|",'+fields+',! }',
                'if rs.%SQLCODE<0 write !,"SQL_ERROR|",rs.%Message,! halt'])
        result = {tag:[] for tag,q,n in qs}
        sizes = {tag:n for tag,q,n in qs}
        for line in self.run(code):
            if line.startswith("NATIVE|"):
                tag,_,body = line[7:].partition("|")
                result[tag].append(body.split("|",sizes[tag]-1))
        return result


def check_state(state, issue, phase):
    require(phase in PHASES and state["activeReport"]==phase, "Wrong active crew report.")
    require(str(UUID(state["issueUid"])).upper()==issue and state["orderId"]==HILLTOP and
            state["shipDate"]=="2026-12-19", "Wrong issue or dated Hilltop ticket.")
    require(state["lotId"]==B02 and state["expiry"]=="2027-01-27", "Wrong B02 lot or expiry.")
    require(state["minimumShelfDays"]==22 and sorted((p["bin"],p["lotId"],p["expiry"]) for p in state["packLabels"])==
            [("B01",B01,"2027-01-09"),("B02",B02,"2027-01-27")], "Incorrect pack labels or shelf-life minimum.")
    counted = phase=="counted"
    require((state["physicalUnits"],state["heldUnits"],state["availableUnits"]) ==
            ((1530,1,1529) if counted else (1530,1530,0)), "Incorrect physical, held or available packs.")
    require((state["readyOrders"],state["totalOrders"])==((92 if counted else 82),200),
            "Unexpected number of ready orders.")
    require(state["ready"] is counted and state["shortBarkUnits"]==(0 if counted else 1), "Hilltop ticket status or shortage differs.")
    pick = state["barkPick"]
    if counted:
        require(bool(pick) and (pick["part"],pick["lotId"],pick["expiry"],pick["qty"])==
                ("PART002",B02,"2027-01-27",1), "The ready ticket must pick one January 27 B02 bark pack.")
    else:
        require(pick is None, "A held bark pack appeared on the short ticket.")
    require([(e["reportId"],e["heldUnits"]) for e in state["history"]]==PHASES[phase], "Unexpected crew history.")
    reports=state["reports"]
    require([(r["reportId"],r["lotId"],r["heldUnits"],r["examinedUnits"],r["affectedUnits"],r["remainderCleared"]) for r in reports]==
            [("precaution",B02,1530,0,None,False),("counted",B02,1,1530,1,True)], "Unexpected crew report facts.")


def check_sql(rows, state, issue, phase):
    require(len(rows["issue"])==1 and rows["issue"][0][0].upper()==issue, "Native SCO inspection issue was not found.")
    require([(k,Decimal(v)) for k,v,exp,days in rows["stock"]]==[(B01,880),(B02,1530)], "Native inventory no longer contains the original 880 and 1,530 packs.")
    labels=[]
    for (lot,qty,expiry,days),p in zip(rows["stock"],sorted(state["packLabels"],key=lambda x:x["bin"])):
        remaining=(date.fromisoformat(expiry)-date.fromisoformat(state["shipDate"])).days
        require((lot,expiry)==(p["lotId"],p["expiry"]) and int(days)==remaining,
                "Native expiry or shelf-life calculation disagrees with the actual label.")
        labels.append({"bin":p["bin"],"lotId":lot,"expiry":expiry,"daysRemaining":remaining,
                       "meetsMinimum":remaining>=state["minimumShelfDays"]})
    require([(p["daysRemaining"],p["meetsMinimum"]) for p in labels]==[(21,False),(39,True)], "Wrong eligibility for the two labels.")
    require(rows["decisions"]==[[B01,"can_ship","",""],[B02,"hold",phase or "","1" if phase=="counted" else ""]],
            "Native lot decisions disagree with the ticket.")
    require(len(rows["reports"])==len(state["history"]), "Native audit length disagrees with the reopened history.")
    actual=[]
    for row,h in zip(rows["reports"],state["history"]):
        rowid,report,qty,when,doc=row
        require((report,int(qty),when)==(h["reportId"],h["heldUnits"],h["recordedAt"]) and when,
                "A saved report differs from its native audit record.")
        evidence=json.loads(doc)
        require(evidence==next(r for r in state["reports"] if r["reportId"]==report), "Original crew evidence changed.")
        actual.append({"row":int(rowid),"reportId":report,"heldUnits":int(qty),"recordedAt":when,"document":evidence})
    require(len(rows["shipments"])==1, "Native shipment count missing.")
    return {"inventory":{k:int(Decimal(v)) for k,v,_,_ in rows["stock"]},"salesShipmentCount":int(rows["shipments"][0][0]),
            "labels":labels,"minimumShelfDays":state["minimumShelfDays"],
            "lotDecisions":rows["decisions"],"events":actual}


def show(state):
    print(f"Hilltop General Store | December 19 | order {state['orderId']}",flush=True)
    print("Ready to ship. Pick 1 peppermint bark from B02, expiring January 27." if state["ready"]
          else "One peppermint bark short. No bark pack is available for this ticket.",flush=True)
    print(f"B02 has {state['physicalUnits']:,} physical packs, {state['heldUnits']:,} held and "
          f"{state['availableUnits']:,} available. {state['readyOrders']} of {state['totalOrders']} orders ready.",flush=True)


def ask_count(report, read):
    print(report["finding"],flush=True)
    while True:
        value=read("How many packs should Sam leave on hold? ").strip()
        if value.isascii() and value.isdigit() and len(value)<=9 and int(value)==report["heldUnits"]:
            return int(value)
        print("That quantity does not match the crew's count. Nothing was saved. Read the finding and try again.",flush=True)


def verify(sco, issue=None, evidence=None, walk=False, observe=False, *, reader=input, _client=None):
    """Run against the installed native module. A completed primary case is reopened without writes."""
    db=Installed(sco) if _client is None else _client
    if issue is None:
        require(not observe,"Pass --issue with --observe so a read-only check cannot create a shift.")
        issue=db.api("OpenShift")["issueUid"]
    issue=str(UUID(issue)).upper()
    before=db.api("State",issue)
    initial=before["activeReport"]
    require(initial in PHASES,"Unrecognized crew report.")
    proof={"container":sco,"namespace":"SC","issueUid":issue,"startedUtc":utc(),
           "mode":"observe" if observe else {None:"full","precaution":"resume-count","counted":"reopen-only"}[initial],
           "stages":[]}
    def record(label,s,phase):
        check_state(s,issue,phase)
        native=check_sql(db.native(issue,s["shipDate"]),s,issue,phase)
        if initial is None and not observe:
            require(native["salesShipmentCount"]==0,"Expected zero native sales shipments in this fresh package rehearsal.")
        if proof["stages"]:
            prev=proof["stages"][-1]["native"]
            require((prev["inventory"],prev["salesShipmentCount"])==(native["inventory"],native["salesShipmentCount"]),
                    "Physical stock or the shipment count changed between decisions.")
            require(prev["events"]==native["events"][:len(prev["events"])],"A previously saved native event changed.")
        proof["stages"].append({"stage":label,"observedUtc":utc(),"ticket":s,"native":native})
        name={"before":"Opening ticket","existing-precaution":"Previously saved precautionary hold",
              "existing-counted":"Previously saved crew count","precaution":"After the wet-carton report",
              "counted":"After the crew count","reopen":"Ticket reopened in a new IRIS session"}[label]
        print("\n"+name,flush=True)
        show(s)
    record("before" if initial is None else "existing-"+initial,before,initial)
    state=before
    if not observe and initial is None:
        if walk:
            print(state["reports"][0]["finding"],flush=True)
            reader("Press Enter to record the precautionary hold of all 1,530 packs. ")
        state=db.api("Save",issue,"precaution",1530)
        record("precaution",state,"precaution")
    if not observe and initial!="counted":
        if walk:
            reader("Will Hilltop still need a shortage call? Make your prediction, then press Enter for the crew count. ")
            units=ask_count(next(r for r in state["reports"] if r["reportId"]=="counted"), reader)
        else:
            units=1
        state=db.api("Save",issue,"counted",units)
        record("counted",state,"counted")
    again=db.api("State",issue)
    require(again==state,"The reopened ticket or its saved reports differ from the preceding view.")
    record("reopen",again,state["activeReport"])
    persisted=proof["stages"][-1]["native"]
    print(f"At shipment on {again['shipDate']}, IRIS requires at least {persisted['minimumShelfDays']} days.",flush=True)
    for label in persisted["labels"]:
        print(f"{label['bin']} expires {label['expiry']}: {label['daysRemaining']} days left"
              f" ({'qualifies' if label['meetsMinimum'] else 'too early'}).",flush=True)
    print(f"Native sales shipments: {persisted['salesShipmentCount']} (unchanged).",flush=True)
    proof["pass"]=True
    proof["finishedUtc"]=utc()
    if evidence:
        out=Path(evidence);out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"PASS ({proof['mode']}). Reopened the same ticket and matched its saved history to native SQL.",flush=True)
    return proof


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("container",help="Name or ID of the local SCO container with CrunchCo.Hilltop installed in SC")
    p.add_argument("--issue",help="An existing issue UUID; otherwise reopen the package's primary shift")
    p.add_argument("--evidence",type=Path,help="Optional private path for JSON evidence")
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--walk",action="store_true",help="Pause at the reports and let the judge enter the counted hold")
    mode.add_argument("--observe",action="store_true",help="Read an existing issue twice without saving crew reports")
    args=p.parse_args()
    try:
        verify(args.container,args.issue,args.evidence,args.walk,args.observe)
    except (ValueError,RuntimeError,KeyError,EOFError,OSError,subprocess.SubprocessError) as exc:
        sys.exit(f"Verification incomplete: {exc}")

if __name__=="__main__":
    main()
