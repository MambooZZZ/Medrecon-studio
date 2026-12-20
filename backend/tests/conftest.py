"""Backend integration and unit test fixtures (connects to TEST_DATABASE_URL)."""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.db import get_db
from app.core.storage import LocalVolumeStorage, get_storage
from app.main import create_app
from app.models import Base

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent


def _resolve_test_db_url() -> str:
    env_url = os.environ.get("TEST_DATABASE_URL")
    if env_url:
        return env_url
    env_file = REPO_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("TEST_DATABASE_URL="):
                return line.split("=", 1)[1].strip()
    return "postgresql+psycopg://medrecon:medrecon@localhost:5432/medrecon_test"


@pytest.fixture(scope="session")
def test_engine():
    db_url = _resolve_test_db_url()
    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    engine = create_engine(db_url, pool_pre_ping=True, future=True)
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(test_engine) -> Generator[Session, None, None]:
    # Clean all 8 tables between tests for isolation (only on medrecon_test DB).
    table_names = ", ".join(f'"{t.name}"' for t in reversed(Base.metadata.sorted_tables))
    with test_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE"))

    factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def test_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LocalVolumeStorage:
    storage_root = tmp_path / "storage"
    storage = LocalVolumeStorage(storage_root)
    storage.ensure_dirs()
    monkeypatch.setenv("STORAGE_ROOT", str(storage_root))
    get_settings.cache_clear()
    yield storage
    get_settings.cache_clear()


@pytest.fixture()
def client(
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    import app.core.db as db_mod
    import app.workers.tasks_ingest as ingest_mod

    factory = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    monkeypatch.setattr(db_mod, "_engine", test_engine)
    monkeypatch.setattr(db_mod, "_session_factory", factory)
    monkeypatch.setattr(ingest_mod, "get_session_factory", lambda: factory)
    monkeypatch.setattr(ingest_mod, "get_storage", lambda: test_storage)

    app = create_app()

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_storage] = lambda: test_storage

    with TestClient(app) as tc:
        yield tc
