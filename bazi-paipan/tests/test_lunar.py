"""农历编排规则与农历日历测试。

分三层：

    TestLunarNames      名称与表述
    TestMonthTableRules 编排规则——用**人工核验过的真实朔日/中气**做桩数据，
                        完全不经过天文计算，因此规则本身的缺陷不会被
                        天文数据的"正确"掩盖
    TestMeeusCalendar   天文实现——由朔日与中气序列驱动出的完整农历

对照数据的来源标注在各自的用例上：凡是可被外部核验的事实
（如「中秋逢国庆」「2033 年闰十一月」）都尽量采用，避免自证自洽。
"""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from bazi_paipan.domain.calendar.lunar import (
    BEIJING_OFFSET_HOURS,
    HISTORICAL_BEIJING_OFFSET_HOURS,
    LunarDate,
    build_month_table,
    day_boundary_offset,
    lunar_day_name,
    lunar_day_of,
    lunar_month_name,
)
from bazi_paipan.domain.errors import InvalidBirthInputError, UnsupportedDateRangeError
from bazi_paipan.infrastructure.lunar.moon import nearest_k, new_moon_utc
from bazi_paipan.infrastructure.lunar.provider import MeeusLunarCalendar

# --------------------------------------------------------------------------- #
# 桩数据：2023—2024 岁的真实朔日与中气（人工核对，取自公历农历对照表）
# --------------------------------------------------------------------------- #

# 岁 2022：冬至 2022-12-22 → 冬至 2023-12-22，共 13 个月（闰二月）
NEW_MOONS_2023 = (
    date(2022, 11, 24),   # 十一月初一
    date(2022, 12, 23),   # 十二月初一
    date(2023, 1, 22),    # 正月初一（癸卯年春节）
    date(2023, 2, 20),    # 二月初一
    date(2023, 3, 22),    # 闰二月初一
    date(2023, 4, 20),    # 三月初一
    date(2023, 5, 19),    # 四月初一
    date(2023, 6, 18),    # 五月初一
    date(2023, 7, 18),    # 六月初一
    date(2023, 8, 16),    # 七月初一
    date(2023, 9, 15),    # 八月初一
    date(2023, 10, 15),   # 九月初一
    date(2023, 11, 13),   # 十月初一
    date(2023, 12, 13),   # 十一月初一（下一岁的起点）
    date(2024, 1, 11),    # 十二月初一（供计算末月天数）
)
MAJOR_TERMS_2023 = (
    date(2022, 12, 22),   # 冬至
    date(2023, 1, 20),    # 大寒
    date(2023, 2, 19),    # 雨水
    date(2023, 3, 21),    # 春分
    date(2023, 4, 20),    # 谷雨
    date(2023, 5, 21),    # 小满
    date(2023, 6, 21),    # 夏至
    date(2023, 7, 23),    # 大暑
    date(2023, 8, 23),    # 处暑
    date(2023, 9, 23),    # 秋分
    date(2023, 10, 24),   # 霜降
    date(2023, 11, 22),   # 小雪
    date(2023, 12, 22),   # 冬至
)

# 岁 2023：冬至 2023-12-22 → 冬至 2024-12-21，共 12 个月（平年）
NEW_MOONS_2024 = (
    date(2023, 11, 13),   # 十月初一（上一岁的末月）
    date(2023, 12, 13),   # 十一月初一
    date(2024, 1, 11),    # 十二月初一
    date(2024, 2, 10),    # 正月初一（甲辰年春节）
    date(2024, 3, 10),    # 二月初一
    date(2024, 4, 9),     # 三月初一
    date(2024, 5, 8),     # 四月初一
    date(2024, 6, 6),     # 五月初一
    date(2024, 7, 6),     # 六月初一
    date(2024, 8, 4),     # 七月初一
    date(2024, 9, 3),     # 八月初一
    date(2024, 10, 3),    # 九月初一
    date(2024, 11, 1),    # 十月初一
    date(2024, 12, 1),    # 十一月初一（下一岁的起点）
    date(2024, 12, 31),   # 供计算末月天数
)
MAJOR_TERMS_2024 = (
    date(2023, 12, 22),   # 冬至
    date(2024, 1, 20),    # 大寒
    date(2024, 2, 19),    # 雨水
    date(2024, 3, 20),    # 春分
    date(2024, 4, 19),    # 谷雨
    date(2024, 5, 20),    # 小满
    date(2024, 6, 21),    # 夏至
    date(2024, 7, 22),    # 大暑
    date(2024, 8, 22),    # 处暑
    date(2024, 9, 22),    # 秋分
    date(2024, 10, 23),   # 霜降
    date(2024, 11, 22),   # 小雪
    date(2024, 12, 21),   # 冬至
)


class TestLunarNames(unittest.TestCase):
    def test_month_names(self) -> None:
        self.assertEqual(lunar_month_name(1), "正月")
        self.assertEqual(lunar_month_name(4), "四月")
        self.assertEqual(lunar_month_name(11), "十一月")
        self.assertEqual(lunar_month_name(12), "十二月")
        self.assertEqual(lunar_month_name(4, is_leap=True), "闰四月")
        self.assertEqual(lunar_month_name(11, is_leap=True), "闰十一月")

    def test_month_name_out_of_range(self) -> None:
        for bad in (0, 13, -1):
            with self.assertRaises(ValueError):
                lunar_month_name(bad)

    def test_day_names(self) -> None:
        # 农历日名有固定格式，不是数字的中文读法
        expected = {
            1: "初一", 9: "初九", 10: "初十", 11: "十一", 15: "十五", 19: "十九",
            20: "二十", 21: "廿一", 26: "廿六", 29: "廿九", 30: "三十",
        }
        for day, name in expected.items():
            self.assertEqual(lunar_day_name(day), name, msg=str(day))

    def test_day_name_out_of_range(self) -> None:
        for bad in (0, 31):
            with self.assertRaises(ValueError):
                lunar_day_name(bad)

    def test_lunar_date_text(self) -> None:
        # 1990 年为庚午年（马），农历四月廿六
        lunar = LunarDate(1990, 4, 26)
        self.assertEqual(lunar.year_gan_zhi, "庚午")
        self.assertEqual(lunar.zodiac, "马")
        self.assertEqual(lunar.text, "农历庚午年四月廿六")
        self.assertEqual(str(lunar), "1990年四月廿六")

    def test_leap_month_keeps_ganzhi(self) -> None:
        self.assertEqual(LunarDate(2023, 2, 1, True).month_name, "闰二月")
        self.assertEqual(LunarDate(2023, 2, 1, True).year_gan_zhi, "癸卯")


class TestMonthTableRules(unittest.TestCase):
    """编排规则：定冬至月、无中气置闰、月序与年号归属。"""

    def test_flat_year_has_twelve_months(self) -> None:
        table = build_month_table(
            new_moons=NEW_MOONS_2024,
            major_terms=MAJOR_TERMS_2024,
            winter_solstices=[date(2023, 12, 22), date(2024, 12, 21)],
        )
        self.assertEqual(len(table.months), 12)
        self.assertEqual([m.name for m in table.months], [
            "十一月", "十二月", "正月", "二月", "三月", "四月",
            "五月", "六月", "七月", "八月", "九月", "十月",
        ])
        self.assertIsNone(table.leap_month_of(2024))

    def test_leap_year_places_leap_month_on_void_of_major_term(self) -> None:
        """2023 年闰二月：闰二月（3-22 至 4-19）内无中气，谷雨落在三月初一。"""
        table = build_month_table(
            new_moons=NEW_MOONS_2023,
            major_terms=MAJOR_TERMS_2023,
            winter_solstices=[date(2022, 12, 22), date(2023, 12, 22)],
        )
        self.assertEqual(len(table.months), 13)
        leap = table.leap_month_of(2023)
        self.assertIsNotNone(leap)
        assert leap is not None
        self.assertEqual(leap.name, "闰二月")
        self.assertEqual(leap.start, date(2023, 3, 22))
        self.assertEqual(leap.end, date(2023, 4, 19))

        # 闰月不占月序：其后的月仍按三月、四月……顺行
        names = [m.name for m in table.months]
        self.assertEqual(names[:6], ["十一月", "十二月", "正月", "二月", "闰二月", "三月"])

    def test_solar_year_marker_is_eleventh_month(self) -> None:
        """包含冬至的月必须是十一月。"""
        table = build_month_table(
            new_moons=NEW_MOONS_2023,
            major_terms=MAJOR_TERMS_2023,
            winter_solstices=[date(2022, 12, 22), date(2023, 12, 22)],
        )
        month = table.month_of(date(2022, 12, 22))
        self.assertIsNotNone(month)
        assert month is not None
        self.assertEqual(month.name, "十一月")
        self.assertEqual(month.start, date(2022, 11, 24))
        # 该岁之外（下一个十一月）不在此表覆盖范围内，符合预期
        self.assertIsNone(table.month_of(date(2023, 12, 22)))

    def test_lunar_year_assignment(self) -> None:
        """十一、十二月属上一农历年；正月起属本年。"""
        table = build_month_table(
            new_moons=NEW_MOONS_2023,
            major_terms=MAJOR_TERMS_2023,
            winter_solstices=[date(2022, 12, 22), date(2023, 12, 22)],
        )
        self.assertEqual(table.month_of(date(2023, 1, 21)).lunar_year, 2022)  # 腊月
        self.assertEqual(table.month_of(date(2023, 1, 22)).lunar_year, 2023)  # 正月初一
        self.assertEqual(table.month_of(date(2023, 11, 20)).lunar_year, 2023)  # 十月初八
        self.assertEqual(table.new_year(2023), date(2023, 1, 22))
        # 月表只覆盖给定的「岁」，岁外的日期不会被误判成某个农历日
        self.assertIsNone(table.month_of(date(2023, 12, 20)))

    def test_month_lengths_and_continuity(self) -> None:
        table = build_month_table(
            new_moons=NEW_MOONS_2024,
            major_terms=MAJOR_TERMS_2024,
            winter_solstices=[date(2023, 12, 22), date(2024, 12, 21)],
        )
        for prev, curr in zip(table.months, table.months[1:], strict=False):
            self.assertEqual(curr.start, prev.end + timedelta(days=1))
        self.assertTrue(all(m.days in (29, 30) for m in table.months))

    def test_rejects_non_ascending_input(self) -> None:
        with self.assertRaises(ValueError):
            build_month_table(
                new_moons=[date(2024, 1, 11), date(2024, 1, 11)],
                major_terms=MAJOR_TERMS_2024,
                winter_solstices=[date(2023, 12, 22), date(2024, 12, 21)],
            )

    def test_rejects_missing_new_moon_coverage(self) -> None:
        """朔日序列未覆盖冬至时应当报错，而不是静默算出错误结果。"""
        with self.assertRaises(ValueError):
            build_month_table(
                new_moons=[date(2024, 6, 6), date(2024, 7, 6)],
                major_terms=MAJOR_TERMS_2024,
                winter_solstices=[date(2023, 12, 22), date(2024, 12, 21)],
            )

    def test_rejects_insufficient_solstices(self) -> None:
        with self.assertRaises(ValueError):
            build_month_table(
                new_moons=NEW_MOONS_2024,
                major_terms=MAJOR_TERMS_2024,
                winter_solstices=[date(2024, 12, 21)],
            )

    def test_rejects_impossible_month_count(self) -> None:
        """一个岁不可能只有 10 个朔望月——数据错误必须显式暴露。"""
        with self.assertRaises(ValueError) as ctx:
            build_month_table(
                new_moons=NEW_MOONS_2024[:11],
                major_terms=MAJOR_TERMS_2024,
                winter_solstices=[date(2023, 12, 22), date(2024, 12, 21)],
            )
        self.assertIn("朔望月", str(ctx.exception))


class TestDayBoundary(unittest.TestCase):
    """农历日界：1929 年起用东经 120° 标准时，之前用北京地方时。"""

    def test_offset_switches_at_1929(self) -> None:
        before = datetime(1928, 12, 31, 15, 59)
        after = datetime(1929, 1, 1, 0, 0)
        self.assertEqual(
            day_boundary_offset(before).total_seconds(),
            HISTORICAL_BEIJING_OFFSET_HOURS * 3600,
        )
        self.assertEqual(
            day_boundary_offset(after).total_seconds(),
            BEIJING_OFFSET_HOURS * 3600,
        )

    def test_historical_offset_is_beijing_local_time(self) -> None:
        """东经 116°25′ 的地方时 = UTC+7:45:40。"""
        self.assertAlmostEqual(HISTORICAL_BEIJING_OFFSET_HOURS, 7 + 45 / 60 + 40 / 3600, places=9)

    def test_boundary_instant_lands_on_previous_day(self) -> None:
        """1914 年十一月十七日十六时零一分朔：按地方时是当日 23:46，按标准时已是次日 00:01。

        旧历书因此把十月初一定在 11 月 17 日，而不是 18 日。
        """
        instant = datetime(1914, 11, 17, 16, 1, 5)     # UTC
        self.assertEqual(lunar_day_of(instant), date(1914, 11, 17))
        self.assertEqual(
            (instant + timedelta(hours=BEIJING_OFFSET_HOURS)).date(),
            date(1914, 11, 18),
        )


class TestNewMoon(unittest.TestCase):
    """朔时刻：与独立天文实现（PyEphem）比对过的数值。"""

    def test_epoch_new_moon(self) -> None:
        """k = 0 对应 2000-01-06；Meeus 给出 18:14 TT，扣 ΔT 后约 18:13 UTC。"""
        moment = new_moon_utc(0)
        self.assertEqual(moment.date(), date(2000, 1, 6))
        self.assertAlmostEqual(
            moment.hour * 60 + moment.minute, 18 * 60 + 13, delta=3
        )

    def test_known_new_moon_2024(self) -> None:
        """2024 年首次朔为 2024-01-11（正月初一即由此定出）。"""
        k = nearest_k(datetime(2024, 1, 11, 12))
        moment = new_moon_utc(k)
        self.assertEqual(moment.date(), date(2024, 1, 11))

    def test_consecutive_new_moons_are_one_synodic_month_apart(self) -> None:
        k = nearest_k(datetime(2000, 1, 1))
        for step in range(24):
            gap = (new_moon_utc(k + step + 1) - new_moon_utc(k + step)).total_seconds()
            # 朔望月长度在 29.27—29.83 天之间波动
            self.assertGreater(gap, 29.2 * 86400)
            self.assertLess(gap, 29.9 * 86400)


class TestMeeusCalendar(unittest.TestCase):
    """天文实现：由朔与中气推出的完整农历。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.calendar = MeeusLunarCalendar()

    # ---------------------------------------------------------- 已知日期 --
    def test_spring_festivals(self) -> None:
        """各年春节（正月初一）—— 可公开查证的固定事实。"""
        expected = {
            1900: date(1900, 1, 31), 1912: date(1912, 2, 18), 1949: date(1949, 1, 29),
            1990: date(1990, 1, 27), 2000: date(2000, 2, 5), 2020: date(2020, 1, 25),
            2023: date(2023, 1, 22), 2024: date(2024, 2, 10), 2025: date(2025, 1, 29),
            2033: date(2033, 1, 31),
        }
        for year, day in expected.items():
            self.assertEqual(self.calendar.new_year_date(year), day, msg=str(year))

    def test_mid_autumn_festival_on_national_day(self) -> None:
        """中秋（八月十五）落在国庆当天的年份：1982、2001、2020、2031。"""
        for year in (1982, 2001, 2020, 2031):
            lunar = self.calendar.to_lunar(date(year, 10, 1))
            self.assertEqual((lunar.month, lunar.day), (8, 15), msg=str(year))
            self.assertFalse(lunar.is_leap_month)

    def test_dragon_boat_2013(self) -> None:
        """2013 年端午曾出现「6 月 12 日 / 13 日」两个版本，官方为 6 月 12 日。"""
        lunar = self.calendar.to_lunar(date(2013, 6, 12))
        self.assertEqual((lunar.month, lunar.day), (5, 5))

    def test_leap_months(self) -> None:
        """各闰月首日（公历）—— 闰月是农历最容易出错的地方。"""
        expected = {
            (2020, 4): date(2020, 5, 23), (2023, 2): date(2023, 3, 22),
            (2025, 6): date(2025, 7, 25), (2017, 6): date(2017, 7, 23),
            (2014, 9): date(2014, 10, 24), (2012, 4): date(2012, 5, 21),
            (2009, 5): date(2009, 6, 23), (2006, 7): date(2006, 8, 24),
            (2004, 2): date(2004, 3, 21), (1984, 10): date(1984, 11, 23),
            (2033, 11): date(2033, 12, 22),
        }
        for (year, month), start in expected.items():
            leap = self.calendar.leap_month_of(year)
            self.assertIsNotNone(leap, msg=f"{year} 应有闰月")
            assert leap is not None
            self.assertEqual((leap.month, leap.start), (month, start), msg=str(year))

    def test_years_without_leap_month(self) -> None:
        for year in (2021, 2022, 2024, 2026, 1999, 2000):
            self.assertIsNone(self.calendar.leap_month_of(year), msg=str(year))

    # ---------------------------------------------------------- 双向一致 --
    def test_round_trip_random_span(self) -> None:
        """公历 -> 农历 -> 公历 必须回到原日。"""
        day = date(1930, 1, 1)
        while day <= date(2099, 12, 31):
            lunar = self.calendar.to_lunar(day)
            self.assertEqual(self.calendar.to_solar(lunar), day, msg=str(day))
            day += __import__("datetime").timedelta(days=17)   # 不用 1 天，避免与月长同步

    def test_lunar_to_solar_matches_new_year(self) -> None:
        for year in (1900, 1950, 2000, 2024, 2050, 2099):
            start = self.calendar.new_year_date(year)
            restored = self.calendar.to_solar(LunarDate(year, 1, 1))
            self.assertEqual(restored, start, msg=str(year))

    # ------------------------------------------------------------ 不变式 --
    def test_invariants_across_full_range(self) -> None:
        """1900—2100 全区间不变式：月长、年长、月数、日界线。"""
        table = self.calendar.table_spanning(1900, 2100)
        self.assertTrue(all(m.days in (29, 30) for m in table.months))

        by_year: dict[int, list] = {}
        for month in table.months:
            by_year.setdefault(month.lunar_year, []).append(month)

        for year, months in by_year.items():
            if not 1901 <= year <= 2099:
                continue
            leap_count = sum(1 for m in months if m.is_leap)
            self.assertIn(len(months), (12, 13), msg=str(year))
            self.assertEqual(leap_count, len(months) - 12, msg=str(year))
            start = self.calendar.new_year_date(year)
            # 春节总在 1 月 21 日—2 月 21 日之间
            self.assertLessEqual((start - date(year, 1, 21)).days, 31, msg=str(year))
            self.assertGreaterEqual((start - date(year, 1, 21)).days, 0, msg=str(year))

    def test_month_count_is_twelve_or_thirteen(self) -> None:
        for year in range(1990, 2030):
            months = self.calendar.months_of(year)
            self.assertIn(len(months), (12, 13), msg=str(year))
            # 正月必须排在首位
            self.assertEqual(months[0].name, "正月", msg=str(year))

    # -------------------------------------------------------------- 异常 --
    def test_nonexistent_leap_month_rejected(self) -> None:
        with self.assertRaises(InvalidBirthInputError) as ctx:
            self.calendar.to_solar(LunarDate(2023, 3, 1, True))
        self.assertEqual(ctx.exception.detail["reason"], "MONTH_NOT_FOUND")

    def test_day_beyond_month_length_rejected(self) -> None:
        """2023 年正月只有 29 天，没有三十。"""
        with self.assertRaises(InvalidBirthInputError) as ctx:
            self.calendar.to_solar(LunarDate(2023, 1, 30))
        self.assertEqual(ctx.exception.detail["reason"], "DAY_OUT_OF_RANGE")
        self.assertEqual(ctx.exception.detail["daysOfMonth"], 29)

    def test_year_out_of_range_rejected(self) -> None:
        for bad in (1899, 2101):
            with self.assertRaises(UnsupportedDateRangeError):
                self.calendar.months_of(bad)

    def test_months_of_orders_from_first_month(self) -> None:
        """农历年自正月起排，冬月、腊月排在最后。"""
        names = [m.name for m in self.calendar.months_of(2024)]
        self.assertEqual(names[0], "正月")
        self.assertEqual(names[-1], "十二月")
        self.assertEqual(len(names), 12)


if __name__ == "__main__":
    unittest.main()
