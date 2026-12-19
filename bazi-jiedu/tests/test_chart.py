"""排盘视图：解析、指纹、能力检测、非法输入。

这一层是"外部 JSON → 内部强类型视图"的边界，也是**契约校验**发生的地方。
它值得单独测，因为上游（bazi-paipan）一旦改字段名，故障会最先在这里显形 ——
而且是清晰报错，而不是几十层之后冒出一个 `KeyError`。
"""

from __future__ import annotations

import copy
import unittest

import support
from bazi_jiedu.domain.errors import InvalidChartError
from bazi_jiedu.domain.models.chart_view import chart_fingerprint, chart_view_from_dict
from refdata import EXPECTATIONS


class TestChartParsing(unittest.TestCase):
    def test_three_fixtures_all_parse(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                view = chart_view_from_dict(support.load_chart(name))
                expected = EXPECTATIONS[name]
                self.assertEqual(view.eight_characters, expected["eight_characters"])
                self.assertEqual(view.day_master, expected["day_master"])
                self.assertEqual(view.day_master_element, expected["day_master_element"])
                self.assertEqual(view.gender, expected["gender"])

    def test_four_pillars_in_order(self) -> None:
        view = chart_view_from_dict(support.load_chart())
        roles = [p.role for p in view.ordered_pillars]
        self.assertEqual(roles, ["year", "month", "day", "hour"])
        self.assertEqual(view.pillars["day"].gan_zhi, "乙酉")

    def test_hidden_stems_and_ten_god_survive(self) -> None:
        """藏干与十神是排盘算好的，本项目只做引用 —— 不能在这一层丢。"""
        view = chart_view_from_dict(support.load_chart())
        month = view.pillars["month"]
        self.assertEqual(month.stem, "辛")
        self.assertEqual(month.ten_god, "七杀")
        stems = [h.stem for h in month.hidden_stems]
        self.assertEqual(stems, ["丙", "庚", "戊"])

    def test_luck_series_parsed(self) -> None:
        view = chart_view_from_dict(support.load_chart())
        self.assertIsNotNone(view.luck_start)
        assert view.luck_start is not None
        self.assertEqual(view.luck_start.direction, "backward")
        self.assertEqual(view.luck_start.start_year, 1995)
        self.assertEqual(view.luck_cycles[0].gan_zhi, "庚辰")
        self.assertEqual(view.annual_lucks[0].year, 2024)

    def test_summary_is_pii_free(self) -> None:
        """`summary_dict()` 是唯一进报告头的命盘摘要，它必须不含身份信息。"""
        view = chart_view_from_dict(support.load_chart())
        summary = view.summary_dict()
        for token in support.pii_tokens(support.load_chart()):
            self.assertNotIn(token.lower(), support.serialize(summary).lower(), token)


class TestMissingCapabilities(unittest.TestCase):
    def test_full_chart_reports_nothing_missing(self) -> None:
        view = chart_view_from_dict(support.load_chart())
        self.assertEqual(view.missing_capabilities(), ())

    def test_stripping_calendar_is_reported_not_swallowed(self) -> None:
        """缺能力时必须**如实报告**，而不是拿一个空字典硬跑下去。

        报告里"本次未提供历法细节"这句话的源头就是这里。
        """
        raw = copy.deepcopy(support.load_chart())
        raw.pop("calendar")
        view = chart_view_from_dict(raw)
        self.assertIn("calendar", view.missing_capabilities())

    def test_stripping_extras_does_not_break_parsing(self) -> None:
        """扩展维度（空亡/神煞）是可选能力，缺了不该让整盘解析失败。"""
        raw = copy.deepcopy(support.load_chart())
        raw.pop("extras")
        view = chart_view_from_dict(raw)
        self.assertTrue(view.eight_characters)
        self.assertFalse(view.extras)


class TestInvalidChart(unittest.TestCase):
    def test_empty_mapping_rejected_with_missing_list(self) -> None:
        with self.assertRaises(InvalidChartError) as ctx:
            chart_view_from_dict({})
        missing = ctx.exception.detail.get("missing")
        self.assertIsInstance(missing, list)
        # 报错要能直接告诉调用方缺了哪几项，否则对接方只能靠猜。
        self.assertIn("pillars", missing)
        self.assertIn("summary.eightCharacters", missing)

    def test_wrong_type_rejected(self) -> None:
        with self.assertRaises(InvalidChartError):
            chart_view_from_dict({"pillars": "not-a-mapping", "summary": {}})

    def test_partial_pillars_rejected(self) -> None:
        raw = copy.deepcopy(support.load_chart())
        raw["pillars"].pop("hour")
        with self.assertRaises(InvalidChartError):
            chart_view_from_dict(raw)

    def test_missing_gender_rejected(self) -> None:
        raw = copy.deepcopy(support.load_chart())
        raw["profile"].pop("gender")
        with self.assertRaises(InvalidChartError):
            chart_view_from_dict(raw)


class TestFingerprint(unittest.TestCase):
    def test_fingerprint_excludes_birth_time_and_place(self) -> None:
        """同一个人换用不同的钟表时间/出生地描述，只要四柱与起运不变，
        指纹就必须相同 —— 否则"同盘复用"这条缓存策略会失效。

        反过来也说明指纹**不能**包含出生时间：它要进日志与缓存键。
        """
        raw = support.load_chart()
        base = chart_view_from_dict(raw).fingerprint

        mutated = copy.deepcopy(raw)
        mutated["profile"]["localTime"] = "1991-01-01 00:00:00"
        mutated["profile"]["location"] = {"name": "别处", "longitude": 100.0, "latitude": 20.0}
        mutated["calendar"]["clockTime"] = "1991-01-01 00:00:00"
        self.assertEqual(chart_view_from_dict(mutated).fingerprint, base)

    def test_different_charts_differ(self) -> None:
        prints = {
            name: chart_view_from_dict(support.load_chart(name)).fingerprint
            for name in support.ALL_CHARTS
        }
        self.assertEqual(len(set(prints.values())), len(prints))

    def test_function_and_property_agree(self) -> None:
        view = chart_view_from_dict(support.load_chart())
        assert view.luck_start is not None
        self.assertEqual(
            view.fingerprint,
            chart_fingerprint(
                eight_characters=view.eight_characters,
                gender=view.gender,
                first_luck_gan_zhi=view.luck_cycles[0].gan_zhi,
                luck_start_year=str(view.luck_start.start_year),
            ),
        )

    def test_fingerprint_is_hex_digest(self) -> None:
        view = chart_view_from_dict(support.load_chart())
        self.assertEqual(len(view.fingerprint), 64)
        int(view.fingerprint, 16)  # 不是合法十六进制会抛 ValueError


if __name__ == "__main__":
    unittest.main()
