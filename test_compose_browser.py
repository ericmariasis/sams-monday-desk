import io
import json
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from compose import web

UID="76BFCC45-EF81-4478-B132-EC10A1E40448"


class Native:
    def __init__(self):
        self.calls=[]
        self.phase=None
        self.choice=None

    def __call__(self, expr):
        self.calls.append(expr)
        if expr.startswith("$get"):
            return UID
        if ".Save(" in expr:
            if '"precaution",1530' in expr:
                self.phase="precaution"
            elif '"counted",1)' in expr and self.phase=="precaution":
                self.phase="counted"
            else:
                return '{"error":"quantity_does_not_match_report"}'
        if ".ChoosePack(" in expr:
            label=expr.split('"')[-2]
            if self.choice and label!=self.choice:
                return '{"error":"label_already_saved"}'
            self.choice=label
        return json.dumps({"savedPackBin":self.choice,"issueUid":UID,"activeReport":self.phase,"shipDate":"2026-12-19",
            "minimumShelfDays":22,"ready":self.phase=="counted","readyOrders":92,"shortBarkUnits":0,
            "barkPick":{"lotId":"B","expiry":"2027-01-27","qty":1},"packLabels":[
                {"lotId":"A","expiry":"2027-01-09","bin":"B01"},{"lotId":"B","expiry":"2027-01-27","bin":"B02"}]})


class BrowserTicketTest(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.native=Native()
        self.w=web.Warehouse(self.native)

    def test_live_ticket_before_after_and_reopen(self):
        self.assertFalse(self.w.request("state")["state"]["ready"])
        self.assertTrue(self.w.health())
        with self.assertRaisesRegex(web.Problem, "File the crew count"):
            self.w.request("pack",{"bin":"B02"},UID)
        self.w.request("report",{"reportId":"precaution","heldUnits":1530},UID)
        with self.assertRaisesRegex(web.Problem,"Nothing was saved"):
            self.w.request("report",{"reportId":"counted","heldUnits":2},UID)
        pending=self.w.request("report",{"reportId":"counted","heldUnits":1},UID)["state"]
        self.assertFalse(set(pending) & {"ready","barkPick","shortBarkUnits","readyOrders"})
        before=len([s for s in self.native.calls if ".Save(" in s])
        picked=self.w.request("pack",{"bin":"B01"},UID)["state"]
        self.assertTrue(picked["packChoice"]["savedInIRIS"])
        self.assertEqual(picked["packChoice"]["chosen"],"B01")
        self.assertEqual(picked["packChoice"]["assignedBin"],"B02")
        self.assertEqual([c["daysRemaining"] for c in picked["packChoice"]["calculations"]],[21,39])
        self.assertTrue(picked["ready"])
        with self.assertRaisesRegex(web.Problem,"first choice"):
            self.w.request("pack",{"bin":"B02"},UID)
        restored=web.Warehouse(self.native)
        self.assertEqual(restored.request("state")["state"],picked)
        self.assertEqual(before,len([s for s in self.native.calls if ".Save(" in s]))

    def test_import_stays_separate_from_the_actual_pick_and_can_resume(self):
        self.native.phase="counted"
        label=Path(self.folder.name)/("crunchco-label-"+UID+".txt")
        label.write_bytes(b"B01")
        web.import_rc30_choice(self.w,self.folder.name)
        self.assertFalse(label.exists())
        self.assertEqual(self.native.choice,"B01")
        archive=label.with_suffix(".txt.rc30")
        self.assertEqual(archive.read_bytes(),b"B01")
        # Simulate an interruption after the native commit and before the rename.
        archive.rename(label)
        web.import_rc30_choice(self.w,self.folder.name)
        web.import_rc30_choice(self.w,self.folder.name)
        self.assertEqual(sum(".ChoosePack(" in s for s in self.native.calls),1)

    def test_malformed_or_conflicting_rc30_label_is_never_archived(self):
        self.native.phase="counted"
        self.native.choice="B02"
        label=Path(self.folder.name)/("crunchco-label-"+UID+".txt")
        for bad in (b"bad", b"", b"B01"):
            label.write_bytes(bad)
            with self.assertRaises(ValueError):
                web.import_rc30_choice(self.w,self.folder.name)
            self.assertEqual(label.read_bytes(),bad)
            self.assertEqual(self.native.choice,"B02")

    def test_cannot_confirm_without_native_readback(self):
        self.native.phase="counted"
        raw=json.loads(self.native("State"))
        with patch.object(self.w,"call",side_effect=[raw.copy(),raw.copy()]):
            with self.assertRaisesRegex(web.Problem,"could not confirm"):
                self.w.request("pack",{"bin":"B02"},UID)

    def test_stale_and_invalid_reports_never_reach_iris(self):
        count=len(self.native.calls)
        with self.assertRaisesRegex(web.Problem,"different shift"):
            self.w.request("report",{"reportId":"precaution","heldUnits":1530},"yesterday")
        for report in ({"reportId":"arbitrary","heldUnits":1},{"reportId":"counted","heldUnits":True},{"reportId":"precaution","heldUnits":1.1},[]):
            with self.assertRaises(web.Problem):
                self.w.request("report",report,UID)
        self.assertEqual(len(self.native.calls),count)

    def test_store_and_date_filters_select_the_specific_order(self):
        tickets = [
            {"customer":"Riverbend Pharmacy","shipDate":"2026-12-19","orderId":"19",
             "ready":True,"shortages":[],
             "lines":[{"qty":1,"name":"Office Party Sharing Tray"}]},
            {"customer":"Riverbend Pharmacy","shipDate":"2026-12-20","orderId":"20",
             "ready":False,"shortages":[{"qty":1,"name":"Peppermint Bark (8 oz)"},{"qty":4,"name":"Candy <Cane>"}],
             "lines":[{"qty":2,"name":"Chocolate Deluxe Basket"},{"qty":3,"name":"Fruit & Nut Basket"}]},
            {"customer":"Riverbend Pharmacy","shipDate":"2026-12-20","orderId":"22",
             "ready":True,"shortages":[],
             "lines":[{"qty":1,"name":"Sampler <Small>"}]},
            {"customer":"Hilltop General Store","shipDate":"2026-12-20","orderId":"21",
             "ready":True,"shortages":[],
             "lines":[{"qty":1,"name":"Winter Wonderland Grand Basket"}]},
        ]
        self.assertEqual(web.search_filters("store=rIvEr&date=2026-12-20"), ("rIvEr", "2026-12-20"))
        for bad in ("date=2026-02-30", "store=one&store=two", "unknown=key"):
            with self.assertRaises(web.Problem):
                web.search_filters(bad)
        matched = web.finder_page(tickets, "rIvEr", "2026-12-20")
        self.assertIn('href="/store-tickets/20"><strong>2 × Chocolate Deluxe Basket, 3 × Fruit &amp; Nut Basket</strong>'.encode(), matched)
        self.assertIn('href="/store-tickets/22"><strong>1 × Sampler &lt;Small&gt;</strong>'.encode(), matched)
        short_link = matched.split(b'href="/store-tickets/20">', 1)[1].split(b'</a>', 1)[0]
        ready_link = matched.split(b'href="/store-tickets/22">', 1)[1].split(b'</a>', 1)[0]
        self.assertIn(b'Cannot pack yet', short_link)
        self.assertIn('Short 1 × Peppermint Bark (8 oz)'.encode(), short_link)
        self.assertIn('Short 4 × Candy &lt;Cane&gt;'.encode(), short_link)
        self.assertIn(b'Ready to ship', ready_link)
        self.assertNotIn(b'Short ', ready_link)
        self.assertIn(b'Order ending <code>20</code></small></a>', matched)
        self.assertNotIn(b'/store-tickets/19"', matched)
        self.assertNotIn(b'/store-tickets/21"', matched)
        self.assertIn(b'3 matching tickets', web.finder_page(tickets, 'river', ''))
        self.assertIn(b'3 matching tickets', web.finder_page(tickets, '', '2026-12-20'))
        self.assertIn(b'No matching tickets', web.finder_page(tickets, 'missing', ''))

    def test_lookup_dispatch_precedes_count_and_returns_to_same_dated_ticket(self):
        order = "952ac20e-b38a-42e7-b55b-53965b04a23e"
        ticket = {"orderId":order, "shipDate":"2026-12-20", "customer":"Riverbend Pharmacy",
                  "ready":False, "lines":[{"qty":1, "name":"Chocolate Deluxe Basket"}],
                  "shortages":[{"qty":1, "name":"Peppermint Bark (8 oz)"}], "picks":[]}
        record = {"orderId":order, "customer":ticket["customer"], "departures":[]}
        with patch.object(self.w, "call", side_effect=[{"issueUid": UID, "ticket":ticket}, record]) as native:
            html = self.w.dispatch_record(order, False, True)
            self.assertEqual([call.args[0] for call in native.call_args_list],
                             [f'StoreTickets("{UID}","{order}")', f'Dispatch("{order}")'])
        self.assertIn(f'/store-tickets/{order}"'.encode(), html)
        self.assertIn(f'href="/dispatch/{order}/dashboard?from=lookup">Open warehouse dashboard</a>'.encode(), html)
        self.assertIn(b'No departure recorded', html)
        state = {"reports":[{"reportId":"precaution","inspectedAt":"2026-12-14T06:45:00-05:00"}],
                 "history":[], "minimumShelfDays":22, "activeReport":None}
        dated = web.dated_ticket_page(ticket, state, record).decode()
        self.assertIn("Cannot pack yet", dated)
        self.assertIn("Short 1 × Peppermint Bark (8 oz)", dated)
        self.assertIn("Check the dispatch record for Riverbend Pharmacy · December 20, 2026", dated)
        for page in (dated, html.decode()):
            with self.subTest(page=page.partition('</title>')[0]):
                self.assertLess(page.index('1 × Chocolate Deluxe Basket'), page.index(
                    'No departure recorded' if 'Dispatch record' in page else 'Cannot pack yet'))
                self.assertIn('<time datetime="2026-12-20">December 20, 2026</time>', page)
                self.assertIn('<dt>Order ending</dt><dd>a23e</dd>', page)
                self.assertIn(f'<summary>Full order ID</summary><code>{order}</code>', page)

    def test_dispatch_keeps_order_lines_separate_from_departure_lines(self):
        order = "952ac20e-b38a-42e7-b55b-53965b04a23e"
        ticket = {"orderId":order, "shipDate":"2026-12-19", "customer":"Hilltop General Store",
                  "lines":[{"qty":2,"name":"Winter <Grand>"},{"qty":1,"name":"Nuts & Fruit"}]}
        departure = {"shipmentId":"out-1","departedAt":"2026-12-19T07:30:00","product":"Winter",
                     "quantity":1,"unit":"basket"}
        record = {"orderId":order, "customer":ticket["customer"], "departures":[departure]}
        state = {"orderId":order, "shipDate":ticket["shipDate"]}
        with patch.object(self.w, "request", return_value={"state":state}), \
                patch.object(self.w, "call", side_effect=[{"issueUid":UID, "ticket":ticket}, record]):
            page = self.w.dispatch_record(order, True).decode()
        self.assertIn('2 × Winter &lt;Grand&gt;', page)
        self.assertIn('1 × Nuts &amp; Fruit', page)
        self.assertIn('Quantity shipped · 1 basket', page)
        self.assertIn('href="/#dated-ticket"', page)

        state = {"orderId":"other", "packChoice":{"chosen":"B02"}, "releaseImpact":{"tickets":[ticket]}}
        with patch.object(self.w, "request", return_value={"state":state}), \
                patch.object(self.w, "call", return_value=record):
            page = self.w.dispatch_record(order, False).decode()
        self.assertIn('1 × Nuts &amp; Fruit', page)
        self.assertIn(f'href="/#order-{order}"', page)

    def test_dashboard_reads_only_this_native_inspection(self):
        data = {"issueUid": UID, "inspection": {"issueUid": UID}}
        with patch.object(self.w, "call", return_value=data) as native:
            with self.assertRaisesRegex(web.Problem, "warehouse was replaced"):
                self.w.dashboard("another shift")
            native.assert_not_called()
            self.assertIs(self.w.dashboard(UID), data)
            native.assert_called_once_with(f'Dashboard("{UID}")')
            data["inspection"]["issueUid"] = "a different inspection"
            with self.assertRaisesRegex(web.Problem, "could not confirm"):
                self.w.dashboard()

    def test_dashboard_and_handoff_use_live_values_and_keep_the_dispatch_context(self):
        path = "/dispatch/952ac20e-b38a-42e7-b55b-53965b04a23e/dashboard?from=lookup"
        humidity = {"value": 71, "stationId": "KCXY", "observedAt": "2026-11-30T05:56:00Z",
                    "episodeStartedAt": None, "episodeOpeningHumidityPct": None, "highThresholdPct": 85}
        snapshot = {"issueUid":UID,"asOf":"2026-12-11","gauges":{
            "expiry":{"value":25,"numerator":2,"denominator":8},
            "supplier":{"value":None,"numerator":0,"denominator":0}, "humidity":humidity},
            "inspection":{"issueUid":UID,"aisle":"A3","bin":"B02","lotId":"bark-lot",
                          "expiry":"2027-01-27","decision":"hold","activeReport":None,
                          "physicalUnits":1530,"heldUnits":1530,"availableUnits":0,"reports":[],"history":[]}}
        html = web.dashboard_page(snapshot, path).decode()
        self.assertIn('aria-valuetext="25 percent" value="25"', html)
        self.assertIn('aria-valuetext="71 percent" value="71"', html)
        self.assertIn('Reading unavailable', html)
        self.assertNotIn('data-gauge="supplier"', html)
        self.assertIn('dashboard/a3?from=lookup">Open A3 inspection', html)
        self.assertIn('b55b-53965b04a23e?from=lookup">Back to dispatch record', html)
        handoff = web.dashboard_page(snapshot, path, inspection=True).decode()
        self.assertIn('data-held="1530" data-available="0"', handoff)
        self.assertIn('Sam has yet to record a crew report.', handoff)
        self.assertIn(f'href="{path}">Back to warehouse dashboard', handoff)

    def test_handoff_reveals_the_count_only_after_sam_saves_it(self):
        path = "/dispatch/952ac20e-b38a-42e7-b55b-53965b04a23e/dashboard?from=lookup"
        precaution = {"reportId":"precaution","inspectedAt":"2026-12-14T06:45:00-05:00",
                      "finding":"Wet outer carton in B02.","heldUnits":1530}
        counted = {"reportId":"counted","inspectedAt":"2026-12-14T07:30:00-05:00",
                   "finding":"One pack had a broken seal. The other 1,529 were cleared.","heldUnits":1}
        lot = {"issueUid":UID,"aisle":"A3","bin":"B02","lotId":"bark-lot","expiry":"2027-01-27",
               "decision":"hold","activeReport":None,"physicalUnits":1530,"heldUnits":1530,
               "availableUnits":0,"reports":[precaution, counted],"history":[]}
        render = lambda: web.dashboard_page({"inspection":lot}, path, inspection=True).decode()
        secrets = ('broken seal', '1,529', '1529', '07:30')

        # A fresh whole-lot Hold with matching stock is not a saved report.
        fresh = render()
        self.assertIn('Wet outer carton in B02.', fresh)
        self.assertIn('Sam has yet to record a crew report.', fresh)
        self.assertIn('<dd>1,530</dd>', fresh)
        for secret in secrets:
            self.assertNotIn(secret, fresh)

        lot.update(activeReport="precaution", history=[{"reportId":"precaution","heldUnits":1530,
                                                        "recordedAt":"2026-12-11T02:39:57+00:00"}])
        held = render()
        self.assertIn('Saved hold: 1,530 packs. The crew count is pending.', held)
        for secret in secrets:
            self.assertNotIn(secret, held)

        lot.update(activeReport="counted", heldUnits=1, availableUnits=1529, history=[*lot["history"],
                   {"reportId":"counted","heldUnits":1,"recordedAt":"2026-12-11T02:40:05+00:00"}])
        done = render()
        self.assertIn('1 pack on hold · 1,529 available to pick.', done)
        self.assertIn('One pack had a broken seal.', done)
        self.assertIn('Wet outer carton in B02.', done)
        self.assertIn('data-saved-report="counted" data-active-report="counted" data-held="1" data-available="1529"', done)
        self.assertIn(f'<code>{UID}</code>', done)
        self.assertEqual(done, render())

    def test_local_routes_and_write_headers(self):
        # Exercise HTTP routing without binding a network socket.
        from email.message import Message
        def call(path,write=False,**headers):
            h=object.__new__(web.Handler)
            h.server=Mock(warehouse=self.w,page=b"<h1>desk</h1>")
            h.path=path
            h.headers=Message()
            for k,v in {"Host":"127.0.0.1:8888",**headers}.items():
                h.headers[k]=v
            h.send=Mock()
            h.rfile=io.BytesIO(b'{}')
            h.dispatch(write)
            return h.send.call_args.args[0]
        self.assertEqual(call("/csp/sys/UtilHome.csp"),403)
        self.assertEqual(call("/admin"),403)
        self.assertEqual(call("/does-not-exist"),404)
        dispatch = "/dispatch/952ac20e-b38a-42e7-b55b-53965b04a23e"
        with patch.object(self.w, "dispatch_record", side_effect=web.Problem(503, "Unavailable")) as lookup:
            self.assertEqual(call(dispatch, True), 404)
            lookup.assert_not_called()
            self.assertEqual(call(dispatch), 503)
            lookup.assert_called_once_with("952ac20e-b38a-42e7-b55b-53965b04a23e", False, False)
        dashboard = dispatch + "/dashboard"
        with patch.object(self.w, "dashboard", return_value={"issueUid":UID}) as load, \
                patch.object(web, "dashboard_page", return_value=b"<!doctype html>") as render:
            self.assertEqual(call(dashboard, True), 404)
            self.assertEqual(call(dashboard + "?issue=other"), 404)
            load.assert_not_called()
            self.assertEqual(call(dashboard + "/a3?from=lookup", **{"If-Match":UID}), 200)
            load.assert_called_once_with(UID)
            render.assert_called_once_with({"issueUid":UID}, dashboard + "?from=lookup", inspection=True)
        self.assertEqual(call("/healthz"),200)
        self.assertEqual(call("/",Host="outside.example"),403)
        self.assertEqual(call("/api/report",True),403)
        self.assertEqual(call("/api/report",True,Origin="https://outside.example"),403)
        self.assertEqual(call("/api/report",True,Origin="http://127.0.0.1:8888"),415)
        self.assertEqual(call("/api/report",True,Origin="http://127.0.0.1:8888",**{"Content-Type":"application/json"}),400)
        self.assertEqual(call("/api/state"),200)
        self.assertFalse(any(".Save(" in s for s in self.native.calls))

    def test_native_errors_and_template(self):
        self.assertIn(b'data-warehouse="compose"',web.page())
        with patch.object(subprocess,"run",return_value=Mock(returncode=0, stdout="SC>\nTICKET|{}\nSC>")):
            self.assertEqual(web.session("1"),"{}")
        with patch.object(subprocess,"run",return_value=Mock(returncode=0, stdout="SC>\nTICKET|\nSC>")):
            with self.assertRaises(web.Problem):
                web.session("1")


if __name__=="__main__":
    unittest.main()
