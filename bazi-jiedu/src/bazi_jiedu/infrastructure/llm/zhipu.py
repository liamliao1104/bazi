"""智谱 GLM 适配器。

只做三件事：拼请求、发请求、把结果翻译成本项目的领域类型与异常。
**不做重试以外的任何业务判断** —— 提示词、校验、降级策略都在应用层。

## 重试责任的划分（重要）

传输层重试（本模块）与应用层重试（`SectionGenerator`）解决的是**不同**问题：

    | | 触发条件 | 手段 | 是否附加上下文 |
    |---|---|---|---|
    | 传输层 | 429 / 5xx / 连接失败 | 指数退避重发同一请求 | 否 |
    | 应用层 | 引用幻觉 / JSON 不可解析 / 字段缺失 | 带上具体错误重发 | 是 |

混在一起的代价：一次"引用下标写错"会被传输层白白重试三次，
烧掉三次 token 却修不好，最后仍然失败。所以这里**只**处理
429 与 5xx —— 这两类响应不计费，重试几乎零成本。

退避序列默认为 0.8s → 2.4s（带 ±25% 抖动）。抖动的意义是：
多个并发章节同时被限流时，错开重试时间，避免形成新的同步冲击。
"""

from __future__ import annotations

import json
import random
import time
from collections.abc import Callable, Mapping
from typing import Any, ClassVar, Final

from ...application.ports import LLMMessage, LLMRequest, LLMResponse
from ...domain.errors import (
    ConfigurationError,
    ContentBlockedError,
    JieduError,
    LLMResponseError,
    LLMUnavailableError,
)
from ...domain.models.report import Usage
from ..config import DEFAULT_BASE_URL, validate_api_key
from ..http import HttpStatusError, HttpTransportError, post_json

__all__ = ["ZhipuLLMProvider"]

# 智谱错误码 → 处置方式（2024—2025 版 v4 接口）
_AUTH_ERROR_CODES: Final[frozenset[str]] = frozenset({"1000", "1001", "1002", "1110", "1113"})
_MODEL_ERROR_CODES: Final[frozenset[str]] = frozenset({"1211", "1210"})
# 模型存在、但当前账号没开通（实测：HTTP 403 + code 1220，
# 例如 `glm-4.6-flash` 在未开通的账号上）。
#
# **必须与 `_AUTH_ERROR_CODES` 分开**，因为两者的 HTTP 状态码同为 403，
# 含义却完全相反：一个是"你的 Key 有问题"，另一个是"你的 Key 没问题，
# 是这个型号你还没开通"。合成一条报错会把排障引向错误方向 ——
# 用户会反复检查 Key、重新实名、联系客服，而真正要做的是换个型号。
_MODEL_ACCESS_ERROR_CODES: Final[frozenset[str]] = frozenset({"1220"})
_CONTENT_FILTER_CODES: Final[frozenset[str]] = frozenset({"1301"})
_BUSY_ERROR_CODES: Final[frozenset[str]] = frozenset({"1302", "1303", "1304", "1314"})
# 输入超长：重试也没用，换降级档同样超长，只能如实报告
_INPUT_TOO_LONG_CODES: Final[frozenset[str]] = frozenset({"1261"})


class ZhipuLLMProvider:
    """智谱 GLM 的 `LLMProvider` 实现。"""

    # 报告与 `/v1/meta` 里的出处标识。见 `MockLLMProvider.provider_id`
    # 处的说明：标识属于实现，不属于配置。
    provider_id: ClassVar[str] = "zhipu"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        transport_max_retries: int = 2,
        backoff_base: float = 0.8,
        backoff_factor: float = 3.0,
        jitter: float = 0.25,
        enable_thinking: bool | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ConfigurationError(
                "构造智谱客户端时未提供 API Key。"
                "请设置环境变量 BAZI_JIEDU_ZHIPU_API_KEY（参见 .env.example）。",
                detail={"envVar": "BAZI_JIEDU_ZHIPU_API_KEY"},
            )
        # 形态不对的 Key 在构造时就拦下。放到发请求时才炸会很难看：
        # `urllib` 抛的是 `'latin-1' codec can't encode characters ...`，
        # 而且会被当作"某一节生成失败"吞进报告，最终呈现为"部分成功"。
        # 这里是唯一还能说出"你的 Key 写错了"的位置。
        validate_api_key(api_key.strip())
        if not base_url.startswith(("http://", "https://")):
            raise ConfigurationError(
                f"base_url 非法：{base_url!r}", detail={"baseUrl": base_url}
            )

        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._max_retries = max(0, transport_max_retries)
        self._backoff_base = max(0.0, backoff_base)
        self._backoff_factor = max(1.0, backoff_factor)
        self._jitter = max(0.0, min(1.0, jitter))
        self._enable_thinking = enable_thinking
        # 注入 sleep 是为了让测试不必真的等 3 秒
        self._sleep: Callable[[float], None] = sleep or time.sleep
        # None 表示"还没试过"，避免每个请求都先撞一次 400
        self._json_mode_supported: bool | None = None

    # ---------------------------------------------------------------- 描述 --
    @property
    def endpoint(self) -> str:
        return f"{self._base_url}/chat/completions"

    def __repr__(self) -> str:  # pragma: no cover - 仅调试用
        # 刻意不打印 api_key
        return f"ZhipuLLMProvider(endpoint={self.endpoint!r})"

    # ---------------------------------------------------------------- 调用 --
    def ensure_ready(self) -> None:
        """构造时已经拦过：没有 Key 就根本造不出这个对象。

        所以这里不需要再检查一遍 —— 重复校验只会多出一条可能与构造函数
        分叉的报错文案。它存在的意义是让本类满足 `LLMProvider` 协议，
        从而让"提交前先问一句"这条规矩对所有实现都成立。
        """
        return

    def complete(self, request: LLMRequest) -> LLMResponse:
        started = time.monotonic()
        attempts_left = self._max_retries
        used_attempts = 0
        json_mode = (
            request.json_mode if self._json_mode_supported is None else self._json_mode_supported
        )

        while True:
            used_attempts += 1
            try:
                data = post_json(
                    self.endpoint,
                    self._build_payload(request, json_mode=json_mode),
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Accept-Language": "zh-CN",
                    },
                    timeout=request.timeout,
                )
            except HttpStatusError as exc:
                # 少数网关/型号不支持 response_format，一次 400 之后就永久降级，
                # 避免每个章节都白撞一次
                if json_mode and _looks_like_unsupported_json_mode(exc):
                    self._json_mode_supported = False
                    json_mode = False
                    continue

                error = _translate_status(exc, model=request.model)
                if isinstance(error, LLMUnavailableError) and attempts_left > 0:
                    attempts_left -= 1
                    self._wait(self._max_retries - attempts_left)
                    continue
                raise error from exc
            except HttpTransportError as exc:
                if attempts_left > 0:
                    attempts_left -= 1
                    self._wait(self._max_retries - attempts_left)
                    continue
                raise LLMUnavailableError(
                    f"无法访问模型接口：{exc}",
                    detail={"endpoint": self.endpoint, "attempts": used_attempts},
                ) from exc

            if self._json_mode_supported is None:
                self._json_mode_supported = json_mode
            return self._parse(data, request, started, json_mode=json_mode, attempts=used_attempts)

    # ---------------------------------------------------------------- 内部 --
    def _build_payload(self, request: LLMRequest, *, json_mode: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [_message_payload(m) for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": False,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if self._enable_thinking is not None:
            # GLM-4.5/4.6 的思维链开关。关闭可显著降本提速，
            # 但结构化任务里思维链对"依据→推理"的连贯性有正贡献，
            # 因此默认不下发（沿用账号侧默认），需要时用环境变量显式控制。
            payload["thinking"] = {"type": "enabled" if self._enable_thinking else "disabled"}
        return payload

    def _parse(
        self,
        data: Mapping[str, Any],
        request: LLMRequest,
        started: float,
        *,
        json_mode: bool,
        attempts: int,
    ) -> LLMResponse:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMResponseError(
                "模型未返回任何候选结果",
                detail={"model": request.model, "requestId": data.get("id")},
            )

        first = choices[0] if isinstance(choices[0], Mapping) else {}
        message = first.get("message")
        message = message if isinstance(message, Mapping) else {}
        text = _extract_text(message)

        if not text.strip():
            if _looks_like_thinking_only(message):
                # 报错文案必须点出**两个**原因，而且按可能性排序。
                #
                # 这里原先只写"请把 BAZI_JIEDU_ENABLE_THINKING 设为 false"。
                # 实测下来那是次要原因：真正的常见原因是**思维链把 max_tokens
                # 吃光了**（`finish_reason=length`），正文根本没轮到生成。
                # 同一个 `glm-4.6` 调用，`max_tokens=48` 时只拿到思维链，
                # `max_tokens=512` 时正文正常返回 —— 关掉 thinking 只是绕开，
                # 不是修复。
                #
                # 只给一个次要方案，会让人把 `max_tokens` 调小、把 thinking 关掉，
                # 结果是报告质量下降却仍偶发失败。所以两个方案都给，
                # 并把 `finish_reason` 一并带出，让排障的人不用猜是哪种。
                finish = first.get("finish_reason")
                hint = (
                    "多半是思维链占满了 max_tokens（finish_reason=length），正文没轮到生成："
                    "请调大 BAZI_JIEDU_MAX_TOKENS；"
                    "若想彻底避开思维链开销，可把 BAZI_JIEDU_ENABLE_THINKING 设为 false。"
                )
                if finish != "length":
                    hint = (
                        "请先提高 BAZI_JIEDU_MAX_TOKENS；"
                        "也可以把 BAZI_JIEDU_ENABLE_THINKING 设为 false 彻底避开思维链。"
                    )
                raise LLMResponseError(
                    "模型只返回了思维链内容（reasoning_content），没有返回正文。" + hint,
                    detail={
                        "model": request.model,
                        "finishReason": finish,
                        "maxTokens": request.max_tokens,
                    },
                )
            raise LLMResponseError(
                "模型返回的正文为空",
                detail={"model": request.model, "finishReason": first.get("finish_reason")},
            )

        return LLMResponse(
            text=text,
            model=str(data.get("model") or request.model),
            usage=_extract_usage(data.get("usage")),
            latency_ms=int((time.monotonic() - started) * 1000),
            finish_reason=_opt_str(first.get("finish_reason")),
            raw={
                "requestId": _opt_str(data.get("id")),
                "jsonMode": json_mode,
                "transportAttempts": attempts,
            },
        )

    def _wait(self, index: int) -> None:
        delay = self._backoff_base * (self._backoff_factor**index)
        if self._jitter:
            delay *= 1.0 + random.uniform(-self._jitter, self._jitter)
        if delay > 0:
            self._sleep(delay)


# --------------------------------------------------------------------------- #
# 纯函数辅助（便于单测，不依赖实例状态）
# --------------------------------------------------------------------------- #

def _message_payload(message: LLMMessage) -> dict[str, str]:
    return {"role": message.role, "content": message.content}


def _looks_like_unsupported_json_mode(exc: HttpStatusError) -> bool:
    if exc.status != 400:
        return False
    body = exc.body.lower()
    return "response_format" in body or "json_object" in body


def _looks_like_thinking_only(message: Mapping[str, Any]) -> bool:
    reasoning = message.get("reasoning_content")
    return isinstance(reasoning, str) and bool(reasoning.strip())


def _extract_text(message: Mapping[str, Any]) -> str:
    """从 message 中取正文。

    兼容三种形态：字符串、内容块数组（部分网关）、纯思维链。
    """
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for part in content:
            if isinstance(part, Mapping) and isinstance(part.get("text"), str):
                chunks.append(part["text"])
            elif isinstance(part, str):
                chunks.append(part)
        return "".join(chunks)
    return ""


def _extract_usage(raw: Any) -> Usage:
    if not isinstance(raw, Mapping):
        return Usage()
    prompt = _as_int(raw.get("prompt_tokens"))
    completion = _as_int(raw.get("completion_tokens"))
    total = _as_int(raw.get("total_tokens")) or (prompt + completion)
    return Usage(prompt_tokens=prompt, completion_tokens=completion, total_tokens=total)


def _as_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return 0


def _opt_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _translate_status(exc: HttpStatusError, *, model: str) -> JieduError:
    """把 HTTP 状态与智谱错误码翻译成领域异常。

    顺序很讲究：先看**响应体里的业务错误码**，再看 HTTP 状态码。
    智谱对限流、余额不足、内容拦截都统一用 4xx 承载，
    只看状态码会把"余额不足"误判成可重试，让服务白转几次才失败。
    """
    code = _extract_error_code(exc.body)
    # 上游报错自带句末标点（"您无权访问glm-4.6-flash。"），而我们下面还要接一句话。
    # 不剥掉就会拼出 "…glm-4.6-flash。。请检查…" —— 出现在用户会看到的报错里。
    message = _strip_tail(_extract_error_message(exc.body) or exc.body.strip())
    detail: dict[str, Any] = {
        "status": exc.status,
        "model": model,
        "providerCode": code,
        "providerMessage": message,
    }

    # 顺序上必须在 `exc.status in (401, 403)` 之前：
    # 1220 的状态码就是 403，先判状态就永远轮不到这条。
    if code in _MODEL_ACCESS_ERROR_CODES:
        return ConfigurationError(
            f"当前账号无权访问该模型（{code}）：{message}。"
            "请在模型服务控制台开通该型号，或改用账号已开通的型号"
            "（用 tools/probe_models.py 探测）。",
            detail=detail,
        )
    if code in _AUTH_ERROR_CODES or exc.status in (401, 403):
        return ConfigurationError(
            f"智谱接口拒绝鉴权（{code or exc.status}）：{message}。"
            "请检查 API Key 是否有效、账户是否已实名与充值。",
            detail=detail,
        )
    if code in _MODEL_ERROR_CODES:
        return ConfigurationError(
            f"模型不可用（{code}）：{message}。请用 tools/probe_models.py 确认账号可用的型号。",
            detail=detail,
        )
    if code in _CONTENT_FILTER_CODES:
        return ContentBlockedError(
            f"上游内容安全拦截：{message}", detail=detail
        )
    if code in _INPUT_TOO_LONG_CODES:
        return LLMResponseError(
            f"输入超出模型上下文上限：{message}。本节可尝试精简事实清单或改用更长上下文的型号。",
            detail=detail,
        )
    if code in _BUSY_ERROR_CODES or exc.retryable:
        return LLMUnavailableError(
            f"模型服务暂时不可用（{code or exc.status}）：{message}", detail=detail
        )
    return LLMResponseError(
        f"模型接口返回错误（{code or exc.status}）：{message}", detail=detail
    )


def _strip_tail(text: str) -> str:
    """去掉上游文案末尾的句末标点，便于我们接自己的句子。

    只剥一层，且只剥中英文句号与省略号 —— 问号、叹号是有信息的语气，
    剥掉反而改变了原话的意思，宁可留着重复。
    """
    stripped = text.rstrip()
    while stripped.endswith(("。", ".", "…")):
        stripped = stripped[:-1].rstrip()
    return stripped or text.strip()


def _extract_error_code(body: str) -> str:
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return ""
    if not isinstance(data, Mapping):
        return ""
    error = data.get("error")
    if isinstance(error, Mapping):
        raw = error.get("code")
        if raw is not None:
            return str(raw)
    raw = data.get("code")
    return "" if raw is None else str(raw)


def _extract_error_message(body: str) -> str:
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return ""
    if not isinstance(data, Mapping):
        return ""
    error = data.get("error")
    if isinstance(error, Mapping):
        raw = error.get("message")
        if isinstance(raw, str):
            return raw
    raw = data.get("message")
    return raw if isinstance(raw, str) else ""
