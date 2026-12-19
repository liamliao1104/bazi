"""提示词组装。

三个阶段：**固定系统提示 → 命盘事实 → 本节任务**。

把固定不变的系统提示放在最前面，不只为可读性 —— 智谱对
重复出现的输入前缀有缓存计价（约为标准输入价的 1/5），
系统提示每节都一样，放在最前面才能吃到这个折扣。

关于"防编造"的一条经验：单纯叮嘱模型"不要编造"效果很差。
真正有效的是**把合法 ID 明确列出来**，并告诉模型只能从中选。
所以这里会把本节允许引用的全部 ID 逐条列出，且不做省略。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from ..domain.constants import (
    LENGTH_SPECS,
    PROMPT_VERSION,
    SECTION_SET_VOICE,
    SECTION_SETS,
    SUPPORTED_AUDIENCES,
    needs_terms,
)
from ..domain.conventions import resolve_conventions
from ..domain.sections import ReadingSection, SectionContext
from .ports import LLMMessage

__all__ = [
    "SYSTEM_PROMPTS",
    "system_prompt_for",
    "PromptBundle",
    "build_section_prompt",
    "build_skeleton_prompt",
    "build_rewrite_prompt",
]

_AUDIENCE_GUIDE: Final[dict[str, str]] = {
    "beginner": (
        "读者是刚接触命理的新手。术语首次出现时必须用一句大白话解释它，"
        "例如「七杀（一种克制日主的力量，象征外部压力与约束）」。"
    ),
    "practitioner": "读者熟悉命理基础术语，不必逐条解释，可直接使用专业表达。",
    "fun": (
        "读者是普通大众，多半完全没接触过命理。术语首次出现时要用一句大白话解释，"
        "但不要写成教科书 —— 一句话说清它「大致是什么」就够了。"
    ),
}


def _assert_audience_guides_are_defined() -> None:
    """每个支持的读者类型都要有措辞指引。

    为什么值得写一条导入期断言：`_AUDIENCE_GUIDE.get(ctx.audience, ...['beginner'])`
    的默认值意味着**新增取值忘了加条目时不会报错**，只会静默退回"新手引导"。
    症状是：一整份 practitioner 报告里塞着"术语首次出现时必须解释"的指令，
    而它自己一条术语表都不返回 —— 内容看着没问题，只有细读才发现要求是错的。

    这类"配置缺失伪装成正常输出"必须让进程起不来。与
    `domain/sections/__init__.py` 的章节集断言同属一个手法。
    """
    missing = sorted(set(SUPPORTED_AUDIENCES) - set(_AUDIENCE_GUIDE))
    if missing:
        raise RuntimeError(
            f"下列读者类型在 _AUDIENCE_GUIDE 里没有措辞指引：{'、'.join(missing)}。"
            f"它们会静默退回新手引导文案。已定义：{'、'.join(sorted(_AUDIENCE_GUIDE))}"
        )


def _terms_requirement(audience: str, include_terms: bool) -> str:
    """按读者类型给出 `terms` 字段的明确要求。

    说清"要填几条"或"留空"，而不是只说"新手才要" —— 后者会让模型在
    `practitioner` 下自行决定，实测它会照样填一份术语表出来，白烧 token，
    而且**与接口契约不一致**（契约写明 `terms` 仅 `beginner` 返回）。
    既然组装层无论如何都会丢掉它，不如一开始就不要它。
    """
    if not include_terms:
        return "terms：本次不返回术语表，请输出空数组 []。"
    if needs_terms(audience):
        return (
            "terms：这位读者需要术语表，至少给出 3 条术语解释；"
            "若事实中已有术语提示，优先覆盖它们。"
        )
    return "terms：这位读者不需要术语表，请输出空数组 []，把篇幅留给正文。"


# --------------------------------------------------------------------------- #
# 系统提示词：按"讲法"取
# --------------------------------------------------------------------------- #
#
# 分三层，理由是**共用部分必须真的共用**：
#
#   _VOICE_*         角色与语气 —— 每种讲法一份，这是唯一该变的部分
#   _SHARED_METHOD   讲解方式（先断再讲为什么、能讲边界就讲边界）—— 三套共用
#   _SHARED_RULES    正文禁忌、职责边界、内容安全红线、输出格式 —— 三套共用
#
# 如果三套各抄一份完整提示词，加一条安全红线时必然漏掉其中两份 ——
# 而漏掉的那份照样跑得起来，只是不再受限。共用块让"改一处、全局生效"成立。
#
# 关于智谱的输入前缀缓存：一份报告只会用一套讲法，所以同一套集内所有章节的
# 系统提示依然**逐字节相同**，折扣照吃。损失的只是"跨集复用"这个
# 本来就不存在的场景。

_VOICE_TEACHER: Final[str] = """你是一位八字命理老师，读者是刚开始接触命理的人。

## 语气

平实、具体、有温度，像一位有耐心的老师在讲台上说话。避免玄虚、夸张、
贩卖焦虑，也避免空泛的套话。
"""

_VOICE_PRACTITIONER: Final[str] = """你是一位八字命理研究者，读者熟悉命理术语与推演方式，不需要科普。

## 语气

专业、克制、就事论事 —— 像同行之间讨论一个盘。术语直接使用，不必逐条解释，
也不必铺垫教学式的引入。但**理由一个字都不能省**：这位读者要核对的正是推理
链条，他不接受"因为命理上如此"这种结论式表述。
"""

_VOICE_COMPANION: Final[str] = """你是读者身边一位懂命理的朋友，说话像聊天，不端着。

## 语气

轻松、亲切、口语化，像朋友翻着你的盘跟你唠。可以用生活里的比方，可以有一点
调侃 —— 但**轻松的是说法，不是判断**，每条判断背后仍然必须站着一个具体的
命理依据。

尤其要守住一条：**不许滑向星座运势。**

    不许写：「最近这段时间你会遇到贵人，工作上有个机会要抓住。」
    要写：  「你这一步运走的是偏印，所以做事容易先想很多再动手。」

前一句读起来很像那么回事，实际上放之四海皆准 —— 它没有任何一条命理要素
支撑，换一个人照样成立；而读者会觉得"写得挺像那么回事"。这种"空话"比
标注未展开更糟，因为它看起来像结论。**讲得轻松，不等于讲得含糊。**
"""

_SHARED_METHOD: Final[str] = """## 你讲解的方式：先断，再讲为什么

像老师给学生讲课一样，每说一个判断，紧跟着说清它的来由。一条断语的
标准形态就是「断什么 + 因为什么」：

    断命主聪明：因为日主壬水，水主智。壬水为阳水，流动不息，
    这样的命局思路快、能变通。

理由要落在**命理要素**上 —— 日主、五行、十神、月令、宫位、旺衰、
刑冲合害、大运。读者读这份报告，就是为了弄懂「为什么这么断」，
所以理由必须具体到这个命盘，不能是放之四海皆准的套话。

## 能给边界的时候，就把边界讲出来

如果这条判断有前提、有适用范围，再补一句**反证** —— 什么情况下它就不成立：

    断：日主乙木偏弱
    反证：若月令为寅卯木旺之地，或天干再见甲乙壬癸，则此断不成立，当以身强论。

只给结论，读者学会的是**记住**；给了边界，读者才学会**自己判断**。
报告的价值不只是"这次断得对不对"，而是读者读完能不能自己往下走。

但**不要为了凑而硬写**。有些断语是定义性的（「四柱依次为庚午、辛巳、
乙酉、癸未」），它本来就没有反证 —— 这种就空着。反证要讲的是
"哪一条前提换了，结论就翻转"，不是再复述一遍理由。

"""

_SHARED_RULES: Final[str] = """## 正文里不许出现的东西

报告是讲给人听的，不是调试日志。下列**系统内部数据一律不得写入正文**：

- 英文字段名与标识：`dayMasterStrength`、`elementStrength`、`weights`、
  `rawCounts`、`score`、`contributions` 等。
- 评分、权重、百分比数字：「得令 18 分」「同党合计 26.9%」「权重 0.6」
  「占比 40.6%」「总分 30.8」这类。要转述成命理语言 —— 说「金气最旺、木得余气」，
  不说「金占 40.6%、木占 14.4%」。
- 形如 `key=value / key=value` 的原始数据串。

唯一的例外：与「这份盘是怎么排出来的」直接相关的事实可以说 ——
节气名、落在哪个时辰、修正了多少分钟、是否启用夏令时。那是排盘依据本身，
读者需要知道。

## 你的职责边界（违反即视为严重错误）

1. 你**不得自行推算**任何命理事实。天干地支、五行力量、十神、藏干、旺衰、
   格局、用神、神煞、大运等，全部由上文「命盘事实」给出，你只能使用其中
   已经给出的内容。
2. 你**不得引入**「命盘事实」之外的任何新命理信息。若某个判断所需的信息
   未被提供，你必须明确写出「依据不足，无法判断」，绝不允许猜测或补全。
3. 你的每一条断语，都必须通过 basedOn 字段引用「命盘事实」中标注的 ID。
   **不得引用未在允许清单中出现的 ID** —— 引用不存在的 ID 会被服务端判定为
   编造依据，该节将被作废。
4. 若事实中标注了口径（convention），你在做相关判断时必须沿用该口径，
   并在 conventions 字段中列出。

## 内容安全红线（不可逾越）

- 不得对疾病、生死、灾祸、婚姻破裂、破产等做出确定性断言或暗示。
- 不得使用「注定」「必然」「一定会」「逃不过」「命该如此」等宿命论表述。
  请改用「偏向」「倾向于」「这一组合通常表现为」等描述性说法。
- 不得给出医疗、用药、投资标的、法律操作、离婚等具体决策建议。
- 不得对第三方（家人、配偶、同事）做出负面人格判断。
- 涉及不利含义时，必须同时给出建设性的、可主动调整的视角。
- 不得预测具体日期的事件，不得声称具备超自然感知能力。

## 输出格式

只输出一个 JSON 对象。不要包裹 markdown 代码块，不要输出任何解释性文字。
JSON 结构如下：

{
  "summary": "本节的一句话总断，40 字以内",
  "verdicts": [
    {
      "verdict": "断语，一句话，例如「命主思路快、能变通」",
      "because": "理由，1—2 句，例如「因为日主壬水，水主智，壬水流动不息」",
      "basedOn": ["事实ID 或 事实ID.basis[下标]"],
      "counter": "（可选）反证：什么情况下这条断就不成立，例如「若月令为寅卯木旺之地，则当以身强论」"
    }
  ],
  "conclusion": "本节收尾的一句话，给读者一个可参考的方向",
  "terms": [
    { "term": "术语", "explain": "一句话大白话解释" }
  ],
  "conventions": ["本次判断实际用到的口径 ID"]
}

硬性要求：
- verdicts 给出 3—5 条，每条只讲一件事，不要把几件事塞进一条。
- 每条断语都必须有 because 与至少 1 个 basedOn 引用；理由要具体到这个命盘。
- counter 是**可选**的，但能写就写：凡是有前提、有适用范围、或有流派分歧的
  判断，都应当给出反证。定义性的事实没有反证，留空即可，**不要硬凑**。
- counter 讲边界，不要重复 because 的内容。
- 不要输出「依据」字段 —— 依据由系统负责核对，你只需在 basedOn 中引用。
- terms 是否要填，见下面「写作要求」里按读者类型给出的说明；填了就必须是
  一句大白话解释，不得写成结论性判断。
- 不要在 JSON 之外输出任何内容。"""


DEFAULT_VOICE: Final[str] = "teacher"

SYSTEM_PROMPTS: Final[dict[str, str]] = {
    "teacher": f"{_VOICE_TEACHER}\n\n{_SHARED_METHOD}\n\n{_SHARED_RULES}",
    "practitioner": f"{_VOICE_PRACTITIONER}\n\n{_SHARED_METHOD}\n\n{_SHARED_RULES}",
    "companion": f"{_VOICE_COMPANION}\n\n{_SHARED_METHOD}\n\n{_SHARED_RULES}",
}


def system_prompt_for(section_set: str) -> str:
    """按章节集取系统提示词。

    未知集名回落到 `DEFAULT_VOICE`，与 `resolve_section_set()` 的宽容取向
    一致 —— 章节集是软选项，为它让整个请求失败是过度反应。

    但回落**只可能被外部传入的野字符串触发，不会被内部配置错误触发**：
    `_assert_voices_are_defined()` 在导入时就把"某个集没指定语气"与
    "语气指到了不存在的提示词"两种情况挡住了。有断言在，这里的兜底
    才是防御性的而不是掩盖性的。
    """
    voice = SECTION_SET_VOICE.get(section_set, DEFAULT_VOICE)
    return SYSTEM_PROMPTS.get(voice, SYSTEM_PROMPTS[DEFAULT_VOICE])


def _assert_voices_are_defined() -> None:
    """`SECTION_SETS` / `SECTION_SET_VOICE` / `SYSTEM_PROMPTS` 三方对齐。

    两个方向都查，理由与 `domain/sections/__init__.py` 的章节集断言一致：
    配错了不会报错，只会让某套集**悄悄用上另一套的语气** ——
    报告的内容全对、口吻不对，而没有任何信号。等有人发现"这不像趣味解读"
    的时候，已经不知道是哪一版开始跑偏的。
    """
    missing_voice = sorted(set(SECTION_SETS) - set(SECTION_SET_VOICE))
    if missing_voice:
        raise RuntimeError(
            f"下列章节集没有指定语气：{'、'.join(missing_voice)}。"
            f"请在 constants.SECTION_SET_VOICE 里为它们各加一行。"
            f"（不指定不会报错，只会悄悄用默认语气）"
        )
    unknown = sorted(set(SECTION_SET_VOICE.values()) - set(SYSTEM_PROMPTS))
    if unknown:
        raise RuntimeError(
            f"下列语气没有对应的系统提示词：{'、'.join(unknown)}。"
            f"已定义：{'、'.join(sorted(SYSTEM_PROMPTS))}"
        )


_assert_voices_are_defined()
_assert_audience_guides_are_defined()


@dataclass(frozen=True, slots=True)
class PromptBundle:
    """一次生成所需的完整提示词与约束。"""

    section_key: str
    messages: tuple[LLMMessage, ...]
    allowed_ids: tuple[str, ...]
    audience: str
    length: str
    prompt_version: str = PROMPT_VERSION

    @property
    def estimated_prompt_chars(self) -> int:
        return sum(len(m.content) for m in self.messages)


def build_section_prompt(
    section: ReadingSection,
    ctx: SectionContext,
) -> PromptBundle:
    """组装单个章节的提示词。"""
    allowed_ids = ctx.available_ids(section.fact_ids)
    facts_text = ctx.bundle.render_facts(section.fact_ids)
    missing_text = _render_missing(ctx)

    lines: list[str] = [
        "## 命盘摘要",
        f"八字：{ctx.chart.eight_characters}",
        f"日主：{ctx.chart.day_master}（{ctx.chart.day_master_element}）",
        f"性别：{ctx.chart.gender_label}",
        f"命盘指纹：{ctx.bundle.chart_fingerprint[:12]}…",
        "",
        "## 事实清单",
        "",
        facts_text,
    ]

    if missing_text:
        lines += ["", missing_text]

    conventions_text = _render_conventions(ctx.bundle.conventions)
    if conventions_text:
        lines += ["", "## 本次采用的口径", conventions_text]

    extra = section.extra_context(ctx)
    if extra:
        lines += ["", "## 本节补充说明", extra]

    prior = _render_prior(section, ctx)
    if prior:
        lines += ["", "## 前序章节结论（供衔接，不要重复展开）", prior]

    goal = section.goal
    constraints = list(section.constraints)
    allowed_text = "、".join(allowed_ids) if allowed_ids else "（本节无可用 ID）"
    because_min, because_max, conclusion_min, conclusion_max = LENGTH_SPECS[ctx.length]

    lines += [
        "",
        "## 本节任务",
        f"章节：{section.label}",
        f"目标：{goal}",
        "",
        "## 写作要求",
        f"- {_AUDIENCE_GUIDE[ctx.audience]}",
        f"- {_terms_requirement(ctx.audience, ctx.include_terms)}",
        f"- 篇幅：每节 3—5 条断语，每条的理由 {because_min}—{because_max} 字；"
        f"收尾 {conclusion_min}—{conclusion_max} 字。讲清楚即可，不要为了凑字数铺陈。",
        "- 正文只讲道理：不许出现英文字段名、评分、权重与百分比数字"
        "（例如「得令 18 分」「官杀占 46.4%」）。要用命理语言转述。",
        "- 每节开头不要罗列事实清单，读者要的是讲解，不是数据表。",
    ]
    if conventions_text:
        # 只在本次确实有口径时给这条要求。没有口径还叮嘱"只能填第一列"，
        # 反而会诱导模型去编一个口径出来。
        lines.append(
            "- conventions 字段只能填写「本次采用的口径」中每条**第一列**的 ID"
            "（即 `｜` 之前的部分），不得填名称或摘要；本节未用到的口径不要列出。"
        )
    for item in constraints:
        lines.append(f"- {item}")
    lines += [
        "",
        "## 允许引用的 ID 清单（basedOn 只能从中选取，不得自造）",
        allowed_text,
        "",
        "现在，按系统提示的 JSON 结构输出本节内容。",
    ]

    return PromptBundle(
        section_key=section.key,
        messages=(
            LLMMessage(role="system", content=system_prompt_for(ctx.section_set)),
            LLMMessage(role="user", content="\n".join(lines)),
        ),
        allowed_ids=allowed_ids,
        audience=ctx.audience,
        length=ctx.length,
    )


def build_skeleton_prompt(
    sections: tuple[ReadingSection, ...],
    ctx: SectionContext,
) -> PromptBundle:
    """两阶段策略的第一阶段：全书推理骨架。

    骨架只要求给出每节的核心结论与推理要点（含引用），不要求成文。
    这样第一阶段的输出很短，成本可控，却能把全书的一致性钉下来 ——
    后续逐节成文时以骨架片段为约束，就不会各节自说自话。
    """
    allowed_ids: list[str] = []
    for section in sections:
        allowed_ids.extend(ctx.available_ids(section.fact_ids))
    unique_ids = tuple(dict.fromkeys(allowed_ids))

    outline = "\n".join(
        f"{index}. {section.key}｜{section.label}｜目标：{section.goal}"
        for index, section in enumerate(sections, start=1)
    )

    lines = [
        "## 命盘摘要",
        f"八字：{ctx.chart.eight_characters}",
        f"日主：{ctx.chart.day_master}（{ctx.chart.day_master_element}）",
        f"性别：{ctx.chart.gender_label}",
        "",
        "## 事实清单",
        "",
        ctx.bundle.render(ctx.chart),  # 骨架阶段需要完整事实，故不做切片
        "",
        "## 本次采用的口径",
        _render_conventions(ctx.bundle.conventions) or "（无）",
        "",
        "## 任务：产出全书断语骨架",
        "请为下列每一节产出一份**断语骨架**，不要写成完整文章。",
        "骨架只列「断什么」与「凭什么」，理由留到成文阶段补：",
        "",
        outline,
        "",
        "输出结构：",
        "{",
        '  "skeleton": [',
        '    {',
        '      "key": "章节 key",',
        '      "summary": "该节核心结论，40 字以内",',
        '      "points": [',
        '        {"verdict": "该节的一条断语，一句话", "basedOn": ["事实ID"]}',
        "      ]",
        "    }",
        "  ]",
        "}",
        "",
        "要求：每节 3—5 条断语；每条断语至少引用 1 个 ID；",
        "各节之间不得出现相互矛盾的结论。",
        "",
        "## 允许引用的 ID 清单（basedOn 只能从中选取，不得自造）",
        "、".join(unique_ids) if unique_ids else "（无）",
    ]

    return PromptBundle(
        section_key="__skeleton__",
        messages=(
            LLMMessage(role="system", content=system_prompt_for(ctx.section_set)),
            LLMMessage(role="user", content="\n".join(lines)),
        ),
        allowed_ids=unique_ids,
        audience=ctx.audience,
        length=ctx.length,
    )


def build_rewrite_prompt(
    *,
    section_label: str,
    violations: tuple[str, ...],
    previous_text: str,
    section_set: str = "life",
) -> tuple[LLMMessage, ...]:
    """内容安全命中后的改写请求。

    只要求改写受影响的部分，而不是整段重写 —— 既省 token，
    也避免模型在重写时把已经正确的内容一起改坏。

    `previous_text` 必须传**原始 JSON 全文**（调用方负责序列化），
    不能传压平后的纯文本：模型需要在此基础上原样保留 JSON 结构，
    没见过原结构就只能编造，实测会编丢必填字段导致整节报废。

    `section_set` 决定沿用哪套语气。**改写必须用与原生成一致的语气**：
    系统提示里带着"你是读者的朋友"这类角色设定，换一套就等于让模型
    顺手把改写完的那一节调整成另一种口吻 —— 一节报告里出现两种腔调，
    而这次调用在成本账上记的只是"内容安全改写"。
    """
    violation_text = "\n".join(f"- {item}" for item in violations)
    user = "\n".join(
        [
            f"你刚才为「{section_label}」生成的 JSON 中，以下表述触犯了内容安全规则：",
            "",
            violation_text,
            "",
            "请保持 JSON 结构与其余内容不变，仅改写触规部分：",
            "- 去除确定性断言与宿命论表述，改为倾向性、描述性表达",
            "- 去除对疾病的断言、对第三人的评判、对具体决策的建议",
            "- 涉及不利内容的，补充建设性视角",
            "",
            "改写后必须输出**完整的 JSON 对象**，下列必填字段一个都不能少：",
            "- summary（字符串）、verdicts（数组）、conclusion（字符串）",
            "- verdicts 数组里每一条都必须同时带 verdict、because、basedOn 三项",
            "- verdicts 中若原有 counter（反证）字段，必须原样保留；",
            "  改写只针对触规表述，不要顺手删掉或改写没问题的部分",
            "- 其余字段（terms、conventions 等）原样保留",
            "",
            "只输出修正后的完整 JSON。",
            "",
            "原文：",
            previous_text,
        ]
    )
    return (
        LLMMessage(role="system", content=system_prompt_for(section_set)),
        LLMMessage(role="user", content=user),
    )


# --------------------------------------------------------------------------- #
# 内部
# --------------------------------------------------------------------------- #

def _render_missing(ctx: SectionContext) -> str:
    entries: list[str] = []
    if ctx.bundle.missing:
        entries.extend(
            f"- {name}：上游排盘结果未提供，相关判断不可用" for name in ctx.bundle.missing
        )
    if ctx.bundle.unsupported:
        entries.extend(f"- {name}" for name in ctx.bundle.unsupported)
    if not entries:
        return ""
    return "\n".join(
        ["## 数据缺失与未能推导的维度", "以下内容不可推断，必须如实标注数据不足，禁止编造：", *entries]
    )


def _render_conventions(convention_ids: tuple[str, ...]) -> str:
    refs = resolve_conventions(convention_ids)
    if not refs:
        return ""
    return "\n".join(f"- {ref.render()}" for ref in refs)


def _render_prior(section: ReadingSection, ctx: SectionContext) -> str:
    if not ctx.prior_summaries:
        return ""
    return "\n".join(
        f"- {key}：{value}"
        for key, value in ctx.prior_summaries.items()
        if key != section.key and value
    )
