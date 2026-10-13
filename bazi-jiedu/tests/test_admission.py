"""限流、配额与鉴权的测试。

三块内容，各自单独可测，也各有一条"最容易被漏掉"的断言：

    配置      新增的鉴权/配额项要能校验、且**密钥绝不进 redacted()**
    准入控制器 窗口会滑动、预算能退还、并发预留不会失守
    路由      401/429 的语义与 `Retry-After`，以及默认模式下行为不变

最后一条尤其重要：这套改动**默认全关**（`auth_mode=none`、配额 0）。
"默认全关"意味着既有行为必须一字不差 —— 下面的
`TestDefaultsAreUnchanged` 就是守这件事的。
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from typing import Any
from unittest import mock
from zoneinfo import ZoneInfo

import support
from bazi_jiedu.application.ports import ANONYMOUS_IDENTITY, AuthPolicy, Reservation
from bazi_jiedu.application.service import ReadingService, create_default_service
from bazi_jiedu.domain.errors import (
    ConfigurationError,
    GenerationFailedError,
    QuotaExceededError,
    RateLimitedError,
)
from bazi_jiedu.infrastructure.config import AUTH_MODES, Settings
from bazi_jiedu.infrastructure.limits.memory_admission import MemoryAdmissionController
from bazi_jiedu.interfaces.api.auth import identity_from_headers
from bazi_jiedu.interfaces.api.router import handle

START = datetime(2026, 10, 13, 9, 0, tzinfo=ZoneInfo("Asia/Shanghai"))


class _MutableClock:
    """可推进的时钟。窗口滑动与跨日重置都靠它驱动。

    用固定时钟测滑动窗口是测不出来的 —— 窗口永远不滑，用例会"碰巧通过"。
    """

    def __init__(self, start: datetime = START) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)


# --------------------------------------------------------------------------- #
# 配置
# --------------------------------------------------------------------------- #

class TestAuthAndQuotaSettings(unittest.TestCase):
    def test_defaults_keep_everything_open(self) -> None:
        """默认必须全关：不校验身份、不限流、不限预算。

        Web 端走公网直连，拿不到 `X-WX-OPENID`；默认开启鉴权会让它全线 401。
        "默认安全"在这里是个陷阱 —— 它换来的是一次面向前端的静默故障。
        """
        settings = Settings.from_env({})
        self.assertEqual(settings.auth_mode, "none")
        self.assertEqual(settings.auth_token, "")
        self.assertEqual(settings.rate_limit_section_units, 0)
        self.assertEqual(settings.daily_token_budget, 0)

    def test_auth_modes_are_finite(self) -> None:
        for mode in AUTH_MODES:
            extra = {"BAZI_JIEDU_AUTH_TOKEN": "s3cret"} if mode == "token" else {}
            settings = Settings.from_env({"BAZI_JIEDU_AUTH_MODE": mode, **extra})
            self.assertEqual(settings.auth_mode, mode)

    def test_unknown_auth_mode_is_rejected(self) -> None:
        with self.assertRaises(ConfigurationError) as ctx:
            Settings.from_env({"BAZI_JIEDU_AUTH_MODE": "oauth"})
        self.assertEqual(ctx.exception.detail["envVar"], "BAZI_JIEDU_AUTH_MODE")

    def test_token_mode_without_token_is_rejected(self) -> None:
        """选了 token 模式却没给密钥，比 none 更危险 —— 它看起来像已经配了鉴权。"""
        with self.assertRaises(ConfigurationError):
            Settings.from_env({"BAZI_JIEDU_AUTH_MODE": "token"})

    def test_non_ascii_token_is_rejected(self) -> None:
        """非 ASCII 密钥永远不可能与请求头里的值相等，结果是全网 401 而查不出原因。"""
        with self.assertRaises(ConfigurationError):
            Settings.from_env(
                {"BAZI_JIEDU_AUTH_MODE": "token", "BAZI_JIEDU_AUTH_TOKEN": "密钥"}
            )

    def test_negative_quota_is_rejected(self) -> None:
        for var in (
            "BAZI_JIEDU_RATE_LIMIT_SECTION_UNITS",
            "BAZI_JIEDU_DAILY_TOKEN_BUDGET",
        ):
            with self.subTest(var=var):
                with self.assertRaises(ConfigurationError) as ctx:
                    Settings.from_env({var: "-1"})
                self.assertEqual(ctx.exception.detail["envVar"], var)

    def test_redacted_reports_presence_but_never_the_token(self) -> None:
        secret = "top-secret-token"
        settings = Settings.from_env(
            {"BAZI_JIEDU_AUTH_MODE": "token", "BAZI_JIEDU_AUTH_TOKEN": secret}
        )
        payload = settings.redacted()
        self.assertEqual(payload["authMode"], "token")
        self.assertTrue(payload["authTokenConfigured"])
        # 值本身不得出现在快照的任何角落 —— 它会顺着 `/health` 与日志出去。
        self.assertNotIn(secret, support.serialize(payload))


# --------------------------------------------------------------------------- #
# 身份解析
# --------------------------------------------------------------------------- #

class TestIdentityResolution(unittest.TestCase):
    def test_none_mode_always_anonymous(self) -> None:
        self.assertEqual(
            identity_from_headers({}, mode="none"), ANONYMOUS_IDENTITY
        )
        # 带了别的头也不改变结果：默认模式下没有"更可信的调用方"这回事。
        self.assertEqual(
            identity_from_headers({"x-wx-openid": "oX"}, mode="none"),
            ANONYMOUS_IDENTITY,
        )

    def test_openid_mode_reads_header_case_insensitively(self) -> None:
        self.assertEqual(
            identity_from_headers({"X-WX-OpenID": "oABC"}, mode="wx-openid"), "oABC"
        )
        self.assertEqual(
            identity_from_headers({"x-wx-openid": "  oABC  "}, mode="wx-openid"), "oABC"
        )

    def test_openid_mode_without_header_raises(self) -> None:
        with self.assertRaises(Exception) as ctx:
            identity_from_headers({}, mode="wx-openid")
        self.assertEqual(getattr(ctx.exception, "code", ""), "UNAUTHORIZED")

    def test_token_mode_accepts_bearer_and_api_token_header(self) -> None:
        first = identity_from_headers(
            {"Authorization": "Bearer abc123"}, mode="token", token="abc123"
        )
        second = identity_from_headers(
            {"x-api-token": "abc123"}, mode="token", token="abc123"
        )
        self.assertEqual(first, second)
        # 身份是哈希后的短串，**不能等于密钥本身** —— 它会进日志与快照。
        self.assertNotIn("abc123", first)

    def test_token_mode_rejects_wrong_or_missing_token(self) -> None:
        for headers in ({}, {"Authorization": "Bearer nope"}, {"x-api-token": ""}):
            with self.subTest(headers=headers):
                with self.assertRaises(Exception) as ctx:
                    identity_from_headers(headers, mode="token", token="abc123")
                self.assertEqual(getattr(ctx.exception, "code", ""), "UNAUTHORIZED")

    def test_bearer_prefix_is_case_insensitive(self) -> None:
        ident = identity_from_headers(
            {"authorization": "bearer abc123"}, mode="token", token="abc123"
        )
        self.assertTrue(ident.startswith("token:"))


# --------------------------------------------------------------------------- #
# 准入控制器
# --------------------------------------------------------------------------- #

class TestMemoryAdmissionController(unittest.TestCase):
    def _unlimited(self) -> MemoryAdmissionController:
        return MemoryAdmissionController(clock=_MutableClock())

    def test_unlimited_is_a_no_op_and_records_nothing(self) -> None:
        """两条闸门都关着时不得记账。

        记账的话 `_windows` 会随出现过的身份数无限增长 —— 每个身份一条
        永不清理的记录，长期运行下就是一处慢性泄漏。
        """
        gate = self._unlimited()
        reservation = gate.reserve("someone", 6)
        self.assertEqual(reservation.reserved_tokens, 0)
        gate.settle(reservation, 12345)  # 不该抛，也不该记账
        snapshot = gate.snapshot()
        self.assertFalse(snapshot["limited"])
        self.assertEqual(snapshot["identitiesTracked"], 0)
        self.assertEqual(snapshot["tokensSpentToday"], 0)

    def test_window_limit_counts_section_units_not_requests(self) -> None:
        """额度按章节单元计。

        按提交次数计会漏掉放大系数：一次 16 节的请求最坏触发 16 × 3 次
        模型调用，按"1 次"计等于白送 48 倍额度。
        """
        clock = _MutableClock()
        gate = MemoryAdmissionController(
            clock=clock, window_seconds=3600, max_section_units=10
        )
        gate.reserve("alice", 6)
        with self.assertRaises(RateLimitedError) as ctx:
            # 6 + 6 > 10：即便只有两次提交，第二次也必须被拒。
            gate.reserve("alice", 6)
        detail = ctx.exception.detail
        self.assertEqual(detail["unitsUsedInWindow"], 6)
        self.assertEqual(detail["unitsRequested"], 6)
        self.assertGreaterEqual(detail["retryAfterSeconds"], 1)

    def test_window_is_per_identity(self) -> None:
        clock = _MutableClock()
        gate = MemoryAdmissionController(
            clock=clock, window_seconds=3600, max_section_units=6
        )
        gate.reserve("alice", 6)
        # bob 的额度与 alice 无关 —— 共用一个桶会让一个人拖垮所有人。
        gate.reserve("bob", 6)

    def test_window_slides_as_time_passes(self) -> None:
        clock = _MutableClock()
        gate = MemoryAdmissionController(
            clock=clock, window_seconds=3600, max_section_units=6
        )
        gate.reserve("alice", 6)
        with self.assertRaises(RateLimitedError):
            gate.reserve("alice", 6)
        clock.advance(3601)
        # 窗口滑过之后额度恢复，否则限流会退化成"每小时封一次号"。
        gate.reserve("alice", 6)

    def test_daily_budget_blocks_and_settlement_frees_room(self) -> None:
        clock = _MutableClock()
        gate = MemoryAdmissionController(
            clock=clock,
            daily_token_budget=1000,
            token_reserve_per_section=100,
        )
        first = gate.reserve("alice", 5)  # 预留 500
        self.assertEqual(gate.snapshot()["tokensReservedInFlight"], 500)

        gate.settle(first, 100)  # 实耗远小于预留：多退
        snapshot = gate.snapshot()
        self.assertEqual(snapshot["tokensReservedInFlight"], 0)
        self.assertEqual(snapshot["tokensSpentToday"], 100)

        gate.reserve("alice", 8)  # 100 + 800 < 1000，放行
        with self.assertRaises(QuotaExceededError) as ctx:
            gate.reserve("bob", 2)  # 已占 900，再要 200 就超了
        detail = ctx.exception.detail
        self.assertEqual(detail["dailyTokenBudget"], 1000)
        self.assertGreaterEqual(detail["retryAfterSeconds"], 1)

    def test_release_refunds_the_reservation(self) -> None:
        """任务压根没跑起来（例如预检就失败）时，预留必须退还。"""
        gate = MemoryAdmissionController(
            clock=_MutableClock(), daily_token_budget=1000, token_reserve_per_section=100
        )
        reservation = gate.reserve("alice", 9)  # 预留 900
        gate.release(reservation)
        self.assertEqual(gate.snapshot()["tokensReservedInFlight"], 0)
        # 退还后额度应当真的可用，而不是"数字归零但仍被拒"。
        gate.reserve("alice", 9)

    def test_budget_takes_precedence_over_rate_limit(self) -> None:
        """预算耗尽时报 QUOTA_EXCEEDED 而不是 RATE_LIMITED。

        两者对调用方的动作不同：前者是"今天别试了"，后者是"退避几秒再来"。
        报错了码，调用方就会一直重试一件注定失败的事。
        """
        gate = MemoryAdmissionController(
            clock=_MutableClock(),
            max_section_units=100,
            daily_token_budget=10,
            token_reserve_per_section=100,
        )
        with self.assertRaises(QuotaExceededError):
            gate.reserve("alice", 6)

    def test_settle_and_release_are_idempotent(self) -> None:
        """重复结算不得重复记账 —— 任务线程超时后仍可能走到这里。"""
        gate = MemoryAdmissionController(
            clock=_MutableClock(), daily_token_budget=1000, token_reserve_per_section=100
        )
        reservation = gate.reserve("alice", 3)
        gate.settle(reservation, 50)
        gate.settle(reservation, 50)
        gate.release(reservation)
        self.assertEqual(gate.snapshot()["tokensSpentToday"], 50)

    def test_daily_reset_on_new_date(self) -> None:
        clock = _MutableClock()
        gate = MemoryAdmissionController(
            clock=clock, daily_token_budget=500, token_reserve_per_section=100
        )
        gate.reserve("alice", 5)
        with self.assertRaises(QuotaExceededError):
            gate.reserve("alice", 1)
        clock.advance(24 * 3600)
        # 跨自然日即重置：额度按日给，不是"一次性用完就永久熔断"。
        gate.reserve("alice", 5)
        self.assertEqual(gate.snapshot()["tokensSpentToday"], 0)


# --------------------------------------------------------------------------- #
# 路由与端到端
# --------------------------------------------------------------------------- #

class TestAuthOnRouter(unittest.TestCase):
    def _service(self, mode: str, token: str = "") -> Any:
        return support.make_service(auth=AuthPolicy(mode=mode, token=token))

    def test_default_mode_still_accepts_anonymous_requests(self) -> None:
        with support.offline_service() as service:
            response = handle(
                "POST",
                "/v1/readings",
                {},
                {"chart": support.load_chart()},
                service=service,
            )
            self.assertEqual(response.status, 202)

    def test_openid_mode_rejects_missing_header(self) -> None:
        with support.offline_service(auth=AuthPolicy(mode="wx-openid")) as service:
            response = handle(
                "POST",
                "/v1/readings",
                {},
                {"chart": support.load_chart()},
                service=service,
            )
            self.assertEqual(response.status, 401)
            self.assertEqual(response.body["error"]["code"], "UNAUTHORIZED")
            self.assertEqual(
                response.body["error"]["detail"]["expectedHeader"], "X-WX-OPENID"
            )

    def test_openid_mode_accepts_presented_header(self) -> None:
        with support.offline_service(auth=AuthPolicy(mode="wx-openid")) as service:
            response = handle(
                "POST",
                "/v1/readings",
                {},
                {"chart": support.load_chart()},
                service=service,
                headers={"x-wx-openid": "oTestUser"},
            )
            self.assertEqual(response.status, 202)

    def test_health_stays_anonymous_even_when_auth_is_on(self) -> None:
        """健康检查必须能匿名访问。

        否则"还没配好凭据"与"服务挂了"会表现成同一个症状 ——
        运维连服务活没活都问不出来，而正确动作恰恰是先看健康状态。
        """
        with support.offline_service(auth=AuthPolicy(mode="wx-openid")) as service:
            response = handle("GET", "/health", {}, None, service=service)
            self.assertEqual(response.status, 200)
            self.assertEqual(response.body["auth"]["mode"], "wx-openid")
            self.assertTrue(response.body["auth"]["enabled"])

    def test_v1_meta_requires_credentials_when_auth_is_on(self) -> None:
        with support.offline_service(auth=AuthPolicy(mode="token", token="k")) as service:
            anonymous = handle("GET", "/v1/meta", {}, None, service=service)
            self.assertEqual(anonymous.status, 401)
            allowed = handle(
                "GET",
                "/v1/meta",
                {},
                None,
                service=service,
                headers={"Authorization": "Bearer k"},
            )
            self.assertEqual(allowed.status, 200)
            self.assertEqual(allowed.body["auth"]["mode"], "token")
            self.assertTrue(allowed.body["auth"]["required"])

    def test_unknown_path_is_404_not_401(self) -> None:
        """地址写错不该被说成"你没带钥匙"。

        `/v1` 之外的路径不做身份解析 —— 把 404 说成 401，排查方向会被
        整个带偏（调用方会去翻凭据，而问题出在路径上）。
        """
        with support.offline_service(auth=AuthPolicy(mode="wx-openid")) as service:
            response = handle("GET", "/nope", {}, None, service=service)
            self.assertEqual(response.status, 404)


class TestAdmissionOnRouter(unittest.TestCase):
    def test_rate_limit_from_quota_gate_is_429_with_retry_after(self) -> None:
        request = support.make_request(options={"cache": False})
        units = len(request.section_keys)
        gate = MemoryAdmissionController(
            clock=support.clock, window_seconds=3600, max_section_units=units
        )
        with support.offline_service(admission=gate) as service:
            first = handle(
                "POST",
                "/v1/readings",
                {},
                {"chart": support.load_chart(), "options": {"cache": False}},
                service=service,
            )
            self.assertEqual(first.status, 202)

            second = handle(
                "POST",
                "/v1/readings",
                {},
                {"chart": support.load_chart(), "options": {"cache": False}},
                service=service,
            )
            self.assertEqual(second.status, 429)
            self.assertEqual(second.body["error"]["code"], "RATE_LIMITED")
            # 不带 Retry-After 的 429 只能让人立刻重试 —— 那正是限流想避免的。
            self.assertIn("Retry-After", second.headers)
            self.assertGreaterEqual(int(second.headers["Retry-After"]), 1)

    def test_daily_budget_exhaustion_is_429_quota_exceeded(self) -> None:
        gate = MemoryAdmissionController(
            clock=support.clock,
            daily_token_budget=10,
            token_reserve_per_section=100,
        )
        with support.offline_service(admission=gate) as service:
            response = handle(
                "POST",
                "/v1/readings",
                {},
                {"chart": support.load_chart(), "options": {"cache": False}},
                service=service,
            )
            self.assertEqual(response.status, 429)
            self.assertEqual(response.body["error"]["code"], "QUOTA_EXCEEDED")
            self.assertIn("Retry-After", response.headers)

    def test_cache_hit_does_not_consume_quota(self) -> None:
        """命中缓存一个 token 都不花，不该吃掉额度。

        否则同一份命盘被反复查询会把额度磨光，而账单上一分钱没多。
        这里的额度**恰好只够一次**：若缓存命中也在扣额度，第二次提交
        就会直接 429，断言立刻红。
        """
        request = support.make_request()
        units = len(request.section_keys)
        gate = MemoryAdmissionController(
            clock=support.clock, window_seconds=3600, max_section_units=units
        )
        chart = support.load_chart()
        with support.offline_service(admission=gate) as service:
            first = handle("POST", "/v1/readings", {}, {"chart": chart}, service=service)
            self.assertEqual(first.status, 202)
            support.wait_for(service, first.body["taskId"])

            second = handle("POST", "/v1/readings", {}, {"chart": chart}, service=service)
            self.assertEqual(second.status, 202)
            self.assertTrue(second.body["cached"])

            # 额度只被第一次吃掉：第三次绕过缓存的提交才该被拒。
            third = handle(
                "POST",
                "/v1/readings",
                {},
                {"chart": chart, "options": {"cache": False}},
                service=service,
            )
            self.assertEqual(third.status, 429)
            self.assertEqual(third.body["error"]["code"], "RATE_LIMITED")

    def test_health_exposes_today_usage(self) -> None:
        """当日用量必须能从 `/health` 读到 —— 账单失控时运维第一个要看它。"""
        gate = MemoryAdmissionController(
            clock=support.clock,
            daily_token_budget=1_000_000,
            token_reserve_per_section=100,
        )
        with support.offline_service(admission=gate) as service:
            response = handle("GET", "/health", {}, None, service=service)
            self.assertEqual(response.status, 200)
            admission = response.body["runtime"]["admission"]
            self.assertTrue(admission["limited"])
            self.assertEqual(admission["dailyTokenBudget"], 1_000_000)
            self.assertIn("tokensSpentToday", admission)

    def test_meta_exposes_quota_limits(self) -> None:
        gate = MemoryAdmissionController(
            clock=support.clock,
            window_seconds=600,
            max_section_units=42,
            daily_token_budget=9_000_000,
        )
        with support.offline_service(admission=gate) as service:
            response = handle("GET", "/v1/meta", {}, None, service=service)
            limits = response.body["limits"]
            self.assertEqual(limits["rateLimitWindowSeconds"], 600)
            self.assertEqual(limits["maxSectionUnitsPerWindow"], 42)
            self.assertEqual(limits["dailyTokenBudget"], 9_000_000)


class TestServiceLevelAccounting(unittest.TestCase):
    def test_usage_is_settled_from_the_report(self) -> None:
        """结算用的是报告里的**真实**用量，不是提交时的估算。

        估算只是"先占住"，若不换成实耗，熔断值会长期偏离账单。
        """
        gate = MemoryAdmissionController(
            clock=support.clock,
            daily_token_budget=10_000_000,
            token_reserve_per_section=100,
        )
        with support.offline_service(admission=gate) as service:
            request = support.make_request(options={"cache": False})
            record = service.submit(request)
            support.wait_for(service, record.task_id)
            report = service.get_task(record.task_id).report
            assert report is not None
            self.assertEqual(
                gate.snapshot()["tokensSpentToday"],
                report.meta.total_tokens.total_tokens,
            )

    def test_identity_isolates_quotas(self) -> None:
        request = support.make_request(options={"cache": False})
        units = len(request.section_keys)
        gate = MemoryAdmissionController(
            clock=support.clock, window_seconds=3600, max_section_units=units
        )
        with support.offline_service(admission=gate) as service:
            service.submit(request, identity="alice")
            # alice 的额度用光，不该影响 bob。
            service.submit(support.make_request(options={"cache": False}), identity="bob")
            with self.assertRaises(RateLimitedError):
                service.submit(
                    support.make_request(options={"cache": False}), identity="alice"
                )

    def test_reservation_is_returned_when_generation_yields_nothing(self) -> None:
        """全章节都生成不出来 ⇒ 实耗为 0，预留必须全额退还。

        不退还的话，反复提交注定失败的请求会把调用方的额度磨光 ——
        而账单上一分钱都没多花。
        """
        gate = MemoryAdmissionController(
            clock=support.clock,
            daily_token_budget=1_000_000,
            token_reserve_per_section=100,
        )
        with support.offline_service(admission=gate) as service:
            with mock.patch.object(
                ReadingService,
                "_generate",
                side_effect=GenerationFailedError("全部章节都因数据不足而无法生成"),
            ), self.assertRaises(GenerationFailedError):
                service.read(support.make_request(options={"cache": False}))
            snapshot = gate.snapshot()
            self.assertEqual(snapshot["tokensReservedInFlight"], 0)
            self.assertEqual(snapshot["tokensSpentToday"], 0)


# --------------------------------------------------------------------------- #
# 默认行为不变
# --------------------------------------------------------------------------- #

class TestDefaultsAreUnchanged(unittest.TestCase):
    """这套改动默认全关，既有行为必须一字不差。"""

    def test_composition_root_defaults_to_anonymous_and_unlimited(self) -> None:
        with support.patched_env():
            service = create_default_service(llm=None, require_api_key=False)
            self.assertEqual(service.auth.mode, "none")
            self.assertFalse(service.auth.enabled)
            assert service.admission is not None
            self.assertFalse(service.admission.limited)
            self.assertIsInstance(
                service.admission.reserve("x", 3), Reservation
            )

    def test_unconfigured_service_needs_no_headers(self) -> None:
        with support.offline_service() as service:
            response = handle("GET", "/v1/meta", {}, None, service=service)
            self.assertEqual(response.status, 200)
            self.assertEqual(response.body["auth"]["mode"], "none")
            self.assertFalse(response.body["auth"]["required"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
