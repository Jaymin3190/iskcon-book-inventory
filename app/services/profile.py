"""Active app profile: Marathon or Non-Marathon.

Only one profile is active at a time. Master data (users, zones, books and the
physical stock on hand) is shared by every profile. Transactional records carry
a ``profile`` column so a later release can show each profile its own bills,
transfers, purchases, expenses and reports.

New rows are stamped automatically by SQLite triggers with the profile that was
active when they were created, so no router has to remember to set the column.
``invoice_payments`` rows inherit the profile of their invoice instead, which
keeps a payment taken after a profile switch with the bill it settles.
"""

PROFILES = {
    "marathon": "Marathon",
    "non_marathon": "Non-Marathon",
}
DEFAULT_PROFILE = "marathon"
SETTING_KEY = "active_profile"

# Tables that hold per-profile records. Child tables (invoice items, transfer
# items, and so on) belong to their parent and do not need their own column.
PROFILE_TABLES = (
    "invoices",
    "invoice_payments",
    "stock_movements",
    "transfers",
    "returns",
    "damaged",
    "stock_counts",
    "purchases",
    "expenses",
    "cash_submissions",
    "bank_cash_deposits",
    "bank_upi_settlements",
)

# Master data shared by every profile. These are intentionally not split: the
# same people, zones and catalogue serve both profiles, and stock on hand is
# the same physical stock. Split a table later only when a real need appears.
PROFILE_SHARED_TABLES = (
    "users",
    "locations",
    "books",
    "stock",
    "invoice_sequences",
    "payment_sequences",
    "bank_opening_balance",
    "audit_logs",
    "app_settings",
)


def get_active_profile(db) -> str:
    row = db.execute(
        "SELECT value FROM app_settings WHERE key = ?", (SETTING_KEY,)
    ).fetchone()
    value = row["value"] if row else None
    return value if value in PROFILES else DEFAULT_PROFILE


def set_active_profile(db, profile: str) -> None:
    db.execute(
        """INSERT OR REPLACE INTO app_settings (key, value, updated_at)
           VALUES (?, ?, datetime('now'))""",
        (SETTING_KEY, profile),
    )
    db.commit()


def profile_payload(active: str) -> dict:
    return {
        "profile": active,
        "label": PROFILES[active],
        "profiles": [{"id": key, "label": label} for key, label in PROFILES.items()],
    }
