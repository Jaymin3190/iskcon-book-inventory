import sqlite3
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.database import SCHEMA, get_db
from app.routers.bank import router


class BankDepositTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self.db.execute(
            """INSERT INTO locations (id, code, name, type)
               VALUES (1, 'ZONE-A', 'Zone A', 'zone')"""
        )
        self.db.executemany(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (?, ?, 'not-used', ?, ?, ?)""",
            [
                (1, "super-admin", "Super Admin", "super_admin", None),
                (2, "temple", "Temple", "temple", None),
                (3, "zone-leader", "Zone Leader", "zone_admin", 1),
            ],
        )
        self.db.executemany(
            """INSERT INTO cash_submissions
                   (id, receipt_number, zone_id, submitted_by, recorded_by, amount, invoice_count)
               VALUES (?, ?, 1, 3, 2, ?, 1)""",
            [(1, "RCV-temple-0001", 100), (2, "RCV-temple-0002", 50)],
        )
        self.db.commit()
        self.super_admin = {"id": 1, "username": "super-admin", "role": "super_admin"}
        self.temple = {"id": 2, "username": "temple", "role": "temple"}
        self.zone_leader = {"id": 3, "username": "zone-leader", "role": "zone_admin"}

    def tearDown(self):
        self.db.close()

    def client_for(self, user):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_current_user] = lambda: user
        app.dependency_overrides[get_db] = lambda: self.db
        return TestClient(app)

    def test_opening_cash_and_upi_are_added_to_balance_once(self):
        with self.client_for(self.super_admin) as admin:
            opening = admin.post("/api/bank/opening-balance", json={"amount": 500})
            self.assertEqual(opening.status_code, 200)
            self.assertEqual(opening.json()["bank_balance"], 500)

            cash = admin.post(
                "/api/bank/cash-deposits",
                json={
                    "bank_receipt_number": "BANK-001",
                    "deposited_by": "Temple Treasurer",
                    "deposited_at": "2026-12-04T10:30",
                    "payment_in_ids": [1, 2],
                },
            )
            self.assertEqual(cash.status_code, 200)
            self.assertEqual(cash.json()["amount"], 150)

            duplicate_cash = admin.post(
                "/api/bank/cash-deposits",
                json={
                    "bank_receipt_number": "BANK-002",
                    "deposited_by": "Temple Treasurer",
                    "deposited_at": "2026-12-04T10:40",
                    "payment_in_ids": [1],
                },
            )
            self.assertEqual(duplicate_cash.status_code, 409)

        with self.client_for(self.super_admin) as admin:
            upi = admin.post(
                "/api/bank/upi-settlements",
                json={
                    "reference": "UTR-001",
                    "amount": 200,
                    "settled_at": "2026-12-04T11:00",
                },
            )
            self.assertEqual(upi.status_code, 200)

            duplicate_upi = admin.post(
                "/api/bank/upi-settlements",
                json={
                    "reference": "UTR-001",
                    "amount": 200,
                    "settled_at": "2026-12-04T11:00",
                },
            )
            self.assertEqual(duplicate_upi.status_code, 409)

            overview = admin.get("/api/bank/overview").json()

        self.assertEqual(overview["opening_balance"], 500)
        self.assertEqual(overview["cash_deposited"], 150)
        self.assertEqual(overview["upi_settled"], 200)
        self.assertEqual(overview["bank_balance"], 850)
        self.assertEqual(
            [row["receipt_number"] for row in overview["available_payment_in"]],
            [],
        )
        self.assertEqual(overview["cash_deposits"][0]["source_receipts"], "RCV-temple-0001, RCV-temple-0002")

    def test_non_super_admins_cannot_access_bank_tracking(self):
        for user in (self.temple, self.zone_leader):
            with self.client_for(user) as client:
                self.assertEqual(client.get("/api/bank/overview").status_code, 403)
                self.assertEqual(
                    client.post("/api/bank/opening-balance", json={"amount": 100}).status_code,
                    403,
                )
                self.assertEqual(
                    client.post(
                        "/api/bank/cash-deposits",
                        json={
                            "bank_receipt_number": "BANK-001",
                            "deposited_by": "Treasurer",
                            "deposited_at": "2026-12-04T10:30",
                            "payment_in_ids": [1],
                        },
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    client.post(
                        "/api/bank/upi-settlements",
                        json={
                            "reference": "UTR-001",
                            "amount": 100,
                            "settled_at": "2026-12-04T11:00",
                        },
                    ).status_code,
                    403,
                )


if __name__ == "__main__":
    unittest.main()
