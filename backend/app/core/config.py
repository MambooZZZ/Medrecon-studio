"""Environment-driven application configuration (no hardcoded production secrets)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://medrecon:medrecon@localhost:5432/medrecon"
    redis_url: str = "redis://localhost:6379/0"
    storage_root: str = "./data/storage"

    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = 8
    deid_salt: str

    init_admin_username: str = "admin"
    init_admin_password: str = "Admin123456!"

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    max_upload_bytes: int = 512 * 1024 * 1024  # 512 MiB per blueprint §4.1
    upload_chunk_bytes: int = 1024 * 1024

    @field_validator("jwt_secret", "deid_salt")
    @classmethod
    def _non_empty_secret(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Secret environment variable must not be empty")
        return stripped

    @property
    def storage_root_path(self) -> Path:
        raw = Path(self.storage_root)
        if raw.is_absolute():
            return raw.resolve()
        return (_REPO_ROOT / raw).resolve()

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    tmp_dir = settings.storage_root_path / ".tmp"
    os.environ.setdefault("TMPDIR", str(tmp_dir))
    return settings
