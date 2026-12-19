"""人生维度第 6 节：人生各阶段。

与 `analytical` 集的 `luck_overview` 同源，但把"大运怎么排"换成了
"人生节奏怎么走"。

这一节的合规风险集中在**择时**上：只要模型开始写"某年适合做什么"，
就从"描述节奏"滑进了"给决策建议"。命理类产品最常被投诉的也正是这类内容
（用户据此做了重大决定）。因此约束里把"预测年份事件、断言吉凶、
给出择时建议"三件事逐条封死。

另一条容易忽略的：**不要让读者把大运当成宿命**。这一节的语气必须是
"这段时间的倾向是…"，而不是"你注定在这段时间…"。十步大运只做节奏描述，
不逐年展开 —— 那是 `luck_overview` 就定下的边界，这里沿用。
"""

from __future__ import annotations

from typing import ClassVar

from ._shared_facts import STAGES_FACTS
from .base import BaseSection, SectionContext

__all__ = ["LifeStagesSection"]


class LifeStagesSection(BaseSection):
    key: ClassVar[str] = "life_stages"
    label: ClassVar[str] = "人生各阶段"
    order: ClassVar[int] = 160
    prior_sections: ClassVar[tuple[str, ...]] = ("life_energy",)

    goal: ClassVar[str] = (
        "从起运时间与大运顺逆，说清人生各阶段的心力与节奏倾向 —— "
        "只做节奏性的概览描述，不逐年展开、不预测事件、不给择时建议"
    )

    fact_ids: ClassVar[tuple[str, ...]] = STAGES_FACTS

    required_facts: ClassVar[tuple[str, ...]] = ()

    constraints: ClassVar[tuple[str, ...]] = (
        "**严禁预测具体年份发生的事件**，严禁断言吉凶好坏，"
        "严禁给出择时建议（何时适合结婚、跳槽、投资、搬迁）。",
        "**不得把大运写成宿命。** 用「这段时间的倾向是…」"
        "而不是「你注定在这段时间…」。",
        "只做**节奏性概览**：说清早中晚各阶段的心力倾向（是蓄力期还是发力期、"
        "是顺水还是逆水），不逐年、不逐条罗列十步大运。",
        "涉及不利阶段时，必须同时说明它是**可主动调整的**，"
        "并给出建设性视角，不得制造焦虑。",
        "起运时间可以讲（那是排盘依据），但要说清「实际日折算命理年」这个口径，"
        "避免读者把它误当成精确的人生时刻表。",
        "不得出现字段名、评分、权重或百分比。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "大运", "流年", "起运", "顺排", "逆排", "喜用神", "忌神",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        lines: list[str] = []
        start = ctx.bundle.get("luck.start")
        if start is not None and isinstance(start.value, dict):
            # 注意是 start.value.get(...)：`start` 是 Fact 对象，不是 dict。
            # 直接对 Fact 调 .get 会抛 AttributeError，而它会被上层兜成
            # "未预期的生成错误"、整节 unavailable —— 表现是这一节莫名其妙消失。
            direction = start.value.get("direction")
            age = start.value.get("startAge")
            if direction:
                lines.append(f"大运方向：{direction}")
            if age is not None:
                lines.append(f"起运年龄：{age} 岁（按实际日折算，不是精确时刻表）")

        favorable = ctx.bundle.get("yongShen.favorable")
        if favorable is not None and isinstance(favorable.value, dict):
            items = favorable.value.get("elements")
            if items:
                lines.append(
                    f"喜用五行：{'、'.join(str(i) for i in items)}"
                    "（用来判断某步大运是「顺水」还是「逆水」）"
                )
        lines.append(
            "请只做节奏性的概览：人生早、中、晚各阶段的倾向是什么，"
            "是蓄力还是发力。**不要逐年展开，不要预测任何具体事件，"
            "不要给择时建议，也不要把某些阶段说成「注定」。**"
        )
        return "\n".join(lines)
