import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import app.database as database

LEGACY_SCHEMA = """
CREATE TABLE books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    isbn TEXT,
    barcode TEXT NOT NULL UNIQUE,
    language TEXT,
    publication TEXT,
    price NUMERIC NOT NULL DEFAULT 0,
    cost_price NUMERIC NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
INSERT INTO books (id, title, barcode, price, cost_price)
VALUES (1, 'Bhagavad-gita As It Is', '111', 100, 50);
INSERT INTO books (id, title, barcode, price, cost_price)
VALUES (2, 'Krsna Book', '222', 350, 200);
"""


class PreMigrationBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "inventory.db"
        self.backup_dir = self.db_path.parent / "backups"
        self.patch = patch.object(database, "DB_PATH", self.db_path)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def make_legacy_database(self):
        conn = sqlite3.connect(self.db_path)
        conn.executescript(LEGACY_SCHEMA)
        conn.commit()
        conn.close()

    def backups(self):
        return sorted(self.backup_dir.glob("inventory-*.db"))

    def test_live_database_is_backed_up_before_migration(self):
        self.make_legacy_database()

        database.init_db()

        backups = self.backups()
        self.assertEqual(len(backups), 1)

        backup = sqlite3.connect(backups[0])
        try:
            # The copy is the untouched, pre-migration database.
            columns = {row[1] for row in backup.execute("PRAGMA table_info(books)")}
            self.assertNotIn("profile", columns)
            rows = backup.execute(
                "SELECT title, barcode FROM books ORDER BY id"
            ).fetchall()
            self.assertEqual(
                rows,
                [("Bhagavad-gita As It Is", "111"), ("Krsna Book", "222")],
            )
        finally:
            backup.close()

        live = sqlite3.connect(self.db_path)
        live.row_factory = sqlite3.Row
        try:
            book = live.execute("SELECT * FROM books WHERE id = 1").fetchone()
            self.assertEqual(book["title"], "Bhagavad-gita As It Is")
            self.assertEqual(book["profile"], "marathon")
            self.assertEqual(
                live.execute("PRAGMA user_version").fetchone()[0],
                database.SCHEMA_VERSION,
            )
        finally:
            live.close()

    def test_reloading_the_app_does_not_keep_backing_up(self):
        self.make_legacy_database()
        database.init_db()
        database.init_db()

        self.assertEqual(len(self.backups()), 1)

    def test_fresh_install_has_nothing_to_back_up(self):
        database.init_db()

        self.assertFalse(self.backup_dir.exists())
        self.assertEqual(self.backups(), [])

    def test_old_backups_are_pruned(self):
        self.make_legacy_database()
        self.backup_dir.mkdir()
        for index in range(database.BACKUP_KEEP + 3):
            (self.backup_dir / f"inventory-2020010{index}-000000.db").write_bytes(b"")

        database.init_db()

        self.assertEqual(len(self.backups()), database.BACKUP_KEEP)


if __name__ == "__main__":
    unittest.main()
