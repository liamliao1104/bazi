"""WorkBuddy Skill 适配器。

把排盘能力封装成「一个 JSON 进、一个结果出」的工具函数，
便于被 Agent/Skill 直接调用，无需理解内部的领域模型。

三种使用方式：
    1. Python 内调用
           from bazi_paipan.interfaces.skill import run, describe
           result = run({"birthTime": "1990-05-20 14:30", "gender": "男", "city": "杭州"})

    2. 命令行（Skill 常用）
           python -m bazi_paipan.interfaces.skill --action cast --input '{"..."}'
           echo '{"birthTime":"..."}' | python -m bazi_paipan.interfaces.skill

    3. 直接作为 Agent 工具（`describe()` 返回工具描述，可写入 SKILL.md）
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from ...application.service import BaziService, create_default_service
from ..render import render_markdown, render_text

__all__ = ["run", "describe", "main", "render"]

_SERVICE: BaziService | None = None


def _service() -> BaziService:
    """进程内复用服务实例（城市库与分析器均只读，可安全共享）。"""
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = create_default_service()
    return _SERVICE


# --------------------------------------------------------------------------- #
# 工具描述
# --------------------------------------------------------------------------- #

TOOL_SCHEMA: dict[str, Any] = {
    "name": "bazi_chart",
    "description": (
        "八字排盘。输入出生时间、出生地与性别，返回四柱八字、真太阳时、"
        "起运与大运、流年，以及空亡、十神、藏干、纳音、十二长生、神煞等分析。"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "birthTime": {
                "type": "string",
                "description": "出生时间，如 1990-05-20 14:30（公历）",
            },
            "gender": {"type": "string", "description": "性别：男/女/male/female"},
            "city": {"type": "string", "description": "出生城市，如 杭州；与经纬度二选一"},
            "longitude": {"type": "number", "description": "出生地经度（东经为正），更精确"},
            "latitude": {"type": "number", "description": "出生地纬度（北纬为正）"},
            "timezoneOffset": {"type": "number", "description": "时区偏移（小时），默认 8"},
            "analyzers": {
                "type": "array",
                "items": {"type": "string"},
                "description": "只返回指定分析器结果，如 [\"kongWang\",\"shenSha\"]；缺省返回全部",
            },
            "options": {
                "type": "object",
                "description": "排盘口径选项",
                "properties": {
                    "useTrueSolarTime": {"type": "boolean", "description": "是否启用真太阳时"},
                    "lateZiNextDay": {"type": "boolean", "description": "晚子时是否日柱进位"},
                    "applyDst": {"type": "boolean", "description": "是否套用夏令时修正"},
                },
            },
            "format": {
                "type": "string",
                "enum": ["json", "text", "md"],
                "description": "返回格式，默认 json",
            },
        },
        "required": ["birthTime", "gender"],
    },
}

ANALYZER_SCHEMA: dict[str, Any] = {
    "name": "bazi_solar_terms",
    "description": "查询指定公历年的二十四节气精确时刻（太阳到达特定黄经的瞬间）。",
    "parameters": {
        "type": "object",
        "properties": {
            "year": {"type": "integer", "description": "公历年，如 2024"},
            "tz": {"type": "number", "description": "输出时区偏移（小时），默认 8"},
        },
        "required": ["year"],
    },
}


def describe() -> dict[str, Any]:
    """返回可供 Agent 注册的工具描述。"""
    return {
        "tools": [TOOL_SCHEMA, ANALYZER_SCHEMA],
        "analyzers": list(_service().analyzer_registry.available()),
    }


# --------------------------------------------------------------------------- #
# 工具实现
# --------------------------------------------------------------------------- #

def run(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Skill 主入口：执行排盘。

    :param payload: 至少包含 birthTime 与 gender
    :return: 统一结构的结果字典（含 `ok` 字段便于 Agent 判断）
    """
    data = dict(payload)
    fmt = str(data.pop("format", "json")).lower()

    try:
        request_payload = {k: v for k, v in data.items() if k != "format"}
        result = _service().cast_dict(request_payload)
    except Exception as exc:  # noqa: BLE001 - 工具需要把错误结构化返回给 Agent
        return {
            "ok": False,
            "error": {
                "type": type(exc).__name__,
                "code": getattr(exc, "code", "UNKNOWN"),
                "message": str(exc),
                "detail": getattr(exc, "detail", {}),
            },
        }

    response: dict[str, Any] = {"ok": True, "format": fmt}
    if fmt == "json":
        response["data"] = result
    else:
        chart = _service().cast_mapping(data)
        response["text"] = render_text(chart) if fmt == "text" else render_markdown(chart)
        response["data"] = result
    return response


def render(payload: Mapping[str, Any], fmt: str = "md") -> str:
    """只取渲染后的文本（供 Agent 直接展示）。"""
    chart = _service().cast_mapping(dict(payload))
    return render_text(chart) if fmt == "text" else render_markdown(chart)


# --------------------------------------------------------------------------- #
# 命令行入口
# --------------------------------------------------------------------------- #

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bazi_paipan-skill",
        description="八字排盘 Skill 适配器（JSON in / JSON out）",
    )
    parser.add_argument("--action", choices=("cast", "solar-terms", "describe"),
                        default="cast", help="动作类型，默认 cast")
    parser.add_argument("--input", "-i", help="JSON 字符串输入；缺省则从 stdin 读取")
    parser.add_argument("--format", "-f", choices=("json", "text", "md"), default="json")
    parser.add_argument("--pretty", action="store_true", default=True,
                        help="JSON 美化输出（默认开启）")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.action == "describe":
        print(json.dumps(describe(), ensure_ascii=False, indent=2))
        return 0

    raw = args.input
    if raw is None:
        raw = sys.stdin.read().strip()
    if not raw:
        print(json.dumps({
            "ok": False,
            "error": {"code": "INVALID_BIRTH_INPUT", "message": "缺少输入：请用 --input 或 stdin 提供 JSON"},
        }, ensure_ascii=False, indent=2))
        return 2

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(json.dumps({
            "ok": False,
            "error": {"code": "INVALID_JSON", "message": f"JSON 解析失败: {exc}"},
        }, ensure_ascii=False, indent=2))
        return 2

    if not isinstance(payload, dict):
        print(json.dumps({
            "ok": False,
            "error": {"code": "INVALID_JSON", "message": "输入必须是 JSON 对象"},
        }, ensure_ascii=False, indent=2))
        return 2

    payload.setdefault("format", args.format)

    if args.action == "solar-terms":
        from datetime import timedelta

        from ...domain.constants import SOLAR_TERM_LONGITUDE
        from ...infrastructure.solar.provider import year_terms

        year = int(payload.get("year") or 2024)
        tz = float(payload.get("tz") or 8)
        items = []
        for event in year_terms(year):
            local = event.instant_utc + timedelta(hours=tz)
            items.append({
                "name": event.name,
                "longitude": SOLAR_TERM_LONGITUDE[event.name],
                "isJie": event.is_jie,
                "timeLocal": local.strftime("%Y-%m-%d %H:%M:%S"),
            })
        print(json.dumps({"ok": True, "year": year, "timezoneOffset": tz, "items": items},
                         ensure_ascii=False, indent=2))
        return 0

    result = run(payload)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
