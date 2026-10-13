"""出生信息（BirthProfile）与出生地（GeoLocation）模型。

出生信息是排盘的唯一输入。为了让上层（Web / 小程序 / Skill）能以最宽松的
方式传入数据，这里把所有输入统一归一化：

    输入（宽松）                          ->  规范化后的领域对象
    ---------------------------------------------------------------
    "1990-05-20 14:30"                    ->  datetime
    city="杭州" / longitude=120.15        ->  GeoLocation(longitude, latitude)
    gender="男" | "male" | "M" | 1        ->  "male"
    公历 / 农历（可选）                    ->  calendar 字段
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..calendar.lunar import LunarDate
from ..constants import FEMALE, GENDER_LABELS, MALE
from ..errors import InvalidBirthInputError

_GENDER_ALIASES: dict[str, str] = {
    "male": MALE, "m": MALE, "男": MALE, "1": MALE, "nan": MALE,
    "female": FEMALE, "f": FEMALE, "女": FEMALE, "0": FEMALE, "nv": FEMALE,
}

CALENDAR_SOLAR = "solar"    # 公历（格里高利历）
CALENDAR_LUNAR = "lunar"    # 农历（暂未实现转换，预留）


def normalize_gender(value: Any) -> str:
    """把各种写法的性别归一化为 'male' / 'female'。"""
    key = str(value).strip().lower()
    if key in _GENDER_ALIASES:
        return _GENDER_ALIASES[key]
    raise InvalidBirthInputError(
        f"无法识别的性别: {value!r}，支持 male/female/男/女",
        detail={"field": "gender", "value": value},
    )


@dataclass(frozen=True, slots=True)
class GeoLocation:
    """出生地经纬度。

    longitude 为东经正、西经负；latitude 为北纬正、南纬负。
    """

    longitude: float
    latitude: float = 0.0
    name: str | None = None
    timezone_offset: float = 8.0    # 出生地使用的标准时区偏移（小时），中国为 +8

    @property
    def display_name(self) -> str:
        return self.name or f"{self.longitude:.4f},{self.latitude:.4f}"
    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.display_name,
            "longitude": round(self.longitude, 4),
            "latitude": round(self.latitude, 4),
            "timezoneOffset": self.timezone_offset,
        }


@dataclass(frozen=True, slots=True)
class BirthProfile:
    """标准化后的出生信息。"""

    local_time: datetime                # 出生地"墙上时钟"时间（未做真太阳时修正）
    gender: str
    location: GeoLocation
    lunar: LunarDate | None = None      # 出生日的农历日期（派生信息，便于核对与展示）

    @property
    def gender_label(self) -> str:
        return GENDER_LABELS[self.gender]

    @property
    def is_male(self) -> bool:
        return self.gender == MALE

    def to_dict(self) -> dict[str, Any]:
        return {
            "localTime": self.local_time.strftime("%Y-%m-%d %H:%M:%S"),
            "solarDate": self.local_time.strftime("%Y-%m-%d"),
            "gender": self.gender,
            "genderLabel": self.gender_label,
            "location": self.location.to_dict(),
            "lunar": self.lunar.to_dict() if self.lunar else None,
        }
