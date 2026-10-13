"""天文历算核心：太阳视黄经、均时差、节气时刻求解。

算法依据 Jean Meeus《Astronomical Algorithms》(2nd ed.)：
    - 第 22 章  Nutation and the Obliquity of the Ecliptic
    - 第 25 章  Solar Coordinates（VSOP87 高精度方案）
    - 第 28 章  Equation of Time

黄经计算采用 **VSOP87D 截断级数**（地球日心黄经 L0..L5），
而非 Meeus 第 25 章的低精度近似式。
原因：低精度近似式的标称误差约 0.01°，折算到节气时刻接近 15 分钟，
足以在交节临界点造成月柱误判；而 VSOP87 方案误差在 0.1 秒量级。

本模块为纯函数集合，不持有状态，便于单测与替换。
"""

from __future__ import annotations

from datetime import datetime
from math import cos, degrees, radians, sin, tan

from ...domain.calendar.julian import (
    DAYS_PER_CENTURY,
    J2000,
    datetime_from_julian_day,
    delta_t_seconds,
    julian_day_from_datetime,
)
from .ephemeris_data import EARTH_HELIOCENTRIC_L, NUTATION_LONGITUDE_TERMS

__all__ = [
    "sun_apparent_longitude",
    "sun_geometric_longitude",
    "sun_earth_distance",
    "equation_of_time_minutes",
    "solve_solar_term_jde",
    "jde_to_utc",
    "utc_to_jde",
    "initial_guess_jde",
    "APPROXIMATE_TERM_DATE",
]

# 儒略千年
DAYS_PER_MILLENNIUM: float = 365250.0
# 一弧度对应的角秒
ARCSEC_PER_RAD: float = 180.0 * 3600.0 / 3.141592653589793


# --------------------------------------------------------------------------- #
# 太阳几何位置
# --------------------------------------------------------------------------- #

def earth_heliocentric_longitude(jde: float) -> float:
    """地球日心黄经（度），历元为当日平春分点。"""
    t = (jde - J2000) / DAYS_PER_MILLENNIUM

    total = 0.0
    power = 1.0
    for series in EARTH_HELIOCENTRIC_L:
        acc = 0.0
        for a, b, c in series:
            acc += a * cos(b + c * t)
        total += acc * power
        power *= t

    # 系数单位为 1e-8 弧度
    return degrees(total * 1e-8) % 360.0


def nutation_longitude_arcsec(jde: float) -> float:
    """黄经章动 Δψ（角秒），IAU1980 理论截断展开。"""
    t = (jde - J2000) / DAYS_PER_CENTURY

    # 月球相对太阳的平距角 D
    d = 297.85036 + t * (445267.111480 + t * (-0.0019142 + t / 189474.0))
    # 太阳（地球）平近点角 M
    m = 357.52772 + t * (35999.050340 + t * (-0.0001603 - t / 300000.0))
    # 月球平近点角 M'
    mp = 134.96298 + t * (477198.867398 + t * (0.0086972 + t / 56250.0))
    # 月球升交点角距 F
    f = 93.27191 + t * (483202.017538 + t * (-0.0036825 + t / 327270.0))
    # 月球轨道升交点平黄经 Ω
    omega = 125.04452 + t * (-1934.136261 + t * (0.0020708 + t / 450000.0))

    args = (d, m, mp, f, omega)
    total = 0.0
    for multipliers, amplitude in NUTATION_LONGITUDE_TERMS:
        angle = 0.0
        # 系数表与 args 均为 5 元，strict 可在数据表被改坏时立即暴露
        for factor, arg in zip(multipliers, args, strict=True):
            if factor:
                angle += factor * arg
        total += amplitude * sin(radians(angle))

    # 表中振幅单位为 1e-4 角秒
    return total / 10000.0


def sun_geometric_longitude(jde: float) -> float:
    """太阳地心几何黄经（度）。

    地球日心黄经 + 180° 即为从地球看太阳的地心黄经。
    """
    return (earth_heliocentric_longitude(jde) + 180.0) % 360.0


def sun_earth_distance(jde: float) -> float:
    """日地距离（天文单位），用于光行差修正。

    采用 Meeus 25.5 的椭圆轨道近似：
        R = 1.000001018 (1 - e²) / (1 + e cos ν)
    误差约 1e-6 AU，折算到光行差不足 1e-5 角秒，可忽略。
    """
    t = (jde - J2000) / DAYS_PER_CENTURY
    e = 0.016708634 - 0.000042037 * t - 0.0000001267 * t * t
    e = max(1e-6, e)

    m = 357.52911 + 35999.05029 * t - 0.0001537 * t * t
    mr = radians(m % 360.0)
    c = (
        (1.914602 - 0.004817 * t - 0.000014 * t * t) * sin(mr)
        + (0.019993 - 0.000101 * t) * sin(2 * mr)
        + 0.000289 * sin(3 * mr)
    )
    nu = radians((m + c) % 360.0)
    return 1.000001018 * (1.0 - e * e) / (1.0 + e * cos(nu))


def sun_apparent_longitude(jde: float) -> float:
    """太阳视黄经（度，0—360）。

    完整流程：
        1. VSOP87D 求地球日心黄经，+180° 得太阳地心几何黄经
        2. FK5 系统改正（-0.09033″；地球日心纬度极小，交叉项可忽略）
        3. 加上黄经章动 Δψ
        4. 减去光行差 20.4898″ / R

    总体精度优于 0.1 角秒，折算节气时刻误差小于 0.1 秒。
    """
    sun_lon = sun_geometric_longitude(jde)

    # FK5 改正
    sun_lon -= 0.09033 / 3600.0
    # 章动
    sun_lon += nutation_longitude_arcsec(jde) / 3600.0
    # 光行差
    sun_lon -= 20.4898 / sun_earth_distance(jde) / 3600.0

    return sun_lon % 360.0


# --------------------------------------------------------------------------- #
# 均时差
# --------------------------------------------------------------------------- #

def _mean_obliquity(jde: float) -> float:
    """黄赤交角 ε（度）。"""
    t = (jde - J2000) / DAYS_PER_CENTURY
    seconds = 21.448 - t * (46.8150 + t * (0.00059 - t * 0.001813))
    return 23.0 + (26.0 + seconds / 60.0) / 60.0


def equation_of_time_minutes(jde: float) -> float:
    """均时差（分钟）：真太阳时 − 平太阳时。

    采用 Meeus 第 28 章式(28.3) 的级数展开，年变化幅度约 ±16 分钟：
        最小值约 −14.2 分钟（2 月中旬）
        最大值约 +16.4 分钟（11 月初）
        零点出现在 4 月中旬、6 月中旬、9 月初、12 月下旬

    注意量纲：太阳几何平黄经 L0 的系数以**儒略千年**为时间单位，
    而平近点角 M 与偏心率 e 的系数以**儒略世纪**为单位，两者不可混用。
    """
    tau = (jde - J2000) / DAYS_PER_MILLENNIUM   # 儒略千年，供 L0 使用
    t = (jde - J2000) / DAYS_PER_CENTURY        # 儒略世纪，供 M、e 使用

    # 太阳几何平黄经（度）
    l0 = 280.4664567 + tau * (
        360007.6982779 + tau * (0.03032028 + tau / 49931.0)
    )
    # 太阳平近点角（度）
    m = 357.52911 + t * (35999.05029 + t * (-0.0001537 - t / 24490000.0))
    # 地球轨道偏心率
    e = 0.016708634 - 0.000042037 * t - 0.0000001267 * t * t
    # 黄赤交角
    epsilon = _mean_obliquity(jde)
    y = tan(radians(epsilon / 2.0)) ** 2

    l0r = radians(l0 % 360.0)
    mr = radians(m % 360.0)

    eot = (
        y * sin(2 * l0r)
        - 2 * e * sin(mr)
        + 4 * e * y * sin(mr) * cos(2 * l0r)
        - 0.5 * y * y * sin(4 * l0r)
        - 1.25 * e * e * sin(2 * mr)
    )
    return degrees(eot) * 4.0


# --------------------------------------------------------------------------- #
# 节气时刻求解
# --------------------------------------------------------------------------- #

def solve_solar_term_jde(jde_guess: float, target_longitude: float) -> float:
    """牛顿迭代求解太阳视黄经等于目标值的时刻（JDE，TT 时间尺度）。

    太阳视黄经平均每天增加约 0.9856°，故 d(JDE)/d(λ) ≈ 365.2422 / 360 天/度。
    由于黄经函数光滑，一般 3—4 次迭代即可收敛到 1e-9 天（约 0.1 毫秒）。
    """
    jde = jde_guess
    step_per_degree = 365.2422 / 360.0

    for _ in range(32):
        current = sun_apparent_longitude(jde)
        # 归一到 (-180, 180]，正确处理 0°/360° 环绕
        diff = ((target_longitude - current + 180.0) % 360.0) - 180.0
        delta = diff * step_per_degree
        jde += delta
        if abs(delta) < 1e-9:
            break

    return jde


def utc_to_jde(instant_utc: datetime) -> float:
    """UTC 日期时间 -> JDE（TT 时间尺度）。"""
    jd_ut = julian_day_from_datetime(instant_utc)
    year_frac = instant_utc.year + (instant_utc.month - 0.5) / 12.0
    return jd_ut + delta_t_seconds(year_frac) / 86400.0


def jde_to_utc(jde: float) -> datetime:
    """JDE（TT）-> UTC 日期时间。"""
    approx = datetime_from_julian_day(jde)
    year_frac = approx.year + (approx.month - 0.5) / 12.0
    jd_ut = jde - delta_t_seconds(year_frac) / 86400.0
    return datetime_from_julian_day(jd_ut)


# --------------------------------------------------------------------------- #
# 迭代初值
# --------------------------------------------------------------------------- #

APPROXIMATE_TERM_DATE: dict[str, tuple[int, int]] = {
    "小寒": (1, 6), "大寒": (1, 20), "立春": (2, 4), "雨水": (2, 19),
    "惊蛰": (3, 6), "春分": (3, 21), "清明": (4, 5), "谷雨": (4, 20),
    "立夏": (5, 6), "小满": (5, 21), "芒种": (6, 6), "夏至": (6, 21),
    "小暑": (7, 7), "大暑": (7, 23), "立秋": (8, 8), "处暑": (8, 23),
    "白露": (9, 8), "秋分": (9, 23), "寒露": (10, 8), "霜降": (10, 23),
    "立冬": (11, 7), "小雪": (11, 22), "大雪": (12, 7), "冬至": (12, 22),
}


def initial_guess_jde(year: int, term_name: str) -> float:
    """为某年某节气给出迭代初值（精确到 ±1 天即可保证收敛）。"""
    from datetime import datetime as _dt

    month, day = APPROXIMATE_TERM_DATE[term_name]
    return julian_day_from_datetime(_dt(year, month, day))
