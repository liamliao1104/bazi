"""刑冲合害关系。

排盘结果不提供这类关系，必须由本项目计算。取通行对照表判定，
**不论合化是否成立** —— 合化需要化神得令，那一层判定争议大、
实现成本高，本版明确不做，并已在口径中声明（`relations.standard_tables`）。

关系的作用是给"为什么这个命局结构上偏紧/偏顺"提供可指认的证据：
「日支与时支相冲」比「感情上可能有波折」这种说法有说服力得多，
因为它可以被读者自己核对。
"""

from __future__ import annotations

from itertools import combinations
from typing import Any, ClassVar

from ..constants import (
    BRANCH_CLASH,
    BRANCH_DIRECTIONAL,
    BRANCH_HARM,
    BRANCH_HARMONY,
    BRANCH_PUNISHMENT,
    BRANCH_SELF_PUNISHMENT,
    BRANCH_TRIPLE_HARMONY,
    EARTHLY_BRANCHES,
    PILLAR_LABELS,
    RELATION_WEIGHTS,
    STEM_CLASH,
    STEM_HARMONY,
)
from ..models.chart_view import PILLAR_ROLES
from ..models.evidence import Basis
from .base import InferenceContext, make_fact

__all__ = ["RelationsRule"]

# 把「甲己」「子丑」这类键统一成无序对，便于双向匹配
_STEM_HARMONY_PAIRS: dict[frozenset[str], tuple[str, str]] = {
    frozenset({key[0], key[1]}): value for key, value in STEM_HARMONY.items()
}
_STEM_CLASH_PAIRS: frozenset[frozenset[str]] = frozenset(
    frozenset({key[0], key[1]}) for key in STEM_CLASH
)
_BRANCH_HARMONY_PAIRS: dict[frozenset[str], tuple[str, str]] = {
    frozenset({key[0], key[1]}): value for key, value in BRANCH_HARMONY.items()
}
_BRANCH_CLASH_PAIRS: dict[frozenset[str], str] = {
    frozenset({key[0], key[1]}): value for key, value in BRANCH_CLASH.items()
}
_BRANCH_HARM_PAIRS: frozenset[frozenset[str]] = frozenset(
    frozenset({key[0], key[1]}) for key in BRANCH_HARM
)
_BRANCH_TRIPLE: dict[frozenset[str], tuple[str, str]] = {
    frozenset(key): value for key, value in BRANCH_TRIPLE_HARMONY.items()
}
_BRANCH_DIRECTIONAL: dict[frozenset[str], tuple[str, str]] = {
    frozenset(key): value for key, value in BRANCH_DIRECTIONAL.items()
}


def _role_pair(left: int, right: int) -> str:
    return f"{PILLAR_LABELS[PILLAR_ROLES[left]]}—{PILLAR_LABELS[PILLAR_ROLES[right]]}"


def _branch_key(left: str, right: str) -> frozenset[str]:
    return frozenset({left, right})


class RelationsRule:
    """天干与地支之间的合、冲、刑、害。"""

    key: ClassVar[str] = "relations"
    label: ClassVar[str] = "刑冲合害"
    requires: ClassVar[tuple[str, ...]] = ("pillars",)
    convention: ClassVar[str | None] = "relations.standard_tables"
    required_capabilities: ClassVar[tuple[str, ...]] = ()
    requires_derived: ClassVar[tuple[str, ...]] = ("pillars.year",)

    def run(self, ctx: InferenceContext) -> None:
        pillars = ctx.view.ordered_pillars
        stems = [p.stem for p in pillars]
        branches = [p.branch for p in pillars]

        stem_items, stem_basis = self._stem_relations(stems)
        branch_items, branch_basis = self._branch_relations(branches)

        ctx.put(
            make_fact(
                "relations.stems",
                "天干关系",
                stem_items,
                source="relations.stems",
                basis=stem_basis,
                convention=self.convention,
            )
        )
        ctx.put(
            make_fact(
                "relations.branches",
                "地支关系",
                branch_items,
                source="relations.branches",
                basis=branch_basis,
                convention=self.convention,
            )
        )

        summary = self._summarize(stem_items, branch_items)
        ctx.put(
            make_fact(
                "relations.summary",
                "刑冲合害概览",
                summary,
                source="relations.summary",
                basis=self._summary_basis(summary),
                convention=self.convention,
            )
        )

    # -------------------------------------------------------------- 天干 --
    @staticmethod
    def _stem_relations(stems: list[str]) -> tuple[list[dict[str, Any]], list[Basis]]:
        items: list[dict[str, Any]] = []
        basis: list[Basis] = []
        for left, right in combinations(range(len(stems)), 2):
            pair = frozenset({stems[left], stems[right]})
            position = _role_pair(left, right)

            harmony = _STEM_HARMONY_PAIRS.get(pair)
            if harmony is not None:
                element, note = harmony
                detail = f"{position} 天干{stems[left]}{stems[right]}相合，合化{element}（{note}）"
                items.append(
                    {
                        "type": "干合",
                        "pillars": position,
                        "ganZhi": f"{stems[left]}{stems[right]}",
                        "element": element,
                        "detail": detail,
                    }
                )
                basis.append(
                    Basis(
                        type="干合",
                        holds=True,
                        detail=detail,
                        source="rule:relations.stem_harmony",
                        weight=RELATION_WEIGHTS["干合"],
                        convention="relations.standard_tables",
                    )
                )

            if pair in _STEM_CLASH_PAIRS:
                detail = f"{position} 天干{stems[left]}{stems[right]}相冲，两方互不相容"
                items.append(
                    {
                        "type": "干冲",
                        "pillars": position,
                        "ganZhi": f"{stems[left]}{stems[right]}",
                        "element": None,
                        "detail": detail,
                    }
                )
                basis.append(
                    Basis(
                        type="干冲",
                        holds=True,
                        detail=detail,
                        source="rule:relations.stem_clash",
                        weight=RELATION_WEIGHTS["干冲"],
                        convention="relations.standard_tables",
                    )
                )
        return items, basis

    # -------------------------------------------------------------- 地支 --
    @staticmethod
    def _branch_relations(branches: list[str]) -> tuple[list[dict[str, Any]], list[Basis]]:
        items: list[dict[str, Any]] = []
        basis: list[Basis] = []

        for left, right in combinations(range(len(branches)), 2):
            pair = _branch_key(branches[left], branches[right])
            position = _role_pair(left, right)
            names = f"{branches[left]}{branches[right]}"

            harmony = _BRANCH_HARMONY_PAIRS.get(pair)
            if harmony is not None:
                element, note = harmony
                detail = f"{position} 地支{names}六合，{note}"
                items.append({"type": "六合", "pillars": position, "branches": names,
                              "element": element, "detail": detail})
                basis.append(Basis(type="六合", holds=True, detail=detail,
                                   source="rule:relations.branch_harmony",
                                   weight=RELATION_WEIGHTS["六合"],
                                   convention="relations.standard_tables"))

            clash_note = _BRANCH_CLASH_PAIRS.get(pair)
            if clash_note is not None:
                detail = f"{position} 地支{names}相冲（{clash_note}），是本命局最直接的张力来源"
                items.append({"type": "六冲", "pillars": position, "branches": names,
                              "element": None, "detail": detail})
                basis.append(Basis(type="六冲", holds=True, detail=detail,
                                   source="rule:relations.branch_clash",
                                   weight=RELATION_WEIGHTS["六冲"],
                                   convention="relations.standard_tables"))

            if pair in _BRANCH_HARM_PAIRS:
                detail = f"{position} 地支{names}相害，为暗中消耗之象"
                items.append({"type": "六害", "pillars": position, "branches": names,
                              "element": None, "detail": detail})
                basis.append(Basis(type="六害", holds=True, detail=detail,
                                   source="rule:relations.branch_harm",
                                   weight=RELATION_WEIGHTS["六害"],
                                   convention="relations.standard_tables"))

            punishment = BRANCH_PUNISHMENT.get(pair)
            if punishment is not None:
                detail = f"{position} 地支{names}{punishment}"
                items.append({"type": "三刑", "pillars": position, "branches": names,
                              "element": None, "detail": detail})
                basis.append(Basis(type="三刑", holds=True, detail=detail,
                                   source="rule:relations.branch_punishment",
                                   weight=RELATION_WEIGHTS["三刑"],
                                   convention="relations.standard_tables"))

        # 三合 / 三会：需要三支同现，单独扫一遍
        for combo in combinations(range(len(branches)), 3):
            chosen = [branches[i] for i in combo]
            key = frozenset(chosen)
            position = "—".join(PILLAR_LABELS[PILLAR_ROLES[i]] for i in combo)

            triple = _BRANCH_TRIPLE.get(key)
            if triple is not None:
                element, note = triple
                detail = f"{position} 地支{''.join(chosen)}{note}，成局力量显著"
                items.append({"type": "三合", "pillars": position, "branches": "".join(chosen),
                              "element": element, "detail": detail})
                basis.append(Basis(type="三合", holds=True, detail=detail,
                                   source="rule:relations.branch_triple",
                                   weight=RELATION_WEIGHTS["三合"],
                                   convention="relations.standard_tables"))

            directional = _BRANCH_DIRECTIONAL.get(key)
            if directional is not None:
                element, note = directional
                detail = f"{position} 地支{''.join(chosen)}{note}，五行气势汇聚"
                items.append({"type": "三会", "pillars": position, "branches": "".join(chosen),
                              "element": element, "detail": detail})
                basis.append(Basis(type="三会", holds=True, detail=detail,
                                   source="rule:relations.branch_directional",
                                   weight=RELATION_WEIGHTS["三会"],
                                   convention="relations.standard_tables"))

        # 自刑：同一地支重复出现
        seen: dict[str, list[int]] = {}
        for index, branch in enumerate(branches):
            seen.setdefault(branch, []).append(index)
        for branch, positions in seen.items():
            if branch in BRANCH_SELF_PUNISHMENT and len(positions) >= 2:
                position = "—".join(PILLAR_LABELS[PILLAR_ROLES[i]] for i in positions)
                detail = f"{position} 地支{branch}重复出现，构成{branch}自刑"
                items.append({"type": "自刑", "pillars": position, "branches": branch,
                              "element": None, "detail": detail})
                basis.append(Basis(type="自刑", holds=True, detail=detail,
                                   source="rule:relations.branch_self_punishment",
                                   weight=RELATION_WEIGHTS["三刑"] * 0.8,
                                   convention="relations.standard_tables"))

        return items, basis

    # -------------------------------------------------------------- 汇总 --
    @staticmethod
    def _summarize(stem_items: list[dict[str, Any]], branch_items: list[dict[str, Any]]) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for item in (*stem_items, *branch_items):
            counts[item["type"]] = counts.get(item["type"], 0) + 1
        return {
            "counts": counts,
            "hasClash": bool(counts.get("六冲") or counts.get("干冲")),
            "hasHarmony": bool(
                counts.get("六合")
                or counts.get("三合")
                or counts.get("三会")
                or counts.get("干合")
            ),
            "hasPunishment": bool(counts.get("三刑") or counts.get("自刑")),
            "hasHarm": bool(counts.get("六害")),
            "tensionScore": round(
                counts.get("六冲", 0) * RELATION_WEIGHTS["六冲"]
                + counts.get("三刑", 0) * RELATION_WEIGHTS["三刑"]
                + counts.get("自刑", 0) * RELATION_WEIGHTS["三刑"] * 0.8
                + counts.get("六害", 0) * RELATION_WEIGHTS["六害"],
                2,
            ),
            "supportScore": round(
                counts.get("六合", 0) * RELATION_WEIGHTS["六合"]
                + counts.get("三合", 0) * RELATION_WEIGHTS["三合"]
                + counts.get("三会", 0) * RELATION_WEIGHTS["三会"]
                + counts.get("干合", 0) * RELATION_WEIGHTS["干合"],
                2,
            ),
        }

    @staticmethod
    def _summary_basis(summary: dict[str, Any]) -> list[Basis]:
        basis: list[Basis] = []
        tension = summary["tensionScore"]
        support = summary["supportScore"]
        basis.append(
            Basis(
                type="结构张力",
                holds=tension > 0,
                detail=(
                    f"四柱中相冲、相刑、相害的加权合计 {tension}"
                    + ("，命局结构存在明显张力" if tension > 0 else "，命局内部未见冲突")
                ),
                source="rule:relations.summary",
                weight=tension,
                convention="relations.standard_tables",
            )
        )
        basis.append(
            Basis(
                type="结构合力",
                holds=support > 0,
                detail=(
                    f"四柱中相合、成局的加权合计 {support}"
                    + ("，命局有凝聚与助力之象" if support > 0 else "，命局内部未见明显合力")
                ),
                source="rule:relations.summary",
                weight=support,
                convention="relations.standard_tables",
            )
        )
        return basis


# 地支索引顺序在表里已按子丑寅卯…排列，frozenset 比较无需额外排序，
# 但保留这个常量以便将来需要按序渲染时使用。
BRANCH_ORDER: tuple[str, ...] = EARTHLY_BRANCHES
