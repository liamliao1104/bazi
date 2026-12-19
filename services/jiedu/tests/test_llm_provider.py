"""智谱适配器的单测。

## 为什么这个文件此前是空的，以及为什么现在必须补上

`ZhipuLLMProvider` 是全项目**唯一会发起网络请求**的组件，也是唯一一个
"配置写错、代码全对、测试全绿、线上全废"的地方。它此前没有任何测试 ——
后果在一次真实调用里暴露了：

  * 默认降级档 `glm-4.6-flash` 在真实账号上返回 403 + 1220，而 `1220`
    没有登记，被"状态码 403 = 鉴权失败"那条分支吞掉，于是报错说
    "请检查 API Key 是否有效" —— 方向完全反了。
  * `glm-4.6` 思维链默认开启，把 `max_tokens` 吃光后响应只剩
    `reasoning_content`。报错只提示"关掉 thinking"，而真正的原因
    （预算耗尽）一个字都没提。

两个都是**报错文案把人引向错误方向**的问题，而这类问题只会在
真实调用时出现 —— 除非有测试把它钉住。

## 怎么测

`post_json` 是模块级导入的函数，patch 掉它就能在不联网的前提下
走完 `complete()` 的完整路径（重试、降级、解析、翻译异常）。
"""

from __future__ import annotations

import json
import unittest
from typing import Any
from unittest import mock

from bazi_jiedu.application.ports import LLMMessage, LLMRequest
from bazi_jiedu.domain.errors import (
    ConfigurationError,
    LLMResponseError,
    LLMUnavailableError,
)
from bazi_jiedu.infrastructure.http import HttpStatusError, HttpTransportError
from bazi_jiedu.infrastructure.llm import zhipu

_KEY = "sk-UNIT-TEST-NEVER-REAL.deadbeef"


def _request(**overrides: Any) -> LLMRequest:
    payload: dict[str, Any] = {
        "messages": (LLMMessage(role="user", content="输出一个 JSON"),),
        "model": "glm-4.6",
        "max_tokens": 4096,
    }
    payload.update(overrides)
    return LLMRequest(**payload)


def _reply(message: dict[str, Any], *, finish: str = "stop", **extra: Any) -> dict[str, Any]:
    return {
        "id": "req-1",
        "model": "glm-4.6",
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        **extra,
    }


def _status_error(status: int, code: str, message: str) -> HttpStatusError:
    body = json.dumps({"error": {"code": code, "message": message}}, ensure_ascii=False)
    return HttpStatusError(status, body, "https://example.invalid/chat/completions")


class ProviderTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = zhipu.ZhipuLLMProvider(api_key=_KEY, sleep=lambda _s: None)

    def patch_post(self, *responses: Any) -> mock.MagicMock:
        """把 `post_json` 换成按顺序返回/抛出的假实现。"""
        fake = mock.MagicMock(side_effect=list(responses))
        patcher = mock.patch.object(zhipu, "post_json", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake


# --------------------------------------------------------------------------- #
# 思维链：报错文案必须指向真正的原因
# --------------------------------------------------------------------------- #

class TestThinkingOnlyFailure(ProviderTestCase):
    """响应只有 `reasoning_content` 时，报错要能被人照着修。"""

    def test_truncation_is_named_as_the_primary_cause(self) -> None:
        """`finish_reason=length` 时，首要原因是 max_tokens 被思维链耗尽。

        真实案例：`glm-4.6` 思维链默认开启，同一节 `standard` 篇幅下
        `completion_tokens=3583`（占满 4096 预算的 87%）。`detailed` 档
        必然截断，而截断后的响应就是这个形态。

        原先的文案只说"把 ENABLE_THINKING 设为 false" —— 那会把排障的人
        引向"关掉思维链"，而正确的第一反应是"预算给少了"。
        按错误提示去调小 max_tokens，只会让它更容易失败。
        """
        self.patch_post(
            _reply({"content": "", "reasoning_content": "让我先想想…"}, finish="length")
        )
        with self.assertRaises(LLMResponseError) as ctx:
            self.provider.complete(_request())
        message = ctx.exception.message
        self.assertIn("MAX_TOKENS", message, "首要原因应当是预算耗尽")
        self.assertIn("ENABLE_THINKING", message, "次要方案也要给出，供用户选择")
        self.assertLess(
            message.index("MAX_TOKENS"),
            message.index("ENABLE_THINKING"),
            "两个方案的先后顺序就是推荐顺序，不能颠倒",
        )
        detail = ctx.exception.detail or {}
        self.assertEqual(detail.get("finishReason"), "length")
        self.assertEqual(detail.get("maxTokens"), 4096)

    def test_non_length_finish_still_leads_with_the_budget(self) -> None:
        """没标 `length` 也不能只怪 thinking —— 预算依然是最常见的解释。"""
        self.patch_post(
            _reply({"content": "", "reasoning_content": "思考中"}, finish="stop")
        )
        with self.assertRaises(LLMResponseError) as ctx:
            self.provider.complete(_request())
        self.assertIn("MAX_TOKENS", ctx.exception.message)

    def test_empty_without_reasoning_is_a_different_error(self) -> None:
        """既没有正文也没有思维链，是另一回事，不该套用同一段提示。"""
        self.patch_post(_reply({"content": ""}))
        with self.assertRaises(LLMResponseError) as ctx:
            self.provider.complete(_request())
        self.assertIn("正文为空", ctx.exception.message)
        self.assertNotIn("MAX_TOKENS", ctx.exception.message)


# --------------------------------------------------------------------------- #
# 403 的两种含义：Key 坏了 vs 型号没开通
# --------------------------------------------------------------------------- #

class TestStatusTranslation(ProviderTestCase):
    """按错误码分类，而不是按 HTTP 状态码。

    实测：`glm-4.6-flash` 未开通时返回 **403 + code 1220**，
    而 Key 无效也走 403。只看状态码必然把两者混为一谈。
    """

    def test_model_not_entitled_is_not_blamed_on_the_key(self) -> None:
        """403 + 1220 = 型号没开通，不该让人去查 Key。

        这条守的是一个真实缺陷：1220 没有登记，落进了
        `exc.status in (401, 403)` 那条分支，报错说
        "请检查 API Key 是否有效、账户是否已实名与充值"。
        实际上 Key 完全正常，要做的是换个型号或去控制台开通。
        """
        self.patch_post(
            _status_error(403, "1220", "您无权访问glm-4.6-flash。")
        )
        with self.assertRaises(ConfigurationError) as ctx:
            self.provider.complete(_request())
        message = ctx.exception.message
        self.assertIn("1220", message)
        self.assertIn("无权访问", message)
        self.assertNotIn(
            "请检查 API Key",
            message,
            "型号未开通与 Key 无效是两件事，混在一起会把排障引向错误方向",
        )
        self.assertEqual((ctx.exception.detail or {}).get("providerCode"), "1220")

    def test_real_auth_failure_still_blames_the_key(self) -> None:
        """真·鉴权失败（1000/1001）的文案不能改成"换型号"。"""
        self.patch_post(_status_error(401, "1000", "认证失败"))
        with self.assertRaises(ConfigurationError) as ctx:
            self.provider.complete(_request())
        self.assertIn("API Key", ctx.exception.message)

    def test_missing_model_is_reported_as_a_model_problem(self) -> None:
        """1211 = 模型不存在（实测 HTTP 400），要区别于"没开通"。"""
        self.patch_post(_status_error(400, "1211", "模型不存在，请检查模型代码。"))
        with self.assertRaises(ConfigurationError) as ctx:
            self.provider.complete(_request())
        self.assertIn("模型不可用", ctx.exception.message)
        self.assertNotIn("无权访问", ctx.exception.message)

    def test_busy_code_is_retried_then_succeeds(self) -> None:
        """限流属于传输层问题，重试一次就能好，不该直接失败。"""
        fake = self.patch_post(
            _status_error(429, "1302", "当前并发过高"),
            _reply({"content": '{"ok":true}'}),
        )
        response = self.provider.complete(_request())
        self.assertEqual(fake.call_count, 2)
        self.assertEqual(response.raw.get("transportAttempts"), 2)

    def test_transport_failure_gives_up_after_the_retry_budget(self) -> None:
        """连不上就是上游不可用 —— 交给应用层决定要不要换降级档。"""
        provider = zhipu.ZhipuLLMProvider(
            api_key=_KEY, transport_max_retries=1, sleep=lambda _s: None
        )
        fake = mock.MagicMock(side_effect=HttpTransportError("连不上"))
        with mock.patch.object(zhipu, "post_json", fake), self.assertRaises(
            LLMUnavailableError
        ):
            provider.complete(_request())
        self.assertEqual(fake.call_count, 2, "首次 + 1 次重试")


# --------------------------------------------------------------------------- #
# json_mode 降级
# --------------------------------------------------------------------------- #

class TestJsonModeDowngrade(ProviderTestCase):
    def test_unsupported_json_mode_is_remembered_not_retried_forever(self) -> None:
        """某个型号不接受 `response_format` 时，只白撞一次，之后永久降级。

        不记住的话，6 个章节会各撞一次 400。撞一次是探路，撞六次是浪费。
        """
        fake = self.patch_post(
            _status_error(400, "1214", "不支持 response_format 参数"),
            _reply({"content": '{"ok":true}'}),
            _reply({"content": '{"ok":true}'}),
        )
        self.provider.complete(_request())          # 第一次：撞 400，重发
        self.provider.complete(_request())          # 第二次：直接不带该参数

        first_payload = fake.call_args_list[0].args[1]
        second_payload = fake.call_args_list[1].args[1]
        third_payload = fake.call_args_list[2].args[1]
        self.assertIn("response_format", first_payload)
        self.assertNotIn("response_format", second_payload)
        self.assertNotIn("response_format", third_payload, "降级应当被记住")
        self.assertEqual(fake.call_count, 3, "第二次请求不该再多撞一次 400")


# --------------------------------------------------------------------------- #
# 密钥纪律与响应解析
# --------------------------------------------------------------------------- #

class TestSecretsAndParsing(ProviderTestCase):
    def test_key_never_leaks_into_errors_or_repr(self) -> None:
        """密钥不得出现在 `repr`、异常文案或 detail 里。

        报错信息常常被原样写进日志、回给调用方、贴进工单。
        Key 一旦进了这些地方，就等于泄露。
        """
        self.assertNotIn(_KEY, repr(self.provider))

        self.patch_post(_status_error(401, "1000", "认证失败"))
        with self.assertRaises(ConfigurationError) as ctx:
            self.provider.complete(_request())
        blob = f"{ctx.exception.message}{ctx.exception.detail}"
        self.assertNotIn(_KEY, blob)
        self.assertNotIn(_KEY.split(".")[1], blob, "密钥片段同样不该出现")

    def test_payload_carries_the_configured_parameters(self) -> None:
        fake = self.patch_post(_reply({"content": '{"ok":true}'}))
        self.provider.complete(_request(temperature=0.2, max_tokens=1234))
        payload = fake.call_args_list[0].args[1]
        self.assertEqual(payload["temperature"], 0.2)
        self.assertEqual(payload["max_tokens"], 1234)
        self.assertIs(payload["stream"], False)

    def test_thinking_flag_is_only_sent_when_explicitly_configured(self) -> None:
        """三态语义：未设置就**不下发**这个字段。

        换成非智谱网关时该字段可能根本不存在，硬塞一个过去更糟。
        """
        fake = self.patch_post(
            _reply({"content": '{"ok":true}'}),
            _reply({"content": '{"ok":true}'}),
            _reply({"content": '{"ok":true}'}),
        )
        zhipu.ZhipuLLMProvider(api_key=_KEY, sleep=lambda _s: None).complete(_request())
        for flag in (False, True):
            zhipu.ZhipuLLMProvider(
                api_key=_KEY, enable_thinking=flag, sleep=lambda _s: None
            ).complete(_request())

        self.assertNotIn("thinking", fake.call_args_list[0].args[1])
        self.assertEqual(fake.call_args_list[1].args[1]["thinking"], {"type": "disabled"})
        self.assertEqual(fake.call_args_list[2].args[1]["thinking"], {"type": "enabled"})

    def test_usage_and_finish_reason_are_parsed(self) -> None:
        self.patch_post(_reply({"content": '{"ok":true}'}, finish="stop"))
        response = self.provider.complete(_request())
        self.assertEqual(response.text, '{"ok":true}')
        self.assertEqual(response.usage.total_tokens, 150)
        self.assertEqual(response.usage.prompt_tokens, 100)
        self.assertEqual(response.finish_reason, "stop")
        self.assertEqual(response.model, "glm-4.6")

    def test_content_blocks_are_joined(self) -> None:
        """部分网关把正文拆成内容块数组，也要能拼回来。

        智谱本身返回字符串，但兼容 OpenAI 协议的网关可能返回
        `[{"text": "..."}, ...]`。拼不回来就会被判成"正文为空"，
        而那是一个会触发整条降级链的失败。
        """
        self.patch_post(_reply({"content": [{"text": '{"ok"'}, {"text": ":true}"}]}))
        self.assertEqual(self.provider.complete(_request()).text, '{"ok":true}')

    def test_whitespace_only_content_is_treated_as_empty(self) -> None:
        """只有空白也是"没拿到正文"，不能当成有效输出放过去。"""
        self.patch_post(_reply({"content": "   \n\t "}))
        with self.assertRaises(LLMResponseError):
            self.provider.complete(_request())


if __name__ == "__main__":
    unittest.main()
