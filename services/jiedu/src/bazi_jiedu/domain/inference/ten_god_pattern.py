"""十神统计、格局定性与十神组合模式。

十神本身由排盘结果给出（`pillars.*.tenGod` 与 `hiddenStems[].tenGod`），
本模块不重算十神，只做**统计与归类** —— 把十个散落的名字收成
五类力量（比劫/食伤/财星/官杀/印星），再据此识别命局的结构特征。

格局取「月令本气定格局」（口径 `pattern.month_command_primary`）：
月令本气为比肩者论建禄格、为劫财者论月刃格，其余按本气十神命名。
不透干者亦按本气取，不另寻他格 —— 这是明确选择的口径，已在报告中声明。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from ..constants import (
    STRONG_LEVELS,
    TEN_GOD_GROUP_OF,
    TEN_GOD_GROUPS,
)
from ..models.chart_view import PillarView
from ..models.evidence import Basis
from .base import InferenceContext, make_fact

__all__ = ["TenGodsRule", "PatternRule", "ten_god_counts"]

# 天干可见者为「显」，地支藏干为「藏」，显者的力量权重明显更高。
_VISIBLE_STEM_WEIGHT = 100.0


def ten_god_counts(pillars: tuple[PillarView, ...]) -> tuple[dict[str, float], dict[str, float], float]:
    """统计各十神的加权力量。

    返回 (单个十神权重, 五类分组权重, 总量)。

    权重口径：天干（除日主）每个计 100，地支藏干按其藏干权重计。
    这个口径不追求精确的"力量换算"，只求**相对可比** ——
    目的是回答"哪一类力量占主导"，而不是宣称掌握了绝对的数值。
    """
    per_god: dict[str, float] = {}
    for pillar in pillars:
        if not pillar.is_day and pillar.ten_god:
            per_god[pillar.ten_god] = per_god.get(pillar.ten_god, 0.0) + _VISIBLE_STEM_WEIGHT
        for hidden in pillar.hidden_stems:
            if hidden.ten_god:
                per_god[hidden.ten_god] = per_god.get(hidden.ten_god, 0.0) + (hidden.weight or 0.0)

    per_group: dict[str, float] = {}
    for god, value in per_god.items():
        group = TEN_GOD_GROUP_OF.get(god)
        if group:
            per_group[group] = per_group.get(group, 0.0) + value

    total = sum(per_god.values()) or 1.0
    return per_god, per_group, total


class TenGodsRule:
    """十神的力量分布与构成。"""

    key: ClassVar[str] = "tenGods"
    label: ClassVar[str] = "十神分布"
    requires: ClassVar[tuple[str, ...]] = ("pillars",)
    convention: ClassVar[str | None] = None
    required_capabilities: ClassVar[tuple[str, ...]] = ("tenGods",)
    requires_derived: ClassVar[tuple[str, ...]] = ("pillars.year",)

    def run(self, ctx: InferenceContext) -> None:
        pillars = ctx.view.ordered_pillars
        per_god, per_group, total = ten_god_counts(pillars)

        if not per_god:
            ctx.skip(self, "排盘结果未提供十神信息")
            return

        visible = {
            pillar.role: {
                "stem": pillar.stem,
                "tenGod": pillar.ten_god,
                "group": pillar.stem_group,
                "element": pillar.stem_element,
            }
            for pillar in pillars
            if not pillar.is_day
        }
        hidden = {
            pillar.role: [
                {
                    "stem": h.stem,
                    "tenGod": h.ten_god,
                    "group": h.group,
                    "level": h.level,
                    "weight": h.weight,
                }
                for h in pillar.hidden_stems
            ]
            for pillar in pillars
            if pillar.hidden_stems
        }

        group_percent = {
            group: round(per_group.get(group, 0.0) / total * 100.0, 1) for group in TEN_GOD_GROUPS
        }
        god_percent = {
            god: round(value / total * 100.0, 1)
            for god, value in sorted(per_god.items(), key=lambda kv: -kv[1])
        }

        present_groups = [g for g in TEN_GOD_GROUPS if group_percent.get(g, 0.0) > 0]
        absent_groups = [g for g in TEN_GOD_GROUPS if group_percent.get(g, 0.0) <= 0]
        dominant = max(TEN_GOD_GROUPS, key=lambda g: group_percent.get(g, 0.0))

        group_basis = [
            Basis(
                type=group,
                holds=group_percent.get(group, 0.0) > 0,
                detail=(
                    f"{group}类合计 {group_percent.get(group, 0.0)}%"
                    + (
                        "（"
                        + "、".join(
                            f"{god} {value}%"
                            for god, value in god_percent.items()
                            if TEN_GOD_GROUP_OF.get(god) == group
                        )
                        + "）"
                        if group_percent.get(group, 0.0) > 0
                        else "，命局不见此类力量"
                    )
                ),
                source="rule:tenGods.groups",
                weight=group_percent.get(group, 0.0),
            )
            for group in TEN_GOD_GROUPS
        ]

        ctx.put(
            make_fact(
                "tenGods.stems",
                "天干十神",
                visible,
                source="chart.pillars.*.tenGod",
                derived=False,
            )
        )
        if hidden:
            ctx.put(
                make_fact(
                    "tenGods.hidden",
                    "地支藏干十神",
                    hidden,
                    source="chart.pillars.*.hiddenStems",
                    derived=False,
                )
            )

        ctx.put(
            make_fact(
                "tenGods.groups",
                "十神力量分布",
                {
                    "groupPercent": group_percent,
                    "godPercent": god_percent,
                    "dominant": dominant,
                    "presentGroups": present_groups,
                    "absentGroups": absent_groups,
                    "samePartyPercent": round(
                        group_percent.get("比劫", 0.0) + group_percent.get("印星", 0.0), 1
                    ),
                    "otherPartyPercent": round(
                        group_percent.get("食伤", 0.0)
                        + group_percent.get("财星", 0.0)
                        + group_percent.get("官杀", 0.0),
                        1,
                    ),
                },
                source="tenGods.groups",
                basis=group_basis,
            )
        )


# --------------------------------------------------------------------------- #
# 格局与组合模式
# --------------------------------------------------------------------------- #

# 每个组合模式：名称 -> (判定函数, 说明模板)
# 判定函数收到 (组百分比, 单十神百分比, 日主分级) 三个参数。
_PatternCheck = Callable[[dict[str, float], dict[str, float], str], bool]

_COMBINATIONS: tuple[tuple[str, str, _PatternCheck], ...] = (
    (
        "官杀混杂",
        "正官与七杀并见，约束之力来源不单一，行事易在「守规矩」与「破规矩」之间摆动",
        lambda g, s, level: s.get("正官", 0) > 0 and s.get("七杀", 0) > 0,
    ),
    (
        "伤官见官",
        "伤官与正官并见，才华外露与规则约束相冲突，表达上容易直率而招议",
        lambda g, s, level: s.get("伤官", 0) > 0 and s.get("正官", 0) > 0,
    ),
    (
        "食伤生财",
        "食伤与财星并存，善于把想法转化为实际收益，适合靠本事换钱的路子",
        lambda g, s, level: g.get("食伤", 0) > 0 and g.get("财星", 0) > 0,
    ),
    (
        "财星破印",
        "财星与印星并存而日主偏弱，现实收益与学习积累之间存在拉扯",
        lambda g, s, level: g.get("财星", 0) > 0 and g.get("印星", 0) > 0 and level in ("偏弱", "身弱"),
    ),
    (
        "比劫夺财",
        "比劫与财星并存，合作与竞争关系密切，需留意利益分配",
        lambda g, s, level: g.get("比劫", 0) > 0 and g.get("财星", 0) > 0 and level not in ("偏弱", "身弱"),
    ),
    (
        "印重身旺",
        "印星占比偏高且日主不弱，受庇护与自我主张并存，容易思考多于行动",
        lambda g, s, level: g.get("印星", 0) >= 25 and level in STRONG_LEVELS,
    ),
    (
        "财多身弱",
        "财星占比高而日主偏弱，机会多但承受力有限，宜聚焦而非广撒网",
        lambda g, s, level: g.get("财星", 0) >= 30 and level in ("偏弱", "身弱"),
    ),
    (
        "官杀攻身",
        "官杀占比高而日主偏弱，外部约束与压力偏重，需要印星或比劫化解释放",
        lambda g, s, level: g.get("官杀", 0) >= 30 and level in ("偏弱", "身弱"),
    ),
    (
        "食伤泄身",
        "食伤占比高而日主偏弱，输出与表达消耗较大，宜有印星回补",
        lambda g, s, level: g.get("食伤", 0) >= 30 and level in ("偏弱", "身弱"),
    ),
    (
        "印星护身",
        "印星占比尚可而日主偏弱，有可依凭的学习与人际支持体系",
        lambda g, s, level: g.get("印星", 0) >= 20 and level in ("偏弱", "身弱"),
    ),
)


class PatternRule:
    """格局定性与十神组合模式。"""

    key: ClassVar[str] = "pattern"
    label: ClassVar[str] = "格局与组合"
    # 十神组合模式要用日主强弱做判据（如「财多身弱」），因此必须显式依赖 strength。
    # 少了这条声明，规则会在 strength 之前跑，level 取到空值，
    # 所有依赖强弱的模式都会静默判为"不成立" —— 这类错误很难被发现，
    # 所以宁可把依赖写死，也不靠"运行顺序恰好正确"。
    requires: ClassVar[tuple[str, ...]] = ("pillars", "tenGods", "strength")
    convention: ClassVar[str | None] = "pattern.month_command_primary"
    required_capabilities: ClassVar[tuple[str, ...]] = ()
    requires_derived: ClassVar[tuple[str, ...]] = ("tenGods.groups",)

    def run(self, ctx: InferenceContext) -> None:
        produced = False

        pattern_fact = self._build_pattern(ctx)
        if pattern_fact is not None:
            ctx.put(pattern_fact)
            produced = True

        combo_fact = self._build_combinations(ctx)
        if combo_fact is not None:
            ctx.put(combo_fact)
            produced = True

        if not produced:
            ctx.skip(self, "缺少月令藏干与十神统计，无法定格局")

    # ---------------------------------------------------------- 格局 --
    def _build_pattern(self, ctx: InferenceContext) -> Any:
        month = ctx.view.month_pillar
        if not month.hidden_stems:
            return None

        primary = month.hidden_stems[0]
        ten_god = primary.ten_god
        if not ten_god:
            return None

        if ten_god == "比肩":
            name = "建禄格"
            note = "月令本气与日主同类，论建禄格 —— 自立自强，不宜过度依赖外力"
        elif ten_god == "劫财":
            name = "月刃格"
            note = "月令本气为日主之劫财，论月刃格 —— 气势刚强，宜有官杀或食伤疏导"
        else:
            name = f"{ten_god}格"
            note = f"月令{month.branch}本气为{primary.stem}（{ten_god}），据此定{name}"

        transparent = [
            pillar.label
            for pillar in ctx.view.ordered_pillars
            if not pillar.is_month and pillar.stem == primary.stem
        ]
        weight_text = f"，藏干权重 {primary.weight:g}" if primary.weight is not None else ""
        basis = [
            Basis(
                type="月令本气",
                holds=True,
                detail=(
                    f"月令为{month.branch}，本气藏干{primary.stem}（{ten_god}）{weight_text}"
                ),
                source="rule:pattern.month_command",
                convention=self.convention,
            ),
            Basis(
                type="透干",
                holds=bool(transparent),
                detail=(
                    f"本气{primary.stem}透出于{'、'.join(transparent)}，格局清晰有力"
                    if transparent
                    else f"本气{primary.stem}未透出天干，格局力量偏隐，取用需更借外力"
                ),
                source="rule:pattern.transparency",
                convention=self.convention,
            ),
        ]

        return make_fact(
            "patterns.pattern",
            "格局",
            {
                "name": name,
                "monthBranch": month.branch,
                "primaryStem": primary.stem,
                "primaryTenGod": ten_god,
                "transparent": bool(transparent),
                "transparentAt": transparent,
                "note": note,
            },
            source="pattern.month_command_primary",
            basis=basis,
            convention=self.convention,
        )

    # ------------------------------------------------------ 组合模式 --
    def _build_combinations(self, ctx: InferenceContext) -> Any:
        groups_fact = ctx.get("tenGods.groups")
        if groups_fact is None:
            return None
        value = groups_fact.value if isinstance(groups_fact.value, dict) else {}
        group_percent = {
            str(k): float(v) for k, v in dict(value.get("groupPercent") or {}).items()
        }
        god_percent = {str(k): float(v) for k, v in dict(value.get("godPercent") or {}).items()}

        strength_value = ctx.value_of("strength.dayMaster")
        level = ""
        if isinstance(strength_value, dict):
            level = str(strength_value.get("level") or "")

        matched: list[dict[str, Any]] = []
        basis: list[Basis] = []
        for name, description, predicate in _COMBINATIONS:
            try:
                hit = bool(predicate(group_percent, god_percent, level))
            except (KeyError, TypeError):  # pragma: no cover - 数据形态异常时保守跳过
                hit = False
            if hit:
                matched.append({"name": name, "description": description})
            basis.append(
                Basis(
                    type=name,
                    holds=hit,
                    detail=description if hit else f"未构成{name}",
                    source="rule:pattern.combinations",
                    convention=self.convention,
                )
            )

        return make_fact(
            "patterns.combinations",
            "十神组合模式",
            {
                "matched": matched,
                "matchedNames": [item["name"] for item in matched],
                "checkedCount": len(_COMBINATIONS),
            },
            source="pattern.combinations",
            basis=basis,
            convention=self.convention,
        )
