#!/usr/bin/env python3
"""测量一次解读要等多久（开发期工具，不属于运行时依赖）。

为什么需要这个工具
------------------
"生成太慢"是一个**只能实测**的问题，而它的两个变量都不在代码里：

    1. 层数 —— 章节按 `prior_sections` 分层，同层并发、层间串行，
       所以总时长 ≈ Σ(每一层最慢的那一节)，而不是"节数 × 单节 ÷ 并发度"。
    2. 模型 —— 同一节换模型能差三倍。而且**名字带 flash 不代表更快**：
       实测 `glm-4.5-flash` 与 `glm-4.6` 同为 27.6 秒，`glm-4.5-air` 只要 9.2 秒。

凭直觉调参会调错方向（例如去调大 MAX_CONCURRENCY —— 层内本来就只有
两三节，上限 4 早就够，层间串行才是瓶颈）。所以这里把测量做成可复现的：
换模型、改依赖图、改篇幅档之后，重跑一条命令就能看到是否真的快了。

测量方式
--------
走 CLI 的**生产代码路径**（settings → deps → 策略 → SectionGenerator），
只把主力档模型用环境变量换掉；报告 JSON 自带每节的 `elapsedMs` / `attempts` /
`usage`，所以能同时看到"单次调用多快"和"是否需要重试"。
刻意不做 any 内部 mock —— 数字必须来自真实调用。

用法::

    python tools/bench_latency.py                          # 默认对比 glm-4.6 与 glm-4.5-air
    python tools/bench_latency.py --models glm-4.6,glm-4.5-flash
    python tools/bench_latency.py --sections life_blueprint # 只测一节（省 token，约 5k/模型）
    python tools/bench_latency.py --length brief --no-terms # 观察篇幅与术语表的影响
    python tools/bench_latency.py --strategy skeleton_first

⚠️ 会**真实调用模型并计费**：一份完整报告约 3.5 万 token（6 节），
单节约 5 千 token。默认两个模型 = 约 8 万 token，请按需指定 `--models`。

凭据从环境变量或 `.env` 读取，与运行时优先级完全一致；密钥不会出现在任何输出里。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

__all__ = ["main"]

_TOOL_DIR = Path(__file__).resolve().parent
_MODULE_DIR = _TOOL_DIR.parent
_DEFAULT_PYTHON = _MODULE_DIR.parent / ".venv" / "bin" / "python"
_DEFAULT_CHART = "tests/fixtures/chart_female_hangzhou.json"
_DEFAULT_MODELS = ("glm-4.6", "glm-4.5-air")


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="测量 bazi-jiedu 的生成耗时（真实调用模型，会计费）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例：\n"
        "  python tools/bench_latency.py --sections life_blueprint\n"
        "  python tools/bench_latency.py --models glm-4.5-air\n",
    )
    parser.add_argument("--models", default=",".join(_DEFAULT_MODELS), help="逗号分隔的候选主力档型号")
    parser.add_argument("--chart", default=_DEFAULT_CHART, help="排盘结果 JSON（相对本模块目录）")
    parser.add_argument(
        "--sections",
        default="",
        help="只测这几节（逗号分隔）；留空 = 按 --audience 决定的整套章节集",
    )
    parser.add_argument("--audience", default="beginner", help="读者类型（决定用哪套章节集与语气）")
    parser.add_argument("--length", default="standard", choices=("brief", "standard", "detailed"))
    parser.add_argument("--strategy", default="sectioned", choices=("sectioned", "skeleton_first"))
    parser.add_argument("--no-terms", action="store_true", help="不生成术语表（减少输出量）")
    parser.add_argument("--no-verdicts", action="store_true", help="不生成逐条断语理由")
    parser.add_argument("--python", default=str(_DEFAULT_PYTHON), help="解释器路径（默认根级 .venv）")
    parser.add_argument("--out", default="", help="把原始报告 JSON 写到该目录，便于逐份复核内容")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出汇总（便于二次处理）")
    return parser.parse_args(argv)


def _run_one(model: str, args: argparse.Namespace) -> dict[str, Any]:
    """跑一次并汇总。返回的字典同时用于表格与 JSON 输出。"""
    env = dict(os.environ)
    env["PYTHONPATH"] = "src"
    env["BAZI_JIEDU_MODEL_FLAGSHIP"] = model
    cmd = [
        args.python, "-m", "bazi_jiedu", "read",
        "--chart", args.chart,
        "--audience", args.audience,
        "--length", args.length,
        "--strategy", args.strategy,
        "--no-cache",  # 缓存命中会让测量变成 0 秒，必须绕过
        "--quiet", "--format", "json",
    ]
    if args.sections:
        cmd += ["--sections", args.sections]
    if args.no_terms:
        cmd.append("--no-terms")
    if args.no_verdicts:
        cmd.append("--no-verdicts")

    started = time.monotonic()
    proc = subprocess.run(cmd, cwd=_MODULE_DIR, env=env, capture_output=True, text=True, check=False)
    wall = round(time.monotonic() - started, 1)

    row: dict[str, Any] = {"model": model, "wallSeconds": wall, "exitCode": proc.returncode}
    if args.out:
        target = Path(args.out)
        target.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        (target / f"{model}-{stamp}.json").write_text(proc.stdout, encoding="utf-8")

    if proc.stderr.strip():
        row["stderr"] = proc.stderr.strip()[-2000:]

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        row["error"] = "CLI 未返回可解析的 JSON（见 stderr）"
        return row

    sections = data.get("sections") or []
    row["sectionCount"] = len(sections)
    row["usable"] = sum(1 for s in sections if s.get("status") in ("ok", "partial"))
    row["retries"] = sum(max(0, int(s.get("attempts") or 1) - 1) for s in sections)
    row["warnings"] = sum(len(s.get("warnings") or []) for s in sections)
    row["promptTokens"] = sum(int((s.get("usage") or {}).get("promptTokens") or 0) for s in sections)
    row["completionTokens"] = sum(
        int((s.get("usage") or {}).get("completionTokens") or 0) for s in sections
    )
    row["sections"] = [
        {
            "key": s.get("key"),
            "status": s.get("status"),
            "elapsedMs": s.get("elapsedMs"),
            "attempts": s.get("attempts"),
            "completionTokens": (s.get("usage") or {}).get("completionTokens"),
            "warnings": list(s.get("warnings") or []),
        }
        for s in sections
    ]
    return row


def _print_table(rows: list[dict[str, Any]], args: argparse.Namespace) -> None:
    scope = args.sections or f"整套章节集（audience={args.audience}）"
    print(f"\n基准：{scope} / length={args.length} / strategy={args.strategy}")
    print(f"命盘：{args.chart}（逐节耗时取自报告 JSON 的 sections[].elapsedMs）\n")
    header = f"{'模型':<16}{'墙钟s':>7}{'可用节':>8}{'重试':>6}{'输入tok':>9}{'输出tok':>9}"
    print(header)
    print("-" * 62)
    for row in rows:
        if "error" in row:
            print(f"{row['model']:<16}{row['wallSeconds']:>7}   失败：{row['error']}")
            continue
        usable = f"{row['usable']}/{row['sectionCount']}"
        print(
            f"{row['model']:<16}{row['wallSeconds']:>7}{usable:>8}"
            f"{row['retries']:>6}{row['promptTokens']:>9}{row['completionTokens']:>9}"
        )
    print()
    for row in rows:
        if "error" in row or not row.get("sections"):
            continue
        print(f"── {row['model']} 逐节 ──")
        for s in row["sections"]:
            note = f"  告警{len(s['warnings'])}" if s["warnings"] else ""
            print(
                f"   · {str(s['key']):<18}{str(s['elapsedMs']):>7}ms"
                f"  尝试{s['attempts']}  {s['status']}{note}"
            )
        print()


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    if not models:
        print("未指定模型", file=sys.stderr)
        return 2
    if not Path(args.python).exists():
        print(
            f"解释器不存在：{args.python}\n"
            "先在仓库根目录执行 ./bootstrap.sh 建 .venv，或用 --python 指定。",
            file=sys.stderr,
        )
        return 2

    print(f"将依次测量 {len(models)} 个型号（真实调用、会计费）：{'、'.join(models)}")
    rows = [_run_one(model, args) for model in models]

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        _print_table(rows, args)

    return 0 if all("error" not in r for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
