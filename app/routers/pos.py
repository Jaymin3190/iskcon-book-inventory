import logging
import math
import re
import secrets
import sqlite3
from html import escape
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from ..auth import require_roles
from ..database import get_db
from ..services.audit import log_audit
from ..services.cash import (
    TEMPLE_CASH_ROLES,
    distributor_cash_subquery,
    zone_cash_remittable_subquery,
    zone_cash_subquery,
)
from ..services.geocoding import reverse_geocode
from ..services.invoice_pdf import build_invoice_pdf
from ..services.ledger import check_available, move_stock
from ..services.profile import get_active_profile
from ..services.razorpay import (
    RazorpayError,
    close_qr_code,
    create_qr_code,
    is_configured as razorpay_is_configured,
)
from ..services.razorpay_settlement import expire_pending_invoice
from ..services.scope import (
    invoice_location_ids,
    location_ids,
    zone_for_location,
)
from ..services.timezone import format_ist_date

router = APIRouter(prefix="/api/pos", tags=["pos"])

PAYMENT_MODES = ("cash", "upi", "card", "razorpay", "ledger")
INVOICE_PAYMENT_METHODS = ("cash", "upi", "card")
INVOICE_SETTLED_STATUSES = ("paid", "partial", "unpaid")
AREA_NAME_LIMIT = 160
logger = logging.getLogger(__name__)


def clean_area_name(value) -> Optional[str]:
    """Normalise a bill area sent by the browser or looked up on the server.

    The browser resolves the area because PythonAnywhere's free tier blocks
    most outbound requests, so Nominatim is unreachable from the server there.
    Whatever arrives is treated as untrusted text: whitespace is collapsed and
    the value is capped at a sensible label length.
    """
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text:
        return None
    return text[:AREA_NAME_LIMIT]


def invoice_status_for(total, amount_paid) -> str:
    total = round(float(total or 0), 2)
    amount_paid = round(float(amount_paid or 0), 2)
    if total <= 0:
        return "paid"
    if amount_paid <= 0:
        return "unpaid"
    if amount_paid + 0.009 < total:
        return "partial"
    return "paid"


def collected_amount(value, total) -> float:
    """Validate the cash the zone or temple received at billing."""
    amount = round(float(value), 2)
    if amount < 0:
        raise HTTPException(400, "Amount collected cannot be negative")
    if amount > total + 0.009:
        raise HTTPException(400, "Amount collected cannot exceed the invoice total")
    return min(amount, total)


def paid_total(db, invoice_id) -> float:
    row = db.execute(
        "SELECT COALESCE(SUM(amount),0) AS paid FROM invoice_payments WHERE invoice_id = ?",
        (invoice_id,),
    ).fetchone()
    return round(float(row["paid"] or 0), 2)


def invoice_payment_summary(db, invoice_id):
    """Cash positions of one bill: with the distributor, with the zone, handed over."""
    row = db.execute(
        f"""SELECT {zone_cash_subquery()} AS cash_collected,
                   {distributor_cash_subquery()} AS distributor_cash,
                   COALESCE((SELECT SUM(c.amount) FROM cash_submission_items c
                              WHERE c.invoice_id = i.id),0) AS cash_remitted
              FROM invoices i WHERE i.id = ?""",
        (invoice_id,),
    ).fetchone()
    paid = paid_total(db, invoice_id)
    collected = round(float(row["cash_collected"] or 0), 2)
    remitted = round(float(row["cash_remitted"] or 0), 2)
    return {
        "amount_paid": paid,
        "cash_collected": collected,
        "cash_remitted": remitted,
        "cash_remittable": max(0, round(collected - remitted, 2)),
        "distributor_cash": round(float(row["distributor_cash"] or 0), 2),
    }


def decorate_invoice(data):
    total = round(float(data.get("total") or 0), 2)
    paid = round(float(data.get("amount_paid") or 0), 2)
    data["amount_paid"] = paid
    data["balance_due"] = max(0, round(total - paid, 2))
    return data


def attach_handover_zone(db, rows):
    """Add the zone and zone leader that can hand a bill's cash over.

    A bill marked Due to zone can then open Payment In already targeted at the
    right zone leader and receipt, so the status always has a next step.
    """
    zone_cache = {}
    admin_cache = {}
    for row in rows:
        location_id = row["location_id"]
        if location_id not in zone_cache:
            zone_cache[location_id] = zone_for_location(db, location_id)
        zone_id = zone_cache[location_id]
        if zone_id not in admin_cache:
            admin = None
            if zone_id:
                admin = db.execute(
                    """SELECT id FROM users
                        WHERE role = 'zone_admin' AND is_active = 1 AND zone_id = ?
                        ORDER BY id LIMIT 1""",
                    (zone_id,),
                ).fetchone()
            admin_cache[zone_id] = admin["id"] if admin else None
        row["zone_id"] = zone_id
        row["zone_admin_id"] = admin_cache[zone_id]
    return rows


def invoice_creation_result(db, inv, duplicate=False):
    """The response shape used both for a new bill and an idempotent retry."""
    total = round(float(inv["total"] or 0), 2)
    paid = paid_total(db, inv["id"])
    payment_summary = invoice_payment_summary(db, inv["id"])
    return {
        "invoice_id": inv["id"],
        "invoice_number": inv["invoice_number"],
        "total": total,
        "subtotal": round(float(inv["subtotal"] or 0), 2),
        "discount": round(float(inv["discount"] or 0), 2),
        "amount_paid": paid,
        "balance_due": max(0, round(total - paid, 2)),
        "cash_remittable": payment_summary["cash_remittable"],
        "distributor_cash": payment_summary["distributor_cash"],
        "status": inv["status"],
        "payment_mode": "razorpay" if inv["razorpay_qr_code_id"] else inv["payment_mode"],
        "distributor_id": inv["distributor_id"],
        "share_token": inv["share_token"],
        "razorpay_qr_code_id": inv["razorpay_qr_code_id"],
        "razorpay_qr_image_url": inv["razorpay_qr_image_url"],
        "latitude": inv["latitude"],
        "longitude": inv["longitude"],
        "area_name": inv["area_name"],
        "location_warning": None,
        "duplicate": duplicate,
    }



def next_invoice_number(db, user) -> str:
    """Simple per-user series such as INV-superadmin-0001."""
    seq = db.execute(
        """INSERT INTO invoice_sequences (user_id, next_number) VALUES (?, 1)
           ON CONFLICT(user_id) DO UPDATE SET next_number = next_number + 1
           RETURNING next_number""",
        (user["id"],),
    ).fetchone()["next_number"]
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", str(user["username"] or "")).strip("-._")
    return f"INV-{name or ('user' + str(user['id']))}-{seq:04d}"


def next_distributor_cash_number(db, user) -> str:
    """Simple per-user series such as DCR-leader-0001."""
    seq = db.execute(
        """INSERT INTO distributor_cash_sequences (user_id, next_number) VALUES (?, 1)
           ON CONFLICT(user_id) DO UPDATE SET next_number = next_number + 1
           RETURNING next_number""",
        (user["id"],),
    ).fetchone()["next_number"]
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", str(user["username"] or "")).strip("-._")
    return f"DCR-{name or ('user' + str(user['id']))}-{seq:04d}"


class InvoiceItemIn(BaseModel):
    barcode: str
    qty: int = 1


class InvoiceIn(BaseModel):
    location_id: Optional[int] = None
    distributor_id: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    # The POS resolves this in the browser; the server only looks it up as a
    # fallback for other API clients.
    area_name: Optional[str] = None
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    payment_mode: str = "cash"
    payment_ref: Optional[str] = None
    amount_received: Optional[float] = None
    discount: float = 0
    client_request_id: Optional[str] = None
    items: list[InvoiceItemIn]


class InvoicePaymentIn(BaseModel):
    amount: float
    method: str = "cash"
    reference: Optional[str] = None
    note: Optional[str] = None


class InvoiceBulkPaymentIn(BaseModel):
    invoice_ids: list[int]
    amount: Optional[float] = None
    method: str = "cash"
    reference: Optional[str] = None
    note: Optional[str] = None


class DistributorCashIn(BaseModel):
    amount: float
    note: Optional[str] = None


class DistributorCashBulkIn(BaseModel):
    invoice_ids: list[int]
    note: Optional[str] = None


class InvoiceEditItemIn(BaseModel):
    barcode: str
    qty: int


class InvoiceEditIn(BaseModel):
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    payment_mode: Optional[str] = None
    payment_ref: Optional[str] = None
    discount: Optional[float] = None
    items: Optional[list[InvoiceEditItemIn]] = None


class InvoiceDistributorIn(BaseModel):
    distributor_id: Optional[int] = None


class InvoiceBulkDistributorIn(BaseModel):
    cashier_id: int
    distributor_id: int
    replace_existing: bool = False


@router.get("/invoices")
def list_invoices(limit: int = 200, offset: int = 0, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "distributor", "temple"))):
    # The history screen pages through 200 at a time. Bulk actions ("Receive
    # cash", "Collect credit", "Assign bills") must see every open bill, so they
    # pass limit=0 for the whole list instead.
    limit = int(limit)
    if limit > 0:
        limit = min(limit, 500)
    offset = max(0, int(offset or 0))
    ids = invoice_location_ids(db, user)
    placeholders = ",".join("?" * len(ids))
    sql = f"""SELECT i.*, l.code AS location_code, l.name AS location_name,
                    u.name AS cashier_name, u.role AS cashier_role,
                    d.name AS distributor_name,
                    COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                               WHERE p.invoice_id = i.id),0) AS amount_paid,
                    {zone_cash_remittable_subquery()} AS cash_remittable,
                    {distributor_cash_subquery()} AS distributor_cash
             FROM invoices i
             JOIN locations l ON l.id = i.location_id
             LEFT JOIN users u ON u.id = i.cashier_id
             LEFT JOIN users d ON d.id = i.distributor_id
             WHERE i.location_id IN ({placeholders}) AND i.profile = ?"""
    params = list(ids) + [get_active_profile(db)]
    if user["role"] == "distributor":
        sql += " AND (i.cashier_id = ? OR i.distributor_id = ?)"
        params.extend([user["id"], user["id"]])
    sql += " ORDER BY i.id DESC"
    if limit > 0:
        sql += " LIMIT ? OFFSET ?"
        params.extend([limit, offset])
    rows = [decorate_invoice(dict(r)) for r in db.execute(sql, params).fetchall()]
    return attach_handover_zone(db, rows)


@router.get("/invoices/export")
def export_invoices(db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "distributor", "temple"))):
    ids = invoice_location_ids(db, user)
    sql = """SELECT i.id, i.invoice_number, i.created_at,
                    l.name AS location_name,
                    u.name AS cashier_name, u.username AS cashier_username,
                    i.customer_name, i.customer_phone,
                    CASE WHEN i.razorpay_qr_code_id IS NOT NULL THEN 'razorpay'
                         ELSE i.payment_mode END AS payment_mode,
                    i.payment_ref, i.status, i.subtotal, i.discount, i.total,
                    COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                               WHERE p.invoice_id = i.id),0) AS amount_paid,
                    b.title AS book_title, b.barcode,
                    ii.qty, ii.unit_price, ii.line_total
             FROM invoices i
             JOIN locations l ON l.id = i.location_id
             LEFT JOIN users u ON u.id = i.cashier_id
             LEFT JOIN invoice_items ii ON ii.invoice_id = i.id
             LEFT JOIN books b ON b.id = ii.book_id
             WHERE i.location_id IN ({}) AND i.profile = ?""".format(",".join("?" * len(ids)))
    params = list(ids) + [get_active_profile(db)]
    if user["role"] == "distributor":
        sql += " AND (i.cashier_id = ? OR i.distributor_id = ?)"
        params.extend([user["id"], user["id"]])
    sql += " ORDER BY i.id DESC, ii.id"
    return [decorate_invoice(dict(row)) for row in db.execute(sql, params).fetchall()]


@router.post("/invoices")
def create_invoice(data: InvoiceIn, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "distributor", "temple"))):
    profile = get_active_profile(db)
    request_id = (data.client_request_id or "").strip() or None
    if request_id and len(request_id) > 120:
        raise HTTPException(400, "Invalid client request id")
    if request_id:
        existing = db.execute(
            "SELECT * FROM invoices WHERE client_request_id = ? AND profile = ?",
            (request_id, profile),
        ).fetchone()
        if existing:
            if existing["cashier_id"] != user["id"]:
                raise HTTPException(409, "This request id is already in use")
            return invoice_creation_result(db, existing, duplicate=True)
    if not data.items:
        raise HTTPException(400, "Cart is empty")
    if (data.latitude is None) != (data.longitude is None):
        raise HTTPException(400, "Both latitude and longitude are required")
    if data.latitude is not None and (
        not math.isfinite(data.latitude)
        or not math.isfinite(data.longitude)
        or not -90 <= data.latitude <= 90
        or not -180 <= data.longitude <= 180
    ):
        raise HTTPException(400, "Invalid bill location coordinates")
    if data.payment_mode not in PAYMENT_MODES:
        raise HTTPException(400, f"Invalid payment mode. Valid: {', '.join(PAYMENT_MODES)}")
    if data.payment_mode == "razorpay" and not razorpay_is_configured():
        raise HTTPException(503, "Razorpay is not configured")
    customer_name = (data.customer_name or "").strip()
    customer_phone = (data.customer_phone or "").strip()
    if not customer_name:
        raise HTTPException(400, "Customer name is required")
    if not customer_phone:
        raise HTTPException(400, "Phone number is required")
    if user["role"] != "super_admin":
        loc_id = user["zone_id"]
        if not loc_id or (data.location_id is not None and data.location_id != loc_id):
            raise HTTPException(403, "Users can only bill against their assigned zone")
    else:
        loc_id = data.location_id or user["zone_id"]
        if not loc_id:
            warehouse = db.execute(
                "SELECT id FROM locations WHERE type = 'warehouse' AND parent_id IS NULL ORDER BY id LIMIT 1"
            ).fetchone()
            loc_id = warehouse["id"] if warehouse else None
    if not loc_id or loc_id not in location_ids(db, user):
        raise HTTPException(400, "You have no billing location")
    loc = db.execute("SELECT * FROM locations WHERE id = ?", (loc_id,)).fetchone()
    distributor_id = None
    if data.distributor_id is not None:
        if user["role"] not in ("super_admin", "zone_admin"):
            raise HTTPException(403, "Only a super admin or zone admin can assign a sale to a distributor")
        # A zone leader can also act as the distributor for a sale, because in
        # some zones the leader distributes the books and bills the customers.
        distributor = db.execute(
            """SELECT id, zone_id FROM users
               WHERE id = ? AND role IN ('distributor', 'zone_admin') AND is_active = 1""",
            (data.distributor_id,),
        ).fetchone()
        if not distributor:
            raise HTTPException(400, "Select an active distributor or zone leader")
        if user["role"] == "zone_admin" and distributor["zone_id"] != user["zone_id"]:
            raise HTTPException(403, "Zone admins can only bill for distributors in their own zone")
        if loc["type"] != "warehouse" and distributor["zone_id"] != loc_id:
            raise HTTPException(400, "The distributor or zone leader must belong to the billing zone")
        distributor_id = distributor["id"]
    if user["role"] == "distributor":
        # A distributor always collects in full from the customer; the bill is
        # therefore the distributor's payable to the zone until it is settled.
        distributor_id = user["id"]

    resolved_by_book = {}
    for it in data.items:
        if it.qty <= 0:
            raise HTTPException(400, "Quantities must be positive")
        book = db.execute(
            "SELECT * FROM books WHERE (barcode = ? OR isbn = ?) AND profile = ?",
            (it.barcode, it.barcode, get_active_profile(db)),
        ).fetchone()
        if not book:
            raise HTTPException(400, f"Unknown barcode: {it.barcode}")
        if book["id"] in resolved_by_book:
            existing_book, existing_qty = resolved_by_book[book["id"]]
            resolved_by_book[book["id"]] = (existing_book, existing_qty + it.qty)
        else:
            resolved_by_book[book["id"]] = (book, it.qty)
    resolved = list(resolved_by_book.values())
    for book, qty in resolved:
        if not check_available(db, book["id"], loc_id, qty):
            raise HTTPException(400, f"Insufficient stock for '{book['title']}' at {loc['name']}")

    subtotal = sum(b["price"] * q for b, q in resolved)
    discount = min(data.discount, subtotal)
    total = round(subtotal - discount, 2)
    if data.payment_mode == "razorpay" and total <= 0:
        raise HTTPException(400, "Razorpay payments must have a positive total")
    if data.payment_mode == "ledger" and distributor_id is None:
        raise HTTPException(400, "Credit bills must be assigned to a distributor or zone leader")

    payment_allocations = []
    if distributor_id is not None:
        # The customer pays in full when a cash bill is rung. The part the zone
        # or temple took at billing is split from the part the distributor
        # still holds, so the bill is always paid while the cash position stays
        # visible as Due to zone / Pending to temple. A credit bill is the only
        # kind that leaves a customer balance.
        amount_paid = 0.0
        if data.payment_mode == "razorpay":
            status = "pending"
        elif data.payment_mode in ("upi", "card"):
            amount_paid = total
            status = invoice_status_for(total, amount_paid)
            payment_allocations.append((total, user["id"], None))
        elif data.payment_mode == "ledger":
            if data.amount_received is not None:
                amount_paid = collected_amount(data.amount_received, total)
            status = invoice_status_for(total, amount_paid)
            if amount_paid > 0:
                payment_allocations.append(
                    (amount_paid, user["id"],
                     "Down payment at billing" if amount_paid < total else None)
                )
        else:
            # Cash on a distributor bill starts with the distributor, even when
            # a zone leader rang it and took the money at billing. The zone only
            # becomes responsible after Receive cash, and then hands it over in
            # Payment In. Cash the temple counter took itself is already with
            # the temple.
            received = 0.0
            if data.amount_received is not None:
                received = collected_amount(data.amount_received, total)
            amount_paid = total
            status = invoice_status_for(total, amount_paid)
            if user["role"] in TEMPLE_CASH_ROLES:
                if received > 0:
                    payment_allocations.append(
                        (received, user["id"], "Cash received at billing")
                    )
                held_by_distributor = round(total - received, 2)
            else:
                held_by_distributor = total
            if held_by_distributor > 0:
                payment_allocations.append(
                    (held_by_distributor, distributor_id, "Cash held by the distributor")
                )
    elif data.payment_mode == "razorpay":
        amount_paid = 0
        status = "pending"
    else:
        # A walk-in sale is always settled in full at billing.
        if data.amount_received is not None:
            requested = round(float(data.amount_received), 2)
            if requested < 0:
                raise HTTPException(400, "Amount received cannot be negative")
            if abs(requested - total) > 0.009:
                raise HTTPException(400, "Walk-in bills must be paid in full")
        amount_paid = total
        status = invoice_status_for(total, amount_paid)
        payment_allocations.append((total, user["id"], None))

    area_name = clean_area_name(data.area_name)
    location_warning = None
    if area_name is None and data.latitude is not None:
        try:
            area_name = reverse_geocode(data.latitude, data.longitude)
        except (OSError, TimeoutError, ValueError) as error:
            logger.warning("OpenStreetMap reverse geocoding failed (%s)", type(error).__name__)
            location_warning = "The area name could not be looked up."

    qr_code = None
    try:
        num = next_invoice_number(db, user)
        stored_payment_mode = "upi" if data.payment_mode == "razorpay" else data.payment_mode
        share_token = secrets.token_urlsafe(24)
        cur = db.execute(
            """INSERT INTO invoices (invoice_number, share_token, location_id, customer_name, customer_phone,
                                     payment_mode, payment_ref, status, subtotal, discount, total, cashier_id,
                                     distributor_id, latitude, longitude, area_name, client_request_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (num, share_token, loc_id, customer_name, customer_phone,
             stored_payment_mode, data.payment_ref, status, subtotal, discount, total, user["id"],
             distributor_id, data.latitude, data.longitude, area_name, request_id),
        )
        iid = cur.lastrowid
        for book, q in resolved:
            db.execute(
                "INSERT INTO invoice_items (invoice_id, book_id, qty, unit_price, unit_cost, line_total) VALUES (?,?,?,?,?,?)",
                (iid, book["id"], q, book["price"], book["cost_price"], round(book["price"] * q, 2)),
            )
            move_stock(
                db, book["id"], loc_id, -q, "SALE_OUT", "invoices", iid, user["id"], num,
                commit=False,
            )
        if data.payment_mode == "razorpay":
            qr_code = create_qr_code(num, total)
            db.execute(
                """UPDATE invoices
                      SET razorpay_qr_code_id = ?, razorpay_qr_image_url = ?
                    WHERE id = ?""",
                (qr_code["id"], qr_code["image_url"], iid),
            )
        elif amount_paid > 0:
            for amount, received_by, note in payment_allocations:
                db.execute(
                    """INSERT INTO invoice_payments
                           (invoice_id, amount, method, reference, received_by, note)
                       VALUES (?,?,?,?,?,?)""",
                    (iid, amount, data.payment_mode, data.payment_ref, received_by, note),
                )
        db.commit()
    except sqlite3.IntegrityError:
        # A near-simultaneous double submit raced past the lookup above. The
        # unique request id kept only the first bill, so return that one.
        db.rollback()
        if qr_code:
            try:
                close_qr_code(qr_code["id"])
            except RazorpayError as error:
                logger.error("Could not close orphan Razorpay QR %s: %s", qr_code["id"], error)
        if request_id:
            existing = db.execute(
                "SELECT * FROM invoices WHERE client_request_id = ? AND profile = ?",
                (request_id, profile),
            ).fetchone()
            if existing and existing["cashier_id"] == user["id"]:
                return invoice_creation_result(db, existing, duplicate=True)
        raise
    except RazorpayError as error:
        db.rollback()
        raise HTTPException(502, str(error)) from error
    except sqlite3.Error:
        db.rollback()
        if qr_code:
            try:
                close_qr_code(qr_code["id"])
            except RazorpayError as error:
                logger.error("Could not close orphan Razorpay QR %s: %s", qr_code["id"], error)
        raise

    payment_label = "razorpay" if data.payment_mode == "razorpay" else data.payment_mode
    log_audit(db, user["id"], "INVOICE_CREATE", "invoices", iid,
              f"{num} total {total} received {amount_paid} {payment_label} {status}", user["username"])
    saved = db.execute("SELECT * FROM invoices WHERE id = ?", (iid,)).fetchone()
    result = invoice_creation_result(db, saved)
    result["location_warning"] = location_warning
    if qr_code:
        result.update(
            razorpay_qr_code_id=qr_code["id"],
            razorpay_qr_image_url=qr_code["image_url"],
        )
    return result


@router.post("/invoices/{invoice_id}/razorpay/cancel")
def cancel_razorpay_invoice(
    invoice_id: int,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin", "zone_admin", "distributor", "temple")),
):
    """Void an unpaid Razorpay QR and put the reserved stock back."""
    inv = db.execute(
        "SELECT * FROM invoices WHERE id = ? AND profile = ?",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["location_id"] not in invoice_location_ids(db, user):
        raise HTTPException(403, "Forbidden")
    if user["role"] == "distributor" and user["id"] not in (
        inv["cashier_id"],
        inv["distributor_id"],
    ):
        raise HTTPException(403, "Distributors can only cancel their own bills")
    if not inv["razorpay_qr_code_id"]:
        raise HTTPException(400, "This invoice is not a Razorpay invoice")
    if inv["status"] != "pending":
        raise HTTPException(409, "Only a pending Razorpay invoice can be cancelled")

    try:
        close_qr_code(inv["razorpay_qr_code_id"])
    except RazorpayError as error:
        # Razorpay refuses to close a QR that has already been paid.
        raise HTTPException(
            409,
            "Razorpay could not cancel this QR; the payment may already be received. "
            "Check the payment status instead.",
        ) from error

    # The qr_code.closed webhook may win the race and settle the invoice first.
    current = db.execute(
        "SELECT * FROM invoices WHERE id = ? AND profile = ?",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    if current["status"] == "paid":
        raise HTTPException(409, "This invoice has already been paid")
    if current["status"] == "pending" and expire_pending_invoice(
        db, current, "Razorpay QR cancelled without payment"
    ):
        log_audit(
            db,
            user["id"],
            "RAZORPAY_PAYMENT_CANCELLED",
            "invoices",
            invoice_id,
            f"{inv['invoice_number']} QR cancelled without payment; stock restored",
            user["username"],
        )
    return {"ok": True, "cancelled": True}


@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: int, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "distributor", "temple"))):
    inv = db.execute(
        """SELECT i.*, l.code AS location_code, l.name AS location_name,
                  u.name AS cashier_name, u.role AS cashier_role,
                  d.name AS distributor_name,
                  COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                             WHERE p.invoice_id = i.id),0) AS amount_paid
           FROM invoices i
           JOIN locations l ON l.id = i.location_id
           LEFT JOIN users u ON u.id = i.cashier_id
           LEFT JOIN users d ON d.id = i.distributor_id
           WHERE i.id = ? AND i.profile = ?""",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["location_id"] not in invoice_location_ids(db, user):
        raise HTTPException(403, "Forbidden")
    if user["role"] == "distributor" and user["id"] not in (inv["cashier_id"], inv["distributor_id"]):
        raise HTTPException(403, "Distributors can only access their own bills")
    items = db.execute(
        """SELECT ii.*, b.title, b.barcode
           FROM invoice_items ii JOIN books b ON b.id = ii.book_id
           WHERE ii.invoice_id = ?""",
        (invoice_id,),
    ).fetchall()
    payments = db.execute(
        """SELECT p.*, u.name AS received_by_name
             FROM invoice_payments p
             LEFT JOIN users u ON u.id = p.received_by
            WHERE p.invoice_id = ?
            ORDER BY p.id""",
        (invoice_id,),
    ).fetchall()
    distributor_receipts = db.execute(
        """SELECT r.*, u.name AS received_by_name, v.name AS recorded_by_name
             FROM distributor_cash_receipts r
             LEFT JOIN users u ON u.id = r.received_by
             LEFT JOIN users v ON v.id = r.recorded_by
            WHERE r.invoice_id = ?
            ORDER BY r.id""",
        (invoice_id,),
    ).fetchall()
    handovers = db.execute(
        """SELECT cs.receipt_number, cs.created_at, cs.amount AS submission_amount,
                  cs.status, c.amount, c.invoice_number,
                  u.name AS submitted_by_name, v.name AS recorded_by_name
             FROM cash_submission_items c
             JOIN cash_submissions cs ON cs.id = c.submission_id
             LEFT JOIN users u ON u.id = cs.submitted_by
             LEFT JOIN users v ON v.id = cs.recorded_by
            WHERE c.invoice_id = ?
            ORDER BY c.id""",
        (invoice_id,),
    ).fetchall()
    data = decorate_invoice(dict(inv))
    attach_handover_zone(db, [data])
    data["items"] = [dict(r) for r in items]
    if user["role"] == "distributor":
        for item in data["items"]:
            item.pop("unit_cost", None)
    data["payments"] = [dict(r) for r in payments]
    data["distributor_receipts"] = [dict(r) for r in distributor_receipts]
    data["cash_handovers"] = [dict(r) for r in handovers]
    data.update(invoice_payment_summary(db, invoice_id))
    data["handed_over"] = bool(handovers)
    return data


@router.patch("/invoices/{invoice_id}/distributor")
def assign_invoice_distributor(
    invoice_id: int,
    data: InvoiceDistributorIn,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin")),
):
    invoice = db.execute(
        """SELECT i.id, i.invoice_number, i.location_id, i.distributor_id,
                  i.status, l.type AS location_type
             FROM invoices i JOIN locations l ON l.id = i.location_id
            WHERE i.id = ? AND i.profile = ?""",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    if invoice["status"] not in INVOICE_SETTLED_STATUSES:
        raise HTTPException(409, "Only settled invoices can be assigned to a distributor")

    distributor = None
    if data.distributor_id is not None:
        distributor = db.execute(
            """SELECT id, name, role, zone_id FROM users
                WHERE id = ? AND role IN ('distributor', 'zone_admin') AND is_active = 1""",
            (data.distributor_id,),
        ).fetchone()
        if not distributor:
            raise HTTPException(400, "Select an active distributor or zone leader")
        if (
            invoice["location_type"] != "warehouse"
            and distributor["zone_id"] != invoice["location_id"]
        ):
            raise HTTPException(400, "The distributor or zone leader must belong to the billing zone")

    previous_id = invoice["distributor_id"]
    if previous_id == data.distributor_id:
        return {
            "id": invoice_id,
            "distributor_id": previous_id,
            "distributor_name": distributor["name"] if distributor else None,
        }

    db.execute(
        "UPDATE invoices SET distributor_id = ? WHERE id = ?",
        (data.distributor_id, invoice_id),
    )
    new_name = distributor["name"] if distributor else None
    log_audit(
        db, user["id"], "INVOICE_DISTRIBUTOR_ASSIGNMENT", "invoices", invoice_id,
        f"{invoice['invoice_number']} distributor changed from {previous_id or 'none'} "
        f"to {data.distributor_id or 'none'}",
        user["username"],
    )
    return {
        "id": invoice_id,
        "distributor_id": data.distributor_id,
        "distributor_name": new_name,
    }


@router.post("/invoices/assign-distributor/bulk")
def assign_invoices_to_distributor_bulk(
    data: InvoiceBulkDistributorIn,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin")),
):
    """Credit every settled bill rung by one user to the same distributor.

    This updates attribution only; invoice amounts and recorded payments do not
    change. It is meant for older walk-in bills that were rung by a zone leader
    who also distributes, so they can join the same Due to zone cash trail as
    new bills without opening each one.
    """
    biller = db.execute(
        "SELECT id, name FROM users WHERE id = ?", (data.cashier_id,)
    ).fetchone()
    if not biller:
        raise HTTPException(404, "Biller not found")
    distributor = db.execute(
        """SELECT id, name, role, zone_id FROM users
            WHERE id = ? AND role IN ('distributor', 'zone_admin') AND is_active = 1""",
        (data.distributor_id,),
    ).fetchone()
    if not distributor:
        raise HTTPException(400, "Select an active distributor or zone leader")

    placeholders = ",".join("?" * len(INVOICE_SETTLED_STATUSES))
    filters = [
        "i.cashier_id = ?",
        "i.profile = ?",
        f"i.status IN ({placeholders})",
    ]
    params = [data.cashier_id, get_active_profile(db), *INVOICE_SETTLED_STATUSES]
    if not data.replace_existing:
        filters.append("i.distributor_id IS NULL")
    rows = db.execute(
        f"""SELECT i.id, i.invoice_number, i.location_id, i.total,
                   l.type AS location_type
              FROM invoices i
              JOIN locations l ON l.id = i.location_id
             WHERE {' AND '.join(filters)}
             ORDER BY i.id""",
        params,
    ).fetchall()
    if not rows:
        reason = (
            "No settled bills found for that biller"
            if data.replace_existing
            else "No unassigned bills found for that biller"
        )
        raise HTTPException(400, reason)

    mismatched = [
        row["invoice_number"]
        for row in rows
        if row["location_type"] != "warehouse"
        and distributor["zone_id"] != row["location_id"]
    ]
    if mismatched:
        shown = ", ".join(mismatched[:5])
        more = "" if len(mismatched) <= 5 else f" and {len(mismatched) - 5} more"
        raise HTTPException(
            400,
            f"{distributor['name']} does not belong to the billing zone of "
            f"{shown}{more}",
        )

    try:
        db.executemany(
            "UPDATE invoices SET distributor_id = ? WHERE id = ?",
            [(distributor["id"], row["id"]) for row in rows],
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        raise

    total = round(sum(float(row["total"] or 0) for row in rows), 2)
    log_audit(
        db, user["id"], "INVOICE_DISTRIBUTOR_BULK_ASSIGNMENT", "invoices", None,
        f"{len(rows)} bills by {biller['name']} credited to {distributor['name']}",
        user["username"],
    )
    return {
        "ok": True,
        "invoice_count": len(rows),
        "total": total,
        "biller_id": biller["id"],
        "biller_name": biller["name"],
        "distributor_id": distributor["id"],
        "distributor_name": distributor["name"],
        "invoice_numbers": [row["invoice_number"] for row in rows],
    }


@router.patch("/invoices/{invoice_id}")
def update_invoice(invoice_id: int, data: InvoiceEditIn, db=Depends(get_db), user=Depends(require_roles("super_admin", "distributor"))):
    inv = db.execute(
        "SELECT * FROM invoices WHERE id = ? AND profile = ?",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["status"] in ("pending", "failed"):
        raise HTTPException(409, "Pending or failed invoices cannot be edited")
    if inv["location_id"] not in invoice_location_ids(db, user):
        raise HTTPException(403, "Forbidden")
    if user["role"] == "distributor" and user["id"] not in (inv["cashier_id"], inv["distributor_id"]):
        raise HTTPException(403, "Distributors can only edit their own bills")

    handed_over = db.execute(
        "SELECT 1 FROM cash_submission_items WHERE invoice_id = ? LIMIT 1", (invoice_id,)
    ).fetchone()
    recorded_paid = paid_total(db, invoice_id)
    partially_paid = 0 < recorded_paid < round(float(inv["total"] or 0), 2)
    razorpay_invoice = inv["razorpay_qr_code_id"] is not None
    amount_change = data.items is not None or data.discount is not None or data.payment_mode is not None
    if handed_over and amount_change:
        raise HTTPException(
            409,
            "This invoice is included in a cash handover to the temple, so its items and amount cannot be changed.",
        )
    if partially_paid and amount_change:
        raise HTTPException(
            409,
            "Payments have already been collected against this invoice, so its items and amount cannot be changed.",
        )
    if razorpay_invoice and amount_change:
        raise HTTPException(
            409,
            "Razorpay invoices can only have their customer and payment reference details edited.",
        )

    old_items = db.execute(
        "SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id", (invoice_id,)
    ).fetchall()
    old_by_book = {row["book_id"]: row for row in old_items}
    subtotal = round(sum(float(row["line_total"]) for row in old_items), 2)

    new_lines = None
    if data.items is not None:
        if not data.items:
            raise HTTPException(400, "An invoice must have at least one item")
        resolved = {}
        for item in data.items:
            if item.qty <= 0:
                raise HTTPException(400, "Quantities must be positive")
            book = db.execute(
                "SELECT * FROM books WHERE (barcode = ? OR isbn = ?) AND profile = ?",
                (item.barcode, item.barcode, get_active_profile(db)),
            ).fetchone()
            if not book:
                raise HTTPException(400, f"Unknown barcode: {item.barcode}")
            if book["id"] in resolved:
                resolved[book["id"]] = (book, resolved[book["id"]][1] + item.qty)
            else:
                resolved[book["id"]] = (book, item.qty)

        deltas = []
        new_lines = []
        for book_id, (book, qty) in resolved.items():
            old = old_by_book.get(book_id)
            unit_price = float(old["unit_price"]) if old else float(book["price"])
            # Keep the original cost snapshot when the line already existed.
            unit_cost = float(old["unit_cost"]) if old and old["unit_cost"] else float(book["cost_price"] or 0)
            if old:
                difference = qty - int(old["qty"])
                if difference > 0 and not check_available(db, book_id, inv["location_id"], difference):
                    raise HTTPException(400, f"Insufficient stock for '{book['title']}' at this location")
                if difference:
                    deltas.append((book_id, -difference))
            else:
                if not check_available(db, book_id, inv["location_id"], qty):
                    raise HTTPException(400, f"Insufficient stock for '{book['title']}' at this location")
                deltas.append((book_id, -qty))
            new_lines.append((book_id, qty, unit_price, unit_cost, round(unit_price * qty, 2)))
        for book_id, old in old_by_book.items():
            if book_id not in resolved:
                deltas.append((book_id, int(old["qty"])))
        subtotal = round(sum(line[4] for line in new_lines), 2)

        try:
            for book_id, delta in deltas:
                if delta:
                    move_stock(
                        db, book_id, inv["location_id"], delta, "SALE_ADJUSTED",
                        "invoices", invoice_id, user["id"], "invoice edited", commit=False,
                    )
        except ValueError as error:
            db.rollback()
            raise HTTPException(400, str(error)) from error

    customer_name = inv["customer_name"]
    if data.customer_name is not None:
        customer_name = data.customer_name.strip()
        if not customer_name:
            raise HTTPException(400, "Customer name is required")
    customer_phone = inv["customer_phone"]
    if data.customer_phone is not None:
        customer_phone = data.customer_phone.strip()
        if not customer_phone:
            raise HTTPException(400, "Phone number is required")
    payment_ref = inv["payment_ref"]
    if data.payment_ref is not None:
        payment_ref = data.payment_ref.strip() or None

    payment_mode = inv["payment_mode"]
    if data.payment_mode is not None:
        if data.payment_mode not in ("cash", "upi", "card", "ledger"):
            raise HTTPException(400, "Invalid payment mode")
        payment_mode = data.payment_mode

    if data.discount is not None:
        if data.discount < 0:
            raise HTTPException(400, "Discount cannot be negative")
        discount = min(float(data.discount), subtotal)
    else:
        discount = min(float(inv["discount"] or 0), subtotal)
    total = round(subtotal - discount, 2)
    status = inv["status"]
    fully_paid_before = recorded_paid > 0 and not partially_paid
    # A distributor bill paid online is settled at billing, because the money
    # went straight to the temple. Changing a cash bill to UPI or card settles
    # it too, so it stops being reported as due to the zone.
    settle_online = (
        inv["distributor_id"] is not None
        and payment_mode in ("upi", "card")
        and recorded_paid <= 0
        and not razorpay_invoice
    )
    if not razorpay_invoice:
        # A bill that was already settled follows its corrected total, so the
        # single payment is adjusted rather than leaving a phantom balance.
        status = "paid" if fully_paid_before or settle_online else invoice_status_for(total, recorded_paid)

    db.execute(
        """UPDATE invoices
              SET customer_name = ?, customer_phone = ?, payment_mode = ?,
                  payment_ref = ?, subtotal = ?, discount = ?, total = ?, status = ?
            WHERE id = ?""",
        (customer_name, customer_phone, payment_mode, payment_ref, subtotal, discount, total,
         status, invoice_id),
    )
    if fully_paid_before and not razorpay_invoice:
        db.execute("DELETE FROM invoice_payments WHERE invoice_id = ?", (invoice_id,))
        if total > 0:
            db.execute(
                """INSERT INTO invoice_payments
                       (invoice_id, amount, method, reference, received_by, note)
                   VALUES (?,?,?,?,?,?)""",
                (invoice_id, total, payment_mode, payment_ref, user["id"],
                 "Adjusted after invoice edit"),
            )
    elif settle_online and total > 0:
        db.execute(
            """INSERT INTO invoice_payments
                   (invoice_id, amount, method, reference, received_by, note)
               VALUES (?,?,?,?,?,?)""",
            (invoice_id, total, payment_mode, payment_ref, user["id"],
             "Settled at billing by online payment"),
        )
    if new_lines is not None:
        db.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
        for book_id, qty, unit_price, unit_cost, line_total in new_lines:
            db.execute(
                "INSERT INTO invoice_items (invoice_id, book_id, qty, unit_price, unit_cost, line_total) VALUES (?,?,?,?,?,?)",
                (invoice_id, book_id, qty, unit_price, unit_cost, line_total),
            )
    db.commit()
    log_audit(
        db, user["id"], "INVOICE_UPDATE", "invoices", invoice_id,
        f"{inv['invoice_number']} updated to total {total}", user["username"],
    )

    updated = db.execute(
        """SELECT i.*, l.code AS location_code, l.name AS location_name,
                  u.name AS cashier_name, d.name AS distributor_name,
                  COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                             WHERE p.invoice_id = i.id),0) AS amount_paid
           FROM invoices i
           JOIN locations l ON l.id = i.location_id
           LEFT JOIN users u ON u.id = i.cashier_id
           LEFT JOIN users d ON d.id = i.distributor_id
           WHERE i.id = ? AND i.profile = ?""",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    items = db.execute(
        """SELECT ii.*, b.title, b.barcode
           FROM invoice_items ii JOIN books b ON b.id = ii.book_id
           WHERE ii.invoice_id = ?""",
        (invoice_id,),
    ).fetchall()
    result = decorate_invoice(dict(updated))
    result["items"] = [dict(row) for row in items]
    if user["role"] == "distributor":
        for item in result["items"]:
            item.pop("unit_cost", None)
    return result


@router.post("/invoices/{invoice_id}/payments")
def receive_invoice_payment(
    invoice_id: int,
    data: InvoicePaymentIn,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin", "zone_admin")),
):
    """Record money the zone collects from a distributor, in full or in part."""
    inv = db.execute(
        "SELECT * FROM invoices WHERE id = ? AND profile = ?",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["location_id"] not in invoice_location_ids(db, user):
        raise HTTPException(403, "Forbidden")
    if inv["razorpay_qr_code_id"] or inv["status"] in ("pending", "failed"):
        raise HTTPException(409, "Razorpay invoices are settled only by Razorpay and cannot take a manual payment")
    if data.method not in INVOICE_PAYMENT_METHODS:
        raise HTTPException(400, f"Invalid payment method. Valid: {', '.join(INVOICE_PAYMENT_METHODS)}")

    total = round(float(inv["total"] or 0), 2)
    already_paid = paid_total(db, invoice_id)
    balance = max(0, round(total - already_paid, 2))
    if balance <= 0:
        raise HTTPException(409, "This invoice is already fully paid")
    amount = round(float(data.amount), 2)
    if amount <= 0:
        raise HTTPException(400, "Payment amount must be positive")
    if amount > balance + 0.009:
        raise HTTPException(400, f"Payment exceeds the outstanding balance of {balance:.2f}")

    try:
        cur = db.execute(
            """INSERT INTO invoice_payments
                   (invoice_id, amount, method, reference, received_by, note)
               VALUES (?,?,?,?,?,?)""",
            (invoice_id, amount, data.method, (data.reference or "").strip() or None,
             user["id"], (data.note or "").strip() or None),
        )
        payment_id = cur.lastrowid
        new_paid = round(already_paid + amount, 2)
        status = invoice_status_for(total, new_paid)
        db.execute("UPDATE invoices SET status = ? WHERE id = ?", (status, invoice_id))
        db.commit()
    except sqlite3.Error:
        db.rollback()
        raise

    log_audit(
        db, user["id"], "INVOICE_PAYMENT", "invoices", invoice_id,
        f"{inv['invoice_number']} received {amount:.2f} {data.method}; balance "
        f"{max(0, round(total - new_paid, 2)):.2f}",
        user["username"],
    )
    return {
        "ok": True,
        "payment_id": payment_id,
        "invoice_id": invoice_id,
        "invoice_number": inv["invoice_number"],
        "amount": amount,
        "amount_paid": new_paid,
        "balance_due": max(0, round(total - new_paid, 2)),
        "status": status,
    }


@router.post("/invoices/distributor-cash/bulk")
def receive_distributor_cash_bulk(
    data: DistributorCashBulkIn,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin", "zone_admin")),
):
    """Receive a distributor's cash for several bills in one go.

    Each selected bill is received in full, because the distributor is handing
    over cash already collected from customers. The money then becomes Pending
    to temple and can be handed over in Payment In.
    """
    invoice_ids = list(dict.fromkeys(data.invoice_ids or []))
    if not invoice_ids:
        raise HTTPException(400, "Select at least one bill to receive")
    if len(invoice_ids) > 200:
        raise HTTPException(400, "Select fewer bills")
    placeholders = ",".join("?" * len(invoice_ids))
    rows = db.execute(
        f"""SELECT i.*, u.role AS cashier_role
              FROM invoices i
              LEFT JOIN users u ON u.id = i.cashier_id
             WHERE i.id IN ({placeholders}) AND i.profile = ?""",
        invoice_ids + [get_active_profile(db)],
    ).fetchall()
    by_id = {row["id"]: row for row in rows}
    if len(by_id) != len(invoice_ids):
        raise HTTPException(404, "Invoice not found")

    allowed = set(invoice_location_ids(db, user))
    distributor_keys = set()
    pending = []
    for invoice_id in invoice_ids:
        inv = by_id[invoice_id]
        if inv["location_id"] not in allowed:
            raise HTTPException(403, "Forbidden")
        if inv["razorpay_qr_code_id"] or inv["status"] in ("pending", "failed"):
            raise HTTPException(409, f"{inv['invoice_number']} has no distributor cash to receive")
        key = inv["distributor_id"]
        if key is None and inv["cashier_role"] == "distributor":
            key = inv["cashier_id"]
        if key is None:
            raise HTTPException(409, f"{inv['invoice_number']} is not a distributor bill")
        distributor_keys.add(key)
        available = round(
            float(invoice_payment_summary(db, invoice_id)["distributor_cash"] or 0), 2
        )
        if available <= 0.009:
            raise HTTPException(
                409, f"{inv['invoice_number']} has no cash with the distributor"
            )
        pending.append((inv, available))
    if len(distributor_keys) > 1:
        raise HTTPException(400, "Select bills from one distributor at a time")

    note = (data.note or "").strip() or None
    received = []
    try:
        receipt_number = next_distributor_cash_number(db, user)
        for inv, amount in pending:
            zone_row = dict(inv)
            zone_row["zone_id"] = None
            zone_row["zone_admin_id"] = None
            attach_handover_zone(db, [zone_row])
            if user["role"] == "super_admin":
                received_by = zone_row["zone_admin_id"] or user["id"]
            else:
                received_by = user["id"]
            db.execute(
                """INSERT INTO distributor_cash_receipts
                       (invoice_id, amount, received_by, note, recorded_by,
                        receipt_number)
                   VALUES (?,?,?,?,?,?)""",
                (inv["id"], amount, received_by, note, user["id"], receipt_number),
            )
            received.append(
                {
                    "invoice_id": inv["id"],
                    "invoice_number": inv["invoice_number"],
                    "amount": amount,
                }
            )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        raise

    total = round(sum(item["amount"] for item in received), 2)
    log_audit(
        db, user["id"], "DISTRIBUTOR_CASH_RECEIVED", "invoices", None,
        f"{receipt_number} {len(received)} bills, cash {total:.2f} received from the distributor",
        user["username"],
    )
    return {
        "ok": True,
        "receipt_number": receipt_number,
        "invoice_count": len(received),
        "total": total,
        "bills": received,
    }


@router.get("/distributor-cash/receipts")
def list_distributor_cash_receipts(
    db=Depends(get_db),
    user=Depends(require_roles("super_admin", "zone_admin", "temple")),
):
    """Cash received from distributors, traced the same way as Payment In.

    Receipts are grouped by their receipt number. Each bill shows how much of
    the received cash has since been handed over to the temple and in which
    Payment In receipt, so the whole trail is visible in one place.
    """
    ids = invoice_location_ids(db, user)
    if not ids:
        return []
    placeholders = ",".join("?" * len(ids))
    rows = db.execute(
        f"""SELECT r.id, r.receipt_number, r.amount, r.received_at, r.note,
                   ru.name AS received_by_name, cu.name AS recorded_by_name,
                   i.id AS invoice_id, i.invoice_number, i.location_id,
                   d.id AS distributor_id, d.name AS distributor_name
              FROM distributor_cash_receipts r
              JOIN invoices i ON i.id = r.invoice_id
              LEFT JOIN users ru ON ru.id = r.received_by
              LEFT JOIN users cu ON cu.id = r.recorded_by
              LEFT JOIN users d ON d.id = COALESCE(i.distributor_id, i.cashier_id)
             WHERE i.location_id IN ({placeholders})
               AND i.profile = ?
             ORDER BY r.id""",
        list(ids) + [get_active_profile(db)],
    ).fetchall()
    if not rows:
        return []

    invoice_ids = sorted({row["invoice_id"] for row in rows})
    marks = ",".join("?" * len(invoice_ids))
    handover_rows = db.execute(
        f"""SELECT c.invoice_id, c.amount, cs.receipt_number
              FROM cash_submission_items c
              JOIN cash_submissions cs ON cs.id = c.submission_id
             WHERE c.invoice_id IN ({marks})
             ORDER BY c.id""",
        invoice_ids,
    ).fetchall()
    handed_over_total = {}
    payment_in_receipts = {}
    for item in handover_rows:
        handed_over_total[item["invoice_id"]] = round(
            handed_over_total.get(item["invoice_id"], 0) + float(item["amount"] or 0),
            2,
        )
        numbers = payment_in_receipts.setdefault(item["invoice_id"], [])
        if item["receipt_number"] not in numbers:
            numbers.append(item["receipt_number"])

    # A bill can be received in instalments. Handovers are matched to those
    # receipts oldest first, so an older receipt is shown as covered before a
    # newer one.
    covered = {}
    for invoice_id in invoice_ids:
        left = handed_over_total.get(invoice_id, 0)
        invoice_receipts = [row for row in rows if row["invoice_id"] == invoice_id]
        for receipt in invoice_receipts:
            if left <= 0.009:
                break
            take = min(left, round(float(receipt["amount"] or 0), 2))
            covered[receipt["id"]] = round(take, 2)
            left = round(left - take, 2)

    groups = {}
    for row in rows:
        key = row["receipt_number"] or f"legacy-{row['id']}"
        group = groups.get(key)
        if group is None:
            group = groups[key] = {
                "receipt_number": row["receipt_number"],
                "received_at": row["received_at"],
                "received_by_name": row["received_by_name"],
                "recorded_by_name": row["recorded_by_name"],
                "note": row["note"],
                "distributor_id": row["distributor_id"],
                "distributor_name": row["distributor_name"],
                "amount": 0.0,
                "handed_over": 0.0,
                "bills": [],
            }
        group["amount"] = round(group["amount"] + float(row["amount"] or 0), 2)
        group["handed_over"] = round(
            group["handed_over"] + covered.get(row["id"], 0.0), 2
        )
        group["bills"].append(
            {
                "invoice_id": row["invoice_id"],
                "invoice_number": row["invoice_number"],
                "amount": round(float(row["amount"] or 0), 2),
                "handed_over": covered.get(row["id"], 0.0),
                "payment_in_receipts": payment_in_receipts.get(row["invoice_id"], []),
            }
        )

    result = []
    for group in groups.values():
        group["bill_count"] = len(group["bills"])
        group["pending"] = max(0.0, round(group["amount"] - group["handed_over"], 2))
        result.append(group)
    result.sort(key=lambda g: (g["received_at"] or "", g["receipt_number"] or ""), reverse=True)
    return result


@router.post("/invoices/{invoice_id}/distributor-cash")
def receive_distributor_cash(
    invoice_id: int,
    data: DistributorCashIn,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin", "zone_admin")),
):
    """Record the zone leader receiving the cash a distributor collected.

    The customer already paid, so this does not change the invoice amount or
    its paid status. It moves the money from the distributor to the zone, where
    it becomes Pending to temple and can be handed over in Payment In.
    """
    inv = db.execute(
        "SELECT * FROM invoices WHERE id = ? AND profile = ?",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["location_id"] not in invoice_location_ids(db, user):
        raise HTTPException(403, "Forbidden")
    if inv["razorpay_qr_code_id"] or inv["status"] in ("pending", "failed"):
        raise HTTPException(409, "This bill has no distributor cash to receive")

    summary = invoice_payment_summary(db, invoice_id)
    available = round(float(summary["distributor_cash"] or 0), 2)
    amount = round(float(data.amount), 2)
    if amount <= 0:
        raise HTTPException(400, "Amount must be positive")
    if amount > available + 0.009:
        raise HTTPException(400, f"Only {available:.2f} cash is with the distributor")

    zone_row = dict(inv)
    zone_row["zone_id"] = None
    zone_row["zone_admin_id"] = None
    attach_handover_zone(db, [zone_row])
    if user["role"] == "super_admin":
        received_by = zone_row["zone_admin_id"] or user["id"]
    else:
        received_by = user["id"]

    try:
        receipt_number = next_distributor_cash_number(db, user)
        cur = db.execute(
            """INSERT INTO distributor_cash_receipts
                   (invoice_id, amount, received_by, note, recorded_by, receipt_number)
               VALUES (?,?,?,?,?,?)""",
            (
                invoice_id,
                amount,
                received_by,
                (data.note or "").strip() or None,
                user["id"],
                receipt_number,
            ),
        )
        receipt_id = cur.lastrowid
        db.commit()
    except sqlite3.Error:
        db.rollback()
        raise

    log_audit(
        db, user["id"], "DISTRIBUTOR_CASH_RECEIVED", "invoices", invoice_id,
        f"{receipt_number} {inv['invoice_number']} cash {amount:.2f} received from the distributor",
        user["username"],
    )
    return {
        "ok": True,
        "receipt_id": receipt_id,
        "receipt_number": receipt_number,
        "invoice_id": invoice_id,
        "invoice_number": inv["invoice_number"],
        "amount": amount,
        **invoice_payment_summary(db, invoice_id),
    }


@router.post("/invoices/collect")
def collect_invoice_payments(
    data: InvoiceBulkPaymentIn,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin", "zone_admin")),
):
    """Collect several distributor bills in one go.

    The zone leader ticks the bills handed over by one distributor and records a
    single collection. Leftover balances are always allocated oldest bill first,
    so a part payment never leaves an older bill untouched.
    """
    invoice_ids = list(dict.fromkeys(data.invoice_ids or []))
    if not invoice_ids:
        raise HTTPException(400, "Select at least one bill to collect")
    if data.method not in INVOICE_PAYMENT_METHODS:
        raise HTTPException(400, f"Invalid payment method. Valid: {', '.join(INVOICE_PAYMENT_METHODS)}")

    placeholders = ",".join("?" * len(invoice_ids))
    rows = db.execute(
        f"""SELECT i.*, u.name AS cashier_name, u.role AS cashier_role,
                   d.name AS distributor_name,
                   COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                              WHERE p.invoice_id = i.id),0) AS amount_paid
              FROM invoices i
              LEFT JOIN users u ON u.id = i.cashier_id
              LEFT JOIN users d ON d.id = i.distributor_id
             WHERE i.id IN ({placeholders}) AND i.profile = ?""",
        invoice_ids + [get_active_profile(db)],
    ).fetchall()
    found = {row["id"]: row for row in rows}
    missing = [invoice_id for invoice_id in invoice_ids if invoice_id not in found]
    if missing:
        raise HTTPException(404, f"Invoice not found: {missing[0]}")

    allowed = invoice_location_ids(db, user)
    distributor_key = None
    bills = []
    for inv in sorted(rows, key=lambda row: (row["created_at"] or "", row["id"])):
        if inv["location_id"] not in allowed:
            raise HTTPException(403, "Forbidden")
        if inv["razorpay_qr_code_id"] or inv["status"] in ("pending", "failed"):
            raise HTTPException(
                409,
                f"{inv['invoice_number']} is a Razorpay bill and cannot take a manual payment",
            )
        key = inv["distributor_id"]
        if key is None and inv["cashier_role"] == "distributor":
            key = inv["cashier_id"]
        if key is None:
            raise HTTPException(400, f"{inv['invoice_number']} is not a distributor bill")
        if distributor_key is None:
            distributor_key = key
        elif key != distributor_key:
            raise HTTPException(400, "Select bills from one distributor at a time")
        total = round(float(inv["total"] or 0), 2)
        already_paid = round(float(inv["amount_paid"] or 0), 2)
        balance = max(0, round(total - already_paid, 2))
        if balance <= 0:
            raise HTTPException(409, f"{inv['invoice_number']} is already fully paid")
        bills.append({
            "invoice": inv,
            "total": total,
            "already_paid": already_paid,
            "balance": balance,
        })

    total_due = round(sum(bill["balance"] for bill in bills), 2)
    amount = total_due if data.amount is None else round(float(data.amount), 2)
    if amount <= 0:
        raise HTTPException(400, "Payment amount must be positive")
    if amount > total_due + 0.009:
        raise HTTPException(400, f"Payment exceeds the outstanding total of {total_due:.2f}")

    reference = (data.reference or "").strip() or None
    note = (data.note or "").strip() or None
    remaining = amount
    allocations = []
    try:
        for bill in bills:
            if remaining <= 0:
                break
            applied = round(min(bill["balance"], remaining), 2)
            if applied <= 0:
                continue
            inv = bill["invoice"]
            cur = db.execute(
                """INSERT INTO invoice_payments
                       (invoice_id, amount, method, reference, received_by, note)
                   VALUES (?,?,?,?,?,?)""",
                (inv["id"], applied, data.method, reference, user["id"], note),
            )
            new_paid = round(bill["already_paid"] + applied, 2)
            status = invoice_status_for(bill["total"], new_paid)
            db.execute("UPDATE invoices SET status = ? WHERE id = ?", (status, inv["id"]))
            allocations.append({
                "payment_id": cur.lastrowid,
                "invoice_id": inv["id"],
                "invoice_number": inv["invoice_number"],
                "amount": applied,
                "amount_paid": new_paid,
                "balance_due": max(0, round(bill["total"] - new_paid, 2)),
                "status": status,
            })
            remaining = round(remaining - applied, 2)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        raise

    for allocation in allocations:
        log_audit(
            db, user["id"], "INVOICE_PAYMENT", "invoices", allocation["invoice_id"],
            f"{allocation['invoice_number']} received {allocation['amount']:.2f} "
            f"{data.method} in a combined collection; balance "
            f"{allocation['balance_due']:.2f}",
            user["username"],
        )

    collected = round(sum(allocation["amount"] for allocation in allocations), 2)
    return {
        "ok": True,
        "distributor_id": distributor_key,
        "invoice_count": len(allocations),
        "total_collected": collected,
        "total_due_before": total_due,
        "balance_due": max(0, round(total_due - collected, 2)),
        "payments": allocations,
    }


def invoice_date_ist(value):
    return format_ist_date(value)


def _value(row, key, default=0):
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def invoice_html(inv, items, pdf_url=None):
    subtotal_cents = sum(round(float(it["line_total"]) * 100) for it in items)
    discount_cents = round(float(inv["discount"] or 0) * 100)
    line_discounts = []
    allocated_cents = 0
    for index, item in enumerate(items):
        line_cents = round(float(item["line_total"]) * 100)
        if index == len(items) - 1:
            line_discount = discount_cents - allocated_cents
        elif subtotal_cents:
            line_discount = round(discount_cents * line_cents / subtotal_cents)
            line_discount = min(line_cents, max(0, line_discount))
        else:
            line_discount = 0
        line_discounts.append(line_discount)
        allocated_cents += line_discount

    def money(cents):
        return f"₹ {cents / 100:,.2f}"

    rows = []
    for index, item in enumerate(items):
        gross_cents = round(float(item["line_total"]) * 100)
        line_discount = line_discounts[index]
        net_cents = gross_cents - line_discount
        discount_percent = (line_discount / gross_cents * 100) if gross_cents else 0
        unit_cents = round(float(item["unit_price"]) * 100)
        qty = int(item["qty"])
        taxable_unit = net_cents / qty if qty else 0
        rows.append(
            "<tr>"
            f"<td>{index + 1}</td>"
            f"<td class='item-name'>{escape(str(item['title']))}</td>"
            "<td>49011010</td>"
            f"<td class='r'>{qty}</td>"
            f"<td class='r'>{money(unit_cents)}</td>"
            f"<td class='r'>{money(line_discount)}<span class='percent'>({discount_percent:.3f}%)</span></td>"
            f"<td class='r'>{money(round(taxable_unit))}</td>"
            f"<td class='r'>{money(round(taxable_unit))}</td>"
            f"<td class='r'>{money(net_cents)}</td>"
            "</tr>"
        )
    total_qty = sum(int(item["qty"]) for item in items)
    rows_html = "".join(rows)
    customer_name = escape(str(inv["customer_name"] or "-"))
    customer_phone = escape(str(inv["customer_phone"] or "-"))
    distributor = escape(str(inv["distributor_name"] or inv["cashier_name"] or "-"))
    invoice_number = escape(str(inv["invoice_number"]))
    date = invoice_date_ist(inv["created_at"])
    payment_ref = escape(str(inv["payment_ref"] or ""))
    payment_label = "razorpay" if inv["razorpay_qr_code_id"] else inv["payment_mode"]
    payment = escape(str(payment_label or "").upper())
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Invoice {inv['invoice_number']}</title>
    <style>
      * {{ box-sizing: border-box; }}
      body {{ margin: 0; color: #171717; font-family: Arial, sans-serif; font-size: 12px; }}
      .contact {{ min-height: 76px; padding: 18px 22px 18px 20%; display: grid; grid-template-columns: 1fr 1.3fr 1fr; gap: 16px; align-items: center; background: #e71936; color: #fff; }}
      .contact div {{ border-left: 2px solid rgba(255,255,255,.85); padding-left: 10px; }}
      .brand {{ width: 60%; min-height: 98px; margin-top: -1px; padding: 14px 18px; border-radius: 0 0 70px 0; background: #242a33; color: #fff; }}
      .brand h1 {{ margin: 0 0 12px; font-size: 23px; font-weight: 400; }}
      .brand p {{ margin: 4px 0; color: #eee; }}
      .details {{ display: grid; grid-template-columns: 1.3fr 1fr; gap: 26px; padding: 16px 4px 20px; }}
      .bill-to h2 {{ margin: 0 0 10px; color: #e71936; font-size: 16px; font-weight: 400; }}
      .customer {{ margin-bottom: 10px; font-size: 23px; font-weight: 700; }}
      .bill-to p {{ margin: 6px 0; }}
      .invoice-info h2 {{ margin: 0 0 14px; font-size: 30px; font-weight: 400; }}
      .invoice-info p {{ display: grid; grid-template-columns: 180px 1fr; gap: 8px; margin: 7px 0; }}
      table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
      th, td {{ border: 2px solid #888; padding: 7px 5px; text-align: left; overflow-wrap: anywhere; }}
      th {{ border-color: #fff; background: #e71936; color: #fff; font-size: 12px; }}
      td {{ font-size: 11px; }}
      .r {{ text-align: right; }}
      .item-name {{ font-weight: 700; }}
      .percent {{ display: block; white-space: nowrap; }}
      .total td {{ background: #e71936; color: #fff; font-weight: 700; }}
      .share-bar {{ display: flex; gap: 10px; justify-content: flex-end; padding: 12px 4px 2px; }}
      .share-bar a, .share-bar button {{ border: 0; border-radius: 6px; background: #e71936; color: #fff; cursor: pointer; font: 600 13px Arial, sans-serif; padding: 10px 16px; text-decoration: none; }}
      @page {{ size: A4 landscape; margin: 8mm; }}
      @media print {{ .share-bar {{ display: none; }} body {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }} }}
    </style></head><body>
    {f'<div class="share-bar"><button onclick="window.print()">Print</button><a href="{pdf_url}">Download PDF</a></div>' if pdf_url else ''}
    <div class="contact">
      <div>☎ &nbsp;9427272312</div>
      <div>✉ &nbsp;iskconjamnagar@gmail.com</div>
      <div>⌖ &nbsp;Behind Dhir Toyota Jamnagar-Rajkot Highway</div>
    </div>
    <div class="brand">
      <h1>ISKCON JAMNAGAR BOOKS &amp; GIFTS</h1>
      <p>GSTIN: 24AAATI0017P9ZL</p>
      <p>State: 24-Gujarat</p>
    </div>
    <section class="details">
      <div class="bill-to">
        <h2>Bill To:</h2>
        <div class="customer">{customer_name}</div>
        <p><strong>Contact No.:</strong> &nbsp;{customer_phone}</p>
        <p><strong>State:</strong> &nbsp;24-Gujarat</p>
      </div>
      <div class="invoice-info">
        <h2>Tax Invoice</h2>
        <p><strong>Invoice No.:</strong><span>{invoice_number}</span></p>
        <p><strong>Date:</strong><span>{date}</span></p>
        <p><strong>Place of Supply:</strong><span>24-Gujarat</span></p>
        <p><strong>DISTRIBUTOR:</strong><span>{distributor}</span></p>
      </div>
    </section>
    <table>
      <colgroup><col style="width:4%"><col style="width:24%"><col style="width:10%"><col style="width:8%"><col style="width:11%"><col style="width:11%"><col style="width:11%"><col style="width:11%"><col style="width:10%"></colgroup>
      <thead><tr>
        <th>#</th><th>Item name</th><th>HSN/SAC</th><th class="r">Quantity</th>
        <th class="r">Price/ Unit</th><th class="r">Discount</th>
        <th class="r">Taxable Price/ Unit</th><th class="r">Final Rate</th><th class="r">Amount</th>
      </tr></thead>
      <tbody>
      {rows_html}
      <tr class="total"><td colspan="3">Total</td><td class="r">{total_qty}</td><td></td><td class="r">{money(discount_cents)}</td><td></td><td></td><td class="r">{money(round(float(inv['total']) * 100))}</td></tr>
      </tbody>
    </table>
    <p style="margin-top:12px"><strong>Payment:</strong> {payment}{f" ({payment_ref})" if payment_ref else ""}</p>
    </body></html>"""


@router.get("/invoices/{invoice_id}/print", response_class=HTMLResponse)
def print_invoice(invoice_id: int, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "distributor", "temple"))):
    inv = db.execute(
        """SELECT i.*, l.code AS location_code, l.name AS location_name,
                  u.name AS cashier_name, d.name AS distributor_name,
                  COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                             WHERE p.invoice_id = i.id),0) AS amount_paid
           FROM invoices i
           JOIN locations l ON l.id = i.location_id
           LEFT JOIN users u ON u.id = i.cashier_id
           LEFT JOIN users d ON d.id = i.distributor_id
           WHERE i.id = ? AND i.profile = ?""",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["status"] not in INVOICE_SETTLED_STATUSES:
        raise HTTPException(409, "Only billed invoices can be printed as receipts")
    if inv["location_id"] not in invoice_location_ids(db, user):
        raise HTTPException(403, "Forbidden")
    if user["role"] == "distributor" and user["id"] not in (inv["cashier_id"], inv["distributor_id"]):
        raise HTTPException(403, "Distributors can only access their own bills")
    items = db.execute(
        """SELECT ii.*, b.title, b.barcode
           FROM invoice_items ii JOIN books b ON b.id = ii.book_id
           WHERE ii.invoice_id = ?""",
        (invoice_id,),
    ).fetchall()
    return invoice_html(inv, items)


@router.get("/invoices/{invoice_id}/pdf")
def download_invoice_pdf(invoice_id: int, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "distributor", "temple"))):
    inv = db.execute(
        """SELECT i.*, l.code AS location_code, l.name AS location_name,
                  u.name AS cashier_name, d.name AS distributor_name,
                  COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                             WHERE p.invoice_id = i.id),0) AS amount_paid
           FROM invoices i
           JOIN locations l ON l.id = i.location_id
           LEFT JOIN users u ON u.id = i.cashier_id
           LEFT JOIN users d ON d.id = i.distributor_id
           WHERE i.id = ? AND i.profile = ?""",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["status"] not in INVOICE_SETTLED_STATUSES:
        raise HTTPException(409, "Only billed invoices can be downloaded as receipts")
    if inv["location_id"] not in invoice_location_ids(db, user):
        raise HTTPException(403, "Forbidden")
    if user["role"] == "distributor" and user["id"] not in (inv["cashier_id"], inv["distributor_id"]):
        raise HTTPException(403, "Distributors can only access their own bills")
    items = db.execute(
        """SELECT ii.*, b.title, b.barcode
           FROM invoice_items ii JOIN books b ON b.id = ii.book_id
           WHERE ii.invoice_id = ?""",
        (invoice_id,),
    ).fetchall()
    filename = re.sub(r"[^A-Za-z0-9._-]+", "-", inv["invoice_number"])
    return Response(
        content=build_invoice_pdf(inv, items),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'},
    )


@router.delete("/invoices/{invoice_id}")
def delete_invoice(invoice_id: int, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "distributor", "temple"))):
    if user["role"] == "distributor":
        raise HTTPException(403, "Distributors cannot delete invoices")
    inv = db.execute(
        "SELECT * FROM invoices WHERE id = ? AND profile = ?",
        (invoice_id, get_active_profile(db)),
    ).fetchone()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["location_id"] not in invoice_location_ids(db, user):
        raise HTTPException(403, "Forbidden")
    if user["role"] == "distributor" and user["id"] not in (inv["cashier_id"], inv["distributor_id"]):
        raise HTTPException(403, "Distributors can only access their own bills")
    handed_over = db.execute(
        "SELECT 1 FROM cash_submission_items WHERE invoice_id = ?", (invoice_id,)
    ).fetchone()
    if handed_over:
        raise HTTPException(
            409,
            "This invoice is included in a cash handover to the temple, so it cannot be deleted.",
        )
    distributor_cash = db.execute(
        "SELECT 1 FROM distributor_cash_receipts WHERE invoice_id = ?", (invoice_id,)
    ).fetchone()
    if distributor_cash:
        raise HTTPException(
            409,
            "Cash from this bill has already been received from the distributor, so it cannot be deleted.",
        )
    if inv["status"] == "pending":
        if user["role"] != "super_admin":
            raise HTTPException(403, "Only a super admin can delete an awaiting Razorpay bill")
        if inv["razorpay_qr_code_id"]:
            try:
                close_qr_code(inv["razorpay_qr_code_id"])
            except RazorpayError as error:
                raise HTTPException(
                    409,
                    "Razorpay could not close this QR; the payment may already be received. "
                    "Check the payment status before deleting.",
                ) from error
            # The qr_code.closed webhook can settle the bill before we delete it.
            inv = db.execute(
                "SELECT * FROM invoices WHERE id = ? AND profile = ?",
                (invoice_id, get_active_profile(db)),
            ).fetchone()
            if inv["status"] == "paid":
                raise HTTPException(
                    409,
                    "This bill was paid through Razorpay and can no longer be cancelled.",
                )
            if inv["status"] != "pending":
                # The webhook already marked it failed and returned the stock.
                stock_restored = False
            else:
                stock_restored = True
        else:
            stock_restored = True
    else:
        stock_restored = inv["status"] in INVOICE_SETTLED_STATUSES
    items = db.execute(
        "SELECT * FROM invoice_items WHERE invoice_id = ?",
        (invoice_id,),
    ).fetchall()
    if stock_restored:
        for it in items:
            move_stock(db, it["book_id"], inv["location_id"], it["qty"], "SALE_REVERSED", "invoices", invoice_id, user["id"], "invoice deleted", commit=False)
    db.execute("DELETE FROM invoice_payments WHERE invoice_id = ?", (invoice_id,))
    db.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
    db.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
    db.commit()
    log_audit(db, user["id"], "INVOICE_DELETE", "invoices", invoice_id, f"{inv['invoice_number']} restocked {len(items) if stock_restored else 0} lines", user["username"])
    return {
        "ok": True,
        "restocked_lines": len(items) if stock_restored else 0,
        "stock_restored": stock_restored,
    }
