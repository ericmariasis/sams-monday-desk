"""A saved forecast must go stale even if two edits cancel out in the ready count."""
from copy import deepcopy
from ipaddress import ip_network
import unittest

from receiving_queue import forecast_revision
from start_hilltop_network import choose_subnet


class CallSheetTest(unittest.TestCase):
    def setUp(self):
        self.source = dict(lots=[dict(id="b", qty=1), dict(id="a", qty=2)], orders=[dict(id="t")])
        self.shipments = [dict(id="golden", lines=[dict(qty=430)])]
        self.receipts = [dict(id="r1", qty=10)]
        self.promises = [dict(orderId="t", shipDate="2026-12-17")]
        self.args = [self.source, self.shipments, self.receipts, self.promises]

    def test_stable_read(self):
        fresh = deepcopy(self.args)
        fresh[0]["lots"].reverse()
        self.assertEqual(forecast_revision(*self.args), forecast_revision(*fresh))
        self.assertEqual(self.source["lots"][0]["id"], "b")

    def test_changed_inputs(self):
        saved = forecast_revision(*self.args)
        for i in range(5):
            new = deepcopy(self.args)
            if i == 0:
                new[0]["lots"][0]["qty"] += 1
                new[0]["lots"][1]["qty"] -= 1
            elif i == 1:
                new[1][0]["lines"][0]["qty"] -= 1
            elif i == 2:
                new[2][0]["qty"] += 1
            elif i == 3:
                new[3][0]["shipDate"] = "2026-12-18"
            else:
                new[0]["orders"][0]["id"] = "another"
            with self.subTest(input=i):
                self.assertNotEqual(saved, forecast_revision(*new))

    def test_full_docker_pool(self):
        self.assertEqual(choose_subnet([ip_network("198.18.0.0/27"), ip_network("::/0")]),
                         "198.18.0.32/28")
        with self.assertRaises(RuntimeError):
            choose_subnet([ip_network("198.18.0.0/15")])

