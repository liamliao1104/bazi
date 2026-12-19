"""大运（LuckCycle）与流年（AnnualLuck）模型。

传统命理中，大运自月柱起排，十年一易；
流年则按立春为界，逐年干支递进。

大运柱与流年柱复用 `Pillar` 结构，因此十神、藏干、纳音、星运等
派生属性与四柱完全一致，渲染层与分析器无需区分对待。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .gan_zhi import GanZhi
from .pillar import Pillar, PillarRole


@dataclass(frozen=True, slots=True)
class LuckStart:
    """起运信息。

    同时给出两种年龄口径，避免「虚岁 / 周岁」歧义：
        - real_age  ：出生后经过的年数（周岁口径，与 description 中的「岁」一致）
        - start_age ：起运当年的虚岁（出生即 1 岁，传统命理惯用口径）
    """

    years: int
    months: int
    days: int
    direction: str          # forward（顺行） / backward（逆行）
    start_year: int         # 起运的公历年份
    start_age: int          # 起运虚岁
    description: str        # 例如 "出生后 4 年 9 个月 25 天起运（虚岁 6 岁）"

    @property
    def real_age(self) -> int:
        """出生后经过的整年数（周岁口径）。"""
        return self.years

    @property
    def direction_label(self) -> str:
        return "顺行" if self.direction == "forward" else "逆行"

    def to_dict(self) -> dict[str, Any]:
        return {
            "direction": self.direction,
            "directionLabel": self.direction_label,
            "years": self.years,
            "months": self.months,
            "days": self.days,
            "startYear": self.start_year,
            "startAge": self.start_age,
            "startAgeReal": self.real_age,
            "description": self.description,
        }


@dataclass(frozen=True, slots=True)
class LuckCycle:
    """一步大运（管十年）。"""

    index: int                  # 第几步，从 1 开始
    pillar: Pillar
    start_age: int              # 起始虚岁
    end_age: int                # 结束虚岁
    start_year: int             # 起始公历年
    end_year: int               # 结束公历年

    @property
    def name(self) -> str:
        return self.pillar.name

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "ganZhi": self.name,
            "tenGod": self.pillar.ten_god,
            "starStage": self.pillar.star_stage,
            "startAge": self.start_age,
            "endAge": self.end_age,
            "startYear": self.start_year,
            "endYear": self.end_year,
        }


@dataclass(frozen=True, slots=True)
class AnnualLuck:
    """流年（管一年）。"""

    year: int                   # 公历年份（以立春换年）
    age: int                    # 虚岁
    pillar: Pillar

    @property
    def name(self) -> str:
        return self.pillar.name

    def to_dict(self) -> dict[str, Any]:
        return {
            "year": self.year,
            "age": self.age,
            "ganZhi": self.name,
            "tenGod": self.pillar.ten_god,
            "starStage": self.pillar.star_stage,
            "naYin": self.pillar.na_yin,
        }


def build_luck_pillar(gan_zhi: GanZhi, day_master: int) -> Pillar:
    """把大运干支包装成 Pillar。"""
    return Pillar(role=PillarRole.LUCK, gan_zhi=gan_zhi, day_master=day_master)
