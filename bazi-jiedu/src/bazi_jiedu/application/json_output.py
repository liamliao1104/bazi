"""模型输出的 JSON 解析与修复。

放在应用层而不是基础设施层，是因为这属于"如何理解模型返回的文本"，
是用例的一部分，而不是"如何与某个厂商通信"。
放在基础设施层会让应用层反向依赖它，破坏分层。

解析采取**宽容读取、严格校验**的策略：

    宽容读取 —— 模型偶尔会用 ```json 包裹，或前后带一句客套话，
                这些都不该导致整节作废，能救就救
    严格校验 —— 但救回来之后必须过 validate 那一关，
                不能因为"能解析"就放过结构或引用错误

只做一次修复尝试，不做反复试探：如果连 JSON 都提不出来，
说明这次响应本身有问题，重试比硬猜更靠谱。
"""

from __future__ import annotations

import json
import re
from typing import Any, Final

from ..domain.errors import LLMResponseError

__all__ = ["parse_json_object", "extract_json_candidate", "looks_like_json"]

# 从整段文本里抠出最外层的花括号块。用贪婪匹配是有意的：
# 模型若在 JSON 前后加了说明，贪婪匹配能一次包住完整主体。
_JSON_BLOCK: Final[re.Pattern[str]] = re.compile(r"\{[\s\S]*\}")
_FENCE: Final[re.Pattern[str]] = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def looks_like_json(text: str) -> bool:
    stripped = text.strip()
    return stripped.startswith("{") and stripped.endswith("}")


def extract_json_candidate(text: str) -> str | None:
    """从可能带包裹的文本中提取 JSON 主体。"""
    if not text or not text.strip():
        return None

    stripped = _FENCE.sub("", text.strip())
    if looks_like_json(stripped):
        return stripped

    matched = _JSON_BLOCK.search(stripped)
    return matched.group(0) if matched else None


def parse_json_object(text: str) -> dict[str, Any]:
    """把模型输出解析为 JSON 对象。

    失败时抛 `LLMResponseError`，由调用方决定重试还是降级 ——
    **不在这一层做重试决策**，因为"要不要重试"取决于上下文
    （是引用错了还是模型挂了），只有调用方知道。
    """
    candidate = extract_json_candidate(text)
    if candidate is None:
        preview = (text or "").strip()[:160]
        raise LLMResponseError(
            f"模型输出中找不到 JSON 对象（前 160 字：{preview!r}）",
            detail={"preview": preview, "length": len(text or "")},
        )

    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError as first_error:
        repaired = _repair(candidate)
        if repaired is None:
            raise LLMResponseError(
                f"模型输出的 JSON 无法解析：{first_error.msg}（位置 {first_error.pos}）",
                detail={"error": first_error.msg, "pos": first_error.pos},
            ) from first_error
        try:
            parsed = json.loads(repaired)
        except json.JSONDecodeError as second_error:
            raise LLMResponseError(
                f"修复后仍无法解析：{second_error.msg}", detail={"error": second_error.msg}
            ) from second_error

    if not isinstance(parsed, dict):
        raise LLMResponseError(
            f"模型输出不是 JSON 对象，而是 {type(parsed).__name__}",
            detail={"receivedType": type(parsed).__name__},
        )
    return parsed


def _repair(text: str) -> str | None:
    """一次轻量修复尝试，针对最常见的三种瑕疵。

    刻意只做这三类保守修复：
        - 尾随逗号（模型很爱写）
        - 中文全角引号（偶尔出现在中文提示下）
        - 花括号被截断（输出超长被切断）
    不做更激进的语法重建 —— 猜出来的 JSON 比失败更危险，
    因为它会带着错误的语义一路流到报告里。
    """
    repaired = text

    repaired = re.sub(r",(\s*[}\]])", r"\1", repaired)
    repaired = repaired.replace("“", '"').replace("”", '"')

    opens = repaired.count("{") - repaired.count("}")
    if opens > 0:
        repaired = repaired.rstrip() + ("}" * opens)
        repaired = re.sub(r",(\s*[}\]])", r"\1", repaired)

    return repaired if repaired != text else None
