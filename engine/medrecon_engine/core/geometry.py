"""Surface mesh reconstruction and safe decimation in RAS+ millimeter space."""

from __future__ import annotations

from typing import Any

import fast_simplification
import nibabel as nib
import numpy as np
import skimage.measure
import trimesh

from medrecon_engine.core.exceptions import EmptyMaskError, MeshTooDenseError

MAX_MESH_FACES = 5_000_000
DEFAULT_TARGET_MAX_FACES = 300_000


def mask_to_mesh_ras(
    mask: np.ndarray,
    affine: np.ndarray,
    *,
    max_faces: int = MAX_MESH_FACES,
) -> trimesh.Trimesh:
    """Convert a 3D binary mask in (i, j, k) order to a closed RAS+ mm Trimesh.

    - Guards against all-zero masks (EmptyMaskError / EMPTY_MASK)
    - Pads by 1 zero voxel on all 6 faces to enforce watertight boundaries
    - Calls marching_cubes without spacing; subtracts 1 and left-multiplies affine
    - Ensures outward face winding (positive volume) regardless of affine determinant sign
    """
    binary = np.asarray(mask) > 0
    if not np.any(binary):
        raise EmptyMaskError(detail={"shape": list(binary.shape)})

    padded = np.pad(binary.astype(np.uint8), pad_width=1, mode="constant", constant_values=0)
    verts_vox, faces, _, _ = skimage.measure.marching_cubes(padded, level=0.5)

    if len(faces) > max_faces:
        raise MeshTooDenseError(
            message=f"重建网格包含 {len(faces):,} 个三角面，超过上限 {max_faces:,}",
            detail={"face_count": int(len(faces)), "max_faces": int(max_faces)},
        )

    verts_vox = verts_vox - 1.0
    affine_f64 = np.asarray(affine, dtype=np.float64)
    verts_ras = nib.affines.apply_affine(affine_f64, verts_vox)

    mesh = trimesh.Trimesh(vertices=verts_ras, faces=faces, process=True)

    # Flip winding when the affine includes a reflection (det < 0)
    if float(np.linalg.det(affine_f64[:3, :3])) < 0.0:
        mesh.invert()

    # Guard against inward-facing convention from marching_cubes gradient_direction
    if mesh.is_watertight and float(mesh.volume) < 0.0:
        mesh.invert()

    return mesh


def decimate_mesh_safe(
    mesh: trimesh.Trimesh,
    max_faces: int = DEFAULT_TARGET_MAX_FACES,
    target_reduction: float | None = None,
) -> tuple[trimesh.Trimesh, dict[str, Any]]:
    """Record pre-decimation watertight volume and safely simplify if needed."""
    face_count_before = int(len(mesh.faces))
    pre_watertight = bool(mesh.is_watertight)
    pre_volume_cm3 = float(mesh.volume / 1000.0) if pre_watertight else None

    reduction = 0.0
    if target_reduction is not None and target_reduction > 0.0:
        reduction = min(float(target_reduction), 0.99)
    if face_count_before > max_faces:
        needed = 1.0 - (float(max_faces) / float(face_count_before))
        reduction = max(reduction, needed)

    if reduction > 0.0 and face_count_before > 4:
        pts = np.ascontiguousarray(mesh.vertices, dtype=np.float32)
        fcs = np.ascontiguousarray(mesh.faces, dtype=np.int32)
        pts_out, fcs_out = fast_simplification.simplify(pts, fcs, target_reduction=reduction)
        out_mesh = trimesh.Trimesh(vertices=pts_out, faces=fcs_out, process=True)
    else:
        out_mesh = mesh.copy()

    post_watertight = bool(out_mesh.is_watertight)
    post_volume_cm3 = float(out_mesh.volume / 1000.0) if post_watertight else None
    surface_area_cm2 = float(out_mesh.area / 100.0)

    metrics: dict[str, Any] = {
        "face_count_before": face_count_before,
        "face_count_after": int(len(out_mesh.faces)),
        "decimated": bool(reduction > 0.0 and face_count_before > 4),
        "target_reduction": round(reduction, 6),
        "is_watertight_before": pre_watertight,
        "is_watertight": post_watertight,
        "pre_decimation_volume_cm3": round(pre_volume_cm3, 4) if pre_volume_cm3 is not None else None,
        "volume_cm3": round(post_volume_cm3, 4) if post_volume_cm3 is not None else None,
        "surface_area_cm2": round(surface_area_cm2, 4),
    }
    return out_mesh, metrics
