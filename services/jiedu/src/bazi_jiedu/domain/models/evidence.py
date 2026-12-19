"""证据包：事实（Fact）与依据（Basis）。

这是整个项目**可信度的物质基础**，也是与普通"AI 算命"最本质的区别。

普通做法是把排盘结果整段丢给模型，让模型自己算、自己说 —— 结果是：
模型算错了你不知道，模型编造依据你也不知道。

本项目的做法是：

    事实（Fact）  = Python 算出来的、有明确来源的一个判断
    依据（Basis） = 支撑该判断的一条理由，含"是否成立"与规则出处

于是"展示推导过程"就不再是一句口号 —— 依据是**算出来**的，
不是**编出来**的；推理步骤还必须回头引用这些依据的 ID，
引用不存在的 ID 会被服务端判为幻觉并触发重试。

两条不变量：

    1. 每个 Fact 都能追溯来源（`source` 是 chart 字段路径或规则 ID）
    2. 有流派分歧的 Fact 必须挂 `convention`
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Final

from ..redaction import scrub_text, scrub_value
from .chart_view import ChartView

__all__ = [
    "Confidence",
    "EXACT",
    "DERIVED",
    "Basis",
    "Fact",
    "FactTable",
    "EvidenceBundle",
]

# 事实的置信来源标记
EXACT: Final[str] = "exact"        # 直接引用排盘结果，无推导
DERIVED: Final[str] = "derived"    # 由本项目规则推导
Confidence = str


@dataclass(frozen=True, slots=True)
class Basis:
    """一条依据。

    设计要点在 `holds` 字段：把"依据是否成立"显式化，而不是只给
    成立的依据。因为对新手来说，"为什么判你身弱"最直观的讲法就是
    把三条依据逐条摆出来，标上哪条成立、哪条不成立 —— 这比只报
    结论有说服力得多，也让模型有现成的叙事骨架可用。
    """

    type: str                       # 依据类别：得令 / 得地 / 得势 / 月令本气 ...
    holds: bool                     # 该依据是否成立
    detail: str                     # 中文说明，直接展示
    source: str                     # 溯源：规则 ID 或 chart 字段路径
    weight: float | None = None     # 在量化判定中的贡献
    convention: str | None = None   # 该条依据所依据的口径 ID

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": self.type,
            "holds": self.holds,
            "detail": self.detail,
            "source": self.source,
        }
        if self.weight is not None:
            payload["weight"] = round(self.weight, 4)
        if self.convention:
            payload["convention"] = self.convention
        return payload

    def render(self) -> str:
        mark = "成立" if self.holds else "不成立"
        tail = f"（{self.source}）" if self.source else ""
        return f"{self.type}：{mark} — {self.detail}{tail}"

    def redacted(self) -> Basis:
        """脱敏副本：擦掉说明里的绝对日期/时刻。

        保留 `type` / `source` / `weight` —— 它们是推导过程的骨架，
        去掉就不成其为"依据"了。
        """
        return replace(self, detail=scrub_text(self.detail))


@dataclass(frozen=True, slots=True)
class Fact:
    """一条确定性事实。"""

    id: str
    label: str
    value: Any
    source: str
    basis: tuple[Basis, ...] = ()
    convention: str | None = None
    confidence: Confidence = EXACT
    usable: bool = True
    """这条事实是否**真的有内容可用**。

    与"事实是否存在"是两件事。有些事实的结构恒在、内容却可能为空：
    `luck.annuals` 取的是"当前年 ± 窗口"的流年，而排盘结果默认只排
    出生年起 10 个流年 —— 出生早于约 10 年前时交集为空，
    取值于是变成 `{"items": [], "range": [2025, 2030], ...}`：
    一个结构完整、内容为零的壳。

    这类事实**能穿透"缺失"判据**（它存在），被原样注入提示词，
    模型拿到的是一份空数据，只能写"数据不足"或者编。产出方在明知
    无内容时把它置 False，预检据此在**调用模型之前**就判该节不可用 ——
    与"事实不存在"走同一条诚实降级路径，代价为零。
    """

    # -------------------------------------------------------------- 呈现 --
    def value_text(self) -> str:
        """把取值压成一行可读文本，用于注入提示词。"""
        return _render_value(self.value)

    def basis_ids(self) -> tuple[str, ...]:
        """该事实下每条依据的可引用 ID，形如 `xxx.basis[0]`。"""
        return tuple(f"{self.id}.basis[{i}]" for i in range(len(self.basis)))

    def redacted(self) -> Fact:
        """脱敏副本。

        `id` 刻意保留：它是推理步骤 `basedOn` 的锚点，改了 ID 会让
        已经通过校验的引用在脱敏后变成悬空引用 —— 报告里就会出现
        "引用了一个不存在的依据"这种自相矛盾的呈现。
        """
        return replace(
            self,
            value=scrub_value(self.value),
            basis=tuple(item.redacted() for item in self.basis),
        )

    def render(self) -> str:
        """紧凑文本 —— 事实注入提示词的主要形态。

        刻意不用嵌套 JSON：模型在长 prompt 里照抄"点号路径"形态的 ID
        准确率明显更高，而且 token 更省。
        """
        lines = [f"id: {self.id}", f"名称：{self.label}", f"取值：{self.value_text()}"]
        if not self.usable:
            # 非必需事实仍会进提示词（它是"可选参考"），所以要在事实里
            # 明说它没有内容 —— 否则模型看到一具空壳，会替它把内容补出来。
            lines.append("注意：本条事实无可用内容，不得据此推断，只能如实标注数据不足。")
        lines.append(f"来源：{self.source}")
        if self.convention:
            lines.append(f"口径：{self.convention}")
        if self.basis:
            lines.append("依据：")
            for index, item in enumerate(self.basis):
                lines.append(f"  basis[{index}] {item.render()}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "label": self.label,
            "value": self.value,
            "source": self.source,
            "confidence": self.confidence,
            "convention": self.convention,
            "usable": self.usable,
        }
        if self.basis:
            payload["basis"] = [b.to_dict() for b in self.basis]
        return payload


def _render_value(value: Any) -> str:
    if isinstance(value, Mapping):
        parts = [f"{k}={_render_value(v)}" for k, v in value.items()]
        return " / ".join(parts)
    if isinstance(value, (list, tuple)):
        return "、".join(_render_value(v) for v in value)
    if value is None:
        return "无"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


# --------------------------------------------------------------------------- #
# 事实表（推导过程中的可变累加器）
# --------------------------------------------------------------------------- #

class FactTable:
    """推导过程中累积事实的可变容器。

    推断规则彼此依赖（旺衰要用到藏干，用神要用到旺衰），因此需要
    一个可以在规则之间传递、并允许后续规则读前序产出的容器。
    它只在推导过程中存在，推导结束后冻结成 `EvidenceBundle`。
    """

    __slots__ = ("_facts", "_order")

    def __init__(self) -> None:
        self._facts: dict[str, Fact] = {}
        self._order: list[str] = []

    def put(self, fact: Fact) -> None:
        if fact.id not in self._facts:
            self._order.append(fact.id)
        self._facts[fact.id] = fact

    def get(self, fact_id: str) -> Fact | None:
        return self._facts.get(fact_id)

    def require(self, fact_id: str) -> Fact:
        fact = self._facts.get(fact_id)
        if fact is None:
            raise KeyError(f"事实 {fact_id!r} 尚未推导，请检查规则的 requires 声明")
        return fact

    def has(self, fact_id: str) -> bool:
        return fact_id in self._facts

    def ids(self) -> tuple[str, ...]:
        return tuple(self._order)

    def items(self) -> tuple[tuple[str, Fact], ...]:
        return tuple((key, self._facts[key]) for key in self._order)

    def as_mapping(self) -> dict[str, Fact]:
        return {key: self._facts[key] for key in self._order}


# --------------------------------------------------------------------------- #
# 证据包（冻结后的产物）
# --------------------------------------------------------------------------- #

@dataclass(frozen=True, slots=True)
class EvidenceBundle:
    """一次解读的全部事实与依据。

    这是「依据」侧的唯一真相来源。报告中的 `evidence` 段、提示词中的
    事实注入、推理步骤的引用校验，全部以它为基准。
    """

    chart_fingerprint: str
    generated_at: datetime
    facts: Mapping[str, Fact]
    missing: tuple[str, ...] = ()
    conventions: tuple[str, ...] = ()
    unsupported: tuple[str, ...] = field(default_factory=tuple)

    # -------------------------------------------------------------- 查询 --
    def get(self, fact_id: str) -> Fact | None:
        return self.facts.get(fact_id)

    def slice(self, fact_ids: tuple[str, ...] | list[str]) -> tuple[Fact, ...]:
        """按给定顺序取出若干事实，忽略不存在的 ID。"""
        return tuple(f for f in (self.facts.get(str(i)) for i in fact_ids) if f is not None)

    def valid_ids(self) -> frozenset[str]:
        """全部**可被推理步骤合法引用**的 ID。

        既包括事实 ID 本身，也包括 `id.basis[n]` 形态 —— 后者让模型能把
        推理锚定到"具体某一条依据"上，比笼统引用整条事实精确得多。

        这个集合是引用幻觉检测的判据。
        """
        ids: set[str] = set()
        for key, fact in self.facts.items():
            ids.add(key)
            ids.update(fact.basis_ids())
        return frozenset(ids)

    @property
    def is_empty(self) -> bool:
        return not self.facts

    # -------------------------------------------------------------- 呈现 --
    def render_facts(self, fact_ids: tuple[str, ...] | list[str]) -> str:
        """把指定事实渲染成注入提示词的事实清单。"""
        chosen = self.slice(fact_ids)
        if not chosen:
            return "（本节无可用事实）"
        return "\n\n".join(fact.render() for fact in chosen)

    def render_available_ids(self, fact_ids: tuple[str, ...] | list[str]) -> str:
        """列出"允许引用的 ID 清单"，供提示词用。

        把合法 ID 明确列出来，是降低模型自造 ID 的最有效手段 ——
        比单纯叮嘱"不要编造"有效得多。
        """
        chosen = self.slice(fact_ids)
        tokens: list[str] = []
        for fact in chosen:
            tokens.append(fact.id)
            tokens.extend(fact.basis_ids())
        return "、".join(tokens) if tokens else "（无）"

    def render(self, chart: ChartView | None = None) -> str:
        """渲染完整事实清单（用于两阶段策略的第一阶段）。"""
        head: list[str] = ["## 命盘事实", ""]
        if chart is not None:
            head += [
                "【命盘摘要】",
                f"八字：{chart.eight_characters}",
                f"日主：{chart.day_master}（{chart.day_master_element}）",
                f"性别：{chart.gender_label}",
                f"命盘指纹：{self.chart_fingerprint[:12]}…",
                "",
            ]
        body = [fact.render() for _, fact in sorted(self.facts.items())]
        text = "\n".join(head + ["【事实清单】", ""] + body)
        if self.missing:
            text += "\n\n【缺失维度】\n" + "\n".join(
                f"- {name}：上游排盘结果未提供，相关判断不可用，报告中必须标注数据不足"
                for name in self.missing
            )
        if self.unsupported:
            text += "\n\n【未能推导】\n" + "\n".join(
                f"- {name}：数据不足，本项目规则无法推导" for name in self.unsupported
            )
        return text

    def to_dict(self) -> dict[str, Any]:
        return {
            "chartFingerprint": self.chart_fingerprint,
            "generatedAt": self.generated_at.isoformat(),
            "facts": {key: fact.to_dict() for key, fact in self.facts.items()},
            "missing": list(self.missing),
            "unsupported": list(self.unsupported),
            "conventions": list(self.conventions),
        }
