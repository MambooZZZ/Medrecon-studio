"""Project workspace service and whitelist access guard (default SHARED, opt-in PRIVATE)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.clinical import Project, ProjectMember
from app.models.user import User
from app.models.volume import Volume
from app.services.audit_service import record_audit_log

DEFAULT_PROJECT_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
DEFAULT_PROJECT_CODE = "default"


def get_or_create_default_project(db: Session) -> Project:
    """Return active default SHARED project, lazily creating it if missing (e.g. after test TRUNCATE)."""
    proj = db.execute(
        select(Project).where(
            Project.code == DEFAULT_PROJECT_CODE,
            Project.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if proj is not None:
        return proj

    by_id = db.get(Project, DEFAULT_PROJECT_ID)
    if by_id is not None:
        if by_id.deleted_at is not None:
            by_id.deleted_at = None
        by_id.visibility = "SHARED"
        db.flush()
        return by_id

    proj = Project(
        id=DEFAULT_PROJECT_ID,
        code=DEFAULT_PROJECT_CODE,
        name="全院默认共享课题",
        department="影像科",
        description="系统预置全院默认共享项目空间，全员可见。",
        visibility="SHARED",
    )
    try:
        with db.begin_nested():
            db.add(proj)
            db.flush()
        return proj
    except IntegrityError:
        existing = db.execute(
            select(Project).where(
                Project.code == DEFAULT_PROJECT_CODE,
                Project.deleted_at.is_(None),
            )
        ).scalar_one()
        return existing


def visible_project_ids_subquery(user: User):
    """Subquery yielding project IDs visible to the user (SHARED + whitelisted PRIVATE)."""
    member_pids = select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
    return select(Project.id).where(
        Project.deleted_at.is_(None),
        or_(Project.visibility == "SHARED", Project.id.in_(member_pids)),
    )


def visible_project_condition(user: User, project_id_col):
    """SQLAlchemy filter condition for rows scoped by project_id (NULL treated as default SHARED)."""
    if user.role == "ADMIN":
        return None
    return or_(
        project_id_col.is_(None),
        project_id_col.in_(visible_project_ids_subquery(user)),
    )


def ensure_project_access(
    db: Session,
    user: User,
    project_id: uuid.UUID | None,
    *,
    ip_address: str | None = None,
    resource_type: str = "project",
    resource_id: uuid.UUID | str | None = None,
) -> Project | None:
    """Enforce project visibility whitelist. Logs denial in an isolated short transaction before raising 403."""
    if project_id is None:
        return None

    project = db.execute(
        select(Project).where(Project.id == project_id, Project.deleted_at.is_(None))
    ).scalar_one_or_none()
    if project is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="未找到指定的科室/专病项目",
        )

    if user.role == "ADMIN" or project.visibility == "SHARED":
        return project

    member = db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == user.id,
        )
    ).scalar_one_or_none()
    if member is not None:
        return project

    # Use an independent short session on the same bind so we never accidentally commit
    # an in-progress caller transaction when rejecting access.
    with Session(bind=db.get_bind(), autoflush=False, autocommit=False) as audit_db:
        record_audit_log(
            audit_db,
            action="PROJECT_ACCESS_DENIED",
            resource_type=resource_type,
            user_id=user.id,
            resource_id=str(resource_id or project.id),
            detail={
                "project_id": str(project.id),
                "project_code": project.code,
                "role": user.role,
            },
            ip_address=ip_address,
        )
        audit_db.commit()
    raise AppError(
        status_code=status.HTTP_403_FORBIDDEN,
        code="PROJECT_ACCESS_DENIED",
        message="您不在该私有项目的白名单成员中，无权访问",
        detail={"project_id": str(project.id)},
    )


def _enrich_projects(db: Session, projects: list[Project]) -> list[dict[str, Any]]:
    if not projects:
        return []
    pids = [p.id for p in projects]
    mem_counts = dict(
        db.execute(
            select(ProjectMember.project_id, func.count(ProjectMember.user_id))
            .where(ProjectMember.project_id.in_(pids))
            .group_by(ProjectMember.project_id)
        ).all()
    )
    vol_counts = dict(
        db.execute(
            select(Volume.project_id, func.count(Volume.id))
            .where(Volume.project_id.in_(pids), Volume.deleted_at.is_(None))
            .group_by(Volume.project_id)
        ).all()
    )
    result: list[dict[str, Any]] = []
    for p in projects:
        result.append(
            {
                "id": p.id,
                "code": p.code,
                "name": p.name,
                "department": p.department,
                "description": p.description,
                "visibility": p.visibility,
                "created_by": p.created_by,
                "created_at": p.created_at,
                "member_count": int(mem_counts.get(p.id, 0)),
                "volume_count": int(vol_counts.get(p.id, 0)),
            }
        )
    return result


def list_projects(db: Session, *, current_user: User) -> list[dict[str, Any]]:
    get_or_create_default_project(db)
    db.commit()

    stmt = select(Project).where(Project.deleted_at.is_(None))
    if current_user.role != "ADMIN":
        member_pids = select(ProjectMember.project_id).where(
            ProjectMember.user_id == current_user.id
        )
        stmt = stmt.where(
            or_(Project.visibility == "SHARED", Project.id.in_(member_pids))
        )
    rows = list(
        db.execute(
            stmt.order_by(
                (Project.code != DEFAULT_PROJECT_CODE).asc(),
                Project.created_at.desc(),
            )
        )
        .scalars()
        .all()
    )
    return _enrich_projects(db, rows)


def create_project(
    db: Session,
    *,
    code: str,
    name: str,
    department: str | None,
    description: str | None,
    visibility: str,
    current_user: User,
    ip_address: str | None = None,
) -> dict[str, Any]:
    existing = db.execute(
        select(Project).where(Project.code == code, Project.deleted_at.is_(None))
    ).scalar_one_or_none()
    if existing is not None:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="PROJECT_CODE_EXISTS",
            message=f"项目编码 '{code}' 已存在",
        )

    project = Project(
        id=uuid.uuid4(),
        code=code,
        name=name.strip(),
        department=department.strip() if department else None,
        description=description.strip() if description else None,
        visibility=visibility,
        created_by=current_user.id,
    )
    db.add(project)
    record_audit_log(
        db,
        action="PROJECT_CREATED",
        resource_type="project",
        user_id=current_user.id,
        resource_id=str(project.id),
        detail={"code": project.code, "visibility": project.visibility},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(project)
    return _enrich_projects(db, [project])[0]


def update_project(
    db: Session,
    *,
    project_id: uuid.UUID,
    name: str | None,
    department: str | None,
    description: str | None,
    visibility: str | None,
    current_user: User,
    ip_address: str | None = None,
) -> dict[str, Any]:
    project = db.execute(
        select(Project)
        .where(Project.id == project_id, Project.deleted_at.is_(None))
        .with_for_update()
    ).scalar_one_or_none()
    if project is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="未找到指定的科室/专病项目",
        )

    if project.code == DEFAULT_PROJECT_CODE and visibility == "PRIVATE":
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="DEFAULT_PROJECT_PROTECTED",
            message="系统预置 default 默认共享项目禁止改为私有模式",
        )

    changes: dict[str, Any] = {}
    if name is not None and name.strip() != project.name:
        changes["name"] = {"from": project.name, "to": name.strip()}
        project.name = name.strip()
    if department is not None:
        val = department.strip() or None
        if val != project.department:
            changes["department"] = {"from": project.department, "to": val}
            project.department = val
    if description is not None:
        val = description.strip() or None
        if val != project.description:
            changes["description"] = {"from": project.description, "to": val}
            project.description = val
    if visibility is not None and visibility != project.visibility:
        changes["visibility"] = {"from": project.visibility, "to": visibility}
        project.visibility = visibility

    if changes:
        record_audit_log(
            db,
            action="PROJECT_UPDATED",
            resource_type="project",
            user_id=current_user.id,
            resource_id=str(project.id),
            detail={"code": project.code, "changes": changes},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(project)

    return _enrich_projects(db, [project])[0]


def list_project_members(db: Session, project_id: uuid.UUID) -> list[dict[str, Any]]:
    project = db.execute(
        select(Project).where(Project.id == project_id, Project.deleted_at.is_(None))
    ).scalar_one_or_none()
    if project is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="未找到指定的科室/专病项目",
        )
    rows = db.execute(
        select(ProjectMember, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project_id)
        .order_by(ProjectMember.created_at.desc())
    ).all()
    return [
        {
            "project_id": pm.project_id,
            "user_id": pm.user_id,
            "username": u.username,
            "display_name": u.display_name,
            "department": u.department,
            "role": u.role,
            "is_active": u.is_active,
            "added_by": pm.added_by,
            "created_at": pm.created_at,
        }
        for pm, u in rows
    ]


def add_project_members(
    db: Session,
    *,
    project_id: uuid.UUID,
    user_ids: list[uuid.UUID],
    current_user: User,
    ip_address: str | None = None,
) -> list[dict[str, Any]]:
    project = db.execute(
        select(Project).where(Project.id == project_id, Project.deleted_at.is_(None))
    ).scalar_one_or_none()
    if project is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="未找到指定的科室/专病项目",
        )

    unique_ids = list(dict.fromkeys(user_ids))
    if unique_ids:
        existing_users = set(
            db.execute(select(User.id).where(User.id.in_(unique_ids))).scalars().all()
        )
        missing = [str(uid) for uid in unique_ids if uid not in existing_users]
        if missing:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="USER_NOT_FOUND",
                message="部分指定的用户不存在",
                detail={"missing_user_ids": missing},
            )
        existing_members = set(
            db.execute(
                select(ProjectMember.user_id).where(
                    ProjectMember.project_id == project_id,
                    ProjectMember.user_id.in_(unique_ids),
                )
            )
            .scalars()
            .all()
        )
        added: list[str] = []
        for uid in unique_ids:
            if uid in existing_members:
                continue
            db.add(
                ProjectMember(
                    project_id=project_id,
                    user_id=uid,
                    added_by=current_user.id,
                )
            )
            added.append(str(uid))
        if added:
            record_audit_log(
                db,
                action="PROJECT_MEMBER_ADDED",
                resource_type="project",
                user_id=current_user.id,
                resource_id=str(project_id),
                detail={"added_user_ids": added, "project_code": project.code},
                ip_address=ip_address,
            )
            db.commit()

    return list_project_members(db, project_id)


def remove_project_member(
    db: Session,
    *,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> None:
    member = db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    ).scalar_one_or_none()
    if member is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_MEMBER_NOT_FOUND",
            message="该用户不在项目白名单成员列表中",
        )
    db.delete(member)
    record_audit_log(
        db,
        action="PROJECT_MEMBER_REMOVED",
        resource_type="project",
        user_id=current_user.id,
        resource_id=str(project_id),
        detail={"removed_user_id": str(user_id)},
        ip_address=ip_address,
    )
    db.commit()
