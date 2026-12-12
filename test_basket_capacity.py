import unittest
from datetime import date
from decimal import Decimal

from basket_capacity import lot_reason, snapshot


class BasketCapacityTests(unittest.TestCase):
    def test_december_forecast_and_all_lot_evidence(self):
        report = snapshot()
        self.assertEqual((report["forecastUnits"], report["periodDays"], report["shipDate"]),
                         (80, 7, "2026-12-15"))
        self.assertEqual(report["capacity"], 35)
        results = [(r["productId"], r["perBasket"], r["eligibleUnits"], r["shortfallUnits"],
                    len(r["lots"])) for r in report["components"]]
        self.assertEqual(results, [
            ("PART001", 2, 70, 90, 8), ("PART002", 1, 2410, 0, 6),
            ("PART009", 1, 1762, 0, 7), ("PART016", 1, 2290, 0, 5),
        ])
        for part in report["components"]:
            evidence = sum(lot["units"] for lot in part["lots"] if lot["reason"] == "eligible")
            self.assertEqual(evidence, part["eligibleUnits"])

    def test_lot_evidence_uses_the_ship_date_boundary(self):
        ship_date = date(2026, 12, 15)
        for units, expires_on, expected in (
            (0, "", "no_stock"), (4, "", "undated"),
            (2, "2026-12-14", "expired"), (2, "2026-12-15", "short_shelf_life"),
            (2, "2027-01-05", "short_shelf_life"), (Decimal("2.5"), "2027-01-06", "eligible"),
        ):
            with self.subTest(units=units, expires_on=expires_on):
                self.assertEqual(lot_reason(units, expires_on, ship_date), expected)


if __name__ == "__main__":
    unittest.main()
