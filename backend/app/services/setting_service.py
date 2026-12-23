"""System settings dictionary service (urgent_sla_hours, report_org_title, default_window_presets)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.governance import SystemSetting
from app.models.user import User
from app.services.audit_service import record_audit_log

DEFAULT_SETTINGS: dict[str, tuple[Any, str]] = {
    "urgent_sla_hours": (
        4,
        "加急（URGENT）重建委托单超时预警阈值（小时），默认 4 小时。",
    ),
    "report_org_title": (
        "MedRecon Studio 影像三维重建与质控工作台",
        "离线 HTML 报告页眉显示的机构/实验室抬头名称。",
    ),
    "default_window_presets": (
        {
            "bone": {"wl": 400, "ww": 1800, "label": "骨窗"},
            "lung": {"wl": -600, "ww": 1500, "label": "肺窗"},
            "soft_tissue": {"wl": 40, "ww": 400, "label": "软组织窗"},
        },
        "阅片器默认 CT 窗宽窗位预设（骨窗/肺窗/软组织窗）。",
    ),
}

ALLOWED_WRITABLE_KEYS = frozenset(DEFAULT_SETTINGS.keys())


def get_setting_value(db: Session, key: str, default: Any = None) -> Any:
    """Read a system setting from PostgreSQL with graceful fallback to built-in defaults."""
    row = db.get(SystemSetting, key)
    if row is not None:
        return row.value
    if key in DEFAULT_SETTINGS:
        return DEFAULT_SETTINGS[key][0]
    return default


def get_urgent_sla_hours(db: Session) -> float:
    """Return configured urgent SLA threshold in hours (positive number, default 4)."""
    raw = get_setting_value(db, "urgent_sla_hours", 4)
    try:
        val = float(raw)
        if val > 0:
            return val
    except (TypeError, ValueError):
        pass
    return 4.0


def get_report_org_title(db: Session) -> str:
    raw = get_setting_value(db, "report_org_title", DEFAULT_SETTINGS["report_org_title"][0])
    text = str(raw).strip() if raw is not None else ""
    return text or str(DEFAULT_SETTINGS["report_org_title"][0])


def list_settings(db: Session) -> list[dict[str, Any]]:
    """Return all system settings, merging persisted rows with built-in defaults."""
    rows = {
        row.key: row
        for row in db.execute(select(SystemSetting)).scalars().all()
    }
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for key, (default_val, default_desc) in DEFAULT_SETTINGS.items():
        seen.add(key)
        row = rows.get(key)
        if row is not None:
            items.append(
                {
                    "key": row.key,
                    "value": row.value,
                    "description": row.description or default_desc,
                    "updated_by": row.updated_by,
                    "updated_at": row.updated_at,
                }
            )
        else:
            items.append(
                {
                    "key": key,
                    "value": default_val,
                    "description": default_desc,
                    "updated_by": None,
                    "updated_at": None,
                }
            )
    for key, row in sorted(rows.items()):
        if key in seen:
            continue
        items.append(
            {
                "key": row.key,
                "value": row.value,
                "description": row.description,
                "updated_by": row.updated_by,
                "updated_at": row.updated_at,
            }
        )
    return items


def _validate_setting_value(key: str, value: Any) -> Any:
    if key == "urgent_sla_hours":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_SETTING_VALUE",
                message="urgent_sla_hours 必须为正数（小时）",
            )
        if value <= 0 or value > 720:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_SETTING_VALUE",
                message="urgent_sla_hours 取值范围必须在 (0, 720] 小时之间",
            )
        return value
    if key == "report_org_title":
        if not isinstance(value, str) or not value.strip():
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_SETTING_VALUE",
                message="report_org_title 必须为非空字符串",
            )
        return value.strip()[:160]
    if key == "default_window_presets":
        if not isinstance(value, dict) or not value:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_SETTING_VALUE",
                message="default_window_presets 必须为非空字典",
            )
        for preset_key, preset in value.items():
            if not isinstance(preset, dict) or "wl" not in preset or "ww" not in preset:
                raise AppError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    code="INVALID_SETTING_VALUE",
                    message=f"窗宽窗位预设 '{preset_key}' 必须包含 wl 与 ww 数值",
                )
        return value
    return value


def update_settings(
    db: Session,
    *,
    updates: dict[str, Any],
    current_user: User,
    ip_address: str | None = None,
) -> list[dict[str, Any]]:
    if not updates:
        return list_settings(db)

    unknown = [k for k in updates if k not in ALLOWED_WRITABLE_KEYS]
    if unknown:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="UNKNOWN_SETTING_KEY",
            message=f"不支持的系统参数键：{', '.join(unknown)}",
            detail={"allowed_keys": sorted(ALLOWED_WRITABLE_KEYS)},
        )

    now = datetime.now(UTC)
    changes: dict[str, Any] = {}
    for key, raw_val in updates.items():
        val = _validate_setting_value(key, raw_val)
        row = db.get(SystemSetting, key)
        old_val = row.value if row is not None else DEFAULT_SETTINGS[key][0]
        if row is None:
            row = SystemSetting(
                key=key,
                value=val,
                description=DEFAULT_SETTINGS[key][1],
                updated_by=current_user.id,
                updated_at=now,
            )
            db.add(row)
        else:
            row.value = val
            row.updated_by = current_user.id
            row.updated_at = now
        changes[key] = {"from": old_val, "to": val}

    record_audit_log(
        db,
        action="SYSTEM_SETTINGS_UPDATED",
        resource_type="system_setting",
        user_id=current_user.id,
        resource_id="system_settings",
        detail={"changes": changes},
        ip_address=ip_address,
    )
    db.commit()
    return list_settings(db)
