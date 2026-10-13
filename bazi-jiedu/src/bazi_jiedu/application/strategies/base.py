"""生成策略的公共设施。

两个策略（分段 / 两阶段）共享同一套"生成一个章节"的机制，
所以把它抽成 `SectionGenerator`，策略只负责**编排顺序**。

`SectionGenerator` 承担的是本项目最复杂、也最需要被单独验证的一段逻辑：

    调用 → 解析 → 校验 → 引用幻觉定向重试 → 内容安全（必要时改写）
         → 成功 / 主档重试 / 降级档重试 / 标记不可用

失败降级链明确到每一次尝试的目的，不是为了"多试几次"，而是：
    - 第 2 次尝试解决**格式与引用**问题（附具体错误）
    - 第 3 次尝试解决**模型侧**问题（换降级档）
这两种失败原因完全不同，混在一起盲目重试会浪费 token 且修不好。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol

from ...domain.constants import needs_terms
from ...domain.errors import (
    ContentBlockedError,
    JieduError,
    LLMResponseError,
    LLMUnavailableError,
    SectionFailedError,
)
from ...domain.models.chart_view import ChartView
from ...domain.models.evidence import EvidenceBundle
from ...domain.models.report import (
    SECTION_OK,
    SECTION_PARTIAL,
    EvidenceItem,
    ModelRef,
    SectionResult,
    Usage,
)
from ...domain.sections import ReadingSection, SectionContext
from ..json_output import parse_json_object
from ..ports import ContentGuard, LLMMessage, LLMProvider, LLMRequest, LLMResponse
from ..prompting import PromptBundle, build_rewrite_prompt, build_section_prompt
from ..validate import build_repair_instruction, validate_section_payload

__all__ = [
    "GenerationDeps",
    "GenerationJob",
    "ProgressSink",
    "StrategyOutcome",
    "GenerationStrategy",
    "SectionGenerator",
    "NullProgressSink",
]


# --------------------------------------------------------------------------- #
# 依赖与数据结构
# --------------------------------------------------------------------------- #

@dataclass(frozen=True, slots=True)
class GenerationDeps:
    """生成所需的全部外部依赖与参数。

    刻意用扁平标量而不是传入整个 Settings 对象：应用层不该知道
    配置文件的组织方式，配置怎么来是基础设施层的事。
    """

    llm: LLMProvider
    guard: ContentGuard
    flagship_model: str
    fallback_model: str
    # 提供方标识（`zhipu` / `mock`）。**必须如实报出去**：报告里的
    # `generatedBy` 与 `/v1/meta` 都拿它来声明"这份东西是谁生成的"。
    # 写死成某个厂商时，离线假模型产出的报告会自称来自真实模型 ——
    # 一份内容全是编的、出处却写得很正式的报告，比明显的报错危险得多。
    provider: str = "zhipu"
    temperature: float = 0.6
    max_tokens: int = 4096
    section_timeout: float = 180.0
    max_attempts: int = 3
    max_concurrency: int = 4


@dataclass(frozen=True, slots=True)
class GenerationJob:
    """一次生成任务的全部输入。"""

    chart: ChartView
    bundle: EvidenceBundle
    sections: tuple[ReadingSection, ...]
    audience: str = "beginner"
    section_set: str = "life"
    """本次使用的章节集 key —— 语气（系统提示词）由它决定。

    必须由服务层显式传入 `request.section_set_key`，不能在策略里
    反推：显式传 `sections` 时允许跨集取用，此时"实际用了哪些章节"
    与"是哪一套讲法"是两件事，后者只能由 audience 定。
    """
    length: str = "standard"
    show_verdicts: bool = True
    include_terms: bool = True


@dataclass(frozen=True, slots=True)
class StrategyOutcome:
    sections: tuple[SectionResult, ...]
    llm_calls: int = 0
    usage: Usage = field(default_factory=Usage)


class ProgressSink(Protocol):
    """进度回调。异步任务用它更新任务表，同步调用用空实现。"""

    def section_started(self, key: str, label: str, index: int, total: int) -> None: ...
    def section_finished(self, result: SectionResult) -> None: ...


class NullProgressSink:
    """空进度回调。"""

    def section_started(self, key: str, label: str, index: int, total: int) -> None:
        return None

    def section_finished(self, result: SectionResult) -> None:
        return None


class GenerationStrategy(Protocol):
    """生成策略。"""

    key: ClassVar[str]
    label: ClassVar[str]
    description: ClassVar[str]

    def generate(
        self, job: GenerationJob, deps: GenerationDeps, sink: ProgressSink
    ) -> StrategyOutcome: ...


# --------------------------------------------------------------------------- #
# 单节生成器
# --------------------------------------------------------------------------- #

class SectionGenerator:
    """负责把一个章节从"有依据"变成"有内容"。"""

    def __init__(self, deps: GenerationDeps) -> None:
        self.deps = deps

    # ------------------------------------------------------------ 主入口 --
    def generate(
        self,
        section: ReadingSection,
        ctx: SectionContext,
        *,
        extra_instruction: str | None = None,
    ) -> tuple[SectionResult, int, Usage]:
        """生成一个章节。

        返回 (章节结果, 调用次数, token 用量)。**不抛异常** ——
        章节级的失败必须被吸收成 `unavailable`，不能拖垮整个任务。
        """
        started = time.monotonic()
        total_usage = Usage()
        calls = 0

        try:
            prompt = build_section_prompt(section, ctx)
            if extra_instruction:
                prompt = self._with_extra(prompt, extra_instruction)

            payload, attempts, usage, model = self._produce(section, prompt, ctx)
            calls += attempts
            total_usage = total_usage + usage

            # 内容安全：命中则要求改写一次，仍命中则弃用本节
            payload, guard_attempts, guard_usage = self._enforce_guard(
                section, payload, section_set=ctx.section_set
            )
            calls += guard_attempts
            total_usage = total_usage + guard_usage

            validation = validate_section_payload(
                payload,
                allowed_ids=prompt.allowed_ids,
                length=ctx.length,
                audience=ctx.audience,
                include_terms=ctx.include_terms,
            )
            if not validation.ok or validation.parts is None:
                raise SectionFailedError(
                    "改写后的输出未通过校验：" + "；".join(validation.errors),
                    detail={"section": section.key},
                )

            parts = validation.parts
            elapsed = int((time.monotonic() - started) * 1000)
            result = SectionResult(
                key=section.key,
                title=section.label,
                order=section.order,
                status=SECTION_PARTIAL if validation.warnings else SECTION_OK,
                summary=parts.summary,
                evidence=self._evidence(section, ctx),
                verdicts=parts.verdicts if ctx.show_verdicts else (),
                conclusion=parts.conclusion,
                # 术语表是**新手向**的（ADR-12 / FR-3.4），所以要多问一句读者类型：
                # `includeTerms` 只说"要不要"，`audience` 说"给谁看" ——
                # 两者是与的关系，不是或的关系。
                #
                # 这里曾经只判 `include_terms`，而它默认 True，于是
                # `audience=practitioner`（术语不解释）的报告照样带着一整份术语表。
                # 实测一次真实调用才看出来：契约里写着"仅 beginner 返回"，
                # 行为却对谁都返回 —— 而这类不一致在离线测试里看不出来，
                # 因为假模型按固定脚本返回 terms，从不考虑读者类型。
                terms=(
                    parts.terms
                    if ctx.include_terms and needs_terms(ctx.audience)
                    else ()
                ),
                conventions=parts.conventions,
                model=model,
                usage=total_usage,
                attempts=calls,
                elapsed_ms=elapsed,
                warnings=validation.warnings,
            )
            return result, calls, total_usage

        except ContentBlockedError as exc:
            return (
                self._unavailable(section, f"内容安全审核未通过：{exc.message}", started),
                calls,
                total_usage,
            )
        except SectionFailedError as exc:
            return self._unavailable(section, exc.message, started), calls, total_usage
        except JieduError as exc:
            return self._unavailable(section, exc.message, started), calls, total_usage
        except Exception as exc:  # noqa: BLE001 - 章节失败绝不外溢为任务级崩溃
            return (
                self._unavailable(section, f"未预期的生成错误：{exc}", started),
                calls,
                total_usage,
            )

    # ------------------------------------------------------ 调用与降级链 --
    def _produce(
        self,
        section: ReadingSection,
        prompt: PromptBundle,
        ctx: SectionContext,
    ) -> tuple[dict[str, Any], int, Usage, ModelRef]:
        """按降级链产出合法 payload。

        三次尝试各司其职：
            1. 主力档，原样请求
            2. 主力档 + 修复指令（有具体错误信息时）/ 原样重试（传输故障时）
            3. 降级档，带同样的修复上下文
        """
        messages = prompt.messages
        repair_text: str | None = None
        usage_total = Usage()
        attempts = 0
        last_error = "未知错误"

        for attempt in range(1, self.deps.max_attempts + 1):
            tier = "fallback" if attempt >= self.deps.max_attempts else "flagship"
            model_name = (
                self.deps.fallback_model if tier == "fallback" else self.deps.flagship_model
            )
            attempts += 1

            try:
                request_messages = messages
                if repair_text:
                    request_messages = (
                        *messages,
                        LLMMessage(
                            role="user",
                            content="你上一次的输出有问题，请修正后重新输出：\n\n" + repair_text,
                        ),
                    )
                response = self._call(model_name, tier, request_messages)
                usage_total = usage_total + response.usage

                payload = _parse_payload(response.text)
                validation = validate_section_payload(
                    payload,
                    allowed_ids=prompt.allowed_ids,
                    length=ctx.length,
                    audience=ctx.audience,
                    include_terms=ctx.include_terms,
                )
                if validation.ok:
                    return payload, attempts, usage_total, ModelRef(name=model_name, tier=tier)

                if validation.has_hallucination:
                    repair_text = build_repair_instruction(
                        invalid_refs=validation.invalid_refs,
                        allowed_ids=prompt.allowed_ids,
                        length=ctx.length,
                    )
                    last_error = validation.retry_reason or "引用了不存在的事实 ID"
                else:
                    repair_text = "；".join(validation.errors) or (
                        validation.retry_reason or "输出未通过校验"
                    )
                    last_error = repair_text

            except LLMUnavailableError as exc:
                # 传输层问题，重试时不必附带修复指令
                last_error = exc.message
                repair_text = None
            except LLMResponseError as exc:
                last_error = exc.message
                repair_text = f"上一次输出无法解析为 JSON：{exc.message}\n请只输出一个 JSON 对象。"

        raise SectionFailedError(
            f"连续 {attempts} 次尝试均未产出可用内容，最后一次原因：{last_error}",
            detail={"section": section.key, "attempts": attempts},
        )

    def _call(self, model: str, tier: str, messages: tuple[LLMMessage, ...]) -> LLMResponse:
        return self.deps.llm.complete(
            LLMRequest(
                messages=messages,
                model=model,
                tier=tier,
                temperature=self.deps.temperature,
                max_tokens=self.deps.max_tokens,
                json_mode=True,
                timeout=self.deps.section_timeout,
            )
        )

    # -------------------------------------------------------- 内容安全 --
    def _enforce_guard(
        self, section: ReadingSection, payload: dict[str, Any], *, section_set: str
    ) -> tuple[dict[str, Any], int, Usage]:
        text = _flatten_payload(payload)
        verdict = self.deps.guard.check(text, section_key=section.key)
        if verdict.allowed:
            return payload, 0, Usage()

        if verdict.blocked:
            raise ContentBlockedError(
                verdict.reason or "内容涉及安全红线，已弃用本节",
                detail={"section": section.key, "categories": list(verdict.categories)},
            )

        # 只有"用词过重"这一类问题才值得改写，且只改一次。
        # 必须把**原始 JSON 全文**交回给模型：提示词要求"保持 JSON 结构不变"，
        # 若这里传的是 _flatten_payload 压出的纯文本，模型根本没见过原结构，
        # 只能自行编造 JSON —— 实测会编丢 conclusion 等必填字段，
        # 改写反而把一节已通过校验的内容整个废掉。
        rewrite_messages = build_rewrite_prompt(
            section_label=section.label,
            violations=verdict.violations,
            previous_text=json.dumps(payload, ensure_ascii=False, indent=2),
            section_set=section_set,
        )
        response = self._call(self.deps.flagship_model, "flagship", rewrite_messages)
        rewritten = _parse_payload(response.text)
        second = self.deps.guard.check(_flatten_payload(rewritten), section_key=section.key)
        if not second.allowed:
            raise ContentBlockedError(
                second.reason or "改写后仍触及内容安全红线，已弃用本节",
                detail={"section": section.key, "categories": list(second.categories)},
            )
        return rewritten, 1, response.usage

    # ------------------------------------------------------------ 工具 --
    @staticmethod
    def _evidence(section: ReadingSection, ctx: SectionContext) -> tuple[EvidenceItem, ...]:
        return tuple(EvidenceItem.from_fact(f) for f in ctx.bundle.slice(section.fact_ids))

    @staticmethod
    def _with_extra(prompt: PromptBundle, extra: str) -> PromptBundle:
        """把两阶段策略给出的骨架片段追加到最后一条用户消息。"""
        *head, last = prompt.messages
        return PromptBundle(
            section_key=prompt.section_key,
            messages=(*head, LLMMessage(role=last.role, content=f"{last.content}\n\n{extra}")),
            allowed_ids=prompt.allowed_ids,
            audience=prompt.audience,
            length=prompt.length,
            prompt_version=prompt.prompt_version,
        )

    @staticmethod
    def _unavailable(section: ReadingSection, reason: str, started: float) -> SectionResult:
        return SectionResult.unavailable(
            key=section.key,
            title=section.label,
            order=section.order,
            reason=reason,
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )


# --------------------------------------------------------------------------- #
# 辅助
# --------------------------------------------------------------------------- #

def _parse_payload(text: str) -> dict[str, Any]:
    """把模型文本解析为 JSON 对象。实现见 `application/json_output.py`。"""
    return parse_json_object(text)


def _flatten_payload(payload: dict[str, Any]) -> str:
    """把结构化输出压成一段文本，供内容安全审核。

    审核必须在**成文的自然语言**上做，而不是在 JSON 文本上做 ——
    否则 `"summary": "…"` 这样的键名会干扰关键词判定。
    """
    chunks: list[str] = []
    summary = payload.get("summary")
    if isinstance(summary, str):
        chunks.append(summary)
    for raw in payload.get("verdicts") or []:
        if isinstance(raw, dict):
            verdict = raw.get("verdict")
            because = raw.get("because")
            if isinstance(verdict, str):
                chunks.append(verdict)
            if isinstance(because, str):
                chunks.append(because)
    conclusion = payload.get("conclusion")
    if isinstance(conclusion, str):
        chunks.append(conclusion)
    return "\n".join(chunks)
