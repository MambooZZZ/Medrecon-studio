"""Operator registry and JSON Schema exporter shared by CLI and FastAPI."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from medrecon_engine.core.exceptions import EngineError
from medrecon_engine.core.types import BaseOperator


class OperatorRegistry:
    """In-memory catalog of registered pure-Python imaging operators."""

    def __init__(self) -> None:
        self._operators: dict[str, BaseOperator] = {}

    def register(self, operator: BaseOperator) -> None:
        op_id = operator.operator_id
        if op_id in self._operators:
            raise ValueError(f"Duplicate operator_id registered: {op_id}")
        self._operators[op_id] = operator

    def get(self, operator_id: str) -> BaseOperator:
        op = self._operators.get(operator_id)
        if op is None:
            raise EngineError(
                code="UNKNOWN_OPERATOR",
                message=f"未注册的算子: {operator_id}",
                detail={"operator_id": operator_id},
            )
        return op

    def all(self) -> list[BaseOperator]:
        return list(self._operators.values())

    def list_specs(self) -> list[dict[str, Any]]:
        specs: list[dict[str, Any]] = []
        for op in self._operators.values():
            specs.append(
                {
                    "operator_id": op.operator_id,
                    "version": op.version,
                    "display_name": op.display_name or op.operator_id,
                    "category": op.category or "general",
                    "description": op.description,
                    "input_spec": {k: v.value for k, v in op.input_spec.items()},
                    "output_spec": {k: v.value for k, v in op.output_spec.items()},
                    "params_schema": op.params_schema.model_json_schema(),
                    "timeout_s": int(op.timeout_s),
                }
            )
        return specs


@lru_cache(maxsize=1)
def get_default_registry() -> OperatorRegistry:
    from medrecon_engine.operators import (
        DenoiseOperator,
        HuClipOperator,
        IsotropicResampleOperator,
        MarchingCubesOperator,
        MaskLogicOperator,
        MeshDecimateAndExportOperator,
        MeshSmoothOperator,
        MorphLccOperator,
        ThresholdHuOperator,
    )

    registry = OperatorRegistry()
    for op_cls in (
        HuClipOperator,
        DenoiseOperator,
        IsotropicResampleOperator,
        ThresholdHuOperator,
        MaskLogicOperator,
        MorphLccOperator,
        MarchingCubesOperator,
        MeshSmoothOperator,
        MeshDecimateAndExportOperator,
    ):
        registry.register(op_cls())
    return registry
