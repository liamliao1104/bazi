"""章节间共享的事实清单。

`life_*` 与 `fun_*` 是**同一个维度的两种讲法**，需要的事实天然重合。
让它们引用同一份清单，而不是各抄一份 —— 抄一份必然漂移：将来给其中
一节补一条事实，另一节不会跟着改，而且**没有任何信号**。漂移的后果
很具体：趣味版的性格一节少读了神煞，于是同一张盘在两套集里给出了
不同细腻度的结论，而两节都"看起来正常"。

为什么是共享常量而不是让 `FunXxxSection` 继承 `LifeXxxSection`：
继承会把 `goal` / `constraints` 一起带下来，而趣味的约束集**比它更严**
（多了"不许星座化"那一组）。override 到最后一个属性时，已经分不清
"这条是继承来的还是我写的"。共享常量只共享真正该共享的那一样东西。

这里的每个 ID 都必须在 `EvidenceBundle` 里真的产出 ——
`tests/test_sections.py::TestSectionFactReferences` 会在全部参考命盘上
逐条核对，写错一个不会报错、只会让那一段依据凭空消失。
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "CHARACTER_FACTS",
    "CAREER_FACTS",
    "RELATIONS_FACTS",
    "STAGES_FACTS",
]

# 性格底色 —— `life_character` / `fun_persona`
CHARACTER_FACTS: Final[tuple[str, ...]] = (
    "summary.dayMaster",
    "tenGods.stems",
    "tenGods.hidden",
    "tenGods.groups",
    "patterns.pattern",
    "patterns.combinations",
    "elementStrength.distribution",
    "shenSha",
)

# 事业与才华 —— `life_career` / `fun_study_career`
CAREER_FACTS: Final[tuple[str, ...]] = (
    "summary.dayMaster",
    "tenGods.groups",
    "tenGods.stems",
    "patterns.combinations",
    "yongShen.favorable",
    "strength.dayMaster",
    "palace.positions",
)

# 感情与家人 —— `life_relations` / `fun_love_family`
RELATIONS_FACTS: Final[tuple[str, ...]] = (
    "summary.dayMaster",
    "palace.positions",
    "palace.relatives",
    "tenGods.stems",
    "tenGods.hidden",
    "relations.branches",
)

# 阶段与流年 —— `life_stages` / `fun_trend`
STAGES_FACTS: Final[tuple[str, ...]] = (
    "summary.dayMaster",
    "luck.start",
    "luck.cycles",
    "luck.annuals",
    "strength.dayMaster",
    "yongShen.favorable",
)
