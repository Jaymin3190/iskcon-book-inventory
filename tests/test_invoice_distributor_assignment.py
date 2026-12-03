import sqlite3
import unittest

from fastapi import HTTPException

from app.database import SCHEMA
from app.routers.pos import InvoiceDistributorIn, assign_invoice_distributor
from app.routers.reports import distributor_sales_report


class InvoiceDistributorAssignmentTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self.db.executemany(
            """INSERT INTO locations (id, code, name, type, parent_id)
               VALUES (?, ?, ?, ?, ?)""",
            [
                (1, "WH", "ISKCON Godown", "warehouse", None),
                (2, "ZONE-A", "Zone A", "zone", 1),
                (3, "ZONE-B", "Zone B", "zone", 1),
            ],
        )
        self.db.executemany(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (?, ?, 'not-used', ?, ?, ?)""",
            [
                (1, "admin", "Admin", "super_admin", None),
                (2, "atrimuni", "Atrimuni Das", "distributor", 1),
                (3, "zone-dist", "Zone Distributor", "distributor", 2),
            ],
        )
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price)
               VALUES (1, 'Book A', '111', 100)"""
        )
        self.db.execute(
            """INSERT INTO invoices
                   (id, invoice_number, location_id, payment_mode, status, subtotal,
                    total, cashier_id)
               VALUES (1, 'INV-superadmin-0004', 1, 'cash', 'paid', 100, 100, 1)"""
        )
        self.db.execute(
            """INSERT INTO invoices
                   (id, invoice_number, location_id, payment_mode, status, subtotal,
                    total, cashier_id)
               VALUES (2, 'INV-ZONE-1', 3, 'cash', 'paid', 100, 100, 1)"""
        )
        self.db.execute(
            """INSERT INTO invoice_items
                   (invoice_id, book_id, qty, unit_price, line_total)
               VALUES (1, 1, 1, 100, 100)"""
        )
        self.db.execute(
            """INSERT INTO invoice_payments
                   (id, invoice_id, amount, method, reference, received_by, note)
               VALUES (1, 1, 100, 'cash', 'cash-ref', 1, 'Customer paid')"""
        )
        self.db.commit()
        self.admin = {"id": 1, "username": "admin", "role": "super_admin"}

    def tearDown(self):
        self.db.close()

    def test_assignment_makes_godown_bill_visible_under_distributor_and_preserves_payment(self):
        result = assign_invoice_distributor(
            1, InvoiceDistributorIn(distributor_id=2), self.db, self.admin
        )

        self.assertEqual(result["distributor_name"], "Atrimuni Das")
        self.assertEqual(
            [row["invoice_number"] for row in distributor_sales_report(
                db=self.db, user=self.admin
            )],
            ["INV-superadmin-0004"],
        )
        payment = self.db.execute(
            "SELECT amount, method, reference, note FROM invoice_payments WHERE invoice_id = 1"
        ).fetchone()
        self.assertEqual(
            tuple(payment),
            (100, "cash", "cash-ref", "Customer paid"),
        )
        audit = self.db.execute(
            "SELECT action FROM audit_logs WHERE entity_id = 1"
        ).fetchone()
        self.assertEqual(audit["action"], "INVOICE_DISTRIBUTOR_ASSIGNMENT")

    def test_assignment_rejects_distributor_from_another_zone(self):
        with self.assertRaises(HTTPException) as raised:
            assign_invoice_distributor(
                2, InvoiceDistributorIn(distributor_id=3), self.db, self.admin
            )

        self.assertEqual(raised.exception.status_code, 400)
        self.assertIsNone(
            self.db.execute(
                "SELECT distributor_id FROM invoices WHERE id = 2"
            ).fetchone()["distributor_id"]
        )


if __name__ == "__main__":
    unittest.main()
