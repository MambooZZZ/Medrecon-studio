"""Department/specialty project workspaces and whitelist member endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.models.user import User
from app.schemas.clinical import (
    ProjectCreate,
    ProjectMemberAdd,
    ProjectMemberRead,
    ProjectRead,
    ProjectUpdate,
)
from app.services.project_service import (
    add_project_members,
    create_project,
    list_project_members,
    list_projects,
    remove_project_member,
    update_project,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=list[ProjectRead])
def list_projects_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProjectRead]:
    rows = list_projects(db, current_user=current_user)
    return [ProjectRead.model_validate(r) for r in rows]


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project_endpoint(
    payload: ProjectCreate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> ProjectRead:
    ip = request.client.host if request.client else None
    row = create_project(
        db,
        code=payload.code,
        name=payload.name,
        department=payload.department,
        description=payload.description,
        visibility=payload.visibility,
        current_user=current_user,
        ip_address=ip,
    )
    return ProjectRead.model_validate(row)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project_endpoint(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> ProjectRead:
    ip = request.client.host if request.client else None
    row = update_project(
        db,
        project_id=project_id,
        name=payload.name,
        department=payload.department,
        description=payload.description,
        visibility=payload.visibility,
        current_user=current_user,
        ip_address=ip,
    )
    return ProjectRead.model_validate(row)


@router.get("/{project_id}/members", response_model=list[ProjectMemberRead])
def list_project_members_endpoint(
    project_id: uuid.UUID,
    _current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> list[ProjectMemberRead]:
    rows = list_project_members(db, project_id)
    return [ProjectMemberRead.model_validate(r) for r in rows]


@router.post("/{project_id}/members", response_model=list[ProjectMemberRead])
def add_project_members_endpoint(
    project_id: uuid.UUID,
    payload: ProjectMemberAdd,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> list[ProjectMemberRead]:
    ip = request.client.host if request.client else None
    rows = add_project_members(
        db,
        project_id=project_id,
        user_ids=payload.user_ids,
        current_user=current_user,
        ip_address=ip,
    )
    return [ProjectMemberRead.model_validate(r) for r in rows]


@router.delete("/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_project_member_endpoint(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> Response:
    ip = request.client.host if request.client else None
    remove_project_member(
        db,
        project_id=project_id,
        user_id=user_id,
        current_user=current_user,
        ip_address=ip,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
