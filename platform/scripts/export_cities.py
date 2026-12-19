#!/usr/bin/env python3
"""从排盘后端导出城市库到前端，避免两份坐标手工维护。

用法：
    python platform/scripts/export_cities.py           # 重新生成 apps/web/src/data/cities.json
    python platform/scripts/export_cities.py --check   # 只校验，不写文件（供质量门使用）

唯一数据源是 services/paipan 的 CITY_DATA；--check 不一致时以非零退出码报错。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "services/paipan/src"
OUT = ROOT / "apps/web/src/data/cities.json"

sys.path.insert(0, str(SRC))
from bazi_paipan.infrastructure.geo.city_data import CITY_DATA  # noqa: E402


def build_cities() -> list[dict[str, object]]:
    cities: list[dict[str, object]] = []
    for raw in CITY_DATA.strip().splitlines():
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) < 5:
            continue
        name, region, alias, lon, lat = parts[:5]
        tz = float(parts[5]) if len(parts) > 5 and parts[5] else 8.0
        cities.append(
            {
                "name": name,
                "region": region,
                "aliases": [a for a in alias.split(",") if a],
                "longitude": float(lon),
                "latitude": float(lat),
                "timezoneOffset": tz,
            }
        )
    return cities


def main() -> int:
    cities = build_cities()
    payload = json.dumps(cities, ensure_ascii=False, indent=2) + "\n"

    if "--check" in sys.argv[1:]:
        if not OUT.is_file():
            print(f"✗ 前端城市库不存在：{OUT.relative_to(ROOT)}")
            return 1
        existing = OUT.read_text(encoding="utf-8")
        if existing != payload:
            print(f"✗ 前端城市库与后端不一致：{OUT.relative_to(ROOT)}")
            print("  请重跑：python platform/scripts/export_cities.py")
            return 1
        print(f"✓ 城市库一致：{len(cities)} 条")
        return 0

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(payload, encoding="utf-8")
    print(f"已生成：{OUT.relative_to(ROOT)}（{len(cities)} 条）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
