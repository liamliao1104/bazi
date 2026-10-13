"""第 1 节：命盘总览与四柱结构。

目标是让读者建立对命盘的**完整第一印象**：四柱怎么排出来的、
真太阳时做了哪些修正、月令是什么、日主是谁。

对新手来说，这一节的价值不在结论，而在"我终于看懂了这张表"。
所以这里刻意要求讲清楚真太阳时的修正过程 —— 大多数人不知道
自己按北京时间报的出生时刻，排盘时其实被调整过。
"""

from __future__ import annotations

from typing import ClassVar

from .base import BaseSection, SectionContext

__all__ = ["OverviewSection"]


class OverviewSection(BaseSection):
    key: ClassVar[str] = "overview"
    label: ClassVar[str] = "命盘总览与四柱结构"
    order: ClassVar[int] = 10

    goal: ClassVar[str] = (
        "说清这个命盘「长什么样」：四柱如何推得、真太阳时做了哪些修正、"
        "月令是什么、日主是谁，让读者建立对命盘的完整第一印象"
    )

    fact_ids: ClassVar[tuple[str, ...]] = (
        "summary.dayMaster",
        "calendar.trueSolarTime",
        "pillars.year",
        "pillars.month",
        "pillars.day",
        "pillars.hour",
        "pillars.year.hiddenStems",
        "pillars.month.hiddenStems",
        "pillars.day.hiddenStems",
        "pillars.hour.hiddenStems",
        "naYin",
        "starStage",
        "kongWang",
    )

    required_facts: ClassVar[tuple[str, ...]] = (
        "pillars.year",
        "pillars.month",
        "pillars.day",
        "pillars.hour",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "必须包含真太阳时的修正过程：经度修正多少分钟、均时差多少分钟、"
        "是否启用夏令时修正。若该维度数据缺失，就明确说「本次排盘未提供历法修正细节」，"
        "不要跳过不提。",
        "用一句话解释「四柱」是什么：年、月、日、时各一柱，每柱由一个天干与一个地支组成。",
        "说明月令的含义（月柱地支代表出生月份当令之气，是全盘力量的来源）。",
        "不要在本节写出任何具体的出生日期或钟表时刻 —— 只讲「修正了多少分钟」"
        "与「落在哪个时辰」。事实清单里也没有这些原始时刻，不得凭推算补出。",
        "不要在本节展开性格与命运判断，本节只做结构与来源的交代。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "四柱", "天干", "地支", "日主", "月令", "真太阳时", "均时差", "纳音", "空亡",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        calendar = ctx.bundle.get("calendar.trueSolarTime")
        if calendar is None:
            return "本节无历法修正数据，「真太阳时」相关说明请标注为数据不足。"
        value = calendar.value if isinstance(calendar.value, dict) else {}
        if not value.get("useTrueSolarTime"):
            return (
                "注意：本次排盘**未启用真太阳时**，四柱直接以标准时为准。"
                "请如实说明这一点，不要编造经度或均时差的修正数值。"
            )
        if value.get("hourShifted"):
            return (
                "本次修正**改变了时辰**：钟表读数落在"
                f"{value.get('clockHourBranch')}时，经修正后为"
                f"{value.get('hourBranch')}时，时柱随之改变。"
                "请把这一步作为本节的重点讲清楚 —— 这是最能说明"
                "「为什么排盘依据的时辰和你报的不一样」的例子。"
            )
        return (
            "请把「钟表时间 → 地方标准时 → 真太阳时」的调整过程讲成一条时间线，"
            f"并点明本次修正后仍落在{value.get('hourBranch')}时、并未跨过时辰边界，"
            "让读者明白为什么报出的钟表时间与排盘依据的时刻可能不同。"
        )
