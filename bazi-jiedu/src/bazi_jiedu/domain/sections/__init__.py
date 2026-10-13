"""章节插件体系。

内置**三套章节集**（ADR-19 / ADR-20），由读者类型决定默认用哪一套：

    analytical  按分析手法切（总览 → 五行旺衰 → 十神格局 → 用神喜忌 →
                六亲宫位 → 大运概览）—— 命理师读盘的顺序
    life        按人生维度切（命盘速览 → 我是什么样的人 → 我的心力节奏 →
                事业与才华 → 感情与家人 → 人生各阶段）—— 新手会问的顺序
    fun         按"我想问什么"切（我是什么人 → 学习工作 → 感情家里 →
                最近怎么样）—— 想听人话的读者；语气更轻，合规底线不松

注册表装的是三套的**并集**；显式传 `sections` 时允许跨集取用，
因此不能只装其中一套。顺序由 `order` 决定，且**顺序不可由调用方打乱** ——
章节之间存在叙述依赖（用神依赖五行与十神结论），顺序是服务端的职责。

新增一个维度（学业 / 财富 / 健康 / 人际）的做法：

    class StudySection(BaseSection):
        key = "study"
        label = "学业与考试"
        order = 170
        goal = "..."
        fact_ids = ("tenGods.groups", "patterns.combinations", "yongShen.favorable")
        required_facts = ("tenGods.groups",)
        constraints = ("禁止预测考试成绩或录取结果",)
        terms_hint = ("印星", "食伤")

    registry.register(StudySection())

注册后 `GET /v1/sections`、`GET /v1/meta`、报告结构、Web 页会自动跟上；
若要把它纳入某一套默认章节集，再把 key 加进 `constants.SECTION_SETS`。
若还需要新的事实，再写一个 `InferenceRule` 注册进推断注册表，
同样零改动既有代码。
"""

from __future__ import annotations

from ..constants import SECTION_SETS
from .base import (
    BaseSection,
    ReadingSection,
    SectionContext,
    SectionRegistry,
    compute_layers,
    default_registry,
    resolve_section_set,
    section_set_key,
)
from .elements import ElementsSection
from .fun_love_family import FunLoveFamilySection
from .fun_persona import FunPersonaSection
from .fun_study_career import FunStudyCareerSection
from .fun_trend import FunTrendSection
from .life_blueprint import LifeBlueprintSection
from .life_career import LifeCareerSection
from .life_character import LifeCharacterSection
from .life_energy import LifeEnergySection
from .life_relations import LifeRelationsSection
from .life_stages import LifeStagesSection
from .luck_overview import LuckOverviewSection
from .overview import OverviewSection
from .relatives import RelativesSection
from .ten_gods import TenGodsSection
from .yong_shen import YongShenSection

__all__ = [
    "BaseSection",
    "ReadingSection",
    "SectionContext",
    "SectionRegistry",
    "compute_layers",
    "default_registry",
    "resolve_section_set",
    "section_set_key",
    "OverviewSection",
    "ElementsSection",
    "TenGodsSection",
    "YongShenSection",
    "RelativesSection",
    "LuckOverviewSection",
    "LifeBlueprintSection",
    "LifeCharacterSection",
    "LifeEnergySection",
    "LifeCareerSection",
    "LifeRelationsSection",
    "LifeStagesSection",
    "FunPersonaSection",
    "FunStudyCareerSection",
    "FunLoveFamilySection",
    "FunTrendSection",
]


def _assert_section_sets_are_registered() -> None:
    """启动时**双向**对齐 `SECTION_SETS` 与实际注册的章节。

    这个断言存在的理由：`SECTION_SETS` 里的 key 写错了不会当场报错 ——
    它只会在某个读者发起生成请求时炸出 `UnsupportedSectionError`，
    而那时报的是"未实现的章节"，看起来像是调用方传错了参数。
    配置错位伪装成用户错误，是最难排查的一类问题。

    放在模块导入时执行（而不是某个函数里）：错位属于"装配错误"，
    应当让进程根本起不来，而不是等第一个倒霉的用户踩到。

    ## 为什么必须两个方向都查

    反方向（注册了、但哪个集都没收）的后果比正方向更隐蔽：

    写了一个新章节、注册进 `default_registry()`、忘了把它加进任何
    `SECTION_SETS` —— 这个章节于是**永远不会被默认生成**。
    没有任何报错，`/v1/sections` 也照常返回 6 节，看起来一切正常。
    只有显式传 `sections: ["新章节 key"]` 才拿得到，而没有人知道要这么传。

    正方向的错（集里引用了不存在的 key）至少会在生成时炸；反方向是**静默失效**。
    两个方向都查，代价是一次集合运算，换来的是"加了章节却没接上线"这件事
    在进程启动时就暴露。
    """
    registry_keys = set(default_registry().keys())
    registered_somewhere: set[str] = set()
    for set_key, keys in SECTION_SETS.items():
        registered_somewhere.update(keys)
        missing = [key for key in keys if key not in registry_keys]
        if missing:
            raise RuntimeError(
                f"章节集 {set_key!r} 引用了未注册的章节：{'、'.join(missing)}。"
                f"已注册：{'、'.join(sorted(registry_keys))}"
            )

    orphans = sorted(registry_keys - registered_somewhere)
    if orphans:
        raise RuntimeError(
            f"下列章节已注册，但不属于任何章节集：{'、'.join(orphans)}。"
            f"它们永远不会被默认生成 —— 请把它们加进 SECTION_SETS 里的某一套，"
            f"或从 default_registry() 里移除。"
            f"（当前章节集：{'、'.join(sorted(SECTION_SETS))}）"
        )


_assert_section_sets_are_registered()
