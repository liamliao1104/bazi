"""城市仓储测试。

核心关注点：**宁可报错，也不猜测**。
经度每差 1 度，真太阳时就差 4 分钟，因此把拼错的地名静默解析成另一个城市
是比报错严重得多的失败模式（曾出现过「火星城」被解析成长沙的缺陷）。
"""

from __future__ import annotations

import unittest

from bazi_paipan.domain.errors import UnknownLocationError
from bazi_paipan.infrastructure.geo.city_data import PROVINCE_CAPITALS
from bazi_paipan.infrastructure.geo.city_repository import CityRepository, default_repository


class TestExactMatching(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = default_repository()

    def test_city_name(self) -> None:
        self.assertEqual(self.repo.find("杭州").name, "杭州")
        self.assertEqual(self.repo.find("北京").name, "北京")

    def test_alias(self) -> None:
        self.assertEqual(self.repo.find("沪").name, "上海")
        self.assertEqual(self.repo.find("申城").name, "上海")
        self.assertEqual(self.repo.find("临安").name, "杭州")
        self.assertEqual(self.repo.find("星城").name, "长沙")
        self.assertEqual(self.repo.find("HK").name, "中国香港")

    def test_whitespace_tolerated(self) -> None:
        self.assertEqual(self.repo.find(" 杭州 ").name, "杭州")
        self.assertEqual(self.repo.find("杭 州").name, "杭州")

    def test_empty_returns_none(self) -> None:
        for value in ("", "   ", None):
            self.assertIsNone(self.repo.find(value))  # type: ignore[arg-type]

    def test_foreign_cities(self) -> None:
        self.assertEqual(self.repo.find("东京").region, "日本")
        self.assertEqual(self.repo.find("纽约").region, "美国")
        self.assertEqual(self.repo.find("悉尼").region, "澳大利亚")


class TestAdminSuffix(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = default_repository()

    def test_trailing_shi(self) -> None:
        self.assertEqual(self.repo.find("杭州市").name, "杭州")
        self.assertEqual(self.repo.find("北京市").name, "北京")
        self.assertEqual(self.repo.find("上海市").name, "上海")

    def test_trailing_qu(self) -> None:
        self.assertEqual(self.repo.find("朝阳区").name, "朝阳")

    def test_compound_suffix_priority(self) -> None:
        """「特别行政区」应先于「区」被剥离。"""
        self.assertEqual(self.repo.find("香港特别行政区").name, "中国香港")


class TestProvinceCapital(unittest.TestCase):
    """仅给出省份名时回退到省会。"""

    def setUp(self) -> None:
        self.repo = default_repository()

    def test_bare_province_name(self) -> None:
        self.assertEqual(self.repo.find("浙江").name, "杭州")
        self.assertEqual(self.repo.find("湖南").name, "长沙")
        self.assertEqual(self.repo.find("新疆").name, "乌鲁木齐")
        self.assertEqual(self.repo.find("内蒙古").name, "呼和浩特")

    def test_suffixed_province_name(self) -> None:
        self.assertEqual(self.repo.find("浙江省").name, "杭州")
        self.assertEqual(self.repo.find("吉林省").name, "长春")
        self.assertEqual(self.repo.find("广西壮族自治区").name, "南宁")

    def test_bare_city_name_wins_over_province(self) -> None:
        """「吉林」既是省名也是市名，裸写时按城市解析；加「省」才回退省会。"""
        self.assertEqual(self.repo.find("吉林").name, "吉林")
        self.assertEqual(self.repo.find("吉林省").name, "长春")

    def test_all_capitals_exist_in_data(self) -> None:
        """省份表的每个取值都必须能在城市库中找到，否则回退会静默失效。"""
        repo = self.repo
        for province, capital in PROVINCE_CAPITALS.items():
            hit = repo.find(capital)
            self.assertIsNotNone(hit, msg=f"{province} -> {capital} 未收录")
            self.assertEqual(hit.name, capital)

    def test_province_keys_are_distinct(self) -> None:
        self.assertEqual(len(set(PROVINCE_CAPITALS)), len(PROVINCE_CAPITALS))


class TestFuzzyMatching(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = default_repository()

    def test_province_prefix(self) -> None:
        self.assertEqual(self.repo.find("浙江杭州").name, "杭州")
        self.assertEqual(self.repo.find("浙江省杭州市").name, "杭州")
        self.assertEqual(self.repo.find("广东深圳").name, "深圳")

    def test_district_suffix(self) -> None:
        self.assertEqual(self.repo.find("杭州西湖区").name, "杭州")
        self.assertEqual(self.repo.find("杭州市西湖区").name, "杭州")
        self.assertEqual(self.repo.find("北京朝阳区").name, "北京")
        self.assertEqual(self.repo.find("上海浦东新区").name, "上海")

    def test_region_mismatch_rejected(self) -> None:
        """前缀省份与城市不符时必须拒绝，不能猜。

        「北京市朝阳」若只看后缀会命中辽宁朝阳，属严重误判。
        """
        repo = self.repo
        self.assertNotEqual(
            (repo.find("北京市朝阳区") or repo.find("x")).name, "朝阳"
        )
        self.assertEqual(repo.find("北京市朝阳区").name, "北京")


class TestRejectsWrongInput(unittest.TestCase):
    """回归：以下输入曾静默命中无关城市，现在必须返回 None。"""

    def setUp(self) -> None:
        self.repo = default_repository()

    def test_hidden_star_city_regression(self) -> None:
        """「火星城」含子串「星城」（长沙别名），旧实现会返回长沙。"""
        self.assertIsNone(self.repo.find("火星城"))

    def test_concatenated_cities(self) -> None:
        self.assertIsNone(self.repo.find("北京上海"))

    def test_unknown_strings(self) -> None:
        for value in ("地球", "zzz", "上海滩", "天津卫", "火星"):
            self.assertIsNone(self.repo.find(value), msg=value)

    def test_bare_single_char(self) -> None:
        self.assertIsNone(self.repo.find("城"))


class TestResolve(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = default_repository()

    def test_city_lookup(self) -> None:
        geo, city = self.repo.resolve(city="杭州")
        self.assertEqual(geo.name, "浙江省杭州")
        self.assertAlmostEqual(geo.longitude, 120.1551, places=4)
        self.assertAlmostEqual(geo.timezone_offset, 8.0)
        self.assertIsNotNone(city)

    def test_unknown_city_raises(self) -> None:
        with self.assertRaises(UnknownLocationError) as ctx:
            self.repo.resolve(city="火星城")
        self.assertEqual(ctx.exception.code, "UNKNOWN_LOCATION")
        self.assertEqual(ctx.exception.detail["city"], "火星城")

    def test_explicit_longitude_wins(self) -> None:
        geo, city = self.repo.resolve(city="杭州", longitude=100.0, latitude=30.0)
        self.assertAlmostEqual(geo.longitude, 100.0)
        self.assertIsNotNone(city)  # 城市仍被解析出来（供夏令时规则使用）

    def test_longitude_without_city(self) -> None:
        geo, city = self.repo.resolve(longitude=116.4074, latitude=39.9042)
        self.assertIsNone(city)
        self.assertEqual(geo.timezone_offset, 8.0)  # 按经度推断

    def test_invalid_longitude(self) -> None:
        with self.assertRaises(UnknownLocationError):
            self.repo.resolve(longitude=200.0)

    def test_missing_location_raises(self) -> None:
        with self.assertRaises(UnknownLocationError):
            self.repo.resolve()

    def test_timezone_override(self) -> None:
        geo, _ = self.repo.resolve(city="东京", timezone_offset=8)
        self.assertEqual(geo.timezone_offset, 8.0)

    def test_display_name_not_duplicated(self) -> None:
        """直辖市不应显示成「北京市北京」。"""
        geo, _ = self.repo.resolve(city="北京")
        self.assertEqual(geo.name, "北京市")

    def test_dst_region_classification(self) -> None:
        _, beijing = self.repo.resolve(city="北京")
        _, hangzhou = self.repo.resolve(city="杭州")
        _, hongkong = self.repo.resolve(city="香港")
        _, taipei = self.repo.resolve(city="台北")
        _, tokyo = self.repo.resolve(city="东京")
        self.assertEqual(beijing.dst_region, "CN")
        self.assertEqual(hangzhou.dst_region, "CN")
        self.assertEqual(hongkong.dst_region, "HK")
        self.assertEqual(taipei.dst_region, "TW")
        self.assertEqual(tokyo.dst_region, "OTHER")


class TestSearch(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = default_repository()

    def test_prefix_search(self) -> None:
        names = [c.name for c in self.repo.search("杭")]
        self.assertIn("杭州", names)

    def test_alias_search(self) -> None:
        names = [c.name for c in self.repo.search("星城")]
        self.assertIn("长沙", names)

    def test_empty_keyword(self) -> None:
        self.assertEqual(self.repo.search(""), [])
        self.assertEqual(self.repo.search("   "), [])

    def test_limit(self) -> None:
        self.assertLessEqual(len(self.repo.search("州", limit=3)), 3)

    def test_no_duplicate_cities(self) -> None:
        names = [c.name for c in self.repo.search("州", limit=50)]
        self.assertEqual(len(names), len(set(names)))


class TestCustomRepository(unittest.TestCase):
    def test_inject_small_dataset(self) -> None:
        """仓储可通过构造参数注入数据集，便于测试与裁剪。"""
        from bazi_paipan.infrastructure.geo.city_repository import City

        repo = CityRepository(cities=(
            City(name="测试城", region="测试省", longitude=100.0, latitude=25.0),
        ))
        self.assertEqual(repo.find("测试城").name, "测试城")
        self.assertIsNone(repo.find("杭州"))
        self.assertEqual(len(repo.cities), 1)

    def test_dataset_size(self) -> None:
        self.assertGreater(len(default_repository().cities), 300)


if __name__ == "__main__":
    unittest.main()
