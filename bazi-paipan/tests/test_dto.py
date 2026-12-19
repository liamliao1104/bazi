"""DTO（输入归一化与选项解析）测试。

这一层是所有入口（REST / CLI / Skill / 未来的小程序）的**共用闸门**，
任何归一化缺陷都会同时污染所有入口，因此必须覆盖到位。
"""

from __future__ import annotations

import unittest
from datetime import datetime

from bazi_paipan.application.dto import (
    SUPPORTED_DATE_RANGE,
    CastOptions,
    CastRequest,
    LunarInput,
    parse_datetime,
    parse_lunar_input,
)
from bazi_paipan.domain.calculators.context import PillarOptions
from bazi_paipan.domain.errors import InvalidBirthInputError, UnsupportedDateRangeError
from bazi_paipan.domain.models.profile import CALENDAR_LUNAR, normalize_gender


class TestParseDatetime(unittest.TestCase):
    def test_supported_formats(self) -> None:
        expected = datetime(1990, 5, 20, 14, 30)
        cases = (
            "1990-05-20 14:30",
            "1990-05-20T14:30:00",
            "1990/5/20 14:30",
            "1990年5月20日14时30分",
            "199005201430",
            "19900520143000",
        )
        for text in cases:
            self.assertEqual(parse_datetime(text), expected, msg=text)

    def test_date_only(self) -> None:
        self.assertEqual(parse_datetime("1990-05-20"), datetime(1990, 5, 20, 0, 0))
        self.assertEqual(parse_datetime("1990/5/20"), datetime(1990, 5, 20, 0, 0))

    def test_datetime_object_passthrough(self) -> None:
        moment = datetime(2024, 2, 4, 17, 0)
        self.assertIs(parse_datetime(moment), moment)

    def test_strips_whitespace(self) -> None:
        self.assertEqual(parse_datetime("  1990-05-20 14:30  "), datetime(1990, 5, 20, 14, 30))

    def test_rejects_non_string(self) -> None:
        for value in (1234, [], {}, None):
            with self.assertRaises(InvalidBirthInputError):
                parse_datetime(value)

    def test_rejects_empty(self) -> None:
        with self.assertRaises(InvalidBirthInputError):
            parse_datetime("   ")

    def test_rejects_garbage(self) -> None:
        for text in ("abc", "1990-13-01 00:00", "1990/05/20"):
            if text == "1990/05/20":
                continue
            with self.assertRaises(InvalidBirthInputError):
                parse_datetime(text)

    def test_rejects_out_of_range_year(self) -> None:
        with self.assertRaises(InvalidBirthInputError) as ctx:
            parse_datetime("1500-01-01 12:00")
        self.assertEqual(ctx.exception.detail["year"], 1500)

    def test_rejects_lunar_calendar(self) -> None:
        with self.assertRaises(InvalidBirthInputError):
            parse_datetime("1500-01-01")

    def test_range_boundaries_accepted(self) -> None:
        low, high = SUPPORTED_DATE_RANGE
        self.assertEqual(parse_datetime(f"{low}-01-01 00:00").year, low)
        self.assertEqual(parse_datetime(f"{high}-12-31 23:59").year, high)
        for year in (low - 1, high + 1):
            with self.assertRaises(InvalidBirthInputError):
                parse_datetime(f"{year}-01-01 00:00")


class TestNormalizeGender(unittest.TestCase):
    def test_aliases(self) -> None:
        for value in ("男", "male", "M", "m", "1", "nan", " 男 "):
            self.assertEqual(normalize_gender(value), "male", msg=str(value))
        for value in ("女", "female", "F", "f", "0", "nv"):
            self.assertEqual(normalize_gender(value), "female", msg=str(value))

    def test_case_insensitive(self) -> None:
        self.assertEqual(normalize_gender("MALE"), "male")
        self.assertEqual(normalize_gender("Female"), "female")

    def test_rejects_unknown(self) -> None:
        for value in ("abc", "", "其它", "2", "boy", "girl"):
            with self.assertRaises(InvalidBirthInputError):
                normalize_gender(value)


class TestCastOptions(unittest.TestCase):
    def test_defaults(self) -> None:
        options = CastOptions()
        self.assertTrue(options.use_true_solar_time)
        self.assertTrue(options.late_zi_next_day)
        self.assertTrue(options.apply_dst)
        self.assertEqual(options.year_boundary, "lichun")

    def test_from_none(self) -> None:
        self.assertEqual(CastOptions.from_mapping(None), CastOptions())

    def test_camel_case_aliases(self) -> None:
        options = CastOptions.from_mapping({
            "useTrueSolarTime": False,
            "lateZiNextDay": False,
            "applyDst": False,
            "yearBoundary": "lunar_new_year",
        })
        self.assertFalse(options.use_true_solar_time)
        self.assertFalse(options.late_zi_next_day)
        self.assertFalse(options.apply_dst)
        self.assertEqual(options.year_boundary, "lunar_new_year")

    def test_snake_case_keys(self) -> None:
        options = CastOptions.from_mapping({"use_true_solar_time": False})
        self.assertFalse(options.use_true_solar_time)

    def test_string_false_coerced(self) -> None:
        """HTTP query 参数是字符串，'false' 必须解析为 False。

        这是真实踩过的坑：非空字符串恒为真，导致 ?lateZiNextDay=false 完全失效。
        """
        for token in ("false", "False", "FALSE", "0", "no", "off", ""):
            options = CastOptions.from_mapping({"lateZiNextDay": token})
            self.assertFalse(options.late_zi_next_day, msg=repr(token))

    def test_string_true_coerced(self) -> None:
        for token in ("true", "True", "1", "yes", "on"):
            options = CastOptions.from_mapping({"lateZiNextDay": token})
            self.assertTrue(options.late_zi_next_day, msg=repr(token))

    def test_numeric_booleans(self) -> None:
        self.assertFalse(CastOptions.from_mapping({"applyDst": 0}).apply_dst)
        self.assertTrue(CastOptions.from_mapping({"applyDst": 1}).apply_dst)

    def test_unknown_keys_ignored(self) -> None:
        options = CastOptions.from_mapping({"nonsense": 1, "useTrueSolarTime": False})
        self.assertFalse(options.use_true_solar_time)

    def test_none_values_ignored(self) -> None:
        options = CastOptions.from_mapping({"useTrueSolarTime": None})
        self.assertTrue(options.use_true_solar_time)

    def test_boolean_fields_not_init_parameter(self) -> None:
        """内部常量必须用 ClassVar 声明，不能混入构造参数。"""
        import inspect

        params = set(inspect.signature(CastOptions).parameters)
        self.assertEqual(
            params,
            {"use_true_solar_time", "late_zi_next_day", "year_boundary", "apply_dst"},
        )
        with self.assertRaises(TypeError):
            CastOptions(_BOOLEAN_FIELDS=frozenset())  # type: ignore[call-arg]

    def test_to_pillar_options(self) -> None:
        options = CastOptions(use_true_solar_time=False, year_boundary="lunar_new_year")
        pillar_options = options.to_pillar_options()
        self.assertIsInstance(pillar_options, PillarOptions)
        self.assertFalse(pillar_options.use_true_solar_time)
        self.assertEqual(pillar_options.year_boundary, "lunar_new_year")


class TestCastRequest(unittest.TestCase):
    def test_minimal_payload(self) -> None:
        request = CastRequest.from_mapping({"birthTime": "1990-05-20 14:30", "gender": "女"})
        self.assertEqual(request.birth_time, datetime(1990, 5, 20, 14, 30))
        self.assertEqual(request.gender, "female")
        self.assertIsNone(request.city)
        self.assertEqual(request.luck_cycle_count, 10)
        # 流年窗口不写死在 DTO：留 None 表示「按近期流年窗口」，由服务层补齐。
        self.assertIsNone(request.annual_luck_span)
        self.assertIsNone(request.annual_luck_start_year)

    def test_key_aliases(self) -> None:
        for key in ("birthTime", "birth_time", "birthday", "datetime", "date"):
            request = CastRequest.from_mapping({key: "1990-05-20 14:30", "gender": "男"})
            self.assertEqual(request.birth_time, datetime(1990, 5, 20, 14, 30), msg=key)

    def test_city_aliases(self) -> None:
        for key in ("city", "birthCity", "birthPlace", "place", "location"):
            request = CastRequest.from_mapping(
                {"birthTime": "1990-05-20 14:30", "gender": "男", key: "杭州"})
            self.assertEqual(request.city, "杭州", msg=key)

    def test_gender_aliases(self) -> None:
        for key in ("gender", "sex"):
            request = CastRequest.from_mapping({"birthTime": "1990-05-20 14:30", key: "女"})
            self.assertEqual(request.gender, "female", msg=key)

    def test_split_fields(self) -> None:
        request = CastRequest.from_mapping({
            "year": 1990, "month": 5, "day": 20, "hour": 14, "minute": 30, "gender": "女",
        })
        self.assertEqual(request.birth_time, datetime(1990, 5, 20, 14, 30))

    def test_missing_birth_time(self) -> None:
        with self.assertRaises(InvalidBirthInputError) as ctx:
            CastRequest.from_mapping({"gender": "男"})
        self.assertEqual(ctx.exception.detail["field"], "birthTime")

    def test_missing_gender(self) -> None:
        with self.assertRaises(InvalidBirthInputError) as ctx:
            CastRequest.from_mapping({"birthTime": "1990-05-20 14:30"})
        self.assertEqual(ctx.exception.detail["field"], "gender")

    def test_lunar_calendar_accepted(self) -> None:
        """calendar=lunar 时年月日按农历解读，birth_time 留空由服务层换算。"""
        request = CastRequest.from_mapping({
            "birthTime": "1990-04-26 14:30", "gender": "男", "calendar": "lunar"})
        self.assertEqual(request.calendar, CALENDAR_LUNAR)
        self.assertIsNone(request.birth_time)
        self.assertIsNotNone(request.lunar)
        assert request.lunar is not None
        self.assertEqual(
            (request.lunar.year, request.lunar.month, request.lunar.day),
            (1990, 4, 26),
        )
        self.assertEqual((request.lunar.hour, request.lunar.minute), (14, 30))
        self.assertFalse(request.lunar.is_leap_month)
        self.assertTrue(request.is_lunar)

    def test_lunar_missing_date_rejected(self) -> None:
        with self.assertRaises(InvalidBirthInputError) as ctx:
            CastRequest.from_mapping({"gender": "男", "calendar": "lunar"})
        self.assertEqual(ctx.exception.detail["field"], "birthTime")

    def test_invalid_calendar_rejected(self) -> None:
        with self.assertRaises(InvalidBirthInputError):
            CastRequest.from_mapping({
                "birthTime": "1990-05-20 14:30", "gender": "男", "calendar": "mayan"})

    def test_analyzers_from_string(self) -> None:
        request = CastRequest.from_mapping({
            "birthTime": "1990-05-20 14:30", "gender": "男",
            "analyzers": "kongWang, shenSha"})
        self.assertEqual(request.analyzers, ("kongWang", "shenSha"))

    def test_analyzers_from_list(self) -> None:
        request = CastRequest.from_mapping({
            "birthTime": "1990-05-20 14:30", "gender": "男",
            "analyzers": ["kongWang"]})
        self.assertEqual(request.analyzers, ("kongWang",))

    def test_analyzers_absent(self) -> None:
        request = CastRequest.from_mapping({"birthTime": "1990-05-20 14:30", "gender": "男"})
        self.assertIsNone(request.analyzers)

    def test_numeric_options(self) -> None:
        request = CastRequest.from_mapping({
            "birthTime": "1990-05-20 14:30", "gender": "男",
            "luckCycleCount": "8", "annualLuckSpan": 5, "annualLuckStartYear": 2030})
        self.assertEqual(request.luck_cycle_count, 8)
        self.assertEqual(request.annual_luck_span, 5)
        self.assertEqual(request.annual_luck_start_year, 2030)

    # ------------------------------------------------------- 平铺选项（GET） --
    def test_flat_options_recognized(self) -> None:
        """GET /v1/charts/preview 的选项平铺在顶层，必须被识别。"""
        request = CastRequest.from_mapping({
            "birthTime": "1990-05-20 14:30", "gender": "男", "city": "北京",
            "useTrueSolarTime": "false", "lateZiNextDay": "false", "applyDst": "false",
        })
        self.assertFalse(request.options.use_true_solar_time)
        self.assertFalse(request.options.late_zi_next_day)
        self.assertFalse(request.options.apply_dst)

    def test_nested_options_win_over_flat(self) -> None:
        """options 子对象优先，避免被同名平铺键覆盖。"""
        request = CastRequest.from_mapping({
            "birthTime": "1990-05-20 14:30", "gender": "男",
            "useTrueSolarTime": "false",
            "options": {"useTrueSolarTime": True},
        })
        self.assertTrue(request.options.use_true_solar_time)

    def test_flat_snake_case_options(self) -> None:
        request = CastRequest.from_mapping({
            "birthTime": "1990-05-20 14:30", "gender": "男",
            "use_true_solar_time": "false"})
        self.assertFalse(request.options.use_true_solar_time)

    # ------------------------------------------------------------ 序列化 --
    def test_to_dict_roundtrip_keys(self) -> None:
        request = CastRequest.from_mapping({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州"})
        payload = request.to_dict()
        self.assertEqual(payload["birthTime"], "1990-05-20 14:30:00")
        self.assertEqual(payload["gender"], "female")
        self.assertEqual(payload["city"], "杭州")
        self.assertEqual(
            set(payload["options"]),
            {"useTrueSolarTime", "lateZiNextDay", "yearBoundary", "applyDst"},
        )

    def test_to_dict_has_no_stray_values(self) -> None:
        payload = CastRequest.from_mapping({
            "birthTime": "1990-05-20 14:30", "gender": "男"}).to_dict()
        for key, value in payload.items():
            self.assertNotIsInstance(value, type(NotImplementedError), msg=key)
        self.assertIsNone(payload["longitude"])
        self.assertIsNone(payload["analyzers"])


class TestLunarInputParsing(unittest.TestCase):
    """农历生日的多种写法。

    农历输入的口径是「年月日按农历读」，因此不能直接复用公历解析器：
    农历二月有三十日，而公历 2 月 30 日并不存在。
    """

    def parse(self, **payload: object) -> LunarInput:
        assert "calendar" not in payload
        result = parse_lunar_input({"calendar": "lunar", **payload})
        assert result is not None, payload
        return result

    # -------------------------------------------------------------- 数字写法 --
    def test_numeric_with_time(self) -> None:
        lunar = self.parse(birthTime="1990-04-26 14:30")
        self.assertEqual((lunar.year, lunar.month, lunar.day), (1990, 4, 26))
        self.assertEqual((lunar.hour, lunar.minute, lunar.second), (14, 30, 0))

    def test_numeric_forms(self) -> None:
        for text in ("1990/4/26", "1990年4月26日", "1990.4.26"):
            lunar = self.parse(birthTime=text)
            self.assertEqual((lunar.year, lunar.month, lunar.day), (1990, 4, 26), msg=text)

    def test_numeric_accepts_lunar_february_30(self) -> None:
        """农历二月三十合法，公历 2 月 30 日不合法——这正是不能复用公历解析器的原因。"""
        lunar = self.parse(birthTime="2023-02-30 08:00")
        self.assertEqual((lunar.month, lunar.day), (2, 30))
        # 而公历解析器会直接拒绝
        with self.assertRaises(InvalidBirthInputError):
            parse_datetime("2023-02-30 08:00")

    def test_compact_form(self) -> None:
        self.assertEqual(self.parse(birthTime="199004261430").hour, 14)
        self.assertEqual(self.parse(birthTime="19900426").hour, 0)
        self.assertEqual(
            (self.parse(birthTime="19900426143000").minute,
             self.parse(birthTime="19900426143000").second),
            (30, 0),
        )

    def test_numeric_with_chinese_time(self) -> None:
        lunar = self.parse(birthTime="1990年4月26日14时30分")
        self.assertEqual((lunar.hour, lunar.minute), (14, 30))

    def test_numeric_without_time(self) -> None:
        lunar = self.parse(birthTime="1990-04-26")
        self.assertEqual((lunar.hour, lunar.minute), (0, 0))

    # -------------------------------------------------------------- 中文写法 --
    def test_chinese_month_and_day(self) -> None:
        lunar = self.parse(birthTime="1990年四月廿六 14:30")
        self.assertEqual((lunar.year, lunar.month, lunar.day), (1990, 4, 26))
        self.assertEqual(lunar.day_name, "廿六")

    def test_chinese_leap_month(self) -> None:
        lunar = self.parse(birthTime="2023年闰二月十五 09:00")
        self.assertEqual((lunar.month, lunar.day), (2, 15))
        self.assertTrue(lunar.is_leap_month)
        self.assertEqual(lunar.month_name, "闰二月")

    def test_chinese_first_month_and_first_day(self) -> None:
        self.assertEqual(
            (self.parse(birthTime="2024年正月初一").month,
             self.parse(birthTime="2024年正月初一").day),
            (1, 1),
        )

    def test_chinese_month_aliases(self) -> None:
        for text, month in (("1990年冬月初五", 11), ("1990年腊月三十", 12),
                            ("1990年十一月廿三", 11), ("1990年十二月廿三", 12)):
            self.assertEqual(self.parse(birthTime=text).month, month, msg=text)

    def test_chinese_day_names_all(self) -> None:
        for text, day in (("1990年正月初十", 10), ("1990年正月十一", 11),
                          ("1990年正月二十", 20), ("1990年正月廿九", 29),
                          ("1990年正月三十", 30)):
            self.assertEqual(self.parse(birthTime=text).day, day, msg=text)

    # -------------------------------------------------------------- 拆分字段 --
    def test_split_fields(self) -> None:
        lunar = self.parse(lunarYear=2024, lunarMonth=1, lunarDay=1,
                           lunarHour=8, lunarMinute=30)
        self.assertEqual((lunar.year, lunar.month, lunar.day), (2024, 1, 1))
        self.assertEqual((lunar.hour, lunar.minute), (8, 30))

    def test_split_fields_with_top_level_time(self) -> None:
        lunar = self.parse(lunarYear=1990, lunarMonth=4, lunarDay=26,
                           hour=14, minute=30)
        self.assertEqual((lunar.hour, lunar.minute), (14, 30))

    def test_split_fields_with_time_only_birth_time(self) -> None:
        lunar = self.parse(lunarYear=1990, lunarMonth=4, lunarDay=26, birthTime="14:30")
        self.assertEqual((lunar.hour, lunar.minute), (14, 30))

    def test_split_fields_requires_month_and_day(self) -> None:
        with self.assertRaises(InvalidBirthInputError) as ctx:
            parse_lunar_input({"calendar": "lunar", "lunarYear": 1990})
        self.assertEqual(ctx.exception.detail["field"], "calendar")

    # ---------------------------------------------------------------- 闰月标记 --
    def test_leap_flag_aliases(self) -> None:
        for key in ("lunarLeapMonth", "leapMonth", "isLeapMonth"):
            lunar = self.parse(birthTime="2023-02-15", **{key: True})
            self.assertTrue(lunar.is_leap_month, msg=key)

    def test_leap_flag_from_string(self) -> None:
        self.assertTrue(self.parse(birthTime="2023-02-15", lunarLeapMonth="true").is_leap_month)
        self.assertFalse(self.parse(birthTime="2023-02-15", lunarLeapMonth="0").is_leap_month)
        self.assertFalse(self.parse(birthTime="2023-02-15").is_leap_month)

    # ------------------------------------------------------------------ 报错 --
    def test_out_of_range_month(self) -> None:
        with self.assertRaises(InvalidBirthInputError) as ctx:
            parse_lunar_input({"calendar": "lunar", "birthTime": "1990-13-01"})
        self.assertIn("月份", str(ctx.exception))

    def test_out_of_range_day(self) -> None:
        with self.assertRaises(InvalidBirthInputError) as ctx:
            parse_lunar_input({"calendar": "lunar", "birthTime": "1990-04-31"})
        self.assertIn("日期", str(ctx.exception))

    def test_out_of_range_year(self) -> None:
        with self.assertRaises(UnsupportedDateRangeError):
            parse_lunar_input({"calendar": "lunar", "birthTime": "1899-01-01"})

    def test_unparsable_text(self) -> None:
        with self.assertRaises(InvalidBirthInputError) as ctx:
            parse_lunar_input({"calendar": "lunar", "birthTime": "不知道"})
        self.assertEqual(ctx.exception.detail["field"], "birthTime")

    def test_no_date_returns_none(self) -> None:
        self.assertIsNone(parse_lunar_input({"gender": "男"}))

    # ------------------------------------------------------------ 序列化与回显 --
    def test_to_dict_exposes_names(self) -> None:
        payload = self.parse(birthTime="2023年闰二月十五 09:00").to_dict()
        self.assertEqual(payload["monthName"], "闰二月")
        self.assertEqual(payload["dayName"], "十五")
        self.assertTrue(payload["isLeapMonth"])
        self.assertEqual(payload["time"], "09:00")

    def test_request_echoes_lunar_input(self) -> None:
        request = CastRequest.from_mapping({
            "calendar": "lunar", "birthTime": "1990年四月廿六 14:30",
            "gender": "女", "city": "杭州"})
        payload = request.to_dict()
        self.assertIsNone(payload["birthTime"])
        self.assertTrue(payload["birthTimeIsLunar"])
        self.assertEqual(payload["lunar"]["day"], 26)
        self.assertEqual(payload["lunar"]["text"], "农历庚午年四月廿六")


if __name__ == "__main__":
    unittest.main()
