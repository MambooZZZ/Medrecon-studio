"""Unit tests for LocalVolumeStorage relative-key enforcement and atomic writes."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.storage import LocalVolumeStorage, StorageError, normalize_storage_key


def test_normalize_storage_key_accepts_relative_posix() -> None:
    assert normalize_storage_key("volumes/abc/raw.nii.gz") == "volumes/abc/raw.nii.gz"
    assert normalize_storage_key("runs\\r1\\n1\\mask.nii.gz") == "runs/r1/n1/mask.nii.gz"


@pytest.mark.parametrize(
    "bad_key",
    [
        "",
        "/etc/passwd",
        "C:\\Windows\\system32\\cmd.exe",
        "../escape.txt",
        "volumes/../../escape.txt",
        "volumes/./raw.nii.gz",
        "volumes/bad\x00key",
    ],
)
def test_normalize_storage_key_blocks_traversal_and_absolute(bad_key: str) -> None:
    with pytest.raises(StorageError):
        normalize_storage_key(bad_key)


def test_local_storage_put_atomic_and_remove_dir(tmp_path: Path) -> None:
    storage = LocalVolumeStorage(tmp_path / "root")
    storage.ensure_dirs()
    assert storage.check_writable() is True

    q_key, q_dir = storage.make_quarantine_dir("up1")
    src = q_dir / "input.bin"
    src.write_bytes(b"medrecon-payload")

    dest_key = storage.put_file_atomic(src, "volumes/v1/raw.bin")
    assert dest_key == "volumes/v1/raw.bin"
    assert not src.exists()
    assert storage.exists(dest_key)
    assert storage.resolve_path(dest_key).read_bytes() == b"medrecon-payload"

    storage.remove_dir(q_key)
    assert not q_dir.exists()
