"""Audit log writer and paginated reader (never logs passwords or raw PHI plaintext)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.user import User
from app.schemas.admin import AuditLogRead

EXPORT_ACTION_BY_ARTIFACT_TYPE: dict[str, str] = {
    "MESH_STL": "EXPORT_STL",
    "REPORT_HTML": "EXPORT_REPORT_HTML",
    "REPORT_DOCX": "EXPORT_REPORT_DOCX",
    "DICOM_ZIP": "EXPORT_DICOM_ZIP",
}
AUDITED_DOWNLOAD_ARTIFACT_TYPES = frozenset(EXPORT_ACTION_BY_ARTIFACT_TYPE.keys())


def record_audit_log(
    db: Session,
    *,
    action: str,
    resource_type: str,
    user_id: uuid.UUID | None = None,
    resource_id: str | None = None,
    detail: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        detail=detail or {},
        ip_address=ip_address,
    )
    db.add(entry)
    return entry


def list_audit_logs(
    db: Session,
    *,
    action: str | None = None,
    action_prefix: str | None = None,
    user_id: uuid.UUID | None = None,
    from_time: datetime | None = None,
    to_time: datetime | None = None,
    page: int = 1,
    size: int = 20,
) -> tuple[list[AuditLogRead], int]:
    filters = []
    if action:
        filters.append(AuditLog.action == action)
    if action_prefix:
        filters.append(AuditLog.action.startswith(action_prefix))
    if user_id is not None:
        filters.append(AuditLog.user_id == user_id)
    if from_time is not None:
        filters.append(AuditLog.created_at >= from_time)
    if to_time is not None:
        filters.append(AuditLog.created_at <= to_time)

    count_stmt = select(func.count(AuditLog.id))
    stmt = (
        select(AuditLog, User.username)
        .outerjoin(User, User.id == AuditLog.user_id)
    )
    if filters:
        count_stmt = count_stmt.where(*filters)
        stmt = stmt.where(*filters)

    total = int(db.execute(count_stmt).scalar_one())
    rows = db.execute(
        stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()

    items = [
        AuditLogRead(
            id=log.id,
            user_id=log.user_id,
            username=username,
            action=log.action,
            resource_type=log.resource_type,
            resource_id=log.resource_id,
            detail=log.detail,
            ip_address=log.ip_address,
            created_at=log.created_at,
        )
        for log, username in rows
    ]
    return items, total
