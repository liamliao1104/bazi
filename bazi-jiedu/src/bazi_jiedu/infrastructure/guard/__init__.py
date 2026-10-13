"""内容安全审核。

    rules.py             规则层（正则 + 关键词，始终开启，零成本）
    zhipu_moderation.py  模型层复核（可选，需额外一次调用）
"""

from __future__ import annotations

__all__: list[str] = []
