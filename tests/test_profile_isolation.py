"""Both app profiles must read only their own transactions.

The data model already stamps every record with the profile it belongs to. These
tests exercise the routers that list those records, so a missing profile filter
on a read would show one profile's bills, stock, purchases or cash in the other.
"""

import sqlite3
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.database import SCHEMA, _migrate_profile_scoping, get_db
from app.routers.bank import router as bank_router
from app.routers.finance import router as finance_router
from app.routers.payments import router as payments_router
from app.routers.pos import router as pos_router
from app.routers.reports import router as reports_router
from app.routers.stock import router as stock_router


class ProfileIsolationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self.db.execute(
            "INSERT INTO app_settings (key, value) VALUES ('active_profile', 'marathon')"
        )
        _migrate_profile_scoping(self.db)
        self.db.execute(
            """INSERT INTO locations (id, code, name, type)
               VALUES (1, 'GD', 'Godown', 'warehouse')"""
        )
        self.db.execute(
            """INSERT INTO locations (id, code, name, type, parent_id)
               VALUES (2, 'ZA', 'Zone A', 'zone', 1)"""
        )
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (1, 'super', 'not-used', 'Super Admin', 'super_admin', 2)"""
        )
        # Books carry their profile explicitly; there is no stamping trigger.
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price, cost_price, profile)
               VALUES (1, 'Marathon Gita', '111', 100, 50, 'marathon')"""
        )
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price, cost_price, profile)
               VALUES (2, 'Non-Marathon Gita', '111', 100, 50, 'non_marathon')"""
        )
        self.db.commit()
        self.user = {"id": 1, "username": "super", "role": "super_admin", "zone_id": 2}
        self.seed("marathon", 1, "M")
        self.seed("non_marathon", 2, "N")
        self.set_active("marathon")

    def tearDown(self):
        self.db.close()

    def set_active(self, profile):
        self.db.execute(
            "UPDATE app_settings SET value = ? WHERE key = 'active_profile'",
            (profile,),
        )
        self.db.commit()

    def seed(self, profile, book_id, tag):
        """Create one of every transaction while the profile is switched on."""
        self.set_active(profile)
        self.db.execute(
            f"""INSERT INTO invoices (invoice_number, location_id, payment_mode, total)
                VALUES ('INV-{tag}', 2, 'cash', 100)"""
        )
        self.db.execute(
            f"""INSERT INTO purchases (bill_number, supplier, location_id, purchase_date)
                VALUES ('BILL-{tag}', 'Supplier', 2, '2026-12-01')"""
        )
        self.db.execute(
            f"""INSERT INTO expenses (expense_date, category, amount, location_id)
                VALUES ('2026-12-01', 'Travel', 10, 2)"""
        )
        self.db.execute(
            f"""INSERT INTO transfers (request_number, from_location_id, to_location_id)
                VALUES ('TF-{tag}', 1, 2)"""
        )
        self.db.execute(
            f"""INSERT INTO returns (return_number, location_id)
                VALUES ('RT-{tag}', 2)"""
        )
        self.db.execute(
            f"""INSERT INTO cash_submissions
                    (receipt_number, zone_id, submitted_by, recorded_by, amount)
                VALUES ('RCV-{tag}', 2, 1, 1, 10)"""
        )
        self.db.execute(
            f"""INSERT INTO bank_cash_deposits
                    (bank_receipt_number, deposited_by, deposited_at, amount, recorded_by)
                VALUES ('BR-{tag}', 'Bank', '2026-12-01T10:00:00+00:00', 10, 1)"""
        )
        self.db.commit()

    def client_for(self, router):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_current_user] = lambda: self.user
        app.dependency_overrides[get_db] = lambda: self.db
        return TestClient(app)

    def test_invoice_list_is_scoped_to_the_active_profile(self):
        client = self.client_for(pos_router)
        self.assertEqual(
            [row["invoice_number"] for row in client.get("/api/pos/invoices").json()],
            ["INV-M"],
        )

        self.set_active("non_marathon")
        self.assertEqual(
            [row["invoice_number"] for row in client.get("/api/pos/invoices").json()],
            ["INV-N"],
        )

    def test_purchases_and_expenses_are_scoped_to_the_active_profile(self):
        client = self.client_for(finance_router)
        self.assertEqual(
            [row["bill_number"] for row in client.get("/api/finance/purchases").json()],
            ["BILL-M"],
        )
        self.assertEqual(len(client.get("/api/finance/expenses").json()), 1)

        self.set_active("non_marathon")
        self.assertEqual(
            [row["bill_number"] for row in client.get("/api/finance/purchases").json()],
            ["BILL-N"],
        )
        self.assertEqual(len(client.get("/api/finance/expenses").json()), 1)

    def test_transfers_and_returns_are_scoped_to_the_active_profile(self):
        client = self.client_for(stock_router)
        self.assertEqual(
            [row["request_number"] for row in client.get("/api/stock/transfers").json()],
            ["TF-M"],
        )
        self.assertEqual(
            [row["return_number"] for row in client.get("/api/stock/returns").json()],
            ["RT-M"],
        )

        self.set_active("non_marathon")
        self.assertEqual(
            [row["request_number"] for row in client.get("/api/stock/transfers").json()],
            ["TF-N"],
        )
        self.assertEqual(
            [row["return_number"] for row in client.get("/api/stock/returns").json()],
            ["RT-N"],
        )

    def test_cash_handovers_and_bank_deposits_are_scoped(self):
        payments = self.client_for(payments_router)
        bank = self.client_for(bank_router)
        self.assertEqual(
            [row["receipt_number"] for row in payments.get("/api/payments").json()],
            ["RCV-M"],
        )
        self.assertEqual(
            [row["bank_receipt_number"] for row in bank.get("/api/bank/overview").json()["cash_deposits"]],
            ["BR-M"],
        )

        self.set_active("non_marathon")
        self.assertEqual(
            [row["receipt_number"] for row in payments.get("/api/payments").json()],
            ["RCV-N"],
        )
        self.assertEqual(
            [row["bank_receipt_number"] for row in bank.get("/api/bank/overview").json()["cash_deposits"]],
            ["BR-N"],
        )

    def test_transfer_report_counts_only_the_active_profile(self):
        client = self.client_for(reports_router)
        self.assertEqual(
            client.get("/api/reports/transfers").json(),
            [{"status": "requested", "n": 1}],
        )

        self.set_active("non_marathon")
        self.assertEqual(
            client.get("/api/reports/transfers").json(),
            [{"status": "requested", "n": 1}],
        )


if __name__ == "__main__":
    unittest.main()
