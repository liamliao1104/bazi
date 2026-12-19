"""报告模型：最终交付物。

报告的核心结构约束是**「总断 → 断语 + 理由 → 收尾」**（ADR-17）：

    依据（evidence）   —— Python 算出，不是模型产出；**只进 JSON，不进版面**
    总断（summary）    —— 模型产出，一段话概括这一节
    断语（verdicts）   —— 模型产出，一条断语紧跟它的理由（`because`），
                          每条必须用 `basedOn` 引用依据 ID
    收尾（conclusion） —— 模型产出，落回可操作的层面

版面之所以不呈现 `evidence`，是因为读者要的是"凭什么这么说"，
而不是"算这个用了哪些字段"。但 `evidence` 与 `basedOn` 都**必须保留** ——
它们是防幻觉校验的锚点：结构合并了，锚点没有取消。

如果某节没通过校验被降级，也会诚实地标成 `unavailable`，
而不是悄悄塞一段占位文字冒充正常结果。
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Final

from ..redaction import CHART_UNSAFE_KEYS, scrub_text, scrub_value, without_keys
from .evidence import Basis, Fact

__all__ = [
    "DISCLAIMER_TEXT",
    "SECTION_OK",
    "SECTION_PARTIAL",
    "SECTION_UNAVAILABLE",
    "Usage",
    "ModelRef",
    "Verdict",
    "EvidenceItem",
    "Term",
    "SectionResult",
    "Disclaimer",
    "ReportMeta",
    "ReadingReport",
    "new_report_id",
]

SECTION_OK: Final[str] = "ok"
SECTION_PARTIAL: Final[str] = "partial"
SECTION_UNAVAILABLE: Final[str] = "unavailable"

DISCLAIMER_TEXT: Final[str] = (
    "本报告由人工智能基于传统八字命理规则生成，仅供文化研究与娱乐参考，"
    "不构成任何医疗、投资、法律、婚姻或职业决策建议。命理分析属于传统文化范畴，"
    "不具有科学必然性，报告中涉及的推断均建立在特定命理口径之上，"
    "不同流派可能得出不同结论。请理性看待，切勿仅凭本报告内容做出重大人生决策。"
)


def new_report_id() -> str:
    return f"rp_{uuid.uuid4().hex[:12]}"


@dataclass(frozen=True, slots=True)
class Usage:
    """一次调用的 token 用量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
        )

    def to_dict(self) -> dict[str, int]:
        return {
            "promptTokens": self.prompt_tokens,
            "completionTokens": self.completion_tokens,
            "totalTokens": self.total_tokens,
        }


@dataclass(frozen=True, slots=True)
class ModelRef:
    """实际用于生成该节的模型。"""

    name: str
    tier: str  # flagship / fallback

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "tier": self.tier}


@dataclass(frozen=True, slots=True)
class Verdict:
    """一条断语与它的理由，可附一条反证。

    报告的最小单位就是它：**先说断什么，再说凭什么**。
    这取代了早期的「推理步骤」—— 那一版把「依据」与「推导」拆成两段，
    结果是读者先看一堆技术数据、再看一遍同样内容的复述。

    `because` 用命理语言写（「因为日主壬水，水主智」），不出现字段名、
    评分与权重 —— 那些是系统的中间结果，读者看不懂也不需要。

    `based_on` 是防幻觉的关键：它把模型的表述锚定到具体的事实 ID 上，
    服务端据此校验"你说的依据是否真的存在"。它只进 JSON 与校验链路，
    不进版面 —— 版面是讲给人听的，不是给机器核对的。

    `counter` 是**反证**（ADR-18）：在什么情况下这条断就不成立。
    比如「若月令为寅卯木旺之地，则当以身强论」。它的教学价值在于
    教会读者判断的**边界** —— 只给结论的报告，读者学会的是记住；
    给了边界的报告，读者学会的是自己判断。

    三条刻意的设计（别推翻）：

    1. **可选而非必填**。定义性断言（「四柱为庚午辛巳乙酉癸未」）天然
       没有反证，硬要求必填只会逼模型编造 —— 而反证恰恰是事实里
       没有推导出来的东西。缺了不判 error，只在该节一条都没有时记 warning。
    2. **沿用 `based_on`，不新增独立锚点**。反证的形式是「若某条事实
       换成别的样子，结论就翻转」，它指涉的正是那条被改动的事实。
       再开一套引用只会让锚点体系复杂化，收益为零。
    3. **不等于理由的复述**。理由讲"为什么成立"，反证讲"什么时候不成立"。
       两者内容重合就说明模型在凑字数。
    """

    index: int
    verdict: str
    because: str
    based_on: tuple[str, ...] = ()
    counter: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "verdict": self.verdict,
            "because": self.because,
            "basedOn": list(self.based_on),
            "counter": self.counter,
        }


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    """报告中展示的一条依据。由 Python 从 `Fact` 转换而来，非模型产出。"""

    fact_id: str
    label: str
    value: Any
    source: str
    confidence: str
    convention: str | None
    basis: tuple[Basis, ...] = ()

    @classmethod
    def from_fact(cls, fact: Fact) -> EvidenceItem:
        return cls(
            fact_id=fact.id,
            label=fact.label,
            value=fact.value,
            source=fact.source,
            confidence=fact.confidence,
            convention=fact.convention,
            basis=fact.basis,
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "factId": self.fact_id,
            "label": self.label,
            "value": self.value,
            "source": self.source,
            "confidence": self.confidence,
            "convention": self.convention,
        }
        if self.basis:
            payload["basis"] = [b.to_dict() for b in self.basis]
        return payload

    def redacted(self) -> EvidenceItem:
        """脱敏副本。

        **取值必须一起脱敏**，这是踩过坑之后补上的：脱敏一度只剥
        `chartSummary` 里的键，管不到 `evidence[].value` —— 而历法那条
        事实恰恰把民用时刻写在 `value` 里，于是"脱敏导出"照旧把
        `1990-05-20 14:30:00` 印在报告第一行。

        教训是：脱敏必须顺着结构递归，不能只认最外层的几个键名。
        """
        return replace(
            self,
            value=scrub_value(self.value),
            basis=tuple(b.redacted() for b in self.basis),
        )


@dataclass(frozen=True, slots=True)
class Term:
    """面向新手的术语解释。"""

    term: str
    explain: str

    def to_dict(self) -> dict[str, str]:
        return {"term": self.term, "explain": self.explain}


@dataclass(frozen=True, slots=True)
class SectionResult:
    """一个章节的完整结果。"""

    key: str
    title: str
    order: int
    status: str = SECTION_OK
    summary: str = ""
    evidence: tuple[EvidenceItem, ...] = ()
    verdicts: tuple[Verdict, ...] = ()
    conclusion: str = ""
    terms: tuple[Term, ...] = ()
    conventions: tuple[str, ...] = ()
    model: ModelRef | None = None
    usage: Usage = field(default_factory=Usage)
    attempts: int = 0
    elapsed_ms: int = 0
    reason: str | None = None
    warnings: tuple[str, ...] = ()

    @property
    def is_usable(self) -> bool:
        return self.status in (SECTION_OK, SECTION_PARTIAL)

    @classmethod
    def unavailable(
        cls, *, key: str, title: str, order: int, reason: str, elapsed_ms: int = 0
    ) -> SectionResult:
        """构造一个"诚实的失败"章节。

        刻意不返回任何示例文本 —— 宁可让前端明确显示"本节生成失败"，
        也不能让占位内容被误当成解读结论传播出去。
        """
        return cls(
            key=key,
            title=title,
            order=order,
            status=SECTION_UNAVAILABLE,
            reason=reason,
            elapsed_ms=elapsed_ms,
        )

    def to_dict(self, *, include_evidence: bool = True) -> dict[str, Any]:
        """序列化成单节 JSON。

        `include_evidence=False` 把 `evidence` 键**整个略掉**，而不是给一个空
        数组：消费方据此区分"这一份没要依据"与"这一节真的没有任何依据"，
        后者是异常，前者是常态。

        默认 `True` 是刻意的 —— 本层是「完整保真」的序列化器，CLI、Skill 与
        `/export` 这些机器消费方直接调它，替它们做减法会悄悄丢信息。要不要裁剪
        由传输层决定：HTTP 走 `options.includeEvidence`，见 `ReadingRequest`。

        依据由 Python 推导、与模型无关，占整份报告体积约 57%~70%
        （实测口径见 `docs/miniprogram.md` §6.1），而它只服务校验链路与机器
        消费方 —— 版面与小程序的读者看不到也不需要，所以 HTTP 响应默认不带。
        """
        payload: dict[str, Any] = {
            "key": self.key,
            "title": self.title,
            "order": self.order,
            "status": self.status,
        }
        if self.status == SECTION_UNAVAILABLE:
            payload["reason"] = self.reason
            return payload
        payload["summary"] = self.summary
        if include_evidence:
            payload["evidence"] = [e.to_dict() for e in self.evidence]
        payload["verdicts"] = [v.to_dict() for v in self.verdicts]
        payload["conclusion"] = self.conclusion
        if self.terms:
            payload["terms"] = [t.to_dict() for t in self.terms]
        payload["conventions"] = list(self.conventions)
        if self.model is not None:
            payload["model"] = self.model.to_dict()
        payload["usage"] = self.usage.to_dict()
        payload["attempts"] = self.attempts
        payload["elapsedMs"] = self.elapsed_ms
        if self.warnings:
            payload["warnings"] = list(self.warnings)
        return payload

    def redacted(self) -> SectionResult:
        """脱敏副本。

        模型撰写的正文（`summary` / `verdicts[].verdict` / `verdicts[].because`
        / `conclusion`）也一并擦：
        一份报告里出现 `2027-03-15` 这种绝对日期，只可能是两种情况 ——
        上游泄漏、或者模型自己编的。两种都不该原样流出去，擦成
        `[已脱敏]` 比留着更有价值。裸年份（`2027 年`）不受影响，
        大运流年的正常叙述不会被误伤。
        """
        return replace(
            self,
            summary=scrub_text(self.summary),
            conclusion=scrub_text(self.conclusion),
            evidence=tuple(item.redacted() for item in self.evidence),
            verdicts=tuple(
                # counter 必须一起擦：反证里最容易出现具体年份
                # （「若换成 2027 年的大运…」），漏一个字段就是一个泄漏口。
                replace(
                    entry,
                    verdict=scrub_text(entry.verdict),
                    because=scrub_text(entry.because),
                    counter=scrub_text(entry.counter),
                )
                for entry in self.verdicts
            ),
        )


@dataclass(frozen=True, slots=True)
class Disclaimer:
    """免责声明与口径说明。合规基线 CR-01 的落地。"""

    text: str
    ai_generated: bool
    conventions: tuple[Mapping[str, Any], ...]
    generated_by: Mapping[str, Any]
    generated_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "aiGenerated": self.ai_generated,
            "conventions": [dict(c) for c in self.conventions],
            "generatedBy": dict(self.generated_by),
            "generatedAt": self.generated_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class ReportMeta:
    """生成元信息，用于成本核算与排障。"""

    strategy: str
    cached: bool = False
    llm_calls: int = 0
    total_tokens: Usage = field(default_factory=Usage)
    elapsed_ms: int = 0
    missing_facts: tuple[str, ...] = ()
    prompt_version: str = ""
    convention_version: str = ""

    def marked_cached(self) -> ReportMeta:
        """得到一份"本次是命中缓存"的元信息副本。

        缓存里存的是**生成时**的报告，其 `cached` 为 False。直接把它返回给
        调用方，接口上就会显示 `cached: false` —— 调用方据此以为这次真的
        调了模型、按这个数据去核算成本，结果对不上。

        所以命中缓存时必须换一份元信息，而不是原样返回。
        用副本而非原地修改：报告是不可变对象且被多个调用方共享，
        谁都不该有权改缓存里那一份。
        """
        if self.cached:
            return self
        return replace(self, cached=True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "cached": self.cached,
            "llmCalls": self.llm_calls,
            "totalTokens": self.total_tokens.to_dict(),
            "elapsedMs": self.elapsed_ms,
            "missingFacts": list(self.missing_facts),
            "promptVersion": self.prompt_version,
            "conventionVersion": self.convention_version,
        }


@dataclass(frozen=True, slots=True)
class ReadingReport:
    """解读报告聚合根。"""

    report_id: str
    chart_fingerprint: str
    generated_at: datetime
    audience: str
    chart_summary: Mapping[str, Any]
    sections: tuple[SectionResult, ...]
    disclaimer: Disclaimer
    meta: ReportMeta

    # -------------------------------------------------------------- 查询 --
    def section(self, key: str) -> SectionResult | None:
        for item in self.sections:
            if item.key == key:
                return item
        return None

    @property
    def usable_sections(self) -> tuple[SectionResult, ...]:
        return tuple(s for s in self.sections if s.is_usable)

    @property
    def unavailable_sections(self) -> tuple[SectionResult, ...]:
        return tuple(s for s in self.sections if not s.is_usable)

    @property
    def status(self) -> str:
        """整份报告的状态。"""
        if not self.usable_sections:
            return "failed"
        if self.unavailable_sections:
            return "partial"
        return "succeeded"

    # -------------------------------------------------------------- 序列化 --
    def to_dict(self, *, include_evidence: bool = True) -> dict[str, Any]:
        """整份报告的 JSON 形态。`include_evidence` 一路透传给每个章节。"""
        return {
            "reportId": self.report_id,
            "chartFingerprint": self.chart_fingerprint,
            "generatedAt": self.generated_at.isoformat(),
            "audience": self.audience,
            "chartSummary": dict(self.chart_summary),
            "sections": [s.to_dict(include_evidence=include_evidence) for s in self.sections],
            "disclaimer": self.disclaimer.to_dict(),
            "meta": self.meta.to_dict(),
        }

    def redacted(self) -> ReadingReport:
        """返回一份脱敏副本。

        这是**唯一的脱敏实现**：JSON 导出与 Markdown 渲染都从这里走。
        此前两边各维护一份 `chartSummary` 键名清单，那种写法迟早分叉，
        而分叉的后果是"JSON 脱敏了、Markdown 没脱敏"—— 一个很难被测出来的
        泄漏口。现在只有一份清单，也只在一处生效。

        用副本而非原地修改：报告是不可变对象且被多方共享，
        调用方手里那一份（`GET /v1/readings/{id}` 返回的）不该被导出动作改掉。
        """
        return replace(
            self,
            chart_summary=scrub_value(
                without_keys(self.chart_summary, CHART_UNSAFE_KEYS)
            ),
            sections=tuple(section.redacted() for section in self.sections),
        )

    def to_dict_redacted(self, *, include_evidence: bool = True) -> dict[str, Any]:
        """脱敏版本：隐去精确出生时间与地点（合规基线 CR-04）。

        报告中本就不应存在出生时间 —— 历法事实只保留"修正量"与
        "落在哪个时辰"这类命理语义，绝对时刻在推导阶段就被排除在外。
        这里的递归剥离是**第二道防线**：万一将来有人往某个事实的
        `value` 里塞了民用时刻，也不会随导出流出去。

        `include_evidence` 与 `to_dict` 同义，且**与脱敏正交**：脱敏管
        "依据里能写什么"，这个开关管"要不要给依据"。两者不能互相代替 ——
        只脱敏不带证据、或带证据不脱敏，都是合法组合。
        """
        payload = self.redacted().to_dict(include_evidence=include_evidence)
        payload["redacted"] = True
        return payload

    def with_meta(self, meta: ReportMeta) -> ReadingReport:
        return ReadingReport(
            report_id=self.report_id,
            chart_fingerprint=self.chart_fingerprint,
            generated_at=self.generated_at,
            audience=self.audience,
            chart_summary=self.chart_summary,
            sections=self.sections,
            disclaimer=self.disclaimer,
            meta=meta,
        )
