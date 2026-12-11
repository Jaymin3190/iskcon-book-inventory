import sqlite3
import unittest

from fastapi import HTTPException

from app.database import SCHEMA
from app.routers.reports import (
    distributor_details,
    distributor_sales_report,
    distributors_report,
    godown_overview,
    my_sales,
    sales_by_book,
    stock_summary,
    stock_summary_books,
    transfer_status_details,
    transfers_report,
    zone_books_report,
    zone_overview,
)


class ReportDetailsTests(unittest.TestCase):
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
                (4, "STORE-A", "Store A", "store", 2),
            ],
        )
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (1, 'dist-a', 'not-used', 'Distributor A', 'distributor', 2)"""
        )
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (5, 'godown-dist', 'not-used', 'Godown Distributor', 'distributor', NULL)"""
        )
        self.db.executemany(
            """INSERT INTO books (id, title, barcode, price)
               VALUES (?, ?, ?, ?)""",
            [
                (1, "Book A", "111", 100),
                (2, "Book B", "222", 200),
            ],
        )
        self.db.execute(
            "INSERT INTO stock (book_id, location_id, qty) VALUES (1, 2, 5)"
        )
        self.db.execute(
            "INSERT INTO stock (book_id, location_id, qty) VALUES (2, 4, 2)"
        )
        self.db.execute(
            "INSERT INTO stock (book_id, location_id, qty) VALUES (1, 1, 4)"
        )
        self.db.execute(
            "INSERT INTO stock (book_id, location_id, qty) VALUES (2, 1, 6)"
        )
        self.db.executemany(
            """INSERT INTO stock_movements
                   (book_id, location_id, qty, change_type, ref_type)
               VALUES (?, ?, ?, ?, 'transfers')""",
            [
                (1, 2, 10, "TRANSFER_IN"),
                (1, 2, -2, "TRANSFER_REVERSED_OUT"),
                (2, 4, 3, "TRANSFER_IN"),
            ],
        )
        self.db.executemany(
            """INSERT INTO invoices
                   (id, invoice_number, location_id, payment_mode, subtotal, discount, total, status)
               VALUES (?, ?, ?, 'cash', ?, 0, ?, 'paid')""",
            [
                (1, "INV-A", 2, 200, 200),
                (2, "INV-B", 3, 300, 300),
            ],
        )
        self.db.executemany(
            """INSERT INTO invoice_items
                   (invoice_id, book_id, qty, unit_price, line_total)
               VALUES (?, ?, ?, ?, ?)""",
            [
                (1, 1, 2, 100, 200),
                (2, 2, 1, 300, 300),
            ],
        )
        self.db.execute("UPDATE invoices SET cashier_id = 1 WHERE id = 1")
        self.db.execute(
            """INSERT INTO invoices
                   (id, invoice_number, location_id, payment_mode, subtotal, discount, total,
                    status, distributor_id)
               VALUES (3, 'INV-GODOWN', 1, 'cash', 900, 0, 900, 'paid', 1)"""
        )
        self.db.execute(
            """INSERT INTO invoice_items
                   (invoice_id, book_id, qty, unit_price, line_total)
               VALUES (3, 1, 9, 100, 900)"""
        )
        self.db.execute(
            """INSERT INTO invoices
                   (id, invoice_number, location_id, payment_mode, subtotal, discount, total,
                    status, distributor_id)
               VALUES (4, 'INV-GODOWN-UNASSIGNED', 1, 'upi', 400, 0, 400, 'partial', 5)"""
        )
        self.db.execute(
            """INSERT INTO invoice_items
                   (invoice_id, book_id, qty, unit_price, line_total)
               VALUES (4, 2, 2, 200, 400)"""
        )
        self.db.executemany(
            """INSERT INTO invoice_payments
                   (invoice_id, amount, method, received_by)
               VALUES (?, ?, ?, 1)""",
            [(3, 900, "cash"), (4, 200, "upi")],
        )
        self.db.executemany(
            """INSERT INTO transfers
                   (id, request_number, from_location_id, to_location_id, status)
               VALUES (?, ?, ?, ?, ?)""",
            [
                (1, "TRF-A", 1, 2, "requested"),
                (2, "TRF-B", 1, 3, "requested"),
                (3, "TRF-OUT", 2, 1, "approved"),
            ],
        )
        self.db.executemany(
            "INSERT INTO transfer_items (transfer_id, book_id, qty) VALUES (?, ?, ?)",
            [(1, 1, 4), (1, 2, 3), (2, 2, 8), (3, 1, 2)],
        )
        self.db.commit()
        self.zone_admin = {"role": "zone_admin", "zone_id": 2}
        self.super_admin = {"role": "super_admin", "zone_id": None}
        self.distributor = {"id": 1, "role": "distributor", "zone_id": 2}

    def tearDown(self):
        self.db.close()

    def test_my_sales_returns_only_the_signed_in_distributors_books(self):
        data = my_sales(db=self.db, user=self.distributor)

        self.assertEqual(data["distributor"]["id"], 1)
        self.assertEqual(data["summary"]["invoice_count"], 2)
        self.assertEqual(data["summary"]["books_sold"], 11)
        self.assertEqual(
            [(book["title"], book["qty"]) for book in data["books"]],
            [("Book A", 11)],
        )
        self.assertEqual(
            [invoice["invoice_number"] for invoice in data["invoices"]],
            ["INV-GODOWN", "INV-A"],
        )

    def test_stock_details_include_books_with_zero_stock(self):
        details = stock_summary_books(2, db=self.db, user=self.zone_admin)

        self.assertEqual(details["location"]["name"], "Zone A")
        self.assertEqual(
            [(book["title"], book["qty"]) for book in details["books"]],
            [("Book A", 5), ("Book B", 0)],
        )

    def test_stock_details_reject_locations_outside_user_scope(self):
        with self.assertRaises(HTTPException) as error:
            stock_summary_books(3, db=self.db, user=self.zone_admin)

        self.assertEqual(error.exception.status_code, 403)

    def test_stock_summary_shows_zone_totals_and_child_location_counts(self):
        summary = {
            row["location_id"]: row
            for row in stock_summary(db=self.db, user=self.super_admin)
        }

        self.assertEqual(
            (summary[2]["books_taken"], summary[2]["books_sold"], summary[2]["books_left"]),
            (11, 2, 7),
        )
        self.assertEqual(summary[2]["direct_total_units"], 5)
        self.assertEqual(
            (summary[4]["books_taken"], summary[4]["books_sold"], summary[4]["books_left"]),
            (3, 0, 2),
        )
        self.assertEqual(summary[4]["parent_name"], "Zone A")

    def test_zone_admin_stock_summary_includes_zone_and_own_child_only(self):
        summary = {
            row["location_id"]: row
            for row in stock_summary(db=self.db, user=self.zone_admin)
        }

        self.assertEqual(set(summary), {2, 4})
        self.assertEqual(summary[2]["books_left"], 7)
        self.assertEqual(summary[4]["books_left"], 2)

    def test_sales_book_breakdown_is_limited_to_selected_location(self):
        books = sales_by_book(location_id=2, db=self.db, user=self.zone_admin)

        self.assertEqual([(book["title"], book["qty_sold"]) for book in books], [("Book A", 2)])
        self.assertEqual(sales_by_book(location_id=3, db=self.db, user=self.zone_admin), [])

    def test_zone_admin_transfer_summary_and_details_only_include_destination_zone(self):
        summary = transfers_report(db=self.db, user=self.zone_admin)
        details = transfer_status_details("requested", db=self.db, user=self.zone_admin)

        self.assertEqual(summary, [{"status": "requested", "n": 1}])
        self.assertEqual(details["transfer_count"], 1)
        self.assertEqual(details["total_units"], 7)
        self.assertEqual(
            [(book["title"], book["qty"]) for book in details["books"]],
            [("Book A", 4), ("Book B", 3)],
        )
        self.assertEqual([transfer["request_number"] for transfer in details["transfers"]], ["TRF-A"])

    def test_super_admin_transfer_details_include_all_matching_locations(self):
        details = transfer_status_details("requested", db=self.db, user=self.super_admin)

        self.assertEqual(details["transfer_count"], 2)
        self.assertEqual(details["total_units"], 15)

    def test_distributor_list_is_ordered_by_books_sold(self):
        rows = distributors_report(db=self.db, user=self.super_admin)

        books = [row["books_sold"] for row in rows]
        self.assertEqual(books, sorted(books, reverse=True))
        self.assertEqual(rows[0]["id"], 1)
        self.assertEqual(rows[0]["books_sold"], 11)

    def test_pending_to_temple_is_cash_collected_minus_handed_over(self):
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (2, 'zone-a-admin', 'not-used', 'Zone A Admin', 'zone_admin', 2)"""
        )
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (6, 'temple-user', 'not-used', 'Temple User', 'temple', NULL)"""
        )
        self.db.executemany(
            """INSERT INTO invoices
                   (id, invoice_number, location_id, payment_mode, subtotal, discount, total,
                    status, cashier_id, distributor_id)
               VALUES (?, ?, 2, ?, ?, 0, ?, 'paid', ?, ?)""",
            [
                (5, "INV-CASH", "cash", 1000, 1000, 1, 1),
                (6, "INV-UPI", "upi", 500, 500, 1, 1),
                (7, "INV-TEMPLE", "cash", 700, 700, 6, None),
            ],
        )
        self.db.executemany(
            """INSERT INTO invoice_payments (invoice_id, amount, method)
               VALUES (?, ?, ?)""",
            [(5, 1000, "cash"), (6, 500, "upi"), (7, 700, "cash")],
        )
        self.db.execute(
            """INSERT INTO cash_submissions
                   (id, receipt_number, zone_id, submitted_by, recorded_by, amount, invoice_count)
               VALUES (1, 'RCV-1', 2, 1, 1, 300, 1)"""
        )
        self.db.execute(
            """INSERT INTO cash_submission_items
                   (submission_id, invoice_id, invoice_number, amount)
               VALUES (1, 5, 'INV-CASH', 300)"""
        )
        self.db.commit()

        distributors = {row["id"]: row for row in distributors_report(db=self.db, user=self.super_admin)}
        details = distributor_details(1, db=self.db, user=self.super_admin)
        zones = {row["id"]: row for row in zone_overview(db=self.db, user=self.super_admin)}

        # ₹1000 cash collected on INV-CASH is still with the distributor, so
        # ₹700 (after the ₹300 already handed over) is due to the zone. It only
        # becomes cash pending to the temple once the leader receives it.
        # UPI and temple-billed cash are excluded.
        self.assertEqual(distributors[1]["pending_to_temple"], 0.0)
        # The ₹900 godown bill paid in cash to the distributor is due too.
        self.assertEqual(distributors[1]["due_to_zone"], 1600.0)
        self.assertEqual(details["summary"]["pending_to_temple"], 0.0)
        self.assertEqual(details["summary"]["due_to_zone"], 1600.0)
        self.assertEqual(zones[2]["pending_cash"], 0.0)
        self.assertEqual(zones[2]["due_to_zone"], 700.0)
        # A distributor without a zone never owes a zone handover.
        self.assertEqual(distributors[5]["pending_to_temple"], 0.0)
        self.assertEqual(distributors[5]["due_to_zone"], 0.0)

    def test_godown_sale_is_attributed_to_selected_distributor_and_zone(self):
        distributors = distributors_report(db=self.db, user=self.super_admin)
        details = distributor_details(1, db=self.db, user=self.super_admin)
        zones = {row["id"]: row for row in zone_overview(db=self.db, user=self.super_admin)}

        distributor_by_id = {row["id"]: row for row in distributors}
        self.assertEqual(distributor_by_id[1]["books_sold"], 11)
        self.assertEqual(distributor_by_id[5]["books_sold"], 2)
        self.assertIsNone(distributor_by_id[5]["zone_name"])
        self.assertEqual(details["summary"]["books_sold"], 11)
        self.assertEqual(details["books"][0]["qty"], 11)
        self.assertEqual(zones[2]["books_sold"], 2)
        self.assertEqual(len(distributor_sales_report(db=self.db, user=self.super_admin)), 3)

        zone_admin = {"role": "zone_admin", "zone_id": 2}
        zone_sales = distributor_sales_report(db=self.db, user=zone_admin)
        self.assertEqual([sale["invoice_number"] for sale in zone_sales], ["INV-A"])

    def test_godown_overview_reports_direct_warehouse_sales_and_stock_only(self):
        summary = godown_overview(db=self.db, user=self.super_admin)

        self.assertEqual(summary["name"], "Warehouse")
        self.assertEqual(summary["books_taken"], None)
        self.assertEqual(summary["books_sold"], 11)
        self.assertEqual(summary["stock_units"], 10)
        self.assertEqual(summary["stock_value"], 1600)
        self.assertEqual(summary["invoice_count"], 2)
        self.assertEqual(summary["revenue"], 1300)
        self.assertEqual(summary["collected"], 1100)
        self.assertEqual(summary["outstanding"], 200)
        self.assertEqual(summary["cash_total"], 900)
        self.assertEqual(summary["upi_total"], 400)

    def test_zone_overview_counts_received_taken_sold_and_remaining_books(self):
        zones = {row["id"]: row for row in zone_overview(db=self.db, user=self.super_admin)}

        self.assertEqual(zones[2]["books_taken"], 11)
        self.assertEqual(zones[2]["books_sold"], 2)
        self.assertEqual(zones[2]["stock_units"], 7)
        self.assertEqual(zones[3]["books_taken"], 0)
        self.assertEqual(zones[3]["stock_units"], 0)

    def test_zone_book_report_breaks_taken_sold_and_left_down_by_book(self):
        books = {
            row["book_id"]: row
            for row in zone_books_report(2, db=self.db, user=self.super_admin)
        }

        self.assertEqual(
            (books[1]["books_taken"], books[1]["books_sold"], books[1]["books_left"]),
            (8, 2, 5),
        )
        self.assertEqual(
            (books[2]["books_taken"], books[2]["books_sold"], books[2]["books_left"]),
            (3, 0, 2),
        )

    def test_zone_book_report_is_limited_to_the_zone_admins_zone(self):
        with self.assertRaises(HTTPException) as raised:
            zone_books_report(3, db=self.db, user=self.zone_admin)

        self.assertEqual(raised.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
