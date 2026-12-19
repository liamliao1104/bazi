"""趣味解读第 2 节：学业与事业。

与 `life_career` 同源（同一份事实清单），差别在说法与**更强的约束**。

这一节是整个趣味集里合规风险最高的一节：事业话题天然引诱模型
给出职业建议、行业推荐、收入预测，而"轻松"的语气会让越界读起来
更像朋友的经验之谈 —— 更难被读者识别为越界。因此约束逐条封死，
并且比 `life_career` 多一层：**不许用"运势"的口吻替代推导**。

关于"定性为概览"：现有分析器没有直接支撑"事业往哪走"的推导规则，
用神只给喜忌方向、十神只给力量分布，从这两样推不出"适合做什么行业"，
硬推就是套话。这一点与 `life_career` 的立场一致 —— 见那边的模块说明。
"""

from __future__ import annotations

from typing import ClassVar

from ._shared_facts import CAREER_FACTS
from .base import BaseSection, SectionContext

__all__ = ["FunStudyCareerSection"]


class FunStudyCareerSection(BaseSection):
    key: ClassVar[str] = "fun_study_career"
    label: ClassVar[str] = "学业与事业"
    order: ClassVar[int] = 220
    prior_sections: ClassVar[tuple[str, ...]] = ("fun_persona",)

    goal: ClassVar[str] = (
        "用轻松的口吻讲清「你适合在什么场合发光、什么场合容易消耗」—— "
        "只讲从十神结构能直接读出的倾向，并明确说明本节为概览、不给具体建议"
    )

    fact_ids: ClassVar[tuple[str, ...]] = CAREER_FACTS

    required_facts: ClassVar[tuple[str, ...]] = (
        "tenGods.groups",
    )

    # 与 `life_career` 的约束是同一套底线（那 5 条一条都不能少），
    # 另外加上趣味集特有的两条。两处都改的时候记得互相对齐 ——
    # 这两份清单目前没有共享，因为各自的 goal 不同、措辞也不同。
    constraints: ClassVar[tuple[str, ...]] = (
        "**本节为概览。必须在正文中如实说明：本节只讲倾向，不展开具体选择。** "
        "不得让读者以为这是一份职业规划建议。",
        "**严禁推荐具体行业、职业、岗位、公司、城市或投资标的。** "
        "「适合需要表达与创造的场合」可以，「适合做设计或自媒体」不行。",
        "**严禁预测收入、升职、创业成败或任何具体职业事件。** "
        "「事业运会在某年转好」这类说法一律不得出现。",
        "**严禁给出任何决策建议**（该不该跳槽、该不该创业、该学什么技能）。",
        "**严禁用「运势」的口吻替代推导。** 不得出现「最近」「这段时间」"
        "与「会遇到 / 会得到 / 会发生」这类**时段＋事件**的组合 —— "
        "那读起来像朋友的经验之谈，实际上没有任何依据。",
        "才华的部分要落在**表现方式**上：是偏向表达输出，还是偏向积累深耕；"
        "是习惯先想清楚再动手，还是边做边调整。这些能从十神结构直接读出。",
        "不得出现字段名、评分、权重或百分比。",
        "涉及不利倾向时必须同时给出可主动调整的视角。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "官杀", "食伤", "财星", "印星", "比劫", "喜用神", "格局",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        lines: list[str] = [
            "**本节为概览级。** 现有事实只能支撑「倾向」层面的描述，"
            "不足以判断具体职业方向。请在正文中如实说明这一点"
            "（例如「这里只讲倾向，具体怎么选得看你自己」），"
            "**不要用泛泛而谈的话把它填满**。",
        ]
        groups = ctx.bundle.get("tenGods.groups")
        value = groups.value if groups is not None and isinstance(groups.value, dict) else {}
        dominant = value.get("dominant")
        if dominant:
            lines.append(
                f"主导力量：{dominant} —— 请从它读出「才华怎么表现、"
                "在什么场合容易发挥」的倾向。"
            )
        absent = value.get("absentGroups") or []
        if absent:
            lines.append(
                f"缺失的力量：{'、'.join(str(g) for g in absent)}"
                "（缺失常意味着不依赖这种方式做事）"
            )
        favorable = ctx.bundle.get("yongShen.favorable")
        if favorable is not None and isinstance(favorable.value, dict):
            items = favorable.value.get("elements")
            if items:
                lines.append(
                    f"喜用五行：{'、'.join(str(i) for i in items)}"
                    "（可作为「什么场合容易发挥」的方向线索）"
                )
        lines.append(
            "再说一次：**不要推荐行业、职业或具体做法**，不要预测任何职业上的结果，"
            "也不要用运势的口吻去写。"
        )
        return "\n".join(lines)
