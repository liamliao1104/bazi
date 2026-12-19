"""六亲宫位。

两条线索交叉：

    **宫位** —— 年柱祖上、月柱父母（提纲）、日柱夫妻、时柱子女
    **十神** —— 男命正财为妻、女命正官为夫、印星为母、比劫为同辈 …

两者互相印证才能说清"某位亲属在命局中的位置与状态"。

**本模块刻意不产出任何人格评判**。它只回答"这个十神落在哪一柱、
对应哪位亲属、这一柱是什么宫位"，至于"你母亲是不是强势"这类判断
既无依据也不该由算法给出。报告生成时还会再设一道提示词约束，
双重把关。
"""

from __future__ import annotations

from typing import Any, ClassVar

from ..constants import PALACE, RELATIVES_FEMALE, RELATIVES_MALE
from ..models.evidence import Basis
from .base import InferenceContext, make_fact

__all__ = ["PalaceRule"]

# 六亲解读的边界声明：既进报告，也进提示词，防止模型越界
RELATIVE_BOUNDARY = (
    "本维度仅描述宫位与十神的结构关系，不对具体亲属做人格评判、"
    "关系断言或事件预测。宫位所主为倾向性特征，实际状况受后天环境影响甚大。"
)


class PalaceRule:
    """四柱宫位与六亲取象。"""

    key: ClassVar[str] = "palace"
    label: ClassVar[str] = "六亲宫位"
    requires: ClassVar[tuple[str, ...]] = ("pillars", "tenGods")
    convention: ClassVar[str | None] = "palace.four_pillar"
    required_capabilities: ClassVar[tuple[str, ...]] = ()
    requires_derived: ClassVar[tuple[str, ...]] = ("pillars.year",)

    def run(self, ctx: InferenceContext) -> None:
        view = ctx.view
        positions: dict[str, Any] = {}
        basis: list[Basis] = []

        for pillar in view.ordered_pillars:
            palace_name, meaning = PALACE.get(pillar.role, ("", ""))
            positions[pillar.role] = {
                "label": pillar.label,
                "palace": palace_name,
                "meaning": meaning,
                "stem": pillar.stem,
                "branch": pillar.branch,
                "stemTenGod": pillar.ten_god,
                "stemGroup": pillar.stem_group,
                "branchElement": pillar.branch_element,
                "starStage": pillar.star_stage,
                "naYin": pillar.na_yin,
                "hiddenTenGods": [
                    {"stem": h.stem, "tenGod": h.ten_god, "level": h.level, "weight": h.weight}
                    for h in pillar.hidden_stems
                ],
            }
            role_note = (
                "日干即本人，日支为配偶宫"
                if pillar.is_day
                else f"{pillar.label}为{palace_name}，主{meaning}"
            )
            basis.append(
                Basis(
                    type=f"{pillar.label}宫位",
                    holds=True,
                    detail=f"{pillar.label}{pillar.gan_zhi}：{role_note}",
                    source="rule:palace.four_pillar",
                    convention="palace.four_pillar",
                )
            )

        ctx.put(
            make_fact(
                "palace.positions",
                "四柱宫位",
                positions,
                source="palace.four_pillar",
                basis=basis,
                convention="palace.four_pillar",
            )
        )

        relatives, relative_basis = self._relatives(ctx)
        ctx.put(
            make_fact(
                "palace.relatives",
                "六亲与十神的对应",
                {
                    "gender": view.gender,
                    "genderLabel": view.gender_label,
                    "items": relatives,
                    "boundary": RELATIVE_BOUNDARY,
                },
                source="palace.relatives",
                basis=relative_basis,
                convention="relatives.ten_god_mapping",
            )
        )

    # ------------------------------------------------------------ 六亲 --
    @staticmethod
    def _relatives(ctx: InferenceContext) -> tuple[list[dict[str, Any]], list[Basis]]:
        view = ctx.view
        mapping = RELATIVES_MALE if view.is_male else RELATIVES_FEMALE

        # 只对实际出现的十神做映射，避免列一堆"命局里根本不存在"的亲属
        present: dict[str, list[str]] = {}
        for pillar in view.ordered_pillars:
            if not pillar.is_day and pillar.ten_god:
                present.setdefault(pillar.ten_god, []).append(f"{pillar.label}天干")
            for hidden in pillar.hidden_stems:
                if hidden.ten_god:
                    present.setdefault(hidden.ten_god, []).append(
                        f"{pillar.label}地支{hidden.stem}"
                    )

        items: list[dict[str, Any]] = []
        basis: list[Basis] = []
        for god, where in present.items():
            relative = mapping.get(god)
            if not relative:
                continue
            items.append(
                {
                    "tenGod": god,
                    "relative": relative,
                    "positions": where,
                    "palace": [
                        PALACE.get(p.role, ("", ""))[0]
                        for p in view.ordered_pillars
                        if p.ten_god == god or any(h.ten_god == god for h in p.hidden_stems)
                    ],
                }
            )
            basis.append(
                Basis(
                    type="十神取象",
                    holds=True,
                    detail=f"{god}出现于{'、'.join(where)}，取象为「{relative}」",
                    source="rule:palace.relatives",
                    convention="relatives.ten_god_mapping",
                )
            )

        basis.append(
            Basis(
                type="解读边界",
                holds=True,
                detail=RELATIVE_BOUNDARY,
                source="rule:palace.boundary",
                convention="relatives.ten_god_mapping",
            )
        )
        return items, basis
