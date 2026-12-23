"""Pydantic schemas for Phase 5a: Gate 1/2 reviews, batches, notifications, security, recycle bin, settings, ops."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# ── Gate 1: DICOM De-identification Review ───────────────────────────────────


class DeidApproveRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class DeidRejectRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


# ── Gate 2: QC Review Tasks & RAS Coordinate Comments ────────────────────────

DefectType = Literal["TABLE_RESIDUAL", "HOLE", "VESSEL_LEAK", "OFFSET", "OTHER"]
CommentSeverity = Literal["MINOR", "MAJOR_REWORK"]
ReviewStatus = Literal["PENDING_REVIEW", "IN_REVIEW", "REWORK_REQUIRED", "APPROVED"]
ReviewDecisionType = Literal["APPROVED", "REWORK_REQUIRED"]


class ReviewTaskCreate(BaseModel):
    run_id: uuid.UUID
    assignee_id: uuid.UUID
    record_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=500)


class ReviewCommentCreate(BaseModel):
    defect_type: DefectType = "OTHER"
    severity: CommentSeverity = "MINOR"
    ras_coords: list[float] | None = Field(default=None, min_length=3, max_length=3)
    content: str = Field(min_length=1, max_length=2000)
    screenshot_artifact_id: uuid.UUID | None = None


class ReviewTransferRequest(BaseModel):
    new_assignee_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=500)


class ReviewDecisionRequest(BaseModel):
    decision: ReviewDecisionType
    decision_note: str | None = Field(default=None, max_length=2000)


class ReviewCommentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    review_task_id: uuid.UUID
    author_id: uuid.UUID
    author_name: str | None = None
    defect_type: str
    severity: str
    ras_coords: list[float] | None = None
    content: str
    screenshot_artifact_id: uuid.UUID | None = None
    created_at: datetime


class ReviewTaskRead(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    record_id: uuid.UUID | None = None
    record_no: str | None = None
    volume_id: uuid.UUID | None = None
    volume_code: str | None = None
    project_id: uuid.UUID | None = None
    project_name: str | None = None
    run_triggered_by: uuid.UUID | None = None
    run_triggered_by_name: str | None = None
    submitted_by: uuid.UUID
    submitted_by_name: str | None = None
    assignee_id: uuid.UUID
    assignee_name: str | None = None
    round_no: int
    status: str
    decision_note: str | None = None
    reviewed_by: uuid.UUID | None = None
    reviewed_by_name: str | None = None
    reviewed_at: datetime | None = None
    comment_count: int = 0
    created_at: datetime


class ReviewTaskDetailRead(ReviewTaskRead):
    comments: list[ReviewCommentRead] = Field(default_factory=list)
    history_rounds: list[ReviewTaskRead] = Field(default_factory=list)


class ReviewerOptionRead(BaseModel):
    id: uuid.UUID
    username: str
    display_name: str | None = None
    department: str | None = None
    role: str


# ── Batches ──────────────────────────────────────────────────────────────────


class BatchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    project_id: uuid.UUID | None = None
    template_id: uuid.UUID
    volume_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


class BatchRunItemRead(BaseModel):
    id: uuid.UUID
    volume_id: uuid.UUID
    volume_code: str | None = None
    status: str
    review_status: str = "NONE"
    progress: float
    cache_hit_nodes: int = 0
    total_nodes: int = 0
    created_at: datetime
    finished_at: datetime | None = None


class BatchRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str | None = None
    template_id: uuid.UUID | None = None
    template_name: str | None = None
    name: str
    total_count: int
    succeeded_count: int = 0
    failed_count: int = 0
    running_count: int = 0
    cancelled_count: int = 0
    cache_hit_nodes: int = 0
    total_nodes: int = 0
    created_by: uuid.UUID
    created_by_name: str | None = None
    created_at: datetime


class BatchDetailRead(BatchRead):
    runs: list[BatchRunItemRead] = Field(default_factory=list)


class BatchRerunFailedResponse(BaseModel):
    batch_id: uuid.UUID
    rerun_count: int
    new_run_ids: list[uuid.UUID] = Field(default_factory=list)


# ── Notifications ────────────────────────────────────────────────────────────


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: uuid.UUID
    type: str
    title: str
    content: str
    link_path: str | None = None
    is_read: bool
    created_at: datetime


class UnreadCountRead(BaseModel):
    unread_count: int


class MarkAllReadResponse(BaseModel):
    marked_count: int


# ── Account Security & Admin Session Control ─────────────────────────────────


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class AdminResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=256)


class SecurityActionResponse(BaseModel):
    status: str = "ok"
    message: str


# ── Recycle Bin ──────────────────────────────────────────────────────────────

RecycleResourceType = Literal["volume", "patient", "clinical_record", "run"]


class RecycleBinItemRead(BaseModel):
    resource_type: RecycleResourceType
    id: uuid.UUID
    label: str
    subtitle: str | None = None
    project_id: uuid.UUID | None = None
    project_name: str | None = None
    owner_id: uuid.UUID | None = None
    owner_name: str | None = None
    deleted_at: datetime


class RecycleBinListRead(BaseModel):
    items: list[RecycleBinItemRead] = Field(default_factory=list)
    total: int


class RecycleBinRestoreResponse(BaseModel):
    resource_type: RecycleResourceType
    id: uuid.UUID
    restored: bool = True
    message: str


# ── System Settings & Ops Overview ───────────────────────────────────────────


class SystemSettingRead(BaseModel):
    key: str
    value: Any
    description: str | None = None
    updated_by: uuid.UUID | None = None
    updated_at: datetime | None = None


class SystemSettingsUpdateRequest(BaseModel):
    settings: dict[str, Any] = Field(default_factory=dict)


class OpsFailedRunRead(BaseModel):
    id: uuid.UUID
    volume_code: str | None = None
    error_summary: str | None = None
    created_at: datetime
    finished_at: datetime | None = None


class OpsOverviewRead(BaseModel):
    status: str
    checks: dict[str, str]
    queues: dict[str, int | None]
    storage_usage_bytes: int
    storage_file_count: int
    failed_runs_24h: list[OpsFailedRunRead] = Field(default_factory=list)
    failed_volumes_24h: int = 0
    active_runs_count: int = 0
    pending_deid_volumes_count: int = 0
    pending_reviews_count: int = 0
    urgent_sla_hours: float = 4.0
    checked_at: datetime


# ── Slimmed Consultation Messages (RECORD | PROJECT only) ────────────────────

ConsultationScopeType = Literal["RECORD", "PROJECT"]
ConsultationMsgType = Literal["TEXT", "IMAGE", "SNAPSHOT_REF"]


class ConsultationMessageCreate(BaseModel):
    scope_type: ConsultationScopeType
    scope_id: uuid.UUID
    msg_type: ConsultationMsgType = "TEXT"
    content: str = Field(min_length=1, max_length=2000)
    attachment_artifact_id: uuid.UUID | None = None


class ConsultationMessageRead(BaseModel):
    id: uuid.UUID
    scope_type: str
    scope_id: uuid.UUID
    sender_id: uuid.UUID
    sender_name: str | None = None
    sender_role: str | None = None
    msg_type: str
    content: str
    attachment_artifact_id: uuid.UUID | None = None
    attachment_caption: str | None = None
    created_at: datetime


class ConsultationMessageListRead(BaseModel):
    items: list[ConsultationMessageRead] = Field(default_factory=list)
    total: int
