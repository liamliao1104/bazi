"""两阶段生成。

**阶段一**：一次调用产出全书骨架 —— 每节的核心结论与推理要点（含引用），
不成文。输出很短，所以成本可控，却能把全书的一致性先钉死。

**阶段二**：按骨架逐节成文，每节提示词里带上"骨架中属于本节的部分"
作为约束，于是各节不会自说自话。

与分段策略的关系：**共用同一套章节定义、证据包、校验与审核逻辑**，
差异只在编排顺序上。这正是把它做成端口的价值 —— 换策略不动生成机制。

一个重要的降级设计：**阶段一失败不致命**。骨架解析不出来时直接退回
分段策略，用户拿到的仍是一份完好的报告 —— 只是失去全局一致性优化。
让"优化手段"的失败演变成"任务失败"是不可接受的。
"""

from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, ClassVar

from ...domain.errors import JieduError, LLMResponseError, LLMUnavailableError
from ...domain.models.report import SectionResult, Usage
from ...domain.sections import SectionContext, compute_layers
from ..json_output import parse_json_object
from ..ports import LLMRequest, LLMResponse
from ..prompting import build_skeleton_prompt
from .base import (
    GenerationDeps,
    GenerationJob,
    ProgressSink,
    SectionGenerator,
    StrategyOutcome,
)
from .sectioned import SectionedStrategy

__all__ = ["SkeletonFirstStrategy"]


class SkeletonFirstStrategy:
    key: ClassVar[str] = "skeleton_first"
    label: ClassVar[str] = "两阶段生成"
    description: ClassVar[str] = (
        "先用一次调用产出全书推理骨架，再逐节成文；全局一致性更好，"
        "阶段一失败时自动退回分段生成"
    )

    def generate(
        self, job: GenerationJob, deps: GenerationDeps, sink: ProgressSink
    ) -> StrategyOutcome:
        skeleton, skeleton_usage, skeleton_calls = self._build_skeleton(job, deps)
        if not skeleton:
            # 阶段一失败 → 退回分段策略。用户拿到的仍是一份完整报告。
            fallback = SectionedStrategy().generate(job, deps, sink)
            return StrategyOutcome(
                sections=fallback.sections,
                llm_calls=fallback.llm_calls + skeleton_calls,
                usage=fallback.usage + skeleton_usage,
            )

        generator = SectionGenerator(deps)
        layers = compute_layers(job.sections)
        results: dict[str, SectionResult] = {}
        summaries: dict[str, str] = {}
        total_usage = skeleton_usage
        llm_calls = skeleton_calls
        total = len(job.sections)
        done = 0

        for layer in layers:
            prior = dict(summaries)
            workers = max(1, min(deps.max_concurrency, len(layer)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {}
                for section in layer:
                    sink.section_started(section.key, section.label, done + 1, total)
                    ctx = SectionContext(
                        chart=job.chart,
                        bundle=job.bundle,
                        audience=job.audience,
                        length=job.length,
                        section_set=job.section_set,
                        prior_summaries=prior,
                        show_verdicts=job.show_verdicts,
                        include_terms=job.include_terms,
                    )
                    instruction = _render_skeleton_hint(skeleton.get(section.key))
                    futures[
                        pool.submit(generator.generate, section, ctx, extra_instruction=instruction)
                    ] = section

                for future in as_completed(futures):
                    section = futures[future]
                    result, calls, usage = future.result()
                    results[section.key] = result
                    total_usage = total_usage + usage
                    llm_calls += calls
                    done += 1
                    if result.summary:
                        summaries[section.key] = result.summary
                    sink.section_finished(result)

        ordered = tuple(
            results[s.key] for s in sorted(job.sections, key=lambda s: (s.order, s.key))
            if s.key in results
        )
        return StrategyOutcome(sections=ordered, llm_calls=llm_calls, usage=total_usage)

    # ------------------------------------------------------------ 阶段一 --
    @staticmethod
    def _build_skeleton(
        job: GenerationJob, deps: GenerationDeps
    ) -> tuple[dict[str, dict[str, Any]], Usage, int]:
        """产出全书骨架。失败时返回空字典，由调用方退回分段策略。"""
        ctx = SectionContext(
            chart=job.chart,
            bundle=job.bundle,
            audience=job.audience,
            length=job.length,
            section_set=job.section_set,
        )
        prompt = build_skeleton_prompt(job.sections, ctx)

        for model, tier in ((deps.flagship_model, "flagship"), (deps.fallback_model, "fallback")):
            try:
                response: LLMResponse = deps.llm.complete(
                    LLMRequest(
                        messages=prompt.messages,
                        model=model,
                        tier=tier,
                        temperature=deps.temperature,
                        max_tokens=deps.max_tokens,
                        json_mode=True,
                        timeout=deps.section_timeout,
                    )
                )
            except (LLMUnavailableError, LLMResponseError, JieduError):
                continue

            try:
                payload = parse_json_object(response.text)
            except LLMResponseError:
                continue

            skeleton = _normalize_skeleton(payload.get("skeleton"), prompt.allowed_ids)
            if skeleton:
                return skeleton, response.usage, 1

        return {}, Usage(), 0


# --------------------------------------------------------------------------- #
# 辅助
# --------------------------------------------------------------------------- #

def _normalize_skeleton(raw: Any, allowed_ids: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    """规整骨架并剔除非法引用。

    与成文阶段的处理不同：这里**不重试**，直接丢弃非法引用。
    理由是在骨架阶段，一个引用写错只影响该要点的"锚点"，
    保留 claim 仍有价值；而为了它再跑一轮整体骨架不划算。
    """
    if not isinstance(raw, (list, tuple)):
        return {}
    allowed = set(allowed_ids)
    result: dict[str, dict[str, Any]] = {}
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        key = str(entry.get("key") or "").strip()
        if not key:
            continue
        points: list[dict[str, Any]] = []
        for point in entry.get("points") or []:
            if not isinstance(point, Mapping):
                continue
            claim = str(point.get("verdict") or point.get("claim") or "").strip()
            if not claim:
                continue
            refs = point.get("basedOn") or point.get("based_on") or []
            if isinstance(refs, str):
                refs = [part.strip() for part in refs.split(",")]
            valid_refs = [str(r).strip() for r in refs if str(r).strip() in allowed]
            points.append({"verdict": claim, "basedOn": valid_refs})
        result[key] = {"summary": str(entry.get("summary") or "").strip(), "points": points}
    return result


def _render_skeleton_hint(entry: Mapping[str, Any] | None) -> str | None:
    if not entry:
        return None
    lines = [
        "## 全书骨架中属于本节的部分（请遵循，不要偏离）",
        f"本节核心结论：{entry.get('summary') or '（骨架未给出）'}",
    ]
    points = entry.get("points") or []
    if points:
        lines.append("本节断语草案（成文时逐条补上理由）：")
        for index, point in enumerate(points, start=1):
            if not isinstance(point, Mapping):
                continue
            refs = point.get("basedOn") or []
            ref_text = f"［引用：{'、'.join(str(r) for r in refs)}］" if refs else ""
            lines.append(f"{index}. {point.get('verdict')} {ref_text}".rstrip())
    lines.append("")
    lines.append(
        "请围绕上述断语逐条展开成文，每条都要给出理由。若展开过程中发现骨架与事实不符，"
        "以事实为准，并在收尾中说明这一调整。"
    )
    return "\n".join(lines)
