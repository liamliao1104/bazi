"""应用层数据传输对象（DTO）。

DTO 承担两个职责：
    1. **输入归一化**：把 Web / 小程序 / CLI / Skill 传来的宽松数据
       （各种日期格式、性别的多种写法、香港台湾城市名等）统一为标准结构
    2. **选项解析**：把排盘口径选项从外部传入的字典映射为领域对象

这一层刻意不引入 pydantic 等依赖，保持应用层可被任何运行时直接调用。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, Final

from ..domain.calculators.context import PillarOptions
from ..domain.calendar.lunar import LunarDate
from ..domain.constants import MALE, SUPPORTED_DATE_RANGE
from ..domain.errors import InvalidBirthInputError, UnsupportedDateRangeError
from ..domain.models.profile import CALENDAR_LUNAR, CALENDAR_SOLAR, normalize_gender

__all__ = [
    "CastOptions",
    "CastRequest",
    "LunarInput",
    "parse_datetime",
    "parse_lunar_input",
    "SUPPORTED_DATE_RANGE",
]

# 历法引擎的可靠适用区间（受 ΔT 数据表与 VSOP87 截断范围约束），
# 定义在领域常量中，此处仅是转发，保持既有导入路径不变。

# 视为「假」的字符串取值。HTTP query 参数天然是字符串，
# 若直接当真值使用，`?lateZiNextDay=false` 会因为非空字符串为真而失效。
_FALSE_TOKENS: Final[frozenset[str]] = frozenset(
    {"false", "0", "no", "n", "off", "none", "null", ""}
)

# 允许平铺在请求顶层（而非 options 子对象内）的排盘选项键 -> 内部规范键名。
# GET /v1/charts/preview 的参数都在顶层，必须一并识别。
# 映射到**规范键**很关键：否则 useTrueSolarTime 与 use_true_solar_time 会被
# 当成两个独立的项，后写入者覆盖前者，子对象优先级就失效了。
_OPTION_ALIASES: Final[dict[str, str]] = {
    "useTrueSolarTime": "use_true_solar_time",
    "trueSolarTime": "use_true_solar_time",
    "use_true_solar_time": "use_true_solar_time",
    "lateZiNextDay": "late_zi_next_day",
    "late_zi_next_day": "late_zi_next_day",
    "yearBoundary": "year_boundary",
    "year_boundary": "year_boundary",
    "applyDst": "apply_dst",
    "apply_dst": "apply_dst",
}

_DATETIME_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})[ T](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?$"), "ymdhms"),
    (re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})[ T](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?$"), "ymdhms"),
    (re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日\s*(\d{1,2})[时:点](\d{1,2})?分?$"), "ymdhms"),
    (re.compile(r"^(\d{4})(\d{2})(\d{2})[ T]?(\d{2})(\d{2})(\d{2})?$"), "ymdhms"),
    (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$"), "ymd"),
    (re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$"), "ymd"),
)


def parse_datetime(value: Any) -> datetime:
    """把多种写法的出生日期时间解析为 `datetime`。

    支持：
        1990-05-20 14:30 / 1990-05-20T14:30:00 / 1990/5/20 14:30
        1990年5月20日14时30分 / 19900520143000 / 1990-05-20
    """
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise InvalidBirthInputError(
            f"无法解析的出生时间类型: {type(value).__name__}",
            detail={"field": "birthTime", "value": str(value)},
        )

    text = value.strip()
    if not text:
        raise InvalidBirthInputError("出生时间不能为空", detail={"field": "birthTime"})

    for pattern, kind in _DATETIME_PATTERNS:
        matched = pattern.match(text)
        if not matched:
            continue
        groups = [g for g in matched.groups() if g is not None]
        numbers = [int(g) for g in groups]
        if kind == "ymd":
            numbers += [0, 0, 0]
        elif len(numbers) == 5:
            numbers += [0]
        year, month, day, hour, minute, second = numbers[:6]
        return _build_datetime(year, month, day, hour, minute, second)

    raise InvalidBirthInputError(
        f"无法解析的出生时间格式: {value!r}",
        detail={"field": "birthTime", "value": value},
    )


def _build_datetime(year: int, month: int, day: int, hour: int, minute: int, second: int) -> datetime:
    if not SUPPORTED_DATE_RANGE[0] <= year <= SUPPORTED_DATE_RANGE[1]:
        raise InvalidBirthInputError(
            f"出生年份 {year} 超出支持区间 {SUPPORTED_DATE_RANGE[0]}—{SUPPORTED_DATE_RANGE[1]}",
            detail={"field": "birthTime", "year": year},
        )
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError as exc:
        raise InvalidBirthInputError(
            f"非法的日期时间: {exc}", detail={"field": "birthTime"}
        ) from exc


@dataclass(frozen=True, slots=True)
class LunarInput:
    """农历生日输入。

    农历月存在「闰」的区分，因此 (2023, 2) 与 (2023, 2, 闰) 是两个不同的月，
    `is_leap_month` 是定位月份所必需的维度，不能由年月日推导。
    """

    year: int
    month: int
    day: int
    is_leap_month: bool = False
    hour: int = 0
    minute: int = 0
    second: int = 0

    def to_lunar_date(self) -> LunarDate:
        """转为领域层日期对象（不含时刻）。"""
        return LunarDate(
            year=self.year,
            month=self.month,
            day=self.day,
            is_leap_month=self.is_leap_month,
        )

    @property
    def month_name(self) -> str:
        return self.to_lunar_date().month_name

    @property
    def day_name(self) -> str:
        return self.to_lunar_date().day_name

    @property
    def time_text(self) -> str:
        base = f"{self.hour:02d}:{self.minute:02d}"
        return f"{base}:{self.second:02d}" if self.second else base

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.to_lunar_date().to_dict(),
            "time": self.time_text,
            "hour": self.hour,
            "minute": self.minute,
        }

    def __str__(self) -> str:
        return f"{self.to_lunar_date()} {self.time_text}"


# 农历月名的中文写法（正、冬、腊等习惯用字一并支持）
_LUNAR_MONTH_NAMES: Final[dict[str, int]] = {
    "正": 1, "元": 1, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
    "七": 7, "八": 8, "九": 9, "十": 10, "冬": 11, "十一": 11, "腊": 12, "十二": 12,
}

# 农历日名的中文写法。农历日名是「初X / 十X / 廿X / 三十」的固定格式，
# 与公历数字写法无关，因此需要单独的表。
_LUNAR_DAY_NAMES: Final[dict[str, int]] = {
    **{f"初{d}": i for i, d in enumerate("一二三四五六七八九十", start=1)},
    "十": 10,
    **{f"十{d}": i for i, d in enumerate("一二三四五六七八九", start=11)},
    "二十": 20,
    **{f"二十{d}": i for i, d in enumerate("一二三四五六七八九", start=21)},
    **{f"廿{d}": i for i, d in enumerate("一二三四五六七八九", start=21)},
    "三十": 30,
}

# 中文写法：1990年四月廿六 14:30 / 1990年闰四月廿六 / 1990年正月初一
# 「闰」只出现在月名前（闰四月），因此紧跟在「年」之后匹配。
_LUNAR_TEXT_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^(?P<year>\d{3,4})\s*年\s*(?P<leap>闰)?\s*"
    r"(?P<month>[正元一二三四五六七八九十冬腊]{1,3})\s*月\s*"
    r"(?P<day>初[一二三四五六七八九十]|二十[一二三四五六七八九]?|廿[一二三四五六七八九]|"
    r"十[一二三四五六七八九]?|三十)\s*(?P<rest>.*)$"
)

# 数字写法：1990-04-26 14:30 / 1990/4/26 / 1990年4月26日14时30分
# 注意：此处不校验「公历月长」，因为农历二月的三十日是合法日期，
# 而公历 2 月 30 日并不存在，直接复用公历解析器会误判。
_LUNAR_NUMERIC_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^(?P<year>\d{3,4})\s*[-/.年]\s*(?P<month>\d{1,2})\s*[-/.月]\s*"
    r"(?P<day>\d{1,2})\s*[日号]?\s*(?P<rest>.*)$"
)

# 紧凑写法：19900426143000
_LUNAR_COMPACT_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^(?P<year>\d{4})(?P<month>\d{2})(?P<day>\d{2})(?P<rest>\d{4,6})?$"
)

# 时间片段：14:30 / 14时30分 / 14:30:00 / T14:30
_TIME_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^[T\s]*(?P<hour>\d{1,2})\s*(?:[:时点]\s*(?P<minute>\d{1,2})\s*分?"
    r"(?:\s*[:分]\s*(?P<second>\d{1,2})\s*秒?)?)?\s*$"
)


def parse_lunar_input(data: Mapping[str, Any]) -> LunarInput | None:
    """从宽松输入中解析农历生日，解析不能则返回 None。

    支持三种写法（优先级由高到低）：

        1. 拆分字段：lunarYear / lunarMonth / lunarDay，闰月用
           lunarLeapMonth（或 leapMonth / isLeapMonth）标明；
           时刻取自 lunarHour / lunarMinute 或顶层 hour / minute
        2. 中文写法：birthTime = "1990年四月廿六 14:30"，
           "闰四月" 中的「闰」字即表示闰月
        3. 数字写法：birthTime = "1990-04-26 14:30"，
           年月日按**农历**解读，闰月须由 lunarLeapMonth 显式指明

    之所以把「闰月」做成独立维度而不是塞进日期字符串，是因为
    农历月份本身就有重名（四月与闰四月），仅凭年月日无法唯一定位。
    """
    get = _dual_getter(data)
    leap = _opt_bool(get("lunarLeapMonth", "leapMonth", "isLeapMonth", "leap") or False)
    raw = get("birthTime", "birth_time", "birthday", "datetime", "date")

    # 1) 拆分字段写法
    year = get("lunarYear")
    if year is not None:
        month = get("lunarMonth", "month")
        day = get("lunarDay", "day")
        if month is None or day is None:
            raise InvalidBirthInputError(
                "农历输入需同时提供年、月、日（lunarYear/lunarMonth/lunarDay）",
                detail={"field": "calendar"},
            )
        hour, minute, second = _parse_time_fields(get, raw)
        return _build_lunar_input(year, month, day, leap, hour, minute, second)

    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()

    # 2) 中文写法
    matched = _LUNAR_TEXT_PATTERN.match(text)
    if matched:
        month_text = matched.group("month")
        month = _LUNAR_MONTH_NAMES.get(month_text)
        if month is None:
            raise InvalidBirthInputError(
                f"无法识别的农历月份: {month_text!r}", detail={"field": "calendar"}
            )
        day_text = matched.group("day")
        day = _LUNAR_DAY_NAMES.get(day_text)
        if day is None:
            raise InvalidBirthInputError(
                f"无法识别的农历日期: {day_text!r}", detail={"field": "calendar"}
            )
        hour, minute, second = _parse_time_text(matched.group("rest"))
        return _build_lunar_input(
            matched.group("year"), month, day,
            leap or bool(matched.group("leap")), hour, minute, second,
        )

    # 3) 数字写法（含紧凑写法）
    for pattern in (_LUNAR_COMPACT_PATTERN, _LUNAR_NUMERIC_PATTERN):
        matched = pattern.match(text)
        if not matched:
            continue
        rest = matched.group("rest") or ""
        if pattern is _LUNAR_COMPACT_PATTERN:
            hour, minute, second = _parse_time_digits(rest)
        else:
            hour, minute, second = _parse_time_text(rest)
        return _build_lunar_input(
            matched.group("year"), matched.group("month"), matched.group("day"),
            leap, hour, minute, second,
        )

    raise InvalidBirthInputError(
        f"无法解析的农历日期格式: {text!r}，"
        "支持 1990年四月廿六 / 1990-04-26 / 19900426 等写法",
        detail={"field": "birthTime", "value": text},
    )


def _build_lunar_input(
    year: Any, month: Any, day: Any, leap: bool,
    hour: int, minute: int, second: int,
) -> LunarInput:
    """校验数值范围并构造 `LunarInput`。

    这里只做**范围**校验（月 1—12、日 1—30、年 1900—2100）；
    「该年是否有这个月」「该月是否有三十」属于历法问题，
    需要朔与中气数据才能判定，由服务层的农历日历给出精确报错。
    """
    try:
        parsed = (int(year), int(month), int(day))
    except (TypeError, ValueError) as exc:
        raise InvalidBirthInputError(
            f"农历年月日必须是整数: {year!r}/{month!r}/{day!r}",
            detail={"field": "calendar"},
        ) from exc

    year_value, month_value, day_value = parsed
    low, high = SUPPORTED_DATE_RANGE
    if not low <= year_value <= high:
        raise UnsupportedDateRangeError(
            f"农历年份 {year_value} 超出支持区间 {low}—{high}",
            detail={"field": "calendar", "lunarYear": year_value},
        )
    if not 1 <= month_value <= 12:
        raise InvalidBirthInputError(
            f"农历月份必须在 1—12 之间，收到 {month_value}",
            detail={"field": "calendar", "lunarMonth": month_value},
        )
    if not 1 <= day_value <= 30:
        raise InvalidBirthInputError(
            f"农历日期必须在 1—30 之间，收到 {day_value}",
            detail={"field": "calendar", "lunarDay": day_value},
        )
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise InvalidBirthInputError(
            f"非法的时间: {hour}:{minute}:{second}", detail={"field": "birthTime"}
        )

    return LunarInput(
        year=year_value,
        month=month_value,
        day=day_value,
        is_leap_month=bool(leap),
        hour=hour,
        minute=minute,
        second=second,
    )


def _parse_time_text(text: str) -> tuple[int, int, int]:
    """解析时间片段（"14:30" / "14时30分" / "T14:30:00"），缺省为 0 时 0 分。"""
    if not text or not text.strip():
        return 0, 0, 0
    matched = _TIME_PATTERN.match(text)
    if not matched:
        raise InvalidBirthInputError(
            f"无法解析的时间: {text!r}", detail={"field": "birthTime", "value": text}
        )
    return (
        int(matched.group("hour")),
        int(matched.group("minute") or 0),
        int(matched.group("second") or 0),
    )


def _parse_time_digits(text: str) -> tuple[int, int, int]:
    """解析紧凑写法的时刻部分（"1430" / "143000"），缺省为 0 时 0 分。"""
    if not text:
        return 0, 0, 0
    if len(text) not in (4, 6) or not text.isdigit():
        raise InvalidBirthInputError(
            f"无法解析的时间: {text!r}", detail={"field": "birthTime", "value": text}
        )
    return int(text[:2]), int(text[2:4]), int(text[4:6]) if len(text) == 6 else 0


def _parse_time_fields(get: Callable[..., Any], raw: Any) -> tuple[int, int, int]:
    """从拆分字段中取时刻：优先 lunarHour/hour，其次独立的 birthTime 时间串。"""
    hour = get("lunarHour", "hour")
    if hour is not None:
        return (
            int(hour),
            int(get("lunarMinute", "minute") or 0),
            int(get("lunarSecond", "second") or 0),
        )
    if isinstance(raw, str) and raw.strip():
        return _parse_time_text(raw)
    return 0, 0, 0


@dataclass(frozen=True, slots=True)
class CastOptions:
    """排盘选项（对外暴露的稳定契约）。"""

    use_true_solar_time: bool = True
    late_zi_next_day: bool = True
    year_boundary: str = "lichun"
    apply_dst: bool = True

    # 这三个字段是布尔量，来自 HTTP query 时必须做字符串归一化。
    # 用 ClassVar 声明，避免被 dataclass 当成字段。
    _BOOLEAN_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {"use_true_solar_time", "late_zi_next_day", "apply_dst"}
    )

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> CastOptions:
        if not data:
            return cls()
        aliases = {
            "useTrueSolarTime": "use_true_solar_time",
            "trueSolarTime": "use_true_solar_time",
            "lateZiNextDay": "late_zi_next_day",
            "yearBoundary": "year_boundary",
            "applyDst": "apply_dst",
        }
        kwargs: dict[str, Any] = {}
        for key, value in data.items():
            normalized = aliases.get(key, key)
            if normalized not in cls.__dataclass_fields__ or value is None:
                continue
            if normalized in cls._BOOLEAN_FIELDS:
                kwargs[normalized] = _opt_bool(value)
            else:
                kwargs[normalized] = value
        return cls(**kwargs)

    def to_pillar_options(self) -> PillarOptions:
        return PillarOptions(
            use_true_solar_time=self.use_true_solar_time,
            late_zi_next_day=self.late_zi_next_day,
            year_boundary=self.year_boundary,
        )


@dataclass(frozen=True, slots=True)
class CastRequest:
    """排盘请求（应用层统一输入结构）。

    `birth_time` 与 `lunar` 二选一：

        公历输入  birth_time 有值，lunar 为 None
        农历输入  lunar 有值，birth_time 为 None

    之所以不让 DTO 直接把农历换算成公历，是因为换算需要朔与中气的
    天文数据——那属于领域/基础设施层的职责。DTO 只做**语法归一化**，
    历法换算由服务层完成（见 `BaziService.cast`）。
    """

    birth_time: datetime | None = None      # 公历出生时刻（出生地墙上时钟）
    gender: str = MALE
    city: str | None = None
    longitude: float | None = None
    latitude: float | None = None
    timezone_offset: float | None = None
    calendar: str = CALENDAR_SOLAR
    lunar: LunarInput | None = None         # 农历出生日期（calendar == "lunar" 时必填）
    options: CastOptions = field(default_factory=CastOptions)
    analyzers: tuple[str, ...] | None = None      # None 表示执行全部
    luck_cycle_count: int = 10
    # 流年窗口：两者都留 None 表示「按近期流年窗口」，由服务层补齐（见
    # BaziService._resolve_annual_window）。显式给值则原样使用。
    annual_luck_span: int | None = None
    annual_luck_start_year: int | None = None
    include_raw_input: bool = True

    @property
    def is_lunar(self) -> bool:
        return self.lunar is not None

    # ------------------------------------------------------------ 解析入口 --
    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> CastRequest:
        """从宽松字典构造请求。键名同时支持小驼峰与下划线。"""
        get = _dual_getter(data)

        calendar = str(get("calendar", "calendarType") or CALENDAR_SOLAR).lower()
        if calendar not in (CALENDAR_SOLAR, CALENDAR_LUNAR):
            raise InvalidBirthInputError(
                f"不支持的历法类型: {calendar!r}", detail={"field": "calendar"}
            )

        birth_time: datetime | None = None
        lunar: LunarInput | None = None

        if calendar == CALENDAR_LUNAR:
            lunar = parse_lunar_input(data)
            if lunar is None:
                raise InvalidBirthInputError(
                    "缺少农历出生日期，请提供 lunarYear/lunarMonth/lunarDay "
                    "或形如「1990年四月廿六 14:30」的 birthTime",
                    detail={"field": "birthTime"},
                )
        else:
            raw_time = get("birthTime", "birth_time", "birthday", "datetime", "date")
            if raw_time is None:
                # 兼容拆分字段写法
                year = get("year")
                if year is not None:
                    raw_time = datetime(
                        int(year),
                        int(get("month") or 1),
                        int(get("day") or 1),
                        int(get("hour") or 0),
                        int(get("minute") or 0),
                    )
            if raw_time is None:
                raise InvalidBirthInputError(
                    "缺少出生时间（birthTime）", detail={"field": "birthTime"}
                )
            birth_time = parse_datetime(raw_time)

        gender_raw = get("gender", "sex")
        if gender_raw is None:
            raise InvalidBirthInputError("缺少性别（gender）", detail={"field": "gender"})

        analyzers = get("analyzers", "analyze")
        if isinstance(analyzers, str):
            analyzers = tuple(a.strip() for a in analyzers.split(",") if a.strip())
        elif isinstance(analyzers, Sequence):
            analyzers = tuple(str(a) for a in analyzers)
        else:
            analyzers = None

        return cls(
            birth_time=birth_time,
            gender=normalize_gender(gender_raw),
            city=_opt_str(get("city", "birthCity", "birthPlace", "place", "location")),
            longitude=_opt_float(get("longitude", "lng", "lon")),
            latitude=_opt_float(get("latitude", "lat")),
            timezone_offset=_opt_float(get("timezoneOffset", "timezone", "tz")),
            calendar=calendar,
            lunar=lunar,
            options=_collect_options(get),
            analyzers=analyzers,
            luck_cycle_count=int(get("luckCycleCount") or 10),
            annual_luck_span=_opt_int(get("annualLuckSpan")),
            annual_luck_start_year=_opt_int(get("annualLuckStartYear")),
        )

    # ------------------------------------------------------------ 序列化 --
    def to_dict(self) -> dict[str, Any]:
        return {
            "birthTime": (
                self.birth_time.strftime("%Y-%m-%d %H:%M:%S") if self.birth_time else None
            ),
            "birthTimeIsLunar": self.calendar == CALENDAR_LUNAR,
            "gender": self.gender,
            "city": self.city,
            "longitude": self.longitude,
            "latitude": self.latitude,
            "timezoneOffset": self.timezone_offset,
            "calendar": self.calendar,
            "lunar": self.lunar.to_dict() if self.lunar else None,
            "options": {
                "useTrueSolarTime": self.options.use_true_solar_time,
                "lateZiNextDay": self.options.late_zi_next_day,
                "yearBoundary": self.options.year_boundary,
                "applyDst": self.options.apply_dst,
            },
            "analyzers": list(self.analyzers) if self.analyzers else None,
            "luckCycleCount": self.luck_cycle_count,
            "annualLuckSpan": self.annual_luck_span,
            "annualLuckStartYear": self.annual_luck_start_year,
        }


# --------------------------------------------------------------------------- #
# 内部工具
# --------------------------------------------------------------------------- #

def _dual_getter(data: Mapping[str, Any]) -> Callable[..., Any]:
    """构造一个同时支持小驼峰与下划线键名的取值器。"""

    def get(*keys: str) -> Any:
        for key in keys:
            if key in data and data[key] is not None:
                return data[key]
            snake = _camel_to_snake(key)
            if snake in data and data[snake] is not None:
                return data[snake]
            camel = _snake_to_camel(key)
            if camel in data and data[camel] is not None:
                return data[camel]
        return None

    return get


def _collect_options(get: Callable[..., Any]) -> CastOptions:
    """收集排盘选项。

    同时接受两种写法，二者等价：
        {"options": {"useTrueSolarTime": false}}      # POST 嵌套写法
        ?useTrueSolarTime=false                       # GET 平铺写法

    优先级：options 子对象 > 顶层平铺键。
    因为 GET 的 query 参数只能平铺，而显式嵌套书写时用户意图更明确。
    """
    merged: dict[str, Any] = {}
    for raw_key, canonical in _OPTION_ALIASES.items():
        value = get(raw_key)
        if value is not None:
            merged[canonical] = value

    nested = get("options")
    if isinstance(nested, Mapping):
        for raw_key, nested_value in nested.items():
            # 映射到规范键，避免 `useTrueSolarTime` 与 `use_true_solar_time`
            # 被当成两个独立选项而互相覆盖
            mapped_key = _OPTION_ALIASES.get(str(raw_key), str(raw_key))
            if nested_value is not None and mapped_key in CastOptions.__dataclass_fields__:
                merged[mapped_key] = nested_value

    return CastOptions.from_mapping(merged)


def _opt_bool(value: Any) -> bool:
    """把来自 query / JSON 的松散取值统一成布尔值。

    HTTP query 参数天然是字符串，若直接当真值使用，
    `?lateZiNextDay=false` 会因为非空字符串恒为真而失效。
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() not in _FALSE_TOKENS


def _camel_to_snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _snake_to_camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.title() for part in rest)


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _opt_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise InvalidBirthInputError(f"无法解析的数值: {value!r}") from exc


def _opt_int(value: Any) -> int | None:
    parsed = _opt_float(value)
    return None if parsed is None else int(parsed)
