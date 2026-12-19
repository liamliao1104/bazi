"""报告缓存：LRU + TTL。

**为什么值得做**：一次六节的解读要 6—8 次大模型调用。而"同一个八字"
在这类服务里是高频重复的 —— 用户改一下篇幅档位、换个生成策略、
刷新页面重试，都会重算同一份命盘。命中缓存时这一单的成本是零。

**为什么必须配 LRU + TTL 双约束**：

- 只有 TTL：容量无上限，长时间运行必然吃满内存。
- 只有 LRU：报表口径更新后，旧报告可能永远留在缓存里被返回。

TTL 与 LRU 缺一不可，而且缓存键里还带了三个版本常量
（见 `application/service.py::build_cache_key`），三层保险。

## 为什么可以直接共享报告对象

`ReadingReport` 是 frozen dataclass，字段全是不可变类型（tuple / str / int /
frozen dataclass）。取出去之后没人能改到缓存里那份，所以**不需要深拷贝**。
这不是巧合，是当初把报告设计成不可变结构的直接收益 ——
否则每次缓存命中都要拷贝一次几百 KB 的结构，命中反而变慢。
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Any

from ...application.ports import Clock
from ...domain.models.report import ReadingReport

__all__ = ["MemoryReportCache"]


class MemoryReportCache:
    """进程内报告缓存。符合 `ReportCache` 协议。"""

    def __init__(
        self,
        *,
        clock: Clock,
        ttl_seconds: int = 21600,
        max_items: int = 256,
    ) -> None:
        self._entries: OrderedDict[str, tuple[datetime, ReadingReport]] = OrderedDict()
        self._lock = threading.Lock()
        self._clock = clock
        self._ttl = timedelta(seconds=max(1, ttl_seconds))
        self._max_items = max(1, max_items)
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    # ---------------------------------------------------------------- 读 --
    def get(self, key: str) -> ReadingReport | None:
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self._misses += 1
                return None
            deadline, report = entry
            if now >= deadline:
                del self._entries[key]
                self._misses += 1
                return None
            self._entries.move_to_end(key)
            self._hits += 1
            return report

    # ---------------------------------------------------------------- 写 --
    def put(self, key: str, report: ReadingReport) -> None:
        deadline = self._clock() + self._ttl
        with self._lock:
            if key in self._entries:
                self._entries[key] = (deadline, report)
                self._entries.move_to_end(key)
            else:
                self._entries[key] = (deadline, report)
            while len(self._entries) > self._max_items:
                self._entries.popitem(last=False)
                self._evictions += 1

    # ---------------------------------------------------------------- 维护 --
    def purge_expired(self, now: datetime) -> int:
        removed = 0
        with self._lock:
            for key, (deadline, _) in list(self._entries.items()):
                if now >= deadline:
                    del self._entries[key]
                    removed += 1
        return removed

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    # ---------------------------------------------------------------- 观测 --
    def stats(self) -> dict[str, Any]:
        with self._lock:
            total = self._hits + self._misses
            return {
                "size": len(self._entries),
                "maxItems": self._max_items,
                "ttlSeconds": int(self._ttl.total_seconds()),
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
                "hitRate": round(self._hits / total, 4) if total else 0.0,
            }
