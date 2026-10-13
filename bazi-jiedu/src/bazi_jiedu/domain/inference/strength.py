"""日主旺衰判定 —— 三要法。

这是全篇**推理示范章节**（`elements` 节）的核心素材，也是本项目
最想讲清楚的一件事：**旺衰不是拍脑袋，是三条可核对的依据合起来算的。**

口径（`strength.three_essentials`）：

    得令（权重 45）—— 月令对日主的五行关系，按旺相休囚死折算
    得地（权重 30）—— 地支藏干中有多少同类之根、多少生我之助
    得势（权重 25）—— 天干中有多少同类或生我者

三者合参的直觉是：只占月令而无根无助，仍论身弱 —— 这符合传统
论命的通行判断（"得令不若得地，得地不若得势"之说反过来说明
三者必须合看）。

每条依据都带 `holds` 与 `weight`，报告里可以逐条摆给读者看，
读者自己就能复核这个结论是怎么来的。
"""

from __future__ import annotations

from typing import Any, ClassVar

from ..constants import (
    CONTROLS,
    ELEMENTS,
    GENERATES,
    MONTH_COMMAND_RATIO,
    STRENGTH_LEVELS,
    STRENGTH_WEIGHTS,
    SUPPORTING_GROUPS,
    TEN_GOD_GROUP_OF,
)
from ..models.chart_view import PillarView
from ..models.evidence import Basis
from .base import InferenceContext, make_fact
from .elements import GENERATED_BY

__all__ = ["StrengthRule", "CONTROLLED_BY", "classify_strength"]

# 五行相克的逆映射：谁克我
CONTROLLED_BY: dict[int, int] = {target: source for source, target in CONTROLS.items()}

_ROOT_FULL_CREDIT = 1.0     # 同类之根：全额计入
_ROOT_HALF_CREDIT = 0.5     # 生我之助：半额计入
_ROOT_NORMALIZER = 100.0    # 一支本气的基准权重


def classify_strength(score: float) -> str:
    """把 0—100 的得分映射为强弱分级。"""
    for threshold, level in STRENGTH_LEVELS:
        if score >= threshold:
            return level
    return STRENGTH_LEVELS[-1][1]


def _month_command(month_element: str, day_element: str) -> tuple[str, float, str]:
    """月令对日主的五行关系 → (名称, 系数, 说明)。

    判据是「以当令者为我」的经典关系：
        我者旺、我生者相、生我者休、克我者囚、我克者死
    """
    try:
        month_index = ELEMENTS.index(month_element)
        day_index = ELEMENTS.index(day_element)
    except ValueError:
        return "死", MONTH_COMMAND_RATIO["死"], "五行数据不完整，按最不利情形处理"

    if day_index == month_index:
        relation = "旺"
        note = f"{month_element}月与日主同气，日主当令而旺"
    elif day_index == GENERATES[month_index]:
        relation = "相"
        note = f"{month_element}生{day_element}，日主得月令之生，为相"
    elif GENERATES[day_index] == month_index:
        relation = "休"
        note = f"日主{day_element}生{month_element}，泄气于月令，为休"
    elif CONTROLS[day_index] == month_index:
        relation = "囚"
        note = f"日主{day_element}克{month_element}，费力于月令，为囚"
    elif CONTROLS[month_index] == day_index:
        relation = "死"
        note = f"{month_element}克日主{day_element}，受制于月令，为死"
    else:  # pragma: no cover - 五行关系只有五种，兜底不可达
        relation = "死"
        note = "无法判定月令与日主的关系"

    return relation, MONTH_COMMAND_RATIO[relation], note


def _rooting(
    pillars: tuple[PillarView, ...], day_element: str
) -> tuple[float, list[str], bool]:
    """得地：统计地支中的同类之根与生我之助。

    返回 (计入权重, 依据说明列表, 是否使用了降级估算)。
    """
    credited = 0.0
    notes: list[str] = []
    degraded = False

    helper_element = ELEMENTS[GENERATED_BY[ELEMENTS.index(day_element)]] if day_element in ELEMENTS else None

    for pillar in pillars:
        if pillar.hidden_stems:
            for hidden in pillar.hidden_stems:
                if hidden.element == day_element:
                    credit = (hidden.weight or 0.0) * _ROOT_FULL_CREDIT
                    credited += credit
                    notes.append(
                        f"{pillar.label}{pillar.branch}中{hidden.stem}"
                        f"（{hidden.level or '藏干'}）为日主同类之根"
                    )
                elif helper_element and hidden.element == helper_element:
                    credited += (hidden.weight or 0.0) * _ROOT_HALF_CREDIT
                    notes.append(
                        f"{pillar.label}{pillar.branch}中{hidden.stem}生助日主（按半数计入）"
                    )
        else:
            # 无藏干数据时按地支本气估算，并标记降级
            degraded = True
            branch_element = pillar.branch_element
            if branch_element == day_element:
                credited += _ROOT_NORMALIZER
                notes.append(f"{pillar.label}{pillar.branch}本气与日主同类（按本气估算）")
            elif helper_element and branch_element == helper_element:
                credited += _ROOT_NORMALIZER * _ROOT_HALF_CREDIT
                notes.append(f"{pillar.label}{pillar.branch}本气生助日主（按本气估算）")

    return credited, notes, degraded


def _allies(pillars: tuple[PillarView, ...], day_element: str) -> tuple[list[str], bool]:
    """得势：天干中的同类（比劫）与生我者（印星）。

    优先用排盘结果给出的十神；缺失时退化为五行比较，
    这样即便上游没给十神，得势这一维仍然可用。
    """
    allies: list[str] = []
    degraded = False

    for pillar in pillars:
        if pillar.is_day:
            continue
        group = TEN_GOD_GROUP_OF.get(pillar.ten_god or "")
        if group is None:
            degraded = True
            element = pillar.stem_element
            if element == day_element:
                allies.append(f"{pillar.label}天干{pillar.stem}与日主同类")
            elif element and element == ELEMENTS[GENERATED_BY[ELEMENTS.index(day_element)]]:
                allies.append(f"{pillar.label}天干{pillar.stem}生助日主")
        elif group in SUPPORTING_GROUPS:
            allies.append(f"{pillar.label}天干{pillar.stem}为{pillar.ten_god}（{group}），生扶日主")

    return allies, degraded


class StrengthRule:
    """日主旺衰（三要法）。"""

    key: ClassVar[str] = "strength"
    label: ClassVar[str] = "日主旺衰"
    requires: ClassVar[tuple[str, ...]] = ("pillars", "elementStrength")
    convention: ClassVar[str | None] = "strength.three_essentials"
    required_capabilities: ClassVar[tuple[str, ...]] = ()
    requires_derived: ClassVar[tuple[str, ...]] = ("pillars.day", "pillars.month", "summary.dayMaster")

    def run(self, ctx: InferenceContext) -> None:
        view = ctx.view
        pillars = view.ordered_pillars
        day_element = view.day_master_element

        if not day_element:
            ctx.skip(self, "排盘结果未提供日主五行")
            return

        # ---------------- 得令 ----------------
        month_element = view.month_branch_element or ""
        relation, ratio, month_note = _month_command(month_element, day_element)
        month_score = ratio * STRENGTH_WEIGHTS["month"]

        month_basis = Basis(
            type="得令",
            holds=ratio >= MONTH_COMMAND_RATIO["相"],
            detail=f"{month_note}（月令{relation}，折算系数 {ratio:g}）",
            source="rule:strength.month_command",
            weight=month_score,
            convention=self.convention,
        )

        # ---------------- 得地 ----------------
        root_credit, root_notes, root_degraded = _rooting(pillars, day_element)
        root_ratio = min(1.0, root_credit / _ROOT_NORMALIZER)
        root_score = root_ratio * STRENGTH_WEIGHTS["rooting"]

        root_detail = (
            "；".join(root_notes)
            if root_notes
            else "四柱地支藏干中未见同类（比劫）之根，亦无生我（印星）之助"
        )
        if root_degraded:
            root_detail += "（排盘结果未提供藏干，此处按地支本气估算）"

        root_basis = Basis(
            type="得地",
            holds=root_credit > 0,
            detail=f"{root_detail}（折算系数 {root_ratio:.2f}）",
            source="rule:strength.rooting",
            weight=root_score,
            convention=self.convention,
        )

        # ---------------- 得势 ----------------
        allies, allies_degraded = _allies(pillars, day_element)
        ally_ratio = min(1.0, len(allies) / 3.0)
        ally_score = ally_ratio * STRENGTH_WEIGHTS["allies"]

        ally_detail = (
            "；".join(allies)
            if allies
            else "年、月、时三柱天干中无同类比劫相帮，亦无印星生扶"
        )
        if allies_degraded:
            ally_detail += "（十神缺失，此处按五行同类判定）"

        ally_basis = Basis(
            type="得势",
            holds=bool(allies),
            detail=f"{ally_detail}（折算系数 {ally_ratio:.2f}）",
            source="rule:strength.allies",
            weight=ally_score,
            convention=self.convention,
        )

        # ---------------- 合参 ----------------
        score = round(month_score + root_score + ally_score, 1)
        level = classify_strength(score)

        ctx.put(
            make_fact(
                "strength.dayMaster",
                "日主旺衰",
                {
                    "level": level,
                    "score": score,
                    "dayMaster": view.day_master,
                    "dayMasterElement": day_element,
                    "monthRelation": relation,
                    "contributions": {
                        "得令": round(month_score, 1),
                        "得地": round(root_score, 1),
                        "得势": round(ally_score, 1),
                    },
                    "maxContributions": dict(STRENGTH_WEIGHTS),
                    "rootDetail": root_notes,
                    "allies": allies,
                },
                source="strength.three_essentials",
                basis=[month_basis, root_basis, ally_basis],
                convention=self.convention,
            )
        )


def strength_level(ctx: InferenceContext) -> str | None:
    """便捷读取：从上下文取日主强弱分级。供用神等规则使用。"""
    value: Any = ctx.value_of("strength.dayMaster")
    if isinstance(value, dict):
        level = value.get("level")
        return str(level) if level else None
    return None
