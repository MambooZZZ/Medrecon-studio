"""StorageBackend protocol and LocalVolumeStorage implementation.

Enforces relative POSIX storage_key values and blocks path traversal so all
file access stays inside STORAGE_ROOT (AGENTS.md §1, blueprint v2.5 §1/§4.5).
"""

from __future__ import annotations

import errno
import os
import shutil
import tempfile
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings

_REQUIRED_SUBDIRS = (".tmp", "quarantine", "volumes", "runs", "reports")


class StorageError(ValueError):
    """Raised when a storage key violates relative-path safety constraints."""


def normalize_storage_key(key: str) -> str:
    """Validate and normalize a relative POSIX storage_key."""
    if not key or "\x00" in key:
        raise StorageError("Storage key must be non-empty and free of null bytes")
    posix = key.replace("\\", "/")
    if posix.startswith("/") or (len(posix) >= 2 and posix[1] == ":"):
        raise StorageError(f"Absolute paths are forbidden as storage keys: {key!r}")
    parts = posix.split("/")
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise StorageError(f"Invalid or traversal storage key: {key!r}")
    return "/".join(parts)


class StorageBackend(Protocol):
    """Abstraction allowing future S3/object-storage replacement without changing services."""

    def ensure_dirs(self) -> None: ...

    def resolve_path(self, key: str) -> Path: ...

    def exists(self, key: str) -> bool: ...

    def make_quarantine_dir(self, upload_id: str) -> tuple[str, Path]: ...

    def make_temp_work_dir(self, prefix: str = "work_") -> Path: ...

    def put_file_atomic(self, src_path: Path, dest_key: str) -> str: ...

    def remove_dir(self, rel_dir_key: str) -> None: ...

    def check_writable(self) -> bool: ...


class LocalVolumeStorage:
    """Filesystem StorageBackend rooted at STORAGE_ROOT."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()

    def ensure_dirs(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        for sub in _REQUIRED_SUBDIRS:
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    def resolve_path(self, key: str) -> Path:
        norm = normalize_storage_key(key)
        candidate = (self.root / norm).resolve()
        if not candidate.is_relative_to(self.root):
            raise StorageError(f"Storage key escapes STORAGE_ROOT: {key!r}")
        return candidate

    def exists(self, key: str) -> bool:
        try:
            return self.resolve_path(key).is_file()
        except StorageError:
            return False

    def make_quarantine_dir(self, upload_id: str) -> tuple[str, Path]:
        rel_key = normalize_storage_key(f"quarantine/{upload_id}")
        abs_dir = self.resolve_path(rel_key)
        abs_dir.mkdir(parents=True, exist_ok=True)
        return rel_key, abs_dir

    def make_temp_work_dir(self, prefix: str = "work_") -> Path:
        tmp_root = self.root / ".tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=prefix, dir=str(tmp_root)))

    def put_file_atomic(self, src_path: Path, dest_key: str) -> str:
        norm_key = normalize_storage_key(dest_key)
        dest_path = self.resolve_path(norm_key)
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        src = Path(src_path)
        try:
            # Fast atomic move when on the same filesystem.
            os.replace(src, dest_path)
            return norm_key
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise

        # Cross-device fallback: copy into sibling temp file then atomic replace.
        fd, tmp_name = tempfile.mkstemp(
            prefix=".tmp_",
            suffix=dest_path.suffix,
            dir=str(dest_path.parent),
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as out_f, src.open("rb") as in_f:
                shutil.copyfileobj(in_f, out_f, length=1024 * 1024)
            os.replace(tmp_path, dest_path)
            src.unlink(missing_ok=True)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return norm_key

    def remove_dir(self, rel_dir_key: str) -> None:
        target = self.resolve_path(rel_dir_key)
        if target == self.root:
            raise StorageError("Refusing to remove STORAGE_ROOT")
        if target.exists():
            shutil.rmtree(target, ignore_errors=False)

    def check_writable(self) -> bool:
        try:
            self.ensure_dirs()
            probe_dir = self.root / ".tmp"
            fd, tmp_name = tempfile.mkstemp(prefix=".health_", dir=str(probe_dir))
            os.close(fd)
            Path(tmp_name).unlink(missing_ok=True)
            return True
        except OSError:
            return False


def get_storage() -> LocalVolumeStorage:
    storage = LocalVolumeStorage(get_settings().storage_root_path)
    storage.ensure_dirs()
    return storage
