"""测试公共设施。

放在 `tests/` 根目录下、不做成包：`unittest discover -s tests` 与 pytest
都会把这个目录放进 `sys.path`，于是 `import support` 在两种跑法下都成立，
不必额外配置。

**本套件不联网。** 全部用例走 `MockLLMProvider`（它按提示词内容合成结构合法、
引用合法的输出，并按 `(章节, 故障类型)` 注入故障），时间走固定时钟。
这样测试既快又确定，也不需要任何凭据 —— 需要真实模型的验证属于
`tools/probe_models.py` 的职责，不进 CI。
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest import mock
from zoneinfo import ZoneInfo

from bazi_jiedu.application.dto import ReadingRequest
from bazi_jiedu.application.ports import TaskRecord
from bazi_jiedu.application.runner import BackgroundRunner
from bazi_jiedu.application.service import ReadingService, create_default_service
from bazi_jiedu.domain.models.chart_view import ChartView
from bazi_jiedu.domain.models.evidence import EvidenceBundle
from bazi_jiedu.domain.models.report import ReadingReport
from bazi_jiedu.infrastructure.config import ENV_PREFIX
from bazi_jiedu.infrastructure.llm.mock import MockLLMProvider

__all__ = [
    "TESTS_DIR",
    "ROOT",
    "FIXTURES",
    "HANGZHOU",
    "CHENGDU",
    "HARBIN",
    "ALL_CHARTS",
    "FIXED_NOW",
    "load_chart",
    "clock",
    "make_service",
    "offline_service",
    "make_request",
    "read_report",
    "prepare",
    "wait_for",
    "pii_tokens",
    "serialize",
    "clean_env",
    "ENV_FILE_DISABLED",
    "patched_env",
]

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
FIXTURES = TESTS_DIR / "fixtures"

# 三份真实排盘结果，刻意覆盖三种不同局面：
#   杭州女 · 乙木生巳月 → 身弱伤官格
#   成都男 · 辛金生亥月 → 偏弱，且调候与扶抑方向冲突
#   哈尔滨男 · 丁火生丑月 → 身弱食神格，冬季需调候
# 只用一份数据的话，"旺衰分支""调候冲突""大运顺逆"这些分支根本走不到。
HANGZHOU = "chart_female_hangzhou.json"
CHENGDU = "chart_male_chengdu.json"
HARBIN = "chart_male_harbin_winter.json"
ALL_CHARTS = (HANGZHOU, CHENGDU, HARBIN)

# 固定的"现在"。大运定位与流年区间都读它，固定后结果可复现。
FIXED_NOW = datetime(2026, 10, 10, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))

_CACHE: dict[str, dict[str, Any]] = {}


# --------------------------------------------------------------------------- #
# 环境隔离
# --------------------------------------------------------------------------- #
#
# 这一段在导入时就执行，因为它要影响的是**之后所有**读配置的调用。
#
# 两件真实会发生的事：
#
#   1. 开发者本机可能导出了真实 Key（他正准备跑真实报告，这是最自然的
#      使用方式）。而 `TestCredentialGrace` 里"生成路径缺 Key 应当失败"
#      这条断言读的正是进程环境 —— 于是它反过来红，红得毫无道理。
#   2. 项目根的 `.env`（哪怕是合规用途）会悄悄改变测试读到的配置。
#      测试因此"在别人机器上"表现不同，而这类失败最难归因。
#
# 所以主动清空：删掉全部 `BAZI_JIEDU_*`，并把 `.env` 的落点指到一个
# 不存在的文件。需要验证环境变量或 `.env` 行为的用例，自己显式注入
# `Settings.from_env({...})` 或构造临时文件 —— 那时候的"读到什么"
# 是写在用例里的，不是碰运气碰来的。
ENV_FILE_DISABLED = str(TESTS_DIR / "_no_env_file_for_tests")


def clean_env(**overrides: str) -> dict[str, str]:
    """一份与本机解耦的环境变量表，供子进程与 `patch.dict` 使用。

    **只此一份**。此前三处测试各自写了一遍"过滤 BAZI_JIEDU_*"，
    其中两处顺手把 `BAZI_JIEDU_ENV_FILE` 这个哨兵也滤掉了 ——
    于是查找逻辑退回到"向上找 `.env`"，又把开发者本机那份读了回来。
    各写一份清单的写法迟早分叉，而分叉的后果是"某几条断言在
    某台机器上换个结果"，最难查的那一类。

    `overrides` 里可以覆盖任何值，包括那个哨兵 —— 想在用例里
    指定临时 `.env` 的人，本来就该显式说出来。
    """
    env = {key: value for key, value in os.environ.items() if not key.startswith(ENV_PREFIX)}
    env[f"{ENV_PREFIX}ENV_FILE"] = ENV_FILE_DISABLED
    env.update(overrides)
    return env


os.environ[f"{ENV_PREFIX}ENV_FILE"] = ENV_FILE_DISABLED
for _name in [name for name in os.environ if name.startswith(ENV_PREFIX)]:
    if _name != f"{ENV_PREFIX}ENV_FILE":
        del os.environ[_name]


def load_chart(name: str = HANGZHOU) -> dict[str, Any]:
    """读取排盘结果。结果缓存 —— 解析同一份 JSON 几十次纯属浪费。"""
    if name not in _CACHE:
        raw = json.loads((FIXTURES / name).read_text("utf-8"))
        assert isinstance(raw, dict)
        _CACHE[name] = raw
    return _CACHE[name]


def clock() -> datetime:
    return FIXED_NOW


def make_service(**kwargs: Any) -> ReadingService:
    """装配一个离线可用的服务。"""
    kwargs.setdefault("llm", MockLLMProvider())
    kwargs.setdefault("clock", clock)
    return create_default_service(**kwargs)


@contextmanager
def patched_env(**overrides: str) -> Iterator[None]:
    """临时把进程环境换成一份"与本机解耦 + 指定覆盖"的配置。

    给"装配根读到某组配置之后会怎样"这类用例用。直接 `patch.dict` 也行，
    但每处都要自己记得清掉本机凭据与 `.env` 哨兵 —— 少写一步，
    用例就会在某台机器上换个结果，而这种失败最难归因。
    """
    with mock.patch.dict(os.environ, clean_env(**overrides), clear=True):
        yield


@contextmanager
def offline_service(**kwargs: Any) -> Iterator[ReadingService]:
    """用完即关的离线服务。

    每个服务都持有一个线程池。测试里随手 new 几十个而不关闭，
    整套跑下来会留下几十个空闲线程 —— 在 CI 上表现为"跑着跑着就慢了"，
    而且很难归因。用上下文管理器把关闭这件事变成不可能忘。

    需要显式控制并发额度或故障注入的用例，自己传 `runner` / `llm`。
    """
    runner: BackgroundRunner = kwargs.pop("runner", None) or BackgroundRunner(
        max_workers=4, max_concurrency=4
    )
    service = make_service(runner=runner, **kwargs)
    try:
        yield service
    finally:
        runner.shutdown(wait=False)


def make_request(chart: Mapping[str, Any] | None = None, **overrides: Any) -> ReadingRequest:
    payload: dict[str, Any] = {"chart": load_chart() if chart is None else chart}
    payload.update(overrides)
    return ReadingRequest.from_mapping(payload)


def read_report(service: ReadingService | None = None, **overrides: Any) -> ReadingReport:
    """同步生成一份报告，最常用的入口。"""
    svc = service or make_service()
    return svc.read(make_request(**overrides))


def prepare(
    service: ReadingService | None = None, **overrides: Any
) -> tuple[ChartView, EvidenceBundle]:
    svc = service or make_service()
    return svc.prepare(make_request(**overrides))


def wait_for(service: ReadingService, task_id: str, *, timeout: float = 30.0) -> TaskRecord:
    """轮询到任务进入终态。超时即失败 —— 让测试挂掉，不要静默继续。"""
    deadline = time.monotonic() + timeout
    record = service.get_task(task_id)
    while time.monotonic() < deadline:
        record = service.get_task(task_id)
        if record.status in ("succeeded", "partial", "failed", "expired"):
            return record
        time.sleep(0.02)
    raise AssertionError(f"任务 {task_id} 在 {timeout}s 内未进入终态，当前 {record.status!r}")


def pii_tokens(raw: Mapping[str, Any]) -> tuple[str, ...]:
    """从原始排盘结果里提取"不该出现在报告中"的字面量。

    刻意从**原始输入**反推、而不是把期望值写死在测试里：
    换一份排盘结果时，这套断言自动跟着走，不会因为没人更新常量而失效。
    """
    tokens: set[str] = set()

    profile = raw.get("profile")
    if isinstance(profile, Mapping):
        for key in ("localTime", "solarDate"):
            value = profile.get(key)
            if isinstance(value, str) and value:
                tokens.add(value)
                tokens.add(value.split(" ")[0])  # 日期部分
        location = profile.get("location")
        if isinstance(location, Mapping):
            name = location.get("name")
            if isinstance(name, str) and name:
                tokens.add(name)
            for key in ("longitude", "latitude"):
                value = location.get(key)
                if value is not None:
                    tokens.add(str(value))

    calendar = raw.get("calendar")
    if isinstance(calendar, Mapping):
        for key in (
            "clockTime",
            "standardTime",
            "trueSolarTime",
            "utcTime",
            "jieStartTime",
            "nextJieTime",
            "dayBasisDate",
        ):
            value = calendar.get(key)
            if isinstance(value, str) and value:
                tokens.add(value)
                tokens.add(value.split(" ")[0])

    return tuple(sorted(tokens))


def serialize(value: Any) -> str:
    """把任意结构压成一段文本，供"不得包含某某字面量"这类断言使用。

    `default=str` 而不是让它抛错：这里的目标是**尽可能地查**，
    遇到不认识的类型也要把它化成文本参与比对，而不是跳过。
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
