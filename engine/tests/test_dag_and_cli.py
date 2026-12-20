"""Unit tests for DAG compiler rules, built-in presets, and standalone offline CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from medrecon_engine.core.dag import compile_dag
from medrecon_engine.core.exceptions import EngineError
from medrecon_engine.core.io import save_nifti_deterministic
from medrecon_engine.core.registry import get_default_registry
from medrecon_engine.presets import PRESET_TEMPLATES, get_preset_dag


def test_registry_has_9_must_operators_with_chinese_schemas() -> None:
    specs = get_default_registry().list_specs()
    assert len(specs) == 9
    ids = {s["operator_id"] for s in specs}
    assert ids == {
        "preprocess.hu_clip",
        "preprocess.denoise",
        "preprocess.isotropic_resample",
        "segment.threshold_hu",
        "segment.mask_logic",
        "segment.morph_lcc",
        "reconstruct.marching_cubes",
        "mesh.smooth",
        "mesh.decimate_and_export",
    }
    morph_spec = next(s for s in specs if s["operator_id"] == "segment.morph_lcc")
    assert morph_spec["params_schema"]["properties"]["remove_border_axes"]["default"] == "none"


def test_both_builtin_presets_compile_cleanly() -> None:
    assert {p["template_key"] for p in PRESET_TEMPLATES} == {"ct_bone_recon", "ct_lung_recon"}
    for preset in PRESET_TEMPLATES:
        compiled = compile_dag(preset["dag_definition"])
        assert compiled.source_node_id == "input_raw"
        assert "export_1" in compiled.topo_order
        # Verify lung preset has NO hu_clip node (per blueprint v2.5)
        if preset["template_key"] == "ct_lung_recon":
            op_ids = {n.operator.operator_id for n in compiled.nodes.values()}
            assert "preprocess.hu_clip" not in op_ids
            assert compiled.nodes["lung_clean"].params["remove_border_axes"] == "xy"


def test_dag_compiler_enforces_all_5_rules() -> None:
    # Rule 1: missing volume_source
    with pytest.raises(EngineError) as exc:
        compile_dag({"nodes": [], "edges": []})
    assert exc.value.code == "INVALID_DAG"

    # Rule 2: cycle detection
    cycle_dag = {
        "nodes": [
            {"id": "src", "type": "volume_source"},
            {"id": "a", "type": "operator", "operator_id": "segment.threshold_hu"},
            {"id": "b", "type": "operator", "operator_id": "segment.morph_lcc"},
            {"id": "c", "type": "operator", "operator_id": "segment.mask_logic"},
        ],
        "edges": [
            {"source_node": "src", "source_port": "volume", "target_node": "a", "target_port": "volume"},
            {"source_node": "a", "source_port": "mask", "target_node": "c", "target_port": "mask_a"},
            {"source_node": "b", "source_port": "mask", "target_node": "c", "target_port": "mask_b"},
            {"source_node": "c", "source_port": "mask", "target_node": "b", "target_port": "mask"},
        ],
    }
    with pytest.raises(EngineError) as exc:
        compile_dag(cycle_dag)
    assert exc.value.code == "INVALID_DAG"

    # Rule 3: port type mismatch
    mismatch_dag = {
        "nodes": [
            {"id": "src", "type": "volume_source"},
            {"id": "mc", "type": "operator", "operator_id": "reconstruct.marching_cubes"},
        ],
        "edges": [
            {"source_node": "src", "source_port": "volume", "target_node": "mc", "target_port": "mask"},
        ],
    }
    with pytest.raises(EngineError) as exc:
        compile_dag(mismatch_dag)
    assert exc.value.code == "INVALID_DAG"

    # Rule 4: missing required input port
    missing_port_dag = {
        "nodes": [
            {"id": "src", "type": "volume_source"},
            {"id": "a", "type": "operator", "operator_id": "segment.threshold_hu"},
            {"id": "m", "type": "operator", "operator_id": "segment.mask_logic"},
        ],
        "edges": [
            {"source_node": "src", "source_port": "volume", "target_node": "a", "target_port": "volume"},
            {"source_node": "a", "source_port": "mask", "target_node": "m", "target_port": "mask_a"},
        ],
    }
    with pytest.raises(EngineError) as exc:
        compile_dag(missing_port_dag)
    assert exc.value.code == "INVALID_DAG"

    # Rule 5: invalid Pydantic parameter
    bad_param_dag = {
        "nodes": [
            {"id": "src", "type": "volume_source"},
            {
                "id": "r",
                "type": "operator",
                "operator_id": "preprocess.isotropic_resample",
                "params": {"target_spacing_mm": 0.1},
            },
        ],
        "edges": [
            {"source_node": "src", "source_port": "volume", "target_node": "r", "target_port": "volume"},
        ],
    }
    with pytest.raises(EngineError) as exc:
        compile_dag(bad_param_dag)
    assert exc.value.code == "INVALID_DAG"


def test_offline_cli_runs_bone_preset_end_to_end(tmp_path: Path) -> None:
    arr = np.full((32, 32, 24), -1000.0, dtype=np.float32)
    arr[4:28, 4:28, 3:21] = 40.0   # body soft tissue
    arr[10:22, 10:22, 6:18] = 600.0  # bone block
    ct_path = tmp_path / "synth_ct.nii.gz"
    save_nifti_deterministic(arr, np.eye(4), ct_path, dtype=np.int16)

    dag_path = tmp_path / "bone.json"
    dag_path.write_text(json.dumps(get_preset_dag("ct_bone_recon")), encoding="utf-8")
    out_dir = tmp_path / "cli_out"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "medrecon_engine",
            "run",
            str(dag_path),
            "--input",
            str(ct_path),
            "--out-dir",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads((out_dir / "run_report.json").read_text(encoding="utf-8"))
    assert len(report["nodes"]) == 9
    assert (out_dir / "export_1" / "mesh.stl").exists()
    assert (out_dir / "export_1" / "metrics.json").exists()
