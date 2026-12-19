"""框架无关的 HTTP 路由内核。

接口层最容易犯的错误是「业务逻辑散落在各个框架的 controller 里」，
以至于换一个框架（FastAPI -> Sanic -> 云函数）就要重写一遍。

因此这里把 REST 语义抽成一个**纯函数**：

    handle(method, path, query, body) -> Response

FastAPI 适配器、标准库 HTTP 服务器、乃至微信云函数入口，
都只是给这个内核套一层薄壳。接口行为因此天然一致。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ... import __version__
from ...application.dto import SUPPORTED_DATE_RANGE
from ...application.service import BaziService
from ...domain.calculators.luck_cycle import (
    RECENT_ANNUAL_LOOKAHEAD,
    RECENT_ANNUAL_LOOKBACK,
    RECENT_ANNUAL_SPAN,
)
from ...domain.calendar.lunar import LunarDate
from ...domain.errors import BaziError
from ...domain.models.profile import CALENDAR_LUNAR, CALENDAR_SOLAR

__all__ = ["Response", "Router", "Handler", "build_router"]


@dataclass(frozen=True, slots=True)
class Response:
    """与框架无关的响应。"""

    status: int
    body: dict[str, Any]
    headers: Mapping[str, str] = field(
        default_factory=lambda: {"content-type": "application/json; charset=utf-8"}
    )


# 路由处理器契约：接收 query / body，返回框架无关的 Response。
# 显式声明（而非 Callable[..., Response]）可让 handle() 的返回类型被静态检查到。
Handler = Callable[[Mapping[str, Any], Mapping[str, Any]], Response]


class Router:
    """基于路径表的极简路由器。"""

    def __init__(self, service: BaziService) -> None:
        self._service = service
        self._routes: dict[tuple[str, str], Handler] = {}
        self._register()

    # ------------------------------------------------------------------ 注册 --
    def _register(self) -> None:
        self.add("GET", "/", self._index)
        self.add("GET", "/health", self._health)
        self.add("GET", "/v1/meta", self._meta)
        self.add("GET", "/v1/analyzers", self._analyzers)
        self.add("GET", "/v1/cities", self._cities)
        self.add("GET", "/v1/solar-terms", self._solar_terms)
        self.add("GET", "/v1/lunar/months", self._lunar_months)
        self.add("GET", "/v1/lunar/convert", self._lunar_convert)
        self.add("POST", "/v1/charts", self._cast)
        self.add("GET", "/v1/charts/preview", self._cast_get)

    def add(self, method: str, path: str, handler: Handler) -> None:
        self._routes[(method.upper(), path)] = handler

    @property
    def routes(self) -> tuple[tuple[str, str], ...]:
        return tuple(sorted(self._routes))

    # ------------------------------------------------------------------ 调度 --
    def handle(
        self,
        method: str,
        path: str,
        query: Mapping[str, Any] | None = None,
        body: Mapping[str, Any] | None = None,
    ) -> Response:
        normalized = path.rstrip("/") or "/"
        handler = self._routes.get((method.upper(), normalized))
        if handler is None:
            return Response(
                404,
                {
                    "error": {
                        "code": "NOT_FOUND",
                        "message": f"未找到路由: {method.upper()} {path}",
                        "available": [f"{m} {p}" for m, p in self.routes],
                    }
                },
            )
        try:
            return handler(query or {}, body or {})
        except BaziError as exc:
            return Response(
                _status_for(exc.code),
                {"error": {"code": exc.code, "message": exc.message, "detail": exc.detail}},
            )
        except Exception as exc:  # noqa: BLE001 - 兜底，避免把栈信息泄漏给调用方
            return Response(
                500,
                {"error": {"code": "INTERNAL_ERROR", "message": str(exc)}},
            )

    # ------------------------------------------------------------------ 路由 --
    @staticmethod
    def _index(_q: Mapping[str, Any], _b: Mapping[str, Any]) -> Response:
        return Response(
            200,
            {
                "name": "bazi-paipan",
                "version": __version__,
                "description": "八字排盘 API —— 基础排盘 + 大运流年 + 空亡神煞等扩展分析",
                "supportedDateRange": list(SUPPORTED_DATE_RANGE),
                "endpoints": {
                    "GET  /health": "健康检查",
                    "GET  /v1/meta": "能力与选项说明",
                    "GET  /v1/analyzers": "可用分析器列表",
                    "GET  /v1/cities?q=杭州": "出生地联想查询",
                    "GET  /v1/solar-terms?year=2024": "某年二十四节气时刻",
                    "GET  /v1/lunar/months?year=2024": "某农历年的月份表（月长、闰月、公历区间）",
                    "GET  /v1/lunar/convert?year=2024&month=1&day=1": "农历与公历互转",
                    "POST /v1/charts": "排盘（主接口）",
                    "GET  /v1/charts/preview": "排盘（GET 便捷版，参数走 query）",
                },
            },
        )

    @staticmethod
    def _health(_q: Mapping[str, Any], _b: Mapping[str, Any]) -> Response:
        return Response(200, {"status": "ok", "version": __version__})

    def _meta(self, _q: Mapping[str, Any], _b: Mapping[str, Any]) -> Response:
        return Response(
            200,
            {
                "version": __version__,
                "supportedDateRange": list(SUPPORTED_DATE_RANGE),
                "gender": {"values": ["male", "female"], "aliases": ["男", "女", "m", "f", "1", "0"]},
                "birthTimeFormats": [
                    "1990-05-20 14:30", "1990-05-20T14:30:00", "1990/5/20 14:30",
                    "1990年5月20日14时30分", "199005201430", "1990-05-20",
                ],
                "calendar": {
                    "values": [CALENDAR_SOLAR, CALENDAR_LUNAR],
                    "note": "calendar=lunar 时，birthTime 的年月日按农历解读；"
                            "闰月可用 lunarLeapMonth=true 或写「1990年闰四月廿六」",
                    "lunarFormats": [
                        "1990-04-26 14:30（calendar=lunar，年月日为农历）",
                        "1990年四月廿六 14:30（中文月日，含闰字即为闰月）",
                        "199004261430",
                        "lunarYear=1990&lunarMonth=4&lunarDay=26&lunarLeapMonth=false",
                    ],
                    "lunarDateRange": list(SUPPORTED_DATE_RANGE),
                    "misc": "响应中的 profile.lunar 为出生日的农历日期，公历输入同样返回",
                },
                "locationInput": {
                    "city": "城市名/别名，内置约 340 个中外城市",
                    "longitude_latitude": "直接给经纬度最精确（东经/北纬为正）",
                },
                "options": {
                    "useTrueSolarTime": "是否启用真太阳时（默认 true，强烈建议开启）",
                    "lateZiNextDay": "晚子时（23:00 后）是否日柱进位（默认 true）",
                    "yearBoundary": "年柱分界：lichun（立春，默认）/ lunar_new_year（正月初一）",
                    "applyDst": "是否套用夏令时修正（默认 true，覆盖中国大陆 1986—1991）",
                },
                "analyzers": [*self._service.analyzer_registry.available()],
                "annualWindow": {
                    "anchor": "current-year",
                    "lookback": RECENT_ANNUAL_LOOKBACK,
                    "lookahead": RECENT_ANNUAL_LOOKAHEAD,
                    "span": RECENT_ANNUAL_SPAN,
                    "note": (
                        "annualLuckStartYear / annualLuckSpan 都不传时的默认流年窗口："
                        "自当前年往前 lookback 年、往后 lookahead 年，共 span 个。"
                        "窗口只在本服务定义一次，调用方无需自行维护常量。"
                    ),
                },
            },
        )

    def _analyzers(self, _q: Mapping[str, Any], _b: Mapping[str, Any]) -> Response:
        return Response(200, {"items": [*self._service.analyzer_registry.available()]})

    def _cities(self, query: Mapping[str, Any], _b: Mapping[str, Any]) -> Response:
        from ...infrastructure.geo.city_repository import default_repository

        keyword = _first(query, "q", "keyword", "name") or ""
        repo = default_repository()
        hits = [
            {
                "name": c.name,
                "region": c.region,
                "longitude": c.longitude,
                "latitude": c.latitude,
                "timezoneOffset": c.timezone_offset,
            }
            for c in repo.search(str(keyword))
        ]
        return Response(200, {"keyword": keyword, "count": len(hits), "items": hits})

    def _solar_terms(self, query: Mapping[str, Any], _b: Mapping[str, Any]) -> Response:
        from ...domain.constants import SOLAR_TERM_LONGITUDE
        from ...infrastructure.solar.provider import year_terms

        raw_year = _first(query, "year")
        try:
            year = int(raw_year) if raw_year else 2024
        except (TypeError, ValueError):
            return Response(400, {"error": {"code": "INVALID_BIRTH_INPUT", "message": "year 必须是整数"}})

        offset = float(_first(query, "tz", "timezoneOffset") or 8)
        from datetime import timedelta

        items = []
        for event in year_terms(year):
            local = event.instant_utc + timedelta(hours=offset)
            items.append(
                {
                    "name": event.name,
                    "longitude": SOLAR_TERM_LONGITUDE[event.name],
                    "isJie": event.is_jie,
                    "timeUtc": event.instant_utc.strftime("%Y-%m-%d %H:%M:%S"),
                    "timeLocal": local.strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
        return Response(200, {"year": year, "timezoneOffset": offset, "items": items})

    def _cast(self, _q: Mapping[str, Any], body: Mapping[str, Any]) -> Response:
        return Response(200, self._service.cast_dict(body))

    def _cast_get(self, query: Mapping[str, Any], _b: Mapping[str, Any]) -> Response:
        payload = {k: _unwrap(v) for k, v in query.items()}
        return Response(200, self._service.cast_dict(payload))

    # -------------------------------------------------------------- 农历 --
    def _lunar_months(self, query: Mapping[str, Any], _b: Mapping[str, Any]) -> Response:
        """某农历年的月份表：月长、闰月、对应的公历区间。

        供前端渲染农历日期选择器使用——农历月有闰月、月长有大小月，
        不能像公历那样用固定规则推出来，必须由历法引擎给出。
        """
        raw_year = _first(query, "year", "lunarYear")
        if raw_year is None:
            return _error(400, "INVALID_BIRTH_INPUT", "缺少参数 year（农历年份）")
        try:
            year = int(raw_year)
        except (TypeError, ValueError):
            return _error(400, "INVALID_BIRTH_INPUT", "year 必须是整数")

        calendar = self._service.lunar_calendar
        months = calendar.months_of(year)
        leap = calendar.leap_month_of(year)
        return Response(
            200,
            {
                "year": year,
                "newYearDate": calendar.new_year_date(year).isoformat(),
                "yearGanZhi": LunarDate(year, 1, 1).year_gan_zhi,
                "zodiac": LunarDate(year, 1, 1).zodiac,
                "leapMonth": leap.month if leap else None,
                "leapMonthDays": leap.days if leap else None,
                "months": [m.to_dict() for m in months],
            },
        )

    def _lunar_convert(self, query: Mapping[str, Any], _b: Mapping[str, Any]) -> Response:
        """农历与公历互转。

        两条路径二选一：
            ?year=&month=&day=&leap=true     农历 -> 公历
            ?solarDate=2024-02-10            公历 -> 农历
        """
        from datetime import date as _date

        solar_text = _first(query, "solarDate", "solar", "date")
        if solar_text:
            try:
                day = _date.fromisoformat(str(solar_text).strip())
            except ValueError:
                return _error(
                    400, "INVALID_BIRTH_INPUT",
                    f"solarDate 格式应为 YYYY-MM-DD，收到 {solar_text!r}",
                )
            lunar = self._service.lunar_date_of(day)
            return Response(200, {"solarDate": day.isoformat(), "lunar": lunar.to_dict()})

        raw = (_first(query, "year", "lunarYear"), _first(query, "month", "lunarMonth"),
               _first(query, "day", "lunarDay"))
        if any(value is None for value in raw):
            return _error(
                400, "INVALID_BIRTH_INPUT",
                "请提供 year/month/day（农历转公历）或 solarDate（公历转农历）",
            )
        leap = _parse_bool(_first(query, "leap", "lunarLeapMonth", "isLeapMonth"))
        try:
            lunar_date = LunarDate(int(raw[0]), int(raw[1]), int(raw[2]), leap)
        except (TypeError, ValueError):
            return _error(400, "INVALID_BIRTH_INPUT", "year/month/day 必须是整数")

        solar = self._service.solar_date_of(lunar_date)
        return Response(
            200,
            {
                "solarDate": solar.isoformat(),
                "lunar": lunar_date.to_dict(),
                "weekday": "一二三四五六日"[solar.weekday()],
            },
        )


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #

def _status_for(code: str) -> int:
    return {
        "INVALID_BIRTH_INPUT": 400,
        "UNSUPPORTED_DATE_RANGE": 400,
        "UNKNOWN_ANALYZER": 400,      # 调用方传了不存在的分析器标识
        "UNKNOWN_LOCATION": 422,
        "ANALYZER_ERROR": 500,        # 分析器自身执行失败
    }.get(code, 400)


def _first(query: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in query:
            value = query[key]
            if isinstance(value, (list, tuple)):
                return value[0] if value else None
            return value
    return None


def _parse_bool(value: Any) -> bool:
    """把 query 里的松散取值解析为布尔（query 参数天然是字符串）。"""
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("", "0", "false", "no", "n", "off")


def _error(status: int, code: str, message: str) -> Response:
    return Response(status, {"error": {"code": code, "message": message}})


def _unwrap(value: Any) -> Any:
    """GET query 里的值通常是单元素列表，这里统一拆平。"""
    if isinstance(value, (list, tuple)):
        return value[0] if value else None
    return value


def build_router(service: BaziService | None = None) -> Router:
    if service is None:
        from ...application.service import create_default_service

        service = create_default_service()
    return Router(service)
