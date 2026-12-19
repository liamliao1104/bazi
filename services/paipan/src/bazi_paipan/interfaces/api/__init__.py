"""REST 接口层。

    router          框架无关的路由内核（纯函数）
    stdlib_server   零依赖 HTTP 服务器（标准库实现）
    fastapi_app     FastAPI 适配器（可选依赖）

设计要点：**业务逻辑不在 controller 里**。
所有适配器都只是给 `Router` 套一层薄壳，因此不同技术栈的接口行为完全一致，
迁移框架时只需重写壳，不动内核。
"""

from .router import Response, Router, build_router

__all__ = ["Router", "Response", "build_router"]
