"""第 4 节：用神喜忌与调候。

这是命理里**流派分歧最大**的一节。同一张命盘，扶抑派取木、
病药派可能取金，都是"对"的 —— 因为它们回答的问题略不相同。

处理方式不是回避，而是：

    1. 把本版采用的口径（扶抑为主、调候为辅）明确写在报告里
    2. 主动承认其它流派可能得出不同结论
    3. 当扶抑与调候打架时，如实呈现这个张力，而不是硬给一个答案

这三条都会写进本节的硬性约束。宁可让读者知道"这里没有唯一答案"，
也不要给一个看起来很权威、实际上是单一派别的结论。
"""

from __future__ import annotations

from typing import ClassVar

from .base import BaseSection, SectionContext

__all__ = ["YongShenSection"]


class YongShenSection(BaseSection):
    key: ClassVar[str] = "yong_shen"
    label: ClassVar[str] = "用神喜忌与调候"
    order: ClassVar[int] = 40
    # 取用必须以旺衰与十神为前提，否则读者会看不懂为什么要用这个五行
    prior_sections: ClassVar[tuple[str, ...]] = ("elements", "ten_gods")

    goal: ClassVar[str] = (
        "说明喜用神是哪个五行、为什么这样取，并明确声明所依据的口径；"
        "再给出日常可对照的倾向性参考（不做决策建议）"
    )

    fact_ids: ClassVar[tuple[str, ...]] = (
        "summary.dayMaster",
        "strength.dayMaster",
        "elementStrength.distribution",
        "yongShen.favorable",
        "patterns.combinations",
    )

    required_facts: ClassVar[tuple[str, ...]] = (
        "yongShen.favorable",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "**必须显式写出本节所依据的命理口径名称**（扶抑为主、调候为辅），"
        "并说明在其它流派下结论可能不同。这是强制要求。",
        "若 facts 中标明扶抑与调候存在冲突（conflict 为 true），"
        "必须如实呈现这个张力，并解释本版给出的折中取向；不得只挑一边讲。",
        "喜用与忌神都要讲，且要说明各自对应的是哪一类十神力量"
        "（如「木对应印星，代表学识与庇护」），让读者理解背后的机制。",
        "**禁止给出投资、医疗、职业选择的具体决策建议**。"
        "只能给出「倾向于」「可多留意」这类方向性描述。",
        "不要预测具体事件或时间点。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "用神", "喜神", "忌神", "调候", "扶抑", "通关", "寒暖燥湿",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        fact = ctx.bundle.get("yongShen.favorable")
        if fact is None or not isinstance(fact.value, dict):
            return "本节缺少喜用神事实，请标注数据不足。"
        value = fact.value
        lines = [
            f"扶抑方向：{value.get('direction')}（依据日主{value.get('strengthLevel')}）",
            f"喜用五行：{'、'.join(str(e) for e in value.get('favorableElements') or [])}",
            f"忌神五行：{'、'.join(str(e) for e in value.get('unfavorableElements') or [])}",
        ]
        climate = value.get("climate")
        if isinstance(climate, dict) and climate.get("main"):
            lines.append(
                f"调候：生于{climate.get('monthBranch')}月（{climate.get('season')}），"
                f"调候方向为{climate.get('main')}（辅{climate.get('aux')}）"
            )
        adjustment = value.get("adjustment")
        if adjustment:
            lines.append(f"扶抑与调候的关系：{adjustment}")
        if value.get("conflict"):
            lines.append(
                "注意：本命盘扶抑与调候方向存在冲突，请在正文中如实说明这一张力，"
                "并解释本版为何如此折中。"
            )
        return "\n".join(lines)
