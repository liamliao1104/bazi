"""接口层：路由内核、渲染、配置装配、标准库 HTTP 适配器。

## 这一层为什么值得单独测

业务逻辑集中在 `router.handle` 一个纯函数里，适配器只负责"把 Response 写出去"。
所以这一层有两个不同的关注点：

- **内核**：状态码映射、路径归一化、导出、SSE —— 这些是契约，前端按它写代码；
- **适配器**：协议解析与写出这段薄代码有没有把内核的行为弄丢。

分开测的收益很明确：一旦线上行为与文档不符，测试会直接告诉你
**是内核错了还是适配器错了**，不用二分排查。

## 两条贯穿全层的断言

- `TestRouterKernel.test_every_error_code_has_a_status`：遍历领域层所有异常类，
  要求每一个都在 `ERROR_STATUS` 里有映射。少一个不会报错，只会静默变成 500。
- `TestRouterKernel.test_every_declared_endpoint_actually_routes`：遍历
  `ENDPOINTS`，要求每一条都真的落到处理逻辑。声明了却路由不到，
  比没声明更糟 —— 文档上有的端点是 404。
"""

from __future__ import annotations

import io
import json
import logging
import os
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request as URLRequest
from urllib.request import urlopen

import support
from bazi_jiedu.application.ports import LLMRequest, LLMResponse
from bazi_jiedu.domain.constants import (
    DEFAULT_AUDIENCE,
    SECTION_SETS,
    SUPPORTED_AUDIENCES,
)
from bazi_jiedu.domain.errors import JieduError, LLMUnavailableError
from bazi_jiedu.domain.models.report import SECTION_UNAVAILABLE, SectionResult
from bazi_jiedu.domain.sections import resolve_section_set
from bazi_jiedu.infrastructure import config
from bazi_jiedu.infrastructure.config import (
    ENV_PREFIX,
    Settings,
    load_env_file,
    missing_api_key_error,
)
from bazi_jiedu.infrastructure.llm.mock import MockLLMProvider
from bazi_jiedu.interfaces import skill as skill_entry  # noqa: F401 - 让它的异常类被枚举到
from bazi_jiedu.interfaces.api.router import ENDPOINTS, ERROR_STATUS, handle
from bazi_jiedu.interfaces.api.stdlib_server import MAX_BODY_BYTES, build_server
from bazi_jiedu.interfaces.render import to_html, to_markdown, to_plain_text

# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #

def _wait_until(predicate: Any, *, timeout: float = 10.0, what: str = "条件") -> None:
    """等到条件成立，或干脆失败。

    本套件里凡是"等一个后台状态"的地方都走它。不用 `sleep(固定时长)`：
    那个写法在慢机器上会偶发失败，在快机器上会白等 —— 两种都是坏结果。
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError(f"等待{what}超时（{timeout}s）")


def _error_code(response: Any) -> str:
    """从错误响应里取错误码。形状不对就直接炸，而不是返回一个假的。"""
    body = response.body
    assert isinstance(body, dict) and "error" in body, f"不是错误响应：{body!r}"
    return str(body["error"]["code"])


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    """把 SSE 文本拆成 (事件名, 数据) 列表。"""
    events: list[tuple[str, dict[str, Any]]] = []
    name = ""
    for line in text.splitlines():
        if line.startswith("event: "):
            name = line[len("event: "):]
        elif line.startswith("data: ") and name:
            events.append((name, json.loads(line[len("data: "):])))
    return events


def _declared_error_codes() -> set[str]:
    """领域异常体系里声明过的全部错误码。

    递归遍历 `JieduError` 的子类树 —— 而不是把码名抄一份到测试里。
    抄一份的写法会在"新增一个异常类"时静默失效，而那正是这条断言
    唯一想防的事。
    """
    codes: set[str] = set()
    seen: set[type] = set()
    stack: list[type] = [JieduError]
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        code = getattr(cls, "code", None)
        if isinstance(code, str):
            codes.add(code)
        stack.extend(cls.__subclasses__())
    return codes


class _BlockingProvider:
    """一个可控的"卡住"提供方。

    用来稳定地造出"任务还在跑"这个状态 —— 409 那条契约需要一个
    报告尚未就绪的任务。用 `MockLLMProvider(delay=…)` 也能造，
    但它会留下一段测试结束后才睡醒的后台工作，让整套变慢且难归因；
    这里等一个自己控制的闸门，`release()` 一开，任务立刻跑完。
    """

    def __init__(self) -> None:
        self.release = threading.Event()

    def ensure_ready(self) -> None:
        """就绪。本类要造的是"任务正在跑"，不是"服务没配好"。"""

    def complete(self, request: LLMRequest) -> LLMResponse:  # noqa: ARG002
        self.release.wait(timeout=10.0)
        raise LLMUnavailableError("闸门已开，主动失败以结束任务")


# --------------------------------------------------------------------------- #
# 路由内核
# --------------------------------------------------------------------------- #

class TestRouterKernel(unittest.TestCase):
    def setUp(self) -> None:
        self._ctx = support.offline_service()
        self.service = self._ctx.__enter__()
        self.addCleanup(self._ctx.__exit__, None, None, None)

    def get(self, path: str, query: dict[str, str] | None = None) -> Any:
        return handle("GET", path, query or {}, None, service=self.service)

    def post(self, payload: Any) -> Any:
        return handle("POST", "/v1/readings", {}, payload, service=self.service)

    def _finished_task(self) -> str:
        created = self.post({"chart": support.load_chart()})
        task_id: str = created.body["taskId"]
        support.wait_for(self.service, task_id)
        return task_id

    # ------------------------------------------------------------ 只读端点 --
    def test_index_lists_every_declared_endpoint(self) -> None:
        """`GET /` 的索引必须与实际路由表同源。

        索引是人工阅读入口，端点表是给 FastAPI 生成文档用的。
        两者一旦各写一份，文档就会开始说谎，而且没人会立刻发现。
        """
        response = self.get("/")
        self.assertEqual(response.status, 200)
        listed = response.body["endpoints"]
        self.assertEqual(
            [(item["method"], item["path"]) for item in listed],
            [(spec.method, spec.path) for spec in ENDPOINTS],
        )

    def test_every_declared_endpoint_actually_routes(self) -> None:
        """声明了却路由不到，比没声明更糟 —— 文档上有的端点是 404。

        判断依据是"落到了具体处理逻辑"而非 404 兜底。
        不存在的任务给的是 TASK_NOT_FOUND，那是另一个码，
        恰好可以区分"端点不存在"与"资源不存在"。
        """
        for spec in ENDPOINTS:
            path = spec.path.replace("{taskId}", "rd_不存在")
            with self.subTest(endpoint=f"{spec.method} {spec.path}"):
                response = handle(
                    spec.method,
                    path,
                    {},
                    {"chart": {}} if spec.method == "POST" else None,
                    service=self.service,
                )
                body = response.body if isinstance(response.body, dict) else {}
                if "error" in body:
                    self.assertNotEqual(
                        _error_code(response),
                        "NOT_FOUND",
                        f"{spec.method} {spec.path} 是声明过却路由不到的端点",
                    )

    def test_every_error_code_has_a_status(self) -> None:
        """每个领域异常类都必须在 `ERROR_STATUS` 里有映射。

        漏一个不会报错，只会静默落到兜底的 500。于是"参数字段写错"
        这类调用方自己能修的问题，会被说成"服务内部错误" ——
        调用方不但修不了，还会去报一个不存在的故障。
        """
        codes = _declared_error_codes()
        self.assertIn("INVALID_OPTION", codes)  # 断言枚举本身没跑空
        missing = sorted(codes - set(ERROR_STATUS))
        self.assertEqual(missing, [], f"这些错误码没有 HTTP 状态码映射：{missing}")

    def test_error_codes_map_to_the_documented_status(self) -> None:
        cases = {
            "INVALID_OPTION": 400,
            "INVALID_REQUEST": 400,
            "UNSUPPORTED_SECTION": 400,
            "TASK_NOT_FOUND": 404,
            "TASK_EXPIRED": 410,
            "CONTENT_BLOCKED": 422,
            "RATE_LIMITED": 429,
            "LLM_UNAVAILABLE": 502,
            "CONFIGURATION_ERROR": 503,
        }
        for code, expected in cases.items():
            with self.subTest(code=code):
                self.assertEqual(ERROR_STATUS[code], expected)

    def test_health_reports_runtime(self) -> None:
        response = self.get("/health")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body["status"], "ok")
        for key in ("runner", "sections", "tasks", "cache"):
            self.assertIn(key, response.body["runtime"])

    def test_meta_describes_the_whole_capability_surface(self) -> None:
        response = self.get("/v1/meta")
        self.assertEqual(response.status, 200)
        body = response.body
        for key in (
            "inputContract",
            "sections",
            "strategies",
            "styles",
            "models",
            "limits",
            "compliance",
            "promptVersion",
            "conventionVersion",
            "sectionSchemaVersion",
        ):
            self.assertIn(key, body)
        self.assertEqual(body["inputContract"], "bazi-paipan POST /v1/charts 的响应体")
        self.assertTrue(body["compliance"]["disclaimerRequired"])
        self.assertGreater(body["limits"]["maxConcurrentTasks"], 0)

    def test_meta_declares_the_actual_provider(self) -> None:
        """能力说明必须说清"内容是谁生成的"。

        `mock` 档位下这份能力表本身是真的，报告的结构、字段、依据也是真的 ——
        只有正文是占位文本。接口通、报告有、内容假，是最难被发现的一类故障。
        客户端拿到 capabilities 就该能自己判断这份内容值不值得信，
        而不是只能靠去读启动日志。
        """
        body = self.get("/v1/meta").body
        self.assertEqual(body["models"]["provider"], "mock")
        self.assertIn("flagship", body["models"])

    def test_sections_lists_dependency_facts(self) -> None:
        response = self.get("/v1/sections")
        self.assertEqual(response.status, 200)
        for item in response.body["sections"]:
            with self.subTest(section=item["key"]):
                self.assertTrue(item["key"])
                self.assertTrue(item["title"])
                self.assertTrue(item["factDeps"])

    def test_sections_catalog_follows_the_audience(self) -> None:
        """每种读者类型各拿到自己那一套，且都如实报告有哪些套（ADR-19）。

        断言必须**从各套自身反推**期望值，不能写死 6 或写死章节名：
        写死的那一天加一节，这条用例就会变成"改了代码要改测试"的噪音，
        而它本来要守的是"目录与那一套一致"。

        读者列表同样**遍历常量**，不写死元组 —— 写死的话，加了第三类读者
        这条用例不会红，覆盖却悄悄少了一块（这正是本项目吃过四次亏的
        "靠人工同步的清单"形状）。
        """
        for audience in SUPPORTED_AUDIENCES:
            with self.subTest(audience=audience):
                body = self.get("/v1/sections", {"audience": audience}).body
                expected = resolve_section_set(audience)
                self.assertEqual(
                    [item["key"] for item in body["sections"]], list(expected)
                )
                self.assertEqual(body["audience"], audience)
                # 所有套的名字都要在，缺了别的套调用方就无从发现它
                self.assertEqual(
                    {item["key"] for item in body["sectionSets"]},
                    set(SECTION_SETS),
                )

    def test_unknown_audience_on_sections_is_rejected_not_silently_defaulted(self) -> None:
        """拼错的 `audience` 必须报 400，不能安静地回落到默认那一套。

        这条守的是一个真实缺陷：`GET /v1/sections?audience=practioner`
        （少了个 c）曾返回 **200 + 默认的 life 目录**。调用方拿到一份
        看起来很正常的目录，永远不知道自己问错了，然后照着它去写集成 ——
        而同一个错值在 `POST /v1/readings` 上是判 400 的。
        **同一个参数名两个端点两种判决**，比一处小 bug 更难排查，
        因为调用方已经形成的预期会被这条路径打破。
        """
        response = self.get("/v1/sections", {"audience": "practioner"})
        self.assertEqual(response.status, 400, response.body)
        self.assertEqual(_error_code(response), "INVALID_OPTION")
        # 报错要说清接受哪些值，否则调用方只能靠猜
        self.assertEqual(
            response.body["error"]["detail"]["accepted"], list(SUPPORTED_AUDIENCES)
        )

    def test_blank_audience_falls_back_to_the_default(self) -> None:
        """空串等同于"没传"——它是"省略"的常见写法，不是非法值。

        与上一条的区别很重要：`?audience=` 是调用方在表达"用默认的"，
        而 `?audience=practioner` 是在表达"我用 practitioner"然后打错了字。
        把前者也判 400，会让一堆模板里拼出来的空 query 白炸。
        """
        for raw in ({"audience": ""}, {"audience": "   "}, {}):
            with self.subTest(query=raw):
                body = self.get("/v1/sections", raw).body
                self.assertEqual(body["audience"], DEFAULT_AUDIENCE)

    def test_unknown_path_is_404_with_a_hint(self) -> None:
        response = self.get("/v1/不存在")
        self.assertEqual(response.status, 404)
        self.assertEqual(_error_code(response), "NOT_FOUND")
        self.assertIn("hint", response.body["error"]["detail"])

    def test_wrong_method_is_405_with_allow_header(self) -> None:
        response = handle("POST", "/v1/meta", {}, None, service=self.service)
        self.assertEqual(response.status, 405)
        self.assertEqual(response.headers["Allow"], "GET")

    def test_path_is_normalized(self) -> None:
        """重复斜杠、尾斜杠、内嵌查询串都归一化。

        但**不做 URL 解码** —— 解码属于适配器（它拿到的是原始报文）。
        内核再解一次会变成双重解码，`%2520` 这类输入就会解出空格来。
        """
        for path in ("//v1//meta//", "/v1/meta/", "/v1/meta?x=1", "/v1/meta/?x=1"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status, 200)

    def test_unexpected_exception_becomes_a_sanitized_500(self) -> None:
        """兜底错误响应不能把栈信息漏给调用方，但**完整栈必须进日志**。

        这两件事看似矛盾，其实是同一件事的两面：调用方拿到 500 时
        唯一能做的动作是重试或上报，给他异常类型毫无用处；而运维需要的
        正是那一份栈。所以断言要成对 —— 给出去的干净、留下来的完整。
        少断言后面那一半，"为了安全把日志也一起清了"这种改动就不会被发现。
        """
        class Exploding:
            def __getattr__(self, name: str) -> Any:
                raise RuntimeError("内部细节：/Users/someone/secret.py 第 42 行")

        with self.assertLogs("bazi_jiedu.api", level="ERROR") as logs:
            response = handle("GET", "/health", {}, None, service=Exploding())

        self.assertEqual(response.status, 500)
        self.assertEqual(_error_code(response), "INTERNAL_ERROR")

        # 给调用方的：只有它自己请求的路径，没有任何内部细节
        sent = json.dumps(response.body, ensure_ascii=False)
        self.assertNotIn("secret.py", sent)
        self.assertNotIn("RuntimeError", sent)
        self.assertNotIn("第 42 行", sent)
        self.assertIn("/health", sent)

        # 留给运维的：完整栈
        logged = "\n".join(logs.output)
        self.assertIn("secret.py", logged)
        self.assertIn("RuntimeError", logged)

    # ---------------------------------------------------------- 提交与查询 --
    def test_create_reading_returns_202_with_poll_instructions(self) -> None:
        """202 + 轮询地址。前端不该自己拼 URL —— 那是契约的一部分。"""
        response = self.post({"chart": support.load_chart()})
        self.assertEqual(response.status, 202)
        body = response.body
        self.assertTrue(body["taskId"].startswith("rd_"))
        self.assertEqual(body["pollUrl"], f"/v1/readings/{body['taskId']}")
        self.assertEqual(response.headers["Location"], body["pollUrl"])
        self.assertEqual(body["pollAfterMs"], 1500)
        self.assertGreater(body["estimatedSeconds"], 0)
        self.assertEqual(len(body["sections"]), 6)

    def test_detailed_length_advises_slower_polling(self) -> None:
        """长篇档位单节耗时长，轮询太密只是白跑。"""
        response = self.post(
            {
                "chart": support.load_chart(),
                "sections": ["overview"],
                "style": {"length": "detailed"},
            }
        )
        self.assertEqual(response.body["pollAfterMs"], 2500)

    def test_empty_body_is_rejected(self) -> None:
        response = handle("POST", "/v1/readings", {}, None, service=self.service)
        self.assertEqual(response.status, 400)
        self.assertEqual(_error_code(response), "INVALID_OPTION")

    def test_non_object_body_is_rejected(self) -> None:
        """数组或标量请求体必须报错，而不是被硬当成空对象往下走。"""
        self.assertEqual(self.post([1, 2]).status, 400)

    def test_unknown_section_is_400_and_names_the_section(self) -> None:
        response = self.post({"chart": support.load_chart(), "sections": ["学业"]})
        self.assertEqual(response.status, 400)
        self.assertEqual(_error_code(response), "UNSUPPORTED_SECTION")
        self.assertIn("学业", json.dumps(response.body, ensure_ascii=False))

    def test_invalid_chart_is_400_not_500(self) -> None:
        """排盘结果格式不对是上游的问题，不是本服务故障。

        报 500 会让上游以为解读服务挂了，去重启一个健康的进程。
        """
        response = self.post({"chart": {"八字": "不是合法结构"}})
        self.assertEqual(response.status, 400)
        self.assertEqual(_error_code(response), "INVALID_CHART")

    def test_get_task_returns_the_report_once_ready(self) -> None:
        task_id = self._finished_task()
        response = self.get(f"/v1/readings/{task_id}")
        self.assertEqual(response.status, 200)
        self.assertIn(response.body["status"], ("succeeded", "partial"))
        # 首个章节由默认读者类型对应的章节集决定（ADR-19），
        # 所以断言要跟着 `resolve_section_set` 走，而不是写死某个 key。
        self.assertEqual(
            response.body["report"]["sections"][0]["key"],
            resolve_section_set(DEFAULT_AUDIENCE)[0],
        )

    def test_missing_task_is_404_and_expired_task_is_410(self) -> None:
        """两种"拿不到"要分开表达。

        404 是"没有这个任务"，410 是"有过、但结果已过保留期" ——
        前者该重新提交，后者该重新提交**并调大保留期**。
        合并成一个码，调用方就只能靠猜。
        """
        self.assertEqual(self.get("/v1/readings/rd_不存在").status, 404)

        task_id = self._finished_task()
        self.service.delete_task(task_id)
        response = self.get(f"/v1/readings/{task_id}")
        self.assertEqual(response.status, 410)
        self.assertEqual(_error_code(response), "TASK_EXPIRED")

    def test_delete_hides_the_report_and_stays_idempotent(self) -> None:
        """删除后报告不可再取，且重复删除不报错。

        `delete_task` 是"标记过期 + 抹掉报告"，不是把记录从表里删掉。
        这么做有取舍依据：物理删除之后 `GET` 只能回 404，而用户看到 404
        分不清"我记错了 ID"和"我删过它"；标记过期才能回 410，
        那句"有过、但已清理"才说得出口。
        代价是重复删除仍返回 200 —— 而 DELETE 本来就该是幂等的。
        """
        task_id = self._finished_task()
        first = handle("DELETE", f"/v1/readings/{task_id}", {}, None, service=self.service)
        self.assertEqual(first.status, 200)
        self.assertTrue(first.body["deleted"])

        second = handle("DELETE", f"/v1/readings/{task_id}", {}, None, service=self.service)
        self.assertEqual(second.status, 200, "重复删除应当幂等，而不是报错")

        # 报告确实拿不到了：查询与导出都回 410，且响应里不再带任何报告内容
        after = self.get(f"/v1/readings/{task_id}")
        self.assertEqual(after.status, 410)
        export = self.get(f"/v1/readings/{task_id}/export", {"format": "json"})
        self.assertEqual(export.status, 410)
        self.assertNotIn("report", json.dumps(export.body, ensure_ascii=False))

    def test_same_client_request_id_returns_the_same_task(self) -> None:
        """重复提交（用户连点两次）不该花两次钱。"""
        payload = {"chart": support.load_chart(), "clientRequestId": "双击"}
        self.assertEqual(
            self.post(payload).body["taskId"],
            self.post(payload).body["taskId"],
        )

    # -------------------------------------------------------------- 导出 --
    def test_export_markdown_is_a_download(self) -> None:
        task_id = self._finished_task()
        response = self.get(f"/v1/readings/{task_id}/export")
        self.assertEqual(response.status, 200)
        self.assertIn("text/markdown", response.content_type)
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertTrue(response.body.startswith("# 八字解读报告"))

    def test_export_json_defaults_to_redacted(self) -> None:
        """导出是**离开服务控制**的动作，默认从严。

        `redact=false` 必须显式写出来。默认给完整版，等于把
        "要不要脱敏"这个决定推给了一个不会注意到它的人。
        """
        task_id = self._finished_task()
        response = self.get(f"/v1/readings/{task_id}/export", {"format": "json"})
        self.assertTrue(response.body["redacted"])

    def test_export_rejects_unknown_format_with_accepted_values(self) -> None:
        """报错要把可接受的取值列出来。

        只说"格式不支持"，调用方只能翻文档；列出取值它就能自己改。
        """
        task_id = self._finished_task()
        response = self.get(f"/v1/readings/{task_id}/export", {"format": "pdf"})
        self.assertEqual(response.status, 400)
        self.assertEqual(
            response.body["error"]["detail"]["accepted"], ["markdown", "html", "json"]
        )

    def test_export_html_is_a_self_contained_download(self) -> None:
        task_id = self._finished_task()
        response = self.get(f"/v1/readings/{task_id}/export", {"format": "html"})
        self.assertEqual(response.status, 200)
        self.assertIn("text/html", response.content_type)
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertTrue(response.body.startswith("<!DOCTYPE html>"))

    def test_export_redact_flag_is_parsed_leniently(self) -> None:
        """`false / 0 / no / off` 都算关掉。

        查询串里没有布尔类型，只有字符串。只认 `"false"` 会让
        写 `redact=0` 的人以为自己关掉了脱敏，其实没有。
        """
        task_id = self._finished_task()
        cases = (("false", False), ("0", False), ("no", False), ("off", False), ("true", True))
        for raw, expected in cases:
            with self.subTest(raw=raw):
                response = self.get(
                    f"/v1/readings/{task_id}/export", {"format": "json", "redact": raw}
                )
                self.assertEqual(bool(response.body.get("redacted")), expected)

    # ---------------------------------------------------------------- SSE --
    def test_sse_stream_opens_progresses_and_closes(self) -> None:
        task_id = self._finished_task()
        response = self.get(f"/v1/readings/{task_id}/events")
        self.assertEqual(response.status, 200)
        self.assertTrue(response.is_stream)
        self.assertIn("text/event-stream", response.content_type)
        self.assertEqual(response.headers["X-Accel-Buffering"], "no")

        assert response.stream is not None
        events = _parse_sse("".join(response.stream))
        names = [name for name, _ in events]
        self.assertEqual(names[0], "open")
        self.assertEqual(names[-1], "done")
        self.assertIn("progress", names)
        self.assertEqual(names.count("section"), 6)

        done = dict(events)["done"]
        self.assertIn(done["status"], ("succeeded", "partial"))
        self.assertTrue(done["reportUrl"].endswith(task_id))

    def test_sse_progress_reports_the_final_count(self) -> None:
        """进度事件里的 done/total 必须能给进度条直接用。

        各节耗时不会出现在流里 —— 进度流是进度通道，不兼职数据通道。
        同一条信息在流里和报告里各存一份，迟早会不一致。
        """
        task_id = self._finished_task()
        assert (stream := self.get(f"/v1/readings/{task_id}/events").stream) is not None
        progress = dict(_parse_sse("".join(stream)))["progress"]
        self.assertEqual(progress["done"], progress["total"])
        self.assertEqual(progress["percent"], 100)
        self.assertEqual(len(progress["completedSections"]), 6)
        self.assertNotIn("elapsedMs", progress)

    def test_sse_reports_a_missing_task_as_an_error_event(self) -> None:
        """流已经以 200 开头发出，此时改状态码已经来不及 ——
        只能把错误作为事件内容送出去。这是 SSE 的固有约束，不是偷懒。

        事件数据是**裸的错误对象**，不像 HTTP 那样再包一层 `{"error": …}`：
        HTTP 需要一个包装是因为成功体是另一种对象（报告 / 任务），
        不包装就分不清；而 SSE 的事件名本身就是判别符，
        再包一层只是让客户端多剥一次。
        """
        response = self.get("/v1/readings/rd_不存在/events")
        assert response.stream is not None
        events = _parse_sse("".join(response.stream))
        self.assertEqual([name for name, _ in events], ["open", "error"])
        payload = dict(events)["error"]
        self.assertEqual(payload["code"], "TASK_NOT_FOUND")
        self.assertIn("rd_不存在", payload["message"])


class TestRateLimitAndExportTiming(unittest.TestCase):
    """这两条契约都依赖"任务还没跑完"这个中间态，单独立类便于共用一套装配。"""

    def test_rate_limit_response_carries_retry_after(self) -> None:
        """429 必须带 `Retry-After`。

        只说"太快了"而不说"多久之后再来"，调用方除了立刻重试别无选择 ——
        那正是限流想避免的事。
        """
        from bazi_jiedu.application.runner import BackgroundRunner

        runner = BackgroundRunner(max_workers=1, max_concurrency=1)
        with support.offline_service(llm=MockLLMProvider(delay=0.6), runner=runner) as service:
            first = handle(
                "POST", "/v1/readings", {}, {"chart": support.load_chart()}, service=service
            )
            self.assertEqual(first.status, 202)
            # 等第一个任务真的占住额度再提交第二个 —— 否则测的是"恰好没撞上"。
            _wait_until(lambda: runner.in_flight() == 1, what="第一个任务进入执行")

            second = handle(
                "POST",
                "/v1/readings",
                {},
                {"chart": support.load_chart(), "options": {"cache": False}},
                service=service,
            )
            self.assertEqual(second.status, 429)
            self.assertEqual(second.headers["Retry-After"], "30")
            self.assertEqual(second.body["error"]["code"], "RATE_LIMITED")
            self.assertEqual(second.body["error"]["detail"]["inFlight"], 1)

    def test_export_before_ready_is_409_not_500(self) -> None:
        """报告还没出来不是服务故障，是时序问题。

        给 500 会让前端把它当异常弹窗；409 才表达"稍后再来"，
        而且响应里带着轮询地址，调用方不必自己拼。
        """
        provider = _BlockingProvider()
        with support.offline_service(llm=provider) as service:
            record = service.submit(support.make_request(options={"cache": False}))
            try:
                response = handle(
                    "GET",
                    f"/v1/readings/{record.task_id}/export",
                    {},
                    None,
                    service=service,
                )
            finally:
                provider.release.set()
            self.assertEqual(response.status, 409)
            self.assertEqual(_error_code(response), "REPORT_NOT_READY")
            self.assertIn("pollUrl", response.body["error"]["detail"])
            self.assertIn(response.body["error"]["detail"]["status"], ("queued", "running"))


# --------------------------------------------------------------------------- #
# 渲染
# --------------------------------------------------------------------------- #

def assert_masthead_prints_level_but_not_score(report: Any, text: str) -> None:
    """报告头部必须印出旺衰档位，但**不许印出评分**。

    头部这一处泄漏比正文里的更隐蔽：正文有"不许出现数字"的用例守着，
    而头部是"命盘摘要"那一行，很容易被当成版式细节漏过去 ——
    真实报告里它一直写着「日主旺衰 身弱（30.8）」，与正文
    "一个数字都没有"的样子自相矛盾。

    期望值从报告自身取，不写死 `30.8`，换命盘时断言自动跟着走。
    """
    strength = report.chart_summary.get("dayMasterStrength")
    if not hasattr(strength, "get") or not strength.get("level"):
        raise AssertionError("快照的 chartSummary 里没有旺衰档位，无从校验")
    assert str(strength["level"]) in text, "头部应当印出旺衰档位（如「身弱」）"
    score = strength.get("score")
    if isinstance(score, (int, float)):
        assert f"（{score:g}）" not in text, "头部不得印出旺衰评分（ADR-17a）"


class TestMarkdownRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.report = support.read_report()

    def test_verdict_is_followed_by_its_reason(self) -> None:
        """「断什么」后面必须紧跟「凭什么」—— 这是这一版报告的产品定义。

        读者读到的每一行都该是「断语 → 理由」这种成对结构；断语孤零零
        出现（或者理由跑到别处），读者就退回了"先被结论说服"的老路。
        """
        text = to_markdown(self.report)
        section = self.report.sections[0]
        self.assertTrue(section.verdicts)
        first = section.verdicts[0]
        verdict_at = text.index(first.verdict)
        because_at = text.index(first.because)
        self.assertLess(verdict_at, because_at)

    def test_counter_follows_its_reason_with_a_label(self) -> None:
        """反证排在它那条断语的理由**之后**，且带「反证」标签（ADR-18）。

        顺序与标签都是必要的：反证换了个话头（从"为什么成立"切到
        "什么时候不成立"），不标出来读者会以为理由还没写完；
        排到理由前面则会让人先读到边界条件、再读为什么 —— 因果颠倒了。
        """
        text = to_markdown(self.report)
        pairs = [
            (section, entry)
            for section in self.report.sections
            for entry in section.verdicts
            if entry.counter
        ]
        self.assertTrue(pairs, "快照报告里没有反证，无从校验（检查 mock 是否还产出 counter）")
        for section, entry in pairs:
            with self.subTest(section=section.key, index=entry.index):
                self.assertIn(f"**反证**：{entry.counter}", text)
                self.assertLess(
                    text.index(entry.verdict), text.index(entry.counter), "反证不该排在断语之前"
                )
                self.assertLess(
                    text.index(entry.because), text.index(entry.counter), "反证应排在理由之后"
                )

    def test_counter_is_absent_for_verdicts_that_have_none(self) -> None:
        """没给反证的断语不能凭空多出一个「反证」标签。

        反证是可选字段，渲染层必须按"这一条有没有"决定，
        而不是每节统一加一个空标签 —— 空标签会让读者以为内容丢了。
        """
        text = to_markdown(self.report)
        without = [
            entry
            for section in self.report.sections
            for entry in section.verdicts
            if not entry.counter
        ]
        self.assertTrue(without, "快照里每一条都有反证，这条用例失去意义")
        expected = sum(1 for s in self.report.sections for e in s.verdicts if e.counter)
        self.assertEqual(text.count("**反证**："), expected)

    def test_prose_never_carries_internal_scoring(self) -> None:
        """版面上不出现内部数据 —— 这是这一版与上一版最直观的区别。

        上一版把 `weights=木=14.4 / 金=40.6`、`score=30.8` 原样印在
        「依据」段里，读者要穿过一屏技术数据才能读到正文。
        """
        text = to_markdown(self.report)
        for token in ("weights=", "score=", "rawCounts", "dayMasterStrength", "贡献 "):
            with self.subTest(token=token):
                self.assertNotIn(token, text)
        self.assertNotIn("### 依据", text)
        self.assertNotIn("### 推导过程", text)
        assert_masthead_prints_level_but_not_score(self.report, text)

    def test_reference_ids_stay_out_of_the_page(self) -> None:
        """事实 ID 只进 JSON 与校验链路，不进版面。

        它们是给机器核对的（`basedOn` 全靠它防幻觉），印在报告里
        对读者只是噪音 —— 这正是上一版"依据"段的毛病。
        """
        text = to_markdown(self.report)
        for section in self.report.sections:
            for entry in section.verdicts:
                for ref in entry.based_on:
                    with self.subTest(ref=ref):
                        self.assertNotIn(ref, text)

    def test_unavailable_section_refuses_to_improvise(self) -> None:
        """"诚实的失败"必须有版式支撑。

        如果不可用章节渲染成一片空白，读者会以为那节本来就没内容；
        渲染成"暂无"又容易被当成"内容还没加载出来"。必须明确说清是
        **没能生成**，并说明不提供替代内容。
        """
        broken = replace(
            self.report,
            sections=(
                self.report.sections[0],
                SectionResult.unavailable(
                    key="测试节", title="测试节", order=99, reason="缺少本节必需的事实"
                ),
            ),
        )
        text = to_markdown(broken)
        self.assertIn("本节未能生成：缺少本节必需的事实", text)
        self.assertIn("不提供任何替代性的占位内容", text)

    def test_header_warns_about_unavailable_sections(self) -> None:
        broken = replace(
            self.report,
            sections=(
                self.report.sections[0],
                SectionResult.unavailable(key="x", title="甲节", order=98, reason="缺数据"),
                SectionResult.unavailable(key="y", title="乙节", order=99, reason="缺数据"),
            ),
        )
        self.assertIn("有 2 节未能生成：甲节、乙节", to_markdown(broken))

    def test_cache_reuse_is_disclosed_in_the_header(self) -> None:
        """命中缓存要说出来：它直接影响读者对"这份报告有多新"的判断。"""
        cached = replace(self.report, meta=self.report.meta.marked_cached())
        self.assertIn("本报告来自缓存复用", to_markdown(cached))

    def test_disclaimer_and_conventions_are_rendered(self) -> None:
        text = to_markdown(self.report)
        self.assertIn("## 免责声明", text)
        self.assertIn("仅供文化研究与娱乐参考", text)
        self.assertIn("本次采用的命理口径", text)

    def test_footer_carries_versions(self) -> None:
        """版本号必须出现在报告里。

        口径变了而报告没标，用户没法知道自己手里的是哪一版的结论 ——
        将来对不上账时，连排查的起点都没有。
        """
        text = to_markdown(self.report)
        self.assertIn(f"提示词版本：{self.report.meta.prompt_version}", text)
        self.assertIn(f"口径版本：{self.report.meta.convention_version}", text)

    def test_terms_are_collapsed_not_inlined(self) -> None:
        """术语解释收进折叠块。

        新手需要它，老手嫌它挡路。折叠是唯一同时满足两者的形态 ——
        需要时展开，不需要时它只占一行。
        """
        text = to_markdown(self.report)
        self.assertIn("<details>", text)
        self.assertIn("术语说明", text)

    def test_redacted_and_full_render_agree_on_structure(self) -> None:
        """脱敏只改变**内容**，不改变结构。

        如果脱敏会动结构（比如整段消失），前端就得写两套渲染逻辑，
        而两个版本会逐渐分叉。
        """
        full = to_markdown(self.report, redacted=False)
        masked = to_markdown(self.report, redacted=True)
        self.assertEqual(full.count("\n## "), masked.count("\n## "))
        self.assertEqual(
            full.count("\n1. **"), masked.count("\n1. **"), "断语条目数不该因脱敏而变"
        )

    def test_plain_text_strips_markup_but_keeps_content(self) -> None:
        markdown = to_markdown(self.report)
        plain = to_plain_text(self.report)
        for marker in ("**", "`", "---", "<details>"):
            self.assertNotIn(marker, plain)
        self.assertIn("八字解读报告", plain)
        self.assertLessEqual(len(plain), len(markdown))


class TestHtmlRender(unittest.TestCase):
    """HTML 版的三条硬约束：自包含、全转义、脱敏与 Markdown 同源。

    它和 Markdown 版承载同一份内容，区别只在版式 —— 所以凡是
    "版式一换就丢信息"的检查，两个渲染器都要过一遍。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.report = support.read_report()

    def test_is_single_file_without_any_external_resource(self) -> None:
        """报告里写着命主的生辰与命盘结构：任何外链都是一次数据外发。

        而且一旦断网、进内网、当附件发出去，外链会让页面退化成裸文本 ——
        读者看到的是一份"坏掉的报告"，而不是"少了个图标"。
        """
        html = to_html(self.report)
        for marker in (
            "http://",
            "https://",
            "<script",
            "<link",
            "<iframe",
            "@import",
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, html.lower())
        self.assertIn("<style>", html)
        self.assertIn('<meta charset="utf-8">', html)

    def test_model_text_is_escaped_not_executed(self) -> None:
        """正文来自大模型，原样拼进 HTML 就等于把它的输出当代码执行。

        这里不能只断言"转义函数被调用了"—— 要断言一个具体的恶意串
        进不去。少转义一处就等于开了一个注入口。
        """
        payload = '<script>alert("x")</script> & <b>加粗</b>'
        section = replace(self.report.sections[0], conclusion=payload, summary=payload)
        html = to_html(replace(self.report, sections=(section,)))

        self.assertNotIn("<script>alert", html)
        self.assertNotIn("<b>加粗</b>", html)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", html)
        self.assertIn("&amp;", html)

    def test_verdict_then_reason_order_matches_the_markdown_renderer(self) -> None:
        """版式可以不同，「断语 → 理由」的顺序不能不同。"""
        html = to_html(self.report)
        section = self.report.sections[0]
        self.assertTrue(section.verdicts)
        first = section.verdicts[0]
        verdict_at = html.index(first.verdict)
        because_at = html.index(first.because)
        self.assertLess(verdict_at, because_at)
        self.assertIn('class="verdicts"', html)

    def test_counter_renders_in_its_own_block(self) -> None:
        """反证在 HTML 里独立成块、带自己的标签，且排在理由之后。

        它与理由的视觉区分不是装饰：反证讲的是"什么时候不成立"，
        读者需要一眼看出话头变了。全用同一种段落样式会让它读起来
        像是理由的第二段。
        """
        html = to_html(self.report)
        entries = [
            entry
            for section in self.report.sections
            for entry in section.verdicts
            if entry.counter
        ]
        self.assertTrue(entries, "快照报告里没有反证，无从校验")
        for entry in entries[:3]:
            with self.subTest(index=entry.index):
                self.assertIn(entry.counter, html)
                self.assertLess(html.index(entry.because), html.index(entry.counter))
        self.assertIn('<p class="counter">', html)
        expected = sum(1 for s in self.report.sections for e in s.verdicts if e.counter)
        self.assertEqual(html.count('<p class="counter">'), expected)

    def test_no_internal_scoring_and_no_reference_ids_in_the_page(self) -> None:
        """HTML 版同样不许出现内部数据与事实 ID。

        两个渲染器必须给出同一份**内容**，否则「导出的 Markdown 干净、
        HTML 里还留着 score=30.8」这种不一致会长期潜伏 —— 因为没人
        会同时看两份导出。
        """
        html = to_html(self.report)
        for token in ("weights=", "score=", "dayMasterStrength"):
            with self.subTest(token=token):
                self.assertNotIn(token, html)
        assert_masthead_prints_level_but_not_score(self.report, html)
        for section in self.report.sections:
            for entry in section.verdicts:
                for ref in entry.based_on:
                    with self.subTest(ref=ref):
                        self.assertNotIn(ref, html)

    def test_unavailable_section_and_header_warning(self) -> None:
        broken = replace(
            self.report,
            sections=(
                self.report.sections[0],
                SectionResult.unavailable(
                    key="x", title="六亲宫位", order=98, reason="缺少本节必需的事实"
                ),
            ),
        )
        html = to_html(broken)
        self.assertIn("本节未能生成：缺少本节必需的事实", html)
        self.assertIn("不提供任何替代性的占位内容", html)
        self.assertIn("有 1 节未能生成：六亲宫位", html)

    def test_redacted_html_carries_no_pii(self) -> None:
        """脱敏与 Markdown 共用 `report.redacted()`，输出也必须真的干净。"""
        html = to_html(self.report, redacted=True)
        tokens = support.pii_tokens(support.load_chart())
        self.assertGreater(len(tokens), 0)
        for token in tokens:
            with self.subTest(token=token):
                self.assertNotIn(token, html)

    def test_section_keys_are_anchors(self) -> None:
        """每节带 `id=key`：这样分享报告时可以链到某一节。"""
        html = to_html(self.report)
        for section in self.report.sections:
            with self.subTest(key=section.key):
                self.assertIn(f'id="{section.key}"', html)

    def test_footer_carries_versions(self) -> None:
        html = to_html(self.report)
        self.assertIn(self.report.meta.prompt_version, html)
        self.assertIn(self.report.meta.convention_version, html)

    def test_report_status_reflects_how_much_survived(self) -> None:
        """"不可用"这个状态字符串只有一处定义，且直接决定整份报告的状态。

        渲染层写死一个字面量、领域层改另一处，就会变成"生成失败但列表
        显示成功" —— 这种不一致没人会立刻发现。

        三态的分界必须精确：**全废 = failed，部分废 = partial**。
        把"部分废"也报成 failed，前端会把一份五节可用的报告整份丢掉。
        """
        broken = SectionResult.unavailable(key="k", title="t", order=1, reason="r")
        self.assertEqual(broken.status, SECTION_UNAVAILABLE)
        self.assertIn("本节未能生成", to_markdown(replace(self.report, sections=(broken,))))

        all_broken = replace(self.report, sections=(broken,))
        self.assertEqual(all_broken.usable_sections, ())
        self.assertEqual(all_broken.status, "failed")

        partly = replace(self.report, sections=(self.report.sections[0], broken))
        self.assertEqual(partly.status, "partial")
        self.assertTrue(partly.usable_sections)

        self.assertEqual(self.report.status, "succeeded")


# --------------------------------------------------------------------------- #
# 配置装配
# --------------------------------------------------------------------------- #

class TestSettings(unittest.TestCase):
    def test_defaults_do_not_require_a_key(self) -> None:
        """`from_env` 默认宽松 —— 组合根用的就是它。

        离线演示与测试会注入假模型，此时没有 Key 是完全合法的。
        真正的把关在生成路径与组合根的 `require_api_key` 上，
        不在"读环境变量"这一步。
        """
        settings = Settings.from_env({})
        self.assertFalse(settings.api_key_configured)
        self.assertEqual(settings.llm, "zhipu")
        self.assertEqual(settings.strategy, "sectioned")
        self.assertIsNone(settings.enable_thinking)

    def test_require_api_key_raises_the_shared_error(self) -> None:
        """缺 Key 的报错文案只有一份。

        同一件事在两处给出不同文案，排障的人会以为是两个不同的问题。
        """
        expected = missing_api_key_error()
        with self.assertRaises(JieduError) as ctx:
            Settings.from_env({}, require_api_key=True)
        self.assertEqual(ctx.exception.code, expected.code)
        self.assertEqual(ctx.exception.message, expected.message)
        self.assertIn(f"{ENV_PREFIX}ZHIPU_API_KEY", ctx.exception.message)

    def test_env_values_are_read_and_typed(self) -> None:
        settings = Settings.from_env(
            {
                f"{ENV_PREFIX}ZHIPU_API_KEY": "sk-test",
                f"{ENV_PREFIX}MAX_TOKENS": "2048",
                f"{ENV_PREFIX}TEMPERATURE": "0.2",
                f"{ENV_PREFIX}LLM": "MOCK",
                f"{ENV_PREFIX}ENABLE_THINKING": "false",
                f"{ENV_PREFIX}LOG_LEVEL": "debug",
            }
        )
        self.assertEqual(settings.max_tokens, 2048)
        self.assertEqual(settings.temperature, 0.2)
        self.assertEqual(settings.llm, "mock", "LLM 应当做小写归一")
        self.assertIs(settings.enable_thinking, False)
        self.assertEqual(settings.log_level, "DEBUG")

    def test_illegal_values_fail_loudly_with_the_variable_name(self) -> None:
        """非法值立即报错，不做静默纠正。

        把 `temperature=abc` 悄悄当成 0.6，线上就会跑着一套谁也不知道
        的参数 —— 而它的表现是"报告风格有点怪"，没人会归因到配置上。
        宁可启动就失败，因为失败至少会被人看见。
        """
        cases = (
            ("TEMPERATURE", "abc"),
            ("MAX_TOKENS", "100"),
            ("BASE_URL", "ftp://x"),
            ("STRATEGY", "magic"),
            ("LLM", "openai"),
            ("LOG_LEVEL", "LOUD"),
            ("MAX_ATTEMPTS", "0"),
            ("CACHE_TTL", "-1"),
            ("ENABLE_MODERATION", "maybe"),
        )
        for name, value in cases:
            with self.subTest(name=name):
                with self.assertRaises(JieduError) as ctx:
                    Settings.from_env({f"{ENV_PREFIX}{name}": value})
                detail = ctx.exception.detail or {}
                self.assertEqual(detail.get("envVar"), f"{ENV_PREFIX}{name}")
                self.assertIn(name, ctx.exception.message)

    def test_empty_string_falls_back_to_default(self) -> None:
        """`KEY=` 这种写法（复制 .env.example 后没删）应当当成"没配"。

        把空字符串当成合法取值，会得到一个"看起来配了、其实没有"的配置 ——
        最难排查的一类问题。
        """
        settings = Settings.from_env({f"{ENV_PREFIX}MAX_TOKENS": "   "})
        self.assertEqual(settings.max_tokens, 4096)

    def test_redacted_never_exposes_the_key(self) -> None:
        # 刻意用一个**能被识别为密钥**的 ASCII 值：中文在 `validate_api_key`
        # 那关就被拦下了，而这条用例要测的是"脱敏输出里不出现它"。
        secret = "sk-NEVER-PRINT-ME-9f3a"
        settings = Settings.from_env({f"{ENV_PREFIX}ZHIPU_API_KEY": secret})
        dumped = json.dumps(settings.redacted(), ensure_ascii=False)
        self.assertNotIn(secret, dumped)
        self.assertNotIn("NEVER-PRINT-ME", dumped)
        self.assertTrue(settings.redacted()["apiKeyConfigured"])
        self.assertIn("llm", settings.redacted())

    def test_tri_state_boolean_keeps_unset_apart_from_false(self) -> None:
        """未设置 ≠ 显式 false。

        前者是"沿用上游默认"，后者是"明确关掉"。合并之后，用户就没有
        "我不确定，先别动"这个选项了 —— 而那恰恰是最常见的心态。
        """
        self.assertIsNone(Settings.from_env({}).enable_thinking)
        self.assertIs(
            Settings.from_env({f"{ENV_PREFIX}ENABLE_THINKING": "off"}).enable_thinking, False
        )
        self.assertIs(
            Settings.from_env({f"{ENV_PREFIX}ENABLE_THINKING": "yes"}).enable_thinking, True
        )


class TestEnvFile(unittest.TestCase):
    """`.env` 是便利层，不是配置的第二套语义。

    它存在只是为了少一次 `export`：把 Key 写进项目根一个被 gitignore
    的文件，新开终端不用重打。既有的环境变量仍然是权威来源。
    """

    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory(prefix="bazi-jiedu-env-")
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name) / ".env"

    def _write(self, text: str) -> Path:
        self.path.write_text(text, encoding="utf-8")
        return self.path

    def test_parses_the_common_shapes(self) -> None:
        """注释、空行、`export` 前缀、引号包裹 —— 手写 `.env` 里都会出现。

        解析器要能吃掉这些写法，否则用户会遇到"我明明写了却不生效"，
        而这类问题只会表现为"Key 没读到"。
        """
        path = self._write(
            "# 注释\n"
            "\n"
            f"export {ENV_PREFIX}ZHIPU_API_KEY='sk-带引号'\n"
            f'{ENV_PREFIX}LLM="mock"\n'
            f"{ENV_PREFIX}MAX_TOKENS = 2048 \n"
        )
        values = load_env_file(path)
        self.assertEqual(values[f"{ENV_PREFIX}ZHIPU_API_KEY"], "sk-带引号")
        self.assertEqual(values[f"{ENV_PREFIX}LLM"], "mock")
        self.assertEqual(values[f"{ENV_PREFIX}MAX_TOKENS"], "2048")

    def test_only_our_prefix_is_honored(self) -> None:
        """非本项目的键一律忽略。

        `.env` 里同时放别家工具的配置很常见；更关键的是，放行任意键
        等于给了一个往进程环境注入 `PATH` / `PYTHONPATH` 的后门 ——
        那种事故（找不到命令、加载到别的库）极难归因。
        """
        path = self._write(
            "PATH=/tmp/evil\n"
            "PYTHONPATH=/tmp/evil\n"
            f"{ENV_PREFIX}LLM=mock\n"
        )
        values = load_env_file(path)
        self.assertEqual(values, {f"{ENV_PREFIX}LLM": "mock"})

    def test_missing_file_is_not_an_error(self) -> None:
        """缺 `.env` 从来不是错误 —— 环境变量本身就够用。

        顺带守住一条：**"不存在"与"读不动"不能同罪**。前者是常态
        （没配就是没配），后者是权限/编码出了问题。把两者都报成警告，
        真正的配置问题就淹在噪音里了 —— 所以这里连日志级别一起断言。
        """
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger = logging.getLogger("bazi_jiedu.config")
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        self.addCleanup(logger.removeHandler, handler)

        self.assertEqual(load_env_file(Path(self._dir.name) / "不存在"), {})
        self.assertNotIn("WARNING", stream.getvalue())
        with mock.patch.object(config, "discover_env_file", return_value=None):
            self.assertEqual(load_env_file(), {})

    def test_real_env_beats_the_file(self) -> None:
        """环境变量压过 `.env`。

        反过来的话，一个陈旧的 `.env` 能悄悄盖掉部署方显式传入的参数，
        而现象上完全看不出是谁在生效 —— 这类事故的排查成本极高。
        """
        path = self._write(f"{ENV_PREFIX}LLM=mock\n{ENV_PREFIX}MAX_TOKENS=1024\n")
        with (
            mock.patch.object(config, "discover_env_file", return_value=path),
            mock.patch.dict(os.environ, {f"{ENV_PREFIX}LLM": "zhipu"}, clear=False),
        ):
            os.environ.pop(f"{ENV_PREFIX}MAX_TOKENS", None)
            settings = Settings.from_env()
        self.assertEqual(settings.llm, "zhipu", "环境变量应当压过 .env")
        self.assertEqual(settings.max_tokens, 1024, "环境变量没给的，用 .env 的值")

    def test_explicit_env_argument_skips_the_file(self) -> None:
        """显式传入 `env` 时不读 `.env`。

        测试要的是确定性：不能因为开发者本机恰好有个 `.env`，
        同一份断言在两个人机器上跑出两种结果。
        """
        path = self._write(f"{ENV_PREFIX}LLM=mock\n")
        with mock.patch.object(config, "discover_env_file", return_value=path):
            settings = Settings.from_env({})
        self.assertEqual(settings.llm, "zhipu")

    def test_key_can_come_from_the_file_without_being_logged(self) -> None:
        """从 `.env` 读到 Key 时，日志里不能出现取值。

        这正是"便利"最容易换来的代价：为了排查方便把生效配置打出来，
        顺手就把密钥写进了日志文件。
        """
        secret = "sk-SECRET-VALUE-123"
        path = self._write(f"{ENV_PREFIX}ZHIPU_API_KEY={secret}\n")
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger = logging.getLogger("bazi_jiedu.config")
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        self.addCleanup(logger.removeHandler, handler)

        with (
            mock.patch.object(config, "discover_env_file", return_value=path),
            mock.patch.dict(os.environ, {}, clear=True),
        ):
            settings = Settings.from_env()

        self.assertEqual(settings.api_key, secret)
        self.assertNotIn(secret, stream.getvalue())


class TestApiKeyShape(unittest.TestCase):
    """Key 的**字面形态**要单独拦一道。

    这一条是修一个真实缺陷时加的。现象很难看：把从聊天窗口复制来的
    Key（后面粘着一个中文说明）写进配置，报错是
    `'latin-1' codec can't encode characters in position 7-14`，
    而且它不是配置错误 —— 它会变成"某一节生成失败"，最终呈现为
    "报告部分成功，有一节没能生成"。用户看到编码术语，根本想不到
    问题在一行配置上。

    拦截位置经过一次修正，现在的规矩是：

    - **生成路径**（`require_api_key=True`）拦下，报一条人话；
    - **能力查询路径**放行 —— "Key 写坏了"在能力层面就是"没有可用凭据"，
      而缺凭据本来就有合法的宽容模式（`serve` 先起来、`/health` 与
      `/v1/meta` 照常可用）。写坏凭据没理由比它更严，那会把自检能力
      一起关掉：排查的人连"服务支持哪些章节"都问不出来。
      生成请求仍会被拦，报的是同一条清晰文案。
    """

    def _strict(self, key: str) -> Settings:
        return Settings.from_env({f"{ENV_PREFIX}ZHIPU_API_KEY": key}).validate(
            require_api_key=True
        )

    def test_non_ascii_key_is_rejected_with_a_readable_message(self) -> None:
        with self.assertRaises(JieduError) as ctx:
            self._strict("abc秘密def")

        error = ctx.exception
        self.assertEqual(error.code, "CONFIGURATION_ERROR")
        self.assertIn("非 ASCII", error.message)
        # 说人话：要指向那一行配置，而不是丢一个编码术语。
        self.assertIn(f"{ENV_PREFIX}ZHIPU_API_KEY", error.message)
        # 只报位置，不回显内容 —— 报错常常进日志。
        self.assertEqual(error.detail.get("position"), 3)
        self.assertNotIn("秘密", error.message)
        self.assertNotIn("abc", error.message)

    def test_full_width_punctuation_is_caught_too(self) -> None:
        """全角标点是同一类错误的更隐蔽形态。

        肉眼看上去"就是那串字符"，但它是全角的，同样发不出去。
        """
        with self.assertRaises(JieduError):
            self._strict("abc。def")

    def test_ascii_key_passes(self) -> None:
        settings = Settings.from_env({f"{ENV_PREFIX}ZHIPU_API_KEY": "sk-AbCd1234.efGH"})
        self.assertTrue(settings.api_key.startswith("sk-"))
        settings.validate(require_api_key=True)

    def test_capability_paths_accept_a_missing_key(self) -> None:
        """缺凭据的宽容模式：`serve` 起得来，`/health` 与 `/v1/meta` 可用。"""
        self.assertEqual(Settings.from_env({}).api_key, "")
        Settings.from_env({}).validate(require_api_key=False)

    def test_capability_paths_also_accept_a_broken_key(self) -> None:
        """写坏了也放行 —— 但它仍然拦得住生成。

        这条是本类里最容易写反的一条：直觉上"配置错了就该早点报"，
        可代价是自检端点一起没了。写错 Key 的人最需要的恰恰是
        "先确认服务本身没问题、再看请求为什么 503"。
        """
        settings = Settings.from_env({f"{ENV_PREFIX}ZHIPU_API_KEY": "换个中文试试"})
        settings.validate(require_api_key=False)
        with self.assertRaises(JieduError) as ctx:
            settings.validate(require_api_key=True)
        self.assertIn("非 ASCII", ctx.exception.message)

    def test_mock_tier_is_not_blocked_by_a_junk_key(self) -> None:
        """离线档位不该被一行用不上的垃圾配置挡住。

        `mock` 不联网、不读 Key，而它最主要的用途是"还没有 Key 的人
        先跑通一遍" —— 那种情况下 `.env` 里往往留着一行没删的占位文本。
        因为一行用不上的内容而挡住整条离线路径，是把校验用错了地方。
        """
        settings = Settings.from_env(
            {
                f"{ENV_PREFIX}LLM": "mock",
                f"{ENV_PREFIX}ZHIPU_API_KEY": "还没替换的占位文本",
            }
        )
        self.assertEqual(settings.llm, "mock")
        settings.validate(require_api_key=True)

    def test_broken_key_keeps_the_service_alive_but_blocks_generation(self) -> None:
        """组合根上的完整行为：能起来、能自检、不能生成。

        这是"Key 写坏了"该有的样子。此前它是一条
        `'latin-1' codec can't encode ...`，被当作某一节生成失败
        吞进报告，最后呈现为"部分成功"。
        """
        from bazi_jiedu.application.service import create_default_service
        from bazi_jiedu.infrastructure.llm.missing_key import MissingApiKeyProvider

        with support.patched_env(**{f"{ENV_PREFIX}ZHIPU_API_KEY": "把这里换成你的新Key"}):
            with self.assertRaises(JieduError) as ctx:
                create_default_service(require_api_key=True)
            self.assertIn("非 ASCII", ctx.exception.message)

            service = create_default_service(require_api_key=False)
            self.assertIsInstance(service.deps.llm, MissingApiKeyProvider)

            # 只读端点照常；生成请求 503，且说的是同一件事。
            meta = handle("GET", "/v1/meta", {}, None, service=service)
            self.assertEqual(meta.status, 200)
            response = handle(
                "POST",
                "/v1/readings",
                {},
                {"chart": support.load_chart()},
                service=service,
            )
            self.assertEqual(response.status, 503)
            message = str(response.body["error"]["message"])
            self.assertIn("非 ASCII", message)
            self.assertNotIn("latin-1", message)

    def test_explicit_key_is_validated_in_the_composition_root(self) -> None:
        """显式传入的 `api_key` 绕过了 `Settings`，所以组合根要单独查一次。

        漏了这一处，同一个缺陷会从另一扇门走进来。
        """
        from bazi_jiedu.application.service import create_default_service

        with self.assertRaises(JieduError) as ctx:
            create_default_service(api_key="sk-中文后缀", require_api_key=True)
        self.assertEqual(ctx.exception.code, "CONFIGURATION_ERROR")


# --------------------------------------------------------------------------- #
# 凭据三态
# --------------------------------------------------------------------------- #

class TestCredentialGrace(unittest.TestCase):
    """生成路径严格、能力查询路径宽松 —— 两条路径分开是有意的。

    这几条用例会把进程环境里的 `BAZI_JIEDU_*` 全部清掉再跑。
    不清的话，"缺 Key 会失败"这条断言在**本机恰好配了 Key** 时会失败，
    而失败信息（"期望报错但没报"）完全指向错误的方向。
    """

    def _env(self, **overrides: str) -> Any:
        return mock.patch.dict(os.environ, support.clean_env(**overrides), clear=True)

    def test_generation_path_fails_without_a_key(self) -> None:
        from bazi_jiedu.application.service import create_default_service

        with self._env(), self.assertRaises(JieduError) as ctx:
            create_default_service(require_api_key=True)
        self.assertEqual(ctx.exception.code, "CONFIGURATION_ERROR")

    def test_capability_path_starts_without_a_key(self) -> None:
        """进程启动即崩，等于把自检能力一起关掉了。

        负载均衡器与运维都靠 `/health` 判断"这个实例能不能收流量"。
        如果缺 Key 就起不来，那它在配好凭据之前连"我缺凭据"都说不出来。
        """
        from bazi_jiedu.application.service import create_default_service
        from bazi_jiedu.infrastructure.llm.missing_key import MissingApiKeyProvider

        with self._env():
            service = create_default_service(require_api_key=False)
        response = handle("GET", "/health", {}, None, service=service)
        self.assertEqual(response.status, 200)
        self.assertIsInstance(service.deps.llm, MissingApiKeyProvider)

    def test_missing_key_provider_fails_on_call_not_on_construction(self) -> None:
        """构造通过、调用报错 —— 这正是"能自检、不能生成"的实现方式。"""
        from bazi_jiedu.application.ports import LLMMessage
        from bazi_jiedu.infrastructure.llm.missing_key import MissingApiKeyProvider

        provider = MissingApiKeyProvider()
        with self.assertRaises(JieduError) as ctx:
            provider.complete(
                LLMRequest(messages=(LLMMessage(role="user", content="hi"),), model="glm-4.6")
            )
        self.assertEqual(ctx.exception.code, missing_api_key_error().code)

    def test_mock_provider_mode_needs_no_key_at_all(self) -> None:
        """`llm=mock` 是离线模式：不联网、不要凭据。

        它存在的理由不是省钱，而是让"没有网络、没有 Key"的环境
        （CI、演示页、别人的笔记本）也能跑出结构完整的报告 ——
        否则任何人想看一眼真实报告长什么样，都得先申请一个 Key。
        """
        from bazi_jiedu.application.service import create_default_service
        from bazi_jiedu.infrastructure.llm.mock import MockLLMProvider

        with self._env(**{f"{ENV_PREFIX}LLM": "mock"}):
            settings = Settings.from_env()
            service = create_default_service(require_api_key=True)

        self.assertEqual(settings.llm, "mock")
        self.assertFalse(settings.api_key_configured)
        self.assertIsInstance(service.deps.llm, MockLLMProvider)


# --------------------------------------------------------------------------- #
# 标准库 HTTP 适配器
# --------------------------------------------------------------------------- #

class TestStdlibHttpAdapter(unittest.TestCase):
    """真实起一个服务器、发真实 HTTP 请求。

    内核已经单独测过了，这里测的是**适配器**：请求体读取、Content-Length、
    chunked 写出、CORS 头。这些代码很薄，但薄代码出错的代价最大 ——
    内核全绿而线上 502，最难排查的正是这种。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls._ctx = support.offline_service()
        cls.service = cls._ctx.__enter__()
        cls.server = build_server(service=cls.service, host="127.0.0.1", port=0, cors_origin="*")
        cls.port = int(cls.server.server_address[1])
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls._ctx.__exit__(None, None, None)

    def _request(
        self, method: str, path: str, payload: Any = None, *, raw: bytes | None = None
    ) -> tuple[int, dict[str, str], str]:
        data = raw if raw is not None else (
            json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        )
        request = URLRequest(f"{self.base}{path}", data=data, method=method)
        request.add_header("Content-Type", "application/json")
        try:
            with urlopen(request, timeout=30) as response:
                return response.status, dict(response.headers), response.read().decode("utf-8")
        except HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read().decode("utf-8")

    def _submit_and_wait(self) -> str:
        status, _, text = self._request("POST", "/v1/readings", {"chart": support.load_chart()})
        self.assertEqual(status, 202)
        task_id: str = json.loads(text)["taskId"]
        support.wait_for(self.service, task_id)
        return task_id

    def test_index_and_health_over_the_wire(self) -> None:
        status, headers, text = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["Content-Type"])
        self.assertEqual(json.loads(text)["name"], "bazi-jiedu")

        status, _, text = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(text)["status"], "ok")

    def test_cors_header_is_present(self) -> None:
        """跨域头必须在**每一个**响应上，包括错误响应。

        只在 200 上加，前端在收到 400 时读不到响应体 —— 于是它只能
        显示"请求失败"，而真正的原因（参数写错）就永远到不了用户眼前。
        """
        _, headers, _ = self._request("GET", "/health")
        self.assertEqual(headers["Access-Control-Allow-Origin"], "*")
        _, headers, _ = self._request("GET", quote("/v1/不存在"))
        self.assertEqual(headers["Access-Control-Allow-Origin"], "*")

    def test_options_preflight(self) -> None:
        status, headers, _ = self._request("OPTIONS", "/v1/readings")
        self.assertEqual(status, 204)
        self.assertIn("POST", headers["Access-Control-Allow-Methods"])

    def test_full_flow_post_poll_export(self) -> None:
        """端到端：提交 → 轮询 → 导出 Markdown。这是 Web 端要走的完整路径。"""
        task_id = self._submit_and_wait()

        status, _, text = self._request("GET", f"/v1/readings/{task_id}")
        self.assertEqual(status, 200)
        self.assertIn(json.loads(text)["status"], ("succeeded", "partial"))

        status, headers, markdown = self._request(
            "GET", f"/v1/readings/{task_id}/export?format=markdown"
        )
        self.assertEqual(status, 200)
        self.assertIn("text/markdown", headers["Content-Type"])
        self.assertIn("bazi-reading-", headers["Content-Disposition"])
        self.assertTrue(markdown.startswith("# 八字解读报告"))

    def test_query_string_reaches_the_kernel(self) -> None:
        """查询串要真的传到内核手里，而不是被适配器丢掉。

        丢了的话 `?redact=false` 会被静默忽略 —— 一个"参数明明写了却没生效"
        的问题，而且方向还是往"更安全"的一侧，所以更不容易被发现。
        """
        task_id = self._submit_and_wait()
        _, _, text = self._request(
            "GET", f"/v1/readings/{task_id}/export?format=json&redact=false"
        )
        self.assertNotIn("redacted", json.loads(text))

    def test_invalid_json_body_is_400_not_500(self) -> None:
        status, _, text = self._request("POST", "/v1/readings", raw="{坏 JSON".encode())
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(text)["error"]["code"], "INVALID_JSON")

    def test_oversized_body_is_rejected_without_reading_it(self) -> None:
        """请求体上限必须在**读取之前**生效。

        读进来再判断，等于没防 —— 内存已经吃掉了。

        还有一个更隐蔽的后果：既然**没读完**，`Content-Length` 声称的那些
        字节就留在缓冲区里，会被当成下一个请求的请求行。HTTP/1.1 默认
        keep-alive，于是服务端会报出一串与任何真实请求都无关的
        400/414，而客户端那条本来合法的后续请求也会莫名失败。
        所以这条用例同时钉住"必须显式关连接"。
        """
        status, headers, text = self._request("POST", "/v1/readings", raw=b"x" * (MAX_BODY_BYTES + 1))
        self.assertEqual(status, 413)
        self.assertEqual(json.loads(text)["error"]["code"], "PAYLOAD_TOO_LARGE")
        self.assertEqual(headers.get("Connection", "").lower(), "close")

    def test_sse_over_http_is_chunked(self) -> None:
        """SSE 必须走 chunked：长度事先不可知。

        若不 chunked 又不给 Content-Length，客户端只能靠断开连接判断结束 ——
        它会一直挂到超时。
        """
        task_id = self._submit_and_wait()
        status, headers, text = self._request("GET", f"/v1/readings/{task_id}/events")
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", headers["Content-Type"])
        self.assertEqual(headers.get("Transfer-Encoding"), "chunked")
        events = _parse_sse(text)
        self.assertEqual(events[0][0], "open")
        self.assertEqual(events[-1][0], "done")

    def test_unknown_path_over_the_wire(self) -> None:
        """路径必须百分号编码 —— 请求行只能是 ASCII。

        直接发非 ASCII 会被 http.server 判为非法请求行（414），
        根本到不了内核。这不是我们的缺陷：HTTP 协议本来就要求
        非 ASCII 一律编码。这里顺便把"编码过的路径也能落成 404"钉住。
        """
        status, _, text = self._request("GET", quote("/v1/没有这个"))
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(text)["error"]["code"], "NOT_FOUND")

    def test_response_is_valid_utf8_chinese(self) -> None:
        """中文必须以 UTF-8 原样输出，不能被转义成 `\\uXXXX`。

        转义后 JSON 仍然合法，但任何用眼睛看响应体的人（排障、写文档）
        都会读到一屏乱码；而对小程序这类前端，转义还会显著撑大响应体。
        """
        _, headers, text = self._request("GET", "/v1/sections")
        self.assertIn("charset=utf-8", headers["Content-Type"].lower())
        # 断言值从响应自身取，不写死某个章节标题 ——
        # 默认章节集由 `audience` 决定（ADR-19），写死标题会让这条
        # 与"中文没被转义"毫无关系的用例，在换章节集时莫名其妙变红。
        payload = json.loads(text)
        self.assertTrue(payload["sections"], "目录不该是空的")
        self.assertIn(payload["sections"][0]["title"], text)
        self.assertIn(payload["sectionSetLabel"], text)
        self.assertNotIn("\\u", text)


class TestFunReadingSurface(unittest.TestCase):
    """趣味集在渲染层面的对外表现：标题自报家门。"""

    def test_fun_title_says_it_is_the_fun_version(self) -> None:
        """趣味档的标题必须让读者一眼看出"这是轻松版"。

        同一张盘的分析版语气完全不同；标题一样的话，读者会拿逐条核对
        推演链条的标准来读它 —— 而趣味版本来就不打算逐条展开。
        标题是读者一定会看到的那句话。
        """
        report = support.read_report(audience="fun")
        self.assertTrue(to_markdown(report).startswith("# 八字趣味解读"))
        self.assertIn("八字趣味解读", to_html(report))

    def test_other_audiences_keep_the_plain_title(self) -> None:
        """反例：其余读者类型的标题一个字都不该变 —— 既有习惯与快照都依赖它。"""
        for audience in ("beginner", "practitioner"):
            with self.subTest(audience=audience):
                report = support.read_report(audience=audience)
                self.assertTrue(to_markdown(report).startswith("# 八字解读报告"))


if __name__ == "__main__":
    unittest.main()
