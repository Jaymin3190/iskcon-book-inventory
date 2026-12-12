import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import app.database as database


class DistributorCashReceiptNumberUpgradeTests(unittest.TestCase):
    """A live database upgrades even though its receipts table predates the
    receipt number column.

    The column has to be added before anything indexes it, otherwise startup
    fails with "no such column: receipt_number".
    """

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "inventory.db"
        self.patcher = patch.object(database, "DB_PATH", self.db_path)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def make_version_five_database(self):
        conn = sqlite3.connect(self.db_path)
        conn.executescript(
            """
            CREATE TABLE distributor_cash_receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_id INTEGER NOT NULL,
                amount NUMERIC NOT NULL,
                received_by INTEGER NOT NULL,
                received_at TEXT NOT NULL DEFAULT (datetime('now')),
                note TEXT,
                recorded_by INTEGER NOT NULL,
                profile TEXT NOT NULL DEFAULT 'marathon'
            );
            INSERT INTO distributor_cash_receipts
                (invoice_id, amount, received_by, recorded_by, note)
            VALUES (7, 100, 1, 1, 'Old receive');
            PRAGMA user_version = 5;
            """
        )
        conn.commit()
        conn.close()

    def test_old_receipts_table_gains_a_receipt_number(self):
        self.make_version_five_database()

        database.init_db()

        conn = sqlite3.connect(self.db_path)
        self.addCleanup(conn.close)
        columns = [
            row[1]
            for row in conn.execute("PRAGMA table_info(distributor_cash_receipts)")
        ]
        self.assertIn("receipt_number", columns)
        self.assertEqual(
            conn.execute(
                "SELECT receipt_number, amount FROM distributor_cash_receipts"
            ).fetchone(),
            (None, 100),
        )
        indexes = [
            row[1]
            for row in conn.execute("PRAGMA index_list(distributor_cash_receipts)")
        ]
        self.assertIn("idx_distributor_cash_receipts_number", indexes)
        self.assertEqual(
            conn.execute(
                """SELECT COUNT(*) FROM sqlite_master
                    WHERE type = 'table' AND name = 'distributor_cash_sequences'"""
            ).fetchone()[0],
            1,
        )
        self.assertEqual(
            conn.execute("PRAGMA user_version").fetchone()[0],
            database.SCHEMA_VERSION,
        )


    def test_report_indexes_are_created(self):
        database.init_db()

        conn = sqlite3.connect(self.db_path)
        self.addCleanup(conn.close)
        indexes = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")
        }
        for name in (
            "idx_invoice_items_invoice",
            "idx_invoice_items_book",
            "idx_invoices_location_status",
            "idx_invoices_profile_status_created",
            "idx_cash_submission_items_invoice",
            "idx_stock_location",
            "idx_stock_movements_location",
            "idx_transfer_items_transfer",
            "idx_purchase_items_purchase",
            "idx_audit_logs_created",
        ):
            self.assertIn(name, indexes)


if __name__ == "__main__":
    unittest.main()
