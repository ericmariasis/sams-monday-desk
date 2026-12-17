"""Check the release gate and reconstruct ticket differences from the shipped records."""
from io import StringIO
import unittest

from check_release import REQUIRED, ReleaseResults, require_coverage
from verify_evergreen_offer import PAGE, page_value


class RecordedOffers(unittest.TestCase):
    def test_only_fourteen_protects_the_twelve_pack_plan_and_adds_lakeview(self):
        # Independent of the browser's check() and the planner. Each row describes
        # changes relative to zero early packs, with all unmentioned orders unchanged.
        records = page_value(PAGE.read_text(encoding="utf-8"), "data")
        self.assertEqual(len(records["index"]), 431)
        plans = [records["plans"][index] for index in records["index"]]
        present_at_zero, missing_at_zero = set(), set()
        for plan in plans:
            for key, _, _, gained, _ in plan["changed"]:
                (missing_at_zero if gained else present_at_zero).add(key)
        self.assertTrue(present_at_zero.isdisjoint(missing_at_zero))
        unchanged = 152 - len(present_at_zero)
        ready = []
        for n, plan in enumerate(plans):
            gains = {key for key, _, _, gain, _ in plan["changed"] if gain}
            losses = {key for key, _, _, gain, _ in plan["changed"] if not gain}
            self.assertEqual(len(plan["changed"]), len(gains) + len(losses), n)
            self.assertEqual((plan["gained"], plan["lost"]), (len(gains), len(losses)), n)
            ready.append((present_at_zero - losses) | gains)
            self.assertEqual(plan["ready"], unchanged + len(ready[n]), n)

        self.assertTrue({"adbe", "1a39"} <= ready[12])
        self.assertNotIn("7bf2", ready[12])
        keep = ready[12] | {"7bf2"}
        self.assertEqual([n for n, tickets in enumerate(ready) if keep <= tickets], [14])
        self.assertEqual(ready[14], keep)
        self.assertEqual(ready[14] - ready[15], {"1a39"})
        self.assertEqual(ready[15] - ready[14], {"4408", "a534"})
        self.assertEqual([plans[n]["ready"] for n in (12, 13, 14, 15)], [153, 153, 154, 155])
        for n in (14, 15):
            self.assertIn(["7bf2", "Lakeview Supermarket", 2], plans[n]["picks"])


class ReleaseGate(unittest.TestCase):
    def test_missing_required_check_fails(self):
        result = ReleaseResults(StringIO(), False, 0)
        with self.assertRaisesRegex(RuntimeError, "Required tests"):
            require_coverage(result)

    def test_skipped_test_fails_even_with_required_checks(self):
        result = ReleaseResults(StringIO(), False, 0)
        result.passed.update(REQUIRED)
        result.addSkip(self, "Unprepared fixtures")
        self.assertTrue(result.wasSuccessful())  # The normal unittest exit status would be zero.
        with self.assertRaisesRegex(RuntimeError, "skips"):
            require_coverage(result)
