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
                    "items": [
                        {"payment_in_id": 1, "amount": 100},
                        {"payment_in_id": 2, "amount": 50},
                    ],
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
                    "items": [{"payment_in_id": 1, "amount": 100}],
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

    def test_partial_deposit_reduces_cash_with_temple(self):
        with self.client_for(self.super_admin) as admin:
            first = admin.post(
                "/api/bank/cash-deposits",
                json={
                    "bank_receipt_number": "BANK-P1",
                    "deposited_by": "Temple Treasurer",
                    "deposited_at": "2026-12-04T10:30",
                    "items": [{"payment_in_id": 1, "amount": 60}],
                },
            )
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first.json()["amount"], 60)

            overview = admin.get("/api/bank/overview").json()
            self.assertEqual(overview["payment_in_received"], 150)
            self.assertEqual(overview["cash_deposited"], 60)
            self.assertEqual(overview["cash_with_temple"], 90)
            available = {row["id"]: row for row in overview["available_payment_in"]}
            self.assertEqual(available[1]["remaining"], 40)
            self.assertEqual(available[1]["deposited"], 60)
            self.assertEqual(available[2]["remaining"], 50)

            over = admin.post(
                "/api/bank/cash-deposits",
                json={
                    "bank_receipt_number": "BANK-P2",
                    "deposited_by": "Temple Treasurer",
                    "deposited_at": "2026-12-04T10:45",
                    "items": [{"payment_in_id": 1, "amount": 50}],
                },
            )
            self.assertEqual(over.status_code, 409)

            second = admin.post(
                "/api/bank/cash-deposits",
                json={
                    "bank_receipt_number": "BANK-P3",
                    "deposited_by": "Temple Treasurer",
                    "deposited_at": "2026-12-04T11:00",
                    "items": [{"payment_in_id": 1, "amount": 40}],
                },
            )
            self.assertEqual(second.status_code, 200)
            self.assertEqual(second.json()["amount"], 40)

            final = admin.get("/api/bank/overview").json()
            self.assertEqual(final["cash_deposited"], 100)
            self.assertEqual(final["cash_with_temple"], 50)
            self.assertEqual(
                [row["id"] for row in final["available_payment_in"]],
                [2],
            )

    def test_direct_temple_cash_is_counted_and_can_be_partly_deposited(self):
        self.db.execute(
            """INSERT INTO invoices
                   (id, invoice_number, location_id, payment_mode, status, total, cashier_id)
               VALUES (9001, 'INV-temple-9001', 1, 'cash', 'paid', 300, 2)"""
        )
        self.db.execute(
            """INSERT INTO invoice_payments (invoice_id, amount, method, received_by)
               VALUES (9001, 300, 'cash', 2)"""
        )
        self.db.commit()

        with self.client_for(self.super_admin) as admin:
            overview = admin.get("/api/bank/overview").json()
            self.assertEqual(overview["payment_in_received"], 150)
            self.assertEqual(overview["direct_cash_received"], 300)
            self.assertEqual(overview["direct_cash_remaining"], 300)
            self.assertEqual(overview["cash_with_temple"], 450)

            first = admin.post(
                "/api/bank/cash-deposits",
                json={
                    "bank_receipt_number": "BANK-D1",
                    "deposited_by": "Temple Treasurer",
                    "deposited_at": "2026-12-04T10:30",
                    "direct_amount": 120,
                },
            )
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first.json()["amount"], 120)

            after_first = admin.get("/api/bank/overview").json()
            self.assertEqual(after_first["cash_deposited"], 120)
            self.assertEqual(after_first["direct_cash_deposited"], 120)
            self.assertEqual(after_first["direct_cash_remaining"], 180)
            self.assertEqual(after_first["cash_with_temple"], 150 + 180)
            self.assertEqual(after_first["cash_deposits"][0]["direct_amount"], 120)

            over = admin.post(
                "/api/bank/cash-deposits",
                json={
                    "bank_receipt_number": "BANK-D2",
                    "deposited_by": "Temple Treasurer",
                    "deposited_at": "2026-12-04T10:40",
                    "direct_amount": 200,
                },
            )
            self.assertEqual(over.status_code, 409)

            mixed = admin.post(
                "/api/bank/cash-deposits",
                json={
                    "bank_receipt_number": "BANK-D3",
                    "deposited_by": "Temple Treasurer",
                    "deposited_at": "2026-12-04T11:00",
                    "items": [{"payment_in_id": 1, "amount": 100}],
                    "direct_amount": 180,
                },
            )
            self.assertEqual(mixed.status_code, 200)
            self.assertEqual(mixed.json()["amount"], 280)

            final = admin.get("/api/bank/overview").json()
            self.assertEqual(final["cash_deposited"], 400)
            self.assertEqual(final["direct_cash_remaining"], 0)
            self.assertEqual(final["cash_with_temple"], 50)
            self.assertEqual(
                [row["id"] for row in final["available_payment_in"]],
                [2],
            )

    def test_upi_settlement_can_be_edited_and_the_balance_follows(self):
        with self.client_for(self.super_admin) as admin:
            admin.post("/api/bank/opening-balance", json={"amount": 100})
            created = admin.post(
                "/api/bank/upi-settlements",
                json={
                    "reference": "UTR-001",
                    "amount": 200,
                    "settled_at": "2026-12-04T11:00",
                },
            ).json()

            edited = admin.patch(
                f"/api/bank/upi-settlements/{created['id']}",
                json={
                    "reference": "UTR-901",
                    "amount": 250,
                    "settled_at": "2026-12-05T09:30",
                    "note": "Corrected from statement",
                },
            )
            self.assertEqual(edited.status_code, 200)
            overview = edited.json()
            self.assertEqual(overview["upi_settled"], 250)
            self.assertEqual(overview["bank_balance"], 350)
            row = overview["upi_settlements"][0]
            self.assertEqual(row["reference"], "UTR-901")
            self.assertEqual(row["note"], "Corrected from statement")
            self.assertEqual(round(row["amount"], 2), 250)
            # 09:30 IST is stored as the same instant in UTC.
            self.assertTrue(row["settled_at"].startswith("2026-12-05T04:00:00"))

            audit = self.db.execute(
                """SELECT details FROM audit_logs
                    WHERE action = 'BANK_UPI_SETTLEMENT_EDIT'"""
            ).fetchone()
            self.assertIn("UTR-001 -> UTR-901", audit["details"])
            self.assertIn("200.00 -> 250.00", audit["details"])

            admin.post(
                "/api/bank/upi-settlements",
                json={
                    "reference": "UTR-002",
                    "amount": 10,
                    "settled_at": "2026-12-04T12:00",
                },
            )
            duplicate = admin.patch(
                f"/api/bank/upi-settlements/{created['id']}",
                json={"reference": "UTR-002"},
            )
            self.assertEqual(duplicate.status_code, 409)
            missing = admin.patch(
                "/api/bank/upi-settlements/9999", json={"amount": 5}
            )
            self.assertEqual(missing.status_code, 404)
            unchanged = admin.patch(
                f"/api/bank/upi-settlements/{created['id']}", json={}
            )
            self.assertEqual(unchanged.status_code, 200)
            self.assertEqual(unchanged.json()["upi_settled"], 260)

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
                            "items": [{"payment_in_id": 1, "amount": 100}],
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
                self.assertEqual(
                    client.patch(
                        "/api/bank/upi-settlements/1",
                        json={"amount": 100},
                    ).status_code,
                    403,
                )


if __name__ == "__main__":
    unittest.main()
