"""应用层：请求解析、JSON 修复、输出校验、提示词组装、服务编排。

这一层是"把外部输入翻译成领域调用"的地方，也是最容易出现
"看起来能用、边界上出错"的地方 —— 所以边界用例占了大半篇幅。
"""

from __future__ import annotations

import copy
import json
import unittest
from typing import Any

import support
from bazi_jiedu.application.dto import ReadingRequest
from bazi_jiedu.application.json_output import (
    extract_json_candidate,
    looks_like_json,
    parse_json_object,
)
from bazi_jiedu.application.ports import GuardResult, LLMRequest, LLMResponse
from bazi_jiedu.application.prompting import (
    SYSTEM_PROMPTS,
    build_rewrite_prompt,
    build_section_prompt,
    system_prompt_for,
)
from bazi_jiedu.application.strategies.base import GenerationDeps, SectionGenerator
from bazi_jiedu.application.validate import (
    SectionValidation,
    build_repair_instruction,
    validate_section_payload,
)
from bazi_jiedu.domain.constants import (
    DEFAULT_SECTIONS,
    SECTION_SET_VOICE,
    SECTION_SETS,
    SUPPORTED_AUDIENCES,
)
from bazi_jiedu.domain.errors import InvalidOptionError, LLMResponseError, RateLimitedError
from bazi_jiedu.domain.models.chart_view import chart_view_from_dict
from bazi_jiedu.domain.sections import SectionContext
from bazi_jiedu.domain.sections import default_registry as default_sections
from bazi_jiedu.infrastructure.llm.mock import MockLLMProvider


class TestRequestParsing(unittest.TestCase):
    def test_minimal_payload(self) -> None:
        request = ReadingRequest.from_mapping({"chart": support.load_chart()})
        self.assertEqual(request.section_keys, DEFAULT_SECTIONS)
        self.assertEqual(request.audience, "beginner")
        self.assertEqual(request.length, "standard")
        self.assertEqual(request.strategy, "sectioned")
        self.assertTrue(request.show_verdicts)
        self.assertTrue(request.include_terms)
        self.assertTrue(request.use_cache)
        self.assertFalse(request.redacted)
        self.assertIsNone(request.client_request_id)

    def test_chart_aliases_accepted(self) -> None:
        """上游可能用不同键名传排盘结果 —— 都认，但必须给出统一的内核。"""
        for key in ("chart", "chartResult", "paipan", "排盘结果"):
            with self.subTest(key=key):
                request = ReadingRequest.from_mapping({key: support.load_chart()})
                self.assertTrue(request.chart)

    def test_missing_chart_rejected_with_contract_hint(self) -> None:
        with self.assertRaises(InvalidOptionError) as ctx:
            ReadingRequest.from_mapping({})
        self.assertIn("contract", ctx.exception.detail)

    def test_style_nested_and_flat_both_work(self) -> None:
        flat = ReadingRequest.from_mapping({"chart": {}, "audience": "practitioner", "length": "brief"})
        nested = ReadingRequest.from_mapping(
            {"chart": {}, "style": {"audience": "practitioner", "length": "brief"}}
        )
        self.assertEqual(flat.audience, nested.audience)
        self.assertEqual(flat.length, nested.length)

    def test_invalid_option_lists_accepted_values(self) -> None:
        cases = (
            ({"style": {"audience": "专家"}}, "style.audience"),
            ({"style": {"length": "huge"}}, "style.length"),
            ({"options": {"strategy": "magic"}}, "options.strategy"),
        )
        for payload, field in cases:
            with self.subTest(field=field):
                with self.assertRaises(InvalidOptionError) as ctx:
                    ReadingRequest.from_mapping({"chart": {}, **payload})
                detail = ctx.exception.detail
                self.assertEqual(detail.get("field"), field)
                self.assertTrue(detail.get("accepted"))

    def test_explicit_false_is_not_short_circuited(self) -> None:
        """显式传 `showVerdicts: false` 必须生效。

        用 `a or b` 这类写法读嵌套选项时，`False` 会被短路掉 ——
        于是调用方明说"不要逐条断语"，系统照旧返回。
        这条用例专门守住这个坑。
        """
        for key, attribute in (
            ("showVerdicts", "show_verdicts"),
            ("includeTerms", "include_terms"),
            ("cache", "use_cache"),
        ):
            with self.subTest(key=key):
                flat = ReadingRequest.from_mapping({"chart": {}, key: False})
                self.assertFalse(getattr(flat, attribute))
                nested = ReadingRequest.from_mapping({"chart": {}, "options": {key: False}})
                self.assertFalse(getattr(nested, attribute))

    def test_redacted_flag(self) -> None:
        self.assertTrue(ReadingRequest.from_mapping({"chart": {}, "options": {"redacted": True}}).redacted)

    def test_sections_accept_string_and_list(self) -> None:
        as_list = ReadingRequest.from_mapping({"chart": {}, "sections": ["overview", "elements"]})
        as_csv = ReadingRequest.from_mapping({"chart": {}, "sections": "overview,elements"})
        self.assertEqual(as_list.sections, as_csv.sections)

    def test_empty_sections_means_all(self) -> None:
        for value in (None, [], "", "  "):
            with self.subTest(value=value):
                request = ReadingRequest.from_mapping({"chart": {}, "sections": value})
                self.assertEqual(request.section_keys, DEFAULT_SECTIONS)

    def test_to_dict_round_trips_the_essentials(self) -> None:
        request = ReadingRequest.from_mapping(
            {
                "chart": {},
                "sections": ["overview"],
                "style": {"length": "brief"},
                "options": {"strategy": "skeleton_first", "redacted": True},
                "clientRequestId": "abc",
            }
        )
        dumped = request.to_dict()
        self.assertEqual(dumped["sections"], ["overview"])
        self.assertEqual(dumped["style"]["length"], "brief")
        self.assertEqual(dumped["options"]["strategy"], "skeleton_first")
        self.assertEqual(dumped["clientRequestId"], "abc")


class TestJsonParsing(unittest.TestCase):
    def test_plain_object(self) -> None:
        self.assertEqual(parse_json_object('{"a": 1}'), {"a": 1})

    def test_fenced_object(self) -> None:
        """模型常把 JSON 包在 ```json 里 —— 这不该让整节作废。"""
        self.assertEqual(parse_json_object('```json\n{"a": 1}\n```'), {"a": 1})

    def test_object_with_surrounding_prose(self) -> None:
        text = '好的，这是本节内容：\n{"a": 1}\n以上。'
        self.assertEqual(parse_json_object(text), {"a": 1})

    def test_trailing_comma_repaired(self) -> None:
        self.assertEqual(parse_json_object('{"a": 1,}'), {"a": 1})

    def test_fullwidth_quotes_repaired(self) -> None:
        self.assertEqual(parse_json_object('{“a”: 1}'), {"a": 1})

    def test_truncated_braces_repaired(self) -> None:
        self.assertEqual(parse_json_object('{"a": {"b": 1}'), {"a": {"b": 1}})

    def test_unrecoverable_raises(self) -> None:
        for text in ("完全不是 JSON", "", "{,,,}", "[1,2,3]"):
            with self.subTest(text=text), self.assertRaises(LLMResponseError):
                parse_json_object(text)

    def test_non_object_json_rejected(self) -> None:
        """数组或标量不是合法输出 —— 必须报错而不是硬当成空对象。"""
        with self.assertRaises(LLMResponseError):
            parse_json_object("[1, 2]")

    def test_helpers(self) -> None:
        self.assertTrue(looks_like_json(' {"a":1} '))
        self.assertFalse(looks_like_json("hello"))
        self.assertIsNone(extract_json_candidate("没有花括号"))
        self.assertEqual(extract_json_candidate("前缀 {\"a\":1} 后缀"), '{"a":1}')


class TestSectionValidation(unittest.TestCase):
    def _payload(self, **overrides: object) -> dict[str, object]:
        because = (
            "因为日主得月令之气，四柱中又有同类相扶。这类结构通常表现为做事有韧性，"
            "遇到阻力也愿意慢慢磨。"
        )
        payload: dict[str, object] = {
            "summary": "一句话总断",
            "verdicts": [
                {
                    "verdict": "命主在这方面的底子是够用的",
                    "because": because,
                    "basedOn": ["strength.dayMaster"],
                },
                {
                    "verdict": "同一方向在命盘里有多处印证",
                    "because": because,
                    "basedOn": ["strength.dayMaster.basis[0]"],
                },
                {
                    "verdict": "要留意过犹不及，留有余地更好",
                    "because": because,
                    "basedOn": ["strength.dayMaster"],
                },
            ],
            "conclusion": "收尾" * 40,
            "terms": [
                {"term": "日主", "explain": "出生日的天干"},
                {"term": "旺衰", "explain": "得助多寡"},
                {"term": "用神", "explain": "最有帮助的力量"},
            ],
            "conventions": ["strength.three_essentials"],
        }
        payload.update(overrides)
        return payload

    def _validate(self, payload: object, **kwargs: object) -> SectionValidation:
        params: dict[str, object] = {
            "allowed_ids": ("strength.dayMaster", "strength.dayMaster.basis[0]"),
            "length": "standard",
            "audience": "beginner",
            "include_terms": True,
        }
        params.update(kwargs)
        return validate_section_payload(payload, **params)  # type: ignore[arg-type]

    def test_valid_payload_passes(self) -> None:
        result = self._validate(self._payload())
        self.assertTrue(result.ok, result.errors)
        assert result.parts is not None
        self.assertEqual(result.parts.summary, "一句话总断")
        self.assertEqual(len(result.parts.verdicts), 3)
        self.assertEqual(result.parts.conventions, ("strength.three_essentials",))
        self.assertEqual(result.parts.verdicts[0].verdict, "命主在这方面的底子是够用的")

    def test_non_mapping_requires_retry(self) -> None:
        result = self._validate(["not", "an", "object"])
        self.assertFalse(result.ok)
        self.assertTrue(result.needs_retry)

    def test_missing_required_field_requires_retry(self) -> None:
        payload = self._payload()
        payload.pop("conclusion")
        result = self._validate(payload)
        self.assertFalse(result.ok)
        self.assertIn("conclusion", " ".join(result.errors))

    def test_verdict_without_because_is_an_error(self) -> None:
        """断语没有理由，就退化成了一句拍脑袋的话。

        这是「依据与推导合并」之后仍然必须守住的底线：结构合并了，
        「凭什么」这一环不能跟着消失。所以缺 because 判 error 并定向重试，
        而不是当作可选字段放过去。
        """
        payload = self._payload(
            verdicts=[{"verdict": "命主聪明", "basedOn": ["strength.dayMaster"]}]
        )
        result = self._validate(payload)
        self.assertFalse(result.ok)
        self.assertTrue(result.needs_retry)
        self.assertTrue(any("because" in e for e in result.errors))

    def test_verdict_without_counter_is_still_valid(self) -> None:
        """反证是**可选**的：缺了不判 error（ADR-18）。

        这是与 `because` 刻意不同的待遇，理由值得写清楚：
        `because` 缺失说明这条断语根本没成立（没有理由的断言就是拍脑袋），
        而 `counter` 缺失只说明没讲边界 —— 断语本身依然完整。
        定义性的事实（「四柱为庚午辛巳乙酉癸未」）本来就配不出反证，
        强制必填只会逼模型编造，而反证恰恰是事实里没有推导出来的东西。
        """
        payload = self._payload()  # 三条断语一条反证都没给
        result = self._validate(payload)
        self.assertTrue(result.ok, result.errors)
        self.assertFalse(result.needs_retry)
        assert result.parts is not None
        self.assertEqual(result.parts.verdicts[0].counter, "")

    def test_missing_counter_only_warns(self) -> None:
        """一条反证都没有 → 只记 warning，不阻断。

        warning 的措辞要说清"这是加分项没拿到"，而不是让人以为出了错。
        """
        result = self._validate(self._payload())
        self.assertTrue(result.ok)
        self.assertTrue(
            any("反证" in w for w in result.warnings),
            f"应当提示本节没有反证，实际 warnings={result.warnings}",
        )

    def test_counter_is_parsed_and_reaches_parts(self) -> None:
        counter = "反证：若月令换成与日主同气的月份，这条判断就不成立，结论要反过来。"
        payload = self._payload()
        payload["verdicts"][0]["counter"] = counter  # type: ignore[index]
        result = self._validate(payload)
        self.assertTrue(result.ok, result.errors)
        assert result.parts is not None
        self.assertEqual(result.parts.verdicts[0].counter, counter)
        # 一条有反证就不该再报"本节没有反证"。
        self.assertFalse(any("都没有给反证" in w for w in result.warnings))

    def test_counter_repeating_the_reason_is_warned(self) -> None:
        """反证与理由一字不差，说明模型在凑数而不是在讲边界。"""
        payload = self._payload()
        entry = payload["verdicts"][0]  # type: ignore[index]
        entry["counter"] = entry["because"]
        result = self._validate(payload)
        self.assertTrue(result.ok, result.errors)
        self.assertTrue(any("完全相同" in w for w in result.warnings))

    def test_too_many_verdicts_are_truncated_with_warning(self) -> None:
        """断语堆到八九条，报告就变回流水账了 —— 截断并留痕。"""
        entries = [
            {
                "verdict": f"第 {i} 条断语",
                "because": "因为日主得月令之气，这一条也指向同一个方向。",
                "basedOn": ["strength.dayMaster"],
            }
            for i in range(1, 10)
        ]
        result = self._validate(self._payload(verdicts=entries))
        self.assertTrue(result.ok, result.errors)
        assert result.parts is not None
        self.assertLess(len(result.parts.verdicts), 9)
        self.assertTrue(any("截断" in w for w in result.warnings))

    def test_hallucinated_reference_is_flagged(self) -> None:
        """引用幻觉必须被识别出来 —— 这是防编造的核心机制。"""
        payload = self._payload(
            verdicts=[
                {
                    "verdict": "x",
                    "because": "因为某个不存在的事实。",
                    "basedOn": ["不存在的事实"],
                },
            ]
        )
        result = self._validate(payload)
        self.assertFalse(result.ok)
        self.assertTrue(result.has_hallucination)
        self.assertIn("不存在的事实", result.invalid_refs)

    def test_basis_index_out_of_range_is_hallucination(self) -> None:
        """`basis[9]` 这种越界下标也是幻觉 —— 它看起来很像合法 ID。"""
        payload = self._payload(
            verdicts=[
                {
                    "verdict": "x",
                    "because": "因为下标越界的引用。",
                    "basedOn": ["strength.dayMaster.basis[9]"],
                },
            ]
        )
        result = self._validate(payload)
        self.assertTrue(result.has_hallucination)

    def test_reference_to_a_fact_not_in_this_section_is_hallucination(self) -> None:
        """引用了其它章节的事实，对本节来说依然是非法引用。"""
        payload = self._payload(
            verdicts=[
                {
                    "verdict": "x",
                    "because": "因为引到了别节的事实。",
                    "basedOn": ["yongShen.favorable"],
                }
            ]
        )
        self.assertTrue(self._validate(payload).has_hallucination)

    def test_unknown_convention_is_dropped_with_warning(self) -> None:
        payload = self._payload(conventions=["不存在的口径"])
        result = self._validate(payload)
        self.assertTrue(result.ok)
        assert result.parts is not None
        self.assertEqual(result.parts.conventions, ())
        self.assertTrue(any("未登记的口径" in w for w in result.warnings))

    def test_convention_id_copied_verbatim_is_dropped(self) -> None:
        """模型把「ID ｜ 名称 ｜ 摘要」整段照抄时会被判为未登记并丢弃。

        这个现象真实发生过：口径声明的分隔符一度写成"ID（名称）：摘要"，
        模型照抄整段，六节的口径全部静默丢失 —— 而口径恰恰是报告
        交代"我按哪一派算的"的核心。分隔符改成 `｜` 之后模型才稳定只填 ID。
        """
        payload = self._payload(conventions=["strength.three_essentials（日主旺衰三要法）"])
        result = self._validate(payload)
        assert result.parts is not None
        self.assertEqual(result.parts.conventions, ())
        self.assertTrue(any("忽略了未登记的口径 ID" in w for w in result.warnings))

    def test_short_because_produces_warning_not_error(self) -> None:
        """字数偏离只记 warning。

        命理表述天然长短不一，卡死区间只会让大量本来能用的输出
        被反复重试，白烧 token 而质量并不变好。
        """
        payload = self._payload(
            verdicts=[
                {"verdict": "x", "because": "太短", "basedOn": ["strength.dayMaster"]}
            ]
        )
        result = self._validate(payload)
        self.assertTrue(result.ok)
        self.assertTrue(any("偏短" in w for w in result.warnings))

    def test_missing_terms_warns_only_for_beginners(self) -> None:
        payload = self._payload(terms=[])
        beginner = self._validate(payload)
        practitioner = self._validate(payload, audience="practitioner")
        self.assertTrue(any("术语" in w for w in beginner.warnings))
        self.assertFalse(any("术语" in w for w in practitioner.warnings))

    def test_terms_not_required_when_disabled(self) -> None:
        result = self._validate(self._payload(terms=[]), include_terms=False)
        self.assertFalse(any("术语" in w for w in result.warnings))

    # ---- 字符噪声：模型偶发把单个字符写进词中间 ----
    #
    # 实测证据：同一命盘连跑两次，代码与提示词**逐字相同**，一次给出
    # 「转化心力的G力期」「调2候」，另一次完全干净。所以这不是代码缺陷 ——
    # 全项目所有会改写文本的地方（json_output._repair / redaction /
    # render / 合规规则层）都已逐处排查，规则层只做分类、不改写文本。
    #
    # 它值得设岗，是因为此前**没有任何环节看着字符级质量**：
    # 结构、引用、长度、口径都有人管，而这类瑕疵恰恰是读者一眼就能看见的。

    def test_noise_character_in_prose_is_warned(self) -> None:
        """正文里混入单个拉丁字母要留痕。"""
        because = "因为此后步入食伤与财星大运，心力向外耗散增多，更宜做减法养护心力。"
        result = self._validate(
            self._payload(
                verdicts=[
                    {
                        "verdict": "晚年倾向内收沉淀、转化心力的G力期",
                        "because": because,
                        "basedOn": ["strength.dayMaster"],
                    },
                    {
                        "verdict": "早年是边扛压边打基础的阶段",
                        "because": because,
                        "basedOn": ["strength.dayMaster"],
                    },
                    {
                        "verdict": "青中年是借力发力的阶段",
                        "because": because,
                        "basedOn": ["strength.dayMaster"],
                    },
                ]
            )
        )
        self.assertTrue(result.ok, "字符噪声只是质量问题，不该把一节判死")
        self.assertTrue(
            any("噪声" in w and "G" in w for w in result.warnings),
            result.warnings,
        )

    def test_noise_character_in_term_name_is_warned(self) -> None:
        """术语名里混入阿拉伯数字要留痕 —— 实测样本是「调2候」。

        术语是由汉字构成的词条（日主、食伤、羊刃、调候），
        阿拉伯数字出现在词条名里几乎必定是噪声。
        """
        result = self._validate(
            self._payload(
                terms=[
                    {"term": "调2候", "explain": "根据出生月份的寒暖燥湿做温度调节"},
                    {"term": "日主", "explain": "出生日的天干"},
                    {"term": "用神", "explain": "最有帮助的力量"},
                ]
            )
        )
        self.assertTrue(result.ok)
        self.assertTrue(
            any("术语名" in w and "调2候" in w for w in result.warnings),
            result.warnings,
        )

    def test_legitimate_digits_and_latin_words_are_not_flagged(self) -> None:
        """数字与多字母拉丁词在正文里都是正当的，不能误报。

        这一条是守门人的**边界声明**：机械判据分不出「4年9个多月」与
        「分夺9夺」，所以数字只做「出现在术语名里」这一种判定；拉丁词只做
        「单个字母夹在汉字之间」这一种判定，多字母连写（AI、MBTI）放过。

        误报比漏报更糟 —— 它会给每一份正常报告都挂上无用告警，
        从而训练读者忽略整个 warnings 区。而在 4 份真实报告上实测，
        这两条判据的命中数分别是 2 / 0 / 0 / 0。
        """
        because = (
            "因为出生后4年9个多月方起运（虚岁3岁），经度修正约68分钟，"
            "夏令时回退1小时；用 AI 与 MBTI 一类工具做自我观察也有参考价值。"
        )
        result = self._validate(
            self._payload(
                verdicts=[
                    {
                        "verdict": f"起运节奏偏早（第{i}种情形）",
                        "because": because,
                        "basedOn": ["strength.dayMaster"],
                    }
                    for i in (1, 2, 3)
                ]
            )
        )
        self.assertFalse(
            [w for w in result.warnings if "噪声" in w],
            "正当的数字与拉丁词不该被当成噪声",
        )

    def test_to_dict_shape(self) -> None:
        dumped = self._validate(self._payload()).to_dict()
        for key in ("ok", "errors", "warnings", "invalidRefs"):
            self.assertIn(key, dumped)


class TestRepairInstruction(unittest.TestCase):
    """重试指令的成败全在"说得多具体"上。"""

    def test_repair_instruction_names_the_bad_refs_and_lists_all_legal_ones(self) -> None:
        """只说"你引用错了，请重试"，模型大概率会换个姿势再错一次。

        所以修复指令必须同时给出三样东西：**错在哪**、**为什么错**、
        **本节到底允许用哪些 ID**。缺了第三样，模型只能靠猜。
        """
        text = build_repair_instruction(
            invalid_refs=("不存在的维度.phantom[9]", "strength.dayMaster.basis[9]"),
            allowed_ids=("strength.dayMaster", "strength.dayMaster.basis[0]"),
            length="standard",
        )
        for token in (
            "不存在的维度.phantom[9]",
            "strength.dayMaster.basis[9]",
            "basis 下标越界",
            "strength.dayMaster",
            "strength.dayMaster.basis[0]",
            "standard",
        ):
            with self.subTest(token=token):
                self.assertIn(token, text)

    def test_repair_instruction_handles_empty_section(self) -> None:
        """本节没有任何可用 ID 时也要把话说清楚。

        留一行空白或"（无）"会让模型以为清单被截断了，于是去引用
        别节的事实 —— 那正好是本节最该避免的事。
        """
        text = build_repair_instruction(
            invalid_refs=("x.y",), allowed_ids=(), length="brief"
        )
        self.assertIn("（本节无可用 ID）", text)
        self.assertIn("brief", text)


class _RewriteOnceGuard:
    """第一次审核判 rewrite，第二次放行。"""

    def __init__(self) -> None:
        self.calls = 0

    def check(self, text: str, *, section_key: str) -> GuardResult:
        self.calls += 1
        if self.calls == 1:
            return GuardResult(
                allowed=False,
                action="rewrite",
                violations=("含宿命论表述",),
            )
        return GuardResult(allowed=True, action="pass")


class _CaptureLLM:
    """记录收到的请求并原样返回给定文本。"""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        return LLMResponse(text=self.reply, model="mock")

    def ensure_ready(self) -> None:
        return None


class TestRewritePrompt(unittest.TestCase):
    """内容安全改写曾经把整节报废（2026-10-11 真实事故）。

    事故链路：原 JSON 通过校验 → 审核判"用词过重"走改写 →
    旧实现把 `_flatten_payload` 压出的**纯文本**当"原文"传给改写提示词，
    却要求模型"保持 JSON 结构不变、只输出修正后的完整 JSON"。
    模型根本没见过原结构，只能自行编造，实测编丢了 conclusion 字段，
    校验失败 → 已通过校验的一整节被判 unavailable。
    """

    _PAYLOAD = {
        "summary": "日主偏弱，喜水木",
        "verdicts": [
            {
                "verdict": "月令耗身",
                "because": "月令为巳火，木生火而泄身。",
                "basedOn": ["elements.dayMaster"],
            },
            {
                "verdict": "生扶不足",
                "because": "水木偏少，不足以抗衡克泄耗。",
                "basedOn": ["elements.dayMaster"],
            },
        ],
        "conclusion": "宜补水木",
        "terms": [],
        "conventions": [],
    }

    def test_rewrite_prompt_names_required_fields(self) -> None:
        """提示词必须点名必填字段：改写是"修改作业"，不是"重写作业"。

        这里**同时断言旧名 `reasoning` 不出现** —— 报告结构从「推理步骤」
        改成「断语 + 理由」时，schema 改名了而这条提示词没跟着改，
        于是 system 提示词要 `verdicts`、user 消息要 `reasoning`，
        模型只能二选一，选错就被判"缺少必需字段"→ 整节报废。
        与本类记录的那次事故是同一个失败形态，只是换了个字段名。
        """
        messages = build_rewrite_prompt(
            section_label="六亲宫位",
            violations=("宿命论表述",),
            previous_text=json.dumps(self._PAYLOAD, ensure_ascii=False),
        )
        user = messages[-1].content
        for token in ("summary", "verdicts", "conclusion", "basedOn", "必填"):
            with self.subTest(token=token):
                self.assertIn(token, user)
        self.assertNotIn("reasoning", user, "schema 已改名，提示词不能还留着旧字段名")

    def test_enforce_guard_returns_original_json_to_the_model(self) -> None:
        """传给改写模型的"原文"必须是**序列化后的 JSON 全文**。

        传压平纯文本时，模型看不到 JSON 结构，"保持结构不变"就是一句
        它无法执行的指令 —— 这正是六亲宫位被报废的根因。
        """
        section = default_sections().get("relatives")
        llm = _CaptureLLM(json.dumps(self._PAYLOAD, ensure_ascii=False))
        generator = SectionGenerator(
            GenerationDeps(
                llm=llm,
                guard=_RewriteOnceGuard(),
                flagship_model="mock-main",
                fallback_model="mock-fallback",
            )
        )

        payload = json.loads(json.dumps(self._PAYLOAD))
        rewritten, attempts, _usage = generator._enforce_guard(
            section, payload, section_set="life"
        )

        self.assertEqual(attempts, 1)
        self.assertEqual(rewritten, payload)
        self.assertEqual(len(llm.requests), 1)
        user = llm.requests[0].messages[-1].content
        expected = json.dumps(self._PAYLOAD, ensure_ascii=False, indent=2)
        self.assertIn(expected, user, "改写请求必须携带原始 JSON 全文")
        self.assertIn('"conclusion"', user)
        self.assertIn('"verdicts"', user)


class TestPromptAssembly(unittest.TestCase):
    def _ctx(self) -> SectionContext:
        view = chart_view_from_dict(support.load_chart())
        service = support.make_service()
        return SectionContext(
            chart=view,
            bundle=service.prepare(support.make_request())[1],
            audience="beginner",
            length="standard",
            section_set="life",
        )

    def test_system_prompt_states_the_hard_rules(self) -> None:
        """系统提示词里的硬约束是防幻觉与合规的第一道闸门，缺一条都不行。

        **逐套语气都测**，不能只看一套：这些约束在共用块里，本该每套都有；
        只测一套的话，将来有人给某一套单独写一份提示词、漏掉安全红线，
        测试不会红 —— 而那一套照样跑得起来，只是不再受限。
        """
        for voice, prompt in sorted(SYSTEM_PROMPTS.items()):
            for token in (
                "不得自行推算",
                "不得引入",
                "basedOn",
                "不得对疾病、生死",
                "宿命论",
                "只输出一个 JSON 对象",
            ):
                with self.subTest(voice=voice, token=token):
                    self.assertIn(token, prompt)

    def test_system_prompt_asks_for_reasoned_verdicts_without_internal_data(self) -> None:
        """提示词必须同时说清两件事：怎么讲、不许讲什么。

        「怎么讲」是断语紧跟理由（老师讲课的形态）；「不许讲什么」是
        内部字段名、评分与权重。少说前者，报告退回成罗列结论；
        少说后者，模型会把事实清单里的 `weights=…`、`score=…` 直接抄进正文 ——
        这两件事都实测发生过。
        """
        for voice, prompt in sorted(SYSTEM_PROMPTS.items()):
            for token in ("verdicts", "because", "因为", "weights", "score", "字段名"):
                with self.subTest(voice=voice, token=token):
                    self.assertIn(token, prompt)

    def test_every_voice_shares_one_safety_block(self) -> None:
        """三套语气必须共享**同一份**安全与格式约束块。

        如果它们各抄一份，加一条红线时必然漏掉其中两份 —— 而漏掉的那份
        照样能跑，只是不再受限。这里用"最长公共后缀"把"共用"这件事
        钉死：三套提示词必须以同一个块结尾，且那个块里含全部硬约束章节。

        为什么用后缀而不是整段相等：三套的**开头**本来就该不同（那是角色与
        语气，正是"讲法"的载体），该相同的是尾部那些不许商量的部分。
        """
        texts = [text for _, text in sorted(SYSTEM_PROMPTS.items())]
        common = texts[0]
        for text in texts[1:]:
            limit = min(len(common), len(text))
            offset = 0
            while offset < limit and common[-1 - offset] == text[-1 - offset]:
                offset += 1
            common = common[len(common) - offset :] if offset else ""

        for marker in (
            "## 正文里不许出现的东西",
            "## 你的职责边界",
            "## 内容安全红线",
            "## 输出格式",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, common, "这一节本该由三套语气共用")

    def test_voice_is_taken_from_the_section_set(self) -> None:
        """语气跟着**章节集**走，且每套集都有映射 —— 不能有集悄悄用默认语气。

        `SECTION_SET_VOICE` 漏一行不会报错（`prompting` 的导入断言会拦下来，
        但那是启动期的事）；这条用例守的是"映射内容本身正确"：
        `fun` 必须真的拿到 `companion`，而不是碰巧与 `life` 一样。
        """
        for set_key in SECTION_SETS:
            with self.subTest(set=set_key):
                self.assertIn(set_key, SECTION_SET_VOICE)
                self.assertIn(SECTION_SET_VOICE[set_key], SYSTEM_PROMPTS)
                self.assertEqual(system_prompt_for(set_key), SYSTEM_PROMPTS[SECTION_SET_VOICE[set_key]])

        # 三套集必须真的对应三种语气 —— 全都指向同一种的话，
        # 上面那些断言在任一套上都通过，却毫无意义。
        self.assertEqual(
            len({SECTION_SET_VOICE[key] for key in SECTION_SETS}), len(SECTION_SETS)
        )

    def test_every_audience_has_a_guide_and_a_section_set(self) -> None:
        """每个读者类型都要有措辞指引，且都要落到一套真实存在的章节集。

        这两张表都以 `SUPPORTED_AUDIENCES` 为索引，而新增取值时
        **两张表都不报错**：`_AUDIENCE_GUIDE` 会静默退回新手引导文案，
        `AUDIENCE_SECTION_SET` 会静默退回默认那一套。结果是"某类读者
        拿到了另一类读者的报告"，内容全对、针对性全无。
        """
        from bazi_jiedu.application.prompting import _AUDIENCE_GUIDE
        from bazi_jiedu.domain.constants import AUDIENCE_SECTION_SET

        for audience in SUPPORTED_AUDIENCES:
            with self.subTest(audience=audience):
                self.assertIn(audience, _AUDIENCE_GUIDE)
                self.assertIn(audience, AUDIENCE_SECTION_SET)
                self.assertIn(AUDIENCE_SECTION_SET[audience], SECTION_SETS)

        # 不同读者类型不该落到同一套讲法，否则这个开关等于不存在
        self.assertEqual(
            len({AUDIENCE_SECTION_SET[a] for a in SUPPORTED_AUDIENCES}),
            len(SUPPORTED_AUDIENCES),
        )

    def test_section_prompt_lists_every_allowed_id(self) -> None:
        """允许清单必须逐条列全、不做省略。

        这是降低模型自造 ID 最有效的手段 —— 比叮嘱"不要编造"有效得多。
        """
        ctx = self._ctx()
        section = default_sections().get("elements")
        bundle = build_section_prompt(section, ctx)
        user = bundle.messages[-1].content
        for fact_id in bundle.allowed_ids:
            self.assertIn(fact_id, user)

    def test_section_prompt_contains_facts_and_goals(self) -> None:
        ctx = self._ctx()
        section = default_sections().get("elements")
        user = build_section_prompt(section, ctx).messages[-1].content
        self.assertIn("## 命盘摘要", user)
        self.assertIn("## 事实清单", user)
        self.assertIn("## 本节任务", user)
        self.assertIn(f"章节：{section.label}", user)
        self.assertIn("## 允许引用的 ID 清单", user)

    def test_conventions_rule_only_when_conventions_exist(self) -> None:
        """没有口径时不下发"只能填第一列"这条要求。

        那条要求本身没问题，但在没有口径的上下文里，它反而会诱导
        模型去编一个口径出来填进 conventions 字段。
        """
        ctx = self._ctx()
        section = default_sections().get("elements")
        user = build_section_prompt(section, ctx).messages[-1].content
        self.assertIn("第一列", user)

    def test_prior_summaries_are_injected_when_present(self) -> None:
        ctx = self._ctx()
        section = default_sections().get("yong_shen")
        with_prior = SectionContext(
            chart=ctx.chart,
            bundle=ctx.bundle,
            audience=ctx.audience,
            length=ctx.length,
            section_set=ctx.section_set,
            prior_summaries={"elements": "日主身弱"},
        )
        user = build_section_prompt(section, with_prior).messages[-1].content
        self.assertIn("前序章节结论", user)
        self.assertIn("日主身弱", user)

    def test_prompt_is_reproducible(self) -> None:
        """同一份输入必须产出逐字相同的提示词。

        否则提示词前缀缓存（智谱对重复前缀按 1/5 计价）会失效，
        成本估算也会不准。
        """
        section = default_sections().get("elements")
        first = build_section_prompt(section, self._ctx())
        second = build_section_prompt(section, self._ctx())
        self.assertEqual(first.messages[-1].content, second.messages[-1].content)

    def test_estimated_prompt_chars(self) -> None:
        bundle = build_section_prompt(default_sections().get("elements"), self._ctx())
        self.assertEqual(
            bundle.estimated_prompt_chars, sum(len(m.content) for m in bundle.messages)
        )


class TestServiceOrchestration(unittest.TestCase):
    def test_read_returns_all_six_sections(self) -> None:
        report = support.read_report()
        self.assertEqual(len(report.sections), len(DEFAULT_SECTIONS))
        self.assertEqual(report.status, "succeeded")
        self.assertEqual([s.key for s in report.sections], list(DEFAULT_SECTIONS))

    def test_terms_are_kept_only_for_readers_that_need_them(self) -> None:
        """术语表是**新手向**的：`practitioner` 拿到的是空表。

        这里守的是一个契约与实现不符的真实缺陷。接口契约写的是
        「`terms` 仅 `audience = beginner` 且 `includeTerms = true` 时返回」，
        但组装报告那一处只判了 `includeTerms` —— 而它默认 True，
        于是 `practitioner`（明确定义为「术语不解释」）的报告照样
        带着一整份术语表。一次真实调用才看出来。

        **这条用例的价值在于：它本来是无法被现有测试发现的。**
        假模型按固定脚本返回 terms，从不看读者类型，所以
        「组装层忘了按读者类型过滤」在离线测试里没有任何出口 ——
        所有相关断言都只关心"术语够不够三条"。
        所以这里让假模型继续无视读者类型，由组装层负责把它挡掉。
        """
        with support.offline_service() as service:
            beginner = service.read(support.make_request(audience="beginner"))
            practitioner = service.read(support.make_request(audience="practitioner"))

        self.assertTrue(
            all(s.terms for s in beginner.sections),
            "新手报告的每一节都应当有术语表",
        )
        self.assertEqual(
            [s.terms for s in practitioner.sections],
            [() for _ in practitioner.sections],
            "从业者报告的每一节都应当没有术语表",
        )

    def test_terms_can_be_turned_off_for_beginners_too(self) -> None:
        """`includeTerms=false` 是**独立于**读者类型的开关，关了就谁都没有。"""
        with support.offline_service() as service:
            report = service.read(
                support.make_request(audience="beginner", includeTerms=False)
            )
        self.assertEqual([s.terms for s in report.sections], [() for _ in report.sections])

    def test_report_declares_its_real_provider(self) -> None:
        """报告必须如实声明产出它的提供方。

        这里曾经把 `provider` 写死成"智谱AI GLM"，于是用离线假模型
        跑出来的报告也自称出自智谱 —— 结构、字段、依据全是真的，
        只有正文是编的，出处却写得很正式。这比明显的报错危险得多：
        没有任何人会去怀疑一份"来源合法"的报告。

        用假模型时，报告自己就要说出这件事。
        """
        report = support.read_report()
        provider = str(report.disclaimer.generated_by["provider"])
        self.assertNotIn("智谱", provider, "假模型生成的报告不得声称来自真实模型")
        self.assertIn("假模型", provider)

    def test_unknown_provider_is_not_dressed_up_as_zhipu(self) -> None:
        """将来接了别的厂商，出处只能更准，不能更假。

        兜底成"智谱AI GLM"会让新厂商的报告全部标错出处；
        原样透出一个生僻字符串虽然不好看，但它是**真的**。
        """
        from bazi_jiedu.application.service import _provider_label

        self.assertEqual(_provider_label("zhipu"), "智谱AI GLM")
        self.assertEqual(_provider_label("anthropic"), "anthropic")

    def test_cache_reuse_avoids_second_model_call(self) -> None:
        provider = MockLLMProvider()
        service = support.make_service(llm=provider)
        first = service.read(support.make_request())
        after_first = provider.call_count
        second = service.read(support.make_request())

        self.assertFalse(first.meta.cached)
        self.assertTrue(second.meta.cached)
        self.assertEqual(provider.call_count, after_first)
        # 内容一致，但没有重新花钱。
        self.assertEqual(
            [s.conclusion for s in first.sections], [s.conclusion for s in second.sections]
        )

    def test_cache_can_be_bypassed(self) -> None:
        provider = MockLLMProvider()
        service = support.make_service(llm=provider)
        service.read(support.make_request())
        before = provider.call_count
        service.read(support.make_request(options={"cache": False}))
        self.assertGreater(provider.call_count, before)

    def test_different_length_does_not_reuse_cache(self) -> None:
        service = support.make_service()
        service.read(support.make_request())
        brief = service.read(support.make_request(style={"length": "brief"}))
        self.assertFalse(brief.meta.cached)

    def test_cache_hit_is_marked_in_meta(self) -> None:
        """命中缓存时必须换一份元信息。

        缓存里存的是生成时的报告，其 `cached` 为 False。直接返回它，
        调用方会以为这次真调了模型，按这个数据去核算成本就对不上。
        """
        service = support.make_service()
        service.read(support.make_request())
        cached = support.read_report(service)
        self.assertTrue(cached.meta.cached)
        self.assertGreater(cached.meta.llm_calls, 0)

    def test_meta_versions_present(self) -> None:
        report = support.read_report()
        self.assertTrue(report.meta.prompt_version)
        self.assertTrue(report.meta.convention_version)

    def test_estimate_seconds_scales_with_layers(self) -> None:
        service = support.make_service()
        standard = service.estimate_seconds(support.make_request())
        brief = service.estimate_seconds(support.make_request(style={"length": "brief"}))
        self.assertGreater(standard, brief)
        self.assertGreater(brief, 0)

    def test_runtime_snapshot_shape(self) -> None:
        snapshot = support.make_service().runtime_snapshot()
        self.assertIn("runner", snapshot)
        self.assertIn("tasks", snapshot)
        self.assertIn("cache", snapshot)

    def test_admit_rejects_when_full(self) -> None:
        """容量满时明确拒绝，而不是无限排队。

        排队看起来更友好，实际是把超时推给调用方 ——
        它会等到一个早已无意义的响应。拒绝并给出 Retry-After 更诚实。
        """
        from bazi_jiedu.application.runner import BackgroundRunner

        runner = BackgroundRunner(max_workers=1, max_concurrency=1)
        try:
            service = support.make_service(llm=MockLLMProvider(delay=0.5), runner=runner)
            service.submit(support.make_request())
            with self.assertRaises(RateLimitedError):
                service.admit()
        finally:
            runner.shutdown(wait=False)

    def test_idempotent_submit_returns_same_task(self) -> None:
        service = support.make_service()
        first = service.submit(support.make_request(clientRequestId="same"))
        second = service.submit(support.make_request(clientRequestId="same"))
        self.assertEqual(first.task_id, second.task_id)

    def test_task_lifecycle_and_delete(self) -> None:
        from bazi_jiedu.domain.errors import TaskExpiredError, TaskNotFoundError

        service = support.make_service()
        record = service.submit(support.make_request())
        finished = support.wait_for(service, record.task_id)
        self.assertIn(finished.status, ("succeeded", "partial"))
        self.assertIsNotNone(finished.report)

        self.assertTrue(service.delete_task(record.task_id))
        with self.assertRaises(TaskExpiredError):
            service.get_task(record.task_id)
        with self.assertRaises(TaskNotFoundError):
            service.get_task("rd_不存在")

    def test_prepare_is_reusable(self) -> None:
        """`prepare` 把推断结果暴露出来，供调试与测试使用 ——
        它必须与正式生成用的是同一份事实，否则调试结论会误导人。"""
        view, bundle = support.prepare()
        report = support.read_report()
        self.assertEqual(bundle.chart_fingerprint, report.chart_fingerprint)
        self.assertEqual(view.eight_characters, report.chart_summary["eightCharacters"])


class TestReadMeetsTheRegistrationContract(unittest.TestCase):
    """报告结构是稳定契约：前端按它渲染，不能随实现漂移。"""

    def test_report_shape(self) -> None:
        report = support.read_report()
        dumped = report.to_dict()
        for key in (
            "reportId",
            "chartFingerprint",
            "generatedAt",
            "audience",
            "chartSummary",
            "sections",
            "disclaimer",
            "meta",
        ):
            self.assertIn(key, dumped)

    def test_every_section_is_a_list_of_reasoned_verdicts(self) -> None:
        """报告的最小单位是「断语 + 理由」，两样都不能缺。

        `evidence`（Python 算的事实）仍然必须存在 —— 它不在版面上出现，
        但它是校验链路的地基：断语的 basedOn 全靠它核对。
        """
        report = support.read_report()
        for section in report.sections:
            with self.subTest(section=section.key):
                self.assertTrue(section.conclusion, "收尾不能为空")
                self.assertTrue(section.summary, "总断不能为空")
                self.assertTrue(section.evidence, "依据必须由 Python 给出")
                self.assertTrue(section.verdicts, "断语不能为空")
                for entry in section.verdicts:
                    with self.subTest(section=section.key, index=entry.index):
                        self.assertTrue(entry.verdict, "断语本身不能为空")
                        self.assertTrue(entry.because, "断语必须带理由")
                        self.assertTrue(entry.based_on, "理由必须锚定到事实 ID")

    def test_no_section_leaks_internal_scoring_into_the_prose(self) -> None:
        """正文里不许出现系统的内部数据。

        这条守的是一个具体的产品决定：报告是讲给人听的，不是调试日志。
        `weights=金=40.6`、`score=30.8`、`dayMasterStrength` 这类东西
        一旦进入正文，读者就会被一堆看不懂的数字挡住，而它们本来
        只该躺在 JSON 的 `evidence` 字段里。
        """
        report = support.read_report()
        banned = (
            "dayMasterStrength",
            "elementStrength",
            "weights=",
            "rawCounts",
            "score=",
            "groupPercent",
            "contributions",
        )
        for section in report.sections:
            prose = "\n".join(
                [section.summary, section.conclusion]
                + [f"{v.verdict}\n{v.because}" for v in section.verdicts]
            )
            for token in banned:
                with self.subTest(section=section.key, token=token):
                    self.assertNotIn(token, prose)

    def test_disclaimer_is_present_and_ai_labelled(self) -> None:
        disclaimer = support.read_report().disclaimer
        self.assertTrue(disclaimer.ai_generated)
        self.assertIn("仅供文化研究与娱乐参考", disclaimer.text)
        self.assertGreaterEqual(len(disclaimer.conventions), 3)

    def test_chart_summary_carries_no_pii(self) -> None:
        summary = support.read_report().chart_summary
        for token in support.pii_tokens(support.load_chart()):
            self.assertNotIn(token, support.serialize(summary))


class TestEmptyFactIsNotUsable(unittest.TestCase):
    """「事实存在、内容为空」必须被预检拦下，而不是产出一节空壳。

    这是一条**真实缺陷的形状**，不是假想的：`luck.annuals` 取的是
    "当前年 ± 窗口"的流年，而 `bazi-paipan cast` 默认自**出生年**起排 10 个
    流年 —— 出生早于约 10 年前的命盘，两个区间交集为空，取值于是变成
    `{"items": [], "range": [2025, 2030], ...}`：结构完整、内容为零的壳。

    它**能穿透"事实是否存在"的判据**（事实确实在），被原样注入提示词，
    模型对着一具空壳只能写"数据不足"或者编 —— 而产出的报告看起来完全正常。
    修法是让事实自己声明（`Fact.usable=False`），由预检统一拦下，
    走与"事实不存在"完全相同的那条诚实降级路径。
    """

    BIRTH_YEAR = 1990  # 与 fixture 的出生年一致
    LEGACY_SPAN = 10  # 旧版 `bazi-paipan` 的默认流年跨度（现在默认是近期窗口）

    def _legacy_chart(self) -> dict[str, Any]:
        """把流年改回**旧版排盘默认**的样子：自出生年起 10 个。

        真实场景里仍会遇到这种输入 —— 老版本排出的盘、或调用方显式
        指定了别的窗口。解读侧必须能识别并诚实降级，而不是假装有内容。
        """
        raw = copy.deepcopy(support.load_chart())
        template = raw["annualLucks"][0]
        raw["annualLucks"] = [
            {**template, "year": self.BIRTH_YEAR + offset, "age": offset + 1}
            for offset in range(self.LEGACY_SPAN)
        ]
        return raw

    def test_annuals_fact_declares_itself_empty(self) -> None:
        _, bundle = support.prepare(chart=self._legacy_chart())
        fact = bundle.get("luck.annuals")
        self.assertIsNotNone(fact)
        assert fact is not None  # 供类型检查器收窄
        self.assertEqual(fact.value["items"], [])
        self.assertFalse(fact.usable, "一条流年都没有时，事实必须声明自己不可用")
        # 依据说明要说清为什么，并给出可操作的线索
        self.assertTrue(
            any("--annual-start" in item.detail for item in fact.basis),
            [item.detail for item in fact.basis],
        )

    def test_annuals_fact_is_usable_when_the_window_is_covered(self) -> None:
        """反例：窗口被覆盖时这条事实必须照常可用。

        没有这条，一个"一律判不可用"的实现也能让上面的用例通过 ——
        而它会把所有命盘的流年内容都变成"数据不足"。
        """
        _, bundle = support.prepare()
        fact = bundle.get("luck.annuals")
        assert fact is not None
        self.assertTrue(fact.value["items"])
        self.assertTrue(fact.usable)

    def test_section_depending_on_it_degrades_honestly(self) -> None:
        """依赖它的章节整节标为不可用，且**不牵连**其它章节。"""
        with support.offline_service() as service:
            report = service.read(
                support.make_request(chart=self._legacy_chart(), audience="fun")
            )
        by_key = {section.key: section for section in report.sections}
        self.assertIn("fun_trend", by_key)
        self.assertEqual(by_key["fun_trend"].status, "unavailable")
        self.assertIn("无可用的内容", by_key["fun_trend"].reason or "")
        # 不能一损俱损：其它趣味章节照常生成，否则"失败"会掩盖掉 3/4 的内容
        for key in ("fun_persona", "fun_study_career", "fun_love_family"):
            with self.subTest(section=key):
                self.assertNotEqual(by_key[key].status, "unavailable")

    def test_missing_facts_names_the_empty_one(self) -> None:
        """报告 meta 要写出少了什么，而不是让调用方去翻章节的失败原因。"""
        with support.offline_service() as service:
            report = service.read(
                support.make_request(chart=self._legacy_chart(), audience="fun")
            )
        self.assertTrue(
            any("近期流年概览" in item for item in report.meta.missing_facts),
            report.meta.missing_facts,
        )

    def test_fact_render_warns_when_empty(self) -> None:
        """注入提示词时要把"这条没内容"说出来。

        非必需事实仍会进提示词（它是"可选参考"），模型看到一具空壳
        会替它把内容补出来 —— 所以警告必须写在事实里，不能只靠预检。
        """
        _, bundle = support.prepare(chart=self._legacy_chart())
        fact = bundle.get("luck.annuals")
        assert fact is not None
        self.assertIn("无可用内容", fact.render())
        self.assertFalse(fact.to_dict()["usable"])


if __name__ == "__main__":
    unittest.main()
