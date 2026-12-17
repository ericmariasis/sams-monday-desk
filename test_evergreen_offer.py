"""Exercise the shipped HTML and handoff, including deliberate in-memory damage."""
import unittest
from recovery_data import DATA
from verify_evergreen_offer import PAGE, check_page, handoff_rows, page_value, replay, validate_rows


@unittest.skipUnless((DATA / "recovery" / "order_lines.csv").exists(), "Run python -B contest_fixtures.py first")
class GoldenOven(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = PAGE.read_text(encoding="utf8")
        cls.replayed = replay()

    def test_all_splits_and_handoff(self):
        check_page(self.page, self.replayed)

    def reject(self, old, new, reason):
        changed = self.page.replace(old, new, 1)
        self.assertNotEqual(changed, self.page)
        with self.assertRaisesRegex(ValueError, reason):
            check_page(changed, self.replayed)

    def test_wrong_spoken_request(self):
        self.reject("exactly 14 candy cane packs", "exactly 19 candy cane packs", "supplier request")

    def test_wrong_minimum(self):
        self.reject("at least 16</strong>", "at least 15</strong>", "incorrect decision")

    def test_driver_callback(self):
        plans, cases = self.replayed
        self.assertEqual([plans[n]["ready"] for n in (14, 15)], [154, 155])
        for ticket, expected in {"7bf2": (True, True), "4408": (False, True),
                                 "1a39": (True, False), "a534": (False, True)}.items():
            with self.subTest(ticket=ticket):
                self.assertEqual(tuple(cases[n][ticket]["ready"] for n in ("14", "15")), expected)
        self.reject("Would you take 15?", "Would you take 16?", "incorrect decision")
        self.reject("Christmas Day order <code>a534", "Christmas Day order <code>1a39", "incorrect decision")

    def test_wrong_print_summary(self):
        self.reject("153 ready both ways", "152 ready both ways", "incorrect decision")

    def test_wrong_first_six_or_cookies(self):
        self.reject("First six · 9", "First six · 7", "incorrect decision")
        self.reject("16</b>cookie packs picked", "15</b>cookie packs picked", "incorrect decision")

    def test_wrong_print_request(self):
        self.reject("ask for exactly 14 candy cane packs.", "ask for exactly 19 candy cane packs.", "incorrect decision")

    def test_wrong_pdf(self):
        self.reject(page_value(self.page, "pdf"), "bm8gaGFuZG9mZg==", "PDF")

    def test_wrong_row_or_expiry(self):
        plans, cases = self.replayed
        rows = handoff_rows(plans[14], cases["14"])
        self.assertEqual(len(rows), 16)
        for i, row in enumerate(rows):
            for column in range(6):
                with self.subTest(ticket=row[2], column=column):
                    lines = [field for r in rows for field in r]
                    lines[6*i+column] = "changed"
                    with self.assertRaisesRegex(ValueError, "Wrong handoff row"):
                        validate_rows(lines, rows)

    def test_wrong_recorded_plan(self):
        self.reject('"ready":152,', '"ready":151,', "replay differs")

    def test_altered_expiry_on_screen(self):
        self.reject('"firstExpiry":"2027-01-08"', '"firstExpiry":"2027-01-07"', "Ticket evidence")
