import sqlite3
import unittest

from fastapi import HTTPException

from app.auth import require_roles
from app.database import SCHEMA
from app.routers import pos
from app.routers.reports import (
    dashboard_report,
    distributor_summary_report,
    sales_summary_report,
)


class SalesSummaryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self.db.executemany(
            """INSERT INTO locations (id, code, name, type, parent_id)
               VALUES (?, ?, ?, ?, ?)""",
            [
                (1, "WH", "Warehouse", "warehouse", None),
                (2, "ZONE-A", "Zone A", "zone", 1),
                (3, "ZONE-B", "Zone B", "zone", 1),
            ],
        )
        self.db.executemany(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (?, ?, 'not-used', ?, ?, ?)""",
            [
                (1, "super", "Super Admin", "super_admin", None),
                (2, "zone-a", "Zone A Admin", "zone_admin", 2),
                (3, "temple", "Temple Admin", "temple", 1),
            ],
        )
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price)
               VALUES (1, 'Bhagavad-gita', 'BG', 100)"""
        )
        self.super_admin = self.db.execute(
            "SELECT * FROM users WHERE id = 1"
        ).fetchone()
        self.zone_admin = self.db.execute(
            "SELECT * FROM users WHERE id = 2"
        ).fetchone()
        self.temple = self.db.execute("SELECT * FROM users WHERE id = 3").fetchone()

        self._invoice(1, "INV-CASH", "cash", 200, 2, "2026-11-10 10:00:00")
        self._invoice(2, "INV-UPI", "upi", 300, 1, "2026-11-11 10:00:00")
        self._invoice(
            3, "INV-QR", "upi", 500, 3, "2026-11-12 10:00:00",
            razorpay_qr_code_id="qr_test",
        )
        self._invoice(
            4, "INV-CARD", "card", 100, 1, "2026-11-13 10:00:00", location_id=3
        )
        self._invoice(5, "INV-LEDGER", "ledger", 400, 2, "2026-11-14 10:00:00")
        # Outside the test range, must not be counted in current totals.
        self._invoice(6, "INV-OLD", "cash", 999, 9, "2026-10-01 10:00:00")
        # Falls in the seven days immediately before 10-16.
        self._invoice(7, "INV-PREV", "cash", 100, 1, "2026-11-07 10:00:00")
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def _invoice(self, invoice_id, number, payment_mode, total, qty, created_at,
                 razorpay_qr_code_id=None, location_id=2):
        self.db.execute(
            """INSERT INTO invoices
                   (id, invoice_number, location_id, payment_mode, status, subtotal,
                    discount, total, cashier_id, created_at, razorpay_qr_code_id)
               VALUES (?, ?, ?, ?, 'paid', ?, 0, ?, 1, ?, ?)""",
            (invoice_id, number, location_id, payment_mode, total, total,
             created_at, razorpay_qr_code_id),
        )
        self.db.execute(
            """INSERT INTO invoice_items
                   (invoice_id, book_id, qty, unit_price, unit_cost, line_total)
               VALUES (?, 1, ?, 100, 60, ?)""",
            (invoice_id, qty, total),
        )

    def test_sales_summary_totals_books_payment_modes_upi_and_total(self):
        result = sales_summary_report(
            frm="2026-11-10", to="2026-11-14", db=self.db, user=self.super_admin
        )

        self.assertEqual(result["invoice_count"], 5)
        self.assertEqual(result["books_sold"], 9)
        self.assertEqual(result["cash_total"], 200)
        self.assertEqual(result["upi_total"], 800)  # direct UPI + Razorpay QR
        self.assertEqual(result["razorpay_total"], 500)
        self.assertEqual(result["card_total"], 100)
        self.assertEqual(result["ledger_total"], 400)
        self.assertEqual(result["total"], 1500)
        self.assertEqual(result["average_bill"], 300)
        modes = {m["mode"]: m for m in result["payment_modes"]}
        self.assertEqual(
            {key: value["total"] for key, value in modes.items()},
            {"cash": 200, "upi": 300, "card": 100, "razorpay": 500, "ledger": 400},
        )
        self.assertEqual(modes["cash"]["percent"], 13.33)
        self.assertEqual(modes["upi"]["percent"], 20.0)
        self.assertEqual(modes["card"]["percent"], 6.67)
        self.assertEqual(modes["razorpay"]["percent"], 33.33)
        self.assertEqual(modes["ledger"]["percent"], 26.67)

        self.assertEqual(result["top_book"]["title"], "Bhagavad-gita")
        self.assertEqual(result["top_book"]["qty_sold"], 9)
        self.assertEqual(result["best_sellers"][0]["revenue"], 1500)

    def test_sales_summary_respects_the_date_range(self):
        result = sales_summary_report(
            frm="2026-11-11", to="2026-11-12", db=self.db, user=self.super_admin
        )

        self.assertEqual(result["invoice_count"], 2)
        self.assertEqual(result["books_sold"], 4)
        self.assertEqual(result["upi_total"], 800)
        self.assertEqual(result["total"], 800)

    def test_distributor_summary_counts_books_and_payment_methods_without_double_counting_sales(self):
        self.db.execute(
            "UPDATE invoices SET cashier_id = 2 WHERE id = 1"
        )
        self.db.execute(
            "UPDATE invoices SET distributor_id = 2 WHERE id IN (2, 3)"
        )
        self.db.execute(
            """INSERT INTO invoice_items
                   (invoice_id, book_id, qty, unit_price, unit_cost, line_total)
               VALUES (2, 1, 4, 100, 60, 400)"""
        )
        self.db.commit()

        result = distributor_summary_report(
            frm="2026-11-10", to="2026-11-14", db=self.db, user=self.super_admin
        )

        self.assertEqual(len(result), 1)
        distributor = result[0]
        self.assertEqual(distributor["distributor_name"], "Zone A Admin")
        self.assertEqual(distributor["invoice_count"], 3)
        self.assertEqual(distributor["books_sold"], 10)
        self.assertEqual(distributor["total_sales"], 1000)
        self.assertEqual(distributor["upi_total"], 300)
        self.assertEqual(distributor["razorpay_total"], 500)
        self.assertEqual(distributor["online_total"], 800)
        self.assertEqual(distributor["cash_total"], 200)

    def test_distributor_summary_is_limited_to_the_users_invoice_locations(self):
        self.db.execute(
            "UPDATE invoices SET cashier_id = 2 WHERE id = 1"
        )
        self.db.execute(
            "UPDATE invoices SET distributor_id = 2 WHERE id IN (2, 3)"
        )
        self.db.execute(
            "UPDATE invoices SET distributor_id = 2 WHERE id = 4"
        )
        self.db.commit()

        result = distributor_summary_report(
            frm="2026-11-10", to="2026-11-14", db=self.db, user=self.zone_admin
        )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["invoice_count"], 3)
        self.assertEqual(result[0]["books_sold"], 6)
        self.assertEqual(result[0]["total_sales"], 1000)
        self.assertEqual(result[0]["online_total"], 800)

    def test_dashboard_report_returns_every_panel_in_one_call(self):
        data = dashboard_report(days=7, db=self.db, user=self.super_admin)

        self.assertEqual(
            set(data), {"stock", "sales", "transfers", "zones", "daily_zones", "godown"}
        )
        self.assertTrue(data["stock"])
        self.assertTrue(data["sales"])
        self.assertTrue(data["zones"])
        self.assertIsNotNone(data["daily_zones"])
        self.assertIsNotNone(data["godown"])

        # A temple user gets the shared panels but no zone or godown detail.
        temple = dashboard_report(days=7, db=self.db, user=self.temple)
        self.assertEqual(temple["zones"], [])
        self.assertIsNone(temple["daily_zones"])
        self.assertIsNone(temple["godown"])

    def test_invoice_list_is_limited_and_paged_newest_first(self):
        first = pos.list_invoices(limit=2, offset=0, db=self.db, user=self.super_admin)
        second = pos.list_invoices(limit=2, offset=2, db=self.db, user=self.super_admin)

        self.assertEqual(len(first), 2)
        self.assertEqual(len(second), 2)
        self.assertFalse({row["id"] for row in first} & {row["id"] for row in second})
        self.assertGreater(first[0]["id"], first[1]["id"])

    def test_invoice_list_limit_zero_returns_every_bill_for_bulk_actions(self):
        total = self.db.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
        everything = pos.list_invoices(limit=0, db=self.db, user=self.super_admin)
        capped = pos.list_invoices(limit=1000, db=self.db, user=self.super_admin)

        self.assertEqual(len(everything), total)
        self.assertEqual(len(capped), total)

    def test_sales_summary_includes_previous_period_totals(self):
        result = sales_summary_report(
            frm="2026-11-10", to="2026-11-14", db=self.db, user=self.super_admin
        )

        self.assertEqual(result["previous"]["from"], "2026-11-05")
        self.assertEqual(result["previous"]["to"], "2026-11-09")
        self.assertEqual(result["previous"]["invoice_count"], 1)
        self.assertEqual(result["previous"]["books_sold"], 1)
        self.assertEqual(result["previous"]["total"], 100)
        self.assertEqual(result["previous"]["upi_total"], 0)

    def test_sales_summary_location_breakdown_compares_zones(self):
        result = sales_summary_report(
            frm="2026-11-10", to="2026-11-14", db=self.db, user=self.super_admin
        )

        by_code = {row["location_code"]: row for row in result["locations"]}
        self.assertEqual(set(by_code), {"WH", "ZONE-A", "ZONE-B"})
        # A location with no bills still appears, so the Godown is always in
        # the comparison instead of vanishing from the report.
        warehouse = by_code["WH"]
        self.assertEqual(warehouse["invoice_count"], 0)
        self.assertEqual(warehouse["books_sold"], 0)
        self.assertEqual(warehouse["total"], 0)
        zone_a = by_code["ZONE-A"]
        self.assertEqual(zone_a["books_sold"], 8)
        self.assertEqual(zone_a["total"], 1400)
        self.assertEqual(zone_a["cash_total"], 200)
        self.assertEqual(zone_a["upi_total"], 300)
        self.assertEqual(zone_a["razorpay_total"], 500)
        self.assertEqual(zone_a["ledger_total"], 400)
        zone_b = by_code["ZONE-B"]
        self.assertEqual(zone_b["books_sold"], 1)
        self.assertEqual(zone_b["card_total"], 100)

    def test_sales_summary_daily_series_includes_quiet_days(self):
        result = sales_summary_report(
            frm="2026-11-10", to="2026-11-16", db=self.db, user=self.super_admin
        )

        self.assertEqual(len(result["daily"]), 7)
        by_date = {row["date"]: row for row in result["daily"]}
        self.assertEqual(by_date["2026-11-10"]["books_sold"], 2)
        self.assertEqual(by_date["2026-11-12"]["total"], 500)
        self.assertEqual(by_date["2026-11-15"]["books_sold"], 0)
        self.assertEqual(by_date["2026-11-15"]["invoice_count"], 0)
        self.assertEqual(by_date["2026-11-16"]["total"], 0)
        self.assertEqual(sum(row["books_sold"] for row in result["daily"]), 9)

    def test_sales_summary_with_no_sales_in_range_returns_zeroes(self):
        result = sales_summary_report(
            frm="2027-01-01", to="2027-01-31", db=self.db, user=self.super_admin
        )

        self.assertEqual(result["invoice_count"], 0)
        self.assertEqual(result["books_sold"], 0)
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["upi_total"], 0)
        self.assertEqual(result["average_bill"], 0)
        self.assertIsNone(result["top_book"])
        self.assertEqual(len(result["daily"]), 31)
        self.assertTrue(all(row["total"] == 0 for row in result["daily"]))
        self.assertTrue(all(m["total"] == 0 for m in result["payment_modes"]))
        self.assertEqual(
            {row["location_code"] for row in result["locations"]},
            {"WH", "ZONE-A", "ZONE-B"},
        )
        self.assertTrue(all(row["total"] == 0 for row in result["locations"]))

    def test_sales_summary_rejects_an_inverted_range(self):
        with self.assertRaises(HTTPException):
            sales_summary_report(
                frm="2026-11-14", to="2026-11-10",
                db=self.db, user=self.super_admin,
            )

    def test_sales_summary_is_super_admin_only(self):
        gate = require_roles("super_admin")

        with self.assertRaises(HTTPException):
            gate(user=self.zone_admin)
        with self.assertRaises(HTTPException):
            gate(user=self.temple)
        self.assertEqual(gate(user=self.super_admin), self.super_admin)


if __name__ == "__main__":
    unittest.main()
