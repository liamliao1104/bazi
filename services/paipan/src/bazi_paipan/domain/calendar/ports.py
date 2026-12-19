"""历法引擎的领域端口（Port）。

按六边形架构，领域层只声明"我需要什么能力"，不关心"能力如何实现"。
`SolarTermProvider` 就是这样一个端口：领域层需要「某年某个节气发生在什么时刻」，
至于这个时刻是算出来的、查表得来的、还是远程 API 返回的，领域层并不关心。

因此可以随时替换实现而不触碰任何业务逻辑：
    - MeeusSolarTermProvider      天文算法实时推算（默认，无外部数据依赖）
    - TableSolarTermProvider      内置万年历数据表（可做到秒级精确，体积换精度）
    - RemoteSolarTermProvider     调用外部历法服务
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class SolarTermEvent:
    """一个节气事件。

    `instant_utc` 使用 UTC 时刻语义（naive datetime，但含义为 UTC），
    因为节气的本质是太阳到达特定黄经的**绝对瞬间**，与时区无关。
    """

    name: str
    longitude: float
    year: int
    instant_utc: datetime

    @property
    def is_jie(self) -> bool:
        """是否为「节」（月令分界），区别于「气」。"""
        from ..constants import JIE_APPROX_MONTH
        return self.name in JIE_APPROX_MONTH


@runtime_checkable
class SolarTermProvider(Protocol):
    """节气数据源端口。"""

    def term_instant(self, year: int, name: str) -> datetime:
        """返回某年指定节气的 UTC 时刻。"""
        ...

    def terms_of_year(self, year: int) -> tuple[SolarTermEvent, ...]:
        """返回某年全部二十四节气（按时间升序）。"""
        ...


@runtime_checkable
class SunLongitudeProvider(Protocol):
    """太阳视黄经数据源端口（可选扩展能力）。

    用于需要「按太阳位置直接定月令」的高精度场景，
    或未来的星运/择日类功能。
    """

    def apparent_longitude(self, instant_utc: datetime) -> float:
        """返回给定时刻的太阳视黄经（0—360 度）。"""
        ...
