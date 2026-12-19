"""生成策略。

两种策略共用同一套章节定义、证据包、校验与内容审核逻辑，
差异只在**编排顺序**上：

    sectioned       分段生成（默认）—— 按叙述依赖分层，同层并发
    skeleton_first  两阶段生成 —— 先生成全书骨架，再逐节成文

新增一种策略：实现 `GenerationStrategy` 协议并注册，不改既有代码。
"""

from __future__ import annotations

from .base import (
    GenerationDeps,
    GenerationJob,
    GenerationStrategy,
    NullProgressSink,
    ProgressSink,
    SectionGenerator,
    StrategyOutcome,
)
from .sectioned import SectionedStrategy
from .skeleton_first import SkeletonFirstStrategy

__all__ = [
    "GenerationDeps",
    "GenerationJob",
    "GenerationStrategy",
    "NullProgressSink",
    "ProgressSink",
    "SectionGenerator",
    "StrategyOutcome",
    "SectionedStrategy",
    "SkeletonFirstStrategy",
    "StrategyRegistry",
    "default_strategy_registry",
]


class StrategyRegistry:
    """策略注册表。"""

    def __init__(self, strategies: tuple[GenerationStrategy, ...] = ()) -> None:
        self._strategies: dict[str, GenerationStrategy] = {}
        for strategy in strategies:
            self.register(strategy)

    def register(self, strategy: GenerationStrategy) -> None:
        self._strategies[strategy.key] = strategy

    def get(self, key: str) -> GenerationStrategy:
        from ...domain.errors import InvalidOptionError

        strategy = self._strategies.get(key)
        if strategy is None:
            raise InvalidOptionError(
                f"未实现的生成策略: {key!r}",
                detail={"accepted": list(self._strategies)},
            )
        return strategy

    def describe(self) -> list[dict[str, object]]:
        return [
            {
                "key": key,
                "label": strategy.label,
                "description": getattr(strategy, "description", ""),
                "default": key == "sectioned",
            }
            for key, strategy in self._strategies.items()
        ]


def default_strategy_registry() -> StrategyRegistry:
    return StrategyRegistry((SectionedStrategy(), SkeletonFirstStrategy()))
