#!/usr/bin/env python3
"""节气精度验证脚本（开发期工具，不属于运行时依赖）。

把本项目 ``MeeusSolarTermProvider`` 算出的二十四节气时刻，与独立来源做交叉比对：

    A. 本项目            纯标准库：VSOP87D 截断级数 + IAU1980 章动 + ΔT 实测表
    B. 权威中文节气表    北京市文物局页面引自《中国天文年历》，北京时间
    C. JPL DE421         NASA 官方数值历表，经 Skyfield 求解（亚秒级参考实现）

C 是可选的最高可信基准：装了 ``skyfield`` 与 ``skyfield-data`` 就实时重算，
没装就退化为使用 ``tests/refdata.py`` 里固化的 JPL 参考值。

用法::

    python tools/verify_solar_terms.py                 # 默认验证 2024 年
    python tools/verify_solar_terms.py --year 2025     # 指定年份（仅与 JPL 比对）
    python tools/verify_solar_terms.py --tolerance 2   # 自定义判定阈值（秒）

退出码：0 表示通过（与 JPL 偏差均在阈值内），1 表示超阈值或数据缺失。

背景（为什么基准选 JPL 而不是中文节气表）
------------------------------------------
网络上流传的中文节气表普遍比 JPL 早约 14 秒，疑因采用了较旧的 ΔT 预测
或低精度太阳位置模型。若以那些数据为基准，会把本项目的正确实现误判为「偏慢」。
因此基准真值取 JPL 行星历表，中文节气表仅作参考对照。
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path
from typing import Any

# 允许直接以 `python tools/verify_solar_terms.py` 运行（无需先 pip install）
_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from bazi_paipan.domain.constants import SOLAR_TERM_LONGITUDE  # noqa: E402
from bazi_paipan.infrastructure.solar.provider import year_terms  # noqa: E402

BEIJING = dt.timedelta(hours=8)

# --------------------------------------------------------------------------- #
# 权威中文节气表（北京时间）。来源：北京市文物局《律吕调阳》页面，
# 数据引自《中国天文年历》。仅 2024 年有完整 24 项。
# 注意：本表系统性偏早约 14 秒，仅作参考，不作为判定基准。
# --------------------------------------------------------------------------- #
AUTHORITY_CN: dict[int, dict[str, tuple[int, int, int, int, int, int]]] = {
    2024: {
        "立春": (2024, 2, 4, 16, 26, 53),
        "雨水": (2024, 2, 19, 12, 12, 58),
        "惊蛰": (2024, 3, 5, 10, 22, 31),
        "春分": (2024, 3, 20, 11, 6, 12),
        "清明": (2024, 4, 4, 15, 2, 3),
        "谷雨": (2024, 4, 19, 21, 59, 33),
        "立夏": (2024, 5, 5, 8, 9, 51),
        "小满": (2024, 5, 20, 20, 59, 17),
        "芒种": (2024, 6, 5, 12, 9, 40),
        "夏至": (2024, 6, 21, 4, 50, 46),
        "小暑": (2024, 7, 6, 22, 19, 49),
        "大暑": (2024, 7, 22, 15, 44, 11),
        "立秋": (2024, 8, 7, 8, 9, 1),
        "处暑": (2024, 8, 22, 22, 54, 48),
        "白露": (2024, 9, 7, 11, 11, 6),
        "秋分": (2024, 9, 22, 20, 43, 27),
        "寒露": (2024, 10, 8, 2, 59, 43),
        "霜降": (2024, 10, 23, 6, 14, 32),
        "立冬": (2024, 11, 7, 6, 19, 49),
        "小雪": (2024, 11, 22, 3, 56, 16),
        "大雪": (2024, 12, 6, 23, 16, 47),
        "冬至": (2024, 12, 21, 17, 20, 20),
    },
}


# --------------------------------------------------------------------------- #
# 基准 C 之一：固化的 JPL 参考值（无需 skyfield 也能比对）
# --------------------------------------------------------------------------- #
def jpl_reference_bundled(year: int) -> dict[str, dt.datetime]:
    """从 tests/refdata.py 读取固化的 JPL DE421 参考值（北京时间）。"""
    tests_dir = Path(__file__).resolve().parent.parent / "tests"
    if str(tests_dir) not in sys.path:
        sys.path.insert(0, str(tests_dir))
    try:
        from refdata import JPL_SOLAR_TERMS_2024  # type: ignore[import-not-found]
    except ImportError:
        return {}
    if year != 2024:
        return {}
    return {
        name: dt.datetime(*parts) for name, parts in JPL_SOLAR_TERMS_2024.items()
    }


# --------------------------------------------------------------------------- #
# 基准 C 之二：实时用 Skyfield + JPL DE421 重算
# --------------------------------------------------------------------------- #
def jpl_live(year: int) -> dict[str, dt.datetime] | None:
    """用 Skyfield + JPL DE421 实时求解某年二十四节气（北京时间）。

    未安装 skyfield / skyfield-data 时返回 ``None``。
    """
    try:
        from skyfield import almanac
        from skyfield.api import Loader
        from skyfield_data import get_skyfield_data_path
    except ModuleNotFoundError:
        return None

    load = Loader(get_skyfield_data_path(), verbose=False)
    ts = load.timescale()
    eph = load("de421.bsp")
    earth, sun = eph["earth"], eph["sun"]

    def longitude(t: Any) -> Any:  # 太阳视黄经（黄道 of date，度）；t 可为标量或数组
        astrometric = earth.at(t).observe(sun).apparent()
        _, lon, _ = astrometric.ecliptic_latlon(epoch="date")
        return lon.degrees % 360.0

    def step(t: Any) -> Any:
        # 以 15 度为台阶做离散搜索：floor(lon/15) 每次跳变即一个节气
        return (longitude(t) // 15.0).astype(int) % 24

    step.step_days = 1.0  # 节气间隔约 15 天，1 天采样足够

    t0 = ts.utc(year - 1, 12, 1)
    t1 = ts.utc(year + 1, 1, 15)
    times, values = almanac.find_discrete(t0, t1, step)

    lon_to_name = {int(v): k for k, v in SOLAR_TERM_LONGITUDE.items()}
    result: dict[str, dt.datetime] = {}
    for t, v in zip(times, values, strict=True):
        name = lon_to_name.get(int(v) * 15)
        if name is None:
            continue
        # tz-aware -> naive，统一用「北京时间墙上时钟」语义
        bj = (t.utc_datetime() + BEIJING).replace(tzinfo=None)
        if bj.year == year:
            result[name] = bj
    return result


# --------------------------------------------------------------------------- #
# 比对
# --------------------------------------------------------------------------- #
def _fmt(moment: dt.datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _stats(diffs: list[float]) -> str:
    mean = sum(diffs) / len(diffs)
    return f"均值 {mean:+.2f}s  范围 [{min(diffs):+.1f}, {max(diffs):+.1f}]s"


def verify(year: int, tolerance: float) -> int:
    ours = {e.name: e.instant_utc + BEIJING for e in year_terms(year)}
    if len(ours) != 24:
        print(f"!! 本项目仅算出 {len(ours)} 个节气，期望 24 个", file=sys.stderr)
        return 1

    live = jpl_live(year)
    baseline = live if live else jpl_reference_bundled(year)
    baseline_label = (
        "Skyfield + JPL DE421（实时）" if live else "JPL DE421（refdata 固化值）"
    )
    authority = AUTHORITY_CN.get(year, {})

    print("=" * 92)
    print(f"{year} 年二十四节气：本项目 vs 权威中文节气表 vs JPL DE421")
    print("=" * 92)
    header = (
        f"{'节气':<4} {'本项目':<21} {'中文节气表':<21} {'JPL DE421':<21} "
        f"{'vs 中文表':>11} {'vs JPL':>9}"
    )
    print(header)
    print("-" * 92)

    diffs_cn: list[float] = []
    diffs_jpl: list[float] = []
    worst_name, worst_abs = "-", 0.0

    for name, event in ours.items():
        cn_txt = jpl_txt = "-"
        cn_txt_diff = jpl_txt_diff = "-"

        if name in authority:
            ref = dt.datetime(*authority[name])
            d = (event - ref).total_seconds()
            diffs_cn.append(d)
            cn_txt, cn_txt_diff = _fmt(ref), f"{d:+8.1f}s"

        if name in baseline:
            ref = baseline[name]
            d = (event - ref).total_seconds()
            diffs_jpl.append(d)
            jpl_txt, jpl_txt_diff = _fmt(ref), f"{d:+7.1f}s"
            if abs(d) > worst_abs:
                worst_name, worst_abs = name, abs(d)

        print(
            f"{name:<4} {_fmt(event):<21} {cn_txt:<21} {jpl_txt:<21} "
            f"{cn_txt_diff:>11} {jpl_txt_diff:>9}"
        )

    print("-" * 92)

    failed = False
    if diffs_cn:
        print(f"本项目 − 中文节气表（参考）  ： {_stats(diffs_cn)}")
    else:
        print(f"本项目 − 中文节气表（参考）  ： 无 {year} 年数据，跳过")

    if diffs_jpl:
        print(f"本项目 − JPL DE421（基准）   ： {_stats(diffs_jpl)}")
        print(f"最差单项：{worst_name} {worst_abs:.2f}s")
        verdict = "通过" if worst_abs <= tolerance else "未通过"
        print(f"判定：最大偏差 {worst_abs:.2f}s vs 阈值 {tolerance:.1f}s -> {verdict}")
        failed = worst_abs > tolerance
    else:
        print(f"本项目 − JPL DE421（基准）   ： 无基准数据（{baseline_label} 不可用）")
        print("提示：pip install \"bazi-paipan[verify]\" 可启用 Skyfield 实时求解")
        failed = True

    print("=" * 92)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="交叉验证二十四节气时刻精度",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--year", type=int, default=2024, help="待验证的年份")
    parser.add_argument(
        "--tolerance",
        type=float,
        default=3.0,
        help="与 JPL 基准的最大允许偏差（秒）",
    )
    args = parser.parse_args(argv)
    return verify(args.year, args.tolerance)


if __name__ == "__main__":
    sys.exit(main())
