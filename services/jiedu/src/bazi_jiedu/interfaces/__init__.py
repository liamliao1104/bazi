"""接口层。

    api/router.py        框架无关的路由内核（业务逻辑只在这里写一次）
    api/stdlib_server.py 零依赖 HTTP 服务器（标准库，开箱即用）
    api/fastapi_app.py   生产级 ASGI 适配器（可选依赖）
    cli.py               命令行
    render.py            报告 → Markdown
    skill.py             JSON 进 / JSON 出（给 WorkBuddy Skill 与自动化用）

**接口层是薄壳。** 它只负责协议翻译：JSON ↔ DTO、异常 ↔ 状态码、
字典 ↔ 报告对象。任何业务判断都不写在这里 —— 一旦某个入口开始
"自己算一点"，就会立刻出现"REST 与 CLI 结果不一致"的经典问题。

适配器之间的关系值得说明白：`stdlib_server` 与 `fastapi_app`
**共用同一个 `router.handle`**，不是各写一套路由。多写一套路由意味着
两套行为，而两套行为在几个月后必然会分叉。
"""

from __future__ import annotations

__all__: list[str] = []
