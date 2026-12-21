"""Volume and Artifact schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ArtifactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    volume_id: uuid.UUID
    run_id: uuid.UUID | None
    source_node_execution_id: uuid.UUID | None
    output_port: str
    artifact_type: str
    storage_key: str
    preview_storage_key: str | None
    sha256: str
    size_bytes: int
    metadata: dict[str, Any] | None = Field(default=None, alias="artifact_metadata")
    created_at: datetime


class VolumeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    project_id: uuid.UUID | None = None
    patient_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    anatomy_region: str | None = None
    clinical_purpose: str | None = None
    priority: str = "NORMAL"
    tags: list[str] | None = None
    modality: str
    source_format: str
    dataset_source: str
    status: str
    spatial_meta: dict[str, Any] | None
    deid_report: dict[str, Any] | None
    error_message: str | None
    created_by: uuid.UUID | None
    created_at: datetime
    raw_artifact_id: uuid.UUID | None = None
    gt_artifact_id: uuid.UUID | None = None
    deid_dicom_artifact_id: uuid.UUID | None = None


class VolumeDetailRead(VolumeRead):
    artifacts: list[ArtifactRead] = Field(default_factory=list)
