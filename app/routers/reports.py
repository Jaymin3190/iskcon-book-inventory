from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import has_role, require_roles
from ..database import get_db
from ..services.cash import (
    distributor_cash_subquery,
    zone_cash_remittable_subquery,
    zone_cash_subquery,
)
from ..services.profile import profile_condition
from ..services.scope import (
    finance_location_ids,
    invoice_location_ids,
    location_ids,
    stock_location_ids,
    zone_location_ids,
)
from ..services.timezone import now_ist

router = APIRouter(tags=["reports"])

SETTLED_SQL = "('paid','partial','unpaid')"


def _with_outstanding(rows):
    result = []
    for row in rows:
        data = dict(row)
        data["outstanding"] = max(
            0,
            round(float(data.get("revenue") or 0) - float(data.get("collected") or 0), 2),
        )
        result.append(data)
    return result


def _pending_cash_to_temple(db, zone_id, distributor_id=None):
    """Cash the zone team collected from customers but has not handed to the temple.

    Mirrors the Payment In tally: cash received on bills raised by the zone team
    (the zone admin or a distributor of that zone), minus handovers already
    recorded. Customer dues are reported separately as ``outstanding``.

    A zone leader can act as the distributor on a bill. A bill that names a
    different distributor keeps that attribution; otherwise the cashier who rang
    it owns it, whether they are a distributor or a zone leader.
    """
    if zone_id is None:
        return 0.0
    ids = zone_location_ids(db, zone_id)
    if not ids:
        return 0.0
    filters = [
        "i.location_id IN ({})".format(",".join("?" * len(ids))),
        profile_condition(db, "i.profile"),
    ]
    params = list(ids)
    if distributor_id is not None:
        filters.append(
            "(i.distributor_id = ? OR (i.distributor_id IS NULL AND i.cashier_id = ?))"
        )
        params.extend([distributor_id, distributor_id])
    row = db.execute(
        f"""SELECT COALESCE(SUM(CASE WHEN paid > remitted
                                   THEN ROUND(paid - remitted, 2) ELSE 0 END),0) AS pending
              FROM (SELECT {zone_cash_subquery()} AS paid,
                           COALESCE((SELECT SUM(c.amount) FROM cash_submission_items c
                                      WHERE c.invoice_id = i.id),0) AS remitted
                      FROM invoices i
                     WHERE {' AND '.join(filters)})""",
        params,
    ).fetchone()
    return round(float(row["pending"] or 0), 2)


def _due_to_zone(db, zone_id, distributor_id=None):
    """Cash the zone's distributors collected from customers but still hold.

    This is the Due to zone stage: the money has left the customer but has not
    reached the zone leader yet, so it is not part of ``_pending_cash_to_temple``.
    """
    if zone_id is None:
        return 0.0
    ids = zone_location_ids(db, zone_id)
    if not ids:
        return 0.0
    filters = [
        "i.location_id IN ({})".format(",".join("?" * len(ids))),
        profile_condition(db, "i.profile"),
    ]
    params = list(ids)
    if distributor_id is not None:
        filters.append(
            "(i.distributor_id = ? OR (i.distributor_id IS NULL AND i.cashier_id = ?))"
        )
        params.extend([distributor_id, distributor_id])
    row = db.execute(
        f"""SELECT COALESCE(SUM({distributor_cash_subquery()}),0) AS due
              FROM invoices i
             WHERE {' AND '.join(filters)}""",
        params,
    ).fetchone()
    return round(float(row["due"] or 0), 2)


@router.get("/api/reports/sales")
def sales_report(frm: str = None, to: str = None, location_id: int = None, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "temple"))):
    ids = invoice_location_ids(db, user)
    sql = """SELECT i.location_id, l.code AS location_code, l.name AS location_name,
                    COUNT(*) AS invoice_count, COALESCE(SUM(i.total),0) AS revenue,
                    COALESCE(SUM(i.subtotal),0) AS subtotal, COALESCE(SUM(i.discount),0) AS discount,
                    COALESCE(SUM((SELECT COALESCE(SUM(p.amount),0) FROM invoice_payments p
                                   WHERE p.invoice_id = i.id)),0) AS collected
             FROM invoices i
             JOIN locations l ON l.id = i.location_id
             WHERE i.location_id IN ({}) AND i.status IN {settled}
               AND {profile}""".format(
                 ",".join("?" * len(ids)), settled=SETTLED_SQL,
                 profile=profile_condition(db, "i.profile"))
    params = list(ids)
    if frm:
        sql += " AND datetime(i.created_at, '+5 hours', '+30 minutes') >= ?"
        params.append(frm)
    if to:
        sql += " AND datetime(i.created_at, '+5 hours', '+30 minutes') <= ?"
        params.append(to + " 23:59:59")
    if location_id:
        if location_id not in ids:
            return []
        sql += " AND i.location_id = ?"
        params.append(location_id)
    sql += " GROUP BY i.location_id"
    return _with_outstanding(db.execute(sql, params).fetchall())


@router.get("/api/reports/sales-by-book")
def sales_by_book(frm: str = None, to: str = None, location_id: int = None, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "temple"))):
    ids = invoice_location_ids(db, user)
    if location_id is not None and location_id not in ids:
        return []
    sql = """SELECT b.id AS book_id, b.title, b.barcode,
                    COALESCE(SUM(ii.qty),0) AS qty_sold, COALESCE(SUM(ii.line_total),0) AS revenue
             FROM invoice_items ii
             JOIN invoices i ON i.id = ii.invoice_id
             JOIN books b ON b.id = ii.book_id
             WHERE i.location_id IN ({}) AND i.status IN ('paid','partial','unpaid')
               AND {profile}""".format(
                   ",".join("?" * len(ids)),
                   profile=profile_condition(db, "i.profile"))
    params = list(ids)
    if location_id is not None:
        sql += " AND i.location_id = ?"
        params.append(location_id)
    if frm:
        sql += " AND datetime(i.created_at, '+5 hours', '+30 minutes') >= ?"
        params.append(frm)
    if to:
        sql += " AND datetime(i.created_at, '+5 hours', '+30 minutes') <= ?"
        params.append(to + " 23:59:59")
    sql += " GROUP BY b.id ORDER BY revenue DESC"
    return [dict(r) for r in db.execute(sql, params).fetchall()]


@router.get("/api/reports/distributor-summary")
def distributor_summary_report(
    frm: str = None,
    to: str = None,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin", "zone_admin", "temple")),
):
    today = now_ist().date()
    from_date = _report_date(frm, today.replace(day=1))
    to_date = _report_date(to, today)
    if from_date > to_date:
        raise HTTPException(400, "From date must not be after To date")

    ids = sorted(i for i in invoice_location_ids(db, user) if i is not None)
    if not ids:
        return []

    rows = db.execute(
        f"""SELECT u.id AS distributor_id, u.name AS distributor_name,
                   u.username AS distributor_username,
                   COUNT(DISTINCT i.id) AS invoice_count,
                   COALESCE(SUM(ii.books_sold),0) AS books_sold,
                   COALESCE(SUM(i.total),0) AS total_sales,
                   COALESCE(SUM(CASE WHEN i.payment_mode = 'upi'
                                      AND i.razorpay_qr_code_id IS NULL
                                     THEN i.total ELSE 0 END),0) AS upi_total,
                   COALESCE(SUM(CASE WHEN i.razorpay_qr_code_id IS NOT NULL
                                     THEN i.total ELSE 0 END),0) AS razorpay_total,
                   COALESCE(SUM(CASE WHEN i.payment_mode = 'cash'
                                     THEN i.total ELSE 0 END),0) AS cash_total
              FROM invoices i
              JOIN users u ON u.id = COALESCE(i.distributor_id, i.cashier_id)
                           AND u.role IN ('distributor', 'zone_admin')
              LEFT JOIN (
                  SELECT invoice_id, SUM(qty) AS books_sold
                    FROM invoice_items
                   GROUP BY invoice_id
              ) ii ON ii.invoice_id = i.id
             WHERE i.location_id IN ({','.join('?' * len(ids))})
               AND i.status IN {SETTLED_SQL}
               AND {profile_condition(db, 'i.profile')}
               AND date(i.created_at, '+5 hours', '+30 minutes') >= ?
               AND date(i.created_at, '+5 hours', '+30 minutes') <= ?
             GROUP BY u.id, u.name, u.username
             ORDER BY books_sold DESC, total_sales DESC, u.name""",
        ids + [from_date.isoformat(), to_date.isoformat()],
    ).fetchall()
    result = []
    for row in rows:
        data = dict(row)
        data["invoice_count"] = int(data["invoice_count"] or 0)
        data["books_sold"] = int(data["books_sold"] or 0)
        for key in ("total_sales", "upi_total", "razorpay_total", "cash_total"):
            data[key] = round(float(data[key] or 0), 2)
        data["online_total"] = round(data["upi_total"] + data["razorpay_total"], 2)
        result.append(data)
    return result


def _report_date(value, fallback):
    if not value:
        return fallback
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise HTTPException(400, "Dates must be in YYYY-MM-DD format")


@router.get("/api/reports/sales-summary")
def sales_summary_report(
    frm: str = None,
    to: str = None,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin")),
):
    """Full sales report for a date range, for super admins only.

    Besides the headline totals, this returns the payment-mode split, a
    per-location comparison, a daily series (including quiet days) and the
    best-selling books. Totals for the immediately preceding period are
    included so the UI can show change over time. Dates follow the IST sale
    date, matching the other reports.
    """
    today = now_ist().date()
    from_date = _report_date(frm, today.replace(day=1))
    to_date = _report_date(to, today)
    if from_date > to_date:
        raise HTTPException(400, "From date must not be after To date")

    period_days = (to_date - from_date).days + 1
    previous_to = from_date - timedelta(days=1)
    previous_from = previous_to - timedelta(days=period_days - 1)

    ids = invoice_location_ids(db, user)
    id_list = sorted(i for i in ids if i is not None)
    if id_list:
        location_sql = "i.location_id IN ({})".format(",".join("?" * len(id_list)))
        location_params = list(id_list)
    else:
        location_sql = "0"
        location_params = []

    def make_where(start, end):
        where = [
            location_sql,
            "i.status IN {}".format(SETTLED_SQL),
            profile_condition(db, "i.profile"),
            "date(i.created_at, '+5 hours', '+30 minutes') >= ?",
            "date(i.created_at, '+5 hours', '+30 minutes') <= ?",
        ]
        return " AND ".join(where), location_params + [
            start.isoformat(),
            end.isoformat(),
        ]

    def money(value):
        return round(float(value or 0), 2)

    def totals(start, end):
        where_sql, params = make_where(start, end)
        row = db.execute(
            f"""SELECT COUNT(*) AS invoice_count,
                       COALESCE(SUM(i.total),0) AS total,
                       COALESCE(SUM((SELECT COALESCE(SUM(p.amount),0)
                                       FROM invoice_payments p
                                      WHERE p.invoice_id = i.id)),0) AS collected,
                       COALESCE(SUM(CASE WHEN i.payment_mode = 'cash'
                                         THEN i.total ELSE 0 END),0) AS cash_total,
                       COALESCE(SUM(CASE WHEN i.payment_mode = 'upi'
                                          AND i.razorpay_qr_code_id IS NULL
                                         THEN i.total ELSE 0 END),0) AS upi_total,
                       COALESCE(SUM(CASE WHEN i.payment_mode = 'card'
                                          AND i.razorpay_qr_code_id IS NULL
                                         THEN i.total ELSE 0 END),0) AS card_total,
                       COALESCE(SUM(CASE WHEN i.razorpay_qr_code_id IS NOT NULL
                                         THEN i.total ELSE 0 END),0) AS razorpay_total,
                       COALESCE(SUM(CASE WHEN i.payment_mode = 'ledger'
                                          AND i.razorpay_qr_code_id IS NULL
                                         THEN i.total ELSE 0 END),0) AS ledger_total
                  FROM invoices i
                 WHERE {where_sql}""",
            params,
        ).fetchone()
        books = db.execute(
            f"""SELECT COALESCE(SUM(ii.qty),0) AS books_sold
                  FROM invoice_items ii
                  JOIN invoices i ON i.id = ii.invoice_id
                 WHERE {where_sql}""",
            params,
        ).fetchone()
        result = {
            "invoice_count": int(row["invoice_count"] or 0),
            "books_sold": int(books["books_sold"] or 0),
            "total": money(row["total"]),
            "collected": money(row["collected"]),
            "cash_total": money(row["cash_total"]),
            "upi_total": money(row["upi_total"]),
            "card_total": money(row["card_total"]),
            "razorpay_total": money(row["razorpay_total"]),
            "ledger_total": money(row["ledger_total"]),
        }
        result["upi_total"] = round(
            result["upi_total"] + result["razorpay_total"], 2
        )
        result["average_bill"] = (
            round(result["total"] / result["invoice_count"], 2)
            if result["invoice_count"]
            else 0
        )
        return result

    current = totals(from_date, to_date)
    previous = totals(previous_from, previous_to)

    total = current["total"]
    direct_upi = money(current["upi_total"] - current["razorpay_total"])
    payment_modes = [
        {
            "mode": "cash",
            "label": "Cash",
            "total": current["cash_total"],
            "percent": round(current["cash_total"] / total * 100, 2) if total else 0,
        },
        {
            "mode": "upi",
            "label": "UPI (direct)",
            "total": direct_upi,
            "percent": round(direct_upi / total * 100, 2) if total else 0,
        },
        {
            "mode": "card",
            "label": "Card",
            "total": current["card_total"],
            "percent": round(current["card_total"] / total * 100, 2) if total else 0,
        },
        {
            "mode": "razorpay",
            "label": "Razorpay QR (UPI)",
            "total": current["razorpay_total"],
            "percent": round(current["razorpay_total"] / total * 100, 2) if total else 0,
        },
        {
            "mode": "ledger",
            "label": "Credit / Ledger",
            "total": current["ledger_total"],
            "percent": round(current["ledger_total"] / total * 100, 2) if total else 0,
        },
    ]

    where_sql, params = make_where(from_date, to_date)
    location_rows = db.execute(
        f"""SELECT i.location_id, l.code AS location_code, l.name AS location_name,
                   COUNT(*) AS invoice_count,
                   COALESCE(SUM(i.total),0) AS total,
                   COALESCE(SUM(CASE WHEN i.payment_mode = 'cash'
                                     THEN i.total ELSE 0 END),0) AS cash_total,
                   COALESCE(SUM(CASE WHEN i.payment_mode = 'upi'
                                      AND i.razorpay_qr_code_id IS NULL
                                     THEN i.total ELSE 0 END),0) AS upi_total,
                   COALESCE(SUM(CASE WHEN i.payment_mode = 'card'
                                      AND i.razorpay_qr_code_id IS NULL
                                     THEN i.total ELSE 0 END),0) AS card_total,
                   COALESCE(SUM(CASE WHEN i.razorpay_qr_code_id IS NOT NULL
                                     THEN i.total ELSE 0 END),0) AS razorpay_total,
                   COALESCE(SUM(CASE WHEN i.payment_mode = 'ledger'
                                      AND i.razorpay_qr_code_id IS NULL
                                     THEN i.total ELSE 0 END),0) AS ledger_total
              FROM invoices i
              JOIN locations l ON l.id = i.location_id
             WHERE {where_sql}
             GROUP BY i.location_id, l.code, l.name
             ORDER BY total DESC, l.name""",
        params,
    ).fetchall()
    books_by_location = {
        row["location_id"]: int(row["books_sold"] or 0)
        for row in db.execute(
            f"""SELECT i.location_id, COALESCE(SUM(ii.qty),0) AS books_sold
                  FROM invoice_items ii
                  JOIN invoices i ON i.id = ii.invoice_id
                 WHERE {where_sql}
                 GROUP BY i.location_id""",
            params,
        ).fetchall()
    }
    locations = []
    seen_locations = set()
    for row in location_rows:
        data = dict(row)
        data["books_sold"] = books_by_location.get(row["location_id"], 0)
        for key in (
            "total", "cash_total", "upi_total", "card_total",
            "razorpay_total", "ledger_total",
        ):
            data[key] = money(data[key])
        locations.append(data)
        seen_locations.add(row["location_id"])

    # Keep every in-scope location in the comparison, even when it had no bills
    # in the period. This is what makes the Godown (and quiet zones) visible in
    # the report instead of silently disappearing from the list.
    if id_list:
        all_locations = db.execute(
            """SELECT id AS location_id, code AS location_code,
                      name AS location_name
                 FROM locations
                WHERE id IN ({})""".format(",".join("?" * len(id_list))),
            id_list,
        ).fetchall()
    else:
        all_locations = []
    for row in all_locations:
        if row["location_id"] in seen_locations:
            continue
        locations.append({
            "location_id": row["location_id"],
            "location_code": row["location_code"],
            "location_name": row["location_name"],
            "invoice_count": 0,
            "books_sold": 0,
            "total": 0.0,
            "cash_total": 0.0,
            "upi_total": 0.0,
            "card_total": 0.0,
            "razorpay_total": 0.0,
            "ledger_total": 0.0,
        })
    locations.sort(key=lambda row: (-float(row["total"]), row["location_name"]))

    daily_by_date = {
        row["day"]: row
        for row in db.execute(
            f"""SELECT date(i.created_at, '+5 hours', '+30 minutes') AS day,
                       COUNT(*) AS invoice_count,
                       COALESCE(SUM(i.total),0) AS total
                  FROM invoices i
                 WHERE {where_sql}
                 GROUP BY day""",
            params,
        ).fetchall()
    }
    daily_books = {
        row["day"]: int(row["books_sold"] or 0)
        for row in db.execute(
            f"""SELECT date(i.created_at, '+5 hours', '+30 minutes') AS day,
                       COALESCE(SUM(ii.qty),0) AS books_sold
                  FROM invoice_items ii
                  JOIN invoices i ON i.id = ii.invoice_id
                 WHERE {where_sql}
                 GROUP BY day""",
            params,
        ).fetchall()
    }
    daily = []
    cursor = from_date
    while cursor <= to_date:
        key = cursor.isoformat()
        row = daily_by_date.get(key)
        daily.append({
            "date": key,
            "invoice_count": int(row["invoice_count"] or 0) if row else 0,
            "books_sold": daily_books.get(key, 0),
            "total": money(row["total"]) if row else 0,
        })
        cursor += timedelta(days=1)

    best_sellers = [
        dict(row)
        for row in db.execute(
            f"""SELECT b.id AS book_id, b.title, b.barcode,
                       COALESCE(SUM(ii.qty),0) AS qty_sold,
                       COALESCE(SUM(ii.line_total),0) AS revenue
                  FROM invoice_items ii
                  JOIN invoices i ON i.id = ii.invoice_id
                  JOIN books b ON b.id = ii.book_id
                 WHERE {where_sql}
                 GROUP BY b.id, b.title, b.barcode
                 ORDER BY qty_sold DESC, revenue DESC""",
            params,
        ).fetchall()
    ]
    for row in best_sellers:
        row["qty_sold"] = int(row["qty_sold"] or 0)
        row["revenue"] = money(row["revenue"])

    return {
        "from": from_date.isoformat(),
        "to": to_date.isoformat(),
        "invoice_count": current["invoice_count"],
        "books_sold": current["books_sold"],
        "total": current["total"],
        "collected": current["collected"],
        "average_bill": current["average_bill"],
        "upi_total": current["upi_total"],
        "cash_total": current["cash_total"],
        "card_total": current["card_total"],
        "razorpay_total": current["razorpay_total"],
        "ledger_total": current["ledger_total"],
        "payment_modes": payment_modes,
        "top_book": best_sellers[0] if best_sellers else None,
        "previous": {
            "from": previous_from.isoformat(),
            "to": previous_to.isoformat(),
            "invoice_count": previous["invoice_count"],
            "books_sold": previous["books_sold"],
            "total": previous["total"],
            "upi_total": previous["upi_total"],
        },
        "locations": locations,
        "daily": daily,
        "best_sellers": best_sellers,
    }


@router.get("/api/reports/profit-loss")
def profit_loss_report(
    frm: str = None,
    to: str = None,
    location_id: int = None,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin", "zone_admin", "temple")),
):
    """Revenue, cost of goods sold, running expenses and the resulting profit.

    Purchases are deliberately *not* an expense here: buying books only moves
    value from cash into stock. The cost becomes an expense only when a copy is
    sold (COGS), damaged or written off.
    """
    def money(value):
        return round(float(value or 0), 2)

    def pct(part, whole):
        return round(part / whole * 100, 2) if whole else 0.0

    ids = finance_location_ids(db, user)
    if location_id is not None:
        if location_id not in ids:
            raise HTTPException(403, "Forbidden")
        ids = {location_id}
    id_list = sorted(i for i in ids if i is not None)

    def empty_report():
        return {
            "from": frm,
            "to": to,
            "revenue": {"invoice_count": 0, "gross_sales": 0, "discounts": 0,
                        "net_revenue": 0},
            "cogs": 0,
            "gross_profit": 0,
            "gross_margin_pct": 0,
            "expenses": {"total": 0, "by_category": []},
            "stock_loss": {"damaged_units": 0, "damaged_value": 0},
            "net_profit": 0,
            "net_margin_pct": 0,
            "purchases": {"bills": 0, "value": 0, "paid": 0, "balance": 0},
            "locations": [],
            "books": [],
            "missing_cost_books": [],
        }

    if not id_list:
        return empty_report()

    ph = ",".join("?" * len(id_list))
    inv_where = (
        f"i.location_id IN ({ph}) AND i.status IN ('paid','partial','unpaid')"
        f" AND {profile_condition(db, 'i.profile')}"
    )
    inv_params = list(id_list)
    if frm:
        inv_where += " AND datetime(i.created_at, '+5 hours', '+30 minutes') >= ?"
        inv_params.append(frm)
    if to:
        inv_where += " AND datetime(i.created_at, '+5 hours', '+30 minutes') <= ?"
        inv_params.append(to + " 23:59:59")

    revenue_row = db.execute(
        f"""SELECT COUNT(*) AS invoice_count,
                   COALESCE(SUM(i.subtotal),0) AS gross_sales,
                   COALESCE(SUM(i.discount),0) AS discounts,
                   COALESCE(SUM(i.total),0) AS net_revenue
              FROM invoices i WHERE {inv_where}""",
        inv_params,
    ).fetchone()

    cost_expr = "ii.qty * CASE WHEN ii.unit_cost > 0 THEN ii.unit_cost ELSE COALESCE(b.cost_price,0) END"
    cogs_row = db.execute(
        f"""SELECT COALESCE(SUM({cost_expr}),0) AS cogs,
                   COALESCE(SUM(CASE WHEN COALESCE(ii.unit_cost,0) <= 0
                                           AND COALESCE(b.cost_price,0) <= 0
                                     THEN ii.qty ELSE 0 END),0) AS uncosted_units
              FROM invoice_items ii
              JOIN invoices i ON i.id = ii.invoice_id
              JOIN books b ON b.id = ii.book_id
             WHERE {inv_where}""",
        inv_params,
    ).fetchone()

    missing = db.execute(
        f"""SELECT b.title, b.barcode, COALESCE(SUM(ii.qty),0) AS units
              FROM invoice_items ii
              JOIN invoices i ON i.id = ii.invoice_id
              JOIN books b ON b.id = ii.book_id
             WHERE {inv_where}
               AND COALESCE(ii.unit_cost,0) <= 0
               AND COALESCE(b.cost_price,0) <= 0
             GROUP BY b.id ORDER BY units DESC""",
        inv_params,
    ).fetchall()

    if location_id is not None:
        expense_where = "e.location_id = ?"
        expense_params = [location_id]
    elif user["role"] in ("super_admin", "temple"):
        expense_where = f"(e.location_id IN ({ph}) OR e.location_id IS NULL)"
        expense_params = list(id_list)
    else:
        expense_where = f"e.location_id IN ({ph})"
        expense_params = list(id_list)
    expense_where += f" AND {profile_condition(db, 'e.profile')}"
    if frm:
        expense_where += " AND e.expense_date >= ?"
        expense_params.append(frm)
    if to:
        expense_where += " AND e.expense_date <= ?"
        expense_params.append(to)

    expense_categories = db.execute(
        f"""SELECT e.category, COALESCE(SUM(e.amount),0) AS amount
              FROM expenses e WHERE {expense_where}
             GROUP BY e.category ORDER BY amount DESC""",
        expense_params,
    ).fetchall()
    expense_total = round(sum(float(r["amount"] or 0) for r in expense_categories), 2)

    damaged_where = (
        f"d.location_id IN ({ph}) AND {profile_condition(db, 'd.profile')}"
    )
    damaged_params = list(id_list)
    if frm:
        damaged_where += " AND datetime(d.created_at, '+5 hours', '+30 minutes') >= ?"
        damaged_params.append(frm)
    if to:
        damaged_where += " AND datetime(d.created_at, '+5 hours', '+30 minutes') <= ?"
        damaged_params.append(to + " 23:59:59")
    damaged_row = db.execute(
        f"""SELECT COALESCE(SUM(d.qty),0) AS units,
                   COALESCE(SUM(d.qty * COALESCE(b.cost_price,0)),0) AS value
              FROM damaged d JOIN books b ON b.id = d.book_id
             WHERE {damaged_where}""",
        damaged_params,
    ).fetchone()

    purchase_where = (
        f"p.location_id IN ({ph}) AND {profile_condition(db, 'p.profile')}"
    )
    purchase_params = list(id_list)
    if frm:
        purchase_where += " AND p.purchase_date >= ?"
        purchase_params.append(frm)
    if to:
        purchase_where += " AND p.purchase_date <= ?"
        purchase_params.append(to)
    purchase_row = db.execute(
        f"""SELECT COUNT(*) AS bills, COALESCE(SUM(p.total),0) AS value,
                   COALESCE(SUM(p.amount_paid),0) AS paid
              FROM purchases p WHERE {purchase_where}""",
        purchase_params,
    ).fetchone()

    # Per-location roll-up
    location_names = {
        r["id"]: r["name"]
        for r in db.execute(
            f"SELECT id, name FROM locations WHERE id IN ({ph})", id_list
        ).fetchall()
    }
    by_location = {
        lid: {"location_id": lid, "location_name": location_names.get(lid, ""),
              "revenue": 0.0, "cogs": 0.0, "expenses": 0.0, "stock_loss": 0.0}
        for lid in id_list
    }

    for row in db.execute(
        f"""SELECT i.location_id, COALESCE(SUM(i.total),0) AS revenue
              FROM invoices i WHERE {inv_where} GROUP BY i.location_id""",
        inv_params,
    ).fetchall():
        if row["location_id"] in by_location:
            by_location[row["location_id"]]["revenue"] = money(row["revenue"])

    for row in db.execute(
        f"""SELECT i.location_id, COALESCE(SUM({cost_expr}),0) AS cogs
              FROM invoice_items ii
              JOIN invoices i ON i.id = ii.invoice_id
              JOIN books b ON b.id = ii.book_id
             WHERE {inv_where} GROUP BY i.location_id""",
        inv_params,
    ).fetchall():
        if row["location_id"] in by_location:
            by_location[row["location_id"]]["cogs"] = money(row["cogs"])

    for row in db.execute(
        f"""SELECT e.location_id, COALESCE(SUM(e.amount),0) AS amount
              FROM expenses e WHERE {expense_where} GROUP BY e.location_id""",
        expense_params,
    ).fetchall():
        if row["location_id"] in by_location:
            by_location[row["location_id"]]["expenses"] = money(row["amount"])

    for row in db.execute(
        f"""SELECT d.location_id, COALESCE(SUM(d.qty * COALESCE(b.cost_price,0)),0) AS value
              FROM damaged d JOIN books b ON b.id = d.book_id
             WHERE {damaged_where} GROUP BY d.location_id""",
        damaged_params,
    ).fetchall():
        if row["location_id"] in by_location:
            by_location[row["location_id"]]["stock_loss"] = money(row["value"])

    locations = []
    for row in by_location.values():
        gross = round(row["revenue"] - row["cogs"], 2)
        row["gross_profit"] = gross
        row["net_profit"] = round(gross - row["expenses"] - row["stock_loss"], 2)
        locations.append(row)
    locations.sort(key=lambda r: r["net_profit"], reverse=True)

    book_rows = db.execute(
        f"""SELECT b.id AS book_id, b.title, b.barcode,
                   COALESCE(SUM(ii.qty),0) AS qty_sold,
                   COALESCE(SUM(ii.line_total),0) AS revenue,
                   COALESCE(SUM({cost_expr}),0) AS cogs
              FROM invoice_items ii
              JOIN invoices i ON i.id = ii.invoice_id
              JOIN books b ON b.id = ii.book_id
             WHERE {inv_where}
             GROUP BY b.id ORDER BY revenue DESC LIMIT 100""",
        inv_params,
    ).fetchall()
    books = []
    for row in book_rows:
        revenue = money(row["revenue"])
        cogs = money(row["cogs"])
        profit = round(revenue - cogs, 2)
        books.append({
            "book_id": row["book_id"],
            "title": row["title"],
            "barcode": row["barcode"],
            "qty_sold": int(row["qty_sold"] or 0),
            "revenue": revenue,
            "cogs": cogs,
            "gross_profit": profit,
            "margin_pct": pct(profit, revenue),
        })

    net_revenue = money(revenue_row["net_revenue"])
    cogs = money(cogs_row["cogs"])
    gross_profit = round(net_revenue - cogs, 2)
    stock_loss = money(damaged_row["value"])
    net_profit = round(gross_profit - expense_total - stock_loss, 2)

    return {
        "from": frm,
        "to": to,
        "revenue": {
            "invoice_count": int(revenue_row["invoice_count"] or 0),
            "gross_sales": money(revenue_row["gross_sales"]),
            "discounts": money(revenue_row["discounts"]),
            "net_revenue": net_revenue,
        },
        "cogs": cogs,
        "gross_profit": gross_profit,
        "gross_margin_pct": pct(gross_profit, net_revenue),
        "expenses": {
            "total": expense_total,
            "by_category": [
                {"category": r["category"], "amount": money(r["amount"])}
                for r in expense_categories
            ],
        },
        "stock_loss": {
            "damaged_units": int(damaged_row["units"] or 0),
            "damaged_value": stock_loss,
        },
        "net_profit": net_profit,
        "net_margin_pct": pct(net_profit, net_revenue),
        "purchases": {
            "bills": int(purchase_row["bills"] or 0),
            "value": money(purchase_row["value"]),
            "paid": money(purchase_row["paid"]),
            "balance": max(0, money(float(purchase_row["value"] or 0) - float(purchase_row["paid"] or 0))),
        },
        "locations": locations,
        "books": books,
        "missing_cost_books": [
            {"title": r["title"], "barcode": r["barcode"], "units": int(r["units"] or 0)}
            for r in missing
        ],
    }


@router.get("/api/reports/distributor-sales")
def distributor_sales_report(frm: str = None, to: str = None, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin"))):
    ids = invoice_location_ids(db, user)
    sql = """SELECT i.created_at AS sold_at, i.invoice_number,
                    u.name AS distributor_name, u.username AS distributor_username,
                    l.name AS location_name, b.title AS book_title, b.barcode,
                    ii.qty,
                    CASE WHEN i.razorpay_qr_code_id IS NOT NULL THEN 'razorpay'
                         ELSE i.payment_mode END AS payment_mode,
                    ii.line_total AS amount
             FROM invoices i
             JOIN users u ON u.id = COALESCE(i.distributor_id, i.cashier_id)
                          AND u.role IN ('distributor', 'zone_admin')
             JOIN locations l ON l.id = i.location_id
             JOIN invoice_items ii ON ii.invoice_id = i.id
             JOIN books b ON b.id = ii.book_id
             WHERE i.location_id IN ({}) AND i.status IN ('paid','partial','unpaid')
               AND {profile}""".format(
                   ",".join("?" * len(ids)),
                   profile=profile_condition(db, "i.profile"))
    params = list(ids)
    if has_role(user, "zone_admin"):
        sql += " AND u.zone_id = ?"
        params.append(user["zone_id"])
    if frm:
        sql += " AND datetime(i.created_at, '+5 hours', '+30 minutes') >= ?"
        params.append(frm)
    if to:
        sql += " AND datetime(i.created_at, '+5 hours', '+30 minutes') <= ?"
        params.append(to + " 23:59:59")
    sql += " ORDER BY i.created_at DESC, i.id DESC, ii.id"
    return [dict(r) for r in db.execute(sql, params).fetchall()]


@router.get("/api/reports/stock-summary")
def stock_summary(db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "temple"))):
    ids = stock_location_ids(db, user)
    sql = """WITH RECURSIVE zone_tree(root_id, id) AS (
                 SELECT id, id FROM locations WHERE type = 'zone'
                 UNION ALL
                 SELECT tree.root_id, child.id
                   FROM locations child JOIN zone_tree tree ON child.parent_id = tree.id
             ),
             stock_by_location AS (
                 SELECT l.id AS location_id, COUNT(s.book_id) AS skus,
                        COALESCE(SUM(s.qty),0) AS books_left,
                        COALESCE(SUM(s.qty * b.price),0) AS stock_value
                   FROM locations l
                   LEFT JOIN stock s ON s.location_id = l.id
                                    AND {stock_profile}
                   LEFT JOIN books b ON b.id = s.book_id
                  GROUP BY l.id
             ),
             sold_by_location AS (
                 SELECT i.location_id, COALESCE(SUM(ii.qty),0) AS books_sold
                   FROM invoices i JOIN invoice_items ii ON ii.invoice_id = i.id
                  WHERE i.status IN ('paid','partial','unpaid')
                    AND {invoice_profile}
                  GROUP BY i.location_id
             ),
             taken_by_location AS (
                 SELECT location_id, COALESCE(SUM(qty),0) AS books_taken
                   FROM stock_movements
                  WHERE change_type IN ('TRANSFER_IN', 'TRANSFER_REVERSED_OUT')
                    AND {movement_profile}
                  GROUP BY location_id
             ),
             direct_metrics AS (
                 SELECT l.id AS location_id, s.skus, s.books_left, s.stock_value,
                        COALESCE(sold.books_sold,0) AS books_sold,
                        COALESCE(taken.books_taken,0) AS books_taken
                   FROM locations l
                   JOIN stock_by_location s ON s.location_id = l.id
                   LEFT JOIN sold_by_location sold ON sold.location_id = l.id
                   LEFT JOIN taken_by_location taken ON taken.location_id = l.id
             ),
             zone_metrics AS (
                 SELECT tree.root_id,
                        (SELECT COUNT(DISTINCT stock.book_id)
                           FROM zone_tree subtree
                           JOIN stock ON stock.location_id = subtree.id
                          WHERE subtree.root_id = tree.root_id AND stock.qty > 0
                            AND {zone_stock_profile}) AS skus,
                        SUM(metrics.books_left) AS books_left,
                        SUM(metrics.stock_value) AS stock_value,
                        SUM(metrics.books_sold) AS books_sold,
                        SUM(metrics.books_taken) AS books_taken
                   FROM zone_tree tree
                   JOIN direct_metrics metrics ON metrics.location_id = tree.id
                  GROUP BY tree.root_id
             )
             SELECT l.id AS location_id, l.code, l.name, l.type, l.parent_id,
                    parent.name AS parent_name,
                    CASE WHEN l.type = 'zone' THEN zones.skus ELSE direct.skus END AS skus,
                    CASE WHEN l.type = 'zone' THEN zones.books_taken ELSE direct.books_taken END AS books_taken,
                    CASE WHEN l.type = 'zone' THEN zones.books_sold ELSE direct.books_sold END AS books_sold,
                    CASE WHEN l.type = 'zone' THEN zones.books_left ELSE direct.books_left END AS books_left,
                    CASE WHEN l.type = 'zone' THEN zones.stock_value ELSE direct.stock_value END AS stock_value,
                    CASE WHEN l.type = 'zone' THEN zones.books_left ELSE direct.books_left END AS total_units,
                    direct.books_left AS direct_total_units,
                    direct.stock_value AS direct_stock_value
               FROM locations l
               LEFT JOIN locations parent ON parent.id = l.parent_id
               JOIN direct_metrics direct ON direct.location_id = l.id
               LEFT JOIN zone_metrics zones ON zones.root_id = l.id
              WHERE l.id IN ({})
              ORDER BY l.type, l.name""".format(
                  ",".join("?" * len(ids)),
                  stock_profile=profile_condition(db, "s.profile"),
                  invoice_profile=profile_condition(db, "i.profile"),
                  movement_profile=profile_condition(db, "stock_movements.profile"),
                  zone_stock_profile=profile_condition(db, "stock.profile"),
              )
    return [dict(r) for r in db.execute(sql, list(ids)).fetchall()]


@router.get("/api/reports/stock-summary/{location_id}/books")
def stock_summary_books(location_id: int, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "temple"))):
    ids = stock_location_ids(db, user)
    if location_id not in ids:
        raise HTTPException(403, "Forbidden")
    location = db.execute(
        "SELECT id, code, name, type FROM locations WHERE id = ?",
        (location_id,),
    ).fetchone()
    if not location:
        raise HTTPException(404, "Location not found")
    books = db.execute(
        f"""SELECT b.id AS book_id, b.title, b.barcode, b.isbn, b.price,
                  COALESCE(s.qty, 0) AS qty,
                  COALESCE(s.qty, 0) * b.price AS stock_value
           FROM books b
           LEFT JOIN stock s ON s.book_id = b.id AND s.location_id = ?
                            AND {profile_condition(db, 's.profile')}
           WHERE {profile_condition(db, 'b.profile')}
           ORDER BY b.title, b.barcode""",
        (location_id,),
    ).fetchall()
    return {
        "location": dict(location),
        "books": [dict(row) for row in books],
    }


@router.get("/api/reports/daily-zone-sales")
def daily_zone_sales(days: int = 14, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin"))):
    """Books sold per IST day, broken down by zone, with totals."""
    days = max(1, min(days, 366))
    ids = location_ids(db, user)
    placeholders = ",".join("?" * len(ids))
    zones = [
        dict(row) for row in db.execute(
            f"""SELECT id, code, name FROM locations
                WHERE type = 'zone' AND id IN ({placeholders})
                ORDER BY name""",
            list(ids),
        ).fetchall()
    ]
    if not zones:
        return {"days": days, "start": None, "zones": [], "rows": [], "totals": {}, "total": 0}

    zone_ids = [zone["id"] for zone in zones]
    zone_placeholders = ",".join("?" * len(zone_ids))
    today = now_ist().date()
    start = (today - timedelta(days=days - 1)).isoformat()
    rows = db.execute(
        f"""WITH RECURSIVE tree(root_id, id) AS (
                SELECT id, id FROM locations WHERE type = 'zone'
                UNION ALL
                SELECT t.root_id, c.id FROM locations c JOIN tree t ON c.parent_id = t.id
            )
            SELECT date(i.created_at, '+5 hours', '+30 minutes') AS day,
                   t.root_id AS zone_id,
                   COALESCE(SUM(ii.qty), 0) AS units,
                   COUNT(DISTINCT i.id) AS invoice_count
              FROM invoices i
              JOIN tree t ON t.id = i.location_id
              JOIN invoice_items ii ON ii.invoice_id = i.id
             WHERE i.status IN ('paid','partial','unpaid')
               AND {profile_condition(db, 'i.profile')}
               AND t.root_id IN ({zone_placeholders})
               AND date(i.created_at, '+5 hours', '+30 minutes') >= ?
             GROUP BY day, t.root_id
             ORDER BY day DESC, t.root_id""",
        zone_ids + [start],
    ).fetchall()

    by_day = {}
    zone_totals = {zone["id"]: 0 for zone in zones}
    for row in rows:
        entry = by_day.setdefault(row["day"], {
            "date": row["day"],
            "total": 0,
            "invoice_count": 0,
            "zones": {},
        })
        units = int(row["units"] or 0)
        entry["zones"][str(row["zone_id"])] = units
        entry["total"] += units
        entry["invoice_count"] += int(row["invoice_count"] or 0)
        zone_totals[row["zone_id"]] += units

    # Include quiet days too so the table is a true daily series.
    daily_rows = []
    for offset in range(days):
        day = (today - timedelta(days=offset)).isoformat()
        daily_rows.append(by_day.get(day) or {
            "date": day,
            "total": 0,
            "invoice_count": 0,
            "zones": {},
        })

    return {
        "days": days,
        "start": start,
        "zones": zones,
        "rows": daily_rows,
        "totals": {str(zone_id): units for zone_id, units in zone_totals.items()},
        "total": sum(zone_totals.values()),
    }


@router.get("/api/reports/zones")
def zone_overview(db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin"))):
    ids = location_ids(db, user)
    sql = """WITH RECURSIVE tree(root_id, id) AS (
                   SELECT id, id FROM locations WHERE type = 'zone'
                   UNION ALL
                   SELECT t.root_id, c.id FROM locations c JOIN tree t ON c.parent_id = t.id
               ),
               invoice_agg AS (
                   SELECT t.root_id,
                          COUNT(*) AS invoice_count,
                          COALESCE(SUM(i.total),0) AS revenue,
                          COALESCE(SUM((SELECT COALESCE(SUM(p.amount),0) FROM invoice_payments p
                                         WHERE p.invoice_id = i.id)),0) AS collected,
                          COALESCE(SUM(CASE WHEN i.payment_mode = 'cash' THEN i.total ELSE 0 END),0) AS cash_total,
                          COALESCE(SUM(CASE WHEN i.payment_mode = 'upi' AND i.razorpay_qr_code_id IS NULL THEN i.total ELSE 0 END),0) AS upi_total,
                          COALESCE(SUM(CASE WHEN i.razorpay_qr_code_id IS NOT NULL THEN i.total ELSE 0 END),0) AS razorpay_total,
                          COALESCE(SUM(CASE WHEN i.payment_mode = 'ledger' THEN i.total ELSE 0 END),0) AS ledger_total
                     FROM invoices i JOIN tree t ON t.id = i.location_id
                    WHERE i.status IN ('paid','partial','unpaid')
                      AND {invoice_profile}
                    GROUP BY t.root_id
               ),
               sold_agg AS (
                   SELECT t.root_id, COALESCE(SUM(ii.qty),0) AS books_sold
                     FROM invoices i
                     JOIN tree t ON t.id = i.location_id
                     JOIN invoice_items ii ON ii.invoice_id = i.id
                    WHERE i.status IN ('paid','partial','unpaid')
                      AND {sold_invoice_profile}
                    GROUP BY t.root_id
               ),
               stock_agg AS (
                   SELECT t.root_id,
                          COUNT(DISTINCT CASE WHEN s.qty > 0 THEN s.book_id END) AS stock_skus,
                          COALESCE(SUM(s.qty),0) AS stock_units,
                          COALESCE(SUM(s.qty * b.price),0) AS stock_value
                     FROM tree t
                     LEFT JOIN stock s ON s.location_id = t.id
                                      AND {stock_profile}
                     LEFT JOIN books b ON b.id = s.book_id
                    GROUP BY t.root_id
               ),
               taken_agg AS (
                   SELECT t.root_id,
                          COALESCE(SUM(m.qty),0) AS books_taken
                     FROM tree t
                     JOIN stock_movements m ON m.location_id = t.id
                    WHERE m.change_type IN ('TRANSFER_IN', 'TRANSFER_REVERSED_OUT')
                      AND {movement_profile}
                    GROUP BY t.root_id
               )
             SELECT l.id, l.code, l.name,
                    COALESCE(st.stock_skus,0) AS stock_skus,
                    COALESCE(st.stock_units,0) AS stock_units,
                    COALESCE(st.stock_value,0) AS stock_value,
                    (SELECT COUNT(*) FROM users u
                      WHERE u.zone_id = l.id AND u.is_active = 1
                        AND (u.role = 'distributor' OR (
                            u.role = 'zone_admin' AND EXISTS (
                                SELECT 1 FROM invoices ix
                                 WHERE (ix.distributor_id = u.id
                                        OR (ix.distributor_id IS NULL AND ix.cashier_id = u.id))
                                   AND ix.status IN ('paid','partial','unpaid')
                                   AND {cashier_invoice_profile}
                            )
                        ))) AS distributor_count,
                    COALESCE(ia.invoice_count,0) AS invoice_count,
                    COALESCE(ia.revenue,0) AS revenue,
                    COALESCE(ia.collected,0) AS collected,
                    COALESCE(ia.revenue,0) - COALESCE(ia.collected,0) AS outstanding,
                    COALESCE(ia.cash_total,0) AS cash_total,
                    COALESCE(ia.upi_total,0) AS upi_total,
                    COALESCE(ia.razorpay_total,0) AS razorpay_total,
                    COALESCE(ia.ledger_total,0) AS ledger_total,
                    COALESCE(ta.books_taken,0) AS books_taken,
                    COALESCE(sa.books_sold,0) AS books_sold
             FROM locations l
             LEFT JOIN invoice_agg ia ON ia.root_id = l.id
             LEFT JOIN stock_agg st ON st.root_id = l.id
             LEFT JOIN taken_agg ta ON ta.root_id = l.id
             LEFT JOIN sold_agg sa ON sa.root_id = l.id
             WHERE l.type = 'zone' AND l.id IN ({})
             ORDER BY l.name""".format(
                 ",".join("?" * len(ids)),
                 invoice_profile=profile_condition(db, "i.profile"),
                 sold_invoice_profile=profile_condition(db, "i.profile"),
                 stock_profile=profile_condition(db, "s.profile"),
                 movement_profile=profile_condition(db, "m.profile"),
                 cashier_invoice_profile=profile_condition(db, "ix.profile"),
             )
    rows = [dict(r) for r in db.execute(sql, list(ids)).fetchall()]
    for row in rows:
        row["pending_cash"] = _pending_cash_to_temple(db, row["id"])
        row["due_to_zone"] = _due_to_zone(db, row["id"])
    return rows


@router.get("/api/reports/godown-overview")
def godown_overview(db=Depends(get_db), user=Depends(require_roles("super_admin"))):
    """Direct warehouse totals, excluding all child zones and locations."""
    warehouse = db.execute(
        """SELECT id, code, name FROM locations
            WHERE type = 'warehouse' AND parent_id IS NULL
            ORDER BY id LIMIT 1"""
    ).fetchone()
    if not warehouse:
        return None

    location_id = warehouse["id"]
    stock = db.execute(
        f"""SELECT COALESCE(SUM(s.qty),0) AS stock_units,
                  COALESCE(SUM(s.qty * b.price),0) AS stock_value
             FROM stock s JOIN books b ON b.id = s.book_id
            WHERE s.location_id = ? AND {profile_condition(db, 's.profile')}""",
        (location_id,),
    ).fetchone()
    sales = db.execute(
        f"""SELECT COUNT(*) AS invoice_count,
                  COALESCE(SUM(i.total),0) AS revenue,
                  COALESCE(SUM((SELECT COALESCE(SUM(p.amount),0)
                                  FROM invoice_payments p WHERE p.invoice_id = i.id)),0) AS collected,
                  COALESCE(SUM(CASE WHEN i.payment_mode = 'cash' THEN i.total ELSE 0 END),0) AS cash_total,
                  COALESCE(SUM(CASE WHEN i.payment_mode = 'upi'
                                         AND i.razorpay_qr_code_id IS NULL
                                    THEN i.total ELSE 0 END),0) AS upi_total,
                  COALESCE(SUM(CASE WHEN i.razorpay_qr_code_id IS NOT NULL
                                    THEN i.total ELSE 0 END),0) AS razorpay_total,
                  COALESCE(SUM(CASE WHEN i.payment_mode = 'ledger' THEN i.total ELSE 0 END),0) AS ledger_total
             FROM invoices i
            WHERE i.location_id = ? AND i.status IN ('paid','partial','unpaid')
              AND {profile_condition(db, 'i.profile')}""",
        (location_id,),
    ).fetchone()
    books_sold = db.execute(
        f"""SELECT COALESCE(SUM(ii.qty),0) AS books_sold
             FROM invoices i JOIN invoice_items ii ON ii.invoice_id = i.id
            WHERE i.location_id = ? AND i.status IN ('paid','partial','unpaid')
              AND {profile_condition(db, 'i.profile')}""",
        (location_id,),
    ).fetchone()["books_sold"]

    result = {
        **dict(warehouse),
        "books_taken": None,
        "books_sold": int(books_sold or 0),
        "stock_units": int(stock["stock_units"] or 0),
        "stock_value": round(float(stock["stock_value"] or 0), 2),
        "pending_cash": 0,
    }
    for key, value in dict(sales).items():
        result[key] = round(float(value or 0), 2) if key != "invoice_count" else int(value or 0)
    result["outstanding"] = max(0, round(result["revenue"] - result["collected"], 2))
    return result


@router.get("/api/reports/zones/{zone_id}/books")
def zone_books_report(
    zone_id: int,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin", "zone_admin")),
):
    zone = db.execute(
        "SELECT id, type FROM locations WHERE id = ?", (zone_id,)
    ).fetchone()
    if not zone:
        raise HTTPException(404, "Zone not found")
    if zone["type"] != "zone":
        raise HTTPException(400, "Location is not a zone")
    if user["role"] != "super_admin" and user["zone_id"] != zone_id:
        raise HTTPException(403, "Forbidden")

    rows = db.execute(
        f"""WITH RECURSIVE tree(id) AS (
               SELECT ?
               UNION ALL
               SELECT l.id FROM locations l JOIN tree t ON l.parent_id = t.id
           ),
           taken AS (
               SELECT m.book_id, SUM(m.qty) AS qty
                 FROM stock_movements m JOIN tree t ON t.id = m.location_id
                WHERE m.change_type IN ('TRANSFER_IN', 'TRANSFER_REVERSED_OUT')
                  AND {profile_condition(db, 'm.profile')}
                GROUP BY m.book_id
           ),
           sold AS (
               SELECT ii.book_id, SUM(ii.qty) AS qty
                 FROM invoices i
                 JOIN tree t ON t.id = i.location_id
                 JOIN invoice_items ii ON ii.invoice_id = i.id
                WHERE i.status IN ('paid','partial','unpaid')
                  AND {profile_condition(db, 'i.profile')}
                GROUP BY ii.book_id
           ),
           remaining AS (
               SELECT s.book_id, SUM(s.qty) AS qty
                 FROM stock s JOIN tree t ON t.id = s.location_id
                WHERE {profile_condition(db, 's.profile')}
                GROUP BY s.book_id
           )
           SELECT b.id AS book_id, b.title, b.barcode,
                  COALESCE(taken.qty,0) AS books_taken,
                  COALESCE(sold.qty,0) AS books_sold,
                  COALESCE(remaining.qty,0) AS books_left
             FROM books b
             LEFT JOIN taken ON taken.book_id = b.id
             LEFT JOIN sold ON sold.book_id = b.id
             LEFT JOIN remaining ON remaining.book_id = b.id
            WHERE (COALESCE(taken.qty,0) != 0
               OR COALESCE(sold.qty,0) != 0
               OR COALESCE(remaining.qty,0) != 0)
              AND {profile_condition(db, 'b.profile')}
            ORDER BY b.title, b.barcode""",
        (zone_id,),
    ).fetchall()
    return [dict(row) for row in rows]


@router.get("/api/reports/zones/{zone_id}/invoices")
def zone_invoices(zone_id: int, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin"))):
    if not has_role(user, "super_admin") and user["zone_id"] != zone_id:
        raise HTTPException(403, "Forbidden")
    zone = db.execute("SELECT id FROM locations WHERE id = ? AND type = 'zone'", (zone_id,)).fetchone()
    if not zone:
        raise HTTPException(404, "Zone not found")
    ids = zone_location_ids(db, zone_id)
    sql = """SELECT i.id, i.invoice_number, i.created_at, i.customer_name, i.customer_phone,
                    CASE WHEN i.razorpay_qr_code_id IS NOT NULL THEN 'razorpay'
                         ELSE i.payment_mode END AS payment_mode,
                    i.payment_ref, i.status, i.total, i.distributor_id,
                    COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                               WHERE p.invoice_id = i.id),0) AS amount_paid,
                    {cash} AS cash_remittable,
                    {distributor_cash} AS distributor_cash,
                    l.name AS location_name,
                    u.name AS cashier_name, u.username AS cashier_username,
                    u.role AS cashier_role,
                    (SELECT COALESCE(SUM(ii.qty),0) FROM invoice_items ii WHERE ii.invoice_id = i.id) AS books_qty
             FROM invoices i
             JOIN locations l ON l.id = i.location_id
             LEFT JOIN users u ON u.id = i.cashier_id
             WHERE i.location_id IN ({placeholders}) AND {profile}
             ORDER BY i.id DESC""".format(
        cash=zone_cash_remittable_subquery(),
        distributor_cash=distributor_cash_subquery(),
        placeholders=",".join("?" * len(ids)),
        profile=profile_condition(db, "i.profile"),
    )
    rows = []
    for row in db.execute(sql, list(ids)).fetchall():
        data = dict(row)
        data["balance_due"] = max(
            0, round(float(data["total"] or 0) - float(data["amount_paid"] or 0), 2)
        )
        rows.append(data)
    return rows


@router.get("/api/reports/distributors")
def distributors_report(zone_id: int = None, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin"))):
    ids = location_ids(db, user)
    if zone_id is not None:
        if zone_id not in ids:
            raise HTTPException(403, "Forbidden")
    elif has_role(user, "zone_admin"):
        zone_id = user["zone_id"]

    # Every active zone leader is listed, because a leader often also distributes
    # books and should be trackable from day one. A bill credited to another
    # distributor keeps that attribution; bills rung by the leader themselves
    # count under them. An inactive leader only stays on the list with past bills.
    i_profile = profile_condition(db, "i.profile")
    ix_profile = profile_condition(db, "ix.profile")
    where = f"""(u.role = 'distributor' OR (
                    u.role = 'zone_admin' AND (
                        u.is_active = 1 OR EXISTS (
                            SELECT 1 FROM invoices ix
                             WHERE ix.distributor_id = u.id
                               AND ix.status IN {SETTLED_SQL}
                               AND {ix_profile}
                        )
                    )
                ))"""
    params = []
    if zone_id is not None:
        where += " AND u.zone_id = ?"
        params.append(zone_id)

    sql = f"""SELECT u.id, u.name, u.username, u.role, u.is_active, u.zone_id, u.created_at,
                     l.name AS zone_name,
                     (SELECT COUNT(*) FROM invoices i
                       WHERE COALESCE(i.distributor_id, i.cashier_id) = u.id
                         AND {i_profile}
                         AND i.status IN {SETTLED_SQL}) AS invoice_count,
                     (SELECT COALESCE(SUM(i.total),0) FROM invoices i
                       WHERE COALESCE(i.distributor_id, i.cashier_id) = u.id
                         AND {i_profile}
                         AND i.status IN {SETTLED_SQL}) AS revenue,
                     (SELECT COALESCE(SUM((SELECT COALESCE(SUM(p.amount),0) FROM invoice_payments p
                                            WHERE p.invoice_id = i.id)),0) FROM invoices i
                       WHERE COALESCE(i.distributor_id, i.cashier_id) = u.id
                         AND {i_profile}
                         AND i.status IN {SETTLED_SQL}) AS collected,
                     (SELECT COALESCE(SUM(i.total),0) FROM invoices i
                       WHERE COALESCE(i.distributor_id, i.cashier_id) = u.id
                         AND {i_profile}
                         AND i.payment_mode = 'cash' AND i.status IN {SETTLED_SQL}) AS cash_total,
                     (SELECT COALESCE(SUM(i.total),0) FROM invoices i
                       WHERE COALESCE(i.distributor_id, i.cashier_id) = u.id
                         AND {i_profile}
                         AND i.payment_mode = 'upi'
                         AND i.razorpay_qr_code_id IS NULL AND i.status IN {SETTLED_SQL}) AS upi_total,
                     (SELECT COALESCE(SUM(i.total),0) FROM invoices i
                       WHERE COALESCE(i.distributor_id, i.cashier_id) = u.id
                         AND {i_profile}
                         AND i.razorpay_qr_code_id IS NOT NULL
                         AND i.status IN {SETTLED_SQL}) AS razorpay_total,
                     (SELECT COALESCE(SUM(i.total),0) FROM invoices i
                       WHERE COALESCE(i.distributor_id, i.cashier_id) = u.id
                         AND {i_profile}
                         AND i.payment_mode = 'ledger' AND i.status IN {SETTLED_SQL}) AS ledger_total,
                     (SELECT COALESCE(SUM(ii.qty),0)
                        FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id
                       WHERE COALESCE(i.distributor_id, i.cashier_id) = u.id
                         AND {i_profile}
                         AND i.status IN {SETTLED_SQL}) AS books_sold,
                     (SELECT COALESCE(SUM({distributor_cash_subquery()}),0)
                        FROM invoices i
                       WHERE COALESCE(i.distributor_id, i.cashier_id) = u.id
                         AND {i_profile}
                         AND i.status IN {SETTLED_SQL}) AS due_to_zone,
                     (SELECT MAX(i.created_at) FROM invoices i
                       WHERE COALESCE(i.distributor_id, i.cashier_id) = u.id
                         AND {i_profile}
                         AND i.status IN {SETTLED_SQL}) AS last_sale
              FROM users u
              LEFT JOIN locations l ON l.id = u.zone_id
              WHERE {where}
              ORDER BY books_sold DESC, invoice_count DESC, u.name"""
    rows = []
    for row in db.execute(sql, params).fetchall():
        data = dict(row)
        data["outstanding"] = max(
            0, round(float(data["revenue"] or 0) - float(data["collected"] or 0), 2)
        )
        data["pending_to_temple"] = _pending_cash_to_temple(
            db, data["zone_id"], data["id"]
        )
        rows.append(data)
    return rows


def _distributor_payload(db, user_id):
    row = db.execute(
        """SELECT u.id, u.name, u.username, u.role, u.is_active, u.zone_id, u.created_at,
                  z.name AS zone_name
           FROM users u LEFT JOIN locations z ON z.id = u.zone_id
           WHERE u.id = ?""",
        (user_id,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "User not found")
    if row["role"] not in ("distributor", "zone_admin"):
        raise HTTPException(400, "Selected user is not a distributor or zone leader")

    # A bill credited to someone else keeps that attribution. Otherwise the
    # cashier who rang it owns it: a zone leader may also distribute books, so
    # their own bills count under them just like a distributor's.
    owner = "(distributor_id = ? OR (distributor_id IS NULL AND cashier_id = ?))"
    owner_i2 = "(i2.distributor_id = ? OR (i2.distributor_id IS NULL AND i2.cashier_id = ?))"
    owner_params = (user_id, user_id)
    summary_profile = profile_condition(db, "invoices.profile")
    list_profile = profile_condition(db, "i.profile")
    i2_profile = profile_condition(db, "i2.profile")

    summary = db.execute(
        f"""SELECT COUNT(*) AS invoice_count,
                  COALESCE(SUM(total),0) AS revenue,
                  COALESCE(SUM(subtotal),0) AS subtotal,
                  COALESCE(SUM(discount),0) AS discount,
                  COALESCE(SUM((SELECT COALESCE(SUM(p.amount),0) FROM invoice_payments p
                                 WHERE p.invoice_id = invoices.id)),0) AS collected,
                  COALESCE(SUM(CASE WHEN payment_mode = 'cash' THEN total ELSE 0 END),0) AS cash_total,
                  COALESCE(SUM(CASE WHEN payment_mode = 'upi' AND razorpay_qr_code_id IS NULL THEN total ELSE 0 END),0) AS upi_total,
                  COALESCE(SUM(CASE WHEN razorpay_qr_code_id IS NOT NULL THEN total ELSE 0 END),0) AS razorpay_total,
                  COALESCE(SUM(CASE WHEN payment_mode = 'ledger' THEN total ELSE 0 END),0) AS ledger_total,
                  COALESCE((SELECT SUM(ii.qty) FROM invoice_items ii
                              JOIN invoices i2 ON i2.id = ii.invoice_id
                             WHERE {owner_i2}
                               AND {i2_profile}
                               AND i2.status IN {SETTLED_SQL}),0) AS books_sold,
                  MAX(created_at) AS last_sale
           FROM invoices
           WHERE {owner}
             AND {summary_profile}
             AND status IN {SETTLED_SQL}""",
        owner_params + owner_params,
    ).fetchone()

    invoices = db.execute(
        f"""SELECT i.id, i.invoice_number, i.created_at, i.customer_name, i.customer_phone,
                  CASE WHEN i.razorpay_qr_code_id IS NOT NULL THEN 'razorpay'
                       ELSE i.payment_mode END AS payment_mode,
                  i.payment_ref, i.status, i.subtotal, i.discount, i.total,
                  COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                             WHERE p.invoice_id = i.id),0) AS amount_paid,
                  {zone_cash_remittable_subquery()} AS cash_remittable,
                  {distributor_cash_subquery()} AS distributor_cash,
                  l.name AS location_name,
                  (SELECT COUNT(*) FROM invoice_items ii WHERE ii.invoice_id = i.id) AS line_count,
                  (SELECT COALESCE(SUM(ii.qty),0) FROM invoice_items ii WHERE ii.invoice_id = i.id) AS books_qty
           FROM invoices i JOIN locations l ON l.id = i.location_id
           WHERE {owner}
             AND {list_profile}
           ORDER BY i.id DESC""",
        owner_params,
    ).fetchall()

    books = db.execute(
        f"""SELECT b.id AS book_id, b.title, b.barcode,
                  COALESCE(SUM(ii.qty),0) AS qty,
                  COALESCE(SUM(ii.line_total),0) AS revenue
           FROM invoice_items ii
           JOIN invoices i ON i.id = ii.invoice_id
           JOIN books b ON b.id = ii.book_id
           WHERE {owner}
             AND {list_profile}
             AND i.status IN {SETTLED_SQL}
           GROUP BY b.id ORDER BY revenue DESC""",
        owner_params,
    ).fetchall()

    summary_data = dict(summary)
    summary_data["outstanding"] = max(
        0,
        round(float(summary_data["revenue"] or 0) - float(summary_data["collected"] or 0), 2),
    )
    summary_data["pending_to_temple"] = _pending_cash_to_temple(
        db, row["zone_id"], user_id
    )
    summary_data["due_to_zone"] = round(
        sum(float(invoice["distributor_cash"] or 0) for invoice in invoices), 2
    )
    invoice_rows = []
    for invoice in invoices:
        data = dict(invoice)
        data["balance_due"] = max(
            0, round(float(data["total"] or 0) - float(data["amount_paid"] or 0), 2)
        )
        invoice_rows.append(data)

    return {
        "distributor": dict(row),
        "summary": summary_data,
        "invoices": invoice_rows,
        "books": [dict(r) for r in books],
    }


@router.get("/api/reports/distributors/{user_id}")
def distributor_details(user_id: int, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin"))):
    row = db.execute(
        "SELECT zone_id FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if not row:
        raise HTTPException(404, "User not found")
    if not has_role(user, "super_admin") and row["zone_id"] != user["zone_id"]:
        raise HTTPException(403, "Forbidden")
    return _distributor_payload(db, user_id)


@router.get("/api/reports/my-sales")
def my_sales(db=Depends(get_db), user=Depends(require_roles("distributor"))):
    """All-time sales and books sold for the signed-in distributor."""
    return _distributor_payload(db, user["id"])


@router.get("/api/reports/transfers")
def transfers_report(db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "temple"))):
    if user["role"] == "zone_admin":
        ids = zone_location_ids(db, user["zone_id"])
        scope_sql = "to_location_id IN ({})".format(",".join("?" * len(ids)))
        scope_params = list(ids)
    else:
        ids = location_ids(db, user)
        placeholders = ",".join("?" * len(ids))
        scope_sql = "(from_location_id IN ({}) OR to_location_id IN ({}))".format(placeholders, placeholders)
        scope_params = list(ids) + list(ids)
    sql = """SELECT status, COUNT(*) AS n
             FROM transfers
             WHERE {} AND {}
             GROUP BY status""".format(scope_sql, profile_condition(db, "transfers.profile"))
    return [dict(r) for r in db.execute(sql, scope_params).fetchall()]


@router.get("/api/reports/transfers/{status}/details")
def transfer_status_details(status: str, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "temple"))):
    if user["role"] == "zone_admin":
        ids = zone_location_ids(db, user["zone_id"])
        scope_sql = "t.to_location_id IN ({})".format(",".join("?" * len(ids)))
        scope_params = list(ids)
    else:
        ids = location_ids(db, user)
        placeholders = ",".join("?" * len(ids))
        scope_sql = "(t.from_location_id IN ({}) OR t.to_location_id IN ({}))".format(placeholders, placeholders)
        scope_params = list(ids) + list(ids)
    rows = db.execute(
        """SELECT t.id AS transfer_id, t.request_number, t.status, t.requested_at,
                  src.name AS from_location, dest.name AS to_location,
                  b.id AS book_id, b.title, b.barcode, ti.qty
           FROM transfers t
           JOIN locations src ON src.id = t.from_location_id
           JOIN locations dest ON dest.id = t.to_location_id
           LEFT JOIN transfer_items ti ON ti.transfer_id = t.id
           LEFT JOIN books b ON b.id = ti.book_id
           WHERE t.status = ? AND {}
             AND {}
           ORDER BY t.requested_at DESC, t.id DESC, b.title""".format(
               scope_sql, profile_condition(db, "t.profile")
           ),
        [status] + scope_params,
    ).fetchall()
    transfers_by_id = {}
    book_summary = {}
    total_units = 0
    for row in rows:
        transfer = transfers_by_id.setdefault(row["transfer_id"], {
            "transfer_id": row["transfer_id"],
            "request_number": row["request_number"],
            "requested_at": row["requested_at"],
            "from_location": row["from_location"],
            "to_location": row["to_location"],
            "items": [],
        })
        if row["book_id"] is None:
            continue
        item = {
            "book_id": row["book_id"],
            "title": row["title"],
            "barcode": row["barcode"],
            "qty": row["qty"],
        }
        transfer["items"].append(item)
        summary = book_summary.setdefault(row["book_id"], {
            "book_id": row["book_id"],
            "title": row["title"],
            "barcode": row["barcode"],
            "qty": 0,
            "transfer_count": 0,
            "_transfer_ids": set(),
        })
        summary["qty"] += row["qty"]
        summary["_transfer_ids"].add(row["transfer_id"])
        total_units += row["qty"]
    summary_rows = []
    for summary in book_summary.values():
        summary["transfer_count"] = len(summary.pop("_transfer_ids"))
        summary_rows.append(summary)
    summary_rows.sort(key=lambda item: item["title"].casefold())
    return {
        "status": status,
        "transfer_count": len(transfers_by_id),
        "total_units": total_units,
        "books": summary_rows,
        "transfers": list(transfers_by_id.values()),
    }


@router.get("/api/reports/returns")
def returns_report(db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "temple"))):
    ids = location_ids(db, user)
    sql = """SELECT r.status, COUNT(*) AS n, COALESCE(SUM(ri.qty),0) AS units
             FROM returns r
             LEFT JOIN return_items ri ON ri.return_id = r.id
             WHERE r.location_id IN ({}) AND {}
             GROUP BY r.status""".format(
        ",".join("?" * len(ids)), profile_condition(db, "r.profile")
    )
    return [dict(r) for r in db.execute(sql, list(ids)).fetchall()]


class AuditFilter(BaseModel):
    limit: int = 100


@router.get("/api/reports/dashboard")
def dashboard_report(days: int = 14, db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin", "temple"))):
    """Everything the dashboard shows, in one request.

    The six dashboard panels used to be six separate calls, each paying auth
    and connection setup. They read the same database in the same request now,
    with the same role checks as the individual endpoints.
    """
    days = max(1, min(int(days or 14), 90))
    data = {
        "stock": stock_summary(db=db, user=user),
        "sales": sales_report(db=db, user=user),
        "transfers": transfers_report(db=db, user=user),
        "zones": [],
        "daily_zones": None,
        "godown": None,
    }
    if has_role(user, "super_admin") or has_role(user, "zone_admin"):
        data["zones"] = zone_overview(db=db, user=user)
        data["daily_zones"] = daily_zone_sales(days=days, db=db, user=user)
    if has_role(user, "super_admin"):
        data["godown"] = godown_overview(db=db, user=user)
    return data


def _audit_scope(user):
    if has_role(user, "zone_admin"):
        return "(a.action = 'LOGIN' OR a.username = ? OR a.user_id = ?)", [user["username"], user["id"]]
    return None, []


def _audit_where(user, q=None, action=None, entity=None, username=None, frm=None, to=None):
    where = []
    params = []
    scope, scope_params = _audit_scope(user)
    if scope:
        where.append(scope)
        params.extend(scope_params)
    if q and q.strip():
        like = f"%{q.strip()}%"
        where.append("(a.username LIKE ? OR a.action LIKE ? OR a.entity LIKE ? OR a.details LIKE ?)")
        params.extend([like, like, like, like])
    if action:
        where.append("a.action = ?")
        params.append(action)
    if entity:
        where.append("a.entity = ?")
        params.append(entity)
    if username:
        where.append("a.username = ?")
        params.append(username)
    if frm:
        where.append("date(a.created_at, '+5 hours', '+30 minutes') >= date(?)")
        params.append(frm)
    if to:
        where.append("date(a.created_at, '+5 hours', '+30 minutes') <= date(?)")
        params.append(to)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    return clause, params


@router.get("/api/audit")
def audit_trail(limit: int = 100, offset: int = 0, q: str = None, action: str = None,
                entity: str = None, username: str = None, frm: str = None, to: str = None,
                db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin"))):
    clause, params = _audit_where(user, q, action, entity, username, frm, to)
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    sql = f"SELECT a.* FROM audit_logs a{clause} ORDER BY a.id DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    return [dict(r) for r in db.execute(sql, params).fetchall()]


@router.get("/api/audit/options")
def audit_options(db=Depends(get_db), user=Depends(require_roles("super_admin", "zone_admin"))):
    clause, params = _audit_scope(user)
    where = f" WHERE {clause}" if clause else ""
    actions = [
        dict(r) for r in db.execute(
            f"SELECT a.action, COUNT(*) AS n FROM audit_logs a{where} GROUP BY a.action ORDER BY a.action",
            params,
        ).fetchall()
    ]
    users = [
        dict(r) for r in db.execute(
            f"SELECT a.username, COUNT(*) AS n FROM audit_logs a{where}"
            f"{' AND' if where else ' WHERE'} a.username IS NOT NULL AND a.username != '' "
            "GROUP BY a.username ORDER BY a.username",
            params,
        ).fetchall()
    ]
    return {"actions": actions, "users": users}
