"""口径登记表。

命理解读最大的质量隐患不是"算错"，而是**没说清是依据哪一派的算法**。

同一个八字，用「量化记分法」判旺衰和用「三要法」判，结论可能不同；
用「扶抑取用」和用「病药取用」选出的喜用神也可能相反。这些分歧是
命理这门学问的固有属性，抹不掉 —— 唯一负责的做法是**明确声明口径**。

因此本模块做三件事：

    1. 为每一处有分歧的推断登记一个**口径 ID**
    2. 记录该口径的摘要与**其它可选口径**
    3. 让口径 ID 随事实流动，最终出现在报告里

`CONVENTION_VERSION` 参与缓存键：口径定义一变，旧报告缓存自动失效。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

__all__ = [
    "ConventionRef",
    "CONVENTIONS",
    "get_convention",
    "all_conventions",
    "resolve_conventions",
    "DEFAULT_REPORT_CONVENTIONS",
]


@dataclass(frozen=True, slots=True)
class ConventionRef:
    """一条口径声明。"""

    id: str
    name: str
    summary: str
    alternatives: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "summary": self.summary,
            "alternatives": list(self.alternatives),
        }

    def render(self) -> str:
        """紧凑文本，用于注入提示词。

        用 `｜` 分隔而不是"id（名称）：说明"的写法，是踩过坑之后改的：
        后者里 ID 与名称被括号粘在一起，模型回填 `conventions` 字段时
        很容易整段照抄成 `strength.three_essentials（日主旺衰三要法）`，
        校验时被判为未登记口径而静默丢弃 —— 结果是这节的口径声明全没了，
        而报告恰恰是靠口径声明来交代"我按哪一派算的"。
        改成显式分隔后，配合提示词里"只填第一列"的说明，误抄就基本消失。
        """
        alt = f"；其它可选口径：{'、'.join(self.alternatives)}" if self.alternatives else ""
        return f"{self.id} ｜ {self.name} ｜ {self.summary}{alt}"


# --------------------------------------------------------------------------- #
# 登记表
# --------------------------------------------------------------------------- #

CONVENTIONS: Final[dict[str, ConventionRef]] = {
    "strength.three_essentials": ConventionRef(
        id="strength.three_essentials",
        name="日主旺衰三要法",
        summary=(
            "以月令得令（占比最重）、地支通根（次之）、天干生扶（再次）三者合参，"
            "加权评分后定强弱。三者具备其二方论强，仅有月令而无根无助者仍论弱。"
        ),
        alternatives=("量化记分法（以自创权重表打分）", "月令司权法（唯月令是从）"),
    ),
    "relations.standard_tables": ConventionRef(
        id="relations.standard_tables",
        name="刑冲合害取通行表",
        summary=(
            "六合、六冲、三合、三会、三刑、六害均按子平通行对照表判定，"
            "不论合化是否成立（合化需要化神得令，本版不做合化判定）。"
        ),
        alternatives=("论合化派（需判化神得令）",),
    ),
    "pattern.month_command_primary": ConventionRef(
        id="pattern.month_command_primary",
        name="月令本气定格局",
        summary=(
            "以月令地支的本气藏干所对应的十神定格局；月令本气为比肩者论建禄格，"
            "为劫财者论月刃格。不透干者亦按本气取，不另寻他格。"
        ),
        alternatives=("透干优先取格", "月令司权取格（各支分日用事）"),
    ),
    "yong_shen.balance_first": ConventionRef(
        id="yong_shen.balance_first",
        name="用神取法（扶抑为主，调候为辅）",
        summary=(
            "先依日主旺衰定扶抑方向：身弱喜比劫、印星生扶，身强喜官杀、财星、食伤克制耗泄；"
            "再结合出生月份的寒暖燥湿做调候修正，调候仅作补充提示，不推翻扶抑结论。"
        ),
        alternatives=("病药取用", "通关取用", "专旺取用（从格）"),
    ),
    "yong_shen.season_climate_simplified": ConventionRef(
        id="yong_shen.season_climate_simplified",
        name="季节调候（简化）",
        summary=(
            "按出生月份所属季节的寒暖燥湿给出方向性偏好：冬寒喜火暖、夏燥喜水润、"
            "春木旺喜金制火泄、秋金旺喜火制水泄。"
        ),
        alternatives=("《穷通宝鉴》逐日主逐月调候表",),
    ),
    "relatives.ten_god_mapping": ConventionRef(
        id="relatives.ten_god_mapping",
        name="六亲十神取象（通行取法）",
        summary=(
            "男命以正财为妻、偏财为父、官杀为子女；女命以正官为夫、七杀为偏缘、"
            "食伤为子女；印星为母，比劫为同辈。"
        ),
        alternatives=("以宫位为唯一依据、不取十神",),
    ),
    "palace.four_pillar": ConventionRef(
        id="palace.four_pillar",
        name="四柱宫位定位",
        summary="年柱为祖上宫、月柱为父母宫（提纲）、日柱为夫妻宫、时柱为子女宫。",
        alternatives=(),
    ),
    "luck.direction_by_gender_year_stem": ConventionRef(
        id="luck.direction_by_gender_year_stem",
        name="大运顺逆取法",
        summary=(
            "阳年男命与阴年女命顺排，阴年男命与阳年女命逆排。"
            "顺逆与起运时刻由排盘引擎给出，本项目只做引用与解读。"
        ),
        alternatives=(),
    ),
}


# --------------------------------------------------------------------------- #
# 查询
# --------------------------------------------------------------------------- #

def get_convention(convention_id: str) -> ConventionRef | None:
    return CONVENTIONS.get(convention_id)


def all_conventions() -> tuple[ConventionRef, ...]:
    return tuple(CONVENTIONS.values())


def resolve_conventions(ids: object) -> tuple[ConventionRef, ...]:
    """把一批口径 ID 解析为口径对象。

    未知 ID 被**静默丢弃**而不是抛异常：口径是元数据，一个拼错的口径 ID
    不应该让整份报告生成失败。调用方可通过比对长度发现异常。
    """
    if not isinstance(ids, (list, tuple, set, frozenset)):
        return ()
    resolved: list[ConventionRef] = []
    seen: set[str] = set()
    for raw in ids:
        key = str(raw).strip()
        if not key or key in seen:
            continue
        ref = CONVENTIONS.get(key)
        if ref is not None:
            seen.add(key)
            resolved.append(ref)
    return tuple(resolved)


# 报告顶层免责声明中**固定列出**的口径：这是全篇都可能用到的核心口径，
# 无论本次实际触发了哪些，都应该让读者知道。
DEFAULT_REPORT_CONVENTIONS: Final[tuple[str, ...]] = (
    "strength.three_essentials",
    "yong_shen.balance_first",
    "pattern.month_command_primary",
)
