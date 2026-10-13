"""领域层。

包含纯业务规则：
    - models      值对象 / 实体 / 聚合根
    - calendar    历法引擎（儒略日、节气、真太阳时）
    - calculators 排盘算法（四柱、大运、流年）
    - analyzers   可插拔分析器（空亡、神煞、星运……）

本层**不依赖任何第三方库**，也不感知 HTTP / CLI / 数据库等基础设施，
因此可以被 Web 服务、微信小程序后端、WorkBuddy Skill 直接复用。
"""

from .errors import (
    AnalyzerError,
    BaziError,
    InvalidBirthInputError,
    UnknownAnalyzerError,
    UnknownLocationError,
    UnsupportedDateRangeError,
)

__all__ = [
    "BaziError",
    "InvalidBirthInputError",
    "UnsupportedDateRangeError",
    "UnknownLocationError",
    "AnalyzerError",
    "UnknownAnalyzerError",
]
