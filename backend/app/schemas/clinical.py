"""Pydantic schemas for Domain II clinical platform (projects, patients, categories, records, dashboard)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.pipeline import RunDetailRead
from app.schemas.volume import VolumeDetailRead, VolumeRead

ProjectVisibility = Literal["SHARED", "PRIVATE"]
PatientGender = Literal["M", "F", "U"]
PatientCareStatus = Literal["ACTIVE", "COMPLETED", "DISCHARGED"]  # 展示语义：处理中 | 已完成 | 已归档（兼容历史枚举）
RecordPriority = Literal["NORMAL", "URGENT"]
RecordStatus = Literal[
    "REQUESTED",
    "IMAGING_READY",
    "RECONSTRUCTING",
    "IN_REVIEW",
    "APPROVED",
    "DELIVERED",
    "CLOSED",
]
ScaleType = Literal["recon_qc_precheck", "benchmark_protocol"]


# ---------------------------------------------------------------------------
# Projects & Whitelist Members
# ---------------------------------------------------------------------------
class ProjectCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=128)
    department: str | None = Field(default=None, max_length=64)
    description: str | None = None
    visibility: ProjectVisibility = "SHARED"


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    department: str | None = Field(default=None, max_length=64)
    description: str | None = None
    visibility: ProjectVisibility | None = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    department: str | None = None
    description: str | None = None
    visibility: str
    created_by: uuid.UUID | None = None
    created_at: datetime
    member_count: int = 0
    volume_count: int = 0


class ProjectMemberAdd(BaseModel):
    user_ids: list[uuid.UUID] = Field(min_length=1)


class ProjectMemberRead(BaseModel):
    project_id: uuid.UUID
    user_id: uuid.UUID
    username: str
    display_name: str | None = None
    department: str | None = None
    role: str
    is_active: bool
    added_by: uuid.UUID | None = None
    created_at: datetime


# ---------------------------------------------------------------------------
# De-identified Patients
# ---------------------------------------------------------------------------
class PatientCreate(BaseModel):
    project_id: uuid.UUID | None = None
    anon_code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    display_alias: str = Field(min_length=1, max_length=64)
    gender: PatientGender = "U"
    age_group: str | None = Field(default=None, max_length=32)
    care_status: PatientCareStatus = "ACTIVE"
    notes: str | None = None


class PatientUpdate(BaseModel):
    display_alias: str | None = Field(default=None, min_length=1, max_length=64)
    gender: PatientGender | None = None
    age_group: str | None = Field(default=None, max_length=32)
    care_status: PatientCareStatus | None = None
    notes: str | None = None


class PatientRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str | None = None
    anon_code: str
    display_alias: str
    gender: str
    age_group: str | None = None
    care_status: str
    notes: str | None = None
    created_by: uuid.UUID | None = None
    created_at: datetime
    volume_count: int = 0
    record_count: int = 0


# ---------------------------------------------------------------------------
# Clinical Categories Dictionary
# ---------------------------------------------------------------------------
class ClinicalCategoryCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=128)
    anatomy_region: str = Field(min_length=1, max_length=64)
    description: str | None = None
    is_active: bool = True
    sort_order: int = 0


class ClinicalCategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    anatomy_region: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = None
    is_active: bool | None = None
    sort_order: int | None = None


class ClinicalCategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    anatomy_region: str
    description: str | None = None
    is_active: bool
    sort_order: int
    created_at: datetime


# ---------------------------------------------------------------------------
# Clinical Records / Reconstruction Requests & Rule-Engine Plans
# ---------------------------------------------------------------------------
class ClinicalRecordCreate(BaseModel):
    project_id: uuid.UUID | None = None
    patient_id: uuid.UUID | None = None
    volume_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    anatomy_region: str = Field(min_length=1, max_length=64)
    clinical_purpose: str = Field(min_length=1, max_length=128)
    priority: RecordPriority = "NORMAL"
    clinical_assessment: dict[str, Any] | None = None
    findings_markdown: str | None = None


class ClinicalRecordUpdate(BaseModel):
    patient_id: uuid.UUID | None = None
    volume_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    primary_run_id: uuid.UUID | None = None
    anatomy_region: str | None = Field(default=None, min_length=1, max_length=64)
    clinical_purpose: str | None = Field(default=None, min_length=1, max_length=128)
    priority: RecordPriority | None = None
    status: RecordStatus | None = None
    clinical_assessment: dict[str, Any] | None = None
    findings_markdown: str | None = None


class ClinicalRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    record_no: str
    project_id: uuid.UUID
    project_name: str | None = None
    patient_id: uuid.UUID | None = None
    patient_alias: str | None = None
    patient_anon_code: str | None = None
    volume_id: uuid.UUID | None = None
    volume_code: str | None = None
    category_id: uuid.UUID | None = None
    category_name: str | None = None
    primary_run_id: uuid.UUID | None = None
    requester_id: uuid.UUID
    requester_name: str | None = None
    anatomy_region: str
    clinical_purpose: str
    priority: str
    status: str
    sla_overdue: bool = False
    clinical_assessment: dict[str, Any] | None = None
    findings_markdown: str | None = None
    reference_plan: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class ClinicalRecordDetailRead(ClinicalRecordRead):
    volume_detail: VolumeDetailRead | None = None
    primary_run_detail: RunDetailRead | None = None


class PatientDetailRead(PatientRead):
    volumes: list[VolumeRead] = Field(default_factory=list)
    clinical_records: list[ClinicalRecordRead] = Field(default_factory=list)


class GeneratePlanRequest(BaseModel):
    channel: Literal["rule", "llm", "both"] = "rule"
    scale_type: ScaleType | None = None
    clinical_assessment: dict[str, Any] | None = None
    findings_markdown: str | None = None


# ---------------------------------------------------------------------------
# Dashboard Summary & ECharts Analytics
# ---------------------------------------------------------------------------
class DashboardTodoItem(BaseModel):
    id: str
    kind: Literal["clinical_record", "volume", "run", "volume_deid", "review_task"]
    title: str
    subtitle: str
    priority: str = "NORMAL"
    status: str
    sla_overdue: bool = False
    link_path: str
    created_at: datetime


class DashboardSummaryRead(BaseModel):
    role: str
    project_id: uuid.UUID | None = None
    accessible_volumes: int
    pending_tasks_count: int
    run_success_rate: float
    avg_cache_hit_rate: float
    total_runs: int
    total_records: int
    urgent_overdue_count: int
    todos: list[DashboardTodoItem] = Field(default_factory=list)
    recent_runs: list[dict[str, Any]] = Field(default_factory=list)


class CategoryStatItem(BaseModel):
    name: str
    count: int


class DailyTrendPoint(BaseModel):
    date: str
    volumes: int
    runs: int
    succeeded_runs: int


class StatusCountItem(BaseModel):
    status: str
    count: int


class OperatorCacheStatItem(BaseModel):
    operator_id: str
    cache_hits: int
    computed: int


class DashboardAnalyticsRead(BaseModel):
    project_id: uuid.UUID | None = None
    days: int
    category_distribution: list[CategoryStatItem] = Field(default_factory=list)
    daily_trend: list[DailyTrendPoint] = Field(default_factory=list)
    record_statuses: list[StatusCountItem] = Field(default_factory=list)
    run_statuses: list[StatusCountItem] = Field(default_factory=list)
    cache_hit_nodes: int = 0
    computed_nodes: int = 0
    cache_hit_rate: float = 0.0
    estimated_saved_seconds: float = 0.0
    by_operator: list[OperatorCacheStatItem] = Field(default_factory=list)
