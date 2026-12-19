"""朔望时刻计算（Meeus《Astronomical Algorithms》2nd ed. 第 49 章）。

农历的月首取决于**朔**（日月黄经相同）的瞬间，因此需要能高精度地
求出任意一次朔的时刻。本模块采用 Meeus 第 49 章的「月相」算法：

    JDE = 2451550.09766 + 29.530588861 k + 0.00015437 T² − 0.000000150 T³
          + 0.00000000073 T⁴
          + Σ 周期项修正

其中 k 为整数时对应朔、k + 0.5 时对应望（k = 0 对应 2000-01-06 的朔）。
周期项分两部分：

    - 表 49.A：25 项月球/太阳近点角与升交点的主修正，最大项 0.407 日
    - 表 49.B：14 项行星摄动修正（金星、木星等对月地系统的扰动），
      量级 0.00002—0.00033 日

两表合计（更小的项已截断）使**朔时刻**精度达到数十秒量级，
足以判定朔落在哪一日——这正是农历编排唯一的实际需求。

时间尺度：Meeus 给出的结果是 JDE（力学时 TT），
对外暴露前需扣掉 ΔT 转为 UTC，故本模块复用太阳模块的 `jde_to_utc`，
保证全项目使用同一份 ΔT 数据表。
"""

from __future__ import annotations

from datetime import date, datetime, time
from math import floor, radians, sin
from typing import Final

from ...domain.calendar.julian import julian_day_from_datetime
from ...domain.calendar.lunar import lunar_day_of
from ..solar.astronomy import jde_to_utc

__all__ = [
    "SYNODIC_MONTH",
    "new_moon_date_range",
    "new_moon_jde",
    "new_moon_utc",
    "nearest_k",
]

# 朔望月平均长度（日），Meeus 采用的数值
SYNODIC_MONTH: Final[float] = 29.530588861

# k = 0 对应 2000-01-06 18:14 TT 的朔
_EPOCH_JDE: Final[float] = 2451550.09766

# 表 49.A：朔的周期项修正
#   (振幅/日, E 的幂, M 的倍数, M′ 的倍数, F 的倍数, Ω 的倍数)
#   M  = 太阳平近点角      M′ = 月球平近点角
#   F  = 月球升交点角距    Ω  = 月球轨道升交点平黄经
_NEW_MOON_TERMS: Final[tuple[tuple[float, int, int, int, int, int], ...]] = (
    (-0.40720, 0, 0, 1, 0, 0),
    (+0.17241, 1, 1, 0, 0, 0),
    (+0.01608, 0, 0, 2, 0, 0),
    (+0.01039, 0, 0, 0, 2, 0),
    (+0.00739, 1, -1, 1, 0, 0),
    (-0.00514, 1, 1, 1, 0, 0),
    (+0.00208, 2, 2, 0, 0, 0),
    (-0.00111, 0, 0, 1, -2, 0),
    (-0.00057, 0, 0, 1, 2, 0),
    (+0.00056, 1, 1, 2, 0, 0),
    (-0.00042, 0, 0, 3, 0, 0),
    (+0.00042, 1, 1, 0, 2, 0),
    (+0.00038, 1, -1, 0, 2, 0),
    (-0.00024, 1, -1, 2, 0, 0),
    (-0.00017, 0, 0, 0, 0, 1),
    (-0.00007, 0, 2, 1, 0, 0),
    (+0.00004, 0, 0, 2, -2, 0),
    (+0.00004, 0, 3, 0, 0, 0),
    (+0.00003, 0, 1, 1, -2, 0),
    (+0.00003, 0, 0, 2, 2, 0),
    (-0.00003, 0, 1, 1, 2, 0),
    (+0.00003, 0, -1, 1, 2, 0),
    (-0.00002, 0, -1, 1, -2, 0),
    (-0.00002, 0, 1, 3, 0, 0),
    (+0.00002, 0, 0, 4, 0, 0),
)

# 表 49.B：行星摄动修正
#   (振幅/日, 常数项/度, k 的系数/度, T² 的系数/度)
_PLANETARY_TERMS: Final[tuple[tuple[float, float, float, float], ...]] = (
    (0.000325, 299.77, 0.107408, -0.009173),
    (0.000165, 251.88, 0.016321, 0.0),
    (0.000164, 251.83, 26.651886, 0.0),
    (0.000126, 349.42, 36.412478, 0.0),
    (0.000110, 84.66, 18.206239, 0.0),
    (0.000062, 141.74, 53.303771, 0.0),
    (0.000060, 207.14, 2.453732, 0.0),
    (0.000056, 154.84, 7.306860, 0.0),
    (0.000047, 34.52, 27.261239, 0.0),
    (0.000042, 207.19, 0.121824, 0.0),
    (0.000040, 291.34, 1.844379, 0.0),
    (0.000037, 161.72, 24.198154, 0.0),
    (0.000035, 239.56, 25.513099, 0.0),
    (0.000023, 331.55, 3.592518, 0.0),
)


def new_moon_jde(k: int) -> float:
    """第 k 次朔的时刻（JDE，力学时 TT）。

    k = 0 对应 2000-01-06；k = −1 对应上一个月朔；k = 12 对应 2001 年同月。
    """
    t = k / 1236.85

    # 平朔（Meeus 49.1）
    jde = (
        _EPOCH_JDE
        + SYNODIC_MONTH * k
        + t * t * (0.00015437 + t * (-0.000000150 + t * 0.00000000073))
    )

    # 月球与太阳的平近点角、月球升交点角距（Meeus 49.2—49.5）
    e = 1.0 - 0.002516 * t - 0.0000074 * t * t
    m_sun = 2.5534 + 29.10535670 * k - t * t * (0.0000014 + 0.00000011 * t)
    m_moon = 201.5643 + 385.81693528 * k + t * t * (
        0.0107582 + t * (0.00001238 - t * 0.000000058)
    )
    f = 160.7108 + 390.67050284 * k - t * t * (
        0.0016118 + t * (0.00000227 - t * 0.000000011)
    )
    omega = 124.7746 - 1.56375588 * k + t * t * (0.0020672 + 0.00000215 * t)

    correction = 0.0
    for amplitude, e_power, m_mul, moon_mul, f_mul, omega_mul in _NEW_MOON_TERMS:
        angle = m_mul * m_sun + moon_mul * m_moon + f_mul * f + omega_mul * omega
        term = amplitude * sin(radians(angle))
        if e_power:
            term *= e**e_power
        correction += term

    for amplitude, constant, k_coeff, t2_coeff in _PLANETARY_TERMS:
        angle = constant + k_coeff * k + t2_coeff * t * t
        correction += amplitude * sin(radians(angle))

    return jde + correction


def new_moon_utc(k: int) -> datetime:
    """第 k 次朔的世界时时刻。"""
    return jde_to_utc(new_moon_jde(k))


def nearest_k(moment_utc: datetime) -> int:
    """估算给定时刻附近那一次朔的序号 k。

    平朔与真实朔的偏差不超过 0.6 日，因此用平朔公式估出的 k
    四舍五入后必然正确（除非正好落在两次朔的中间，而那处离朔最远）。
    """
    approximate = (julian_day_from_datetime(moment_utc) - _EPOCH_JDE) / SYNODIC_MONTH
    return int(floor(approximate + 0.5))


def new_moon_date_range(start: date, end: date) -> tuple[date, ...]:
    """返回 [start, end] 区间内的全部朔日（农历日界，升序）。

    两端各多取一次朔，确保调用方在计算相邻月长度时不会越界。
    """
    first = nearest_k(datetime.combine(start, time())) - 1
    last = nearest_k(datetime.combine(end, time())) + 2

    dates: list[date] = []
    for k in range(first, last + 1):
        day = lunar_day_of(new_moon_utc(k))
        if day not in dates:
            dates.append(day)
    dates.sort()
    return tuple(dates)
