"""后台任务执行器。

为什么用线程池而不是进程池或异步框架？

    解读任务的瓶颈是**等待大模型返回**，属于 IO 密集而非 CPU 密集。
    线程完全够用，而且与"核心零第三方依赖"的定位相容 ——
    `concurrent.futures` 是标准库。

两层并发控制：

    **任务级**（`BoundedSemaphore`）—— 限制同时在跑的解读任务数。
        这是保护上游大模型配额和本机资源的主闸门。超额的任务
        在池里排队而不是被拒绝，因为它最终会跑完，只是慢一点。

    **章节级**（由策略内部的线程池控制）—— 见 `strategies/sectioned.py`。

一个必须承认的边界：进程重启会让所有排队与进行中的任务丢失。
这是"不落盘"定位下明确接受的取舍 —— 调用方重新提交即可。
要消除它，把 `TaskStore` 换成 Redis 实现并让任务可恢复即可，接口已经留好。
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

__all__ = ["BackgroundRunner"]

logger = logging.getLogger("bazi_jiedu.runner")


class BackgroundRunner:
    """受限的后台执行器。"""

    def __init__(
        self,
        *,
        max_workers: int = 4,
        max_concurrency: int = 4,
        name_prefix: str = "bazi-jiedu",
    ) -> None:
        self._pool = ThreadPoolExecutor(
            max_workers=max(1, max_workers), thread_name_prefix=name_prefix
        )
        self._capacity = max(1, max_concurrency)
        self._gate = threading.BoundedSemaphore(self._capacity)
        self._reaper: threading.Thread | None = None
        self._stop = threading.Event()
        # 在跑任务数的独立计数。为什么不直接读信号量的内部值：
        # 那是私有属性，而且它只反映"持有许可"的数量，
        # 我们真正想知道的是"能不能再收一单"，需要一个可读的公开指标。
        self._active = 0
        self._lock = threading.Lock()

    # -------------------------------------------------------------- 容量 --
    @property
    def capacity(self) -> int:
        return self._capacity

    def in_flight(self) -> int:
        """正在执行的任务数（不含尚未拿到许可、在池里排队的）。"""
        with self._lock:
            return self._active

    def has_capacity(self) -> bool:
        return self.in_flight() < self._capacity

    def snapshot(self) -> dict[str, int]:
        return {"inFlight": self.in_flight(), "capacity": self._capacity}

    # -------------------------------------------------------------- 提交 --
    def submit(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """提交一个后台任务。

        刻意不返回 Future：调用方通过任务表查询状态，不直接持有 Future。
        这样将来换成"任务表落到 Redis、由另一个进程消费"时，
        调用方代码无需改动。
        """
        self._pool.submit(self._guarded, fn, *args, **kwargs)

    def _guarded(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        with self._gate:
            with self._lock:
                self._active += 1
            try:
                fn(*args, **kwargs)
            except Exception:  # noqa: BLE001 - 后台线程绝不能静默死亡
                logger.exception("后台任务执行失败")
            finally:
                with self._lock:
                    self._active -= 1

    # ------------------------------------------------------------ 清理线程 --
    def start_reaper(self, purge: Callable[[], Any], *, interval_seconds: float = 300.0) -> None:
        """启动后台清理线程，周期回收过期任务与缓存。

        用守护线程 + Event 等待而不是 sleep 循环：这样 shutdown 时
        能立刻退出，不会让进程挂住几秒。
        """
        if self._reaper is not None:
            return

        def loop() -> None:
            while not self._stop.wait(interval_seconds):
                try:
                    purge()
                except Exception:  # noqa: BLE001
                    logger.exception("清理过期任务失败")

        self._reaper = threading.Thread(target=loop, name="bazi-jiedu-reaper", daemon=True)
        self._reaper.start()

    # -------------------------------------------------------------- 关闭 --
    def shutdown(self, *, wait: bool = False, timeout: float | None = None) -> None:
        self._stop.set()
        self._pool.shutdown(wait=wait, cancel_futures=not wait)
        if timeout is not None:
            time.sleep(0)  # 保持参数语义，未来接入更细粒度的超时控制
