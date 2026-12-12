from unittest import TestCase
from unittest.mock import patch

from supplier_fixtures import incoming_snapshot


def load_test_shipments(db):
    db.executescript("""
        ATTACH ':memory:' AS SC_Data;
        CREATE TABLE SC_Data.Supplier (uid TEXT, name TEXT);
        CREATE TABLE SC_Data.SupplyShipment (
            uid TEXT, supplierId TEXT, status TEXT, actualShipDate TEXT,
            estimatedTimeOfArrival TEXT, committedTimeOfArrival TEXT,
            actualTimeOfArrival TEXT, destinationLocationId TEXT
        );
        CREATE TABLE SC_Data.SupplyShipmentLine (
            uid TEXT, supplyShipmentId TEXT, productId TEXT, quantityShipped INTEGER, unitOfMeasure TEXT
        );
        INSERT INTO SC_Data.Supplier VALUES ('supplier', 'Supplier');
    """)
    # All commitments are later than these estimates. Sam groups by estimated arrival.
    dates = [
        ("last-minute", "2026-12-11 23:59:59", None),
        ("midnight", "2026-12-12 00:00:00", None),
        ("next-midnight", "2026-12-13 00:00:00", None),
        ("no-estimate", None, None),
        ("on-dock", "2026-12-08 09:00:00", "2026-12-11 10:00:00"),
    ]
    for shipment, estimate, arrival in dates:
        db.execute("""INSERT INTO SC_Data.SupplyShipment VALUES
                      (?, 'supplier', 'Shipped', '2026-12-10 11:00:00', ?, '2026-12-19 09:00:00', ?, 'dock')""",
                   (shipment, estimate, arrival))
        db.execute("INSERT INTO SC_Data.SupplyShipmentLine VALUES (?, ?, 'bark', 10, 'Each')",
                   (shipment + "-1", shipment))


class SupplierArrivalWindowTest(TestCase):
    @patch("supplier_fixtures.load_supplier_snapshot", side_effect=load_test_shipments)
    def test_end_of_day_and_next_day_keep_their_own_shipments(self, _load):
        rows = incoming_snapshot("bark", "dock", "2026-12-11")["shipments"]
        self.assertEqual({row["shipmentId"]: row["arrivalWindow"] for row in rows}, {
            "last-minute": "past_eta", "midnight": "due_next_day",
            "next-midnight": "other", "no-estimate": "unknown",
        })
        self.assertEqual(len({row["shipmentLineId"] for row in rows}), 4)
        self.assertTrue(all(row["committedArrival"] == "2026-12-19T09:00:00" for row in rows))

    @patch("supplier_fixtures.load_supplier_snapshot", side_effect=load_test_shipments)
    def test_snapshot_date_moves_the_estimate_windows(self, _load):
        rows = incoming_snapshot("bark", "dock", "2026-12-12")["shipments"]
        self.assertEqual({row["shipmentId"]: row["arrivalWindow"] for row in rows}, {
            "last-minute": "past_eta", "midnight": "past_eta",
            "next-midnight": "due_next_day", "no-estimate": "unknown",
        })
