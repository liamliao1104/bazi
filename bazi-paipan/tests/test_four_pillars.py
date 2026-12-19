"""四柱定盘测试。

覆盖四层：
    1. 基础换算（年/日干支序号、时辰地支）
    2. 遁法口诀（五虎遁月干、五鼠遁时干）—— 全表穷举
    3. 十神推演 —— 全表穷举
    4. 端到端排盘 —— 与手工推演结果比对（含真太阳时、夏令时、节气分界）
"""

from __future__ import annotations

import unittest
from datetime import datetime

from bazi_paipan.application.service import create_default_service
from bazi_paipan.domain.calculators.four_pillars import (
    day_ganzhi_index,
    hour_branch_of,
    hour_stem_of,
    month_stem_of,
    year_ganzhi_index,
)
from bazi_paipan.domain.constants import (
    EARTHLY_BRANCHES,
    HEAVENLY_STEMS,
    TEN_GODS,
)
from bazi_paipan.domain.models.gan_zhi import GanZhi, ten_god_index

try:
    from .refdata import KNOWN_CHARTS, TEN_GOD_REFERENCE, WU_HU_DUN, WU_SHU_DUN
except ImportError:
    from refdata import KNOWN_CHARTS, TEN_GOD_REFERENCE, WU_HU_DUN, WU_SHU_DUN


class TestYearGanzhi(unittest.TestCase):
    def test_epoch(self) -> None:
        """公元 4 年为甲子年。"""
        self.assertEqual(year_ganzhi_index(4), 0)
        self.assertEqual(GanZhi.from_index(year_ganzhi_index(4)).name, "甲子")

    def test_known_years(self) -> None:
        cases = {1984: "甲子", 1990: "庚午", 1999: "己卯", 2000: "庚辰",
                 2024: "甲辰", 2025: "乙巳", 2044: "甲子"}
        for year, expected in cases.items():
            self.assertEqual(GanZhi.from_index(year_ganzhi_index(year)).name, expected,
                             msg=str(year))

    def test_cycles_every_60_years(self) -> None:
        for year in range(1900, 2100, 7):
            self.assertEqual(year_ganzhi_index(year), year_ganzhi_index(year + 60))


class TestDayGanzhi(unittest.TestCase):
    def test_known_days(self) -> None:
        cases = {
            datetime(2000, 1, 1): "戊午",
            datetime(2024, 2, 4): "戊戌",
            datetime(1990, 5, 20): "乙酉",
        }
        for moment, expected in cases.items():
            index = day_ganzhi_index(moment)
            self.assertEqual(GanZhi.from_index(index).name, expected, msg=str(moment))

    def test_consecutive_days_advance_by_one(self) -> None:
        from datetime import timedelta

        start = datetime(2024, 1, 1)
        for offset in range(0, 70):
            expected = (day_ganzhi_index(start) + offset) % 60
            self.assertEqual(day_ganzhi_index(start + timedelta(days=offset)), expected)

    def test_time_of_day_does_not_matter(self) -> None:
        """日柱只由日期决定（晚子时的进位在别处处理）。"""
        base = day_ganzhi_index(datetime(2024, 2, 4, 0, 0))
        self.assertEqual(day_ganzhi_index(datetime(2024, 2, 4, 12, 0)), base)
        self.assertEqual(day_ganzhi_index(datetime(2024, 2, 4, 23, 59)), base)


class TestHourBranch(unittest.TestCase):
    def test_all_hours(self) -> None:
        # 子时跨 23:00—00:59
        expected = {
            23: "子", 0: "子", 1: "丑", 2: "丑", 3: "寅", 4: "寅",
            5: "卯", 6: "卯", 7: "辰", 8: "辰", 9: "巳", 10: "巳",
            11: "午", 12: "午", 13: "未", 14: "未", 15: "申", 16: "申",
            17: "酉", 18: "酉", 19: "戌", 20: "戌", 21: "亥", 22: "亥",
        }
        for hour, branch in expected.items():
            self.assertEqual(EARTHLY_BRANCHES[hour_branch_of(hour)], branch, msg=str(hour))

    def test_covers_twelve_branches(self) -> None:
        self.assertEqual({hour_branch_of(h) for h in range(24)}, set(range(12)))


class TestWuHuDun(unittest.TestCase):
    """五虎遁：年干 -> 月干。穷举 10 个年干，锁定寅月起点。"""

    def test_yin_month_starting_stem(self) -> None:
        for year_stem in range(10):
            name = HEAVENLY_STEMS[year_stem]
            self.assertEqual(
                HEAVENLY_STEMS[month_stem_of(year_stem, 2)], WU_HU_DUN[name],
                msg=f"{name} 年寅月",
            )

    def test_full_table(self) -> None:
        """穷举 10 年干 × 12 月支，逐月干顺行验证（含子、丑月回绕）。

        「甲己之年丙作首」意味着甲年寅月为丙寅，此后每月天干顺行一位，
        到子月时须正确回绕 —— 这里正是历史上出过 bug 的地方。
        """
        for year_stem in range(10):
            first = month_stem_of(year_stem, 2)  # 寅月天干
            for offset in range(12):
                branch = (2 + offset) % 12
                expected = (first + offset) % 10
                self.assertEqual(
                    month_stem_of(year_stem, branch), expected,
                    msg=f"{HEAVENLY_STEMS[year_stem]} 年 {EARTHLY_BRANCHES[branch]} 月",
                )

    def test_zi_and_chou_months_wrap_correctly(self) -> None:
        """甲年（寅月起丙寅）：子月应为丙子、丑月应为丁丑。"""
        self.assertEqual(
            HEAVENLY_STEMS[month_stem_of(0, 0)] + EARTHLY_BRANCHES[0], "丙子"
        )
        self.assertEqual(
            HEAVENLY_STEMS[month_stem_of(0, 1)] + EARTHLY_BRANCHES[1], "丁丑"
        )
        # 己年（甲己同源）也应一致
        self.assertEqual(
            HEAVENLY_STEMS[month_stem_of(5, 0)] + EARTHLY_BRANCHES[0], "丙子"
        )

    def test_pairs_share_starting_stem(self) -> None:
        for year_stem in (0, 5):
            self.assertEqual(month_stem_of(year_stem, 2), 2)  # 甲、己 -> 丙寅


class TestWuShuDun(unittest.TestCase):
    """五鼠遁：日干 -> 时干。"""

    def test_zi_hour_starting_stem(self) -> None:
        for day_stem in range(10):
            name = HEAVENLY_STEMS[day_stem]
            self.assertEqual(
                HEAVENLY_STEMS[hour_stem_of(day_stem, 0)], WU_SHU_DUN[name],
                msg=f"{name} 日子时",
            )

    def test_full_table(self) -> None:
        for day_stem in range(10):
            first = hour_stem_of(day_stem, 0)
            for branch in range(12):
                self.assertEqual(
                    hour_stem_of(day_stem, branch), (first + branch) % 10,
                    msg=f"{HEAVENLY_STEMS[day_stem]} 日 {EARTHLY_BRANCHES[branch]} 时",
                )

    def test_known_examples(self) -> None:
        # 甲日子时甲子；乙日子时丙子；戊日子时壬子
        self.assertEqual(hour_stem_of(0, 0), 0)
        self.assertEqual(hour_stem_of(1, 0), 2)
        self.assertEqual(hour_stem_of(4, 0), 8)


class TestTenGods(unittest.TestCase):
    """十神推演全表。"""

    def test_reference_table(self) -> None:
        for day_master_name, row in TEN_GOD_REFERENCE.items():
            day_master = HEAVENLY_STEMS.index(day_master_name)
            for target_name, expected in row.items():
                target = HEAVENLY_STEMS.index(target_name)
                actual = TEN_GODS[ten_god_index(day_master, target)]
                self.assertEqual(
                    actual, expected,
                    msg=f"日主 {day_master_name} 见 {target_name}",
                )

    def test_every_cell_populated(self) -> None:
        """10×10 矩阵中每一格都必须是合法十神。"""
        for day_master in range(10):
            for target in range(10):
                self.assertIn(TEN_GODS[ten_god_index(day_master, target)], TEN_GODS)

    def test_day_master_sees_itself_as_bijian(self) -> None:
        for stem in range(10):
            self.assertEqual(ten_god_index(stem, stem), 0)  # 比肩

    def test_same_element_opposite_polarity_is_jiecai(self) -> None:
        # 甲(0, 阳) 见 乙(1, 阴) -> 劫财(1)
        self.assertEqual(ten_god_index(0, 1), 1)
        # 乙(1) 见 甲(0) -> 劫财
        self.assertEqual(ten_god_index(1, 0), 1)

    def test_officer_and_seven_kill_pairing(self) -> None:
        """克我者为官杀：甲日见辛为正官、见庚为七杀。"""
        self.assertEqual(TEN_GODS[ten_god_index(0, 7)], "正官")   # 甲 见 辛
        self.assertEqual(TEN_GODS[ten_god_index(0, 6)], "七杀")   # 甲 见 庚
        self.assertEqual(TEN_GODS[ten_god_index(1, 6)], "正官")   # 乙 见 庚
        self.assertEqual(TEN_GODS[ten_god_index(1, 7)], "七杀")   # 乙 见 辛

    def test_wealth_pairing(self) -> None:
        """我克者为财：甲日见戊为偏财、见己为正财。"""
        self.assertEqual(TEN_GODS[ten_god_index(0, 4)], "偏财")
        self.assertEqual(TEN_GODS[ten_god_index(0, 5)], "正财")

    def test_resource_pairing(self) -> None:
        """生我者为印：甲日见壬为偏印、见癸为正印。"""
        self.assertEqual(TEN_GODS[ten_god_index(0, 8)], "偏印")
        self.assertEqual(TEN_GODS[ten_god_index(0, 9)], "正印")

    def test_output_pairing(self) -> None:
        """我生者为食伤：甲日见丙为食神、见丁为伤官。"""
        self.assertEqual(TEN_GODS[ten_god_index(0, 2)], "食神")
        self.assertEqual(TEN_GODS[ten_god_index(0, 3)], "伤官")

    def test_ten_gods_appear_exactly_once(self) -> None:
        """对任一固定的日主，十种十神恰好各出现一次。"""
        for day_master in range(10):
            seen = {TEN_GODS[ten_god_index(day_master, t)] for t in range(10)}
            self.assertEqual(seen, set(TEN_GODS), msg=HEAVENLY_STEMS[day_master])


class TestGanZhiValueObject(unittest.TestCase):
    def test_from_index_roundtrip(self) -> None:
        for index in range(60):
            ganzhi = GanZhi.from_index(index)
            self.assertEqual(ganzhi.name, ganzhi_name_of(index))
            self.assertEqual(ganzhi.sexagenary_index, index)

    def test_invalid_stem_branch_pair(self) -> None:
        """甲丑这类阴阳不配的干支不构成合法甲子，序号应为 None。"""
        invalid = GanZhi(stem=0, branch=1)  # 甲丑
        self.assertIsNone(invalid.sexagenary_index)

    def test_na_yin(self) -> None:
        self.assertEqual(GanZhi.from_names("甲", "子").na_yin, "海中金")
        self.assertEqual(GanZhi.from_names("乙", "酉").na_yin, "泉中水")
        self.assertEqual(GanZhi.from_names("庚", "申").na_yin, "石榴木")


def ganzhi_name_of(index: int) -> str:
    return HEAVENLY_STEMS[index % 10] + EARTHLY_BRANCHES[index % 12]


class TestEndToEndCharts(unittest.TestCase):
    """端到端排盘，与手工逐柱推演的结果比对。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.service = create_default_service()

    def test_known_charts(self) -> None:
        for case in KNOWN_CHARTS:
            with self.subTest(city=case["city"], birth=case["birthTime"]):
                result = self.service.cast_dict({
                    "birthTime": case["birthTime"],
                    "gender": case["gender"],
                    "city": case["city"],
                })
                self.assertEqual(
                    result["summary"]["eightCharacters"], case["eight_characters"]
                )

    def test_late_zi_advances_day_pillar(self) -> None:
        """晚子时（真太阳时 23:00—24:00）默认日柱进位。

        2000-05-20 23:30 北京 -> 真太阳时约 23:19（无夏令时干扰）。
        """
        common = {"birthTime": "2000-05-20 23:30", "gender": "男", "city": "北京",
                  "analyzers": ["kongWang"]}

        advanced = self.service.cast_dict({**common, "lateZiNextDay": True})
        kept = self.service.cast_dict({**common, "lateZiNextDay": False})

        self.assertTrue(advanced["calendar"]["isLateZi"])
        self.assertEqual(advanced["calendar"]["dayBasisDate"], "2000-05-21")
        self.assertEqual(advanced["pillars"]["day"]["ganZhi"], "己卯")
        self.assertEqual(advanced["pillars"]["hour"]["ganZhi"], "甲子")

        self.assertEqual(kept["calendar"]["dayBasisDate"], "2000-05-20")
        self.assertEqual(kept["pillars"]["day"]["ganZhi"], "戊寅")
        self.assertEqual(kept["pillars"]["hour"]["ganZhi"], "壬子")

    def test_late_zi_option_accepts_string_false(self) -> None:
        """HTTP query 传来的是字符串 'false'，必须被正确识别为假值。

        这是真实踩过的坑：非空字符串恒为真，导致选项失效且不易察觉。
        """
        base = {"birthTime": "2000-05-20 23:30", "gender": "男", "city": "北京"}
        from_string = self.service.cast_dict({**base, "lateZiNextDay": "false"})
        from_bool = self.service.cast_dict({**base, "lateZiNextDay": False})
        self.assertEqual(
            from_string["summary"]["eightCharacters"],
            from_bool["summary"]["eightCharacters"],
        )
        self.assertEqual(from_string["pillars"]["day"]["ganZhi"], "戊寅")

    def test_non_late_zi_hour_is_unaffected(self) -> None:
        """真太阳时落在亥时（22:34）时，晚子时选项不影响日柱。"""
        base = {"birthTime": "1990-05-20 23:30", "gender": "男", "city": "杭州"}
        a = self.service.cast_dict({**base, "lateZiNextDay": True})
        b = self.service.cast_dict({**base, "lateZiNextDay": False})
        self.assertFalse(a["calendar"]["isLateZi"])
        self.assertEqual(a["pillars"]["day"]["ganZhi"], b["pillars"]["day"]["ganZhi"])

    def test_true_solar_time_changes_hour_pillar(self) -> None:
        """乌鲁木齐与北京同一钟表时间，真太阳时差约 2 小时，时柱应不同。"""
        common = {"birthTime": "1990-05-20 14:30", "gender": "男"}
        beijing = self.service.cast_dict({**common, "city": "北京"})
        urumqi = self.service.cast_dict({**common, "city": "乌鲁木齐"})
        self.assertNotEqual(
            beijing["pillars"]["hour"]["ganZhi"], urumqi["pillars"]["hour"]["ganZhi"]
        )
        delta = (
            datetime.fromisoformat(urumqi["calendar"]["trueSolarTime"])
            - datetime.fromisoformat(beijing["calendar"]["trueSolarTime"])
        )
        # 乌鲁木齐经度 87.6，北京 116.4 -> 相差约 1.9 小时
        self.assertLess(abs(delta.total_seconds()), 2.2 * 3600)
        self.assertGreater(abs(delta.total_seconds()), 1.5 * 3600)

    def test_disabling_true_solar_time(self) -> None:
        """关闭真太阳时后，排盘应以标准时为准（真太阳时字段等于标准时）。"""
        result = self.service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州",
            "useTrueSolarTime": False,
        })
        self.assertEqual(
            result["calendar"]["trueSolarTime"], result["calendar"]["standardTime"]
        )

    def test_dst_applied_for_mainland_1986_1991(self) -> None:
        """中国大陆 1986—1991 年实行夏令时，标准时应比墙上时钟早 1 小时。"""
        result = self.service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州",
        })
        self.assertEqual(result["calendar"]["dstOffsetHours"], 1.0)
        self.assertEqual(result["calendar"]["standardTime"], "1990-05-20 13:30:00")

    def test_dst_can_be_disabled(self) -> None:
        result = self.service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州",
            "applyDst": False,
        })
        self.assertEqual(result["calendar"]["dstOffsetHours"], 0.0)

    def test_no_dst_outside_range(self) -> None:
        result = self.service.cast_dict({
            "birthTime": "2000-05-20 14:30", "gender": "女", "city": "杭州",
        })
        self.assertEqual(result["calendar"]["dstOffsetHours"], 0.0)

    def test_year_boundary_at_lichun(self) -> None:
        """立春前后一分钟，年柱应分属不同干支。

        2024 立春 ≈ 2024-02-04 16:27（北京时）。取 16:00 与 19:00 作对照，
        留足真太阳时（约 -28 分）带来的偏移余量。
        """
        before = self.service.cast_dict({
            "birthTime": "2024-02-04 16:00", "gender": "男", "city": "北京"})
        after = self.service.cast_dict({
            "birthTime": "2024-02-04 19:00", "gender": "男", "city": "北京"})
        self.assertEqual(before["pillars"]["year"]["ganZhi"], "癸卯")
        self.assertEqual(after["pillars"]["year"]["ganZhi"], "甲辰")
        self.assertEqual(before["calendar"]["solarYear"], 2023)
        self.assertEqual(after["calendar"]["solarYear"], 2024)

    def test_month_boundary_at_jie(self) -> None:
        """节气分界：立春前为丑月、立春后为寅月。"""
        before = self.service.cast_dict({
            "birthTime": "2024-02-04 16:00", "gender": "男", "city": "北京"})
        after = self.service.cast_dict({
            "birthTime": "2024-02-04 19:00", "gender": "男", "city": "北京"})
        self.assertEqual(before["pillars"]["month"]["branch"], "丑")
        self.assertEqual(after["pillars"]["month"]["branch"], "寅")

    def test_explicit_longitude_overrides_city(self) -> None:
        """显式经纬度优先于城市名。"""
        result = self.service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女",
            "longitude": 87.6168, "latitude": 43.8256, "timezoneOffset": 8,
        })
        self.assertAlmostEqual(result["profile"]["location"]["longitude"], 87.6168, places=3)

    def test_four_pillars_are_consistent_with_basis(self) -> None:
        """日主在日柱上应显示为「日主」，其余柱天干十神须与全表一致。"""
        result = self.service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州"})
        day_master = result["pillars"]["day"]["stem"]
        self.assertEqual(result["pillars"]["day"]["tenGod"], "日主")
        for role in ("year", "month", "hour"):
            stem = result["pillars"][role]["stem"]
            expected = TEN_GOD_REFERENCE[day_master][stem]
            self.assertEqual(result["pillars"][role]["tenGod"], expected, msg=role)

    def test_hidden_stem_ten_gods_match_table(self) -> None:
        result = self.service.cast_dict({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州"})
        day_master = result["pillars"]["day"]["stem"]
        for role in ("year", "month", "day", "hour"):
            for hidden in result["pillars"][role]["hiddenStems"]:
                expected = TEN_GOD_REFERENCE[day_master][hidden["stem"]]
                self.assertEqual(hidden["tenGod"], expected, msg=f"{role}/{hidden['stem']}")


if __name__ == "__main__":
    unittest.main()
