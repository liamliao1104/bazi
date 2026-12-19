"""应用层声明的端口。

**为什么端口放在应用层，而不是像 bazi-paipan 那样放在领域层？**

`bazi-paipan` 的端口（节气时刻、太阳黄经）是**领域知识本身的依赖** ——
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
from typing import Any, Final, Protocol, runtime_checkable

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
    "Reservation",
    "AdmissionController",
    "AuthPolicy",
    "ANONYMOUS_IDENTITY",
    "Clock",
    "TASK_STATUSES",
]

# 时钟注入：大运定位、任务过期、报告时间戳都依赖"现在"。
# 注入后测试可固定时间，结果可复现。
Clock = Callable[[], datetime]

# 未启用鉴权时的身份键。定义在端口层而不是接口层：应用层要用它作
# 默认参数，而应用层不该 import 接口层（依赖方向只能是 interfaces → application）。
ANONYMOUS_IDENTITY: Final[str] = "anonymous"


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
    # 提交时是否要求带依据（`sections[].evidence`）。与 `redacted` 同一个道理：
    # 报告在生成时就构建好、存进这条记录，`POST` 的缓存命中响应与
    # `GET /v1/readings/{taskId}` 轮询**取自同一条记录** —— 开关不落在记录上，
    # 就会出现"首次响应 19 KB、轮询响应 78 KB"的错位，而调用方看不出原因。
    include_evidence: bool = False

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
            # 回显生效值。前端"体积没降下来"时，第一件要确认的就是这个开关
            # 到底有没有被服务端收到 —— 让它能自查，比让它来问人要快得多。
            "includeEvidence": self.include_evidence,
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
                self.report.to_dict_redacted(include_evidence=self.include_evidence)
                if self.redacted
                else self.report.to_dict(include_evidence=self.include_evidence)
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


# --------------------------------------------------------------------------- #
# 准入（鉴权后的限流与预算）
# --------------------------------------------------------------------------- #

@dataclass(frozen=True, slots=True)
class Reservation:
    """一次「先占额、后结算」的凭证。

    为什么不是"检查一下然后计数"，而要走预留/结算两步：

        检查→计数 只能防住**串行**的滥用。四个任务同时提交时，
        "检查"看到的是同一个未增长的计数，四个都会通过 —— 而每一个
        都是数万 token 的真实开销。熔断会在这一刻失守，且失守的规模
        恰好等于并发度。

        预留则是在**决定受理的同时**就把额度占掉，"还没跑完"也计入。
        跑完后用实际用量结算，多退少补。

    `handle` 是不透明的 —— 调用方拿着它结算，不必知道实现内部怎么记账。
    这样换成 Redis 实现时，调用方的代码一行都不用改。
    """

    handle: str
    identity: str
    units: int
    reserved_tokens: int


@dataclass(frozen=True, slots=True)
class AuthPolicy:
    """鉴权策略：由组合根从配置装配，路由层据此解析调用者身份。

    为什么附在服务上、而不是让路由层自己读配置：`router.handle` 是
    框架无关的内核，测试与嵌入场景会直接调用它，它不该反过来去读环境
    变量 —— 那会让"同一份请求在不同环境得到不同结果"，也让测试必须先
    去摆布全局环境。策略随服务进来，内核就只认这一个入参。
    """

    mode: str = "none"
    token: str = ""

    @property
    def enabled(self) -> bool:
        return self.mode != "none"


@runtime_checkable
class AdmissionController(Protocol):
    """准入控制：按身份的限流 + 全实例的每日 token 预算。

    两个问题、两把闸门，故意放在同一个端口里：

        限流     "某个调用方刷得太快"   → 按身份、滑动窗口
        预算     "整体额度快烧完了"     → 按实例、自然日

    它们共享同一份"当前用掉了多少"的状态。分到两个端口里，就得让两处
    各自持有一份计数，而两份计数迟早不一致。

    实现方在**超出限流**时抛 `RateLimitedError`、**预算耗尽**时抛
    `QuotaExceededError` —— 两者对调用方的动作不同（退避 vs 今天别试）。
    """

    def reserve(self, identity: str, units: int) -> Reservation:
        """占额。超限即抛错，绝不返回一个"待定"的凭证。"""
        ...

    def settle(self, reservation: Reservation, tokens: int) -> None:
        """按实际用量结算：把预留换成实耗，多退少补。"""
        ...

    def release(self, reservation: Reservation) -> None:
        """退还预留（生成没发生，例如命中缓存或任务直接失败）。"""
        ...

    def snapshot(self) -> dict[str, Any]:
        """观测快照，供 `/health` 与 `/v1/meta` 使用。"""
        ...
