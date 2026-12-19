"""应用层门面：解读用例的唯一入口。

`ReadingService` 是整个系统的**唯一门面**。REST、CLI、Skill、
未来的小程序后端都调用它，因此行为完全一致 ——
不存在"某个入口算得不一样"的问题。

编排流程：

    1. 契约校验 + 命盘指纹
    2. 幂等检查（clientRequestId）
    3. 缓存查询（同盘复用，命中即零成本返回）
    4. 确定性推导 → 证据包
    5. 章节预检（必需事实缺失的章节直接标不可用，**不浪费一次 LLM 调用**）
    6. 选择生成策略并执行
    7. 组装报告（含免责声明、口径清单、token 计量）
    8. 写缓存 / 可选落仓储
"""

from __future__ import annotations

import hashlib
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Any, Final

from ..domain.constants import (
    CONVENTION_VERSION,
    PROMPT_VERSION,
    SECTION_SCHEMA_VERSION,
    SUPPORTED_AUDIENCES,
    SUPPORTED_LENGTHS,
)
from ..domain.conventions import (
    DEFAULT_REPORT_CONVENTIONS,
    ConventionRef,
    resolve_conventions,
)
from ..domain.errors import (
    ConfigurationError,
    GenerationFailedError,
    RateLimitedError,
    TaskExpiredError,
    TaskNotFoundError,
)
from ..domain.inference import InferenceRegistry
from ..domain.models.chart_view import ChartView, chart_view_from_dict
from ..domain.models.evidence import EvidenceBundle
from ..domain.models.report import (
    DISCLAIMER_TEXT,
    Disclaimer,
    ReadingReport,
    ReportMeta,
    SectionResult,
    new_report_id,
)
from ..domain.sections import ReadingSection, SectionRegistry, compute_layers
from .dto import ReadingRequest
from .ports import (
    ANONYMOUS_IDENTITY,
    AdmissionController,
    AuthPolicy,
    Clock,
    ContentGuard,
    LLMProvider,
    ReadingRepository,
    ReportCache,
    Reservation,
    TaskRecord,
    TaskStore,
)
from .runner import BackgroundRunner
from .strategies import (
    GenerationDeps,
    GenerationJob,
    NullProgressSink,
    StrategyOutcome,
    StrategyRegistry,
    default_strategy_registry,
)

__all__ = [
    "ReadingService",
    "create_default_service",
    "build_cache_key",
    "estimate_duration_seconds",
]

# 单节耗时基准（秒）。分段策略是**同层并发、层间串行**，
# 所以总耗时约等于"层数 × 单节耗时"，而不是"节数 × 单节耗时 ÷ 并发度"。
# 这个估算只用于给调用方一个"大概等多久"的预期，不参与任何业务判断。
_PER_SECTION_SECONDS: Final[dict[str, int]] = {"brief": 8, "standard": 15, "detailed": 26}
_ESTIMATE_OVERHEAD_SECONDS: Final[int] = 3

# 提供方标识 → 对外展示名。报告里的 `generatedBy.provider` 用它。
# `mock` 的措辞刻意难听：这份报告的内容**完全是无意义的填充**，
# 唯一正确的处置是让人一眼看出"这不是真的"。
# 写成"测试模式"之类的中性说法，反而会被当成一种正式档位。
_PROVIDER_LABELS: Final[dict[str, str]] = {
    "zhipu": "智谱AI GLM",
    "mock": "离线假模型（内容为占位文本，无实际意义）",
    "none": "无可用模型（凭据缺失或不可用）",
}


def _provider_label(provider: str) -> str:
    """把提供方标识翻成展示名。

    未知取值原样透出，**不要兜底成"智谱AI GLM"**：将来接了别的厂商，
    兜底会把它的报告标成智谱产出的 —— 出处造假比留一个生僻字符串更糟。
    """
    return _PROVIDER_LABELS.get(provider, provider)


def _repeat(error: ConfigurationError) -> Callable[[], ConfigurationError]:
    """把一条已构造好的配置错误变成可反复抛出的工厂。

    每次抛**新建的对象**，而不是同一个实例：异常对象被抛第二次时，
    它的 `__traceback__` 还挂着上一次的堆栈，排查的人会顺着一条
    指向别处的调用链找下去。
    """
    message = error.message
    detail = dict(error.detail or {})

    def factory() -> ConfigurationError:
        return ConfigurationError(message, detail=dict(detail))

    return factory


def _unusable_facts(bundle: EvidenceBundle) -> tuple[str, ...]:
    """声明了"没有可用内容"的事实（`Fact.usable=False`），写进报告的缺失清单。

    它们与"上游排盘结果没提供"在读者眼里是同一件事：这个维度讲不了。
    写进 `meta.missingFacts` 之后，调用方不必去翻某一节的 unavailable 原因，
    就知道少了什么、是哪条事实、叫什么名字 —— 而"报告里少了一块"
    恰恰是最容易被当成正常输出放过去的问题。
    """
    return tuple(
        f"{fact.label}（{fact.id}：无可用内容）"
        for _, fact in sorted(bundle.facts.items())
        if not fact.usable
    )


def _provider_key(provider: LLMProvider, configured: str) -> str:
    """确定"这次到底是哪个提供方在生成"。

    以**实际装配进来的对象**为准，配置只是退路。两者确实会不一致，
    而且不一致的方式很隐蔽：`create_default_service(llm=MockLLMProvider())`
    是测试与嵌入方最顺手的注入方式，此时配置里仍是默认的 `zhipu`。
    按配置报出处，一份假模型生成的报告就会声称出自真实模型 ——
    而"结构全真、只有内容是编的、出处写得很正式"恰恰是最难发现的一类故障。
    """
    return str(getattr(provider, "provider_id", "") or configured)


class _TaskProgressSink:
    """把章节进度写回任务表。

    放在模块级而不是在 `_run_task` 内部定义：每次调用都新建一个类
    既浪费也让栈更难读，而且它本来就不捕获循环变量。

    **自带一把锁**：`section_finished` 是"读-改-写"
    （读当前完成数 → 加一 → 写回），而它会被同层的多个生成线程
    同时调用。没有这把锁就会出现丢更新 —— 同层三节同时结束，
    任务表里可能只记了一节完成，进度条卡在 33%。
    任务表自己的锁保护的是字典结构，管不到这个跨调用的自增语义。
    """

    __slots__ = ("_tasks", "_task_id", "_lock")

    def __init__(self, tasks: TaskStore, task_id: str) -> None:
        self._tasks = tasks
        self._task_id = task_id
        self._lock = threading.Lock()

    def section_started(self, key: str, label: str, index: int, total: int) -> None:
        self._tasks.update(self._task_id, current_section=key, progress_total=total)

    def section_finished(self, result: SectionResult) -> None:
        with self._lock:
            record = self._tasks.get(self._task_id)
            done = (record.progress_done if record else 0) + 1
            completed = list(record.completed_sections if record else ())
            completed.append(result.key)
            self._tasks.update(
                self._task_id,
                progress_done=done,
                completed_sections=tuple(completed),
                current_section=None,
            )


def build_cache_key(
    *,
    chart_fingerprint: str,
    section_keys: tuple[str, ...],
    audience: str,
    length: str,
    strategy: str,
    show_verdicts: bool,
    include_terms: bool,
    model: str,
) -> str:
    """构造报告缓存键。

    **三个版本常量必须参与进来**（提示词 / 口径 / 报告结构）。
    理由：如果改了提示词或口径却不升版本，缓存里按旧口径生成的报告
    会被当作新请求的结果返回给用户 —— 用户拿到的是"过期口径"的结论。
    这是最隐蔽也最危险的一类 bug，用版本号把它变成不可能。

     `strategy` 与 `model` 同样入键：分段与两阶段产出的报告在全局一致性上
    不同，旗舰档与降级档的质量也不同，混用会让用户拿到与请求不符的东西。

     `include_evidence` 反过来**刻意不入键**：它只影响出站序列化，不改变生成
     内容，两个请求可以共用同一份报告 —— 带不带依据是同一份内容的两种呈现。
     把它加进来，同一份命盘会因为"要不要带证据"各生成一次，白烧一遍 token。
     """
    material = "|".join(
        [
            chart_fingerprint,
            ",".join(sorted(section_keys)),
            audience,
            length,
            strategy,
            "1" if show_verdicts else "0",
            "1" if include_terms else "0",
            model,
            PROMPT_VERSION,
            CONVENTION_VERSION,
            SECTION_SCHEMA_VERSION,
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def estimate_duration_seconds(sections: tuple[ReadingSection, ...], length: str) -> int:
    """粗略估算一次解读要等多久。

    分段与两阶段策略都是"同层并发、层间串行"，
    所以时间约等于 **层数 × 单节耗时**，而不是"节数 × 单节耗时 ÷ 并发度"。
    六个章节的依赖图是 3 层，因此并行度带来的收益是 6→3，
    上限就在层数上，再调大并发也不会更快。

    仅用于给调用方一个预期（前端显示"预计 45 秒"），
    不参与任何业务判断，估算不准不会造成错误。
    """
    if not sections:
        return _ESTIMATE_OVERHEAD_SECONDS
    per_section = _PER_SECTION_SECONDS.get(length, 15)
    return len(compute_layers(sections)) * per_section + _ESTIMATE_OVERHEAD_SECONDS


def _preflight(section: ReadingSection, bundle: EvidenceBundle) -> str | None:
    """章节预检：返回不可用的原因，可用则返回 None。

    这一步能在调用模型**之前**就判定某节做不出来，直接省掉一次
    注定失败的请求。对"数据不全"的排盘结果尤其重要 ——
    否则会把 token 花在让模型复述"数据不足"上。

    三档判据，缺一不可：

        1. 必需事实**不存在** —— 上游没算出来
        2. 必需事实存在、但**声明了自己没有内容**（`usable=False`）——
           结构在、内容空，例如排盘未覆盖近期流年时的 `luck.annuals`
        3. 本节引用的**全部事实**都取不到 —— 整节无依据

    第 2 档是补上的：只判"存在与否"时，一条 `{"items": []}` 的事实
    会大摇大摆通过预检，然后被注入提示词让模型去写 —— 而它没有任何
    可写的东西。判据从"有没有"延伸到"里面有没有东西"，这两件事
    在事实层本就是分开的（见 `Fact.usable`）。
    """
    missing_required = [
        fact_id for fact_id in section.required_facts if bundle.get(fact_id) is None
    ]
    if missing_required:
        return f"缺少本节必需的事实：{'、'.join(missing_required)}"

    empty_required = [
        fact_id
        for fact_id in section.required_facts
        if (fact := bundle.get(fact_id)) is not None and not fact.usable
    ]
    if empty_required:
        return f"本节必需的事实无可用的内容：{'、'.join(empty_required)}"

    if not bundle.slice(section.fact_ids):
        return "本节所需的事实全部不可用"
    return None

class ReadingService:
    """解读服务门面。"""

    def __init__(
        self,
        *,
        inference: InferenceRegistry,
        sections: SectionRegistry,
        strategies: StrategyRegistry,
        deps: GenerationDeps,
        guard: ContentGuard,
        cache: ReportCache,
        tasks: TaskStore,
        repository: ReadingRepository,
        clock: Clock,
        runner: BackgroundRunner,
        admission: AdmissionController | None = None,
        auth: AuthPolicy | None = None,
        task_ttl_seconds: int = 1800,
    ) -> None:
        self._inference = inference
        self._sections = sections
        self._strategies = strategies
        self._deps = deps
        self._guard = guard
        self._cache = cache
        self._tasks = tasks
        self._repository = repository
        self._clock = clock
        self._runner = runner
        # 准入控制是**可选**的：CLI / Skill / 库嵌入这些没有"调用者"概念的
        # 场景不装配它，此时限流与预算两条路径整体空转（不是"顺手关掉检查"，
        # 而是压根没有这道闸门 —— 进程内调用不存在被外部刷的风险）。
        self._admission = admission
        # 默认"不校验"。默认值必须保证"谁都没配也能跑"，否则 Web 端会
        # 全线 401 —— 详见 `interfaces/api/auth.py`。
        self._auth = auth or AuthPolicy()
        self._task_ttl = task_ttl_seconds
        # clientRequestId → taskId 的幂等表。与任务表同生共死。
        self._idempotency: dict[str, str] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 只读属性 --
    @property
    def section_registry(self) -> SectionRegistry:
        return self._sections

    @property
    def analysis_registry(self) -> InferenceRegistry:
        return self._inference

    @property
    def strategy_registry(self) -> StrategyRegistry:
        return self._strategies

    @property
    def deps(self) -> GenerationDeps:
        return self._deps

    @property
    def auth(self) -> AuthPolicy:
        """鉴权策略。路由层据此解析调用者身份（`interfaces/api/auth.py`）。"""
        return self._auth

    @property
    def admission(self) -> AdmissionController | None:
        return self._admission

    @property
    def task_ttl_seconds(self) -> int:
        return self._task_ttl

    # -------------------------------------------------------------- 容量 --
    def admit(self) -> None:
        """容量准入检查。已满则抛 `RateLimitedError`。

        单次解读消耗数万 token，这道闸门保护的是上游配额与账单。
        选择"明确拒绝"而不是"无限排队"，理由见 `RateLimitedError` 的文档。
        """
        if self._runner.has_capacity():
            return
        capacity = self._runner.capacity
        raise RateLimitedError(
            f"当前在跑的解读任务已达并发上限（{capacity}），请稍后重试",
            detail={
                "capacity": capacity,
                "inFlight": self._runner.in_flight(),
                "retryAfterSeconds": 30,
                "hint": "轮询已有任务不会占用额度；只有提交新任务会被限流",
            },
        )

    def estimate_seconds(self, request: ReadingRequest) -> int:
        """给定请求，估算耗时（秒）。"""
        sections = self._sections.select(request.section_keys)
        return estimate_duration_seconds(sections, request.length)

    def ensure_ready(self) -> None:
        """确认现在真的能生成，不能就抛 `ConfigurationError`。

        异步路径上这一步是**必需**的，不是优化：`POST /v1/readings` 先回
        202 再在后台跑，如果缺凭据只在 `complete()` 里报错，调用方会先拿到
        一个货真价实的成功回执，然后任务变成失败 —— 表面接单、单全废。
        提交前问一句，失败就发生在**能说清楚的那一刻**。
        """
        self._deps.llm.ensure_ready()

    def runtime_snapshot(self) -> dict[str, Any]:
        """运行时可观测信息，供 `/health` 与运维使用。"""
        snapshot: dict[str, Any] = {
            "runner": self._runner.snapshot(),
            "sections": len(self._sections.keys()),
        }
        for name, port in (("tasks", self._tasks), ("cache", self._cache)):
            stats = getattr(port, "stats", None)
            if callable(stats):
                snapshot[name] = stats()
        if self._admission is not None:
            # 当日用量必须能从 `/health` 读到：账单失控时，运维第一个要看
            # 的就是"今天烧了多少、还剩多少"。藏在日志里等于没有。
            snapshot["admission"] = self._admission.snapshot()
        return snapshot

    # -------------------------------------------------------------- 准入 --
    def _reserve(self, identity: str, units: int) -> Reservation | None:
        if self._admission is None:
            return None
        return self._admission.reserve(identity, units)

    def _settle(self, reservation: Reservation | None, tokens: int) -> None:
        if reservation is None or self._admission is None:
            return
        self._admission.settle(reservation, tokens)

    def _release(self, reservation: Reservation | None) -> None:
        if reservation is None or self._admission is None:
            return
        self._admission.release(reservation)

    # -------------------------------------------------------------- 同步 --
    def read(
        self, request: ReadingRequest, *, identity: str = ANONYMOUS_IDENTITY
    ) -> ReadingReport:
        """同步执行一次解读。

        用于 CLI、Skill 与内部调用。HTTP 主接口走异步路径，
        但两者共用同一套编排逻辑，只差一个进度回调。

        开头就问一次"准备好了吗"：缺凭据时直接抛出来，而不是一路降级
        跑完、最后交出一份 `failed` 的报告。同步调用方（CLI）需要的是
        一个明确的错误与退出码，不是一份看起来像报告的空壳。
        """
        self.ensure_ready()
        chart, bundle = self.prepare(request)

        if request.use_cache:
            cached = self._lookup_cache(request, chart)
            if cached is not None:
                return cached

        sections = self._sections.select(request.section_keys)
        # 占额放在缓存命中判断**之后**：命中缓存一个 token 都不花，
        # 不该吃掉调用方的限流额度，也不该占用全实例的预算。
        reservation = self._reserve(identity, len(sections))
        started = time.monotonic()
        try:
            outcome = self._generate(request, chart, bundle, sections, sink=NullProgressSink())
        except GenerationFailedError:
            # 连一节都没生成出来，投入的额度全额退还。
            self._release(reservation)
            raise
        report = self._build_report(
            request=request,
            chart=chart,
            bundle=bundle,
            outcome=outcome,
            elapsed_ms=int((time.monotonic() - started) * 1000),
            cached=False,
        )
        self._settle(reservation, report.meta.total_tokens.total_tokens)
        if request.use_cache:
            self._store(request, chart, report)
        return report

    # -------------------------------------------------------------- 异步 --
    def submit(
        self, request: ReadingRequest, *, identity: str = ANONYMOUS_IDENTITY
    ) -> TaskRecord:
        """提交异步任务。立即返回任务记录，不等待生成完成。

        凭据检查放在这里而不是 `_run_task` 里：后者只能告诉调用方
        "任务失败了"，而调用方此时已经拿到过 202，只能靠轮询才知道
        自己白等了一场。在这里拦下来，`POST /v1/readings` 直接回 503。

        `identity` 由接口层从请求头解析后传入（默认匿名）。准入判定放在
        应用层而不是接口层，是为了让"什么算一次消耗、消耗多少"只有一处定义 ——
        否则 REST 与 Skill 两条入口迟早给出两套额度。
        """
        self.ensure_ready()
        now = self._clock()

        if request.client_request_id:
            with self._lock:
                existing_id = self._idempotency.get(request.client_request_id)
            if existing_id:
                existing = self._tasks.get(existing_id)
                if existing is not None:
                    return existing

        chart, bundle = self.prepare(request)
        sections = self._sections.select(request.section_keys)
        cache_key = self._cache_key_for(request, chart)

        # 缓存命中：不必建任务、不必排队、不必调模型，自然也不占并发额度
        if request.use_cache:
            cached = self._lookup_by_key(cache_key)
            if cached is not None:
                record = TaskRecord(
                    task_id=self._new_task_id(),
                    chart_fingerprint=chart.fingerprint,
                    cache_key=cache_key,
                    requested_sections=tuple(s.key for s in sections),
                    created_at=now,
                    expires_at=now + timedelta(seconds=self._task_ttl),
                    status="succeeded",
                    started_at=now,
                    finished_at=now,
                    progress_done=len(sections),
                    progress_total=len(sections),
                    completed_sections=tuple(s.key for s in sections),
                    report=cached,
                    cached=True,
                    redacted=request.redacted,
                    include_evidence=request.include_evidence,
                )
                self._tasks.create(record)
                self._remember_idempotency(request.client_request_id, record.task_id)
                return record

        # 容量准入放在"建任务之前"：先建再拒会在任务表里留下一堆
        # 永远不会被执行的僵尸任务，查询时还会显示成 queued，误导用户。
        self.admit()

        # 占额必须排在并发准入**之后**：`admit()` 不消耗任何额度，
        # 而 reserve 会。顺序反过来的话，一次被并发拒掉的提交会白白
        # 吃掉调用方的章节额度 —— 报错说"你没通过"，额度却已经扣了。
        reservation = self._reserve(identity, len(sections))

        record = TaskRecord(
            task_id=self._new_task_id(),
            chart_fingerprint=chart.fingerprint,
            cache_key=cache_key,
            requested_sections=tuple(s.key for s in sections),
            created_at=now,
            expires_at=now + timedelta(seconds=self._task_ttl),
            progress_total=len(sections),
            redacted=request.redacted,
            include_evidence=request.include_evidence,
        )
        try:
            self._tasks.create(record)
            self._remember_idempotency(request.client_request_id, record.task_id)
            self._runner.submit(
                self._run_task,
                record.task_id,
                request,
                chart,
                bundle,
                sections,
                reservation,
            )
        except BaseException:
            # 任务没能真正交出去（建表或入池失败）⇒ 额度必须原样退还，
            # 否则调用方会在"什么都没跑"的情况下被扣一次配额。
            self._release(reservation)
            raise
        return record

    def get_task(self, task_id: str) -> TaskRecord:
        record = self._tasks.get(task_id)
        if record is None:
            raise TaskNotFoundError(f"任务不存在：{task_id}", detail={"taskId": task_id})
        if record.status == "expired":
            raise TaskExpiredError(
                f"任务结果已过保留期：{task_id}", detail={"taskId": task_id}
            )
        return record

    def delete_task(self, task_id: str) -> bool:
        record = self._tasks.get(task_id)
        if record is None:
            return False
        self._tasks.update(task_id, status="expired", report=None)
        return True

    # ---------------------------------------------------------- 任务执行 --
    def _run_task(
        self,
        task_id: str,
        request: ReadingRequest,
        chart: ChartView,
        bundle: EvidenceBundle,
        sections: tuple[ReadingSection, ...],
        reservation: Reservation | None = None,
    ) -> None:
        started = time.monotonic()
        self._tasks.update(
            task_id,
            status="running",
            started_at=self._clock(),
            current_section=sections[0].key if sections else None,
        )

        sink = _TaskProgressSink(self._tasks, task_id)

        try:
            outcome = self._generate(request, chart, bundle, sections, sink=sink)
            report = self._build_report(
                request=request,
                chart=chart,
                bundle=bundle,
                outcome=outcome,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                cached=False,
            )
            if request.use_cache:
                self._store(request, chart, report)

            # 结算放在"报告已经成型"之后：`meta.totalTokens` 是本次真实
            # 花掉的量，用它把提交时的估算预留置换掉（多退少补）。
            self._settle(reservation, report.meta.total_tokens.total_tokens)

            warnings = [
                {
                    "section": item.key,
                    "code": "SECTION_UNAVAILABLE",
                    "reason": item.reason,
                }
                for item in report.unavailable_sections
            ]
            self._tasks.update(
                task_id,
                status=report.status,
                report=report,
                warnings=warnings,
                finished_at=self._clock(),
                current_section=None,
            )
        except GenerationFailedError as exc:
            # 一节都没成 ⇒ 退还预留。窗口占用不退还（生成确实发生过，
            # 模型调用已经打出去了），理由见 MemoryAdmissionController.settle。
            self._release(reservation)
            self._tasks.update(
                task_id,
                status="failed",
                error=exc.to_dict(),
                finished_at=self._clock(),
                current_section=None,
            )
        except Exception as exc:  # noqa: BLE001 - 任务级兜底，避免线程静默死亡
            self._release(reservation)
            self._tasks.update(
                task_id,
                status="failed",
                error={"code": "INTERNAL_ERROR", "message": str(exc)},
                finished_at=self._clock(),
                current_section=None,
            )

    # ------------------------------------------------------------ 编排段 --
    def prepare(self, request: ReadingRequest) -> tuple[ChartView, EvidenceBundle]:
        """契约校验 + 确定性推导。同步与异步路径共用。"""
        chart = chart_view_from_dict(request.chart)
        bundle = self._inference.run(chart, now=self._clock())
        return chart, bundle

    def _generate(
        self,
        request: ReadingRequest,
        chart: ChartView,
        bundle: EvidenceBundle,
        sections: tuple[ReadingSection, ...],
        *,
        sink: Any,
    ) -> StrategyOutcome:
        usable: list[ReadingSection] = []
        prefiltered: list[SectionResult] = []

        for section in sections:
            reason = _preflight(section, bundle)
            if reason is None:
                usable.append(section)
            else:
                prefiltered.append(
                    SectionResult.unavailable(
                        key=section.key,
                        title=section.label,
                        order=section.order,
                        reason=reason,
                    )
                )

        if not usable:
            raise GenerationFailedError(
                "全部章节都因数据不足而无法生成",
                detail={"sections": [s.key for s in sections], "missing": list(bundle.missing)},
            )

        job = GenerationJob(
            chart=chart,
            bundle=bundle,
            sections=tuple(usable),
            audience=request.audience,
            section_set=request.section_set_key,
            length=request.length,
            show_verdicts=request.show_verdicts,
            include_terms=request.include_terms,
        )
        strategy = self._strategies.get(request.strategy)
        outcome = strategy.generate(job, self._deps, sink)

        merged = sorted(
            (*outcome.sections, *prefiltered), key=lambda s: (s.order, s.key)
        )
        return StrategyOutcome(
            sections=tuple(merged), llm_calls=outcome.llm_calls, usage=outcome.usage
        )

    def _build_report(
        self,
        *,
        request: ReadingRequest,
        chart: ChartView,
        bundle: EvidenceBundle,
        outcome: StrategyOutcome,
        elapsed_ms: int,
        cached: bool,
    ) -> ReadingReport:
        moment = self._clock()

        convention_ids = list(DEFAULT_REPORT_CONVENTIONS)
        convention_ids.extend(bundle.conventions)
        for section in outcome.sections:
            convention_ids.extend(section.conventions)
        refs: tuple[ConventionRef, ...] = resolve_conventions(tuple(dict.fromkeys(convention_ids)))

        summary = chart.summary_dict()
        strength = bundle.get("strength.dayMaster")
        if strength is not None and isinstance(strength.value, dict):
            summary["dayMasterStrength"] = {
                "level": strength.value.get("level"),
                "score": strength.value.get("score"),
            }

        return ReadingReport(
            report_id=new_report_id(),
            chart_fingerprint=chart.fingerprint,
            generated_at=bundle.generated_at if cached else moment,
            audience=request.audience,
            chart_summary=summary,
            sections=outcome.sections,
            disclaimer=Disclaimer(
                text=DISCLAIMER_TEXT,
                ai_generated=True,
                conventions=tuple(ref.to_dict() for ref in refs),
                generated_by={
                    "provider": _provider_label(self._deps.provider),
                    "model": self._deps.flagship_model,
                    "fallbackModel": self._deps.fallback_model,
                    "strategy": request.strategy,
                },
                generated_at=moment,
            ),
            meta=ReportMeta(
                strategy=request.strategy,
                cached=cached,
                llm_calls=outcome.llm_calls,
                total_tokens=outcome.usage,
                elapsed_ms=elapsed_ms,
                missing_facts=(*bundle.missing, *bundle.unsupported, *_unusable_facts(bundle)),
                prompt_version=PROMPT_VERSION,
                convention_version=CONVENTION_VERSION,
            ),
        )

    # ------------------------------------------------------------ 缓存 --
    def _cache_key_for(self, request: ReadingRequest, chart: ChartView) -> str:
        selected = self._sections.select(request.section_keys)
        return build_cache_key(
            chart_fingerprint=chart.fingerprint,
            section_keys=tuple(s.key for s in selected),
            audience=request.audience,
            length=request.length,
            strategy=request.strategy,
            show_verdicts=request.show_verdicts,
            include_terms=request.include_terms,
            model=self._deps.flagship_model,
        )

    def _lookup_cache(self, request: ReadingRequest, chart: ChartView) -> ReadingReport | None:
        return self._lookup_by_key(self._cache_key_for(request, chart))

    def _lookup_by_key(self, cache_key: str) -> ReadingReport | None:
        cached = self._cache.get(cache_key)
        if cached is None:
            # 进程内缓存未命中时，再看可选的持久仓储（默认空实现直接返回 None）
            cached = self._repository.find_by_cache_key(cache_key)
        if cached is None:
            return None
        # 缓存里存的是生成时那一份，cached=False。必须换成"命中缓存"的元信息，
        # 否则调用方会以为自己这次真的调了模型，成本核算直接错。
        return cached.with_meta(cached.meta.marked_cached())

    def _store(self, request: ReadingRequest, chart: ChartView, report: ReadingReport) -> None:
        cache_key = self._cache_key_for(request, chart)
        self._cache.put(cache_key, report)
        self._repository.save(report, cache_key=cache_key)

    # ------------------------------------------------------------ 工具 --
    @staticmethod
    def _new_task_id() -> str:
        return f"rd_{uuid.uuid4().hex[:12]}"

    def _remember_idempotency(self, client_request_id: str | None, task_id: str) -> None:
        if not client_request_id:
            return
        with self._lock:
            self._idempotency[client_request_id] = task_id
            # 顺手做一次朴素清理，避免长时间运行下无限增长
            if len(self._idempotency) > 4096:
                for key in list(self._idempotency)[:2048]:
                    self._idempotency.pop(key, None)

    def purge_expired(self) -> dict[str, int]:
        """回收过期任务与缓存。由后台清理线程或运维接口触发。"""
        now = self._clock()
        return {
            "tasks": self._tasks.purge_expired(now),
            "cache": self._cache.purge_expired(now),
        }


# --------------------------------------------------------------------------- #
# 组合根
# --------------------------------------------------------------------------- #

def create_default_service(
    *,
    api_key: str | None = None,
    llm: LLMProvider | None = None,
    guard: ContentGuard | None = None,
    clock: Clock | None = None,
    runner: BackgroundRunner | None = None,
    admission: AdmissionController | None = None,
    auth: AuthPolicy | None = None,
    require_api_key: bool = True,
) -> ReadingService:
    """组合根：在这里完成端口与实现的绑定。

    应用层内部只依赖协议，具体实现全部在本函数中注入，
    因此替换大模型、缓存、任务表、内容审核策略都不需要改动业务代码。

    `llm` 可显式传入（测试用 Mock，或换成其它厂商实现）；
    未传入时按环境变量构造智谱客户端。

    `require_api_key` 默认 True —— **缺凭据就失败**，先把话说死，
    免得上线后跑出"服务活着、每单都失败"的模糊状态。
    只有确认自己不涉及生成的调用方才传 False（`serve` 与能力查询命令）：
    它们仍然需要一份装配完整的服务，但会在缺 Key 时拿到一个
    "构造时通过、被调用时抛错"的客户端，从而让 `/health`、
    `/v1/meta` 这类只读端点照常可用。
    """
    from ..domain.inference import default_registry as default_inference
    from ..domain.sections import default_registry as default_sections
    from ..infrastructure.config import Settings, validate_api_key
    from ..infrastructure.guard.rules import RuleBasedGuard
    from ..infrastructure.limits.memory_admission import MemoryAdmissionController
    from ..infrastructure.llm.missing_key import MissingApiKeyProvider
    from ..infrastructure.llm.zhipu import ZhipuLLMProvider
    from ..infrastructure.store.memory_cache import MemoryReportCache
    from ..infrastructure.store.memory_tasks import MemoryTaskStore
    from ..infrastructure.store.null_repository import NullReadingRepository
    from .runner import BackgroundRunner as _Runner

    settings = Settings.from_env()

    if llm is not None:
        provider: LLMProvider = llm
    elif settings.llm == "mock":
        # 离线模式：不联网、不要凭据。用于本地开发、演示页与 CI。
        from ..infrastructure.llm.mock import MockLLMProvider

        provider = MockLLMProvider()
    else:
        resolved_key = (api_key or settings.api_key).strip()
        if not resolved_key and require_api_key:
            # 走一次启动校验，拿到与其它配置错误同源的报错形态。
            settings.validate(require_api_key=True)

        # 「Key 写坏了」与「Key 还没有」在能力层面是同一件事 —— 没有可用凭据。
        # 严格模式（生成路径）直接报错；宽松模式（`serve` 与能力查询命令）
        # 走与缺 Key 完全一样的那条宽容路径，只是错误文案不同：
        # 说成"未配置 Key"，会让一个明明写了 Key 的人反复确认那一行在不在，
        # 而问题其实是那一行的**内容**。
        try:
            validate_api_key(resolved_key)
        except ConfigurationError as exc:
            if require_api_key:
                raise
            provider = MissingApiKeyProvider(error_factory=_repeat(exc))
        else:
            provider = (
                ZhipuLLMProvider(
                    api_key=resolved_key,
                    base_url=settings.base_url,
                    enable_thinking=settings.enable_thinking,
                )
                if resolved_key
                else MissingApiKeyProvider()
            )

    if guard is not None:
        resolved_guard: ContentGuard = guard
    elif settings.enable_moderation:
        # 规则层 + 模型层。CompositeGuard 会短路：规则层已判弃用就直接返回，
        # 不再花一次调用去复核一个已经不能用的章节。
        # 复核用降级档（更便宜、更快）—— 它是分类任务，不需要旗舰档的文笔。
        from ..infrastructure.guard.composite import CompositeGuard
        from ..infrastructure.guard.zhipu_moderation import LLMReviewGuard

        resolved_guard = CompositeGuard(
            [
                RuleBasedGuard(),
                LLMReviewGuard(provider, model=settings.fallback_model),
            ]
        )
    else:
        resolved_guard = RuleBasedGuard()

    moment: Clock = clock or (lambda: datetime.now().astimezone())

    deps = GenerationDeps(
        llm=provider,
        guard=resolved_guard,
        flagship_model=settings.flagship_model,
        fallback_model=settings.fallback_model,
        provider=_provider_key(provider, settings.llm),
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        section_timeout=settings.section_timeout,
        max_attempts=settings.max_attempts,
        max_concurrency=settings.max_concurrency,
    )

    return ReadingService(
        inference=default_inference(),
        sections=default_sections(),
        strategies=default_strategy_registry(),
        deps=deps,
        guard=resolved_guard,
        cache=MemoryReportCache(
            ttl_seconds=settings.cache_ttl, max_items=settings.cache_max_items, clock=moment
        ),
        tasks=MemoryTaskStore(clock=moment),
        repository=NullReadingRepository(),
        clock=moment,
        runner=runner or _Runner(
            max_workers=max(2, settings.max_concurrency),
            max_concurrency=settings.max_concurrency,
        ),
        admission=admission
        or MemoryAdmissionController(
            clock=moment,
            window_seconds=settings.rate_limit_window_seconds,
            max_section_units=settings.rate_limit_section_units,
            daily_token_budget=settings.daily_token_budget,
            token_reserve_per_section=settings.token_reserve_per_section,
        ),
        auth=auth or AuthPolicy(mode=settings.auth_mode, token=settings.auth_token),
        task_ttl_seconds=settings.task_ttl,
    )


def service_from_mapping(
    payload: Mapping[str, Any], *, service: ReadingService | None = None
) -> ReadingReport:
    """便捷函数：字典进，报告出。供 CLI / Skill / 测试使用。"""
    target = service or create_default_service()
    return target.read(ReadingRequest.from_mapping(payload))


def describe_options() -> dict[str, Any]:
    """能力说明的聚合，供 `/v1/meta` 与 Skill 的工具描述复用。

    `audiences` / `lengths` 从常量取，**不写死**：它们与
    `ReadingRequest.parse` 的校验用的是同一份清单。写死的版本一旦与常量
    脱钩，能力说明就会开始说谎 —— 而"文档说支持、实际报 400"是最难被
    当成 bug 上报的一类问题：调用方会先去怀疑自己的参数。
    """
    from .dto import SUPPORTED_STRATEGIES

    return {
        "strategies": list(SUPPORTED_STRATEGIES),
        "audiences": list(SUPPORTED_AUDIENCES),
        "lengths": list(SUPPORTED_LENGTHS),
        "promptVersion": PROMPT_VERSION,
        "conventionVersion": CONVENTION_VERSION,
        "sectionSchemaVersion": SECTION_SCHEMA_VERSION,
    }
