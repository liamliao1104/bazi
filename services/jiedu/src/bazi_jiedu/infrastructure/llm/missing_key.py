"""缺凭据占位：构造时通过，被调用时才报错。

## 为什么需要它

`/health`、`/v1/meta`、`/v1/sections`、`bazi-jiedu meta` 这类端点**不调用模型**，
却都要经过组合根装配。如果组合根硬性要求凭据，就会出现一个很别扭的局面：

    部署方在配好 Key 之前，问不出"这个服务提供哪些章节、限额多少" ——
    而这恰恰是写对接代码的第一步。

更糟的是它还会连带毁掉自检能力：进程起不来，`/health` 也就无从探起，
排查的人只能去翻启动日志。

## 它不能用来生成

`ensure_ready()` 与 `complete()` 都抛 `ConfigurationError`，错误文案与
`Settings.validate` 共用同一个构造函数 —— 两处文案若不一致，
排障的人会以为是两个问题。

前者管**提交前**（异步接口据此返回 503），后者管**调用时**（同步路径
与万无一失的兜底）。两个都留着：只留后者，缺凭据的部署会先收到 202。

组合根默认仍是**严格模式**：只有显式声明"本路径不涉及生成"的调用方
（`serve` 与能力查询命令）才会拿到本实现。生成路径拿不到它，
所以"配错了 Key 却不报错、一直生成空报告"这种事不会发生。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import ClassVar

from ...application.ports import LLMRequest, LLMResponse
from ...domain.errors import ConfigurationError
from ..config import missing_api_key_error

__all__ = ["MissingApiKeyProvider"]


class MissingApiKeyProvider:
    """只会在被调用时报错的 `LLMProvider`。"""

    # 它当然不是"某个提供方"。用一个明确的取值而不是留空，是为了让
    # `/v1/meta` 的 `models.provider` 能如实说出"这份装配其实没有
    # 可用的模型" —— 留空会被下游当成"未知"，而未知是两种情况里
    # 更没用的那一种。
    provider_id: ClassVar[str] = "none"

    def __init__(
        self, error_factory: Callable[[], ConfigurationError] = missing_api_key_error
    ) -> None:
        """`error_factory` 让"Key 写坏了"复用同一条宽容路径。

        两种局面在能力层面是同一件事 —— **没有可用凭据**：
        一种是 Key 没配，一种是 Key 配错了（复制时带进了中文）。两者都
        只该挡住生成，不该挡住 `/health`、`/v1/meta` 这些自检端点。
        但报错文案必须分开：说成"未配置 Key"，会让一个明明写了 Key
        的人反复去确认那一行是否存在，而问题其实是那一行的内容。

        刻意用工厂而不是错误实例：错误对象可以被反复抛出，但每次抛的是
        同一个对象，异常链会互相串味，排查时看到的堆栈指向第一次抛出点。
        """
        self._error_factory = error_factory

    def complete(self, request: LLMRequest) -> LLMResponse:
        raise self._error_factory()

    def ensure_ready(self) -> None:
        """明确自报"我没准备好"。

        这一句是本实现存在的**主要价值**，而不是 `complete()` 里那次抛错：
        异步接口靠它在提交前就把 503 交出去，而不是先回一个 202、
        再让任务在后台变成失败。少了它，缺凭据的部署会呈现为
        "接口通、每单都失败"——最难定位的那一类故障。
        """
        raise self._error_factory()

    def __repr__(self) -> str:
        return "MissingApiKeyProvider()"
