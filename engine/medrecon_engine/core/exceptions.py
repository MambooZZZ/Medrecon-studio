"""Domain exceptions with readable error codes for MedRecon Studio engine."""

from __future__ import annotations

from typing import Any


class EngineError(Exception):
    """Base error carrying a stable machine-readable code and user-facing message."""

    default_code: str = "ENGINE_ERROR"
    default_message: str = "引擎执行失败"

    def __init__(
        self,
        code: str | None = None,
        message: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.code = code or self.default_code
        self.message = message or self.default_message
        self.detail: dict[str, Any] = dict(detail) if detail is not None else {}
        super().__init__(f"[{self.code}] {self.message}")


class EmptyMaskError(EngineError):
    """Raised when marching cubes or export receives an all-zero mask."""

    default_code = "EMPTY_MASK"
    default_message = "分割结果为空，请调整阈值或过滤参数"

    def __init__(
        self,
        message: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=self.default_code, message=message, detail=detail)


class MeshTooDenseError(EngineError):
    """Raised when a reconstructed mesh exceeds the safe face count limit."""

    default_code = "MESH_TOO_DENSE"
    default_message = "重建网格面数过多，请先进行去噪或增大最小连通域体积阈值"

    def __init__(
        self,
        message: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=self.default_code, message=message, detail=detail)


class VolumeTooLargeError(EngineError):
    """Raised when resampling or loading would produce an oversized volume."""

    default_code = "VOLUME_TOO_LARGE"
    default_message = "目标体数据尺寸过大，超出安全内存限制"

    def __init__(
        self,
        message: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=self.default_code, message=message, detail=detail)


class OperationCancelled(EngineError):
    """Raised cooperatively when a running execution is cancelled."""

    default_code = "OPERATION_CANCELLED"
    default_message = "任务已取消"

    def __init__(
        self,
        message: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=self.default_code, message=message, detail=detail)
