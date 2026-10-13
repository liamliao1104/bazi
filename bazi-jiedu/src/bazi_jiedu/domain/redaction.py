"""脱敏：把报告里不该流出的东西摘掉。

## 这一层要解决什么

报告是**会离开服务控制范围的产物** —— 导出成 Markdown 贴进聊天窗口、
以 JSON 存进调用方的数据库、被小程序转发给第三方。所以它不能顺手
把"姓名 + 出生日期 + 出生地"抄一份出去：这份报告一旦泄漏，泄漏的
就不只是一份命理分析，而是一条完整的身份记录。

## 脱敏的边界（必须说清楚，否则会被误当成"匿名化"）

**能摘的**：民用时间的字面表述与地点标识 ——
`1990-05-20 14:30:00`、`出生时间：…`、`浙江省杭州`、`120.1551`。

**摘不掉的**：四柱本身。`庚午 辛巳 乙酉 癸未` 是这份报告的产品内容，
而它本身就是出生时刻的函数 —— 去掉它，报告就没有内容可读了。
所以本模块的定位是"**不让报告成为一份身份副本**"，而不是
"让报告无法回溯到具体的人"。任何声称做到了后者的实现都在说大话，
此处不承诺。

同理，历法修正量（经度修正 0.62 分钟、均时差 3.54 分钟）也保留：
它们是"展示推导过程"这一核心需求的载体，且是**过程量**而非原始时刻。
要注意它并不完全无信息 —— 经度修正量是经度的线性编码 —— 这是
一个有意识的取舍，记录在此以免将来被当成疏漏。

## 为什么它属于领域层而不是基础设施层

"这份产物里可以出现什么"是关于产物本身的规则，与谁来渲染、
存到哪里无关。放进基础设施层，就会出现 `to_dict_redacted()` 与
Markdown 渲染各写一份清单的局面 —— 那种重复迟早会分叉，
典型后果是"JSON 脱敏了、Markdown 没脱敏"。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any, Final

__all__ = [
    "HIDDEN",
    "UNSAFE_KEYS",
    "CHART_UNSAFE_KEYS",
    "scrub_text",
    "scrub_value",
    "without_keys",
]


HIDDEN: Final[str] = "[已脱敏]"

# 这些键一旦出现，其**取值**就是身份信息，直接整键丢弃。
#
# 刻意不含 `name`：四柱神煞、术语等嵌套结构里 `name` 是正当字段
# （`shenSha.items[].name = "天乙贵人"`）。把这个键塞进来做递归剥离，
# 会把神煞的名字全部抹掉。姓名只可能出现在命盘摘要的顶层，
# 因此它单独放在 `CHART_UNSAFE_KEYS` 里，只做顶层剥离。
UNSAFE_KEYS: Final[frozenset[str]] = frozenset(
    {
        # 排盘结果 `calendar` 块里的民用时刻字面量
        "clockTime",
        "standardTime",
        "trueSolarTime",
        "utcTime",
        "jieStartTime",
        "nextJieTime",
        "dayBasisDate",
        "solarYear",
        # 出生资料的常见写法（不同上游可能用不同键名）
        "localTime",
        "solarDate",
        "birthday",
        "birthTime",
        "birth_time",
        "birthDate",
        "birthDateTime",
        "birthPlace",
        "birthCity",
        "birth_place",
        "city",
        "longitude",
        "latitude",
        "lng",
        "lat",
    }
)

# 命盘摘要顶层的剥离清单：在 `UNSAFE_KEYS` 之上补上姓名。
CHART_UNSAFE_KEYS: Final[frozenset[str]] = UNSAFE_KEYS | {"name", "realName", "birthName"}

# 绝对日期或时刻。只锚定"年月日"这一级，**刻意不锚定裸年份**：
# 大运与流年的 `startYear = 1995`、`year = 2027` 是报告的正常内容，
# 擦掉它们会让"你 2027 年进入下一步大运"这类叙述彻底失据。
#
# 覆盖三种写法：`1990-05-20 14:30:00`、`1990/5/20`、`1990年5月20日`。
_ABSOLUTE_TIME_RE: Final[re.Pattern[str]] = re.compile(
    r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?"
    r"(?:[ T\u3000]\d{1,2}:\d{2}(?::\d{2})?)?"
)


def scrub_text(text: str) -> str:
    """擦掉文本中的绝对日期/时刻。"""
    if not text:
        return text
    return _ABSOLUTE_TIME_RE.sub(HIDDEN, text)


def scrub_value(value: Any) -> Any:
    """递归脱敏任意取值。

    对 Mapping 丢弃 `UNSAFE_KEYS`，对字符串擦除绝对时刻，
    其余类型原样返回。序列只改变元素、不改变容器类型 ——
    调用方拿到的结构形状应与输入一致，否则前端要为空列表
    和空元组写两套分支。
    """
    if isinstance(value, Mapping):
        return {
            str(key): scrub_value(item)
            for key, item in value.items()
            if str(key) not in UNSAFE_KEYS
        }
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, tuple):
        return tuple(scrub_value(item) for item in value)
    if isinstance(value, list):
        return [scrub_value(item) for item in value]
    return value


def without_keys(mapping: Mapping[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    """丢掉指定键，保留其余键值（值不做处理）。"""
    drop = set(keys)
    return {str(key): value for key, value in mapping.items() if str(key) not in drop}
