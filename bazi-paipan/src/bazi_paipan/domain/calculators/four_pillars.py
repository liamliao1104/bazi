"""四柱（年月日时）排盘算法。

排盘四步：
    1. 时柱 —— 由真太阳时的"小时"定地支，由日干用「五鼠遁」定天干
    2. 日柱 —— 由真太阳时的"日期"换算儒略日数，按六十甲子循环定位
    3. 月柱 —— 由出生时刻落在哪个「节」区间内定地支，由年干用「五虎遁」定天干
    4. 年柱 —— 以立春为界确定干支年，再按六十甲子循环定位

关键口径（均可在 `PillarOptions` 中调整）：
    - 一律在**真太阳时**时间轴上判定，而不是墙上时钟
    - 交节时刻同步投影到同一真太阳时时间轴后比较
    - 23:00 之后日柱进位（晚子时派）

历法数据（节气时刻、均时差）通过 `CalendarEnv` 注入，
本模块不依赖任何天文算法或数据表实现。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..calendar.julian import julian_day_number
from ..calendar.ports import SolarTermEvent
from ..calendar.solar_time import ApparentSolarTime, normalize_birth_time
from ..constants import JIE_APPROX_MONTH
from ..models.gan_zhi import GanZhi
from .context import CalendarEnv, PillarOptions

__all__ = [
    "PillarBasis",
    "compute_four_pillars",
    "year_ganzhi_index",
    "day_ganzhi_index",
    "hour_branch_of",
    "JIE_BRANCH_OF_TERM",
]

# 「节」名 -> 该节开启的月令地支序号
JIE_BRANCH_OF_TERM: dict[str, int] = {
    "立春": 2, "惊蛰": 3, "清明": 4, "立夏": 5, "芒种": 6, "小暑": 7,
    "立秋": 8, "白露": 9, "寒露": 10, "立冬": 11, "大雪": 0, "小寒": 1,
}

# 日柱基准常数：儒略日数 JDN 加上该偏移后对 60 取模即为日干支序号。
# 校验：1900-01-01（JDN 2415021）为甲戌日，序号 10；
#      2000-01-01（JDN 2451545）为戊午日，序号 54。
_DAY_PILLAR_OFFSET: int = 49

# 年柱基准：公元 4 年为甲子年
_YEAR_PILLAR_EPOCH: int = 4


# --------------------------------------------------------------------------- #
# 基础换算
# --------------------------------------------------------------------------- #

def year_ganzhi_index(solar_year: int) -> int:
    """干支纪年序号（0 = 甲子）。

    校验：1984 -> 0（甲子）、2024 -> 40（甲辰）。
    """
    return (solar_year - _YEAR_PILLAR_EPOCH) % 60


def day_ganzhi_index(day: datetime) -> int:
    """日干支序号（0 = 甲子）。"""
    return (julian_day_number(day.year, day.month, day.day) + _DAY_PILLAR_OFFSET) % 60


def hour_branch_of(hour: int) -> int:
    """小时 -> 时柱地支序号。

    子时跨 23:00—00:59，因此 (hour + 1) // 2 对 12 取模即可：
        23, 0 -> 子(0)；1, 2 -> 丑(1)；……；21, 22 -> 亥(11)
    """
    return ((hour + 1) // 2) % 12


def month_stem_of(year_stem: int, month_branch: int) -> int:
    """五虎遁：由年干与月支推月干。

    口诀：甲己之年丙作首，乙庚之岁戊为头，丙辛必定寻庚起，
          丁壬壬位顺行流，若言戊癸何方发，甲寅之上好追求。

    注意：月支序号自寅(2)起，经亥(11)后回绕到子(0)、丑(1)，
    因此必须以 12 为模取「距寅月的月序」，否则子月、丑月会算错。
    """
    # 年干 -> 寅月天干：甲己起丙(2)，乙庚起戊(4)，丙辛起庚(6)，丁壬起壬(8)，戊癸起甲(0)
    first_month_stem = (year_stem % 5) * 2 + 2
    offset = (month_branch - 2) % 12   # 距寅月的月序，寅月为 0
    return (first_month_stem + offset) % 10


def hour_stem_of(day_stem: int, hour_branch: int) -> int:
    """五鼠遁：由日干与时支推时干。

    口诀：甲己还加甲，乙庚丙作初，丙辛从戊起，丁壬庚子居，戊癸何方发，壬子是真途。
    """
    first_hour_stem = (day_stem % 5) * 2  # 子时天干
    return (first_hour_stem + hour_branch) % 10


# --------------------------------------------------------------------------- #
# 结果容器
# --------------------------------------------------------------------------- #

@dataclass(frozen=True, slots=True)
class PillarBasis:
    """四柱计算结果及其判定依据，保留中间量便于展示与排错。"""

    solar_time: ApparentSolarTime
    year: GanZhi
    month: GanZhi
    day: GanZhi
    hour: GanZhi
    solar_year: int                     # 以立春为界的天文年
    solar_term: str                     # 出生时刻所属的「节」（月令之始）
    jie_start: datetime                 # 本节交节时刻（排盘时间轴），逆行起运基准
    next_jie: datetime                  # 下一节交节时刻（排盘时间轴），顺行起运基准
    jie_start_local: datetime           # 本节交节时刻（出生地标准时，供展示）
    next_jie_local: datetime            # 下一节交节时刻（出生地标准时，供展示）
    day_basis_date: datetime            # 日柱所用的日期（已处理晚子时）
    is_late_zi: bool                    # 是否属于晚子时

    @property
    def basis_time(self) -> datetime:
        """排盘所依据的时间轴时刻（真太阳时；未启用时为标准时）。"""
        return self.solar_time.apparent_time

    @property
    def month_order_index(self) -> int:
        """月令序号，寅月 = 0。"""
        return (self.month.branch - 2) % 12


# --------------------------------------------------------------------------- #
# 主算法
# --------------------------------------------------------------------------- #

def compute_four_pillars(
    clock_time: datetime,
    longitude: float,
    timezone_offset: float,
    env: CalendarEnv,
    options: PillarOptions | None = None,
) -> PillarBasis:
    """计算四柱。

    :param clock_time: 出生地标准时（墙上时钟，naive）
    :param longitude: 出生地经度，东经为正
    :param timezone_offset: 出生地标准时区偏移（小时）
    :param env: 历法数据环境
    :param options: 排盘口径
    """
    options = options or PillarOptions()

    # ---- 1. 时间归一化 ---------------------------------------------------- #
    birth_utc = clock_time - timedelta(hours=timezone_offset)
    eot_birth = env.equation_of_time_minutes(birth_utc) if options.use_true_solar_time else 0.0

    if options.use_true_solar_time:
        solar_time = normalize_birth_time(
            clock_time=clock_time,
            longitude=longitude,
            timezone_offset=timezone_offset,
            equation_of_time_minutes=eot_birth,
        )
    else:
        # 关闭真太阳时：经度与均时差修正均置零，排盘直接以墙上时钟为准
        solar_time = ApparentSolarTime(
            clock_time=clock_time,
            utc_time=birth_utc,
            apparent_time=clock_time,
            longitude_offset_minutes=0.0,
            equation_of_time_minutes=0.0,
        )

    # 排盘所依据的时间轴
    basis_time = solar_time.apparent_time

    # ---- 2. 交节时刻投影到同一时间轴 -------------------------------------- #
    def to_work_timeline(instant_utc: datetime) -> datetime:
        """把 UTC 绝对时刻投影到出生地的真太阳时时间轴。"""
        if not options.use_true_solar_time:
            return instant_utc + timedelta(hours=timezone_offset)
        offset_minutes = longitude * 4.0 + env.equation_of_time_minutes(instant_utc)
        return instant_utc + timedelta(minutes=offset_minutes)

    def to_local(instant_utc: datetime) -> datetime:
        return instant_utc + timedelta(hours=timezone_offset)

    jie_events = _collect_jie_events(basis_time, env, to_work_timeline)

    # ---- 3. 定月令 -------------------------------------------------------- #
    current_jie, next_jie = _locate_jie(basis_time, jie_events)
    month_branch = JIE_BRANCH_OF_TERM[current_jie[1].name]

    # ---- 4. 定天文年（默认立春为界）---------------------------------------- #
    solar_year = _solar_year_of(basis_time, jie_events, clock_time.year, options, env)

    # ---- 5. 年柱、月柱 ---------------------------------------------------- #
    year_index = year_ganzhi_index(solar_year)
    year_gz = GanZhi.from_index(year_index)
    month_gz = GanZhi(
        stem=month_stem_of(year_gz.stem, month_branch),
        branch=month_branch,
    )

    # ---- 6. 日柱 ---------------------------------------------------------- #
    day_date, is_late_zi = _day_basis_date(basis_time, options)
    day_index = day_ganzhi_index(day_date)
    day_gz = GanZhi.from_index(day_index)

    # ---- 7. 时柱 ---------------------------------------------------------- #
    hour_branch = hour_branch_of(basis_time.hour)
    hour_gz = GanZhi(
        stem=hour_stem_of(day_gz.stem, hour_branch),
        branch=hour_branch,
    )

    return PillarBasis(
        solar_time=solar_time,
        year=year_gz,
        month=month_gz,
        day=day_gz,
        hour=hour_gz,
        solar_year=solar_year,
        solar_term=current_jie[1].name,
        jie_start=current_jie[0],
        next_jie=next_jie[0],
        jie_start_local=to_local(current_jie[1].instant_utc),
        next_jie_local=to_local(next_jie[1].instant_utc),
        day_basis_date=day_date,
        is_late_zi=is_late_zi,
    )


# --------------------------------------------------------------------------- #
# 内部工具
# --------------------------------------------------------------------------- #

def _collect_jie_events(
    basis_time: datetime,
    env: CalendarEnv,
    to_work_timeline: Callable[[datetime], datetime],
) -> list[tuple[datetime, SolarTermEvent]]:
    """收集出生时刻前后各两年的「节」，并投影到排盘时间轴。"""
    year = basis_time.year
    events: dict[str, SolarTermEvent] = {}
    for y in (year - 2, year - 1, year, year + 1, year + 2):
        for event in env.terms_of_year(y):
            if event.name in JIE_APPROX_MONTH:
                key = f"{y}-{event.name}"
                events[key] = event

    projected = [
        (to_work_timeline(event.instant_utc), event) for event in events.values()
    ]
    projected.sort(key=lambda item: item[0])
    return projected


def _locate_jie(
    basis_time: datetime,
    jie_events: list[tuple[datetime, SolarTermEvent]],
) -> tuple[tuple[datetime, SolarTermEvent], tuple[datetime, SolarTermEvent]]:
    """定位出生时刻所属的「节」区间，返回 (当前节, 下一个节)。"""
    current = None
    for index, item in enumerate(jie_events):
        if item[0] <= basis_time:
            current = index
        else:
            break

    if current is None:
        # 理论上不会发生（已取前后两年），保险起见退回首个区间
        return jie_events[0], jie_events[1]

    if current + 1 >= len(jie_events):
        raise ValueError("节气序列不足，无法确定下一个交节点")

    return jie_events[current], jie_events[current + 1]


def _solar_year_of(
    basis_time: datetime,
    jie_events: list[tuple[datetime, SolarTermEvent]],
    calendar_year: int,
    options: PillarOptions | None = None,
    env: CalendarEnv | None = None,
) -> int:
    """确定干支年，分界依据由 `PillarOptions.year_boundary` 决定。

    以立春为界（默认，八字正统）：
        立春之前的出生时刻归属上一年。

    以农历正月初一为界（生肖纪年国标 GB/T 33661-2017）：
        按**日**比较——正月初一当日及以后即属新年。
        这里刻意用日期而非时刻：日柱本就按「日」判定（另有晚子时进位规则），
        年柱沿用同一粒度可避免"子时前后跨年"的口径分裂；
        且该差异只影响出生在正月初一当日、且真太阳时与标准时跨日的情形。
    """
    if options is not None and options.year_boundary == "lunar_new_year":
        if env is None or env.lunar_new_year_date is None:
            raise ValueError("年柱以正月初一为界需要农历日历，但当前未注入")
        new_year = env.lunar_new_year_date(calendar_year)
        return calendar_year if basis_time.date() >= new_year else calendar_year - 1

    lichun_candidates = [
        (ts, ev) for ts, ev in jie_events
        if ev.name == "立春" and ev.year == calendar_year
    ]
    if not lichun_candidates:
        # 退化处理：按日期粗判（2 月 4 日前算上一年）
        return calendar_year - 1 if (basis_time.month, basis_time.day) < (2, 4) else calendar_year

    lichun_ts = lichun_candidates[0][0]
    return calendar_year if basis_time >= lichun_ts else calendar_year - 1


def _day_basis_date(basis_time: datetime, options: PillarOptions) -> tuple[datetime, bool]:
    """确定日柱所依据的日期，处理晚子时归属。"""
    is_late_zi = basis_time.hour >= 23
    if is_late_zi and options.late_zi_next_day:
        return basis_time + timedelta(days=1), True
    return basis_time, is_late_zi
