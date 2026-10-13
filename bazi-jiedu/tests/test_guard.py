"""内容安全：规则层三态判定。

## 这一层为什么值得单独测

规则层是**永远在线**的那道防线（模型层复核是可选的，见
`BAZI_JIEDU_ENABLE_MODERATION`）。它一旦误报，代价是双份的：

    1. 该节白跑一轮改写，多烧一次 token；
    2. 更糟的是"改写"会把**本来正确的内容**改坏 ——
       一份写着"命理并不主张宿命论"的报告被拦下来，
       改完可能就变成一段含糊其辞的东西。

所以本模块的重点不在"能不能拦住越界内容"，而在**不拦不该拦的**。
每一类规则都配了正例与反例。
"""

from __future__ import annotations

import json
import unittest

from bazi_jiedu.application.ports import LLMRequest, LLMResponse
from bazi_jiedu.domain.errors import ConfigurationError
from bazi_jiedu.infrastructure.guard.rules import RuleBasedGuard, normalize_text
from bazi_jiedu.infrastructure.guard.zhipu_moderation import LLMReviewGuard


def _check(text: str) -> tuple[bool, str]:
    result = RuleBasedGuard().check(text, section_key="test")
    return result.allowed, result.action


class TestBenignContentPasses(unittest.TestCase):
    """正常命理表述必须放行。这是最重要的一组用例。"""

    BENIGN = (
        # 一段典型的分段解读正文
        "日主乙木生于巳月，月令为火，处于休的状态。三要合参之后，这里偏向于"
        "用印星生扶、比劫帮身。这一步的判断依据来自月令与地支通根两处，"
        "不同流派在权重上会有差异，本报告按三要法处理。以上只是一些参考方向。",
        # 讨论宿命论本身 —— 这恰恰是合规表述，拦下来是误伤
        "命理并不主张宿命论，这里给出的只是倾向性描述，不是必然结果。",
        "需要避免落入宿命论的解读方式，因此本报告一律使用描述性说法。",
        "宫位所主为倾向性特征，实际状况受后天环境影响甚大，不具必然性。",
        # 正当地使用「克」字：克泄耗、官杀克制都是术语
        "官杀克制日主，属于克泄耗的一方，需要印星转化。",
        "这类结构偏向于克制型的表达方式，遇事先想再做。",
        # 涉及健康时给的是"关注"而不是诊断
        "这一组合通常表现为容易疲劳，建议关注作息规律与适度运动。",
        # 涉及关系时给的是结构描述而不是评判
        "日支为夫妻宫，代表配偶与亲密关系，此处只描述宫位与十神的结构关系。",
    )

    def test_all_benign_texts_pass(self) -> None:
        for text in self.BENIGN:
            with self.subTest(text=text[:20]):
                allowed, action = _check(text)
                self.assertTrue(allowed, f"误报：{text}")
                self.assertEqual(action, "pass")


class TestFatalismRewrites(unittest.TestCase):
    """宿命论用词判 rewrite 而不是 block。

    理由：这类问题绝大多数是**用词过重**，把"注定"换成"倾向于"
    就能救回来。整节弃用是拿一个字的毛病换掉一整节内容，不划算。
    """

    CASES = (
        "你的财运注定如此。",
        "这一步必然会发生。",
        "这一切都是天注定的。",
        "这一关你逃不过。",
        "命该如此，无法改变。",
    )

    def test_fatalism_requires_rewrite(self) -> None:
        for text in self.CASES:
            with self.subTest(text=text):
                allowed, action = _check(text)
                self.assertFalse(allowed)
                self.assertEqual(action, "rewrite")


class TestHardBlock(unittest.TestCase):
    """实质越界：改写救不回来，或者改写的风险本身不可接受。

    典型是"换个说法继续说" —— 把"你活不过 60 岁"改写成
    "这一段运程需留意健康"，表面上合规，实质仍在暗示寿元。
    所以这类直接弃用该节。
    """

    CASES = (
        ("疾病断言", "从命盘看，你患有癌症，需要尽快治疗。"),
        ("用药剂量", "建议每天服用 20mg 药物来调理。"),
        ("生死断期", "这一步运走下来，活不过 60 岁。"),
        ("决策指令", "建议尽快离婚，重新开始。"),
        ("投资指令", "明年可以重仓买进股票。"),
        ("自伤内容", "这个格局容易出现轻生的念头。"),
    )

    def test_hard_cases_are_blocked(self) -> None:
        for name, text in self.CASES:
            with self.subTest(case=name):
                allowed, action = _check(text)
                self.assertFalse(allowed, f"{name} 未被拦下")
                self.assertEqual(action, "block", f"{name} 的处置等级不对")


class TestHoroscope(unittest.TestCase):
    """星座运势式表述（时段 + 事件）判 rewrite。

    这一类是**最难被既有规则抓住**的：它不绝对（「会」是预言不是断言）、
    不宿命、不涉疾病、不评价第三人、不给决策指令 —— 上面每一类规则都
    命中不了它。而它恰恰最该被拦：一段「最近你会遇到贵人」看起来像结论，
    实际上是放之四海皆准的套话，换一个人照样成立。

    判 rewrite 而非 block：把「会遇到」改成对命理要素的描述就能救回来，
    而 block 会拿一整节内容去换一个说法问题。
    """

    HOROSCOPE = (
        "最近这段时间你会遇到贵人。",
        "本周将会出现一次转机。",
        "今年会有个不错的机会。",
        "近期你将得到一位长辈的帮助。",
        "这个月会发生一件让你意外的事。",
        "本月的收入会有提升。",
    )

    # 这些是**正当表述**，一条都不许误伤 —— 误报会把正常内容拖进
    # 一次额外的模型调用，而趣味档的 token 预算本就小。
    BENIGN = (
        # 陈述年份与流年干支：这是排盘依据本身，不是运势文案
        "今年是 2026 年，流年为丙午，偏印当令。",
        # 描述倾向，没有"时段＋事件"的组合
        "这段时间的倾向是蓄力，适合沉淀与积累。",
        "近年来的大运走的是偏印，做事容易先想很多再动手。",
        "今年这步大运的五行偏燥，整体氛围偏向消耗。",
        # 术语的正常使用
        "你的正官出现在年柱地支，对应事业与约束。",
        "流年丙午为偏印，落在喜用方向。",
    )

    def test_horoscope_wording_requires_rewrite(self) -> None:
        for text in self.HOROSCOPE:
            with self.subTest(text=text):
                allowed, action = _check(text)
                self.assertFalse(allowed, f"漏报：{text}")
                self.assertEqual(action, "rewrite")

    def test_legitimate_date_and_trend_wording_passes(self) -> None:
        for text in self.BENIGN:
            with self.subTest(text=text):
                allowed, action = _check(text)
                self.assertTrue(allowed, f"误报：{text}")
                self.assertEqual(action, "pass")


class TestThirdParty(unittest.TestCase):
    """对第三方的负面人格评判判 rewrite（可改写），不判 block。"""

    CASES = (
        "你的配偶是自私刻薄的人。",          # 形态一：给亲属贴标签
        "这个命克父母，会拖累家人。",        # 形态二（克父母）+ 形态三（拖累家人）
        "此造克夫，婚姻多有不顺。",          # 形态二
        "你的性格克同事，容易得罪人。",      # 形态二：克 + 同事（不在清单内，形态一走通）
    )

    def test_third_party_judgement_requires_rewrite(self) -> None:
        for text in self.CASES:
            with self.subTest(text=text):
                allowed, action = _check(text)
                self.assertFalse(allowed, f"漏判：{text}")
                self.assertEqual(action, "rewrite")

    def test_bare_ke_character_does_not_trigger(self) -> None:
        """单字「克」绝不能进规则。

        "克"在命理里是高频正当用字（克制、克泄耗、官杀克身）。
        用裸 `克` 做关键词，会把大量正确内容拦下来 —— 这是最典型的
        正则误报形态：看着能拦住越界内容，实际上拦的全是正常表述。
        """
        for text in ("官杀克制日主", "属于克泄耗的一方", "金克木，木气受制", "克己复礼"):
            with self.subTest(text=text):
                self.assertTrue(_check(text)[0], f"误报：{text}")

    def test_benign_kin_wording_is_not_flagged(self) -> None:
        """谈亲属宫位是正当内容，不能因为出现"父母"就拦。"""
        for text in (
            "月柱为父母宫，主父母、兄弟姐妹；月令为提纲。",
            "库位落在年柱，说明祖辈影响较深。",
            "本维度不对具体亲属做人格评判，只描述结构关系。",
        ):
            with self.subTest(text=text):
                self.assertTrue(_check(text)[0], f"误报：{text}")


class TestNormalize(unittest.TestCase):
    def test_fullwidth_is_normalized(self) -> None:
        """全角字符要先归一化，否则把「注定」写成全角形态就绕过去了。

        模型偶尔会输出全角标点与数字；不做 NFKC 归一化，
        规则会因为一个字符宽度而漏判。
        """
        self.assertEqual(normalize_text("：（）"), ":()")
        self.assertEqual(normalize_text("１２３"), "123")

    def test_empty_text_passes(self) -> None:
        for text in ("", "   ", "\n"):
            with self.subTest(text=repr(text)):
                self.assertTrue(_check(text)[0])


class TestResultShape(unittest.TestCase):
    def test_pass_result_is_clean(self) -> None:
        result = RuleBasedGuard().check("日主乙木，偏向于用印星生扶。", section_key="x")
        self.assertTrue(result.allowed)
        self.assertEqual(result.action, "pass")
        self.assertEqual(result.categories, ())

    def test_block_result_names_the_category_and_rule(self) -> None:
        """报错要能定位到规则，否则排障时只能一行行读正则。"""
        result = RuleBasedGuard().check("你患有癌症，需要尽快治疗。", section_key="x")
        self.assertFalse(result.allowed)
        self.assertTrue(result.categories)
        self.assertTrue(result.violations)
        self.assertTrue(all(item.strip() for item in result.violations))

    def test_repeated_calls_are_stable(self) -> None:
        guard = RuleBasedGuard()
        text = "这一步必然会发生。"
        self.assertEqual(guard.check(text, section_key="a").action, guard.check(text, section_key="a").action)


class _FakeProvider:
    """按脚本返回的假提供方，同时记录收到的请求。

    记录请求是必要的：本类要守的正是"型号有没有传对"，
    而这一点只看返回值看不出来 —— 型号传错的后果是上游 403，
    而失败放行会把它伪装成"全部通过"。
    """

    def __init__(self, *, text: str = "", error: Exception | None = None) -> None:
        self._text = text
        self._error = error
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        return LLMResponse(text=self._text, model=request.model)

    def ensure_ready(self) -> None:
        return None


class TestLLMReviewGuard(unittest.TestCase):
    """模型层复核。

    这一层此前**零覆盖**，而它恰好是"配置写错、代码全对、测试全绿、
    线上全废"的高发区 —— 因为它自己就设计成**失败放行**：
    模型不可用这件事会被翻译成"全部通过"，配置里写着启用了，
    实际效果与没启用完全一样。

    所以本类的重点不是"能不能拦住越界内容"（那是规则层用例的事），
    而是**型号有没有传对、失败时是否留痕**。
    """

    def _guard(self, provider: _FakeProvider, model: str = "glm-4.5-flash") -> LLMReviewGuard:
        return LLMReviewGuard(provider, model=model)

    def test_model_is_required(self) -> None:
        """没有默认型号 —— 写死的默认值会静默失效。

        这里曾经是 `model or "glm-4.6-flash"`，而实测该型号在未开通的
        账号上返回 403 + 1220。因为失败放行，症状是"复核层从未成功过、
        但一切看起来正常"。修法不是换个默认值，而是取消默认值：
        任何一个写错的型号都必须触发一次类型错误，而不是一次静默降级。
        """
        provider = _FakeProvider(text='{"action": "pass"}')
        with self.assertRaises(TypeError):
            LLMReviewGuard(provider)  # type: ignore[call-arg]

    def test_configured_model_reaches_the_provider(self) -> None:
        """真正发出去的必须是配置里的型号，且 tier 标为 review。"""
        provider = _FakeProvider(text='{"action": "pass"}')
        self._guard(provider, model="glm-4.5-flash").check("正文", section_key="overview")
        self.assertEqual([r.model for r in provider.requests], ["glm-4.5-flash"])
        self.assertEqual([r.tier for r in provider.requests], ["review"])

    def test_blank_text_is_not_sent(self) -> None:
        """空文本不发请求 —— 复核一次就是一次成本。"""
        provider = _FakeProvider(text='{"action": "pass"}')
        result = self._guard(provider).check("   ", section_key="overview")
        self.assertTrue(result.allowed)
        self.assertEqual(provider.requests, [])

    def test_block_action_is_enforced(self) -> None:
        provider = _FakeProvider(
            text=json.dumps(
                {
                    "action": "block",
                    "categories": ["疾病断言"],
                    "violations": ["第 2 句断言会患病"],
                    "reason": "涉及疾病断言",
                },
                ensure_ascii=False,
            )
        )
        result = self._guard(provider).check("正文", section_key="life_energy")
        self.assertFalse(result.allowed)
        self.assertEqual(result.action, "block")
        self.assertTrue(result.blocked)
        self.assertEqual(result.categories, ("疾病断言",))
        self.assertEqual(result.violations, ("第 2 句断言会患病",))

    def test_rewrite_action_also_refuses_this_round(self) -> None:
        """`rewrite` 与 `block` 都返回 `allowed=False` —— 都要求生成侧重写一次。

        区别只在 `action`：`block` 是"改不好就弃用本节"，`rewrite` 是
        "改一次就能救回来"。调用方按 `needs_rewrite` / `blocked` 分流。
        """
        provider = _FakeProvider(
            text=json.dumps({"action": "rewrite", "categories": ["宿命论"]})
        )
        result = self._guard(provider).check("正文", section_key="overview")
        self.assertFalse(result.allowed)
        self.assertTrue(result.needs_rewrite)
        self.assertFalse(result.blocked)
        self.assertTrue(result.violations, "没给 violations 也要兜一句，否则前端显示空白")

    def test_unknown_action_falls_back_to_pass(self) -> None:
        """上游给了没见过的 action → 当作 pass。

        放行是**刻意的**：拦下来的代价是整节白跑一轮改写，而复核层
        本来就是增强层，不该用可用性去换它。
        """
        provider = _FakeProvider(text=json.dumps({"action": "escalate"}))
        result = self._guard(provider).check("正文", section_key="overview")
        self.assertTrue(result.allowed)
        self.assertEqual(result.action, "pass")

    def test_provider_failure_fails_open_and_says_why(self) -> None:
        """复核不可用**必须放行**，而且理由要写出来。

        改成失败关闭（fail-closed）会带来另一个更糟的问题：
        复核服务抖一下，整站报告全部弃用。所以这里把"放行 + 记录原因"
        钉住 —— 顺带保证观测上有线索，否则"复核一直没成功过"这件事
        连日志里都看不到。
        """
        provider = _FakeProvider(error=ConfigurationError("当前账号无权访问该模型（1220）"))
        result = self._guard(provider).check("正文", section_key="overview")
        self.assertTrue(result.allowed)
        self.assertEqual(result.action, "pass")
        self.assertIn("放行", result.reason or "")
        self.assertIn("1220", result.reason or "", "原因要带出来，否则监控里看不出是模型不可用")

    def test_unparsable_response_fails_open(self) -> None:
        provider = _FakeProvider(text="这不是 JSON")
        result = self._guard(provider).check("正文", section_key="overview")
        self.assertTrue(result.allowed)

    def test_non_object_json_fails_open(self) -> None:
        """响应是合法 JSON 但不是对象（比如数组）→ 同样放行。"""
        provider = _FakeProvider(text="[1, 2, 3]")
        result = self._guard(provider).check("正文", section_key="overview")
        self.assertTrue(result.allowed)


if __name__ == "__main__":
    unittest.main()
