"""第 3 节：十神格局与性格特质。

十神是八字里最有"人物感"的一层：它把五行关系翻译成人的社会角色
（财、官、印、食伤、比劫），因此这一节最容易写得好看，
也最容易滑向"谁都对"的万能描述。

两道防线：

    1. 硬性禁止把十个十神逐个罗列一遍 —— 那是查字典，不是解读。
       要求按"主导 / 缺失"聚类讲述。
    2. 性格描述必须能回指到具体的十神配置与格局，
       不允许出现无法溯源的性格断言。
"""

from __future__ import annotations

from typing import ClassVar

from .base import BaseSection, SectionContext

__all__ = ["TenGodsSection"]


class TenGodsSection(BaseSection):
    key: ClassVar[str] = "ten_gods"
    label: ClassVar[str] = "十神格局与性格特质"
    order: ClassVar[int] = 30

    goal: ClassVar[str] = (
        "从十神配置与格局读出性格倾向、行为模式与天赋方向；"
        "按「哪一组力量占主导、哪一组稀缺」来组织，而不是逐个罗列十神"
    )

    fact_ids: ClassVar[tuple[str, ...]] = (
        "summary.dayMaster",
        "tenGods.stems",
        "tenGods.hidden",
        "tenGods.groups",
        "patterns.pattern",
        "patterns.combinations",
        "strength.dayMaster",
        "palace.positions",
    )

    required_facts: ClassVar[tuple[str, ...]] = (
        "tenGods.groups",
    )

    constraints: ClassVar[tuple[str, ...]] = (
        "**严禁把十个十神逐个列出来讲一遍**。请聚焦在占比最高的两到三类，"
        "以及完全缺失的那几类，其余一笔带过即可。",
        "格局部分要说明它是怎么定的（月令本气十神），以及透干与否对格局强弱的影响。",
        "每一条性格描述都必须能追溯到具体的十神组或格局；"
        "追溯不到的判断一律不要写。",
        "性格描述要用倾向性语言（「偏向」「通常表现为」），避免绝对化断言。",
        "十神首次出现时必须用一句大白话解释它代表什么。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "十神", "比肩", "劫财", "食神", "伤官", "正财", "偏财", "正官", "七杀", "正印", "偏印",
        "格局", "透干",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        groups = ctx.bundle.get("tenGods.groups")
        value = groups.value if groups is not None and isinstance(groups.value, dict) else {}
        dominant = value.get("dominant")
        absent = value.get("absentGroups") or []

        lines: list[str] = []
        if dominant:
            lines.append(
                f"主导力量：{dominant}（请围绕它展开性格与行为模式的论述）"
            )
        if absent:
            lines.append(f"完全缺失的力量：{'、'.join(str(g) for g in absent)}（缺失本身也是重要信息）")
        pattern = ctx.bundle.get("patterns.pattern")
        if pattern is not None and isinstance(pattern.value, dict):
            lines.append(
                f"格局：{pattern.value.get('name')}"
                f"（透干：{'是' if pattern.value.get('transparent') else '否'}）"
            )
        # 十神的百分比分布刻意不在这里给出：它是内部计分，一旦写进提示词，
        # 模型几乎必然会把它抄进正文（「官杀占 46.4%」）。读者要的是
        # 「哪一类十神当家、哪一类缺席」，那是命理语言，不是数据报表。
        return "\n".join(lines) if lines else "本节十神数据有限，请只讲可追溯的内容。"
