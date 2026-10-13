"""命令行入口。

三个用途：

    1. **本地验证**。改完推断规则或提示词，用一条命令就能看到实际产出，
       不必起服务、开浏览器。
    2. **接进脚本**。`--format json` 的输出可以直接喂给管道。
    3. **排障**。`serve` / `meta` / `sections` 能快速确认环境是否配好了。

设计上的一条线：CLI **不做**任何 REST 做不到的事。它调用同一个
`ReadingService`，跑同一个 `router` 用的渲染函数，因此
"CLI 能出、接口出不了"这种情况不存在。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Final
from urllib.error import HTTPError, URLError
from urllib.request import Request as URLRequest
from urllib.request import urlopen

from .. import __version__
from ..application.dto import ReadingRequest
from ..application.service import create_default_service
from ..domain.constants import DEFAULT_AUDIENCE, SUPPORTED_AUDIENCES
from ..domain.errors import JieduError
from ..domain.inference import annual_window
from ..infrastructure.config import Settings
from ..infrastructure.obs.logging_setup import configure_logging
from .api.router import JSON_CONTENT_TYPE, handle
from .render import to_html, to_markdown, to_plain_text

__all__ = ["main", "build_parser"]

logger = logging.getLogger("bazi_jiedu.cli")

_EXIT_OK: Final[int] = 0
_EXIT_ERROR: Final[int] = 1
_EXIT_USAGE: Final[int] = 2


# --------------------------------------------------------------------------- #
# 参数
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bazi-jiedu",
        description="八字解读 —— 消费排盘结果，产出「断语 + 理由」式的解读报告",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  bazi-jiedu read --chart tests/fixtures/chart_female_hangzhou.json\n"
            "  bazi-jiedu read --chart chart.json --sections overview,elements --format json\n"
            "  bazi-jiedu read --chart chart.json --format html --out 报告.html\n"
            "  bazi-jiedu read --chart-api http://localhost:8000 --time '1990-05-20 14:30' "
            "--gender 女 --city 杭州\n"
            "  bazi-jiedu serve --port 8001\n"
        ),
    )
    parser.add_argument("--version", action="version", version=f"bazi-jiedu {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    read = sub.add_parser("read", help="生成一份解读报告")
    _add_chart_source(read)
    read.add_argument(
        "--sections",
        help="要生成的章节，逗号分隔；不指定则由 --audience 决定该套章节集"
             "（可跨集取用，见 `bazi-jiedu sections`）",
    )
    read.add_argument(
        "--audience", default=DEFAULT_AUDIENCE, choices=list(SUPPORTED_AUDIENCES),
        help="读者类型，同时决定默认用哪套章节集与哪种语气（默认 beginner → 人生维度，"
             "术语随文解释；practitioner → 分析手法；fun → 趣味解读）",
    )
    read.add_argument(
        "--length", default="standard", choices=["brief", "standard", "detailed"],
        help="篇幅档位（默认 standard）",
    )
    read.add_argument(
        "--strategy", default="sectioned", choices=["sectioned", "skeleton_first"],
        help="生成策略（默认 sectioned 分段生成）",
    )
    read.add_argument("--no-verdicts", action="store_true", help="只返回总断与收尾，不返回逐条断语理由")
    read.add_argument("--no-terms", action="store_true", help="不返回术语解释")
    read.add_argument("--no-cache", action="store_true", help="绕过报告缓存，强制重新生成")
    read.add_argument("--redact", action="store_true", help="输出脱敏版（隐去出生时间与地点）")
    read.add_argument(
        "--format", default="markdown", choices=["markdown", "html", "json", "text"],
        help="输出格式（默认 markdown；html 为单文件自包含网页）",
    )
    read.add_argument("--out", help="写入文件；不指定则输出到标准输出")
    read.add_argument("--quiet", action="store_true", help="不输出进度提示")

    serve = sub.add_parser("serve", help="启动 HTTP 服务")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8001)
    serve.add_argument("--cors", default="*", help="允许的跨域来源（生产环境请收紧）")
    serve.add_argument("--log-level", default=None, help="覆盖 BAZI_JIEDU_LOG_LEVEL")

    sub.add_parser("meta", help="打印能力说明")
    sections = sub.add_parser("sections", help="打印可用章节")
    sections.add_argument(
        "--audience", default=DEFAULT_AUDIENCE, choices=list(SUPPORTED_AUDIENCES),
        help="按哪类读者查看（默认 beginner）。章节分三套 "
             "（beginner 人生维度 / practitioner 分析手法 / fun 趣味解读），"
             "不带这个选项只看得到默认那一套",
    )

    return parser


def _add_chart_source(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--chart", help="排盘结果 JSON 文件路径；用 - 表示从标准输入读取")
    parser.add_argument(
        "--chart-api",
        help="便利选项：先调用 bazi-api 取排盘结果（需配合 --time/--gender/--city）",
    )
    parser.add_argument("--time", dest="birth_time", help="出生时间，如 '1990-05-20 14:30'")
    parser.add_argument("--gender", help="性别：男 / 女（或 male / female）")
    parser.add_argument("--city", help="出生城市名")


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #

def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env()
    except JieduError as exc:
        settings = None
        if args.command not in ("meta", "sections"):
            print(_format_error(exc), file=sys.stderr)
            return _EXIT_ERROR

    level = getattr(args, "log_level", None) or (settings.log_level if settings else "WARNING")
    # 日志必须走 stderr：`--format json` 的报告走 stdout，
    # 两者混在一条流里，管道下游拿到的就不是合法 JSON 了。
    configure_logging(level, include_uvicorn=args.command == "serve", stream=sys.stderr)

    try:
        if args.command == "read":
            return _cmd_read(args, parser)
        if args.command == "serve":
            return _cmd_serve(args)
        if args.command == "meta":
            return _cmd_meta(args)
        if args.command == "sections":
            return _cmd_sections(args)
    except JieduError as exc:
        print(_format_error(exc), file=sys.stderr)
        return _EXIT_ERROR
    except KeyboardInterrupt:  # pragma: no cover - 交互中断
        print("\n已中断。", file=sys.stderr)
        return _EXIT_ERROR

    parser.print_help(sys.stderr)
    return _EXIT_USAGE


# --------------------------------------------------------------------------- #
# read
# --------------------------------------------------------------------------- #

def _cmd_read(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    chart = _load_chart(args, parser)
    payload: dict[str, Any] = {
        "chart": chart,
        "sections": args.sections,
        "style": {"audience": args.audience, "length": args.length},
        "options": {
            "strategy": args.strategy,
            "showVerdicts": not args.no_verdicts,
            "includeTerms": not args.no_terms,
            "cache": not args.no_cache,
            "redacted": args.redact,
        },
    }
    request = ReadingRequest.from_mapping(payload)

    if not args.quiet:
        print("正在生成解读报告，请稍候…", file=sys.stderr, flush=True)

    service = create_default_service()
    report = service.read(request)

    if args.format == "json":
        output = json.dumps(
            report.to_dict_redacted() if args.redact else report.to_dict(),
            ensure_ascii=False,
            indent=2,
        )
    elif args.format == "text":
        output = to_plain_text(report, redacted=args.redact)
    elif args.format == "html":
        output = to_html(report, redacted=args.redact)
    else:
        output = to_markdown(report, redacted=args.redact)

    if args.out:
        Path(args.out).write_text(output, encoding="utf-8")
        if not args.quiet:
            print(f"已写入 {args.out}", file=sys.stderr)
    else:
        print(output)

    if not args.quiet:
        _print_summary(report)
    return _EXIT_OK


def _print_summary(report: Any) -> None:
    meta = report.meta
    status = {"succeeded": "全部成功", "partial": "部分成功", "failed": "失败"}.get(
        report.status, report.status
    )
    lines = [
        "",
        f"状态：{status}　章节：{len(report.usable_sections)}/{len(report.sections)} 可用",
        f"模型调用：{meta.llm_calls} 次　token：{meta.total_tokens.total_tokens}　"
        f"耗时：{meta.elapsed_ms / 1000:.1f}s"
        + ("　（命中缓存）" if meta.cached else ""),
    ]
    for section in report.unavailable_sections:
        lines.append(f"  ⚠️ {section.title}：{section.reason}")
    print("\n".join(lines), file=sys.stderr)


def _load_chart(args: argparse.Namespace, parser: argparse.ArgumentParser) -> Mapping[str, Any]:
    if args.chart and args.chart_api:
        parser.error("--chart 与 --chart-api 只能选一个")

    if args.chart_api:
        return _fetch_chart(
            args.chart_api, time=args.birth_time, gender=args.gender, city=args.city
        )

    # 参数名是 `birth_time`（`--time` 的 dest），不是 `time`。
    # 这条守卫此前写成 `args.time`，导致 `read --chart …` 直接
    # AttributeError —— 也就是说 CLI 的主命令一直是坏的。
    if args.birth_time or args.gender or args.city:
        if not (args.birth_time and args.gender and args.city):
            parser.error("--time / --gender / --city 需要同时提供（或改用 --chart）")
        parser.error("传入出生信息需要同时指定 --chart-api，本项目不自行排盘")

    if not args.chart:
        parser.error("请用 --chart 指定排盘结果文件，或用 --chart-api 从排盘服务获取")

    if args.chart == "-":
        raw = sys.stdin.read()
    else:
        try:
            raw = Path(args.chart).read_text(encoding="utf-8")
        except OSError as exc:
            # 把 traceback 甩给用户是 CLI 的失职：用户要知道的是
            # "哪个文件读不到、为什么"，而不是我们在第几行调用了什么。
            print(
                f"无法读取排盘结果文件 {args.chart}：{exc.strerror or exc}",
                file=sys.stderr,
            )
            raise SystemExit(_EXIT_ERROR) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"排盘结果不是合法 JSON：{exc}", file=sys.stderr)
        raise SystemExit(_EXIT_ERROR) from exc
    if not isinstance(data, Mapping):
        print("排盘结果必须是 JSON 对象", file=sys.stderr)
        raise SystemExit(_EXIT_ERROR)
    return data


def _fetch_chart(
    base_url: str, *, time: str | None, gender: str | None, city: str | None
) -> Mapping[str, Any]:
    """调用 bazi-api 取排盘结果。

    **这是 CLI 的便利功能，不是架构依赖。** 核心链路里
    bazi-jiedu 绝不主动调用 bazi-api —— 两个服务的唯一契约是 chart JSON。
    这里这么做只是为了让人能用一条命令跑通端到端，省掉手写 curl。
    """
    missing = [name for name, value in (("time", time), ("gender", gender), ("city", city)) if not value]
    if missing:
        print(f"使用 --chart-api 时必须提供：{'、'.join(missing)}", file=sys.stderr)
        raise SystemExit(_EXIT_USAGE)

    url = base_url.rstrip("/") + "/v1/charts"
    first_year, last_year = annual_window(datetime.now().year)
    body = json.dumps(
        {
            "birthTime": time,
            "gender": gender,
            "city": city,
            # 排盘默认自**出生年**起排 10 个流年，而解读要的是"眼下与往后几年"。
            # 对出生较早的命盘这两个区间毫无交集 —— 报告里「近期流年概览」
            # 会恒为"无可用内容"。这里把解读窗口显式传过去，
            # 让便利路径产出的排盘结果与解读的实际需求对得上。
            "annualLuckStartYear": first_year,
            "annualLuckSpan": last_year - first_year + 1,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = URLRequest(url, data=body, method="POST")
    request.add_header("Content-Type", JSON_CONTENT_TYPE)

    print(f"正在向 {url} 取排盘结果…", file=sys.stderr, flush=True)
    try:
        with urlopen(request, timeout=30) as response:  # noqa: S310 - 本地或内网地址
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        print(f"排盘接口返回 {exc.code}：{detail}", file=sys.stderr)
        raise SystemExit(_EXIT_ERROR) from exc
    except (URLError, TimeoutError) as exc:
        print(f"无法连接排盘接口 {url}：{exc}", file=sys.stderr)
        raise SystemExit(_EXIT_ERROR) from exc

    if not isinstance(payload, Mapping):
        print("排盘接口返回的不是 JSON 对象", file=sys.stderr)
        raise SystemExit(_EXIT_ERROR)
    # bazi-api 可能把结果包在 data 字段里，两种形态都接受
    nested = payload.get("data")
    return nested if isinstance(nested, Mapping) else payload


# --------------------------------------------------------------------------- #
# serve / meta / sections
# --------------------------------------------------------------------------- #

def _cmd_serve(args: argparse.Namespace) -> int:
    from .api.stdlib_server import serve

    settings = Settings.from_env()
    if settings.llm == "mock":
        # 假模型上线是那种"看起来一切正常"的故障：接口通、报告有、
        # 只是内容全是编的。所以它必须比缺 Key 更早、更响地喊出来。
        print(
            "警告：BAZI_JIEDU_LLM=mock —— 本进程将生成**假报告**，不会调用任何模型。\n"
            "      该模式仅供演示与本地开发，请勿用于生产环境。",
            file=sys.stderr,
        )
    elif not settings.api_key_configured:
        print(
            "警告：未检测到 BAZI_JIEDU_ZHIPU_API_KEY，服务可以启动，自检与能力查询正常，\n"
            "      但生成请求会返回 503 CONFIGURATION_ERROR。请参考 .env.example 配置后重启。",
            file=sys.stderr,
        )

    # 鉴权警告与上面两条**并列**而不是互斥：它们各自独立成立 ——
    # `mock` 模式下同样可能裸奔着公网地址。默认不鉴权是"谁都没配也能跑"
    # 的必然代价，那就必须在启动时把它喊出来；靠"记得去配"是防不住事故的。
    if settings.auth_mode == "none":
        print(
            "警告：BAZI_JIEDU_AUTH_MODE=none —— 任何能访问本服务地址的人都可提交解读、\n"
            "      消耗你的模型额度。公网部署请设为 wx-openid 或 token，并在网关层\n"
            "      再加一道访问控制。",
            file=sys.stderr,
        )
    serve(host=args.host, port=args.port, cors_origin=args.cors)
    return _EXIT_OK


def _cmd_meta(args: argparse.Namespace) -> int:  # noqa: ARG001 - 与其它命令签名一致
    # 能力查询不需要凭据：`require_api_key=False` 让缺 Key 时也能装配出服务。
    # 这不是图方便 —— 它决定了"还没配 Key 的人能不能先问清服务长什么样"。
    service = create_default_service(require_api_key=False)
    response = handle("GET", "/v1/meta", {}, None, service=service)
    print(json.dumps(response.body, ensure_ascii=False, indent=2))
    return _EXIT_OK


def _cmd_sections(args: argparse.Namespace) -> int:
    service = create_default_service(require_api_key=False)
    response = handle(
        "GET", "/v1/sections", {"audience": args.audience}, None, service=service
    )
    body = response.body
    sections = body["sections"]
    width = max((len(item["key"]) for item in sections), default=4)
    for item in sections:
        print(
            f"{item['key']:<{width}}  {item['title']:<20}  依赖事实：{'、'.join(item['factDeps'])}"
        )

    # 说明性文字走 stderr，stdout 只留表格 —— 与 `read` 的分工一致：
    # 数据走 stdout 才能被管道下游直接解析，加一行表头就会让它不再是纯数据。
    # 章节集有不止一套，"有哪些章节"依赖读者类型，不带表头地列出几行，
    # 读的人根本不知道自己看的是哪一套。
    _print_section_set_context(body, audience=args.audience)
    return _EXIT_OK


def _print_section_set_context(body: Mapping[str, Any], *, audience: str) -> None:
    label = body.get("sectionSetLabel") or body.get("sectionSet") or ""
    set_key = body.get("sectionSet") or ""
    count = len(body.get("sections") or ())
    lines = [f"章节集：{label}（{set_key}）　读者类型：{audience}　共 {count} 节"]
    # 把其它套也点出来：否则只看这一条命令的人永远不知道还有别的几套，
    # 而这正是多套章节集之下最容易踩的坑。逐套列，不假设"只有另一套"。
    for other in body.get("sectionSets") or ():
        if other.get("key") == set_key:
            continue
        heads = [item for item in (other.get("defaultFor") or ()) if item]
        hint = f"　用 --audience {heads[0]} 查看" if heads else "（无默认读者类型）"
        lines.append(
            f"其它章节集：{other.get('label')}（{other.get('key')}）"
            f"　共 {len(other.get('sections') or ())} 节{hint}"
        )
    print("\n".join(lines), file=sys.stderr)


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #

def _format_error(exc: JieduError) -> str:
    lines = [f"错误 [{exc.code}]：{exc.message}"]
    if exc.detail:
        lines.append("  " + json.dumps(exc.detail, ensure_ascii=False))
    if exc.code == "CONFIGURATION_ERROR":
        lines.append("  提示：复制 .env.example 为 .env 并填入 BAZI_JIEDU_ZHIPU_API_KEY")
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
