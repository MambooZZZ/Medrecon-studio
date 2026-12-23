"""Clinical anatomy/disease categories dictionary service."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.clinical import ClinicalCategory
from app.models.user import User
from app.schemas.clinical import ClinicalCategoryCreate, ClinicalCategoryRead, ClinicalCategoryUpdate
from app.services.audit_service import record_audit_log

DEFAULT_CATEGORIES: tuple[tuple[str, str, str, str, str, int], ...] = (
    (
        "00000000-0000-4000-8000-000000000101",
        "rib_thorax_bone",
        "肋骨/胸廓骨骼",
        "胸部骨骼",
        "用于胸廓肋骨与胸骨的 HU 阈值提取、去床、平滑抽稀与 SPACE=RAS STL 重建导出。",
        10,
    ),
    (
        "00000000-0000-4000-8000-000000000102",
        "lung_nodule_parenchyma",
        "肺部结节/肺实质",
        "肺实质与气道",
        "用于肺实质提取、连通域清洗、掩码体积计量及 GT 3D Dice/IoU 基准对比。",
        20,
    ),
    (
        "00000000-0000-4000-8000-000000000103",
        "spine_vertebra",
        "脊柱椎体",
        "胸腰椎",
        "用于胸腰椎椎体三维重建、参数复现验证与表面网格几何核验。",
        30,
    ),
    (
        "00000000-0000-4000-8000-000000000104",
        "clavicle_scapula",
        "肩胛/锁骨",
        "肩带骨",
        "用于锁骨与肩胛骨区域三维重建、网格水密性检查及多视角存档。",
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


def ensure_default_categories(db: Session) -> None:
    """Idempotently ensure the 5 default clinical categories exist."""
    existing_codes = set(db.execute(select(ClinicalCategory.code)).scalars().all())
    added = False
    for cid, code, name, anatomy_region, description, sort_order in DEFAULT_CATEGORIES:
        if code in existing_codes:
            continue
        try:
            with db.begin_nested():
                db.add(
                    ClinicalCategory(
                        id=uuid.UUID(cid),
                        code=code,
                        name=name,
                        anatomy_region=anatomy_region,
                        description=description,
                        is_active=True,
                        sort_order=sort_order,
                    )
                )
                db.flush()
            added = True
        except IntegrityError:
            pass
    if added:
        db.commit()


def list_categories(db: Session, *, include_inactive: bool = False) -> list[ClinicalCategoryRead]:
    stmt = select(ClinicalCategory)
    if not include_inactive:
        stmt = stmt.where(ClinicalCategory.is_active.is_(True))
    rows = list(
        db.execute(stmt.order_by(ClinicalCategory.sort_order.asc(), ClinicalCategory.code.asc()))
        .scalars()
        .all()
    )
    return [ClinicalCategoryRead.model_validate(r) for r in rows]


def create_category(
    db: Session,
    *,
    payload: ClinicalCategoryCreate,
    current_user: User,
    ip_address: str | None = None,
) -> ClinicalCategoryRead:
    existing = db.execute(
        select(ClinicalCategory).where(ClinicalCategory.code == payload.code)
    ).scalar_one_or_none()
    if existing is not None:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="CATEGORY_CODE_EXISTS",
            message=f"分类编码 '{payload.code}' 已存在",
        )
    cat = ClinicalCategory(
        id=uuid.uuid4(),
        code=payload.code,
        name=payload.name.strip(),
        anatomy_region=payload.anatomy_region.strip(),
        description=payload.description.strip() if payload.description else None,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    db.add(cat)
    record_audit_log(
        db,
        action="CATEGORY_CREATED",
        resource_type="clinical_category",
        user_id=current_user.id,
        resource_id=str(cat.id),
        detail={"code": cat.code, "name": cat.name},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(cat)
    return ClinicalCategoryRead.model_validate(cat)


def update_category(
    db: Session,
    *,
    category_id: uuid.UUID,
    payload: ClinicalCategoryUpdate,
    current_user: User,
    ip_address: str | None = None,
) -> ClinicalCategoryRead:
    cat = db.execute(
        select(ClinicalCategory)
        .where(ClinicalCategory.id == category_id)
        .with_for_update()
    ).scalar_one_or_none()
    if cat is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="CATEGORY_NOT_FOUND",
            message="未找到指定的临床分类字典项",
        )

    changes: dict[str, Any] = {}
    if payload.name is not None and payload.name.strip() != cat.name:
        changes["name"] = {"from": cat.name, "to": payload.name.strip()}
        cat.name = payload.name.strip()
    if payload.anatomy_region is not None and payload.anatomy_region.strip() != cat.anatomy_region:
        changes["anatomy_region"] = payload.anatomy_region.strip()
        cat.anatomy_region = payload.anatomy_region.strip()
    if payload.description is not None:
        val = payload.description.strip() or None
        if val != cat.description:
            changes["description"] = True
            cat.description = val
    if payload.is_active is not None and payload.is_active != cat.is_active:
        changes["is_active"] = {"from": cat.is_active, "to": payload.is_active}
        cat.is_active = payload.is_active
    if payload.sort_order is not None and payload.sort_order != cat.sort_order:
        changes["sort_order"] = payload.sort_order
        cat.sort_order = payload.sort_order

    if changes:
        record_audit_log(
            db,
            action="CATEGORY_UPDATED",
            resource_type="clinical_category",
            user_id=current_user.id,
            resource_id=str(cat.id),
            detail={"code": cat.code, "changes": changes},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(cat)

    return ClinicalCategoryRead.model_validate(cat)
