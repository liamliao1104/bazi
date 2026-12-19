"""分析器包。

`BUILTIN_ANALYZERS` 是默认注册的内置分析器清单。
外部扩展只需：

    from bazi_paipan.domain.analyzers import AnalyzerRegistry

    registry = AnalyzerRegistry.default()
    registry.register(MyXingYunAnalyzer())      # 例如未来的「星运」分析器
    extras = registry.run_all(chart)

未来的规划位（已预留扩展点，新增时无需改动排盘主流程）：
    - 星运：流年十二长生、运限与神煞叠加
    - 命宫 / 胎元 / 身宫
    - 六亲宫位与家族关系
    - 择日：结合节气与神煞
"""

from __future__ import annotations

from .base import AnalysisContext, Analyzer, AnalyzerRegistry, default_context
from .basic import (
    ElementStrengthAnalyzer,
    HiddenStemsAnalyzer,
    KongWangAnalyzer,
    NaYinAnalyzer,
    TenGodsAnalyzer,
    TwelveStagesAnalyzer,
)
from .shen_sha import SHEN_SHA_RULES, ShenShaAnalyzer, ShenShaRule

BUILTIN_ANALYZERS: tuple[Analyzer, ...] = (
    KongWangAnalyzer(),
    TenGodsAnalyzer(),
    HiddenStemsAnalyzer(),
    NaYinAnalyzer(),
    TwelveStagesAnalyzer(),
    ElementStrengthAnalyzer(),
    ShenShaAnalyzer(),
)

__all__ = [
    "AnalysisContext",
    "Analyzer",
    "AnalyzerRegistry",
    "default_context",
    "KongWangAnalyzer",
    "TenGodsAnalyzer",
    "HiddenStemsAnalyzer",
    "NaYinAnalyzer",
    "TwelveStagesAnalyzer",
    "ElementStrengthAnalyzer",
    "ShenShaAnalyzer",
    "ShenShaRule",
    "SHEN_SHA_RULES",
    "BUILTIN_ANALYZERS",
]
