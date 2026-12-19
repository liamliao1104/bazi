"""真太阳时（Apparent Solar Time）换算。

八字定时辰的依据是**出生地的真太阳时**，而非墙上时钟。
原因：干支纪时本质上记录的是太阳在当地的视位置（子时 = 太阳下中天前后），
而行政时区是人为划定的，同一时刻在不同经度对应的"时辰"并不相同。

真太阳时由两部分修正构成：

    真太阳时 = 出生地标准时 + 经度修正 + 均时差

1. **经度修正**：标准时以时区中央经线为准，出生地每偏离中央经线 1°
   相差 4 分钟。中国统一用东经 120°（北京时间），
   因此乌鲁木齐（约 87.6°E）需要修正 −129.6 分钟。

2. **均时差（Equation of Time）**：地球公转轨道为椭圆且黄赤交角不为零，
   导致真太阳日在一年中长短不一，偏差范围约 ±16 分钟。

本模块只负责换算逻辑，均时差的数值由调用方（基础设施层）注入，
从而保持领域层与天文算法实现解耦。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

__all__ = [
    "ApparentSolarTime",
    "normalize_birth_time",
    "longitude_offset_minutes",
    "shift_instant_to_apparent",
]

# 一度经度对应的时间（分钟）
_MINUTES_PER_DEGREE: float = 4.0


def longitude_offset_minutes(longitude: float, timezone_offset: float) -> float:
    """经度相对标准时区中央经线带来的时间修正（分钟）。

    :param longitude: 出生地经度（东经为正）
    :param timezone_offset: 出生地所用标准时区偏移（小时），中国为 8
    """
    central_meridian = timezone_offset * 15.0
    return (longitude - central_meridian) * _MINUTES_PER_DEGREE


@dataclass(frozen=True, slots=True)
class ApparentSolarTime:
    """出生时刻的多种表示，便于追溯与展示。"""

    clock_time: datetime            # 出生地标准时（用户输入）
    utc_time: datetime              # UTC 绝对时刻
    apparent_time: datetime         # 真太阳时（排盘实际依据）
    longitude_offset_minutes: float  # 经度修正量
    equation_of_time_minutes: float  # 均时差修正量

    @property
    def total_offset_minutes(self) -> float:
        """相对墙上时钟的总修正量（分钟）。"""
        return self.longitude_offset_minutes + self.equation_of_time_minutes

    def describe(self) -> str:
        return (
            f"标准时 {self.clock_time:%Y-%m-%d %H:%M:%S} "
            f"经度修正 {self.longitude_offset_minutes:+.2f} 分钟 "
            f"均时差 {self.equation_of_time_minutes:+.2f} 分钟 "
            f"=> 真太阳时 {self.apparent_time:%Y-%m-%d %H:%M:%S}"
        )


def normalize_birth_time(
    clock_time: datetime,
    longitude: float,
    timezone_offset: float,
    equation_of_time_minutes: float,
) -> ApparentSolarTime:
    """把出生地标准时换算为真太阳时。

    :param clock_time: 出生地墙上时钟时间（naive）
    :param longitude: 出生地经度，东经为正
    :param timezone_offset: 出生地标准时区偏移（小时）
    :param equation_of_time_minutes: 该时刻的均时差（分钟）
    """
    lon_offset = longitude_offset_minutes(longitude, timezone_offset)
    total = lon_offset + equation_of_time_minutes
    utc_time = clock_time - timedelta(hours=timezone_offset)

    return ApparentSolarTime(
        clock_time=clock_time,
        utc_time=utc_time,
        apparent_time=clock_time + timedelta(minutes=total),
        longitude_offset_minutes=lon_offset,
        equation_of_time_minutes=equation_of_time_minutes,
    )


def shift_instant_to_apparent(
    instant_utc: datetime,
    longitude: float,
    equation_of_time_minutes: float,
) -> datetime:
    """把一个绝对时刻投影到指定经度的真太阳时坐标系。

    用于把交节时刻（天文事件，UTC 语义）拉到与出生时刻**同一时间轴**上比较，
    避免"用真太阳时定人、用标准时定节气"的口径不一致。
    """
    offset = longitude / 15.0 * 60.0 + equation_of_time_minutes
    return instant_utc + timedelta(minutes=offset)
