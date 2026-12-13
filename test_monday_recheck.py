"""Read-only planning, promise priority and shelf-life boundaries."""
from copy import deepcopy
from datetime import date
import unittest

from inspection_iris import B02
from monday_recheck import compare, _add_dispatch
from order_recovery import AS_OF, plan
from recovery_data import DATA, source


def one_order():
    return {"orders": [{"id": "A", "customer": "Hilltop", "committed": AS_OF, "requested": AS_OF,
                        "lines": [{"product": "basket", "qty": 1}]}],
            "recipes": {"basket": [{"part": "bar", "qty": 1}]},
            "names": {"basket": "Deluxe", "bar": "Peppermint bark"},
            "lots": [{"id": "first", "part": "bar", "expiry": "2027-01-02", "qty": 1},
                     {"id": "next", "part": "bar", "expiry": "2027-01-05", "qty": 1}]}


class Recheck(unittest.TestCase):
    def test_dispatch_is_independent_of_packing(self):
        tickets = compare(one_order())["tickets"]
        tickets[0]["lines"].append({"product": "extra", "qty": 1})
        first = ("A", None, "10", None, "basket", None, "S1", "2026-12-13", 1, "Each")
        linked = (None, "A", None, "20", "extra", "extra", "S2", "2026-12-14", 1, "EACH")
        other = ("different", None, None, None, "basket", None, "S3", "2026-12-14", 1, "EACH")
        for records, status in [([other], "empty"), ([first], "partial"),
                                ([first,linked], "full"), ([first,first], "unreconciled"),
                                ([(*first[:-1],"Case")], "unreconciled"),
                                ([(*first[:-2],0.5,"Each")], "unreconciled"),
                                ([("A","wrong",*first[2:])], "unreconciled")]:
            with self.subTest(status=status, records=records):
                _add_dispatch(tickets,lambda sql, warehouse: records, "test")
                self.assertEqual(status, tickets[0]["dispatch"]["status"])
                self.assertTrue(tickets[0]["monday"]["ready"])

    def test_interrupted_dispatch_is_not_an_empty_record(self):
        tickets = compare(one_order())["tickets"]
        def interrupted(sql, warehouse):
            yield ("A", None, "10", None, "basket", None, "S1", "2026-12-13", 1, "Each")
            raise RuntimeError("lost connection")
        _add_dispatch(tickets, interrupted, "test")
        self.assertEqual(tickets[0]["dispatch"], {"status":"unavailable"})

    def test_boundary_and_pure_replay(self):
        stock = one_order()
        prior = deepcopy(stock)
        friday = plan(stock, "extended")
        report = compare(stock)
        row, = report["tickets"]
        self.assertEqual(["first"], row["atRisk"])
        self.assertEqual("next", row["monday"]["picks"][0]["lot"])
        self.assertTrue(row["changed"])
        self.assertEqual((1, 1), (report["fridayReady"], report["mondayReady"]))
        self.assertIsNone(report["heldReady"])
        self.assertNotIn("countResult", row)
        self.assertEqual(friday, plan(stock, "extended"))
        self.assertEqual(prior, stock)

    def test_saved_promise_requires_its_exact_lot_or_a_real_receipt(self):
        stock = one_order()
        claim = {"lotId": "first", "part": "bar", "name": "Bark", "qty": 1, "simulated": False}
        promises = [{"orderId": "A", "shipDate": AS_OF, "picks": [claim]}]
        receipt = {"part": "bar", "qty": 2, "onHand": 1, "receivedOn": "2026-12-14", "shipmentId": "GO",
                   "lotId": "arrived", "expiry": "2027-01-06", "lineId": "one"}
        prior = deepcopy((stock, promises, receipt))
        self.assertEqual("lost", compare(stock, [], promises)["tickets"][0]["dateResult"])
        self.assertEqual(0, compare(stock, [{**receipt, "receivedOn": "2026-12-15"}], promises)["mondayReady"])
        self.assertEqual(0, compare(stock, [{**receipt, "onHand": 0}], promises)["mondayReady"])
        result = compare(stock, [receipt], promises)["tickets"][0]
        self.assertEqual("first", result["friday"]["picks"][0]["lot"])
        self.assertEqual("arrived", result["monday"]["picks"][0]["lot"])
        self.assertEqual(prior, (stock, promises, receipt))

    def test_only_one_order_can_claim_one_pack(self):
        stock = one_order()
        stock["orders"].append({**stock["orders"][0], "id": "B"})
        a, b = compare(stock)["tickets"]
        self.assertTrue(a["monday"]["ready"])
        self.assertEqual(("lost", 1), (b["dateResult"], b["monday"]["missing"][0]["qty"]))
        self.assertEqual(0, b["dateTrace"][0]["afterLeft"])

    def test_oldest_commitment_beats_id_when_the_weekend_collapses(self):
        stock = one_order()
        stock["orders"][0]["committed"] = "2026-12-13"
        stock["orders"].append({**stock["orders"][0], "id": "Z", "committed": "2026-12-12"})
        a, b = compare(stock)["tickets"]
        self.assertEqual(["Z", "A"], [a["id"], b["id"]])
        self.assertEqual("2026-12-12", a["committed"])
        self.assertTrue(a["monday"]["ready"])
        self.assertFalse(b["monday"]["ready"])


@unittest.skipUnless((DATA / "recovery" / "order_lines.csv").exists(), "Prepare the pinned contest data first")
class VerifiedWarehouse(unittest.TestCase):
    def test_backlog_dates_and_count_are_separate(self):
        stock = source()
        b02 = next(lot for lot in stock["lots"] if lot["id"] == B02)
        self.assertEqual(1530, b02["qty"])
        b02["qty"] = 0
        whole = compare(stock)
        self.assertEqual((82, 82, 48), (whole["fridayReady"], whole["mondayReady"], whole["changed"]))
        self.assertIsNone(whole["heldReady"])
        b02["qty"] = 1529
        original = deepcopy(stock)
        report = compare(stock, counted=True)
        self.assertEqual(stock, original)
        self.assertEqual((200, 92, 91, 82, 22, 54), tuple(report[k] for k in
                         ("total", "fridayReady", "mondayReady", "heldReady", "risk", "changed")))
        at_risk = [t for t in report["tickets"] if t["atRisk"]]
        self.assertEqual([15, 3, 4], [sum(t["friday"]["day"] == f"2026-12-{d}" for t in at_risk)
                                      for d in (11, 12, 13)])
        self.assertTrue(all(t["changed"] for t in at_risk))
        for t in report["tickets"]:
            for view in ("friday", "monday"):
                for pick in t[view]["picks"]:
                    days = (date.fromisoformat(pick["expires"]) - date.fromisoformat(t[view]["day"])).days
                    self.assertGreaterEqual(days, 22)
        self.assertEqual(10, sum(t["countResult"] == "gained" for t in report["tickets"]))
        lost, = [t for t in report["tickets"] if t["countResult"] == "lost"]
        self.assertEqual(("Evergreen Grocers", "2026-12-27", "0833"),
                         (lost["store"], lost["committed"], lost["id"][-4:]))
        trace, = lost["countTrace"]
        self.assertEqual((21, 2, 3), (trace["beforeLeft"], trace["afterLeft"], trace["need"]))
        self.assertEqual((9, 19), (len(trace["changes"]), sum(d["change"] for d in trace["changes"])))
        self.assertEqual(41, lost["dateTrace"][0]["beforeLeft"])
        rows = {t["id"][-4:]: t for t in report["tickets"]}
        self.assertEqual({"PART004", "PART011"}, {g["part"] for g in rows["c861"]["monday"]["missing"]})
        self.assertFalse(rows["c861"]["friday"]["ready"])
        for uid in ("9987", "a23e", "7de8"):
            self.assertEqual("gained", rows[uid]["countResult"])
            self.assertTrue(any(p["bin"] == "B02" and p["expires"] == "2027-01-27"
                                for p in rows[uid]["monday"]["picks"]))


if __name__ == "__main__":
    unittest.main()

