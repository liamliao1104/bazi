"""渲染层测试。

中文在等宽终端里占两格，用 `len()` 补空格必然错位。
这里既验证宽度计算本身，也验证整张四柱表格**逐行显示宽度一致** ——
对齐问题只有整表一起看才暴露得出来。
"""

from __future__ import annotations

import unittest

from bazi_paipan.application.service import create_default_service
from bazi_paipan.domain.models.chart import BaziChart
from bazi_paipan.interfaces.render import display_width, pad, render_markdown, render_text


def sample_chart() -> BaziChart:
    return create_default_service().cast_mapping({
        "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州",
    })


class TestDisplayWidth(unittest.TestCase):
    def test_ascii(self) -> None:
        self.assertEqual(display_width("abc"), 3)
        self.assertEqual(display_width(""), 0)

    def test_cjk_counts_double(self) -> None:
        self.assertEqual(display_width("八字"), 4)
        self.assertEqual(display_width("甲子"), 4)

    def test_mixed(self) -> None:
        self.assertEqual(display_width("甲子ab"), 6)

    def test_box_drawing_is_single(self) -> None:
        # 制表符属 ambiguous 宽度，按单格处理，才能与列宽对得上
        self.assertEqual(display_width("─"), 1)

    def test_digits_and_space(self) -> None:
        self.assertEqual(display_width("1 2"), 3)


class TestPad(unittest.TestCase):
    def test_center(self) -> None:
        self.assertEqual(display_width(pad("甲", 6)), 6)
        self.assertEqual(pad("甲", 5), " 甲  ")

    def test_left(self) -> None:
        self.assertEqual(pad("甲", 5, "<"), "甲   ")

    def test_right(self) -> None:
        self.assertEqual(pad("甲", 5, ">"), "   甲")

    def test_no_padding_when_wider(self) -> None:
        self.assertEqual(pad("甲乙丙", 4), "甲乙丙")
        self.assertEqual(display_width(pad("甲乙丙", 4)), 6)

    def test_non_string_input(self) -> None:
        self.assertEqual(pad(12, 5), " 12  ")


class TestRenderText(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.chart = sample_chart()
        cls.text = render_text(cls.chart)

    def test_contains_headline_fields(self) -> None:
        self.assertIn("八 字 排 盘", self.text)
        self.assertIn("庚午 辛巳 乙酉 癸未", self.text)
        self.assertIn("日主：乙（木）", self.text)
        self.assertIn("1990-05-20 14:30:00", self.text)

    def test_contains_luck_section(self) -> None:
        self.assertIn("起运：", self.text)
        self.assertIn("大运（虚岁）：", self.text)

    def test_contains_extras(self) -> None:
        self.assertIn("空亡：", self.text)
        self.assertIn("神煞（", self.text)

    def test_can_hide_extras(self) -> None:
        text = render_text(self.chart, show_extras=False)
        self.assertNotIn("空亡：", text)

    def test_table_rows_share_display_width(self) -> None:
        """四柱表格所有行（含分隔线）的显示宽度必须完全一致。"""
        lines = self.text.splitlines()
        separator = [line for line in lines if set(line) == {"─"}]
        self.assertTrue(separator, "未找到表格分隔线")
        width = display_width(separator[0])

        body = [line for line in lines if "岁 " in line or line.startswith("  主星")]
        self.assertTrue(body)

        # 逐行检查表格主体：从表头行开始，到分隔线结束的连续区间
        start = lines.index(separator[0])
        end = lines.index(separator[1]) if len(separator) > 1 else len(lines)
        for line in lines[start:end + 1]:
            self.assertEqual(
                display_width(line), width,
                msg=f"行宽不一致（期望 {width}，实际 {display_width(line)}）：{line!r}",
            )

    def test_pillar_headers_present(self) -> None:
        for label in ("年柱", "月柱", "日柱", "时柱"):
            self.assertIn(label, self.text)

    def test_row_labels_present(self) -> None:
        for label in ("主星", "天干", "地支", "藏干", "副星", "星运", "自坐", "纳音"):
            self.assertIn(label, self.text)

    def test_no_trailing_whitespace_outside_table(self) -> None:
        """表格以外不得有行尾空格。

        表格行刻意补齐到定宽（保证等宽终端下表格右边界整齐），
        因此这里排除表格区间后检查其余段落。
        """
        lines = self.text.splitlines()
        separators = [i for i, line in enumerate(lines) if set(line) == {"─"}]
        table_span = set(range(separators[0], separators[-1] + 1))
        for index, line in enumerate(lines):
            if index in table_span:
                continue
            self.assertEqual(line, line.rstrip(), msg=f"第 {index} 行: {line!r}")

    def test_table_rows_are_padded_to_full_width(self) -> None:
        """表格每行都补齐到定宽，末列也参与补齐。"""
        lines = self.text.splitlines()
        separators = [i for i, line in enumerate(lines) if set(line) == {"─"}]
        width = display_width(lines[separators[0]])
        for line in lines[separators[0]:separators[-1] + 1]:
            self.assertEqual(display_width(line), width, msg=repr(line))

    def test_prefers_stable_element_units(self) -> None:
        # 五行力量必须写明单位，避免与「个数」混淆
        self.assertIn("五行：", self.text)
        self.assertIn("%", self.text)


class TestRenderMarkdown(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.chart = sample_chart()
        cls.markdown = render_markdown(cls.chart)

    def test_heading(self) -> None:
        self.assertIn("## 八字排盘", self.markdown)

    def test_eight_characters_bold(self) -> None:
        self.assertIn("**八字：`庚午 辛巳 乙酉 癸未`**", self.markdown)

    def test_pillar_table(self) -> None:
        self.assertIn("| 项目 | 年柱 | 月柱 | 日柱 | 时柱 |", self.markdown)
        self.assertIn("| 天干 | 庚 | 辛 | 乙 | 癸 |", self.markdown)
        self.assertIn("| 地支 | 午 | 巳 | 酉 | 未 |", self.markdown)
        self.assertIn("| 纳音 | 路旁土 | 白蜡金 | 泉中水 | 杨柳木 |", self.markdown)

    def test_balanced_tables(self) -> None:
        """每张表格的行内竖线数量必须一致（Markdown 表格对列数敏感）。"""
        for block in self.markdown.split("\n\n"):
            rows = [line for line in block.splitlines() if line.startswith("|")]
            if len(rows) < 2:
                continue
            counts = {row.count("|") for row in rows}
            self.assertEqual(len(counts), 1, msg=f"表格列数不一致：{rows}")

    def test_luck_section(self) -> None:
        self.assertIn("### 大运", self.markdown)
        self.assertIn("### 流年", self.markdown)

    def test_shen_sha_section(self) -> None:
        self.assertIn("### 神煞", self.markdown)
        self.assertIn("| 神煞 | 类别 | 位置 |", self.markdown)

    def test_element_strength_section(self) -> None:
        self.assertIn("### 五行力量", self.markdown)
        self.assertIn("| 五行 | 木 | 火 | 土 | 金 | 水 |", self.markdown)


class TestRenderAcrossCharts(unittest.TestCase):
    """不同命盘（含大运顺逆、有无神煞）都必须渲染成功且对齐。"""

    CASES = (
        {"birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州"},
        {"birthTime": "2000-01-01 12:00", "gender": "男", "city": "北京"},
        {"birthTime": "2024-02-04 17:00", "gender": "男", "city": "北京"},
        {"birthTime": "1984-02-02 00:30", "gender": "女", "city": "乌鲁木齐"},
        {"birthTime": "1990-05-20 14:30", "gender": "男", "city": "上海"},
    )

    def test_text_renders_and_aligns(self) -> None:
        service = create_default_service()
        for case in self.CASES:
            with self.subTest(**case):
                chart = service.cast_mapping(case)
                text = render_text(chart)
                lines = text.splitlines()
                separator = [line for line in lines if set(line) == {"─"}]
                self.assertGreaterEqual(len(separator), 2)
                start = lines.index(separator[0])
                end = lines.index(separator[1])
                width = display_width(separator[0])
                for line in lines[start:end + 1]:
                    self.assertEqual(display_width(line), width, msg=repr(line))

    def test_markdown_renders(self) -> None:
        service = create_default_service()
        for case in self.CASES:
            with self.subTest(**case):
                markdown = render_markdown(service.cast_mapping(case))
                self.assertIn("## 八字排盘", markdown)
                self.assertIn("**八字：`", markdown)

    def test_no_dst_and_dst_cases_both_render(self) -> None:
        service = create_default_service()
        text = render_text(service.cast_mapping({
            "birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州"}))
        self.assertIn("夏令时修正：", text)
        text = render_text(service.cast_mapping({
            "birthTime": "2000-05-20 14:30", "gender": "女", "city": "杭州"}))
        self.assertNotIn("夏令时修正：", text)


if __name__ == "__main__":
    unittest.main()
