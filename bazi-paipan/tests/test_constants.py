"""知识底座（constants）自洽性测试。

这些表是整套排盘的唯一事实来源，一旦写错会静默污染所有下游结果，
因此这里既验证「与典籍一致的具体取值」，也验证「表与表之间的结构性约束」。
"""

from __future__ import annotations

import unittest

from bazi_paipan.domain.constants import (
    BRANCH_CLASH,
    BRANCH_ELEMENT,
    BRANCH_HIDDEN_STEMS,
    BRANCH_SIX_HARMONY,
    BRANCH_TRIPLE_HARMONY,
    EARTH,
    EARTHLY_BRANCHES,
    ELEMENT_CONTROLS,
    ELEMENT_GENERATES,
    ELEMENTS,
    FIRE,
    HEAVENLY_STEMS,
    HIDDEN_STEM_WEIGHTS,
    JIE_TERMS,
    METAL,
    NA_YIN,
    SOLAR_TERM_LONGITUDE,
    SOLAR_TERMS,
    STEM_CHANGSHENG_BRANCH,
    STEM_ELEMENT,
    STEM_IS_YANG,
    TWELVE_STAGES,
    WATER,
    WOOD,
    ganzhi_name,
)


class TestStemsAndBranches(unittest.TestCase):
    def test_lengths(self) -> None:
        self.assertEqual(len(HEAVENLY_STEMS), 10)
        self.assertEqual(len(EARTHLY_BRANCHES), 12)

    def test_stem_names(self) -> None:
        self.assertEqual(HEAVENLY_STEMS[0], "甲")
        self.assertEqual(HEAVENLY_STEMS[9], "癸")

    def test_branch_names(self) -> None:
        self.assertEqual(EARTHLY_BRANCHES[0], "子")
        self.assertEqual(EARTHLY_BRANCHES[5], "巳")
        self.assertEqual(EARTHLY_BRANCHES[11], "亥")

    def test_yang_stems(self) -> None:
        """甲丙戊庚壬为阳，乙丁己辛癸为阴。"""
        yang = {HEAVENLY_STEMS[i] for i, v in enumerate(STEM_IS_YANG) if v}
        self.assertEqual(yang, {"甲", "丙", "戊", "庚", "壬"})


class TestElements(unittest.TestCase):
    def test_element_names(self) -> None:
        self.assertEqual(ELEMENTS, ("木", "火", "土", "金", "水"))

    def test_generates_cycle(self) -> None:
        """木生火、火生土、土生金、金生水、水生木。"""
        expected = {WOOD: FIRE, FIRE: EARTH, EARTH: METAL, METAL: WATER, WATER: WOOD}
        self.assertEqual(dict(enumerate(ELEMENT_GENERATES)), expected)
        # 相生必须是五元单循环：走五次回到起点，且不提前闭合
        seen, cur = [], WOOD
        for _ in range(5):
            cur = ELEMENT_GENERATES[cur]
            seen.append(cur)
        self.assertEqual(cur, WOOD)
        self.assertEqual(len(set(seen)), 5)

    def test_controls_cycle(self) -> None:
        """木克土、火克金、土克水、金克木、水克火。

        这条表曾被写错（误写成相生序的偏移），导致十神全表偏移，
        因此单独锁定具体取值。
        """
        expected = {WOOD: EARTH, FIRE: METAL, EARTH: WATER, METAL: WOOD, WATER: FIRE}
        self.assertEqual(dict(enumerate(ELEMENT_CONTROLS)), expected)

    def test_controls_is_5cycle(self) -> None:
        cur = WOOD
        seen = []
        for _ in range(5):
            cur = ELEMENT_CONTROLS[cur]
            seen.append(cur)
        self.assertEqual(cur, WOOD)
        self.assertEqual(len(set(seen)), 5)

    def test_generates_and_controls_are_distinct(self) -> None:
        for element in range(5):
            self.assertNotEqual(ELEMENT_GENERATES[element], ELEMENT_CONTROLS[element])

    def test_stem_element(self) -> None:
        names = {HEAVENLY_STEMS[i]: ELEMENTS[STEM_ELEMENT[i]] for i in range(10)}
        self.assertEqual(
            names,
            {"甲": "木", "乙": "木", "丙": "火", "丁": "火", "戊": "土",
             "己": "土", "庚": "金", "辛": "金", "壬": "水", "癸": "水"},
        )

    def test_branch_element(self) -> None:
        names = {EARTHLY_BRANCHES[i]: ELEMENTS[BRANCH_ELEMENT[i]] for i in range(12)}
        self.assertEqual(
            names,
            {"子": "水", "丑": "土", "寅": "木", "卯": "木", "辰": "土", "巳": "火",
             "午": "火", "未": "土", "申": "金", "酉": "金", "戌": "土", "亥": "水"},
        )


class TestHiddenStems(unittest.TestCase):
    def test_every_branch_covered(self) -> None:
        self.assertEqual(len(BRANCH_HIDDEN_STEMS), 12)
        self.assertEqual(len(HIDDEN_STEM_WEIGHTS), 12)

    def test_principal_stem_element_matches_branch(self) -> None:
        """本气（第一项）的五行必须与该地支的五行一致。"""
        for branch in range(12):
            principal = BRANCH_HIDDEN_STEMS[branch][0]
            self.assertEqual(
                STEM_ELEMENT[principal],
                BRANCH_ELEMENT[branch],
                msg=f"{EARTHLY_BRANCHES[branch]} 的本气五行与地支五行不一致",
            )

    def test_weights_sum_to_100(self) -> None:
        for branch, weights in enumerate(HIDDEN_STEM_WEIGHTS):
            self.assertEqual(sum(weights), 100, msg=f"{EARTHLY_BRANCHES[branch]} 权重不合 100")

    def test_weights_match_count(self) -> None:
        for branch in range(12):
            self.assertEqual(
                len(HIDDEN_STEM_WEIGHTS[branch]), len(BRANCH_HIDDEN_STEMS[branch])
            )

    def test_known_values(self) -> None:
        def hidden(branch: str) -> str:
            idx = EARTHLY_BRANCHES.index(branch)
            return "".join(HEAVENLY_STEMS[s] for s in BRANCH_HIDDEN_STEMS[idx])

        self.assertEqual(hidden("子"), "癸")
        self.assertEqual(hidden("丑"), "己癸辛")
        self.assertEqual(hidden("寅"), "甲丙戊")
        self.assertEqual(hidden("巳"), "丙庚戊")
        self.assertEqual(hidden("午"), "丁己")
        self.assertEqual(hidden("酉"), "辛")


class TestTwelveStages(unittest.TestCase):
    def test_length(self) -> None:
        self.assertEqual(len(TWELVE_STAGES), 12)
        self.assertEqual(TWELVE_STAGES[0], "长生")
        self.assertEqual(TWELVE_STAGES[4], "帝旺")
        self.assertEqual(TWELVE_STAGES[9], "绝")

    def test_changsheng_branch(self) -> None:
        """各天干长生所在地支：甲亥、乙午、丙戊寅、丁己酉、庚巳、辛子、壬申、癸卯。"""
        actual = {
            HEAVENLY_STEMS[i]: EARTHLY_BRANCHES[STEM_CHANGSHENG_BRANCH[i]]
            for i in range(10)
        }
        self.assertEqual(
            actual,
            {"甲": "亥", "乙": "午", "丙": "寅", "丁": "酉", "戊": "寅",
             "己": "酉", "庚": "巳", "辛": "子", "壬": "申", "癸": "卯"},
        )

    def test_yang_stem_runs_forward_yin_backward(self) -> None:
        """阳干长生后顺行，阴干长生后逆行，这是十二长生的基本规则。"""
        from bazi_paipan.domain.models.gan_zhi import twelve_stage_index

        # 甲（阳）在亥长生，顺行一位到子应为沐浴
        self.assertEqual(twelve_stage_index(0, 11), 0)   # 甲 @ 亥 = 长生
        self.assertEqual(twelve_stage_index(0, 0), 1)    # 甲 @ 子 = 沐浴
        # 乙（阴）在午长生，逆行一位到巳应为沐浴
        self.assertEqual(twelve_stage_index(1, 6), 0)    # 乙 @ 午 = 长生
        self.assertEqual(twelve_stage_index(1, 5), 1)    # 乙 @ 巳 = 沐浴


class TestNaYin(unittest.TestCase):
    def test_length(self) -> None:
        self.assertEqual(len(NA_YIN), 30)

    def test_known_pairs(self) -> None:
        """六十甲子纳音每两个一组，锁定若干典籍取值。"""
        cases = {
            0: "海中金",    # 甲子
            1: "海中金",    # 乙丑
            2: "炉中火",    # 丙寅
            4: "大林木",    # 戊辰
            6: "路旁土",    # 庚午
            10: "山头火",   # 甲戌
            12: "涧下水",   # 丙子
            20: "泉中水",   # 甲申
            28: "长流水",   # 壬辰
            58: "大海水",   # 壬戌
        }
        for index, expected in cases.items():
            self.assertEqual(NA_YIN[index // 2], expected, msg=ganzhi_name(index))

    def test_adjacent_pairs_share_nayin(self) -> None:
        """同组两个甲子纳音相同（甲子/乙丑 同，丙寅/丁卯 同，……）。"""
        for group in range(30):
            first, second = group * 2, group * 2 + 1
            self.assertEqual(NA_YIN[first // 2], NA_YIN[second // 2])

    def test_all_covered(self) -> None:
        self.assertEqual(len({NA_YIN[i // 2] for i in range(60)}), 30)


class TestSolarTerms(unittest.TestCase):
    def test_24_terms(self) -> None:
        self.assertEqual(len(SOLAR_TERMS), 24)
        self.assertEqual(len(SOLAR_TERM_LONGITUDE), 24)

    def test_terms_match_longitude_keys(self) -> None:
        self.assertEqual(set(SOLAR_TERMS), set(SOLAR_TERM_LONGITUDE))

    def test_longitudes_are_multiples_of_15(self) -> None:
        for name, lon in SOLAR_TERM_LONGITUDE.items():
            self.assertEqual(lon % 15, 0, msg=name)
        self.assertEqual(sorted(SOLAR_TERM_LONGITUDE.values()), [i * 15.0 for i in range(24)])

    def test_anchor_values(self) -> None:
        self.assertEqual(SOLAR_TERM_LONGITUDE["春分"], 0.0)
        self.assertEqual(SOLAR_TERM_LONGITUDE["夏至"], 90.0)
        self.assertEqual(SOLAR_TERM_LONGITUDE["秋分"], 180.0)
        self.assertEqual(SOLAR_TERM_LONGITUDE["冬至"], 270.0)
        self.assertEqual(SOLAR_TERM_LONGITUDE["立春"], 315.0)

    def test_jie_terms_cover_twelve_branches(self) -> None:
        """十二「节」分别对应寅..丑十二个月支，且不重复不遗漏。"""
        self.assertEqual(len(JIE_TERMS), 12)
        branches = {branch for _, _, branch in JIE_TERMS}
        self.assertEqual(branches, set(range(12)))
        names = {name for name, _, _ in JIE_TERMS}
        self.assertEqual(len(names), 12)
        for name, lon, _ in JIE_TERMS:
            self.assertEqual(SOLAR_TERM_LONGITUDE[name], lon)

    def test_first_jie_is_lichun_for_yin_month(self) -> None:
        self.assertEqual(JIE_TERMS[0], ("立春", 315.0, 2))


class TestBranchRelations(unittest.TestCase):
    def test_six_harmony(self) -> None:
        pairs = {EARTHLY_BRANCHES[i]: EARTHLY_BRANCHES[BRANCH_SIX_HARMONY[i]] for i in range(12)}
        self.assertEqual(pairs["子"], "丑")
        self.assertEqual(pairs["寅"], "亥")
        self.assertEqual(pairs["卯"], "戌")
        self.assertEqual(pairs["辰"], "酉")
        self.assertEqual(pairs["巳"], "申")
        self.assertEqual(pairs["午"], "未")
        # 互为六合
        for i in range(12):
            self.assertEqual(BRANCH_SIX_HARMONY[BRANCH_SIX_HARMONY[i]], i)

    def test_six_clash(self) -> None:
        pairs = {EARTHLY_BRANCHES[i]: EARTHLY_BRANCHES[BRANCH_CLASH[i]] for i in range(12)}
        self.assertEqual(pairs["子"], "午")
        self.assertEqual(pairs["丑"], "未")
        self.assertEqual(pairs["寅"], "申")
        self.assertEqual(pairs["卯"], "酉")
        self.assertEqual(pairs["辰"], "戌")
        self.assertEqual(pairs["巳"], "亥")

    def test_triple_harmony(self) -> None:
        combined = {EARTHLY_BRANCHES[k]: tuple(EARTHLY_BRANCHES[b] for b in v)
                    for k, v in BRANCH_TRIPLE_HARMONY.items()}
        self.assertEqual(combined[EARTHLY_BRANCHES[8]], ("申", "子", "辰"))
        self.assertEqual(combined[EARTHLY_BRANCHES[2]], ("寅", "午", "戌"))
        self.assertEqual(combined[EARTHLY_BRANCHES[5]], ("巳", "酉", "丑"))
        self.assertEqual(combined[EARTHLY_BRANCHES[11]], ("亥", "卯", "未"))


class TestHelpers(unittest.TestCase):
    def test_ganzhi_name_wraps(self) -> None:
        self.assertEqual(ganzhi_name(0), "甲子")
        self.assertEqual(ganzhi_name(59), "癸亥")
        self.assertEqual(ganzhi_name(60), "甲子")
        self.assertEqual(ganzhi_name(40), "甲辰")
        self.assertEqual(ganzhi_name(21), "乙酉")

    def test_ganzhi_name_covers_all_60(self) -> None:
        self.assertEqual(len({ganzhi_name(i) for i in range(60)}), 60)


if __name__ == "__main__":
    unittest.main()
