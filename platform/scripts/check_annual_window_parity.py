#!/usr/bin/env python3
"""跨项目契约校验：近期流年窗口的两个定义必须一致。

两个后端完全解耦，jiedu 不 import paipan，因此「近期流年窗口」在两边各有一份数字：

    services/paipan  src/bazi_paipan/domain/calculators/luck_cycle.py
                     RECENT_ANNUAL_LOOKBACK / RECENT_ANNUAL_LOOKAHEAD
    services/jiedu   src/bazi_jiedu/domain/inference/luck.py
                     ANNUAL_WINDOW_LOOKBACK / ANNUAL_WINDOW_LOOKAHEAD

不一致的后果是两个服务口径不一，所以这里做成显式报错，而不是靠注释互相提醒。

用 ast 解析源码，不 import 两个包：不触发导入副作用，也不要求两个包已装进当前解释器。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

CHECKS: tuple[tuple[str, Path, str, str], ...] = (
    (
        "bazi-paipan",
        ROOT / "services/paipan/src/bazi_paipan/domain/calculators/luck_cycle.py",
        "RECENT_ANNUAL_LOOKBACK",
        "RECENT_ANNUAL_LOOKAHEAD",
    ),
    (
        "bazi-jiedu",
        ROOT / "services/jiedu/src/bazi_jiedu/domain/inference/luck.py",
        "ANNUAL_WINDOW_LOOKBACK",
        "ANNUAL_WINDOW_LOOKAHEAD",
    ),
)


class ParityError(Exception):
    """常量缺失或两处不一致。"""


def read_int_constants(path: Path, names: tuple[str, str]) -> tuple[int, int]:
    """从源码里读出两个整型常量。只认字面量赋值，不做表达式求值。"""
    if not path.is_file():
        raise ParityError(f"找不到文件：{path}")
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    found: dict[str, int] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [t for t in node.targets if isinstance(t, ast.Name)]
            value_node = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target]
            value_node = node.value
        else:
            continue

        if value_node is None:
            continue
        for target in targets:
            if target.id in names:
                try:
                    value = ast.literal_eval(value_node)
                except ValueError:
                    continue
                if isinstance(value, int):
                    found[target.id] = value

    missing = [name for name in names if name not in found]
    if missing:
        raise ParityError(f"{path.relative_to(ROOT)} 中找不到整型常量：{', '.join(missing)}")
    return found[names[0]], found[names[1]]


def main() -> int:
    print("近期流年窗口（跨项目契约校验）")
    baseline: tuple[int, int] | None = None
    mismatched: list[str] = []

    for project, path, lookback_name, lookahead_name in CHECKS:
        try:
            pair = read_int_constants(path, (lookback_name, lookahead_name))
        except ParityError as exc:
            print(f"  ✗ {project:14s} {exc}")
            mismatched.append(project)
            continue

        print(
            f"  · {project:14s} lookback={pair[0]}  lookahead={pair[1]}"
            f"  ({path.relative_to(ROOT)})"
        )
        if baseline is None:
            baseline = pair
        elif pair != baseline:
            mismatched.append(project)

    if baseline is None or mismatched:
        print(
            "\n✗ 近期流年窗口在两处不一致（或读不到）—— 两边必须取同一组数字。\n"
            "  services/paipan: src/bazi_paipan/domain/calculators/luck_cycle.py\n"
            "  services/jiedu:  src/bazi_jiedu/domain/inference/luck.py",
            file=sys.stderr,
        )
        return 1

    lookback, lookahead = baseline
    print(f"\n✓ 一致：lookback={lookback}、lookahead={lookahead}（span={lookback + lookahead + 1}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
