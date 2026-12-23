"""System settings dictionary endpoints (/settings)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.models.user import User
from app.schemas.governance import SystemSettingRead, SystemSettingsUpdateRequest
from app.services.setting_service import list_settings, update_settings

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=list[SystemSettingRead])
def list_settings_endpoint(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SystemSettingRead]:
    return [SystemSettingRead(**item) for item in list_settings(db)]


@router.patch("", response_model=list[SystemSettingRead])
def update_settings_endpoint(
    payload: SystemSettingsUpdateRequest,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> list[SystemSettingRead]:
    ip = request.client.host if request.client else None
    updated = update_settings(
        db,
        updates=payload.settings,
        current_user=current_user,
        ip_address=ip,
    )
    return [SystemSettingRead(**item) for item in updated]
