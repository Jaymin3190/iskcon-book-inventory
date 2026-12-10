"""Active app profile: Marathon or Non-Marathon.

Only one profile is active at a time. Logins, zones/stores and invoice
numbering are shared by every profile, but each profile has its own catalogue,
stock on hand and transactional records. Every read is limited to the active
profile, so switching profiles shows that profile's data only.

Every profile-owned table carries a ``profile`` column. New rows are stamped
automatically by SQLite triggers, so no router has to remember to set the
column. Rows that belong to a parent (a payment, a stock level, a stock
movement) inherit the profile of that parent instead of the profile that
happens to be switched on.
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
    "books",
    "stock",
    "stock_movements",
    "invoices",
    "invoice_payments",
    "distributor_cash_receipts",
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

# Shared by every profile: the same people and zones serve both profiles, and
# bill numbering continues across them so numbers never repeat.
PROFILE_SHARED_TABLES = (
    "users",
    "locations",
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


def profile_condition(db, column: str = "profile") -> str:
    """A SQL condition limiting ``column`` to the active profile.

    The value is always one of the fixed ``PROFILES`` keys, so it is safe to
    write into the query directly. Keeping it as a condition (rather than
    another bound parameter) keeps the long report queries readable, where the
    same profile has to apply inside several sub-queries.
    """
    return f"{column} = '{get_active_profile(db)}'"


def profile_payload(active: str) -> dict:
    return {
        "profile": active,
        "label": PROFILES[active],
        "profiles": [{"id": key, "label": label} for key, label in PROFILES.items()],
    }
