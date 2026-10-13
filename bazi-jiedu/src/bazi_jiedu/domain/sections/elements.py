"""第 2 节：五行力量与日主旺衰。

这是全篇最重要的推理示范章节。

判断日主强弱用「三要法」：月令是否得气、四柱是否有通根、周围是生扶还是
克泄。本节要求把这三条线索都讲到 —— 但讲法是**命理语言**，不是分数：
说「月令占不占得住」「时支有个余气之根」，不说「得令项计 18 分」。

这一节的分寸，正是这套产品与普通 AI 算命的分界：读者读完应该能自己
复述「为什么说我身弱」，而不是只能选择相信这个结论。
"""

from __future__ import annotations

from typing import ClassVar

from .base import BaseSection, SectionContext

__all__ = ["ElementsSection"]


class ElementsSection(BaseSection):
    key: ClassVar[str] = "elements"
    label: ClassVar[str] = "五行力量与日主旺衰"
    order: ClassVar[int] = 20

    goal: ClassVar[str] = (
        "说清五行力量的分布格局，并断明日主是强是弱 —— 用三要法"
        "（月令为主、通根为辅、生扶为助）讲清这个判断是怎么来的"
    )

    fact_ids: ClassVar[tuple[str, ...]] = (
        "summary.dayMaster",
        "elementStrength.distribution",
        "strength.dayMaster",
        "relations.stems",
        "relations.branches",
        "relations.summary",
        "tenGods.groups",
    )

    required_facts: ClassVar[tuple[str, ...]] = (
        "summary.dayMaster",
        "elementStrength.distribution",
        "strength.dayMaster",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "断旺衰时必须用三要法讲理由：月令上日主是否得气、四柱中有没有通根可依、"
        "周围是生扶多还是克泄多。三条都要讲到，但**不要罗列评分与权重数字**。",
        "讲五行分布要用命理语言转述（哪个最旺、哪个最弱、有没有缺失），"
        "不要输出百分比、权重或计数。",
        "若五行权重来自计数近似，用一句话说明这是概略估算即可，不要给出具体数值。",
        "若本节有相冲、相刑等地支关系，说明它们如何影响日主的受力状况。",
        "不要给出「该怎么补救」的建议，补救方向属于喜用神那一节。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "五行", "日主", "得令", "得地", "得势", "通根", "藏干", "比劫", "印星", "相冲",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        strength = ctx.bundle.get("strength.dayMaster")
        value = strength.value if strength is not None and isinstance(strength.value, dict) else {}
        hints: list[str] = []
        month_relation = value.get("monthRelation")
        if month_relation:
            hints.append(f"月令关系是「{month_relation}」（三要法里分量最重的一条）")
        root_detail = value.get("rootDetail")
        if root_detail:
            hints.append(f"通根情况：{root_detail}")
        if not hints:
            return "本节缺少旺衰明细，请只讲事实清单里给出的内容，不要自行补算。"
        return (
            "三要法的线索如下，请逐条点明它在本命盘中成立与否，并用大白话解释为什么："
            + "；".join(hints)
            + "。**不要在正文里写出分数、权重或百分比** —— 讲清道理即可。"
        )
