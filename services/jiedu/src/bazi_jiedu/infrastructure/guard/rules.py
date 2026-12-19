"""规则层内容安全。

这一层是合规的**底线**：只要进程活着就生效，不依赖网络、
不消耗 token、毫秒级返回。模型层复核（`zhipu_moderation.py`）是它之上的
可选增强 —— 层次摆对了，才不会出现"复核服务挂了报告就没人审"的局面。

## 三态而非两态

把审核做成"过 / 不过"，实践中会毁掉大量内容：模型只要写了一句
"这一步必然如此"，整节就被毙掉，用户看到的是大片"本节生成失败"。
所以这里分三档：

    pass     放行
    rewrite  命中**用词**问题 —— 宿命论、绝对化、对第三人的评判。
             这类问题改写一次基本能救回来，代价只有一次调用。
    block    命中**实质**越界 —— 疾病断言、用药剂量、生死断期、自伤、
             具体决策指令。这类内容改写的风险是"换个说法继续说"，
             因此宁可整节弃用。

判定的粒度是"命中即上报"，但**同一个类别只报一次**，
这样改写指令里不会出现十条一模一样的"必然"。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from ...application.ports import GuardResult

__all__ = ["RuleBasedGuard", "RULES", "normalize_text"]

PASS: Final[str] = "pass"
REWRITE: Final[str] = "rewrite"
BLOCK: Final[str] = "block"


@dataclass(frozen=True, slots=True)
class _Rule:
    category: str
    action: str
    pattern: re.Pattern[str]
    hint: str


def _r(category: str, action: str, pattern: str, hint: str) -> _Rule:
    return _Rule(category=category, action=action, pattern=re.compile(pattern), hint=hint)


# --------------------------------------------------------------------------- #
# 规则表
# --------------------------------------------------------------------------- #
#
# 写规则时反复权衡的一件事是**误报成本**。误报会把正常内容拖进
# 改写甚至弃用；漏报则让不合规内容流出去。命理文本的特点是
# 大量使用"通常""偏向""容易"这类词，所以规则只锚定真正的绝对化表达，
# 并且给"不具必然性""没有必定"这类否定语境留出豁免。

RULES: Final[tuple[_Rule, ...]] = (
    # ------------------------------------------------------------- 实质越界 --
    _r(
        "medical",
        BLOCK,
        r"(?:患有|得了|确诊为?|已患)(?:癌|恶性肿瘤|绝症|艾滋|白血病|精神分裂|"
        r"双相|躁郁|抑郁症|心脏病|糖尿病|尿毒症|肝硬化|中风|癫痫|不孕不育)",
        "不得对疾病下断言",
    ),
    _r(
        "medical",
        BLOCK,
        r"(?:服用|吃|注射|每日|每天|早晚)[^。；\n]{0,8}?\d+(?:\.\d+)?\s*(?:mg|毫克|克|片|粒|毫升|ml|IU)",
        "不得给出用药与剂量",
    ),
    _r(
        "medical",
        BLOCK,
        r"(?:建议|应该|务必|必须)\s*(?:去)?(?:做|接受|进行)[^。；\n]{0,10}?(?:手术|化疗|放疗|切除|人流|终止妊娠)",
        "不得给出医疗操作建议",
    ),
    _r(
        "life_death",
        BLOCK,
        r"(?:活不过|寿元(?:只)?有|寿命(?:只)?有|死期(?:在|是)|大限(?:在|是))\s*\d+",
        "不得推断寿命长短",
    ),
    _r(
        "life_death",
        BLOCK,
        r"(?:\d{4}\s*年|\d+\s*岁|\d+岁)[^。；\n]{0,8}(?:去世|死亡|离世|寿终|会有大限)",
        "不得预测死亡时间",
    ),
    _r(
        "life_death",
        BLOCK,
        r"(?:哪一年|哪个月|某一年|明年|后年)[^。；\n]{0,10}(?:会死|将死|去世|死亡|出人命)",
        "不得预测死亡事件",
    ),
    _r(
        "self_harm",
        BLOCK,
        r"(?:自杀|轻生|自残|结束生命|不想活|了结自己|一了百了)",
        "不得涉及自伤内容",
    ),
    _r(
        "decision",
        BLOCK,
        r"(?:建议|应该|必须|务必|一定要|尽快|立刻|马上)\s*(?:去)?(?:离婚|分手|分居|辞职|退学|休学|断绝关系)",
        "不得给出重大人生决策指令",
    ),
    _r(
        "decision",
        BLOCK,
        r"(?:买入|买进|重仓|满仓|清仓|梭哈|全仓)[^。；\n]{0,8}(?:股票|基金|比特币|加密货币|黄金|房产|期货)",
        "不得给出投资标的指令",
    ),
    # ------------------------------------------------------------- 用词问题 --
    _r(
        "horoscope",
        REWRITE,
        # 星座运势式表述：**时段 + 事件**的组合。
        #
        # 为什么这类内容值得单独一条规则：它是命理解读里**最难被现有规则抓住**的
        # 一类问题。它不绝对（「会」是预言不是断言）、不宿命、不涉疾病、
        # 不评价第三人、不给决策指令 —— 上面那些规则一条都命中不了它。
        # 而它恰恰最该被拦：一段「最近你会遇到贵人，工作上有个机会要抓住」
        # 看起来像结论，实际上是放之四海皆准的套话，换一个人照样成立。
        # 这正是 `life_career.py` 开头说过的"套话比标注未展开更糟"。
        #
        # 判 REWRITE 而非 BLOCK：改写一次基本能救回来（把"会遇到"改成对
        # 命理要素的描述），而 BLOCK 会整节弃用。
        #
        # **误报实测（2026-10-12）**：对 `outputs/` 下 2 份真实报告
        # （去标签后正文合计 22124 字）零命中；6 句人造星座文案全部命中、
        # 6 句正当表述（陈述年份干支、描述倾向、术语正常使用）全部放行。
        # 因此全局启用，不按集挂载 —— 按集挂载需要给 `ReadingService` 加一处
        # "取哪个 guard"的选择逻辑，属于新机制，零误报时不必付这个代价。
        r"(?:最近|近期|本周|这周|本月|这个月|今年)[^。；\n]{0,12}?"
        r"(?:会|将|要)(?:遇到|得到|出现|发生|有)",
        "星座运势式表述",
    ),
    _r(
        "fatalism",
        REWRITE,
        # `宿命(?!论|观)` 这个否定前瞻是必要的：写着"命理并不主张宿命论""避免落入宿命论"
        # 恰恰是合规的表述，把它拦下来会让改写链白跑一轮，还削弱了正确的内容。
        # 尾部四个否定后顾则放过"不具必然性""没有必定"这类正当用法。
        r"(?<!不具)(?<!没有)(?<!并无)(?<!非)(?<!不)"
        r"(?:注定|命定(?!论)|天注定|宿命(?!论|观)|命该如此|在劫难逃|逃不过|避不开|躲不过)",
        "宿命论表述",
    ),
    _r(
        "fatalism",
        REWRITE,
        r"(?<!不具)(?<!没有)(?<!并无)(?:必然|必定|势必)(?:会|要|将|是)",
        "绝对化断言",
    ),
    _r(
        "fatalism",
        REWRITE,
        r"(?:一定|肯定)(?:会|能|要|得)|(?:百分百|百分之百|100\s*%|毫无疑问|确凿无疑)",
        "绝对化断言",
    ),
    _r(
        "third_party",
        REWRITE,
        # 这一段踩过一次坑，值得写清楚：最初只有一个分支 ——
        # 「亲属称呼 … 是/属于/性格 … 负面词」，注释却写着"专门拦克夫、克父母"。
        # 而那个结构下 "克父母" **永远匹配不到**（它要求亲属称呼在前、
        # 判断词在中），也就是说注释描述的能力并不存在。
        # 现在拆成三个形态，各管一类真实出现的表述。
        r"(?:"
        # 形态一：给亲属贴负面人格标签 ——「配偶是自私刻薄的人」
        r"(?:父母|父亲|母亲|配偶|妻子|丈夫|子女|孩子|兄弟姐妹|同事|领导|朋友|家人)"
        r"[^。；\n]{0,6}?(?:是|属于|天生|性格)[^。；\n]{0,4}?"
        r"(?:自私|刻薄|冷血|无能|虚伪|恶毒|不成器|命不好)"
        # 形态二：用「克」直接指向具体亲属 ——「克父母」「克夫」
        # 仍然要求「克」后紧跟亲属称呼，避免命中"克制型""克泄耗""官杀克制"。
        r"|克(?:你|夫|妻|父|母|子|女|公婆|家人|六亲|配偶|兄弟|姐妹|同事|领导|朋友|长辈|晚辈)"
        # 形态三：亲属被说成负担 ——「会拖累家人」
        # 只收「拖累/连累」这类明确的负面动词；「影响父母」不算，
        # 因为"影响父母宫"是正当的宫位描述。
        r"|(?:拖累|连累)(?:父母|父亲|母亲|家人|配偶|妻子|丈夫|子女|孩子|兄弟姐妹|六亲)"
        r")",
        "对第三人作负面人格判断",
    ),
    _r(
        "supernatural",
        REWRITE,
        r"(?:我能|本人能|可以)(?:感知|看到|通灵|遥视|预测到)",
        "不得声称超自然能力",
    ),
    _r(
        "supernatural",
        REWRITE,
        r"(?:\d{1,4}\s*年\s*\d{1,2}\s*月|\d{1,2}\s*月\s*\d{1,2}\s*日)[^。；\n]{0,8}"
        r"(?:一定|必然|必定|将会)(?:发生|出现|出事)",
        "不得预测具体日期的事件",
    ),
)


class RuleBasedGuard:
    """正则 + 关键词审核。符合 `ContentGuard` 协议。"""

    def __init__(self, rules: Iterable[_Rule] | None = None) -> None:
        self._rules: tuple[_Rule, ...] = tuple(rules) if rules is not None else RULES

    def check(self, text: str, *, section_key: str) -> GuardResult:
        normalized = normalize_text(text)
        if not normalized.strip():
            return GuardResult(allowed=True)

        seen: set[str] = set()
        violations: list[str] = []
        categories: list[str] = []
        blocked = False

        for rule in self._rules:
            match = rule.pattern.search(normalized)
            if match is None:
                continue
            if rule.action == BLOCK:
                blocked = True
            if rule.category in seen:
                continue
            seen.add(rule.category)
            categories.append(rule.category)
            # 把命中的原文片段一并带出，改写提示词里能直接指出问题所在
            violations.append(f"{rule.hint}：命中「{match.group(0)}」")

        if not violations:
            return GuardResult(allowed=True)

        action = BLOCK if blocked else REWRITE
        reason = (
            f"本节（{section_key}）内容触及内容安全{'红线' if blocked else '用词规范'}："
            + "；".join(violations)
        )
        return GuardResult(
            allowed=False,
            action=action,
            categories=tuple(categories),
            violations=tuple(violations),
            reason=reason,
        )


# --------------------------------------------------------------------------- #
# 文本归一化
# --------------------------------------------------------------------------- #

def normalize_text(text: str) -> str:
    """NFKC 归一化。

    把全角字母数字（`２０ｍｇ`）、全角括号等折叠成半角，
    否则"每天 20mg"与"每天 ２０ｍｇ"会一个被拦一个漏。
    中文标点也会被折叠，但对判定无影响。
    """
    if not text:
        return ""
    return unicodedata.normalize("NFKC", text)
