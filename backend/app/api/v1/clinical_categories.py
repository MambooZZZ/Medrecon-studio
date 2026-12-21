"""Clinical anatomy/disease categories dictionary endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.models.user import User
from app.schemas.clinical import (
    ClinicalCategoryCreate,
    ClinicalCategoryRead,
    ClinicalCategoryUpdate,
)
from app.services.category_service import create_category, list_categories, update_category

router = APIRouter(prefix="/clinical-categories", tags=["clinical-categories"])


@router.get("", response_model=list[ClinicalCategoryRead])
def list_categories_endpoint(
    include_inactive: bool = Query(default=False),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ClinicalCategoryRead]:
    return list_categories(db, include_inactive=include_inactive)


@router.post("", response_model=ClinicalCategoryRead, status_code=status.HTTP_201_CREATED)
def create_category_endpoint(
    payload: ClinicalCategoryCreate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> ClinicalCategoryRead:
    ip = request.client.host if request.client else None
    return create_category(db, payload=payload, current_user=current_user, ip_address=ip)


@router.patch("/{category_id}", response_model=ClinicalCategoryRead)
def update_category_endpoint(
    category_id: uuid.UUID,
    payload: ClinicalCategoryUpdate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> ClinicalCategoryRead:
    ip = request.client.host if request.client else None
    return update_category(
        db,
        category_id=category_id,
        payload=payload,
        current_user=current_user,
        ip_address=ip,
    )
