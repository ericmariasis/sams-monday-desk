"""Run the receiving write boundary without a running IRIS installation."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from promise_engine import PromiseConflict, save


class ReceiptDateTest(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("receiving_test_adapter", Path(__file__).with_name("receiving_iris.py"))
        self.adapter = importlib.util.module_from_spec(spec)
        self.iris = Mock()
        with patch.dict(sys.modules, {"iris": self.iris}):
            spec.loader.exec_module(self.adapter)
        self.receipts = []
        self.adapter.holdings = lambda _: ({"lots": []}, self.receipts)
        self.adapter.shipments = lambda: [{"id": "s", "shippedOn": "2026-12-11",
                                          "lines": [{"unit": "Each", "part": "PART002", "qty": 280, "id": "l"}]}]
        self.draft = dict(shipmentId="s", lineId="l", lotId="A3-001", qty=1, receivedOn="2027-01-15", expiry="2027-02-26")

    def post(self, **changes):
        return json.loads(self.adapter.receive("", json.dumps({**self.draft, **changes})))

    def test_late_requires_exact_date_before_either_write(self):
        for extra in ({}, {"confirmReceivedOn": "2027-01-16"}, {"confirmReceivedOn": True},
                      {"confirmReceivedOn": None}, {"confirmReceivedOn": "2027-01-15", "qty": 281},
                      {"confirmReceivedOn": "2027-02-31", "receivedOn": "2027-02-31"}):
            with self.subTest(extra=extra):
                self.assertIn(self.post(**extra)["error"], ("invalid_receipt", "receipt_conflict"))
        self.iris.sql.exec.assert_not_called()

    def test_on_time_and_last_plan_day(self):
        for day in (12, 21, 22, 28):
            with self.subTest(day=day):
                self.assertFalse(self.post(receivedOn=f"2026-12-{day}")["duplicate"])
        self.assertEqual(8, self.iris.sql.exec.call_count)

    def test_next_day_requires_review(self):
        self.assertEqual("invalid_receipt", self.post(receivedOn="2026-12-29")["error"])
        self.iris.sql.exec.assert_not_called()

    def test_late_saved_once_even_when_retry_omits_confirmation(self):
        first = self.post(confirmReceivedOn=self.draft["receivedOn"])
        self.assertFalse(first["duplicate"])
        self.assertEqual({**self.draft, "part": "PART002"}, first["receipt"])
        self.receipts.append(first["receipt"])
        self.assertTrue(self.post()["duplicate"])
        self.assertTrue(self.post(confirmReceivedOn=self.draft["receivedOn"])["duplicate"])
        self.assertEqual("receipt_conflict", self.post(qty=2)["error"])
        self.assertEqual(2, self.iris.sql.exec.call_count)


class PromiseScopeTest(unittest.TestCase):
    def test_week_cannot_skip_the_backlog(self):
        with self.assertRaisesRegex(PromiseConflict, "backlog"):
            save({}, [], [], [], dict(orderId="o", window="week", shipmentId=""))

    def test_prior_week_commitment_remains_idempotent(self):
        existing = dict(orderId="o", window="week", shipmentId="")
        self.assertTrue(save({}, [], [], [existing], existing)["duplicate"])


if __name__ == "__main__":
    unittest.main()
