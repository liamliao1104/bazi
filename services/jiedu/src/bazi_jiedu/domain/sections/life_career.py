"""人生维度第 4 节：事业与才华（**概览级**，ADR-19c）。

这一节的诚实说明必须写在最前面：

**现有分析器没有直接支撑「事业往哪走」的推导规则。** 用神只给喜忌方向，
十神只给力量分布 —— 从这两样推不出"适合做什么行业"，硬推就是套话。
而套话比标注「未展开」更糟：它看起来像结论，读者会当真。

因此本节的定位是**概览**：只讲"什么场合容易发挥、什么场合容易消耗"
这种从十神结构能直接读出的倾向，并在正文里如实说明这一点。
未来补齐 `InferenceRule`（食伤生财、官印相生、财官得地这类格局组合的
事业含义）之后，再把这一节升级为完整章节 —— 那时改动的是这一节，
不会牵动其它章节。

合规上是本模块风险最高的一节：事业话题天然引诱模型给出职业建议、
行业推荐、收入预测。约束里逐条封死。
"""

from __future__ import annotations

from typing import ClassVar

from ._shared_facts import CAREER_FACTS
from .base import BaseSection, SectionContext

__all__ = ["LifeCareerSection"]


class LifeCareerSection(BaseSection):
    key: ClassVar[str] = "life_career"
    label: ClassVar[str] = "事业与才华"
    order: ClassVar[int] = 140
    prior_sections: ClassVar[tuple[str, ...]] = ("life_character", "life_energy")

    goal: ClassVar[str] = (
        "从十神结构读出才华的表现方式与做事风格的倾向 —— "
        "只讲「什么场合容易发挥、什么场合容易消耗」，"
        "并明确说明本节为概览、不展开具体选择"
    )

    fact_ids: ClassVar[tuple[str, ...]] = CAREER_FACTS

    required_facts: ClassVar[tuple[str, ...]] = (
        "tenGods.groups",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "**本节为概览。必须在正文中如实说明：本节只讲倾向，不展开具体选择。** "
        "不得让读者以为这是一份职业规划建议。",
        "**严禁推荐具体行业、职业、岗位、公司、城市或投资标的。** "
        "「适合需要表达与创造的场合」可以，「适合做设计或自媒体」不行。",
        "**严禁预测收入、升职、创业成败或任何具体职业事件。** "
        "「事业运会在某年转好」这类说法一律不得出现。",
        "**严禁给出任何决策建议**（该不该跳槽、该不该创业、该学什么技能）。",
        "才华的部分要落在**表现方式**上：是偏向表达输出，还是偏向积累深耕；"
        "是习惯先想清楚再动手，还是边做边调整。这些能从十神结构直接读出。",
        "不得出现字段名、评分、权重或百分比。",
        "涉及不利倾向时必须同时给出可主动调整的视角。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "官杀", "食伤", "财星", "印星", "比劫", "喜用神", "格局",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        lines: list[str] = [
            "**本节为概览级。** 现有事实只能支撑「倾向」层面的描述，"
            "不足以判断具体职业方向。请在正文中如实说明这一点"
            "（例如「本节只讲倾向，具体选择需要更多信息」），"
            "**不要用泛泛而谈的话把它填满**。",
        ]
        groups = ctx.bundle.get("tenGods.groups")
        value = groups.value if groups is not None and isinstance(groups.value, dict) else {}
        dominant = value.get("dominant")
        if dominant:
            lines.append(
                f"主导力量：{dominant} —— 请从它读出「才华怎么表现、"
                "在什么场合容易发挥」的倾向。"
            )
        absent = value.get("absentGroups") or []
        if absent:
            lines.append(
                f"缺失的力量：{'、'.join(str(g) for g in absent)}"
                "（缺失常意味着不依赖这种方式做事）"
            )
        favorable = ctx.bundle.get("yongShen.favorable")
        if favorable is not None and isinstance(favorable.value, dict):
            items = favorable.value.get("elements")
            if items:
                joined = "、".join(str(i) for i in items)
                lines.append(f"喜用五行：{joined}（可作为「什么场合容易发挥」的方向线索）")
        lines.append(
            "再说一次：**不要推荐行业、职业或具体做法**，"
            "也不要预测任何职业上的结果。"
        )
        return "\n".join(lines)
