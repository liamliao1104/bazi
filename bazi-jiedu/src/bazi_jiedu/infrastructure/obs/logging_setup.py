"""日志初始化。

刻意不做成"导入即配置"——库不应在被 import 时改动全局日志状态，
那会让使用方失去控制权（这是很多 SDK 的通病）。
配置工作由一个显式函数承担，由各入口（CLI / HTTP 服务）在启动时调用。

默认输出到 stdout（而不是 stderr），因为容器与云函数通常把 stdout
作为唯一的日志出口；用 stdout 可以少一层重定向配置。
"""

from __future__ import annotations

import logging
import sys
from typing import IO, Final

from .redact import install_redacting_filter

__all__ = ["configure_logging", "get_logger"]

_FORMAT: Final[str] = "%(asctime)s %(levelname)-7s %(name)s | %(message)s"
_DATEFMT: Final[str] = "%Y-%m-%d %H:%M:%S"


def configure_logging(
    level: str = "INFO",
    *,
    include_uvicorn: bool = False,
    stream: IO[str] | None = None,
) -> None:
    """配置根 logger，并挂上 PII 脱敏过滤器。

    `include_uvicorn=True` 时同时收拢 uvicorn 的 logger ——
    否则 FastAPI 适配器下会看到两套格式混在一起，读起来很痛苦。

    `stream` 默认为 stdout（容器与云函数通常只收 stdout）。
    **CLI 必须显式传 stderr**：否则日志会和 `--format json` 的报告
    混在同一条流里，管道下游拿到的就不是合法 JSON 了。
    """
    handler = logging.StreamHandler(stream=stream or sys.stdout)
    handler.setFormatter(logging.Formatter(_FORMAT, datefmt=_DATEFMT))

    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(_coerce_level(level))

    # 挂一次就够，重复调用不会叠加（install_redacting_filter 幂等）
    install_redacting_filter(root)

    if include_uvicorn:
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
            target = logging.getLogger(name)
            target.handlers = [handler]
            target.propagate = False
            target.setLevel(_coerce_level(level))


def get_logger(name: str) -> logging.Logger:
    """取一个属于本包的 logger。"""
    return logging.getLogger(f"bazi_jiedu.{name}" if not name.startswith("bazi_jiedu") else name)


def _coerce_level(level: str) -> int:
    resolved = logging.getLevelName(level.upper().strip())
    return resolved if isinstance(resolved, int) else logging.INFO
