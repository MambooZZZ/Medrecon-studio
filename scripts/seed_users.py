"""Idempotently seed default ADMIN, RESEARCHER, and REVIEWER accounts."""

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
        (settings.init_admin_username, settings.init_admin_password, "ADMIN"),
        (
            os.environ.get("SEED_RESEARCHER_USERNAME", "researcher"),
            os.environ.get("SEED_RESEARCHER_PASSWORD", "Researcher123!"),
            "RESEARCHER",
        ),
        (
            os.environ.get("SEED_REVIEWER_USERNAME", "reviewer"),
            os.environ.get("SEED_REVIEWER_PASSWORD", "Reviewer123!"),
            "REVIEWER",
        ),
    ]

    created = 0
    skipped = 0
    session_factory = get_session_factory()
    with session_factory() as db:
        for username, password, role in accounts:
            existing = db.execute(
                select(User).where(User.username == username)
            ).scalar_one_or_none()
            if existing is not None:
                print(f"[SKIP] User '{username}' already exists (role={existing.role}, active={existing.is_active})")
                skipped += 1
                continue
            user = User(
                username=username,
                password_hash=hash_password(password),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.commit()
            print(f"[OK] Created user '{username}' (role={role})")
            created += 1

    print(f"Seed users complete: created={created}, skipped={skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(seed_users())
