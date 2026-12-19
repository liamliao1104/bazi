"""基于天文算法的节气数据源（`SolarTermProvider` 的默认实现）。

策略：
    - 首次访问某年时，一次性求出该年全部 24 个节气并缓存
    - 节气时刻对外一律以 **UTC** 语义的 naive datetime 暴露
    - 内部使用 `functools.lru_cache` 做进程内缓存，避免重复迭代求解

若未来需要更高精度或更宽年代范围，只需实现同样的端口协议并替换注入，
领域层代码无需任何改动。
"""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache

from ...domain.calendar.julian import julian_day_from_datetime
from ...domain.calendar.ports import SolarTermEvent
from ...domain.constants import SOLAR_TERM_LONGITUDE
from .astronomy import (
    APPROXIMATE_TERM_DATE,
    initial_guess_jde,
    jde_to_utc,
    solve_solar_term_jde,
    sun_apparent_longitude,
    utc_to_jde,
)
from .astronomy import (
    equation_of_time_minutes as _eot_minutes,
)


class MeeusSolarTermProvider:
    """基于 VSOP87 + IAU1980 的天文节气提供者。

    精度：太阳视黄经误差 < 0.5 角秒，折算节气时刻误差 < 1.5 秒；
    与 **JPL DE421 行星历表**（经 Skyfield 求解）比对，2024 年 24 节气
    最大偏差 2.1 秒。复核脚本见 ``tools/verify_solar_terms.py``。
    """

    __slots__ = ("_cache",)

    def __init__(self) -> None:
        self._cache: dict[int, tuple[SolarTermEvent, ...]] = {}

    # ------------------------------------------------------------ 端口实现 --
    def terms_of_year(self, year: int) -> tuple[SolarTermEvent, ...]:
        cached = self._cache.get(year)
        if cached is None:
            cached = self._compute_year(year)
            self._cache[year] = cached
        return cached

    def term_instant(self, year: int, name: str) -> datetime:
        for event in self.terms_of_year(year):
            if event.name == name:
                return event.instant_utc
        raise KeyError(f"未知节气名称: {name!r}")

    def apparent_longitude(self, instant_utc: datetime) -> float:
        """太阳视黄经（`SunLongitudeProvider` 能力）。"""
        return sun_apparent_longitude(utc_to_jde(instant_utc))

    def equation_of_time_minutes(self, instant_utc: datetime) -> float:
        """均时差（分钟），随节气能力一并提供，供真太阳时换算使用。"""
        return _eot_minutes(utc_to_jde(instant_utc))

    # ------------------------------------------------------------ 内部实现 --
    @staticmethod
    def _compute_year(year: int) -> tuple[SolarTermEvent, ...]:
        events: list[SolarTermEvent] = []
        for name, (_month, _day) in APPROXIMATE_TERM_DATE.items():
            longitude = SOLAR_TERM_LONGITUDE[name]
            jde = solve_solar_term_jde(initial_guess_jde(year, name), longitude)
            events.append(
                SolarTermEvent(
                    name=name,
                    longitude=longitude,
                    year=year,
                    instant_utc=jde_to_utc(jde),
                )
            )
        events.sort(key=lambda e: e.instant_utc)
        return tuple(events)


# --------------------------------------------------------------------------- #
# 无状态便捷函数（供领域层直接调用，避免到处传递 provider 实例）
# --------------------------------------------------------------------------- #

@lru_cache(maxsize=512)
def _cached_year_terms(year: int) -> tuple[SolarTermEvent, ...]:
    return MeeusSolarTermProvider._compute_year(year)


def year_terms(year: int) -> tuple[SolarTermEvent, ...]:
    """返回某年二十四节气（UTC 时刻，按时间升序）。"""
    return _cached_year_terms(year)


def all_terms_around(moment_utc: datetime) -> tuple[SolarTermEvent, ...]:
    """返回覆盖给定时刻前后各一年的节气序列，按时间升序。"""
    year = moment_utc.year
    merged: list[SolarTermEvent] = []
    for y in (year - 1, year, year + 1):
        merged.extend(year_terms(y))
    merged.sort(key=lambda e: e.instant_utc)
    return tuple(merged)


def jie_terms_around(moment_utc: datetime) -> tuple[SolarTermEvent, ...]:
    """只返回「节」（月令分界）序列，按时间升序。"""
    return tuple(e for e in all_terms_around(moment_utc) if e.is_jie)


def equation_of_time_hours(instant_utc: datetime) -> float:
    """给定时刻的均时差（小时）。"""
    return _eot_minutes(utc_to_jde(instant_utc)) / 60.0


def julian_day_of(instant_utc: datetime) -> float:
    """便捷包装：UTC 时刻 -> 儒略日。"""
    return julian_day_from_datetime(instant_utc)


__all__ = [
    "MeeusSolarTermProvider",
    "year_terms",
    "all_terms_around",
    "jie_terms_around",
    "equation_of_time_hours",
]
