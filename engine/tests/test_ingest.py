"""Unit tests for single-volume NRRD/NIfTI ingestion and header stripping."""

from __future__ import annotations

from pathlib import Path

import nibabel as nib
import nrrd
import numpy as np
import pytest

from medrecon_engine.core.exceptions import EngineError
from medrecon_engine.core.io import compute_sha256, load_nifti_float32
from medrecon_engine.deid import ingest_single_volume


def test_ingest_lps_nrrd_to_ras_and_strips_custom_headers(tmp_path: Path) -> None:
    data = np.full((32, 30, 16), -1000, dtype=np.int16)
    data[10:22, 8:20, 4:12] = 450

    header = {
        "space": "left-posterior-superior",
        "space directions": np.array(
            [
                [0.8, 0.0, 0.0],
                [0.0, 0.8, 0.0],
                [0.0, 0.0, 2.0],
            ],
            dtype=np.float64,
        ),
        "space origin": np.array([10.0, 20.0, -30.0], dtype=np.float64),
        "patient_name_secret": "SECRET_PHI_VALUE",
        "hospital_note": "PRIVATE_NOTE",
    }
    src = tmp_path / "sample_lps.nrrd"
    nrrd.write(str(src), data, header)

    res = ingest_single_volume(src, tmp_path / "out")

    assert res.source_format == "NRRD"
    assert res.raw_path.exists()
    assert res.preview_path.exists()
    assert res.spatial_meta["orientation_codes"] == "RAS"
    assert res.spatial_meta["hu_valid"] is True
    assert res.spatial_meta["shape"] == [32, 30, 16]
    assert res.raw_sha256 == compute_sha256(res.raw_path)

    # Custom key names are recorded, values are never leaked.
    report_str = str(res.deid_report)
    assert "SECRET_PHI_VALUE" not in report_str
    assert "PRIVATE_NOTE" not in report_str
    assert "patient_name_secret" in res.deid_report["stripped_header_fields"]
    assert "hospital_note" in res.deid_report["stripped_header_fields"]

    # Reload raw.nii.gz and verify canonical RAS affine and deterministic preview center.
    raw_arr, raw_aff = load_nifti_float32(res.raw_path)
    assert raw_arr.shape == (32, 30, 16)
    assert "".join(nib.aff2axcodes(raw_aff)) == "RAS"


def test_ingest_nifti_fake_hu_and_header_strip_and_determinism(tmp_path: Path) -> None:
    arr = np.linspace(0, 255, 24 * 24 * 12, dtype=np.float32).reshape((24, 24, 12))
    affine = np.diag([1.0, 1.0, 2.0, 1.0])
    img = nib.Nifti1Image(arr, affine)
    img.header["descrip"] = b"PHI_LEAK_DESC"
    img.header["aux_file"] = b"PHI_AUX"
    src = tmp_path / "fake_hu.nii.gz"
    nib.save(img, str(src))

    res1 = ingest_single_volume(src, tmp_path / "out1")
    res2 = ingest_single_volume(src, tmp_path / "out2")

    assert res1.source_format == "NIFTI"
    assert res1.spatial_meta["hu_valid"] is False
    assert res1.deid_report["warnings"]
    assert "descrip" in res1.deid_report["stripped_header_fields"]
    assert "aux_file" in res1.deid_report["stripped_header_fields"]
    assert "PHI_LEAK_DESC" not in str(res1.deid_report)
    assert res1.raw_sha256 == res2.raw_sha256
    assert compute_sha256(res1.preview_path) == compute_sha256(res2.preview_path)

    reloaded = nib.load(str(res1.raw_path))
    assert bytes(reloaded.header["descrip"]).rstrip(b"\x00") == b""
    assert bytes(reloaded.header["aux_file"]).rstrip(b"\x00") == b""


def test_ingest_int16_overflow_clamping(tmp_path: Path) -> None:
    arr = np.array(
        [[[-40000.0, -1000.0], [0.0, 40000.0]]],
        dtype=np.float32,
    ).reshape((2, 2, 1))
    src = tmp_path / "overflow.nii.gz"
    nib.save(nib.Nifti1Image(arr, np.eye(4)), str(src))

    res = ingest_single_volume(src, tmp_path / "out")
    reloaded, _ = load_nifti_float32(res.raw_path)
    assert float(np.min(reloaded)) == -32768.0
    assert float(np.max(reloaded)) == 32767.0


def test_ingest_unsupported_extension_raises(tmp_path: Path) -> None:
    bad = tmp_path / "archive.zip"
    bad.write_bytes(b"PK\x03\x04")
    with pytest.raises(EngineError) as exc_info:
        ingest_single_volume(bad, tmp_path / "out")
    assert exc_info.value.code == "UNSUPPORTED_FORMAT"
