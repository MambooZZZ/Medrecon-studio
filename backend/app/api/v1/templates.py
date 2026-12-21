"""Pipeline template endpoints with immutable version history."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.pipeline import TemplateCreate, TemplateRead, TemplateUpdate
from app.services.template_service import (
    create_template,
    list_template_versions,
    list_templates,
    update_template_metadata,
)

router = APIRouter(prefix="/templates", tags=["templates"])


@router.get("", response_model=PaginatedResponse[TemplateRead])
def list_templates_endpoint(
    include_inactive: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[TemplateRead]:
    items, total = list_templates(
        db, page=page, size=size, include_inactive=include_inactive
    )
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.post("", response_model=TemplateRead, status_code=status.HTTP_201_CREATED)
def create_template_endpoint(
    payload: TemplateCreate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> TemplateRead:
    ip = request.client.host if request.client else None
    return create_template(db, payload=payload, current_user=current_user, ip_address=ip)


@router.patch("/{template_id}", response_model=TemplateRead)
def update_template_endpoint(
    template_id: uuid.UUID,
    payload: TemplateUpdate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> TemplateRead:
    ip = request.client.host if request.client else None
    return update_template_metadata(
        db,
        template_id=template_id,
        payload=payload,
        current_user=current_user,
        ip_address=ip,
    )


@router.get("/{template_key}/versions", response_model=list[TemplateRead])
def list_template_versions_endpoint(
    template_key: str,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TemplateRead]:
    return list_template_versions(db, template_key)
