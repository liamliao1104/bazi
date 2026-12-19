"""神煞分析：规则驱动的神煞判定引擎。

神煞在命理中条目繁多（常见者近百种），且各派口诀存在差异。
如果为每一个神煞写一段专门代码，维护成本将迅速失控。

因此这里采用**声明式规则表**：
每条规则描述「以什么为依据、查什么表、命中什么」，
引擎负责统一求值。新增神煞 = 往表里加一行。

规则来源为通行口诀，主要依据：
    - 以日干/年干起：天乙贵人、文昌贵人、禄神、羊刃、金舆、红艳
    - 以年支/日支三合局起：桃花、驿马、华盖、将星、劫煞、亡神、灾煞
    - 以月支起：天德贵人、月德贵人、天医
    - 以日柱干支组合判定：阴阳差错、十恶大败
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..models.chart import BaziChart
from .base import AnalysisContext

__all__ = ["ShenShaAnalyzer", "SHEN_SHA_RULES", "TRINE_GROUP"]


# 地支所属三合局（取局中"生"位为代表：申子辰=0、寅午戌=2、巳酉丑=5、亥卯未=11）
TRINE_GROUP: dict[int, int] = {
    8: 0, 0: 0, 4: 0,      # 申子辰
    2: 2, 6: 2, 10: 2,     # 寅午戌
    5: 5, 9: 5, 1: 5,      # 巳酉丑
    11: 11, 3: 11, 7: 11,  # 亥卯未
}


@dataclass(frozen=True, slots=True)
class ShenShaRule:
    """一条神煞判定规则。

    :param target: 命中目标类型 —— "branch"（地支）/ "stem"（天干）/ "either"（两者皆可）
    :param source: 起例依据 —— dayStem / yearStem / monthBranch /
                   yearBranchTrine / dayBranchTrine / dayPillar
    :param table: 起例键 -> 目标序号（或序号元组）；dayPillar 时为序号集合
    """

    name: str
    category: str
    target: str
    source: str
    table: Any
    note: str


def _t(*values: int) -> tuple[int, ...]:
    return tuple(values)


# --------------------------------------------------------------------------- #
# 规则表
# --------------------------------------------------------------------------- #

SHEN_SHA_RULES: tuple[ShenShaRule, ...] = (
    # ------------------------ 贵人类 ------------------------ #
    ShenShaRule(
        name="天乙贵人", category="贵人", target="branch", source="dayStem",
        table={
            0: _t(1, 7), 4: _t(1, 7), 6: _t(1, 7),   # 甲戊庚 -> 丑未
            1: _t(0, 8), 5: _t(0, 8),                # 乙己 -> 子申
            2: _t(11, 9), 3: _t(11, 9),              # 丙丁 -> 亥酉
            8: _t(3, 5), 9: _t(3, 5),                # 壬癸 -> 卯巳
            7: _t(6, 2),                             # 辛 -> 午寅
        },
        note="口诀：甲戊庚牛羊，乙己鼠猴乡，丙丁猪鸡位，壬癸兔蛇藏，六辛逢马虎",
    ),
    ShenShaRule(
        name="太极贵人", category="贵人", target="branch", source="dayStem",
        table={
            0: _t(0, 6), 1: _t(0, 6),                # 甲乙 -> 子午
            2: _t(3, 9), 3: _t(3, 9),                # 丙丁 -> 卯酉
            4: _t(4, 10), 5: _t(4, 10),              # 戊己 -> 辰戌
            6: _t(1, 7), 7: _t(1, 7),                # 庚辛 -> 丑未
            8: _t(2, 8), 9: _t(2, 8),                # 壬癸 -> 寅申
        },
        note="口诀：甲乙生人子午中，丙丁鸡兔定亨通，戊己两干临四季，庚辛寅亥禄丰隆",
    ),
    ShenShaRule(
        name="文昌贵人", category="贵人", target="branch", source="dayStem",
        table={
            0: _t(5), 1: _t(6), 2: _t(8), 3: _t(9), 4: _t(8),
            5: _t(9), 6: _t(11), 7: _t(0), 8: _t(2), 9: _t(3),
        },
        note="主聪明好学、文采出众",
    ),
    ShenShaRule(
        name="月德贵人", category="贵人", target="stem", source="monthBranch",
        table={2: _t(2), 6: _t(2), 10: _t(2),   # 寅午戌月 -> 丙
               8: _t(8), 0: _t(8), 4: _t(8),    # 申子辰月 -> 壬
               11: _t(0), 3: _t(0), 7: _t(0),   # 亥卯未月 -> 甲
               5: _t(6), 9: _t(6), 1: _t(6)},   # 巳酉丑月 -> 庚
        note="以月支三合局查天干，主逢凶化吉",
    ),
    ShenShaRule(
        name="天德贵人", category="贵人", target="either", source="monthBranch",
        table={
            2: _t(3), 3: _t(8), 4: _t(8), 5: _t(7), 6: _t(11), 7: _t(0),
            8: _t(9), 9: _t(2), 10: _t(2), 11: _t(1), 0: _t(5), 1: _t(6),
        },
        note="以月支查天干或地支，主福德庇佑",
    ),
    ShenShaRule(
        name="国印贵人", category="贵人", target="branch", source="dayStem",
        table={0: _t(10), 1: _t(11), 2: _t(1), 3: _t(2), 4: _t(1),
               5: _t(2), 6: _t(4), 7: _t(5), 8: _t(7), 9: _t(8)},
        note="主掌印掌权、为人诚信",
    ),
    # ------------------------ 禄刃类 ------------------------ #
    ShenShaRule(
        name="禄神", category="禄刃", target="branch", source="dayStem",
        table={0: _t(2), 1: _t(3), 2: _t(5), 3: _t(6), 4: _t(5),
               5: _t(6), 6: _t(8), 7: _t(9), 8: _t(11), 9: _t(0)},
        note="日干临官之位，主俸禄、自立",
    ),
    ShenShaRule(
        name="羊刃", category="禄刃", target="branch", source="dayStem",
        table={0: _t(3), 1: _t(2), 2: _t(6), 3: _t(5), 4: _t(6),
               5: _t(5), 6: _t(9), 7: _t(8), 8: _t(0), 9: _t(11)},
        note="日干帝旺之位，性刚果决（阳刃派取阳干，此处兼容阴干）",
    ),
    # ------------------------ 三合系神煞 ------------------------ #
    ShenShaRule(
        name="桃花", category="情缘", target="branch", source="yearBranchTrine",
        table={0: _t(9), 2: _t(3), 5: _t(6), 11: _t(0)},
        note="即咸池，主异性缘、才艺（以年支三合局起）",
    ),
    ShenShaRule(
        name="日桃花", category="情缘", target="branch", source="dayBranchTrine",
        table={0: _t(9), 2: _t(3), 5: _t(6), 11: _t(0)},
        note="以日支三合局起的桃花",
    ),
    ShenShaRule(
        name="驿马", category="出行", target="branch", source="yearBranchTrine",
        table={0: _t(2), 2: _t(8), 5: _t(11), 11: _t(5)},
        note="主奔波、迁徙、变动",
    ),
    ShenShaRule(
        name="华盖", category="文艺", target="branch", source="yearBranchTrine",
        table={0: _t(4), 2: _t(10), 5: _t(1), 11: _t(7)},
        note="主孤高、艺术、宗教哲学缘",
    ),
    ShenShaRule(
        name="将星", category="权柄", target="branch", source="yearBranchTrine",
        table={0: _t(0), 2: _t(6), 5: _t(9), 11: _t(3)},
        note="三合局中神，主统御之能",
    ),
    ShenShaRule(
        name="劫煞", category="凶煞", target="branch", source="yearBranchTrine",
        table={0: _t(5), 2: _t(11), 5: _t(2), 11: _t(8)},
        note="主意外、破耗，居吉位亦可化为权",
    ),
    ShenShaRule(
        name="亡神", category="凶煞", target="branch", source="yearBranchTrine",
        table={0: _t(11), 2: _t(5), 5: _t(8), 11: _t(2)},
        note="主心神不定、内含谋略",
    ),
    ShenShaRule(
        name="灾煞", category="凶煞", target="branch", source="yearBranchTrine",
        table={0: _t(6), 2: _t(0), 5: _t(3), 11: _t(9)},
        note="主血光疾病之扰",
    ),
    # ------------------------ 其他 ------------------------ #
    ShenShaRule(
        name="金舆", category="福禄", target="branch", source="dayStem",
        table={0: _t(4), 1: _t(5), 2: _t(7), 3: _t(8), 4: _t(7),
               5: _t(8), 6: _t(10), 7: _t(11), 8: _t(1), 9: _t(2)},
        note="主配偶得力、坐享其成",
    ),
    ShenShaRule(
        name="红艳", category="情缘", target="branch", source="dayStem",
        table={0: _t(6), 1: _t(6), 2: _t(2), 3: _t(7), 4: _t(4),
               5: _t(4), 6: _t(10), 7: _t(9), 8: _t(0), 9: _t(8)},
        note="主容貌昳丽、感情丰富",
    ),
    ShenShaRule(
        name="天医", category="康泰", target="branch", source="monthBranch",
        table={b: _t((b - 1) % 12) for b in range(12)},
        note="月支前一位，主健康、医药之缘",
    ),
    # 阴阳差错（日柱或年柱干支组合）：丙子 丁丑 戊寅 辛卯 壬辰 癸巳 丙午 丁未 戊申 辛酉 壬戌 癸亥
    ShenShaRule(
        name="阴阳差错", category="婚姻", target="pillar", source="dayPillar",
        table=frozenset({12, 13, 14, 27, 28, 29, 42, 43, 44, 57, 58, 59}),
        note="主婚姻多波折、亲缘疏离",
    ),
    # 十恶大败：甲辰 乙巳 丙申 丁亥 戊戌 己丑 庚辰 辛巳 壬申 癸亥
    ShenShaRule(
        name="十恶大败", category="凶煞", target="pillar", source="dayPillar",
        table=frozenset({40, 41, 32, 23, 34, 25, 16, 17, 28, 59}),
        note="禄元被冲，主财禄易散",
    ),
)


# --------------------------------------------------------------------------- #
# 引擎
# --------------------------------------------------------------------------- #

class ShenShaAnalyzer:
    """神煞分析器。"""

    key = "shenSha"
    label = "神煞"

    def __init__(self, rules: Sequence[ShenShaRule] = SHEN_SHA_RULES) -> None:
        self._rules = tuple(rules)

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> dict[str, Any]:
        pillars = chart.ordered_pillars
        items: list[dict[str, Any]] = []
        by_pillar: dict[str, list[str]] = {p.role.value: [] for p in pillars}

        for rule in self._rules:
            hits = self._evaluate(rule, chart)
            if not hits:
                continue
            for role, position, symbol in hits:
                by_pillar[role].append(f"{rule.name}（{position}）")
                _ = symbol
            items.append(
                {
                    "name": rule.name,
                    "category": rule.category,
                    "note": rule.note,
                    "hits": [
                        {"pillar": role, "position": position, "symbol": symbol}
                        for role, position, symbol in hits
                    ],
                }
            )

        return {
            "items": items,
            "byPillar": by_pillar,
            "totalCount": sum(len(v) for v in by_pillar.values()),
        }

    # ------------------------------------------------------------------ 求值 --
    def _evaluate(self, rule: ShenShaRule, chart: BaziChart) -> list[tuple[str, str, str]]:
        pillars = chart.ordered_pillars

        # 干支组合型：直接比对日柱（兼看年柱）
        if rule.source == "dayPillar":
            hits: list[tuple[str, str, str]] = []
            for pillar in (chart.day_pillar, chart.year_pillar):
                index = pillar.gan_zhi.sexagenary_index
                if index is not None and index in rule.table:
                    hits.append((pillar.role.value, pillar.role.label, pillar.name))
            return hits

        targets = self._targets(rule, chart)
        if not targets:
            return []

        hits = []
        for pillar in pillars:
            if rule.target in ("branch", "either") and pillar.branch in targets:
                hits.append((pillar.role.value, pillar.role.label + "地支", pillar.branch_name))
            elif rule.target in ("stem", "either") and pillar.stem in targets:
                hits.append((pillar.role.value, pillar.role.label + "天干", pillar.stem_name))
        return hits

    @staticmethod
    def _targets(rule: ShenShaRule, chart: BaziChart) -> set[int]:
        if rule.source == "dayStem":
            key = chart.day_pillar.stem
        elif rule.source == "yearStem":
            key = chart.year_pillar.stem
        elif rule.source == "monthBranch":
            key = chart.month_pillar.branch
        elif rule.source == "yearBranchTrine":
            key = TRINE_GROUP[chart.year_pillar.branch]
        elif rule.source == "dayBranchTrine":
            key = TRINE_GROUP[chart.day_pillar.branch]
        else:
            return set()

        value = rule.table.get(key)
        if value is None:
            return set()
        if isinstance(value, int):
            return {value}
        return set(value)


def render_shen_sha(chart: BaziChart) -> str:  # pragma: no cover - 调试辅助
    """把神煞结果渲染为可读文本（主要用于命令行与日志）。"""
    data = chart.get_extra("shenSha", {})
    lines = []
    for item in data.get("items", []):
        names = "、".join(h["position"] for h in item["hits"])
        lines.append(f"{item['name']}（{item['category']}）：{names}")
    return "\n".join(lines) if lines else "无"
