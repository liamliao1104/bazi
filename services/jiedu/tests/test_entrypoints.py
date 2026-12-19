"""进程入口：CLI 与 Skill 的端到端测试。

## 为什么这一类测试必须起子进程

CLI 与 Skill 的价值恰恰在于它们**是独立进程**：退出码、stdout/stderr 的分工、
"失败也输出合法 JSON"这些约定，全都是进程边界上的事。在进程内调用
`main()` 测不到它们 —— 那测的是函数返回值，不是命令行契约。

具体来说，三条只有起子进程才能验证的约定：

1. **stdout 干净**。`--format json` 的报告走 stdout，日志与进度走 stderr。
   两者混在一条流里，管道下游（`| jq`、Skill 运行时）拿到的就不是合法 JSON。
   而在进程内测试时，两个流是同一个对象，这个问题**永远不会被发现**。
2. **退出码**。0 成功、1 运行失败、2 用法错误 —— 脚本与 CI 靠它分支。
3. **报错不甩 traceback**。用户要知道的是"哪个文件读不到、为什么"，
   而不是我们在第几行调用了什么。

## 环境隔离

每个子进程都会先把 `BAZI_JIEDU_*` 全部清掉再注入测试用的取值。
不清的话，本机真实配了 `ZHIPU_API_KEY` 的人会看到一堆莫名其妙的失败
（"期望失败但成功了"），而失败信息完全指向错误的方向。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

import support
from bazi_jiedu.domain.constants import SUPPORTED_AUDIENCES
from bazi_jiedu.domain.sections import resolve_section_set
from bazi_jiedu.infrastructure.config import ENV_PREFIX

_SRC = str(support.ROOT / "src")
_CHART = str(support.FIXTURES / support.HANGZHOU)


def expected_sections(audience: str) -> tuple[str, ...]:
    """某一类读者应得的那套章节，**从常量反推而非写死**。

    写死 6 个章节名是最省事的写法，也是最坏的：加一节、改名、换默认集，
    用例都会红，而它本来要守的是"清单跟那一套一致"这件事本身。
    从同一份常量反推，它就只在真正错位时才红。
    """
    return resolve_section_set(audience)


def _run(
    argv: list[str],
    *,
    stdin: str = "",
    env: dict[str, str] | None = None,
    module: str = "bazi_jiedu",
) -> subprocess.CompletedProcess[str]:
    """跑一个入口进程。默认离线（`LLM=mock`），不联网、不要凭据。"""
    # 环境清理只有一份实现（`support.clean_env`）：它既清掉本机可能存在的
    # 凭据，也留下"别读 `.env`"这个哨兵。子进程的 cwd 是项目根，
    # 少了哨兵就会向上找到开发者本机那份 `.env` —— 一个顺手写的文件
    # 不该能改写断言。
    clean = support.clean_env(**{f"{ENV_PREFIX}LLM": "mock"})
    clean["PYTHONPATH"] = _SRC
    clean.update(env or {})

    return subprocess.run(  # noqa: S603 - 参数是写死的，不经过 shell
        [sys.executable, "-m", module, *argv],
        input=stdin,
        capture_output=True,
        text=True,
        env=clean,
        cwd=str(support.ROOT),
        timeout=120,
        check=False,
    )


def cli(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    return _run(argv, **kwargs)


def skill(argv: list[str] | None = None, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    return _run(argv or [], module="bazi_jiedu.interfaces.skill", **kwargs)


class _TempFiles:
    """临时目录工厂。挂到用例上自动清理 —— 不靠人记得删。"""

    def __init__(self, case: unittest.TestCase) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="bazi-jiedu-test-"))
        case.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def write(self, name: str, content: str) -> Path:
        path = self.dir / name
        path.write_text(content, encoding="utf-8")
        return path


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

class TestCliRead(unittest.TestCase):
    def test_markdown_report_goes_to_stdout(self) -> None:
        proc = cli(["read", "--chart", _CHART, "--quiet"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.startswith("# 八字解读报告"))
        self.assertIn("**收尾**", proc.stdout)
        self.assertIn("<summary>术语说明</summary>", proc.stdout)
        self.assertNotIn("### 依据", proc.stdout, "技术数据不该出现在版面上")
        self.assertEqual(proc.stderr, "", "`--quiet` 之下 stderr 不该有任何东西")

    def test_json_output_is_parseable_and_stdout_is_clean(self) -> None:
        """`--format json` 的 stdout 必须能直接喂给 `jq`。

        日志、进度提示一旦走错流，管道下游就会拿到"第一行是中文提示、
        后面才是 JSON"的混合体 —— 它是坏的，但肉眼看起来很像是好的。
        """
        proc = cli(["read", "--chart", _CHART, "--format", "json", "--sections", "overview"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)  # 不 strip、不切片，原样解析
        self.assertEqual(payload["sections"][0]["key"], "overview")
        self.assertIn("chartSummary", payload)
        self.assertEqual(payload["meta"]["strategy"], "sectioned")

    def test_progress_goes_to_stderr_not_stdout(self) -> None:
        """不加 `--quiet` 时进度提示出现在 stderr —— 这正是不加 `--quiet`
        也仍然能安全地用 `--format json` 的原因。"""
        proc = cli(["read", "--chart", _CHART, "--format", "json", "--sections", "overview"])
        json.loads(proc.stdout)
        self.assertIn("正在生成解读报告", proc.stderr)
        self.assertIn("状态：", proc.stderr)
        self.assertNotIn("状态：", proc.stdout)

    def test_redact_flag_produces_a_redacted_export(self) -> None:
        proc = cli(
            ["read", "--chart", _CHART, "--format", "json", "--sections", "overview", "--redact"]
        )
        self.assertTrue(json.loads(proc.stdout)["redacted"])

    def test_report_never_leaks_birth_time_or_place_even_without_redact(self) -> None:
        """**不变量**：报告正文里从不出现民用时刻与地点 —— 与是否脱敏无关。

        脱敏只擦结构化字段，擦不到散文。真正的防线在推导层：历法事实里
        根本没有原始时刻，模型也就无从复述。这条断言走的是真实进程与
        真实渲染路径，是这条不变量最外层的守卫。
        """
        proc = cli(["read", "--chart", _CHART, "--quiet"])  # 不脱敏
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for token in support.pii_tokens(support.load_chart()):
            with self.subTest(token=token):
                self.assertNotIn(token, proc.stdout)

    def test_text_format_strips_markup(self) -> None:
        proc = cli(["read", "--chart", _CHART, "--format", "text", "--sections", "overview", "--quiet"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("**", proc.stdout)
        self.assertNotIn("###", proc.stdout)
        self.assertIn("八字解读报告", proc.stdout)

    def test_sections_flag_limits_the_report(self) -> None:
        proc = cli(["read", "--chart", _CHART, "--sections", "overview", "--quiet"])
        self.assertIn("## 一、", proc.stdout)
        self.assertNotIn("## 二、", proc.stdout)

    def test_read_from_stdin(self) -> None:
        """`--chart -` 从标准输入读。管道里用的就是这条路径。"""
        proc = cli(
            ["read", "--chart", "-", "--sections", "overview", "--quiet"],
            stdin=json.dumps(support.load_chart(), ensure_ascii=False),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("# 八字解读报告", proc.stdout)

    def test_out_writes_to_a_file_instead_of_stdout(self) -> None:
        files = _TempFiles(self)
        target = files.dir / "报告.md"
        proc = cli(
            ["read", "--chart", _CHART, "--sections", "overview", "--out", str(target), "--quiet"]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertIn("# 八字解读报告", target.read_text(encoding="utf-8"))

    def test_html_format_writes_a_self_contained_page(self) -> None:
        """`--format html` 落盘的必须是一个能直接双击打开的单文件网页。

        这里的断言刻意落在进程边界上（真跑一次 CLI、真读文件）：
        HTML 里只要有任何一个外链，离线打开就是裸文本，
        而这件事只有把文件写出来才验得到。
        """
        files = _TempFiles(self)
        target = files.dir / "报告.html"
        proc = cli(
            [
                "read", "--chart", _CHART, "--sections", "overview",
                "--format", "html", "--out", str(target), "--quiet",
            ]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "", "写文件时不该再往 stdout 输出正文")
        html = target.read_text(encoding="utf-8")
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn('<meta charset="utf-8">', html)
        self.assertIn("八字解读报告", html)
        for marker in ("http://", "https://", "<script", "<link"):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, html.lower())

    def test_json_is_indented_because_the_audience_is_a_human(self) -> None:
        """CLI 的 JSON 用 `indent=2`，它的第一读者是坐在终端前的人。

        这不影响管道里用 `jq` —— jq 不在乎缩进。真正过不了的是
        "逐行读取"式的消费者（`head`、`while read`），而那类场景
        应当走 HTTP 接口或 Skill（两者都输出单行紧凑 JSON），
        不该指望 CLI 同时兼顾两种相反的排版偏好。
        """
        proc = cli(["read", "--chart", _CHART, "--format", "json", "--sections", "overview", "--quiet"])
        lines = proc.stdout.strip().splitlines()
        self.assertGreater(len(lines), 10)
        self.assertTrue(lines[0].startswith("{"))
        self.assertTrue(lines[1].startswith("  "))


class TestCliErrors(unittest.TestCase):
    def test_missing_file_is_a_friendly_error_without_a_traceback(self) -> None:
        """把 traceback 甩给用户是 CLI 的失职。

        用户要知道的是"哪个文件读不到、为什么"，而不是我们在第几行
        调用了什么。这条守卫此前从没被执行到 —— 因为主命令本身就是坏的
        （`args.time` 写错，一进来就 AttributeError），所以它一直没被发现。
        """
        proc = cli(["read", "--chart", "/no/such/chart.json"])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("无法读取排盘结果文件", proc.stderr)
        self.assertIn("/no/such/chart.json", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_malformed_json_is_reported_as_content_not_a_crash(self) -> None:
        files = _TempFiles(self)
        bad = files.write("bad.json", "{这不是 JSON")
        proc = cli(["read", "--chart", str(bad)])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("不是合法 JSON", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_json_array_is_rejected(self) -> None:
        """排盘结果必须是对象。数组是"看起来像 JSON"的最常见错法。"""
        files = _TempFiles(self)
        array = files.write("array.json", "[1, 2, 3]")
        proc = cli(["read", "--chart", str(array)])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("必须是 JSON 对象", proc.stderr)

    def test_no_chart_source_is_a_usage_error(self) -> None:
        proc = cli(["read"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--chart", proc.stderr)

    def test_birth_info_without_chart_api_explains_the_rule(self) -> None:
        """本项目**不自行排盘**。传了出生信息却没指定排盘服务时，
        要把这条规矩说出来，而不是含糊地报"参数错误"。"""
        proc = cli(["read", "--time", "1990-05-20 14:30", "--gender", "女", "--city", "杭州"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("不自行排盘", proc.stderr)

    def test_chart_and_chart_api_are_mutually_exclusive(self) -> None:
        proc = cli(["read", "--chart", _CHART, "--chart-api", "http://localhost:8000"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("只能选一个", proc.stderr)

    def test_missing_credentials_fail_the_generation_path(self) -> None:
        """生成路径缺凭据就失败 —— 不留"能启动但生成不了"的模糊状态。"""
        proc = cli(
            ["read", "--chart", _CHART],
            env={f"{ENV_PREFIX}LLM": "zhipu"},
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("CONFIGURATION_ERROR", proc.stderr)
        self.assertIn(f"{ENV_PREFIX}ZHIPU_API_KEY", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_version_and_help(self) -> None:
        self.assertEqual(cli(["--version"]).returncode, 0)
        self.assertEqual(cli(["--help"]).returncode, 0)


class TestCliDiagnostics(unittest.TestCase):
    """`meta` / `sections` 是**排障命令**，它们必须能在配好凭据之前跑起来。"""

    def test_meta_works_without_credentials(self) -> None:
        """接入方问"你这服务支持什么"是配凭据之前的事。

        让它先配 Key 才能问，等于逼人盲配 —— 而盲配最容易配错。
        """
        proc = cli(["meta"], env={f"{ENV_PREFIX}LLM": "zhipu"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(len(payload["sections"]), 6)
        self.assertIn("limits", payload)
        self.assertIn("compliance", payload)

    def test_sections_lists_the_current_set_with_its_dependencies(self) -> None:
        """stdout 只放数据行，表头与"还有另一套"的提示走 stderr。

        这个分工不是洁癖：`sections` 的输出是最容易被脚本 grep 的东西，
        往里混一行表头，它就不再是纯数据。而"当前是哪一套"又必须让
        读的人看见 —— ADR-19 之后不带这个信息，六行章节名等于没说
        你看的是两套里的哪一套。两边都要，就只能分流向。
        """
        proc = cli(["sections"], env={f"{ENV_PREFIX}LLM": "zhipu"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), len(expected_sections("beginner")))
        for line in lines:
            self.assertIn("依赖事实：", line)
        # 表头与其它套的指引必须出现在 stderr，而不是混进 stdout
        self.assertIn("章节集", proc.stderr)
        self.assertIn("其它章节集", proc.stderr)
        self.assertNotIn("章节集", proc.stdout)

    def test_sections_audience_switches_the_set(self) -> None:
        """CLI 必须能列出**任意一套**，否则它比 REST 还少一个能力。

        这条守的是 ADR-19 引入的缺口：`/v1/sections?audience=practitioner`
        一直能查，而 `sections` 子命令当时没有 `--audience`，于是
        命理师那套 6 节在命令行里**根本看不到** —— 与原文件开头
        「CLI 不做任何 REST 做不到的事」那句自述直接冲突。

        读者列表**遍历常量**而不是写死元组：写死的话，加了第三类读者
        这条用例不会红，覆盖却会悄悄少一块 —— 而它守的正是"CLI 与 REST
        看到的是同一批读者"。
        """
        seen: dict[str, list[str]] = {}
        for audience in SUPPORTED_AUDIENCES:
            with self.subTest(audience=audience):
                proc = cli(["sections", "--audience", audience])
                self.assertEqual(proc.returncode, 0, proc.stderr)
                keys = [
                    line.split()[0]
                    for line in proc.stdout.splitlines()
                    if line.strip()
                ]
                self.assertEqual(keys, list(expected_sections(audience)))
                seen[audience] = keys
        # 各套必须真的不一样 —— 否则前面那句断言在每套上都通过也毫无意义。
        # 用集合比较而不是拿两个具体集名对比：集名会变，而"两两不同"不会。
        self.assertEqual(
            len({tuple(keys) for keys in seen.values()}),
            len(seen),
            "不同读者类型必须给出不同的章节目录",
        )

    def test_sections_rejects_an_unknown_audience(self) -> None:
        """命令行拼错读者类型要报用法错误（退出码 2），不能静默换一套。

        `argparse` 的 `choices` 就是干这个的 —— 用常量喂它而不是手写
        列表，是为了将来加第三类读者时 HTTP 与 CLI 不会各说各话。
        """
        proc = cli(["sections", "--audience", "practioner"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("practioner", proc.stderr)


# --------------------------------------------------------------------------- #
# Skill
# --------------------------------------------------------------------------- #

class TestSkillEntry(unittest.TestCase):
    def test_read_outputs_both_structure_and_markdown(self) -> None:
        proc = skill(stdin=json.dumps({"chart": support.load_chart(), "sections": ["overview"]}))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["report"]["sections"][0]["key"], "overview")
        self.assertTrue(payload["markdown"].startswith("# 八字解读报告"))

    def test_output_is_redacted_by_default(self) -> None:
        """Skill 的输出很可能被贴进对话、日志或工单 ——
        出生时间与地点一旦进去就收不回来。所以默认脱敏，要看完整版得显式关掉。
        """
        proc = skill(stdin=json.dumps({"chart": support.load_chart(), "sections": ["overview"]}))
        self.assertTrue(json.loads(proc.stdout)["report"]["redacted"])

    def test_output_contains_no_pii_in_either_format(self) -> None:
        """整份 stdout（结构 + Markdown）都不含出生时刻与地点。

        这条比"脱敏字段被替换"强得多：它管的是**报告里根本没有那些东西**，
        与走哪条导出路径、有没有开脱敏都无关。
        """
        proc = skill(
            stdin=json.dumps({"chart": support.load_chart(), "sections": ["overview"]}),
            argv=["--no-redacted"],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for token in support.pii_tokens(support.load_chart()):
            with self.subTest(token=token):
                self.assertNotIn(token, proc.stdout)

    def test_no_redacted_flag_keeps_the_raw_structure(self) -> None:
        proc = skill(
            argv=["--no-redacted"],
            stdin=json.dumps({"chart": support.load_chart(), "sections": ["overview"]}),
        )
        self.assertNotIn("redacted", json.loads(proc.stdout)["report"])

    def test_format_selection(self) -> None:
        payload = {"chart": support.load_chart(), "sections": ["overview"]}
        cases = {
            "json": ("report", "markdown"),
            "markdown": ("markdown", "report"),
            "text": ("text", "report"),
            "html": ("html", "report"),
        }
        for fmt, (present, absent) in cases.items():
            with self.subTest(fmt=fmt):
                proc = skill(argv=["--format", fmt], stdin=json.dumps(payload))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                body = json.loads(proc.stdout)
                self.assertIn(present, body)
                self.assertNotIn(absent, body)

    def test_chart_file_spares_the_caller_from_inlining_the_chart(self) -> None:
        """命盘 JSON 有几十 KB，让调用方把它拼进输入字符串里既费事
        又容易转义出错，所以额外接受 `chartFile`。"""
        proc = skill(stdin=json.dumps({"chartFile": _CHART, "sections": ["overview"]}))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])

    def test_empty_stdin_is_a_structured_failure_not_a_crash(self) -> None:
        """失败也输出合法 JSON 且退出码非零。

        调用方既能用退出码判断成败，也能读 `error.code` 做分支处理，
        不必去解析 stderr 的散文。
        """
        proc = skill(stdin="")
        self.assertEqual(proc.returncode, 1)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "INVALID_REQUEST")
        self.assertNotIn("Traceback", proc.stderr)

    def test_malformed_stdin_and_non_object_stdin(self) -> None:
        for raw, needle in (("{坏", "不是合法 JSON"), ("[1,2]", "必须是 JSON 对象")):
            with self.subTest(raw=raw):
                proc = skill(stdin=raw)
                self.assertEqual(proc.returncode, 1)
                self.assertFalse(json.loads(proc.stdout)["ok"])
                self.assertIn(needle, json.loads(proc.stdout)["error"]["message"])

    def test_missing_chart_file_is_reported_by_path(self) -> None:
        proc = skill(stdin=json.dumps({"chartFile": "/no/such/chart.json"}))
        self.assertEqual(proc.returncode, 1)
        payload = json.loads(proc.stdout)
        self.assertIn("/no/such/chart.json", payload["error"]["message"])

    def test_unknown_section_is_a_structured_failure(self) -> None:
        proc = skill(stdin=json.dumps({"chart": support.load_chart(), "sections": ["学业"]}))
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["error"]["code"], "UNSUPPORTED_SECTION")

    def test_invalid_chart_is_a_structured_failure(self) -> None:
        proc = skill(stdin=json.dumps({"chart": {"八字": "不是合法结构"}}))
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["error"]["code"], "INVALID_CHART")

    def test_meta_mode_needs_no_credentials(self) -> None:
        """只有 read 需要凭据。

        让 `--mode meta` 也要求 Key，会让"先问能力、再配凭据"这个
        正常接入顺序走不通 —— 而 Skill 的典型调用方正是要先问能力的那个。
        """
        proc = skill(argv=["--mode", "meta"], env={f"{ENV_PREFIX}LLM": "zhipu"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["data"]["sections"]), 6)

    def test_sections_mode_needs_no_credentials(self) -> None:
        proc = skill(argv=["--mode", "sections"], env={f"{ENV_PREFIX}LLM": "zhipu"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])

    def test_read_mode_without_credentials_is_a_structured_failure(self) -> None:
        proc = skill(
            argv=["--mode", "read"],
            stdin=json.dumps({"chart": support.load_chart()}),
            env={f"{ENV_PREFIX}LLM": "zhipu"},
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["error"]["code"], "CONFIGURATION_ERROR")

    def test_pretty_flag_indents_the_output(self) -> None:
        """默认输出是单行紧凑 JSON（适合管道），`--pretty` 是给人看的。"""
        proc = skill(
            argv=["--pretty"],
            stdin=json.dumps({"chart": support.load_chart(), "sections": ["overview"]}),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertGreater(len(proc.stdout.splitlines()), 10)


class TestEntryPointsAgree(unittest.TestCase):
    """REST 的结果 == CLI 的结果 == Skill 的结果。

    这不是靠自觉遵守，而是因为三者调用同一个 `ReadingService`。
    但"共用一个服务"只是代码结构上的事实，测试要验证的是**行为**事实：
    同一份输入经由不同进程入口，得到的结论必须逐字一致。

    ## 比什么、不比什么

    报告头尾带着三样"每次都不一样"的东西：生成时间（分钟精度）、
    报告 ID、耗时。它们必须从比较里剔掉，否则测试会**偶发**失败 ——
    两次进程刚好跨过一分钟边界时就红一次。那种"偶尔红一下"的测试
    最终会被当成噪音无视掉，比没有还糟。
    所以这里只比正文段落：从第一个章节标题到免责声明之前。
    """

    @staticmethod
    def _body(markdown: str) -> str:
        start = markdown.index("## 一、")
        end = markdown.index("## 免责声明")
        return markdown[start:end].strip()

    @classmethod
    def setUpClass(cls) -> None:
        cls.markdown = cls._body(
            cli(["read", "--chart", _CHART, "--sections", "overview", "--quiet"]).stdout
        )

    def test_skill_markdown_matches_cli_markdown(self) -> None:
        """同一份输入、同样不脱敏，两条进程入口产出的正文必须一字不差。"""
        proc = skill(
            argv=["--no-redacted"],
            stdin=json.dumps({"chart": support.load_chart(), "sections": ["overview"]}),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self._body(json.loads(proc.stdout)["markdown"]), self.markdown)

    def test_cli_json_matches_skill_report_structure(self) -> None:
        """去掉每次生成都会变的字段后，两份结构必须一致。

        模型是假的、时钟是固定的、事实是确定性推导出来的 ——
        所以"结论一致"不是一个期望，而是一个可以逐字断言的事实。
        """
        from_cli = json.loads(
            cli(
                ["read", "--chart", _CHART, "--format", "json", "--sections", "overview", "--quiet"]
            ).stdout
        )
        proc = skill(stdin=json.dumps({"chart": support.load_chart(), "sections": ["overview"]}))
        from_skill = json.loads(proc.stdout)["report"]

        def conclusions(payload: dict[str, Any]) -> list[dict[str, Any]]:
            return [
                {
                    "key": section["key"],
                    "conclusion": section["conclusion"],
                    "evidence": section["evidence"],
                    "verdicts": section["verdicts"],
                }
                for section in payload["sections"]
            ]

        self.assertEqual(conclusions(from_cli), conclusions(from_skill))


if __name__ == "__main__":
    unittest.main()
