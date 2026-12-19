"""命盘聚合根 BaziChart。

`BaziChart` 是排盘的核心产物，聚合了：
    1. 输入信息（BirthProfile）
    2. 历法上下文（真太阳时、所属节气、月令）
    3. 四柱（年月日时）
    4. 大运序列 + 流年序列
    5. 分析器产出的扩展信息（空亡、神煞、星运……）

扩展信息存放在 `extras` 字典中，键为分析器 key。
这样新增分析维度时，**无需修改 BaziChart 结构**，
只需注册一个新的 Analyzer，符合开闭原则。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..constants import BRANCH_ELEMENT, ELEMENTS, STEM_ELEMENT
from .gan_zhi import GanZhi
from .luck import AnnualLuck, LuckCycle, LuckStart
from .pillar import Pillar, PillarRole
from .profile import BirthProfile


@dataclass(frozen=True, slots=True)
class CalendarContext:
    """排盘用到的历法上下文。

    保留全部中间量（真太阳时、均时差、夏令时、所属节气、交节时刻），
    便于追溯、展示与排错——排盘结果出现争议时，这些数据是复盘的依据。
    """

    clock_time: datetime            # 用户输入的原始时间（出生地墙上时钟）
    standard_time: datetime         # 扣除夏令时后的标准时
    true_solar_time: datetime       # 真太阳时（排盘实际依据）
    utc_time: datetime              # UTC 绝对时刻
    longitude_offset_minutes: float  # 经度差带来的修正（分钟）
    equation_of_time_minutes: float  # 均时差修正（分钟）
    dst_offset_hours: float         # 夏令时修正（小时）
    use_true_solar_time: bool       # 是否启用真太阳时
    solar_term: str                 # 出生时刻所属的「节」
    jie_start_time: datetime        # 本节交节时刻（标准时）
    next_jie_time: datetime         # 下一节交节时刻（标准时）
    solar_year: int                 # 以立春为界的天文年
    is_late_zi: bool                # 是否属晚子时
    day_basis_date: datetime        # 日柱所依据的日期


@dataclass(slots=True)
class BaziChart:
    """八字命盘聚合根。"""

    profile: BirthProfile
    calendar: CalendarContext
    pillars: dict[PillarRole, Pillar]
    luck_start: LuckStart | None = None
    luck_cycles: tuple[LuckCycle, ...] = ()
    annual_lucks: tuple[AnnualLuck, ...] = ()
    extras: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------ 基础属性 --
    @property
    def year_pillar(self) -> Pillar:
        return self.pillars[PillarRole.YEAR]

    @property
    def month_pillar(self) -> Pillar:
        return self.pillars[PillarRole.MONTH]

    @property
    def day_pillar(self) -> Pillar:
        return self.pillars[PillarRole.DAY]

    @property
    def hour_pillar(self) -> Pillar:
        return self.pillars[PillarRole.HOUR]

    @property
    def ordered_pillars(self) -> tuple[Pillar, ...]:
        """按年月日时顺序返回四柱。"""
        return (
            self.year_pillar, self.month_pillar,
            self.day_pillar, self.hour_pillar,
        )

    @property
    def day_master(self) -> GanZhi:
        """日主本身（日柱干支）。"""
        return self.day_pillar.gan_zhi

    @property
    def day_master_name(self) -> str:
        return self.day_pillar.stem_name

    @property
    def day_master_element(self) -> str:
        return ELEMENTS[STEM_ELEMENT[self.day_pillar.stem]]

    @property
    def eight_characters(self) -> str:
        """八字字符串，例如 '庚午 辛巳 丁丑 丁未'。"""
        return " ".join(p.name for p in self.ordered_pillars)

    # ------------------------------------------------------------ 五行统计 --
    @property
    def element_distribution(self) -> dict[str, int]:
        """天干 + 地支本气的五行计数（不含藏干，用于粗略分布）。"""
        counts = dict.fromkeys(ELEMENTS, 0)
        for pillar in self.ordered_pillars:
            counts[ELEMENTS[STEM_ELEMENT[pillar.stem]]] += 1
            counts[ELEMENTS[BRANCH_ELEMENT[pillar.branch]]] += 1
        return counts

    @property
    def element_weights(self) -> dict[str, float]:
        """含藏干权重的五行力量分布（百分比，归一化到 100）。"""
        raw = dict.fromkeys(ELEMENTS, 0.0)
        for pillar in self.ordered_pillars:
            raw[ELEMENTS[STEM_ELEMENT[pillar.stem]]] += 100.0
            for hidden in pillar.hidden_stems:
                raw[ELEMENTS[STEM_ELEMENT[hidden.gan_zhi.stem]]] += hidden.weight
        total = sum(raw.values()) or 1.0
        return {k: round(v / total * 100, 1) for k, v in raw.items()}

    # ---------------------------------------------------------- 扩展信息 --
    def get_extra(self, key: str, default: Any = None) -> Any:
        """读取某个分析器的产出。"""
        return self.extras.get(key, default)

    # -------------------------------------------------------------- 序列化 --
    def to_dict(self, *, include_extras: bool = True) -> dict[str, Any]:
        fmt = "%Y-%m-%d %H:%M:%S"
        data: dict[str, Any] = {
            "profile": self.profile.to_dict(),
            "calendar": {
                "clockTime": self.calendar.clock_time.strftime(fmt),
                "standardTime": self.calendar.standard_time.strftime(fmt),
                "trueSolarTime": self.calendar.true_solar_time.strftime(fmt),
                "utcTime": self.calendar.utc_time.strftime(fmt),
                "longitudeOffsetMinutes": round(self.calendar.longitude_offset_minutes, 2),
                "equationOfTimeMinutes": round(self.calendar.equation_of_time_minutes, 2),
                "dstOffsetHours": self.calendar.dst_offset_hours,
                "useTrueSolarTime": self.calendar.use_true_solar_time,
                "solarTerm": self.calendar.solar_term,
                "jieStartTime": self.calendar.jie_start_time.strftime(fmt),
                "nextJieTime": self.calendar.next_jie_time.strftime(fmt),
                "solarYear": self.calendar.solar_year,
                "isLateZi": self.calendar.is_late_zi,
                "dayBasisDate": self.calendar.day_basis_date.strftime("%Y-%m-%d"),
            },
            "pillars": {
                "year": self.year_pillar.to_dict(),
                "month": self.month_pillar.to_dict(),
                "day": self.day_pillar.to_dict(),
                "hour": self.hour_pillar.to_dict(),
            },
            "summary": {
                "eightCharacters": self.eight_characters,
                "dayMaster": self.day_master_name,
                "dayMasterElement": self.day_master_element,
                "elementDistribution": self.element_distribution,
                "elementWeights": self.element_weights,
            },
            "luckStart": self.luck_start.to_dict() if self.luck_start else None,
            "luckCycles": [c.to_dict() for c in self.luck_cycles],
            "annualLucks": [a.to_dict() for a in self.annual_lucks],
        }
        if include_extras:
            data["extras"] = self.extras
        return data
