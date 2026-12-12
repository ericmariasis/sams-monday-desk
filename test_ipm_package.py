"""Check the bytes given to IPM and exercise the packaged allocation against SQL records."""
import importlib
import hashlib
import json
import sqlite3
import sys
import tarfile
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from ipm.build import build
from ipm.prepare import install_shift
from recovery_data import order_snapshot


class PrivateHilltopPackage(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        self.archive=build(self.root/"one")

    def test_cleared_broken_seal_pack_is_reheld_whatever_the_issue_resolution(self):
        from inspection_iris import B02, WAREHOUSE, reconcile_legacy_counted_releases

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            ATTACH ':memory:' AS SC_Data; ATTACH ':memory:' AS Holiday;
            CREATE TABLE SC_Data.Issue(uid,status,issueCategory,impactedObjectType,impactedObjectId,
                                      closeTime,resolutionType,resolutionNote,resolutionUser);
            CREATE TABLE SC_Data.ProductInventory(uid,siteLocationId,quantity);
            CREATE TABLE Holiday.InspectionDecision(issueUid,lotId,decision,activeCrewReport,
                                                    countedHoldUnits,decisionRevision,reviewRequired);
            CREATE TABLE Holiday.InspectionReportEvent(ID INTEGER PRIMARY KEY,issueUid,lotId,reportId,heldUnits,reportJson);
        """)
        db.execute("INSERT INTO SC_Data.ProductInventory VALUES (?,?,?)", (B02, WAREHOUSE, 1530))
        report = json.loads((Path(__file__).parent/"data/inspection/crew-reports.json").read_text(encoding="utf8"))[1]
        # A resolution field is not a pack disposition. RC29 accepted "Can ship" after one was written (revision 4).
        for issue, status, note, revision in [("open","open",None,None), ("noted","open","Seal pack: awaiting QA",None),
                                              ("closed","closed","Humidity recovered",None), ("mismatch","open",None,None),
                                              ("rc29","open","Seal pack: awaiting QA",4)]:
            db.execute("INSERT INTO SC_Data.Issue VALUES (?,?, 'WarehouseHumidityInspection','Location',?,NULL,NULL,?,NULL)",
                       (issue,status,WAREHOUSE,note))
            db.execute("INSERT INTO Holiday.InspectionDecision VALUES (?,?,'can_ship',NULL,NULL,?,NULL)",(issue,B02,revision))
            db.execute("INSERT INTO Holiday.InspectionReportEvent VALUES (NULL,?,?,'counted',1,?)",
                       (issue,B02,json.dumps({**report,"examinedUnits":1529} if issue=="mismatch" else report)))
        iris = types.SimpleNamespace(sql=types.SimpleNamespace(exec=lambda q,*args:db.execute(q,args)))
        with patch.dict(sys.modules, {"iris":iris}):
            self.assertEqual(reconcile_legacy_counted_releases(),5)
            self.assertEqual(reconcile_legacy_counted_releases(),0)
        self.assertEqual(db.execute("SELECT issueUid,decision,countedHoldUnits,decisionRevision,reviewRequired "
                                    "FROM Holiday.InspectionDecision ORDER BY issueUid").fetchall(),
                         [("closed","hold",1,2,None),("mismatch","hold",None,2,1),("noted","hold",1,2,None),
                          ("open","hold",1,2,None),("rc29","hold",1,5,None)])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM Holiday.InspectionReportEvent").fetchone(),(5,))

    def test_counted_broken_seal_pack_survives_note_closure_and_reopening(self):
        from inspection_iris import B01, B02, WAREHOUSE, crew_report, inspection_sheet, reconcile_legacy_counted_releases

        issue = "6B1E0C1F-4F5B-4D2C-9C59-2E4A3B1C0D7E"
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            ATTACH ':memory:' AS SC_Data; ATTACH ':memory:' AS Holiday;
            CREATE TABLE SC_Data.Issue(uid,status,issueCategory,impactedObjectType,impactedObjectId,
                                      closeTime,resolutionType,resolutionNote,resolutionUser);
            CREATE TABLE SC_Data.Product(uid,name);
            CREATE TABLE SC_Data.ProductInventory(uid,siteLocationId,productId,quantity);
            CREATE TABLE Holiday.InspectionDecision(issueUid,lotId,decision,activeCrewReport,countedHoldUnits,decisionRevision,reviewRequired);
            CREATE TABLE Holiday.InspectionReportEvent(ID INTEGER PRIMARY KEY,issueUid,lotId,reportId,heldUnits,recordedAt,reportJson);
            CREATE TABLE Holiday.InspectionChange(ID INTEGER PRIMARY KEY,issueUid,lotId,reportEventId,deskLabel,changesJson,UNIQUE(issueUid,lotId,reportEventId));
        """)
        db.execute("INSERT INTO SC_Data.Issue VALUES (?,'open','WarehouseHumidityInspection','Location',?,NULL,NULL,NULL,NULL)",(issue,WAREHOUSE))
        db.execute("INSERT INTO SC_Data.Product VALUES ('PART002','Peppermint bark')")
        for lot, qty, decision in [(B01,880,"can_ship"),(B02,1530,"hold")]:
            db.execute("INSERT INTO SC_Data.ProductInventory VALUES (?,?,'PART002',?)",(lot,WAREHOUSE,qty))
            db.execute("INSERT INTO Holiday.InspectionDecision VALUES (?,?,?,NULL,NULL,1,NULL)",(issue,lot,decision))
        root = Path(__file__).parent/"data/inspection"
        plan = (root/"lots.json").read_text(encoding="utf8")
        reports = (root/"crew-reports.json").read_text(encoding="utf8")
        iris = types.SimpleNamespace(sql=types.SimpleNamespace(exec=lambda q,*args:db.execute(q,args)))
        def sheet(decision=None):
            rev = b02(json.loads(inspection_sheet(issue,plan)))["revision"] if decision else None
            body = None if decision is None else json.dumps({"lotId":B02,"decision":decision,"revision":rev})
            return json.loads(inspection_sheet(issue,plan,body))
        def b02(result):
            return next(lot for lot in result["lots"] if lot["lotId"] == B02)
        def stock(result):
            lot = b02(result)
            return lot["decision"], lot["physicalUnits"], lot["effectiveHeldUnits"], lot["availableUnits"], lot["quarantinedUnits"]
        def issue_fields(**fields):
            db.execute("UPDATE SC_Data.Issue SET " + ",".join(f"{k}=?" for k in fields) + " WHERE uid=?",
                       (*fields.values(), issue))
        counted = ("hold", 1530, 1, 1529, 1)
        with patch.dict(sys.modules, {"iris":iris}):
            for name, units in [("precaution",1530),("counted",1)]:
                crew_report(issue,reports,json.dumps({"reportId":name,"heldUnits":units}))
            self.assertEqual(stock(sheet()), counted)
            issue_fields(resolutionNote="Seal pack: awaiting QA")
            self.assertEqual(sheet("can_ship")["error"], "damaged_pack_held")
            issue_fields(status="closed", closeTime="2026-12-14 16:00:00", resolutionType="manual", resolutionUser="lead")
            self.assertEqual(stock(sheet()), counted)
            self.assertEqual(sheet("can_ship")["error"], "inspection_issue_closed")
            issue_fields(status="open")
            self.assertEqual(sheet("can_ship")["error"], "damaged_pack_held")
            self.assertEqual(stock(sheet()), counted)
            # The RC29 save the reopening allowed, then the upgrade and a repeated upgrade.
            db.execute("UPDATE Holiday.InspectionDecision SET decision='can_ship',activeCrewReport=NULL,countedHoldUnits=NULL,"
                       "decisionRevision=decisionRevision+1 WHERE issueUid=? AND lotId=?",(issue,B02))
            self.assertEqual(stock(sheet())[3], 1530)
            self.assertEqual((reconcile_legacy_counted_releases(), reconcile_legacy_counted_releases()), (1, 0))
            self.assertEqual(stock(sheet()), counted)
            reheld = sheet("hold")
            self.assertEqual(stock(reheld), ("hold", 1530, 1530, 0, 1))
            self.assertEqual(sheet("can_ship")["error"], "damaged_pack_held")
            self.assertEqual(reconcile_legacy_counted_releases(), 0)
            self.assertEqual(stock(sheet()), ("hold", 1530, 1530, 0, 1))
        self.assertEqual([r[0] for r in db.execute("SELECT reportId FROM Holiday.InspectionReportEvent ORDER BY ID")],
                         ["precaution","counted"])

    def test_legacy_decision_revisions_survive_crew_writes_and_whole_lot_rehold(self):
        from inspection_iris import B01, B02, WAREHOUSE, crew_report, inspection_sheet

        issue = "43F31AE0-62B4-4350-BED2-B0FF2B46E42C"
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            ATTACH ':memory:' AS SC_Data; ATTACH ':memory:' AS Holiday;
            CREATE TABLE SC_Data.Issue(uid,status,issueCategory,impactedObjectType,impactedObjectId,
                                      closeTime,resolutionType,resolutionNote,resolutionUser);
            CREATE TABLE SC_Data.Product(uid,name);
            CREATE TABLE SC_Data.ProductInventory(uid,siteLocationId,productId,quantity);
            CREATE TABLE Holiday.InspectionDecision(issueUid,lotId,decision,activeCrewReport,countedHoldUnits,decisionRevision,reviewRequired);
            CREATE TABLE Holiday.InspectionReportEvent(ID INTEGER PRIMARY KEY,issueUid,lotId,reportId,heldUnits,recordedAt,reportJson);
            CREATE TABLE Holiday.InspectionChange(ID INTEGER PRIMARY KEY,issueUid,lotId,reportEventId,deskLabel,changesJson,UNIQUE(issueUid,lotId,reportEventId));
        """)
        db.execute("INSERT INTO SC_Data.Issue VALUES (?,'open','WarehouseHumidityInspection','Location',?,NULL,NULL,NULL,NULL)",(issue,WAREHOUSE))
        db.execute("INSERT INTO SC_Data.Product VALUES ('PART002','Peppermint bark')")
        for lot, qty, decision in [(B01,880,"can_ship"),(B02,1530,"hold")]:
            db.execute("INSERT INTO SC_Data.ProductInventory VALUES (?,?,'PART002',?)",(lot,WAREHOUSE,qty))
            db.execute("INSERT INTO Holiday.InspectionDecision VALUES (?,?,?,NULL,NULL,NULL,NULL)",(issue,lot,decision))
        root = Path(__file__).parent/"data/inspection"
        plan = (root/"lots.json").read_text(encoding="utf8")
        reports = (root/"crew-reports.json").read_text(encoding="utf8")
        iris = types.SimpleNamespace(sql=types.SimpleNamespace(exec=lambda q,*args:db.execute(q,args)))
        def sheet(decision=None, rev=None):
            body = None if decision is None else json.dumps({"lotId":B02,"decision":decision,"revision":rev})
            return json.loads(inspection_sheet(issue,plan,body))
        def b02(result):
            return next(lot for lot in result["lots"] if lot["lotId"] == B02)
        with patch.dict(sys.modules, {"iris":iris}):
            self.assertEqual(b02(sheet())["revision"],1)
            for name, units in [("precaution",1530),("counted",1)]:
                result = json.loads(crew_report(issue,reports,json.dumps({"reportId":name,"heldUnits":units})))
                self.assertEqual(result["activeReport"],name)
            current = b02(sheet())
            self.assertEqual((current["revision"],current["availableUnits"],current["quarantinedUnits"]),(3,1529,1))
            self.assertEqual(sheet("hold",1)["error"],"stale_inspection_decision")
            self.assertEqual(sheet("can_ship",3)["error"],"damaged_pack_held")
            reheld = sheet("hold",3)
            self.assertEqual((b02(reheld)["revision"],b02(reheld)["availableUnits"]),(4,0))
            self.assertEqual(sheet("hold",3),reheld)
            self.assertEqual(sheet("hold",1)["error"],"stale_inspection_decision")
            self.assertEqual(sheet("can_ship",4)["error"],"damaged_pack_held")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM Holiday.InspectionReportEvent").fetchone(), (2,))

    def test_reproducible_and_manifest_owns_every_runtime(self):
        self.assertEqual(self.archive.read_bytes(),build(self.root/"two").read_bytes())
        digest=hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.assertEqual(self.archive.with_suffix(".tgz.sha256").read_text().strip().split(),
                         [digest,self.archive.name])
        with tarfile.open(self.archive) as tgz:
            names=set(tgz.getnames())
            root=Path(__file__).resolve().parent
            for member,source in (("APPLICATION-LICENSE.txt","LICENSE"),("DATA-LICENSE.txt","data/LICENSE")):
                self.assertEqual(tgz.extractfile("python/crunchco_hilltop_v1/"+member).read(),
                                 (root/source).read_bytes().replace(b"\r\n",b"\n"))
            m=ET.fromstring(tgz.extractfile("module.xml").read()).find(".//Module")
            self.assertEqual(set("src/cls/"+item.attrib["Name"][:-4].replace(".","/")+".cls" for item in m.findall("Resource")),
                             {p for p in names if p.endswith(".cls")})
            copy=m.find("FileCopy")
            self.assertEqual(copy.attrib["Target"],"${mgrdir}python/crunchco_hilltop_v1/")
            self.assertEqual(names-{"module.xml"}-{p for p in names if p.endswith(".cls")},
                             {p for p in names if p.startswith(copy.attrib["Name"])})
            self.assertTrue(all(t.isreg() and not t.name.startswith("/") and ".." not in Path(t.name).parts for t in tgz))
            self.assertFalse(any(p.endswith((".log",".pyc",".tgz")) for p in names))
            self.assertFalse(any(p.endswith((".csv","/shift.json")) for p in names))
            self.assertIn("python/crunchco_hilltop_v1/bootstrap/data/contest-lock.json",names)
            self.assertIn("python/crunchco_hilltop_v1/bootstrap/crew-reports.json",names)

    def test_changed_local_shift_rejected_before_reading_or_fetching_data(self):
        work=self.root/"wrong";work.mkdir()
        (work/"shift.json").write_text("{}")
        with self.assertRaisesRegex(ValueError,"pinned SHA-256"):
            install_shift(work,None,None,None)

    def test_receipt_import_preserves_null_timestamps_and_existing_receipts(self):
        source = [
            ["uid", "requestedDate", "actualTimeOfArrival"],
            ["corrected", "2026-12-01", "2026-12-03 09:00:00"],
            ["open", "2026-12-01", ""],
            ["received", "2026-12-01", "2026-12-02 09:00:00"],
            ["open", "2026-12-01", ""],
        ]
        statements = []
        def new_statement():
            statement = Mock()
            statement._Prepare.return_value = 1
            statement._Execute.return_value._SQLCODE = 0
            statements.append(statement)
            return statement
        statement_class = types.SimpleNamespace(_New=new_statement)
        existing = {"corrected"}
        packaged = self.root / "one/module/python"
        with patch.dict(sys.modules), patch.object(sys, "path", [str(packaged), *sys.path]):
            dashboard = importlib.import_module("crunchco_hilltop_v1.dashboard")
            for _ in range(2):
                dashboard.insert_missing_records("SupplyShipment", iter(source), existing, statement_class)
        self.assertEqual(len(statements), 2)
        for statement, pattern, values in [
            (statements[0], "?,?,NULL", ("open", "2026-12-01")),
            (statements[1], "?,?,?", ("received", "2026-12-01", "2026-12-02 09:00:00")),
        ]:
            self.assertEqual(statement._SelectMode, 1)
            self.assertTrue(statement._Prepare.call_args.args[0].endswith(f"VALUES ({pattern})"))
            statement._Execute.assert_called_once_with(*values)

    def test_real_packaged_modules_reopen_both_reports_and_native_rows(self):
        # SQLite is a deterministic package test double. Separate live rehearsal uses actual IRIS.
        con=sqlite3.connect(":memory:");self.addCleanup(con.close)
        con.executescript("""
        ATTACH ':memory:' AS SC_Data; ATTACH ':memory:' AS Holiday;
        CREATE TABLE SC_Data.Location(uid TEXT PRIMARY KEY,name,type,status,street,city,stateProvince,country,postalCode,coordinates);
        CREATE TABLE SC_Data.Product(uid TEXT PRIMARY KEY,name,type,productCategory,productFamily);
        CREATE TABLE SC_Data.ProductInventory(uid TEXT PRIMARY KEY,productId,siteLocationId,quantity NUMERIC,quantityUom,expirationDate);
        CREATE TABLE SC_Data.Issue(uid TEXT PRIMARY KEY,status,issueCategory,impactedObjectType,impactedObjectId);
        CREATE TABLE Holiday.InspectionDecision(issueUid,lotId,decision,activeCrewReport,countedHoldUnits,decisionRevision INTEGER,reviewRequired);
        CREATE TABLE Holiday.InspectionReportEvent(ID INTEGER PRIMARY KEY,issueUid,lotId,reportId,heldUnits,recordedAt,reportJson);
            CREATE TABLE Holiday.InspectionChange(ID INTEGER PRIMARY KEY,issueUid,lotId,reportEventId,deskLabel,changesJson,UNIQUE(issueUid,lotId,reportEventId));
        """)
        issue="E42D870E-7E37-41EF-9D8E-E587111351A3"
        con.execute("INSERT INTO SC_Data.Issue VALUES (?, 'open','WarehouseHumidityInspection','Location','LOC-WARE-001')",(issue,))
        iris=types.SimpleNamespace(sql=types.SimpleNamespace(exec=lambda q,*a:con.execute(q,a)))
        pkg="crunchco_hilltop_v1"
        with patch.dict(sys.modules,{"iris":iris}),patch.object(sys,"path",[str(self.root/"one/module/python"),*sys.path]):
            lib=importlib.import_module(pkg+".runtime")
            data=Path(__file__).resolve().parent/"data"
            from contest_fixtures import prepare_contest_data
            def test_data(work):
                return data if (data/"recovery/order_lines.csv").is_file() else prepare_contest_data(work)
            install_shift(Path(lib.__file__).with_name("local-data"),test_data,order_snapshot,
                          data/"inspection/crew-reports.json")
            lib.seed_stock();lib.seed_stock();lib.handoff(issue)
            def store_ticket(order):
                return json.loads(lib.store_tickets(issue, order))["ticket"]

            two_baskets = "0543916a-fb4a-47d9-94e7-6843d479ce31"
            def check_finder():
                tickets = json.loads(lib.store_tickets(issue, ""))["tickets"]
                self.assertEqual(len(tickets), 200)
                riverbend = [t for t in tickets if t["customer"] == "Riverbend Pharmacy" and t["shipDate"] == "2026-12-20"]
                self.assertEqual(len(riverbend), 3)
                for summary in riverbend:
                    detail = store_ticket(summary["orderId"])
                    self.assertEqual(summary, {key: detail[key] for key in ("orderId", "customer", "shipDate", "lines", "ready", "shortages")})

            check_finder()
            self.assertNotIn("beforeCount", store_ticket(two_baskets))
            baseline=json.loads(lib.ticket(issue,"read","",""))
            self.assertEqual((baseline["readyOrders"],baseline["totalOrders"],baseline["history"]),(82,200,[]))
            self.assertEqual(json.loads(lib.ticket(issue,"save","counted","1"))["error"],"precaution_required")
            first=json.loads(lib.ticket(issue,"save","precaution","1530"))
            self.assertNotIn("beforeCount", store_ticket(two_baskets))
            self.assertEqual((first["ready"],first["shortBarkUnits"],first["availableUnits"]),(False,1,0))
            self.assertIn("error",json.loads(lib.ticket(issue,"save","counted","0")))
            last=json.loads(lib.ticket(issue,"save","counted","1"))
            check_finder()
            self.assertEqual((last["ready"],last["readyOrders"],last["physicalUnits"],last["heldUnits"],last["availableUnits"]),(True,92,1530,1,1529))
            self.assertEqual(last["barkPick"]["expiry"],"2027-01-27")
            self.assertEqual(last["barkPick"]["lotId"],"bc683e3b-468c-4cfb-856b-35bcf96d5adb")
            self.assertEqual([r["heldUnits"] for r in last["history"]],[1530,1])
            blocked = store_ticket(two_baskets)
            self.assertFalse(blocked["ready"] or blocked["beforeCount"]["ready"])
            def missing(row):
                return {line["part"]: line["qty"] for line in row["shortages"]}
            self.assertEqual(missing(blocked["beforeCount"]), {"PART001": 4, "PART002": 1})
            self.assertEqual(missing(blocked), {"PART001": 4})
            sampler = store_ticket("161c32e6-da05-4eed-9829-4207102784ac")
            self.assertTrue(sampler["ready"] and sampler["beforeCount"]["ready"])
            hilltop = store_ticket("3760cbee-dbec-426d-b4cf-cfc5b3079987")
            self.assertTrue(hilltop["ready"])
            self.assertEqual(missing(hilltop["beforeCount"]), {"PART002": 1})
            self.assertEqual(last,json.loads(lib.ticket(issue,"read","","")))
            con.execute("UPDATE SC_Data.ProductInventory SET quantity=999 WHERE uid=?",(last["lotId"],))
            with self.assertRaisesRegex(ValueError,"differs"):lib.seed_stock()
            self.assertEqual(con.execute("SELECT quantity FROM SC_Data.ProductInventory WHERE uid=?",(last["lotId"],)).fetchone()[0],999)
