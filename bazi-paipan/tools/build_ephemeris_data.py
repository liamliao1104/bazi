"""从 PyMeeus 的 VSOP87 / IAU1980 原始系数中，抽取并截断出本项目的精简数据表。

用法：
    python tools/build_ephemeris_data.py <PyMeeus 源码目录> <输出文件>

输出一份纯数据模块，不含任何计算逻辑，便于审阅与版本管理。
截断阈值按「在给定世纪范围内引入的误差上界」自动推导。
"""

from __future__ import annotations

import sys
from pathlib import Path

# 目标精度与适用世纪范围
MAX_T = 0.5             # 儒略千年；对应约公元 1500—2500 年
TARGET_ERR_RAD = 1e-7   # 目标误差上界（弧度），约 0.02 角秒，约 0.24 秒时刻误差
NUTATION_MIN_A = 50.0   # 章动项保留阈值（单位 1e-4 角秒 => 0.005 角秒）
A_SCALE = 1e-8          # VSOP87 系数单位：1e-8 弧度


def load_module_objects(path: Path, names: list[str]) -> dict:
    """从源码文件中提取顶层字面量赋值（避开 import 副作用）。"""
    src = path.read_text(encoding="utf-8")
    result: dict = {}
    for name in names:
        start = src.index(f"{name} = [")
        # 通过括号配平找到赋值结束位置
        depth = 0
        idx = src.index("[", start)
        for pos in range(idx, len(src)):
            if src[pos] == "[":
                depth += 1
            elif src[pos] == "]":
                depth -= 1
                if depth == 0:
                    end = pos + 1
                    break
        namespace: dict = {}
        exec(compile(src[start:end], name, "exec"), namespace)
        result[name] = namespace[name]
    return result


def truncate_series(
    series: list, order: int, max_t: float, target_err: float
) -> tuple[list, float]:
    """对第 order 级 VSOP87 序列做截断。

    截断准则是「被丢弃项的贡献总和不超过 target_err」，
    因此自最小项起累加，直到再加一项就会超标为止。
    这样可保证在整个适用世纪范围内误差有界。
    """
    ranked = sorted(series, key=lambda term: abs(term[0]), reverse=True)
    # 各项在该级下的最大贡献（弧度）
    contribs = [abs(term[0]) * A_SCALE * (max_t**order) for term in ranked]

    dropped_err = 0.0
    n_keep = len(ranked)
    for i in range(len(ranked) - 1, -1, -1):
        if dropped_err + contribs[i] > target_err:
            break
        dropped_err += contribs[i]
        n_keep = i

    kept = ranked[:n_keep]
    kept.sort(key=lambda term: abs(term[0]), reverse=True)
    return kept, dropped_err


def format_term(term: tuple[float, float, float]) -> str:
    a, b, c = term
    return f"    ({a!r}, {b!r}, {c!r}),"


def main() -> None:
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(1)

    src_dir = Path(sys.argv[1])
    out_path = Path(sys.argv[2])

    earth = load_module_objects(src_dir / "Earth.py", ["VSOP87_L"])
    coords = load_module_objects(
        src_dir / "Coordinates.py",
        ["NUTATION_ARG_TABLE", "NUTATION_SINE_COEF_TABLE"],
    )

    lines: list[str] = []
    lines.append('"""VSOP87D 地球轨道与 IAU1980 章动系数表（自动生成，请勿手工修改）。')
    lines.append("")
    lines.append("来源：Bretagnon & Francou, VSOP87D（地球，日心黄经 L 系列）")
    lines.append("      IAU 1980 章动理论（黄经章动 Δψ 项）")
    lines.append(f"截断策略：保留在 |t| <= {MAX_T} 儒略千年范围内")
    lines.append(f"          单级贡献总和超过 {TARGET_ERR_RAD} 弧度（约 0.0002 角秒）之前的所有项。")
    lines.append(f"          章动项保留振幅 >= {NUTATION_MIN_A}（单位 1e-4 角秒）。")
    lines.append("")
    lines.append("每个系数项为 (A, B, C)，含义：A * cos(B + C * t)")
    lines.append("  A 单位 1e-8 弧度，B 单位弧度，C 单位弧度/儒略千年")
    lines.append("")
    lines.append("生成脚本：tools/build_ephemeris_data.py")
    lines.append('"""')
    lines.append("")
    lines.append("from __future__ import annotations")
    lines.append("")
    lines.append("from typing import Final")
    lines.append("")

    total_err = 0.0
    lines.append("# --------------------------------------------------------------------------- #")
    lines.append("# 地球日心黄经 VSOP87D L 系列（L0 + L1*t + L2*t^2 + ... ，单位 1e-8 弧度）")
    lines.append("# --------------------------------------------------------------------------- #")
    lines.append("EARTH_HELIOCENTRIC_L: Final[tuple[tuple[tuple[float, float, float], ...], ...]] = (")
    for order, series in enumerate(earth["VSOP87_L"]):
        kept, err = truncate_series(series, order, MAX_T, TARGET_ERR_RAD)
        total_err += err
        lines.append(f"    # L{order}: 原始 {len(series)} 项，保留 {len(kept)} 项，理论误差 <= {err:.3e} rad")
        lines.append("    (")
        for term in kept:
            lines.append(format_term(term))
        lines.append("    ),")
    lines.append(")")
    lines.append("")

    arg_table = coords["NUTATION_ARG_TABLE"]
    sine_table = coords["NUTATION_SINE_COEF_TABLE"]

    nut_entries = []
    for i, args in enumerate(arg_table):
        a = sine_table[i][0]
        if abs(a) >= NUTATION_MIN_A:
            nut_entries.append((tuple(args), a))
    nut_entries.sort(key=lambda item: abs(item[1]), reverse=True)

    lines.append("# --------------------------------------------------------------------------- #")
    lines.append("# IAU1980 黄经章动 Δψ 系数")
    lines.append("# 每项为 ((d, m, mp, f, om), A)：Δψ += A * sin(d*D + m*M + mp*M' + f*F + om*Ω) / 10000")
    lines.append("# A 单位 1e-4 角秒，结果单位为角秒。")
    lines.append("# --------------------------------------------------------------------------- #")
    lines.append("NUTATION_LONGITUDE_TERMS: Final[tuple[tuple[tuple[int, ...], float], ...]] = (")
    for args, a in nut_entries:
        lines.append(f"    ({args!r}, {a!r}),")
    lines.append(")")
    lines.append("")

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"L 系列理论误差上界合计: {total_err:.3e} rad")
    print(f"章动保留项数: {len(nut_entries)} / {len(arg_table)}")
    print(f"已写出: {out_path}")


if __name__ == "__main__":
    main()
