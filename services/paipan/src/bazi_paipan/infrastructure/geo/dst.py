"""夏令时（DST）处理。

排盘必须使用**标准时**（而非夏令时）作为墙上时钟的基准，
否则夏季出生者的时辰会整体偏移一小时。

中国大陆曾于 1986—1991 年实行夏令时，起止规则固定：
    每年 4 月中旬至 9 月中旬，时钟拨快 1 小时
本模块精确覆盖该区间。

此外还包含中国台湾地区历史上几个主要的夏令时区间。
其他地区（中国香港、欧美等）的夏令时规则差异较大，
如需支持，建议由上层直接传入正确的标准时，或扩展 `DST_RULES`。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

__all__ = ["dst_offset_hours", "DST_RULES", "DstPeriod"]


@dataclass(frozen=True, slots=True)
class DstPeriod:
    """一段夏令时区间（含起止日期，按当地标准时的日历日）。"""

    region: str
    start: date
    end: date
    offset_hours: float = 1.0

    def contains(self, moment: datetime) -> bool:
        day = moment.date()
        return self.start <= day < self.end


# --------------------------------------------------------------------------- #
# 中国大陆 1986—1991（每年 4 月中旬起，9 月中旬止）
# --------------------------------------------------------------------------- #
_MAINLAND_PERIODS: tuple[DstPeriod, ...] = (
    DstPeriod("CN", date(1986, 5, 4), date(1986, 9, 15)),
    DstPeriod("CN", date(1987, 4, 12), date(1987, 9, 14)),
    DstPeriod("CN", date(1988, 4, 10), date(1988, 9, 12)),
    DstPeriod("CN", date(1989, 4, 16), date(1989, 9, 18)),
    DstPeriod("CN", date(1990, 4, 15), date(1990, 9, 17)),
    DstPeriod("CN", date(1991, 4, 14), date(1991, 9, 16)),
)

# --------------------------------------------------------------------------- #
# 中国台湾地区主要夏令时区间
# --------------------------------------------------------------------------- #
_TW_PERIODS: tuple[DstPeriod, ...] = (
    DstPeriod("TW", date(1945, 5, 1), date(1945, 10, 1)),
    DstPeriod("TW", date(1946, 5, 1), date(1946, 10, 1)),
    DstPeriod("TW", date(1947, 5, 1), date(1947, 11, 1)),
    DstPeriod("TW", date(1948, 5, 1), date(1948, 10, 1)),
    DstPeriod("TW", date(1949, 5, 1), date(1949, 10, 1)),
    DstPeriod("TW", date(1950, 5, 1), date(1950, 10, 1)),
    DstPeriod("TW", date(1951, 5, 1), date(1951, 10, 1)),
    DstPeriod("TW", date(1952, 3, 1), date(1952, 11, 1)),
    DstPeriod("TW", date(1953, 4, 1), date(1953, 11, 1)),
    DstPeriod("TW", date(1954, 4, 1), date(1954, 11, 1)),
    DstPeriod("TW", date(1955, 4, 1), date(1955, 10, 1)),
    DstPeriod("TW", date(1956, 4, 1), date(1956, 10, 1)),
    DstPeriod("TW", date(1957, 4, 1), date(1957, 10, 1)),
    DstPeriod("TW", date(1958, 4, 1), date(1958, 10, 1)),
    DstPeriod("TW", date(1959, 4, 1), date(1959, 10, 1)),
    DstPeriod("TW", date(1960, 6, 1), date(1960, 10, 1)),
    DstPeriod("TW", date(1961, 6, 1), date(1961, 10, 1)),
    DstPeriod("TW", date(1974, 4, 1), date(1974, 10, 1)),
    DstPeriod("TW", date(1975, 4, 1), date(1975, 10, 1)),
    DstPeriod("TW", date(1979, 7, 1), date(1979, 10, 1)),
)

DST_RULES: dict[str, tuple[DstPeriod, ...]] = {
    "CN": _MAINLAND_PERIODS,
    "TW": _TW_PERIODS,
}


def dst_offset_hours(local_time: datetime, region: str = "CN") -> float:
    """返回该地区该时刻生效的夏令时偏移（小时）。

    未启用夏令时返回 0.0。

    注意：判定依据是**当地日历日**，边界日的具体时刻不做细分
    （中国大陆 DST 起止均在凌晨 2 点，对大多数字时判定无影响）。
    """
    for period in DST_RULES.get(region, ()):
        if period.contains(local_time):
            return period.offset_hours
    return 0.0
