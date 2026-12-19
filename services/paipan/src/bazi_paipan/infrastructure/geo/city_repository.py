"""城市仓储：把用户输入的「出生地」解析为经纬度与标准时区。

支持四种输入形态（按优先级）：
    1. 直接给出经纬度              -> 最精确，推荐
    2. 城市名（含别名/简称/昵称）   -> 查内置城市库（约 340 个中外城市）
    3. 「省份 + 城市」或带行政区后缀 -> 剥离行政区前后缀后再匹配
    4. 仅给省份名                  -> 回退到该省省会坐标

**匹配策略刻意保守。** 排盘结果对出生地极度敏感（经度每差 1° 真太阳时差 4 分钟），
因此宁可报错也不猜测：只有当城市名是输入的**后缀**（如「浙江杭州」），
或城市名是输入的**前缀**且其后紧跟行政区关键词（如「杭州西湖区」）时才接受模糊匹配。
城市**别名不参与模糊匹配**——历史上「长沙」的别名是「星城」，
若让别名参与子串匹配，「火星城」这类无意义输入会被静默解析成长沙。
"""

from __future__ import annotations

from dataclasses import dataclass

from ...domain.errors import UnknownLocationError
from ...domain.models.profile import GeoLocation
from .city_data import CITY_DATA, PROVINCE_CAPITALS
from .dst import dst_offset_hours

__all__ = ["City", "CityRepository", "default_repository", "region_of_city"]

# 可整体剥离的行政区后缀（按长度降序，先匹配长的）
_ADMIN_SUFFIXES: tuple[str, ...] = (
    "特别行政区", "维吾尔自治区", "壮族自治区", "回族自治区", "自治区", "自治州", "地区",
    "新区", "市", "县", "区", "省",
)

# 前缀匹配时，城市名之后必须跟以这些关键词结尾的片段，才算合法的「市辖区」写法
_SUBAREA_KEYWORDS: tuple[str, ...] = (
    "区", "县", "镇", "乡", "街道", "路", "新区", "开发区", "高新区",
)


@dataclass(frozen=True, slots=True)
class City:
    """城市坐标记录。"""

    name: str
    region: str          # 省 / 自治区 / 特别行政区 / 国家
    longitude: float
    latitude: float
    timezone_offset: float = 8.0
    aliases: tuple[str, ...] = ()

    @property
    def dst_region(self) -> str:
        """夏令时规则所属地区代码。"""
        if self.region in ("中国台湾", "台湾"):
            return "TW"
        if self.region in ("中国香港", "中国澳门"):
            return "HK"
        if self.region in ("北京市", "上海市", "天津市", "重庆市") or self.region.endswith(
            ("省", "自治区", "壮族自治区", "维吾尔自治区", "回族自治区")
        ):
            return "CN"
        return "OTHER"

    def to_geo_location(self) -> GeoLocation:
        # 直辖市等情况下城市名已包含在地区名里（如「北京」与「北京市」），避免重复显示
        if self.name and self.name in self.region:
            display = self.region
        elif self.region == self.name:
            display = self.name
        else:
            display = f"{self.region}{self.name}"
        return GeoLocation(
            longitude=self.longitude,
            latitude=self.latitude,
            name=display,
            timezone_offset=self.timezone_offset,
        )


def _parse_city_data() -> tuple[City, ...]:
    cities = []
    for raw in CITY_DATA.strip().splitlines():
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) < 5:
            continue
        name, region, alias, lon, lat = parts[:5]
        tz = float(parts[5]) if len(parts) > 5 and parts[5] else 8.0
        aliases = tuple(a for a in alias.split(",") if a)
        cities.append(
            City(
                name=name,
                region=region,
                longitude=float(lon),
                latitude=float(lat),
                timezone_offset=tz,
                aliases=aliases,
            )
        )
    return tuple(cities)


class CityRepository:
    """城市查询仓库。"""

    def __init__(self, cities: tuple[City, ...] | None = None) -> None:
        self._cities = cities if cities is not None else _parse_city_data()
        self._index: dict[str, City] = {}
        for city in self._cities:
            self._index.setdefault(city.name, city)
            for alias in city.aliases:
                self._index.setdefault(alias, city)
        # 仅供模糊匹配使用：**正式城市名**（不含别名），按长度降序，保证最长命中优先
        names = {c.name for c in self._cities}
        self._names_by_length: tuple[str, ...] = tuple(
            sorted(names, key=lambda n: (-len(n), n))
        )

    # ------------------------------------------------------------------ 查询 --
    @property
    def cities(self) -> tuple[City, ...]:
        return self._cities

    def find(self, query: str) -> City | None:
        """按名称/别名解析城市。

        顺序：精确匹配 -> 省级名称回退省会 -> 剥离行政区后缀
        -> 后缀匹配 -> 前缀匹配。全部失败返回 None
        （由调用方抛出 `UnknownLocationError`），**绝不猜测**。
        """
        key = _normalize(query)
        if not key:
            return None

        # 1) 精确匹配（城市名或别名）
        hit = self._index.get(key)
        if hit is not None:
            return hit

        # 2) 明确是省级名称时回退到省会（「浙江」「吉林省」-> 杭州 / 长春）。
        #    此分支刻意排在「剥离后缀」之前，保证「吉林省」回退到省会长春，
        #    而不会退化成同名的「吉林」市；裸写「吉林」则仍按城市解析。
        capital = PROVINCE_CAPITALS.get(key)
        if capital is not None:
            return self._index.get(capital)

        # 3) 剥离尾部行政区后缀后再精确匹配：「杭州市」->「杭州」、「浙江省」-> 杭州
        stripped = _strip_admin_suffix(key)
        if stripped != key:
            if stripped in self._index:
                return self._index[stripped]
            capital = PROVINCE_CAPITALS.get(stripped)
            if capital is not None:
                return self._index.get(capital)

        # 后续模糊匹配同时作用于原始串与已剥离后缀的串，
        # 这样「浙江省杭州市」既能匹配「浙江省杭州」，也能匹配「杭州市」
        candidates = (key,) if stripped == key else (key, stripped)

        # 4) 后缀匹配：<省份前缀><城市名>，如「浙江杭州」「浙江省杭州市」
        #    前缀若非空，必须与该城市所属省份一致，避免「北京市朝阳」误判为辽宁朝阳
        for cand in candidates:
            for name in self._names_by_length:
                if not cand.endswith(name):
                    continue
                prefix = cand[: -len(name)]
                if prefix and not _region_matches(prefix, self._index[name]):
                    continue
                return self._index[name]

        # 5) 前缀匹配：<城市名><市辖区>，如「杭州西湖区」「北京朝阳区」
        #    城市名之后必须是行政区关键词结尾，避免「北京上海」误判为北京
        for cand in candidates:
            for name in self._names_by_length:
                if not cand.startswith(name):
                    continue
                rest = cand[len(name):]
                if len(rest) >= 2 and rest.endswith(_SUBAREA_KEYWORDS):
                    return self._index[name]

        return None

    def search(self, keyword: str, limit: int = 10) -> list[City]:
        """模糊搜索，用于下拉联想。这里刻意宽松：只要键入片段出现在城市名或别名中即可。"""
        key = _normalize(keyword)
        if not key:
            return []
        hits: list[City] = []
        seen: set[str] = set()
        for name, city in self._index.items():
            if key in name and city.name not in seen:
                seen.add(city.name)
                hits.append(city)
                if len(hits) >= limit:
                    break
        return hits

    def resolve(
        self,
        *,
        city: str | None = None,
        longitude: float | None = None,
        latitude: float | None = None,
        timezone_offset: float | None = None,
    ) -> tuple[GeoLocation, City | None]:
        """把出生地输入解析为 `GeoLocation`。

        显式经纬度优先；否则查城市库；两者缺失则抛 `UnknownLocationError`。
        """
        if longitude is not None:
            if not -180.0 <= longitude <= 180.0:
                raise UnknownLocationError(
                    f"经度超出合法范围: {longitude}", detail={"longitude": longitude}
                )
            lat = latitude if latitude is not None else 0.0
            tz = timezone_offset if timezone_offset is not None else _infer_timezone(longitude)
            matched = self.find(city) if city else None
            return (
                GeoLocation(
                    longitude=longitude,
                    latitude=lat,
                    name=city or f"{longitude:.4f},{lat:.4f}",
                    timezone_offset=tz,
                ),
                matched,
            )

        if city:
            hit = self.find(city)
            if hit is None:
                raise UnknownLocationError(
                    f"无法识别的出生地: {city!r}，请改用经度参数或检查城市名",
                    detail={"city": city},
                )
            tz = timezone_offset if timezone_offset is not None else hit.timezone_offset
            geo = hit.to_geo_location()
            if tz != geo.timezone_offset:
                geo = GeoLocation(
                    longitude=geo.longitude,
                    latitude=geo.latitude,
                    name=geo.name,
                    timezone_offset=tz,
                )
            return geo, hit

        raise UnknownLocationError(
            "缺少出生地信息：请提供 city，或直接给出 longitude/latitude",
            detail={},
        )


def _infer_timezone(longitude: float) -> float:
    """按经度粗略推断时区偏移（每 15° 一小时），仅在城市未知时兜底。"""
    return round(longitude / 15.0)


def _normalize(text: str) -> str:
    """去掉首尾与中间的空白，便于「杭 州」「浙江 杭州」也能命中。"""
    return "".join((text or "").split())


def _strip_admin_suffix(text: str) -> str:
    """剥离一个尾部行政区后缀；无后缀或剥离后为空则原样返回。"""
    for suffix in _ADMIN_SUFFIXES:
        if text.endswith(suffix) and len(text) > len(suffix):
            return text[: -len(suffix)]
    return text


def _region_matches(prefix: str, city: City) -> bool:
    """判断行政区前缀是否与该城市所属省区一致（「浙江」匹配「浙江省」）。"""
    left = _strip_admin_suffix(_normalize(prefix))
    right = _strip_admin_suffix(_normalize(city.region))
    if not left or not right:
        return False
    return left == right or left in right or right in left


def region_of_city(city: City | None) -> str:
    return city.dst_region if city else "OTHER"


_REPOSITORY: CityRepository | None = None


def default_repository() -> CityRepository:
    """进程级共享的城市仓库（构造后只读，可安全共享）。"""
    global _REPOSITORY
    if _REPOSITORY is None:
        _REPOSITORY = CityRepository()
    return _REPOSITORY


__all__ += ["dst_offset_hours"]
