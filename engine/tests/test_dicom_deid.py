"""Unit tests for DICOM PS3.15 de-identification, primary series selection, and Zip safety."""

from __future__ import annotations

import sys
import zipfile
from datetime import datetime
from pathlib import Path

import pydicom
import pytest

from medrecon_engine.core.exceptions import EngineError
from medrecon_engine.core.io import load_nifti_float32
from medrecon_engine.deid import ingest_single_volume
from medrecon_engine.deid.dicom_deid import safe_extract_zip

# Import the standalone mock PHI generator script from repo root scripts/.
_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from make_mock_phi_dicom import MOCK_PHI_MARKERS, build_mock_phi_dicom_zip  # noqa: E402


def test_dicom_deid_zero_phi_date_shift_and_file_meta_sync(tmp_path: Path) -> None:
    zip_src = build_mock_phi_dicom_zip(tmp_path / "mock_phi.zip", num_slices=14, scout_slices=3)
    res = ingest_single_volume(zip_src, tmp_path / "out", deid_salt="unit-test-salt-123")

    assert res.source_format == "DICOM"
    assert res.raw_path.exists()
    assert res.preview_path.exists()
    assert res.deid_dicom_zip_path is not None and res.deid_dicom_zip_path.exists()
    assert res.spatial_meta["orientation_codes"] == "RAS"
    assert res.spatial_meta["hu_valid"] is True

    # Primary series has 14 slices; scout (3 slices < 10) must be recorded anonymously in skipped_series.
    report = res.deid_report
    assert report["primary_series_slice_count"] == 14
    assert len(report["skipped_series"]) == 1
    assert report["skipped_series"][0]["slice_count"] == 3
    assert report["skipped_series"][0]["reason"] == "too_few_slices"
    assert -364 <= report["date_shift_days"] <= -30

    # Ensure zero PHI plaintext in deid_report
    report_str = str(report)
    for key, marker in MOCK_PHI_MARKERS.items():
        assert marker not in report_str, f"PHI marker '{key}' leaked into deid_report!"

    # Verify HU reconstruction integrity
    vol, _ = load_nifti_float32(res.raw_path)
    assert vol.shape[2] == 14
    assert float(vol.min()) <= -900.0
    assert float(vol.max()) >= 500.0

    # Inspect every single file inside dicom_deid.zip (metadata, file_meta, private tags, raw bytes)
    orig_study_dt = datetime.strptime(MOCK_PHI_MARKERS["study_date"], "%Y%m%d")
    with zipfile.ZipFile(str(res.deid_dicom_zip_path), "r") as zf:
        names = zf.namelist()
        assert len(names) == 14
        seen_sops: set[str] = set()
        seen_studies: set[str] = set()
        for name in names:
            raw_bytes = zf.read(name)
            for key, marker in MOCK_PHI_MARKERS.items():
                assert marker.encode("utf-8") not in raw_bytes, f"Raw bytes leaked '{key}' in {name}"
            assert b"META_PRIVATE_PHI_BLOB" not in raw_bytes

            with zf.open(name) as fobj:
                ds = pydicom.dcmread(fobj)
            assert str(ds.PatientName) == "ANON"
            assert str(ds.PatientID).startswith("ANON-")
            assert "InstitutionName" not in ds
            assert "PatientBirthDate" not in ds
            assert "ReferringPhysicianName" not in ds
            assert "SeriesDescription" not in ds
            assert "PatientComments" not in ds
            assert not any(elem.tag.is_private for elem in ds.iterall())

            # file_meta checks
            assert (0x0002, 0x0016) not in ds.file_meta
            assert (0x0002, 0x0100) not in ds.file_meta
            assert (0x0002, 0x0102) not in ds.file_meta
            assert str(ds.file_meta.MediaStorageSOPInstanceUID) == str(ds.SOPInstanceUID)

            # Date shifted backward by 30..364 days
            shifted_dt = datetime.strptime(str(ds.StudyDate), "%Y%m%d")
            delta_days = (shifted_dt - orig_study_dt).days
            assert delta_days == report["date_shift_days"]
            assert -364 <= delta_days <= -30

            seen_sops.add(str(ds.SOPInstanceUID))
            seen_studies.add(str(ds.StudyInstanceUID))

        assert len(seen_sops) == 14
        assert len(seen_studies) == 1


def test_zip_slip_rejected(tmp_path: Path) -> None:
    evil_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(str(evil_zip), "w") as zf:
        zf.writestr("../escape.dcm", b"evil")
    with pytest.raises(EngineError) as exc_info:
        safe_extract_zip(evil_zip, tmp_path / "extract")
    assert exc_info.value.code == "ZIP_SLIP_DETECTED"


def test_zip_bomb_file_count_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import medrecon_engine.deid.dicom_deid as mod

    monkeypatch.setattr(mod, "MAX_ZIP_FILE_COUNT", 3)
    many_zip = tmp_path / "many.zip"
    with zipfile.ZipFile(str(many_zip), "w") as zf:
        for i in range(5):
            zf.writestr(f"f{i}.dcm", b"x")
    with pytest.raises(EngineError) as exc_info:
        safe_extract_zip(many_zip, tmp_path / "extract")
    assert exc_info.value.code == "ZIP_BOMB_DETECTED"
