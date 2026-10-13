"""用神喜忌（扶抑为主，调候为辅）。

口径 `yong_shen.balance_first`：先按日主旺衰定扶抑方向
（身弱喜生扶、身强喜克泄耗），再结合出生月份的寒暖燥湿做调候修正。

这里有一个必须讲清楚的**内在张力**：扶抑与调候有时会打架。
比如冬天出生、水寒土冻，调候急需火；但如果日主本身已偏强，
按扶抑就该用克泄耗，火反而可能是忌神。

本模块的处理方式是**不回避冲突**：把两个方向都算出来，
在 `conflict` 字段里明确标出，并指示模型如实呈现这种张力
（「命局有暖局之需，但日主过强又不宜再加火，故实际取用更偏向木」）。

这比强行给一个"标准答案"更诚实，也更接近真实论命时师傅的思考过程。
"""

from __future__ import annotations

from typing import Any, ClassVar

from ..constants import (
    CONTROLS,
    ELEMENTS,
    GENERATES,
    SEASON_CLIMATE,
    SEASON_CLIMATE_NOTE,
    SEASON_OF_BRANCH,
    STRONG_LEVELS,
    TEN_GOD_GROUPS,
)
from ..models.evidence import Basis
from .base import InferenceContext, make_fact
from .elements import GENERATED_BY
from .strength import CONTROLLED_BY

__all__ = ["YongShenRule", "group_elements", "favorable_element_set"]


def group_elements(day_element: str) -> dict[str, str]:
    """给定日主五行，返回「十神组 -> 五行」。

    比劫同我、印星生我、食伤我生、财星我克、官杀克我。
    """
    index = ELEMENTS.index(day_element)
    return {
        "比劫": day_element,
        "印星": ELEMENTS[GENERATED_BY[index]],
        "食伤": ELEMENTS[GENERATES[index]],
        "财星": ELEMENTS[CONTROLS[index]],
        "官杀": ELEMENTS[CONTROLLED_BY[index]],
    }


class YongShenRule:
    """喜用神方向与调候。"""

    key: ClassVar[str] = "yongShen"
    label: ClassVar[str] = "喜用神"
    requires: ClassVar[tuple[str, ...]] = ("pillars", "strength")
    convention: ClassVar[str | None] = "yong_shen.balance_first"
    required_capabilities: ClassVar[tuple[str, ...]] = ()
    requires_derived: ClassVar[tuple[str, ...]] = ("strength.dayMaster", "summary.dayMaster")

    def run(self, ctx: InferenceContext) -> None:
        strength_value = ctx.value_of("strength.dayMaster")
        if not isinstance(strength_value, dict):
            ctx.skip(self, "缺少日主旺衰结论，无法取用")
            return

        level = str(strength_value.get("level") or "")
        day_element = ctx.view.day_master_element
        if day_element not in ELEMENTS:
            ctx.skip(self, "日主五行不可识别")
            return

        mapping = group_elements(day_element)

        # 显式声明类型：三个分支的取值个数不同（2 元 / 3 元），
        # 不声明的话 mypy 会按第一个分支推断成定长元组，后两个分支就报类型错。
        favorable_groups: tuple[str, ...]
        direction: str
        reason: str

        if level in STRONG_LEVELS:
            favorable_groups = ("官杀", "财星", "食伤")
            direction = "克泄耗"
            reason = f"日主{level}（{day_element}），宜用官杀克制、财星耗身、食伤泄秀"
        elif level in ("偏弱", "身弱"):
            favorable_groups = ("比劫", "印星")
            direction = "生扶"
            reason = f"日主{level}（{day_element}），宜用印星生身、比劫帮身"
        else:
            favorable_groups = ("印星", "比劫")
            direction = "中和偏补"
            reason = f"日主{level}（{day_element}），力量接近平衡，取用以调候与流通为主"

        unfavorable_groups = tuple(g for g in TEN_GOD_GROUPS if g not in favorable_groups)

        favorable = [
            {"group": group, "element": mapping[group]} for group in favorable_groups
        ]
        unfavorable = [
            {"group": group, "element": mapping[group]} for group in unfavorable_groups
        ]
        favorable_elements = [item["element"] for item in favorable]
        unfavorable_elements = [item["element"] for item in unfavorable]

        # ---------------- 调候 ----------------
        month_branch = ctx.view.month_pillar.branch
        season = SEASON_OF_BRANCH.get(month_branch, "")
        climate_main = climate_aux = None
        if season:
            climate_main, climate_aux = SEASON_CLIMATE[season]

        conflict = bool(climate_main and climate_main in unfavorable_elements)

        climate_note = SEASON_CLIMATE_NOTE.get(season, "")
        if conflict:
            adjustment = (
                f"调候所需为{climate_main}，但它落在忌神方向 —— "
                "此时不宜直接补调候，更宜取木一类「通关」之物，既疏泄又不助旺"
            )
        elif climate_main:
            adjustment = f"调候所需为{climate_main}，与扶抑方向不冲突，可一并取用"
        else:
            adjustment = "月份信息不足，本版不做调候修正"

        basis = [
            Basis(
                type="扶抑",
                holds=True,
                detail=reason,
                source="rule:yong_shen.balance_first",
                convention=self.convention,
            ),
            Basis(
                type="调候",
                holds=bool(climate_main),
                detail=(
                    f"生于{month_branch}月（{season}）：{climate_note}"
                    f"调候方向为{climate_main}（辅{climate_aux}）"
                    if season
                    else "月份信息不足，调候方向不可判定"
                ),
                source="rule:yong_shen.season_climate",
                convention="yong_shen.season_climate_simplified",
            ),
            Basis(
                type="扶抑与调候的一致性",
                holds=not conflict,
                detail=adjustment,
                source="rule:yong_shen.consistency",
                convention=self.convention,
            ),
        ]

        ctx.put(
            make_fact(
                "yongShen.favorable",
                "喜用神方向",
                {
                    "direction": direction,
                    "strengthLevel": level,
                    "favorableGroups": [item["group"] for item in favorable],
                    "favorable": favorable,
                    "favorableElements": favorable_elements,
                    "unfavorable": unfavorable,
                    "unfavorableElements": unfavorable_elements,
                    "climate": {
                        "season": season,
                        "monthBranch": month_branch,
                        "main": climate_main,
                        "aux": climate_aux,
                        "note": climate_note,
                    },
                    "conflict": conflict,
                    "adjustment": adjustment,
                },
                source="yong_shen.balance_first",
                basis=basis,
                convention=self.convention,
            )
        )


def favorable_element_set(ctx: InferenceContext) -> frozenset[str]:
    """便捷读取：喜用五行集合。供其它规则（如大运简评）复用。"""
    value: Any = ctx.value_of("yongShen.favorable")
    if isinstance(value, dict):
        items = value.get("favorableElements")
        if isinstance(items, (list, tuple)):
            return frozenset(str(i) for i in items)
    return frozenset()
