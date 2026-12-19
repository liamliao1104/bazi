"""接口层。

对外提供三种交付形态，全部复用同一个 `BaziService`：

    api    REST 接口（零依赖标准库服务器 + 可选 FastAPI 适配器）
    cli    命令行工具（python -m bazi_paipan ...）
    skill  Agent / WorkBuddy Skill 适配器（JSON in / JSON out）

另提供共用的文本渲染器（render），保证各入口展示口径一致。
"""

from .render import render_markdown, render_text

__all__ = ["render_text", "render_markdown"]
