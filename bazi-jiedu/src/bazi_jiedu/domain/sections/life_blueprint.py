"""人生维度第 1 节：命盘速览。

这是 `life` 章节集的开篇，替代 `analytical` 集里的 `overview`。
两者的差别不在事实，而在**讲给谁听**：

    overview   —— 面向读盘的人：四柱怎么推得、月令是什么、修正了哪些量
    blueprint  —— 面向命主本人：**哪个字是你**、这张盘长什么样

所以本节的第一件事不是报四柱，而是先回答"我是哪个字"。新手看到
「庚午 辛巳 乙酉 癸未」八个字是没有归属感的，只有告诉他"日柱的天干
那个「乙」就是你"之后，后面几节讲的日主、十神、旺衰才有一个落点。

另一条约束：**本节不做任何判断**。性格、运势、喜忌全部留给后面几节。
理由是一节只干一件事 —— 开篇就下结论，读者会带着结论去读后面的推理，
而这份报告的全部价值恰恰在于让他看着推理一步步走到结论。
"""

from __future__ import annotations

from typing import ClassVar

from .base import BaseSection, SectionContext

__all__ = ["LifeBlueprintSection"]


class LifeBlueprintSection(BaseSection):
    key: ClassVar[str] = "life_blueprint"
    label: ClassVar[str] = "命盘速览"
    order: ClassVar[int] = 110

    goal: ClassVar[str] = (
        "先告诉读者哪一个字代表他自己，再交代这张盘是怎么排出来的 —— "
        "让读者对命盘有一个可立足的第一印象，但**不下任何判断**"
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
        "kongWang",
    )

    required_facts: ClassVar[tuple[str, ...]] = (
        "pillars.day",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "**第一件事是说清「哪个字代表你」** —— 日柱的天干就是日主。"
        "读者必须先有这个锚点，后面几节的日主、十神、旺衰才读得懂。",
        "**本节不做任何性格、运势、喜忌的判断。** "
        "那些留给后面的章节，这里只交代盘面。",
        "与排盘过程直接相关的事实可以讲：节气与月令、落在哪个时辰、"
        "真太阳时修正了多少分钟、是否启用夏令时。这些是「凭什么这么排」，"
        "读者需要知道。",
        "不得出现英文字段名、评分、权重或百分比。",
        "四柱要按年、月、日、时的顺序交代，并对每个柱说明它代表什么位置。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "四柱", "日柱", "天干", "地支", "日主", "月令", "真太阳时", "空亡",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        lines: list[str] = []
        master = ctx.bundle.get("summary.dayMaster")
        if master is not None and isinstance(master.value, dict):
            stem = master.value.get("stem")
            element = master.value.get("element")
            if stem:
                lines.append(
                    f"读者的日主是「{stem}」（{element}）—— 请在第一段就明确指出"
                    "「日柱天干的这个字就是你自己」，再往下讲盘面。"
                )
        pillars = ctx.bundle.get("pillars.day")
        if pillars is not None and isinstance(pillars.value, dict):
            stem = pillars.value.get("stem")
            branch = pillars.value.get("branch")
            if stem and branch:
                lines.append(
                    f"日柱为 {stem}{branch}：其中天干 {stem} 是日主（代表本人），"
                    f"地支 {branch} 是夫妻宫（代表亲密关系的位置）。"
                )
        lines.append(
            "提醒：本节只交代盘面与排盘依据，**不要写性格、不要写运势、"
            "不要写喜忌** —— 那是后面几节的活。"
        )
        return "\n".join(lines)
