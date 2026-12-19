"""内存准入控制器：按身份的滑动窗口限流 + 全实例的每日 token 预算。

## 为什么额度按「章节单元」而不是「提交次数」

一次解读请求的成本不是常数。`sections` 参数允许调用方自选章节，
而解析层**只去重、不设上限**（`dto._parse_sections`），注册表里有 16 节；
再叠加 `MAX_ATTEMPTS=3`，一次 POST 最坏触发 16 × 3 = 48 次模型调用。

若按"次数"计额度（例如"每小时 3 次"），攻击者只要每次都要满 16 节，
实际就能把额度放大到约 144 次调用/小时 —— 限流表报的是"3"，账单上
写的是 144。按章节单元计，16 节的请求就吃掉 16 个单元，放大器被关掉。

## 为什么是「预留 → 结算」而不是「检查 → 计数」

后者防不住并发：四个请求同时进来时，"检查"看到的都是同一个未增长的
计数，四个全过 —— 而每一个都是数万 token 的真实开销。熔断在这一刻
失守，且失守规模恰好等于并发度。预留则是在决定受理的同一瞬间把额度
占掉，"还没跑完"也计入，跑完再按实际用量多退少补。

## 单实例边界

与 `MemoryTaskStore` 同根因：状态在进程内，不能水平扩容，重启即丢。
ADR-14 已接受这个取舍。要扩容，把本实现换成 Redis 实现即可 ——
但**限流与任务表必须一起外置**，否则两个实例各持一份计数，
实际额度变成"配置值 × 实例数"。
"""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta
from typing import Any, Final

from ...application.ports import Clock, Reservation
from ...domain.errors import QuotaExceededError, RateLimitedError

__all__ = ["MemoryAdmissionController"]

_SECONDS_PER_DAY: Final[int] = 86400


class MemoryAdmissionController:
    """进程内准入控制器。符合 `AdmissionController` 协议。

    全部状态在一把锁下读写。锁的粒度是"整次 reserve/settle"，而不是
    某个身份 —— 因为一天的 token 总额度本就是**全局**量，任何一次
    受理都要读它。按身份分锁会让"总额度"的判读写到脏值。
    """

    def __init__(
        self,
        *,
        clock: Clock,
        window_seconds: int = 3600,
        max_section_units: int = 0,
        daily_token_budget: int = 0,
        token_reserve_per_section: int = 2000,
    ) -> None:
        self._clock = clock
        self._window = max(1, int(window_seconds))
        # 0 表示不限制 —— 与配置层的语义保持一致。
        self._max_units = max(0, int(max_section_units))
        self._budget = max(0, int(daily_token_budget))
        self._reserve_per_section = max(1, int(token_reserve_per_section))

        # identity → [(时刻, 章节单元)]。旧条目在每次访问时按窗口裁掉，
        # 不另起清理线程 —— 窗口本身有界，裁掉即是回收。
        self._windows: dict[str, list[tuple[float, int]]] = {}
        self._reservations: dict[str, Reservation] = {}
        self._day: str = ""
        self._spent_today = 0
        self._reserved_today = 0
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 只读 --
    @property
    def limited(self) -> bool:
        """当前是否真的启用了任何限制。全为 0 时整条路径是空转。"""
        return self._max_units > 0 or self._budget > 0

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "limited": self.limited,
                "windowSeconds": self._window,
                "maxSectionUnitsPerWindow": self._max_units,
                "dailyTokenBudget": self._budget,
                "tokensSpentToday": self._spent_today,
                "tokensReservedInFlight": self._reserved_today,
                "identitiesTracked": len(self._windows),
                "reservationsInFlight": len(self._reservations),
            }

    # ------------------------------------------------------------ 准入 --
    def reserve(self, identity: str, units: int) -> Reservation:
        units = max(1, int(units))
        who = identity or "anonymous"
        if not self.limited:
            # 两条闸门都没开（默认配置）：整条路径空转，**不记任何账**。
            # 记账的话 `_windows` 会随出现过的身份数无限增长 —— 每个身份
            # 一条永不清理的记录，长跑下来就是一处慢性泄漏。返回一个
            # 句柄为空的凭证，后续 settle/release 自然成为空操作。
            return Reservation(
                handle="", identity=who, units=units, reserved_tokens=0
            )
        with self._lock:
            now = self._clock()
            self._roll_day(now)
            self._prune(who, now)

            reserved_tokens = units * self._reserve_per_section

            # 先判预算、再判窗口。顺序有讲究：预算耗尽时，无论调用方
            # 多规矩都该被拒，此时报 QUOTA_EXCEEDED 比报 RATE_LIMITED
            # 更准确 —— 后者会让人以为是自己的节奏问题，去退避重试。
            if self._budget > 0 and (
                self._spent_today + self._reserved_today + reserved_tokens > self._budget
            ):
                raise QuotaExceededError(
                    "本实例今日的 token 预算已用尽，暂时不接受新的解读请求",
                    detail={
                        "dailyTokenBudget": self._budget,
                        "tokensSpentToday": self._spent_today,
                        "tokensReservedInFlight": self._reserved_today,
                        "retryAfterSeconds": self._seconds_until_reset(now),
                        "hint": "额度按自然日重置；已提交的任务不受影响，可继续轮询",
                    },
                )

            if self._max_units > 0:
                used = sum(unit for _, unit in self._windows.get(who, ()))
                if used + units > self._max_units:
                    raise RateLimitedError(
                        f"提交过于频繁：本窗口内已占用 {used} 个章节额度，"
                        f"上限 {self._max_units}",
                        detail={
                            "identity": who,
                            "windowSeconds": self._window,
                            "unitsUsedInWindow": used,
                            "unitsRequested": units,
                            "maxUnitsPerWindow": self._max_units,
                            "retryAfterSeconds": self._retry_after(who, now),
                            "hint": "轮询已有任务不占用额度；只有提交新任务会被限流",
                        },
                    )

            self._windows.setdefault(who, []).append((now.timestamp(), units))
            reservation = Reservation(
                handle=uuid.uuid4().hex,
                identity=who,
                units=units,
                reserved_tokens=reserved_tokens,
            )
            self._reservations[reservation.handle] = reservation
            if self._budget > 0:
                self._reserved_today += reserved_tokens
            return reservation

    def settle(self, reservation: Reservation, tokens: int) -> None:
        """结算：预留 → 实耗。

        窗口占用**不退还** —— 生成确实发生了（哪怕中途失败，也已经
        打出去过模型调用）。退还窗口会让"反复提交注定失败的请求"
        变成零成本，而它恰恰是放大攻击最省事的形式。
        """
        with self._lock:
            current = self._reservations.pop(reservation.handle, None)
            if current is None:
                # 已经结算过或已退还。静默返回而不是报错：任务线程可能
                # 在超时后仍走到这里，为此抛异常只会把日志弄脏。
                return
            if self._budget > 0:
                self._reserved_today = max(
                    0, self._reserved_today - current.reserved_tokens
                )
                self._spent_today += max(0, int(tokens))

    def release(self, reservation: Reservation) -> None:
        """退还预留：生成压根没发生（例如任务在预检阶段就没能开始）。

        只退 token 预留，不退还窗口占用（理由见 `settle`）。
        """
        with self._lock:
            current = self._reservations.pop(reservation.handle, None)
            if current is None:
                return
            if self._budget > 0:
                self._reserved_today = max(
                    0, self._reserved_today - current.reserved_tokens
                )

    # ------------------------------------------------------------ 内部 --
    def _roll_day(self, now: datetime) -> None:
        """跨自然日即重置当日用量。

        用日期字符串而不是 `date` 对象：比较语义一样，但快照里能直接读，
        排障时不必再解释"这是个 date 对象"。
        """
        today = now.date().isoformat()
        if today == self._day:
            return
        self._day = today
        self._spent_today = 0
        self._reserved_today = 0

    def _prune(self, identity: str, now: datetime) -> None:
        entries = self._windows.get(identity)
        if not entries:
            return
        cutoff = now.timestamp() - self._window
        kept = [item for item in entries if item[0] > cutoff]
        if kept:
            self._windows[identity] = kept
        else:
            # 整条清掉，避免身份很多时字典无限膨胀（长期运行下的慢性泄漏）。
            self._windows.pop(identity, None)

    def _retry_after(self, identity: str, now: datetime) -> int:
        """还有多久最早的一笔占用会滑出窗口。"""
        entries = self._windows.get(identity)
        if not entries:
            return self._window
        oldest = min(ts for ts, _ in entries)
        remaining = oldest + self._window - now.timestamp()
        return max(1, int(remaining) + 1)

    def _seconds_until_reset(self, now: datetime) -> int:
        """还有多久到下一个自然日（额度重置时刻）。"""
        tomorrow = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        remaining = int((tomorrow - now).total_seconds())
        return max(1, min(remaining, _SECONDS_PER_DAY))
