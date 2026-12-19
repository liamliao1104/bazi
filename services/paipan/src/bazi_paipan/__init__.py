"""八字排盘引擎。

分层结构（依赖方向单向向内）：

    interfaces      接口层    REST API / CLI / Skill 适配器
        |
    application     应用层    用例编排与门面（BaziService）
        |
    domain          领域层    纯业务规则：历法、四柱、大运、分析器
        ^
    infrastructure  基础设施  天文算法、城市数据、夏令时规则

核心特性：
    * 核心库零第三方依赖，纯标准库实现，可嵌入任意运行时
    * 节气精度经 JPL DE421 行星历表交叉验证，偏差 ≤ 2.1 秒
    * 分析器插件化，新增星运、神煞等维度无需改动主流程
    * REST / CLI / Skill 三种入口共用同一路由内核，行为天然一致

快速上手::

    from bazi_paipan import create_default_service

    service = create_default_service()
    result = service.cast_dict({
        "birthTime": "1990-05-20 14:30",
        "gender": "男",
        "city": "杭州",
    })
    print(result["summary"]["eightCharacters"])
"""

from __future__ import annotations

from .application.service import BaziService, create_default_service
from .domain.errors import (
    AnalyzerError,
    BaziError,
    InvalidBirthInputError,
    UnknownAnalyzerError,
    UnknownLocationError,
    UnsupportedDateRangeError,
)
from .domain.models.chart import BaziChart

__version__ = "0.1.0"
__all__ = [
    "__version__",
    "BaziService",
    "BaziChart",
    "create_default_service",
    "BaziError",
    "InvalidBirthInputError",
    "UnsupportedDateRangeError",
    "UnknownLocationError",
    "AnalyzerError",
    "UnknownAnalyzerError",
]
