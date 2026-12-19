"""领域常量：命理知识底座。

**刻意只收录解读侧真正需要的知识**：

    - 干支与五行的映射（纯映射，无流派分歧）
    - 五行生克关系
    - 地支六合 / 六冲 / 三合 / 三会 / 相刑 / 相害，天干五合与四冲
    - 四柱宫位与六亲取象
    - 季节调候方向（简化口径）
    - 章节定义与版本常量

**刻意不收录的**：十神推算表、地支藏干表、藏干权重表、十二长生表。

理由：这几张表在排盘结果里**已经算好了**（`pillars.*.tenGod`、
`pillars.*.hiddenStems`、`pillars.*.starStage`），本项目直接引用即可。
收录两份实现只会带来漂移风险 —— 一旦上游口径调整，这里就会悄悄算错，
而且错得很难发现。宁可依赖契约，不要重复实现。
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "HEAVENLY_STEMS",
    "EARTHLY_BRANCHES",
    "ELEMENTS",
    "STEM_ELEMENT",
    "BRANCH_ELEMENT",
    "GENERATES",
    "CONTROLS",
    "ELEMENT_OF_STEM",
    "ELEMENT_OF_BRANCH",
    "TEN_GOD_GROUPS",
    "TEN_GOD_GROUP_OF",
    "DAY_MASTER_LABEL",
    "SUPPORTING_GROUPS",
    "DRAINING_GROUPS",
    "MONTH_COMMAND_RATIO",
    "STRENGTH_WEIGHTS",
    "STRENGTH_LEVELS",
    "RELATION_WEIGHTS",
    "STEM_HARMONY",
    "STEM_CLASH",
    "BRANCH_HARMONY",
    "BRANCH_CLASH",
    "BRANCH_TRIPLE_HARMONY",
    "BRANCH_DIRECTIONAL",
    "BRANCH_PUNISHMENT",
    "BRANCH_SELF_PUNISHMENT",
    "BRANCH_HARM",
    "PALACE",
    "RELATIVES_MALE",
    "RELATIVES_FEMALE",
    "SEASON_OF_BRANCH",
    "SEASON_CLIMATE",
    "SEASON_CLIMATE_NOTE",
    "DEFAULT_SECTIONS",
    "SECTION_SETS",
    "SECTION_SET_LABELS",
    "SECTION_SET_VOICE",
    "AUDIENCE_SECTION_SET",
    "DEFAULT_AUDIENCE",
    "PILLAR_ROLES",
    "PILLAR_LABELS",
    "SUPPORTED_AUDIENCES",
    "TERM_AUDIENCES",
    "needs_terms",
    "SUPPORTED_LENGTHS",
    "LENGTH_SPECS",
    "PROMPT_VERSION",
    "CONVENTION_VERSION",
    "SECTION_SCHEMA_VERSION",
]

# --------------------------------------------------------------------------- #
# 干支与五行
# --------------------------------------------------------------------------- #

HEAVENLY_STEMS: Final[tuple[str, ...]] = (
    "甲", "乙", "丙", "丁", "戊", "己", "庚", "辛", "壬", "癸",
)

EARTHLY_BRANCHES: Final[tuple[str, ...]] = (
    "子", "丑", "寅", "卯", "辰", "巳", "午", "未", "申", "酉", "戌", "亥",
)

ELEMENTS: Final[tuple[str, ...]] = ("木", "火", "土", "金", "水")

# 甲乙木 丙丁火 戊己土 庚辛金 壬癸水
STEM_ELEMENT: Final[tuple[int, ...]] = (0, 0, 1, 1, 2, 2, 3, 3, 4, 4)

# 子水 丑土 寅木 卯木 辰土 巳火 午火 未土 申金 酉金 戌土 亥水
BRANCH_ELEMENT: Final[tuple[int, ...]] = (4, 2, 0, 0, 2, 1, 1, 2, 3, 3, 2, 4)

# 五行相生：木 → 火 → 土 → 金 → 水 → 木
GENERATES: Final[dict[int, int]] = {0: 1, 1: 2, 2: 3, 3: 4, 4: 0}

# 五行相克：木 → 土 → 水 → 火 → 金 → 木
CONTROLS: Final[dict[int, int]] = {0: 2, 2: 4, 4: 1, 1: 3, 3: 0}

# 由名称直接取五行（排盘结果里的干支是中文名，不做索引换算更直观）
ELEMENT_OF_STEM: Final[dict[str, str]] = {
    stem: ELEMENTS[STEM_ELEMENT[i]] for i, stem in enumerate(HEAVENLY_STEMS)
}
ELEMENT_OF_BRANCH: Final[dict[str, str]] = {
    branch: ELEMENTS[BRANCH_ELEMENT[i]] for i, branch in enumerate(EARTHLY_BRANCHES)
}


# --------------------------------------------------------------------------- #
# 十神分组
# --------------------------------------------------------------------------- #
#
# 只做**分组**，不做推算。十神本身由排盘结果给出（`pillars.*.tenGod`），
# 这里只是把十个名字归到五类，供"统计某类力量多寡"这类判断使用。

TEN_GOD_GROUPS: Final[dict[str, tuple[str, ...]]] = {
    "比劫": ("比肩", "劫财"),   # 同类，帮身
    "食伤": ("食神", "伤官"),   # 日主所生，泄身
    "财星": ("偏财", "正财"),   # 日主所克，耗身
    "官杀": ("七杀", "正官"),   # 克日主，制身
    "印星": ("偏印", "正印"),   # 生日主，生身
}

DAY_MASTER_LABEL: Final[str] = "日主"

TEN_GOD_GROUP_OF: Final[dict[str, str]] = {
    god: group for group, gods in TEN_GOD_GROUPS.items() for god in gods
}
TEN_GOD_GROUP_OF[DAY_MASTER_LABEL] = DAY_MASTER_LABEL

# 帮身（扶助日主）的组别与泄耗（削弱日主）的组别
SUPPORTING_GROUPS: Final[tuple[str, ...]] = ("比劫", "印星")
DRAINING_GROUPS: Final[tuple[str, ...]] = ("食伤", "财星", "官杀")


# --------------------------------------------------------------------------- #
# 日主旺衰判定参数
# --------------------------------------------------------------------------- #
#
# 口径：三要法（月令为主、通根为辅、生扶为助）。
# 三个维度的权重之和为 100，得分区间 0—100。

STRENGTH_WEIGHTS: Final[dict[str, float]] = {
    "month": 45.0,    # 得令：月令对日主的五行关系
    "rooting": 30.0,  # 得地：地支中是否有同类或生我的根
    "allies": 25.0,   # 得势：天干中是否有同类或生我
}

# 月令对日主的五行关系 -> 旺相休囚死 -> 得分系数
# 定义方式（"我"指当令者，即月令五行）：
#   同我者旺 / 我生者相 / 生我者休 / 克我者囚 / 我克者死
MONTH_COMMAND_RATIO: Final[dict[str, float]] = {
    "旺": 1.00,
    "相": 0.80,
    "休": 0.40,
    "囚": 0.20,
    "死": 0.10,
}

# 得分 -> 强弱势分级（阈值需与 STRENGTH_WEIGHTS 一起校准）
STRENGTH_LEVELS: Final[tuple[tuple[float, str], ...]] = (
    (72.0, "身强"),
    (60.0, "偏强"),
    (46.0, "中和"),
    (34.0, "偏弱"),
    (0.0, "身弱"),
)

# 旺衰结论为"偏强及以上"时，喜克泄耗；否则喜生扶
STRONG_LEVELS: Final[frozenset[str]] = frozenset({"身强", "偏强"})


# --------------------------------------------------------------------------- #
# 刑冲合害关系
# --------------------------------------------------------------------------- #
#
# 这些表描述的是"两个支（或两个干）之间是否构成某种关系"，
# 排盘结果里并不提供，必须由本项目计算，因此收录在此。

RELATION_WEIGHTS: Final[dict[str, float]] = {
    "六冲": 1.0,
    "三刑": 0.9,
    "六害": 0.7,
    "六合": 0.6,
    "三合": 0.8,
    "三会": 0.8,
    "干合": 0.5,
    "干冲": 0.6,
}

# 天干五合
STEM_HARMONY: Final[dict[str, tuple[str, str]]] = {
    "甲己": ("土", "中正之合"),
    "乙庚": ("金", "仁义之合"),
    "丙辛": ("水", "威制之合"),
    "丁壬": ("木", "淫匿之合"),
    "戊癸": ("火", "无情之合"),
}

# 天干四冲
STEM_CLASH: Final[frozenset[str]] = frozenset({"甲庚", "乙辛", "丙壬", "丁癸"})

# 地支六合
BRANCH_HARMONY: Final[dict[str, tuple[str, str]]] = {
    "子丑": ("土", "合化土"),
    "寅亥": ("木", "合化木"),
    "卯戌": ("火", "合化火"),
    "辰酉": ("金", "合化金"),
    "巳申": ("水", "合化水"),
    "午未": ("土", "合化土"),
}

# 地支六冲
BRANCH_CLASH: Final[dict[str, str]] = {
    "子午": "水火相冲",
    "丑未": "土土相冲",
    "寅申": "金木相冲",
    "卯酉": "金木相冲",
    "辰戌": "土土相冲",
    "巳亥": "水火相冲",
}

# 地支三合局
BRANCH_TRIPLE_HARMONY: Final[dict[tuple[str, str, str], tuple[str, str]]] = {
    ("申", "子", "辰"): ("水", "申子辰合水局"),
    ("亥", "卯", "未"): ("木", "亥卯未合木局"),
    ("寅", "午", "戌"): ("火", "寅午戌合火局"),
    ("巳", "酉", "丑"): ("金", "巳酉丑合金局"),
}

# 地支三会方（力量强于三合，优先级更高）
BRANCH_DIRECTIONAL: Final[dict[tuple[str, str, str], tuple[str, str]]] = {
    ("寅", "卯", "辰"): ("木", "寅卯辰会东方木"),
    ("巳", "午", "未"): ("火", "巳午未会南方火"),
    ("申", "酉", "戌"): ("金", "申酉戌会西方金"),
    ("亥", "子", "丑"): ("水", "亥子丑会北方水"),
}

# 地支三刑
BRANCH_PUNISHMENT: Final[dict[frozenset[str], str]] = {
    frozenset({"寅", "巳", "申"}): "寅巳申三刑（无恩之刑）",
    frozenset({"丑", "戌", "未"}): "丑戌未三刑（恃势之刑）",
    frozenset({"子", "卯"}): "子卯相刑（无礼之刑）",
}

# 自刑
BRANCH_SELF_PUNISHMENT: Final[frozenset[str]] = frozenset({"辰", "午", "酉", "亥"})

# 地支六害
BRANCH_HARM: Final[frozenset[str]] = frozenset(
    {"子未", "丑午", "寅巳", "卯辰", "申亥", "酉戌"}
)


# --------------------------------------------------------------------------- #
# 四柱宫位与六亲
# --------------------------------------------------------------------------- #

PALACE: Final[dict[str, tuple[str, str]]] = {
    "year": ("祖上宫", "祖辈、家族根基、童年成长环境"),
    "month": ("父母宫", "父母、兄弟姐妹；月令为提纲，是全局力量的来源"),
    "day": ("夫妻宫", "日干代表自己，日支代表配偶与亲密关系"),
    "hour": ("子女宫", "子女、晚辈，也反映晚年境遇"),
}

# 六亲取象（十神 -> 亲属），男女命取法不同。
# 口径说明：男命以官杀为子女、女命以食伤为子女；这是通行取法，
# 但各派在"偏财/正财对父母"的分工上略有差异，报告须标注口径。
RELATIVES_MALE: Final[dict[str, str]] = {
    "比肩": "兄弟、同辈伙伴",
    "劫财": "姐妹、异性同辈",
    "食神": "晚辈、学生",
    "伤官": "晚辈、学生",
    "偏财": "父亲、非固定收入",
    "正财": "妻子、固定收入",
    "七杀": "儿子、外部压力来源",
    "正官": "女儿、事业约束",
    "偏印": "继母、偏门技艺",
    "正印": "母亲、学业与庇护",
}

RELATIVES_FEMALE: Final[dict[str, str]] = {
    "比肩": "姐妹、同辈伙伴",
    "劫财": "兄弟、异性同辈",
    "食神": "儿子、创造力",
    "伤官": "女儿、才华表现",
    "偏财": "父亲、非固定收入",
    "正财": "固定收入",
    "七杀": "偏缘、外部压力来源",
    "正官": "丈夫、事业约束",
    "偏印": "继母、偏门技艺",
    "正印": "母亲、学业与庇护",
}


# --------------------------------------------------------------------------- #
# 季节与调候
# --------------------------------------------------------------------------- #
#
# 口径说明：这里是**简化**的调候取法 —— 按出生月份的寒暖燥湿给出
# 方向性偏好，而不是《穷通宝鉴》里那种"逐日主逐月"的精细表。
# 它只用于对扶抑结论做修正与提示，不作为主导判断。
# 详见 conventions.py 的 `yong_shen.season_climate_simplified`。

SEASON_OF_BRANCH: Final[dict[str, str]] = {
    "寅": "春", "卯": "春", "辰": "春",
    "巳": "夏", "午": "夏", "未": "夏",
    "申": "秋", "酉": "秋", "戌": "秋",
    "亥": "冬", "子": "冬", "丑": "冬",
}

# 季节 -> (主调候五行, 辅调候五行)
SEASON_CLIMATE: Final[dict[str, tuple[str, str]]] = {
    "春": ("金", "火"),   # 木旺，宜金修剪或火泄秀
    "夏": ("水", "金"),   # 火燥，宜水润泽、金生水
    "秋": ("火", "水"),   # 金旺，宜火制金、水泄金
    "冬": ("火", "木"),   # 水寒，宜火暖局、木生火
}

SEASON_CLIMATE_NOTE: Final[dict[str, str]] = {
    "春": "生于春月，木气当令，命局多是生机旺而需疏导之象。",
    "夏": "生于夏月，火气炎上、土燥，命局多有燥热之虞，需水润泽。",
    "秋": "生于秋月，金气肃杀，命局多有锋芒外露之象，需火温养。",
    "冬": "生于冬月，水气寒凝，命局多有寒湿之虞，需火温暖。",
}


# --------------------------------------------------------------------------- #
# 章节与风格
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
# 章节集（ADR-19）
# --------------------------------------------------------------------------- #
#
# 三套章节集并存，回答的是**同一个命盘的三种讲法**：
#
#   analytical  按「分析手法」切 —— 五行、十神、用神、六亲、大运。
#               这是命理师读盘的顺序，也是报告最早的那一版。
#   life        按「人生维度」切 —— 我是什么样的人、心力节奏、事业、感情。
#               这是新手真正会问的顺序。
#   fun         按「趣味话题」切 —— 性格底色、学业事业、感情家庭、流年趋势。
#               面向不追究推演过程的普通读者，讲的是"这跟我有什么关系"。
#
# 为什么必须并存而不是替换：它们不是"新版取代旧版"，而是**读者不同**。
# 命理师看 analytical 才顺手（他要核对的是推算链条）；新手看 life 才读得进去
# （他关心的是"这对我意味着什么"）；只想轻松看一眼的人看 fun 才读得完。
# 用一套去打三种读者，必然有两边难受。
#
# 注意：这里的 key 必须与 `domain/sections/` 里注册的章节 key 一致。
# 不一致会在启动时不报错、在生成时报 UnsupportedSectionError ——
# 因此 `domain/sections/__init__.py` 里有断言把这些 key 与实际注册表对齐。

SECTION_SETS: Final[dict[str, tuple[str, ...]]] = {
    "analytical": (
        "overview",
        "elements",
        "ten_gods",
        "yong_shen",
        "relatives",
        "luck_overview",
    ),
    "life": (
        "life_blueprint",
        "life_character",
        "life_energy",
        "life_career",
        "life_relations",
        "life_stages",
    ),
    "fun": (
        "fun_persona",
        "fun_study_career",
        "fun_love_family",
        "fun_trend",
    ),
}

SECTION_SET_LABELS: Final[dict[str, str]] = {
    "analytical": "分析手法",
    "life": "人生维度",
    "fun": "趣味解读",
}

# 章节集 -> 语气（"讲法"）。
#
# 为什么语气跟着**章节集**走，而不跟着读者走：语气是"讲法"的属性，不是
# "读者懂多少"的属性。同一位新手读者，既可能想看严肃讲解，也可能想看轻松版 ——
# 决定语气的应该是他要哪一种讲法。而且语气与章节结构本来就绑在一起：
# 用「分析手法」目录配"朋友聊天"语气是拧巴的，用「性格底色」目录配"讲台"语气
# 也是拧巴的。绑在集上，天然一致。
#
# 这个映射的取值必须在 `application/prompting.py` 的 `SYSTEM_PROMPTS` 里有定义，
# 且 `SECTION_SETS` 的每个 key 都要在这里出现 —— 两件事都在 prompting 模块
# 导入时断言。漏一个的表现是"某一套集悄悄用了另一套的语气"，不会报错。
SECTION_SET_VOICE: Final[dict[str, str]] = {
    "analytical": "practitioner",
    "life": "teacher",
    "fun": "companion",
}

# 读者类型 -> 默认章节集（ADR-19b）。
# `audience` 因此是"整份报告的读者适配开关"：既决定要不要解释术语，
# 也决定用哪套章节结构与哪种语气。这三件事本来就该一起变 —— 一个想要术语解释的
# 读者，不会同时想要"十神格局"这种按分析手法组织的目录。
AUDIENCE_SECTION_SET: Final[dict[str, str]] = {
    "beginner": "life",
    "practitioner": "analytical",
    "fun": "fun",
}

DEFAULT_AUDIENCE: Final[str] = "beginner"

# 未显式指定 sections 时的兜底。跟随默认读者类型，避免出现
# "默认读者是新手、默认章节却是命理师目录"这种自相矛盾的组合。
DEFAULT_SECTIONS: Final[tuple[str, ...]] = SECTION_SETS[AUDIENCE_SECTION_SET[DEFAULT_AUDIENCE]]

# 四柱的角色与中文标签。放在常量层而非视图层，是因为推断规则、
# 渲染层、提示词组装都要用，让它们从同一处取，避免出现两套说法。
PILLAR_ROLES: Final[tuple[str, ...]] = ("year", "month", "day", "hour")

PILLAR_LABELS: Final[dict[str, str]] = {
    "year": "年柱", "month": "月柱", "day": "日柱", "hour": "时柱",
}

SUPPORTED_AUDIENCES: Final[tuple[str, ...]] = ("beginner", "practitioner", "fun")

# 哪些读者类型需要**术语表**（报告末尾那份折叠的术语解释）。
#
# beginner 与 fun 都需要，但理由不同：前者是"要学着读"，后者是"完全没接触过"。
# 不需要的是 practitioner —— 对熟悉术语的读者，它只是噪音。
#
# 单独抽出来是为了让"要不要术语表"这件事**只有一处定义**：
# 组装报告时要据此决定留不留，校验时也要据此决定"术语不足 3 条"算不算问题。
# 两处各写一次 `== "beginner"` 的话，改口径时必然有一处被漏掉 ——
# 而漏掉的表现是"校验报术语不足，但报告里根本不显示术语表"，很难归因。
TERM_AUDIENCES: Final[frozenset[str]] = frozenset({"beginner", "fun"})


def needs_terms(audience: str) -> bool:
    """该读者类型是否需要术语表。"""
    return audience in TERM_AUDIENCES


SUPPORTED_LENGTHS: Final[tuple[str, ...]] = ("brief", "standard", "detailed")

# 篇幅档位 -> (每条理由字数下限, 上限, 收尾字数下限, 上限)
#
# 数值刻意比早期那版小得多：报告改成了「断语 + 理由」的讲法，
# 每节 3—5 条断语，全篇 1500—2500 字。理由写长不等于讲得清楚 ——
# 讲清楚一件事通常一两句话就够，剩下的长度几乎都是复述。
LENGTH_SPECS: Final[dict[str, tuple[int, int, int, int]]] = {
    "brief": (40, 90, 40, 90),
    "standard": (60, 140, 50, 110),
    "detailed": (100, 240, 80, 180),
}


# --------------------------------------------------------------------------- #
# 版本常量
# --------------------------------------------------------------------------- #
#
# 这三个版本号**全部参与报告缓存键**。理由：
# 如果改了提示词或口径却不升版本，缓存里按旧口径生成的报告会被当作
# 新请求的结果返回给用户 —— 用户拿到的是"过期口径"的结论。
# 这是最隐蔽也最危险的一类 bug，所以用版本号把它变成不可能。

PROMPT_VERSION: Final[str] = "2.2.0"
CONVENTION_VERSION: Final[str] = "1.0.0"
# 2.0.0：章节输出由「推理步骤」改为「断语 + 理由」（`verdicts`）。
# 2.1.0：断语新增**可选**的反证 `counter`（ADR-18）。
# 2.2.0：系统提示词改为**按章节集取**（三套语气），新增趣味章节集（ADR-20）。
#
# 2.1.0 只是加了个可选字段，为什么也要升版本号？因为这些版本号**全部参与
# 缓存键**，而"可选"意味着旧报告里这个字段恒为空 —— 缓存若命中，
# 用户拿到的是"这一版本来该有反证、结果一条都没有"的报告，
# 而服务端不会报任何错。加字段最容易漏的就是这一步。
#
# 缓冲里的旧结构报告必须失效 —— 否则一份按旧 schema 生成的报告会被
# 当成新请求的结果返回。
#
# 2.2.0 同理，而且更隐蔽：`analytical` 与 `life` 的章节**一个都没变**，
# 变的是系统提示词。缓存键里不含提示词内容，只含这个版本号 ——
# 不升，改版前的报告会被原样发回来，看起来"改版根本没生效"。
#
# 2.3.0：单节的 `evidence` 由「恒返回」改为**默认可缺省**（`options.includeEvidence`
# 控制，默认 false）。依据由 Python 推导，占整份报告体积约 57%~70%，而消费它的
# 只有校验链路与机器消费方；版面与小程序的读者看不到也不需要它。
# 升这一版不是"加了个可选参数"那么轻 —— 改的是**字段在不在**，不是字段里写了
# 什么：解析方从此必须能处理 `evidence` 缺失，按旧假设写的代码会在取
# `section["evidence"]` 时崩掉。所以必须升，让形态变化有个明确的信号。
SECTION_SCHEMA_VERSION: Final[str] = "2.3.0"
