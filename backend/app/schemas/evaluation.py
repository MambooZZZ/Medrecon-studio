"""Pydantic schemas for 3D quantitative evaluation comparisons."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EvaluationCreate(BaseModel):
    volume_id: uuid.UUID
    name: str = Field(min_length=1, max_length=128)
    baseline_artifact_id: uuid.UUID
    candidate_artifact_id: uuid.UUID
    baseline_labels: list[int] | None = None
    candidate_labels: list[int] | None = None


class EvaluationArtifactSummary(BaseModel):
    id: uuid.UUID
    volume_id: uuid.UUID
    run_id: uuid.UUID | None
    output_port: str
    artifact_type: str
    size_bytes: int
    has_preview: bool = False
    label: str


class EvaluationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    volume_id: uuid.UUID
    name: str
    baseline_artifact_id: uuid.UUID
    candidate_artifact_id: uuid.UUID
    params: dict[str, Any] | None
    status: str
    metrics: dict[str, Any] | None
    error_message: str | None
    created_by: uuid.UUID
    created_at: datetime
    finished_at: datetime | None
    baseline_artifact: EvaluationArtifactSummary | None = None
    candidate_artifact: EvaluationArtifactSummary | None = None
