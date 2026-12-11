import sqlite3
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.database import SCHEMA, _migrate_distributor_cash_bills, get_db
from app.routers import pos
from app.routers.reports import (
    distributor_details,
    distributor_sales_report,
    distributors_report,
    zone_overview,
)


class ZoneLeaderAsDistributorTests(unittest.TestCase):
    """A zone leader may also distribute books and hold a bill in their name."""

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
               VALUES (?, ?, ?, ?, ?, ?)""",
            [
                (1, "root", "not-used", "Root", "super_admin", None),
                (2, "leader-a", "not-used", "Leader A", "zone_admin", 2),
                (3, "dist-a", "not-used", "Distributor A", "distributor", 2),
                (4, "leader-b", "not-used", "Leader B", "zone_admin", 3),
            ],
        )
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price)
               VALUES (1, 'Book A', '111', 100)"""
        )
        self.db.execute(
            "INSERT INTO stock (book_id, location_id, qty) VALUES (1, 2, 20)"
        )
        self.db.commit()
        self.super_admin = self.db.execute(
            "SELECT * FROM users WHERE id = 1"
        ).fetchone()
        self.zone_leader = self.db.execute(
            "SELECT * FROM users WHERE id = 2"
        ).fetchone()

    def tearDown(self):
        self.db.close()

    def bill(self, user, distributor_id=None, payment_mode="cash", amount_received=None):
        return pos.create_invoice(
            pos.InvoiceIn(
                location_id=None if user["role"] != "super_admin" else 2,
                distributor_id=distributor_id,
                customer_name="Customer",
                customer_phone="9999999999",
                payment_mode=payment_mode,
                amount_received=amount_received,
                items=[pos.InvoiceItemIn(barcode="111", qty=1)],
            ),
            db=self.db,
            user=user,
        )

    def hand_over(self, invoice, amount):
        submission_id = self.db.execute(
            """INSERT INTO cash_submissions
                   (receipt_number, zone_id, submitted_by, recorded_by,
                    amount, invoice_count)
               VALUES (?, 2, 2, 1, ?, 1)""",
            (f"RCV-legacy-{invoice['invoice_id']}", amount),
        ).lastrowid
        self.db.execute(
            """INSERT INTO cash_submission_items
                   (submission_id, invoice_id, invoice_number, amount)
               VALUES (?, ?, ?, ?)""",
            (submission_id, invoice["invoice_id"], invoice["invoice_number"], amount),
        )
        self.db.commit()

    def test_zone_leader_can_be_the_distributor_on_a_bill(self):
        # A super admin bills a zone sale in the leader's name.
        assigned = self.bill(self.super_admin, distributor_id=2)
        # The leader can also bill themselves as the distributor and collect cash.
        own = self.bill(self.zone_leader, distributor_id=2, amount_received=40)
        # The customer's cash is with the distributor (the leader acting as
        # one), so it is Due to zone until the leader records receiving it.
        self.assertEqual(own["status"], "paid")
        self.assertEqual(own["cash_remittable"], 0)
        self.assertEqual(own["distributor_cash"], 100)
        walk_in = self.bill(self.zone_leader)
        listed = {
            row["invoice_number"]: row
            for row in pos.list_invoices(db=self.db, user=self.zone_leader)
        }
        self.assertEqual(listed[own["invoice_number"]]["cash_remittable"], 0)
        self.assertEqual(listed[own["invoice_number"]]["distributor_cash"], 100)
        # The bill knows which zone leader can hand its cash over, so the
        # invoice screen can open Payment In straight from the bill.
        self.assertEqual(listed[own["invoice_number"]]["zone_id"], 2)
        self.assertEqual(listed[own["invoice_number"]]["zone_admin_id"], 2)

        rows = {
            row["invoice_number"]: row
            for row in self.db.execute(
                "SELECT invoice_number, cashier_id, distributor_id, status FROM invoices"
            ).fetchall()
        }
        self.assertEqual(rows[assigned["invoice_number"]]["cashier_id"], 1)
        self.assertEqual(rows[assigned["invoice_number"]]["distributor_id"], 2)
        self.assertEqual(rows[own["invoice_number"]]["cashier_id"], 2)
        self.assertEqual(rows[own["invoice_number"]]["distributor_id"], 2)
        # A walk-in bill rung by the leader keeps no distributor_id, but it is
        # still the leader's own sale when tracking their distributor amounts.
        self.assertIsNone(rows[walk_in["invoice_number"]]["distributor_id"])
        self.assertEqual(rows[walk_in["invoice_number"]]["status"], "paid")

        # The two credited bills plus the walk-in bill the leader rang himself.
        distributors = {
            row["id"]: row for row in distributors_report(db=self.db, user=self.super_admin)
        }
        self.assertIn(2, distributors)
        self.assertEqual(distributors[2]["books_sold"], 3)
        self.assertEqual(distributors[2]["revenue"], 300)
        # Both credited bills carry cash the leader collected as the
        # distributor; only the walk-in bill he rang himself counts as cash
        # already with the zone.
        self.assertEqual(distributors[2]["due_to_zone"], 200)
        self.assertEqual(distributors[2]["pending_to_temple"], 100)

        details = distributor_details(2, db=self.db, user=self.super_admin)
        self.assertEqual(details["summary"]["invoice_count"], 3)
        self.assertEqual(details["summary"]["books_sold"], 3)
        self.assertEqual(details["summary"]["due_to_zone"], 200)
        self.assertEqual(details["summary"]["pending_to_temple"], 100)
        detail_numbers = {invoice["invoice_number"] for invoice in details["invoices"]}
        self.assertEqual(
            detail_numbers,
            {assigned["invoice_number"], own["invoice_number"], walk_in["invoice_number"]},
        )

        sales = distributor_sales_report(db=self.db, user=self.super_admin)
        self.assertEqual({sale["distributor_name"] for sale in sales}, {"Leader A"})
        self.assertEqual(len(sales), 3)

        zones = {zone["id"]: zone for zone in zone_overview(db=self.db, user=self.super_admin)}
        # Zone A counts its distributor and the leader who now distributes.
        self.assertEqual(zones[2]["distributor_count"], 2)
        # Zone B's leader has no distributor bills, so they are not counted.
        self.assertEqual(zones[3]["distributor_count"], 0)

    def test_self_billed_online_payment_is_not_due_to_zone(self):
        online = self.bill(self.zone_leader, distributor_id=2, payment_mode="upi")

        self.assertEqual(online["status"], "paid")
        self.assertEqual(online["cash_remittable"], 0)
        self.assertEqual(online["balance_due"], 0)

    def test_zone_leader_can_hold_a_credit_bill(self):
        result = self.bill(self.zone_leader, distributor_id=2, payment_mode="ledger")

        self.assertEqual(result["status"], "unpaid")
        self.assertEqual(result["balance_due"], 100)
        details = distributor_details(2, db=self.db, user=self.super_admin)
        self.assertEqual(details["summary"]["ledger_total"], 100)

    def test_active_zone_leader_is_listed_before_any_bill(self):
        # A leader who has not distributed yet still appears, with zero totals,
        # so the zone can see the person and open their details from day one.
        distributors = {
            row["id"]: row for row in distributors_report(db=self.db, user=self.super_admin)
        }
        self.assertIn(4, distributors)
        leader = distributors[4]
        self.assertEqual(leader["role"], "zone_admin")
        self.assertEqual(leader["invoice_count"], 0)
        self.assertEqual(leader["revenue"], 0)
        self.assertEqual(leader["books_sold"], 0)
        self.assertEqual(leader["outstanding"], 0)
        self.assertEqual(leader["pending_to_temple"], 0)

        details = distributor_details(4, db=self.db, user=self.super_admin)
        self.assertEqual(details["summary"]["invoice_count"], 0)
        self.assertEqual(details["summary"]["revenue"], 0)
        self.assertEqual(details["invoices"], [])
        self.assertEqual(details["books"], [])

    def test_zone_leader_own_bills_show_without_explicit_attribution(self):
        own = self.bill(self.zone_leader)

        details = distributor_details(2, db=self.db, user=self.super_admin)
        self.assertEqual(
            [invoice["invoice_number"] for invoice in details["invoices"]],
            [own["invoice_number"]],
        )
        self.assertEqual(details["summary"]["invoice_count"], 1)
        self.assertEqual(details["summary"]["revenue"], 100)

    def test_inactive_zone_leader_without_bills_is_not_listed(self):
        self.db.execute("UPDATE users SET is_active = 0 WHERE id = 4")
        self.db.commit()

        distributors = {
            row["id"]: row for row in distributors_report(db=self.db, user=self.super_admin)
        }
        self.assertNotIn(4, distributors)

    def test_leader_from_another_zone_cannot_be_selected(self):
        from fastapi import HTTPException

        with self.assertRaises(HTTPException) as raised:
            self.bill(self.zone_leader, distributor_id=4)

        self.assertEqual(raised.exception.status_code, 403)

    def test_handover_zone_follows_nested_locations(self):
        from app.services.scope import zone_for_location

        self.db.execute(
            """INSERT INTO locations (id, code, name, type, parent_id)
               VALUES (5, 'ZONE-A-STORE', 'Zone A Store', 'store', 2)"""
        )
        self.assertEqual(zone_for_location(self.db, 5), 2)
        self.assertEqual(zone_for_location(self.db, 2), 2)
        self.assertIsNone(zone_for_location(self.db, 1))

    def test_temple_collected_cash_is_not_due_to_the_zone(self):
        from app.routers import payments, pos

        # The super admin took the cash at the counter, so the temple already
        # has it even though the bill is attributed to the leader.
        assigned = self.bill(self.super_admin, distributor_id=2, amount_received=100)
        number = assigned["invoice_number"]

        invoice = pos.get_invoice(
            assigned["invoice_id"], db=self.db, user=self.super_admin
        )
        self.assertEqual(invoice["cash_remittable"], 0)
        self.assertEqual(invoice["balance_due"], 0)

        preview = payments.preview_payment(
            payments.PaymentPreviewIn(user_id=2, receipt_numbers=[number]),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(preview["count"], 0)
        self.assertIn("has no cash collected yet", " ".join(preview["errors"]))

        # The cash is already at the temple, so it is shown as the Godown's own
        # row in the Payment In tally instead of under the zone's pending cash.
        tally = payments.pending_summary(db=self.db, user=self.super_admin)
        godown = next(row for row in tally if row["godown"])
        self.assertEqual(godown["zone_name"], "Warehouse")
        self.assertEqual(godown["amount"], 0)
        self.assertEqual(godown["cash_collected"], 100)
        self.assertEqual(godown["cash_remitted"], 100)
        self.assertEqual(godown["total_collected"], 100)
        self.assertNotIn(2, [row["zone_id"] for row in tally])

    def test_zone_collected_cash_can_be_handed_over(self):
        from app.routers import payments

        own = self.bill(self.zone_leader, distributor_id=2, amount_received=100)
        number = own["invoice_number"]

        invoice = pos.get_invoice(own["invoice_id"], db=self.db, user=self.super_admin)
        # The leader billed as the distributor, so the cash is due to the zone
        # first and cannot be handed to the temple yet.
        self.assertEqual(invoice["cash_remittable"], 0)
        self.assertEqual(invoice["distributor_cash"], 100)
        self.assertEqual(invoice["zone_admin_id"], 2)

        preview = payments.preview_payment(
            payments.PaymentPreviewIn(user_id=2, receipt_numbers=[number]),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(preview["count"], 0)
        self.assertIn("still with the distributor", " ".join(preview["errors"]))

        received = pos.receive_distributor_cash(
            own["invoice_id"],
            pos.DistributorCashIn(amount=100),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(received["amount"], 100)
        self.assertEqual(received["distributor_cash"], 0)
        self.assertEqual(received["cash_remittable"], 100)

        invoice = pos.get_invoice(own["invoice_id"], db=self.db, user=self.super_admin)
        self.assertEqual(invoice["cash_handovers"], [])
        self.assertEqual(len(invoice["distributor_receipts"]), 1)
        self.assertEqual(invoice["distributor_receipts"][0]["amount"], 100)
        self.assertEqual(invoice["distributor_receipts"][0]["received_by_name"], "Leader A")
        self.assertEqual(invoice["distributor_receipts"][0]["recorded_by_name"], "Root")

        preview = payments.preview_payment(
            payments.PaymentPreviewIn(user_id=2, receipt_numbers=[number]),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(preview["errors"], [])
        self.assertEqual(preview["total"], 100)

        result = payments.create_payment(
            payments.PaymentIn(user_id=2, receipt_numbers=[number]),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(result["amount"], 100)
        self.assertEqual([item["invoice_number"] for item in result["items"]], [number])

        invoice = pos.get_invoice(own["invoice_id"], db=self.db, user=self.super_admin)
        self.assertEqual(len(invoice["cash_handovers"]), 1)
        handover = invoice["cash_handovers"][0]
        self.assertEqual(handover["receipt_number"], result["receipt_number"])
        self.assertEqual(handover["amount"], 100)
        self.assertEqual(handover["submitted_by_name"], "Leader A")
        self.assertEqual(handover["recorded_by_name"], "Root")

        remaining = payments.preview_payment(
            payments.PaymentPreviewIn(user_id=2, receipt_numbers=[number]),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(remaining["count"], 0)
        self.assertIn("already been handed over", " ".join(remaining["errors"]))

    def test_zone_collected_cash_on_a_distributor_bill_starts_due_to_zone(self):
        from app.routers import payments

        distributor = self.db.execute(
            "SELECT * FROM users WHERE id = 3"
        ).fetchone()
        # The zone leader rang the bill for another distributor and took the
        # customer's cash at billing. The customer's money still starts with the
        # distributor, not with the zone.
        billed = self.bill(
            self.zone_leader,
            distributor_id=distributor["id"],
            amount_received=100,
        )
        number = billed["invoice_number"]

        invoice = pos.get_invoice(billed["invoice_id"], db=self.db, user=self.super_admin)
        self.assertEqual(invoice["status"], "paid")
        self.assertEqual(invoice["distributor_cash"], 100)
        self.assertEqual(invoice["cash_remittable"], 0)

        # Payment In cannot skip the distributor's cash.
        preview = payments.preview_payment(
            payments.PaymentPreviewIn(user_id=2, receipt_numbers=[number]),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(preview["count"], 0)
        self.assertIn("still with the distributor", " ".join(preview["errors"]))

        received = pos.receive_distributor_cash(
            billed["invoice_id"],
            pos.DistributorCashIn(amount=100),
            db=self.db,
            user=self.zone_leader,
        )
        self.assertEqual(received["distributor_cash"], 0)
        self.assertEqual(received["cash_remittable"], 100)

        preview = payments.preview_payment(
            payments.PaymentPreviewIn(user_id=2, receipt_numbers=[number]),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(preview["count"], 1)
        self.assertEqual(preview["total"], 100)

    def test_credit_collected_by_the_zone_is_pending_to_temple(self):
        # A credit bill is settled by the distributor handing the money to the
        # zone, so that cash is already with the zone.
        credit = self.bill(self.zone_leader, distributor_id=3, payment_mode="ledger")
        pos.receive_invoice_payment(
            credit["invoice_id"],
            pos.InvoicePaymentIn(amount=100, method="cash"),
            db=self.db,
            user=self.zone_leader,
        )

        invoice = pos.get_invoice(credit["invoice_id"], db=self.db, user=self.super_admin)
        self.assertEqual(invoice["status"], "paid")
        self.assertEqual(invoice["distributor_cash"], 0)
        self.assertEqual(invoice["cash_remittable"], 100)

    def test_cash_bill_without_an_amount_is_paid_and_due_to_zone(self):
        distributor = self.db.execute("SELECT * FROM users WHERE id = 3").fetchone()
        billed = self.bill(distributor)
        owed = self.bill(self.zone_leader, distributor_id=2)

        for result in (billed, owed):
            # The customer paid when the bill was rung, so nothing is due from
            # them; the whole amount is cash the distributor still holds.
            self.assertEqual(result["status"], "paid")
            self.assertEqual(result["amount_paid"], 100)
            self.assertEqual(result["balance_due"], 0)
            self.assertEqual(result["distributor_cash"], 100)
            self.assertEqual(result["cash_remittable"], 0)

    def test_existing_zone_collected_cash_moves_back_to_due_to_zone(self):
        # Older bills recorded the zone leader as the receiver of a distributor
        # bill's cash. It is still the distributor's money until Receive cash.
        self.db.execute(
            """INSERT INTO invoices
                   (invoice_number, location_id, payment_mode, subtotal, discount,
                    total, status, cashier_id, distributor_id)
               VALUES ('OLD-ZONE', 2, 'cash', 100, 0, 100, 'paid', 2, 3)"""
        )
        invoice_id = self.db.execute(
            "SELECT id FROM invoices WHERE invoice_number = 'OLD-ZONE'"
        ).fetchone()["id"]
        self.db.execute(
            """INSERT INTO invoice_payments
                   (invoice_id, amount, method, received_by)
               VALUES (?, 100, 'cash', 2)""",
            (invoice_id,),
        )
        self.db.commit()

        invoice = pos.get_invoice(invoice_id, db=self.db, user=self.super_admin)
        self.assertEqual(invoice["distributor_cash"], 100)
        self.assertEqual(invoice["cash_remittable"], 0)

        distributors = {
            row["id"]: row for row in distributors_report(db=self.db, user=self.super_admin)
        }
        self.assertEqual(distributors[3]["due_to_zone"], 100)
        self.assertEqual(distributors[3]["pending_to_temple"], 0)

    def test_old_bill_handed_over_before_the_split_stays_settled(self):
        # Older Payment In receipts were recorded against the whole bill while
        # the zone held all of its cash. Once the bill is credited to the zone
        # leader as distributor, that cash must not jump back to Due to zone.
        billed = self.bill(self.zone_leader, distributor_id=2, amount_received=100)
        self.hand_over(billed, 100)
        invoice = pos.get_invoice(
            billed["invoice_id"], db=self.db, user=self.super_admin
        )
        self.assertEqual(invoice["distributor_cash"], 0)
        self.assertEqual(invoice["cash_remittable"], 0)
        districts = {
            row["id"]: row
            for row in distributors_report(db=self.db, user=self.super_admin)
        }
        self.assertEqual(districts[2]["due_to_zone"], 0)
        self.assertEqual(districts[2]["pending_to_temple"], 0)

    def test_old_partly_handed_over_bill_stays_pending_to_temple(self):
        # Only part of the cash reached the temple before the split. The rest
        # stays where it already was, with the zone, not with the distributor.
        billed = self.bill(self.zone_leader, distributor_id=2, amount_received=100)
        self.hand_over(billed, 60)
        invoice = pos.get_invoice(
            billed["invoice_id"], db=self.db, user=self.super_admin
        )
        self.assertEqual(invoice["distributor_cash"], 0)
        self.assertEqual(invoice["cash_remittable"], 40)
        districts = {
            row["id"]: row
            for row in distributors_report(db=self.db, user=self.super_admin)
        }
        self.assertEqual(districts[2]["due_to_zone"], 0)
        self.assertEqual(districts[2]["pending_to_temple"], 40)

    def test_new_bill_receives_then_hands_over_and_settles(self):
        # A handover made now always follows Receive cash, so the whole bill
        # still settles even though the cash started with the distributor.
        billed = self.bill(self.zone_leader, distributor_id=2, amount_received=100)
        pos.receive_distributor_cash(
            billed["invoice_id"],
            pos.DistributorCashIn(amount=100),
            db=self.db,
            user=self.zone_leader,
        )
        self.hand_over(billed, 100)
        invoice = pos.get_invoice(
            billed["invoice_id"], db=self.db, user=self.super_admin
        )
        self.assertEqual(invoice["distributor_cash"], 0)
        self.assertEqual(invoice["cash_remittable"], 0)

    def test_assigning_the_zone_leader_makes_walk_in_cash_due_to_zone(self):
        # A bill rung without selecting the leader as distributor is a walk-in
        # sale, so the zone holds its cash. Assigning the leader moves the same
        # cash into the Due to zone stage without changing the payment.
        walk_in = self.bill(self.zone_leader)
        before = pos.get_invoice(walk_in["invoice_id"], db=self.db, user=self.super_admin)
        self.assertEqual(before["distributor_cash"], 0)
        self.assertEqual(before["cash_remittable"], 100)

        pos.assign_invoice_distributor(
            walk_in["invoice_id"],
            pos.InvoiceDistributorIn(distributor_id=2),
            db=self.db,
            user=self.super_admin,
        )

        after = pos.get_invoice(walk_in["invoice_id"], db=self.db, user=self.super_admin)
        self.assertEqual(after["distributor_id"], 2)
        self.assertEqual(after["distributor_cash"], 100)
        self.assertEqual(after["cash_remittable"], 0)

    def test_bulk_assignment_credits_all_of_a_billers_bills(self):
        from fastapi import HTTPException

        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (6, 'murali', 'not-used', 'Murali', 'zone_admin', 2)"""
        )
        self.db.commit()
        biller = self.db.execute("SELECT * FROM users WHERE id = 6").fetchone()

        first = self.bill(biller)
        second = self.bill(biller)
        already = self.bill(biller, distributor_id=3)
        before = self.db.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]

        # Another zone's leader cannot be credited on this zone's bills.
        with self.assertRaises(HTTPException) as raised:
            pos.assign_invoices_to_distributor_bulk(
                pos.InvoiceBulkDistributorIn(cashier_id=6, distributor_id=4),
                db=self.db,
                user=self.super_admin,
            )
        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("billing zone", raised.exception.detail)

        result = pos.assign_invoices_to_distributor_bulk(
            pos.InvoiceBulkDistributorIn(cashier_id=6, distributor_id=6),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(result["invoice_count"], 2)
        self.assertEqual(result["distributor_id"], 6)
        # Assigning attribution must never create a bill.
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM invoices").fetchone()[0], before
        )

        for billed in (first, second):
            invoice = pos.get_invoice(
                billed["invoice_id"], db=self.db, user=self.super_admin
            )
            self.assertEqual(invoice["distributor_id"], 6)
            self.assertEqual(invoice["distributor_cash"], 100)
            self.assertEqual(invoice["cash_remittable"], 0)
        untouched = pos.get_invoice(
            already["invoice_id"], db=self.db, user=self.super_admin
        )
        self.assertEqual(untouched["distributor_id"], 3)

        # With replace_existing the bill already credited to Distributor A is
        # moved too.
        result = pos.assign_invoices_to_distributor_bulk(
            pos.InvoiceBulkDistributorIn(
                cashier_id=6, distributor_id=6, replace_existing=True
            ),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(result["invoice_count"], 3)
        moved = pos.get_invoice(
            already["invoice_id"], db=self.db, user=self.super_admin
        )
        self.assertEqual(moved["distributor_id"], 6)

    def test_migration_records_old_cash_bills_as_cash_with_the_distributor(self):
        self.db.execute(
            """INSERT INTO invoices
                   (invoice_number, location_id, payment_mode, subtotal, discount,
                    total, status, cashier_id, distributor_id)
               VALUES ('OLD-CASH', 2, 'cash', 100, 0, 100, 'unpaid', 3, 3)"""
        )
        self.db.commit()
        invoice_id = self.db.execute(
            "SELECT id FROM invoices WHERE invoice_number = 'OLD-CASH'"
        ).fetchone()["id"]

        _migrate_distributor_cash_bills(self.db)

        invoice = pos.get_invoice(invoice_id, db=self.db, user=self.super_admin)
        self.assertEqual(invoice["status"], "paid")
        self.assertEqual(invoice["balance_due"], 0)
        self.assertEqual(invoice["distributor_cash"], 100)
        # A second run must not record the money twice.
        _migrate_distributor_cash_bills(self.db)
        payments = self.db.execute(
            "SELECT COUNT(*) FROM invoice_payments WHERE invoice_id = ?", (invoice_id,)
        ).fetchone()[0]
        self.assertEqual(payments, 1)

    def test_distributor_cash_is_due_to_zone_until_received(self):
        from app.routers import payments

        distributor = self.db.execute(
            "SELECT * FROM users WHERE id = 3"
        ).fetchone()
        billed = self.bill(distributor, amount_received=100)
        number = billed["invoice_number"]

        invoice = pos.get_invoice(billed["invoice_id"], db=self.db, user=self.super_admin)
        self.assertEqual(invoice["distributor_id"], 3)
        # The distributor collected the customer's cash, so it is due to the
        # zone and not yet cash the temple can expect from the zone.
        self.assertEqual(invoice["distributor_cash"], 100)
        self.assertEqual(invoice["cash_remittable"], 0)

        preview = payments.preview_payment(
            payments.PaymentPreviewIn(user_id=2, receipt_numbers=[number]),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(preview["count"], 0)
        self.assertIn("still with the distributor", " ".join(preview["errors"]))

        received = pos.receive_distributor_cash(
            billed["invoice_id"],
            pos.DistributorCashIn(amount=100),
            db=self.db,
            user=self.zone_leader,
        )
        self.assertEqual(received["cash_remittable"], 100)
        self.assertEqual(received["distributor_cash"], 0)
        moved = pos.get_invoice(billed["invoice_id"], db=self.db, user=self.super_admin)
        self.assertEqual(moved["cash_remittable"], 100)
        self.assertEqual(moved["distributor_cash"], 0)

        result = payments.create_payment(
            payments.PaymentIn(user_id=2, receipt_numbers=[number]),
            db=self.db,
            user=self.super_admin,
        )
        self.assertEqual(result["amount"], 100)
        settled = pos.get_invoice(billed["invoice_id"], db=self.db, user=self.super_admin)
        self.assertEqual(settled["cash_remittable"], 0)
        self.assertEqual(settled["distributor_cash"], 0)

    def test_receiving_more_than_the_distributor_holds_is_rejected(self):
        from fastapi import HTTPException

        distributor = self.db.execute(
            "SELECT * FROM users WHERE id = 3"
        ).fetchone()
        billed = self.bill(distributor, amount_received=40)

        with self.assertRaises(HTTPException) as raised:
            pos.receive_distributor_cash(
                billed["invoice_id"],
                pos.DistributorCashIn(amount=120),
                db=self.db,
                user=self.zone_leader,
            )

        self.assertEqual(raised.exception.status_code, 400)

    def test_bulk_receive_moves_several_cash_bills_to_the_zone(self):
        from fastapi import HTTPException

        distributor = self.db.execute(
            "SELECT * FROM users WHERE id = 3"
        ).fetchone()
        first = self.bill(distributor)
        second = self.bill(distributor)

        result = pos.receive_distributor_cash_bulk(
            pos.DistributorCashBulkIn(
                invoice_ids=[first["invoice_id"], second["invoice_id"]]
            ),
            db=self.db,
            user=self.zone_leader,
        )
        self.assertEqual(result["invoice_count"], 2)
        self.assertEqual(result["total"], 200)
        for billed in (first, second):
            invoice = pos.get_invoice(
                billed["invoice_id"], db=self.db, user=self.super_admin
            )
            self.assertEqual(invoice["distributor_cash"], 0)
            self.assertEqual(invoice["cash_remittable"], 100)

        # A bill whose cash the zone already holds cannot be received twice.
        with self.assertRaises(HTTPException) as again:
            pos.receive_distributor_cash_bulk(
                pos.DistributorCashBulkIn(invoice_ids=[first["invoice_id"]]),
                db=self.db,
                user=self.zone_leader,
            )
        self.assertEqual(again.exception.status_code, 409)

        # One handover must belong to a single distributor.
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (5, 'dist-b', 'not-used', 'Distributor B', 'distributor', 2)"""
        )
        self.db.commit()
        other_distributor = self.db.execute(
            "SELECT * FROM users WHERE id = 5"
        ).fetchone()
        third = self.bill(distributor)
        fourth = self.bill(other_distributor)

        with self.assertRaises(HTTPException) as mixed:
            pos.receive_distributor_cash_bulk(
                pos.DistributorCashBulkIn(
                    invoice_ids=[third["invoice_id"], fourth["invoice_id"]]
                ),
                db=self.db,
                user=self.zone_leader,
            )
        self.assertEqual(mixed.exception.status_code, 400)
        self.assertIn("one distributor", mixed.exception.detail)

    def test_each_receive_cash_gets_its_own_receipt_number(self):
        first = self.bill(self.zone_leader, distributor_id=2, amount_received=100)
        second = self.bill(self.zone_leader, distributor_id=2, amount_received=100)
        one = pos.receive_distributor_cash(
            first["invoice_id"],
            pos.DistributorCashIn(amount=100),
            db=self.db,
            user=self.zone_leader,
        )
        two = pos.receive_distributor_cash(
            second["invoice_id"],
            pos.DistributorCashIn(amount=100),
            db=self.db,
            user=self.zone_leader,
        )
        self.assertEqual(one["receipt_number"], "DCR-leader-a-0001")
        self.assertEqual(two["receipt_number"], "DCR-leader-a-0002")
        invoice = pos.get_invoice(
            first["invoice_id"], db=self.db, user=self.super_admin
        )
        self.assertEqual(
            invoice["distributor_receipts"][0]["receipt_number"],
            "DCR-leader-a-0001",
        )

    def test_receive_cash_receipts_can_be_traced_like_payment_in(self):
        from app.routers import payments

        distributor = self.db.execute(
            "SELECT * FROM users WHERE id = 3"
        ).fetchone()
        first = self.bill(distributor)
        second = self.bill(distributor)
        result = pos.receive_distributor_cash_bulk(
            pos.DistributorCashBulkIn(
                invoice_ids=[first["invoice_id"], second["invoice_id"]],
                note="Evening collection",
            ),
            db=self.db,
            user=self.zone_leader,
        )
        number = result["receipt_number"]
        self.assertEqual(number, "DCR-leader-a-0001")

        receipts = pos.list_distributor_cash_receipts(
            db=self.db, user=self.super_admin
        )
        group = next(row for row in receipts if row["receipt_number"] == number)
        self.assertEqual(group["bill_count"], 2)
        self.assertEqual(group["amount"], 200)
        self.assertEqual(group["handed_over"], 0)
        self.assertEqual(group["pending"], 200)
        self.assertEqual(group["distributor_name"], "Distributor A")
        self.assertEqual(group["note"], "Evening collection")

        # Hand over only the first bill, then follow the same receipt again.
        payments.create_payment(
            payments.PaymentIn(
                user_id=2, receipt_numbers=[first["invoice_number"]]
            ),
            db=self.db,
            user=self.super_admin,
        )
        receipts = pos.list_distributor_cash_receipts(
            db=self.db, user=self.super_admin
        )
        group = next(row for row in receipts if row["receipt_number"] == number)
        self.assertEqual(group["handed_over"], 100)
        self.assertEqual(group["pending"], 100)
        bills = {bill["invoice_number"]: bill for bill in group["bills"]}
        handed_over_bill = bills[first["invoice_number"]]
        pending_bill = bills[second["invoice_number"]]
        self.assertEqual(handed_over_bill["handed_over"], 100)
        self.assertEqual(len(handed_over_bill["payment_in_receipts"]), 1)
        self.assertEqual(pending_bill["handed_over"], 0)
        self.assertEqual(pending_bill["payment_in_receipts"], [])


class BulkAssignRouteTests(unittest.TestCase):
    """The bulk assignment is reachable over HTTP and super-admin only."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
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
               VALUES (?, ?, ?, ?, ?, ?)""",
            [
                (1, "root", "not-used", "Root", "super_admin", None),
                (6, "murali", "not-used", "Murali", "zone_admin", 2),
            ],
        )
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price)
               VALUES (1, 'Book A', '111', 100)"""
        )
        self.db.execute(
            "INSERT INTO stock (book_id, location_id, qty) VALUES (1, 2, 20)"
        )
        self.db.commit()
        self.super_admin = self.db.execute(
            "SELECT * FROM users WHERE id = 1"
        ).fetchone()
        self.biller = self.db.execute(
            "SELECT * FROM users WHERE id = 6"
        ).fetchone()

    def tearDown(self):
        self.db.close()

    def bill(self):
        return pos.create_invoice(
            pos.InvoiceIn(
                customer_name="Customer",
                customer_phone="9999999999",
                payment_mode="cash",
                items=[pos.InvoiceItemIn(barcode="111", qty=1)],
            ),
            db=self.db,
            user=self.biller,
        )

    def client_for(self, user):
        app = FastAPI()
        app.include_router(pos.router)
        app.dependency_overrides[get_current_user] = lambda: user
        app.dependency_overrides[get_db] = lambda: self.db
        return TestClient(app)

    def test_super_admin_can_assign_a_billers_bills_over_http(self):
        billed = self.bill()

        with self.client_for(self.super_admin) as admin:
            response = admin.post(
                "/api/pos/invoices/assign-distributor/bulk",
                json={"cashier_id": 6, "distributor_id": 6},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["invoice_count"], 1)
        invoice = pos.get_invoice(
            billed["invoice_id"], db=self.db, user=self.super_admin
        )
        self.assertEqual(invoice["distributor_cash"], 100)

    def test_zone_leader_cannot_assign_a_billers_bills(self):
        self.bill()
        with self.client_for(self.biller) as leader:
            response = leader.post(
                "/api/pos/invoices/assign-distributor/bulk",
                json={"cashier_id": 6, "distributor_id": 6},
            )
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
