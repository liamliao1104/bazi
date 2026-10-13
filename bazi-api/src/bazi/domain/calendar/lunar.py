"""农历（阴阳合历）编排规则。

农历不是单纯的阴历，而是「以朔望月定月、以太阳黄经定气」的**阴阳合历**：
月的长短由朔（新月）决定，年的长短由太阳回归运动（中气）决定，
两者之间的差额用**闰月**调和——这正是「十九年七闰」的来历。

本模块只包含**规则**，不含任何天文算法：
朔日序列、中气序列、冬至序列全部由调用方注入。
这样既可以用真实天文数据驱动（见 `infrastructure/lunar`），
也可以用桩数据做单元测试，与 `four_pillars.py` 通过 `CalendarEnv`
注入历法数据的设计保持一致。

规则依据 GB/T 33661-2017《农历的编算和颁行》：

    1. **朔日为月首**：含朔时刻的那一日为该月初一；日界以北京时间
       （东经 120° 标准时，UTC+8）为准
    2. **冬至所在月为十一月**
    3. 从某个十一月到下一个十一月（不含）之间若有 **13 个朔望月**，
       则将其中**第一个不含中气的月**置为闰月（无中气置闰）
    4. 闰月沿用前一个月的月名，冠以「闰」字，且**不单独占一个月份序号**
    5. **正月为农历年首**，其所在公历年号即为农历年名

关于 1929 年以前的日界（见 `day_boundary_offset`）：国标法则一注明
「朔和二十四节气的时刻用东经 120 度标准时，**1929 年实施**」。
在此之前，官颁历书按**北京地方时**定时：
    1900—1913  北京地方视太阳时（真太阳时）
    1914—1928  北京地方平太阳时（1913 年编《三年历书》起改用，1914 年生效）
本模块对 1929 年以前统一按北京地方平太阳时处理。经核算，
1900—1913 年间只有 3 次朔/中气落在距地方午夜 17 分钟以内，
且均时差（±16 分钟）不足以使其跨越日界，故与使用视太阳时的结果完全一致。

由此可得两个恒等式，也是本模块的自检依据：

    每个朔望月 29 或 30 日（平均 29.53 日）
    每个农历年 12 或 13 个朔望月，长度 353—385 日
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final

from ..constants import ZODIAC, ganzhi_name

__all__ = [
    "BEIJING_OFFSET_HOURS",
    "HISTORICAL_BEIJING_OFFSET_HOURS",
    "LunarDate",
    "LunarMonth",
    "LunarMonthTable",
    "build_month_table",
    "day_boundary_offset",
    "lunar_day_of",
    "lunar_day_name",
    "lunar_month_name",
]

# 1929 年起中国统一采用东经 120° 标准时（UTC+8）作为日界基准。
BEIJING_OFFSET_HOURS: Final[float] = 8.0

# 1929 年以前，官颁历书按**北京地方时**（东经 116°25′，即 UTC+7:45:40）定时，
# 与东经 120° 标准时相差 14 分 20 秒。这个差值虽小，却足以让紧邻午夜的朔
# 落在前一日——而旧历书正是那样编排的：1914、1916、1920 各有一次朔落在
# 地方时 23:46—23:51，故十月初一/正月初一落在前一日。
HISTORICAL_BEIJING_OFFSET_HOURS: Final[float] = 7.0 + 45.0 / 60.0 + 40.0 / 3600.0

# 两种基准的切换时刻：北京 1929-01-01 00:00（UTC+8）＝ UTC 1928-12-31 16:00
_STANDARD_TIME_SWITCH_UTC: Final[datetime] = datetime(1928, 12, 31, 16, 0)


def day_boundary_offset(instant_utc: datetime) -> timedelta:
    """给定时刻所适用的农历日界偏移。

    1929 年以前为北京地方平太阳时，1929 年起为东经 120° 标准时。
    """
    hours = (
        HISTORICAL_BEIJING_OFFSET_HOURS
        if instant_utc < _STANDARD_TIME_SWITCH_UTC
        else BEIJING_OFFSET_HOURS
    )
    return timedelta(hours=hours)


def lunar_day_of(instant_utc: datetime) -> date:
    """天文时刻 -> 该时刻所属的农历日（日界见 `day_boundary_offset`）。

    判断「朔落在哪一日」「中气落在哪一日」都必须用本函数，
    而不能直接用出生地时区——农历的日界是固定基准，与出生地无关。
    """
    return (instant_utc + day_boundary_offset(instant_utc)).date()

# 月名序号 1..12 -> 名称。按 GB/T 33661-2017 法则八取正名：
# 正月、二月……十月、十一月、十二月（「冬月」「腊月」为俗称，不取为正名）。
_MONTH_NAMES: Final[tuple[str, ...]] = (
    "正", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二",
)
_DAY_DIGITS: Final[tuple[str, ...]] = ("", "一", "二", "三", "四", "五", "六", "七", "八", "九")

# 一个「岁」应有的朔望月数：12（平年）或 13（闰年）
_MONTHS_PER_SUI: Final[frozenset[int]] = frozenset({12, 13})


def lunar_month_name(month: int, *, is_leap: bool = False) -> str:
    """农历月名，例如 (4) -> '四月'、(4, leap) -> '闰四月'。"""
    if not 1 <= month <= 12:
        raise ValueError(f"农历月份必须在 1—12 之间，收到 {month}")
    return ("闰" if is_leap else "") + _MONTH_NAMES[month - 1] + "月"


def lunar_day_name(day: int) -> str:
    """农历日名，例如 1 -> '初一'、26 -> '廿六'、30 -> '三十'。"""
    if not 1 <= day <= 30:
        raise ValueError(f"农历日期必须在 1—30 之间，收到 {day}")
    if day == 10:
        return "初十"
    if day == 20:
        return "二十"
    if day == 30:
        return "三十"
    if day < 10:
        return "初" + _DAY_DIGITS[day]
    if day < 20:
        return "十" + _DAY_DIGITS[day - 10]
    return "廿" + _DAY_DIGITS[day - 20]


# --------------------------------------------------------------------------- #
# 值对象
# --------------------------------------------------------------------------- #

@dataclass(frozen=True, slots=True)
class LunarDate:
    """农历日期（不含时刻）。

    农历月份存在「闰」的区分，因此 (2023, 2) 与 (2023, 2, 闰) 是两个月，
    只用年月日三元组无法唯一定位，`is_leap_month` 是必需的第四个维度。
    """

    year: int
    month: int
    day: int
    is_leap_month: bool = False

    @property
    def month_name(self) -> str:
        return lunar_month_name(self.month, is_leap=self.is_leap_month)

    @property
    def day_name(self) -> str:
        return lunar_day_name(self.day)

    @property
    def ganzhi_index(self) -> int:
        """农历年的六十甲子序号（公元 4 年为甲子年）。"""
        return (self.year - 4) % 60

    @property
    def year_gan_zhi(self) -> str:
        return ganzhi_name(self.ganzhi_index)

    @property
    def zodiac(self) -> str:
        return ZODIAC[self.ganzhi_index % 12]

    @property
    def text(self) -> str:
        """完整中文表述，例如 '农历庚午年四月廿六'。"""
        return f"农历{self.year_gan_zhi}年{self.month_name}{self.day_name}"

    def to_dict(self) -> dict[str, object]:
        return {
            "year": self.year,
            "month": self.month,
            "day": self.day,
            "isLeapMonth": self.is_leap_month,
            "monthName": self.month_name,
            "dayName": self.day_name,
            "yearGanZhi": self.year_gan_zhi,
            "zodiac": self.zodiac,
            "text": self.text,
        }

    def __str__(self) -> str:
        return f"{self.year}年{self.month_name}{self.day_name}"


@dataclass(frozen=True, slots=True)
class LunarMonth:
    """一个农历月及其对应的公历区间。"""

    lunar_year: int
    month: int
    is_leap: bool
    start: date          # 该月初一对应的公历日期
    days: int            # 该月天数：29（小月）或 30（大月）

    @property
    def end(self) -> date:
        """该月最后一日（公历）。"""
        return self.start + timedelta(days=self.days - 1)

    @property
    def name(self) -> str:
        return lunar_month_name(self.month, is_leap=self.is_leap)

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end

    def to_dict(self) -> dict[str, object]:
        return {
            "lunarYear": self.lunar_year,
            "month": self.month,
            "isLeap": self.is_leap,
            "name": self.name,
            "days": self.days,
            "startDate": self.start.isoformat(),
            "endDate": self.end.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class LunarMonthTable:
    """连续区间的农历月表（按时间升序，无缝、无重叠）。

    区间内的任意公历日期都能定位到唯一的农历日，
    反过来任意农历日也能定位到唯一的公历日期。
    """

    months: tuple[LunarMonth, ...]

    def __post_init__(self) -> None:
        for prev, curr in zip(self.months, self.months[1:], strict=False):
            if curr.start != prev.end + timedelta(days=1):
                raise ValueError(
                    f"月表不连续: {prev.name} 结束于 {prev.end}，"
                    f"但 {curr.name} 起始于 {curr.start}"
                )
        for month in self.months:
            if month.days not in (29, 30):
                raise ValueError(f"{month.name} 的天数异常: {month.days}")

    # ------------------------------------------------------------- 区间信息 --
    @property
    def start(self) -> date:
        return self.months[0].start

    @property
    def end(self) -> date:
        return self.months[-1].end

    def lunar_years(self) -> tuple[int, ...]:
        seen: list[int] = []
        for month in self.months:
            if month.lunar_year not in seen:
                seen.append(month.lunar_year)
        return tuple(seen)

    def months_of(self, lunar_year: int) -> tuple[LunarMonth, ...]:
        """某农历年的全部月份（按正月到腊月的实际顺序，含闰月）。"""
        picked = [m for m in self.months if m.lunar_year == lunar_year]
        # 月表按公历顺序排列，农历年首为正月，而农历年「之前」的冬月/腊月
        # 属于上一年，因此这里无需额外排序；仅把正月之前的月排到末尾。
        if not picked:
            return ()
        first = next(
            (i for i, m in enumerate(picked) if m.month == 1 and not m.is_leap), 0
        )
        return tuple(picked[first:] + picked[:first])

    def leap_month_of(self, lunar_year: int) -> LunarMonth | None:
        for month in self.months:
            if month.lunar_year == lunar_year and month.is_leap:
                return month
        return None

    def new_year(self, lunar_year: int) -> date | None:
        """农历年首（正月初一）对应的公历日期。"""
        for month in self.months:
            if month.lunar_year == lunar_year and month.month == 1 and not month.is_leap:
                return month.start
        return None

    # --------------------------------------------------------------- 转换 --
    def month_of(self, day: date) -> LunarMonth | None:
        """公历日期 -> 所属农历月。"""
        for month in self.months:
            if month.contains(day):
                return month
        return None

    def to_lunar(self, day: date) -> LunarDate | None:
        """公历日期 -> 农历日期。"""
        month = self.month_of(day)
        if month is None:
            return None
        return LunarDate(
            year=month.lunar_year,
            month=month.month,
            day=(day - month.start).days + 1,
            is_leap_month=month.is_leap,
        )

    def find(self, lunar: LunarDate) -> LunarMonth | None:
        """农历月 -> 公历月（用于进一步定位具体日期）。"""
        for month in self.months:
            if (
                month.lunar_year == lunar.year
                and month.month == lunar.month
                and month.is_leap == lunar.is_leap_month
            ):
                return month
        return None

    def to_solar(self, lunar: LunarDate) -> date | None:
        """农历日期 -> 公历日期；月不存在或日超出该月天数时返回 None。"""
        month = self.find(lunar)
        if month is None or not 1 <= lunar.day <= month.days:
            return None
        return month.start + timedelta(days=lunar.day - 1)


# --------------------------------------------------------------------------- #
# 月表构建
# --------------------------------------------------------------------------- #

def build_month_table(
    new_moons: Sequence[date],
    major_terms: Sequence[date],
    winter_solstices: Sequence[date],
) -> LunarMonthTable:
    """由朔日、中气、冬至序列构建农历月表。

    :param new_moons: 各朔日（初一的公历日期，北京时间日界），严格升序。
        需要比实际要生成的月表**多出最后一个月的下一朔日**，
        否则最末一个月的天数无从得知。
    :param major_terms: 十二中气的公历日期（含冬至），升序。
    :param winter_solstices: 各年冬至的公历日期，升序，至少两个。
        相邻两个冬至之间的区间即一个「岁」。

    实现要点：先按冬至把时间轴切成若干个「岁」，再在每个岁内做三件事——
    定月数（12 平 / 13 闰）、定位闰月、编月序与农历年号。
    """
    if len(winter_solstices) < 2:
        raise ValueError("至少需要两个冬至才能划分『岁』")
    _require_ascending(new_moons, "朔日")
    _require_ascending(major_terms, "中气")
    _require_ascending(winter_solstices, "冬至")

    # 每个冬至落在哪个朔望月内：该月即「十一月」
    month_index_of_solstice: list[int] = []
    for solstice in winter_solstices:
        index = _last_index_at_most(new_moons, solstice)
        if index is None:
            raise ValueError(f"朔日序列未覆盖冬至 {solstice}")
        month_index_of_solstice.append(index)

    numbers: dict[int, tuple[int, bool]] = {}     # 朔日下标 -> (月序, 是否闰)
    year_of_index: dict[int, int] = {}            # 朔日下标 -> 农历年号

    for sui in range(len(winter_solstices) - 1):
        start_index = month_index_of_solstice[sui]
        end_index = month_index_of_solstice[sui + 1]
        count = end_index - start_index
        if count not in _MONTHS_PER_SUI:
            raise ValueError(
                f"{winter_solstices[sui]} 至 {winter_solstices[sui + 1]} 之间有 {count} 个朔望月，"
                "正常应为 12 或 13 个（朔日或中气数据可能有误）"
            )
        if end_index >= len(new_moons) - 1:
            raise ValueError("朔日序列不足：无法确定最末一个月的天数")

        month_starts = [new_moons[i] for i in range(start_index, end_index + 1)]
        leap_pos = _locate_leap_month(month_starts, major_terms) if count == 13 else None

        # 编月序：自十一月起顺行，闰月沿用前一月月序且不推进计数
        sequence: list[tuple[int, bool]] = []
        current = 11
        previous: int | None = None
        for pos in range(count):
            if pos == leap_pos:
                assert previous is not None  # 十一月必含冬至，不会成为闰月
                sequence.append((previous, True))
            else:
                sequence.append((current, False))
                previous = current
                current = current % 12 + 1

        # 正月所在的公历年号即农历年号；正月至十月属本年，
        # 其前的冬月、腊月（可能还有闰冬月/闰腊月）属上一年
        zheng_pos = next(
            (pos for pos, (num, leap) in enumerate(sequence) if num == 1 and not leap),
            None,
        )
        if zheng_pos is None:
            raise ValueError("岁内未找到正月，朔日或中气数据可能有误")
        lunar_year = month_starts[zheng_pos].year

        for pos, (num, leap) in enumerate(sequence):
            index = start_index + pos
            numbers[index] = (num, leap)
            year_of_index[index] = lunar_year if pos >= zheng_pos else lunar_year - 1

    months = tuple(
        LunarMonth(
            lunar_year=year_of_index[index],
            month=numbers[index][0],
            is_leap=numbers[index][1],
            start=new_moons[index],
            days=(new_moons[index + 1] - new_moons[index]).days,
        )
        for index in sorted(numbers)
    )
    return LunarMonthTable(months=months)


def _locate_leap_month(month_starts: Sequence[date], major_terms: Sequence[date]) -> int:
    """在一个 13 个月的岁内定位闰月：第一个不含中气的月。

    `month_starts` 长度为 14（13 个月 + 下一朔日）。第 0 个月（十一月）
    必含冬至，不参与判定，故从下标 1 开始搜索。
    """
    for pos in range(1, len(month_starts) - 1):
        start = month_starts[pos]
        end = month_starts[pos + 1]
        if not any(start <= term < end for term in major_terms):
            return pos
    raise ValueError("13 个月的岁内未找到无中气之月，中气数据可能有误")


def _last_index_at_most(values: Sequence[date], target: date) -> int | None:
    """返回最后一个 <= target 的元素下标（序列升序）。"""
    found: int | None = None
    for index, value in enumerate(values):
        if value <= target:
            found = index
        else:
            break
    return found


def _require_ascending(values: Sequence[date], label: str) -> None:
    for prev, curr in zip(values, values[1:], strict=False):
        if curr <= prev:
            raise ValueError(f"{label}序列必须严格升序: {prev} -> {curr}")
