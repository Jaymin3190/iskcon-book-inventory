import sqlite3
import unittest

from app.database import SCHEMA, _migrate_profile_scoping
from app.services.profile import PROFILE_TABLES, get_active_profile


class ProfileScopingTests(unittest.TestCase):
    """The data model is ready for Non-Marathon before the UI uses it."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self.db.execute(
            "INSERT INTO app_settings (key, value) VALUES ('active_profile', 'marathon')"
        )
        _migrate_profile_scoping(self.db)
        self.db.execute(
            """INSERT INTO locations (id, code, name, type)
               VALUES (1, 'TZ', 'templeZone', 'zone')"""
        )
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role, zone_id)
               VALUES (1, 'clerk', 'not-used', 'Clerk', 'zone_admin', 1)"""
        )
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price, cost_price)
               VALUES (1, 'Bhagavad-gita As It Is', '111', 100, 50)"""
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def add_invoice(self, number):
        cursor = self.db.execute(
            """INSERT INTO invoices (invoice_number, location_id, payment_mode, total)
               VALUES (?, 1, 'cash', 100)""",
            (number,),
        )
        return cursor.lastrowid

    def set_active(self, profile):
        self.db.execute(
            "UPDATE app_settings SET value = ? WHERE key = 'active_profile'",
            (profile,),
        )

    def profile_of(self, table, row_id):
        return self.db.execute(
            f"SELECT profile FROM {table} WHERE id = ?", (row_id,)
        ).fetchone()["profile"]

    def test_every_transactional_table_has_a_marathon_default(self):
        for table in PROFILE_TABLES:
            columns = {
                row["name"]: row for row in self.db.execute(f"PRAGMA table_info({table})")
            }
            self.assertIn("profile", columns, table)
            self.assertEqual(columns["profile"]["notnull"], 1, table)
            self.assertEqual(columns["profile"]["dflt_value"], "'marathon'", table)

    def test_every_stamped_table_has_a_profile_trigger(self):
        triggers = {
            row[0]
            for row in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            )
        }
        for table in PROFILE_TABLES:
            if table == "books":
                # The catalogue writes its profile explicitly (see database.py).
                continue
            self.assertIn(f"trg_{table}_profile", triggers, table)

    def test_new_rows_are_stamped_with_the_active_profile(self):
        first = self.add_invoice("INV-clerk-0001")
        self.assertEqual(self.profile_of("invoices", first), "marathon")

        self.set_active("non_marathon")
        second = self.add_invoice("INV-clerk-0002")

        self.assertEqual(self.profile_of("invoices", second), "non_marathon")
        self.assertEqual(self.profile_of("invoices", first), "marathon")
        self.assertEqual(get_active_profile(self.db), "non_marathon")

    def test_payments_follow_their_invoice_not_the_active_profile(self):
        first = self.add_invoice("INV-clerk-0001")
        self.set_active("non_marathon")
        second = self.add_invoice("INV-clerk-0002")

        old_payment = self.db.execute(
            """INSERT INTO invoice_payments (invoice_id, amount, method)
               VALUES (?, 100, 'cash')""",
            (first,),
        ).lastrowid
        new_payment = self.db.execute(
            """INSERT INTO invoice_payments (invoice_id, amount, method)
               VALUES (?, 100, 'cash')""",
            (second,),
        ).lastrowid

        self.assertEqual(self.profile_of("invoice_payments", old_payment), "marathon")
        self.assertEqual(self.profile_of("invoice_payments", new_payment), "non_marathon")

    def test_other_records_are_stamped_too(self):
        self.set_active("non_marathon")
        expense = self.db.execute(
            """INSERT INTO expenses (expense_date, category, amount)
               VALUES ('2026-12-07', 'travel', 50)"""
        ).lastrowid
        movement = self.db.execute(
            """INSERT INTO stock_movements (book_id, location_id, qty, change_type)
               VALUES (1, 1, -1, 'sale')"""
        ).lastrowid

        self.assertEqual(self.profile_of("expenses", expense), "non_marathon")
        # A movement belongs to the book it moves, not to the active profile.
        self.assertEqual(self.profile_of("stock_movements", movement), "marathon")

    def test_stock_and_movements_follow_the_book(self):
        self.set_active("non_marathon")
        book = self.db.execute(
            """INSERT INTO books (title, barcode, price, cost_price, profile)
               VALUES ('Non-Marathon title', '111', 100, 50, 'non_marathon')"""
        ).lastrowid
        self.db.execute(
            "INSERT INTO stock (book_id, location_id, qty) VALUES (?, 1, 4)",
            (book,),
        )
        movement = self.db.execute(
            """INSERT INTO stock_movements (book_id, location_id, qty, change_type)
               VALUES (?, 1, 4, 'STOCK_IN')""",
            (book,),
        ).lastrowid

        # The new book took the non-Marathon barcode slot.
        self.assertEqual(self.profile_of("books", book), "non_marathon")
        self.assertEqual(
            self.db.execute(
                "SELECT profile FROM stock WHERE book_id = ?", (book,)
            ).fetchone()["profile"],
            "non_marathon",
        )
        self.assertEqual(self.profile_of("stock_movements", movement), "non_marathon")

        # A stock row for a Marathon book stays Marathon even while Non-Marathon
        # is switched on.
        self.db.execute("INSERT INTO stock (book_id, location_id, qty) VALUES (1, 1, 2)")
        self.assertEqual(
            self.db.execute(
                "SELECT profile FROM stock WHERE book_id = 1"
            ).fetchone()["profile"],
            "marathon",
        )

    def test_unknown_stored_profile_falls_back_to_marathon(self):
        self.set_active("christmas")
        invoice = self.add_invoice("INV-clerk-0001")

        self.assertEqual(self.profile_of("invoices", invoice), "marathon")
        self.assertEqual(get_active_profile(self.db), "marathon")

    def test_existing_rows_stay_in_marathon_when_the_column_is_added(self):
        legacy = sqlite3.connect(":memory:")
        legacy.execute("CREATE TABLE invoices (id INTEGER PRIMARY KEY AUTOINCREMENT, total NUMERIC)")
        legacy.execute("INSERT INTO invoices (total) VALUES (10)")

        _migrate_profile_scoping(legacy)
        _migrate_profile_scoping(legacy)

        row = legacy.execute("SELECT profile FROM invoices").fetchone()
        self.assertEqual(row[0], "marathon")
        columns = {row[1] for row in legacy.execute("PRAGMA table_info(invoices)")}
        self.assertIn("profile", columns)
        legacy.close()


if __name__ == "__main__":
    unittest.main()
