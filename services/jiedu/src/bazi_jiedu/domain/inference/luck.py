"""大运与流年。

排盘结果已经算好了起运时刻与大运序列，本模块**只做解读侧的加工**：
把每一步大运的五行与十神组对上喜用神，标出「喜 / 忌 / 平」，
并定位"眼下正走哪一步运"。

定位当前大运靠年份比对（`ctx.now` 注入，便于测试固定时间），
因此结果可复现 —— 这比依赖"运行时的当前时间"要可靠得多。
"""

from __future__ import annotations

from typing import Any, ClassVar

from ..models.evidence import Basis
from .base import InferenceContext, make_fact
from .yong_shen import favorable_element_set

__all__ = ["LuckRule", "ANNUAL_WINDOW_LOOKBACK", "ANNUAL_WINDOW_LOOKAHEAD", "annual_window"]

# 当前年份前后各取几年流年，够用且不啰嗦。
# 数值须与 bazi-paipan 的 RECENT_ANNUAL_LOOKBACK / RECENT_ANNUAL_LOOKAHEAD 一致；
# 仓库根目录 `platform/scripts/check.sh` 会比对两处并在不一致时报错。
ANNUAL_WINDOW_LOOKBACK = 1
ANNUAL_WINDOW_LOOKAHEAD = 4
_UPCOMING_CYCLES = 3


def annual_window(now_year: int) -> tuple[int, int]:
    """解读需要的流年窗口（闭区间）。

    **为什么解读侧仍自持一份**：本服务是独立后端，消费的是任意来源的 chart
    JSON，不能假设"排盘方一定排了近期窗口"——过滤边界必须自成一体
    （见 AD-03：jiedu 与 bazi-paipan 完全解耦，不 import 对方）。

    **但它已不再是必须人工同步的同步点**：bazi-paipan 的排盘接口现在**默认**
    就取这一窗口（`domain/calculators/luck_cycle.py` 的 `RECENT_ANNUAL_*`），
    Web 与小程序也已不再各写一份常量。即便两处数字将来不一致，
    后果也只是本函数的过滤让概览少几年，不会再出现"章节凭空消失、
    接口仍返回 200"那种最难发现的故障。
    仓库根目录 `platform/scripts/check.sh` 会比对两处常量，不一致即报错。

    为什么窗口锚在"当前年"而不是"出生年"：读者关心的是眼下与往后几年。
    自出生年起排 10 个流年，对 1990 年生的人只覆盖到 1999 年，
    与解读窗口毫无交集，`luck.annuals` 于是恒为空。
    """
    return now_year - ANNUAL_WINDOW_LOOKBACK, now_year + ANNUAL_WINDOW_LOOKAHEAD

# 顺逆排法的判定口诀。写在这里而不是拼在字符串里，
# 是为了让"为什么这样排"这条依据本身可读、可复用。
_DIRECTION_REASON: dict[str, str] = {
    "forward": "阳年男命或阴年女命顺排",
    "backward": "阴年男命或阳年女命逆排",
}


class LuckRule:
    """大运走势与近期流年。"""

    key: ClassVar[str] = "luck"
    label: ClassVar[str] = "大运流年"
    requires: ClassVar[tuple[str, ...]] = ("pillars", "yongShen")
    convention: ClassVar[str | None] = "luck.direction_by_gender_year_stem"
    required_capabilities: ClassVar[tuple[str, ...]] = ()
    requires_derived: ClassVar[tuple[str, ...]] = ()

    def run(self, ctx: InferenceContext) -> None:
        view = ctx.view
        if view.luck_start is None and not view.luck_cycles and not view.annual_lucks:
            ctx.skip(self, "排盘结果未提供大运与流年数据")
            return

        produced = False

        if view.luck_start is not None:
            basis: list[Basis] = []
            start = view.luck_start
            if start.description:
                basis.append(
                    Basis(
                        type="起运",
                        holds=True,
                        detail=start.description,
                        source="chart.luckStart.description",
                        convention=self.convention,
                    )
                )
            if start.direction_label:
                basis.append(
                    Basis(
                        type="顺逆",
                        holds=True,
                        detail=(
                            f"大运{start.direction_label}排列 —— "
                            f"{_DIRECTION_REASON.get(start.direction or '', '按年干阴阳与性别定排法')}"
                        ),
                        source="rule:luck.direction",
                        convention=self.convention,
                    )
                )
            ctx.put(
                make_fact(
                    "luck.start",
                    "起运信息",
                    start.to_dict(),
                    source="chart.luckStart",
                    basis=basis,
                    derived=False,
                )
            )
            produced = True

        if view.luck_cycles:
            ctx.put(self._cycles_fact(ctx))
            produced = True

        if view.annual_lucks:
            ctx.put(self._annuals_fact(ctx))
            produced = True

        if not produced:  # pragma: no cover - 与开头的判断互斥
            ctx.skip(self, "大运流年数据不可用")

    # -------------------------------------------------------------- 大运 --
    def _cycles_fact(self, ctx: InferenceContext) -> Any:
        favorable = favorable_element_set(ctx)
        current_year = ctx.now.year
        items: list[dict[str, Any]] = []
        basis: list[Basis] = []

        for cycle in ctx.view.luck_cycles:
            element = cycle.stem_element
            if element and element in favorable:
                verdict, verdict_note = "喜", f"{element}属喜用方向，此运整体助力"
            elif element:
                verdict, verdict_note = "忌", f"{element}属忌神方向，此运需留意消耗与阻力"
            else:
                verdict, verdict_note = "平", "该步大运五行不可判定"
            covers_now = bool(
                cycle.start_year is not None
                and cycle.end_year is not None
                and cycle.start_year <= current_year <= cycle.end_year
            )
            items.append(
                {
                    **cycle.to_dict(),
                    "element": element,
                    "group": cycle.group,
                    "verdict": verdict,
                    "verdictNote": verdict_note,
                    "isCurrent": covers_now,
                }
            )
            if covers_now:
                basis.append(
                    Basis(
                        type="当前大运",
                        holds=True,
                        detail=(
                            f"{current_year} 年正走第 {cycle.index} 步大运 "
                            f"{cycle.gan_zhi}（{cycle.ten_god or '十神不明'}），"
                            f"虚岁 {cycle.start_age}—{cycle.end_age}，{verdict_note}"
                        ),
                        source="rule:luck.current",
                        convention=self.convention,
                    )
                )

        if not any(item["isCurrent"] for item in items):
            basis.append(
                Basis(
                    type="当前大运",
                    holds=False,
                    detail=(
                        f"{current_year} 年未落在已排出的任一步大运区间内"
                        f"（可能超出排盘时指定的大运步数）"
                    ),
                    source="rule:luck.current",
                    convention=self.convention,
                )
            )

        current = next((i for i in items if i["isCurrent"]), None)
        upcoming = self._upcoming(items, current)

        return make_fact(
            "luck.cycles",
            "大运走势",
            {
                "items": items,
                "current": current,
                "upcoming": upcoming,
                "currentYear": current_year,
            },
            source="luck.cycles",
            basis=basis,
            convention=self.convention,
        )

    @staticmethod
    def _upcoming(items: list[dict[str, Any]], current: dict[str, Any] | None) -> list[dict[str, Any]]:
        if current is None:
            return items[:_UPCOMING_CYCLES]
        start = items.index(current)
        return items[start + 1 : start + 1 + _UPCOMING_CYCLES]

    # -------------------------------------------------------------- 流年 --
    def _annuals_fact(self, ctx: InferenceContext) -> Any:
        favorable = favorable_element_set(ctx)
        current_year = ctx.now.year
        low, high = annual_window(current_year)

        items: list[dict[str, Any]] = []
        for annual in ctx.view.annual_lucks:
            if not low <= annual.year <= high:
                continue
            element = _stem_element(annual.gan_zhi)
            verdict = "喜" if element and element in favorable else ("忌" if element else "平")
            items.append(
                {
                    **annual.to_dict(),
                    "element": element,
                    "verdict": verdict,
                    "isCurrent": annual.year == current_year,
                }
            )

        items.sort(key=lambda item: item["year"])
        basis = [
            Basis(
                type="流年区间",
                holds=bool(items),
                detail=(
                    f"取 {low}—{high} 年共 {len(items)} 个流年做概览（仅作趋势参考，不逐年断言吉凶）"
                    if items
                    else (
                        f"排盘结果的流年序列未覆盖 {low}—{high} 年区间。"
                        f"新版排盘默认即取近期窗口，出现这种情况通常是该 chart 由"
                        f"旧版排盘产出（自出生年起排 10 个）或显式指定了别的窗口 —— "
                        f"请用当前版本的排盘接口重新排盘；确需显式指定时，"
                        f"CLI 用 `--annual-start`、HTTP 用 annualLuckStartYear。"
                    )
                ),
                source="rule:luck.annuals",
                convention=self.convention,
            )
        ]
        return make_fact(
            "luck.annuals",
            "近期流年概览",
            {"items": items, "range": [low, high], "currentYear": current_year},
            source="luck.annuals",
            basis=basis,
            convention=self.convention,
            # 一条流年都没有时，这条事实是"有壳无内容"。声明出来，
            # 让预检把依赖它的章节（如趣味集的流年趋势）判为不可用，
            # 而不是产出一节看起来正常、实际没有任何依据的内容。
            usable=bool(items),
        )


def _stem_element(gan_zhi: str) -> str | None:
    from ..constants import ELEMENT_OF_STEM

    return ELEMENT_OF_STEM.get(gan_zhi[:1]) if gan_zhi else None
