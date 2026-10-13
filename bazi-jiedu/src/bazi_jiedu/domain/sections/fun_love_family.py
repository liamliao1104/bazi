"""趣味解读第 3 节：感情与家庭。

与 `life_relations` 同源（同一份事实清单），差别在说法。

这一节是趣味集里**最容易越界**的一节，而且比 `life_relations` 更危险：
`life_relations` 的读者至少是奔着"看命理分析"来的，而趣味集的读者
是随手翻翻 —— 同样一句"你在亲密关系里习惯先退一步"，后者更容易
把它当成对自己的定论，甚至转述给家人听。

所以约束里有两条是硬性的：**不得对任何具体亲属做人格评判或关系断言**，
**必须反复声明这是倾向而非定论**。这两条与 `life_relations` 一字不差，
因为底线不该因为语气变轻松而放松。
"""

from __future__ import annotations

from typing import ClassVar

from ._shared_facts import RELATIONS_FACTS
from .base import BaseSection, SectionContext

__all__ = ["FunLoveFamilySection"]


class FunLoveFamilySection(BaseSection):
    key: ClassVar[str] = "fun_love_family"
    label: ClassVar[str] = "感情与家庭"
    order: ClassVar[int] = 230
    prior_sections: ClassVar[tuple[str, ...]] = ("fun_persona",)

    goal: ClassVar[str] = (
        "用轻松的口吻讲清读者在亲密关系与家人互动中的倾向 —— "
        "让读者理解自己的相处模式，而不是获得一个关于家人的定论"
    )

    fact_ids: ClassVar[tuple[str, ...]] = RELATIONS_FACTS

    required_facts: ClassVar[tuple[str, ...]] = (
        "palace.positions",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "**严禁对任何具体亲属做人格评判、关系好坏断言或事件预测。** "
        "「你的母亲性格强势」「与配偶关系不睦」「子女缘薄」这类表述一律不得出现。",
        "**必须反复声明这是倾向而非定论**，并在收尾明确指出："
        "实际状况受后天环境、个人选择与时代背景影响甚大。",
        "把结构信息**翻译成读者能感知的语言**，不要直接抛术语。"
        "写「你在亲密关系里习惯先退一步」，而不是「七杀落在夫妻宫」。",
        "**严禁星座运势式的空话。** 不得出现「最近」「这段时间」"
        "与「会遇到 / 会得到 / 会发生」这类**时段＋事件**的组合，"
        "也不得写「注意别错过身边人」这类看似贴心、其实无依据的话。",
        "不得预测感情事件（何时恋爱、何时结婚、是否会离异），"
        "也不得给出关系处理上的决策建议。",
        "若某类亲属对应的十神在命局中不存在，可以提及「命局不见此类力量」，"
        "但不得据此推断关系缺失或淡薄。",
        "不得出现字段名、评分、权重或百分比。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "宫位", "夫妻宫", "父母宫", "子女宫", "六亲", "正官", "财星", "印星",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        fact = ctx.bundle.get("palace.relatives")
        lines: list[str] = []
        if fact is None or not isinstance(fact.value, dict):
            lines.append("本节缺少六亲取象事实，只讲宫位结构即可。")
        else:
            lines.append(f"命主性别：{fact.value.get('genderLabel')}（取象按此性别）")
            for item in fact.value.get("items") or []:
                if isinstance(item, dict):
                    lines.append(
                        f"{item.get('tenGod')} → {item.get('relative')}"
                        f"（出现于 {'、'.join(str(p) for p in item.get('positions') or [])}）"
                    )
        lines.append(
            "以上只是宫位与十神的结构对应。请把它翻译成**相处模式**的说法，"
            "例如「你在亲密关系里更容易先退一步」，"
            "而不是直接说「七杀在夫妻宫」。"
        )
        lines.append(
            "再加一条：**不得对任何具体亲属做人格评判、关系断言或事件预测**，"
            "也不要用运势式的口吻去写感情。"
        )
        return "\n".join(lines)
