"""内置分析器：空亡、十神、藏干、纳音、十二长生、五行力量。

这些是最基础、最常用的解读维度，全部以无状态对象实现，
通过 `AnalyzerRegistry` 统一调度。
"""

from __future__ import annotations

from typing import Any

from ..constants import (
    ELEMENTS,
    STEM_ELEMENT,
    TEN_GODS,
    TWELVE_STAGES,
)
from ..models.chart import BaziChart
from ..models.gan_zhi import ten_god_index, twelve_stage_index
from ..models.pillar import PillarRole
from .base import AnalysisContext

__all__ = [
    "KongWangAnalyzer",
    "TenGodsAnalyzer",
    "HiddenStemsAnalyzer",
    "NaYinAnalyzer",
    "TwelveStagesAnalyzer",
    "ElementStrengthAnalyzer",
]


# --------------------------------------------------------------------------- #
# 空亡（旬空）
# --------------------------------------------------------------------------- #

# 六十甲子分六旬，每旬十天干配十二地支，余下两支即为该旬「空亡」
_XUN_NAMES = ("甲子", "甲戌", "甲申", "甲午", "甲辰", "甲寅")


def void_branches(index: int) -> tuple[int, int]:
    """由干支序号求空亡的两个地支。

    原理：本旬共十个干支，用掉十个地支，剩下两个即空亡。
    """
    xun_start = (index // 10) * 10
    return (xun_start + 10) % 12, (xun_start + 11) % 12


class KongWangAnalyzer:
    """空亡分析。

    同时给出「日柱空亡」与「年柱空亡」两套口径（前者用于看自身，
    后者用于看祖上与早年），并标注四柱中哪些地支落空。
    """

    key = "kongWang"
    label = "空亡"

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> dict[str, Any]:
        from ..constants import EARTHLY_BRANCHES

        result: dict[str, Any] = {}
        for basis_name, pillar in (("day", chart.day_pillar), ("year", chart.year_pillar)):
            index = pillar.gan_zhi.sexagenary_index or 0
            voids = void_branches(index)
            void_names = [EARTHLY_BRANCHES[b] for b in voids]
            hits = [
                p.role.label
                for p in chart.ordered_pillars
                if p.branch in voids
            ]
            result[basis_name] = {
                "basis": f"{pillar.role.label}（{pillar.name}）",
                "xun": _XUN_NAMES[index // 10],
                "voidBranches": void_names,
                "hitPillars": hits,
                "description": (
                    f"以{pillar.role.label}起旬，空亡在{'、'.join(void_names)}"
                    + (f"，命中{'、'.join(hits)}" if hits else "，四柱未落空")
                ),
            }
        return result


# --------------------------------------------------------------------------- #
# 十神
# --------------------------------------------------------------------------- #

class TenGodsAnalyzer:
    """十神分析：统计各十神出现次数，覆盖三柱天干 + 四柱地支藏干。

    **口径说明（容易搞错）**：
        - 日柱天干即日主本人，与自身论十神无意义，故排除其天干；
        - 但日柱**地支**（坐支）的藏干必须计入 —— 坐支是夫妻宫，
          其藏干十神在论命中权重很高，曾经整体跳过日柱导致统计漏项。
    """

    key = "tenGods"
    label = "十神"

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> dict[str, Any]:
        day_master = chart.day_pillar.stem
        stem_counts = dict.fromkeys(TEN_GODS, 0)
        hidden_counts = dict.fromkeys(TEN_GODS, 0)
        distribution: list[dict[str, Any]] = []

        for pillar in chart.ordered_pillars:
            if pillar.role is not PillarRole.DAY:
                god = TEN_GODS[ten_god_index(day_master, pillar.stem)]
                stem_counts[god] += 1
                distribution.append(
                    {"pillar": pillar.role.value, "position": "天干",
                     "stem": pillar.stem_name, "tenGod": god}
                )
            for hidden in pillar.hidden_stems:
                hidden_counts[hidden.ten_god] += 1
                distribution.append(
                    {
                        "pillar": pillar.role.value,
                        "position": hidden.level,
                        "stem": hidden.stem_name,
                        "tenGod": hidden.ten_god,
                    }
                )

        return {
            "dayMaster": chart.day_master_name,
            "dayMasterElement": chart.day_master_element,
            "stemCounts": stem_counts,
            "hiddenCounts": hidden_counts,
            "distribution": distribution,
        }


# --------------------------------------------------------------------------- #
# 藏干
# --------------------------------------------------------------------------- #

class HiddenStemsAnalyzer:
    """藏干（人元司事）分析。"""

    key = "hiddenStems"
    label = "藏干"

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> dict[str, Any]:
        detail = {}
        for pillar in chart.ordered_pillars:
            detail[pillar.role.value] = {
                "branch": pillar.branch_name,
                "items": [
                    {
                        "stem": h.stem_name,
                        "element": ELEMENTS[STEM_ELEMENT[h.gan_zhi.stem]],
                        "tenGod": h.ten_god,
                        "level": h.level,
                        "weight": h.weight,
                    }
                    for h in pillar.hidden_stems
                ],
            }
        return detail


# --------------------------------------------------------------------------- #
# 纳音
# --------------------------------------------------------------------------- #

class NaYinAnalyzer:
    """纳音五行分析。"""

    key = "naYin"
    label = "纳音"

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> dict[str, Any]:
        return {
            p.role.value: {"ganZhi": p.name, "naYin": p.na_yin}
            for p in chart.ordered_pillars
        }


# --------------------------------------------------------------------------- #
# 十二长生
# --------------------------------------------------------------------------- #

class TwelveStagesAnalyzer:
    """十二长生分析（星运 + 自坐）。"""

    key = "twelveStages"
    label = "十二长生"

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> dict[str, Any]:
        day_master = chart.day_pillar.stem
        return {
            "dayMasterStage": {
                "stem": chart.day_master_name,
                "items": {
                    p.role.value: p.star_stage for p in chart.ordered_pillars
                },
            },
            "selfStage": {p.role.value: p.self_stage for p in chart.ordered_pillars},
            "hiddenStage": {
                p.role.value: {
                    h.stem_name: TWELVE_STAGES[twelve_stage_index(h.gan_zhi.stem, p.branch)]
                    for h in p.hidden_stems
                }
                for p in chart.ordered_pillars
            },
            "dayMasterIndex": day_master,
        }


# --------------------------------------------------------------------------- #
# 五行力量
# --------------------------------------------------------------------------- #

class ElementStrengthAnalyzer:
    """五行力量分布（含藏干加权），并给出最旺/最弱五行。"""

    key = "elementStrength"
    label = "五行力量"

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> dict[str, Any]:
        weights = chart.element_weights
        sorted_items = sorted(weights.items(), key=lambda kv: kv[1], reverse=True)
        present = [name for name, value in weights.items() if value > 0]
        missing = [name for name, value in weights.items() if value == 0]

        return {
            "rawCounts": chart.element_distribution,
            "weights": weights,
            "strongest": sorted_items[0][0] if sorted_items else None,
            "weakest": sorted_items[-1][0] if sorted_items else None,
            "present": present,
            "missing": missing,
            "dayMasterElement": chart.day_master_element,
        }
