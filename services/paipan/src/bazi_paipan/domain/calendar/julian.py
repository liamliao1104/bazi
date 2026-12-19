"""儒略日与历法基础运算。

纯函数、零依赖。所有日期时间均以「时刻（instant）」语义处理，
不隐含任何时区假设；时区转换由调用方在边界处显式完成。
"""

from __future__ import annotations

from datetime import date, datetime

__all__ = [
    "julian_day_number",
    "julian_day_from_datetime",
    "datetime_from_julian_day",
    "date_from_julian_day_number",
    "delta_t_seconds",
    "J2000",
]

# J2000.0 历元：2000-01-01 12:00 TT
J2000: float = 2451545.0

# 一个儒略世纪的天数
DAYS_PER_CENTURY: float = 36525.0
# 一个儒略年的天数
DAYS_PER_YEAR: float = 365.25


def julian_day_number(year: int, month: int, day: int) -> int:
    """公历日期 -> 儒略日数（JDN，整数，以正午为分界）。

    使用 Fliegel–Van Flandern 算法，适用于格里高利历。
    例如 julian_day_number(2000, 1, 1) == 2451545。
    """
    a = (14 - month) // 12
    y = year + 4800 - a
    m = month + 12 * a - 3
    return (
        day
        + (153 * m + 2) // 5
        + 365 * y
        + y // 4
        - y // 100
        + y // 400
        - 32045
    )


def julian_day_from_datetime(moment: datetime) -> float:
    """日期时间 -> 儒略日（含小数部分）。"""
    jdn = julian_day_number(moment.year, moment.month, moment.day)
    seconds = (
        moment.hour * 3600
        + moment.minute * 60
        + moment.second
        + moment.microsecond / 1_000_000
    )
    return jdn - 0.5 + seconds / 86400.0


def datetime_from_julian_day(jd: float) -> datetime:
    """儒略日 -> 日期时间（逆运算）。"""
    jd += 0.5
    z = int(jd)
    frac = jd - z

    if z < 2299161:
        a = z
    else:
        alpha = int((z - 1867216.25) / 36524.25)
        a = z + 1 + alpha - alpha // 4

    b = a + 1524
    c = int((b - 122.1) / 365.25)
    d = int(365.25 * c)
    e = int((b - d) / 30.6001)

    day_frac = b - d - int(30.6001 * e) + frac
    day = int(day_frac)
    month = e - 1 if e < 14 else e - 13
    year = c - 4716 if month > 2 else c - 4715

    total_seconds = round((day_frac - day) * 86400.0)
    total_seconds %= 86400
    hour, rem = divmod(total_seconds, 3600)
    minute, second = divmod(rem, 60)

    return datetime(year, month, day, int(hour), int(minute), int(second))


def date_from_julian_day_number(jdn: int) -> date:
    """儒略日数 -> 公历日期。"""
    return datetime_from_julian_day(jdn - 0.5).date()


def delta_t_seconds(year: float) -> float:
    """计算 ΔT = TT − UT1（秒）。

    优先使用实测数据表（1890—2025，见 `delta_t_table`），
    该区间内精度优于 0.1 秒。

    区间外回退到 Espenak & Meeus 分段多项式（NASA 五千年 ΔT 目录）：
        - 1600 年以前使用 Morrison & Stephenson 长周期抛物线近似
        - 2025 年以后以 2025 实测值为锚点，叠加多项式的**增量**，
          从而保证在 2025 年处连续，不产生跳变

    ΔT 对节气时刻的影响量级为数十秒，
    对「出生时刻恰好卡在交节瞬间」的边界情形至关重要。
    """
    from .delta_t_table import DELTA_T_BY_YEAR, TABLE_START_YEAR

    last_year = TABLE_START_YEAR + len(DELTA_T_BY_YEAR) - 1  # 2025

    # ---- 实测区间：年际线性插值 ------------------------------------------ #
    if TABLE_START_YEAR <= year < last_year:
        index = int(year) - TABLE_START_YEAR
        frac = year - int(year)
        current = DELTA_T_BY_YEAR[index]
        return current + frac * (DELTA_T_BY_YEAR[index + 1] - current)
    if last_year <= year <= last_year + 1:
        return DELTA_T_BY_YEAR[-1]

    # ---- 实测区间之后：以末值为锚点，叠加多项式增量 ---------------------- #
    if year > last_year:
        anchor = DELTA_T_BY_YEAR[-1]
        return anchor + (_delta_t_polynomial(year) - _delta_t_polynomial(last_year))

    # ---- 实测区间之前：多项式 -------------------------------------------- #
    return _delta_t_polynomial(year)


def _delta_t_polynomial(year: float) -> float:
    """Espenak & Meeus 分段多项式（NASA 五千年 ΔT 目录）。"""
    if year < 1600:
        u = (year - 1820.0) / 100.0
        return -20.0 + 32.0 * u * u
    if year < 1700:
        t = year - 1600.0
        return 120.0 - 0.9808 * t - 0.01532 * t**2 + t**3 / 7129.0
    if year < 1800:
        t = year - 1700.0
        return (
            8.83 + 0.1603 * t - 0.0059285 * t**2 + 0.00013336 * t**3
            - t**4 / 1174000.0
        )
    if year < 1860:
        t = year - 1800.0
        return (
            13.72 - 0.332447 * t + 0.0068612 * t**2 + 0.0041116 * t**3
            - 0.00037436 * t**4 + 0.0000121272 * t**5
            - 0.0000001699 * t**6 + 0.000000000875 * t**7
        )
    if year < 1900:
        t = year - 1860.0
        return (
            7.62 + 0.5737 * t - 0.251754 * t**2 + 0.01680668 * t**3
            - 0.0004473624 * t**4 + t**5 / 233174.0
        )
    if year < 1920:
        t = year - 1900.0
        return -2.79 + 1.494119 * t - 0.0598939 * t**2 + 0.0061966 * t**3 - 0.000197 * t**4
    if year < 1941:
        t = year - 1920.0
        return 21.20 + 0.84493 * t - 0.076100 * t**2 + 0.0020936 * t**3
    if year < 1961:
        t = year - 1950.0
        return 29.07 + 0.407 * t - t**2 / 233.0 + t**3 / 2547.0
    if year < 1986:
        t = year - 1975.0
        return 45.45 + 1.067 * t - t**2 / 260.0 - t**3 / 718.0
    if year < 2005:
        t = year - 2000.0
        return (
            63.86 + 0.3345 * t - 0.060374 * t**2 + 0.0017275 * t**3
            + 0.000651814 * t**4 + 0.00002373599 * t**5
        )
    if year < 2050:
        t = year - 2000.0
        return 62.92 + 0.32217 * t + 0.005589 * t**2
    if year < 2150:
        u = (year - 1820.0) / 100.0
        return -20.0 + 32.0 * u * u - 0.5628 * (2150.0 - year)
    u = (year - 1820.0) / 100.0
    return -20.0 + 32.0 * u * u
