"""领域异常。

领域层只抛出本模块定义的异常，不关心上层如何呈现（HTTP 状态码、CLI 错误输出等）。
接口层负责把领域异常翻译为对应的传输格式。
"""

from __future__ import annotations

from typing import Any


class BaziError(Exception):
    """所有领域异常的基类。"""

    code: str = "BAZI_ERROR"

    def __init__(self, message: str, *, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail or {}


class InvalidBirthInputError(BaziError):
    """出生信息非法（缺字段、格式错误、超出支持范围等）。"""

    code = "INVALID_BIRTH_INPUT"


class UnsupportedDateRangeError(InvalidBirthInputError):
    """出生日期超出历法引擎的支持区间。"""

    code = "UNSUPPORTED_DATE_RANGE"


class UnknownLocationError(BaziError):
    """无法解析出生地。"""

    code = "UNKNOWN_LOCATION"


class AnalyzerError(BaziError):
    """分析器执行失败。"""

    code = "ANALYZER_ERROR"


class UnknownAnalyzerError(AnalyzerError):
    """请求了未注册的分析器。

    刻意与「分析器执行失败」区分开：前者是**调用方**传错了标识（客户端错误，HTTP 400），
    后者是服务端插件自身出错（HTTP 500）。混用会让排障方向完全跑偏。
    """

    code = "UNKNOWN_ANALYZER"
