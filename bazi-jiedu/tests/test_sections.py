"""章节插件体系：注册、选择顺序、依赖分层、事实引用完整性。

`fact_ids` 的完整性检查是这里最有价值的一条 —— 章节与推断规则分处两个模块，
章节里写错一个事实 ID（比如把 `patterns.pattern` 写成 `pattern.structure`）
不会报错，只会让那一段依据凭空消失。这种"静默少一条"的故障最难发现，
所以用测试把它变成"启动即红"。
"""

from __future__ import annotations

import copy
import unittest
from typing import Any, ClassVar

import support
from bazi_jiedu.domain.constants import SECTION_SETS
from bazi_jiedu.domain.errors import UnsupportedSectionError
from bazi_jiedu.domain.inference import default_registry
from bazi_jiedu.domain.models.chart_view import chart_view_from_dict
from bazi_jiedu.domain.sections import (
    BaseSection,
    SectionContext,
    SectionRegistry,
    compute_layers,
)
from bazi_jiedu.domain.sections import (
    default_registry as default_sections,
)
from refdata import EXPECTATIONS

# 注册表装的是**全部章节集的并集**（ADR-19 / ADR-20），不是一个集。
# 顺序按 (order, key)：analytical 占 10—60，life 占 110—160，fun 占 210—240，
# 三套各自内部有序、整体不交错 —— 跨集取用时先生成分析手法那套，
# 顺序可预期。
_EXPECTED_ORDER = (
    ("overview", 10),
    ("elements", 20),
    ("ten_gods", 30),
    ("yong_shen", 40),
    ("relatives", 50),
    ("luck_overview", 60),
    ("life_blueprint", 110),
    ("life_character", 120),
    ("life_energy", 130),
    ("life_career", 140),
    ("life_relations", 150),
    ("life_stages", 160),
    ("fun_persona", 210),
    ("fun_study_career", 220),
    ("fun_love_family", 230),
    ("fun_trend", 240),
)

_EXPECTED_KEYS = tuple(key for key, _ in _EXPECTED_ORDER)


def _bundle(name: str) -> Any:
    return default_registry().run(chart_view_from_dict(support.load_chart(name)), now=support.FIXED_NOW)


def _ctx(name: str = support.HANGZHOU) -> SectionContext:
    view = chart_view_from_dict(support.load_chart(name))
    return SectionContext(
        chart=view,
        bundle=_bundle(name),
        audience="beginner",
        length="standard",
        section_set="life",
    )


class TestRegistry(unittest.TestCase):
    def test_every_section_set_key_is_registered(self) -> None:
        """两套章节集里的每一个 key 都必须真的注册了（正方向）。

        这条不变式以前写作「注册表 == DEFAULT_SECTIONS」，因为那时只有一套。
        ADR-19 之后注册表是并集，真正会出错的是**章节集引用了不存在的 key**：
        它在生成时报 `UnsupportedSectionError`，看起来却像调用方传错了参数 ——
        配置错位伪装成用户错误。

        `domain/sections/__init__.py` 在导入时也做同一件事（让进程起不来），
        这里再测一遍是为了让它在 CI 里有名字、失败时能一眼看出是哪一套。
        """
        known = set(default_sections().keys())
        for set_key, keys in SECTION_SETS.items():
            with self.subTest(set=set_key):
                missing = [key for key in keys if key not in known]
                self.assertEqual(missing, [], f"章节集 {set_key} 引用了未注册的章节")

    def test_every_registered_section_belongs_to_a_set(self) -> None:
        """每个注册的章节都必须至少属于某一套（**反方向**）。

        反方向的错比正方向更隐蔽：写了一个新章节、注册进 `default_registry()`、
        却忘了加进任何 `SECTION_SETS` —— 这一节于是**永远不会被默认生成**，
        而且没有任何报错。`/v1/sections` 照常返回一套 6 节，看起来一切正常；
        只有显式传 `sections: ["新章节 key"]` 才拿得到，而没人知道要这么传。

        正方向的错至少会在生成时炸；反方向是静默失效。
        运行时断言（`_assert_section_sets_are_registered`）已双向覆盖，
        这条用例的作用是在 CI 里给出**看得懂的名字**与是哪几个 key。
        """
        registry_keys = set(default_sections().keys())
        covered: set[str] = set()
        for keys in SECTION_SETS.values():
            covered.update(keys)
        orphaned = sorted(registry_keys - covered)
        self.assertEqual(
            orphaned,
            [],
            "下列章节已注册但不属于任何章节集，永远不会被默认生成："
            f"{'、'.join(orphaned)}。请加进 SECTION_SETS 的某一套。",
        )

    def test_section_sets_are_disjoint_and_complete(self) -> None:
        """两套章节集不重叠，且并起来就是全部注册章节。

        重叠意味着同一节会以两种讲法出现在一份报告里；
        覆盖不全意味着有章节永远选不到 —— 后者与
        `test_every_registered_section_belongs_to_a_set` 是同一件事，
        但这里从"两两不重叠"的角度再确认一次，并覆盖 `analytical` / `life`
        这两个**具体**的集名确实存在（上一条用例是通用的，不关心集名）。

        刻意不写成 `analytical | life == registry`：那样写会把集名焊死在这里，
        将来加第三套时这条用例会以一种看不懂的方式失败。
        """
        registry = default_sections()
        sets = {key: set(keys) for key, keys in SECTION_SETS.items()}
        self.assertIn("analytical", sets)
        self.assertIn("life", sets)

        for left in sorted(sets):
            for right in sorted(sets):
                if left >= right:
                    continue
                with self.subTest(pair=f"{left}/{right}"):
                    self.assertEqual(
                        sets[left] & sets[right], set(), "两套章节集不应有重叠"
                    )

        union: set[str] = set()
        for keys in sets.values():
            union |= keys
        self.assertEqual(union, set(registry.keys()))

    def test_order_is_fixed(self) -> None:
        self.assertEqual(
            tuple((s.key, s.order) for s in default_sections().ordered()), _EXPECTED_ORDER
        )

    def test_select_is_insensitive_to_input_order(self) -> None:
        """章节顺序由服务端决定。

        章节之间存在叙述依赖（用神依赖五行与十神），
        让调用方打乱顺序会产出前后矛盾的报告。
        """
        registry = default_sections()
        self.assertEqual(
            [s.key for s in registry.select(["yong_shen", "overview"])],
            ["overview", "yong_shen"],
        )

    def test_select_none_returns_every_registered_section(self) -> None:
        """`select(None)` 返回**并集**，不是某一套。

        ADR-19 之后这个语义变危险了：以前"全部"就是 6 节，现在是 12 节。
        服务层因此必须传 `request.section_keys`（已按读者类型解析成一集），
        传 `request.sections`（可能为 None）会让默认请求静默翻倍。
        这里把这个语义钉住，免得哪天有人"顺手"改成返回默认集 ——
        那会让显式请求全部维度的场景悄悄少掉一半。
        """
        registry = default_sections()
        self.assertEqual([s.key for s in registry.select(None)], list(_EXPECTED_KEYS))
        # 空列表同样落到"全部"：调用方传了空的 sections 时，
        # 报错不如按默认意图处理 —— 但意图是"全都要"，不是"只要某一套"。
        self.assertEqual([s.key for s in registry.select([])], list(_EXPECTED_KEYS))

    def test_unknown_section_lists_known_keys(self) -> None:
        """报错要带上合法取值。对接方第一次调错就能自己改对，不用来问。"""
        registry = default_sections()
        with self.assertRaises(UnsupportedSectionError) as ctx:
            registry.get("事业")
        self.assertEqual(ctx.exception.detail.get("known"), list(registry.keys()))

    def test_duplicate_key_rejected(self) -> None:
        class _Dup(BaseSection):
            key: ClassVar[str] = "overview"

        with self.assertRaises(UnsupportedSectionError):
            default_sections().register(_Dup())

    def test_keyless_section_rejected(self) -> None:
        class _NoKey(BaseSection):
            key: ClassVar[str] = ""

        with self.assertRaises(UnsupportedSectionError):
            default_sections().register(_NoKey())

    def test_describe_shape(self) -> None:
        """`describe()` 是 `GET /v1/sections` 的数据源，字段名就是对外契约。"""
        described = default_sections().ordered()[0].describe()
        for key in ("key", "title", "order", "goal", "factDeps", "requiredFacts", "priorSections"):
            self.assertIn(key, described)


class TestLayers(unittest.TestCase):
    def test_each_section_set_layers_match_expectation(self) -> None:
        """每套章节集的分层结果都必须是预期的那个样子。

        层数比"节数"重要得多：分段策略是"同层并发、层间串行"，
        所以把并发度调到 16 也不会更快 —— 瓶颈在层数。

        这里**按集测而不是按全集测**：一份报告只会用一套章节集，
        全集分层是个没有实际对应物的中间状态。按集测还有个好处 ——
        新增章节时如果它被塞进了错误的层级（比如给 life_career 少写一条
        `prior_sections`），本用例会直接指出来是哪一套的哪一层变了。

        注意这个预期表**只列集名**，不再假设"每套都是 6 节 3 层"：
        趣味集是 4 节 2 层，而它 2 层是刻意的设计（`fun_trend` 挂在 L0，
        见 `fun_trend.py` 的模块说明）—— 层数直接决定耗时，
        3 层会比 2 层多 50%。把"层数"钉在预期表里，才能守住这个取舍。
        """
        expected = {
            "analytical": [
                ("overview", "elements", "ten_gods"),
                ("yong_shen", "relatives"),
                ("luck_overview",),
            ],
            "life": [
                ("life_blueprint",),
                ("life_character", "life_energy"),
                ("life_career", "life_relations", "life_stages"),
            ],
            "fun": [
                ("fun_persona", "fun_trend"),
                ("fun_study_career", "fun_love_family"),
            ],
        }
        registry = default_sections()
        for set_key, keys in SECTION_SETS.items():
            with self.subTest(set=set_key):
                layers = compute_layers(registry.select(keys))
                self.assertEqual(
                    [tuple(s.key for s in layer) for layer in layers],
                    expected[set_key],
                )

    def test_every_section_sits_after_all_its_priors(self) -> None:
        """最长路径分层的意义：任意章节的层号必须**严格大于**它的全部前序。

        用一遍扫描代替最长路径，链式依赖（A→B→C）下会把 C 错误地
        与 A 分到同层，于是 C 读不到 B 的结论 —— 而且不报错。
        """
        layers = compute_layers(default_sections().ordered())
        level_of = {s.key: i for i, layer in enumerate(layers) for s in layer}
        for section in default_sections().ordered():
            for prior in section.prior_sections:
                if prior in level_of:
                    self.assertLess(level_of[prior], level_of[section.key], f"{section.key} ← {prior}")

    def test_chain_dependency_uses_longest_path(self) -> None:
        """造一条 A→B→C 的链，C 必须在第 2 层而不是第 0 层。"""

        class _Node(BaseSection):
            def __init__(self, key: str, order: int, priors: tuple[str, ...]) -> None:
                self.key = key
                self.order = order
                self.prior_sections = priors

        layers = compute_layers([_Node("a", 1, ()), _Node("b", 2, ("a",)), _Node("c", 3, ("b",))])
        self.assertEqual([tuple(s.key for s in layer) for layer in layers], [("a",), ("b",), ("c",)])

    def test_cycle_does_not_hang(self) -> None:
        """环不该让分层函数无限递归 —— 它必须能返回，哪怕是退化的结果。"""

        class _Node(BaseSection):
            def __init__(self, key: str, priors: tuple[str, ...]) -> None:
                self.key = key
                self.order = 0
                self.prior_sections = priors

        layers = compute_layers([_Node("a", ("b",)), _Node("b", ("a",))])
        self.assertEqual(sum(len(layer) for layer in layers), 2)

    def test_empty_input(self) -> None:
        self.assertEqual(compute_layers([]), ())


class TestSectionFactReferences(unittest.TestCase):
    def test_every_fact_id_resolves_on_all_charts(self) -> None:
        """章节引用的每个事实都必须在真实命盘上真的产出。

        写错一个 ID 不会报错，只会让那一段依据从报告里消失。
        这个测试把"静默少一条"变成"立刻红"。
        """
        registry = default_sections()
        for chart_name in support.ALL_CHARTS:
            bundle = _bundle(chart_name)
            for section in registry.ordered():
                with self.subTest(chart=chart_name, section=section.key):
                    missing = [fid for fid in section.fact_ids if bundle.get(fid) is None]
                    self.assertEqual(missing, [], f"{section.key} 引用了不存在的事实")

    def test_required_facts_are_a_subset_of_fact_ids(self) -> None:
        for section in default_sections().ordered():
            with self.subTest(section=section.key):
                self.assertTrue(set(section.required_facts) <= set(section.fact_ids))

    def test_prior_sections_exist(self) -> None:
        registry = default_sections()
        for section in registry.ordered():
            for prior in section.prior_sections:
                with self.subTest(section=section.key, prior=prior):
                    self.assertTrue(registry.has(prior))

    def test_prior_sections_are_earlier_in_order(self) -> None:
        """叙述依赖不能反向：后讲的章节不能依赖后讲的章节。"""
        order = {s.key: s.order for s in default_sections().ordered()}
        for section in default_sections().ordered():
            for prior in section.prior_sections:
                self.assertLess(order[prior], order[section.key])

    def test_every_section_has_a_minimum_fact_set(self) -> None:
        for section in default_sections().ordered():
            with self.subTest(section=section.key):
                self.assertGreaterEqual(len(section.fact_ids), 3)
                self.assertTrue(section.goal)
                self.assertTrue(section.constraints)


class TestAvailableIds(unittest.TestCase):
    """允许引用的 ID 清单是防幻觉的主要手段 —— 清单必须完整且不含空值。"""

    def test_ids_include_facts_and_bases(self) -> None:
        ctx = _ctx()
        section = default_sections().get("elements")
        ids = ctx.available_ids(section.fact_ids)
        self.assertIn("strength.dayMaster", ids)
        self.assertIn("strength.dayMaster.basis[0]", ids)
        self.assertEqual(len(ids), len(set(ids)))

    def test_ids_are_stable_across_calls(self) -> None:
        section = default_sections().get("elements")
        self.assertEqual(_ctx().available_ids(section.fact_ids), _ctx().available_ids(section.fact_ids))


class TestOverviewExtraContext(unittest.TestCase):
    """总览节的补充说明会随真太阳时的实际情况变化 —— 各分支都要走到。

    这一节的教学目标是"让读者明白为什么报出的钟表时间和排盘依据不一样"。
    如果修正其实没跨过时辰，却按"跨了"的语气去讲，就成了编造。
    """

    def _ctx_with_clock(self, clock: str) -> SectionContext:
        raw = copy.deepcopy(support.load_chart())
        raw["calendar"]["clockTime"] = clock
        view = chart_view_from_dict(raw)
        bundle = default_registry().run(view, now=support.FIXED_NOW)
        return SectionContext(
            chart=view, bundle=bundle, audience="beginner", length="standard", section_set="life"
        )

    def test_unshifted_chart_gets_timeline_guidance(self) -> None:
        """钟表 14:30 落在未时，与排盘采用的时支一致 → 讲时间线，不讲"换了时辰"。"""
        text = default_sections().get("overview").extra_context(self._ctx_with_clock("1990-05-20 14:30:00"))
        self.assertIn("时间线", text)
        self.assertIn("未跨过时辰边界", text)

    def test_shifted_chart_is_told_to_emphasise(self) -> None:
        """钟表 11:30 落在午时，而时柱是未时 → 修正确实跨了时辰，必须重点讲。"""
        text = default_sections().get("overview").extra_context(self._ctx_with_clock("1990-05-20 11:30:00"))
        self.assertIn("改变了时辰", text)
        self.assertIn("午", text)
        self.assertIn("未", text)

    def test_no_calendar_data_degrades_honestly(self) -> None:
        """缺历法数据时要求模型如实标注，而不是闭口不提。"""
        raw = copy.deepcopy(support.load_chart())
        raw.pop("calendar")
        view = chart_view_from_dict(raw)
        bundle = default_registry().run(view, now=support.FIXED_NOW)
        ctx = SectionContext(
            chart=view, bundle=bundle, audience="beginner", length="standard", section_set="life"
        )
        text = default_sections().get("overview").extra_context(ctx)
        self.assertIn("数据不足", text)

    def test_all_reference_charts_have_expectations(self) -> None:
        for name in support.ALL_CHARTS:
            with self.subTest(chart=name):
                self.assertIn(name, EXPECTATIONS)


class TestSectionRegistryIndependence(unittest.TestCase):
    """注册表要保持纯粹：注册一个自定义章节不该影响既有章节。"""

    def test_custom_section_registers_without_touching_others(self) -> None:
        class _Custom(BaseSection):
            key: ClassVar[str] = "academic"
            label: ClassVar[str] = "学业运势"
            order: ClassVar[int] = 70
            goal: ClassVar[str] = "看学业倾向"
            fact_ids: ClassVar[tuple[str, ...]] = ("tenGods.groups",)
            required_facts: ClassVar[tuple[str, ...]] = ("tenGods.groups",)

        registry = SectionRegistry(default_sections().ordered())
        before = set(registry.keys())
        registry.register(_Custom())

        # 注册一个新章节**不改变任何既有章节** —— 这是插件体系的核心承诺。
        # 用集合比较而不是切片：切片会随"并集里谁排最后"而失效，
        # 而"旧章节一个都没少"才是真正要断言的事。
        self.assertIn("academic", registry.keys())
        self.assertEqual(set(registry.keys()) - {"academic"}, before)

        # 新节不声明任何前序 → 它与第一层并列，而不是自成一层的第四层。
        # 这个语义是对的：没有叙述依赖就意味着"可以和任何东西同时生成"。
        layers = compute_layers(registry.ordered())
        self.assertEqual(len(layers), 3)
        # 层内按 order 排：academic(70) 落在 ten_gods(30) 与 life_blueprint(110) 之间；
        # fun_persona(210) 与 fun_trend(240) 都不声明前序，自然也在第一层。
        self.assertEqual(
            tuple(s.key for s in layers[0]),
            (
                "overview",
                "elements",
                "ten_gods",
                "academic",
                "life_blueprint",
                "fun_persona",
                "fun_trend",
            ),
        )


if __name__ == "__main__":
    unittest.main()
