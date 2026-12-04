import sqlite3
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.database import SCHEMA, get_db
from app.routers.catalogue import router


class CataloguePermissionTests(unittest.TestCase):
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
                (2, "zone-leader", "Zone Leader", "zone_admin", 1),
            ],
        )
        self.db.commit()
        self.super_admin = {"id": 1, "username": "super-admin", "role": "super_admin"}
        self.zone_leader = {"id": 2, "username": "zone-leader", "role": "zone_admin"}

    def tearDown(self):
        self.db.close()

    def client_for(self, user):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_current_user] = lambda: user
        app.dependency_overrides[get_db] = lambda: self.db
        return TestClient(app)

    def create_book(self, client):
        return client.post(
            "/api/books",
            json={"title": "Book A", "barcode": "111", "price": 100},
        )

    def test_zone_leader_cannot_create_update_or_delete_books(self):
        book = self.create_book(self.client_for(self.super_admin)).json()
        client = self.client_for(self.zone_leader)

        self.assertEqual(
            self.create_book(client).status_code,
            403,
        )
        self.assertEqual(
            client.patch(f"/api/books/{book['id']}", json={"title": "Edited"}).status_code,
            403,
        )
        self.assertEqual(client.delete(f"/api/books/{book['id']}").status_code, 403)

    def test_super_admin_can_create_update_and_delete_books(self):
        client = self.client_for(self.super_admin)
        created = self.create_book(client)
        self.assertEqual(created.status_code, 200)
        book_id = created.json()["id"]

        self.assertEqual(
            client.patch(f"/api/books/{book_id}", json={"title": "Edited"}).status_code,
            200,
        )
        self.assertEqual(client.delete(f"/api/books/{book_id}").status_code, 200)


if __name__ == "__main__":
    unittest.main()
