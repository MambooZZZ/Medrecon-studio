"""Volume model with active partial unique index on code."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class Volume(Base):
    __tablename__ = "volumes"
    __table_args__ = (
        Index(
            "uq_volumes_code_active",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_volumes_project_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id"), nullable=True
    )
    patient_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("patients.id"), nullable=True
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("clinical_categories.id"), nullable=True
    )
    anatomy_region: Mapped[str | None] = mapped_column(String(64), nullable=True)
    clinical_purpose: Mapped[str | None] = mapped_column(String(128), nullable=True)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="NORMAL")
    tags: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    modality: Mapped[str] = mapped_column(String(16), nullable=False, default="CT")
    source_format: Mapped[str] = mapped_column(String(16), nullable=False)  # DICOM | NRRD | NIFTI
    dataset_source: Mapped[str] = mapped_column(String(64), nullable=False, default="upload")
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # INGESTING | READY | FAILED
    spatial_meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    deid_report: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
