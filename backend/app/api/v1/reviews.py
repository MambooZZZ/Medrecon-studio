"""Gate 2 QC review endpoints (/reviews)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.governance import (
    ReviewCommentCreate,
    ReviewCommentRead,
    ReviewDecisionRequest,
    ReviewerOptionRead,
    ReviewTaskCreate,
    ReviewTaskDetailRead,
    ReviewTaskRead,
    ReviewTransferRequest,
)
from app.services.review_service import (
    add_review_comment,
    create_review_task,
    decide_review_task,
    get_review_task_detail,
    list_assignable_reviewers,
    list_review_tasks,
    transfer_review_task,
)

router = APIRouter(prefix="/reviews", tags=["reviews"])


@router.get("/reviewers", response_model=list[ReviewerOptionRead])
def list_reviewers_endpoint(
    _current_user: User = Depends(require_roles("ADMIN", "RESEARCHER", "REVIEWER")),
    db: Session = Depends(get_db),
) -> list[ReviewerOptionRead]:
    return list_assignable_reviewers(db)


@router.get("", response_model=PaginatedResponse[ReviewTaskRead])
def list_reviews_endpoint(
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    review_status: str | None = Query(default=None, alias="status"),
    assignee_id: str | None = Query(default=None),
    run_id: uuid.UUID | None = Query(default=None),
    record_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ReviewTaskRead]:
    ip = request.client.host if request.client else None
    items, total = list_review_tasks(
        db,
        current_user=current_user,
        project_id=project_id,
        review_status=review_status,
        assignee_filter=assignee_id,
        run_id=run_id,
        record_id=record_id,
        page=page,
        size=size,
        ip_address=ip,
    )
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.post("", response_model=ReviewTaskRead, status_code=status.HTTP_201_CREATED)
def create_review_endpoint(
    payload: ReviewTaskCreate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> ReviewTaskRead:
    ip = request.client.host if request.client else None
    return create_review_task(db, payload=payload, current_user=current_user, ip_address=ip)


@router.get("/{review_id}", response_model=ReviewTaskDetailRead)
def get_review_endpoint(
    review_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReviewTaskDetailRead:
    ip = request.client.host if request.client else None
    return get_review_task_detail(
        db, review_id=review_id, current_user=current_user, ip_address=ip
    )


@router.post("/{review_id}/comments", response_model=ReviewCommentRead, status_code=status.HTTP_201_CREATED)
def add_review_comment_endpoint(
    review_id: uuid.UUID,
    payload: ReviewCommentCreate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "REVIEWER")),
    db: Session = Depends(get_db),
) -> ReviewCommentRead:
    ip = request.client.host if request.client else None
    return add_review_comment(
        db,
        review_id=review_id,
        payload=payload,
        current_user=current_user,
        ip_address=ip,
    )


@router.post("/{review_id}/transfer", response_model=ReviewTaskRead)
def transfer_review_endpoint(
    review_id: uuid.UUID,
    payload: ReviewTransferRequest,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "REVIEWER")),
    db: Session = Depends(get_db),
) -> ReviewTaskRead:
    ip = request.client.host if request.client else None
    return transfer_review_task(
        db,
        review_id=review_id,
        payload=payload,
        current_user=current_user,
        ip_address=ip,
    )


@router.post("/{review_id}/decide", response_model=ReviewTaskRead)
def decide_review_endpoint(
    review_id: uuid.UUID,
    payload: ReviewDecisionRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReviewTaskRead:
    ip = request.client.host if request.client else None
    return decide_review_task(
        db,
        review_id=review_id,
        payload=payload,
        current_user=current_user,
        ip_address=ip,
    )
