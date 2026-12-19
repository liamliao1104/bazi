"""排盘上下文：计算器的输入契约与可调选项。

把「历法数据来源」抽象为两个可调用对象注入计算器，
这样领域计算逻辑完全不依赖具体的天文实现或数据表，
既便于替换（换用查表法、外部服务），也便于单元测试（注入桩数据）。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from ..calendar.ports import SolarTermEvent

__all__ = ["PillarOptions", "CalendarEnv"]


@dataclass(frozen=True, slots=True)
class PillarOptions:
    """排盘口径选项。

    八字流派在若干细节上存在分歧，这里把主要分歧点显式化，
    让调用方（Web / 小程序 / Skill）可以按需选择，而不是写死在算法里。
    """

    # 是否启用真太阳时。关闭则直接使用出生地标准时。
    # 建议开启：乌鲁木齐等地与北京时间的时差可达 2 小时以上，
    # 可能导致日柱、时柱整体错位。
    use_true_solar_time: bool = True

    # 晚子时（23:00 之后）是否按次日计算日柱。
    # True  —— 23:00 起日柱进位，时柱取次日日干推子时（主流排盘软件默认）
    # False —— 23:00-23:59 仍算当日，时柱取当日日干推子时（"早子时"派）
    late_zi_next_day: bool = True

    # 年柱分界依据。
    # "lichun"       —— 以立春为界（八字正统，默认）
    # "lunar_new_year" —— 以农历正月初一为界（生肖纪年国标 GB/T 33661-2017）
    year_boundary: str = "lichun"

    def __post_init__(self) -> None:
        if self.year_boundary not in ("lichun", "lunar_new_year"):
            raise ValueError(f"不支持的 year_boundary: {self.year_boundary!r}")


@dataclass(frozen=True, slots=True)
class CalendarEnv:
    """历法环境：计算器所需的外部数据入口。

    :param terms_of_year: 给定公历年 -> 该年二十四节气（UTC 绝对时刻，升序）
    :param equation_of_time_minutes: 给定 UTC 时刻 -> 均时差（分钟）
    :param lunar_new_year_date: 给定公历年 -> 该年农历正月初一的公历日期。
        仅当 `PillarOptions.year_boundary == "lunar_new_year"` 时才会被调用，
        因此可选注入（不提供时该口径不可用）。
    """

    terms_of_year: Callable[[int], Sequence[SolarTermEvent]]
    equation_of_time_minutes: Callable[[datetime], float]
    lunar_new_year_date: Callable[[int], date] | None = None
