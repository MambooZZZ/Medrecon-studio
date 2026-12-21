"""Safe DICOM Zip extraction, primary CT series selection, PS3.15 de-id, and RAS+ conversion.

Per AGENTS.md §2 & §6, pydicom is strictly confined to `deid/` and ingestion tasks.
No raw PHI plaintext is ever logged or placed inside `deid_report`.
"""

from __future__ import annotations

import hashlib
import hmac
import shutil
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import nibabel as nib
import numpy as np
import pydicom
import yaml
from pydicom.dataset import Dataset
from pydicom.errors import InvalidDicomError
from pydicom.uid import UID

from medrecon_engine.core.exceptions import EngineError
from medrecon_engine.core.io import canonicalize_to_ras

MAX_SINGLE_FILE_BYTES = 512 * 1024 * 1024  # 512 MiB
MAX_TOTAL_EXTRACTED_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB
MAX_ZIP_FILE_COUNT = 2000
_CHUNK_BYTES = 1024 * 1024
_RULES_PATH = Path(__file__).resolve().parent / "rules.yaml"


@dataclass(frozen=True)
class DicomDeidResult:
    """Outputs produced by extracting and de-identifying one primary CT DICOM series."""

    volume_ras_float32: np.ndarray
    affine_ras: np.ndarray
    source_space: str
    deid_dicom_zip_path: Path
    deid_report: dict[str, Any]


def load_deid_rules(path: Path | None = None) -> dict[str, Any]:
    rules_file = path or _RULES_PATH
    loaded = yaml.safe_load(rules_file.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise EngineError(code="INVALID_DEID_RULES", message="脱敏规则配置文件格式异常")
    return loaded


def _hmac_digest_bytes(salt: str, value: str) -> bytes:
    return hmac.new(
        salt.encode("utf-8"),
        value.encode("utf-8"),
        hashlib.sha256,
    ).digest()


def _hmac_uid(salt: str, original_uid: str) -> UID:
    digest = _hmac_digest_bytes(salt, f"uid:{original_uid}")
    uid_int = int.from_bytes(digest[:16], byteorder="big", signed=False)
    return UID(f"2.25.{uid_int}")


def _hmac_anon_id(salt: str, tag_name: str, original_value: str) -> str:
    digest = _hmac_digest_bytes(salt, f"id:{tag_name}:{original_value}")
    # Keep <= 16 characters so it always satisfies DICOM VR SH (e.g. AccessionNumber).
    return f"ANON-{digest.hex()[:11].upper()}"


def _compute_date_shift_days(salt: str, seed_value: str) -> int:
    """Return a guaranteed negative shift in [-364, -30] days."""
    digest = _hmac_digest_bytes(salt, f"date_shift:{seed_value}")
    hmac_int = int.from_bytes(digest[:8], byteorder="big", signed=False)
    return -(30 + (hmac_int % 335))


def _shift_dicom_date(raw_date: str, shift_days: int) -> str | None:
    cleaned = str(raw_date).strip()
    if len(cleaned) != 8 or not cleaned.isdigit():
        return None
    try:
        dt = datetime.strptime(cleaned, "%Y%m%d")
    except ValueError:
        return None
    return (dt + timedelta(days=shift_days)).strftime("%Y%m%d")


def safe_extract_zip(zip_path: Path, extract_dir: Path) -> list[Path]:
    """Extract a zip safely with streaming byte counters, Zip Slip, and Zip Bomb checks."""
    extract_root = Path(extract_dir).resolve()
    extract_root.mkdir(parents=True, exist_ok=True)
    extracted_files: list[Path] = []
    total_bytes = 0
    file_count = 0

    try:
        zf_ctx = zipfile.ZipFile(str(zip_path), "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise EngineError(
            code="INVALID_ZIP",
            message="DICOM 压缩包损坏或格式无效",
            detail={"reason": type(exc).__name__},
        ) from exc

    with zf_ctx as zf:
        for info in zf.infolist():
            member_name = info.filename
            if info.is_dir():
                continue
            normalized = member_name.replace("\\", "/")
            if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
                raise EngineError(
                    code="ZIP_SLIP_DETECTED",
                    message="检测到非法绝对路径压缩条目，已拒绝解压",
                )
            parts = normalized.split("/")
            if ".." in parts:
                raise EngineError(
                    code="ZIP_SLIP_DETECTED",
                    message="检测到路径穿越压缩条目，已拒绝解压",
                )
            # Skip macOS metadata entries
            if any(p == "__MACOSX" for p in parts) or Path(normalized).name.startswith("._"):
                continue

            target = (extract_root / normalized).resolve()
            if not target.is_relative_to(extract_root):
                raise EngineError(
                    code="ZIP_SLIP_DETECTED",
                    message="检测到越界压缩条目，已拒绝解压",
                )

            file_count += 1
            if file_count > MAX_ZIP_FILE_COUNT:
                raise EngineError(
                    code="ZIP_BOMB_DETECTED",
                    message=f"压缩包内文件数量超过安全上限（最多 {MAX_ZIP_FILE_COUNT} 个）",
                )

            target.parent.mkdir(parents=True, exist_ok=True)
            entry_bytes = 0
            try:
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    while True:
                        chunk = src.read(_CHUNK_BYTES)
                        if not chunk:
                            break
                        entry_bytes += len(chunk)
                        total_bytes += len(chunk)
                        if entry_bytes > MAX_SINGLE_FILE_BYTES:
                            raise EngineError(
                                code="ZIP_BOMB_DETECTED",
                                message="压缩包内单个文件解压大小超过 512 MB 安全上限",
                            )
                        if total_bytes > MAX_TOTAL_EXTRACTED_BYTES:
                            raise EngineError(
                                code="ZIP_BOMB_DETECTED",
                                message="压缩包总解压大小超过 2 GB 安全上限",
                            )
                        dst.write(chunk)
            except EngineError:
                raise
            except (RuntimeError, OSError, zipfile.BadZipFile) as exc:
                raise EngineError(
                    code="INVALID_ZIP",
                    message="压缩包条目读取失败，请确认文件未损坏且未加密",
                    detail={"reason": type(exc).__name__},
                ) from exc

            extracted_files.append(target)

    return extracted_files


def _remap_uids_recursive(
    dataset: Dataset,
    remap_uid_tags: set[str],
    salt: str,
    uid_map: dict[str, UID],
) -> int:
    count = 0
    for elem in list(dataset):
        if elem.VR == "SQ" and elem.value:
            for item in elem.value:
                if isinstance(item, Dataset):
                    count += _remap_uids_recursive(item, remap_uid_tags, salt, uid_map)
        elif elem.VR == "UI" or elem.keyword in remap_uid_tags:
            if elem.keyword in remap_uid_tags and elem.value:
                raw_val = str(elem.value)
                if raw_val not in uid_map:
                    uid_map[raw_val] = _hmac_uid(salt, raw_val)
                elem.value = uid_map[raw_val]
                count += 1
    return count


def _deidentify_dataset(
    ds: Dataset,
    *,
    rules: dict[str, Any],
    salt: str,
    shift_days: int,
    uid_map: dict[str, UID],
    removed_tag_names: set[str],
    removed_file_meta_names: set[str],
    shifted_date_names: set[str],
) -> tuple[int, int]:
    """De-identify one pydicom Dataset in place. Returns (private_removed, uid_remapped)."""
    # 1) Remove file_meta sensitive tags
    if getattr(ds, "file_meta", None) is None:
        ds.file_meta = pydicom.dataset.FileMetaDataset()
    for pair in rules.get("remove_file_meta_tags", []):
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            tag = (int(pair[0]), int(pair[1]))
            if tag in ds.file_meta:
                removed_file_meta_names.add(f"({tag[0]:04X},{tag[1]:04X})")
                del ds.file_meta[tag]

    # 2) Fixed replacements (e.g., PatientName -> "ANON")
    for keyword, replacement in (rules.get("replace_fixed") or {}).items():
        if keyword in ds:
            removed_tag_names.add(str(keyword))
        setattr(ds, keyword, replacement)

    # 3) Salted HMAC anonymized IDs
    for keyword in rules.get("hmac_id_tags", []):
        if keyword in ds and str(ds.get(keyword, "")).strip():
            orig = str(ds.get(keyword))
            setattr(ds, keyword, _hmac_anon_id(salt, str(keyword), orig))
            removed_tag_names.add(str(keyword))
        elif keyword in ds:
            delattr(ds, keyword)

    # 4) Remove direct identifiers completely
    for keyword in rules.get("remove_tags", []):
        if keyword in ds:
            delattr(ds, keyword)
            removed_tag_names.add(str(keyword))

    # 5) Shift clinical dates backward by guaranteed non-zero offset
    for keyword in rules.get("shift_date_tags", []):
        if keyword in ds and str(ds.get(keyword, "")).strip():
            shifted = _shift_dicom_date(str(ds.get(keyword)), shift_days)
            if shifted is not None:
                setattr(ds, keyword, shifted)
                shifted_date_names.add(str(keyword))
            else:
                delattr(ds, keyword)
                removed_tag_names.add(str(keyword))

    # 6) Consistently remap UIDs across dataset and nested sequences
    remap_uid_tags = {str(k) for k in rules.get("remap_uid_tags", [])}
    uid_remapped = _remap_uids_recursive(ds, remap_uid_tags, salt, uid_map)

    # 7) Remove all private tags
    private_removed = 0
    if rules.get("remove_private_tags", True):
        private_removed = sum(1 for elem in ds.iterall() if elem.tag.is_private)
        ds.remove_private_tags()

    # 8) Synchronize file_meta.MediaStorageSOPInstanceUID (0002,0003) with new SOPInstanceUID
    if "SOPInstanceUID" in ds and ds.SOPInstanceUID:
        ds.file_meta.MediaStorageSOPInstanceUID = UID(str(ds.SOPInstanceUID))
    if "SOPClassUID" in ds and ds.SOPClassUID and "MediaStorageSOPClassUID" not in ds.file_meta:
        ds.file_meta.MediaStorageSOPClassUID = UID(str(ds.SOPClassUID))
    if "TransferSyntaxUID" not in ds.file_meta:
        ds.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian

    # Clear SpecificCharacterSet quirks if any text values were replaced with ASCII
    return private_removed, uid_remapped


def _pack_deterministic_zip(src_dir: Path, zip_out_path: Path) -> Path:
    zip_out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(zip_out_path), "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(src_dir.glob("*.dcm")):
            zinfo = zipfile.ZipInfo(filename=file_path.name, date_time=(1980, 1, 1, 0, 0, 0))
            zinfo.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zinfo, file_path.read_bytes())
    return zip_out_path


def _is_valid_ct_slice(ds: Dataset) -> bool:
    if str(ds.get("Modality", "")).strip().upper() != "CT":
        return False
    required = ("SeriesInstanceUID", "ImagePositionPatient", "ImageOrientationPatient", "PixelSpacing")
    if not all(attr in ds for attr in required):
        return False
    if "PixelData" not in ds:
        return False
    try:
        return len(ds.ImagePositionPatient) == 3 and len(ds.ImageOrientationPatient) == 6 and len(ds.PixelSpacing) == 2
    except Exception:
        return False


def _reconstruct_ras_volume(slices: list[Dataset]) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Sort slices along slice normal, apply HU rescale, build LPS->RAS+ affine."""
    warnings: list[str] = []
    iop = np.asarray([float(v) for v in slices[0].ImageOrientationPatient], dtype=np.float64)
    row_dir = iop[0:3]
    col_dir = iop[3:6]
    row_dir = row_dir / np.linalg.norm(row_dir)
    col_dir = col_dir / np.linalg.norm(col_dir)
    slice_normal = np.cross(row_dir, col_dir)
    normal_norm = np.linalg.norm(slice_normal)
    if normal_norm < 1e-6:
        raise EngineError(code="INVALID_DICOM_GEOMETRY", message="DICOM 图像方向余弦异常")
    slice_normal = slice_normal / normal_norm

    # Check gantry tilt
    tilt_raw = slices[0].get("GantryDetectorTilt")
    if tilt_raw is not None:
        try:
            tilt_val = abs(float(tilt_raw))
            if tilt_val > 1.0:
                warnings.append(f"检测到机架倾斜角 {tilt_val:.1f}°，几何重构可能存在轻度剪切偏差")
        except (TypeError, ValueError):
            pass

    # Sort slices by projection of ImagePositionPatient onto slice normal
    projections = [
        (float(np.dot(np.asarray(ds.ImagePositionPatient, dtype=np.float64), slice_normal)), ds)
        for ds in slices
    ]
    projections.sort(key=lambda item: item[0])
    sorted_slices = [item[1] for item in projections]
    sorted_pos = [item[0] for item in projections]

    diffs = np.diff(sorted_pos)
    if len(diffs) > 0:
        med_dz = float(np.median(np.abs(diffs)))
        if med_dz < 1e-4:
            raise EngineError(code="INVALID_DICOM_GEOMETRY", message="DICOM 切片位置重复，无法构建三维体数据")
        if np.any(np.abs(np.abs(diffs) - med_dz) > max(0.2, 0.25 * med_dz)):
            warnings.append("检测到切片层间距不一致，请核验三维比例")
        if med_dz > 3.0:
            warnings.append(f"检测到厚层 CT 扫描（层厚约 {med_dz:.2f} mm > 3.0 mm），三维重建阶梯感可能较明显")
    else:
        med_dz = float(slices[0].get("SliceThickness", 1.0) or 1.0)

    # Validate consistent image matrix dimensions
    base_rows = int(sorted_slices[0].Rows)
    base_cols = int(sorted_slices[0].Columns)
    volume_slices: list[np.ndarray] = []
    for ds in sorted_slices:
        if int(ds.Rows) != base_rows or int(ds.Columns) != base_cols:
            raise EngineError(code="INCONSISTENT_SLICE_SHAPE", message="主序列内切片矩阵尺寸不一致")
        arr = np.asarray(ds.pixel_array, dtype=np.float32)
        slope = float(ds.get("RescaleSlope", 1.0) or 1.0)
        intercept = float(ds.get("RescaleIntercept", 0.0) or 0.0)
        hu = arr * slope + intercept
        volume_slices.append(hu.T)  # (Rows, Cols) -> (Cols=i, Rows=j)

    vol_lps = np.stack(volume_slices, axis=2).astype(np.float32)  # (i, j, k)

    pixel_spacing = [float(v) for v in sorted_slices[0].PixelSpacing]
    row_spacing_mm = pixel_spacing[0]  # along col_dir (j)
    col_spacing_mm = pixel_spacing[1]  # along row_dir (i)

    ipp_first = np.asarray([float(v) for v in sorted_slices[0].ImagePositionPatient], dtype=np.float64)
    if len(sorted_slices) > 1:
        ipp_last = np.asarray([float(v) for v in sorted_slices[-1].ImagePositionPatient], dtype=np.float64)
        k_vec = (ipp_last - ipp_first) / float(len(sorted_slices) - 1)
    else:
        k_vec = slice_normal * med_dz

    lps_affine = np.eye(4, dtype=np.float64)
    lps_affine[:3, 0] = row_dir * col_spacing_mm
    lps_affine[:3, 1] = col_dir * row_spacing_mm
    lps_affine[:3, 2] = k_vec
    lps_affine[:3, 3] = ipp_first

    ras_affine = np.diag([-1.0, -1.0, 1.0, 1.0]) @ lps_affine
    canon_data, canon_affine = canonicalize_to_ras(vol_lps, ras_affine)
    return np.asarray(canon_data, dtype=np.float32), canon_affine, warnings


def ingest_dicom_zip(
    zip_path: Path,
    out_dir: Path,
    *,
    deid_salt: str,
    rules_path: Path | None = None,
) -> DicomDeidResult:
    """Extract, select primary CT series, de-identify per PS3.15, and convert to RAS+."""
    rules = load_deid_rules(rules_path)
    min_slices = int(rules.get("min_ct_slices", 10))
    out = Path(out_dir)
    extract_dir = out / "_dicom_extract"
    deid_dir = out / "_dicom_deid"
    deid_zip_path = out / "dicom_deid.zip"

    try:
        extracted_files = safe_extract_zip(zip_path, extract_dir)
        if not extracted_files:
            raise EngineError(code="EMPTY_DICOM_ZIP", message="压缩包内未找到任何有效文件")

        series_groups: dict[str, list[Dataset]] = {}
        non_ct_skipped: dict[str, int] = {}
        unreadable_count = 0

        for fpath in extracted_files:
            try:
                ds = pydicom.dcmread(str(fpath), force=False)
            except (InvalidDicomError, OSError, ValueError):
                unreadable_count += 1
                continue
            modality = str(ds.get("Modality", "UNKNOWN")).strip().upper() or "UNKNOWN"
            if not _is_valid_ct_slice(ds):
                non_ct_skipped[modality] = non_ct_skipped.get(modality, 0) + 1
                continue
            series_uid = str(ds.SeriesInstanceUID)
            series_groups.setdefault(series_uid, []).append(ds)

        eligible = [(uid, sl) for uid, sl in series_groups.items() if len(sl) >= min_slices]
        if not eligible:
            raise EngineError(
                code="NO_VALID_CT_SERIES",
                message=f"未检测到切片数 ≥ {min_slices} 的有效 CT 序列",
                detail={"found_ct_series_counts": sorted(len(v) for v in series_groups.values())},
            )

        # Deterministic tie-breaker: max slices, then lexicographically sorted UID
        eligible.sort(key=lambda item: (-len(item[1]), item[0]))
        primary_uid, primary_slices = eligible[0]

        # Record ONLY anonymous summary info in skipped_series (zero PHI / zero raw UIDs)
        skipped_series: list[dict[str, Any]] = []
        skip_idx = 1
        for uid, sl in series_groups.items():
            if uid == primary_uid:
                continue
            reason = "too_few_slices" if len(sl) < min_slices else "not_primary_series"
            skipped_series.append(
                {
                    "index": skip_idx,
                    "modality": "CT",
                    "slice_count": len(sl),
                    "reason": reason,
                }
            )
            skip_idx += 1
        for mod, cnt in sorted(non_ct_skipped.items()):
            skipped_series.append(
                {
                    "index": skip_idx,
                    "modality": mod,
                    "slice_count": cnt,
                    "reason": "non_ct_or_missing_geometry",
                }
            )
            skip_idx += 1

        # Build RAS+ HU volume from primary series slices
        ras_data, ras_affine, geom_warnings = _reconstruct_ras_volume(primary_slices)

        # Determine consistent negative date shift from primary StudyInstanceUID (never zero)
        study_seed = str(primary_slices[0].get("StudyInstanceUID", primary_uid))
        shift_days = _compute_date_shift_days(deid_salt, study_seed)
        uid_map: dict[str, UID] = {}
        removed_tag_names: set[str] = set()
        removed_file_meta_names: set[str] = set()
        shifted_date_names: set[str] = set()
        total_private_removed = 0
        total_uids_remapped = 0

        # Order slices deterministically before writing de-identified files
        iop = np.asarray([float(v) for v in primary_slices[0].ImageOrientationPatient], dtype=np.float64)
        normal = np.cross(iop[0:3], iop[3:6])
        primary_slices_sorted = sorted(
            primary_slices,
            key=lambda d: float(np.dot(np.asarray(d.ImagePositionPatient, dtype=np.float64), normal)),
        )

        deid_dir.mkdir(parents=True, exist_ok=True)
        for idx, ds in enumerate(primary_slices_sorted, start=1):
            priv_cnt, uid_cnt = _deidentify_dataset(
                ds,
                rules=rules,
                salt=deid_salt,
                shift_days=shift_days,
                uid_map=uid_map,
                removed_tag_names=removed_tag_names,
                removed_file_meta_names=removed_file_meta_names,
                shifted_date_names=shifted_date_names,
            )
            total_private_removed += priv_cnt
            total_uids_remapped += uid_cnt
            ds.save_as(str(deid_dir / f"slice_{idx:04d}.dcm"), enforce_file_format=True)

        _pack_deterministic_zip(deid_dir, deid_zip_path)

        # Never leak raw PHI values, original UIDs, or original dates in deid_report.
        deid_report: dict[str, Any] = {
            "source_format": "DICOM",
            "source_space": "LPS",
            "target_space": "RAS+",
            "profile": str(rules.get("profile", "DICOM PS3.15")),
            "primary_series_slice_count": len(primary_slices_sorted),
            "skipped_series": skipped_series,
            "unreadable_file_count": unreadable_count,
            "patient_name_token": "ANON",
            "date_shift_days": shift_days,
            "shifted_date_fields": sorted(shifted_date_names),
            "stripped_header_field_count": len(removed_tag_names),
            "stripped_header_fields": sorted(removed_tag_names),
            "stripped_file_meta_tags": sorted(removed_file_meta_names),
            "file_meta_media_uid_synced": True,
            "private_tags_removed_total": total_private_removed,
            "uid_remapped_unique_count": len(uid_map),
            "uid_remapped_occurrences": total_uids_remapped,
            "burned_in_annotation_checked": False,
            "warnings": geom_warnings,
        }

        return DicomDeidResult(
            volume_ras_float32=ras_data,
            affine_ras=ras_affine,
            source_space="LPS",
            deid_dicom_zip_path=deid_zip_path,
            deid_report=deid_report,
        )
    finally:
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        if deid_dir.exists():
            shutil.rmtree(deid_dir, ignore_errors=True)
