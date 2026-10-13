"""应用层服务：排盘用例编排。

`BaziService` 是整个系统的**唯一门面**。所有接口形态
（REST API、命令行、WorkBuddy Skill、未来的微信小程序后端）
都调用同一个方法，因此行为完全一致，不存在"某个入口算得不一样"的问题。

编排流程：
    0. 农历输入换算为公历（`calendar == "lunar"` 时）
    1. 解析出生地        -> GeoLocation
    2. 处理夏令时        -> 标准时
    3. 组装历法环境      -> CalendarEnv
    4. 四柱定盘          -> PillarBasis
    5. 组装命盘骨架      -> BaziChart
    6. 排大运与流年
    7. 执行分析器插件
    8. 返回聚合根

依赖方向：应用层 -> 领域层。应用层通过构造函数接收基础设施实现
（城市仓储、节气提供者、农历日历、分析器注册表），
默认值在 `create_default_service` 中组装。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import Any

from ..domain.analyzers import AnalyzerRegistry
from ..domain.analyzers.base import AnalysisContext
from ..domain.calculators.context import CalendarEnv
from ..domain.calculators.four_pillars import PillarBasis, compute_four_pillars
from ..domain.calculators.luck_cycle import (
    RECENT_ANNUAL_LOOKBACK,
    RECENT_ANNUAL_SPAN,
    compute_annual_lucks,
    compute_luck_cycles,
)
from ..domain.errors import InvalidBirthInputError
from ..domain.models.chart import BaziChart, CalendarContext
from ..domain.models.pillar import Pillar, PillarRole
from ..domain.models.profile import BirthProfile, GeoLocation
from .dto import CastRequest

__all__ = ["BaziService", "create_default_service"]

# 夏令时解析端口：给定当地标准时与地区代码，返回额外偏移（小时）
DstResolver = Callable[[datetime, str], float]


class BaziService:
    """八字排盘服务门面。"""

    def __init__(
        self,
        city_repository: Any,
        solar_provider: Any,
        analyzer_registry: AnalyzerRegistry,
        dst_resolver: DstResolver | None = None,
        lunar_calendar: Any | None = None,
        today: Callable[[], date] | None = None,
    ) -> None:
        self._cities = city_repository
        self._solar = solar_provider
        self._analyzers = analyzer_registry
        self._dst = dst_resolver or (lambda _moment, _region: 0.0)
        self._lunar = lunar_calendar or _default_lunar_calendar(solar_provider)
        # 「今天」是外界事实，注入进来以便测试固定时间。
        # 唯一用途是给「近期流年窗口」定锚，不影响其余排盘结果。
        self._today = today or date.today

    # ------------------------------------------------------------------ 依赖 --
    @property
    def analyzer_registry(self) -> AnalyzerRegistry:
        return self._analyzers

    @property
    def lunar_calendar(self) -> Any:
        return self._lunar

    # ------------------------------------------------------------------ 用例 --
    def cast(self, request: CastRequest) -> BaziChart:
        """执行一次完整排盘。"""
        # 0. 农历 -> 公历
        moment = self._resolve_birth_time(request)

        # 「近期流年窗口」的锚点。窗口常量只有一份，在领域层
        # （见 `domain/calculators/luck_cycle.py`），调用方不必各自定义。
        now_year = self._today().year

        # 1. 出生地
        location, city = self._cities.resolve(
            city=request.city,
            longitude=request.longitude,
            latitude=request.latitude,
            timezone_offset=request.timezone_offset,
        )
        region = city.dst_region if city is not None else "OTHER"

        # 2. 夏令时
        dst_hours = 0.0
        if request.options.apply_dst:
            dst_hours = self._dst(moment, region)
        standard_time = moment - timedelta(hours=dst_hours)

        # 3. 历法环境
        env = self._build_env()

        # 4. 四柱
        basis = compute_four_pillars(
            clock_time=standard_time,
            longitude=location.longitude,
            timezone_offset=location.timezone_offset,
            env=env,
            options=request.options.to_pillar_options(),
        )

        # 5. 命盘骨架
        chart = self._build_chart(
            request=request,
            moment=moment,
            location=location,
            basis=basis,
            dst_hours=dst_hours,
        )

        # 6. 大运与流年
        self._populate_luck(chart, basis, request, now_year)

        # 7. 分析器
        context = AnalysisContext(
            options={
                "request": request,
                "city": city,
                "location": location,
            }
        )
        keys = request.analyzers
        if keys:
            chart.extras.update(self._analyzers.run_selected(chart, keys, context))
        else:
            chart.extras.update(self._analyzers.run_all(chart, context))

        return chart

    def cast_mapping(self, payload: Mapping[str, Any]) -> BaziChart:
        """从宽松字典执行排盘（接口层统一入口）。"""
        return self.cast(CastRequest.from_mapping(payload))

    def cast_dict(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """排盘并直接返回可 JSON 序列化的字典。"""
        request = CastRequest.from_mapping(payload)
        chart = self.cast(request)
        result = chart.to_dict()
        # 回显的是**生效后的**窗口，而不是原始请求里的空值 ——
        # 调用方据此就能看到排盘实际用了哪一段流年。
        start_year, span = self.resolve_annual_window(request, self._today().year)
        result["input"] = replace(
            request,
            annual_luck_start_year=start_year,
            annual_luck_span=span,
        ).to_dict()
        result["availableAnalyzers"] = list(self._analyzers.available())
        return result

    @staticmethod
    def resolve_annual_window(request: CastRequest, now_year: int) -> tuple[int, int]:
        """把请求里的流年窗口解析为具体值，返回 `(start_year, span)`。

        请求未指定时取**近期流年窗口**（锚在当前年）——这样 Web、小程序与
        解读后端都不必各自维护一份窗口常量，也就不会有「漏改一处、
        那一节静默变空」的故障。显式指定的值原样使用。

        纯函数：`now_year` 由调用方注入，便于测试固定时间。
        """
        start_year = request.annual_luck_start_year
        if start_year is None:
            start_year = now_year - RECENT_ANNUAL_LOOKBACK
        span = request.annual_luck_span
        if span is None:
            span = RECENT_ANNUAL_SPAN
        return start_year, span

    # -------------------------------------------------------------- 农历换算 --
    def _resolve_birth_time(self, request: CastRequest) -> datetime:
        """把请求中的出生信息统一换算为**出生地标准时（公历）**。

        农历生日在此处换算为公历。换算依赖朔与中气，属于历法计算，
        因此放在服务层而不是 DTO 层——DTO 只做语法归一化。
        """
        if request.lunar is None:
            if request.birth_time is None:
                raise InvalidBirthInputError(
                    "缺少出生时间（birthTime）", detail={"field": "birthTime"}
                )
            return request.birth_time

        lunar = request.lunar
        solar_date = self._lunar.to_solar(lunar.to_lunar_date())
        return datetime.combine(
            solar_date, time(lunar.hour, lunar.minute, lunar.second)
        )

    def solar_date_of(self, lunar: Any) -> Any:
        """农历日期 -> 公历日期（供接口层做日期换算预览）。"""
        return self._lunar.to_solar(lunar)

    def lunar_date_of(self, day: Any) -> Any:
        """公历日期 -> 农历日期（供接口层做日期换算预览）。"""
        return self._lunar.to_lunar(day)

    # ------------------------------------------------------------ 内部组装 --
    def _build_env(self) -> CalendarEnv:
        """组装历法环境。

        均时差与节气来自节气提供者；年柱以正月初一为界时所需的
        正月初一日期来自农历日历，二者注入同一份数据源，口径自洽。
        """
        return CalendarEnv(
            terms_of_year=self._solar.terms_of_year,
            equation_of_time_minutes=self._solar.equation_of_time_minutes,
            lunar_new_year_date=self._lunar.new_year_date,
        )

    def _build_chart(
        self,
        request: CastRequest,
        moment: datetime,
        location: GeoLocation,
        basis: PillarBasis,
        dst_hours: float,
    ) -> BaziChart:
        profile = BirthProfile(
            local_time=moment,
            gender=request.gender,
            location=location,
            lunar=self._lunar.to_lunar(moment.date()),
        )

        day_master = basis.day.stem
        pillars: dict[PillarRole, Pillar] = {
            PillarRole.YEAR: Pillar(PillarRole.YEAR, basis.year, day_master),
            PillarRole.MONTH: Pillar(PillarRole.MONTH, basis.month, day_master),
            PillarRole.DAY: Pillar(PillarRole.DAY, basis.day, day_master),
            PillarRole.HOUR: Pillar(PillarRole.HOUR, basis.hour, day_master),
        }

        solar = basis.solar_time
        calendar = CalendarContext(
            clock_time=moment,
            standard_time=basis.solar_time.clock_time,
            true_solar_time=solar.apparent_time,
            utc_time=solar.utc_time,
            longitude_offset_minutes=solar.longitude_offset_minutes,
            equation_of_time_minutes=solar.equation_of_time_minutes,
            dst_offset_hours=dst_hours,
            use_true_solar_time=request.options.use_true_solar_time,
            solar_term=basis.solar_term,
            jie_start_time=basis.jie_start_local,
            next_jie_time=basis.next_jie_local,
            solar_year=basis.solar_year,
            is_late_zi=basis.is_late_zi,
            day_basis_date=basis.day_basis_date,
        )

        return BaziChart(profile=profile, calendar=calendar, pillars=pillars)

    def _populate_luck(
        self,
        chart: BaziChart,
        basis: PillarBasis,
        request: CastRequest,
        now_year: int,
    ) -> None:
        day_master = basis.day.stem

        start, cycles = compute_luck_cycles(
            basis=basis,
            birth_year=chart.profile.local_time.year,
            day_master=day_master,
            is_male=chart.profile.is_male,
            count=request.luck_cycle_count,
        )
        chart.luck_start = start
        chart.luck_cycles = cycles

        start_year, span = self.resolve_annual_window(request, now_year)

        chart.annual_lucks = compute_annual_lucks(
            solar_year=basis.solar_year,
            day_master=day_master,
            span=span,
            start_year=start_year,
        )


def _default_lunar_calendar(solar_provider: Any) -> Any:
    """缺省的农历日历实现。

    复用注入的节气提供者，保证农历与排盘用的是**同一份**节气数据，
    口径不会出现两套。正式装配请见 `create_default_service`；
    本函数只为「直接构造 BaziService」的场景（测试、定制装配）兜底。
    """
    from ..infrastructure.lunar.provider import MeeusLunarCalendar

    return MeeusLunarCalendar(solar_provider.terms_of_year)


def create_default_service(today: Callable[[], date] | None = None) -> BaziService:
    """组合根：在这里完成领域端口与基础设施实现的绑定。

    应用层内部只依赖抽象端口，具体实现全部在本函数中注入，
    因此替换任何一个实现（城市库、节气算法、农历日历、夏令时规则、分析器集合）
    都不需要改动业务代码。

    :param today: 注入「今天」，仅用于给近期流年窗口定锚；缺省取系统日期。
                  测试可传入固定日期，使流年窗口可复现。
    """
    from ..infrastructure.geo.city_repository import default_repository
    from ..infrastructure.geo.dst import dst_offset_hours
    from ..infrastructure.lunar.provider import MeeusLunarCalendar
    from ..infrastructure.solar.provider import MeeusSolarTermProvider

    solar_provider = MeeusSolarTermProvider()
    return BaziService(
        city_repository=default_repository(),
        solar_provider=solar_provider,
        analyzer_registry=AnalyzerRegistry.default(),
        dst_resolver=dst_offset_hours,
        lunar_calendar=MeeusLunarCalendar(solar_provider.terms_of_year),
        today=today,
    )
