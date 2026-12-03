import sqlite3
import unittest

from fastapi import HTTPException

from app.auth import require_roles
from app.database import SCHEMA
from app.routers.reports import sales_summary_report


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
        self._invoice(4, "INV-CARD", "card", 100, 1, "2026-11-13 10:00:00")
        self._invoice(5, "INV-LEDGER", "ledger", 400, 2, "2026-11-14 10:00:00")
        # Outside the test range, must not be counted.
        self._invoice(6, "INV-OLD", "cash", 999, 9, "2026-10-01 10:00:00")
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def _invoice(self, invoice_id, number, payment_mode, total, qty, created_at,
                 razorpay_qr_code_id=None):
        self.db.execute(
            """INSERT INTO invoices
                   (id, invoice_number, location_id, payment_mode, status, subtotal,
                    discount, total, cashier_id, created_at, razorpay_qr_code_id)
               VALUES (?, ?, 2, ?, 'paid', ?, 0, ?, 1, ?, ?)""",
            (invoice_id, number, payment_mode, total, total, created_at,
             razorpay_qr_code_id),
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
        modes = {m["mode"]: m["total"] for m in result["payment_modes"]}
        self.assertEqual(
            modes,
            {"cash": 200, "upi": 300, "card": 100, "razorpay": 500, "ledger": 400},
        )

    def test_sales_summary_respects_the_date_range(self):
        result = sales_summary_report(
            frm="2026-11-11", to="2026-11-12", db=self.db, user=self.super_admin
        )

        self.assertEqual(result["invoice_count"], 2)
        self.assertEqual(result["books_sold"], 4)
        self.assertEqual(result["upi_total"], 800)
        self.assertEqual(result["total"], 800)

    def test_sales_summary_with_no_sales_in_range_returns_zeroes(self):
        result = sales_summary_report(
            frm="2027-01-01", to="2027-01-31", db=self.db, user=self.super_admin
        )

        self.assertEqual(result["invoice_count"], 0)
        self.assertEqual(result["books_sold"], 0)
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["upi_total"], 0)
        self.assertTrue(all(m["total"] == 0 for m in result["payment_modes"]))

    def test_sales_summary_is_super_admin_only(self):
        gate = require_roles("super_admin")

        with self.assertRaises(HTTPException):
            gate(user=self.zone_admin)
        with self.assertRaises(HTTPException):
            gate(user=self.temple)
        self.assertEqual(gate(user=self.super_admin), self.super_admin)


if __name__ == "__main__":
    unittest.main()
