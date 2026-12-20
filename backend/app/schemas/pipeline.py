"""Pydantic schemas for operators, pipeline templates, runs, and node executions."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.volume import ArtifactRead


class OperatorSpecRead(BaseModel):
    operator_id: str
    version: str
    display_name: str
    category: str
    description: str
    input_spec: dict[str, str]
    output_spec: dict[str, str]
    params_schema: dict[str, Any]
    timeout_s: int


class TemplateCreate(BaseModel):
    template_key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=128)
    dag_definition: dict[str, Any]


class TemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    template_key: str
    version: int
    name: str
    is_preset: bool
    dag_definition: dict[str, Any]
    created_by: uuid.UUID | None
    created_at: datetime


class RunCreate(BaseModel):
    volume_id: uuid.UUID
    template_id: uuid.UUID | None = None
    dag_definition: dict[str, Any] | None = None


class NodeExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID
    node_id: str
    operator_id: str
    operator_version: str
    queue_name: str
    status: str
    params: dict[str, Any]
    input_artifact_ids: dict[str, Any]
    cache_key: str | None
    cache_hit: bool
    cache_source_node_id: uuid.UUID | None
    progress: float
    metrics: dict[str, Any] | None
    error_message: str | None
    queued_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    artifacts: list[ArtifactRead] = Field(default_factory=list)


class RunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    template_id: uuid.UUID | None
    volume_id: uuid.UUID
    parent_run_id: uuid.UUID | None
    status: str
    dag_snapshot: dict[str, Any]
    progress: float
    triggered_by: uuid.UUID
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RunDetailRead(RunRead):
    nodes: list[NodeExecutionRead] = Field(default_factory=list)
    # Run-level artifacts not tied to a single node execution (screenshots / reports).
    run_artifacts: list[ArtifactRead] = Field(default_factory=list)
