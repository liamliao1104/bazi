"""人生维度第 2 节：我是什么样的人。

`analytical` 集把这一层拆成了两节（`elements` 讲五行力量、`ten_gods` 讲十神格局），
因为命理师核对推算时确实要分开看。但命主本人不关心"五行多少、十神怎么排"，
他关心的是"我是个什么样的人"。

于是这一节把两层**合成一个叙述**：五行给出底色（偏刚还是偏柔、偏动还是偏静），
十神给出社会角色（在意什么、习惯怎么应对），两者合起来才是性格。

三道防线（比 `ten_gods` 更严，因为这一节直接面向本人）：

    1. 严禁逐个罗列十神 —— 那是查字典。
    2. 每条性格描述都必须能回指到具体配置，追溯不到的一律不写。
    3. **不做道德评价**。"固执"是描述，"不好相处"是评判；
       报告只做前者。命理不该成为给人贴标签的工具。
"""

from __future__ import annotations

from typing import ClassVar

from ._shared_facts import CHARACTER_FACTS
from .base import BaseSection, SectionContext

__all__ = ["LifeCharacterSection"]


class LifeCharacterSection(BaseSection):
    key: ClassVar[str] = "life_character"
    label: ClassVar[str] = "我是什么样的人"
    order: ClassVar[int] = 120
    prior_sections: ClassVar[tuple[str, ...]] = ("life_blueprint",)

    goal: ClassVar[str] = (
        "从十神配置、格局与五行底色，说清性格倾向、在意的东西与处事方式，"
        "让读者读完能说出「这说的确实是我」"
    )

    fact_ids: ClassVar[tuple[str, ...]] = CHARACTER_FACTS

    required_facts: ClassVar[tuple[str, ...]] = (
        "tenGods.groups",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "**严禁把十个十神逐个列出来讲一遍。** 聚焦占比最高的两到三类，"
        "以及完全缺失的那几类，其余一笔带过。",
        "**严禁做道德评价。** 只做描述，不做评判 —— 写「偏向坚持自己的判断」，"
        "不写「固执、不好相处」。命理不该用来给人贴标签。",
        "**不得预测具体行为或事件。** 「通常表现为」「倾向于」可以，"
        "「一定会」「必然」不行。",
        "每条性格描述都必须能追溯到具体的十神组、格局或五行配置；"
        "追溯不到的性格断言一律不要写。",
        "十神首次出现时必须用一句大白话解释它代表什么，"
        "例如「七杀（一种形成压力的力量，像外部的强要求）」。",
        "若使用神煞取象，必须说明它只是参考性的传统说法，不构成独立判断依据。",
        "五行只讲**相对多寡与偏性**（「金气偏旺、水气偏弱」），"
        "不得写出任何数值、权重或百分比。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "十神", "比劫", "食伤", "财星", "官杀", "印星",
        "格局", "五行", "神煞", "藏干",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        lines: list[str] = []
        groups = ctx.bundle.get("tenGods.groups")
        value = groups.value if groups is not None and isinstance(groups.value, dict) else {}
        dominant = value.get("dominant")
        absent = value.get("absentGroups") or []
        if dominant:
            lines.append(f"主导力量：{dominant} —— 请围绕它展开性格与处事方式。")
        if absent:
            lines.append(
                f"完全缺失的力量：{'、'.join(str(g) for g in absent)}"
                "（缺失同样是重要信息：缺什么，往往就是不太依赖什么）"
            )
        pattern = ctx.bundle.get("patterns.pattern")
        if pattern is not None and isinstance(pattern.value, dict):
            transparent = "是" if pattern.value.get("transparent") else "否"
            lines.append(f"格局：{pattern.value.get('name')}（透干：{transparent}）")
        lines.append(
            "本节面向命主本人，请用「你」或平实的人称来写，"
            "**只描述、不评价**，也不要预测他会做什么。"
        )
        return "\n".join(lines)
