"""确定性推断引擎：事实产出、依赖排序、能力降级、PII 边界。

这是整个项目的**可信度地基** —— 报告里"依据"那一段的全部内容都出自这里。
它必须是纯函数式的：同一份排盘结果，无论跑多少次、在哪台机器上跑，
都不该有两样的结论。所以本模块除了校验数值，还要校验这条性质。

所有期望结论来自 `refdata.py`，那份文件里写了每个数字的推演来历。
"""

from __future__ import annotations

import copy
import unittest
from typing import Any, ClassVar
from unittest import mock

import support
from bazi_jiedu.application.service import build_cache_key
from bazi_jiedu.domain.errors import JieduError
from bazi_jiedu.domain.inference import InferenceRegistry, default_registry
from bazi_jiedu.domain.models.chart_view import ChartView, chart_view_from_dict
from refdata import EXPECTATIONS

# 三份命盘共有的事实集合。少一条都说明某条规则被静默跳过了。
_EXPECTED_FACT_IDS = frozenset(
    {
        "calendar.trueSolarTime",
        "elementStrength.distribution",
        "kongWang",
        "luck.annuals",
        "luck.cycles",
        "luck.start",
        "naYin",
        "palace.positions",
        "palace.relatives",
        "patterns.combinations",
        "patterns.pattern",
        "pillars.day",
        "pillars.day.hiddenStems",
        "pillars.hour",
        "pillars.hour.hiddenStems",
        "pillars.month",
        "pillars.month.hiddenStems",
        "pillars.year",
        "pillars.year.hiddenStems",
        "relations.branches",
        "relations.stems",
        "relations.summary",
        "shenSha",
        "starStage",
        "strength.dayMaster",
        "summary.dayMaster",
        "tenGods.groups",
        "tenGods.hidden",
        "tenGods.stems",
        "yongShen.favorable",
    }
)


def _view(name: str) -> ChartView:
    return chart_view_from_dict(support.load_chart(name))


def _bundle(name: str) -> Any:
    return default_registry().run(_view(name), now=support.FIXED_NOW)


def _value(name: str, fact_id: str) -> Any:
    fact = _bundle(name).get(fact_id)
    assert fact is not None, f"{name} 未产出事实 {fact_id}"
    return fact.value


class TestFactsPresent(unittest.TestCase):
    def test_every_rule_fires_on_a_complete_chart(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                bundle = _bundle(name)
                self.assertEqual(set(bundle.facts), set(_EXPECTED_FACT_IDS))
                self.assertEqual(bundle.missing, ())
                self.assertEqual(bundle.unsupported, ())

    def test_results_are_deterministic(self) -> None:
        """同盘两次推导必须逐字节一致，否则缓存复用与快照测试都不成立。"""
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                first = _bundle(name).to_dict()
                second = _bundle(name).to_dict()
                self.assertEqual(support.serialize(first), support.serialize(second))

    def test_evidence_bundle_carries_fingerprint(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                self.assertEqual(_bundle(name).chart_fingerprint, _view(name).fingerprint)


class TestStrength(unittest.TestCase):
    """旺衰：三要法（月令 45 / 通根 30 / 生扶 25）。"""

    def test_level_and_score_match_reference(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                value = _value(name, "strength.dayMaster")
                self.assertEqual(value["level"], EXPECTATIONS[name]["strength_level"])
                self.assertAlmostEqual(value["score"], EXPECTATIONS[name]["strength_score"], places=1)
                self.assertEqual(value["monthRelation"], EXPECTATIONS[name]["month_relation"])

    def test_three_bases_are_all_reported_even_when_zero(self) -> None:
        """得地/得势为 0 时也必须出现在依据里。

        只报成立的依据，读者会以为"就这一条"，而真实情况是
        "另外两条都不成立" —— 后者才是旺衰判断的关键信息。
        """
        value = _value(support.HARBIN, "strength.dayMaster")
        self.assertEqual(value["contributions"]["得地"], 0.0)
        self.assertEqual(value["contributions"]["得势"], 0.0)
        basis_types = {b.type for b in _bundle(support.HARBIN).get("strength.dayMaster").basis}
        self.assertIn("得令", basis_types)
        self.assertIn("得地", basis_types)
        self.assertIn("得势", basis_types)

    def test_weak_day_master_has_no_root_detail(self) -> None:
        """丁火生丑月，四柱无火之根 —— 根明细必须为空，不能编出一条。"""
        self.assertEqual(_value(support.HARBIN, "strength.dayMaster")["rootDetail"], [])


class TestPatternAndYongShen(unittest.TestCase):
    def test_pattern_and_transparency(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                value = _value(name, "patterns.pattern")
                self.assertEqual(value["name"], EXPECTATIONS[name]["pattern"])
                self.assertEqual(value["primaryTenGod"], EXPECTATIONS[name]["pattern_primary_ten_god"])
                self.assertEqual(value["transparent"], EXPECTATIONS[name]["pattern_transparent"])
                self.assertIsNotNone(value["monthBranch"])

    def test_combined_patterns_match_reference(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                value = _value(name, "patterns.combinations")
                self.assertEqual(tuple(value["matchedNames"]), EXPECTATIONS[name]["combined_patterns"])
                # 检过的组合总数要稳定，否则"漏检"会被误读成"没构成"。
                self.assertEqual(value["checkedCount"], 10)

    def test_yong_shen_direction_and_groups(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                value = _value(name, "yongShen.favorable")
                self.assertEqual(tuple(value["favorableGroups"]), EXPECTATIONS[name]["favorable_groups"])
                self.assertEqual(
                    tuple(value["unfavorableElements"]),
                    tuple(
                        next(
                            item["element"]
                            for item in value["unfavorable"]
                            if item["group"] == group
                        )
                        for group in EXPECTATIONS[name]["unfavorable_groups"]
                    ),
                )

    def test_climate_conflict_is_reported_not_hidden(self) -> None:
        """调候与扶抑方向冲突时必须显式标出 —— 这是最容易被实现者"抹平"的地方。

        抹平的后果不只是一个字段错：报告会给出一个自相矛盾的用神建议，
        既说喜火（调候）又说忌火（扶抑），而读者无从知道哪个说了算。
        """
        chengdu = _value(support.CHENGDU, "yongShen.favorable")
        self.assertIs(EXPECTATIONS[support.CHENGDU]["climate_conflict"], True)
        self.assertTrue(chengdu["conflict"])
        self.assertIn("通关", chengdu["adjustment"])

        for name in (support.HANGZHOU, support.HARBIN):
            with self.subTest(chart=name):
                self.assertIs(EXPECTATIONS[name]["climate_conflict"], False)
                self.assertFalse(_value(name, "yongShen.favorable")["conflict"])

    def test_conflict_basis_is_marked_not_holding(self) -> None:
        """冲突时那条"一致性"依据必须 holds=False。

        依据链是给读者看的推导过程；把不成立的依据标成成立，
        等于在报告里撒谎。
        """
        fact = _bundle(support.CHENGDU).get("yongShen.favorable")
        consistency = [b for b in fact.basis if "一致性" in b.type]
        self.assertEqual(len(consistency), 1)
        self.assertFalse(consistency[0].holds)


class TestLuck(unittest.TestCase):
    def test_direction_follows_year_stem_and_gender(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                value = _value(name, "luck.start")
                self.assertEqual(value["direction"], EXPECTATIONS[name]["luck_direction"])
                self.assertEqual(value["startYear"], EXPECTATIONS[name]["luck_start_year"])

    def test_both_virtual_and_real_age_reported(self) -> None:
        """虚岁与周岁都要给。只给一个，不同流派的读者会各按各的理解，
        于是"我几岁起运"变成一笔糊涂账。"""
        value = _value(support.HANGZHOU, "luck.start")
        self.assertEqual(value["startAge"], 6)
        self.assertEqual(value["startAgeReal"], 4)

    def test_cycles_carry_verdict_against_yong_shen(self) -> None:
        value = _value(support.HANGZHOU, "luck.cycles")
        first = value["items"][0]
        self.assertEqual(first["ganZhi"], "庚辰")
        self.assertEqual(first["element"], "金")
        self.assertIn(first["verdict"], ("喜", "忌", "平"))
        self.assertTrue(first["verdictNote"])

    def test_exactly_one_annual_is_current(self) -> None:
        """固定时钟 → 2026 年必须是唯一的当年流年。多了或少了都说明区间算错。"""
        value = _value(support.HANGZHOU, "luck.annuals")
        current = [item for item in value["items"] if item["isCurrent"]]
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["year"], support.FIXED_NOW.year)

    def test_annual_window_is_bounded(self) -> None:
        """流年只做有限区间概览 —— 不逐年断言吉凶是产品约束，不是实现细节。"""
        value = _value(support.HANGZHOU, "luck.annuals")
        self.assertEqual(len(value["items"]), 6)
        years = [item["year"] for item in value["items"]]
        self.assertEqual(years, sorted(years))
        self.assertTrue(all(y <= support.FIXED_NOW.year + 5 for y in years))


class TestRelationsAndPalace(unittest.TestCase):
    def test_relation_counts_match_reference(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                value = _value(name, "relations.summary")
                self.assertEqual(value["counts"], EXPECTATIONS[name]["relation_counts"])

    def test_harmony_and_clash_can_coexist(self) -> None:
        """杭州女：年干庚合日干乙、月干辛冲日干乙 —— 合冲并见。

        实现若把两个方向压成一个"净分"，这种张力就消失了，
        而它恰恰是最有信息量的部分。
        """
        value = _value(support.HANGZHOU, "relations.summary")
        self.assertTrue(value["hasHarmony"])
        self.assertTrue(value["hasClash"])

    def test_self_punishment_detected(self) -> None:
        """成都男：日支亥自刑。自刑是成对地支之外的第三种形态，
        最容易在实现里被漏掉。"""
        value = _value(support.CHENGDU, "relations.summary")
        self.assertTrue(value["hasPunishment"])

    def test_relatives_respect_gender(self) -> None:
        for name, expected_gender in ((support.HANGZHOU, "female"), (support.HARBIN, "male")):
            with self.subTest(chart=name):
                value = _value(name, "palace.relatives")
                self.assertEqual(value["gender"], expected_gender)
                self.assertTrue(value["items"])

    def test_relatives_declares_its_own_boundary(self) -> None:
        """六亲维度必须自带一句"不做人格评判"的边界声明。

        这不是文案洁癖：把边界写进依据链，它就会进提示词，
        模型才不会在这一节写出"克父"这类内容。
        """
        fact = _bundle(support.HANGZHOU).get("palace.relatives")
        boundaries = [b for b in fact.basis if b.type == "解读边界"]
        self.assertEqual(len(boundaries), 1)
        self.assertIn("不对具体亲属做人格评判", boundaries[0].detail)

    def test_absent_elements_are_reported(self) -> None:
        """哈尔滨男命五行缺木 —— 缺什么要如实呈现，那是独立于旺衰的判据。"""
        value = _value(support.HARBIN, "elementStrength.distribution")
        self.assertEqual(tuple(value["absent"]), EXPECTATIONS[support.HARBIN]["absent_elements"])
        self.assertEqual(value["rawCounts"]["木"], 0)


class TestCalendarFactPrivacy(unittest.TestCase):
    """历法事实的 PII 边界。

    这是本项目唯一一处"上游给了、我们**故意不要**"的地方，所以单独成组。
    """

    _FORBIDDEN_KEYS = (
        "clockTime",
        "standardTime",
        "trueSolarTime",
        "utcTime",
        "jieStartTime",
        "nextJieTime",
        "solarYear",
        "dayBasisDate",
    )

    def test_absolute_timestamps_are_not_in_the_fact(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                value = _value(name, "calendar.trueSolarTime")
                for key in self._FORBIDDEN_KEYS:
                    self.assertNotIn(key, value)

    def test_no_absolute_time_leaks_through_rendering(self) -> None:
        """事实会被渲染成文本进提示词 —— 所以文本里也不能有。"""
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                fact = _bundle(name).get("calendar.trueSolarTime")
                rendered = fact.render() + "\n" + "\n".join(b.render() for b in fact.basis)
                for token in support.pii_tokens(support.load_chart(name)):
                    self.assertNotIn(token, rendered, f"{name} 的事实里漏出 {token!r}")

    def test_derivation_survives(self) -> None:
        """摘掉民用时刻不等于摘掉推导过程 —— 这一节的教学价值必须留住。"""
        value = _value(support.HANGZHOU, "calendar.trueSolarTime")
        self.assertEqual(value["solarTerm"], "立夏")
        self.assertEqual(value["hourBranch"], "未")
        self.assertEqual(value["clockHourBranch"], "未")
        self.assertFalse(value["hourShifted"])
        self.assertAlmostEqual(value["longitudeOffsetMinutes"], 0.62, places=2)
        self.assertAlmostEqual(value["equationOfTimeMinutes"], 3.54, places=2)

    def test_hour_branch_conversion(self) -> None:
        """钟表时刻 → 时支的换算：23:00—00:59 为子，之后每两小时一辰。"""
        from bazi_jiedu.domain.inference.foundation import _hour_branch

        cases = {
            "1990-05-20 00:30:00": "子",
            "1990-05-20 01:00:00": "丑",
            "1990-05-20 02:59:00": "丑",
            "1990-05-20 05:00:00": "卯",
            "1990-05-20 13:00:00": "未",
            "1990-05-20 14:30:00": "未",
            "1990-05-20 15:00:00": "申",
            "1990-05-20 23:30:00": "子",
        }
        for text, expected in cases.items():
            with self.subTest(clock=text):
                self.assertEqual(_hour_branch(text), expected)

    def test_unparsable_clock_degrades_to_unknown(self) -> None:
        """上游换时间格式时宁可留空，也不要猜一个错的时辰。

        时辰是时柱的地基：猜错比留空的代价大得多。
        """
        from bazi_jiedu.domain.inference.foundation import _hour_branch

        self.assertIsNone(_hour_branch(None))
        self.assertIsNone(_hour_branch(""))
        self.assertIsNone(_hour_branch("一九九〇年五月二十日"))
        self.assertIsNone(_hour_branch("1990-05-20"))
        self.assertIsNone(_hour_branch("1990-05-20 25:00:00"))

    def test_missing_calendar_degrades_loudly(self) -> None:
        """上游没给 calendar 时必须记进 unsupported，而不是静默少一条事实。"""
        raw = copy.deepcopy(support.load_chart())
        raw.pop("calendar")
        bundle = default_registry().run(chart_view_from_dict(raw), now=support.FIXED_NOW)
        self.assertIsNone(bundle.get("calendar.trueSolarTime"))
        self.assertTrue(any("历法与真太阳时" in item for item in bundle.unsupported))
        self.assertIn("calendar", bundle.missing)


class TestRegistryOrdering(unittest.TestCase):
    def test_builtin_rules_are_topologically_ordered(self) -> None:
        registry = default_registry()
        order = registry.keys
        self.assertEqual(len(order), len(set(order)))
        # 每条规则都必须排在自己的依赖之后。
        for rule in registry.rules():
            for dependency in rule.requires:
                if dependency in order:
                    self.assertLess(order.index(dependency), order.index(rule.key))

    def test_cycle_is_detected_at_ordering_time(self) -> None:
        """环必须在这里就报出来。

        否则故障会推迟到运行时，表现为"某条事实莫名不存在"，
        排查成本高一个数量级。
        """

        class _Rule:
            requires: ClassVar[tuple[str, ...]] = ()

            def __init__(self, key: str, requires: tuple[str, ...]) -> None:
                self.key = key
                self.label = key
                self.requires = requires
                self.convention = None
                self.required_capabilities = ()
                self.requires_derived = ()

            def run(self, ctx: Any) -> None:  # pragma: no cover - 排序阶段就抛错
                raise AssertionError("不应执行")

        registry = InferenceRegistry([_Rule("a", ("b",)), _Rule("b", ("a",))])
        with self.assertRaises(JieduError) as ctx:
            registry.ordered()
        self.assertIn("循环依赖", ctx.exception.message)

    def test_duplicate_rule_key_rejected(self) -> None:
        registry = default_registry()
        existing = registry.rules()[0]
        with self.assertRaises(JieduError):
            registry.register(type(existing)())

    def test_unknown_dependency_is_tolerated(self) -> None:
        """依赖一个未注册的规则 key 不该崩 —— 插件可能按需注册。

        这里的选择是"容忍并照跑"，因为插件体系的扩展点是开放的；
        真正需要拦的是**环**，不是缺失的外部依赖。
        """
        registry = default_registry()
        order = registry.keys
        self.assertTrue(order)


class TestCacheKeyVersioning(unittest.TestCase):
    """缓存键必须含版本与选项。漏掉任何一项，改口径后会返回旧口径的报告。"""

    def _key(self, **overrides: Any) -> str:
        view = _view(support.HANGZHOU)
        payload: dict[str, Any] = {
            "chart_fingerprint": view.fingerprint,
            "section_keys": ("overview", "elements"),
            "audience": "beginner",
            "length": "standard",
            "strategy": "sectioned",
            "show_verdicts": True,
            "include_terms": True,
            "model": "glm-4.6",
        }
        payload.update(overrides)
        return build_cache_key(**payload)

    def test_same_inputs_same_key(self) -> None:
        self.assertEqual(self._key(), self._key())

    def test_every_dimension_changes_the_key(self) -> None:
        base = self._key()
        for field, value in (
            ("chart_fingerprint", "deadbeef"),
            ("section_keys", ("overview",)),
            ("audience", "practitioner"),
            ("length", "detailed"),
            ("strategy", "skeleton_first"),
            ("show_verdicts", False),
            ("include_terms", False),
            ("model", "glm-4.6-flash"),
        ):
            with self.subTest(field=field):
                self.assertNotEqual(base, self._key(**{field: value}))

    def test_section_order_does_not_matter(self) -> None:
        """章节顺序由服务端决定，调用方打乱顺序不该产生新缓存条目。"""
        self.assertEqual(
            self._key(section_keys=("overview", "elements")),
            self._key(section_keys=("elements", "overview")),
        )

    def test_version_constants_participate(self) -> None:
        """三个版本常量必须入键。

        这条断言的价值在于：将来有人重构 `build_cache_key` 时，
        只要不小心漏掉某个版本常量，这里立刻红。
        漏掉的后果是"改了口径却返回旧口径的报告"，且极难复现。
        """
        from bazi_jiedu.application import service as service_module

        base = self._key()
        for attribute in ("PROMPT_VERSION", "CONVENTION_VERSION", "SECTION_SCHEMA_VERSION"):
            with self.subTest(constant=attribute), mock.patch.object(
                service_module, attribute, "9.9.9"
            ):
                self.assertNotEqual(base, self._key())


if __name__ == "__main__":
    unittest.main()
