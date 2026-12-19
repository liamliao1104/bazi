"""农历提供者：公历 <-> 农历双向换算（默认实现）。

组合两块数据源：

    朔日   由 `moon` 模块的天文算法实时推算
    中气   由节气提供者（`SolarTermProvider`）提供，与排盘共用同一份数据

得到月表后，农历编排规则（定朔、定冬至月、无中气置闰）由领域层
`domain.calendar.lunar` 执行——本模块只负责「取数 + 组装 + 缓存」。

缓存策略：以「农历年 ±1」为键缓存月表。一次换算只需覆盖
3 个农历年的月表（跨年出生、闰月查询都落在该窗口内），
且同一年的请求会命中同一张表，避免重复求解节气。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, timedelta

from ...domain.calendar.lunar import (
    LunarDate,
    LunarMonth,
    LunarMonthTable,
    build_month_table,
    lunar_day_of,
)
from ...domain.calendar.ports import SolarTermEvent
from ...domain.constants import SUPPORTED_DATE_RANGE
from ...domain.errors import InvalidBirthInputError, UnsupportedDateRangeError
from .moon import new_moon_date_range

__all__ = ["SUPPORTED_LUNAR_YEARS", "MeeusLunarCalendar"]

# 农历输入的支持区间。与历法引擎的 1900—2100 保持一致：
# 农历年 1900 的正月初一落在 1900-01-31，仍在引擎支持范围内。
SUPPORTED_LUNAR_YEARS: tuple[int, int] = SUPPORTED_DATE_RANGE

# 节气是否属于「中气」：太阳黄经为 30° 的整数倍（冬至 270° 亦属其中）。
# 「节」与「气」交替排布，故 15° 的**偶数**倍即中气。
_MAJOR_TERM_STEP = 30.0

# 取朔日时向外扩展的天数：一个朔望月约 29.53 天，多取两个月确保覆盖两端
_NEW_MOON_MARGIN_DAYS = 40


class MeeusLunarCalendar:
    """天文算法驱动的农历日历。

    无外部数据表依赖：朔由月亮黄经与太阳黄经重合的瞬间确定，
    中气复用排盘所用的 VSOP87 节气求解，因此与排盘口径完全自洽。
    """

    __slots__ = ("_terms", "_tables")

    def __init__(
        self,
        terms_of_year: Callable[[int], Sequence[SolarTermEvent]] | None = None,
    ) -> None:
        if terms_of_year is None:
            from ..solar.provider import year_terms

            terms_of_year = year_terms
        self._terms = terms_of_year
        self._tables: dict[tuple[int, int], LunarMonthTable] = {}

    # ------------------------------------------------------------ 月表获取 --
    def table_for(self, lunar_year: int) -> LunarMonthTable:
        """返回覆盖指定农历年全部月份的月表。"""
        key = (lunar_year - 1, lunar_year + 1)
        table = self._tables.get(key)
        if table is None:
            table = self._build(*key)
            self._tables[key] = table
        return table

    def table_spanning(self, year_from: int, year_to: int) -> LunarMonthTable:
        """返回覆盖 [year_from, year_to] 全部农历年的月表。"""
        key = (year_from, year_to)
        table = self._tables.get(key)
        if table is None:
            table = self._build(year_from, year_to)
            self._tables[key] = table
        return table

    # -------------------------------------------------------------- 查询 --
    def months_of(self, lunar_year: int) -> tuple[LunarMonth, ...]:
        """某农历年的十二/十三个月，自正月起按实际顺序排列。"""
        self._require_lunar_year(lunar_year)
        return self.table_for(lunar_year).months_of(lunar_year)

    def leap_month_of(self, lunar_year: int) -> LunarMonth | None:
        """某农历年的闰月；无闰月时返回 None。"""
        self._require_lunar_year(lunar_year)
        return self.table_for(lunar_year).leap_month_of(lunar_year)

    def new_year_date(self, lunar_year: int) -> date:
        """农历正月初一对应的公历日期（年柱以正月初一为界时使用）。"""
        self._require_lunar_year(lunar_year)
        found = self.table_for(lunar_year).new_year(lunar_year)
        if found is None:
            raise InvalidBirthInputError(
                f"未能定位农历 {lunar_year} 年的正月",
                detail={"field": "calendar", "lunarYear": lunar_year},
            )
        return found

    # -------------------------------------------------------------- 换算 --
    def to_lunar(self, day: date) -> LunarDate:
        """公历日期 -> 农历日期。"""
        table = self.table_for(day.year)
        lunar = table.to_lunar(day)
        if lunar is None:
            raise UnsupportedDateRangeError(
                f"公历 {day.isoformat()} 超出农历月表覆盖区间 "
                f"（{table.start.isoformat()} — {table.end.isoformat()}）",
                detail={"field": "birthTime", "value": day.isoformat()},
            )
        return lunar

    def to_solar(self, lunar: LunarDate) -> date:
        """农历日期 -> 公历日期。

        农历日期非法时（该年无此闰月、或该月没有三十）抛出
        `InvalidBirthInputError`，并在 detail 中给出可用的闰月与月长，
        便于调用方直接提示用户。
        """
        year = lunar.year
        self._require_lunar_year(year)

        table = self.table_for(year)
        month = table.find(lunar)

        if month is None:
            leap = table.leap_month_of(year)
            raise InvalidBirthInputError(
                f"农历 {year} 年没有{lunar.month_name}",
                detail={
                    "field": "calendar",
                    "reason": "MONTH_NOT_FOUND",
                    "lunar": lunar.to_dict(),
                    "leapMonth": leap.name if leap else None,
                },
            )

        if not 1 <= lunar.day <= month.days:
            raise InvalidBirthInputError(
                f"农历 {year} 年{month.name}只有 {month.days} 天，没有{lunar.day_name}",
                detail={
                    "field": "calendar",
                    "reason": "DAY_OUT_OF_RANGE",
                    "lunar": lunar.to_dict(),
                    "daysOfMonth": month.days,
                },
            )

        solar = month.start + timedelta(days=lunar.day - 1)
        if not SUPPORTED_DATE_RANGE[0] <= solar.year <= SUPPORTED_DATE_RANGE[1]:
            raise UnsupportedDateRangeError(
                f"农历 {lunar} 对应公历 {solar.isoformat()}，超出历法引擎支持区间 "
                f"{SUPPORTED_DATE_RANGE[0]}—{SUPPORTED_DATE_RANGE[1]}",
                detail={"field": "calendar", "value": solar.isoformat()},
            )
        return solar

    # ------------------------------------------------------------ 内部实现 --
    def _build(self, year_from: int, year_to: int) -> LunarMonthTable:
        """构建覆盖 [year_from, year_to] 全部农历年的月表。

        需要 冬至(year_from−1) 至 冬至(year_to+1) 的节气：
        一个「岁」自冬至所在月（十一月）起算，故农历年 Y 的
        正月—十月落在岁(Y−1)，冬月、腊月落在岁(Y)。
        """
        solstice_from, solstice_to = year_from - 1, year_to + 1

        winter_solstices: list[date] = []
        major_terms: list[date] = []
        for year in range(solstice_from, solstice_to + 1):
            for event in self._terms(year):
                if event.longitude % _MAJOR_TERM_STEP:
                    continue
                day = lunar_day_of(event.instant_utc)
                major_terms.append(day)
                if event.name == "冬至":
                    winter_solstices.append(day)

        major_terms.sort()
        winter_solstices.sort()
        if len(winter_solstices) < 2:
            raise InvalidBirthInputError(
                f"未能取得 {solstice_from}—{solstice_to} 年的冬至时刻，无法编排农历"
            )

        new_moons = new_moon_date_range(
            winter_solstices[0] - timedelta(days=_NEW_MOON_MARGIN_DAYS),
            winter_solstices[-1] + timedelta(days=_NEW_MOON_MARGIN_DAYS),
        )
        return build_month_table(
            new_moons=new_moons,
            major_terms=major_terms,
            winter_solstices=winter_solstices,
        )

    @staticmethod
    def _require_lunar_year(lunar_year: int) -> None:
        low, high = SUPPORTED_LUNAR_YEARS
        if not low <= lunar_year <= high:
            raise UnsupportedDateRangeError(
                f"农历年份 {lunar_year} 超出支持区间 {low}—{high}",
                detail={"field": "calendar", "lunarYear": lunar_year},
            )
