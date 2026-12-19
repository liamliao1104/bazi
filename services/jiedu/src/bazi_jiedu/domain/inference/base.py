"""推断规则协议与注册表。

设计动机：事实之间存在依赖（判旺衰要用藏干，取用神要用旺衰），
但这些依赖关系如果靠"调用顺序"隐式维护，加一条新规则就会踩到别人。

因此每条规则**显式声明** `requires`，注册表在启动时做拓扑排序，
顺带检测环。于是：

    - 新增规则只写一个类 + 注册，不改既有代码
    - 依赖关系是数据，不是约定，改错了立刻报错而不是算出错结果
    - 规则可单独单测，不依赖整个管线
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, ClassVar, Protocol, runtime_checkable

from ..conventions import DEFAULT_REPORT_CONVENTIONS, ConventionRef, resolve_conventions
from ..errors import JieduError
from ..models.chart_view import ChartView
from ..models.evidence import Basis, EvidenceBundle, Fact, FactTable

__all__ = [
    "InferenceRule",
    "InferenceContext",
    "InferenceRegistry",
    "make_fact",
    "DERIVED_SOURCE_PREFIX",
]

# 派生型事实的 source 前缀。约定：`rule:<规则ID>`
DERIVED_SOURCE_PREFIX = "rule:"


def make_fact(
    fact_id: str,
    label: str,
    value: Any,
    *,
    source: str,
    basis: Iterable[Basis] = (),
    convention: str | None = None,
    derived: bool = True,
    usable: bool = True,
) -> Fact:
    """构造事实的便捷函数。

    统一走这里的好处：`confidence` 不会被漏填，派生型事实的 source
    也不会忘记加 `rule:` 前缀 —— 而这两个字段是"可追溯"承诺的兑现方式。

    `usable=False` 用于"结构存在、内容为空"的事实（见 `Fact.usable`）。
    默认 True 是对的：绝大多数事实要么产出、要么根本不产出，
    只有少数需要额外声明"我产出了，但里面没东西"。
    """
    if derived and not source.startswith(DERIVED_SOURCE_PREFIX):
        source = f"{DERIVED_SOURCE_PREFIX}{source}"
    return Fact(
        id=fact_id,
        label=label,
        value=value,
        source=source,
        basis=tuple(basis),
        convention=convention,
        confidence="derived" if derived else "exact",
        usable=usable,
    )


@runtime_checkable
class InferenceRule(Protocol):
    """一条确定性推断规则。"""

    key: ClassVar[str]
    """规则 ID，同时用作 `requires` 的引用名与事实 source 的后缀。"""

    label: ClassVar[str]
    """中文名，用于日志与排障。"""

    requires: ClassVar[tuple[str, ...]]
    """依赖的其它规则 key。注册表据此拓扑排序。"""

    convention: ClassVar[str | None]
    """本规则所依据的口径 ID。无流派分歧的规则填 None。"""

    required_capabilities: ClassVar[tuple[str, ...]]
    """需要排盘结果提供的能力。缺失时本规则被跳过并记入 unsupported。"""

    requires_derived: ClassVar[tuple[str, ...]]
    """依赖的**派生事实** ID。缺失时本规则被跳过（区别于 requires 的规则级依赖）。"""

    def run(self, ctx: InferenceContext) -> None:
        """执行推断，通过 `ctx.put()` 写入事实。"""


@dataclass(frozen=True, slots=True)
class _SkippedRule:
    key: str
    label: str
    reason: str


class InferenceContext:
    """推断过程的上下文。

    规则从这里拿到视图与已产出的事实，也在这里登记"这条规则没跑成"。
    登记很重要 —— 它会一路流到报告的 `meta.missingFacts` 与提示词，
    让模型知道哪些维度不能讲，从源头上堵住编造。
    """

    __slots__ = ("view", "facts", "capabilities", "skipped", "now")

    def __init__(self, view: ChartView, capabilities: frozenset[str], now: datetime) -> None:
        self.view = view
        self.facts = FactTable()
        self.capabilities = capabilities
        self.skipped: list[_SkippedRule] = []
        # 时间通过依赖注入而非直接调 datetime.now()：
        # 大运定位、流年区间都依赖"现在"，注入后测试可固定时间、结果可复现。
        self.now = now

    # -------------------------------------------------------------- 能力 --
    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    def skip(self, rule: InferenceRule, reason: str) -> None:
        self.skipped.append(_SkippedRule(key=rule.key, label=rule.label, reason=reason))

    # -------------------------------------------------------------- 事实 --
    def put(self, fact: Fact) -> None:
        self.facts.put(fact)

    def get(self, fact_id: str) -> Fact | None:
        return self.facts.get(fact_id)

    def require(self, fact_id: str) -> Fact:
        return self.facts.require(fact_id)

    def value_of(self, fact_id: str, default: Any = None) -> Any:
        fact = self.facts.get(fact_id)
        return default if fact is None else fact.value


class InferenceRegistry:
    """推断规则注册表。"""

    def __init__(self, rules: Iterable[InferenceRule] = ()) -> None:
        self._rules: dict[str, InferenceRule] = {}
        for rule in rules:
            self.register(rule)

    # -------------------------------------------------------------- 注册 --
    def register(self, rule: InferenceRule) -> None:
        if rule.key in self._rules:
            raise JieduError(f"推断规则 {rule.key!r} 重复注册")
        self._rules[rule.key] = rule

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(r.key for r in self.ordered())

    def rules(self) -> tuple[InferenceRule, ...]:
        return self.ordered()

    # ------------------------------------------------------------ 拓扑排序 --
    def ordered(self) -> tuple[InferenceRule, ...]:
        """按依赖关系拓扑排序。

        用 Kahn 算法而非递归 DFS，是为了能把"环"这条错误消息做好 ——
        一旦有人写出 A 依赖 B、B 依赖 A 的规则，这里立刻报错，
        而不是在运行时表现为"某条事实莫名其妙不存在"。
        """
        pending = dict(self._rules)
        resolved: list[InferenceRule] = []
        done: set[str] = set()

        while pending:
            ready = [
                key for key, rule in pending.items()
                if all(dep in done or dep not in self._rules for dep in rule.requires)
            ]
            if not ready:
                cycle = "、".join(sorted(pending))
                raise JieduError(f"推断规则之间存在循环依赖，无法排序：{cycle}")
            for key in sorted(ready):
                resolved.append(pending.pop(key))
                done.add(key)
        return tuple(resolved)

    # -------------------------------------------------------------- 执行 --
    def run(self, view: ChartView, *, now: datetime | None = None) -> EvidenceBundle:
        """执行全部规则，产出证据包。"""
        moment = now or datetime.now().astimezone()
        ctx = InferenceContext(view, view.capabilities(), moment)
        for rule in self.ordered():
            self._run_one(rule, ctx)
        return self._freeze(ctx)

    # ------------------------------------------------------------ 内部 --
    @staticmethod
    def _run_one(rule: InferenceRule, ctx: InferenceContext) -> None:
        missing_caps = [
            name for name in getattr(rule, "required_capabilities", ()) if not ctx.has(name)
        ]
        if missing_caps:
            ctx.skip(rule, f"排盘结果未提供：{'、'.join(missing_caps)}")
            return

        missing_facts = [
            fact_id for fact_id in getattr(rule, "requires_derived", ()) if not ctx.facts.has(fact_id)
        ]
        if missing_facts:
            ctx.skip(rule, f"前置事实不可用：{'、'.join(missing_facts)}")
            return

        rule.run(ctx)

    @staticmethod
    def _freeze(ctx: InferenceContext) -> EvidenceBundle:
        facts = ctx.facts.as_mapping()

        # 口径清单：事实自报 + 全篇核心口径，去重后解析成口径对象
        ids: list[str] = list(DEFAULT_REPORT_CONVENTIONS)
        for _, fact in ctx.facts.items():
            if fact.convention:
                ids.append(fact.convention)
        resolved: tuple[ConventionRef, ...] = resolve_conventions(tuple(dict.fromkeys(ids)))

        return EvidenceBundle(
            chart_fingerprint=ctx.view.fingerprint,
            generated_at=ctx.now,
            facts=facts,
            missing=ctx.view.missing_capabilities(),
            unsupported=tuple(sorted(f"{s.label}（{s.reason}）" for s in ctx.skipped)),
            conventions=tuple(ref.id for ref in resolved),
        )


def default_registry() -> InferenceRegistry:
    """组合根：装配全部内置推断规则。

    装配写在函数内而不是模块顶层，是为了让 `inference` 包的各模块
    可以互相独立导入，避免模块级循环。
    """
    from .elements import ElementStrengthRule
    from .foundation import CalendarRule, ExtrasRule, PillarsRule
    from .luck import LuckRule
    from .palace import PalaceRule
    from .relations import RelationsRule
    from .strength import StrengthRule
    from .ten_god_pattern import PatternRule, TenGodsRule
    from .yong_shen import YongShenRule

    return InferenceRegistry(
        [
            PillarsRule(),
            CalendarRule(),
            ExtrasRule(),
            ElementStrengthRule(),
            RelationsRule(),
            TenGodsRule(),
            StrengthRule(),
            PatternRule(),
            YongShenRule(),
            PalaceRule(),
            LuckRule(),
        ]
    )


# 便于测试与外部定制：注册表本身可注入，规则可替换。
RuleFactory = Callable[[], InferenceRule]
