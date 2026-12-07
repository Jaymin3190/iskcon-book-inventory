"""Active app profile: Marathon or Non-Marathon.

Only one profile is active at a time. The Marathon profile holds the existing
data; the Non-Marathon profile is an empty workspace for now.
"""

PROFILES = {
    "marathon": "Marathon",
    "non_marathon": "Non-Marathon",
}
DEFAULT_PROFILE = "marathon"
SETTING_KEY = "active_profile"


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
