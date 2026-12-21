"""Pipeline template management with immutable versioning."""

from __future__ import annotations

import uuid

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.pipeline import PipelineTemplate
from app.models.user import User
from app.schemas.pipeline import TemplateCreate, TemplateRead, TemplateUpdate
from app.services.audit_service import record_audit_log
from app.services.dag_compiler import compile_and_validate_dag


def list_templates(
    db: Session,
    *,
    page: int,
    size: int,
    include_inactive: bool = False,
) -> tuple[list[TemplateRead], int]:
    count_stmt = select(func.count(PipelineTemplate.id))
    stmt = select(PipelineTemplate)
    if not include_inactive:
        count_stmt = count_stmt.where(PipelineTemplate.is_active.is_(True))
        stmt = stmt.where(PipelineTemplate.is_active.is_(True))

    total = db.execute(count_stmt).scalar_one()
    rows = (
        db.execute(
            stmt.order_by(PipelineTemplate.is_preset.desc(), PipelineTemplate.template_key.asc(), PipelineTemplate.version.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    return [TemplateRead.model_validate(r) for r in rows], int(total)


def list_template_versions(db: Session, template_key: str) -> list[TemplateRead]:
    rows = (
        db.execute(
            select(PipelineTemplate)
            .where(PipelineTemplate.template_key == template_key)
            .order_by(PipelineTemplate.version.desc())
        )
        .scalars()
        .all()
    )
    if not rows:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="TEMPLATE_NOT_FOUND",
            message=f"未找到模板: {template_key}",
        )
    return [TemplateRead.model_validate(r) for r in rows]


def create_template(
    db: Session,
    *,
    payload: TemplateCreate,
    current_user: User,
    ip_address: str | None = None,
) -> TemplateRead:
    compiled = compile_and_validate_dag(payload.dag_definition)

    max_ver = db.execute(
        select(func.max(PipelineTemplate.version)).where(
            PipelineTemplate.template_key == payload.template_key
        )
    ).scalar_one()
    next_version = int(max_ver or 0) + 1

    tmpl = PipelineTemplate(
        id=uuid.uuid4(),
        template_key=payload.template_key,
        version=next_version,
        name=payload.name,
        description=payload.description.strip() if payload.description else None,
        is_preset=False,
        is_active=True,
        tags=payload.tags,
        dag_definition=compiled.snapshot,
        created_by=current_user.id,
    )
    db.add(tmpl)
    record_audit_log(
        db,
        action="TEMPLATE_CREATED",
        resource_type="pipeline_template",
        user_id=current_user.id,
        resource_id=str(tmpl.id),
        detail={"template_key": tmpl.template_key, "version": next_version},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(tmpl)
    return TemplateRead.model_validate(tmpl)


def update_template_metadata(
    db: Session,
    *,
    template_id: uuid.UUID,
    payload: TemplateUpdate,
    current_user: User,
    ip_address: str | None = None,
) -> TemplateRead:
    """Update mutable metadata fields only; published dag_definition stays immutable."""
    tmpl = db.execute(
        select(PipelineTemplate)
        .where(PipelineTemplate.id == template_id)
        .with_for_update()
    ).scalar_one_or_none()
    if tmpl is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="TEMPLATE_NOT_FOUND",
            message="未找到指定的流水线模板",
        )

    changes: dict[str, object] = {}
    if payload.name is not None and payload.name.strip() != tmpl.name:
        changes["name"] = {"from": tmpl.name, "to": payload.name.strip()}
        tmpl.name = payload.name.strip()
    if payload.description is not None:
        val = payload.description.strip() or None
        if val != tmpl.description:
            changes["description"] = {"from": tmpl.description, "to": val}
            tmpl.description = val
    if payload.is_active is not None and payload.is_active != tmpl.is_active:
        changes["is_active"] = {"from": tmpl.is_active, "to": payload.is_active}
        tmpl.is_active = payload.is_active
    if payload.tags is not None and payload.tags != tmpl.tags:
        changes["tags"] = {"to": payload.tags}
        tmpl.tags = payload.tags

    if changes:
        record_audit_log(
            db,
            action="TEMPLATE_UPDATED",
            resource_type="pipeline_template",
            user_id=current_user.id,
            resource_id=str(tmpl.id),
            detail={"template_key": tmpl.template_key, "version": tmpl.version, "changes": changes},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(tmpl)

    return TemplateRead.model_validate(tmpl)
