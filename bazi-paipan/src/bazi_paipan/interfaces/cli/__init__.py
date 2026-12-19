"""命令行入口。

    python -m bazi_paipan cast --time "1990-05-20 14:30" --gender 男 --city 杭州
    python -m bazi_paipan cast --time "1990-05-20 14:30" --gender 男 --lng 120.15 --format md
    python -m bazi_paipan serve --port 8000
    python -m bazi_paipan solar-terms --year 2024
    python -m bazi_paipan cities --q 杭
    python -m bazi_paipan analyzers

同时也被 WorkBuddy Skill 用作执行入口（见 interfaces/skill）。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from ...application.service import create_default_service
from ..render import render_markdown, render_text

__all__ = ["main"]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bazi_paipan",
        description="八字排盘引擎 —— 四柱、大运流年与命理分析",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # ------------------------------------------------------------ cast ----- #
    cast = sub.add_parser("cast", help="排盘（主命令）")
    cast.add_argument("--time", "-t", dest="birth_time", required=True,
                      help='出生时间，如 "1990-05-20 14:30"')
    cast.add_argument("--gender", "-g", required=True, help="性别：男/女/male/female")
    cast.add_argument("--city", "-c", help="出生城市，如 杭州")
    cast.add_argument("--lng", "--longitude", dest="longitude", type=float,
                      help="出生地经度（东经为正）")
    cast.add_argument("--lat", "--latitude", dest="latitude", type=float,
                      help="出生地纬度（北纬为正）")
    cast.add_argument("--tz", dest="timezone_offset", type=float,
                      help="时区偏移（小时），中国为 8")
    cast.add_argument("--format", "-f", choices=("text", "md", "json"), default="text")
    cast.add_argument("--analyzers", help="只执行指定分析器，逗号分隔，如 kongWang,shenSha")
    cast.add_argument("--no-true-solar-time", action="store_true", help="关闭真太阳时修正")
    cast.add_argument("--no-dst", action="store_true", help="关闭夏令时修正")
    cast.add_argument("--early-zi", action="store_true", help="晚子时不进位（早子时派）")
    cast.add_argument("--luck-cycles", type=int, default=10, help="排多少步大运（默认 10）")
    cast.add_argument("--annual-span", type=int, default=None, help="排多少个流年（默认：近期窗口，6 个）")
    cast.add_argument("--annual-start", type=int, help="流年起始公历年（默认：当前年往前 1 年）")

    # ----------------------------------------------------------- serve ----- #
    serve = sub.add_parser("serve", help="启动 REST 服务")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--engine", choices=("stdlib", "fastapi"), default="stdlib",
                       help="stdlib 零依赖（默认）；fastapi 需额外安装")

    # ----------------------------------------------------- solar-terms ----- #
    terms = sub.add_parser("solar-terms", help="查询某年二十四节气时刻")
    terms.add_argument("--year", "-y", type=int, default=2024)
    terms.add_argument("--tz", type=float, default=8.0, help="输出所用时区偏移（默认 8）")

    # ---------------------------------------------------------- cities ----- #
    cities = sub.add_parser("cities", help="查询内置城市坐标")
    cities.add_argument("--q", "--keyword", dest="keyword", default="", help="关键字，如 杭")

    # ------------------------------------------------------- analyzers ----- #
    sub.add_parser("analyzers", help="列出可用分析器")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "cast":
        return _cmd_cast(args)
    if args.command == "serve":
        return _cmd_serve(args)
    if args.command == "solar-terms":
        return _cmd_solar_terms(args)
    if args.command == "cities":
        return _cmd_cities(args)
    if args.command == "analyzers":
        return _cmd_analyzers()

    parser.print_help()
    return 1


def _cmd_cast(args: argparse.Namespace) -> int:
    service = create_default_service()

    payload: dict[str, Any] = {
        "birthTime": args.birth_time,
        "gender": args.gender,
        "analyzers": args.analyzers,
        "luckCycleCount": args.luck_cycles,
        "annualLuckSpan": args.annual_span,
        "annualLuckStartYear": args.annual_start,
        "options": {
            "useTrueSolarTime": not args.no_true_solar_time,
            "lateZiNextDay": not args.early_zi,
            "applyDst": not args.no_dst,
        },
    }
    if args.city:
        payload["city"] = args.city
    if args.longitude is not None:
        payload["longitude"] = args.longitude
    if args.latitude is not None:
        payload["latitude"] = args.latitude
    if args.timezone_offset is not None:
        payload["timezoneOffset"] = args.timezone_offset

    try:
        chart = service.cast_mapping(payload)
    except Exception as exc:  # noqa: BLE001 - CLI 需要友好错误
        print(f"排盘失败：{exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        print(json.dumps(chart.to_dict(), ensure_ascii=False, indent=2, default=str))
    elif args.format == "md":
        print(render_markdown(chart))
    else:
        print(render_text(chart))
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    if args.engine == "fastapi":
        try:
            import uvicorn
        except ModuleNotFoundError:
            print(
                "未安装 FastAPI/uvicorn。请执行 `pip install fastapi uvicorn`，"
                "或使用 --engine stdlib。",
                file=sys.stderr,
            )
            return 2
        uvicorn.run("bazi_paipan.interfaces.api.fastapi_app:app", host=args.host, port=args.port)
        return 0

    from ..api.stdlib_server import serve

    serve(args.host, args.port)
    return 0


def _cmd_solar_terms(args: argparse.Namespace) -> int:
    from datetime import timedelta

    from ...domain.constants import SOLAR_TERM_LONGITUDE
    from ...infrastructure.solar.provider import year_terms

    events = year_terms(args.year)
    print(f"{args.year} 年二十四节气（UTC{args.tz:+g}）")
    print("-" * 44)
    for event in events:
        local = event.instant_utc + timedelta(hours=args.tz)
        kind = "节" if event.is_jie else "气"
        print(
            f"{event.name}（{kind}）  黄经 {SOLAR_TERM_LONGITUDE[event.name]:>5.1f}°   "
            f"{local:%Y-%m-%d %H:%M:%S}"
        )
    return 0


def _cmd_cities(args: argparse.Namespace) -> int:
    from ...infrastructure.geo.city_repository import default_repository

    repo = default_repository()
    hits = repo.search(args.keyword, limit=30) if args.keyword else list(repo.cities[:30])
    if not hits:
        print(f"未找到匹配「{args.keyword}」的城市")
        return 1
    print(f"共 {len(hits)} 条结果")
    print(f"{'城市':<10}{'地区':<22}{'经度':>10}{'纬度':>10}{'时区':>6}")
    print("-" * 60)
    for city in hits:
        print(
            f"{city.name:<10}{city.region:<22}{city.longitude:>10.4f}"
            f"{city.latitude:>10.4f}{city.timezone_offset:>6g}"
        )
    return 0


def _cmd_analyzers() -> int:
    from ...domain.analyzers import AnalyzerRegistry

    registry = AnalyzerRegistry.default()
    print("可用分析器：")
    for item in registry.available():
        print(f"  {item['key']:<18}{item['label']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
