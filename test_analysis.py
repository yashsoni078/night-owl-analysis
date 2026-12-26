"""Boundary and reconciliation checks for the locally built analysis database."""
import sqlite3
import unittest
from datetime import datetime

import run_analysis as analysis


class BoundaryTests(unittest.TestCase):
    def test_ist_conversion_crosses_midnight_and_launch(self):
        value, is_utc = analysis.parse_ist("2026-09-27T18:30:00Z")
        self.assertEqual(value, datetime(2026, 9, 28))
        self.assertEqual(is_utc, 1)
        self.assertGreaterEqual(value.strftime("%Y-%m-%d %H:%M:%S"), analysis.LAUNCH_TS)
        earlier, _ = analysis.parse_ist("2026-09-27T18:29:59Z")
        self.assertLess(earlier.strftime("%Y-%m-%d %H:%M:%S"), analysis.LAUNCH_TS)

    def test_night_boundary(self):
        self.assertEqual(analysis.hour_band(0)[1], 1)
        self.assertEqual(analysis.hour_band(3)[1], 1)
        self.assertNotEqual(analysis.hour_band(4)[1], 1)
        self.assertNotEqual(analysis.hour_band(23)[1], 1)

    def test_city_mapping(self):
        self.assertEqual(analysis.canon_city(" BLR "), "Bengaluru")
        self.assertEqual(analysis.canon_city("Bombay"), "Mumbai")
        self.assertEqual(analysis.canon_city("Gurgaon"), "Gurugram")
        with self.assertRaises(ValueError):
            analysis.canon_city("unknown")


class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not analysis.DB_PATH.exists():
            raise RuntimeError("Run python run_analysis.py before database tests")
        cls.db = sqlite3.connect(f"file:{analysis.DB_PATH.as_posix()}?mode=ro", uri=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def one(self, sql):
        return self.db.execute(sql).fetchone()[0]

    def test_night_definition_and_launch_classification(self):
        self.assertEqual(self.one("SELECT COUNT(*) FROM analysis_orders WHERE (day_part='night') != (local_hour BETWEEN 0 AND 3)"), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM analysis_orders WHERE since_launch != (created_ist >= '2026-09-28 00:00:00')"), 0)

    def test_refund_attributed_to_parent_once(self):
        self.assertEqual(self.one("SELECT COUNT(*) FROM linked_refunds r LEFT JOIN analysis_orders o ON o.order_id=r.order_id WHERE o.order_id IS NULL OR r.parent_day_part != o.day_part OR r.parent_city != o.city"), 0)
        self.assertAlmostEqual(self.one("SELECT SUM(refund_amount) FROM linked_refunds"), self.one("SELECT SUM(refund_amount) FROM analysis_orders"), places=2)

    def test_fixed_cost_includes_zero_order_nights(self):
        self.assertEqual(self.one("SELECT COUNT(*) FROM night_store_nights WHERE store_cost != 2300 OR is_zero_order != (delivered_order_count=0)"), 0)
        expected = self.one("SELECT COUNT(*) FROM night_store_nights") * 2300
        self.assertEqual(self.one("SELECT SUM(store_cost) FROM night_store_nights"), expected)

    def test_all_assigned_users_retained_in_experiment(self):
        self.assertEqual(self.one("SELECT COUNT(*) FROM experiment_assignment"), self.one("SELECT COUNT(*) FROM experiment_user_outcomes"))
        self.assertEqual(self.one("SELECT COUNT(*) FROM (SELECT customer_id FROM experiment_user_outcomes GROUP BY customer_id HAVING COUNT(*) != 1)"), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
