"""Core contracts for operators, artifact types, and execution context."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel


class ArtifactType(StrEnum):
    """Canonical artifact types shared across DAG compilation and execution."""

    CT_VOLUME_HU = "CT_VOLUME_HU"
    MASK_LABEL = "MASK_LABEL"
    MESH_STL = "MESH_STL"
    METRICS_JSON = "METRICS_JSON"
    SCREENSHOT_PNG = "SCREENSHOT_PNG"
    REPORT_HTML = "REPORT_HTML"
    DICOM_ZIP = "DICOM_ZIP"


class ExecutionContext(Protocol):
    """Runtime services injected into an operator without coupling to Web/DB/Queue."""

    work_dir: Path
    logger: logging.Logger

    def report_progress(self, fraction: float, message: str = "") -> None: ...

    def check_cancelled(self) -> None: ...


class BaseOperator(ABC):
    """Abstract base class for pure-Python imaging operators."""

    operator_id: str
    version: str
    display_name: str = ""
    category: str = ""
    description: str = ""
    input_spec: dict[str, ArtifactType]
    output_spec: dict[str, ArtifactType]
    params_schema: type[BaseModel]
    timeout_s: int = 600

    @abstractmethod
    def run(
        self,
        inputs: dict[str, Path],
        params: BaseModel,
        ctx: ExecutionContext,
    ) -> dict[str, Path]:
        """Execute the operator and return mapping from output port name to file path."""
        raise NotImplementedError
