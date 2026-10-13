#!/usr/bin/env python3
"""探测当前账号实际可用的模型型号（开发期工具，不属于运行时依赖）。

为什么需要这个工具
------------------
`glm-4.6` 能用，不代表 `glm-4.6-flash` 也能用 —— 后者需要单独开通，
未开通时返回 **HTTP 403 + code 1220「您无权访问」**。而 `403` 同时也是
"Key 无效"的状态码，于是配置写错时的现象是：

    主力档正常生成 → 主力档偶发失败 → 切降级档 → 降级档 403
    → 报错说"请检查 API Key 是否有效"

排障方向完全反了：Key 一直是好的，只是那个型号没开通。而这个错误
**要到主力档真正失败的那一刻才会暴露** —— 最差的暴露时机。

所以默认降级档必须是"开箱就能跑"的型号，而"哪个型号开箱能跑"
随账号而异，只能探。

为什么是"逐个探"而不是"先列清单"
--------------------------------
智谱开放平台没有公开的模型列表接口。更要紧的是，"有哪些型号存在"
和"你的账号能用哪些型号"是两个问题，而后者才是配置时要回答的。
所以这里直接对候选型号各发一次最小请求，按响应分类 ——
这也是**唯一一条真实走通的路径**：它用的就是生成报告时的那个端点。

探测请求刻意做到最小：`max_tokens=16`、单轮对话、不传 `thinking`。
**只看 HTTP 状态与错误码，不看返回内容** —— 上下文被截断、
只返回了思维链，都只说明"这次请求太短"，不说明"账号不能用这个型号"。

用法::

    python tools/probe_models.py                        # 探内置候选清单
    python tools/probe_models.py --models glm-4.6,glm-4.5-flash
    python tools/probe_models.py --json                 # 机器可读

退出码：0 表示**当前配置的主力档与降级档都可用**（可当作部署前的自检），
1 表示有配置项不可用或一个型号都探不通。

凭据从环境变量或 `.env` 读取，与运行时的优先级完全一致
（真实环境变量压过 `.env`）。密钥本身**不会**出现在任何输出里。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Final

# 允许直接以 `python tools/probe_models.py` 运行（无需先 pip install）
_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from bazi_jiedu.domain.errors import ConfigurationError  # noqa: E402
from bazi_jiedu.infrastructure.config import ENV_PREFIX, Settings  # noqa: E402
from bazi_jiedu.infrastructure.http import (  # noqa: E402
    HttpStatusError,
    HttpTransportError,
    post_json,
)

# --------------------------------------------------------------------------- #
# 候选清单
# --------------------------------------------------------------------------- #
#
# 型号名迭代很快，这份清单**注定会过时**，所以它只是"起点"而不是"真源"：
# 真源是模型服务控制台里列出的、你账号已开通的型号。控制台里看到的
# 型号可以直接 `--models a,b,c` 传进来。
#
# 排序有意图：先探常见的主力档，再探轻量档，最后探较老的型号 ——
# 输出是按探测顺序排列的，"第一个可用的轻量型号"通常就是合适的降级档。
DEFAULT_CANDIDATES: Final[tuple[str, ...]] = (
    "glm-4.6",
    "glm-4.6-flash",
    "glm-4.5",
    "glm-4.5-flash",
    "glm-4.5-air",
    "glm-4-plus",
    "glm-4-flash",
    "glm-4-air",
    "glm-4-long",
    "glm-4",
)

# 与 `zhipu.py` 的 `_AUTH_ERROR_CODES` 同源。这里**故意重复一份**而不是
# import：本工具要在"代码本身可能有问题"的场景下仍然可用（比如怀疑
# 错误码翻译有误时），从被测物里取判定依据会让它失去这个用途。
_AUTH_ERROR_CODES: Final[frozenset[str]] = frozenset({"1000", "1001", "1002", "1110", "1113"})
_MODEL_ACCESS_ERROR_CODES: Final[frozenset[str]] = frozenset({"1220"})
_MODEL_ERROR_CODES: Final[frozenset[str]] = frozenset({"1211", "1210"})

# 分类结果。`usable` 是唯一会拿来推荐的值。
USABLE: Final[str] = "usable"
NOT_PROVISIONED: Final[str] = "not_provisioned"
UNKNOWN_MODEL: Final[str] = "unknown_model"
AUTH_FAILED: Final[str] = "auth_failed"
RATE_LIMITED: Final[str] = "rate_limited"
OTHER_ERROR: Final[str] = "other_error"
UNREACHABLE: Final[str] = "unreachable"

_LABELS: Final[dict[str, str]] = {
    USABLE: "✅ 可用",
    NOT_PROVISIONED: "⛔ 未开通",
    UNKNOWN_MODEL: "⛔ 无此型号",
    AUTH_FAILED: "⛔ 凭据无效",
    RATE_LIMITED: "⚠️  限流",
    OTHER_ERROR: "❓ 其他错误",
    UNREACHABLE: "🌐 网络不通",
}

# 这些分类说明"请求本身是通的"，只是被上游拒绝了 —— 用来区分
# "一个型号都探不通"（多半是网络/凭据问题）与"型号没开通"。
_TRANSPORT_OK: Final[frozenset[str]] = frozenset(
    {USABLE, NOT_PROVISIONED, UNKNOWN_MODEL, AUTH_FAILED, RATE_LIMITED, OTHER_ERROR}
)

# 可以放心写进配置的两个状态。限流是**临时**的，与"没开通"性质完全不同：
# 看到限流就把型号换掉，等于因为一次堵车而弃用一条路。
# 但要在报告里如实标出来，否则用户会以为那次探测是干净的。
_OK_STATES: Final[frozenset[str]] = frozenset({USABLE, RATE_LIMITED})


# --------------------------------------------------------------------------- #
# 单次探测
# --------------------------------------------------------------------------- #


def _error_code(body: str) -> str:
    """从错误响应体里取出上游错误码，取不到就返回空串。

    响应体不保证是 JSON（网关的 502 页面、代理的 HTML 错误页都会到这里），
    所以解析失败必须被吞掉，而不是把工具本身炸掉。
    """
    try:
        parsed = json.loads(body)
    except (ValueError, TypeError):
        return ""
    if not isinstance(parsed, dict):
        return ""
    error = parsed.get("error")
    if isinstance(error, dict):
        code = error.get("code")
        if code is not None:
            return str(code)
    code = parsed.get("code")
    return "" if code is None else str(code)


def _error_message(body: str) -> str:
    """尽量给出一句人话的错误说明，给不出就用原始响应体（截断）。"""
    try:
        parsed = json.loads(body)
    except (ValueError, TypeError):
        return body.strip()[:160] or "（响应体为空）"
    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])[:160]
        if parsed.get("message"):
            return str(parsed["message"])[:160]
    return body.strip()[:160] or "（响应体为空）"


def probe_one(settings: Settings, model: str, *, timeout: float) -> dict[str, Any]:
    """对单个型号发一次最小请求，返回分类结果。**不抛异常。**"""
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 16,
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {settings.api_key}",
        "Content-Type": "application/json; charset=utf-8",
    }

    try:
        post_json(
            f"{settings.base_url}/chat/completions",
            payload,
            headers=headers,
            timeout=timeout,
        )
    except HttpStatusError as exc:
        code = _error_code(exc.body)
        message = _error_message(exc.body)
        if code in _MODEL_ACCESS_ERROR_CODES:
            return {
                "model": model,
                "result": NOT_PROVISIONED,
                "httpStatus": exc.status,
                "code": code,
                "message": message,
                "advice": "需在模型服务控制台单独开通该型号，或改用一个已开通的型号",
            }
        if code in _MODEL_ERROR_CODES or exc.status == 404:
            return {
                "model": model,
                "result": UNKNOWN_MODEL,
                "httpStatus": exc.status,
                "code": code,
                "message": message,
                "advice": "型号名写错了，或该型号已下线",
            }
        if code in _AUTH_ERROR_CODES or (not code and exc.status in (401, 403)):
            return {
                "model": model,
                "result": AUTH_FAILED,
                "httpStatus": exc.status,
                "code": code,
                "message": message,
                "advice": "Key 本身有问题（不是型号问题）—— 检查是否有效、账户是否已实名",
            }
        if exc.status == 429:
            return {
                "model": model,
                "result": RATE_LIMITED,
                "httpStatus": exc.status,
                "code": code,
                "message": message,
                "advice": "型号可用，只是此刻被限流 —— 稍后重试即可，可以放心写入配置",
            }
        return {
            "model": model,
            "result": OTHER_ERROR,
            "httpStatus": exc.status,
            "code": code,
            "message": message,
            "advice": "需要人工判断：把 message 原文拿去看上游文档",
        }
    except HttpTransportError as exc:
        return {
            "model": model,
            "result": UNREACHABLE,
            "httpStatus": None,
            "code": "",
            "message": str(exc)[:160],
            "advice": f"连不上 {settings.base_url} —— 检查网络、代理或 BASE_URL 配置",
        }

    # 走到这里说明 HTTP 层成功了。**刻意不看内容是否为空** ——
    # 16 个 token 的预算下内容很可能被思维链吃光，但那说明的是
    # "这次请求太短"，不是"账号不能用这个型号"。
    return {
        "model": model,
        "result": USABLE,
        "httpStatus": 200,
        "code": "",
        "message": "",
        "advice": "",
    }


# --------------------------------------------------------------------------- #
# 输出
# --------------------------------------------------------------------------- #


def _print_report(
    settings: Settings,
    results: list[dict[str, Any]],
    *,
    key_source: str,
) -> None:
    width = max((len(r["model"]) for r in results), default=12)
    print("探测智谱账号可用型号")
    print(f"  基准地址：{settings.base_url}")
    print(f"  凭据来源：{key_source}（内容不显示）")
    print()
    print(f"  {'型号':<{width}}  {'结果':<10} 说明")
    print(f"  {'-' * width}  {'-' * 10}  {'-' * 40}")
    for item in results:
        label = _LABELS[item["result"]]
        note = item["message"] or item["advice"]
        if item["result"] == USABLE:
            note = ""
        print(f"  {item['model']:<{width}}  {label:<10} {note}")
    print()

    by_model = {r["model"]: r["result"] for r in results}
    print("当前配置")
    for role, name in (("主力档", settings.flagship_model), ("降级档", settings.fallback_model)):
        state = by_model.get(name)
        if state is None:
            mark, note = "❔ 未探测", "（不在本次候选清单里，加 --models 一并探）"
        elif state in _OK_STATES:
            mark, note = "✅ 可用", ""
        else:
            mark, note = "⛔ 不可用", f"（{_LABELS[state]}）"
        print(f"  {role}  {name:<{width}}  {mark} {note}")
    print()


def _recommend(results: list[dict[str, Any]]) -> tuple[str, str]:
    """给出 (主力档, 降级档) 建议。取不到时返回空串。"""
    usable = [r["model"] for r in results if r["result"] in _OK_STATES]
    if not usable:
        return "", ""
    # 主力档取清单里第一个可用的（清单按"先主力后轻量"排过序）；
    # 降级档取**不同于主力档的最后一个可用的** —— 清单尾部是轻量档。
    flagship = usable[0]
    others = [m for m in usable if m != flagship]
    fallback = others[-1] if others else ""
    return flagship, fallback


def _key_source() -> str:
    """说清凭据是从哪来的 —— 排障时"我改了 .env 怎么没生效"是最常见的问题。

    只报来源，**不报内容、也不报长度**：长度足以缩小暴力破解空间，
    而这个提示会出现在终端回滚缓冲和 CI 日志里。
    """
    if os.environ.get(f"{ENV_PREFIX}ZHIPU_API_KEY"):
        return "环境变量（优先级高于 .env）"
    return ".env"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="probe_models",
        description="逐个探测当前账号可用的模型型号（只发最小请求，不改任何配置）",
    )
    parser.add_argument(
        "--models",
        help="逗号分隔的候选型号；不指定则用内置清单。"
        "建议把模型服务控制台里列出的型号直接粘进来 —— 那才是真源",
    )
    parser.add_argument("--timeout", type=float, default=30.0, help="单次请求超时秒数（默认 30）")
    parser.add_argument("--json", action="store_true", help="输出 JSON，便于脚本消费")
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env(require_api_key=True)
    except ConfigurationError as exc:
        print(f"配置有误，无法探测：{exc}", file=sys.stderr)
        return 1

    models = (
        [m.strip() for m in args.models.split(",") if m.strip()]
        if args.models
        else list(DEFAULT_CANDIDATES)
    )

    # 当前配置的两个型号**一定**要探 —— 哪怕没写进候选清单。
    # 否则工具会漏掉它最该回答的那个问题："我现在这套配置能用吗"。
    for name in (settings.flagship_model, settings.fallback_model):
        if name and name not in models:
            models.append(name)

    if not args.json:
        print(f"将探测 {len(models)} 个型号，每个发一次最小请求……\n")

    results = [probe_one(settings, name, timeout=args.timeout) for name in models]

    flagship, fallback = _recommend(results)
    by_model = {r["model"]: r["result"] for r in results}
    configured_ok = all(
        by_model.get(name) in _OK_STATES
        for name in (settings.flagship_model, settings.fallback_model)
        if name
    )
    transport_ok = any(r["result"] in _TRANSPORT_OK for r in results)

    if args.json:
        print(
            json.dumps(
                {
                    "baseUrl": settings.base_url,
                    "configured": {
                        "flagship": settings.flagship_model,
                        "fallback": settings.fallback_model,
                        "ok": configured_ok,
                    },
                    "recommended": {"flagship": flagship, "fallback": fallback},
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if configured_ok else 1

    _print_report(settings, results, key_source=_key_source())

    if not transport_ok:
        print("一个型号都没能问到 —— 这多半不是型号问题，先查网络与凭据。")
        return 1

    if configured_ok:
        print("当前配置可用，无需改动。")
        return 0

    if not flagship:
        print("候选清单里没有一个型号可用。请到模型服务控制台确认已开通哪些型号，")
        print("然后用 `--models a,b,c` 传进来重探。")
        return 1

    print("建议写入 .env：")
    print(f"BAZI_JIEDU_MODEL_FLAGSHIP={flagship}")
    if fallback:
        print(f"BAZI_JIEDU_MODEL_FALLBACK={fallback}")
    else:
        print("# 只探到一个可用型号，降级档留空会导致降级链失效 ——")
        print("# 请再开通一个轻量型号，例如 glm-4.5-flash，用于主力档失败时兜底。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
