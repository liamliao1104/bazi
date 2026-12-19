"""输出校验与引用幻觉检测。

这是提示词之外的第二道防线。提示词负责"别编"，这里负责"编了能查出来"。

最核心的检查是**引用幻觉**：每条断语的 `basedOn` 必须能解析为
本节允许引用的事实 ID。判定失败的处理不是简单丢弃，而是**定向重试** ——
把非法引用连同合法 ID 清单回传，让模型只改这一处。实践上这一步
能救回绝大多数"引用下标写错"的情况（比如引用了只有 3 条依据的
`basis[5]`），而这类错误占了幻觉的多数。

校验同时产出 `warnings` 与 `errors` 两档：字数偏离、术语条数不足这类
只是质量问题，记 warning 放行；缺必填字段、引用不存在才是 error。
分档是为了不让格式瑕疵把一节内容整个废掉。

## 一条断语必须"两头都在"

断语（verdict）没有理由（because）就成了拍脑袋，理由没有引用
（basedOn）就成了编造。三者缺一即判 error 并定向重试 —— 这是
"依据与推导合并"之后仍然能防幻觉的原因：**结构合并了，锚点没有取消**。

## 反证为什么是 warning 而不是 error

反证（`counter`，ADR-18）讲的是"什么情况下这条断就不成立"。
它是**加分项**：没有它，断语依然完整成立；有它，读者才能学会判断边界。

因此校验对它的态度与 `because` 刻意不同 —— `because` 缺失判 error，
`counter` 缺失只在该节**一条都没有**时记 warning。把加分项当必填项
会逼模型凑数，而反证恰恰是事实里没有推导出来的东西，凑出来的必然是编的。

## 字符噪声为什么要设岗

结构、引用、长度、口径都有人管，**字符级质量此前完全没有守门人** ——
而它恰恰是读者一眼就能看见的那一类。实测证据：同一命盘连跑两次，
一次给出「转化心力的G力期」「调2候」，另一次完全干净，而代码与提示词
逐字相同。判据与边界见 `_noise_warnings`。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from ..domain.constants import LENGTH_SPECS, needs_terms
from ..domain.conventions import CONVENTIONS
from ..domain.models.report import Term, Verdict

__all__ = [
    "SectionValidation",
    "SectionParts",
    "validate_section_payload",
    "build_repair_instruction",
    "payload_to_parts",
]

_REQUIRED_KEYS: Final[tuple[str, ...]] = ("summary", "verdicts", "conclusion")

# 每节 3—5 条断语。少于下限只记 warning（内容完整不该被条数卡死），
# 超过上限则截断 —— 断语堆到七八条，报告就变回流水账了。
_MIN_VERDICTS: Final[int] = 3
_MAX_VERDICTS: Final[int] = 5
_HARD_MAX_VERDICTS: Final[int] = 8
_SUMMARY_MAX_CHARS: Final[int] = 40
_MIN_TERMS: Final[int] = 3

# 反证（ADR-18）字数目标。刻意比 because 短：它只讲边界，不讲来龙去脉。
# 不塞进 LENGTH_SPECS —— 那个四元组已经被三个字段共用，再塞一个进去
# 会让所有解包点跟着改，而反证的区间本来就是从理由区间派生的。
_COUNTER_MIN_RATIO: Final[float] = 0.5
_COUNTER_MAX_RATIO: Final[float] = 1.0

# 字数的宽容系数：命理表述天然长短不一，卡死区间只会导致大量无谓重试，
# 因此只在明显偏离时记 warning（上限放宽到 3 倍，下限放宽到一半）。
_LENGTH_TOLERANCE_LOW: Final[float] = 0.5
_LENGTH_TOLERANCE_HIGH: Final[float] = 3.0

# 字符噪声：**单个**拉丁字母夹在汉字之间。合法的拉丁写法是多字母连写
# （AI、MBTI、API），不会命中"单个"这一条。
_LATIN_LETTER_IN_CJK: Final[re.Pattern[str]] = re.compile(
    r"[\u4e00-\u9fff]([A-Za-z])[\u4e00-\u9fff]"
)
_ARABIC_DIGIT: Final[re.Pattern[str]] = re.compile(r"[0-9]")

# 告警里回带上下文，让读的人不必去正文里翻找。
_NOISE_CONTEXT_CHARS: Final[int] = 6


def _noise_warnings(
    *,
    prose: Mapping[str, str],
    terms: tuple[Term, ...],
) -> list[str]:
    """标出正文与术语名里的字符级噪声。

    模型偶发把单个字符写进词中间。实测样本（同一命盘连跑两次，代码与提示词
    完全相同）：

        第 1 次  「转化心力的G力期」（断语里多出一个拉丁字母）
                「调2候」（术语名里多出一个数字）
        第 2 次  干净

    这类瑕疵**没有任何代码路径能产生**：全项目所有会改写文本的地方
    （`json_output._repair`、`domain/redaction`、`render`、合规规则层）
    都已逐处排查 —— 规则层只做分类、不改写文本。所以它只能来自模型采样。

    只收两条**零误报**特征，已在 4 份真实报告上实测（命中数 2 / 0 / 0 / 0）：

      ① 正文里出现**单个**拉丁字母，且左右都是汉字。中文报告正文不该有
         拉丁字母，而合法的拉丁写法是多字母连写，不会命中"单个"。
      ② 术语名里出现阿拉伯数字。术语是由汉字构成的词条（日主、食伤、
         羊刃、调候），数字出现在词条名里几乎必定是噪声。

    **刻意不做**「正文里出现阿拉伯数字」这一条。数字在正文里是正当的
    （虚岁3岁、约68分钟、回退1小时），机械判据分不出「4年9个多月」与
    「分夺9夺」。加了它，每条正常报告都会挂上几条无用告警 ——
    那比没有守门人更糟，因为它会训练读者忽略整个 warnings 区。

    已知边界：剩下两类（数字夹在词中间、汉字重复）目前没有可靠判据，
    只能靠人读。这也是它**只记 warning、绝不判 error** 的原因 ——
    判 error 会触发重试，而为一个杂字符把整节推成 partial，
    代价远大于那个字符本身。
    """
    found: list[str] = []

    for label, text in prose.items():
        for match in _LATIN_LETTER_IN_CJK.finditer(text):
            start = max(0, match.start() - _NOISE_CONTEXT_CHARS)
            end = match.end() + _NOISE_CONTEXT_CHARS
            found.append(
                f"{label}疑似混入噪声字符「{match.group(1)}」：…{text[start:end]}…"
            )

    for term in terms:
        if _ARABIC_DIGIT.search(term.term):
            found.append(f"术语名疑似混入噪声字符：{term.term}")

    return found


@dataclass(frozen=True, slots=True)
class SectionParts:
    """从合法 payload 中抽取出的章节内容。"""

    summary: str
    verdicts: tuple[Verdict, ...]
    conclusion: str
    terms: tuple[Term, ...]
    conventions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SectionValidation:
    """校验结果。"""

    ok: bool
    parts: SectionParts | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    invalid_refs: tuple[str, ...] = ()
    needs_retry: bool = False
    retry_reason: str | None = None

    @property
    def has_hallucination(self) -> bool:
        return bool(self.invalid_refs)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "invalidRefs": list(self.invalid_refs),
        }


def validate_section_payload(
    payload: Any,
    *,
    allowed_ids: tuple[str, ...],
    length: str = "standard",
    audience: str = "beginner",
    include_terms: bool = True,
) -> SectionValidation:
    """校验模型输出。"""
    if not isinstance(payload, Mapping):
        return SectionValidation(
            ok=False,
            errors=(f"输出不是 JSON 对象，收到 {type(payload).__name__}",),
            needs_retry=True,
            retry_reason="输出不是合法的 JSON 对象",
        )

    errors: list[str] = []
    warnings: list[str] = []

    for key in _REQUIRED_KEYS:
        if key not in payload:
            errors.append(f"缺少必需字段 {key}")

    if errors:
        return SectionValidation(
            ok=False,
            errors=tuple(errors),
            needs_retry=True,
            retry_reason="输出缺少必需字段：" + "、".join(errors),
        )

    # ---------------- verdicts ----------------
    raw_items = payload.get("verdicts")
    if not isinstance(raw_items, (list, tuple)):
        return SectionValidation(
            ok=False,
            errors=("verdicts 必须是数组",),
            needs_retry=True,
            retry_reason="verdicts 字段类型错误",
        )

    allowed = {str(item).strip() for item in allowed_ids}
    verdicts: list[Verdict] = []
    invalid_refs: list[str] = []

    for index, raw in enumerate(raw_items, start=1):
        if not isinstance(raw, Mapping):
            errors.append(f"第 {index} 条断语不是对象")
            continue
        verdict = str(raw.get("verdict") or "").strip()
        because = str(raw.get("because") or "").strip()
        counter = str(raw.get("counter") or "").strip()
        raw_refs = raw.get("basedOn") or raw.get("based_on") or []
        if isinstance(raw_refs, str):
            raw_refs = [part.strip() for part in raw_refs.split(",")]
        refs = [str(item).strip() for item in raw_refs if str(item).strip()]

        if not verdict:
            errors.append(f"第 {index} 条断语缺少 verdict")
        if not because:
            errors.append(f"第 {index} 条断语缺少 because（断语必须给出理由）")
        if not refs:
            errors.append(f"第 {index} 条断语没有任何 basedOn 引用")

        for ref in refs:
            if ref not in allowed:
                invalid_refs.append(ref)

        verdicts.append(
            Verdict(
                index=index,
                verdict=verdict,
                because=because,
                based_on=tuple(refs),
                counter=counter,
            )
        )

    if len(verdicts) < _MIN_VERDICTS:
        warnings.append(f"断语仅 {len(verdicts)} 条，少于建议的 {_MIN_VERDICTS} 条")
    if len(verdicts) > _HARD_MAX_VERDICTS:
        verdicts = verdicts[:_HARD_MAX_VERDICTS]
        warnings.append(f"断语超过 {_HARD_MAX_VERDICTS} 条，已截断")
    elif len(verdicts) > _MAX_VERDICTS:
        warnings.append(f"断语 {len(verdicts)} 条，多于建议的 {_MAX_VERDICTS} 条")

    # ---------------- 引用幻觉 ----------------
    if invalid_refs:
        unique_invalid = tuple(dict.fromkeys(invalid_refs))
        return SectionValidation(
            ok=False,
            errors=tuple(errors),
            warnings=tuple(warnings),
            invalid_refs=unique_invalid,
            needs_retry=True,
            retry_reason=(
                "断语的理由引用了不存在的事实 ID：" + "、".join(unique_invalid)
            ),
        )

    if errors:
        return SectionValidation(
            ok=False,
            errors=tuple(errors),
            warnings=tuple(warnings),
            needs_retry=True,
            retry_reason="；".join(errors),
        )

    # ---------------- 文本质量 ----------------
    summary = str(payload.get("summary") or "").strip()
    conclusion = str(payload.get("conclusion") or "").strip()

    if len(summary) > _SUMMARY_MAX_CHARS:
        warnings.append(f"summary 超过 {_SUMMARY_MAX_CHARS} 字（{len(summary)} 字）")

    because_min, because_max, conclusion_min, conclusion_max = LENGTH_SPECS.get(
        length, LENGTH_SPECS["standard"]
    )
    counter_min = int(because_min * _COUNTER_MIN_RATIO)
    counter_max = int(because_max * _COUNTER_MAX_RATIO)
    for entry in verdicts:
        size = len(entry.because)
        if size < because_min * _LENGTH_TOLERANCE_LOW:
            warnings.append(f"第 {entry.index} 条理由偏短（{size} 字，目标 {because_min}+）")
        elif size > because_max * _LENGTH_TOLERANCE_HIGH:
            warnings.append(f"第 {entry.index} 条理由偏长（{size} 字，目标 ≤{because_max}）")

        # 反证是可选加分项（ADR-18），因此这里**只记 warning、绝不判 error**。
        # 两类问题值得提醒：一是长度跑偏，二是反证退化成了理由的复述。
        if entry.counter:
            csize = len(entry.counter)
            if csize < counter_min * _LENGTH_TOLERANCE_LOW:
                warnings.append(f"第 {entry.index} 条反证偏短（{csize} 字，目标 {counter_min}+）")
            elif csize > counter_max * _LENGTH_TOLERANCE_HIGH:
                warnings.append(f"第 {entry.index} 条反证偏长（{csize} 字，目标 ≤{counter_max}）")
            if entry.counter == entry.because:
                warnings.append(
                    f"第 {entry.index} 条反证与理由完全相同 —— "
                    "反证应讲「什么情况下不成立」，不是复述理由"
                )

    if verdicts and not any(entry.counter for entry in verdicts):
        warnings.append(
            f"本节 {len(verdicts)} 条断语都没有给反证 —— "
            "反证是可选加分项，但一条不写就失去了「讲边界」的教学价值"
        )

    if len(conclusion) < conclusion_min * _LENGTH_TOLERANCE_LOW:
        warnings.append(f"收尾偏短（{len(conclusion)} 字，目标 {conclusion_min}+）")
    elif len(conclusion) > conclusion_max * _LENGTH_TOLERANCE_HIGH:
        warnings.append(f"收尾偏长（{len(conclusion)} 字，目标 ≤{conclusion_max}）")

    # ---------------- 术语 ----------------
    raw_terms = payload.get("terms") or []
    terms: list[Term] = []
    if isinstance(raw_terms, (list, tuple)):
        for raw in raw_terms:
            if not isinstance(raw, Mapping):
                continue
            term = str(raw.get("term") or "").strip()
            explain = str(raw.get("explain") or "").strip()
            if term and explain:
                terms.append(Term(term=term, explain=explain))
    # 只有需要术语表的读者类型才检查条数 —— 否则会给 `practitioner` 报一条
    # 它根本不会看到的"术语解释不足"，而组装层已经把术语表丢掉了。
    if include_terms and needs_terms(audience) and len(terms) < _MIN_TERMS:
        warnings.append(f"术语解释仅 {len(terms)} 条，建议至少 {_MIN_TERMS} 条")

    # ---------------- 字符噪声 ----------------
    # 把所有会进报告的文本摊平再查一遍。带上"第几条"的定位，
    # 否则读者拿到告警还得自己去正文里逐字找那个杂字符。
    prose: dict[str, str] = {}
    if summary:
        prose["总断"] = summary
    for entry in verdicts:
        prefix = f"第 {entry.index} 条"
        prose[f"{prefix}断语"] = entry.verdict
        prose[f"{prefix}理由"] = entry.because
        if entry.counter:
            prose[f"{prefix}反证"] = entry.counter
    if conclusion:
        prose["收尾"] = conclusion
    warnings.extend(_noise_warnings(prose=prose, terms=tuple(terms)))

    # ---------------- 口径 ----------------
    raw_conventions = payload.get("conventions") or []
    conventions: list[str] = []
    unknown: list[str] = []
    if isinstance(raw_conventions, (list, tuple)):
        for raw in raw_conventions:
            key = str(raw).strip()
            if not key:
                continue
            if key in CONVENTIONS:
                if key not in conventions:
                    conventions.append(key)
            else:
                unknown.append(key)
    if unknown:
        warnings.append("忽略了未登记的口径 ID：" + "、".join(unknown))

    return SectionValidation(
        ok=True,
        parts=SectionParts(
            summary=summary,
            verdicts=tuple(verdicts),
            conclusion=conclusion,
            terms=tuple(terms),
            conventions=tuple(conventions),
        ),
        warnings=tuple(warnings),
    )


def build_repair_instruction(
    *, invalid_refs: tuple[str, ...], allowed_ids: tuple[str, ...], length: str
) -> str:
    """构造定向重试指令。

    关键在于**把合法 ID 逐条列全**并说明非法引用错在哪里。
    只说"你引用错了，请重试"，模型大概率会换个方式再错一次。
    """
    invalid_text = "\n".join(f"  - {ref}" for ref in invalid_refs)
    allowed_text = "、".join(allowed_ids) if allowed_ids else "（本节无可用 ID）"
    return "\n".join(
        [
            "你上一次的输出中，以下引用无法解析为合法的事实 ID：",
            invalid_text,
            "",
            "常见原因：basis 下标越界（例如某条事实只有 3 条依据，下标只能是 0—2），",
            "或引用了本节未提供的维度。",
            "",
            "本节允许引用的 ID 只有：",
            allowed_text,
            "",
            f"请重新输出本节 JSON，只使用上述 ID，其余内容与要求保持不变（篇幅档位：{length}）。",
        ]
    )


def payload_to_parts(payload: Mapping[str, Any]) -> SectionParts:
    """把已确认合法的 payload 转成章节内容。

    调用前必须已通过 `validate_section_payload`；这里不做二次校验，
    只做形态转换，避免两处校验逻辑漂移。
    """
    verdicts: list[Verdict] = []
    for index, raw in enumerate(payload.get("verdicts") or [], start=1):
        refs = raw.get("basedOn") or raw.get("based_on") or []
        if isinstance(refs, str):
            refs = [part.strip() for part in refs.split(",")]
        verdicts.append(
            Verdict(
                index=index,
                verdict=str(raw.get("verdict") or "").strip(),
                because=str(raw.get("because") or "").strip(),
                based_on=tuple(str(r).strip() for r in refs if str(r).strip()),
                counter=str(raw.get("counter") or "").strip(),
            )
        )

    terms = tuple(
        Term(term=str(t.get("term") or "").strip(), explain=str(t.get("explain") or "").strip())
        for t in (payload.get("terms") or [])
        if isinstance(t, Mapping)
    )
    conventions = tuple(
        dict.fromkeys(str(c).strip() for c in (payload.get("conventions") or []) if str(c).strip())
    )
    return SectionParts(
        summary=str(payload.get("summary") or "").strip(),
        verdicts=tuple(verdicts),
        conclusion=str(payload.get("conclusion") or "").strip(),
        terms=terms,
        conventions=conventions,
    )
