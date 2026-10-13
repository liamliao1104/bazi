"""应用层声明的端口。

**为什么端口放在应用层，而不是像 bazi-api 那样放在领域层？**

`bazi-api` 的端口（节气时刻、太阳黄经）是**领域知识本身的依赖** ——
"算八字需要知道节气"是命理规则的一部分，所以放在领域层理所应当。

而大模型、任务表、缓存、内容审核是**用例的执行手段**，不是命理规则。
"解读一个命盘"这件事在概念上并不需要计算机或大模型存在。
把 LLM 端口塞进领域层，等于让领域层"知道世界上有大模型"，
反而破坏了它的纯净性。

所以本项目的端口全部在这里声明，由基础设施层实现、组合根注入。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from ..domain.models.report import ReadingReport, Usage

__all__ = [
    "LLMMessage",
    "LLMRequest",
    "LLMResponse",
    "LLMProvider",
    "GuardResult",
    "ContentGuard",
    "TaskRecord",
    "TaskStore",
    "ReportCache",
    "ReadingRepository",
    "Clock",
    "TASK_STATUSES",
]

# 时钟注入：大运定位、任务过期、报告时间戳都依赖"现在"。
# 注入后测试可固定时间，结果可复现。
Clock = Callable[[], datetime]


# --------------------------------------------------------------------------- #
# 大模型
# --------------------------------------------------------------------------- #

@dataclass(frozen=True, slots=True)
class LLMMessage:
    role: str      # system / user / assistant
    content: str


@dataclass(frozen=True, slots=True)
class LLMRequest:
    """一次补全请求。

    刻意只用本项目自己的数据结构，不引用任何厂商 SDK 的类型 ——
    这是"换厂商零成本"的前提。
    """

    messages: tuple[LLMMessage, ...]
    model: str
    tier: str = "flagship"
    temperature: float = 0.6
    max_tokens: int = 4096
    json_mode: bool = True
    timeout: float = 180.0


@dataclass(frozen=True, slots=True)
class LLMResponse:
    text: str
    model: str
    usage: Usage = field(default_factory=Usage)
    latency_ms: int = 0
    finish_reason: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class LLMProvider(Protocol):
    """大模型提供方。实现方负责超时、重试与计量。"""

    def complete(self, request: LLMRequest) -> LLMResponse: ...

    def ensure_ready(self) -> None:
        """确认"现在真的能生成"，不能就抛 `ConfigurationError`。

        为什么需要单独一个方法，而不是让 `complete()` 自己去报错：
        **异步接口的失败时机不一样**。HTTP 主接口是 `POST` 提交 + 轮询，
        如果缺凭据只在 `complete()` 里报错，调用方会先拿到 202 ——
        一个货真价实的成功回执 —— 然后任务在后台变成 `failed`。
        表面"接单了"，实际上每一单都会失败。

        提交前问一句，调用方就能在第一时间拿到 503，而不是一个假回执。
        同步路径（CLI / Skill）也用同一个方法，让两条路的失败语义一致。
        """


# --------------------------------------------------------------------------- #
# 内容安全
# --------------------------------------------------------------------------- #

@dataclass(frozen=True, slots=True)
class GuardResult:
    """审核结果。

    `action` 三态：pass（放行）/ rewrite（要求改写）/ block（弃用本节）。
    分级的意义在于：绝大多数命理表述只是用词过重（比如"必然"），
    改写一次就能救回来；只有真正越界的内容才需要整节弃用。
    """

    allowed: bool
    action: str = "pass"
    categories: tuple[str, ...] = ()
    violations: tuple[str, ...] = ()
    reason: str | None = None

    @property
    def needs_rewrite(self) -> bool:
        return self.action == "rewrite"

    @property
    def blocked(self) -> bool:
        return self.action == "block"


@runtime_checkable
class ContentGuard(Protocol):
    """内容安全审核。"""

    def check(self, text: str, *, section_key: str) -> GuardResult: ...


# --------------------------------------------------------------------------- #
# 任务
# --------------------------------------------------------------------------- #

TASK_STATUSES = ("queued", "running", "succeeded", "partial", "failed", "expired")


@dataclass(slots=True)
class TaskRecord:
    """异步任务的运行状态。

    可变对象：任务表在后台线程里持续更新它。真正的并发安全由
    `TaskStore` 的实现负责（内存实现用锁），调用方无需关心。
    """

    task_id: str
    chart_fingerprint: str
    cache_key: str
    requested_sections: tuple[str, ...]
    created_at: datetime
    expires_at: datetime
    status: str = "queued"
    started_at: datetime | None = None
    finished_at: datetime | None = None
    progress_done: int = 0
    progress_total: int = 0
    current_section: str | None = None
    completed_sections: tuple[str, ...] = ()
    report: ReadingReport | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)
    error: dict[str, Any] | None = None
    cached: bool = False
    # 提交时是否要求脱敏。放在任务上而不是只当请求参数，
    # 是因为脱敏必须是**整条生命周期**的属性：提交时说脱敏，
    # 之后每次查询、导出都得脱敏，否则用户一刷新就看到了原始出生信息。
    redacted: bool = False

    @property
    def percent(self) -> int:
        if self.progress_total <= 0:
            return 0
        return int(self.progress_done / self.progress_total * 100)

    def to_dict(self, *, include_report: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "taskId": self.task_id,
            "status": self.status,
            "chartFingerprint": self.chart_fingerprint,
            "progress": {
                "done": self.progress_done,
                "total": self.progress_total,
                "percent": self.percent,
                "currentSection": self.current_section,
                "completedSections": list(self.completed_sections),
            },
            "createdAt": self.created_at.isoformat(),
            "expiresAt": self.expires_at.isoformat(),
            "cached": self.cached,
            "redacted": self.redacted,
        }
        if self.started_at is not None:
            payload["startedAt"] = self.started_at.isoformat()
        if self.finished_at is not None:
            payload["finishedAt"] = self.finished_at.isoformat()
        if self.warnings:
            payload["warnings"] = list(self.warnings)
        if self.error is not None:
            payload["error"] = dict(self.error)
        if include_report and self.report is not None:
            payload["report"] = (
                self.report.to_dict_redacted() if self.redacted else self.report.to_dict()
            )
        return payload


@runtime_checkable
class TaskStore(Protocol):
    """异步任务表。

    默认内存实现，服务重启即丢 —— 这是"不落盘"定位下明确接受的取舍。
    要支持多实例或重启恢复，换成 Redis / 数据库实现即可，接口不变。
    """

    def create(self, record: TaskRecord) -> None: ...
    def get(self, task_id: str) -> TaskRecord | None: ...
    def update(self, task_id: str, **changes: Any) -> None: ...
    def purge_expired(self, now: datetime) -> int: ...


# --------------------------------------------------------------------------- #
# 报告缓存与仓储
# --------------------------------------------------------------------------- #

@runtime_checkable
class ReportCache(Protocol):
    """报告缓存（LRU + TTL）。用于同盘复用，避免重复烧 token。"""

    def get(self, key: str) -> ReadingReport | None: ...
    def put(self, key: str, report: ReadingReport) -> None: ...
    def purge_expired(self, now: datetime) -> int: ...


@runtime_checkable
class ReadingRepository(Protocol):
    """报告仓储。

    默认实现是"什么都不做"（`NullReadingRepository`）——
    服务端不落盘任何出生信息与报告内容，这是现阶段成本最低、
    合规风险最小的选择。

    将来要做历史记录或跨实例复用，实现这个协议即可：
    接口刻意以 `cache_key` 为查询主键，而不是报告 ID，
    因为"同盘复用"才是持久化的首要目的。
    """

    def save(self, report: ReadingReport, *, cache_key: str) -> None: ...
    def find_by_cache_key(self, cache_key: str) -> ReadingReport | None: ...
    def delete(self, report_id: str) -> None: ...
