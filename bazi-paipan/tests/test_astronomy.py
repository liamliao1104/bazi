"""天文历法精度测试。

基准：Skyfield + JPL DE421 行星历表（见 `tests/refdata.py` 的说明）。
"""

from __future__ import annotations

import unittest
from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import pairwise

from bazi_paipan.domain.calendar.julian import (
    date_from_julian_day_number,
    datetime_from_julian_day,
    delta_t_seconds,
    julian_day_from_datetime,
    julian_day_number,
)
from bazi_paipan.infrastructure.solar.astronomy import (
    equation_of_time_minutes,
    jde_to_utc,
    sun_apparent_longitude,
    utc_to_jde,
)
from bazi_paipan.infrastructure.solar.provider import (
    MeeusSolarTermProvider,
    equation_of_time_hours,
    year_terms,
)

try:  # 作为包的一部分（python -m unittest tests.test_x）
    from .refdata import JPL_SOLAR_TERMS_2024, SOLAR_TERM_TOLERANCE_SECONDS
except ImportError:  # 直接 discover（python -m unittest discover -s tests）
    from refdata import JPL_SOLAR_TERMS_2024, SOLAR_TERM_TOLERANCE_SECONDS

BEIJING = timedelta(hours=8)


class TestJulianDay(unittest.TestCase):
    def test_j2000(self) -> None:
        """J2000.0 = 2000-01-01 12:00 TT = JD 2451545.0。"""
        self.assertEqual(julian_day_number(2000, 1, 1), 2451545)

    def test_known_days(self) -> None:
        self.assertEqual(julian_day_number(1990, 5, 20), 2448032)
        self.assertEqual(julian_day_number(2024, 2, 4), 2460345)
        self.assertEqual(julian_day_number(1984, 2, 2), 2445733)

    def test_roundtrip(self) -> None:
        for jdn in (2445733, 2448032, 2451545, 2460345):
            restored = date_from_julian_day_number(jdn)
            self.assertEqual(
                julian_day_number(restored.year, restored.month, restored.day), jdn
            )

    def test_datetime_roundtrip(self) -> None:
        moment = datetime(1990, 5, 20, 13, 30, 0)
        restored = datetime_from_julian_day(julian_day_from_datetime(moment))
        self.assertLess(abs((restored - moment).total_seconds()), 1.0)


class TestDeltaT(unittest.TestCase):
    """ΔT 采用 1890—2025 实测表 + Espenak & Meeus 多项式外推。"""

    def test_recent_values(self) -> None:
        # 实测表内取值（IERS / NASA）
        self.assertAlmostEqual(delta_t_seconds(2000), 63.83, delta=0.3)
        self.assertAlmostEqual(delta_t_seconds(2015), 69.30, delta=0.3)
        self.assertAlmostEqual(delta_t_seconds(2020), 69.36, delta=0.3)
        self.assertAlmostEqual(delta_t_seconds(2024), 69.20, delta=0.3)

    def test_continuity_across_table_boundary(self) -> None:
        """表末（2025）与多项式外推段（2026+）之间不得出现跳变。"""
        for year in (2024.0, 2025.0, 2026.0, 2030.0, 2050.0):
            self.assertLess(abs(delta_t_seconds(year + 0.5) - delta_t_seconds(year - 0.5)), 5.0,
                            msg=f"{year} 附近 ΔT 不连续")

    def test_monotonic_after_2025(self) -> None:
        """2025 年后按外推式应缓慢增长（单位：秒/年，量级合理）。"""
        values = [delta_t_seconds(y) for y in range(2026, 2051)]
        self.assertEqual(values, sorted(values))
        for previous, current in pairwise(values):
            self.assertLess(current - previous, 2.0)

    def test_physically_plausible_range(self) -> None:
        for year in range(1900, 2101, 10):
            value = delta_t_seconds(float(year))
            self.assertTrue(-20.0 < value < 300.0, msg=f"{year}: {value}")


class TestSunLongitude(unittest.TestCase):
    def test_full_circle(self) -> None:
        for day in range(0, 365, 7):
            jde = utc_to_jde(datetime(2024, 1, 1) + timedelta(days=day))
            lon = sun_apparent_longitude(jde)
            self.assertTrue(0.0 <= lon < 360.0)

    def test_vernal_equinox_longitude_near_zero(self) -> None:
        """春分时刻太阳视黄经应约为 0 度。"""
        jde = utc_to_jde(datetime(2024, 3, 20, 3, 6, 24))  # JPL 时刻
        lon = sun_apparent_longitude(jde)
        self.assertLess(min(lon, 360 - lon), 0.02)  # 角分级以内

    def test_summer_solstice_longitude_near_90(self) -> None:
        jde = utc_to_jde(datetime(2024, 6, 20, 20, 50, 59))  # 北京 04:50:59 -> UTC
        lon = sun_apparent_longitude(jde)
        self.assertLess(abs(lon - 90.0), 0.02)

    def test_daily_motion_is_about_one_degree(self) -> None:
        """太阳视黄经每天前进约 1 度（近日点略快、远日点略慢），跨 0 度需回绕处理。"""
        previous = None
        baseline = datetime(2024, 1, 1)
        for day in range(0, 366):
            jde = utc_to_jde(baseline + timedelta(days=day))
            lon = sun_apparent_longitude(jde)
            if previous is not None:
                step = (lon - previous) % 360.0
                self.assertTrue(0.9 <= step <= 1.1, msg=f"第 {day} 天步长 {step:.4f} 度")
            previous = lon

    def test_longitude_is_strictly_increasing(self) -> None:
        """去除回绕后，黄经必须严格单调递增。"""
        baseline = datetime(2024, 1, 1)
        previous = None
        for day in range(0, 400, 3):
            lon = sun_apparent_longitude(utc_to_jde(baseline + timedelta(days=day)))
            if previous is not None:
                self.assertGreater((lon - previous) % 360.0, 0.0)
            previous = lon


class TestEquationOfTime(unittest.TestCase):
    """均时差的两个极值与若干零点是与天文年历对表的经典考点。"""

    def _eot(self, year: int, month: int, day: int) -> float:
        return equation_of_time_minutes(utc_to_jde(datetime(year, month, day, 12)))

    def test_february_minimum(self) -> None:
        # 年历极值约 -14.2 分，出现在 2 月 11 日前后
        self.assertAlmostEqual(self._eot(2024, 2, 11), -14.2, delta=0.3)

    def test_november_maximum(self) -> None:
        # 年历极值约 +16.4 分，出现在 11 月 3 日前后
        self.assertAlmostEqual(self._eot(2024, 11, 3), 16.4, delta=0.3)

    def test_zero_crossings(self) -> None:
        """约 4/15、6/13、9/1、12/25 均时差过零。"""
        for month, day in ((4, 15), (6, 13), (9, 1), (12, 25)):
            self.assertLess(abs(self._eot(2024, month, day)), 1.2,
                            msg=f"2024-{month:02d}-{day:02d} 均时差应接近 0")

    def test_magnitude_bounded(self) -> None:
        for day in range(0, 365, 3):
            value = equation_of_time_minutes(
                utc_to_jde(datetime(2024, 1, 1) + timedelta(days=day))
            )
            self.assertLess(abs(value), 17.0)

    def test_hours_helper_matches_minutes(self) -> None:
        """`equation_of_time_hours` 必须与分钟版严格一致。

        回归锁定：该函数曾引用未导入的名字 `equation_of_time_minutes`
        （模块内实际别名为 `_eot_minutes`），调用必然抛 NameError，
        而它被列在 `__all__` 中对外暴露，属于「导出了却一调就崩」的缺陷。
        """
        for month, day in ((1, 1), (2, 11), (6, 21), (11, 3), (12, 31)):
            moment = datetime(2024, month, day, 12)
            minutes = equation_of_time_minutes(utc_to_jde(moment))
            hours = equation_of_time_hours(moment)
            self.assertAlmostEqual(hours * 60.0, minutes, places=9)
            self.assertLess(abs(hours), 0.3)  # 均时差不超过 ±17 分钟

    def test_provider_eot_matches_module_function(self) -> None:
        """`MeeusSolarTermProvider.equation_of_time_minutes` 与模块函数一致。"""
        moment = datetime(2024, 2, 11, 12)
        provider = MeeusSolarTermProvider()
        self.assertAlmostEqual(
            provider.equation_of_time_minutes(moment),
            equation_of_time_minutes(utc_to_jde(moment)),
            places=9,
        )


class TestSolarTermsAgainstJpl(unittest.TestCase):
    """2024 年二十四节气对比 JPL DE421 基准。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.terms = {event.name: event for event in year_terms(2024)}

    def test_all_24_terms_present(self) -> None:
        self.assertEqual(len(self.terms), 24)
        self.assertEqual(set(self.terms), set(JPL_SOLAR_TERMS_2024))

    def test_accuracy_within_tolerance(self) -> None:
        worst = 0.0
        worst_name = ""
        for name, (y, mo, d, h, mi, s) in JPL_SOLAR_TERMS_2024.items():
            reference = datetime(y, mo, d, h, mi, s)
            actual = self.terms[name].instant_utc + BEIJING
            diff = abs((actual - reference).total_seconds())
            if diff > worst:
                worst, worst_name = diff, name
            self.assertLessEqual(
                diff, SOLAR_TERM_TOLERANCE_SECONDS,
                msg=f"{name}: 本项目 {actual:%Y-%m-%d %H:%M:%S} vs JPL "
                    f"{reference:%Y-%m-%d %H:%M:%S}，偏差 {diff:.1f}s",
            )
        # 记录实测最差偏差，便于回归时发现精度退化
        self.assertLess(worst, 3.0, msg=f"最差偏差出现在 {worst_name}: {worst:.2f}s")

    def test_terms_are_chronological(self) -> None:
        instants = [event.instant_utc for event in year_terms(2024)]
        self.assertEqual(instants, sorted(instants))

    def test_terms_are_about_15_days_apart(self) -> None:
        instants = [event.instant_utc for event in year_terms(2024)]
        for earlier, later in pairwise(instants):
            gap = (later - earlier).days
            self.assertTrue(14 <= gap <= 16, msg=f"节气间隔异常: {gap} 天")

    def test_jie_flags(self) -> None:
        """十二「节」与十二「气」各占一半，且交替出现。"""
        events = year_terms(2024)
        jie = [e.name for e in events if e.is_jie]
        self.assertEqual(len(jie), 12)
        self.assertEqual(
            set(jie),
            {"小寒", "立春", "惊蛰", "清明", "立夏", "芒种",
             "小暑", "立秋", "白露", "寒露", "立冬", "大雪"},
        )

    def test_cached_terms_are_stable(self) -> None:
        first = year_terms(2024)
        second = year_terms(2024)
        self.assertEqual(
            [e.instant_utc for e in first], [e.instant_utc for e in second]
        )


class TestSolarTermProvider(unittest.TestCase):
    def test_provider_matches_module_function(self) -> None:
        provider = MeeusSolarTermProvider()
        from_provider = provider.terms_of_year(2024)
        self.assertEqual(
            [e.instant_utc for e in from_provider],
            [e.instant_utc for e in year_terms(2024)],
        )

    def test_term_instant_lookup(self) -> None:
        provider = MeeusSolarTermProvider()
        instant = provider.term_instant(2024, "立春")
        y, mo, d, h, mi, s = JPL_SOLAR_TERMS_2024["立春"]
        reference = datetime(y, mo, d, h, mi, s) - BEIJING
        self.assertLess(abs((instant - reference).total_seconds()),
                        SOLAR_TERM_TOLERANCE_SECONDS)

    def test_apparent_longitude_at_term(self) -> None:
        """节气瞬间的太阳视黄经应等于该节气的目标黄经。"""
        from bazi_paipan.domain.constants import SOLAR_TERM_LONGITUDE

        provider = MeeusSolarTermProvider()
        for name in ("立春", "春分", "夏至", "冬至"):
            instant = provider.term_instant(2024, name)
            lon = provider.apparent_longitude(instant)
            target = SOLAR_TERM_LONGITUDE[name]
            diff = abs((lon - target + 180.0) % 360.0 - 180.0)
            self.assertLess(diff, 0.01, msg=f"{name}: 偏差 {diff:.4f} 度")

    def test_utc_jde_roundtrip(self) -> None:
        moment = datetime(2024, 2, 4, 8, 27, 7)
        self.assertLess(abs((jde_to_utc(utc_to_jde(moment)) - moment).total_seconds()), 1e-3)


class TestCrossYearConsistency(unittest.TestCase):
    """跨年连续性：上一年的冬至之后应接下一年的小寒，不重不漏。"""

    def test_year_boundary(self) -> None:
        end_of_2023 = year_terms(2023)[-1]
        start_of_2024 = year_terms(2024)[0]
        self.assertEqual(end_of_2023.name, "冬至")
        self.assertEqual(start_of_2024.name, "小寒")
        self.assertGreater(start_of_2024.instant_utc, end_of_2023.instant_utc)

    def test_multiple_years_all_have_24(self) -> None:
        for year in (1900, 1950, 2000, 2024, 2050, 2100):
            events: Sequence = year_terms(year)
            self.assertEqual(len(events), 24, msg=f"{year} 年节气数量异常")


if __name__ == "__main__":
    unittest.main()
