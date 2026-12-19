"""基础推断：四柱引用、历法上下文、扩展分析引用。

这三条规则产出的都是 **exact** 型事实 —— 直接取自排盘结果，
不做任何派生。它们存在的意义是把深层嵌套的 JSON 摊平成
"带 ID、带来源路径"的事实，让下游规则与提示词都能按 ID 引用。

把"引用"也做成事实而不是直接读 view，是为了让报告里的
`evidence` 段有统一的形态：无论是引用还是推导，都是一条
有 id、有 source 的条目，前端和模型不需要区别对待。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, ClassVar, Final

from ..constants import EARTHLY_BRANCHES, PILLAR_LABELS
from ..models.chart_view import PILLAR_ROLES, PillarView
from ..models.evidence import Basis
from .base import InferenceContext, make_fact

__all__ = ["PillarsRule", "CalendarRule", "ExtrasRule"]

# 只取"时:分"，不碰日期 —— 见 `_hour_branch` 的说明。
_CLOCK_RE: Final[re.Pattern[str]] = re.compile(r"(\d{1,2}):\d{2}")


def _pillar_value(pillar: PillarView) -> dict[str, Any]:
    return {
        "role": pillar.role,
        "label": pillar.label,
        "ganZhi": pillar.gan_zhi,
        "stem": pillar.stem,
        "branch": pillar.branch,
        "stemElement": pillar.stem_element,
        "branchElement": pillar.branch_element,
        "tenGod": pillar.ten_god,
        "naYin": pillar.na_yin,
        "starStage": pillar.star_stage,
        "selfStage": pillar.self_stage,
    }


class PillarsRule:
    """四柱与日主：全部其它规则的地基。"""

    key: ClassVar[str] = "pillars"
    label: ClassVar[str] = "四柱结构"
    requires: ClassVar[tuple[str, ...]] = ()
    convention: ClassVar[str | None] = None
    required_capabilities: ClassVar[tuple[str, ...]] = ()
    requires_derived: ClassVar[tuple[str, ...]] = ()

    def run(self, ctx: InferenceContext) -> None:
        view = ctx.view

        for role in PILLAR_ROLES:
            pillar = view.pillars[role]
            ctx.put(
                make_fact(
                    f"pillars.{role}",
                    PILLAR_LABELS[role],
                    _pillar_value(pillar),
                    source=f"chart.pillars.{role}",
                    derived=False,
                )
            )

            if pillar.hidden_stems:
                ctx.put(
                    make_fact(
                        f"pillars.{role}.hiddenStems",
                        f"{pillar.label}藏干",
                        [h.to_dict() for h in pillar.hidden_stems],
                        source=f"chart.pillars.{role}.hiddenStems",
                        derived=False,
                    )
                )

        day = view.pillars["day"]
        ctx.put(
            make_fact(
                "summary.dayMaster",
                "日主",
                {
                    "stem": view.day_master,
                    "element": view.day_master_element,
                    "yinYang": "阳" if _is_yang_stem(view.day_master) else "阴",
                    "branch": day.branch,
                    "starStage": day.star_stage,
                },
                source="chart.summary.dayMaster",
                derived=False,
            )
        )


def _is_yang_stem(stem: str) -> bool:
    """甲丙戊庚壬为阳，乙丁己辛癸为阴。"""
    from ..constants import HEAVENLY_STEMS

    try:
        return HEAVENLY_STEMS.index(stem) % 2 == 0
    except ValueError:
        return True


class CalendarRule:
    """历法上下文：真太阳时的修正过程。

    这一条对新手读者特别有价值 —— 大多数人不知道「为什么我按
    北京时间 14:30 出生，排出来却是未时」。把「钟表读数落在哪个时辰」
    与「排盘实际采用的时辰」并排放出来，再补上经度修正与均时差两个量，
    答案就自明了。

    ## 为什么不放民用时刻

    本规则**刻意不把 `clockTime` / `standardTime` / `trueSolarTime` /
    `utcTime` 写进事实**，尽管它们就在上游数据里。两个理由：

        1. 事实会被注入提示词。把精确时刻交给模型，它就可能把它复述进
           正文 —— 于是"报告里不含出生时间"这条不变量会被模型的自由
           叙述绕过，而脱敏只擦结构化字段，擦不到散文。
        2. 这一节的叙述根本用不着原始时刻。需要的是"钟表和真太阳时
           各落在哪个时辰""修正了多少分钟"。**给语义，不给原文。**

    `jieStartTime` / `nextJieTime` 同样排除：它们带着完整日期，等于把
    出生日期换个字段名再写一遍。节气**名称**保留 —— 月柱的依据是
    "生在立夏之后"这件事，不是那个交节时刻本身。

    ## 保留的部分并非无信息

    经度修正量与钟表时辰都还是有信息的（前者是经度的线性编码）。
    这是有意识的取舍：它们是"展示推导过程"的载体，去掉就不成其为一节
    教学性内容。此处记录在案，以免将来被误当成疏漏。
    """

    key: ClassVar[str] = "calendar"
    label: ClassVar[str] = "历法与真太阳时"
    requires: ClassVar[tuple[str, ...]] = ()
    convention: ClassVar[str | None] = None
    required_capabilities: ClassVar[tuple[str, ...]] = ("calendar",)
    requires_derived: ClassVar[tuple[str, ...]] = ()

    def run(self, ctx: InferenceContext) -> None:
        raw = ctx.view.calendar
        basis: list[Basis] = []

        longitude_offset = _num(raw.get("longitudeOffsetMinutes"))
        equation = _num(raw.get("equationOfTimeMinutes"))
        dst_hours = _num(raw.get("dstOffsetHours"))
        use_true_solar = bool(raw.get("useTrueSolarTime", True))

        hour_branch = ctx.view.pillars["hour"].branch
        clock_branch = _hour_branch(raw.get("clockTime"))
        shifted = (clock_branch != hour_branch) if clock_branch else None

        if use_true_solar:
            if longitude_offset is not None:
                basis.append(
                    Basis(
                        type="经度修正",
                        holds=True,
                        detail=(
                            f"经度每偏离东经 120° 基准 1 度约需修正 4 分钟，"
                            f"本次修正 {longitude_offset:+.2f} 分钟"
                        ),
                        source="chart.calendar.longitudeOffsetMinutes",
                    )
                )
            if equation is not None:
                basis.append(
                    Basis(
                        type="均时差修正",
                        holds=True,
                        detail=(
                            f"地球轨道偏心率与黄赤交角造成的真太阳时与平太阳时之差 "
                            f"{equation:+.2f} 分钟"
                        ),
                        source="chart.calendar.equationOfTimeMinutes",
                    )
                )
            if dst_hours:
                basis.append(
                    Basis(
                        type="夏令时修正",
                        holds=True,
                        detail=f"出生地当时行夏令时，已回退 {dst_hours:g} 小时",
                        source="chart.calendar.dstOffsetHours",
                    )
                )
        else:
            basis.append(
                Basis(
                    type="真太阳时",
                    holds=False,
                    detail="本次排盘未启用真太阳时，四柱直接以标准时为准",
                    source="chart.calendar.useTrueSolarTime",
                )
            )

        if shifted:
            # 只有真的跨了时辰才单列这条依据 —— 修正量在同一个时辰内挪动时，
            # 列出来反而会让读者以为时辰变了。
            #
            # 措辞刻意不写"经上述修正后"：夏令时也可能跨时辰，而那时
            # 真太阳时未必启用，说"上述修正"会指错对象。
            basis.append(
                Basis(
                    type="时辰换算",
                    holds=True,
                    detail=(
                        f"钟表读数落在{clock_branch}时，排盘最终采用{hour_branch}时"
                        f"（时柱地支亦为{hour_branch}）"
                    ),
                    source="chart.pillars.hour.branch",
                )
            )

        ctx.put(
            make_fact(
                "calendar.trueSolarTime",
                "历法上下文与真太阳时",
                {
                    "solarTerm": raw.get("solarTerm"),
                    "isLateZi": raw.get("isLateZi"),
                    "useTrueSolarTime": use_true_solar,
                    "hourBranch": hour_branch,
                    "clockHourBranch": clock_branch,
                    "hourShifted": shifted,
                    "longitudeOffsetMinutes": longitude_offset,
                    "equationOfTimeMinutes": equation,
                    "dstOffsetHours": dst_hours,
                },
                source="chart.calendar",
                basis=basis,
                derived=False,
            )
        )


def _hour_branch(clock_time: Any) -> str | None:
    """从钟表时刻取出它落在哪个时支。

    只认 `HH:MM` 里的时刻部分，不看日期。解析不出来就返回 `None` ——
    上游换一种时间写法时，宁可少一个字段让报告如实说"未能确定"，
    也不要猜出一个错的时辰：时辰是时柱的地基，猜错代价远大于留空。

    边界按子时跨日处理：23:00—00:59 为子时，之后每两小时一辰。
    """
    if not isinstance(clock_time, str):
        return None
    match = _CLOCK_RE.search(clock_time)
    if match is None:
        return None
    hour = int(match.group(1))
    if not 0 <= hour <= 23:
        return None
    return EARTHLY_BRANCHES[((hour + 1) // 2) % 12]


class ExtrasRule:
    """扩展分析引用：空亡、神煞、纳音、星运。

    这四项在排盘结果里是可选能力。缺失时**不产出空壳事实** ——
    宁可让下游通过 `requires_derived` 检测到缺失并如实降级，
    也不要给模型一个"看起来有内容其实是空"的事实。
    """

    key: ClassVar[str] = "extras"
    label: ClassVar[str] = "扩展分析"
    requires: ClassVar[tuple[str, ...]] = ()
    convention: ClassVar[str | None] = None
    required_capabilities: ClassVar[tuple[str, ...]] = ()
    requires_derived: ClassVar[tuple[str, ...]] = ()

    def run(self, ctx: InferenceContext) -> None:
        view = ctx.view

        kong_wang = view.extras.get("kongWang")
        if isinstance(kong_wang, Mapping) and kong_wang:
            ctx.put(
                make_fact(
                    "kongWang",
                    "空亡（旬空）",
                    dict(kong_wang),
                    source="chart.extras.kongWang",
                    derived=False,
                )
            )

        shen_sha = view.extras.get("shenSha")
        if isinstance(shen_sha, Mapping) and shen_sha:
            ctx.put(
                make_fact(
                    "shenSha",
                    "神煞",
                    dict(shen_sha),
                    source="chart.extras.shenSha",
                    derived=False,
                )
            )

        na_yin = {
            p.role: {"ganZhi": p.gan_zhi, "naYin": p.na_yin}
            for p in view.ordered_pillars
            if p.na_yin
        }
        if len(na_yin) == len(PILLAR_ROLES):
            ctx.put(
                make_fact(
                    "naYin",
                    "四柱纳音",
                    na_yin,
                    source="chart.pillars.*.naYin",
                    derived=False,
                )
            )

        stages = {
            p.role: {"starStage": p.star_stage, "selfStage": p.self_stage}
            for p in view.ordered_pillars
            if p.star_stage
        }
        if len(stages) == len(PILLAR_ROLES):
            ctx.put(
                make_fact(
                    "starStage",
                    "十二长生（星运）",
                    stages,
                    source="chart.pillars.*.starStage",
                    derived=False,
                )
            )


def _num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
