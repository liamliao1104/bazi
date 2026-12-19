"""人生维度第 5 节：感情与家人。

与 `analytical` 集里的 `relatives` 同源（都建立在四柱宫位与六亲取象上），
差别在叙述的落点：`relatives` 讲"某个十神落在哪一柱、那一柱是什么宫位"，
是结构描述；这一节讲"你在亲密关系里是什么状态"，是本人的体验。

但**这一节也是所有章节集里最容易越界的一节**。原因很直接：
`relatives` 的读者是命理师，他知道"夫妻宫坐七杀"只是在描述一个结构；
而这一节的读者是命主本人，同样一句话他会读成"我的婚姻有问题"。

因此约束写得比 `relatives` 更死 —— 尤其要求**反复声明这是倾向而非定论**，
并且要求把"落在哪个宫位"这类结构信息翻译成读者能感知的语言，
而不是直接抛出"七杀在夫妻宫"这种让人误解的术语。
"""

from __future__ import annotations

from typing import ClassVar

from ._shared_facts import RELATIONS_FACTS
from .base import BaseSection, SectionContext

__all__ = ["LifeRelationsSection"]


class LifeRelationsSection(BaseSection):
    key: ClassVar[str] = "life_relations"
    label: ClassVar[str] = "感情与家人"
    order: ClassVar[int] = 150
    prior_sections: ClassVar[tuple[str, ...]] = ("life_character",)

    goal: ClassVar[str] = (
        "从四柱宫位与六亲取象，说明读者在亲密关系与家人互动中的倾向性特征 —— "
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
        "必须说明取象口径（男命以正财为妻、女命以正官为夫等）是通行取法，"
        "不同流派在父母与子女的具体分工上存在差异。",
        "若某类亲属对应的十神在命局中不存在，可以提及「命局不见此类力量」，"
        "但不得据此推断关系缺失或淡薄。",
        "不得预测感情事件（何时恋爱、何时结婚、是否会离异），"
        "也不得给出关系处理上的决策建议。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "宫位", "夫妻宫", "父母宫", "子女宫", "六亲", "正官", "七杀", "财星", "印星",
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
            "再三强调：不得对任何具体亲属做人格评判、关系断言或事件预测；"
            "必须声明这是倾向而非定论。"
        )
        return "\n".join(lines)
