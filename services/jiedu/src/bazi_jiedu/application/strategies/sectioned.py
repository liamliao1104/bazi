"""分段生成（默认策略）。

逐章节独立生成，按 `prior_sections` 声明的叙述依赖分层：
**同层并发，层间串行**，并把已完成章节的结论摘要注入后续章节的提示词。

为什么不做"全部并发"？因为那样后生成的章节读不到前面的结论，
六节会各说各话 —— 讲完"身弱宜生扶"之后又建议"多用克泄"，
这类自相矛盾在纯并发下几乎必然出现。

为什么不做"完全串行"？6 节 × 15 秒 ≈ 90 秒，接近网关体验的忍耐上限。
分层的收益是：无依赖的三节（总览、五行、十神）同时跑，
整体压到 3 层，时间约为串行的 1/2。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import ClassVar

from ...domain.models.report import SectionResult, Usage
from ...domain.sections import SectionContext, compute_layers
from .base import (
    GenerationDeps,
    GenerationJob,
    ProgressSink,
    SectionGenerator,
    StrategyOutcome,
)

__all__ = ["SectionedStrategy"]


class SectionedStrategy:
    key: ClassVar[str] = "sectioned"
    label: ClassVar[str] = "分段生成"
    description: ClassVar[str] = "逐章节独立生成，按叙述依赖分层并发；单节失败可独立重试与降级"

    def generate(
        self, job: GenerationJob, deps: GenerationDeps, sink: ProgressSink
    ) -> StrategyOutcome:
        generator = SectionGenerator(deps)
        layers = compute_layers(job.sections)

        results: dict[str, SectionResult] = {}
        summaries: dict[str, str] = {}
        total_usage = Usage()
        llm_calls = 0
        total = len(job.sections)
        done = 0

        for layer in layers:
            # 快照前序摘要：同层章节共享同一份上下文，避免并发下读到半成品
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
                    futures[pool.submit(generator.generate, section, ctx)] = section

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
