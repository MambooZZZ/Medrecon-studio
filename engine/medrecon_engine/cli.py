"""Standalone offline CLI for medrecon-engine (zero Web/DB/Redis dependencies)."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

from medrecon_engine.core.dag import compile_dag
from medrecon_engine.core.metrics import compute_artifact_metrics
from medrecon_engine.core.registry import get_default_registry
from medrecon_engine.presets import get_preset_dag


class _CliExecutionContext:
    def __init__(self, work_dir: Path, logger: logging.Logger) -> None:
        self.work_dir = work_dir
        self.logger = logger

    def report_progress(self, fraction: float, message: str = "") -> None:
        if message:
            self.logger.info("  [%3.0f%%] %s", fraction * 100.0, message)

    def check_cancelled(self) -> None:
        return None


def run_dag_offline(dag_path: Path, input_path: Path, out_dir: Path) -> dict[str, Any]:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    logger = logging.getLogger("medrecon_engine.cli")

    dag_def = json.loads(Path(dag_path).read_text(encoding="utf-8"))
    compiled = compile_dag(dag_def, get_default_registry())

    out_root = Path(out_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    input_file = Path(input_path).resolve()
    if not input_file.is_file():
        raise FileNotFoundError(f"Input CT file not found: {input_file}")

    outputs: dict[tuple[str, str], Path] = {(compiled.source_node_id, "volume"): input_file}
    node_reports: list[dict[str, Any]] = []
    total_t0 = time.perf_counter()

    for node_id in compiled.topo_order:
        cnode = compiled.nodes[node_id]
        op = cnode.operator
        node_dir = out_root / node_id
        node_dir.mkdir(parents=True, exist_ok=True)

        inputs = {
            port: outputs[(edge.source_node, edge.source_port)]
            for port, edge in compiled.input_edges[node_id].items()
        }
        ctx = _CliExecutionContext(work_dir=node_dir, logger=logger)
        logger.info("Running node '%s' (%s v%s)", node_id, op.operator_id, op.version)
        t0 = time.perf_counter()
        result_paths = op.run(inputs, op.params_schema.model_validate(cnode.params), ctx)
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        port_metrics: dict[str, Any] = {}
        for port, path in result_paths.items():
            outputs[(node_id, port)] = path
            port_metrics[port] = {
                "path": str(path),
                "artifact_type": op.output_spec[port].value,
                "metrics": compute_artifact_metrics(op.output_spec[port], path),
            }
        node_reports.append(
            {
                "node_id": node_id,
                "operator_id": op.operator_id,
                "version": op.version,
                "duration_ms": duration_ms,
                "outputs": port_metrics,
            }
        )

    total_ms = round((time.perf_counter() - total_t0) * 1000.0, 2)
    report = {
        "input": str(input_file),
        "dag": str(Path(dag_path).resolve()),
        "total_duration_ms": total_ms,
        "nodes": node_reports,
    }
    report_path = out_root / "run_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Pipeline completed in %.2f s -> %s", total_ms / 1000.0, report_path)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="medrecon_engine", description="MedRecon Studio offline engine CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Run a DAG JSON file offline on a NIfTI CT volume")
    run_p.add_argument("dag", type=Path, help="Path to DAG JSON definition")
    run_p.add_argument("--input", type=Path, required=True, help="Input RAS+ CT .nii/.nii.gz file")
    run_p.add_argument("--out-dir", type=Path, required=True, help="Output directory")

    sub.add_parser("list-operators", help="Print registered operators as JSON")

    preset_p = sub.add_parser("export-preset", help="Export a built-in preset DAG JSON")
    preset_p.add_argument("template_key", choices=["ct_bone_recon", "ct_lung_recon"])
    preset_p.add_argument("out_file", type=Path)

    args = parser.parse_args(argv)
    if args.command == "list-operators":
        print(json.dumps(get_default_registry().list_specs(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "export-preset":
        dag_def = get_preset_dag(args.template_key)
        args.out_file.parent.mkdir(parents=True, exist_ok=True)
        args.out_file.write_text(json.dumps(dag_def, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Exported preset '{args.template_key}' -> {args.out_file}")
        return 0
    if args.command == "run":
        run_dag_offline(args.dag, args.input, args.out_dir)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
