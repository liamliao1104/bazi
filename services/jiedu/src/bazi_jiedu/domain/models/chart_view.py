"""排盘结果的只读视图。

本模块只做两件事，**绝不重算任何命理规则**：

    1. **契约校验**：确认传进来的确实是排盘结果，缺什么就明确说缺什么
    2. **字段定位**：把深层嵌套的字典读成类型明确的 dataclass，
       让下游的推断规则写起来是 `view.pillars["month"].branch`，
       而不是 `data["pillars"]["month"]["branch"]` 加一堆防御性判断

为什么不做命理计算？因为排盘结果的口径由 bazi-paipan 负责。这里若重新
实现一遍十神或藏干，两份实现迟早会漂移，而且漂移得悄无声息。
宁可依赖契约，不要重复实现。
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from ..constants import (
    DAY_MASTER_LABEL,
    ELEMENT_OF_BRANCH,
    ELEMENT_OF_STEM,
    PILLAR_LABELS,
    PILLAR_ROLES,
    TEN_GOD_GROUP_OF,
)
from ..errors import InvalidChartError

__all__ = [
    "HiddenStemView",
    "PillarView",
    "CycleView",
    "AnnualView",
    "LuckStartView",
    "ChartView",
    "ALL_CAPABILITIES",
    "PILLAR_ROLES",
    "PILLAR_LABELS",
    "normalize_gender",
    "chart_fingerprint",
]

# 排盘结果可能提供的可选能力。缺失时对应章节降级，并在报告里如实标注。
ALL_CAPABILITIES: Final[frozenset[str]] = frozenset({
    "hiddenStems",    # 地支藏干（含权重）
    "tenGods",        # 天干十神
    "naYin",          # 纳音
    "starStage",      # 十二长生（星运）
    "elementWeights", # 五行力量（含藏干加权）
    "elementCounts",  # 五行计数
    "calendar",       # 历法上下文（真太阳时修正等）
    "lunar",          # 农历信息
    "luckStart",      # 起运信息
    "luckCycles",     # 大运序列
    "annualLucks",    # 流年序列
    "kongWang",       # 空亡
    "shenSha",        # 神煞
})

_GENDER_ALIASES: Final[dict[str, str]] = {
    "male": "male", "m": "male", "1": "male", "男": "male", "乾": "male", "boy": "male",
    "female": "female", "f": "female", "0": "female", "女": "female", "坤": "female",
    "girl": "female",
}


def normalize_gender(value: Any) -> str:
    """把各种写法的性别归一为 male / female。"""
    key = str(value).strip().lower()
    if key in _GENDER_ALIASES:
        return _GENDER_ALIASES[key]
    raise InvalidChartError(
        f"无法识别的性别: {value!r}",
        detail={"field": "profile.gender", "accepted": ["male", "female", "男", "女"]},
    )


# --------------------------------------------------------------------------- #
# 工具：宽松取值
# --------------------------------------------------------------------------- #

def _pick(data: Mapping[str, Any], *keys: str) -> Any:
    """按候选键名依次取值，都不存在则返回 None。

    同时接受小驼峰与下划线两种写法：契约规定是驼峰，
    但手工构造的测试数据常常写成下划线，多一层容错成本极低。
    """
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return None


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_sequence(value: Any) -> tuple[Any, ...]:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return ()


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _opt_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _opt_int(value: Any) -> int | None:
    parsed = _opt_float(value)
    return None if parsed is None else int(parsed)


def _split_element_text(text: str | None) -> str | None:
    """从形如 "金" / "火" 的文本里取五行。

    排盘结果给的已经是单字五行，这里只是防御性地处理
    "土（己）" 这类带注的写法。
    """
    if not text:
        return None
    head = text.strip()[:1]
    return head or None


# --------------------------------------------------------------------------- #
# 视图对象
# --------------------------------------------------------------------------- #

@dataclass(frozen=True, slots=True)
class HiddenStemView:
    """地支藏干的一条。"""

    stem: str
    element: str | None
    ten_god: str | None
    level: str | None
    weight: float | None

    @property
    def group(self) -> str | None:
        return TEN_GOD_GROUP_OF.get(self.ten_god or "") or None

    def to_dict(self) -> dict[str, Any]:
        return {
            "stem": self.stem,
            "element": self.element,
            "tenGod": self.ten_god,
            "level": self.level,
            "weight": self.weight,
        }

    def render(self) -> str:
        parts = [self.stem]
        if self.element:
            parts.append(self.element)
        if self.ten_god:
            parts.append(self.ten_god)
        if self.level:
            parts.append(self.level)
        if self.weight is not None:
            parts.append(f"权重{self.weight:g}")
        return f"{parts[0]}（{'，'.join(parts[1:])}）" if len(parts) > 1 else parts[0]


@dataclass(frozen=True, slots=True)
class PillarView:
    """一柱的只读视图。"""

    role: str
    gan_zhi: str
    stem: str
    branch: str
    stem_element: str | None
    branch_element: str | None
    ten_god: str | None
    na_yin: str | None
    star_stage: str | None
    self_stage: str | None
    hidden_stems: tuple[HiddenStemView, ...] = ()

    @property
    def label(self) -> str:
        return PILLAR_LABELS.get(self.role, self.role)

    @property
    def is_day(self) -> bool:
        return self.role == "day"

    @property
    def is_month(self) -> bool:
        return self.role == "month"

    @property
    def is_year(self) -> bool:
        return self.role == "year"

    @property
    def is_hour(self) -> bool:
        return self.role == "hour"

    @property
    def stem_group(self) -> str | None:
        """天干所属十神组。日柱天干即日主，单列。"""
        if self.ten_god == DAY_MASTER_LABEL:
            return DAY_MASTER_LABEL
        return TEN_GOD_GROUP_OF.get(self.ten_god or "") or None

    @property
    def hidden_groups(self) -> tuple[str, ...]:
        return tuple(g for g in (h.group for h in self.hidden_stems) if g)

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "label": self.label,
            "ganZhi": self.gan_zhi,
            "stem": self.stem,
            "branch": self.branch,
            "stemElement": self.stem_element,
            "branchElement": self.branch_element,
            "tenGod": self.ten_god,
            "naYin": self.na_yin,
            "starStage": self.star_stage,
            "selfStage": self.self_stage,
            "hiddenStems": [h.to_dict() for h in self.hidden_stems],
        }


@dataclass(frozen=True, slots=True)
class CycleView:
    """一步大运。"""

    index: int
    gan_zhi: str
    ten_god: str | None
    star_stage: str | None
    start_age: int | None
    end_age: int | None
    start_year: int | None
    end_year: int | None

    @property
    def stem_element(self) -> str | None:
        return ELEMENT_OF_STEM.get(self.gan_zhi[:1]) if self.gan_zhi else None

    @property
    def group(self) -> str | None:
        return TEN_GOD_GROUP_OF.get(self.ten_god or "") or None

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "ganZhi": self.gan_zhi,
            "tenGod": self.ten_god,
            "starStage": self.star_stage,
            "startAge": self.start_age,
            "endAge": self.end_age,
            "startYear": self.start_year,
            "endYear": self.end_year,
        }


@dataclass(frozen=True, slots=True)
class AnnualView:
    """一年流年。"""

    year: int
    age: int | None
    gan_zhi: str
    ten_god: str | None
    star_stage: str | None
    na_yin: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "year": self.year,
            "age": self.age,
            "ganZhi": self.gan_zhi,
            "tenGod": self.ten_god,
            "starStage": self.star_stage,
            "naYin": self.na_yin,
        }


@dataclass(frozen=True, slots=True)
class LuckStartView:
    """起运信息。"""

    direction: str | None
    direction_label: str | None
    years: int | None
    months: int | None
    days: int | None
    start_year: int | None
    start_age: int | None
    start_age_real: int | None
    description: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "direction": self.direction,
            "directionLabel": self.direction_label,
            "years": self.years,
            "months": self.months,
            "days": self.days,
            "startYear": self.start_year,
            "startAge": self.start_age,
            "startAgeReal": self.start_age_real,
            "description": self.description,
        }


@dataclass(frozen=True, slots=True)
class ChartView:
    """排盘结果的完整只读视图。"""

    eight_characters: str
    day_master: str
    day_master_element: str
    gender: str
    pillars: Mapping[str, PillarView]
    element_weights: Mapping[str, float] = field(default_factory=dict)
    element_counts: Mapping[str, int] = field(default_factory=dict)
    calendar: Mapping[str, Any] = field(default_factory=dict)
    lunar: Mapping[str, Any] | None = None
    luck_start: LuckStartView | None = None
    luck_cycles: tuple[CycleView, ...] = ()
    annual_lucks: tuple[AnnualView, ...] = ()
    extras: Mapping[str, Any] = field(default_factory=dict)
    raw: Mapping[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------ 基础属性 --
    @property
    def ordered_pillars(self) -> tuple[PillarView, ...]:
        return tuple(self.pillars[role] for role in PILLAR_ROLES if role in self.pillars)

    @property
    def is_male(self) -> bool:
        return self.gender == "male"

    @property
    def gender_label(self) -> str:
        return "男" if self.is_male else "女"

    def pillar(self, role: str) -> PillarView:
        try:
            return self.pillars[role]
        except KeyError as exc:  # pragma: no cover - 契约校验已挡住
            raise InvalidChartError(
                f"排盘结果缺少 {role} 柱", detail={"field": f"pillars.{role}"}
            ) from exc

    @property
    def month_pillar(self) -> PillarView:
        return self.pillar("month")

    @property
    def day_pillar(self) -> PillarView:
        return self.pillar("day")

    @property
    def month_branch_element(self) -> str | None:
        """月令五行 —— 旺衰判定的第一依据。"""
        return self.month_pillar.branch_element or ELEMENT_OF_BRANCH.get(self.month_pillar.branch)

    # -------------------------------------------------------------- 指纹 --
    @property
    def fingerprint(self) -> str:
        """命盘指纹：**不含任何个人身份信息**。

        刻意只取「八字 + 性别 + 首步大运干支 + 起运年份」四项：

            - 八字决定全局结构
            - 性别与大运顺逆相关
            - 首步大运与起运年份把大运序列钉死，避免不同排盘口径下的
              大运差异被误判为同一命盘

        不取出生时间、出生地点、姓名，因此这个指纹可以安全地写进
        日志、任务表与缓存键 —— 反向推算不出任何个人隐私。
        """
        first_cycle = self.luck_cycles[0].gan_zhi if self.luck_cycles else ""
        start_year = ""
        if self.luck_start is not None and self.luck_start.start_year is not None:
            start_year = str(self.luck_start.start_year)
        return chart_fingerprint(
            eight_characters=self.eight_characters,
            gender=self.gender,
            first_luck_gan_zhi=first_cycle,
            luck_start_year=start_year,
        )

    # ---------------------------------------------------------- 数据完备性 --
    def capabilities(self) -> frozenset[str]:
        """本次排盘结果实际提供了哪些可选能力。"""
        found: set[str] = set()
        if all(p.hidden_stems for p in self.ordered_pillars):
            found.add("hiddenStems")
        if all(p.ten_god for p in self.ordered_pillars):
            found.add("tenGods")
        if all(p.na_yin for p in self.ordered_pillars):
            found.add("naYin")
        if all(p.star_stage for p in self.ordered_pillars):
            found.add("starStage")
        if self.element_weights:
            found.add("elementWeights")
        if self.element_counts:
            found.add("elementCounts")
        if self.calendar:
            found.add("calendar")
        if self.lunar:
            found.add("lunar")
        if self.luck_start is not None:
            found.add("luckStart")
        if self.luck_cycles:
            found.add("luckCycles")
        if self.annual_lucks:
            found.add("annualLucks")
        if _as_mapping(self.extras.get("kongWang")):
            found.add("kongWang")
        if _as_mapping(self.extras.get("shenSha")):
            found.add("shenSha")
        return frozenset(found)

    def missing_capabilities(self) -> tuple[str, ...]:
        return tuple(sorted(ALL_CAPABILITIES - self.capabilities()))

    # -------------------------------------------------------------- 序列化 --
    def summary_dict(self) -> dict[str, Any]:
        return {
            "eightCharacters": self.eight_characters,
            "dayMaster": self.day_master,
            "dayMasterElement": self.day_master_element,
            "gender": self.gender,
            "genderLabel": self.gender_label,
            "elementWeights": dict(self.element_weights),
            "elementCounts": dict(self.element_counts),
        }


# --------------------------------------------------------------------------- #
# 构造与校验
# --------------------------------------------------------------------------- #

_REQUIRED_PILLAR_FIELDS: Final[tuple[str, ...]] = ("ganZhi", "stem", "branch")


def chart_fingerprint(
    *,
    eight_characters: str,
    gender: str,
    first_luck_gan_zhi: str,
    luck_start_year: str,
) -> str:
    """计算命盘指纹。

    单独抽成函数（而不是只在 ChartView 里算），是为了让测试能直接
    验证「同八字不同出生时间 → 同一指纹」这条不变量。
    """
    material = "|".join([eight_characters, gender, first_luck_gan_zhi, luck_start_year])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _build_hidden_stems(raw: Any) -> tuple[HiddenStemView, ...]:
    items: list[HiddenStemView] = []
    for entry in _as_sequence(raw):
        data = _as_mapping(entry)
        if not data:
            continue
        stem = _opt_str(_pick(data, "stem", "gan", "天干"))
        if not stem:
            continue
        element = _split_element_text(_opt_str(_pick(data, "element", "wuXing", "五行")))
        items.append(
            HiddenStemView(
                stem=stem,
                element=element or ELEMENT_OF_STEM.get(stem),
                ten_god=_opt_str(_pick(data, "tenGod", "ten_god", "十神")),
                level=_opt_str(_pick(data, "level", "cangLevel", "层次")),
                weight=_opt_float(_pick(data, "weight", "权重")),
            )
        )
    return tuple(items)


def _build_pillar(role: str, raw: Any) -> PillarView:
    data = _as_mapping(raw)
    gan_zhi = _opt_str(_pick(data, "ganZhi", "gan_zhi", "gz", "干支")) or ""
    stem = _opt_str(_pick(data, "stem", "gan", "天干")) or (gan_zhi[:1] or "")
    branch = _opt_str(_pick(data, "branch", "zhi", "地支")) or (gan_zhi[1:2] or "")
    return PillarView(
        role=role,
        gan_zhi=gan_zhi or f"{stem}{branch}",
        stem=stem,
        branch=branch,
        stem_element=_split_element_text(_opt_str(_pick(data, "stemElement", "stem_element")))
        or ELEMENT_OF_STEM.get(stem),
        branch_element=_split_element_text(_opt_str(_pick(data, "branchElement", "branch_element")))
        or ELEMENT_OF_BRANCH.get(branch),
        ten_god=_opt_str(_pick(data, "tenGod", "ten_god", "十神")),
        na_yin=_opt_str(_pick(data, "naYin", "na_yin", "纳音")),
        star_stage=_opt_str(_pick(data, "starStage", "star_stage", "星运")),
        self_stage=_opt_str(_pick(data, "selfStage", "self_stage", "自坐")),
        hidden_stems=_build_hidden_stems(_pick(data, "hiddenStems", "hidden_stems", "藏干")),
    )


def _build_luck_start(raw: Any) -> LuckStartView | None:
    data = _as_mapping(raw)
    if not data:
        return None
    return LuckStartView(
        direction=_opt_str(_pick(data, "direction", "顺逆")),
        direction_label=_opt_str(_pick(data, "directionLabel", "direction_label")),
        years=_opt_int(_pick(data, "years")),
        months=_opt_int(_pick(data, "months")),
        days=_opt_int(_pick(data, "days")),
        start_year=_opt_int(_pick(data, "startYear", "start_year")),
        start_age=_opt_int(_pick(data, "startAge", "start_age")),
        start_age_real=_opt_int(_pick(data, "startAgeReal", "start_age_real")),
        description=_opt_str(_pick(data, "description")),
    )


def _build_cycles(raw: Any) -> tuple[CycleView, ...]:
    items: list[CycleView] = []
    for position, entry in enumerate(_as_sequence(raw), start=1):
        data = _as_mapping(entry)
        if not data:
            continue
        items.append(
            CycleView(
                index=_opt_int(_pick(data, "index")) or position,
                gan_zhi=_opt_str(_pick(data, "ganZhi", "gan_zhi")) or "",
                ten_god=_opt_str(_pick(data, "tenGod", "ten_god")),
                star_stage=_opt_str(_pick(data, "starStage", "star_stage")),
                start_age=_opt_int(_pick(data, "startAge", "start_age")),
                end_age=_opt_int(_pick(data, "endAge", "end_age")),
                start_year=_opt_int(_pick(data, "startYear", "start_year")),
                end_year=_opt_int(_pick(data, "endYear", "end_year")),
            )
        )
    return tuple(items)


def _build_annuals(raw: Any) -> tuple[AnnualView, ...]:
    items: list[AnnualView] = []
    for entry in _as_sequence(raw):
        data = _as_mapping(entry)
        if not data:
            continue
        year = _opt_int(_pick(data, "year"))
        if year is None:
            continue
        items.append(
            AnnualView(
                year=year,
                age=_opt_int(_pick(data, "age")),
                gan_zhi=_opt_str(_pick(data, "ganZhi", "gan_zhi")) or "",
                ten_god=_opt_str(_pick(data, "tenGod", "ten_god")),
                star_stage=_opt_str(_pick(data, "starStage", "star_stage")),
                na_yin=_opt_str(_pick(data, "naYin", "na_yin")),
            )
        )
    return tuple(items)


def _validate(data: Mapping[str, Any]) -> None:
    """契约校验：一次性收集**全部**缺失项，而不是遇到第一个就抛。

    一次给全，调用方修一轮就够了；只报第一条会让人反复试错。
    """
    missing: list[str] = []

    pillars = _as_mapping(data.get("pillars"))
    if not pillars:
        missing.append("pillars")
    else:
        for role in PILLAR_ROLES:
            pillar = _as_mapping(pillars.get(role))
            if not pillar:
                missing.append(f"pillars.{role}")
                continue
            for field_name in _REQUIRED_PILLAR_FIELDS:
                if not _opt_str(_pick(pillar, field_name)):
                    missing.append(f"pillars.{role}.{field_name}")

    summary = _as_mapping(data.get("summary"))
    for field_name in ("eightCharacters", "dayMaster", "dayMasterElement"):
        if not _opt_str(_pick(summary, field_name)):
            missing.append(f"summary.{field_name}")

    profile = _as_mapping(data.get("profile"))
    if _pick(profile, "gender", "sex") is None:
        missing.append("profile.gender")

    if missing:
        raise InvalidChartError(
            "排盘结果缺少必需字段，请确认传入的是 bazi-paipan POST /v1/charts 的完整响应体",
            detail={
                "missing": missing,
                "hint": "契约见 docs/api-contract.md 第 2 节",
                "receivedKeys": sorted(str(k) for k in data),
            },
        )


def chart_view_from_dict(data: Mapping[str, Any]) -> ChartView:
    """把排盘 JSON 读成 `ChartView`。不合法时抛 `InvalidChartError`。"""
    if not isinstance(data, Mapping):
        raise InvalidChartError(
            f"chart 必须是对象，收到 {type(data).__name__}",
            detail={"field": "chart", "receivedType": type(data).__name__},
        )

    _validate(data)

    raw_pillars = _as_mapping(data["pillars"])
    pillars = {role: _build_pillar(role, raw_pillars.get(role)) for role in PILLAR_ROLES}

    summary = _as_mapping(data.get("summary"))
    profile = _as_mapping(data.get("profile"))

    weights: dict[str, float] = {}
    raw_weights = _as_mapping(_pick(summary, "elementWeights", "element_weights"))
    for name, value in raw_weights.items():
        parsed = _opt_float(value)
        if parsed is not None:
            weights[str(name)] = parsed

    counts: dict[str, int] = {}
    raw_counts = _as_mapping(_pick(summary, "elementDistribution", "element_distribution"))
    for name, value in raw_counts.items():
        parsed = _opt_int(value)
        if parsed is not None:
            counts[str(name)] = parsed

    return ChartView(
        eight_characters=_opt_str(_pick(summary, "eightCharacters")) or "",
        day_master=_opt_str(_pick(summary, "dayMaster")) or pillars["day"].stem,
        day_master_element=_opt_str(_pick(summary, "dayMasterElement")) or "",
        gender=normalize_gender(_pick(profile, "gender", "sex")),
        pillars=pillars,
        element_weights=weights,
        element_counts=counts,
        calendar=_as_mapping(data.get("calendar")),
        lunar=_as_mapping(_pick(profile, "lunar")) or None,
        luck_start=_build_luck_start(data.get("luckStart")),
        luck_cycles=_build_cycles(data.get("luckCycles")),
        annual_lucks=_build_annuals(data.get("annualLucks")),
        extras=_as_mapping(data.get("extras")),
        raw=data,
    )
