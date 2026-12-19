"""内存任务表。

## 两段式过期

任务过期不做成"删除"，而是分成两步：

    1. 到 `expires_at`：状态置为 `expired`，**报告内容置空**
       —— 内存立刻释放，但记录还在，于是查询能明确回答
       "这个任务的结果已过保留期"，而不是含糊的"任务不存在"。
    2. 再过一个宽限期：整条记录删除。

区分这两步是为了错误信息准确。把"过期"和"不存在"报成同一个错误，
调用方就无法判断是该重试还是该放弃。

## 并发

`update` 在锁内做，因为它是**读-改-写**的临界区（例如
"把已完成章节追加进元组"）。任务表的调用者来自多个生成线程，
不加锁会出现丢更新的经典问题：两个章节同时完成，只有一条被记进
`completed_sections`。
"""

from __future__ import annotations

import threading
from dataclasses import fields
from datetime import datetime, timedelta
from typing import Any

from ...application.ports import Clock, TaskRecord

__all__ = ["MemoryTaskStore"]

# 允许通过 update 修改的字段。用 dataclass 的字段表推导，
# 而不是手写清单 —— 手写清单会在 TaskRecord 加字段时悄悄漏掉，
# 表现为"某个进度字段永远不更新"这种难查的 bug。
_IMMUTABLE: frozenset[str] = frozenset({"task_id", "created_at"})
_UPDATABLE: frozenset[str] = frozenset(
    f.name for f in fields(TaskRecord) if f.name not in _IMMUTABLE
)


class MemoryTaskStore:
    """进程内任务表。符合 `TaskStore` 协议。"""

    def __init__(
        self,
        *,
        clock: Clock,
        max_records: int = 512,
        expired_grace_seconds: int = 1800,
    ) -> None:
        self._records: dict[str, TaskRecord] = {}
        self._lock = threading.RLock()
        self._clock = clock
        self._max_records = max(1, max_records)
        self._grace = timedelta(seconds=max(0, expired_grace_seconds))

    # ---------------------------------------------------------------- 写 --
    def create(self, record: TaskRecord) -> None:
        with self._lock:
            self._records[record.task_id] = record
            if len(self._records) > self._max_records:
                self._evict(len(self._records) - self._max_records)

    def update(self, task_id: str, **changes: Any) -> None:
        unknown = set(changes) - _UPDATABLE
        if unknown:
            raise ValueError(
                f"试图更新任务的不存在或不可变字段：{'、'.join(sorted(unknown))}"
            )
        with self._lock:
            record = self._records.get(task_id)
            if record is None:
                return
            for name, value in changes.items():
                setattr(record, name, value)

    # ---------------------------------------------------------------- 读 --
    def get(self, task_id: str) -> TaskRecord | None:
        with self._lock:
            return self._records.get(task_id)

    def count(self) -> int:
        with self._lock:
            return len(self._records)

    def stats(self) -> dict[str, Any]:
        """观测用快照：任务表里各状态的分布。"""
        with self._lock:
            distribution: dict[str, int] = {}
            for record in self._records.values():
                distribution[record.status] = distribution.get(record.status, 0) + 1
            return {"total": len(self._records), "byStatus": distribution}

    # ---------------------------------------------------------------- 清理 --
    def purge_expired(self, now: datetime) -> int:
        """回收过期任务。返回被处理（置空或删除）的记录数。"""
        handled = 0
        with self._lock:
            for task_id, record in list(self._records.items()):
                if now <= record.expires_at:
                    continue
                if record.status != "expired":
                    # 第一步：保留记录、释放报告
                    record.status = "expired"
                    record.report = None
                    handled += 1
                elif now > record.expires_at + self._grace:
                    # 第二步：整条删除
                    del self._records[task_id]
                    handled += 1
        return handled

    # ---------------------------------------------------------------- 内部 --
    def _evict(self, count: int) -> None:
        """超容量时优先淘汰已终态、且创建最早的任务。

        优先淘汰终态而不是纯粹按时间，是为了不让"刚提交还在跑"
        的任务被清理掉 —— 那会让用户拿不到任何结果。
        """
        terminal = ("succeeded", "partial", "failed", "expired")
        candidates = sorted(
            (r for r in self._records.values() if r.status in terminal),
            key=lambda r: r.created_at,
        )
        removed = 0
        for record in candidates:
            if removed >= count:
                break
            self._records.pop(record.task_id, None)
            removed += 1

        if removed < count:
            # 终态任务不够清，只能按创建时间动运行中的任务
            remaining = sorted(self._records.values(), key=lambda r: r.created_at)
            for record in remaining[: count - removed]:
                self._records.pop(record.task_id, None)
