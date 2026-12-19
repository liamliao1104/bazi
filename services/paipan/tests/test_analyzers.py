"""分析器插件体系测试。

重点验证两件事：
    1. **扩展性**：新增分析器无需改动既有代码，注册即可生效
    2. **失败可见**：未知分析器必须报错，而不是被静默忽略
"""

from __future__ import annotations

import unittest
from typing import Any

from bazi_paipan.application.service import create_default_service
from bazi_paipan.domain.analyzers import AnalyzerRegistry
from bazi_paipan.domain.analyzers.base import AnalysisContext, default_context
from bazi_paipan.domain.errors import AnalyzerError, UnknownAnalyzerError
from bazi_paipan.domain.models.chart import BaziChart
from bazi_paipan.domain.models.pillar import PillarRole

EXPECTED_KEYS = {
    "kongWang", "tenGods", "hiddenStems", "naYin",
    "twelveStages", "elementStrength", "shenSha",
}


class _RecordingAnalyzer:
    """最小可用分析器：记录自己被调用的次数。"""

    key = "recording"
    label = "探针"

    def __init__(self) -> None:
        self.calls = 0
        self.last_context: AnalysisContext | None = None

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> Any:
        self.calls += 1
        self.last_context = context
        return {"called": self.calls, "pillars": len(chart.pillars)}


class _BrokenAnalyzer:
    key = "broken"
    label = "会炸的"

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> Any:
        raise RuntimeError("插件内部异常")


# 真实命盘夹具（内置分析器要求完整 BaziChart 接口，用假对象会在运行期炸掉）
_REAL_CHART: BaziChart | None = None


def real_chart() -> BaziChart:
    global _REAL_CHART
    if _REAL_CHART is None:
        _REAL_CHART = create_default_service().cast_mapping({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州",
        })
    return _REAL_CHART


class TestRegistryBasics(unittest.TestCase):
    def test_default_registry_contains_builtins(self) -> None:
        registry = AnalyzerRegistry.default()
        keys = {item["key"] for item in registry.available()}
        self.assertEqual(keys, EXPECTED_KEYS)

    def test_available_preserves_registration_order(self) -> None:
        registry = AnalyzerRegistry()
        first = _RecordingAnalyzer()
        registry.register(first)
        self.assertEqual(registry.available(), ({"key": "recording", "label": "探针"},))

    def test_contains(self) -> None:
        registry = AnalyzerRegistry()
        registry.register(_RecordingAnalyzer())
        self.assertIn("recording", registry)
        self.assertNotIn("missing", registry)

    def test_duplicate_key_rejected(self) -> None:
        registry = AnalyzerRegistry()
        registry.register(_RecordingAnalyzer())
        with self.assertRaises(AnalyzerError):
            registry.register(_RecordingAnalyzer())

    def test_override_allowed_explicitly(self) -> None:
        registry = AnalyzerRegistry()
        registry.register(_RecordingAnalyzer())
        replacement = _RecordingAnalyzer()
        registry.register(replacement, override=True)
        self.assertEqual(len(registry.available()), 1)
        registry.run_selected(real_chart(), ["recording"])
        self.assertEqual(replacement.calls, 1)

    def test_unregister(self) -> None:
        registry = AnalyzerRegistry()
        registry.register(_RecordingAnalyzer())
        registry.unregister("recording")
        self.assertNotIn("recording", registry)
        self.assertEqual(registry.available(), ())

    def test_unregister_unknown_is_noop(self) -> None:
        registry = AnalyzerRegistry()
        registry.unregister("nope")
        self.assertEqual(registry.available(), ())


class TestRegistrySelection(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = AnalyzerRegistry.default()
        self.chart = real_chart()

    def test_run_all(self) -> None:
        extras = self.registry.run_all(self.chart)
        self.assertEqual(set(extras), EXPECTED_KEYS)

    def test_run_selected_only_requested(self) -> None:
        extras = self.registry.run_selected(self.chart, ["kongWang", "shenSha"])
        self.assertEqual(set(extras), {"kongWang", "shenSha"})

    def test_run_selected_preserves_registration_order(self) -> None:
        extras = self.registry.run_selected(self.chart, ["shenSha", "kongWang"])
        self.assertEqual(list(extras), ["kongWang", "shenSha"])

    def test_selection_by_chinese_label(self) -> None:
        extras = self.registry.run_selected(self.chart, ["空亡", "神煞"])
        self.assertEqual(set(extras), {"kongWang", "shenSha"})

    def test_selection_is_case_insensitive(self) -> None:
        extras = self.registry.run_selected(self.chart, ["KONGWANG"])
        self.assertEqual(set(extras), {"kongWang"})

    def test_selection_tolerates_whitespace(self) -> None:
        extras = self.registry.run_selected(self.chart, ["  kongWang  "])
        self.assertEqual(set(extras), {"kongWang"})

    def test_unknown_key_raises(self) -> None:
        """未知分析器必须报错，绝不静默返回空结果。

        历史上这里直接过滤掉不认识的 key，导致调用方拼错标识却拿到
        ok=true 和一个空结果，问题极难定位。
        """
        with self.assertRaises(UnknownAnalyzerError) as ctx:
            self.registry.run_selected(self.chart, ["nope"])
        self.assertIn("nope", ctx.exception.message)
        self.assertEqual(ctx.exception.detail["unknown"], ["nope"])
        self.assertTrue(ctx.exception.detail["available"])

    def test_unknown_key_error_code(self) -> None:
        with self.assertRaises(UnknownAnalyzerError) as ctx:
            self.registry.run_selected(self.chart, ["nope"])
        self.assertEqual(ctx.exception.code, "UNKNOWN_ANALYZER")

    def test_partial_unknown_still_raises(self) -> None:
        """即使部分标识合法，存在非法标识时也必须整体报错。"""
        with self.assertRaises(UnknownAnalyzerError):
            self.registry.run_selected(self.chart, ["kongWang", "typo"])

    def test_broken_analyzer_wrapped(self) -> None:
        registry = AnalyzerRegistry()
        registry.register(_BrokenAnalyzer())
        with self.assertRaises(AnalyzerError) as ctx:
            registry.run_selected(real_chart(), ["broken"])
        self.assertEqual(ctx.exception.code, "ANALYZER_ERROR")
        self.assertEqual(ctx.exception.detail["key"], "broken")

    def test_resolve_returns_registered_order(self) -> None:
        resolved = self.registry.resolve(["神煞", "kongWang", "naYin"])
        self.assertEqual(resolved, ["kongWang", "naYin", "shenSha"])


class TestExtensibility(unittest.TestCase):
    """演示并验证「新增维度不改既有代码」这一开闭原则。"""

    def test_new_analyzer_plugs_in_without_touching_core(self) -> None:
        registry = AnalyzerRegistry.default()
        probe = _RecordingAnalyzer()
        registry.register(probe)

        service = create_default_service()
        service.analyzer_registry.register(probe)

        self.assertIn("recording", service.analyzer_registry)
        self.assertEqual(
            len(service.analyzer_registry.available()),
            len(EXPECTED_KEYS) + 1,
        )

    def test_custom_registry_can_be_injected(self) -> None:
        """应用层通过构造函数接收注册表，因此可以完全替换分析器集合。"""
        from bazi_paipan.application.service import BaziService
        from bazi_paipan.infrastructure.geo.city_repository import default_repository
        from bazi_paipan.infrastructure.solar.provider import MeeusSolarTermProvider

        only_probe = AnalyzerRegistry()
        only_probe.register(_RecordingAnalyzer())
        service = BaziService(
            city_repository=default_repository(),
            solar_provider=MeeusSolarTermProvider(),
            analyzer_registry=only_probe,
        )
        result = service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州"})
        self.assertEqual(set(result["extras"]), {"recording"})
        self.assertEqual(set(result["availableAnalyzers"][0]), {"key", "label"})

    def test_analysis_context_carries_request(self) -> None:
        from bazi_paipan.application.service import BaziService
        from bazi_paipan.infrastructure.geo.city_repository import default_repository
        from bazi_paipan.infrastructure.solar.provider import MeeusSolarTermProvider

        probe = _RecordingAnalyzer()
        registry = AnalyzerRegistry()
        registry.register(probe)
        service = BaziService(
            city_repository=default_repository(),
            solar_provider=MeeusSolarTermProvider(),
            analyzer_registry=registry,
        )
        service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州"})
        self.assertIsNotNone(probe.last_context)
        self.assertIn("request", probe.last_context.options)
        self.assertIn("location", probe.last_context.options)


class TestDefaultContext(unittest.TestCase):
    def test_get_with_default(self) -> None:
        ctx = default_context(foo=1)
        self.assertEqual(ctx.get("foo"), 1)
        self.assertIsNone(ctx.get("bar"))
        self.assertEqual(ctx.get("bar", "x"), "x")


class TestBuiltinAnalyzerOutputs(unittest.TestCase):
    """内置分析器的实际产出内容。

    以 1990-05-20 14:30 杭州 女 -> 庚午 辛巳 乙酉 癸未 为样本，
    所有期望值均由传统规则手工推演得出（推演见 test_four_pillars 的注释）。
    """

    @classmethod
    def setUpClass(cls) -> None:
        chart = real_chart()
        cls.extras = chart.extras
        cls.chart = chart

    def test_all_seven_present(self) -> None:
        self.assertEqual(set(self.extras), EXPECTED_KEYS)

    # ---------------------------------------------------------------- 空亡 --
    def test_kong_wang_day_basis(self) -> None:
        """日柱乙酉属甲申旬，空亡在午、未。"""
        day = self.extras["kongWang"]["day"]
        self.assertEqual(day["xun"], "甲申")
        self.assertEqual(day["voidBranches"], ["午", "未"])

    def test_kong_wang_hits_year_and_hour(self) -> None:
        """年柱午、时柱未落在空亡，月柱巳、日柱酉不落空。"""
        day = self.extras["kongWang"]["day"]
        self.assertEqual(day["hitPillars"], ["年柱", "时柱"])

    def test_kong_wang_year_basis(self) -> None:
        """年柱庚午属甲子旬，空亡在戌、亥；四柱无一落空。"""
        year = self.extras["kongWang"]["year"]
        self.assertEqual(year["xun"], "甲子")
        self.assertEqual(year["voidBranches"], ["戌", "亥"])
        self.assertEqual(year["hitPillars"], [])

    # ---------------------------------------------------------------- 十神 --
    def test_ten_gods_stem_counts(self) -> None:
        """天干计数不含日主本身，故合计为 3（年、月、时三柱天干）。"""
        counts = self.extras["tenGods"]["stemCounts"]
        self.assertEqual(sum(counts.values()), 3)
        self.assertEqual(counts["正官"], 1)   # 年干庚
        self.assertEqual(counts["七杀"], 1)   # 月干辛
        self.assertEqual(counts["偏印"], 1)   # 时干癸

    def test_ten_gods_hidden_counts_include_day_branch(self) -> None:
        """藏干统计必须包含日支（坐支）：2+3+1+3 = 9 个藏干。

        历史上这里整体跳过了日柱，导致日支藏干（乙酉 -> 辛七杀）被漏计。
        """
        counts = self.extras["tenGods"]["hiddenCounts"]
        self.assertEqual(sum(counts.values()), 9)
        self.assertEqual(counts["七杀"], 1, "日支酉中辛为七杀，必须计入")

    def test_ten_gods_distribution_covers_all_four_pillars(self) -> None:
        entries = self.extras["tenGods"]["distribution"]
        self.assertEqual({e["pillar"] for e in entries}, {"year", "month", "day", "hour"})

    def test_ten_gods_distribution_has_no_day_stem(self) -> None:
        """日柱天干（日主）不应出现在十神分布中。"""
        entries = self.extras["tenGods"]["distribution"]
        for entry in entries:
            if entry["pillar"] == "day":
                self.assertNotEqual(entry["position"], "天干")

    def test_ten_gods_distribution_matches_pillars(self) -> None:
        entries = self.extras["tenGods"]["distribution"]
        by_position = {(e["pillar"], e["position"]): e["tenGod"] for e in entries}
        self.assertEqual(by_position[("year", "天干")], "正官")   # 庚
        self.assertEqual(by_position[("month", "天干")], "七杀")  # 辛
        self.assertEqual(by_position[("hour", "天干")], "偏印")   # 癸
        self.assertEqual(by_position[("day", "本气")], "七杀")    # 酉中辛

    def test_ten_gods_distribution_without_basis(self) -> None:
        """年柱午藏丁(食神)、己(偏财)。"""
        entries = self.extras["tenGods"]["distribution"]
        by_position = {(e["pillar"], e["position"]): e["tenGod"] for e in entries}
        self.assertEqual(by_position[("year", "本气")], "食神")
        self.assertEqual(by_position[("year", "中气")], "偏财")

    def test_ten_gods_keys_complete(self) -> None:
        counts = self.extras["tenGods"]["stemCounts"]
        self.assertEqual(
            set(counts),
            {"比肩", "劫财", "食神", "伤官", "偏财", "正财", "七杀", "正官", "偏印", "正印"},
        )

    # ---------------------------------------------------------------- 藏干 --
    def test_hidden_stems(self) -> None:
        hidden = self.extras["hiddenStems"]
        self.assertEqual([i["stem"] for i in hidden["year"]["items"]], ["丁", "己"])
        self.assertEqual([i["stem"] for i in hidden["month"]["items"]], ["丙", "庚", "戊"])
        self.assertEqual([i["stem"] for i in hidden["day"]["items"]], ["辛"])
        self.assertEqual([i["stem"] for i in hidden["hour"]["items"]], ["己", "丁", "乙"])

    def test_hidden_stem_weights(self) -> None:
        self.assertEqual([i["weight"] for i in self.extras["hiddenStems"]["month"]["items"]],
                         [60, 25, 15])

    # ---------------------------------------------------------------- 纳音 --
    def test_na_yin(self) -> None:
        na_yin = self.extras["naYin"]
        expected = {"year": "路旁土", "month": "白蜡金", "day": "泉中水", "hour": "杨柳木"}
        for role, value in expected.items():
            self.assertEqual(na_yin[role]["naYin"], value, msg=role)
            self.assertEqual(na_yin[role]["ganZhi"], self.chart.pillars[_role_key(role)].name)

    # ------------------------------------------------------------ 十二长生 --
    def test_twelve_stages_of_day_master(self) -> None:
        """日主乙，长生在午、阴干逆行：午=长生、巳=沐浴、酉=绝、未=养。"""
        stages = self.extras["twelveStages"]["dayMasterStage"]["items"]
        self.assertEqual(stages["year"], "长生")   # 午
        self.assertEqual(stages["month"], "沐浴")  # 巳
        self.assertEqual(stages["day"], "绝")      # 酉
        self.assertEqual(stages["hour"], "养")     # 未

    def test_twelve_stages_day_master_stem_recorded(self) -> None:
        payload = self.extras["twelveStages"]["dayMasterStage"]
        self.assertEqual(payload["stem"], self.chart.day_pillar.stem_name)

    def test_self_stage_matches_direct_calculation(self) -> None:
        """自坐 = 各柱天干在其本柱地支上的长生状态。"""
        from bazi_paipan.domain.models.gan_zhi import GanZhi

        for role in ("year", "month", "day", "hour"):
            pillar = self.chart.pillars[_role_key(role)]
            ganzhi = GanZhi.from_index(pillar.gan_zhi.sexagenary_index)
            expected = ganzhi.twelve_stage_of(pillar.gan_zhi.stem)
            self.assertEqual(self.extras["twelveStages"]["selfStage"][role], expected, msg=role)

    def test_hidden_stage_covers_all_hidden_stems(self) -> None:
        hidden_stage = self.extras["twelveStages"]["hiddenStage"]
        self.assertEqual(set(hidden_stage), {"year", "month", "day", "hour"})
        self.assertEqual(set(hidden_stage["day"]), {"辛"})
        self.assertEqual(set(hidden_stage["year"]), {"丁", "己"})

    # ------------------------------------------------------------ 五行力量 --
    def test_element_strength_sums_to_100(self) -> None:
        strengths = self.extras["elementStrength"]
        self.assertAlmostEqual(sum(strengths["weights"].values()), 100.0, places=1)

    def test_element_strength_strongest_and_weakest(self) -> None:
        strengths = self.extras["elementStrength"]
        weights = strengths["weights"]
        self.assertEqual(strengths["strongest"], max(weights, key=weights.get))
        self.assertEqual(strengths["weakest"], min(weights, key=weights.get))

    def test_element_strength_raw_counts(self) -> None:
        """天干 + 地支本气的五行计数（不含藏干）。"""
        self.assertEqual(
            self.extras["elementStrength"]["rawCounts"],
            {"木": 1, "火": 2, "土": 1, "金": 3, "水": 1},
        )

    def test_element_strength_lists_all_elements(self) -> None:
        strengths = self.extras["elementStrength"]
        self.assertEqual(set(strengths["weights"]), {"木", "火", "土", "金", "水"})
        self.assertEqual(set(strengths["present"]) | set(strengths["missing"]),
                         {"木", "火", "土", "金", "水"})

    def test_chart_element_weights_match_analyzer(self) -> None:
        self.assertEqual(
            self.chart.element_weights, self.extras["elementStrength"]["weights"]
        )

    # ---------------------------------------------------------------- 神煞 --
    def test_shen_sha_shape(self) -> None:
        items = self.extras["shenSha"]["items"]
        self.assertTrue(items, "样本命盘应至少命中一项神煞")
        for item in items:
            self.assertIn("name", item)
            self.assertIn("category", item)
            self.assertIn("hits", item)
            self.assertTrue(item["hits"])
            for hit in item["hits"]:
                self.assertIn(hit["pillar"], {"year", "month", "day", "hour"})
                self.assertTrue(hit["position"])
                self.assertTrue(hit["symbol"])

    def test_known_shen_sha(self) -> None:
        """样本命盘命中的若干神煞（按传统规则手工核对）。"""
        names = {item["name"] for item in self.extras["shenSha"]["items"]}
        # 庚辛日见寅亥为太极贵人 -> 年支午? 不成立；此处只锁定已核对的确切项
        self.assertIn("文昌贵人", names)
        self.assertIn("将星", names)
        self.assertIn("亡神", names)

    def test_analysis_context_not_leaked_into_extras(self) -> None:
        """extras 中不应混入上下文字段。"""
        self.assertNotIn("request", self.extras)
        self.assertNotIn("city", self.extras)


def _role_key(role: str) -> PillarRole:
    return {
        "year": PillarRole.YEAR,
        "month": PillarRole.MONTH,
        "day": PillarRole.DAY,
        "hour": PillarRole.HOUR,
    }[role]


if __name__ == "__main__":
    unittest.main()
