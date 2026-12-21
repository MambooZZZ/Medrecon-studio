"""Incremental clinical archive, projects, patients, categories, and records schema.

Revision ID: 0002_clinical_archive
Revises: 0001_initial_schema
Create Date: 2026-12-22
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_clinical_archive"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None

DEFAULT_PROJECT_ID = "00000000-0000-4000-8000-000000000001"

PRESET_CATEGORIES = (
    (
        "00000000-0000-4000-8000-000000000101",
        "rib_thorax_bone",
        "肋骨/胸廓骨骼",
        "胸部骨骼",
        "用于肋骨骨折、胸廓畸形、胸骨及胸部骨骼术前三维重建与规划。",
        10,
    ),
    (
        "00000000-0000-4000-8000-000000000102",
        "lung_nodule_parenchyma",
        "肺部结节/肺实质",
        "肺实质与气道",
        "用于肺实质提取、肺叶/结节体积量化对比与术前辅助评估。",
        20,
    ),
    (
        "00000000-0000-4000-8000-000000000103",
        "spine_vertebra",
        "脊柱椎体",
        "胸腰椎",
        "用于椎体骨折、退变及椎弓根置钉规划三维建模。",
        30,
    ),
    (
        "00000000-0000-4000-8000-000000000104",
        "clavicle_scapula",
        "肩胛/锁骨",
        "肩带骨",
        "用于锁骨与肩胛骨创伤评估及内固定方案规划。",
        40,
    ),
    (
        "00000000-0000-4000-8000-000000000105",
        "other_clinical",
        "其他部位/通用",
        "其他",
        "未归入上述专科分类的通用影像质控与三维重建任务。",
        99,
    ),
)


def upgrade() -> None:
    # 1. Domain II new tables (5 tables)
    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("department", sa.String(length=64), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "visibility",
            sa.String(length=16),
            nullable=False,
            server_default="SHARED",
        ),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_projects_code_active",
        "projects",
        ["code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "project_members",
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id"), primary_key=True, nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True, nullable=False),
        sa.Column("added_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_table(
        "patients",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("anon_code", sa.String(length=64), nullable=False),
        sa.Column("display_alias", sa.String(length=64), nullable=False),
        sa.Column("gender", sa.String(length=8), nullable=False, server_default="U"),
        sa.Column("age_group", sa.String(length=32), nullable=True),
        sa.Column("care_status", sa.String(length=32), nullable=False, server_default="ACTIVE"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_patients_anon_code_active",
        "patients",
        ["anon_code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_patients_project_id", "patients", ["project_id"])

    op.create_table(
        "clinical_categories",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("anatomy_region", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("code", name="uq_clinical_categories_code"),
    )

    op.create_table(
        "clinical_records",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("record_no", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=True),
        sa.Column("volume_id", sa.Uuid(), sa.ForeignKey("volumes.id"), nullable=True),
        sa.Column("category_id", sa.Uuid(), sa.ForeignKey("clinical_categories.id"), nullable=True),
        sa.Column("primary_run_id", sa.Uuid(), sa.ForeignKey("pipeline_runs.id"), nullable=True),
        sa.Column("requester_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("anatomy_region", sa.String(length=64), nullable=False),
        sa.Column("clinical_purpose", sa.String(length=128), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False, server_default="NORMAL"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="REQUESTED"),
        sa.Column("clinical_assessment", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("findings_markdown", sa.Text(), nullable=True),
        sa.Column("reference_plan", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_clinical_records_no_active",
        "clinical_records",
        ["record_no"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_clinical_records_project_status",
        "clinical_records",
        ["project_id", "status"],
    )

    # 2. Backward-compatible nullable/default columns on existing 0001 tables
    op.add_column("users", sa.Column("display_name", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("department", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("avatar_storage_key", sa.String(length=512), nullable=True))
    op.add_column(
        "users",
        sa.Column("preferences", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("users", sa.Column("token_valid_after", sa.DateTime(timezone=True), nullable=True))

    op.add_column(
        "volumes",
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=True),
    )
    op.create_index("ix_volumes_project_id", "volumes", ["project_id"])
    op.add_column(
        "volumes",
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patients.id"), nullable=True),
    )
    op.add_column(
        "volumes",
        sa.Column("category_id", sa.Uuid(), sa.ForeignKey("clinical_categories.id"), nullable=True),
    )
    op.add_column("volumes", sa.Column("anatomy_region", sa.String(length=64), nullable=True))
    op.add_column("volumes", sa.Column("clinical_purpose", sa.String(length=128), nullable=True))
    op.add_column(
        "volumes",
        sa.Column("priority", sa.String(length=16), nullable=False, server_default="NORMAL"),
    )
    op.add_column(
        "volumes",
        sa.Column("tags", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    op.add_column("pipeline_templates", sa.Column("description", sa.Text(), nullable=True))
    op.add_column(
        "pipeline_templates",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "pipeline_templates",
        sa.Column("tags", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    # 3. Seed default SHARED project & backfill existing volumes
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            INSERT INTO projects (id, code, name, department, description, visibility)
            VALUES (:id, 'default', '全院默认共享课题', '影像科', '系统预置全院默认共享项目空间，全员可见。', 'SHARED')
            ON CONFLICT DO NOTHING
            """
        ),
        {"id": DEFAULT_PROJECT_ID},
    )
    conn.execute(
        sa.text("UPDATE volumes SET project_id = :pid WHERE project_id IS NULL"),
        {"pid": DEFAULT_PROJECT_ID},
    )

    # 4. Seed 5 preset clinical categories
    for cid, code, name, anatomy_region, description, sort_order in PRESET_CATEGORIES:
        conn.execute(
            sa.text(
                """
                INSERT INTO clinical_categories (id, code, name, anatomy_region, description, is_active, sort_order)
                VALUES (:id, :code, :name, :anatomy_region, :description, true, :sort_order)
                ON CONFLICT (code) DO NOTHING
                """
            ),
            {
                "id": cid,
                "code": code,
                "name": name,
                "anatomy_region": anatomy_region,
                "description": description,
                "sort_order": sort_order,
            },
        )


def downgrade() -> None:
    op.drop_column("pipeline_templates", "tags")
    op.drop_column("pipeline_templates", "is_active")
    op.drop_column("pipeline_templates", "description")

    op.drop_column("volumes", "tags")
    op.drop_column("volumes", "priority")
    op.drop_column("volumes", "clinical_purpose")
    op.drop_column("volumes", "anatomy_region")
    op.drop_column("volumes", "category_id")
    op.drop_column("volumes", "patient_id")
    op.drop_index("ix_volumes_project_id", table_name="volumes")
    op.drop_column("volumes", "project_id")

    op.drop_column("users", "token_valid_after")
    op.drop_column("users", "preferences")
    op.drop_column("users", "avatar_storage_key")
    op.drop_column("users", "department")
    op.drop_column("users", "display_name")

    op.drop_index("ix_clinical_records_project_status", table_name="clinical_records")
    op.drop_index("uq_clinical_records_no_active", table_name="clinical_records")
    op.drop_table("clinical_records")

    op.drop_table("clinical_categories")

    op.drop_index("ix_patients_project_id", table_name="patients")
    op.drop_index("uq_patients_anon_code_active", table_name="patients")
    op.drop_table("patients")

    op.drop_table("project_members")

    op.drop_index("uq_projects_code_active", table_name="projects")
    op.drop_table("projects")
