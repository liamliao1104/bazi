"""五行力量分析。

排盘结果通常已经给出了「五行力量（含藏干加权）」与「五行计数」。
本规则**优先引用**它，只有在两者都缺失时才退化，并且把退化这件事
明确记成一条 `holds=False` 的依据 —— 报告读者有权知道这个数字
是怎么来的、有没有打折。
"""

from __future__ import annotations

from typing import ClassVar

from ..constants import ELEMENTS, GENERATES
from ..models.evidence import Basis
from .base import InferenceContext, make_fact

__all__ = ["ElementStrengthRule"]


# 五行相生的逆映射：谁生我
GENERATED_BY: dict[int, int] = {target: source for source, target in GENERATES.items()}


class ElementStrengthRule:
    """五行力量的分布与同异党对比。"""

    key: ClassVar[str] = "elementStrength"
    label: ClassVar[str] = "五行力量"
    requires: ClassVar[tuple[str, ...]] = ("pillars",)
    convention: ClassVar[str | None] = None
    required_capabilities: ClassVar[tuple[str, ...]] = ()
    requires_derived: ClassVar[tuple[str, ...]] = ()

    def run(self, ctx: InferenceContext) -> None:
        view = ctx.view
        weights = dict(view.element_weights)
        counts = dict(view.element_counts)

        basis: list[Basis] = []

        if not weights and counts:
            # 退化路径：没有加权力量，用干支计数近似。
            # 这一条必须显式记下来，否则读者会以为看到的是加权结果。
            weights = {name: float(counts.get(name, 0)) for name in ELEMENTS}
            basis.append(
                Basis(
                    type="五行权重",
                    holds=False,
                    detail=(
                        "排盘结果未提供含藏干权重的五行力量，本节改用天干地支计数近似，"
                        "精度低于标准口径"
                    ),
                    source="chart.summary.elementWeights",
                )
            )

        if not weights:
            ctx.skip(self, "排盘结果既无五行权重也无五行计数")
            return

        total = sum(weights.values()) or 1.0
        normalized = {name: round(value / total * 100.0, 1) for name, value in weights.items()}
        ordered = sorted(normalized.items(), key=lambda kv: (-kv[1], ELEMENTS.index(kv[0])))
        strongest, strongest_value = ordered[0]
        weakest, weakest_value = ordered[-1]
        absent = tuple(name for name in ELEMENTS if normalized.get(name, 0.0) <= 0.0)

        basis.append(
            Basis(
                type="五行分布",
                holds=True,
                detail=(
                    f"最旺为{strongest}（{strongest_value}%），最弱为{weakest}（{weakest_value}%）"
                    + (f"，命局不见{'、'.join(absent)}" if absent else "，五行俱全")
                ),
                source="chart.summary.elementWeights",
            )
        )

        # 同党（日主五行 + 生我之五行）与异党（其余三者）的对比。
        # 这是传统命理看"日主得不得力"最直观的一步。
        day_element = view.day_master_element
        same_party = _same_party_elements(day_element)
        same_total = round(sum(normalized.get(name, 0.0) for name in same_party), 1)
        other_total = round(100.0 - same_total, 1)

        basis.append(
            Basis(
                type="同异党对比",
                holds=True,
                detail=(
                    f"生助日主的一边（{'、'.join(same_party)}）合计 {same_total}%，"
                    f"克泄耗的一边合计 {other_total}%"
                ),
                source="rule:elementStrength.same_party",
                weight=same_total,
            )
        )

        ctx.put(
            make_fact(
                "elementStrength.distribution",
                "五行力量分布",
                {
                    "weights": normalized,
                    "rawCounts": counts,
                    "strongest": strongest,
                    "weakest": weakest,
                    "absent": list(absent),
                    "dayMasterElement": day_element,
                    "samePartyElements": list(same_party),
                    "samePartyTotal": same_total,
                    "otherPartyTotal": other_total,
                    "weightIsExact": bool(view.element_weights),
                },
                source="elementStrength",
                basis=basis,
            )
        )


def _same_party_elements(day_element: str) -> tuple[str, ...]:
    """生助日主的两类五行：同类（比劫）与生我者（印星）。"""
    try:
        index = ELEMENTS.index(day_element)
    except ValueError:
        return (day_element,)
    return tuple(
        sorted({day_element, ELEMENTS[GENERATED_BY[index]]}, key=lambda name: ELEMENTS.index(name))
    )


def describe_weights(weights: dict[str, float]) -> str:
    """把五行权重渲染成一行文本，供多处复用。"""
    return " / ".join(f"{name} {weights.get(name, 0.0):g}%" for name in ELEMENTS)
