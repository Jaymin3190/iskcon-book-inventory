import sqlite3
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.database import SCHEMA, _migrate_book_profiles, _migrate_profile_scoping, get_db
from app.routers.catalogue import router as catalogue_router
from app.routers.stock import router as stock_router


class BookProfileMigrationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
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
            CREATE TABLE stock (
                book_id INTEGER NOT NULL REFERENCES books(id),
                location_id INTEGER NOT NULL,
                qty INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (book_id, location_id)
            );
            INSERT INTO books (id, title, barcode, price, cost_price)
            VALUES (7, 'Bhagavad-gita As It Is', '111', 100, 50);
            INSERT INTO stock (book_id, location_id, qty) VALUES (7, 1, 3);
            """
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_legacy_catalogue_is_rebuilt_per_profile_without_losing_data(self):
        _migrate_book_profiles(self.db)

        book = self.db.execute("SELECT * FROM books").fetchone()
        self.assertEqual(book["id"], 7)
        self.assertEqual(book["title"], "Bhagavad-gita As It Is")
        self.assertEqual(book["profile"], "marathon")
        self.assertEqual(
            self.db.execute("SELECT qty FROM stock WHERE book_id = 7").fetchone()["qty"],
            3,
        )

        self.db.execute(
            """INSERT INTO books (title, barcode, price, cost_price, profile)
               VALUES ('Non-Marathon Gita', '111', 100, 50, 'non_marathon')"""
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "INSERT INTO books (title, barcode) VALUES ('Duplicate', '111')"
            )

        # Running the migration again must not rebuild or duplicate anything.
        _migrate_book_profiles(self.db)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM books").fetchone()[0], 2)


class ProfileCatalogueApiTests(unittest.TestCase):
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
            "INSERT INTO locations (id, code, name, type) VALUES (1, 'ZONE-A', 'Zone A', 'zone')"
        )
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role)
               VALUES (1, 'super-admin', 'not-used', 'Super Admin', 'super_admin')"""
        )
        self.db.commit()
        self.user = {"id": 1, "username": "super-admin", "role": "super_admin"}

    def tearDown(self):
        self.db.close()

    def set_active(self, profile):
        self.db.execute(
            "UPDATE app_settings SET value = ? WHERE key = 'active_profile'",
            (profile,),
        )
        self.db.commit()

    def client_for(self, router):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_current_user] = lambda: self.user
        app.dependency_overrides[get_db] = lambda: self.db
        return TestClient(app)

    def test_catalogue_shows_only_the_active_profile(self):
        client = self.client_for(catalogue_router)
        marathon = client.post(
            "/api/books",
            json={"title": "Marathon Gita", "barcode": "111", "price": 100},
        ).json()

        self.set_active("non_marathon")
        non_marathon = client.post(
            "/api/books",
            json={"title": "Non-Marathon Gita", "barcode": "111", "price": 100},
        ).json()
        duplicate = client.post(
            "/api/books",
            json={"title": "Duplicate", "barcode": "111", "price": 100},
        )

        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(
            [book["id"] for book in client.get("/api/books").json()],
            [non_marathon["id"]],
        )
        self.assertEqual(
            client.get("/api/books/lookup/111").json()["id"], non_marathon["id"]
        )

        self.set_active("marathon")
        self.assertEqual(
            [book["id"] for book in client.get("/api/books").json()],
            [marathon["id"]],
        )
        self.assertEqual(
            client.get("/api/books/lookup/111").json()["id"], marathon["id"]
        )

    def test_stock_shows_only_the_active_profile(self):
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price, cost_price, profile)
               VALUES (1, 'Marathon Gita', '111', 100, 50, 'marathon')"""
        )
        self.db.execute(
            """INSERT INTO books (id, title, barcode, price, cost_price, profile)
               VALUES (2, 'Non-Marathon Gita', '111', 100, 50, 'non_marathon')"""
        )
        self.db.execute("INSERT INTO stock (book_id, location_id, qty) VALUES (1, 1, 5)")
        self.db.commit()

        self.set_active("non_marathon")
        self.db.execute("INSERT INTO stock (book_id, location_id, qty) VALUES (2, 1, 9)")
        self.db.commit()

        client = self.client_for(stock_router)
        non_marathon = client.get("/api/stock").json()
        self.assertEqual([row["book_id"] for row in non_marathon], [2])
        self.assertEqual(non_marathon[0]["qty"], 9)

        self.set_active("marathon")
        marathon = client.get("/api/stock").json()
        self.assertEqual([row["book_id"] for row in marathon], [1])
        self.assertEqual(marathon[0]["qty"], 5)


if __name__ == "__main__":
    unittest.main()
