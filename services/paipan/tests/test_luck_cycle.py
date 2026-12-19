"""大运与流年测试。

两件事必须精确：
    1. **顺逆判定** —— 阳年男/阴年女顺行，阴年男/阳年女逆行
    2. **起运折算** —— 3 实际日 = 1 命理年；1 实际日 = 4 命理月（1 命理日 = 120 命理日）
"""

from __future__ import annotations

import unittest
from datetime import date
from itertools import pairwise

from bazi_paipan.application.service import create_default_service
from bazi_paipan.domain.calculators.luck_cycle import (
    DEFAULT_ANNUAL_LUCK_SPAN,
    RECENT_ANNUAL_LOOKAHEAD,
    RECENT_ANNUAL_LOOKBACK,
    RECENT_ANNUAL_SPAN,
    _diff_to_elapsed,
    compute_annual_lucks,
    luck_direction,
    recent_annual_window,
)
from bazi_paipan.domain.constants import HEAVENLY_STEMS, STEM_IS_YANG


class TestLuckDirection(unittest.TestCase):
    """顺逆判定：阳年男、阴年女顺行；阴年男、阳年女逆行。"""

    def test_full_table(self) -> None:
        for year_stem in range(10):
            yang = STEM_IS_YANG[year_stem]
            for is_male in (True, False):
                expected = "forward" if yang == is_male else "backward"
                self.assertEqual(
                    luck_direction(year_stem, is_male=is_male), expected,
                    msg=f"{HEAVENLY_STEMS[year_stem]} 年 {'男' if is_male else '女'}",
                )

    def test_known_cases(self) -> None:
        jia, yi, geng = 0, 1, 6
        self.assertTrue(STEM_IS_YANG[jia] and STEM_IS_YANG[geng])
        self.assertFalse(STEM_IS_YANG[yi])

        self.assertEqual(luck_direction(geng, is_male=True), "forward")   # 阳年男
        self.assertEqual(luck_direction(geng, is_male=False), "backward")  # 阳年女
        self.assertEqual(luck_direction(yi, is_male=True), "backward")     # 阴年男
        self.assertEqual(luck_direction(yi, is_male=False), "forward")     # 阴年女

    def test_pairs_mirror(self) -> None:
        """阴阳属性相同的年干必然同向（顺逆只取决于阴阳与性别）。"""
        for a in range(10):
            for b in range(10):
                if STEM_IS_YANG[a] != STEM_IS_YANG[b]:
                    continue
                for is_male in (True, False):
                    self.assertEqual(
                        luck_direction(a, is_male), luck_direction(b, is_male),
                        msg=f"{HEAVENLY_STEMS[a]} vs {HEAVENLY_STEMS[b]}",
                    )

    def test_parity_flips_direction(self) -> None:
        """阴阳相反的同年干，方向必定相反。"""
        for a in range(10):
            for b in range(10):
                if STEM_IS_YANG[a] == STEM_IS_YANG[b]:
                    continue
                for is_male in (True, False):
                    self.assertNotEqual(
                        luck_direction(a, is_male), luck_direction(b, is_male),
                        msg=f"{HEAVENLY_STEMS[a]} vs {HEAVENLY_STEMS[b]}",
                    )


class TestElapsedConversion(unittest.TestCase):
    """实际天数 -> 岁月日的折算法则（传统 3 日折 1 年）。"""

    def test_three_days_is_one_year(self) -> None:
        elapsed = _diff_to_elapsed(3.0)
        self.assertEqual((elapsed.years, elapsed.months, elapsed.days), (1, 0, 0))

    def test_one_day_is_four_months(self) -> None:
        # 1 实际日 = 120 命理日 = 4 命理月
        elapsed = _diff_to_elapsed(1.0)
        self.assertEqual((elapsed.years, elapsed.months, elapsed.days), (0, 4, 0))

    def test_half_day_is_two_months(self) -> None:
        elapsed = _diff_to_elapsed(0.5)
        self.assertEqual((elapsed.years, elapsed.months, elapsed.days), (0, 2, 0))

    def test_two_hours_is_ten_days(self) -> None:
        # 1 时辰 = 2 小时 = 10 命理日
        elapsed = _diff_to_elapsed(2.0 / 24.0)
        self.assertEqual((elapsed.years, elapsed.months, elapsed.days), (0, 0, 10))

    def test_six_days_is_two_years(self) -> None:
        self.assertEqual(_diff_to_elapsed(6.0).years, 2)

    def test_month_carry(self) -> None:
        """12 个月必须进位成 1 年。"""
        # 2.75 实际日 = 330 命理日 = 11 月 -> 不进位
        self.assertEqual(_diff_to_elapsed(2.75).years, 0)
        self.assertEqual(_diff_to_elapsed(2.75).months, 11)
        # 3.0 实际日已经是整一年
        self.assertEqual(_diff_to_elapsed(3.0).years, 1)

    def test_monotonic(self) -> None:
        """折算结果随实际时长单调不减。"""
        previous = -1.0
        for tenths in range(0, 200):
            total = _diff_to_elapsed(tenths / 10.0).total_ephemeris_days
            self.assertGreaterEqual(total, previous)
            previous = total

    def test_total_ephemeris_days(self) -> None:
        self.assertAlmostEqual(_diff_to_elapsed(1.0).total_ephemeris_days, 120.0)
        self.assertAlmostEqual(_diff_to_elapsed(3.0).total_ephemeris_days, 360.0)


class TestStartAndCycles(unittest.TestCase):
    """端到端：1990-05-20 14:30 杭州 女（庚午年，阳年女 -> 逆行）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.service = create_default_service()
        cls.result = cls.service.cast_dict({
            "birthTime": "1990-05-20 14:30",
            "gender": "女",
            "city": "杭州",
        })

    def test_direction_is_backward(self) -> None:
        start = self.result["luckStart"]
        self.assertEqual(start["direction"], "backward")
        self.assertEqual(start["directionLabel"], "逆行")

    def test_start_timing(self) -> None:
        start = self.result["luckStart"]
        # 逆行 -> 数至本节交节（立夏 1990-05-06）
        # 实际间隔约 14.45 天 -> 14.45 * 120 = 1734 命理日 = 4 年 9 月 24 天
        self.assertEqual(start["years"], 4)
        self.assertEqual(start["months"], 9)
        self.assertIn(start["days"], (24, 25))
        self.assertEqual(start["startYear"], 1995)

    def test_two_age_conventions(self) -> None:
        start = self.result["luckStart"]
        # 虚岁 = 出生即 1 岁；周岁 = 出生后经过的整年数
        self.assertEqual(start["startAge"], start["startAgeReal"] + 2)
        self.assertEqual(start["startAgeReal"], start["years"])

    def test_ten_cycles(self) -> None:
        cycles = self.result["luckCycles"]
        self.assertEqual(len(cycles), 10)

    def test_cycles_start_from_month_pillar(self) -> None:
        """逆行时第一步大运 = 月柱前一柱。

        月柱辛巳（序号 17）-> 逆行第一步为庚辰（序号 16）。
        """
        month = self.result["pillars"]["month"]["ganZhi"]
        self.assertEqual(month, "辛巳")
        self.assertEqual(self.result["luckCycles"][0]["ganZhi"], "庚辰")

    def test_cycles_advance_one_step_each(self) -> None:
        from bazi_paipan.domain.models.gan_zhi import GanZhi

        cycles = self.result["luckCycles"]
        for earlier, later in pairwise(cycles):
            a = GanZhi.from_text(earlier["ganZhi"]).sexagenary_index
            b = GanZhi.from_text(later["ganZhi"]).sexagenary_index
            self.assertEqual(b, (a - 1) % 60, msg=f"{earlier['ganZhi']} -> {later['ganZhi']}")

    def test_cycles_span_ten_years_each(self) -> None:
        for cycle in self.result["luckCycles"]:
            self.assertEqual(cycle["endAge"] - cycle["startAge"], 9)
            self.assertEqual(cycle["endYear"] - cycle["startYear"], 9)

    def test_cycles_are_contiguous(self) -> None:
        cycles = self.result["luckCycles"]
        for earlier, later in pairwise(cycles):
            self.assertEqual(later["startAge"], earlier["endAge"] + 1)
            self.assertEqual(later["startYear"], earlier["endYear"] + 1)

    def test_forward_direction_case(self) -> None:
        """1990 庚午年男 -> 阳年男顺行；第一步大运 = 月柱后一柱（辛巳 -> 壬午）。"""
        result = self.service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "男", "city": "杭州"})
        self.assertEqual(result["luckStart"]["direction"], "forward")
        self.assertEqual(result["pillars"]["month"]["ganZhi"], "辛巳")
        self.assertEqual(result["luckCycles"][0]["ganZhi"], "壬午")

    def test_luck_cycle_count_respected(self) -> None:
        result = self.service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州",
            "luckCycleCount": 3,
        })
        self.assertEqual(len(result["luckCycles"]), 3)


class TestAnnualLuck(unittest.TestCase):
    def test_default_span(self) -> None:
        lucks = compute_annual_lucks(solar_year=2024, day_master=0)
        self.assertEqual(len(lucks), DEFAULT_ANNUAL_LUCK_SPAN)
        self.assertEqual([a.year for a in lucks], list(range(2024, 2024 + DEFAULT_ANNUAL_LUCK_SPAN)))

    def test_ganzhi_sequence(self) -> None:
        lucks = compute_annual_lucks(solar_year=2024, day_master=0, span=5)
        self.assertEqual([a.name for a in lucks], ["甲辰", "乙巳", "丙午", "丁未", "戊申"])

    def test_virtual_age(self) -> None:
        lucks = compute_annual_lucks(solar_year=2024, day_master=0, span=3)
        self.assertEqual([a.age for a in lucks], [1, 2, 3])

    def test_explicit_start_year(self) -> None:
        lucks = compute_annual_lucks(solar_year=2024, day_master=0, span=3, start_year=2030)
        self.assertEqual([a.year for a in lucks], [2030, 2031, 2032])
        # 虚岁仍以出生干支年为基准
        self.assertEqual([a.age for a in lucks], [7, 8, 9])

    def test_annual_luck_ten_god(self) -> None:
        """流年柱也带十神，口径与四柱一致。"""
        lucks = compute_annual_lucks(solar_year=2024, day_master=0, span=1)
        self.assertEqual(lucks[0].pillar.ten_god, "比肩")  # 甲日见甲辰


class TestRecentAnnualWindow(unittest.TestCase):
    """近期流年窗口 —— 全项目唯一的窗口定义。

    这组用例存在的意义：窗口常量原先在 Web / 小程序 / 解读后端各写一份，
    漏改一处就会「流年章节静默变空、接口仍返回 200」。现在只有本服务定义，
    因此把「默认窗口 = 当前年前后」钉死在测试里。
    """

    def test_pure_window_is_anchored_on_current_year(self) -> None:
        self.assertEqual(recent_annual_window(2026), (2025, 2030))
        self.assertEqual(RECENT_ANNUAL_LOOKBACK, 1)
        self.assertEqual(RECENT_ANNUAL_LOOKAHEAD, 4)
        self.assertEqual(RECENT_ANNUAL_SPAN, 6)
        self.assertEqual(recent_annual_window(2026)[1] - recent_annual_window(2026)[0] + 1,
                         RECENT_ANNUAL_SPAN)

    def test_service_defaults_to_recent_window(self) -> None:
        """不传窗口时，排盘结果覆盖当前年前后几年，而不是自出生年起 10 个。"""
        service = create_default_service(today=lambda: date(2026, 10, 13))
        result = service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州"})
        years = [a["year"] for a in result["annualLucks"]]
        self.assertEqual(years, [2025, 2026, 2027, 2028, 2029, 2030])
        # 回显的是生效后的窗口，不是原始的空值
        self.assertEqual(result["input"]["annualLuckStartYear"], 2025)
        self.assertEqual(result["input"]["annualLuckSpan"], RECENT_ANNUAL_SPAN)

    def test_explicit_window_wins_over_default(self) -> None:
        service = create_default_service(today=lambda: date(2026, 10, 13))
        result = service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州",
            "annualLuckStartYear": 1990, "annualLuckSpan": 3,
        })
        self.assertEqual([a["year"] for a in result["annualLucks"]], [1990, 1991, 1992])

    def test_partial_window_fills_only_the_missing_half(self) -> None:
        service = create_default_service(today=lambda: date(2026, 10, 13))
        result = service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州",
            "annualLuckStartYear": 2000,
        })
        years = [a["year"] for a in result["annualLucks"]]
        self.assertEqual(years, list(range(2000, 2000 + RECENT_ANNUAL_SPAN)))


if __name__ == "__main__":
    unittest.main()
