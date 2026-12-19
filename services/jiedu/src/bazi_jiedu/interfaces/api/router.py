"""框架无关的路由内核。

这个模块是整个接口层**唯一**写业务逻辑的地方。标准库服务器、
FastAPI 适配器、测试都在它之上加薄薄一层，因此

    REST 的结果 == CLI 的结果 == Skill 的结果

不是靠自觉遵守，而是结构上不可能不一致。

## 为什么要有这一层

`bazi-paipan` 直接用了 FastAPI，好处是省事。但本项目的定位是"要被
web、小程序、Skill 调用"，其中后两者很可能跑在没有 FastAPI 的环境里
（云函数、Serverless、纯标准库的 Skill 运行时）。如果业务逻辑长在
FastAPI 的依赖注入与异常处理器上，这些场景就都得先装一套 FastAPI。

于是把"路由 + 协议翻译"抽成一个纯函数：

    handle(method, path, query, body) -> Response

它不 import 任何框架，只依赖应用层的 `ReadingService`。
FastAPI 适配器随后只剩十几行胶水，而且**零依赖模式下功能不减**。

## 异常 → 状态码

映射集中在 `ERROR_STATUS` 一张表里。领域层只负责抛出带 `code` 的异常，
它压根不知道 HTTP 存在；改映射不动领域代码。
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import quote

from ... import __version__
from ...application.dto import ReadingRequest
from ...application.ports import ANONYMOUS_IDENTITY
from ...application.service import ReadingService
from ...domain.constants import (
    AUDIENCE_SECTION_SET,
    CONVENTION_VERSION,
    DEFAULT_AUDIENCE,
    PROMPT_VERSION,
    SECTION_SCHEMA_VERSION,
    SECTION_SET_LABELS,
    SECTION_SETS,
    SUPPORTED_AUDIENCES,
    SUPPORTED_LENGTHS,
)
from ...domain.errors import InvalidOptionError, JieduError, TaskNotFoundError
from ..render import to_html, to_markdown
from .auth import identity_from_headers

__all__ = [
    "Request",
    "Response",
    "EndpointSpec",
    "ENDPOINTS",
    "handle",
    "ERROR_STATUS",
    "JSON_CONTENT_TYPE",
]

logger = logging.getLogger("bazi_jiedu.api")

JSON_CONTENT_TYPE: Final[str] = "application/json; charset=utf-8"
MARKDOWN_CONTENT_TYPE: Final[str] = "text/markdown; charset=utf-8"
HTML_CONTENT_TYPE: Final[str] = "text/html; charset=utf-8"
SSE_CONTENT_TYPE: Final[str] = "text/event-stream; charset=utf-8"

_PREFIX: Final[str] = "/v1"

# 领域错误码 → HTTP 状态码。这张表是接口层对领域层的**唯一**解释权，
# 别处不允许再写 `if code == ...`。
#
# 每个领域异常类都必须在这里有一行。漏一个不会报错，只会静默落到
# 兜底的 500 —— 而"服务内部错误"对一个只是参数写错的调用方来说，
# 是最没用的反馈。`test_interfaces.py` 会遍历全部异常类守住这条。
ERROR_STATUS: Final[dict[str, int]] = {
    "INVALID_CHART": 400,
    "INVALID_OPTION": 400,
    "INVALID_REQUEST": 400,
    "UNSUPPORTED_SECTION": 400,
    "TASK_NOT_FOUND": 404,
    "TASK_EXPIRED": 410,
    "CONTENT_BLOCKED": 422,
    # 未通过身份校验。401 与 403 的区别在这里是有意义的：401 = "你没带
    # 有效凭据"（可以自助解决），403 = "凭据有效但不允许"（要去找管理员）。
    # 本服务的鉴权只有前者，所以只出现 401。
    "UNAUTHORIZED": 401,
    "RATE_LIMITED": 429,
    # 与 429 同码但不同因：一个是"太快"，一个是"今日额度用尽"。
    # 同码是刻意的 —— 两者对调用方的动作都是"退避后再来"，
    # 区别写在 `code` 与 `Retry-After` 里，不必再占一个状态码。
    "QUOTA_EXCEEDED": 429,
    "LLM_UNAVAILABLE": 502,
    "LLM_RESPONSE_INVALID": 502,
    "GENERATION_FAILED": 500,
    "SECTION_FAILED": 500,
    # 配置缺失不是"服务坏了"，而是"这个实例还没准备好"，
    # 503 能让负载均衡器把它摘掉，比 500 更准确。
    "CONFIGURATION_ERROR": 503,
    "INTERNAL_ERROR": 500,
}

# SSE 流的时长上限。设上限而不是无限流：一个客户端断开却没被及时感知，
# 就会有一个线程一直挂着轮询，长期运行下这类"僵尸流"会吃光线程池。
_SSE_MAX_SECONDS: Final[float] = 300.0
_SSE_INTERVAL: Final[float] = 1.5


# --------------------------------------------------------------------------- #
# 请求与响应
# --------------------------------------------------------------------------- #

@dataclass(frozen=True, slots=True)
class Request:
    """框架无关的请求。

    `query` 是 `str -> str`；重复的 query key 只保留最后一个 ——
    本接口没有任何需要重复键的参数，为它引入列表只会让调用方更困惑。
    """

    method: str
    path: str
    query: Mapping[str, str] = field(default_factory=dict)
    body: Any = None
    headers: Mapping[str, str] = field(default_factory=dict)

    @property
    def method_upper(self) -> str:
        return self.method.strip().upper()


@dataclass(frozen=True, slots=True)
class Response:
    """框架无关的响应。

    `stream` 非空时表示流式响应（SSE），适配器应以分块方式写出；
    此时 `body` 被忽略。
    """

    status: int
    body: Any = None
    headers: Mapping[str, str] = field(default_factory=dict)
    content_type: str = JSON_CONTENT_TYPE
    stream: Iterator[str] | None = None

    @property
    def is_stream(self) -> bool:
        return self.stream is not None


@dataclass(frozen=True, slots=True)
class EndpointSpec:
    """端点声明。

    **这张表有两个消费者：`GET /` 的索引、以及 FastAPI 适配器的 OpenAPI 文档。**
    共用一张表而不是各写一份，是因为"文档里的端点数"与"实际路由的端点数"
    一旦分家，文档就会开始说谎，而且没人会立刻发现。

    `operation_id` 必须显式给出，不能让工具按路径去猜。理由是接入方：
    小程序与 Web 前端多半会用 openapi-typescript / orval 之类的工具
    从 `/docs` 生成客户端代码，而那些工具在缺少 `operationId` 时会自己
    拼一个 —— 拼出来的名字又长又乱，而且改了路径就会变，直接导致
    调用方的代码在无关的改动里被批量改掉。
    """

    method: str
    path: str
    summary: str
    operation_id: str
    tag: str = "解读"
    path_params: tuple[str, ...] = ()
    success_status: int = 200
    streaming: bool = False


ENDPOINTS: Final[tuple[EndpointSpec, ...]] = (
    EndpointSpec("GET", "/", "服务索引与端点清单", "getServiceIndex", tag="运维"),
    EndpointSpec("GET", "/health", "健康检查与运行时指标", "getHealth", tag="运维"),
    EndpointSpec(
        "GET", f"{_PREFIX}/meta", "能力说明：章节、策略、风格、口径、限制",
        "getCapabilities", tag="元信息",
    ),
    EndpointSpec("GET", f"{_PREFIX}/sections", "可用章节列表", "listSections", tag="元信息"),
    EndpointSpec(
        "POST", f"{_PREFIX}/readings", "提交解读任务，返回任务 ID",
        "createReading", success_status=202,
    ),
    EndpointSpec(
        "GET",
        f"{_PREFIX}/readings/{{taskId}}",
        "查询任务状态与报告",
        "getReading",
        path_params=("taskId",),
    ),
    EndpointSpec(
        "GET",
        f"{_PREFIX}/readings/{{taskId}}/events",
        "SSE 进度流（Web 端体验优化，小程序与 Skill 请用轮询）",
        "streamReadingEvents",
        path_params=("taskId",),
        streaming=True,
    ),
    EndpointSpec(
        "GET",
        f"{_PREFIX}/readings/{{taskId}}/export",
        "导出报告（format=markdown|html|json；redact 与 includeEvidence 默认均为 true）",
        "exportReading",
        path_params=("taskId",),
    ),
    EndpointSpec(
        "DELETE",
        f"{_PREFIX}/readings/{{taskId}}",
        "主动清理任务结果",
        "deleteReading",
        path_params=("taskId",),
    ),
)


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #

def handle(
    method: str,
    path: str,
    query: Mapping[str, str] | None = None,
    body: Any = None,
    *,
    service: ReadingService,
    headers: Mapping[str, str] | None = None,
) -> Response:
    """路由内核。**不抛异常** —— 所有异常都被翻译成响应。

    不抛异常是刻意的：两个适配器（标准库 / FastAPI）处理异常的写法
    差异很大，把"异常 → 状态码"的逻辑放在这里，适配器就只需要
    "把 Response 写出去"这一件事。
    """
    request = Request(
        method=method,
        path=_normalize_path(path),
        query=dict(query or {}),
        body=body,
        headers=dict(headers or {}),
    )
    try:
        return _route(request, service)
    except JieduError as exc:
        return _error_response(exc)
    except Exception:  # noqa: BLE001 - 兜底，绝不让栈信息漏给调用方
        # 响应里只放 `path` —— 那是调用方自己请求的地址，不构成泄漏，
        # 而且能让它把"是哪个请求炸了"对上去。
        #
        # **刻意不放异常类型名**：它是内部实现信息，`psycopg2.OperationalError`
        # 或 `zhipu._client.Timeout` 这类名字会把用到的库、甚至版本线索带出去；
        # 而它对调用方毫无用处 —— 它拿到 500 时唯一能做的动作是重试或上报。
        # 排障需要的是完整栈，那一份已经在下面这行日志里了，只有运维看得到。
        logger.exception("处理请求时发生未预期的错误：%s %s", request.method_upper, request.path)
        return _error_response(
            JieduError("服务内部错误", detail={"path": request.path})
        )


# --------------------------------------------------------------------------- #
# 路由表
# --------------------------------------------------------------------------- #

def _route(request: Request, service: ReadingService) -> Response:
    method = request.method_upper
    path = request.path

    if path in ("/", ""):
        if method != "GET":
            return _method_not_allowed("GET")
        return _index()

    if path == "/health":
        if method != "GET":
            return _method_not_allowed("GET")
        return _health(service)

    # ---- 以下全部是 `/v1` 下的端点：统一先解析调用者身份 ----------------
    #
    # `/` 与 `/health` 刻意留在鉴权之外：它们是运维自检入口，
    # 必须在"还没配好凭据"的时候就能问出服务是否活着。把健康检查也锁上，
    # 会让"服务挂了"与"凭据配错了"表现成同一个症状。
    #
    # 开启鉴权时，缺凭据一律 401 —— 连"这个 /v1 端点存不存在"都不透露。
    # 默认模式（`none`）下这一步恒返回匿名身份，对既有行为零影响。
    identity = _identity(request, service)

    if path == f"{_PREFIX}/meta":
        if method != "GET":
            return _method_not_allowed("GET")
        return _meta(service)

    if path == f"{_PREFIX}/sections":
        if method != "GET":
            return _method_not_allowed("GET")
        audience = _audience_or_default(request.query.get("audience"))
        return Response(200, _section_catalog(service, audience))

    if path == f"{_PREFIX}/readings":
        if method != "POST":
            return _method_not_allowed("POST")
        return _create_reading(request, service, identity)

    segments = _reading_segments(path)
    if segments is None:
        return _not_found(path)

    task_id, tail = segments
    if tail == ():
        if method == "GET":
            return _get_reading(task_id, service)
        if method == "DELETE":
            return _delete_reading(task_id, service)
        return _method_not_allowed("GET", "DELETE")

    if tail == ("events",):
        if method != "GET":
            return _method_not_allowed("GET")
        return _events(task_id, service)

    if tail == ("export",):
        if method != "GET":
            return _method_not_allowed("GET")
        return _export(request, task_id, service)

    return _not_found(path)


def _reading_segments(path: str) -> tuple[str, tuple[str, ...]] | None:
    prefix = f"{_PREFIX}/readings/"
    if not path.startswith(prefix):
        return None
    rest = path[len(prefix) :]
    parts = [part for part in rest.split("/") if part]
    if not parts:
        return None
    return parts[0], tuple(parts[1:])


def _identity(request: Request, service: ReadingService) -> str:
    """解析调用者身份。

    只对 `/v1` 下的路径要求凭据。理由是"要求凭据"与"这个地址存不存在"
    是两件事：随便敲一个不存在的地址也回 401，会让调用方以为是自己没带
    钥匙，而真正的原因是地址写错了。非 `/v1` 路径直接返回匿名身份，
    交给后面的 404 兜底去回答。
    """
    if request.path != _PREFIX and not request.path.startswith(f"{_PREFIX}/"):
        return ANONYMOUS_IDENTITY
    return identity_from_headers(
        request.headers, mode=service.auth.mode, token=service.auth.token
    )


# --------------------------------------------------------------------------- #
# 各端点
# --------------------------------------------------------------------------- #

def _index() -> Response:
    return Response(
        200,
        {
            "name": "bazi-jiedu",
            "version": __version__,
            "description": "八字解读 API —— 确定性事实推导 + 大模型推理，产出过程可追溯的解读报告",
            "docs": "docs/api-contract.md",
            "endpoints": [
                {
                    "method": spec.method,
                    "path": spec.path,
                    "description": spec.summary,
                }
                for spec in ENDPOINTS
            ],
        },
    )


def _health(service: ReadingService) -> Response:
    return Response(
        200,
        {
            "status": "ok",
            "name": "bazi-jiedu",
            "version": __version__,
            # 健康检查如实报出"这道门装没装"。它是匿名可访问的，所以
            # 不能报任何凭据本身 —— 只报模式。
            "auth": {"mode": service.auth.mode, "enabled": service.auth.enabled},
            "runtime": service.runtime_snapshot(),
        },
    )


def _section_catalog(service: ReadingService, audience: str) -> dict[str, Any]:
    """章节目录：`GET /v1/sections` 与 `GET /v1/meta` 共用一份。

    ADR-19 / ADR-20 之后「有哪些章节」有两个层次，混为一谈会让调用方困惑：

        sections     **当前读者类型实际会生成的那一套**（默认 6 节）
        sectionSets  全部章节集（三套），供需要跨集取用的调用方查阅

    `sections` 只给当前那一套，是因为它回答的问题是"我不传 sections 会得到什么"。
    给全部 16 节会被读成"默认生成 16 节"，而实际只生成 4—6 节 ——
    文档与行为不一致比信息少更糟。真要跨集取用的人看 `sectionSets`。

    `audience` **必须是已校验的合法值**（调用方走 `_audience_or_default`）。
    这里刻意用直接下标而不是 `.get(..., 默认值)` —— 兜底会把"传了个非法读者类型"
    变成"安静地返回另一套目录"，而那正是本文件刚刚修掉的缺陷。
    真有漏网之鱼，KeyError 被 `handle` 兜成 500 并记栈，至少是可追的。
    """
    registry = service.section_registry
    set_key = AUDIENCE_SECTION_SET[audience]
    current = set(SECTION_SETS[set_key])
    return {
        "audience": audience,
        "sectionSet": set_key,
        "sectionSetLabel": SECTION_SET_LABELS.get(set_key, set_key),
        "sections": [item for item in registry.describe_all() if item["key"] in current],
        "sectionSets": [
            {
                "key": key,
                "label": SECTION_SET_LABELS.get(key, key),
                "sections": list(keys),
                "defaultFor": [
                    aud for aud, mapped in AUDIENCE_SECTION_SET.items() if mapped == key
                ],
            }
            for key, keys in SECTION_SETS.items()
        ],
    }


def _meta(service: ReadingService) -> Response:
    snapshot = service.runtime_snapshot()
    cache_stats = snapshot.get("cache") or {}
    runner_stats = snapshot.get("runner") or {}
    admission = snapshot.get("admission") or {}
    deps = service.deps

    return Response(
        200,
        {
            "name": "bazi-jiedu",
            "version": __version__,
            "description": (
                "八字解读 API —— 消费排盘结果，由确定性事实推导 + 大模型推理，"
                "产出过程可追溯的解读报告"
            ),
            "inputContract": "bazi-paipan POST /v1/charts 的响应体",
            **_section_catalog(service, DEFAULT_AUDIENCE),
            "strategies": service.strategy_registry.describe(),
            "styles": {
                "audience": list(SUPPORTED_AUDIENCES),
                "length": list(SUPPORTED_LENGTHS),
            },
            # `provider` 是**必须**报的一项，不是可选装饰：`mock` 档位下
            # 报告的结构、字段、依据全都是真的，只有正文是编的 ——
            # 接口通、报告有、内容假，是最难被发现的一类故障。
            # 客户端拿到 capabilities 就该能判断"这份内容值不值得信"。
            "models": {
                "provider": deps.provider,
                "flagship": deps.flagship_model,
                "fallback": deps.fallback_model,
            },
            "limits": {
                "maxSectionsPerRequest": len(service.section_registry.keys()),
                "maxConcurrentTasks": int(runner_stats.get("capacity", deps.max_concurrency)),
                "sectionTimeoutSeconds": int(deps.section_timeout),
                "maxAttemptsPerSection": deps.max_attempts,
                "reportTtlSeconds": service.task_ttl_seconds,
                "cacheTtlSeconds": int(cache_stats.get("ttlSeconds", 0)),
                # 配额相关。0 一律表示"不限" —— 调用方据此判断当前实例
                # 到底有没有在管额度，而不是去猜"0 是真的零还是没配"。
                "rateLimitWindowSeconds": int(admission.get("windowSeconds", 0)),
                "maxSectionUnitsPerWindow": int(
                    admission.get("maxSectionUnitsPerWindow", 0)
                ),
                "dailyTokenBudget": int(admission.get("dailyTokenBudget", 0)),
                "tokensSpentToday": int(admission.get("tokensSpentToday", 0)),
            },
            # 鉴权模式必须让调用方看得见：它决定了客户端要不要带凭据。
            # 只报模式，不报任何凭据内容。
            "auth": {"mode": service.auth.mode, "required": service.auth.enabled},
            "compliance": {
                "disclaimerRequired": True,
                "contentModeration": True,
                "piiNotStored": True,
                "exportRedactionSupported": True,
            },
            "promptVersion": PROMPT_VERSION,
            "conventionVersion": CONVENTION_VERSION,
            "sectionSchemaVersion": SECTION_SCHEMA_VERSION,
        },
    )


def _create_reading(request: Request, service: ReadingService, identity: str) -> Response:
    body = request.body
    if body is None:
        raise InvalidOptionError("请求体不能为空", detail={"field": "body"})
    if not isinstance(body, Mapping):
        raise InvalidOptionError(
            f"请求体必须是 JSON 对象，收到 {type(body).__name__}", detail={"field": "body"}
        )
    reading = ReadingRequest.from_mapping(body)
    # 身份一路带到应用层：额度按它计，`RATE_LIMITED` 的判定也在那一层做，
    # 这样 REST 与 Skill 两条入口不会各自长出一套额度规则。
    record = service.submit(reading, identity=identity)

    payload = dict(record.to_dict())
    payload["sections"] = list(record.requested_sections)
    payload["pollUrl"] = f"{_PREFIX}/readings/{quote(record.task_id)}"
    payload["pollAfterMs"] = _poll_interval(reading.length)
    payload["estimatedSeconds"] = 0 if record.cached else service.estimate_seconds(reading)

    return Response(
        202,
        payload,
        headers={"Location": f"{_PREFIX}/readings/{quote(record.task_id)}"},
    )


def _get_reading(task_id: str, service: ReadingService) -> Response:
    record = service.get_task(task_id)
    return Response(200, record.to_dict())


def _delete_reading(task_id: str, service: ReadingService) -> Response:
    if not service.delete_task(task_id):
        raise TaskNotFoundError(f"任务不存在：{task_id}", detail={"taskId": task_id})
    return Response(200, {"taskId": task_id, "deleted": True})


def _export(request: Request, task_id: str, service: ReadingService) -> Response:
    fmt = (request.query.get("format") or "markdown").strip().lower()
    redact = _query_bool(request.query.get("redact"), default=True)
    # 导出是**机器核对与审计**的路径，契约 §9 明确承诺过 json 导出含全部依据
    # 与断语锚点，所以这里默认 `true` —— 与提交时的默认恰好相反。
    #
    # 两处默认"不统一"是刻意的：提交是常规 UI 流量（越省越好，前端根本不看
    # 依据），导出是有明确目的的取证动作（每次都要有人去点，少一样东西就得
    # 重跑一次，代价是几万 token）。把默认对齐成"都不带"会让人以为导出坏了。
    include_evidence = _query_bool(request.query.get("includeEvidence"), default=True)

    if fmt not in ("markdown", "html", "json"):
        raise InvalidOptionError(
            f"不支持的导出格式: {fmt!r}",
            detail={"field": "format", "accepted": ["markdown", "html", "json"]},
        )

    record = service.get_task(task_id)
    report = record.report
    if report is None:
        # 报告还没出来（或整单失败）。区分这两种情况，调用方才好决定是等还是重提。
        if record.status in ("queued", "running"):
            return _problem(
                409,
                "REPORT_NOT_READY",
                f"报告尚未生成完成（当前状态：{record.status}），请稍后再试",
                detail={
                    "taskId": task_id,
                    "status": record.status,
                    "pollUrl": f"{_PREFIX}/readings/{task_id}",
                },
            )
        raise JieduError(
            f"该任务没有可导出的报告（状态：{record.status}）",
            detail={"taskId": task_id, "status": record.status, "error": record.error},
        )

    stem = f"bazi-reading-{report.report_id}"
    if fmt == "json":
        payload = (
            report.to_dict_redacted(include_evidence=include_evidence)
            if redact
            else report.to_dict(include_evidence=include_evidence)
        )
        return Response(
            200,
            payload,
            headers={"Content-Disposition": f'attachment; filename="{stem}.json"'},
        )

    if fmt == "html":
        html = to_html(report, redacted=redact)
        return Response(
            200,
            html,
            headers={"Content-Disposition": f'attachment; filename="{stem}.html"'},
            content_type=HTML_CONTENT_TYPE,
        )

    text = to_markdown(report, redacted=redact)
    return Response(
        200,
        text,
        headers={"Content-Disposition": f'attachment; filename="{stem}.md"'},
        content_type=MARKDOWN_CONTENT_TYPE,
    )


def _events(task_id: str, service: ReadingService) -> Response:
    """SSE 进度流。

    生成器内部捕获一切异常并转成 `error` 事件 —— 流已经以 200 开头发出，
    此时再改状态码已经来不及了，只能把错误作为事件内容送出去。
    """
    return Response(
        200,
        stream=_sse_stream(task_id, service),
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        content_type=SSE_CONTENT_TYPE,
    )


def _sse_stream(task_id: str, service: ReadingService) -> Iterator[str]:
    started = time.monotonic()
    seen: set[str] = set()
    last_progress: tuple[int, int] | None = None
    poll_url = f"{_PREFIX}/readings/{task_id}"

    yield _sse("open", {"taskId": task_id, "pollUrl": poll_url})

    while True:
        try:
            record = service.get_task(task_id)
        except JieduError as exc:
            yield _sse("error", exc.to_dict())
            return

        progress = (record.progress_done, record.progress_total)
        if progress != last_progress:
            last_progress = progress
            yield _sse(
                "progress",
                {
                    "done": record.progress_done,
                    "total": record.progress_total,
                    "percent": record.percent,
                    "currentSection": record.current_section,
                    "completedSections": list(record.completed_sections),
                },
            )

        for key in record.completed_sections:
            if key in seen:
                continue
            seen.add(key)
            # 这里只报"哪一节完成了"。单节耗时最终会出现在报告的
            # `sections[].elapsedMs` 里 —— 进度流是进度通道，不该兼职数据通道，
            # 否则同一条信息在流里和报告里各有一份，迟早会不一致。
            yield _sse("section", {"key": key, "completed": True})

        if record.status in ("succeeded", "partial", "failed", "expired"):
            yield _sse(
                "done",
                {
                    "status": record.status,
                    "reportUrl": poll_url,
                    "warnings": list(record.warnings),
                },
            )
            return

        if time.monotonic() - started > _SSE_MAX_SECONDS:
            yield _sse("timeout", {"seconds": int(_SSE_MAX_SECONDS), "pollUrl": poll_url})
            return

        time.sleep(_SSE_INTERVAL)


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# --------------------------------------------------------------------------- #
# 响应构造
# --------------------------------------------------------------------------- #

def _error_response(exc: JieduError) -> Response:
    status = ERROR_STATUS.get(exc.code, 500)
    headers: dict[str, str] = {}
    if status == 429:
        retry_after = exc.detail.get("retryAfterSeconds") if exc.detail else None
        headers["Retry-After"] = str(retry_after if isinstance(retry_after, int) else 30)
    return Response(status, {"error": exc.to_dict()}, headers=headers)


def _problem(status: int, code: str, message: str, detail: Any = None) -> Response:
    payload: dict[str, Any] = {"code": code, "message": message}
    if detail:
        payload["detail"] = detail
    return Response(status, {"error": payload})


def _not_found(path: str) -> Response:
    return _problem(
        404,
        "NOT_FOUND",
        f"没有这个端点：{path}",
        detail={"hint": "GET / 可以看到全部端点"},
    )


def _method_not_allowed(*allowed: str) -> Response:
    return Response(
        405,
        {
            "error": {
                "code": "METHOD_NOT_ALLOWED",
                "message": f"该端点只接受：{'、'.join(allowed)}",
                "detail": {"allowed": list(allowed)},
            }
        },
        headers={"Allow": ", ".join(allowed)},
    )


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #

def _normalize_path(path: str) -> str:
    """归一化路径。

    只做两件事：剥掉查询串、合并重复斜杠与尾部斜杠。
    刻意**不做** URL 解码 —— 那属于适配器（它拿到的是原始报文），
    内核只处理已经解码好的路径，避免同一段路径被解码两次。
    """
    cleaned = path.split("?", 1)[0]
    while "//" in cleaned:
        cleaned = cleaned.replace("//", "/")
    if len(cleaned) > 1:
        cleaned = cleaned.rstrip("/")
    return cleaned


def _poll_interval(length: str) -> int:
    """建议的轮询间隔。

    长篇档位单节耗时长，轮询太密只会白跑；短篇档位要让它显得跟手。
    """
    return 2500 if length == "detailed" else 1500


def _query_bool(value: Any, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("false", "0", "no", "off", "")


def _audience_or_default(value: Any) -> str:
    """把 `?audience=` 解析成合法的读者类型，非法值拒不静默兜底。

    **不能直接 `or DEFAULT_AUDIENCE`**：那样写拼错的 `?audience=practioner`
    会安静地回落到 `beginner`，调用方拿到 200 和一份**看起来很正常**的
    目录，永远不知道自己问错了 —— 而它会照着这份目录去写集成。
    同一个参数名在 `POST /v1/readings` 上是判 400 的（`ReadingRequest.parse`），
    两个端点两种判决比一处小 bug 更糟：调用方无法形成一致的预期。
    """
    if value is None or str(value).strip() == "":
        return DEFAULT_AUDIENCE
    candidate = str(value).strip()
    if candidate not in SUPPORTED_AUDIENCES:
        raise InvalidOptionError(
            f"不支持的读者类型: {candidate!r}",
            detail={"field": "audience", "accepted": list(SUPPORTED_AUDIENCES)},
        )
    return candidate
