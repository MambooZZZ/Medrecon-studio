"""Backend DAG compiler wrapper translating EngineError to unified AppError(400)."""

from __future__ import annotations

from typing import Any

from fastapi import status
from medrecon_engine.core.dag import CompiledDAG, compile_dag
from medrecon_engine.core.exceptions import EngineError
from medrecon_engine.core.registry import get_default_registry

from app.core.errors import AppError


def compile_and_validate_dag(dag_definition: dict[str, Any]) -> CompiledDAG:
    """Compile and validate a DAG definition using the shared medrecon-engine compiler."""
    try:
        return compile_dag(dag_definition, get_default_registry())
    except EngineError as exc:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=exc.code,
            message=exc.message,
            detail=exc.detail,
        ) from exc
