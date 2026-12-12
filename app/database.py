import secrets
import sqlite3
from datetime import datetime

from .config import DB_PATH
from .services.profile import PROFILES, PROFILE_TABLES

# Bump this whenever a migration rewrites existing data. A database that is
# older than this version is backed up before the migration runs.
SCHEMA_VERSION = 8
BACKUP_KEEP = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('warehouse','zone','store')),
    parent_id INTEGER REFERENCES locations(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('super_admin','zone_admin','distributor','temple')),
    zone_id INTEGER REFERENCES locations(id),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    isbn TEXT,
    barcode TEXT NOT NULL,
    language TEXT,
    publication TEXT,
    price NUMERIC NOT NULL DEFAULT 0,
    cost_price NUMERIC NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    profile TEXT NOT NULL DEFAULT 'marathon',
    UNIQUE (profile, barcode)
);

CREATE TABLE IF NOT EXISTS stock (
    book_id INTEGER NOT NULL REFERENCES books(id),
    location_id INTEGER NOT NULL REFERENCES locations(id),
    qty INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    profile TEXT NOT NULL DEFAULT 'marathon',
    PRIMARY KEY (book_id, location_id)
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id),
    location_id INTEGER NOT NULL REFERENCES locations(id),
    qty INTEGER NOT NULL,
    change_type TEXT NOT NULL,
    ref_type TEXT,
    ref_id INTEGER,
    user_id INTEGER REFERENCES users(id),
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_number TEXT NOT NULL UNIQUE,
    from_location_id INTEGER NOT NULL REFERENCES locations(id),
    to_location_id INTEGER NOT NULL REFERENCES locations(id),
    status TEXT NOT NULL DEFAULT 'requested',
    requested_by INTEGER REFERENCES users(id),
    approved_by INTEGER REFERENCES users(id),
    dispatched_by INTEGER REFERENCES users(id),
    received_by INTEGER REFERENCES users(id),
    note TEXT,
    requested_at TEXT NOT NULL DEFAULT (datetime('now')),
    approved_at TEXT,
    dispatched_at TEXT,
    received_at TEXT,
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS transfer_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transfer_id INTEGER NOT NULL REFERENCES transfers(id),
    book_id INTEGER NOT NULL REFERENCES books(id),
    qty INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS returns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    return_number TEXT NOT NULL UNIQUE,
    location_id INTEGER NOT NULL REFERENCES locations(id),
    credit_location_id INTEGER REFERENCES locations(id),
    exchange_location_id INTEGER REFERENCES locations(id),
    reason TEXT,
    status TEXT NOT NULL DEFAULT 'recorded',
    created_by INTEGER REFERENCES users(id),
    processed_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    processed_at TEXT,
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS return_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    return_id INTEGER NOT NULL REFERENCES returns(id),
    book_id INTEGER NOT NULL REFERENCES books(id),
    qty INTEGER NOT NULL,
    direction TEXT NOT NULL DEFAULT 'out'
);

CREATE INDEX IF NOT EXISTS idx_return_items_return ON return_items(return_id);

CREATE TABLE IF NOT EXISTS damaged (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    location_id INTEGER NOT NULL REFERENCES locations(id),
    book_id INTEGER NOT NULL REFERENCES books(id),
    qty INTEGER NOT NULL,
    reason_code TEXT NOT NULL,
    note TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS stock_counts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    location_id INTEGER NOT NULL REFERENCES locations(id),
    status TEXT NOT NULL DEFAULT 'open',
    counted_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    completed_at TEXT,
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS stock_count_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    count_id INTEGER NOT NULL REFERENCES stock_counts(id),
    book_id INTEGER NOT NULL REFERENCES books(id),
    counted_qty INTEGER,
    system_qty INTEGER,
    variance INTEGER,
    UNIQUE (count_id, book_id)
);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT NOT NULL UNIQUE,
    share_token TEXT,
    location_id INTEGER NOT NULL REFERENCES locations(id),
    customer_name TEXT,
    customer_phone TEXT,
    customer_email TEXT,
    payment_mode TEXT NOT NULL CHECK (payment_mode IN ('cash','upi','card','ledger')),
    payment_ref TEXT,
    status TEXT NOT NULL DEFAULT 'paid',
    razorpay_qr_code_id TEXT,
    razorpay_qr_image_url TEXT,
    razorpay_payment_id TEXT,
    subtotal NUMERIC NOT NULL DEFAULT 0,
    discount NUMERIC NOT NULL DEFAULT 0,
    total NUMERIC NOT NULL DEFAULT 0,
    latitude NUMERIC,
    longitude NUMERIC,
    area_name TEXT,
    cashier_id INTEGER REFERENCES users(id),
    distributor_id INTEGER REFERENCES users(id),
    client_request_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS invoice_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
    book_id INTEGER NOT NULL REFERENCES books(id),
    qty INTEGER NOT NULL,
    unit_price NUMERIC NOT NULL,
    unit_cost NUMERIC NOT NULL DEFAULT 0,
    line_total NUMERIC NOT NULL
);

CREATE TABLE IF NOT EXISTS invoice_sequences (
    user_id INTEGER PRIMARY KEY,
    next_number INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS payment_sequences (
    user_id INTEGER PRIMARY KEY,
    next_number INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS cash_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_number TEXT NOT NULL UNIQUE,
    zone_id INTEGER NOT NULL REFERENCES locations(id),
    submitted_by INTEGER NOT NULL REFERENCES users(id),
    recorded_by INTEGER NOT NULL REFERENCES users(id),
    amount NUMERIC NOT NULL DEFAULT 0,
    invoice_count INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    status TEXT NOT NULL DEFAULT 'confirmed',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS invoice_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
    amount NUMERIC NOT NULL,
    method TEXT NOT NULL,
    reference TEXT,
    received_by INTEGER REFERENCES users(id),
    received_at TEXT NOT NULL DEFAULT (datetime('now')),
    cash_submission_id INTEGER REFERENCES cash_submissions(id),
    note TEXT,
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS distributor_cash_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
    amount NUMERIC NOT NULL CHECK (amount > 0),
    received_by INTEGER NOT NULL REFERENCES users(id),
    received_at TEXT NOT NULL DEFAULT (datetime('now')),
    note TEXT,
    recorded_by INTEGER NOT NULL REFERENCES users(id),
    receipt_number TEXT,
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE INDEX IF NOT EXISTS idx_distributor_cash_receipts_invoice
    ON distributor_cash_receipts(invoice_id);

CREATE TABLE IF NOT EXISTS distributor_cash_sequences (
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    next_number INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS cash_submission_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL REFERENCES cash_submissions(id),
    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
    invoice_number TEXT NOT NULL,
    amount NUMERIC NOT NULL
);

CREATE TABLE IF NOT EXISTS bank_opening_balance (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    amount NUMERIC NOT NULL CHECK (amount >= 0),
    recorded_by INTEGER NOT NULL REFERENCES users(id),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS bank_cash_deposits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bank_receipt_number TEXT NOT NULL UNIQUE,
    deposited_by TEXT NOT NULL,
    deposited_at TEXT NOT NULL,
    amount NUMERIC NOT NULL CHECK (amount > 0),
    direct_amount NUMERIC NOT NULL DEFAULT 0,
    recorded_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS bank_cash_deposit_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deposit_id INTEGER NOT NULL REFERENCES bank_cash_deposits(id),
    cash_submission_id INTEGER NOT NULL REFERENCES cash_submissions(id),
    amount NUMERIC NOT NULL CHECK (amount > 0)
);

CREATE TABLE IF NOT EXISTS bank_upi_settlements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reference TEXT NOT NULL UNIQUE,
    settled_at TEXT NOT NULL,
    amount NUMERIC NOT NULL CHECK (amount > 0),
    note TEXT,
    recorded_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bill_number TEXT,
    supplier TEXT NOT NULL,
    location_id INTEGER NOT NULL REFERENCES locations(id),
    purchase_date TEXT NOT NULL,
    subtotal NUMERIC NOT NULL DEFAULT 0,
    freight NUMERIC NOT NULL DEFAULT 0,
    discount NUMERIC NOT NULL DEFAULT 0,
    total NUMERIC NOT NULL DEFAULT 0,
    amount_paid NUMERIC NOT NULL DEFAULT 0,
    payment_mode TEXT NOT NULL DEFAULT 'credit',
    note TEXT,
    created_by INTEGER REFERENCES users(id),
    client_request_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS purchase_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_id INTEGER NOT NULL REFERENCES purchases(id),
    book_id INTEGER NOT NULL REFERENCES books(id),
    qty INTEGER NOT NULL,
    unit_cost NUMERIC NOT NULL,
    landed_unit_cost NUMERIC NOT NULL DEFAULT 0,
    line_total NUMERIC NOT NULL
);

CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    expense_date TEXT NOT NULL,
    category TEXT NOT NULL,
    amount NUMERIC NOT NULL,
    location_id INTEGER REFERENCES locations(id),
    vendor TEXT,
    note TEXT,
    created_by INTEGER REFERENCES users(id),
    client_request_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    profile TEXT NOT NULL DEFAULT 'marathon'
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id),
    username TEXT,
    action TEXT NOT NULL,
    entity TEXT,
    entity_id INTEGER,
    details TEXT,
    ip TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS razorpay_webhook_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    received_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()


def _migrate_users_zone_only(conn):
    """Give every user a zone and retire users.location_id.

    A temple user used to point at a single store or the warehouse. Zones are
    the unit of stock scoping for every other role, so the old location is
    translated to the zone that contains it before the column is removed.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    if "location_id" not in columns:
        return
    conn.execute(
        """
        UPDATE users SET zone_id = COALESCE(
            zone_id,
            (SELECT CASE WHEN l.type = 'zone' THEN l.id ELSE l.parent_id END
               FROM locations l WHERE l.id = users.location_id),
            (SELECT id FROM locations WHERE code = 'TZ'),
            (SELECT z.id FROM locations z
              WHERE z.type = 'zone' AND z.parent_id = users.location_id
              ORDER BY z.id LIMIT 1)
        )
        WHERE location_id IS NOT NULL
        """
    )
    conn.execute("UPDATE users SET location_id = NULL")
    conn.execute(
        "UPDATE locations SET name = 'templeZone' WHERE code = 'TZ' AND name = 'Temple Zone'"
    )
    try:
        conn.execute("ALTER TABLE users DROP COLUMN location_id")
    except sqlite3.OperationalError:
        # Older SQLite cannot drop a column; leaving it unused is harmless.
        pass


def _migrate_razorpay(conn):
    columns = {row[1] for row in conn.execute("PRAGMA table_info(invoices)")}
    for column in ("razorpay_qr_code_id", "razorpay_qr_image_url", "razorpay_payment_id"):
        if column not in columns:
            conn.execute(f"ALTER TABLE invoices ADD COLUMN {column} TEXT")
    conn.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_invoices_razorpay_qr_code_id
           ON invoices(razorpay_qr_code_id)"""
    )


def _migrate_invoice_share_tokens(conn):
    """Give every invoice an unguessable token for its public share link."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(invoices)")}
    if "share_token" not in columns:
        conn.execute("ALTER TABLE invoices ADD COLUMN share_token TEXT")
    missing = conn.execute(
        "SELECT id FROM invoices WHERE share_token IS NULL OR share_token = ''"
    ).fetchall()
    for row in missing:
        conn.execute(
            "UPDATE invoices SET share_token = ? WHERE id = ?",
            (secrets.token_urlsafe(24), row[0]),
        )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_invoices_share_token ON invoices(share_token)"
    )


def _migrate_invoice_distributor(conn):
    columns = {row[1] for row in conn.execute("PRAGMA table_info(invoices)")}
    if "distributor_id" not in columns:
        conn.execute("ALTER TABLE invoices ADD COLUMN distributor_id INTEGER REFERENCES users(id)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_invoices_distributor_id ON invoices(distributor_id)"
    )


def _migrate_invoice_location(conn):
    columns = {row[1] for row in conn.execute("PRAGMA table_info(invoices)")}
    for column, definition in (
        ("latitude", "NUMERIC"),
        ("longitude", "NUMERIC"),
        ("area_name", "TEXT"),
    ):
        if column not in columns:
            conn.execute(f"ALTER TABLE invoices ADD COLUMN {column} {definition}")


def _migrate_cost_tracking(conn):
    """Add landed cost to the catalogue and a cost snapshot to every sale line.

    The snapshot is what makes profit history stable: changing a book's cost
    price later must not rewrite last month's gross profit. Old sale lines keep
    a zero snapshot and the report falls back to the current book cost.
    """
    book_columns = {row[1] for row in conn.execute("PRAGMA table_info(books)")}
    if "cost_price" not in book_columns:
        conn.execute("ALTER TABLE books ADD COLUMN cost_price NUMERIC NOT NULL DEFAULT 0")
    item_columns = {row[1] for row in conn.execute("PRAGMA table_info(invoice_items)")}
    if "unit_cost" not in item_columns:
        conn.execute("ALTER TABLE invoice_items ADD COLUMN unit_cost NUMERIC NOT NULL DEFAULT 0")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_purchases_location_date ON purchases(location_id, purchase_date)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_purchase_items_book ON purchase_items(book_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_expenses_location_date ON expenses(location_id, expense_date)"
    )


def _migrate_client_request_ids(conn):
    """Remember which browser request created a bill, so a retry is a no-op.

    A double click, an impatient retry or a dropped response used to create a
    second bill. The browser now sends one id per attempt; the unique index
    makes the database keep only the first one.
    """
    for table in ("invoices", "purchases", "expenses"):
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if "client_request_id" not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN client_request_id TEXT")
        conn.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS idx_{table}_client_request "
            f"ON {table}(client_request_id)"
        )


def _migrate_invoice_payments(conn):
    """Add the payment ledger and give every historically paid invoice its entry.

    Before this ledger an invoice was simply ``paid``; without a backfilled
    payment row every old bill would suddenly look like it still owes money.
    """
    conn.execute(
        """CREATE TABLE IF NOT EXISTS invoice_payments (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               invoice_id INTEGER NOT NULL REFERENCES invoices(id),
               amount NUMERIC NOT NULL,
               method TEXT NOT NULL,
               reference TEXT,
               received_by INTEGER REFERENCES users(id),
               received_at TEXT NOT NULL DEFAULT (datetime('now')),
               cash_submission_id INTEGER REFERENCES cash_submissions(id),
               note TEXT
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_invoice_payments_invoice ON invoice_payments(invoice_id)"
    )
    conn.execute(
        """INSERT INTO invoice_payments
               (invoice_id, amount, method, reference, received_by, received_at, note)
           SELECT i.id, i.total,
                  CASE WHEN i.razorpay_qr_code_id IS NOT NULL THEN 'upi'
                       ELSE i.payment_mode END,
                  i.payment_ref, i.cashier_id, i.created_at,
                  'Backfilled from an existing paid invoice'
             FROM invoices i
            WHERE i.status = 'paid' AND i.total > 0
              AND NOT EXISTS (SELECT 1 FROM invoice_payments p WHERE p.invoice_id = i.id)"""
    )


def _migrate_distributor_online_bills(conn):
    """Settle distributor bills whose customer paid online.

    Only cash collected by the distributor is due to the zone. A UPI or card
    payment reaches the temple directly, so those older bills must stop being
    reported as due to the zone and as customer dues.
    """
    conn.execute(
        """INSERT INTO invoice_payments
               (invoice_id, amount, method, reference, received_by, received_at, note)
           SELECT i.id, i.total,
                  CASE WHEN i.razorpay_qr_code_id IS NOT NULL THEN 'upi'
                       ELSE i.payment_mode END,
                  i.payment_ref, i.cashier_id, i.created_at,
                  'Settled at billing by online payment'
             FROM invoices i
            WHERE i.distributor_id IS NOT NULL
              AND i.status = 'unpaid'
              AND i.total > 0
              AND COALESCE(i.payment_mode, '') IN ('upi', 'card')
              AND NOT EXISTS (SELECT 1 FROM invoice_payments p WHERE p.invoice_id = i.id)"""
    )
    conn.execute(
        """UPDATE invoices
              SET status = 'paid'
            WHERE distributor_id IS NOT NULL
              AND status = 'unpaid'
              AND total > 0
              AND COALESCE(payment_mode, '') IN ('upi', 'card')
              AND (SELECT COALESCE(SUM(p.amount),0) FROM invoice_payments p
                    WHERE p.invoice_id = invoices.id) >= total - 0.009"""
    )


def _migrate_distributor_cash_bills(conn):
    """Record the customer's cash on older distributor bills.

    A cash bill is rung after the customer pays. Older bills left the money
    unrecorded when the zone did not take it at billing, so the customer looked
    like they still owed it and the bill only offered Receive payment. Record
    the missing amount as cash held by the distributor, so those bills are paid
    and their cash shows as Due to zone until the zone receives it.
    """
    rows = conn.execute(
        """SELECT i.id, i.total, i.distributor_id, i.cashier_id,
                  COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                             WHERE p.invoice_id = i.id),0) AS paid
             FROM invoices i
            WHERE i.distributor_id IS NOT NULL
              AND i.razorpay_qr_code_id IS NULL
              AND COALESCE(i.payment_mode, '') = 'cash'
              AND i.status IN ('paid', 'partial', 'unpaid')
              AND i.total > 0"""
    ).fetchall()
    for invoice_id, total, distributor_id, cashier_id, paid in rows:
        missing = round(float(total or 0) - float(paid or 0), 2)
        if missing <= 0.009:
            continue
        # Whatever the zone or temple did not take at billing is still with the
        # distributor who collected it from the customer.
        receiver = distributor_id or cashier_id
        if receiver is None:
            continue
        conn.execute(
            """INSERT INTO invoice_payments
                   (invoice_id, amount, method, received_by, note)
               VALUES (?,?,?,?,?)""",
            (invoice_id, missing, "cash", receiver, "Cash held by the distributor"),
        )
        conn.execute("UPDATE invoices SET status = 'paid' WHERE id = ?", (invoice_id,))


def _migrate_distributor_cash_receipt_numbers(conn):
    """Give cash received from a distributor a traceable receipt number."""
    columns = [
        row[1]
        for row in conn.execute("PRAGMA table_info(distributor_cash_receipts)")
    ]
    if "receipt_number" not in columns:
        conn.execute(
            "ALTER TABLE distributor_cash_receipts ADD COLUMN receipt_number TEXT"
        )
    conn.execute(
        """CREATE INDEX IF NOT EXISTS idx_distributor_cash_receipts_number
               ON distributor_cash_receipts(receipt_number)"""
    )


def _migrate_return_exchange(conn):
    """Let a return carry books the zone takes in exchange.

    A zone that hands back unsold titles often wants different titles at the
    same time. The return keeps its own lines (direction 'out') and gains the
    replacement lines ('in'), with the location those come from recorded on the
    return itself. Existing returns are all plain returns, so the defaults keep
    their numbers and units unchanged.
    """
    return_columns = {row[1] for row in conn.execute("PRAGMA table_info(returns)")}
    if "exchange_location_id" not in return_columns:
        conn.execute(
            "ALTER TABLE returns ADD COLUMN exchange_location_id INTEGER REFERENCES locations(id)"
        )
    item_columns = {row[1] for row in conn.execute("PRAGMA table_info(return_items)")}
    if "direction" not in item_columns:
        conn.execute(
            "ALTER TABLE return_items ADD COLUMN direction TEXT NOT NULL DEFAULT 'out'"
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_return_items_return ON return_items(return_id)"
    )


def _migrate_report_indexes(conn):
    """Index the columns every report and invoice list filters or joins on.

    SQLite only had the primary keys and a few single-column indexes, so
    filtering invoices by location and status or joining invoice items by
    invoice scanned whole tables. These are additive and safe to rerun.
    """
    for statement in (
        "CREATE INDEX IF NOT EXISTS idx_invoices_location_status "
        "ON invoices(location_id, status)",
        "CREATE INDEX IF NOT EXISTS idx_invoices_profile_status_created "
        "ON invoices(profile, status, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_invoices_cashier "
        "ON invoices(cashier_id)",
        "CREATE INDEX IF NOT EXISTS idx_invoice_items_invoice "
        "ON invoice_items(invoice_id)",
        "CREATE INDEX IF NOT EXISTS idx_invoice_items_book "
        "ON invoice_items(book_id)",
        "CREATE INDEX IF NOT EXISTS idx_cash_submission_items_invoice "
        "ON cash_submission_items(invoice_id)",
        "CREATE INDEX IF NOT EXISTS idx_stock_location "
        "ON stock(location_id)",
        "CREATE INDEX IF NOT EXISTS idx_stock_movements_location "
        "ON stock_movements(location_id, change_type)",
        "CREATE INDEX IF NOT EXISTS idx_transfer_items_transfer "
        "ON transfer_items(transfer_id)",
        "CREATE INDEX IF NOT EXISTS idx_purchase_items_purchase "
        "ON purchase_items(purchase_id)",
        "CREATE INDEX IF NOT EXISTS idx_bank_deposit_items_deposit "
        "ON bank_cash_deposit_items(deposit_id)",
        "CREATE INDEX IF NOT EXISTS idx_audit_logs_created "
        "ON audit_logs(created_at)",
    ):
        conn.execute(statement)


def _has_unique_column_index(conn, table: str, column: str) -> bool:
    for index in conn.execute(f"PRAGMA index_list({table})").fetchall():
        # PRAGMA index_list: seq, name, unique, origin, partial
        if not index[2]:
            continue
        columns = [
            row[2]
            for row in conn.execute(f"PRAGMA index_info('{index[1]}')").fetchall()
        ]
        if columns == [column]:
            return True
    return False


def _has_unique_invoice_index(conn) -> bool:
    return _has_unique_column_index(conn, "cash_submission_items", "invoice_id")


def _migrate_cash_submission_items(conn):
    """Allow one invoice to be handed over in several partial remittances."""
    if not _has_unique_invoice_index(conn):
        return
    conn.execute("ALTER TABLE cash_submission_items RENAME TO cash_submission_items_legacy")
    conn.execute(
        """CREATE TABLE cash_submission_items (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               submission_id INTEGER NOT NULL REFERENCES cash_submissions(id),
               invoice_id INTEGER NOT NULL REFERENCES invoices(id),
               invoice_number TEXT NOT NULL,
               amount NUMERIC NOT NULL
           )"""
    )
    conn.execute(
        """INSERT INTO cash_submission_items
               (id, submission_id, invoice_id, invoice_number, amount)
           SELECT id, submission_id, invoice_id, invoice_number, amount
             FROM cash_submission_items_legacy"""
    )
    conn.execute("DROP TABLE cash_submission_items_legacy")


def _migrate_bank_deposit_items(conn):
    """Allow a Payment In receipt to be banked in several partial deposits."""
    if not _has_unique_column_index(conn, "bank_cash_deposit_items", "cash_submission_id"):
        return
    conn.execute(
        "ALTER TABLE bank_cash_deposit_items RENAME TO bank_cash_deposit_items_legacy"
    )
    conn.execute(
        """CREATE TABLE bank_cash_deposit_items (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               deposit_id INTEGER NOT NULL REFERENCES bank_cash_deposits(id),
               cash_submission_id INTEGER NOT NULL REFERENCES cash_submissions(id),
               amount NUMERIC NOT NULL CHECK (amount > 0)
           )"""
    )
    conn.execute(
        """INSERT INTO bank_cash_deposit_items
               (id, deposit_id, cash_submission_id, amount)
           SELECT id, deposit_id, cash_submission_id, amount
             FROM bank_cash_deposit_items_legacy"""
    )
    conn.execute("DROP TABLE bank_cash_deposit_items_legacy")


def _migrate_bank_direct_amount(conn):
    """Track how much of a bank deposit is cash the temple took directly."""
    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(bank_cash_deposits)")
    }
    if "direct_amount" not in columns:
        conn.execute(
            "ALTER TABLE bank_cash_deposits ADD COLUMN direct_amount NUMERIC NOT NULL DEFAULT 0"
        )



def _migrate_transfer_numbers(conn):
    """Use short, human-friendly request numbers such as TRF-0001."""
    for row in conn.execute("SELECT id, request_number FROM transfers").fetchall():
        short = f"TRF-{row[0]:04d}"
        if row[1] != short:
            conn.execute(
                "UPDATE transfers SET request_number = ? WHERE id = ?", (short, row[0])
            )


# Rows that belong to another row inherit that parent's profile instead of the
# profile that happens to be active when the row is written.
PROFILE_PARENTS = {
    "invoice_payments": ("invoices", "invoice_id"),
    "distributor_cash_receipts": ("invoices", "invoice_id"),
    "stock": ("books", "book_id"),
    "stock_movements": ("books", "book_id"),
}


def _drop_profile_triggers(conn):
    for table in PROFILE_TABLES:
        conn.execute(f"DROP TRIGGER IF EXISTS trg_{table}_profile")


def _create_profile_trigger(conn, table):
    """Stamp each new row with the profile of its parent or the active profile.

    Payments follow their invoice instead of the active profile, so settling an
    older bill never moves its money into the profile that happens to be
    switched on at webhook time.
    """
    parent = PROFILE_PARENTS.get(table)
    if parent:
        parent_table, foreign_key = parent
        source = (
            f"(SELECT p.profile FROM {parent_table} p WHERE p.id = NEW.{foreign_key})"
        )
    else:
        source = "NULL"
    allowed = ", ".join(f"'{key}'" for key in PROFILES)
    target = (
        "WHERE book_id = NEW.book_id AND location_id = NEW.location_id"
        if table == "stock"
        else "WHERE id = NEW.id"
    )
    conn.execute(f"DROP TRIGGER IF EXISTS trg_{table}_profile")
    conn.execute(
        f"""CREATE TRIGGER trg_{table}_profile
            AFTER INSERT ON {table}
            FOR EACH ROW
            BEGIN
                UPDATE {table}
                   SET profile = COALESCE(
                       {source},
                       (SELECT CASE WHEN value IN ({allowed}) THEN value END
                          FROM app_settings WHERE key = 'active_profile'),
                       'marathon')
                 {target};
            END"""
    )


def _books_barcode_unique_is_global(conn) -> bool:
    """True when the catalogue still enforces one barcode across all profiles."""
    for index in conn.execute("PRAGMA index_list(books)").fetchall():
        if not index[2]:
            continue
        columns = [
            row[2]
            for row in conn.execute(f"PRAGMA index_info('{index[1]}')").fetchall()
        ]
        if columns == ["barcode"]:
            return True
    return False


def _migrate_book_profiles(conn):
    """Give each profile its own catalogue, so the same barcode can appear twice.

    SQLite cannot relax the old UNIQUE(barcode) constraint in place, so the
    catalogue is rebuilt and copied. Ids and child references are kept, which
    leaves stock, bills and purchase lines pointing at the same books.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(books)")}
    if not columns:
        return
    if "profile" in columns and not _books_barcode_unique_is_global(conn):
        return

    profile_expression = (
        "COALESCE(profile, 'marathon')" if "profile" in columns else "'marathon'"
    )
    _drop_profile_triggers(conn)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("DROP TABLE IF EXISTS books_new")
    conn.execute(
        """CREATE TABLE books_new (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               title TEXT NOT NULL,
               isbn TEXT,
               barcode TEXT NOT NULL,
               language TEXT,
               publication TEXT,
               price NUMERIC NOT NULL DEFAULT 0,
               cost_price NUMERIC NOT NULL DEFAULT 0,
               created_at TEXT NOT NULL DEFAULT (datetime('now')),
               profile TEXT NOT NULL DEFAULT 'marathon',
               UNIQUE (profile, barcode)
           )"""
    )
    conn.execute(
        f"""INSERT INTO books_new
                (id, title, isbn, barcode, language, publication, price,
                 cost_price, created_at, profile)
            SELECT id, title, isbn, barcode, language, publication, price,
                   cost_price, created_at, {profile_expression}
              FROM books"""
    )
    conn.execute("DROP TABLE books")
    conn.execute("ALTER TABLE books_new RENAME TO books")


def _migrate_profile_scoping(conn):
    """Prepare the data model for a second app profile.

    Each profile gets its own catalogue, stock and transactional records.
    Existing rows all belong to the Marathon profile; new rows are stamped
    automatically by triggers, either with the active profile or with the
    profile of their parent row.
    """
    conn.execute(
        """CREATE TABLE IF NOT EXISTS app_settings (
               key TEXT PRIMARY KEY,
               value TEXT NOT NULL,
               updated_at TEXT NOT NULL DEFAULT (datetime('now'))
           )"""
    )
    for table in PROFILE_TABLES:
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if not columns:
            continue
        if "profile" not in columns:
            conn.execute(
                f"ALTER TABLE {table} ADD COLUMN profile TEXT NOT NULL DEFAULT 'marathon'"
            )
        conn.execute(
            f"CREATE INDEX IF NOT EXISTS idx_{table}_profile ON {table}(profile)"
        )
        # The catalogue is the one table whose profile is written explicitly:
        # its UNIQUE(profile, barcode) index is checked before an AFTER INSERT
        # trigger runs, so a trigger would move the row to another profile too
        # late to be safe. Every book insert sets the profile itself.
        if table != "books":
            _create_profile_trigger(conn, table)


def _prune_backups(directory, keep=BACKUP_KEEP):
    backups = sorted(directory.glob("inventory-*.db"), key=lambda path: path.name)
    for old in backups[:-keep]:
        try:
            old.unlink()
        except OSError:
            pass


def _backup_before_migration(conn):
    """Snapshot the whole database before a schema upgrade changes it.

    Uses SQLite's online backup API, so the copy is consistent even with the
    WAL file in use. Copies are kept in ``data/backups``; the most recent
    ``BACKUP_KEEP`` are retained so a failed upgrade can always be undone.
    """
    directory = DB_PATH.parent / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = directory / f"inventory-{stamp}.db"
    suffix = 1
    while target.exists():
        target = directory / f"inventory-{stamp}-{suffix}.db"
        suffix += 1

    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    _prune_backups(directory)
    return target


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    is_new = not DB_PATH.exists()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = OFF")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if not is_new and version < SCHEMA_VERSION:
        # Never migrate a live database without a restorable copy of it.
        _backup_before_migration(conn)
    conn.executescript(SCHEMA)
    conn.execute(
        """INSERT OR IGNORE INTO app_settings (key, value)
           VALUES ('active_profile', 'marathon')"""
    )
    _migrate_users_zone_only(conn)
    _migrate_razorpay(conn)
    _migrate_invoice_share_tokens(conn)
    _migrate_invoice_distributor(conn)
    _migrate_invoice_location(conn)
    _migrate_cost_tracking(conn)
    _migrate_client_request_ids(conn)
    _migrate_invoice_payments(conn)
    _migrate_distributor_online_bills(conn)
    _migrate_distributor_cash_bills(conn)
    _migrate_cash_submission_items(conn)
    _migrate_distributor_cash_receipt_numbers(conn)
    _migrate_bank_deposit_items(conn)
    _migrate_bank_direct_amount(conn)
    _migrate_transfer_numbers(conn)
    _migrate_book_profiles(conn)
    _migrate_profile_scoping(conn)
    _migrate_return_exchange(conn)
    _migrate_report_indexes(conn)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
    conn.close()
