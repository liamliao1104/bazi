"""趣味解读第 1 节：性格底色。

与 `life_character` 同源（同一份事实清单，见 `_shared_facts.py`），
差别在**说法**：这一节假设读者只是随手看看，所以句子短、比方多、
不铺垫术语定义 —— 但判断标准和 `life_character` 完全一样，
每条性格描述都必须能回指到具体的十神、格局或五行配置。

趣味集最大的失败模式不是"讲错"，而是"讲空"：读者看到一段
「你是个温柔又坚定的人」，觉得"挺准"，其实那句话对谁都成立。
所以约束的第一条就是冲着它去的 —— **轻松的是说法，不是判断**。
"""

from __future__ import annotations

from typing import ClassVar

from ._shared_facts import CHARACTER_FACTS
from .base import BaseSection, SectionContext

__all__ = ["FunPersonaSection"]


class FunPersonaSection(BaseSection):
    key: ClassVar[str] = "fun_persona"
    label: ClassVar[str] = "性格底色"
    order: ClassVar[int] = 210
    prior_sections: ClassVar[tuple[str, ...]] = ()

    goal: ClassVar[str] = (
        "用轻松的口吻说清「你大致是个什么样的人」—— 从日主五行、十神结构"
        "与格局读出性格倾向，每一条都要落回具体配置，不能只给形容词"
    )

    fact_ids: ClassVar[tuple[str, ...]] = CHARACTER_FACTS

    required_facts: ClassVar[tuple[str, ...]] = (
        "tenGods.groups",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "**「趣味」指的是说法，不是判断。** 每条性格描述都必须能回指到"
        "具体的十神组、格局或五行配置；只给形容词（「你是个温柔的人」）"
        "而不说凭什么，一律不要写。",
        "**严禁星座运势式的空话。** 不得出现「最近」「这段时间」「今年」"
        "与「会遇到 / 会得到 / 会发生」这类**时段＋事件**的组合 —— "
        "那是运势文案，不是命理推导，换一个人照样成立。",
        "**严禁给出任何行动指令**（「要抓住机会」「别再犹豫」「多和人沟通」）。"
        "报告只讲你是什么样的人，不指挥你怎么做。",
        "**严禁做道德评价。** 写「偏向坚持自己的判断」，不写「固执、不好相处」；"
        "写「不太主动张罗」，不写「不合群」。命理不该用来给人贴标签。",
        "**严禁把十个十神逐个列一遍。** 聚焦占比最高的两三类，其余一笔带过。",
        "不得预测具体行为或事件，也不得使用「注定」「一定会」这类表述。",
        "不得出现字段名、评分、权重或百分比。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "十神", "比劫", "食伤", "财星", "官杀", "印星", "格局", "五行", "日主",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        lines: list[str] = []
        groups = ctx.bundle.get("tenGods.groups")
        value = groups.value if groups is not None and isinstance(groups.value, dict) else {}
        dominant = value.get("dominant")
        if dominant:
            lines.append(f"主导力量：{dominant} —— 请围绕它展开性格与处事方式。")
        absent = value.get("absentGroups") or []
        if absent:
            lines.append(
                f"完全缺失的力量：{'、'.join(str(g) for g in absent)}"
                "（缺什么，往往就是不太依赖什么 —— 这也是一条性格线索）"
            )
        pattern = ctx.bundle.get("patterns.pattern")
        if pattern is not None and isinstance(pattern.value, dict):
            lines.append(f"格局：{pattern.value.get('name')}")
        lines.append(
            "请用轻松、口语化的说法，可以用生活里的比方 —— "
            "但**每个比方后面都要紧跟它的命理根据**，"
            "不要出现只有比方、没有根据的句子。"
        )
        return "\n".join(lines)
