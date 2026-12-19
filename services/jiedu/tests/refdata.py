"""参考推演：三份真实命盘的期望结论。

## 为什么把这个文件单独列出来

`tests/support.py` 负责"怎么跑"，本文件负责"应该跑出什么"。

这两件事必须分开，因为它们的**变更频率完全不同**：跑法一年也不改一次，
而排盘口径与格局判定会随着对命理的理解不断调整。混在一起写，
每次调整口径都要在一堆管道代码里找那几个期望值。

更重要的是：**改动排盘口径时，必须回到这里补充推演注释**。
只改代码不改注释，等于把"为什么是这个值"的知识丢掉 ——
下次有人看到 `30.8` 会不知道它是怎么来的，也就不敢动它。

## 数值的来历

期望值不是从代码里抄回来的，而是按下面注释里的规则**手算核对**过的。
`strength.dayMaster.score` 的算法：三项满分分别为月令 45、通根 30、生扶 25，
按实际成立的条目折算后合计 —— 具体折算见 `domain/inference/strength.py`。
"""

from __future__ import annotations

from typing import Any, Final

__all__ = ["EXPECTATIONS"]


# --------------------------------------------------------------------------- #
# 杭州女 · 庚午 辛巳 乙酉 癸未 · 日主乙木生巳月
#
#   旺衰：巳月火旺、木休。乙木在月令不得令（得令只拿到季节分 18.0/45）；
#         四柱中唯有未中藏乙（余气）为根（得地 4.5/30）；
#         天干无同类，地支同类仅一处（得势 8.3/25）。
#         合计 30.8 → 身弱。
#   格局：月令巳本气为丙（伤官），且丙未透干 → 伤官格，力量偏隐。
#   用神：身弱宜生扶，取印星（水）生身、比劫（木）帮身；
#         巳月属夏，调候需水，与扶抑方向一致，无冲突。
#   大运：年干庚为阳、日主为女 → 阴年女命逆排；起运虚岁 6。
#   关系：年干庚与日干乙相合；月干辛与日干乙相冲 → 合冲并见。
# --------------------------------------------------------------------------- #
_HANGZHOU: Final[dict[str, Any]] = {
    "file": "chart_female_hangzhou.json",
    "eight_characters": "庚午 辛巳 乙酉 癸未",
    "day_master": "乙",
    "day_master_element": "木",
    "gender": "female",
    "strength_level": "身弱",
    "strength_score": 30.8,
    "month_relation": "休",
    "pattern": "伤官格",
    "pattern_primary_ten_god": "伤官",
    "pattern_transparent": False,
    "favorable_groups": ("比劫", "印星"),
    "unfavorable_groups": ("食伤", "财星", "官杀"),
    "climate_conflict": False,
    "luck_direction": "backward",
    "luck_start_year": 1995,
    "combined_patterns": ("官杀混杂", "伤官见官", "食伤生财", "财星破印", "官杀攻身"),
    "relation_counts": {"干合": 1, "干冲": 1, "六合": 1, "三会": 1},
}

# --------------------------------------------------------------------------- #
# 成都男 · 乙丑 丁亥 辛亥 辛卯 · 日主辛金生亥月
#
#   旺衰：亥月水旺、金休。得令 18.0/45；
#         丑为湿土能生金、且丑中藏辛，按半数计入 → 得地 13.5/30；
#         天干无同类、时支卯为财（非同党）→ 得势 8.3/25。
#         合计 39.8 → 偏弱（未落到"身弱"档）。
#   格局：月令亥本气为壬（伤官），未透干 → 伤官格。
#   用神：偏弱宜生扶，取比劫（金）、印星（土）；
#         **但调候要火（亥月寒湿），而火恰在忌神方向（官杀）** →
#         冲突为真。此时不宜直接补调候，改取"通关"之物，见 adjustment。
#         这是三份样本里唯一触发冲突分支的命盘，务必保留。
#   大运：年干乙为阴、日主为男 → 阴年男命逆排；起运虚岁 2。
#   关系：年干乙与日干辛、时干辛两处相冲；日支亥自刑。
# --------------------------------------------------------------------------- #
_CHENGDU: Final[dict[str, Any]] = {
    "file": "chart_male_chengdu.json",
    "eight_characters": "乙丑 丁亥 辛亥 辛卯",
    "day_master": "辛",
    "day_master_element": "金",
    "gender": "male",
    "strength_level": "偏弱",
    "strength_score": 39.8,
    "month_relation": "休",
    "pattern": "伤官格",
    "pattern_primary_ten_god": "伤官",
    "pattern_transparent": False,
    "favorable_groups": ("比劫", "印星"),
    "unfavorable_groups": ("食伤", "财星", "官杀"),
    "climate_conflict": True,
    "luck_direction": "backward",
    "luck_start_year": 1986,
    "combined_patterns": ("食伤生财", "财星破印", "财多身弱"),
    "relation_counts": {"干冲": 2, "自刑": 1},
}

# --------------------------------------------------------------------------- #
# 哈尔滨男 · 壬申 癸丑 丁酉 庚子 · 日主丁火生丑月
#
#   旺衰：丑月土旺、火休。得令 18.0/45；
#         四柱无火之根（申酉子皆金水，丑中亦无火）→ 得地 0.0/30；
#         天干无同类、地支无同类 → 得势 0.0/25。
#         合计 18.0 → 身弱。三项里两项挂零，是"从弱"倾向的极端样本。
#   格局：月令丑本气为己（食神），未透干 → 食神格。
#   用神：身弱宜生扶，取比劫（火）、印星（木）；
#         丑月属冬，调候需火，与扶抑一致，无冲突。
#   大运：年干壬为阳、日主为男 → 阳年男命顺排；起运虚岁 7。
#   关系：年干壬与日干丁相合（合化木）；月干癸与日干丁相冲。
#   另注：本盘五行缺木 —— elementStrength.distribution 的 absent 应为 ["木"]，
#         这是一条独立于旺衰的判据，报告里必须如实呈现"缺什么"。
# --------------------------------------------------------------------------- #
_HARBIN: Final[dict[str, Any]] = {
    "file": "chart_male_harbin_winter.json",
    "eight_characters": "壬申 癸丑 丁酉 庚子",
    "day_master": "丁",
    "day_master_element": "火",
    "gender": "male",
    "strength_level": "身弱",
    "strength_score": 18.0,
    "month_relation": "休",
    "pattern": "食神格",
    "pattern_primary_ten_god": "食神",
    "pattern_transparent": False,
    "favorable_groups": ("比劫", "印星"),
    "unfavorable_groups": ("食伤", "财星", "官杀"),
    "climate_conflict": False,
    "luck_direction": "forward",
    "luck_start_year": 1999,
    "combined_patterns": ("官杀混杂", "伤官见官", "食伤生财", "财多身弱", "官杀攻身"),
    "relation_counts": {"干合": 1, "干冲": 1, "六合": 1},
    "absent_elements": ("木",),
}


EXPECTATIONS: Final[dict[str, dict[str, Any]]] = {
    "chart_female_hangzhou.json": _HANGZHOU,
    "chart_male_chengdu.json": _CHENGDU,
    "chart_male_harbin_winter.json": _HARBIN,
}
