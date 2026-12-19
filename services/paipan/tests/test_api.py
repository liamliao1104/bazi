"""接口层测试。

分三层：
    1. `Router` 内核 —— 纯函数，直接调用，快且确定
    2. `stdlib_server` —— 真实 socket 端到端
    3. `fastapi_app` —— 可选依赖，未安装时跳过

三层共用同一份用例断言，这正是「框架无关路由内核」的设计目的。
"""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from datetime import date
from http.server import ThreadingHTTPServer
from typing import Any

from bazi_paipan import __version__
from bazi_paipan.domain.calculators.luck_cycle import (
    RECENT_ANNUAL_LOOKAHEAD,
    RECENT_ANNUAL_LOOKBACK,
    RECENT_ANNUAL_SPAN,
)
from bazi_paipan.interfaces.api.router import Response, build_router
from bazi_paipan.interfaces.api.stdlib_server import create_server

SAMPLE_PAYLOAD = {
    "birthTime": "1990-05-20 14:30",
    "gender": "女",
    "city": "杭州",
}


class TestRouterKernel(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.router = build_router()

    def handle(
        self,
        method: str,
        path: str,
        query: Mapping[str, Any] | None = None,
        body: Mapping[str, Any] | None = None,
    ) -> Response:
        return self.router.handle(method, path, query or {}, body or {})

    # ---------------------------------------------------------------- 元信息 --
    def test_index(self) -> None:
        response = self.handle("GET", "/")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body["name"], "bazi-paipan")
        self.assertIn("endpoints", response.body)

    def test_health(self) -> None:
        response = self.handle("GET", "/health")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body, {"status": "ok", "version": __version__})

    def test_meta(self) -> None:
        response = self.handle("GET", "/v1/meta")
        self.assertEqual(response.status, 200)
        for key in ("supportedDateRange", "gender", "birthTimeFormats", "options", "analyzers"):
            self.assertIn(key, response.body)

    def test_analyzers(self) -> None:
        response = self.handle("GET", "/v1/analyzers")
        self.assertEqual(response.status, 200)
        keys = {item["key"] for item in response.body["items"]}
        self.assertIn("kongWang", keys)
        self.assertIn("shenSha", keys)

    # ------------------------------------------------------------------ 城市 --
    def test_cities(self) -> None:
        response = self.handle("GET", "/v1/cities", {"q": ["杭"]})
        self.assertEqual(response.status, 200)
        self.assertEqual([c["name"] for c in response.body["items"]], ["杭州"])

    def test_cities_accepts_singular_values(self) -> None:
        """query 值可能是单个字符串（FastAPI）或列表（stdlib parse_qs），都要支持。"""
        for value in ("杭", ["杭"]):
            response = self.handle("GET", "/v1/cities", {"q": value})
            self.assertEqual(response.status, 200, msg=repr(value))
            self.assertIn("杭州", [c["name"] for c in response.body["items"]])

    def test_cities_empty_keyword(self) -> None:
        response = self.handle("GET", "/v1/cities", {})
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body["items"], [])

    # ------------------------------------------------------------------ 节气 --
    def test_solar_terms(self) -> None:
        response = self.handle("GET", "/v1/solar-terms", {"year": ["2024"]})
        self.assertEqual(response.status, 200)
        self.assertEqual(len(response.body["items"]), 24)
        first = response.body["items"][0]
        self.assertEqual(first["name"], "小寒")
        self.assertTrue(first["isJie"])

    def test_solar_terms_defaults_to_2024(self) -> None:
        response = self.handle("GET", "/v1/solar-terms", {})
        self.assertEqual(response.body["year"], 2024)

    def test_solar_terms_timezone_offset(self) -> None:
        utc = self.handle("GET", "/v1/solar-terms", {"year": ["2024"], "tz": ["0"]})
        local = self.handle("GET", "/v1/solar-terms", {"year": ["2024"], "tz": ["8"]})
        self.assertEqual(utc.body["items"][0]["timeUtc"], local.body["items"][0]["timeUtc"])
        self.assertNotEqual(utc.body["items"][0]["timeLocal"], local.body["items"][0]["timeLocal"])

    def test_solar_terms_invalid_year(self) -> None:
        response = self.handle("GET", "/v1/solar-terms", {"year": ["abc"]})
        self.assertEqual(response.status, 400)
        self.assertEqual(response.body["error"]["code"], "INVALID_BIRTH_INPUT")

    # ------------------------------------------------------------------ 农历 --
    def test_lunar_months(self) -> None:
        """某农历年的月份表：月数、月长、闰月、公历区间。"""
        response = self.handle("GET", "/v1/lunar/months", {"year": ["2023"]})
        self.assertEqual(response.status, 200)
        body = response.body
        self.assertEqual(body["year"], 2023)
        self.assertEqual(body["yearGanZhi"], "癸卯")
        self.assertEqual(body["zodiac"], "兔")
        self.assertEqual(body["leapMonth"], 2)
        self.assertEqual(body["newYearDate"], "2023-01-22")
        self.assertEqual(len(body["months"]), 13)
        self.assertEqual(body["months"][0]["name"], "正月")
        leap = next(m for m in body["months"] if m["isLeap"])
        self.assertEqual((leap["name"], leap["startDate"]), ("闰二月", "2023-03-22"))
        self.assertTrue(all(m["days"] in (29, 30) for m in body["months"]))

    def test_lunar_months_without_leap_month(self) -> None:
        body = self.handle("GET", "/v1/lunar/months", {"year": ["2024"]}).body
        self.assertIsNone(body["leapMonth"])
        self.assertEqual(len(body["months"]), 12)

    def test_lunar_months_requires_year(self) -> None:
        response = self.handle("GET", "/v1/lunar/months")
        self.assertEqual(response.status, 400)

    def test_lunar_months_rejects_out_of_range(self) -> None:
        response = self.handle("GET", "/v1/lunar/months", {"year": ["1899"]})
        self.assertEqual(response.status, 400)
        self.assertEqual(response.body["error"]["code"], "UNSUPPORTED_DATE_RANGE")

    def test_lunar_convert_to_solar(self) -> None:
        body = self.handle("GET", "/v1/lunar/convert", {
            "year": ["2024"], "month": ["1"], "day": ["1"]}).body
        self.assertEqual(body["solarDate"], "2024-02-10")
        self.assertEqual(body["lunar"]["text"], "农历甲辰年正月初一")

    def test_lunar_convert_to_solar_with_leap(self) -> None:
        body = self.handle("GET", "/v1/lunar/convert", {
            "year": ["2023"], "month": ["2"], "day": ["1"], "leap": ["true"]}).body
        self.assertEqual(body["solarDate"], "2023-03-22")

    def test_lunar_convert_from_solar(self) -> None:
        body = self.handle("GET", "/v1/lunar/convert", {"solarDate": ["2020-10-01"]}).body
        self.assertEqual(body["lunar"]["month"], 8)
        self.assertEqual(body["lunar"]["day"], 15)

    def test_lunar_convert_rejects_bad_solar_date(self) -> None:
        response = self.handle("GET", "/v1/lunar/convert", {"solarDate": ["2020/10/01"]})
        self.assertEqual(response.status, 400)

    def test_lunar_convert_requires_arguments(self) -> None:
        self.assertEqual(self.handle("GET", "/v1/lunar/convert").status, 400)

    def test_lunar_convert_nonexistent_leap_month(self) -> None:
        response = self.handle("GET", "/v1/lunar/convert", {
            "year": ["2023"], "month": ["3"], "day": ["1"], "leap": ["true"]})
        self.assertEqual(response.status, 400)
        self.assertEqual(response.body["error"]["code"], "INVALID_BIRTH_INPUT")

    # ------------------------------------------------------------------ 排盘 --
    def test_cast_post(self) -> None:
        response = self.handle("POST", "/v1/charts", body=SAMPLE_PAYLOAD)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body["summary"]["eightCharacters"], "庚午 辛巳 乙酉 癸未")

    def test_cast_with_lunar_input_matches_solar(self) -> None:
        """农历输入 1990 年四月廿六应等价于公历 1990-05-20。"""
        solar = self.handle("POST", "/v1/charts", body=SAMPLE_PAYLOAD).body
        lunar = self.handle("POST", "/v1/charts", body={
            "calendar": "lunar",
            "birthTime": "1990年四月廿六 14:30",
            "gender": "女",
            "city": "杭州",
        }).body
        self.assertEqual(
            lunar["summary"]["eightCharacters"], solar["summary"]["eightCharacters"]
        )
        self.assertEqual(lunar["profile"]["localTime"], "1990-05-20 14:30:00")
        self.assertEqual(lunar["profile"]["lunar"]["day"], 26)
        self.assertTrue(lunar["input"]["birthTimeIsLunar"])

    def test_cast_echoes_lunar_for_solar_input(self) -> None:
        """公历输入也要回带农历日期，便于用户核对。"""
        body = self.handle("POST", "/v1/charts", body=SAMPLE_PAYLOAD).body
        self.assertEqual(body["profile"]["lunar"]["month"], 4)
        self.assertEqual(body["profile"]["lunar"]["text"], "农历庚午年四月廿六")
        self.assertFalse(body["input"]["birthTimeIsLunar"])

    def test_cast_lunar_leap_month(self) -> None:
        body = self.handle("POST", "/v1/charts", body={
            "calendar": "lunar", "birthTime": "2023-02-15", "lunarLeapMonth": True,
            "gender": "男", "city": "北京"}).body
        self.assertEqual(body["profile"]["localTime"][:10], "2023-04-05")
        self.assertTrue(body["profile"]["lunar"]["isLeapMonth"])

    def test_cast_lunar_invalid_date(self) -> None:
        response = self.handle("POST", "/v1/charts", body={
            "calendar": "lunar", "birthTime": "2023-02-30", "lunarLeapMonth": False,
            "gender": "男", "city": "北京"})
        # 2023 年二月有三十日 -> 合法；换成正月三十（只有 29 天）才应报错
        self.assertEqual(response.status, 200)
        response = self.handle("POST", "/v1/charts", body={
            "calendar": "lunar", "birthTime": "2023-01-30",
            "gender": "男", "city": "北京"})
        self.assertEqual(response.status, 400)
        self.assertIn("29 天", response.body["error"]["message"])

    def test_cast_get_preview(self) -> None:
        response = self.handle("GET", "/v1/charts/preview", {
            "birthTime": ["1990-05-20 14:30"],
            "gender": ["女"],
            "city": ["杭州"],
        })
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body["summary"]["eightCharacters"], "庚午 辛巳 乙酉 癸未")

    def test_cast_response_shape(self) -> None:
        body = self.handle("POST", "/v1/charts", body=SAMPLE_PAYLOAD).body
        for key in ("profile", "calendar", "pillars", "summary",
                    "luckStart", "luckCycles", "annualLucks", "extras",
                    "input", "availableAnalyzers"):
            self.assertIn(key, body)
        self.assertEqual(set(body["pillars"]), {"year", "month", "day", "hour"})

    def test_cast_is_json_serializable(self) -> None:
        body = self.handle("POST", "/v1/charts", body=SAMPLE_PAYLOAD).body
        # default=str 兜住 datetime 之类的非原生类型
        text = json.dumps(body, ensure_ascii=False, default=str)
        self.assertIn("庚午", text)

    # -------------------------------------------------------------- 流年窗口 --
    def test_meta_exposes_annual_window(self) -> None:
        """窗口只在本服务定义一次，因此对外公布，调用方不必自己维护常量。"""
        body = self.handle("GET", "/v1/meta").body
        window = body["annualWindow"]
        self.assertEqual(window["anchor"], "current-year")
        self.assertEqual(window["lookback"], RECENT_ANNUAL_LOOKBACK)
        self.assertEqual(window["lookahead"], RECENT_ANNUAL_LOOKAHEAD)
        self.assertEqual(window["span"], RECENT_ANNUAL_SPAN)

    def test_annual_lucks_default_to_recent_window(self) -> None:
        """不传窗口时默认排「当前年前后」，而不是自出生年起 10 个。"""
        body = self.handle("POST", "/v1/charts", body=SAMPLE_PAYLOAD).body
        now_year = date.today().year
        self.assertEqual(
            [a["year"] for a in body["annualLucks"]],
            list(range(now_year - RECENT_ANNUAL_LOOKBACK,
                       now_year + RECENT_ANNUAL_LOOKAHEAD + 1)),
        )
        # input 回显生效后的窗口
        self.assertEqual(body["input"]["annualLuckStartYear"], now_year - RECENT_ANNUAL_LOOKBACK)
        self.assertEqual(body["input"]["annualLuckSpan"], RECENT_ANNUAL_SPAN)

    def test_annual_lucks_honour_explicit_window(self) -> None:
        body = self.handle("POST", "/v1/charts", body={
            **SAMPLE_PAYLOAD, "annualLuckStartYear": 1990, "annualLuckSpan": 3}).body
        self.assertEqual([a["year"] for a in body["annualLucks"]], [1990, 1991, 1992])

    def test_cast_get_preview_defaults_to_recent_window(self) -> None:
        """GET 便捷版与 POST 走同一条服务路径，窗口口径一致。"""
        body = self.handle("GET", "/v1/charts/preview", {
            "birthTime": ["1990-05-20 14:30"],
            "gender": ["女"],
            "city": ["杭州"],
        }).body
        self.assertEqual(len(body["annualLucks"]), RECENT_ANNUAL_SPAN)

    # -------------------------------------------------------------- 错误路径 --
    def test_unknown_route(self) -> None:
        response = self.handle("GET", "/v1/nope")
        self.assertEqual(response.status, 404)
        self.assertEqual(response.body["error"]["code"], "NOT_FOUND")
        self.assertIn("available", response.body["error"])

    def test_method_mismatch(self) -> None:
        self.assertEqual(self.handle("DELETE", "/health").status, 404)
        self.assertEqual(self.handle("POST", "/v1/meta").status, 404)

    def test_missing_birth_time(self) -> None:
        response = self.handle("POST", "/v1/charts", body={"gender": "男", "city": "北京"})
        self.assertEqual(response.status, 400)
        self.assertEqual(response.body["error"]["code"], "INVALID_BIRTH_INPUT")

    def test_unknown_location_is_422(self) -> None:
        response = self.handle("POST", "/v1/charts",
                               body={**SAMPLE_PAYLOAD, "city": "火星城"})
        self.assertEqual(response.status, 422)
        self.assertEqual(response.body["error"]["code"], "UNKNOWN_LOCATION")

    def test_unknown_analyzer_is_client_error(self) -> None:
        """未知分析器是调用方的错，必须是 400 而不是 500。"""
        response = self.handle("POST", "/v1/charts",
                               body={**SAMPLE_PAYLOAD, "analyzers": ["nope"]})
        self.assertEqual(response.status, 400)
        self.assertEqual(response.body["error"]["code"], "UNKNOWN_ANALYZER")

    def test_out_of_range_date(self) -> None:
        response = self.handle("POST", "/v1/charts",
                               body={**SAMPLE_PAYLOAD, "birthTime": "1500-01-01 12:00"})
        self.assertEqual(response.status, 400)

    def test_internal_error_masked(self) -> None:
        """未预期异常应返回 500 且不泄漏栈信息。"""
        router = build_router()

        def boom(_q: Mapping[str, Any], _b: Mapping[str, Any]) -> Any:
            raise RuntimeError("内部细节不应外泄")

        router.add("GET", "/boom", boom)
        response = router.handle("GET", "/boom")
        self.assertEqual(response.status, 500)
        self.assertEqual(response.body["error"]["code"], "INTERNAL_ERROR")
        self.assertNotIn("Traceback", json.dumps(response.body))

    # -------------------------------------------------------------- 路由元数据 --
    def test_trailing_slash_normalized(self) -> None:
        self.assertEqual(self.handle("GET", "/health/").status, 200)

    def test_routes_listing(self) -> None:
        routes = self.router.routes
        self.assertIn(("GET", "/health"), routes)
        self.assertIn(("POST", "/v1/charts"), routes)
        self.assertEqual(len(routes), len(set(routes)))

    def test_response_headers(self) -> None:
        response = self.handle("GET", "/health")
        self.assertIn("json", response.headers["content-type"])


class _ServerFixture:
    """在后台线程启动 stdlib HTTP 服务，供端到端用例复用。"""

    server: ThreadingHTTPServer
    base: str

    @classmethod
    def start(cls) -> None:
        cls.server = create_server("127.0.0.1", 0)
        # 测试期间静默访问日志，避免污染测试输出
        cls.server.RequestHandlerClass.log_message = lambda *a, **k: None  # type: ignore[method-assign]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def stop(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    @classmethod
    def request(cls, method: str, path: str, **params: Any) -> Any:
        payload = params.pop("json", None)
        url = cls.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params, encoding="utf-8")
        data = None
        headers: dict[str, str] = {}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["content-type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))


class TestStdlibServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _ServerFixture.start()

    @classmethod
    def tearDownClass(cls) -> None:
        _ServerFixture.stop()

    def test_health(self) -> None:
        status, body = _ServerFixture.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")

    def test_cast(self) -> None:
        status, body = _ServerFixture.request("POST", "/v1/charts", json=SAMPLE_PAYLOAD)
        self.assertEqual(status, 200)
        self.assertEqual(body["summary"]["eightCharacters"], "庚午 辛巳 乙酉 癸未")

    def test_cities_with_chinese_query(self) -> None:
        """中文 query 必须做 URL 编码（这是测试脚本而非服务端的问题）。"""
        status, body = _ServerFixture.request("GET", "/v1/cities", q="杭")
        self.assertEqual(status, 200)
        self.assertEqual([c["name"] for c in body["items"]], ["杭州"])

    def test_get_preview_boolean_string(self) -> None:
        """端到端验证 ?lateZiNextDay=false 生效。"""
        _, advanced = _ServerFixture.request(
            "GET", "/v1/charts/preview",
            birthTime="2000-05-20 23:30", gender="男", city="北京", lateZiNextDay="true")
        _, kept = _ServerFixture.request(
            "GET", "/v1/charts/preview",
            birthTime="2000-05-20 23:30", gender="男", city="北京", lateZiNextDay="false")
        self.assertEqual(advanced["pillars"]["day"]["ganZhi"], "己卯")
        self.assertEqual(kept["pillars"]["day"]["ganZhi"], "戊寅")

    def test_unknown_location_status(self) -> None:
        status, body = _ServerFixture.request(
            "POST", "/v1/charts", json={**SAMPLE_PAYLOAD, "city": "火星城"})
        self.assertEqual(status, 422)
        self.assertEqual(body["error"]["code"], "UNKNOWN_LOCATION")

    def test_not_found(self) -> None:
        status, body = _ServerFixture.request("GET", "/v1/nope")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["code"], "NOT_FOUND")

    def test_invalid_json_body(self) -> None:
        request = urllib.request.Request(
            _ServerFixture.base + "/v1/charts",
            data=b"{not json",
            headers={"content-type": "application/json"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(ctx.exception.code, 400)
        payload = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertEqual(payload["error"]["code"], "INVALID_JSON")

    def test_cors_preflight(self) -> None:
        request = urllib.request.Request(
            _ServerFixture.base + "/v1/charts", method="OPTIONS")
        with urllib.request.urlopen(request, timeout=10) as response:
            self.assertEqual(response.status, 204)
            self.assertEqual(response.headers["access-control-allow-origin"], "*")


class TestFastApiAdapter(unittest.TestCase):
    """FastAPI 是可选依赖，未安装时跳过。"""

    @classmethod
    def setUpClass(cls) -> None:
        try:
            from bazi_paipan.interfaces.api import fastapi_app
        except ModuleNotFoundError:  # pragma: no cover
            raise unittest.SkipTest("未安装 FastAPI") from None
        if not fastapi_app.FASTAPI_AVAILABLE:  # pragma: no cover
            raise unittest.SkipTest("未安装 FastAPI")
        from fastapi.testclient import TestClient

        cls.fastapi_app = fastapi_app
        cls.client = TestClient(fastapi_app.create_app())

    def test_module_importable(self) -> None:
        """模块本身必须可导入（依赖缺失只在 create_app 时报错）。"""
        self.assertIn("create_app", dir(self.fastapi_app))

    def test_health(self) -> None:
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)

    def test_cast(self) -> None:
        response = self.client.post("/v1/charts", json=SAMPLE_PAYLOAD)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["summary"]["eightCharacters"], "庚午 辛巳 乙酉 癸未")

    def test_unknown_location_status(self) -> None:
        response = self.client.post("/v1/charts", json={**SAMPLE_PAYLOAD, "city": "火星城"})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "UNKNOWN_LOCATION")

    def test_unknown_analyzer_status(self) -> None:
        response = self.client.post(
            "/v1/charts", json={**SAMPLE_PAYLOAD, "analyzers": ["nope"]})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "UNKNOWN_ANALYZER")

    def test_not_found(self) -> None:
        self.assertEqual(self.client.get("/v1/nope").status_code, 404)

    def test_openapi_schema_generates(self) -> None:
        """OpenAPI 文档必须能生成。

        曾因路由函数标注了函数内局部导入的 JSONResponse / Request，
        在 `from __future__ import annotations` 下变成无法解析的 ForwardRef，
        导致 /openapi.json 直接抛 PydanticUserError。
        """
        response = self.client.get("/openapi.json")
        self.assertEqual(response.status_code, 200)
        paths = set(response.json()["paths"])
        self.assertIn("/v1/charts", paths)
        self.assertIn("/v1/charts/preview", paths)

    def test_parity_with_stdlib_router(self) -> None:
        """同一请求下，两个适配器的响应体必须完全相同。"""
        router = build_router()
        kernel = router.handle("POST", "/v1/charts", {}, SAMPLE_PAYLOAD).body
        adapter = self.client.post("/v1/charts", json=SAMPLE_PAYLOAD).json()
        self.assertEqual(adapter, kernel)


if __name__ == "__main__":
    unittest.main()
