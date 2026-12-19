"""`includeEvidence` 开关的测试。

依据（`sections[].evidence`）由 Python 推导、与模型无关，占整份报告体积约
57%~70%，而消费它的只有校验链路与机器消费方 —— 版面与小程序的读者看不到、
也不需要。所以它从「恒返回」改成「默认可缺省」。

三处最容易做漏的地方，下面各有一组用例守着：

    解析     `options` 与顶层两种写法都能生效，显式 `false` 不被短路
    序列化   `evidence` 是**整个键缺席**，不是空数组 —— 两者含义不同
    持久化   开关落在任务记录上，`POST` 的缓存命中响应与 `GET` 轮询
             必须**同一种呈现**，否则会出现"首次 19 KB、轮询 78 KB"

还有两处默认值与提交端**故意相反**，也各自有用例钉住：

    模型层 `to_dict()`   默认保真 —— CLI / Skill / 导出直接调它，替它们做
                         减法会悄悄丢信息
    `/export`           默认带依据 —— 契约 §9 承诺过，它是取证路径，
                         少一样东西就得重跑一次，代价是几万 token

把默认值写成"三处都统一"看起来更整齐，但那是把三种用途当成一种，
结果是每处都做错。
"""

from __future__ import annotations

import json
import unittest
from typing import Any

import support
from bazi_jiedu.application.dto import ReadingRequest
from bazi_jiedu.domain.constants import SECTION_SCHEMA_VERSION
from bazi_jiedu.interfaces.api.router import handle


def _without_evidence(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """去掉 `evidence` 键后的章节列表，用来比对"除了依据其余是否一致"。"""
    return [{k: v for k, v in section.items() if k != "evidence"} for section in sections]


def _submit(service: Any, **options: Any) -> Any:
    body: dict[str, Any] = {"chart": support.load_chart()}
    if options:
        body["options"] = options
    return handle("POST", "/v1/readings", {}, body, service=service)


def _poll(service: Any, task_id: str) -> Any:
    return handle("GET", f"/v1/readings/{task_id}", {}, None, service=service)


# --------------------------------------------------------------------------- #
# 解析
# --------------------------------------------------------------------------- #


class TestParsing(unittest.TestCase):
    """请求体里的开关要能被认出来，且认得出"显式不要"。"""

    def test_default_is_off(self) -> None:
        """不给就是不带。默认值给 false 是刻意的 —— 默认"带"意味着每个前端
        都要记得关，而需要记得做的事一定会有人漏；漏掉的那一端就是两三倍流量。
        """
        request = ReadingRequest.from_mapping({"chart": {}})
        self.assertFalse(request.include_evidence)

    def test_accepts_both_positions(self) -> None:
        """`options.includeEvidence` 与顶层 `includeEvidence` 都接受。

        与 `showVerdicts` / `includeTerms` 一致：接入方把开关放进 `options`
        还是放在顶层，不该导致行为不同。
        """
        cases = (
            {"options": {"includeEvidence": True}},
            {"includeEvidence": True},
            {"options": {"include_evidence": True}},
        )
        for extra in cases:
            with self.subTest(extra=extra):
                self.assertTrue(
                    ReadingRequest.from_mapping({"chart": {}, **extra}).include_evidence
                )

    def test_explicit_false_is_not_short_circuited(self) -> None:
        """显式的 `false` 不能被吞掉。

        这正是 `dto.py` 里 `_cascade` 那段注释警告过的坑：用 `a or b` 的写法
        时布尔 `False` 是假值，会被短路到下一个候选值 —— 「显式关闭」被静默忽略，
        而现象是"开关没生效"，极难归因。
        """
        request = ReadingRequest.from_mapping(
            {"chart": {}, "includeEvidence": False, "options": {"includeEvidence": True}}
        )
        self.assertFalse(request.include_evidence, "顶层显式 false 必须优先")

    def test_accepts_stringy_booleans(self) -> None:
        """表单/查询串风格的值也要认，`no` / `0` / `off` 都是否。"""
        for raw in ("no", "0", "off", "false"):
            with self.subTest(raw=raw):
                request = ReadingRequest.from_mapping(
                    {"chart": {}, "options": {"includeEvidence": raw}}
                )
                self.assertFalse(request.include_evidence)

    def test_effective_value_is_echoed_back(self) -> None:
        """生效值要出现在 `to_dict()` 里。

        体积没降下来时，第一件要确认的就是这个开关到底有没有被收到；
        静默忽略未知选项会让排障变成猜谜。
        """
        request = ReadingRequest.from_mapping({"chart": {}, "options": {"includeEvidence": True}})
        self.assertIs(request.to_dict()["options"]["includeEvidence"], True)


# --------------------------------------------------------------------------- #
# 序列化
# --------------------------------------------------------------------------- #


class TestSerialization(unittest.TestCase):
    """裁剪发生在序列化层，且裁的是"键"不是"内容"。"""

    def test_key_is_absent_not_empty(self) -> None:
        """不带依据时，`evidence` **整个键消失**，不是变成空数组。

        两种形态的含义不一样：空数组读起来像"这一节真的没有任何依据"
        （那是异常），键缺席才是"这一份没要依据"（常态）。
        消费方要靠这个区别判断自己拿到的是哪种。
        """
        payload = support.read_report().to_dict(include_evidence=False)
        for section in payload["sections"]:
            with self.subTest(section=section["key"]):
                self.assertNotIn("evidence", section)

    def test_rest_of_the_section_is_intact(self) -> None:
        """省的是依据，不是内容 —— 正文一个字段都不能少。"""
        payload = support.read_report().to_dict(include_evidence=False)
        for section in payload["sections"]:
            with self.subTest(section=section["key"]):
                self.assertIn("summary", section)
                self.assertIn("verdicts", section)
                self.assertIn("conclusion", section)
                self.assertIn("usage", section)
                self.assertEqual(section["status"], "ok")

    def test_model_serializer_defaults_to_full_fidelity(self) -> None:
        """模型层默认**保真**。

        `to_dict()` / `to_dict_redacted()` 被 CLI、Skill 与导出直接调用，
        它们都是机器消费方，替它们做减法会悄悄丢信息。要不要裁剪是传输层的事
        （HTTP 走 `options.includeEvidence`）—— 两处默认不同是设计，不是疏漏。
        """
        report = support.read_report()
        for payload in (report.to_dict(), report.to_dict_redacted()):
            with self.subTest(redacted=payload.get("redacted", False)):
                self.assertTrue(all("evidence" in s for s in payload["sections"]))

    def test_redaction_and_evidence_are_independent(self) -> None:
        """脱敏与"要不要依据"正交，四种组合都成立。

        前者管依据里能写什么，后者管要不要给依据 —— 互相替代不了。
        """
        report = support.read_report()
        for redacted in (False, True):
            for include_evidence in (False, True):
                with self.subTest(redacted=redacted, include_evidence=include_evidence):
                    payload = (
                        report.to_dict_redacted(include_evidence=include_evidence)
                        if redacted
                        else report.to_dict(include_evidence=include_evidence)
                    )
                    present = all("evidence" in s for s in payload["sections"])
                    self.assertEqual(present, include_evidence)


# --------------------------------------------------------------------------- #
# HTTP 响应
# --------------------------------------------------------------------------- #


class TestResponseCarriesTheFlag(unittest.TestCase):
    """默认不带；要带的显式开口，且**全程一致**。"""

    def test_default_poll_response_drops_evidence(self) -> None:
        with support.offline_service() as service:
            task_id = _submit(service).body["taskId"]
            support.wait_for(service, task_id)

            sections = _poll(service, task_id).body["report"]["sections"]
            self.assertTrue(sections, "章节不能为空，否则这条断言测不到东西")
            for section in sections:
                with self.subTest(section=section["key"]):
                    self.assertNotIn("evidence", section)

    def test_flag_survives_into_both_response_paths(self) -> None:
        """`POST` 的缓存命中响应与 `GET` 轮询必须同一种呈现。

        报告在生成时就构建好、存进任务记录，两条响应取自**同一条记录** ——
        开关不落在记录上，就会出现"首次响应 19 KB、轮询响应 78 KB"，
        而调用方从响应里看不出任何原因。
        """
        with support.offline_service() as service:
            support.wait_for(service, _submit(service).body["taskId"])

            # 第二次提交命中缓存 ⇒ 202 里直接带 report，不必等
            second = _submit(service, includeEvidence=True)
            self.assertEqual(second.status, 202)
            self.assertTrue(second.body["cached"], "这条用例依赖缓存命中路径")

            immediate = second.body["report"]["sections"]
            polled = _poll(service, second.body["taskId"]).body["report"]["sections"]
            self.assertEqual(immediate, polled)
            self.assertTrue(all("evidence" in s for s in immediate))

    def test_same_cached_report_served_both_ways(self) -> None:
        """同一份缓存报告，两种呈现 —— 且**只差依据**。

        这条同时证明两件事：开关是纯展示层的裁剪（不动生成结果），
        以及它不会把缓存键劈成两份（否则同一份命盘要各生成一次，
        白烧一遍 token）。
        """
        with support.offline_service() as service:
            support.wait_for(service, _submit(service).body["taskId"])

            lean = _submit(service).body
            full = _submit(service, includeEvidence=True).body
            self.assertTrue(lean["cached"] and full["cached"])

            self.assertEqual(
                _without_evidence(full["report"]["sections"]),
                lean["report"]["sections"],
            )
            self.assertNotEqual(full["report"]["sections"], lean["report"]["sections"])

    def test_evidence_is_the_bulk_of_the_payload(self) -> None:
        """体积差距要真的存在 —— 否则这个开关就没有存在的理由。"""
        with support.offline_service() as service:
            support.wait_for(service, _submit(service).body["taskId"])
            lean = len(json.dumps(_submit(service).body["report"], ensure_ascii=False))
            full = len(
                json.dumps(_submit(service, includeEvidence=True).body["report"], ensure_ascii=False)
            )
            self.assertGreater(full, lean * 1.5, f"full={full} lean={lean}")

    def test_effective_flag_is_echoed_in_the_task_payload(self) -> None:
        """任务载荷里回显生效值，前端不必靠猜。"""
        with support.offline_service() as service:
            task_id = _submit(service, includeEvidence=True).body["taskId"]
            self.assertIs(_poll(service, task_id).body["includeEvidence"], True)


# --------------------------------------------------------------------------- #
# 导出：默认与提交端相反
# --------------------------------------------------------------------------- #


class TestExportKeepsFullEvidence(unittest.TestCase):
    """导出默认**带**依据 —— 与提交端的默认刻意相反。

    提交是常规 UI 流量（越省越好，前端根本不看依据）；导出是有明确目的的
    取证动作，契约 §9 明确承诺过 json 导出含全部依据与断语锚点，供机器核对
    与审计。把它对齐成"也不带"会让审计方以为导出坏了。
    """

    def test_export_includes_evidence_by_default(self) -> None:
        with support.offline_service() as service:
            task_id = _submit(service).body["taskId"]  # 提交时没要依据
            support.wait_for(service, task_id)

            exported = handle(
                "GET",
                f"/v1/readings/{task_id}/export",
                {"format": "json"},
                None,
                service=service,
            )
            self.assertEqual(exported.status, 200)
            self.assertTrue(all("evidence" in s for s in exported.body["sections"]))

    def test_export_can_be_trimmed_explicitly(self) -> None:
        """要瘦身可以，但得明说。"""
        with support.offline_service() as service:
            task_id = _submit(service).body["taskId"]
            support.wait_for(service, task_id)

            exported = handle(
                "GET",
                f"/v1/readings/{task_id}/export",
                {"format": "json", "includeEvidence": "false"},
                None,
                service=service,
            )
            self.assertTrue(all("evidence" not in s for s in exported.body["sections"]))


# --------------------------------------------------------------------------- #
# 版本口径
# --------------------------------------------------------------------------- #


class TestSchemaVersionWentUp(unittest.TestCase):
    """`evidence` 变成可缺省是**形态**变化，必须留下版本信号。"""

    def test_version_claims_agree_with_the_code(self) -> None:
        """代码里的版本号必须与文档口径一致，且是**可执行**的断言。

        本模块有过"三处口径不一致"的真实教训（见 `.workbuddy/memory/`），
        而版本号是最容易漏的一处：改了常量忘了改文档，接入方就会照错的结构
        写解析 —— 而且两边都"看着没问题"。这里把它变成断言，漏一处就红。
        """
        architecture = (support.ROOT / "docs" / "architecture.md").read_text("utf-8")
        contract = (support.ROOT / "docs" / "api-contract.md").read_text("utf-8")
        prompt_design = (support.ROOT / "docs" / "prompt-design.md").read_text("utf-8")
        self.assertIn(f"| `SECTION_SCHEMA_VERSION` | `{SECTION_SCHEMA_VERSION}` |", architecture)
        self.assertIn(f'"sectionSchemaVersion": "{SECTION_SCHEMA_VERSION}"', contract)
        self.assertIn(f'SECTION_SCHEMA_VERSION = "{SECTION_SCHEMA_VERSION}"', prompt_design)

    def test_version_is_above_the_pre_switch_value(self) -> None:
        """2.2.0 是"依据恒返回"那一版的号 —— 越过它才算升过位。"""
        self.assertNotEqual(SECTION_SCHEMA_VERSION, "2.2.0")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
