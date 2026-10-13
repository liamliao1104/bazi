"""柱（Pillar）值对象。

一柱由「天干 + 地支 + 职能角色」构成。四柱分别承担不同角色：
    年柱 = 祖上/少年、月柱 = 父母/青年（提纲）、日柱 = 自己/配偶、时柱 = 子女/晚年

角色用 `PillarRole` 表达，而不是在数值里硬编码，方便未来扩展到
流年柱、大运柱、小运柱、胎元柱等更多形态。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from ..constants import (
    BRANCH_HIDDEN_STEMS,
    HIDDEN_STEM_WEIGHTS,
    TEN_GODS,
    TWELVE_STAGES,
)
from .gan_zhi import GanZhi, ten_god_index, twelve_stage_index


class PillarRole(str, Enum):
    """柱位角色。"""

    YEAR = "year"       # 年柱
    MONTH = "month"     # 月柱
    DAY = "day"         # 日柱
    HOUR = "hour"       # 时柱
    LUCK = "luck"       # 大运柱
    ANNUAL = "annual"   # 流年柱

    @property
    def label(self) -> str:
        return {
            "year": "年柱", "month": "月柱", "day": "日柱",
            "hour": "时柱", "luck": "大运", "annual": "流年",
        }[self.value]


@dataclass(frozen=True, slots=True)
class HiddenStem:
    """地支中藏的天干（人元），附带十神与主次标记。"""

    gan_zhi: GanZhi
    ten_god: str
    level: str          # 本气 / 中气 / 余气
    weight: int         # 权重百分比

    @property
    def stem_name(self) -> str:
        return self.gan_zhi.stem_name

    def to_dict(self) -> dict[str, Any]:
        return {
            "stem": self.stem_name,
            "tenGod": self.ten_god,
            "level": self.level,
            "weight": self.weight,
        }


@dataclass(frozen=True, slots=True)
class Pillar:
    """一柱的完整信息。

    除了干支本身，还预先算好十神、藏干十神、纳音、十二长生（星运），
    使下游（渲染层、分析器）无需重复推算。
    """

    role: PillarRole
    gan_zhi: GanZhi
    day_master: int                     # 日主天干序号，用于推算十神

    @property
    def stem(self) -> int:
        return self.gan_zhi.stem

    @property
    def branch(self) -> int:
        return self.gan_zhi.branch

    @property
    def name(self) -> str:
        return self.gan_zhi.name

    @property
    def stem_name(self) -> str:
        return self.gan_zhi.stem_name

    @property
    def branch_name(self) -> str:
        return self.gan_zhi.branch_name

    # ------------------------------------------------------------ 十神信息 --
    @property
    def ten_god(self) -> str:
        """天干十神。

        日柱天干即日主本身，传统上标记为「日主」而非「比肩」。
        """
        if self.role is PillarRole.DAY:
            return "日主"
        return TEN_GODS[ten_god_index(self.day_master, self.stem)]

    @property
    def is_day_master(self) -> bool:
        return self.role is PillarRole.DAY

    # ------------------------------------------------------------ 藏干信息 --
    @property
    def hidden_stems(self) -> tuple[HiddenStem, ...]:
        """地支藏干，含十神与权重。"""
        levels = ("本气", "中气", "余气")
        result = []
        for pos, stem in enumerate(BRANCH_HIDDEN_STEMS[self.branch]):
            result.append(
                HiddenStem(
                    gan_zhi=GanZhi(stem, self.branch),
                    ten_god=TEN_GODS[ten_god_index(self.day_master, stem)],
                    level=levels[pos] if pos < len(levels) else "余气",
                    weight=HIDDEN_STEM_WEIGHTS[self.branch][pos],
                )
            )
        return tuple(result)

    # ------------------------------------------------------------ 其他属性 --
    @property
    def na_yin(self) -> str | None:
        return self.gan_zhi.na_yin

    @property
    def stem_element(self) -> str:
        return self.gan_zhi.stem_element_name

    @property
    def branch_element(self) -> str:
        return self.gan_zhi.branch_element_name

    @property
    def star_stage(self) -> str:
        """星运：日主天干在本柱地支的十二长生状态。"""
        return TWELVE_STAGES[twelve_stage_index(self.day_master, self.branch)]

    @property
    def self_stage(self) -> str:
        """自坐：本柱天干在本柱地支的十二长生状态。"""
        return TWELVE_STAGES[twelve_stage_index(self.stem, self.branch)]

    def to_dict(self, *, include_hidden: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "role": self.role.value,
            "label": self.role.label,
            "ganZhi": self.name,
            "stem": self.stem_name,
            "branch": self.branch_name,
            "stemElement": self.stem_element,
            "branchElement": self.branch_element,
            "tenGod": self.ten_god,
            "naYin": self.na_yin,
            "starStage": self.star_stage,
            "selfStage": self.self_stage,
        }
        if include_hidden:
            data["hiddenStems"] = [h.to_dict() for h in self.hidden_stems]
        return data


def build_pillars(
    gan_zhis: dict[PillarRole, GanZhi],
    day_master: int,
) -> dict[PillarRole, Pillar]:
    """由干支映射批量构造 Pillar，统一注入日主。"""
    return {
        role: Pillar(role=role, gan_zhi=gz, day_master=day_master)
        for role, gz in gan_zhis.items()
    }
