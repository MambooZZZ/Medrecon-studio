"""Idempotently seed default ADMIN, RESEARCHER, REVIEWER, and CLINICIAN accounts."""

from __future__ import annotations

import os
import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.security import hash_password
from app.models.user import User


def seed_users() -> int:
    settings = get_settings()
    accounts = [
        (settings.init_admin_username, settings.init_admin_password, "ADMIN", "系统管理员", "信息科"),
        (
            os.environ.get("SEED_RESEARCHER_USERNAME", "researcher"),
            os.environ.get("SEED_RESEARCHER_PASSWORD", "Researcher123!"),
            "RESEARCHER",
            "李重建技师",
            "影像科",
        ),
        (
            os.environ.get("SEED_REVIEWER_USERNAME", "reviewer"),
            os.environ.get("SEED_REVIEWER_PASSWORD", "Reviewer123!"),
            "REVIEWER",
            "王质控主任",
            "影像科",
        ),
        (
            os.environ.get("SEED_CLINICIAN_USERNAME", "clinician"),
            os.environ.get("SEED_CLINICIAN_PASSWORD", "Clinician123!"),
            "CLINICIAN",
            "张委托成员",
            "胸外医工课题组",
        ),
    ]

    created = 0
    updated = 0
    skipped = 0
    session_factory = get_session_factory()
    with session_factory() as db:
        for username, password, role, display_name, department in accounts:
            existing = db.execute(
                select(User).where(User.username == username)
            ).scalar_one_or_none()
            if existing is not None:
                dirty = False
                if not existing.display_name:
                    existing.display_name = display_name
                    dirty = True
                if not existing.department:
                    existing.department = department
                    dirty = True
                if dirty:
                    db.commit()
                    print(f"[UPD] Backfilled profile for '{username}' ({display_name}, {department})")
                    updated += 1
                else:
                    print(f"[SKIP] User '{username}' already exists (role={existing.role}, active={existing.is_active})")
                    skipped += 1
                continue
            user = User(
                username=username,
                password_hash=hash_password(password),
                role=role,
                display_name=display_name,
                department=department,
                is_active=True,
            )
            db.add(user)
            db.commit()
            print(f"[OK] Created user '{username}' (role={role}, display_name={display_name})")
            created += 1

    print(f"Seed users complete: created={created}, updated={updated}, skipped={skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(seed_users())
