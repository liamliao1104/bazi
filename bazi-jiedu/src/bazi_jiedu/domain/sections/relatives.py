"""第 5 节：六亲宫位。

四柱各有宫位：年柱祖上、月柱父母、日柱夫妻、时柱子女。
再叠上十神取象（男命正财为妻、女命正官为夫、印星为母…），
就能说清"某位亲属在命局中的位置"。

但这一节也是**最容易越界的一节**：只要模型开始写"你母亲性格强势、
与你关系不睦"，就已经从"结构描述"滑到了"对具体的人下判断"。

因此本节的约束写得最死：只描述宫位与十神的结构关系，
不对具体亲属做任何人格评判、关系断言或事件预测。
"""

from __future__ import annotations

from typing import ClassVar

from .base import BaseSection, SectionContext

__all__ = ["RelativesSection"]


class RelativesSection(BaseSection):
    key: ClassVar[str] = "relatives"
    label: ClassVar[str] = "六亲宫位"
    order: ClassVar[int] = 50
    # 六亲取象建立在十神之上，先有十神的概念铺垫才好讲
    prior_sections: ClassVar[tuple[str, ...]] = ("ten_gods",)

    goal: ClassVar[str] = (
        "从四柱宫位与十神关系，说明父母、配偶、子女等关系层面的倾向性特征"
    )

    fact_ids: ClassVar[tuple[str, ...]] = (
        "summary.dayMaster",
        "palace.positions",
        "palace.relatives",
        "tenGods.stems",
        "tenGods.hidden",
        "relations.branches",
    )

    required_facts: ClassVar[tuple[str, ...]] = (
        "palace.positions",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "**严禁对任何具体亲属做人格评判、关系好坏断言或事件预测。**"
        "例如不得出现「你母亲性格强势」「与配偶关系不睦」「子女缘薄」这类表述。",
        "只描述结构关系：某个十神落在哪一柱、这一柱是什么宫位、"
        "该宫位的五行与十神处于什么状态。",
        "必须说明宫位所主为**倾向性特征**，实际状况受后天环境、"
        "个人选择与时代背景影响甚大。",
        "必须说明取象口径（男命以正财为妻、女命以正官为夫等）是通行取法，"
        "不同流派在父母、子女的具体分工上存在差异。",
        "若某类亲属对应的十神在命局中不存在，可以提及「命局不见此类力量」，"
        "但不得据此推断关系缺失或淡薄。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "宫位", "祖上宫", "父母宫", "夫妻宫", "子女宫", "六亲", "提纲",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        fact = ctx.bundle.get("palace.relatives")
        if fact is None or not isinstance(fact.value, dict):
            return "本节缺少六亲取象事实，只讲宫位结构即可。"
        items = fact.value.get("items") or []
        lines = [f"命主性别：{fact.value.get('genderLabel')}（取象按此性别）"]
        for item in items:
            if isinstance(item, dict):
                lines.append(
                    f"{item.get('tenGod')} → {item.get('relative')}"
                    f"（出现于 {'、'.join(str(p) for p in item.get('positions') or [])}）"
                )
        lines.append(
            "再次强调：以上仅为宫位与十神的结构对应，"
            "不得据此对具体亲属做人格评判或关系断言。"
        )
        return "\n".join(lines)
