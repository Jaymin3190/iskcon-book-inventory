from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..auth import require_roles
from ..config import PAYMENT_QR_DIR, STATIC_DIR
from ..database import get_db
from ..services.audit import log_audit
from ..services.scope import location_ids

router = APIRouter(prefix="/api/locations", tags=["locations"])
QR_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
MAX_QR_SIZE = 5 * 1024 * 1024
ZONE_DEFAULT_QRS = {
    "TZ": "Temple.jpeg",
    "NA": "Niradhar.jpeg",
    "GN": "Gokulnagar.jpeg",
    "PP": "PatelPark.jpeg",
    "BS": "Base.jpeg",
}
ZONE_DEFAULT_QR_NAMES = {
    "templemataji": "TempleMataji.jpeg",
}


class LocationIn(BaseModel):
    code: str
    name: str
    type: str
    parent_id: Optional[int] = None


class LocationPatch(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    type: Optional[str] = None
    parent_id: Optional[int] = None


@router.get("")
def list_locations(type: str = None, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "distributor", "temple"))):
    ids = location_ids(db, user)
    sql = "SELECT l.*, p.name AS parent_name FROM locations l LEFT JOIN locations p ON l.parent_id = p.id WHERE l.id IN ({})".format(
        ",".join("?" * len(ids))
    )
    params = list(ids)
    if type:
        sql += " AND l.type = ?"
        params.append(type)
    sql += " ORDER BY l.type, l.name"
    return [dict(r) for r in db.execute(sql, params).fetchall()]


@router.get("/{location_id}")
def get_location(location_id: int, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "distributor", "temple"))):
    if location_id not in location_ids(db, user):
        raise HTTPException(403, "Forbidden")
    row = db.execute(
        "SELECT l.*, p.name AS parent_name FROM locations l LEFT JOIN locations p ON l.parent_id = p.id WHERE l.id = ?",
        (location_id,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Location not found")
    return dict(row)


def _zone_for_location(db, location_id):
    row = db.execute(
        """WITH RECURSIVE ancestors(id, parent_id, type, depth) AS (
               SELECT id, parent_id, type, 0 FROM locations WHERE id = ?
               UNION ALL
               SELECT l.id, l.parent_id, l.type, a.depth + 1
                 FROM locations l JOIN ancestors a ON l.id = a.parent_id
           )
           SELECT id FROM ancestors WHERE type = 'zone' ORDER BY depth LIMIT 1""",
        (location_id,),
    ).fetchone()
    return row["id"] if row else None


def _zone_qr_path(zone_id):
    for extension in QR_EXTENSIONS.values():
        path = PAYMENT_QR_DIR / f"zone-{zone_id}{extension}"
        if path.is_file():
            return path
    return None


def _default_zone_qr_path(db, zone_id):
    row = db.execute(
        "SELECT code, name FROM locations WHERE id = ?", (zone_id,)
    ).fetchone()
    filename = ZONE_DEFAULT_QRS.get(row["code"]) if row else None
    if row and filename is None:
        normalized_name = "".join(
            character for character in row["name"].lower() if character.isalnum()
        )
        if normalized_name.endswith("zone"):
            normalized_name = normalized_name[:-4]
        filename = ZONE_DEFAULT_QR_NAMES.get(normalized_name)
    path = STATIC_DIR / filename if filename else None
    return path if path and path.is_file() else None


@router.get("/{location_id}/upi-qr")
def get_upi_qr(location_id: int, db=Depends(get_db)):
    location = db.execute("SELECT id FROM locations WHERE id = ?", (location_id,)).fetchone()
    if not location:
        raise HTTPException(404, "Location not found")
    zone_id = _zone_for_location(db, location_id)
    path = _zone_qr_path(zone_id) if zone_id is not None else None
    if path is None and zone_id is not None:
        path = _default_zone_qr_path(db, zone_id)
    response = FileResponse(path or STATIC_DIR / "upi-qr.jpeg")
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/{location_id}/upi-qr/status")
def get_upi_qr_status(
    location_id: int,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin")),
):
    row = db.execute(
        "SELECT id, type FROM locations WHERE id = ?", (location_id,)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Location not found")
    if row["type"] != "zone":
        raise HTTPException(400, "UPI QR codes can only be set for zones")
    return {
        "has_custom_qr": _zone_qr_path(location_id) is not None,
        "has_zone_default_qr": _default_zone_qr_path(db, location_id) is not None,
    }


@router.put("/{location_id}/upi-qr")
async def upload_upi_qr(
    location_id: int,
    request: Request,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin")),
):
    row = db.execute(
        "SELECT id, name, type FROM locations WHERE id = ?", (location_id,)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Location not found")
    if row["type"] != "zone":
        raise HTTPException(400, "UPI QR codes can only be set for zones")

    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in QR_EXTENSIONS:
        raise HTTPException(415, "Upload a JPEG, PNG, or WebP image")
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > MAX_QR_SIZE:
        raise HTTPException(413, "QR image must be 5 MB or smaller")

    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > MAX_QR_SIZE:
            raise HTTPException(413, "QR image must be 5 MB or smaller")
    image = bytes(content)
    extension = QR_EXTENSIONS[content_type]
    valid_image = (
        (extension == ".jpg" and image.startswith(b"\xff\xd8\xff"))
        or (extension == ".png" and image.startswith(b"\x89PNG\r\n\x1a\n"))
        or (
            extension == ".webp"
            and len(image) >= 12
            and image.startswith(b"RIFF")
            and image[8:12] == b"WEBP"
        )
    )
    if not valid_image:
        raise HTTPException(400, "The file content does not match its image type")

    PAYMENT_QR_DIR.mkdir(parents=True, exist_ok=True)
    target = PAYMENT_QR_DIR / f"zone-{location_id}{extension}"
    temporary = target.with_suffix(target.suffix + ".tmp")
    try:
        temporary.write_bytes(image)
        temporary.replace(target)
    finally:
        if temporary.exists():
            temporary.unlink()
    for other_extension in QR_EXTENSIONS.values():
        other = PAYMENT_QR_DIR / f"zone-{location_id}{other_extension}"
        if other != target and other.exists():
            other.unlink()

    log_audit(
        db, user["id"], "LOCATION_UPI_QR_UPDATE", "location", location_id,
        f"Updated UPI QR for {row['name']}", user["username"],
    )
    return {"ok": True}


@router.delete("/{location_id}/upi-qr")
def delete_upi_qr(
    location_id: int,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin")),
):
    row = db.execute(
        "SELECT id, name, type FROM locations WHERE id = ?", (location_id,)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Location not found")
    if row["type"] != "zone":
        raise HTTPException(400, "UPI QR codes can only be set for zones")
    for extension in QR_EXTENSIONS.values():
        path = PAYMENT_QR_DIR / f"zone-{location_id}{extension}"
        if path.exists():
            path.unlink()
    log_audit(
        db, user["id"], "LOCATION_UPI_QR_DELETE", "location", location_id,
        f"Removed UPI QR override for {row['name']}", user["username"],
    )
    return {"ok": True}


@router.post("")
def create_location(data: LocationIn, db=Depends(get_db), user=Depends(require_roles("super_admin"))):
    if data.type not in ("warehouse", "zone", "store"):
        raise HTTPException(400, "Invalid location type")
    dup = db.execute("SELECT id FROM locations WHERE code = ?", (data.code,)).fetchone()
    if dup:
        raise HTTPException(409, "Location code already exists")
    cur = db.execute(
        "INSERT INTO locations (code, name, type, parent_id) VALUES (?,?,?,?)",
        (data.code, data.name, data.type, data.parent_id),
    )
    db.commit()
    log_audit(db, user["id"], "LOCATION_CREATE", "location", cur.lastrowid, data.name, user["username"])
    return {"id": cur.lastrowid, "code": data.code}


@router.patch("/{location_id}")
def update_location(location_id: int, data: LocationPatch, db=Depends(get_db), user=Depends(require_roles("super_admin"))):
    row = db.execute("SELECT * FROM locations WHERE id = ?", (location_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Location not found")

    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return {"ok": True}

    code = (changes.get("code", row["code"]) or "").strip()
    name = (changes.get("name", row["name"]) or "").strip()
    new_type = changes.get("type", row["type"])
    parent_id = changes.get("parent_id", row["parent_id"])

    if not code:
        raise HTTPException(400, "Location code is required")
    if not name:
        raise HTTPException(400, "Location name is required")
    if new_type not in ("warehouse", "zone", "store"):
        raise HTTPException(400, "Invalid location type")

    dup = db.execute("SELECT id FROM locations WHERE code = ? AND id != ?", (code, location_id)).fetchone()
    if dup:
        raise HTTPException(409, "Location code already exists")

    if parent_id is not None:
        if parent_id == location_id:
            raise HTTPException(400, "A location cannot be its own parent")
        parent = db.execute("SELECT id, parent_id FROM locations WHERE id = ?", (parent_id,)).fetchone()
        if not parent:
            raise HTTPException(400, "Parent location not found")
        seen = {location_id}
        current = parent
        while current is not None:
            if current["id"] in seen:
                raise HTTPException(400, "Parent selection would create a loop")
            seen.add(current["id"])
            current = db.execute(
                "SELECT id, parent_id FROM locations WHERE id = ?", (current["parent_id"],)
            ).fetchone() if current["parent_id"] is not None else None

    db.execute(
        "UPDATE locations SET code = ?, name = ?, type = ?, parent_id = ? WHERE id = ?",
        (code, name, new_type, parent_id, location_id),
    )
    db.commit()
    log_audit(
        db, user["id"], "LOCATION_UPDATE", "location", location_id,
        f"{row['code']} / {row['name']} -> {code} / {name} ({new_type})",
        user["username"],
    )
    return {"ok": True}


@router.delete("/{location_id}")
def delete_location(location_id: int, db=Depends(get_db), user=Depends(require_roles("super_admin"))):
    row = db.execute("SELECT * FROM locations WHERE id = ?", (location_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Location not found")
    children = db.execute("SELECT COUNT(*) AS n FROM locations WHERE parent_id = ?", (location_id,)).fetchone()["n"]
    if children:
        raise HTTPException(409, "Cannot delete: location has child locations")
    row2 = db.execute("SELECT COALESCE(SUM(qty), 0) AS total FROM stock WHERE location_id = ?", (location_id,)).fetchone()
    if row2["total"] > 0:
        raise HTTPException(409, "Cannot delete: stock still exists at this location")
    refs = [
        ("transfers", "from_location_id"),
        ("transfers", "to_location_id"),
        ("invoices", "location_id"),
        ("returns", "location_id"),
        ("returns", "credit_location_id"),
        ("damaged", "location_id"),
        ("stock_movements", "location_id"),
        ("stock_counts", "location_id"),
    ]
    for table, col in refs:
        r = db.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE {col} = ?", (location_id,)).fetchone()
        if r["n"]:
            raise HTTPException(409, f"Cannot delete: location is referenced in {table.replace('_', ' ')}")
    assigned = db.execute(
        "SELECT COUNT(*) AS n FROM users WHERE zone_id = ?",
        (location_id,),
    ).fetchone()["n"]
    if assigned:
        raise HTTPException(409, "Cannot delete: users are assigned to this location")
    db.execute("DELETE FROM stock WHERE location_id = ?", (location_id,))
    db.execute("DELETE FROM locations WHERE id = ?", (location_id,))
    db.commit()
    log_audit(db, user["id"], "LOCATION_DELETE", "location", location_id, row["name"], user["username"])
    return {"ok": True}
