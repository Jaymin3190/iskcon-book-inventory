import sqlite3
import unittest

from fastapi import HTTPException

from app.database import SCHEMA
from app.routers import pos


class InvoiceDeletePermissionTests(unittest.TestCase):
    """Who may delete a bill, and which bills are locked by recorded cash."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self.db.executemany(
            """INSERT INTO locations (id, code, name, type, parent_id)
               VALUES (?, ?, ?, ?, ?)""",
            [
                (1, "WH", "Godown", "warehouse", None),
                (2, "TA", "Zone A", "zone", 1),
                (3, "TB", "Zone B", "zone", 1),
            ],
        )
        self.db.executemany(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (?, ?, 'not-used', ?, ?, ?)""",
            [
                (1, "super-admin", "Super Admin", "super_admin", None),
                (2, "zone-a", "Zone A Leader", "zone_admin", 2),
                (3, "zone-b", "Zone B Leader", "zone_admin", 3),
            ],
        )
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price, cost_price)
               VALUES (1, 'Bhagavad-gita', '111', 100, 50)"""
        )
        self.db.executemany(
            "INSERT INTO stock (book_id, location_id, qty) VALUES (1, ?, 5)",
            [(1,), (2,), (3,)],
        )
        self.db.commit()
        self.super_admin = self.user(1)
        self.zone_a = self.user(2)
        self.zone_b = self.user(3)
        self.next_number = 1

    def tearDown(self):
        self.db.close()

    def user(self, user_id):
        return dict(
            self.db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        )

    def make_invoice(self, location_id, cashier_id, status="paid"):
        number = f"INV-{self.next_number:04d}"
        self.next_number += 1
        invoice_id = self.db.execute(
            """INSERT INTO invoices
                   (invoice_number, location_id, payment_mode, status, cashier_id,
                    subtotal, total)
               VALUES (?, ?, 'cash', ?, ?, 100, 100)""",
            (number, location_id, status, cashier_id),
        ).lastrowid
        self.db.execute(
            """INSERT INTO invoice_items
                   (invoice_id, book_id, qty, unit_price, line_total)
               VALUES (?, 1, 1, 100, 100)""",
            (invoice_id,),
        )
        # The bill is rung, so one book already left the location's shelf.
        self.db.execute(
            "UPDATE stock SET qty = qty - 1 WHERE book_id = 1 AND location_id = ?",
            (location_id,),
        )
        self.db.commit()
        return invoice_id

    def stock(self, location_id):
        return self.db.execute(
            "SELECT qty FROM stock WHERE book_id = 1 AND location_id = ?",
            (location_id,),
        ).fetchone()["qty"]

    def invoice_exists(self, invoice_id):
        return self.db.execute(
            "SELECT 1 FROM invoices WHERE id = ?", (invoice_id,)
        ).fetchone() is not None

    def test_a_zone_admin_can_delete_a_settled_bill_of_their_zone(self):
        invoice_id = self.make_invoice(2, 2)

        result = pos.delete_invoice(invoice_id=invoice_id, db=self.db, user=self.zone_a)

        self.assertTrue(result["stock_restored"])
        self.assertFalse(self.invoice_exists(invoice_id))
        self.assertEqual(self.stock(2), 5)

    def test_a_zone_admin_cannot_delete_a_bill_from_another_zone(self):
        invoice_id = self.make_invoice(3, 3)

        with self.assertRaises(HTTPException) as raised:
            pos.delete_invoice(invoice_id=invoice_id, db=self.db, user=self.zone_a)

        self.assertEqual(raised.exception.status_code, 403)
        self.assertTrue(self.invoice_exists(invoice_id))

    def test_a_zone_admin_cannot_delete_a_bill_awaiting_razorpay(self):
        invoice_id = self.make_invoice(2, 2, status="pending")

        with self.assertRaises(HTTPException) as raised:
            pos.delete_invoice(invoice_id=invoice_id, db=self.db, user=self.zone_a)

        self.assertEqual(raised.exception.status_code, 403)
        self.assertTrue(self.invoice_exists(invoice_id))

    def test_a_bill_with_received_distributor_cash_cannot_be_deleted(self):
        invoice_id = self.make_invoice(2, 3)
        self.db.execute(
            """INSERT INTO distributor_cash_receipts
                   (invoice_id, amount, received_by, recorded_by)
               VALUES (?, 100, 1, 1)""",
            (invoice_id,),
        )
        self.db.commit()

        with self.assertRaises(HTTPException) as raised:
            pos.delete_invoice(invoice_id=invoice_id, db=self.db, user=self.super_admin)

        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("distributor", raised.exception.detail)
        self.assertTrue(self.invoice_exists(invoice_id))

    def test_a_super_admin_can_delete_a_settled_bill_and_restocks_it(self):
        invoice_id = self.make_invoice(2, 2)

        result = pos.delete_invoice(
            invoice_id=invoice_id, db=self.db, user=self.super_admin
        )

        self.assertEqual(result, {"ok": True, "restocked_lines": 1, "stock_restored": True})
        self.assertEqual(self.stock(2), 5)


if __name__ == "__main__":
    unittest.main()
