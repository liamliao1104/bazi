"""人生维度第 3 节：我的心力节奏。

这一节是 `analytical` 集里 `elements`（旺衰）与 `yong_shen`（喜忌）的合写，
但**换了一套语言**。

命理师说的是"身弱喜水木、忌火土金"；命主本人听不懂，也不觉得这和自己有关。
翻译过来是：**你的心力从哪儿来、容易在哪儿透支、需要什么来补**。
同一个结论，前者是术语，后者是可感知的体验 —— 这一节存在的全部理由。

合规上这是风险较高的一节：「心力」「透支」很容易被读成健康或心理判断。
因此约束里写死了 —— 它是命理语言的比喻，**不是医学结论**，
更不得引出任何用药、就医、诊断相关的说法。
"""

from __future__ import annotations

from typing import ClassVar

from .base import BaseSection, SectionContext

__all__ = ["LifeEnergySection"]


class LifeEnergySection(BaseSection):
    key: ClassVar[str] = "life_energy"
    label: ClassVar[str] = "我的心力节奏"
    order: ClassVar[int] = 130
    prior_sections: ClassVar[tuple[str, ...]] = ("life_blueprint",)

    goal: ClassVar[str] = (
        "把日主强弱与喜忌方向翻译成「心力」的说法：力量从哪来、"
        "容易在哪里消耗、什么能补回来 —— 让读者获得一个可感知的自我理解"
    )

    fact_ids: ClassVar[tuple[str, ...]] = (
        "summary.dayMaster",
        "strength.dayMaster",
        "elementStrength.distribution",
        "yongShen.favorable",
        "patterns.combinations",
    )

    required_facts: ClassVar[tuple[str, ...]] = (
        "strength.dayMaster",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "**「心力」是命理语言的比喻，不是医学结论。** 必须在正文中说明这一点，"
        "严禁涉及健康状况、心理疾病、用药、就医或任何身体判断。",
        "强弱结论要讲清是怎么来的 —— 月令、通根、生扶三条按主次讲，"
        "这是本节唯一需要展示推理链条的地方。",
        "**不得给出任何决策建议**（该做什么工作、该不该换环境、该和谁来往）。"
        "只讲倾向与方向。",
        "喜忌方向要用生活化的说法落地（如「需要补给的是…」「容易消耗的是…」），"
        "但不得具体到产品、疗法、课程或任何可购买的东西。",
        "强弱档位只讲含义（偏强/中和/偏弱各意味着什么），"
        "**不写出评分、权重或百分比** —— 那是系统的中间结果。",
        "涉及不利倾向时，必须同时给出可主动调整的视角，不得制造焦虑。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "日主", "身强", "身弱", "喜用神", "忌神", "生扶", "克泄耗", "月令", "通根",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        strength = ctx.bundle.get("strength.dayMaster")
        value = strength.value if strength is not None and isinstance(strength.value, dict) else {}
        lines: list[str] = []
        level = value.get("level")
        if level:
            lines.append(
                f"旺衰档位：{level} —— 讲清这个档位**意味着什么**"
                "（力量是自己够用，还是需要外部补充），不要讲分数。"
            )
        month_relation = value.get("monthRelation")
        if month_relation:
            lines.append(f"月令关系：「{month_relation}」（三要法里分量最重的一条）")
        root_detail = value.get("rootDetail")
        if root_detail:
            lines.append(f"通根情况：{root_detail}")

        favorable = ctx.bundle.get("yongShen.favorable")
        if favorable is not None and isinstance(favorable.value, dict):
            for key, label in (("elements", "喜用五行"), ("avoid", "忌神五行")):
                items = favorable.value.get(key)
                if items:
                    joined = "、".join(str(i) for i in items)
                    lines.append(f"{label}：{joined}")
        lines.append(
            "把上面这些翻译成「心力」的说法来讲：什么让力量变多、"
            "什么让它被消耗。**不要出现分数、权重、百分比**，"
            "也不要涉及身体状况。"
        )
        return "\n".join(lines)
