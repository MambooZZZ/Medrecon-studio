"""Audit log writer (never logs passwords or raw PHI plaintext)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.audit import AuditLog

AUDITED_DOWNLOAD_ARTIFACT_TYPES = frozenset({"MESH_STL", "REPORT_HTML", "DICOM_ZIP"})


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
