"""Generate a synthetic CT DICOM zip containing fake PHI for PS3.15 de-id demos and tests.

Creates:
- One primary CT series (default 16 slices, 64x64) with realistic body/bone/lung HU values
- One secondary scout CT series (default 3 slices < 10) to verify primary series selection
- Fake PHI fields (PatientName, PatientID, InstitutionName, AE Title, StudyDate, private tags, original UIDs)
"""

from __future__ import annotations

import argparse
import io
import zipfile
from pathlib import Path

import numpy as np
import pydicom
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, UID

MOCK_PHI_MARKERS = {
    "patient_name": "ZHANG^SAN",
    "patient_id": "HOSP-2026-998877",
    "accession_number": "ACC2026556677",
    "institution_name": "MOCK GENERAL HOSPITAL",
    "referring_physician": "DR^LI^MING",
    "ae_title": "MOCK_CT_SCANNER",
    "birth_date": "19800412",
    "study_date": "20260615",
    "series_description": "CHEST_CT_PHI_SECRET",
    "private_secret": "PRIVATE_TAG_SECRET_VALUE",
    "study_uid": "1.2.840.113619.2.55.3.20260615.10001",
    "primary_series_uid": "1.2.840.113619.2.55.3.20260615.20001",
    "secondary_series_uid": "1.2.840.113619.2.55.3.20260615.20099",
    "frame_of_ref_uid": "1.2.840.113619.2.55.3.20260615.30001",
}


def _make_ct_slice_dataset(
    *,
    pixel_hu: np.ndarray,
    slice_index: int,
    z_mm: float,
    series_uid: str,
    series_number: int,
    rows: int,
    cols: int,
    spacing_xy: tuple[float, float] = (2.0, 2.0),
    slice_thickness: float = 2.0,
) -> Dataset:
    sop_uid = f"{series_uid}.{slice_index}"
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = CTImageStorage
    meta.MediaStorageSOPInstanceUID = UID(sop_uid)
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.SourceApplicationEntityTitle = MOCK_PHI_MARKERS["ae_title"]
    meta.PrivateInformationCreatorUID = UID("1.2.840.113619.9.999")
    meta.PrivateInformation = b"META_PRIVATE_PHI_BLOB"

    ds = Dataset()
    ds.file_meta = meta
    ds.SOPClassUID = CTImageStorage
    ds.SOPInstanceUID = UID(sop_uid)
    ds.StudyInstanceUID = UID(MOCK_PHI_MARKERS["study_uid"])
    ds.SeriesInstanceUID = UID(series_uid)
    ds.FrameOfReferenceUID = UID(MOCK_PHI_MARKERS["frame_of_ref_uid"])
    ds.Modality = "CT"
    ds.SeriesNumber = series_number
    ds.InstanceNumber = slice_index

    # Fake PHI fields
    ds.PatientName = MOCK_PHI_MARKERS["patient_name"]
    ds.PatientID = MOCK_PHI_MARKERS["patient_id"]
    ds.PatientBirthDate = MOCK_PHI_MARKERS["birth_date"]
    ds.AccessionNumber = MOCK_PHI_MARKERS["accession_number"]
    ds.InstitutionName = MOCK_PHI_MARKERS["institution_name"]
    ds.ReferringPhysicianName = MOCK_PHI_MARKERS["referring_physician"]
    ds.StudyDate = MOCK_PHI_MARKERS["study_date"]
    ds.SeriesDate = MOCK_PHI_MARKERS["study_date"]
    ds.AcquisitionDate = MOCK_PHI_MARKERS["study_date"]
    ds.ContentDate = MOCK_PHI_MARKERS["study_date"]
    ds.SeriesDescription = MOCK_PHI_MARKERS["series_description"]
    ds.StudyDescription = "CHEST_STUDY_PHI_DEMO"
    ds.PatientComments = "SECRET_PATIENT_COMMENT"

    # Private creator + private PHI tag
    ds.add_new((0x0019, 0x0010), "LO", "MEDRECON_MOCK_PRIV")
    ds.add_new((0x0019, 0x1001), "LO", MOCK_PHI_MARKERS["private_secret"])

    # Geometry (LPS axial)
    ds.ImageOrientationPatient = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    ds.ImagePositionPatient = [-64.0, -64.0, z_mm]
    ds.PixelSpacing = [spacing_xy[0], spacing_xy[1]]
    ds.SliceThickness = slice_thickness

    # Pixel encoding with RescaleIntercept = -1024 so stored uint16 values are non-negative
    ds.Rows = rows
    ds.Columns = cols
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.BitsAllocated = 16
    ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 0
    ds.RescaleSlope = 1.0
    ds.RescaleIntercept = -1024.0

    stored = np.clip(np.rint(pixel_hu + 1024.0), 0, 65535).astype(np.uint16)
    ds.PixelData = stored.tobytes()
    return ds


def _build_phantom_slice(rows: int, cols: int, k: int, n_slices: int) -> np.ndarray:
    yy, xx = np.ogrid[:rows, :cols]
    cy, cx = rows / 2.0, cols / 2.0
    arr = np.full((rows, cols), -1000.0, dtype=np.float32)

    # Torso soft tissue ellipse
    body = ((xx - cx) / (cols * 0.36)) ** 2 + ((yy - cy) / (rows * 0.28)) ** 2 <= 1.0
    arr[body] = 40.0

    # Left & right lungs (real air/lung HU ~ -820)
    if 1 <= k < n_slices - 1:
        left_lung = ((xx - (cx - cols * 0.14)) / (cols * 0.11)) ** 2 + ((yy - cy) / (rows * 0.14)) ** 2 <= 1.0
        right_lung = ((xx - (cx + cols * 0.14)) / (cols * 0.11)) ** 2 + ((yy - cy) / (rows * 0.14)) ** 2 <= 1.0
        arr[left_lung | right_lung] = -820.0

    # Spine bone cylinder (HU ~ 650)
    spine = ((xx - cx) / (cols * 0.06)) ** 2 + ((yy - (cy + rows * 0.15)) / (rows * 0.06)) ** 2 <= 1.0
    arr[spine] = 650.0
    return arr


def build_mock_phi_dicom_zip(
    out_zip: Path,
    *,
    num_slices: int = 16,
    scout_slices: int = 3,
    rows: int = 64,
    cols: int = 64,
) -> Path:
    out_zip = Path(out_zip)
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(out_zip), "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for i in range(num_slices):
            hu = _build_phantom_slice(rows, cols, i, num_slices)
            ds = _make_ct_slice_dataset(
                pixel_hu=hu,
                slice_index=i + 1,
                z_mm=-16.0 + i * 2.0,
                series_uid=MOCK_PHI_MARKERS["primary_series_uid"],
                series_number=2,
                rows=rows,
                cols=cols,
            )
            buf = io.BytesIO()
            ds.save_as(buf, enforce_file_format=True)
            zf.writestr(f"series_primary/ct_{i + 1:04d}.dcm", buf.getvalue())

        for i in range(scout_slices):
            hu = np.full((rows, cols), -900.0, dtype=np.float32)
            ds = _make_ct_slice_dataset(
                pixel_hu=hu,
                slice_index=i + 1,
                z_mm=-50.0 + i * 10.0,
                series_uid=MOCK_PHI_MARKERS["secondary_series_uid"],
                series_number=1,
                rows=rows,
                cols=cols,
                slice_thickness=5.0,
            )
            buf = io.BytesIO()
            ds.save_as(buf, enforce_file_format=True)
            zf.writestr(f"series_scout/scout_{i + 1:04d}.dcm", buf.getvalue())
    return out_zip


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate mock PHI CT DICOM zip for de-id testing")
    parser.add_argument(
        "--out",
        default="datasets/mock_phi_ct.zip",
        help="Output zip path (default: datasets/mock_phi_ct.zip)",
    )
    parser.add_argument("--slices", type=int, default=16, help="Primary CT series slice count (>= 10)")
    parser.add_argument("--scout-slices", type=int, default=3, help="Secondary scout slice count (< 10)")
    args = parser.parse_args()
    out = build_mock_phi_dicom_zip(Path(args.out), num_slices=args.slices, scout_slices=args.scout_slices)
    print(f"[OK] Generated mock PHI DICOM zip: {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
