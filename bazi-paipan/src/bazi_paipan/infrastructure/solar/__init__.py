"""天文历算基础设施。

    astronomy        VSOP87D 太阳位置 + IAU1980 章动 + 均时差（纯算法）
    ephemeris_data   自动生成的 VSOP87 / 章动系数表（纯数据）
    provider         节气提供者实现（缓存 + 端口适配）

精度说明见 `astronomy` 模块文档。
"""

from .astronomy import (
    equation_of_time_minutes,
    jde_to_utc,
    solve_solar_term_jde,
    sun_apparent_longitude,
    sun_geometric_longitude,
    utc_to_jde,
)
from .provider import MeeusSolarTermProvider, equation_of_time_hours, year_terms

__all__ = [
    "sun_apparent_longitude",
    "sun_geometric_longitude",
    "equation_of_time_minutes",
    "solve_solar_term_jde",
    "utc_to_jde",
    "jde_to_utc",
    "MeeusSolarTermProvider",
    "year_terms",
    "equation_of_time_hours",
]
