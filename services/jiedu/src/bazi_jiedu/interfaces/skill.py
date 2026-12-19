"""Skill 入口：JSON 进、JSON 出。

为什么单独做一个入口，而不是让 Skill 直接起 HTTP 服务？

因为 Skill 的典型运行方式是**一次性进程**：被调用、拿结果、退出。
为一次调用去起一个 HTTP 服务、等它就绪、再轮询、再关掉，
既慢又容易在沙箱里卡住。而 `bazi-jiedu-skill` 是同一个
`ReadingService` 的同步调用，进程内完成，没有端口、没有轮询、没有超时配置。

代价是**没有异步**：调用会阻塞到报告生成完（约 30—60 秒）。
对 Skill 场景这是对的 —— 调用方本来就在等结果。需要异步的是
Web 与小程序，它们走 HTTP 的 `POST /v1/readings` + 轮询。

## 输出契约

    {"ok": true,  "report": {...}, "markdown": "..."}     成功
    {"ok": false, "error": {"code": "...", "message": "..."}}  失败

**失败也输出合法 JSON 且退出码非零**：调用方既能用退出码判断成败，
也能读 `error.code` 做分支处理，不必去解析 stderr。

## 默认脱敏

`--redacted` 默认开启。Skill 的输出很可能被贴进对话、日志或工单，
出生时间与地点一旦进去就收不回来。要看完整信息得显式关掉。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .. import __version__
from ..application.dto import ReadingRequest
from ..application.service import create_default_service
from ..domain.errors import JieduError
from ..infrastructure.obs.logging_setup import configure_logging
from .api.router import handle
from .render import to_html, to_markdown, to_plain_text

__all__ = ["main", "build_parser"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bazi-jiedu-skill",
        description="八字解读 Skill 入口：从标准输入读 JSON，向标准输出写 JSON",
        epilog=(
            "示例：\n"
            "  echo '{\"chart\": {...}}' | bazi-jiedu-skill\n"
            "  echo '{\"chartFile\": \"chart.json\", \"style\": {\"length\": \"brief\"}}' "
            "| bazi-jiedu-skill\n"
            "  echo '{}' | bazi-jiedu-skill --mode meta\n"
        ),
    )
    parser.add_argument("--version", action="version", version=f"bazi-jiedu {__version__}")
    parser.add_argument(
        "--mode", default="read", choices=["read", "meta", "sections"],
        help="read=生成报告（默认）；meta=能力说明；sections=章节列表",
    )
    parser.add_argument(
        "--format", default="both", choices=["json", "markdown", "text", "html", "both"],
        help="输出形态（默认 both：同时给出结构与 Markdown）",
    )
    parser.add_argument(
        "--redacted", dest="redacted", action="store_true", default=True,
        help="输出脱敏版（默认开启）",
    )
    parser.add_argument(
        "--no-redacted", dest="redacted", action="store_false",
        help="输出完整版（含命盘原始字段，慎用）",
    )
    parser.add_argument("--pretty", action="store_true", help="美化 JSON 输出")
    parser.add_argument("--log-level", default="WARNING")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(args.log_level, stream=sys.stderr)

    try:
        # 只有 read 才需要凭据。让 `--mode meta` 也要求 Key，会让"先问能力、
        # 再配凭据"的正常接入顺序走不通。
        service = create_default_service(
            require_api_key=args.mode not in ("meta", "sections")
        )
    except JieduError as exc:
        return _fail(exc, pretty=args.pretty)

    if args.mode in ("meta", "sections"):
        path = "/v1/meta" if args.mode == "meta" else "/v1/sections"
        response = handle("GET", path, {}, None, service=service)
        ok = response.status < 400
        return _emit(
            {"ok": ok, **({"data": response.body} if ok else {"error": response.body})},
            pretty=args.pretty,
            exit_code=0 if ok else 1,
        )

    return _run_read(args, service)


def _run_read(args: argparse.Namespace, service: Any) -> int:
    try:
        payload = _read_payload()
        request = ReadingRequest.from_mapping(payload)
        report = service.read(request)
    except JieduError as exc:
        return _fail(exc, pretty=args.pretty)

    body: dict[str, Any] = {"ok": True, "status": report.status}
    if args.format in ("json", "both"):
        body["report"] = (
            report.to_dict_redacted() if args.redacted else report.to_dict()
        )
    if args.format in ("markdown", "both"):
        body["markdown"] = to_markdown(report, redacted=args.redacted)
    if args.format == "text":
        body["text"] = to_plain_text(report, redacted=args.redacted)
    if args.format == "html":
        # 单文件 HTML。会显著撑大返回值 —— 它是给浏览器看的交付物，
        # 不是给模型读的上下文，所以不并入默认的 `both`。
        body["html"] = to_html(report, redacted=args.redacted)

    if report.unavailable_sections:
        body["warnings"] = [
            {"section": item.key, "title": item.title, "reason": item.reason}
            for item in report.unavailable_sections
        ]
    return _emit(body, pretty=args.pretty)


def _read_payload() -> Mapping[str, Any]:
    """从标准输入读请求体。

    额外接受 `chartFile`：命盘 JSON 有几十 KB，让调用方把它拼进
    输入字符串里既费事又容易转义出错，直接给文件路径更现实。
    """
    raw = sys.stdin.read().strip()
    if not raw:
        raise _BadInputError("标准输入为空：请提供与 POST /v1/readings 相同的 JSON 请求体")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise _BadInputError(f"输入不是合法 JSON：{exc.msg}（第 {exc.lineno} 行）") from exc
    if not isinstance(payload, Mapping):
        raise _BadInputError(f"输入必须是 JSON 对象，收到 {type(payload).__name__}")

    data = dict(payload)
    chart_file = data.pop("chartFile", None) or data.pop("chart_file", None)
    if chart_file and not data.get("chart"):
        path = Path(str(chart_file))
        if not path.is_file():
            raise _BadInputError(f"chartFile 指向的文件不存在：{path}")
        try:
            data["chart"] = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise _BadInputError(f"{path} 不是合法 JSON：{exc.msg}") from exc
    return data


class _BadInputError(JieduError):
    """输入不合法。用领域异常体系，好让上层统一处理。"""

    code = "INVALID_REQUEST"


def _fail(exc: JieduError, *, pretty: bool) -> int:
    return _emit({"ok": False, "error": exc.to_dict()}, pretty=pretty, exit_code=1)


def _emit(body: Mapping[str, Any], *, pretty: bool, exit_code: int = 0) -> int:
    """写出 JSON 并返回**进程退出码**。

    参数名是 `exit_code` 而不是 `status`，这是踩过一次的教训：曾经写成
    `status`，于是 `--mode meta` 顺手把 HTTP 状态码（200）当退出码返回了。
    结果是命令**明明成功了、退出码却是非零**，脚本里
    `if skill --mode meta; then` 一律走 else 分支 —— 一个非常难想的故障：
    输出正确、日志干净、退出码在肉眼里也"看着挺对"。
    """
    text = json.dumps(
        body,
        ensure_ascii=False,
        indent=2 if pretty else None,
        separators=None if pretty else (",", ":"),
        default=str,
    )
    print(text)
    return exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
