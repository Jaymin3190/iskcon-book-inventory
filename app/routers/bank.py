import sqlite3
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import require_roles
from ..database import get_db
from ..services.audit import log_audit
from ..services.cash import temple_cash_subquery
from ..services.profile import profile_condition

router = APIRouter(prefix="/api/bank", tags=["bank"])
BANK_ROLES = ("super_admin",)
IST = timezone(timedelta(hours=5, minutes=30))


class OpeningBalanceIn(BaseModel):
    amount: float = Field(ge=0)


class CashDepositItemIn(BaseModel):
    payment_in_id: int
    amount: float = Field(gt=0)


class CashDepositIn(BaseModel):
    bank_receipt_number: str
    deposited_by: str
    deposited_at: datetime
    items: list[CashDepositItemIn] = []
    direct_amount: float = Field(default=0, ge=0)


class UpiSettlementIn(BaseModel):
    reference: str
    amount: float = Field(gt=0)
    settled_at: datetime
    note: Optional[str] = None


class UpiSettlementPatch(BaseModel):
    reference: Optional[str] = None
    amount: Optional[float] = Field(default=None, gt=0)
    settled_at: Optional[datetime] = None
    note: Optional[str] = None


def _stored_datetime(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=IST)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _begin(db):
    try:
        db.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as error:
        raise HTTPException(409, "Another bank record is being saved. Try again.") from error


def _overview(db):
    opening = db.execute(
        "SELECT amount FROM bank_opening_balance WHERE id = 1"
    ).fetchone()
    cash_total = float(db.execute(
        f"""SELECT COALESCE(SUM(amount), 0) AS total
              FROM bank_cash_deposits
             WHERE {profile_condition(db, 'profile')}"""
    ).fetchone()["total"] or 0)
    payment_in_total = float(db.execute(
        f"""SELECT COALESCE(SUM(amount), 0) AS total
              FROM cash_submissions
             WHERE status = 'confirmed'
               AND {profile_condition(db, 'profile')}"""
    ).fetchone()["total"] or 0)
    direct_cash_total = float(db.execute(
        f"""SELECT COALESCE(SUM({temple_cash_subquery()}), 0) AS total
              FROM invoices i
             WHERE i.status NOT IN ('pending', 'failed')
               AND {profile_condition(db, 'i.profile')}"""
    ).fetchone()["total"] or 0)
    direct_cash_deposited = float(db.execute(
        f"""SELECT COALESCE(SUM(direct_amount), 0) AS total
              FROM bank_cash_deposits
             WHERE {profile_condition(db, 'profile')}"""
    ).fetchone()["total"] or 0)
    upi_total = float(db.execute(
        f"""SELECT COALESCE(SUM(amount), 0) AS total
              FROM bank_upi_settlements
             WHERE {profile_condition(db, 'profile')}"""
    ).fetchone()["total"] or 0)
    opening_amount = float(opening["amount"]) if opening else None
    opening_value = opening_amount or 0

    cash_deposits = db.execute(
        f"""SELECT d.*, u.name AS recorded_by_name,
                  (SELECT GROUP_CONCAT(cs.receipt_number, ', ')
                     FROM bank_cash_deposit_items i
                     JOIN cash_submissions cs ON cs.id = i.cash_submission_id
                    WHERE i.deposit_id = d.id
                      AND {profile_condition(db, 'cs.profile')}) AS source_receipts
             FROM bank_cash_deposits d
             JOIN users u ON u.id = d.recorded_by
            WHERE {profile_condition(db, 'd.profile')}
            ORDER BY d.deposited_at DESC, d.id DESC"""
    ).fetchall()
    upi_settlements = db.execute(
        f"""SELECT s.*, u.name AS recorded_by_name
             FROM bank_upi_settlements s
             JOIN users u ON u.id = s.recorded_by
            WHERE {profile_condition(db, 's.profile')}
            ORDER BY s.settled_at DESC, s.id DESC"""
    ).fetchall()
    available_payment_in = db.execute(
        f"""SELECT cs.id, cs.receipt_number, cs.created_at, cs.amount,
                  z.name AS zone_name, u.name AS submitted_by_name,
                  COALESCE((SELECT SUM(i.amount) FROM bank_cash_deposit_items i
                             WHERE i.cash_submission_id = cs.id),0) AS deposited
             FROM cash_submissions cs
             JOIN locations z ON z.id = cs.zone_id
             JOIN users u ON u.id = cs.submitted_by
            WHERE cs.status = 'confirmed'
              AND {profile_condition(db, 'cs.profile')}
            ORDER BY cs.created_at, cs.id"""
    ).fetchall()
    available = []
    for row in available_payment_in:
        item = dict(row)
        item["deposited"] = round(float(item["deposited"] or 0), 2)
        item["remaining"] = max(0, round(float(item["amount"] or 0) - item["deposited"], 2))
        if item["remaining"] > 0:
            available.append(item)

    direct_cash_remaining = max(
        0, round(direct_cash_total - direct_cash_deposited, 2)
    )
    cash_received_total = round(payment_in_total + direct_cash_total, 2)

    return {
        "opening_balance": opening_amount,
        "payment_in_received": round(payment_in_total, 2),
        "direct_cash_received": round(direct_cash_total, 2),
        "cash_received": cash_received_total,
        "direct_cash_deposited": round(direct_cash_deposited, 2),
        "direct_cash_remaining": direct_cash_remaining,
        "cash_deposited": round(cash_total, 2),
        "cash_with_temple": max(0, round(cash_received_total - cash_total, 2)),
        "upi_settled": round(upi_total, 2),
        "bank_balance": round(opening_value + cash_total + upi_total, 2),
        "cash_deposits": [dict(row) for row in cash_deposits],
        "upi_settlements": [dict(row) for row in upi_settlements],
        "available_payment_in": available,
    }


@router.get("/overview")
def bank_overview(db=Depends(get_db), user=Depends(require_roles(*BANK_ROLES))):
    return _overview(db)


@router.post("/opening-balance")
def set_opening_balance(
    data: OpeningBalanceIn,
    db=Depends(get_db),
    user=Depends(require_roles(*BANK_ROLES)),
):
    amount = round(float(data.amount), 2)
    _begin(db)
    try:
        previous = db.execute(
            "SELECT amount FROM bank_opening_balance WHERE id = 1"
        ).fetchone()
        db.execute(
            """INSERT INTO bank_opening_balance (id, amount, recorded_by)
               VALUES (1, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   amount = excluded.amount,
                   recorded_by = excluded.recorded_by,
                   updated_at = datetime('now')""",
            (amount, user["id"]),
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        raise

    before = float(previous["amount"]) if previous else 0
    log_audit(
        db,
        user["id"],
        "BANK_OPENING_BALANCE_SET",
        "bank_opening_balance",
        1,
        f"Opening bank balance changed from {before:.2f} to {amount:.2f}",
        user["username"],
    )
    return _overview(db)


@router.post("/cash-deposits")
def record_cash_deposit(
    data: CashDepositIn,
    db=Depends(get_db),
    user=Depends(require_roles(*BANK_ROLES)),
):
    receipt_number = data.bank_receipt_number.strip()
    deposited_by = data.deposited_by.strip()
    if not receipt_number or not deposited_by:
        raise HTTPException(400, "Bank receipt number and depositor are required")
    payment_ids = [item.payment_in_id for item in data.items]
    if len(set(payment_ids)) != len(payment_ids):
        raise HTTPException(400, "A Payment In receipt can only be selected once")
    direct_amount = round(float(data.direct_amount or 0), 2)

    _begin(db)
    try:
        allocations = []
        if payment_ids:
            placeholders = ",".join("?" for _ in payment_ids)
            rows = db.execute(
                f"""SELECT cs.id, cs.receipt_number, cs.amount,
                           COALESCE((SELECT SUM(i.amount) FROM bank_cash_deposit_items i
                                      WHERE i.cash_submission_id = cs.id),0) AS deposited
                      FROM cash_submissions cs
                     WHERE cs.id IN ({placeholders})
                       AND cs.status = 'confirmed'
                       AND {profile_condition(db, 'cs.profile')}""",
                payment_ids,
            ).fetchall()
            by_id = {row["id"]: row for row in rows}
            for item in data.items:
                row = by_id.get(item.payment_in_id)
                if not row:
                    raise HTTPException(
                        409,
                        "One or more Payment In receipts are unavailable or already deposited",
                    )
                remaining = round(
                    float(row["amount"] or 0) - float(row["deposited"] or 0), 2
                )
                amount = round(float(item.amount), 2)
                if amount > remaining + 0.009:
                    raise HTTPException(
                        409,
                        f"{row['receipt_number']} only has {max(0, remaining):.2f} left to deposit",
                    )
                allocations.append((row["id"], amount))

        if direct_amount > 0:
            direct_total = float(db.execute(
                f"""SELECT COALESCE(SUM({temple_cash_subquery()}), 0) AS total
                      FROM invoices i
                     WHERE i.status NOT IN ('pending', 'failed')
                       AND {profile_condition(db, 'i.profile')}"""
            ).fetchone()["total"] or 0)
            direct_deposited = float(db.execute(
                f"""SELECT COALESCE(SUM(direct_amount), 0) AS total
                      FROM bank_cash_deposits
                     WHERE {profile_condition(db, 'profile')}"""
            ).fetchone()["total"] or 0)
            direct_remaining = max(0, round(direct_total - direct_deposited, 2))
            if direct_amount > direct_remaining + 0.009:
                raise HTTPException(
                    409,
                    f"Only {direct_remaining:.2f} of temple cash is left to deposit",
                )

        amount = round(
            sum(allocated for _, allocated in allocations) + direct_amount, 2
        )
        if amount <= 0:
            raise HTTPException(400, "Enter cash to deposit against a receipt or the temple cash")
        cur = db.execute(
            """INSERT INTO bank_cash_deposits
                   (bank_receipt_number, deposited_by, deposited_at, amount,
                    direct_amount, recorded_by)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                receipt_number,
                deposited_by,
                _stored_datetime(data.deposited_at),
                amount,
                direct_amount,
                user["id"],
            ),
        )
        deposit_id = cur.lastrowid
        if allocations:
            db.executemany(
                """INSERT INTO bank_cash_deposit_items
                       (deposit_id, cash_submission_id, amount)
                   VALUES (?, ?, ?)""",
                [
                    (deposit_id, submission_id, allocated)
                    for submission_id, allocated in allocations
                ],
            )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except sqlite3.IntegrityError as error:
        db.rollback()
        if "bank_receipt_number" in str(error):
            raise HTTPException(409, "That bank receipt number is already recorded") from error
        raise
    except sqlite3.Error:
        db.rollback()
        raise

    log_audit(
        db,
        user["id"],
        "BANK_CASH_DEPOSIT",
        "bank_cash_deposits",
        deposit_id,
        f"{receipt_number} deposited by {deposited_by}; amount {amount:.2f}",
        user["username"],
    )
    return {"id": deposit_id, "bank_receipt_number": receipt_number, "amount": amount}


@router.post("/upi-settlements")
def record_upi_settlement(
    data: UpiSettlementIn,
    db=Depends(get_db),
    user=Depends(require_roles(*BANK_ROLES)),
):
    reference = data.reference.strip()
    if not reference:
        raise HTTPException(400, "Bank settlement reference is required")
    amount = round(float(data.amount), 2)
    if amount <= 0:
        raise HTTPException(400, "Settlement amount must be positive")

    _begin(db)
    try:
        cur = db.execute(
            """INSERT INTO bank_upi_settlements
                   (reference, settled_at, amount, note, recorded_by)
               VALUES (?, ?, ?, ?, ?)""",
            (
                reference,
                _stored_datetime(data.settled_at),
                amount,
                (data.note or "").strip() or None,
                user["id"],
            ),
        )
        settlement_id = cur.lastrowid
        db.commit()
    except sqlite3.IntegrityError as error:
        db.rollback()
        if "reference" in str(error):
            raise HTTPException(409, "That UPI settlement reference is already recorded") from error
        raise
    except sqlite3.Error:
        db.rollback()
        raise

    log_audit(
        db,
        user["id"],
        "BANK_UPI_SETTLEMENT",
        "bank_upi_settlements",
        settlement_id,
        f"{reference}; amount {amount:.2f}",
        user["username"],
    )
    return {"id": settlement_id, "reference": reference, "amount": amount}


@router.patch("/upi-settlements/{settlement_id}")
def update_upi_settlement(
    settlement_id: int,
    data: UpiSettlementPatch,
    db=Depends(get_db),
    user=Depends(require_roles(*BANK_ROLES)),
):
    """Correct a recorded settlement.

    Bank references are typed from a statement, so a wrong digit or a wrong
    amount is easy. Editing keeps the same row and updates the balance from it;
    the change is written to the audit log with the previous values.
    """
    row = db.execute(
        f"""SELECT * FROM bank_upi_settlements
             WHERE id = ? AND {profile_condition(db, 'profile')}""",
        (settlement_id,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "UPI settlement not found")

    reference = row["reference"] if data.reference is None else data.reference.strip()
    if not reference:
        raise HTTPException(400, "Bank settlement reference is required")
    amount = float(row["amount"]) if data.amount is None else round(float(data.amount), 2)
    if amount <= 0:
        raise HTTPException(400, "Settlement amount must be positive")
    settled_at = (
        row["settled_at"]
        if data.settled_at is None
        else _stored_datetime(data.settled_at)
    )
    note = row["note"] if data.note is None else ((data.note or "").strip() or None)

    changes = []
    if reference != row["reference"]:
        changes.append(f"reference {row['reference']} -> {reference}")
    if abs(amount - float(row["amount"])) > 0.009:
        changes.append(f"amount {float(row['amount']):.2f} -> {amount:.2f}")
    if settled_at != row["settled_at"]:
        changes.append(f"settled_at {row['settled_at']} -> {settled_at}")
    if note != row["note"]:
        changes.append("note changed")
    if not changes:
        return _overview(db)

    _begin(db)
    try:
        db.execute(
            """UPDATE bank_upi_settlements
                  SET reference = ?, settled_at = ?, amount = ?, note = ?
                WHERE id = ?""",
            (reference, settled_at, amount, note, settlement_id),
        )
        db.commit()
    except sqlite3.IntegrityError as error:
        db.rollback()
        if "reference" in str(error):
            raise HTTPException(409, "That UPI settlement reference is already recorded") from error
        raise
    except sqlite3.Error:
        db.rollback()
        raise

    log_audit(
        db,
        user["id"],
        "BANK_UPI_SETTLEMENT_EDIT",
        "bank_upi_settlements",
        settlement_id,
        "; ".join(changes),
        user["username"],
    )
    return _overview(db)
