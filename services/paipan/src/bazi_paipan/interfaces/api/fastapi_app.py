"""FastAPI 适配器（可选依赖）。

本模块把框架无关的 `Router` 包成 FastAPI 应用，
从而额外获得自动生成的 OpenAPI 文档与异步并发能力。

依赖关系说明：FastAPI 是**可选**依赖。
未安装时，仍可使用 `stdlib_server` 提供完全相同的 REST 接口。

启动方式::

    uvicorn bazi_paipan.interfaces.api.fastapi_app:app --reload
    # 或
    python -m bazi_paipan serve --port 8000

实现注意（踩过的坑）
--------------------
本模块启用了 `from __future__ import annotations`，所有注解在运行时都是字符串，
由 FastAPI / Pydantic 在生成 OpenAPI 文档时到**模块全局命名空间**里解析。
因此 `Request`、`JSONResponse` 等名字**必须**在模块级别可见：
若把它们写在函数体内 `import`，注解会解析成无法求值的 ForwardRef，
导致 `/openapi.json` 直接抛 `PydanticUserError`（接口本身能跑，文档全废）。

这里采用「模块级受控导入」：导入失败时把名字置为 None，
使本模块在未安装 FastAPI 的环境下依然可被安全 import，
真正调用 `create_app()` 时才给出明确的安装提示。
"""

from __future__ import annotations

from typing import Any

from .router import Response, build_router

# `app` 由模块级 PEP 562 `__getattr__` 惰性提供（见文件末尾），
# 因此这里的 __all__ 声明对静态检查器不可见。
__all__ = ["create_app", "app", "FASTAPI_AVAILABLE"]  # noqa: F822

try:  # pragma: no cover - 取决于运行环境
    from fastapi import FastAPI, Request
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse

    FASTAPI_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover
    # 可选依赖缺失：把名字置为 None，使本模块仍可被安全 import
    FastAPI = None  # type: ignore[misc,assignment]
    Request = None  # type: ignore[misc,assignment]
    CORSMiddleware = None  # type: ignore[misc,assignment]
    JSONResponse = None  # type: ignore[misc,assignment]
    FASTAPI_AVAILABLE = False

_MISSING_HINT = (
    "未安装 FastAPI。请执行 `pip install fastapi uvicorn`，"
    "或改用零依赖的 `python -m bazi_paipan serve --engine stdlib`。"
)


def create_app() -> Any:  # 返回类型依赖可选依赖，用 Any 避免导入期报错
    if not FASTAPI_AVAILABLE:
        raise ModuleNotFoundError(_MISSING_HINT)

    router = build_router()

    application = FastAPI(
        title="八字排盘 API",
        version="0.1.0",
        description=(
            "输入出生时间、出生地与性别，输出四柱八字、真太阳时、大运流年，"
            "以及空亡、十神、藏干、纳音、十二长生、神煞等分析结果。"
        ),
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @application.get("/", tags=["meta"])
    async def index() -> dict[str, Any]:
        return router.handle("GET", "/").body

    @application.get("/health", tags=["meta"])
    async def health() -> dict[str, Any]:
        return router.handle("GET", "/health").body

    @application.get("/v1/meta", tags=["meta"])
    async def meta() -> dict[str, Any]:
        return router.handle("GET", "/v1/meta").body

    @application.get("/v1/analyzers", tags=["meta"])
    async def analyzers() -> dict[str, Any]:
        return router.handle("GET", "/v1/analyzers").body

    @application.get("/v1/cities", tags=["meta"])
    async def cities(q: str = "", name: str = "", keyword: str = "") -> dict[str, Any]:
        return router.handle("GET", "/v1/cities", {"q": q or name or keyword}).body

    @application.get("/v1/solar-terms", tags=["calendar"])
    async def solar_terms(year: int = 2024, tz: float = 8.0) -> dict[str, Any]:
        return router.handle("GET", "/v1/solar-terms", {"year": year, "tz": tz}).body

    # 这两个路由直接返回 JSONResponse，故标注 response_model=None，
    # 避免 FastAPI 试图为响应体推导 Pydantic 模型。
    @application.post("/v1/charts", tags=["chart"], response_model=None)
    async def cast(request: Request) -> Any:
        payload = await request.json()
        if not isinstance(payload, dict):
            return JSONResponse(
                status_code=400,
                content={"error": {"code": "INVALID_BODY", "message": "请求体必须是 JSON 对象"}},
            )
        return _to_response(router.handle("POST", "/v1/charts", {}, payload))

    @application.get("/v1/charts/preview", tags=["chart"], response_model=None)
    async def cast_preview(request: Request) -> Any:
        query = dict(request.query_params.items())
        return _to_response(router.handle("GET", "/v1/charts/preview", query, {}))

    @application.exception_handler(Exception)
    async def unhandled(_request: Request, exc: Exception) -> Any:  # pragma: no cover
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "INTERNAL_ERROR", "message": str(exc)}},
        )

    return application


def _to_response(response: Response) -> Any:
    return JSONResponse(
        status_code=response.status,
        content=response.body,
        headers=dict(response.headers),
    )


def __getattr__(name: str) -> Any:  # PEP 562
    """惰性暴露模块级 `app`。

    若在模块顶层直接 `app = create_app()`，则只要 import 本模块就会
    在未安装 FastAPI 时抛错——这会让「可选依赖」形同虚设
    （例如仅做反射或文档生成时不该失败）。改为按需构造。
    """
    if name == "app":
        return create_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
