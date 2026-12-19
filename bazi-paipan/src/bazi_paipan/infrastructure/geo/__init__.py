"""地理数据基础设施。

    city_data        内置城市经纬度（约 340 个中外城市）
    city_repository  城市查询与出生地解析
    dst              夏令时规则（中国大陆 1986—1991、中国台湾地区历史区间）
"""

from .city_repository import City, CityRepository, default_repository
from .dst import DstPeriod, dst_offset_hours

__all__ = [
    "City",
    "CityRepository",
    "default_repository",
    "dst_offset_hours",
    "DstPeriod",
]
