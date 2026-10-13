"""领域异常体系。

每个异常都带一个稳定的 `code`，接口层据此翻译成 HTTP 状态码。
这样做的目的是：**领域层不知道 HTTP**，但仍然能表达"这类错误属于哪一类"。
状态码映射集中在 `interfaces/api/router.py`，改映射不动领域代码。
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "JieduError",
    "ConfigurationError",
    "InvalidChartError",
    "InvalidOptionError",
    "UnsupportedSectionError",
    "LLMUnavailableError",
    "LLMResponseError",
    "ContentBlockedError",
    "SectionFailedError",
    "GenerationFailedError",
    "TaskNotFoundError",
    "TaskExpiredError",
    "RateLimitedError",
]


class JieduError(Exception):
    """解读服务异常基类。"""

    code: str = "INTERNAL_ERROR"
    retryable: bool = False

    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail: dict[str, Any] = detail or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.detail:
            payload["detail"] = self.detail
        if self.retryable:
            payload["retryable"] = True
        return payload


# --------------------------------------------------------------------------- #
# 输入类
# --------------------------------------------------------------------------- #

class ConfigurationError(JieduError):
    """配置缺失或非法（例如未设置 API Key）。属于部署问题，不是调用方问题。"""

    code = "CONFIGURATION_ERROR"


class InvalidChartError(JieduError):
    """排盘结果不符合输入契约。

    契约定义见 `docs/api-contract.md` 第 2 节。校验失败时必须给出
    具体缺失的字段路径，方便调用方定位，而不是笼统地说"参数错误"。
    """

    code = "INVALID_CHART"


class InvalidOptionError(JieduError):
    """章节、策略、风格等选项取值非法。"""

    code = "INVALID_OPTION"


class UnsupportedSectionError(JieduError):
    """请求了不存在的章节 key。"""

    code = "UNSUPPORTED_SECTION"


# --------------------------------------------------------------------------- #
# 生成类
# --------------------------------------------------------------------------- #

class LLMUnavailableError(JieduError):
    """上游大模型不可用（超时、限流、5xx、网络故障）。"""

    code = "LLM_UNAVAILABLE"
    retryable = True


class LLMResponseError(JieduError):
    """大模型返回了不可用的内容（非法 JSON、字段缺失、引用幻觉）。"""

    code = "LLM_RESPONSE_INVALID"


class ContentBlockedError(JieduError):
    """输出未通过内容安全审核。"""

    code = "CONTENT_BLOCKED"


class SectionFailedError(JieduError):
    """单个章节在重试与降级之后仍然失败。

    这个异常是**可被吸收**的：章节级降级链捕获它，把该节标记为
    `unavailable`，其余章节照常返回。它不该导致整个任务失败。
    """

    code = "SECTION_FAILED"
    retryable = True


class GenerationFailedError(JieduError):
    """全部章节都失败了，整个任务无成果。"""

    code = "GENERATION_FAILED"


# --------------------------------------------------------------------------- #
# 任务类
# --------------------------------------------------------------------------- #

class TaskNotFoundError(JieduError):
    """任务不存在。"""

    code = "TASK_NOT_FOUND"


class TaskExpiredError(JieduError):
    """任务结果已过保留期被清理。"""

    code = "TASK_EXPIRED"


# --------------------------------------------------------------------------- #
# 容量类
# --------------------------------------------------------------------------- #

class RateLimitedError(JieduError):
    """当前在跑的任务已达上限，拒绝受理。

    与"排队等待"的区别很关键：排队的任务会占住连接、让调用方以为
    服务还在正常工作，而实际可能要等几分钟。**明确拒绝 + 告知何时重试**
    比让用户干等更负责，也让上游的限流更容易被发现。

    单次解读要消耗数万 token，所以这道闸门保护的是真金白银的配额。
    """

    code = "RATE_LIMITED"
    retryable = True
