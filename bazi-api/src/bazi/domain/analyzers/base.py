"""分析器插件协议与注册中心。

八字系统的一个核心特征是「可分析的维度会不断增加」：
今天要空亡、十神，明天要神煞、星运，后天可能还要纳音、胎元、命宫、择日。
如果把每个新维度都塞进 `BaziChart` 或排盘主流程，代码很快会腐烂。

因此本模块把「排盘」与「解读」彻底分开：

    排盘（calculators）  ->  产出不可变的 BaziChart 骨架（四柱 + 大运 + 流年）
    解读（analyzers）    ->  以插件形式读取骨架，产出任意结构的附加信息

新增一个分析维度 = 编写一个 Analyzer + 注册，**不修改任何既有代码**。

分析结果统一写入 `BaziChart.extras[analyzer.key]`，
调用方可以：
    - 全量执行：registry.run_all(chart)
    - 按需执行：registry.run_selected(chart, ["kongWang", "shenSha"])
    - 列出可用项：registry.available()
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ..errors import AnalyzerError, UnknownAnalyzerError
from ..models.chart import BaziChart

__all__ = [
    "Analyzer",
    "AnalysisContext",
    "AnalyzerRegistry",
    "default_context",
]


@dataclass(frozen=True, slots=True)
class AnalysisContext:
    """分析器运行时上下文。

    把「分析器可能需要的额外数据」集中在这里，
    以后新增需求（例如需要出生地经度推算星运、需要农历日期推神煞）
    只需给本类加字段，分析器签名保持稳定。
    """

    options: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.options.get(key, default)


@runtime_checkable
class Analyzer(Protocol):
    """分析器协议。

    实现者只需提供 `key`、`label` 与 `analyze` 三个成员，
    无需继承任何基类（结构化子类型）。
    """

    key: str
    label: str

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> Any:
        """读取命盘骨架，返回可 JSON 序列化的分析结果。"""
        ...


class AnalyzerRegistry:
    """分析器注册中心。

    典型用法::

        registry = AnalyzerRegistry.default()
        registry.register(MyStarFortuneAnalyzer())     # 扩展：星运
        extras = registry.run_all(chart)
    """

    def __init__(self) -> None:
        self._analyzers: dict[str, Analyzer] = {}
        self._order: list[str] = []

    # ------------------------------------------------------------ 注册管理 --
    def register(self, analyzer: Analyzer, *, override: bool = False) -> AnalyzerRegistry:
        """注册分析器。

        :param override: 同名时是否覆盖。默认 False（避免无意覆盖内置实现）
        """
        if analyzer.key in self._analyzers and not override:
            raise AnalyzerError(
                f"分析器 key 重复: {analyzer.key!r}",
                detail={"key": analyzer.key},
            )
        if analyzer.key not in self._analyzers:
            self._order.append(analyzer.key)
        self._analyzers[analyzer.key] = analyzer
        return self

    def unregister(self, key: str) -> None:
        if key in self._analyzers:
            del self._analyzers[key]
            self._order.remove(key)

    def available(self) -> tuple[dict[str, str], ...]:
        """列出已注册分析器（key 与中文名）。"""
        return tuple(
            {"key": k, "label": self._analyzers[k].label} for k in self._order
        )

    def __contains__(self, key: object) -> bool:
        return key in self._analyzers

    # ------------------------------------------------------------ 执行调度 --
    def run_all(self, chart: BaziChart, context: AnalysisContext | None = None) -> dict[str, Any]:
        """执行全部已注册分析器。"""
        return self._run(chart, self._order, context)

    def resolve(self, keys: list[str] | tuple[str, ...]) -> list[str]:
        """把用户给出的分析器标识解析为已注册的 key 列表。

        同时接受英文 key（``kongWang``）与中文名（``空亡``），
        忽略大小写与首尾空白。

        **未知标识会抛出 `AnalyzerError`，而不是被静默丢弃。**
        曾经这里直接过滤掉不认识的 key，导致调用方写了错别字却拿到
        `ok: true` 和一个空结果，问题极难定位。
        """
        by_label = {a.label: k for k, a in self._analyzers.items()}
        resolved: set[str] = set()
        unknown: list[str] = []
        for raw in keys:
            token = str(raw).strip()
            if token in self._analyzers:
                resolved.add(token)
                continue
            if token in by_label:
                resolved.add(by_label[token])
                continue
            # 再做一次大小写不敏感的 key 匹配
            lowered = token.lower()
            hit = next((k for k in self._order if k.lower() == lowered), None)
            if hit is not None:
                resolved.add(hit)
                continue
            unknown.append(token)

        if unknown:
            raise UnknownAnalyzerError(
                f"未知的分析器: {', '.join(unknown)}",
                detail={
                    "unknown": unknown,
                    "available": list(self._order),
                    "availableLabels": [self._analyzers[k].label for k in self._order],
                },
            )
        return [k for k in self._order if k in resolved]

    def run_selected(
        self,
        chart: BaziChart,
        keys: list[str] | tuple[str, ...],
        context: AnalysisContext | None = None,
    ) -> dict[str, Any]:
        """只执行指定的分析器（支持 key 或中文名）。"""
        return self._run(chart, self.resolve(keys), context)

    def _run(
        self,
        chart: BaziChart,
        keys: list[str],
        context: AnalysisContext | None,
    ) -> dict[str, Any]:
        ctx = context or default_context()
        extras: dict[str, Any] = {}
        for key in keys:
            analyzer = self._analyzers[key]
            try:
                extras[key] = analyzer.analyze(chart, ctx)
            except AnalyzerError:
                raise
            except Exception as exc:  # noqa: BLE001 - 单个分析器失败不应拖垮整盘
                raise AnalyzerError(
                    f"分析器 {key!r} 执行失败: {exc}",
                    detail={"key": key, "error": str(exc)},
                ) from exc
        return extras

    # -------------------------------------------------------------- 工厂 --
    @classmethod
    def default(cls) -> AnalyzerRegistry:
        """构造内置默认注册表。

        采用延迟导入，避免 `analyzers` 包与 `models` 包互相引用形成环。
        """
        from . import BUILTIN_ANALYZERS

        registry = cls()
        for analyzer in BUILTIN_ANALYZERS:
            registry.register(analyzer)
        return registry


def default_context(**options: Any) -> AnalysisContext:
    """构造默认上下文。"""
    return AnalysisContext(options=dict(options))


# 供测试与外部扩展使用的轻量工厂
AnalyzerFactory = Callable[[], Analyzer]
