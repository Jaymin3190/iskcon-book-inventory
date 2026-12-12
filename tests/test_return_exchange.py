import sqlite3
import unittest

from fastapi import HTTPException

from app.database import SCHEMA, _migrate_return_exchange
from app.routers.stock import ReturnIn, ReturnItemIn, create_return, delete_return, get_return, list_returns, process_return


class ReturnExchangeTests(unittest.TestCase):
    """A zone can hand back unsold books and take other titles in one document."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        _migrate_return_exchange(self.db)
        self.db.execute(
            """INSERT INTO locations (id, code, name, type, parent_id)
               VALUES (1, 'WH', 'Godown', 'warehouse', NULL)"""
        )
        self.db.execute(
            """INSERT INTO locations (id, code, name, type, parent_id)
               VALUES (2, 'TZ', 'Temple Zone', 'zone', 1)"""
        )
        self.db.execute(
            """INSERT INTO locations (id, code, name, type, parent_id)
               VALUES (3, 'GN', 'Gokul Nagar', 'zone', 1)"""
        )
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (1, 'superadmin', 'x', 'Super Admin', 'super_admin', NULL)"""
        )
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (2, 'leader-temple-zone', 'x', 'Zone Leader', 'zone_admin', 2)"""
        )
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (3, 'templeAdmin', 'x', 'Temple Admin', 'temple', 1)"""
        )
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price, cost_price)
               VALUES (1, 'Bhagavad-gita', '111', 100, 50)"""
        )
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price, cost_price)
               VALUES (2, 'Srimad-Bhagavatam', '222', 50, 25)"""
        )
        self.set_stock(1, 2, 5)   # the zone holds 5 Gitas
        self.set_stock(2, 1, 4)   # the godown holds 4 Bhagavatams
        self.set_stock(1, 1, 0)
        self.db.commit()
        self.admin = self.user(1)
        self.zone_admin = self.user(2)
        self.temple = self.user(3)

    def tearDown(self):
        self.db.close()

    def user(self, user_id):
        return dict(self.db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())

    def set_stock(self, book_id, location_id, qty):
        self.db.execute(
            "INSERT INTO stock (book_id, location_id, qty) VALUES (?,?,?)",
            (book_id, location_id, qty),
        )

    def stock(self, book_id, location_id):
        row = self.db.execute(
            "SELECT qty FROM stock WHERE book_id = ? AND location_id = ?",
            (book_id, location_id),
        ).fetchone()
        return row["qty"] if row else 0

    def exchange(self, user=None, out=None, inn=None, source=1, location=2):
        return create_return(
            ReturnIn(
                location_id=location,
                exchange_location_id=source,
                reason="Unsold titles exchanged",
                items=out or [ReturnItemIn(book_id=1, qty=2)],
                exchange_items=inn or [ReturnItemIn(book_id=2, qty=1)],
            ),
            db=self.db,
            user=user or self.zone_admin,
        )

    def test_exchange_takes_both_sides_out_of_stock_then_completes_the_swap(self):
        result = self.exchange()

        self.assertTrue(result["return_number"].startswith("EXC-"))
        self.assertTrue(result["exchange"])
        self.assertEqual(self.stock(1, 2), 3)  # two Gitas left the zone
        self.assertEqual(self.stock(2, 1), 3)  # one Bhagavatam left the godown
        self.assertEqual(self.stock(2, 2), 0)  # nothing has arrived yet

        process_return(return_id=result["id"], db=self.db, user=self.admin)

        self.assertEqual(self.stock(1, 1), 2)  # godown got the Gitas back
        self.assertEqual(self.stock(1, 2), 3)
        self.assertEqual(self.stock(2, 1), 3)
        self.assertEqual(self.stock(2, 2), 1)  # zone got the Bhagavatam

        stored = self.db.execute(
            "SELECT status, credit_location_id FROM returns WHERE id = ?", (result["id"],)
        ).fetchone()
        self.assertEqual(stored["status"], "processed")
        self.assertEqual(stored["credit_location_id"], 1)

    def test_a_zone_admin_can_only_exchange_with_locations_they_can_see(self):
        with self.assertRaises(HTTPException) as caught:
            self.exchange(source=3)  # another zone, not the godown or their own zone
        self.assertEqual(caught.exception.status_code, 403)

    def test_temple_users_cannot_record_an_exchange(self):
        with self.assertRaises(HTTPException) as caught:
            self.exchange(user=self.temple)
        self.assertEqual(caught.exception.status_code, 403)

    def test_exchange_needs_books_on_both_sides(self):
        with self.assertRaises(HTTPException) as caught:
            create_return(
                ReturnIn(location_id=2, exchange_location_id=1, items=[ReturnItemIn(book_id=1, qty=1)]),
                db=self.db,
                user=self.zone_admin,
            )
        self.assertEqual(caught.exception.status_code, 400)

    def test_exchange_source_must_differ_from_the_returning_location(self):
        with self.assertRaises(HTTPException) as caught:
            self.exchange(source=2)
        self.assertEqual(caught.exception.status_code, 400)

    def test_insufficient_stock_on_either_side_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            self.exchange(inn=[ReturnItemIn(book_id=2, qty=9)])
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn("exchange", caught.exception.detail)

    def test_delete_puts_both_sides_back(self):
        result = self.exchange()
        delete_return(return_id=result["id"], db=self.db, user=self.admin)

        self.assertEqual(self.stock(1, 2), 5)
        self.assertEqual(self.stock(2, 1), 4)
        self.assertEqual(self.stock(2, 2), 0)

    def test_detail_shows_both_sides_and_the_value_difference(self):
        result = self.exchange()
        detail = get_return(return_id=result["id"], db=self.db, user=self.zone_admin)

        self.assertEqual(detail["exchange_location_name"], "Godown")
        self.assertEqual([item["qty"] for item in detail["items"]], [2])
        self.assertEqual([item["qty"] for item in detail["exchange_items"]], [1])
        self.assertEqual(detail["returned_value"], 200)
        self.assertEqual(detail["exchange_value"], 50)
        self.assertEqual(detail["value_difference"], 150)

    def test_list_reports_books_out_and_books_in(self):
        result = self.exchange()
        rows = list_returns(db=self.db, user=self.zone_admin)

        row = next(r for r in rows if r["id"] == result["id"])
        self.assertEqual(row["units"], 2)
        self.assertEqual(row["exchange_units"], 1)
        self.assertEqual(row["exchange_location_name"], "Godown")

    def test_a_plain_return_still_works_and_needs_no_exchange_location(self):
        result = create_return(
            ReturnIn(location_id=2, reason="Damaged cover", items=[ReturnItemIn(book_id=1, qty=1)]),
            db=self.db,
            user=self.temple,
        )

        self.assertTrue(result["return_number"].startswith("RET-"))
        self.assertFalse(result["exchange"])
        detail = get_return(return_id=result["id"], db=self.db, user=self.admin)
        self.assertEqual(detail["exchange_items"], [])
        self.assertEqual(detail["value_difference"], 100)
        process_return(return_id=result["id"], credit_location_id=1, db=self.db, user=self.admin)
        self.assertEqual(self.stock(1, 1), 1)


if __name__ == "__main__":
    unittest.main()
