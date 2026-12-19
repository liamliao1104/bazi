"""章节插件协议与注册表。

与 `bazi-paipan` 的 `Analyzer` 插件思想一致：**新增一个解读维度 = 写一个
章节类 + 注册，不改既有代码**。

一个章节要回答四个问题：

    1. 我讲什么（`goal`）
    2. 我需要哪些事实（`fact_ids`；少了我就不出结论，`required_facts`）
    3. 我有哪些额外约束（`constraints`，如"禁止推荐具体行业"）
    4. 我要额外补充什么上下文（`extra_context`，默认无）

前三个问题用类属性声明，第四个用方法覆写。注册表把它们收集起来，
服务层、路由层、CLI、渲染层、Web 页都从这里发现章节 ——
所以注册一个新章节，`GET /v1/sections` 与报告结构会自动跟上。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol, runtime_checkable

from ..errors import UnsupportedSectionError
from ..models.chart_view import ChartView
from ..models.evidence import EvidenceBundle, Fact

__all__ = [
    "SectionContext",
    "ReadingSection",
    "BaseSection",
    "SectionRegistry",
    "compute_layers",
    "default_registry",
    "resolve_section_set",
    "section_set_key",
]


@dataclass(frozen=True, slots=True)
class SectionContext:
    """组装提示词时需要的上下文。"""

    chart: ChartView
    bundle: EvidenceBundle
    audience: str
    length: str
    section_set: str
    """本次用的章节集 key。

    刻意**不给默认值**：它是"这次报告用的是哪套讲法"的唯一凭据，
    语气、篇幅预期、章节归属都从它推。给个默认值的话，漏传的那处
    会安静地拿到默认语气 —— 报告内容全对、口吻不对，没有任何信号。
    必填则漏传当场 TypeError。
    """
    """前序章节的结论摘要（只传 summary，不传全文，用于控制 token）。"""
    prior_summaries: Mapping[str, str] = field(default_factory=dict)
    show_verdicts: bool = True
    include_terms: bool = True

    def facts(self, fact_ids: tuple[str, ...]) -> tuple[Fact, ...]:
        return self.bundle.slice(fact_ids)

    def available_ids(self, fact_ids: tuple[str, ...]) -> tuple[str, ...]:
        tokens: list[str] = []
        for fact in self.bundle.slice(fact_ids):
            tokens.append(fact.id)
            tokens.extend(fact.basis_ids())
        return tuple(tokens)


@runtime_checkable
class ReadingSection(Protocol):
    """一个解读章节。"""

    key: ClassVar[str]
    label: ClassVar[str]
    order: ClassVar[int]
    goal: ClassVar[str]
    fact_ids: ClassVar[tuple[str, ...]]
    required_facts: ClassVar[tuple[str, ...]]
    constraints: ClassVar[tuple[str, ...]]
    convention: ClassVar[str | None]
    terms_hint: ClassVar[tuple[str, ...]]
    prior_sections: ClassVar[tuple[str, ...]]

    def extra_context(self, ctx: SectionContext) -> str:
        """本节特有的补充说明（可选，默认返回空串）。"""


class BaseSection:
    """章节基类。子类通常只需要声明类属性。

    提供默认的 `extra_context`（空）与 `describe`，让子类保持极薄 ——
    章节是"配置"，不是"逻辑"。真正的逻辑在推断引擎里，
    章节只负责挑选事实、提出约束。
    """

    key: ClassVar[str] = ""
    label: ClassVar[str] = ""
    order: ClassVar[int] = 0
    goal: ClassVar[str] = ""
    fact_ids: ClassVar[tuple[str, ...]] = ()
    required_facts: ClassVar[tuple[str, ...]] = ()
    constraints: ClassVar[tuple[str, ...]] = ()
    convention: ClassVar[str | None] = None
    terms_hint: ClassVar[tuple[str, ...]] = ()

    prior_sections: ClassVar[tuple[str, ...]] = ()
    """本节的叙述需要参考哪些前序章节的结论。

    这不是"数据依赖"（事实来自推断引擎，与章节无关），
    而是**叙述依赖**：先讲了五行旺衰，再讲用神，读者才跟得上。
    生成策略据此分层并发：同层并行，层间串行，并把前序章节的
    结论摘要注入提示词。声明得越准确，并发收益越大、叙述也越连贯。
    """

    def extra_context(self, ctx: SectionContext) -> str:  # noqa: ARG002 - 默认无补充
        return ""

    def describe(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.label,
            "order": self.order,
            "goal": self.goal,
            "factDeps": list(self.fact_ids),
            "requiredFacts": list(self.required_facts),
            "priorSections": list(self.prior_sections),
            "constraints": list(self.constraints),
            "convention": self.convention,
        }


def compute_layers(sections: Iterable[ReadingSection]) -> tuple[tuple[ReadingSection, ...], ...]:
    """按 `prior_sections` 把章节分成若干层：同层可并发，层间串行。

    层号取"最长路径深度"而不是简单的一遍扫描 —— 一遍扫描在链式依赖
    （A→B→C）下会把 C 错误地与 A 分到同一层，导致 C 读不到 B 的结论。
    最长路径能保证任意章节的层号严格大于其全部前序章节。
    """
    ordered = list(sections)
    by_key = {s.key: s for s in ordered}
    depth: dict[str, int] = {}

    def resolve(key: str) -> int:
        if key in depth:
            return depth[key]
        depth[key] = 0  # 先占位，防环导致的无限递归
        section = by_key[key]
        value = 0
        for prior in getattr(section, "prior_sections", ()):
            if prior in by_key:
                value = max(value, resolve(prior) + 1)
        depth[key] = value
        return value

    for section in ordered:
        resolve(section.key)

    buckets: dict[int, list[ReadingSection]] = {}
    for section in ordered:
        buckets.setdefault(depth.get(section.key, 0), []).append(section)
    return tuple(
        tuple(sorted(buckets[level], key=lambda s: (s.order, s.key)))
        for level in sorted(buckets)
    )


class SectionRegistry:
    """章节注册表。"""

    def __init__(self, sections: Iterable[ReadingSection] = ()) -> None:
        self._sections: dict[str, ReadingSection] = {}
        for section in sections:
            self.register(section)

    def register(self, section: ReadingSection) -> None:
        if section.key in self._sections:
            raise UnsupportedSectionError(f"章节 {section.key!r} 重复注册")
        if not section.key:
            raise UnsupportedSectionError("章节必须有 key")
        self._sections[section.key] = section

    # -------------------------------------------------------------- 查询 --
    def get(self, key: str) -> ReadingSection:
        section = self._sections.get(key)
        if section is None:
            raise UnsupportedSectionError(
                f"未实现的章节: {key!r}",
                detail={"known": list(self.keys()), "hint": "从 GET /v1/sections 获取合法取值"},
            )
        return section

    def has(self, key: str) -> bool:
        return key in self._sections

    def keys(self) -> tuple[str, ...]:
        return tuple(s.key for s in self.ordered())

    def ordered(self) -> tuple[ReadingSection, ...]:
        return tuple(sorted(self._sections.values(), key=lambda s: (s.order, s.key)))

    def select(self, keys: Iterable[str] | None) -> tuple[ReadingSection, ...]:
        """按请求挑选章节。顺序始终按 `order`，与调用方传入的顺序无关。

        顺序不敏感是刻意的：章节之间有依赖（用神依赖五行与十神），
        顺序必须由服务端决定，不能让调用方打乱。

        **`keys=None` 返回全部已注册章节 —— 注意这是三套章节集的并集。**
        ADR-19 / ADR-20 之后这个语义变得危险：以前"全部"就是 6 节，
        现在是 16 节。服务层因此**必须传 `request.section_keys`**（它已经按
        读者类型解析成具体的一集），只有明确想要"所有维度都要"的场景才传 None。
        传 `request.sections`（可能为 None）会让默认请求生成两套以上的章节，
        是一次静默的翻倍。
        """
        if keys is None:
            return self.ordered()
        selected = {self.get(str(k).strip()).key for k in keys if str(k).strip()}
        if not selected:
            return self.ordered()
        return tuple(s for s in self.ordered() if s.key in selected)

    def describe_all(self) -> list[dict[str, Any]]:
        return [
            s.describe() if isinstance(s, BaseSection) else {
                "key": s.key, "title": s.label, "order": s.order, "goal": s.goal,
                "factDeps": list(s.fact_ids),
                "requiredFacts": list(s.required_facts),
                "constraints": list(s.constraints),
                "convention": s.convention,
            }
            for s in self.ordered()
        ]


def default_registry() -> SectionRegistry:
    """组合根：装配全部内置章节。

    这里装的是**全部章节集的并集**（ADR-19 / ADR-20）—— 注册表是全集，
    `SECTION_SETS` 才是"哪一套包含哪些节"。分开的理由：
    显式传 `sections` 时允许跨集取用，所以 registry 必须知道全部章节，
    不能只装某一套。
    """
    from .elements import ElementsSection
    from .fun_love_family import FunLoveFamilySection
    from .fun_persona import FunPersonaSection
    from .fun_study_career import FunStudyCareerSection
    from .fun_trend import FunTrendSection
    from .life_blueprint import LifeBlueprintSection
    from .life_career import LifeCareerSection
    from .life_character import LifeCharacterSection
    from .life_energy import LifeEnergySection
    from .life_relations import LifeRelationsSection
    from .life_stages import LifeStagesSection
    from .luck_overview import LuckOverviewSection
    from .overview import OverviewSection
    from .relatives import RelativesSection
    from .ten_gods import TenGodsSection
    from .yong_shen import YongShenSection

    return SectionRegistry(
        [
            OverviewSection(),
            ElementsSection(),
            TenGodsSection(),
            YongShenSection(),
            RelativesSection(),
            LuckOverviewSection(),
            LifeBlueprintSection(),
            LifeCharacterSection(),
            LifeEnergySection(),
            LifeCareerSection(),
            LifeRelationsSection(),
            LifeStagesSection(),
            FunPersonaSection(),
            FunStudyCareerSection(),
            FunLoveFamilySection(),
            FunTrendSection(),
        ]
    )


def resolve_section_set(audience: str) -> tuple[str, ...]:
    """按读者类型取默认章节集（ADR-19b）。

    与 `select()` 的分工：这里只回答"默认要哪几节"，
    至于这几节是否真的注册了、顺序怎么排，仍由注册表决定。

    未知 audience 回落到默认读者类型，**不报错** ——
    读者类型是软选项，它的作用只是"挑一套更合适的讲法"，
    为它让整个请求失败是过度反应。
    """
    from ..constants import AUDIENCE_SECTION_SET, DEFAULT_AUDIENCE, SECTION_SETS

    set_key = AUDIENCE_SECTION_SET.get(audience, AUDIENCE_SECTION_SET[DEFAULT_AUDIENCE])
    return SECTION_SETS[set_key]


def section_set_key(audience: str) -> str:
    """读者类型对应的章节集 key（供接口层如实暴露当前用的是哪一套）。"""
    from ..constants import AUDIENCE_SECTION_SET, DEFAULT_AUDIENCE

    return AUDIENCE_SECTION_SET.get(audience, AUDIENCE_SECTION_SET[DEFAULT_AUDIENCE])
