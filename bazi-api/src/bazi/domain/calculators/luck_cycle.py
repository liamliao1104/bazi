"""大运与流年推算。

大运规则
--------
1. **顺逆判定**：由「年干阴阳」与「性别」共同决定
       阳年男 / 阴年女  -> 顺行
       阴年男 / 阳年女  -> 逆行

2. **起运岁数**：顺行数至下一个「节」，逆行数至上一个「节」（即本节交节时刻），
   把这段实际时长按传统比例折算为岁月日：
       3 日 = 1 年，1 日 = 4 个月，1 时辰(2 小时) = 10 日
   等价于：1 实际日 = 4 个月 = 120 命理日，1 命理年 = 360 命理日。

3. **大运干支**：自月柱起，顺行取下一组、逆行取上一组，每步管十年。

流年规则
--------
自出生所在干支年起逐年递进，以立春换年；虚岁 = 流年 - 出生干支年 + 1。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..constants import STEM_IS_YANG
from ..models.gan_zhi import GanZhi
from ..models.luck import AnnualLuck, LuckCycle, LuckStart, build_luck_pillar
from ..models.pillar import Pillar, PillarRole
from .four_pillars import PillarBasis, year_ganzhi_index

DEFAULT_LUCK_CYCLE_COUNT: int = 10      # 默认排 10 步大运 = 100 年
DEFAULT_ANNUAL_LUCK_SPAN: int = 10      # 纯函数 `compute_annual_lucks` 的域默认：自出生年起 10 个

# --------------------------------------------------------------------------- #
# 近期流年窗口 —— **全项目唯一的窗口定义**
#
# 「近期流年」锚在**当前年**，而不是出生年：读命盘的人关心的是眼下与往后几年。
# 自出生年起排 10 个流年，对 1990 年生的人只覆盖到 1999 年 —— 与「近期」毫无交集，
# 于是排盘与解读之间会静默地取不到数据：接口仍返回 200，只是那一节变空。
#
# 此前的做法是让每个调用方（Web / 小程序 / 解读后端）各写一份常量，并在注释里
# 互相提醒「改这里就要同步改那边」。漏改一处就是最难发现的那类故障。
# 现在收敛到这里：**只在本处定义**，接口默认值由它派生，调用方不必再各写一份。
RECENT_ANNUAL_LOOKBACK: int = 1         # 往前回溯几年
RECENT_ANNUAL_LOOKAHEAD: int = 4        # 往后展望几年
RECENT_ANNUAL_SPAN: int = RECENT_ANNUAL_LOOKBACK + RECENT_ANNUAL_LOOKAHEAD + 1

# 传统折算比例：实际日 -> 命理日
_EPHEMERIS_DAYS_PER_REAL_DAY: float = 120.0
_EPHEMERIS_DAYS_PER_YEAR: float = 360.0
_EPHEMERIS_DAYS_PER_MONTH: float = 30.0


def luck_direction(year_stem: int, is_male: bool) -> str:
    """判定大运顺逆。

    :return: "forward"（顺行）或 "backward"（逆行）
    """
    yang_year = STEM_IS_YANG[year_stem]
    # 阳年男、阴年女顺行；阴年男、阳年女逆行
    return "forward" if yang_year == is_male else "backward"


@dataclass(frozen=True, slots=True)
class _Elapsed:
    """实际时间差折算出的岁月日。"""

    years: int
    months: int
    days: int
    total_ephemeris_days: float
    offset_days: float      # 实际天数差（含小数）


def _diff_to_elapsed(real_days: float) -> _Elapsed:
    """把实际天数差折算为「岁月日」。

    1 实际日 = 120 命理日；1 命理年 = 360 命理日，1 命理月 = 30 命理日。
    """
    total = real_days * _EPHEMERIS_DAYS_PER_REAL_DAY

    years = int(total // _EPHEMERIS_DAYS_PER_YEAR)
    remainder = total - years * _EPHEMERIS_DAYS_PER_YEAR
    months = int(remainder // _EPHEMERIS_DAYS_PER_MONTH)
    days = int(round(remainder - months * _EPHEMERIS_DAYS_PER_MONTH))

    # 进位修正：四舍五入到日后可能产生 30 日 / 12 月
    if days >= int(_EPHEMERIS_DAYS_PER_MONTH):
        days -= int(_EPHEMERIS_DAYS_PER_MONTH)
        months += 1
    if months >= 12:
        months -= 12
        years += 1

    return _Elapsed(years=years, months=months, days=days, total_ephemeris_days=total, offset_days=real_days)


def _add_years_months_days(moment: datetime, years: int, months: int, days: int) -> datetime:
    """在日期上叠加年、月、日（公历自然月语义）。"""
    month_index = moment.month - 1 + months
    year = moment.year + years + month_index // 12
    month = month_index % 12 + 1

    # 处理月末溢出（如 1 月 31 日 + 1 月）
    import calendar as _calendar

    max_day = _calendar.monthrange(year, month)[1]
    base = moment.replace(year=year, month=month, day=min(moment.day, max_day))
    from datetime import timedelta as _timedelta

    return base + _timedelta(days=days)


def resolve_luck_start(basis: PillarBasis, birth_year: int, is_male: bool) -> LuckStart:
    """计算起运信息。"""
    direction = luck_direction(basis.year.stem, is_male=is_male)

    target = basis.next_jie if direction == "forward" else basis.jie_start

    real_days = abs((target - basis.basis_time).total_seconds()) / 86400.0
    elapsed = _diff_to_elapsed(real_days)

    start_moment = _add_years_months_days(
        basis.solar_time.clock_time, elapsed.years, elapsed.months, elapsed.days
    )
    start_age = start_moment.year - birth_year + 1     # 虚岁

    description = (
        f"出生后 {elapsed.years} 年 {elapsed.months} 个月 {elapsed.days} 天起运"
        f"（虚岁 {start_age} 岁）"
    )
    return LuckStart(
        years=elapsed.years,
        months=elapsed.months,
        days=elapsed.days,
        direction=direction,
        start_year=start_moment.year,
        start_age=start_age,
        description=description,
    )


def compute_luck_cycles(
    basis: PillarBasis,
    birth_year: int,
    day_master: int,
    is_male: bool,
    count: int = DEFAULT_LUCK_CYCLE_COUNT,
) -> tuple[LuckStart, tuple[LuckCycle, ...]]:
    """排大运。

    :param basis: 四柱计算结果（提供月柱与交节时刻）
    :param birth_year: 出生公历年（用于计算虚岁）
    :param day_master: 日主天干序号（用于十神）
    :param is_male: 是否男性，与年干阴阳共同决定顺逆
    :param count: 排多少步大运
    """
    start = resolve_luck_start(basis, birth_year, is_male)
    step = 1 if start.direction == "forward" else -1

    # 大运自月柱起排
    month_index = basis.month.sexagenary_index
    if month_index is None:
        month_index = 0

    cycles: list[LuckCycle] = []
    for i in range(1, count + 1):
        ganzhi = GanZhi.from_index(month_index + step * i)
        start_age = start.start_age + (i - 1) * 10
        cycles.append(
            LuckCycle(
                index=i,
                pillar=build_luck_pillar(ganzhi, day_master),
                start_age=start_age,
                end_age=start_age + 9,
                start_year=start.start_year + (i - 1) * 10,
                end_year=start.start_year + i * 10 - 1,
            )
        )

    return start, tuple(cycles)


def compute_annual_lucks(
    solar_year: int,
    day_master: int,
    span: int = DEFAULT_ANNUAL_LUCK_SPAN,
    start_year: int | None = None,
) -> tuple[AnnualLuck, ...]:
    """排流年。

    :param solar_year: 出生所在的干支年（以立春为界）
    :param day_master: 日主天干序号
    :param span: 排多少个流年
    :param start_year: 起始公历年，默认自出生当年开始
    """
    first = start_year if start_year is not None else solar_year
    results: list[AnnualLuck] = []
    for offset in range(span):
        year = first + offset
        ganzhi = GanZhi.from_index(year_ganzhi_index(year))
        results.append(
            AnnualLuck(
                year=year,
                age=year - solar_year + 1,      # 虚岁
                pillar=Pillar(role=PillarRole.ANNUAL, gan_zhi=ganzhi, day_master=day_master),
            )
        )
    return tuple(results)


def recent_annual_window(now_year: int) -> tuple[int, int]:
    """近期流年窗口（闭区间），锚在给定的当前年。

    这是**唯一的窗口算法**。排盘接口在调用方未显式指定窗口时取它，
    因此 Web / 小程序 / 解读后端都不必再各自定义一份常量。
    纯函数：年份由调用方注入，便于测试固定时间。
    """
    return now_year - RECENT_ANNUAL_LOOKBACK, now_year + RECENT_ANNUAL_LOOKAHEAD


__all__ = [
    "compute_luck_cycles",
    "compute_annual_lucks",
    "luck_direction",
    "resolve_luck_start",
    "recent_annual_window",
    "DEFAULT_LUCK_CYCLE_COUNT",
    "DEFAULT_ANNUAL_LUCK_SPAN",
    "RECENT_ANNUAL_LOOKBACK",
    "RECENT_ANNUAL_LOOKAHEAD",
    "RECENT_ANNUAL_SPAN",
]
