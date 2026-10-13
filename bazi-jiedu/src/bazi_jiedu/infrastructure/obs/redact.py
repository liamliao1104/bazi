"""PII 擦除与脱敏日志过滤器。

## 先说清楚这层的定位

**日志脱敏是兜底，不是保障。** 真正的保障是"不把出生信息写进日志"——
所以本项目的日志只记指纹、报告 ID、章节 key、耗时、token 数，
从来不记 chart 原文。既然如此，为什么还要这个过滤器？

因为"从来不记"是一个**靠人守**的约定，而人会犯错：某天有人为了排障
打了一行 `logger.debug("chart=%s", chart)`，出生时间就进了日志文件，
并且很难在事后发现。过滤器把这类失误的后果从"泄漏"降级为"日志里
少了一段信息"，代价只有几行代码，非常划算。

## 擦除是启发式

正则不可能覆盖所有 PII 形态。这里只锚定出现频率最高、后果最重的几类：

    - API 密钥（我们自己的 Key 泄漏是最严重的事故）
    - 请求里的 Bearer 令牌
    - 结构化的出生字段（JSON 里的 city / birthTime / 经纬度 / 姓名）
    - 中文语境下的「出生时间：…」
    - 手机号、身份证号

误伤是可接受的：日志少几个数字，比泄漏一个身份证号好得多。
反向的误判（漏擦）才是要防的，所以规则宁可宽一点。
"""

from __future__ import annotations

import logging
import re
from typing import Final

__all__ = [
    "PIIRedactingFilter",
    "redact_text",
    "install_redacting_filter",
    "HIDDEN",
]

HIDDEN: Final[str] = "[已隐去]"

# 顺序有意义：密钥类规则放在最前面，避免它被后面的通用规则切碎后漏擦。
_PATTERNS: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    # ---- 密钥与令牌 ----
    (
        re.compile(r"(?i)\b(?:authorization|api[_-]?key|apikey|token|secret)\b\s*[:=]\s*\S+"),
        HIDDEN,
    ),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}"), f"Bearer {HIDDEN}"),
    # 智谱 Key 形如 32 位十六进制 + 点 + 16 位混合串
    (re.compile(r"\b[0-9a-fA-F]{32}\.[A-Za-z0-9]{8,}\b"), HIDDEN),
    # ---- 结构化出生字段 ----
    (
        re.compile(
            r'"(?:name|realName|birthName|city|birthCity|birthPlace|birthTime|'
            r'birthDate|birthDateTime|longitude|latitude|lng|lat)"\s*:\s*'
            r'(?:"[^"]*"|[-\d.]+)'
        ),
        f'"[出生字段]": "{HIDDEN}"',
    ),
    # ---- 中文标签形式 ----
    (
        re.compile(r"(出生时间|出生日期|出生地点|出生地|生辰|姓名)\s*[:：]\s*\S+"),
        rf"\1：{HIDDEN}",
    ),
    # ---- 证件与联系方式 ----
    (re.compile(r"\b1[3-9]\d{9}\b"), "1**********"),
    (re.compile(r"\b\d{17}[\dXx]\b"), HIDDEN),
    # ---- 兜底：日期 + 空格 + 时刻 ----
    # 只擦"空格分隔"的形态（CLI 入参就是这种写法），
    # 刻意放过 ISO 的 T 分隔形态 —— 报告时间戳是 T 分隔的，
    # 擦掉它会让日志彻底失去排障价值。
    (
        re.compile(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}[ \u3000]\d{1,2}:\d{2}(?::\d{2})?\b"),
        HIDDEN,
    ),
)


def redact_text(text: str) -> str:
    """擦除文本中的 PII。"""
    if not text:
        return text
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class PIIRedactingFilter(logging.Filter):
    """在日志落盘前擦除消息里的 PII。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)

        args = record.args
        if isinstance(args, tuple):
            record.args = tuple(
                redact_text(item) if isinstance(item, str) else item for item in args
            )
        elif isinstance(args, dict):
            record.args = {
                key: (redact_text(value) if isinstance(value, str) else value)
                for key, value in args.items()
            }
        return True


def install_redacting_filter(logger: logging.Logger | None = None) -> PIIRedactingFilter:
    """把过滤器挂到指定 logger（默认根 logger）。

    幂等：重复调用不会挂上多个同类型过滤器。
    """
    target = logger or logging.getLogger()
    for existing in target.filters:
        if isinstance(existing, PIIRedactingFilter):
            return existing
    guard = PIIRedactingFilter()
    target.addFilter(guard)
    return guard
