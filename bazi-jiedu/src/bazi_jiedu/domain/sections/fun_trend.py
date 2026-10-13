"""趣味解读第 4 节：流年趋势。

与 `life_stages` 同源（同一份事实清单），但**依赖声明更硬**：

`life_stages` 的 `required_facts` 是空的 —— 大运缺失时它还能讲起运，
所以缺一点东西不至于整节做不出来。这一节的落点就是"眼下这几年"，
没有近期流年就没有可讲的东西，因此把 `luck.annuals` 列进必需事实：
排盘结果没覆盖解读窗口时，服务层会在**调用模型之前**把这一节标为
不可用，而不是让模型对着一具空壳写出看起来正常的"趋势"。

> 这里踩过一个真实的坑：`luck.annuals` 的结构恒在、内容却可能为空
> （排盘默认只排出生年起 10 个流年）。它**能穿透"事实是否存在"的判据**，
> 被原样注入提示词。修法是让事实自己声明 `usable=False`，
> 由预检统一拦下 —— 见 `domain/models/evidence.py` 的 `Fact.usable`。

关于**分层**：本节刻意不声明 `prior_sections=("fun_persona",)`。
加上它会让依赖链变成 3 层，耗时直接多 50%（同层并发、层间串行）；
而流年那一节读的是「大运 × 喜用」，本来就不需要承接性格结论。
挂 L0 是诚实的，不是为了快而假装无关。
"""

from __future__ import annotations

from typing import ClassVar

from ._shared_facts import STAGES_FACTS
from .base import BaseSection, SectionContext

__all__ = ["FunTrendSection"]


class FunTrendSection(BaseSection):
    key: ClassVar[str] = "fun_trend"
    label: ClassVar[str] = "流年趋势"
    order: ClassVar[int] = 240
    prior_sections: ClassVar[tuple[str, ...]] = ()

    goal: ClassVar[str] = (
        "用轻松的口吻讲清「眼下这几年大概是什么节奏」—— "
        "只做节奏与氛围的描述，不逐年断吉凶、不预测事件、不给择时建议"
    )

    fact_ids: ClassVar[tuple[str, ...]] = STAGES_FACTS

    # 非得有不可：这一节的落点就是"眼下这几年"。
    # `luck.annuals` 为空时，预检会把整节标为不可用（诚实降级），
    # 而不是产出一节看起来正常、实际没有依据的内容。
    required_facts: ClassVar[tuple[str, ...]] = (
        "luck.cycles",
        "luck.annuals",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "**严禁预测具体年份发生的事件**，严禁断言吉凶好坏，"
        "严禁给出择时建议（何时适合结婚、跳槽、投资、搬迁）。",
        "**严禁星座运势式的写法。** 不得出现「最近」「这段时间」「今年」"
        "与「会遇到 / 会得到 / 会发生 / 有个机会」这类**时段＋事件**的组合 —— "
        "这是本节最容易滑向的方向：读起来很像那么回事，实际上没有任何依据。",
        "**不得把大运写成宿命。** 用「这段时间的倾向是…」"
        "而不是「你注定在这段时间…」。",
        "只做**节奏性描述**：说清眼下的氛围是蓄力还是发力、是顺水还是逆水，"
        "不逐年罗列流年干支。",
        "涉及不利阶段时，必须同时说明它是**可主动调整的**，"
        "并给出建设性视角，不得制造焦虑。",
        "不得出现字段名、评分、权重或百分比。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "大运", "流年", "起运", "喜用神", "忌神",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        lines: list[str] = []
        cycles = ctx.bundle.get("luck.cycles")
        if cycles is not None and isinstance(cycles.value, dict):
            current = cycles.value.get("current")
            if isinstance(current, dict):
                lines.append(
                    f"当前大运：{current.get('ganZhi')}"
                    f"（{current.get('element')}），判为「{current.get('verdict')}」"
                    f"——{current.get('verdictNote')}"
                )
        annuals = ctx.bundle.get("luck.annuals")
        if annuals is not None and isinstance(annuals.value, dict):
            items = annuals.value.get("items") or []
            if items:
                lines.append(
                    "近期流年（已由系统标好喜忌，你只能解释，不得改判）："
                    + "；".join(
                        f"{i.get('year')} {i.get('ganZhi')}（{i.get('verdict')}）"
                        for i in items
                        if isinstance(i, dict)
                    )
                )
        lines.append(
            "请只讲**节奏与氛围**：眼下这段是蓄力还是发力，是顺水还是逆水。"
            "**不要逐年展开，不要预测任何具体事件，不要给择时建议，"
            "也不要写任何「会遇到 / 会有机会」式的话。**"
        )
        return "\n".join(lines)
