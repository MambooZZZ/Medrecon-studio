"""Role-aware clinical dashboard summary and ECharts analytics endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.clinical import DashboardAnalyticsRead, DashboardSummaryRead
from app.services.dashboard_service import get_dashboard_analytics, get_dashboard_summary

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummaryRead)
def dashboard_summary_endpoint(
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DashboardSummaryRead:
    ip = request.client.host if request.client else None
    return get_dashboard_summary(db, current_user=current_user, project_id=project_id, ip_address=ip)


@router.get("/analytics", response_model=DashboardAnalyticsRead)
def dashboard_analytics_endpoint(
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    days: int = Query(default=14, ge=7, le=30),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DashboardAnalyticsRead:
    ip = request.client.host if request.client else None
    return get_dashboard_analytics(
        db,
        current_user=current_user,
        project_id=project_id,
        days=days,
        ip_address=ip,
    )
