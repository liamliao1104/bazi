"""端口的内存实现与空实现。

    memory_tasks.py      异步任务表（内存 + TTL）
    memory_cache.py      报告缓存（LRU + TTL）
    null_repository.py   报告仓储的空实现

三者默认都不落盘，这是"最低成本、最低合规风险"定位下的主动选择：
服务端不保存任何出生信息与报告内容，天然不受"个人信息存储"相关义务约束。
将来要做历史记录，实现 `ReadingRepository` 协议即可，业务代码不动。
"""

from __future__ import annotations

__all__: list[str] = []
