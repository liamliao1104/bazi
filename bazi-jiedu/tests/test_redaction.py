"""PII 不变量与脱敏。

## 这里要守的规矩只有一条

**报告正文里从不出现民用时刻与地点 —— 与是否脱敏无关。**

这条规矩比"脱敏模式要擦掉某些字段"强得多，也更值得测：
后者只管一条导出路径，前者只管一件事 —— 报告里根本没有那些东西。
历法事实里的绝对时刻在**推导阶段**就被排除了（见 `CalendarRule`），
因为事实会进提示词，而模型有可能把看到的时刻复述进散文；
散文是脱敏擦不到的地方。

脱敏（`ReadingReport.redacted()`）是第二道防线，防的是"将来有人
往某个事实的 value 里塞了民用时刻"。所以两种模式都要测。
"""

from __future__ import annotations

import json
import unittest
from dataclasses import replace

import support
from bazi_jiedu.domain.models.report import EvidenceItem, ReadingReport
from bazi_jiedu.domain.redaction import (
    CHART_UNSAFE_KEYS,
    HIDDEN,
    UNSAFE_KEYS,
    scrub_text,
    scrub_value,
    without_keys,
)
from bazi_jiedu.interfaces.render import to_markdown, to_plain_text


class TestNoPiiInReports(unittest.TestCase):
    """真实命盘产出的报告，两种渲染模式、两种导出结构，都不含身份字面量。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.reports = {}
        for name in support.ALL_CHARTS:
            service = support.make_service()
            cls.reports[name] = service.read(
                support.make_request(support.load_chart(name))
            )

    def test_json_modes_are_clean(self) -> None:
        for name in support.ALL_CHARTS:
            tokens = support.pii_tokens(support.load_chart(name))
            with self.subTest(chart=name):
                report = self.reports[name]
                for label, payload in (
                    ("原始", report.to_dict()),
                    ("脱敏", report.to_dict_redacted()),
                    ("redacted()", report.redacted().to_dict()),
                ):
                    text = support.serialize(payload)
                    for token in tokens:
                        self.assertNotIn(token, text, f"{name} 的{label}结构漏出 {token!r}")

    def test_markdown_modes_are_clean(self) -> None:
        for name in support.ALL_CHARTS:
            tokens = support.pii_tokens(support.load_chart(name))
            with self.subTest(chart=name):
                report = self.reports[name]
                for label, text in (
                    ("md-原始", to_markdown(report, redacted=False)),
                    ("md-脱敏", to_markdown(report, redacted=True)),
                    ("text-原始", to_plain_text(report, redacted=False)),
                    ("text-脱敏", to_plain_text(report, redacted=True)),
                ):
                    for token in tokens:
                        self.assertNotIn(token, text, f"{name} 的{label}漏出 {token!r}")

    def test_derivation_is_still_shown(self) -> None:
        """摘掉民用时刻不等于摘掉讲解内容 —— 这是最容易一起搞坏的地方。"""
        report = self.reports[support.HANGZHOU]
        text = to_markdown(report, redacted=False)
        for section in report.sections:
            self.assertTrue(section.verdicts, f"{section.key} 没有断语")
            for entry in section.verdicts:
                with self.subTest(section=section.key):
                    self.assertIn(entry.verdict, text)
                    self.assertIn(entry.because, text)

    def test_calendar_facts_still_reach_json_consumers(self) -> None:
        """历法修正仍是排盘依据，只是不再上版面 —— 它必须还在 JSON 里。

        版面上不显示技术数据，不等于系统不再产出它们：Web、小程序与
        校验链路都读 JSON，把它们一并删掉才是真的丢信息。

        这里**扫全部章节**而不是点名 `overview`：默认章节集由 `audience`
        决定（ADR-19），而"历法事实在 JSON 里"这件事与它在哪一节无关 ——
        点名某一节只会让这条用例在换章节集时变红，测的东西却没变。
        """
        payload = self.reports[support.HANGZHOU].to_dict()
        blob = json.dumps(
            [section["evidence"] for section in payload["sections"]],
            ensure_ascii=False,
        )
        self.assertIn("longitudeOffsetMinutes", blob)
        self.assertIn("hourBranch", blob)

    def test_redacted_still_renders_all_sections(self) -> None:
        """脱敏不该把报告脱成空壳。"""
        report = self.reports[support.HANGZHOU]
        plain = to_markdown(report, redacted=False)
        redacted = to_markdown(report, redacted=True)
        self.assertEqual(plain.count("\n## "), redacted.count("\n## "))
        self.assertGreater(len(redacted), len(plain) * 0.9)

    def test_redaction_marks_the_export(self) -> None:
        payload = self.reports[support.HANGZHOU].to_dict_redacted()
        self.assertIs(payload["redacted"], True)
        self.assertNotIn("redacted", self.reports[support.HANGZHOU].to_dict())


class TestRedactionDoesNotMutate(unittest.TestCase):
    """脱敏必须产出副本。原报告被多方共享（任务表、缓存、导出），
    谁都不该有权改缓存里那一个。"""

    def test_original_is_untouched(self) -> None:
        report = support.make_service().read(support.make_request())
        before = support.serialize(report.to_dict())
        report.redacted()
        report.to_dict_redacted()
        to_markdown(report, redacted=True)
        self.assertEqual(support.serialize(report.to_dict()), before)

    def test_redacted_copy_differs_only_where_expected(self) -> None:
        report = support.make_service().read(support.make_request())
        copy = report.redacted()
        self.assertEqual(copy.report_id, report.report_id)
        self.assertEqual(copy.chart_fingerprint, report.chart_fingerprint)
        self.assertEqual(len(copy.sections), len(report.sections))


class TestScrubValue(unittest.TestCase):
    """递归剥离：这是"将来有人塞了 PII"的兜底网。"""

    def test_unsafe_keys_dropped_at_any_depth(self) -> None:
        payload = {
            "keep": 1,
            "birthTime": "1990-05-20 14:30:00",
            "nested": {"city": "杭州", "longitude": 120.1551, "deeper": [{"latitude": 30.2}]},
        }
        scrubbed = scrub_value(payload)
        self.assertEqual(scrubbed, {"keep": 1, "nested": {"deeper": [{}]}})

    def test_absolute_datetime_in_a_string_is_erased(self) -> None:
        self.assertEqual(scrub_text("出生时刻 1990-05-20 14:30:00 已隐去"), f"出生时刻 {HIDDEN} 已隐去")
        self.assertEqual(scrub_text("日期 1990/5/20"), f"日期 {HIDDEN}")
        self.assertEqual(scrub_text("农历 1990年5月20日"), f"农历 {HIDDEN}")

    def test_bare_years_are_kept(self) -> None:
        """裸年份不能擦。

        大运与流年的 `startYear = 1995`、`year = 2027` 是报告的正常内容；
        把它们擦掉，"你 2027 年进入下一步大运"这类叙述就彻底失据了。
        这是脱敏里最需要精确的一刀。
        """
        self.assertEqual(scrub_text("2027 年进入庚午大运"), "2027 年进入庚午大运")
        self.assertEqual(scrub_text("1995—2004 年间"), "1995—2004 年间")
        self.assertEqual(scrub_value({"startYear": 1995, "year": 2027}), {"startYear": 1995, "year": 2027})

    def test_name_key_is_not_globally_stripped(self) -> None:
        """`name` 不进递归剥离清单。

        神煞是 `shenSha.items[].name = "天乙贵人"` —— 把 `name` 当 PII 递归删掉，
        整张神煞表会变成一堆无名条目，报告直接残废。
        姓名只可能出现在命盘摘要顶层，因此单独处理。
        """
        self.assertNotIn("name", UNSAFE_KEYS)
        self.assertIn("name", CHART_UNSAFE_KEYS)
        payload = {"items": [{"name": "天乙贵人", "category": "贵人"}]}
        self.assertEqual(scrub_value(payload), payload)

    def test_container_types_preserved(self) -> None:
        """序列只改元素、不改容器类型 —— 否则前端要为空列表和空元组写两套分支。"""
        self.assertIsInstance(scrub_value(("a", "b")), tuple)
        self.assertIsInstance(scrub_value(["a", "b"]), list)

    def test_scalars_pass_through(self) -> None:
        for value in (1, 1.5, True, None, b"raw"):
            with self.subTest(value=value):
                self.assertEqual(scrub_value(value), value)

    def test_without_keys_only_touches_top_level(self) -> None:
        payload = {"name": "张三", "inner": {"name": "李四"}}
        self.assertEqual(without_keys(payload, ("name",)), {"inner": {"name": "李四"}})


class TestRecursiveNet(unittest.TestCase):
    """把 PII 塞进事实的 value，脱敏必须能捞回来。

    这是对"第二道防线"的**主动攻击测试**：不依赖当前代码恰好干净，
    而是模拟将来某条新规则不小心把民用时刻写进事实的情形。
    """

    def _report_with_injected_pii(self) -> ReadingReport:
        report = support.make_service().read(support.make_request())
        first = report.sections[0]
        polluted = replace(
            first,
            evidence=(
                replace(first.evidence[0], value={"出生时刻": "1988-08-08 08:08:08"}),
                EvidenceItem(
                    fact_id="x",
                    label="说明",
                    value="1999-01-01",
                    source="test",
                    confidence="exact",
                    convention=None,
                ),
                *first.evidence[1:],
            ),
        )
        return replace(report, sections=(polluted, *report.sections[1:]))

    def test_injected_datetime_is_scrubbed(self) -> None:
        report = self._report_with_injected_pii()
        dumped = support.serialize(report.redacted().to_dict())
        self.assertNotIn("1988-08-08", dumped)
        self.assertNotIn("1999-01-01", dumped)

    def test_injected_pii_inside_a_counter_is_scrubbed(self) -> None:
        """反证里塞进日期也必须被擦掉。

        这条用例是针对一个**很容易漏的字段**写的：`Verdict` 从两个字段
        （`verdict` / `because`）扩到三个（多了 `counter`）时，脱敏那一行
        `replace(entry, verdict=..., because=...)` 不会报错、也不会少擦别的东西
        —— 它只是静静地漏掉新字段。而反证恰恰是最容易出现具体年份的地方
        （「若换成 2027 年的大运…」），漏掉就是开了一个泄漏口。
        """
        report = support.make_service().read(support.make_request())
        first = report.sections[0]
        entry = first.verdicts[0]
        polluted = replace(
            first,
            verdicts=(
                replace(
                    entry,
                    verdict="断语里没有日期",
                    because="理由里也没有日期",
                    counter="若换成 2027-03-15 之后的大运，这条判断就不成立。",
                ),
                *first.verdicts[1:],
            ),
        )
        redacted = replace(report, sections=(polluted, *report.sections[1:])).redacted()
        blob = support.serialize(redacted.to_dict())
        self.assertNotIn("2027-03-15", blob, "反证里的日期没有被擦掉")
        self.assertIn("不成立", blob, "擦的是日期，不是整段反证")
        # Markdown 出口共用同一份脱敏，也必须干净。
        self.assertNotIn("2027-03-15", to_markdown(replace(report, sections=(polluted,)), redacted=True))

    def test_injected_pii_survives_in_the_raw_view(self) -> None:
        """对照组：原始模式本就该保留它。

        如果连原始模式都被擦掉了，说明脱敏写错了位置 ——
        那会掩盖真正的问题（数据本就不该包含它），让排查变得困难。
        """
        report = self._report_with_injected_pii()
        self.assertIn("1988-08-08", support.serialize(report.to_dict()))

    def test_injected_pii_is_scrubbed_in_markdown_too(self) -> None:
        """JSON 擦干净了、Markdown 没擦，是最典型的分叉缺陷。
        两种出口共用一份脱敏实现就是为了堵它。"""
        report = self._report_with_injected_pii()
        self.assertNotIn("1988-08-08", to_markdown(report, redacted=True))
        self.assertNotIn("1999-01-01", to_markdown(report, redacted=True))


class TestReferenceIntegrityAfterRedaction(unittest.TestCase):
    """脱敏不能破坏"引用锚点"。

    报告里每条断语都用 `basedOn` 指向依据 ID。若脱敏顺手改了 ID，
    报告就会出现"引用了一条不存在的依据"这种自相矛盾的呈现 ——
    比不脱敏还糟，因为它看起来像系统出了错。
    """

    def test_fact_ids_are_unchanged(self) -> None:
        report = support.make_service().read(support.make_request())
        copy = report.redacted()
        self.assertEqual(
            [e.fact_id for s in report.sections for e in s.evidence],
            [e.fact_id for s in copy.sections for e in s.evidence],
        )

    def test_verdict_references_still_resolve(self) -> None:
        """脱敏会擦正文里的日期，但 `basedOn` 的锚点必须原样保留 ——
        它不参与版面呈现，只用于核对，擦掉它等于让整条链路失去意义。"""
        report = support.make_service().read(support.make_request())
        copy = report.redacted()
        for section in copy.sections:
            known = {e.fact_id for e in section.evidence}
            for entry in section.verdicts:
                for ref in entry.based_on:
                    base = ref.split(".basis[")[0]
                    self.assertIn(base, known, f"{section.key} 的引用 {ref} 在脱敏后悬空")


if __name__ == "__main__":
    unittest.main()
