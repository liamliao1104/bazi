"""干支值对象。

`GanZhi` 是排盘系统的原子单位，同时携带天干与地支两个维度的序号信息，
并可直接派生出五行、阴阳、十神、长生等属性。
"""

from __future__ import annotations

from dataclasses import dataclass

from ..constants import (
    BRANCH_ELEMENT,
    BRANCH_HIDDEN_STEMS,
    BRANCH_IS_YANG,
    EARTHLY_BRANCHES,
    ELEMENT_CONTROLS,
    ELEMENT_GENERATES,
    ELEMENTS,
    HEAVENLY_STEMS,
    NA_YIN,
    STEM_CHANGSHENG_BRANCH,
    STEM_ELEMENT,
    STEM_IS_YANG,
    TEN_GODS,
    TWELVE_STAGES,
)


def _sexagenary_index(stem: int, branch: int) -> int | None:
    """由天干地支序号反推六十甲子序号；非法组合（干支不配）返回 None。"""
    for i in range(60):
        if i % 10 == stem and i % 12 == branch:
            return i
    return None


@dataclass(frozen=True, slots=True)
class GanZhi:
    """一组干支，例如「甲子」。

    约定：天干序号 0..9 对应甲乙丙丁戊己庚辛壬癸；
          地支序号 0..11 对应子丑寅卯辰巳午未申酉戌亥。
    """

    stem: int
    branch: int

    def __post_init__(self) -> None:
        if not 0 <= self.stem < 10:
            raise ValueError(f"天干序号越界: {self.stem}")
        if not 0 <= self.branch < 12:
            raise ValueError(f"地支序号越界: {self.branch}")

    # ---------------------------------------------------------------- 构造 --
    @classmethod
    def from_index(cls, index: int) -> GanZhi:
        """由六十甲子序号构造。"""
        index %= 60
        return cls(index % 10, index % 12)

    @classmethod
    def from_names(cls, stem: str, branch: str) -> GanZhi:
        """由名称构造，例如 from_names('甲', '子')。"""
        return cls(HEAVENLY_STEMS.index(stem), EARTHLY_BRANCHES.index(branch))

    @classmethod
    def from_text(cls, text: str) -> GanZhi:
        """由两字文本构造，例如 '甲子'。"""
        if len(text) != 2:
            raise ValueError(f"干支文本长度必须为 2: {text!r}")
        return cls.from_names(text[0], text[1])

    # ---------------------------------------------------------------- 属性 --
    @property
    def stem_name(self) -> str:
        return HEAVENLY_STEMS[self.stem]

    @property
    def branch_name(self) -> str:
        return EARTHLY_BRANCHES[self.branch]

    @property
    def name(self) -> str:
        """干支全称，例如 '甲子'。"""
        return self.stem_name + self.branch_name

    @property
    def sexagenary_index(self) -> int | None:
        """六十甲子序号；干支不配时为 None。"""
        return _sexagenary_index(self.stem, self.branch)

    @property
    def stem_element(self) -> int:
        return STEM_ELEMENT[self.stem]

    @property
    def stem_element_name(self) -> str:
        return ELEMENTS[self.stem_element]

    @property
    def branch_element(self) -> int:
        return BRANCH_ELEMENT[self.branch]

    @property
    def branch_element_name(self) -> str:
        return ELEMENTS[self.branch_element]

    @property
    def stem_is_yang(self) -> bool:
        return STEM_IS_YANG[self.stem]

    @property
    def branch_is_yang(self) -> bool:
        return BRANCH_IS_YANG[self.branch]

    @property
    def hidden_stems(self) -> tuple[GanZhi, ...]:
        """地支藏干（人元），返回天干本级、地支不变的干支对。"""
        return tuple(GanZhi(s, self.branch) for s in BRANCH_HIDDEN_STEMS[self.branch])

    @property
    def na_yin(self) -> str | None:
        """纳音五行名称。"""
        idx = self.sexagenary_index
        return None if idx is None else NA_YIN[idx // 2]

    # ------------------------------------------------------------ 十神运算 --
    def ten_god_against(self, day_master: GanZhi) -> str:
        """以待用天干（day_master）为参照，求本位天干的十神。"""
        return TEN_GODS[ten_god_index(day_master.stem, self.stem)]

    # ------------------------------------------------------ 十二长生（星运）--
    def twelve_stage_of(self, stem: int) -> str:
        """指定天干在本支所处的十二长生状态。"""
        return TWELVE_STAGES[twelve_stage_index(stem, self.branch)]

    def __str__(self) -> str:  # pragma: no cover - 便捷输出
        return self.name


def ten_god_index(day_master_stem: int, target_stem: int) -> int:
    """推算十神序号。

    原理：五行关系 + 阴阳同异组合出全部十神。
    - 同我（比劫）：同阴阳 -> 比肩，异阴阳 -> 劫财
    - 我生（食伤）：同阴阳 -> 食神，异阴阳 -> 伤官
    - 我克（财）：  同阴阳 -> 偏财，异阴阳 -> 正财
    - 克我（官杀）：同阴阳 -> 七杀，异阴阳 -> 正官
    - 生我（印）：  同阴阳 -> 偏印，异阴阳 -> 正印
    """
    me = STEM_ELEMENT[day_master_stem]
    other = STEM_ELEMENT[target_stem]
    same_polarity = STEM_IS_YANG[day_master_stem] == STEM_IS_YANG[target_stem]

    if me == other:
        return 0 if same_polarity else 1
    if ELEMENT_GENERATES[me] == other:
        return 2 if same_polarity else 3
    if ELEMENT_CONTROLS[me] == other:
        return 4 if same_polarity else 5
    if ELEMENT_CONTROLS[other] == me:
        return 6 if same_polarity else 7
    return 8 if same_polarity else 9


def twelve_stage_index(stem: int, branch: int) -> int:
    """推算十二长生序号。

    阳干自长生位顺行，阴干自长生位逆行。
    """
    start = STEM_CHANGSHENG_BRANCH[stem]
    if STEM_IS_YANG[stem]:
        return (branch - start) % 12
    return (start - branch) % 12
