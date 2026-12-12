"""Synthetic dispatch fixtures. These tests make no requests and record no departures."""
import threading
import unittest
from unittest.mock import Mock
from uuid import uuid4

from compose.web import Warehouse, Problem


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.order = str(uuid4())
        self.w = Warehouse.__new__(Warehouse)
        self.w.issue = "TEST"
        self.w.lock = threading.RLock()
        self.w.request, self.w.store_tickets, self.w.call = Mock(), Mock(), Mock()
        self.w.request.return_value = {"state": {
            "issueUid":"TEST", "reports":[{"reportId":"precaution","inspectedAt":"2026-12-14T06:45:00-05:00"}],
            "history":[], "activeReport":None, "minimumShelfDays":22}}
        self.w.store_tickets.return_value = {"orderId":self.order, "shipDate":"2026-12-20",
            "customer":"Corner & Shop", "ready":True, "picks":[], "shortages":[],
            "lines":[{"product":"A","qty":2,"name":"Classic"}, {"product":"B","qty":1,"name":"Deluxe"}]}
        self.record = {"orderId":self.order, "customer":"Corner & Shop", "departures":[]}
        self.w.call.return_value = self.record

    def shipment(self, product, quantity=1, **other):
        self.record["departures"].append({"product":product, "quantity":quantity,
            "unit":"Each", "departedAt":"2026-12-20", "shipmentId":str(uuid4()), **other})

    def page(self):
        body = self.w.dated_ticket(self.order).decode()
        self.w.call.assert_called_with(f'Dispatch("{self.order}")')
        self.assertIn("Corner &amp; Shop", body)
        self.assertEqual(body.count("Live IRIS"),1)
        self.assertNotIn("Dispatch · Live IRIS",body)
        self.assertLess(body.index("Both checks use this order in your IRIS practice warehouse."),body.index('id="pack"'))
        self.assertLess(body.index('id="pack"'),body.index('id="depart"'))
        return body

    def test_empty_success(self):
        body=self.page()
        self.assertIn("Shipment unconfirmed",body)
        self.assertIn("Ready to ship",body)
        self.assertNotIn("has not shipped",body)
        self.assertIn("We can pack your order now. I can’t confirm shipment because our warehouse has no departure on file.",body)
        self.assertNotIn("hasn’t left",body)

    def test_timeout_keeps_ticket_and_retries(self):
        self.w.call.side_effect = [TimeoutError(),self.record]
        body=self.page()
        self.assertIn("Dispatch check unavailable",body)
        self.assertIn("Ready to ship",body)
        self.assertNotIn("No departure recorded",body)
        self.assertNotIn("Shipment unconfirmed",body)
        self.assertIn("I can’t confirm shipment right now. I’ll check with dispatch.",body)
        self.assertNotIn("no departure on file",body)
        self.assertIn("Shipment unconfirmed",self.page())

    def test_unverified_data_never_looks_empty(self):
        for response in (None,{},dict(self.record,orderId=str(uuid4())),
                         dict(self.record,customer="Other"),dict(self.record,departures=[{}]),
                         dict(self.record,error="failed"),dict(self.record,departures=None)):
            with self.subTest(response=response):
                self.w.call.return_value=response
                body=self.page()
                self.assertIn("Dispatch check unavailable",body)
                self.assertNotIn("No departure recorded",body)

    def test_partial_including_repeated_basket(self):
        self.shipment("A")
        self.shipment("A")
        body=self.page()
        self.assertIn("Partially shipped",body)
        self.assertNotIn("Ready to ship",body)
        self.assertIn("Part of your order has shipped.",body)
        self.assertNotIn("no departure on file",body)

    def test_full_requires_every_product(self):
        self.shipment("B")
        self.shipment("A",2)
        body=self.page()
        self.assertIn('id="depart">Shipped</h2>',body)
        self.assertIn("Our warehouse recorded a shipment for every basket in your order.",body)
        self.assertNotIn("Ready to ship",body)

    def test_quantity_or_unit_requires_review(self):
        for qty,unit in ((0,"Each"),(2,"case"),(1,""),(1.2,"Each"),(3,"Each")):
            with self.subTest(qty=qty,unit=unit):
                self.record["departures"].clear()
                self.shipment("A",qty,unit=unit)
                page=self.page()
                self.assertIn("Check shipment quantities",page)
                self.assertIn("I need to check which quantities shipped.",page)

    def test_reply_matches_shortage_without_guessing(self):
        ticket=self.w.store_tickets.return_value
        ticket["ready"]=False
        ticket["shortages"]=[{"name":"Peppermint Bark (8 oz)","part":"PART002","qty":1}]
        self.assertIn("We’re short one 8 oz pack of peppermint bark",self.page())
        ticket["shortages"].append({"name":"Candy Canes","part":"C","qty":4})
        self.assertIn("We’re missing some items",self.page())
        self.assertNotIn("We’re short one 8 oz pack",self.page())

    def test_return_links_and_no_saved_count(self):
        body=self.page()
        self.assertIn('href="/">Return to the B02 inspection shift',body)
        self.assertNotIn("Hilltop",body)
        self.assertNotIn('href="/ticket"',body)
        self.assertNotIn("broken seal",body)
        self.assertNotIn("1,529",body)

    def test_hilltop_keeps_its_own_return_link(self):
        self.w.request.return_value["state"]["orderId"]=self.order
        self.w.store_tickets.return_value["customer"]="Hilltop General Store"
        self.record["customer"]="Hilltop General Store"
        body=self.w.dated_ticket(self.order).decode()
        self.assertIn('href="/">Return to Hilltop',body)
        self.assertNotIn('Return to the B02 inspection shift',body)

    def test_unknown_basket_unit_needs_review(self):
        self.shipment("A",2,unit="basket")
        self.shipment("B")
        self.assertIn("Check shipment quantities",self.page())

    def test_no_mismatched_ticket(self):
        self.w.store_tickets.return_value["orderId"]=str(uuid4())
        with self.assertRaises(Problem):
            self.page()
        self.w.call.assert_not_called()

    def test_shelf_life_per_ship_date(self):
        t=self.w.store_tickets.return_value
        t["picks"]=[{"lotId":"x","name":"Bark","bin":"B02","qty":1,"expiry":"2027-01-27"}]
        self.assertIn("38 days left",self.page())
        t["shipDate"]="2026-12-19"
        self.assertIn("39 days left",self.page())


if __name__=="__main__":
    unittest.main()
