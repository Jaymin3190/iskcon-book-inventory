import sqlite3
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.database import SCHEMA, get_db
from app.routers.profile import router
from app.services.profile import get_active_profile


class ProfileSwitchTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self.db.executemany(
            """INSERT INTO users (id, username, password_hash, name, role)
               VALUES (?, ?, 'not-used', ?, ?)""",
            [
                (1, "super-admin", "Super Admin", "super_admin"),
                (2, "zone-leader", "Zone Leader", "zone_admin"),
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

    def test_default_profile_is_marathon(self):
        with self.client_for(self.zone_leader) as client:
            res = client.get("/api/profile")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["profile"], "marathon")
        self.assertEqual(res.json()["label"], "Marathon")
        self.assertEqual(
            [item["id"] for item in res.json()["profiles"]],
            ["marathon", "non_marathon"],
        )

    def test_only_super_admin_can_switch_profiles(self):
        with self.client_for(self.zone_leader) as client:
            res = client.post("/api/profile", json={"profile": "non_marathon"})
        self.assertEqual(res.status_code, 403)
        self.assertEqual(get_active_profile(self.db), "marathon")

    def test_super_admin_can_switch_and_switch_back(self):
        with self.client_for(self.super_admin) as client:
            switched = client.post("/api/profile", json={"profile": "non_marathon"})
            self.assertEqual(switched.status_code, 200)
            self.assertEqual(switched.json()["profile"], "non_marathon")
            self.assertEqual(switched.json()["label"], "Non-Marathon")
            self.assertEqual(get_active_profile(self.db), "non_marathon")

            back = client.post("/api/profile", json={"profile": "marathon"})
            self.assertEqual(back.status_code, 200)
            self.assertEqual(back.json()["profile"], "marathon")

        logs = self.db.execute(
            """SELECT details FROM audit_logs
                WHERE action = 'PROFILE_SWITCH' ORDER BY id"""
        ).fetchall()
        self.assertEqual(len(logs), 2)
        self.assertIn("marathon to non_marathon", logs[0]["details"])

    def test_unknown_profile_is_rejected(self):
        with self.client_for(self.super_admin) as client:
            res = client.post("/api/profile", json={"profile": "christmas"})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(get_active_profile(self.db), "marathon")


if __name__ == "__main__":
    unittest.main()
