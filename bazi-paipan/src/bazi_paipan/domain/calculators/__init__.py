"""排盘算法包。

    four_pillars  四柱定盘（年/月/日/时）
    luck_cycle    大运与流年
    context       计算契约与可调选项
"""

from .context import CalendarEnv, PillarOptions
from .four_pillars import (
    PillarBasis,
    compute_four_pillars,
    day_ganzhi_index,
    hour_branch_of,
    hour_stem_of,
    month_stem_of,
    year_ganzhi_index,
)
from .luck_cycle import (
    DEFAULT_ANNUAL_LUCK_SPAN,
    DEFAULT_LUCK_CYCLE_COUNT,
    RECENT_ANNUAL_LOOKAHEAD,
    RECENT_ANNUAL_LOOKBACK,
    RECENT_ANNUAL_SPAN,
    compute_annual_lucks,
    compute_luck_cycles,
    luck_direction,
    recent_annual_window,
    resolve_luck_start,
)

__all__ = [
    "CalendarEnv",
    "PillarOptions",
    "PillarBasis",
    "compute_four_pillars",
    "year_ganzhi_index",
    "day_ganzhi_index",
    "hour_branch_of",
    "hour_stem_of",
    "month_stem_of",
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
