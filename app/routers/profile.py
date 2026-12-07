from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import get_current_user, require_roles
from ..database import get_db
from ..services.audit import log_audit
from ..services.profile import (
    PROFILES,
    get_active_profile,
    profile_payload,
    set_active_profile,
)

router = APIRouter(prefix="/api/profile", tags=["profile"])


class ProfileIn(BaseModel):
    profile: str


@router.get("")
def read_profile(db=Depends(get_db), user=Depends(get_current_user)):
    return profile_payload(get_active_profile(db))


@router.post("")
def switch_profile(
    data: ProfileIn,
    db=Depends(get_db),
    user=Depends(require_roles("super_admin")),
):
    if data.profile not in PROFILES:
        raise HTTPException(400, "Unknown profile")
    previous = get_active_profile(db)
    if data.profile != previous:
        set_active_profile(db, data.profile)
        log_audit(
            db,
            user["id"],
            "PROFILE_SWITCH",
            "app_settings",
            None,
            f"profile changed from {previous} to {data.profile}",
            user["username"],
        )
    return profile_payload(data.profile)
