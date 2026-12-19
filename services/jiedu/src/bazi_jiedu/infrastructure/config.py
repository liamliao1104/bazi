"""配置装配：环境变量（或 `.env` 文件）→ `Settings`。

四条规矩：

1. **模型名、基址、温度等都不硬编码在业务代码里**，全部经由本模块流入。
   换厂商、换型号、调温度只改环境变量或部署配置，不动一行代码。
2. **API Key 只从环境变量或 `.env` 读**，绝不落进代码、文档、测试与日志。
   本模块提供 `redacted()`，任何要把配置输出给外界的地方（健康检查、
   `/v1/meta`、日志）都必须用它，而不是 `dataclasses.asdict`。
3. **非法值立即报错，不做静默纠正**。把 `temperature=abc` 悄悄当成 0.6，
   会让线上跑着一套谁也不知道的参数；宁可启动就失败。
4. **环境变量永远压过 `.env`**。`.env` 是"本机默认值"，不是"覆盖线上配置的手段" ——
   反过来的话，一个陈旧的 `.env` 能悄悄盖掉部署方显式传进来的参数，
   而这种事故从现象上完全看不出是谁在生效。
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from ..domain.errors import ConfigurationError

__all__ = [
    "Settings",
    "DEFAULT_BASE_URL",
    "ENV_PREFIX",
    "AUTH_MODES",
    "load_env_file",
    "missing_api_key_error",
    "validate_api_key",
]

logger = logging.getLogger("bazi_jiedu.config")

DEFAULT_BASE_URL: Final[str] = "https://open.bigmodel.cn/api/paas/v4"
ENV_PREFIX: Final[str] = "BAZI_JIEDU_"
ENV_FILE_NAME: Final[str] = ".env"

# 支持的身份校验模式。见 `Settings.auth_mode` 的说明。
AUTH_MODES: Final[tuple[str, ...]] = ("none", "wx-openid", "token")


def missing_api_key_error() -> ConfigurationError:
    """缺少 API Key 时的统一错误。

    抽成函数是为了给两处共用：`Settings.validate` 的启动校验，
    与 `MissingApiKeyProvider.complete` 的调用时报错。同一件事给出
    两套文案，排障的人会以为是两个不同的问题。
    """
    return ConfigurationError(
        "未配置智谱 API Key。请把 "
        f"{ENV_PREFIX}ZHIPU_API_KEY 写进项目根目录的 .env"
        f"（可从 .env.example 复制一份），或设为环境变量；"
        "也可以调用时显式传入 api_key。",
        detail={"envVar": f"{ENV_PREFIX}ZHIPU_API_KEY", "envFile": ENV_FILE_NAME},
    )

def discover_env_file() -> Path | None:
    """找到该读的 `.env` 文件，找不到就返回 `None`。

    顺序固定为：`{ENV_PREFIX}ENV_FILE` 显式指定 → 从当前目录逐级向上找。

    向上找而不是只看当前目录，是因为调用方的工作目录并不总是项目根：
    在 `tests/`、`tools/` 子目录下敲命令是很自然的事，这时候要求
    "请先 cd 到根目录"既没必要也容易被忘掉。限定向上 4 层是有意的 ——
    再往上就可能撞到不相干的目录，读到别人家的 `.env` 比读不到更糟。
    """
    explicit = os.environ.get(f"{ENV_PREFIX}ENV_FILE", "").strip()
    if explicit:
        return Path(explicit).expanduser()

    here = Path.cwd()
    for base in (here, *list(here.parents)[:3]):
        candidate = base / ENV_FILE_NAME
        if candidate.is_file():
            return candidate
    return None


def load_env_file(path: Path | None = None) -> dict[str, str]:
    """读取 `.env`，返回其中的配置项。

    **只认 `BAZI_JIEDU_` 前缀的键**：这个文件是给本项目的配置留的口子，
    不是往进程环境里注入任意变量的后门。放行 `PATH`、`PYTHONPATH`、
    `LD_PRELOAD` 这类变量的后果（找不到命令、加载到别的库、行为随
    一个文本文件漂移）比"少配一项"严重得多，而且极难排查。
    非本前缀的行静默忽略 —— 一个 `.env` 里同时放别家工具的配置很常见，
    为此报错是没事找事。

    解析规则刻意保持最小：`KEY=VALUE`、`#` 开头为注释、容忍 `export `
    前缀与包裹值的单双引号。**不做变量插值、不做多行值** —— 需要这些
    的人应该去用真正的配置管理系统，而不是让一个手写解析器慢慢长成
    半成品 shell。

    文件不存在或读不动时返回空字典：缺 `.env` 从来不是错误，
    环境变量本身就已经够用了。
    """
    resolved = path if path is not None else discover_env_file()
    if resolved is None:
        return {}
    if not resolved.is_file():
        # "不存在"与"读不动"要分开：前者通常就是没配（很正常），
        # 后者是权限或编码出了问题（值得让人看见）。把两者都报成警告，
        # 会让真正的配置问题淹在噪音里。
        logger.debug("%s 不存在，跳过", resolved)
        return {}

    try:
        text = resolved.read_text(encoding="utf-8")
    except OSError as exc:
        # 读不动时不该让服务起不来：`.env` 只是便利层，
        # 真正生效的配置源在环境变量那儿。
        logger.warning("无法读取 %s（%s），已忽略", resolved, exc.strerror or exc)
        return {}

    values: dict[str, str] = {}
    for number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        if not sep:
            logger.debug("%s 第 %d 行不是 KEY=VALUE，已跳过", resolved, number)
            continue
        key = key.strip()
        if not key.startswith(ENV_PREFIX):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value

    if values:
        # 只报数量与文件名，**绝不打印取值** —— 这个文件里通常放着 Key。
        logger.debug("已从 %s 读取 %d 项配置", resolved, len(values))
    return values


def validate_api_key(key: str) -> None:
    """校验 Key 的**字面形态**，不校验它对不对（那是上游的事）。

    只拦一种情况：含非 ASCII 字符。它绝不能作为 HTTP 请求头发出去，
    而且失败的方式极难认——`urllib` 会抛
    `'latin-1' codec can't encode characters in position 7-14`，
    然后这个错误会被当作**某一节生成失败**吞进报告里，最终呈现为
    "部分成功，有一节未能生成"。用户看到的是一个编码术语，
    而不是"你的 Key 写错了"。

    真实触发场景很常见：从聊天窗口复制 Key 时带进一个中文说明或
    一个全角标点。这种事必须在**配置校验**这一层拦下，因为那是
    唯一一个还能说出人话的位置。
    """
    if not key or key.isascii():
        return
    position = next(index for index, char in enumerate(key) if not char.isascii())
    # 只报位置，不回显字符：Key 是秘密，报错信息常常进日志。
    raise ConfigurationError(
        f"API Key 含非 ASCII 字符（第 {position + 1} 个字符起），无法作为 "
        "HTTP 请求头发送。常见原因是复制时带入了中文说明或全角标点，"
        f"请检查 .env 里 {ENV_PREFIX}ZHIPU_API_KEY 这一行是否只有密钥本身。",
        detail={
            "envVar": f"{ENV_PREFIX}ZHIPU_API_KEY",
            "envFile": ENV_FILE_NAME,
            "position": position,
        },
    )


_LOG_LEVELS: Final[frozenset[str]] = frozenset(
    {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"}
)


@dataclass(frozen=True, slots=True)
class Settings:
    """解读服务的全部可配置项。"""

    api_key: str = ""
    base_url: str = DEFAULT_BASE_URL
    # 模型提供方。`mock` 供离线开发、演示页与 CI 使用 —— 它不发起任何
    # 网络请求，输出结构合法但内容无意义。生产环境误设会让整站报告
    # 变成假货，所以 `/v1/meta` 与启动横幅都会显著暴露这个取值。
    llm: str = "zhipu"
    flagship_model: str = "glm-4.6"
    # 降级档原本用 `glm-4.6-flash`（与主力档同代，看起来最合理），
    # 但实测在真实账号上返回 **HTTP 403 + code 1220「您无权访问」** ——
    # 该型号需要单独开通。默认值必须是"开箱就能跑"的型号：一个默认降级档
    # 需要用户先去开通才能用，等于把降级链默认关掉，而且要到主力档
    # 真正失败的那一刻才会暴露。`glm-4.5-flash` 实测可用。
    fallback_model: str = "glm-4.5-flash"
    temperature: float = 0.6
    max_tokens: int = 4096
    section_timeout: float = 180.0
    max_attempts: int = 3
    max_concurrency: int = 4
    # None = 不下发 thinking 字段，沿用账号侧默认。
    #
    # **注意 `glm-4.6` 的账号侧默认是"开"**，而在本项目上开着的代价实测如下
    # （同一节 life_blueprint / standard 的对比）：
    #
    #     未设      → completion 3583 tokens（占 4096 预算的 87%），单节 105 秒
    #     false     → completion  789 tokens（占 19%），            单节  27 秒
    #
    # 87% 的预算被思维链吃掉意味着 `detailed` 篇幅档必然截断；截断后的响应
    # 只有 `reasoning_content`、没有正文，会被判失败并触发整条降级链。
    # 所以**部署时应当显式设为 false**（`.env.example` 里已这么写）。
    #
    # 这里保留三态、不把默认改成 False，是因为"不下发"是一个独立且有用的语义：
    # 换成非智谱网关时，该字段可能根本不存在，硬塞一个 `thinking` 过去更糟。
    enable_thinking: bool | None = None
    strategy: str = "sectioned"
    cache_ttl: int = 21600
    cache_max_items: int = 256
    task_ttl: int = 1800
    enable_moderation: bool = False

    # ---------------------------------------------------------- 鉴权与配额 --
    # 服务端身份校验模式。取值：
    #
    #   none        不校验。**默认值**，为了不打死 Web 端与本地开发 ——
    #               `bazi-web` 走公网直连，拿不到 `X-WX-OPENID`；把校验
    #               做成默认开启，Web 会全线 401。
    #   wx-openid   从 `X-WX-OPENID` 读身份（微信云托管的容器会自动注入）。
    #   token       从 `Authorization: Bearer <token>` 或 `X-Api-Token`
    #               读共享密钥，须与 `auth_token` 相等。
    #
    # 默认 `none` 等于"忘了配就裸奔"，所以 `serve` 会在启动时打醒目警告
    # （与 `llm=mock` 同样的处理方式）—— 这种事故不能靠"记得去配"来避免。
    auth_mode: str = "none"
    # `token` 模式下的共享密钥。**只暴露"是否已配置"**，绝不进 `redacted()`。
    auth_token: str = ""
    # 按身份的限流窗口与额度。额度以**章节单元**计（= 本次请求要生成的章节数），
    # 而不是以提交次数计 —— 后者会漏掉放大系数：一次 16 节的请求最坏
    # 触发 16 × MAX_ATTEMPTS 次模型调用，按"1 次"计等于给攻击者放大了 48 倍。
    # 0 表示不限制。
    rate_limit_window_seconds: int = 3600
    rate_limit_section_units: int = 0
    # 本实例每（自然）日的 token 预算上限，0 表示不限。
    # 这是**最后一道账单闸门**：按身份限流防的是"某个人刷"，预算防的是
    # "很多个人一起刷"或"某个身份被大量注册"。触顶即整体熔断，
    # 直到额度按日重置。
    daily_token_budget: int = 0
    # 提交时按每节预留的 token 估算值，用于"先占额、后结算"。
    # 取 2000 是实测量级（关掉思维链后单节 completion 约 789 tokens，
    # 加上提示词与重试余量）—— 宁可估高一点：估低了会让熔断失守。
    token_reserve_per_section: int = 2000

    log_level: str = "INFO"

    # ---------------------------------------------------------------- 装配 --
    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        require_api_key: bool = False,
    ) -> Settings:
        """从环境变量与 `.env` 读取配置。

        `env` 可注入，测试不必污染真实环境变量。**显式传入 `env` 时
        不读 `.env`** —— 测试要的是确定性，不该被开发者本机的
        `.env` 影响；这也就意味着"测试通过"与"本机能跑"是两件独立的事，
        而不是互相掩盖。

        真实环境变量优先于 `.env`：`.env` 是本机默认值，不是覆盖
        线上配置的手段。详见模块开头第 4 条。

        `require_api_key=True` 时缺 Key 直接报错；组合根用的是 False ——
        因为测试与离线演示会注入 Mock 模型，此时没有 Key 也是合法的。
        真正的把关有两条，各管一段：

            - **生成路径**（`bazi-jiedu read`、组合根默认参数）缺 Key 即失败，
              不留"能启动但生成不了"的模糊状态；
            - **能力查询路径**（`serve`、`meta`、`sections`）允许缺 Key 装配，
              由 `MissingApiKeyProvider` 在被真正调用时报同一条错 ——
              这样部署方在配好凭据前也能先问出服务能力、探到健康状态。
        """
        # 两者的合并顺序就是这个类最重要的一条语义：**环境变量压过 .env**。
        # 显式传入 `env` 时连 `.env` 都不读 —— 测试要确定性，本机恰好
        # 有个 `.env` 不该让同一份断言在两个人机器上跑出两种结果。
        file_defaults: Mapping[str, str] = {} if env is not None else load_env_file()
        base: Mapping[str, str] = os.environ if env is None else env
        source: Mapping[str, str] = {**file_defaults, **base}

        settings = cls(
            api_key=_str(source, "ZHIPU_API_KEY", ""),
            base_url=_str(source, "BASE_URL", DEFAULT_BASE_URL).rstrip("/"),
            llm=_str(source, "LLM", "zhipu").lower(),
            flagship_model=_str(source, "MODEL_FLAGSHIP", "glm-4.6"),
            fallback_model=_str(source, "MODEL_FALLBACK", "glm-4.5-flash"),
            temperature=_float(source, "TEMPERATURE", 0.6),
            max_tokens=_int(source, "MAX_TOKENS", 4096),
            section_timeout=_float(source, "SECTION_TIMEOUT", 180.0),
            max_attempts=_int(source, "MAX_ATTEMPTS", 3),
            max_concurrency=_int(source, "MAX_CONCURRENCY", 4),
            enable_thinking=_optional_bool(source, "ENABLE_THINKING"),
            strategy=_str(source, "STRATEGY", "sectioned"),
            cache_ttl=_int(source, "CACHE_TTL", 21600),
            cache_max_items=_int(source, "CACHE_MAX_ITEMS", 256),
            task_ttl=_int(source, "TASK_TTL", 1800),
            enable_moderation=_bool(source, "ENABLE_MODERATION", False),
            auth_mode=_str(source, "AUTH_MODE", "none").lower(),
            auth_token=_str(source, "AUTH_TOKEN", ""),
            rate_limit_window_seconds=_int(source, "RATE_LIMIT_WINDOW_SECONDS", 3600),
            rate_limit_section_units=_int(source, "RATE_LIMIT_SECTION_UNITS", 0),
            daily_token_budget=_int(source, "DAILY_TOKEN_BUDGET", 0),
            token_reserve_per_section=_int(source, "TOKEN_RESERVE_PER_SECTION", 2000),
            log_level=_str(source, "LOG_LEVEL", "INFO").upper(),
        )
        settings.validate(require_api_key=require_api_key)
        return settings

    # ---------------------------------------------------------------- 校验 --
    def validate(self, *, require_api_key: bool = True) -> None:
        """校验取值范围。非法即抛 `ConfigurationError`，并指明是哪个变量。"""
        if require_api_key:
            if not self.api_key.strip():
                raise missing_api_key_error()
            # 形态校验放在这条分支里，因为 `require_api_key` 正是
            # "本次装配会不会真的用到凭据"的信号。
            #
            # 理由：**"Key 写坏了"在能力层面等同于"Key 还没有"** ——
            # 两者都是"没有可用凭据"。而缺凭据本来就有一条合法的宽容路径
            # （`serve` 先起来、`/health` 与 `/v1/meta` 照常可用），
            # 写坏凭据没理由比它更严：那会把自检能力一起关掉，
            # 而排查的人连"服务支持哪些章节"都问不出来。
            # 生成路径上的把关由组合根与 `ZhipuLLMProvider` 负责，
            # 它们报出的仍是这条清晰文案。
            if self.llm != "mock":
                validate_api_key(self.api_key)
        if not self.base_url.startswith(("http://", "https://")):
            raise _invalid("BASE_URL", self.base_url, "必须以 http:// 或 https:// 开头")
        if not self.flagship_model.strip():
            raise _invalid("MODEL_FLAGSHIP", self.flagship_model, "不能为空")
        if not self.fallback_model.strip():
            raise _invalid("MODEL_FALLBACK", self.fallback_model, "不能为空")
        if not 0.0 <= self.temperature <= 2.0:
            raise _invalid("TEMPERATURE", self.temperature, "取值范围 0.0—2.0")
        if not 256 <= self.max_tokens <= 32768:
            raise _invalid("MAX_TOKENS", self.max_tokens, "取值范围 256—32768")
        if not 5.0 <= self.section_timeout <= 900.0:
            raise _invalid("SECTION_TIMEOUT", self.section_timeout, "取值范围 5—900 秒")
        if not 1 <= self.max_attempts <= 5:
            raise _invalid("MAX_ATTEMPTS", self.max_attempts, "取值范围 1—5")
        if not 1 <= self.max_concurrency <= 16:
            raise _invalid("MAX_CONCURRENCY", self.max_concurrency, "取值范围 1—16")
        if self.cache_ttl <= 0:
            raise _invalid("CACHE_TTL", self.cache_ttl, "必须为正数秒")
        if self.cache_max_items <= 0:
            raise _invalid("CACHE_MAX_ITEMS", self.cache_max_items, "必须为正整数")
        if self.task_ttl <= 0:
            raise _invalid("TASK_TTL", self.task_ttl, "必须为正数秒")
        if self.log_level not in _LOG_LEVELS:
            raise _invalid("LOG_LEVEL", self.log_level, "取值示例：DEBUG / INFO / WARNING")
        if self.strategy not in ("sectioned", "skeleton_first"):
            raise _invalid("STRATEGY", self.strategy, "取值：sectioned / skeleton_first")
        if self.llm not in ("zhipu", "mock"):
            raise _invalid("LLM", self.llm, "取值：zhipu / mock")
        if self.auth_mode not in AUTH_MODES:
            raise _invalid("AUTH_MODE", self.auth_mode, f"取值：{' / '.join(AUTH_MODES)}")
        if self.auth_mode == "token" and not self.auth_token.strip():
            # 选了 token 模式却没给密钥，等于开了一道谁都能过的门 ——
            # 比 none 更危险，因为它看起来像"已经配了鉴权"。
            raise _invalid(
                "AUTH_TOKEN", "", "AUTH_MODE=token 时必须同时设置 AUTH_TOKEN"
            )
        if self.auth_token and not self.auth_token.isascii():
            # 非 ASCII 的密钥永远不可能与 HTTP 请求头里的值相等
            # （请求头是 latin-1 编码），结果是所有请求都 401 而查不出原因。
            raise _invalid(
                "AUTH_TOKEN", "", "不能含非 ASCII 字符（HTTP 请求头无法承载）"
            )
        if self.rate_limit_window_seconds < 1:
            raise _invalid(
                "RATE_LIMIT_WINDOW_SECONDS", self.rate_limit_window_seconds, "必须为正整数秒"
            )
        if self.rate_limit_section_units < 0:
            raise _invalid(
                "RATE_LIMIT_SECTION_UNITS", self.rate_limit_section_units, "不能为负数（0 表示不限）"
            )
        if self.daily_token_budget < 0:
            raise _invalid(
                "DAILY_TOKEN_BUDGET", self.daily_token_budget, "不能为负数（0 表示不限）"
            )
        if self.token_reserve_per_section < 1:
            raise _invalid("TOKEN_RESERVE_PER_SECTION", self.token_reserve_per_section, "必须为正整数")

    # ---------------------------------------------------------------- 输出 --
    @property
    def api_key_configured(self) -> bool:
        return bool(self.api_key.strip())

    def redacted(self) -> dict[str, Any]:
        """可安全输出的配置快照 —— **永不包含 Key 本身**。

        只暴露"Key 是否已配置"这一个布尔，足够排障，
        又不会让密钥顺着健康检查接口或日志泄漏出去。
        """
        return {
            "baseUrl": self.base_url,
            "llm": self.llm,
            "flagshipModel": self.flagship_model,
            "fallbackModel": self.fallback_model,
            "temperature": self.temperature,
            "maxTokens": self.max_tokens,
            "sectionTimeout": self.section_timeout,
            "maxAttempts": self.max_attempts,
            "maxConcurrency": self.max_concurrency,
            "enableThinking": self.enable_thinking,
            "strategy": self.strategy,
            "cacheTtl": self.cache_ttl,
            "cacheMaxItems": self.cache_max_items,
            "taskTtl": self.task_ttl,
            "enableModeration": self.enable_moderation,
            "authMode": self.auth_mode,
            # 只报"配没配"，与 `apiKeyConfigured` 同一套纪律：
            # 排障需要知道的是"这道门装没装"，不是钥匙本身。
            "authTokenConfigured": bool(self.auth_token.strip()),
            "rateLimitWindowSeconds": self.rate_limit_window_seconds,
            "rateLimitSectionUnits": self.rate_limit_section_units,
            "dailyTokenBudget": self.daily_token_budget,
            "tokenReservePerSection": self.token_reserve_per_section,
            "logLevel": self.log_level,
            "apiKeyConfigured": self.api_key_configured,
        }


# --------------------------------------------------------------------------- #
# 读取辅助
# --------------------------------------------------------------------------- #

def _invalid(name: str, value: object, hint: str) -> ConfigurationError:
    env_var = f"{ENV_PREFIX}{name}"
    return ConfigurationError(
        f"配置项 {env_var} 取值非法：{value!r} —— {hint}",
        detail={"envVar": env_var, "value": str(value), "hint": hint},
    )


def _raw(source: Mapping[str, str], name: str) -> str | None:
    value = source.get(f"{ENV_PREFIX}{name}")
    if value is None:
        return None
    value = value.strip()
    return value or None


def _str(source: Mapping[str, str], name: str, default: str) -> str:
    return _raw(source, name) or default


def _int(source: Mapping[str, str], name: str, default: int) -> int:
    raw = _raw(source, name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise _invalid(name, raw, "必须是整数") from exc


def _float(source: Mapping[str, str], name: str, default: float) -> float:
    raw = _raw(source, name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise _invalid(name, raw, "必须是数字") from exc


_TRUE: Final[frozenset[str]] = frozenset({"1", "true", "yes", "on", "y"})
_FALSE: Final[frozenset[str]] = frozenset({"0", "false", "no", "off", "n"})


def _bool(source: Mapping[str, str], name: str, default: bool) -> bool:
    raw = _raw(source, name)
    if raw is None:
        return default
    lowered = raw.lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    raise _invalid(name, raw, "取值：true / false")


def _optional_bool(source: Mapping[str, str], name: str) -> bool | None:
    """三态布尔：未设置返回 None，用来表达"不干预，交给服务端默认"。

    这里不能用 `default=False` 来省事 —— "不设置"和"显式设为 false"
    是两种不同的意图，前者是"沿用上游默认"，后者是"明确关掉"。
    把两者合并，用户就没有"我不确定，先别动"这个选项了。
    """
    raw = _raw(source, name)
    if raw is None:
        return None
    lowered = raw.lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    raise _invalid(name, raw, "取值：true / false（留空表示沿用服务端默认）")
