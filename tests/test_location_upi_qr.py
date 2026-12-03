import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from app.database import SCHEMA
from app.routers import locations


class UploadRequest:
    def __init__(self, content_type, body):
        self.headers = {"content-type": content_type, "content-length": str(len(body))}
        self.body = body

    async def stream(self):
        yield self.body


class LocationUpiQrTests(unittest.TestCase):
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
                (2, "TZ", "Temple Zone", "zone", 1),
                (3, "NA", "Niradhar Ashram", "zone", 1),
                (4, "GN", "Gokul Nagar", "zone", 1),
                (5, "STORE-A", "Store A", "store", 2),
                (6, "OTHER", "Other Zone", "zone", 1),
                (7, "PP", "Patel Park", "zone", 1),
                (8, "BS", "Base Students", "zone", 1),
                (9, "TM", "Temple Mataji Zone", "zone", 1),
            ],
        )
        self.db.execute(
            """INSERT INTO users (id, username, password_hash, name, role)
               VALUES (1, 'admin', 'unused', 'Admin', 'super_admin')"""
        )
        self.db.commit()
        self.admin = self.db.execute("SELECT * FROM users WHERE id = 1").fetchone()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.qr_dir = self.root / "payment_qrs"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir()
        (self.static_dir / "upi-qr.jpeg").write_bytes(b"default")
        for filename in (
            "TempleMataji.jpeg",
            "Temple.jpeg",
            "Niradhar.jpeg",
            "Gokulnagar.jpeg",
            "PatelPark.jpeg",
            "Base.jpeg",
        ):
            (self.static_dir / filename).write_bytes(filename.encode())
        self.qr_paths = patch.object(locations, "PAYMENT_QR_DIR", self.qr_dir)
        self.static_paths = patch.object(locations, "STATIC_DIR", self.static_dir)
        self.qr_paths.start()
        self.static_paths.start()

    def tearDown(self):
        self.qr_paths.stop()
        self.static_paths.stop()
        self.temp_dir.cleanup()
        self.db.close()

    def test_default_qr_is_used_until_a_zone_override_is_uploaded(self):
        default = locations.get_upi_qr(2, db=self.db)
        self.assertEqual(Path(default.path), self.static_dir / "Temple.jpeg")

        asyncio.run(
            locations.upload_upi_qr(
                2,
                UploadRequest("image/png", b"\x89PNG\r\n\x1a\nzone QR"),
                db=self.db,
                user=self.admin,
            )
        )

        zone_qr = locations.get_upi_qr(2, db=self.db)
        store_qr = locations.get_upi_qr(5, db=self.db)
        self.assertEqual(Path(zone_qr.path), self.qr_dir / "zone-2.png")
        self.assertEqual(Path(store_qr.path), Path(zone_qr.path))
        status = locations.get_upi_qr_status(2, db=self.db, user=self.admin)
        self.assertTrue(status["has_custom_qr"])
        self.assertTrue(status["has_zone_default_qr"])

    def test_seeded_zone_images_are_selected_by_location_code(self):
        expected = {
            2: "Temple.jpeg",
            3: "Niradhar.jpeg",
            4: "Gokulnagar.jpeg",
            7: "PatelPark.jpeg",
            8: "Base.jpeg",
            9: "TempleMataji.jpeg",
        }

        for location_id, filename in expected.items():
            with self.subTest(location_id=location_id):
                response = locations.get_upi_qr(location_id, db=self.db)
                self.assertEqual(Path(response.path), self.static_dir / filename)

    def test_other_zones_use_the_general_default_qr(self):
        response = locations.get_upi_qr(6, db=self.db)

        self.assertEqual(Path(response.path), self.static_dir / "upi-qr.jpeg")

    def test_png_content_is_accepted_when_file_type_reports_jpeg(self):
        image = b"\x89PNG\r\n\x1a\nzone QR"

        asyncio.run(
            locations.upload_upi_qr(
                2,
                UploadRequest("image/jpeg", image),
                db=self.db,
                user=self.admin,
            )
        )

        self.assertEqual(
            (self.qr_dir / "zone-2.png").read_bytes(),
            image,
        )

    def test_removing_zone_override_restores_default_qr(self):
        asyncio.run(
            locations.upload_upi_qr(
                2,
                UploadRequest("image/png", b"\x89PNG\r\n\x1a\nzone QR"),
                db=self.db,
                user=self.admin,
            )
        )

        locations.delete_upi_qr(2, db=self.db, user=self.admin)

        self.assertEqual(
            Path(locations.get_upi_qr(2, db=self.db).path),
            self.static_dir / "Temple.jpeg",
        )
        self.assertFalse(locations.get_upi_qr_status(2, db=self.db, user=self.admin)["has_custom_qr"])

    def test_rejects_non_image_upload_and_non_zone_targets(self):
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(
                locations.upload_upi_qr(
                    2,
                    UploadRequest("image/png", b"not an image"),
                    db=self.db,
                    user=self.admin,
                )
            )
        self.assertEqual(raised.exception.status_code, 400)

        with self.assertRaises(HTTPException) as raised:
            asyncio.run(
                locations.upload_upi_qr(
                    1,
                    UploadRequest("image/png", b"\x89PNG\r\n\x1a\nzone QR"),
                    db=self.db,
                    user=self.admin,
                )
            )
        self.assertEqual(raised.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
