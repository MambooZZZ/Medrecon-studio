"""Admin operations overview endpoints (/ops/overview)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_roles
from app.core.storage import StorageBackend, get_storage
from app.models.user import User
from app.schemas.governance import OpsOverviewRead
from app.services.ops_service import get_ops_overview

router = APIRouter(prefix="/ops", tags=["ops"])


@router.get("/overview", response_model=OpsOverviewRead)
def ops_overview_endpoint(
    _current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> OpsOverviewRead:
    return get_ops_overview(db, storage)
