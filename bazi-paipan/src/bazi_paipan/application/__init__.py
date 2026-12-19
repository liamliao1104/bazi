"""应用层。

以「用例」为单位编排领域能力，向上暴露稳定的服务门面。

    dto       输入归一化与选项解析
    service   排盘用例编排（BaziService 门面 + 组合根）

本层只依赖领域层；基础设施实现通过构造函数注入。
"""

from .dto import SUPPORTED_DATE_RANGE, CastOptions, CastRequest, parse_datetime
from .service import BaziService, DstResolver, create_default_service

__all__ = [
    "CastRequest",
    "CastOptions",
    "parse_datetime",
    "SUPPORTED_DATE_RANGE",
    "BaziService",
    "DstResolver",
    "create_default_service",
]
