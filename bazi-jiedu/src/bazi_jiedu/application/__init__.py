"""应用层：用例编排。

只依赖领域层的模型与规则，通过 `ports.py` 声明对外部世界
（大模型、缓存、任务表、内容审核）的需求，具体实现由组合根注入。

对外唯一门面是 `ReadingService`。
"""

from __future__ import annotations

__all__: list[str] = []
