"""FastAPI 适配器（可选依赖）。

## 为什么这个模块必须存在

`fastapi_app` 是**唯一一个"平时不会被执行到"的入口**：核心零依赖，
生产环境不一定装 FastAPI，CI 也不一定会跑到它。于是它成了最容易腐烂的
一块 —— 而它恰好又是线上真正的入口。

这不是假想的风险，本轮就撞了两次：
  - `include_in_schema` 没设，`/docs` 里挂着 4 个不存在的端点；
  - 9 个手写 operation 对象全都没有 `operationId`，SDK 生成器只能自己编名字。
两个都不会让任何请求失败，只会让**接入方**看到一份错的文档。

## 缺依赖就跳过，而不是失败

FastAPI 在 `pyproject.toml` 的 `[server]` 可选依赖里。没装它的环境
（比如只跑核心链路的部署机）不该因为这个模块而红 —— 那会让"零依赖"
这个定位变成一个谎：嘴上说核心不需要 FastAPI，测试却要求装它。

## 测什么

重点是**两个适配器行为一致**。它们共用 `router.handle`，差异只可能出在
"协议解析"与"写出"这两段薄代码里 —— 而这正是最不容易被肉眼发现问题的
地方。所以这里有一整组"同样的请求，两个适配器给出同样的状态码与错误码"。
"""

from __future__ import annotations

import os
import unittest
from collections import Counter
from typing import Any
from unittest import mock

import support
from bazi_jiedu.domain.constants import DEFAULT_AUDIENCE
from bazi_jiedu.domain.sections import default_registry, resolve_section_set
from bazi_jiedu.infrastructure.config import ENV_PREFIX
from bazi_jiedu.interfaces.api.router import ENDPOINTS, Response, handle

try:
    from fastapi.testclient import TestClient

    HAVE_FASTAPI = True
except ModuleNotFoundError:  # pragma: no cover - 取决于运行环境
    HAVE_FASTAPI = False

requires_fastapi = unittest.skipUnless(
    HAVE_FASTAPI, "未安装 FastAPI（pip install 'bazi-jiedu[server]'）"
)


@requires_fastapi
class TestOpenAPIContract(unittest.TestCase):
    """`/docs` 是接入方了解这个服务的**唯一**入口，它必须是准的。"""

    @classmethod
    def setUpClass(cls) -> None:
        from bazi_jiedu.interfaces.api import fastapi_app

        cls._ctx = support.offline_service()
        cls.service = cls._ctx.__enter__()
        cls.client = TestClient(fastapi_app.create_app(service=cls.service))
        cls.spec = cls.client.get("/openapi.json").json()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._ctx.__exit__(None, None, None)

    def _operations(self) -> list[tuple[str, str, dict[str, Any]]]:
        return [
            (method.upper(), path, op)
            for path, methods in self.spec["paths"].items()
            for method, op in methods.items()
        ]

    def test_documented_endpoints_equal_declared_endpoints(self) -> None:
        """文档里的端点必须**恰好**等于 `router.ENDPOINTS`。

        两个方向都要卡住：
          - 少了 → 文档漏了一个真能用的接口，接入方不知道它存在；
          - 多了 → 文档承诺了一个 404 的接口，接入方照它写代码。
        第二个方向尤其容易漏：catch-all 是"多加一个路由"，代码上很自然，
        而它的后果只体现在文档里。
        """
        documented = sorted((method, path) for method, path, _ in self._operations())
        declared = sorted((spec.method, spec.path) for spec in ENDPOINTS)
        self.assertEqual(documented, declared)
        for path in self.spec["paths"]:
            self.assertNotIn("full_path", path, "catch-all 不该出现在对外文档里")

    def test_every_operation_has_a_stable_operation_id(self) -> None:
        """每个操作都要有 `operationId`，且互不相同。

        没有它，openapi-typescript / orval / openapi-generator 会自己编名字 ——
        编出来的名字跟路径挂钩，于是改一次 URL 就会让调用方的代码被批量改名。
        而 `operationId` 一旦定下就是契约的一部分，不能随便动。
        """
        ids = [op.get("operationId") for _, _, op in self._operations()]
        self.assertTrue(all(ids), f"有操作缺少 operationId：{ids}")
        duplicates = [name for name, count in Counter(ids).items() if count > 1]
        self.assertEqual(duplicates, [])
        self.assertEqual(set(ids), {spec.operation_id for spec in ENDPOINTS})

    def test_every_operation_declares_the_full_error_surface(self) -> None:
        """文档里的错误码要和 `ERROR_STATUS` 对得上。

        前端按错误码写分支，文档漏一个它就会在线上第一次遇到它 ——
        而那正是最不适合临时做决定的时候。
        """
        for method, path, op in self._operations():
            with self.subTest(endpoint=f"{method} {path}"):
                responses = op["responses"]
                for code in ("400", "404", "410", "422", "429", "502", "503"):
                    self.assertIn(code, responses)
                spec = next(
                    item
                    for item in ENDPOINTS
                    if item.method == method and item.path == path
                )
                self.assertIn(str(spec.success_status), responses)

    def test_path_parameters_are_documented(self) -> None:
        for method, path, op in self._operations():
            if "{taskId}" not in path:
                continue
            with self.subTest(endpoint=f"{method} {path}"):
                names = [p["name"] for p in op.get("parameters", [])]
                self.assertIn("taskId", names)

    def test_openapi_generation_emits_no_warnings(self) -> None:
        """生成文档时不该有警告。

        曾经有过：catch-all 进了 schema，于是每个 method 都在同一个函数上
        生成 operationId，FastAPI 反复警告"operationId 重复"。
        警告不是错误，所以它会一直在那儿，直到有人去看 —— 而没人会去看。
        """
        import warnings

        from bazi_jiedu.interfaces.api import fastapi_app

        application = fastapi_app.create_app(service=self.service)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            application.openapi()
        suspicious = [
            str(item.message)
            for item in caught
            if "operationId" in str(item.message) or "Operation ID" in str(item.message)
        ]
        self.assertEqual(suspicious, [])


@requires_fastapi
class TestFastApiAdapterBehavesLikeTheKernel(unittest.TestCase):
    """同样的请求，两个适配器给出同样的结果。

    这不是"重复测试"：内核已经被单独测过，这里测的是**转述有没有走样**。
    请求体读取、状态码、错误体形状、SSE 分块 —— 都是在适配器里才可能出错的东西。
    """

    @classmethod
    def setUpClass(cls) -> None:
        from bazi_jiedu.interfaces.api import fastapi_app

        cls._ctx = support.offline_service()
        cls.service = cls._ctx.__enter__()
        cls.client = TestClient(fastapi_app.create_app(service=cls.service))  # type: ignore[arg-type]

    @classmethod
    def tearDownClass(cls) -> None:
        cls._ctx.__exit__(None, None, None)

    def _kernel(self, method: str, path: str, body: Any = None) -> Response:
        return handle(method, path, {}, body, service=self.service)

    # ------------------------------------------------------------ 只读端点 --
    def test_read_only_endpoints(self) -> None:
        for path in ("/", "/health", "/v1/meta", "/v1/sections"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
                self.assertEqual(self._kernel("GET", path).status, 200)

    def test_missing_task_is_404_in_both(self) -> None:
        self.assertEqual(self.client.get("/v1/readings/rd_不存在").status_code, 404)
        self.assertEqual(self._kernel("GET", "/v1/readings/rd_不存在").status, 404)

    def test_unknown_path_is_404_not_a_crash(self) -> None:
        """catch-all 把**所有**路径都收进来了，所以"未知路径"的处理
        完全依赖内核的 404 分支 —— 这条路径是 FastAPI 上独有的风险。"""
        response = self.client.get("/v1/完全不存在")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "NOT_FOUND")

    def test_wrong_method_is_405_in_both(self) -> None:
        self.assertEqual(self.client.post("/v1/meta").status_code, 405)
        self.assertEqual(self._kernel("POST", "/v1/meta").status, 405)

    def test_invalid_json_body_is_400_in_both(self) -> None:
        response = self.client.post(
            "/v1/readings", content="{坏".encode(), headers={"content-type": "application/json"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "INVALID_JSON")

    def test_empty_body_is_400(self) -> None:
        response = self.client.post("/v1/readings")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "INVALID_OPTION")

    def test_non_object_body_is_400(self) -> None:
        response = self.client.post("/v1/readings", json=[1, 2, 3])
        self.assertEqual(response.status_code, 400)

    def test_invalid_chart_is_400(self) -> None:
        response = self.client.post("/v1/readings", json={"chart": {"八字": "不是合法结构"}})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "INVALID_CHART")

    # --------------------------------------------------------------- 全流程 --
    def test_full_flow_post_poll_export(self) -> None:
        created = self.client.post("/v1/readings", json={"chart": support.load_chart()})
        self.assertEqual(created.status_code, 202)
        self.assertIn("Location", created.headers)
        task_id = created.json()["taskId"]

        support.wait_for(self.service, task_id)

        record = self.client.get(f"/v1/readings/{task_id}").json()
        self.assertIn(record["status"], ("succeeded", "partial"))

        exported = self.client.get(f"/v1/readings/{task_id}/export?format=markdown")
        self.assertEqual(exported.status_code, 200)
        self.assertIn("text/markdown", exported.headers["content-type"])
        self.assertTrue(exported.text.startswith("# 八字解读报告"))

    def test_json_export_defaults_to_redacted(self) -> None:
        created = self.client.post(
            "/v1/readings", json={"chart": support.load_chart(), "sections": ["overview"]}
        )
        task_id = created.json()["taskId"]
        support.wait_for(self.service, task_id)
        payload = self.client.get(f"/v1/readings/{task_id}/export?format=json").json()
        self.assertTrue(payload["redacted"])

    def test_delete_then_get_is_410(self) -> None:
        created = self.client.post(
            "/v1/readings", json={"chart": support.load_chart(), "sections": ["overview"]}
        )
        task_id = created.json()["taskId"]
        support.wait_for(self.service, task_id)

        self.assertEqual(self.client.delete(f"/v1/readings/{task_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/v1/readings/{task_id}").status_code, 410)

    def test_chinese_is_not_escaped(self) -> None:
        """自定义响应类接管了序列化，`ensure_ascii=False` 不能被丢掉。

        丢掉之后 JSON 仍然合法、PHP/JS 也能解析，但任何用眼睛读响应体的人
        都会看到一屏 `\\uXXXX`；对小程序的响应体大小也有可观影响。

        期望值**从响应自身取**，不写死章节名：ADR-19 之后默认章节集由
        `audience` 决定，写死一个标题就等于把用例钉在某一套上 ——
        换默认集时它会红，而它要守的「中文没被转义」其实完全没坏。
        """
        response = self.client.get("/v1/sections")
        title = response.json()["sections"][0]["title"]
        self.assertTrue(title, "目录第一项的标题为空，这条断言就失去意义了")
        self.assertIn(title, response.text)
        self.assertNotIn("\\u", response.text)

    def test_sse_stream_is_delivered(self) -> None:
        created = self.client.post(
            "/v1/readings", json={"chart": support.load_chart(), "sections": ["overview"]}
        )
        task_id = created.json()["taskId"]
        support.wait_for(self.service, task_id)

        with self.client.stream("GET", f"/v1/readings/{task_id}/events") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("text/event-stream", response.headers["content-type"])
            body = "".join(response.iter_text())
        self.assertIn("event: open", body)
        self.assertIn("event: done", body)

    def test_unavailable_report_surfaces_as_partial_task(self) -> None:
        """整节失败时任务要变成 `partial` 而不是「成功」。

        前端按 `status` 决定要不要提示"部分内容未能生成"。
        报成功就等于把缺口藏起来。

        ## 故障清单为什么从注册表反推

        这里原先写死了一份 6 个标题的清单，注释说"哪天新增了章节，
        这条用例会**故意**失败，提醒把它也加进来"。听着稳妥，实际不是：
        那份清单里**有 4 个标题早就和真实章节名对不上**（比如写着
        「五行力量与喜忌」，而注册表里是「五行力量与日主旺衰」），
        于是故障只注入进 2 个章节 —— 剩下 4 节照常生成，
        而断言恰好落在 `("partial","failed")` 上，所以它一直绿着。
        更要命的是那份清单**再也不会**因为新增章节而红：它已经失去
        了漂移检测能力，只剩"看起来在检测"。

        写死的清单不是提醒，是一个会静默失效的开关。
        改成反推之后，"新增章节"不再需要谁来提醒 —— 它自动进清单。
        代价是丢了那声提醒，换来的是**永远不会再静默失效**，这笔划算。
        """
        from bazi_jiedu.infrastructure.llm.mock import MockLLMProvider

        # 让本次请求涉及的**每一节**都拿不到输出：连续不可用会耗尽重试与降级档
        labels = [
            default_registry().get(key).label
            for key in resolve_section_set(DEFAULT_AUDIENCE)
        ]
        self.assertTrue(labels, "默认章节集是空的，这条用例就什么也没测到")
        provider = MockLLMProvider(unavailable_times=dict.fromkeys(labels, 3))
        with support.offline_service(llm=provider) as service:
            from bazi_jiedu.interfaces.api import fastapi_app

            client = TestClient(fastapi_app.create_app(service=service))  # type: ignore[arg-type]
            created = client.post("/v1/readings", json={"chart": support.load_chart()})
            record = support.wait_for(service, created.json()["taskId"])

        self.assertIn(record.status, ("partial", "failed"))
        self.assertNotEqual(record.status, "succeeded")
        # 把"整节失败"这件事本身也断言掉。只断言 status 会漏掉一种情况：
        # 万一只有一节失败，`partial` 照样成立，而这个用例的名字与
        # 文档都承诺的是"整节失败"—— 那时它测的东西已经不是它说的事了。
        report = record.report
        if report is None:  # pragma: no cover - 只在用例失败时走到
            self.fail("终态任务没有报告，无从判断章节是否可用")
        self.assertEqual(
            report.usable_sections,
            (),
            "并非所有章节都失败了 —— 故障注入没盖住实际的章节标题",
        )

    def test_lazy_app_attribute_does_not_explode(self) -> None:
        """`app` 是 PEP 562 惰性属性。

        模块级 `app = create_app()` 会让 import 带上副作用（读环境变量、
        构造 LLM 客户端），于是"只想 import 一下 ENDPOINTS"的测试被逼着
        先配好 Key。惰性之后 `uvicorn ...:app` 依然可用。

        注意 `dir(模块)` **不会**列出 `app` —— PEP 562 只挂 `__getattr__`，
        不挂 `__dir__`。所以这里用的是取值而不是 `hasattr`/`in dir()`，
        那两种写法都会得到"看起来没有 app"的错误结论。
        """
        from bazi_jiedu.interfaces.api import fastapi_app

        self.assertTrue(fastapi_app.FASTAPI_AVAILABLE)
        self.assertIsNotNone(fastapi_app.app)
        self.assertEqual(type(fastapi_app.app).__name__, "FastAPI")
        # 惰性单例：第二次取到的是同一个对象，不会重复构造
        self.assertIs(fastapi_app.app, fastapi_app.app)

    def test_default_service_starts_without_credentials(self) -> None:
        """`uvicorn ...:app` 在缺凭据时也要能起来。

        这与零依赖的 `build_server` 是同一条规矩：进程启动即崩，
        等于把自检能力一起关掉了。`/health` 与 `/v1/meta` 恰恰是
        配好凭据**之前**唯一的确认手段。
        """
        from bazi_jiedu.interfaces.api import fastapi_app

        with mock.patch.dict(
            os.environ, support.clean_env(**{f"{ENV_PREFIX}LLM": "zhipu"}), clear=True
        ):
            app = fastapi_app.create_app()
            client = TestClient(app)  # type: ignore[arg-type]
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/v1/meta").status_code, 200)
            # 而真正需要凭据的生成请求会明确报 503，不是静默失败
            response = client.post("/v1/readings", json={"chart": support.load_chart()})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["error"]["code"], "CONFIGURATION_ERROR")

    def test_missing_dependency_error_is_actionable(self) -> None:
        """缺依赖时的报错要给出安装命令。

        只说"未安装 FastAPI"，使用者会去 `pip install fastapi` ——
        那会漏掉 uvicorn，然后在启动时再撞一次墙。
        """
        from bazi_jiedu.interfaces.api import fastapi_app

        original = fastapi_app.FASTAPI_AVAILABLE
        try:
            fastapi_app.FASTAPI_AVAILABLE = False
            with self.assertRaises(ModuleNotFoundError) as ctx:
                fastapi_app.create_app()
            message = str(ctx.exception)
            self.assertIn("bazi-jiedu[server]", message)
            self.assertIn("serve", message)
        finally:
            fastapi_app.FASTAPI_AVAILABLE = original


class TestFastApiImportIsHarmlessWithoutTheDependency(unittest.TestCase):
    """**不 skip** —— 这一组测的是"没装 FastAPI 时也不会炸"。

    受控的模块级 `try/except ModuleNotFoundError` 是刻意的设计：
    函数内局部导入会毁掉 `/openapi.json`（`from __future__ import annotations`
    让注解在运行时无法求值），而模块级裸导入会让缺依赖的机器连
    `import bazi_jiedu.interfaces` 都做不到。这条用例守住这个取舍。
    """

    def test_module_imports_and_reports_availability_flag(self) -> None:
        from bazi_jiedu.interfaces.api import fastapi_app

        self.assertIsInstance(fastapi_app.FASTAPI_AVAILABLE, bool)
        self.assertEqual(fastapi_app.FASTAPI_AVAILABLE, HAVE_FASTAPI)

    def test_declared_exports_exclude_the_lazy_app(self) -> None:
        """`app` 不进 `__all__`。

        它是 PEP 562 惰性属性，模块级并不存在这个名字 ——
        列进 `__all__` 会让 `from ... import *` 意外触发一次完整的应用构造
        （读环境变量、构造 LLM 客户端），而且 `create_default_service`
        在缺 Key 时会直接抛错。
        """
        from bazi_jiedu.interfaces.api import fastapi_app

        self.assertNotIn("app", fastapi_app.__all__)
        self.assertIn("create_app", fastapi_app.__all__)

    def test_unknown_attribute_raises_attribute_error(self) -> None:
        """`__getattr__` 必须对别的名字抛 `AttributeError`。

        不抛（比如 return None）会让 `hasattr` 永远为真，
        而 `from ... import 某物` 会静默拿到 None。
        """
        from bazi_jiedu.interfaces.api import fastapi_app

        with self.assertRaises(AttributeError):
            fastapi_app.不存在的名字  # noqa: B018


# 曾经这里有一份写死的 6 个章节标题清单（`_ALL_SECTION_LABELS`），
# 用来给"全部章节都失败"注入故障。已删除，改为在用例里从注册表反推。
#
# 删除的理由值得留在这里，因为它的失效方式太隐蔽：那份清单里 4 个标题
# 与真实章节名不符（「五行力量与喜忌」vs 注册表的「五行力量与日主旺衰」），
# 于是故障只注入进 2 个章节，用例却因为断言接受 `partial` 而一直通过。
# 它写在注释里的自我说明是"新增章节时会故意失败提醒你"—— 恰恰相反，
# 它既不提醒、也不再检测任何东西，只是安静地继续变绿。
#
# 教训：**凡是"靠人工同步的清单"，脱钩的那天不会有任何信号。**
# 要么从唯一真源反推，要么在清单旁边放一条断言，验证它确实与真源一致。


if __name__ == "__main__":
    unittest.main()
