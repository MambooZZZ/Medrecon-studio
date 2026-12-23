"""Incremental QC review, batches, notifications, consultation, and governance schema.

Revision ID: 0003_qc_collab_governance
Revises: 0002_clinical_archive
Create Date: 2026-12-23
"""

from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_qc_collab_governance"
down_revision = "0002_clinical_archive"
branch_labels = None
depends_on = None

DEFAULT_SYSTEM_SETTINGS = (
    (
        "urgent_sla_hours",
        4,
        "加急（URGENT）重建委托单超时预警阈值（小时），默认 4 小时。",
    ),
    (
        "report_org_title",
        "MedRecon Studio 影像三维重建与质控工作台",
        "离线 HTML 报告页眉显示的机构/实验室抬头名称。",
    ),
    (
        "default_window_presets",
        {
            "bone": {"wl": 400, "ww": 1800, "label": "骨窗"},
            "lung": {"wl": -600, "ww": 1500, "label": "肺窗"},
            "soft_tissue": {"wl": 40, "ww": 400, "label": "软组织窗"},
        },
        "阅片器默认 CT 窗宽窗位预设（骨窗/肺窗/软组织窗）。",
    ),
)


def upgrade() -> None:
    # 1. Domain IV: batches (created before pipeline_runs.batch_id FK)
    op.create_table(
        "batches",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("template_id", sa.Uuid(), sa.ForeignKey("pipeline_templates.id"), nullable=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("total_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_batches_project_id", "batches", ["project_id"])

    # 2. Backward-compatible columns on pipeline_runs
    op.add_column(
        "pipeline_runs",
        sa.Column("batch_id", sa.Uuid(), sa.ForeignKey("batches.id"), nullable=True),
    )
    op.create_index("ix_pipeline_runs_batch_id", "pipeline_runs", ["batch_id"])
    op.add_column(
        "pipeline_runs",
        sa.Column(
            "review_status",
            sa.String(length=32),
            nullable=False,
            server_default="NONE",
        ),
    )

    # 3. Domain III: review_tasks, review_comments, consultation_messages (slimmed Positioning A)
    op.create_table(
        "review_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("pipeline_runs.id"), nullable=False),
        sa.Column("record_id", sa.Uuid(), sa.ForeignKey("clinical_records.id"), nullable=True),
        sa.Column("submitted_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assignee_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="PENDING_REVIEW",
        ),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_review_tasks_run_round", "review_tasks", ["run_id", "round_no"])
    op.create_index("ix_review_tasks_assignee_status", "review_tasks", ["assignee_id", "status"])

    op.create_table(
        "review_comments",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "review_task_id",
            sa.Uuid(),
            sa.ForeignKey("review_tasks.id"),
            nullable=False,
        ),
        sa.Column("author_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("defect_type", sa.String(length=32), nullable=False, server_default="OTHER"),
        sa.Column("severity", sa.String(length=32), nullable=False, server_default="MINOR"),
        sa.Column("ras_coords", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "screenshot_artifact_id",
            sa.Uuid(),
            sa.ForeignKey("artifacts.id"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_review_comments_task_id", "review_comments", ["review_task_id"])

    op.create_table(
        "consultation_messages",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("scope_type", sa.String(length=16), nullable=False),
        sa.Column("scope_id", sa.Uuid(), nullable=False),
        sa.Column("sender_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("msg_type", sa.String(length=16), nullable=False, server_default="TEXT"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "attachment_artifact_id",
            sa.Uuid(),
            sa.ForeignKey("artifacts.id"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_consultation_messages_scope",
        "consultation_messages",
        ["scope_type", "scope_id", "created_at"],
    )

    # 4. Domain IV: notifications & system_settings
    op.create_table(
        "notifications",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("link_path", sa.String(length=255), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_notifications_user_read_created",
        "notifications",
        ["user_id", "is_read", "created_at"],
    )

    op.create_table(
        "system_settings",
        sa.Column("key", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    # 5. Idempotent seed of default system_settings
    conn = op.get_bind()
    for key, value, description in DEFAULT_SYSTEM_SETTINGS:
        conn.execute(
            sa.text(
                """
                INSERT INTO system_settings (key, value, description)
                VALUES (:key, CAST(:val AS jsonb), :desc)
                ON CONFLICT (key) DO NOTHING
                """
            ),
            {"key": key, "val": json.dumps(value, ensure_ascii=False), "desc": description},
        )


def downgrade() -> None:
    op.drop_table("system_settings")
    op.drop_index("ix_notifications_user_read_created", table_name="notifications")
    op.drop_table("notifications")
    op.drop_index("ix_consultation_messages_scope", table_name="consultation_messages")
    op.drop_table("consultation_messages")
    op.drop_index("ix_review_comments_task_id", table_name="review_comments")
    op.drop_table("review_comments")
    op.drop_index("ix_review_tasks_assignee_status", table_name="review_tasks")
    op.drop_index("ix_review_tasks_run_round", table_name="review_tasks")
    op.drop_table("review_tasks")

    op.drop_column("pipeline_runs", "review_status")
    op.drop_index("ix_pipeline_runs_batch_id", table_name="pipeline_runs")
    op.drop_column("pipeline_runs", "batch_id")

    op.drop_index("ix_batches_project_id", table_name="batches")
    op.drop_table("batches")
