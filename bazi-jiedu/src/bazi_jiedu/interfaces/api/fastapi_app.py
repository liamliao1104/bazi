"""FastAPI 适配器（可选依赖）。

## 为什么是"受控的模块级导入"

`FastAPI` 与 `uvicorn` 都在 `pyproject.toml` 的**可选**依赖里 ——
核心链路只依赖标准库。那么本模块被人 import 时，环境里可能根本没有
FastAPI。于是有三种选择：

    1. 模块级直接 import      → 没装 FastAPI 的机器上 import 本模块就炸，
                               连带把 `interfaces` 包也带崩
    2. 函数内局部导入          → 看着最干净，但会毁掉 `/openapi.json`：
                               本文件有 `from __future__ import annotations`，
                               函数内导入的名字在运行时不存在于模块命名空间，
                               FastAPI 解析注解时会得到无法求值的 ForwardRef
    3. 模块级 try/except      → 本文件采用的做法

第 3 种的代价是"缺依赖时模块里的名字是 None"，所以配了
`pyproject.toml` 里针对本模块的 mypy 放宽。这个代价换来的是：
**缺依赖时 import 依然成功**，`create_app()` 才报错并给出安装提示。

## 只有一个路由

所有请求都进同一个 catch-all，再交给 `router.handle`。
看起来"不够 FastAPI"，但这是刻意的：

    两套路由表 = 两套行为。几个月后必然分叉，而分叉的表现是
    "stdlib 服务器上好的接口在 FastAPI 上 404"，且很难查。

`/docs` 不会因此变得没用 —— OpenAPI 的 paths 由 `router.ENDPOINTS`
这一张共享表生成（见 `_install_openapi`），所以文档里的端点
与实际路由的端点来自同一处，不可能对不上。
"""

from __future__ import annotations

import logging
from typing import Any

from ...application.service import ReadingService, create_default_service
from .router import ENDPOINTS, handle

# `app` 刻意不列进 __all__：它是 PEP 562 惰性属性，模块级并不存在这个名字，
# 列进去会让静态检查报"未定义"，也让 `from ... import *` 意外触发一次
# 完整的应用构造。uvicorn 用 getattr 取它，不受影响。
__all__ = ["create_app", "FASTAPI_AVAILABLE"]

logger = logging.getLogger("bazi_jiedu.api.fastapi")

try:  # pragma: no cover - 取决于运行环境是否安装可选依赖
    from fastapi import FastAPI
    from fastapi import Request as FastAPIRequest
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse, StreamingResponse
    from fastapi.responses import Response as FastAPIResponse
    from starlette.concurrency import run_in_threadpool

    FASTAPI_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover
    FastAPI = None  # type: ignore[assignment,misc]
    CORSMiddleware = None  # type: ignore[assignment,misc]
    FastAPIRequest = None  # type: ignore[assignment,misc]
    JSONResponse = None  # type: ignore[assignment,misc]
    FastAPIResponse = None  # type: ignore[assignment,misc]
    StreamingResponse = None  # type: ignore[assignment,misc]
    run_in_threadpool = None  # type: ignore[assignment]
    FASTAPI_AVAILABLE = False


class _JSONResponse(JSONResponse if FASTAPI_AVAILABLE else object):  # type: ignore[misc]
    """把无法直接序列化的值降级成字符串，而不是抛 500。

    报告结构里不该出现不可序列化的值，但"不该出现"和"不会出现"是两回事。
    接口层作为最外层，宁可把可疑值当字符串输出，也不该让整份报告
    因为一个意外类型而全军覆没。
    """

    def render(self, content: Any) -> bytes:
        import json

        return json.dumps(
            content,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")


def create_app(
    *,
    service: ReadingService | None = None,
    cors_origins: tuple[str, ...] = ("*",),
) -> Any:
    """构造 ASGI 应用。

    `cors_origins` 默认放开是为了让 Web 演示页能直接调；
    生产环境请收紧到具体域名 —— 报告本身不含密钥，但
    "任何站点都能替你向本服务发起解读"会被人白嫖 token 配额。

    未传入 `service` 时按**宽松模式**装配（`require_api_key=False`），
    与零依赖的 `build_server` 保持一致。理由也一样：`uvicorn ...:app`
    在缺凭据时若直接崩掉，`/health` 与 `/v1/meta` 就一起没了 ——
    而这两个端点恰恰是配凭据**之前**唯一的自检手段。真正需要 Key 的
    生成请求会在提交时拿到 503 `CONFIGURATION_ERROR`，照样响亮。
    """
    if not FASTAPI_AVAILABLE:
        raise ModuleNotFoundError(
            "未安装 FastAPI。请执行：pip install 'bazi-jiedu[server]'，"
            "或改用零依赖的 bazi-jiedu serve。"
        )

    resolved = service or create_default_service(require_api_key=False)

    application = FastAPI(
        title="bazi-jiedu",
        version=_version(),
        summary="八字解读 API",
        description=(
            "消费 bazi-paipan 的排盘结果，先由确定性规则推导出可追溯的事实与依据，"
            "再交由大模型逐条给出「断语 + 理由」，产出过程可追溯的结构化解读报告。\n\n"
            "接口契约详见仓库内 `docs/api-contract.md`。"
        ),
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        # 鉴权相关的请求头必须在这里放行，否则浏览器会在**预检**阶段
        # 就拦掉请求 —— 表现是"什么都没发出去，控制台报 CORS 错误"，
        # 而服务端日志里一片干净，排查方向会被完全带偏。
        allow_headers=[
            "Content-Type",
            "Accept",
            "Authorization",
            "X-Api-Token",
            "X-WX-OPENID",
        ],
    )

    # `include_in_schema=False` 是**声明式**地把它挡在文档之外，而不是
    # 事后从 schema 里删。事后删的写法踩过一次坑：这里原本是
    # `paths.pop("/{full_path:path}")`，但 FastAPI 生成 schema 时会把
    # 路径参数的转换器后缀去掉，键实际是 `/{full_path}` —— 于是那行代码
    # 从来没生效过，`/docs` 里一直挂着 4 个不存在的端点（GET/POST/DELETE/
    # OPTIONS 各一个），还因为 operationId 重复触发一堆警告。
    # 更糟的是它与本模块文档里"文档端点不可能对不上"的承诺正好相反。
    @application.api_route(
        "/{full_path:path}",
        methods=["GET", "POST", "DELETE", "OPTIONS"],
        include_in_schema=False,
    )
    async def dispatch(request: FastAPIRequest, full_path: str) -> FastAPIResponse:
        path = "/" + full_path.lstrip("/")
        query = dict(request.query_params)

        body: Any = None
        if request.method in ("POST", "PUT", "PATCH"):
            raw = await request.body()
            if raw.strip():
                import json

                try:
                    body = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError as exc:
                    return _JSONResponse(
                        status_code=400,
                        content={
                            "error": {
                                "code": "INVALID_JSON",
                                "message": f"请求体不是合法 JSON：{exc}",
                            }
                        },
                    )

        response = await run_in_threadpool(
            handle,
            request.method,
            path,
            query,
            body,
            service=resolved,
            headers={key.lower(): value for key, value in request.headers.items()},
        )

        headers = dict(response.headers)
        stream = response.stream
        if stream is not None:
            # **必须是 `StreamingResponse`**，不能是 `Response`。
            # `Response.render()` 会对 content 调 `.encode()` —— 传进去一个
            # 生成器，请求当场 AttributeError 500。这个错误只在"真的有人
            # 打开进度流"时才出现，而 `/events` 正是 Web 前端唯一会用的
            # 那个端点：其它接口都测过了，这条路径照样可以是全坏的。
            return StreamingResponse(
                content=stream,
                status_code=response.status,
                media_type=response.content_type,
                headers=headers,
            )
        if isinstance(response.body, str):
            return FastAPIResponse(
                content=response.body,
                status_code=response.status,
                media_type=response.content_type,
                headers=headers,
            )
        return _JSONResponse(
            status_code=response.status, content=response.body, headers=headers
        )

    _install_openapi(application)
    return application


def _install_openapi(application: Any) -> None:
    """把 `router.ENDPOINTS` 灌进 OpenAPI 文档。

    没有这一步，`/docs` 就是一幅空白 —— catch-all 由
    `include_in_schema=False` 挡在文档之外，而它又是全部路由。
    补上这一步之后，文档的端点表与实际路由表同源，所以不会说谎。

    catch-all 自身不在这里处理 —— 它由 `create_app` 里的
    `include_in_schema=False` 声明式地排除在外（理由见那里的注释）。
    这里**只做加法**，不做减法：一处"添加声明的端点"、一处"声明哪些
    不进文档"，各自单一职责；混在一起写，就又会回到
    "以为删掉了、其实键名不对"那种状态。
    """
    original = application.openapi

    def custom_openapi() -> dict[str, Any]:
        cached = application.openapi_schema
        if isinstance(cached, dict):
            return cached

        schema: dict[str, Any] = original()
        paths: dict[str, Any] = schema.setdefault("paths", {})

        for spec in ENDPOINTS:
            entry = paths.setdefault(spec.path, {})
            operation: dict[str, Any] = {
                "operationId": spec.operation_id,
                "summary": spec.summary,
                "tags": [spec.tag],
                "responses": {
                    str(spec.success_status): {"description": "成功"},
                    "400": {"description": "请求非法（INVALID_CHART / INVALID_OPTION）"},
                    "404": {"description": "任务不存在（TASK_NOT_FOUND）"},
                    "410": {"description": "任务已过期（TASK_EXPIRED）"},
                    "422": {"description": "内容被安全策略拦截（CONTENT_BLOCKED）"},
                    "429": {"description": "超出并发上限（RATE_LIMITED）"},
                    "502": {"description": "上游大模型不可用（LLM_UNAVAILABLE）"},
                    "503": {"description": "服务未正确配置（CONFIGURATION_ERROR）"},
                },
            }
            if spec.path_params:
                operation["parameters"] = [
                    {
                        "name": name,
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string"},
                    }
                    for name in spec.path_params
                ]
            entry[spec.method.lower()] = operation

        application.openapi_schema = schema
        return schema

    application.openapi = custom_openapi


def _version() -> str:
    from ... import __version__

    return __version__


# 惰性单例的缓存。用字典而不是 `global app = ...`：模块级必须存在
# `app` 这个名字，`__getattr__` 才会被触发 —— 一旦在模块里写
# `app: Any = None` 占位，属性就"存在"了，`__getattr__` 永远不执行，
# `uvicorn ...:app` 拿到的会是 None。
_LAZY: dict[str, Any] = {}


def __getattr__(name: str) -> Any:
    """PEP 562 惰性属性。

    `app` 必须是惰性的：模块级 `app = create_app()` 会让 import 带上副作用
    （读环境变量、构造 LLM 客户端），而 import 一个模块不该有副作用 ——
    测试只想 import `ENDPOINTS` 时，不该被迫先配好 API Key。

    惰性之后 `uvicorn bazi_jiedu.interfaces.api.fastapi_app:app`
    依然可用：uvicorn 取属性时会走这里。
    """
    if name == "app":
        if "app" not in _LAZY:
            _LAZY["app"] = create_app()
        return _LAZY["app"]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
