"""领域模型包。

对外统一出口，上层只需 `from bazi_paipan.domain.models import GanZhi, BaziChart`。
"""

from .chart import BaziChart, CalendarContext
from .gan_zhi import GanZhi, ten_god_index, twelve_stage_index
from .luck import AnnualLuck, LuckCycle, LuckStart, build_luck_pillar
from .pillar import HiddenStem, Pillar, PillarRole, build_pillars
from .profile import (
    CALENDAR_LUNAR,
    CALENDAR_SOLAR,
    BirthProfile,
    GeoLocation,
    normalize_gender,
)

__all__ = [
    "BaziChart",
    "CalendarContext",
    "GanZhi",
    "ten_god_index",
    "twelve_stage_index",
    "AnnualLuck",
    "LuckCycle",
    "LuckStart",
    "build_luck_pillar",
    "HiddenStem",
    "Pillar",
    "PillarRole",
    "build_pillars",
    "BirthProfile",
    "GeoLocation",
    "normalize_gender",
    "CALENDAR_SOLAR",
    "CALENDAR_LUNAR",
]
