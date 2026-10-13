"""极简 HTTP 客户端。

"核心零第三方依赖"是本项目的硬约束 —— 因为最终要能塞进小程序后端、
云函数与 WorkBuddy Skill，多一个依赖就多一道部署门槛。所以这里用
标准库 `urllib.request` 自己实现 JSON POST，而不是引入 requests/httpx。

代价要说清楚：`urllib` **每次请求都重新建连**（含一次 TLS 握手），
单次调用比连接池方案多约 100—300ms。一次解读约 6—8 次调用，
累计多出 1—2 秒。对于"用户提交后轮询结果"的异步接口，这个量级可接受；
若将来要压到 1 秒内，换成 `httpx` 连接池即可 ——
调用方只依赖 `LLMProvider` 协议，换实现不动业务代码。

两个异常刻意不继承 `JieduError`：本模块是通用传输层，
不该知道"大模型"或"HTTP 状态码在解读业务里意味着什么"。
由各适配器把它们翻译成领域异常。
"""

from __future__ import annotations

import importlib
import json
import ssl
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any, Final

__all__ = [
    "HttpStatusError",
    "HttpTransportError",
    "post_json",
    "ssl_context",
]

DEFAULT_USER_AGENT: Final[str] = "bazi-jiedu/0.1"

# 错误响应体只读这么多字节：用来在日志/异常里说明原因，
# 不把上游可能上千行的 body 全灌进异常信息。
_MAX_ERROR_BODY: Final[int] = 1200

_CONTEXT: ssl.SSLContext | None = None


class HttpTransportError(Exception):
    """没能拿到一个可解析的响应体（连接失败、超时、TLS 失败、空响应、非 JSON）。

    归在一起的理由：对调用方而言这三种情况的处理方式是一样的 ——
    重试一次通常能好，重试不好就是环境问题，都该映射成"上游不可用"。
    """


class HttpStatusError(Exception):
    """对方明确回了一个非 2xx 状态码。"""

    def __init__(self, status: int, body: str, url: str) -> None:
        super().__init__(f"HTTP {status} ← {url}：{body[:_MAX_ERROR_BODY]}")
        self.status = status
        self.body = body
        self.url = url

    @property
    def retryable(self) -> bool:
        """该状态码是否值得重试。

        429（限流）与 5xx（上游故障）值得；408/409/425 属于罕见的
        瞬时冲突，一并算上。其余 4xx 是请求本身的问题，重试只是浪费。
        """
        return self.status in (408, 409, 425, 429) or self.status >= 500


def ssl_context() -> ssl.SSLContext:
    """构造（并缓存）TLS 上下文。

    处理一个很常见的环境坑：某些 Python 发行版自带的 CA 证书库为空
    （macOS 上的独立构建、部分精简容器镜像），表现为
    `SSLCertVerificationError: unable to get local issuer certificate`。
    遇到这种环境时回落到 `certifi` 的证书包（若已安装）。

    只在证书库确实为空时才尝试 certifi，避免在正常环境下
    覆盖掉系统证书库（企业内网自签 CA 就依赖系统库）。
    """
    global _CONTEXT
    if _CONTEXT is not None:
        return _CONTEXT

    context = ssl.create_default_context()
    if not _has_ca_certificates(context):
        # 用 importlib 而不是 `import certifi`：certifi 是可选依赖，
        # 直接 import 会让静态检查在未安装它的环境里报"找不到模块"。
        try:
            certifi = importlib.import_module("certifi")
        except ImportError:
            pass
        else:
            where = getattr(certifi, "where", None)
            if callable(where):
                context.load_verify_locations(where())
    _CONTEXT = context
    return context


def post_json(
    url: str,
    payload: Mapping[str, Any],
    *,
    headers: Mapping[str, str] | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """POST 一个 JSON 对象，返回解析后的 JSON 对象。

    不重试、不缓存、不记日志 —— 这些策略属于调用方。
    """
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json; charset=utf-8")
    request.add_header("Accept", "application/json")
    request.add_header("User-Agent", DEFAULT_USER_AGENT)
    for name, value in (headers or {}).items():
        request.add_header(name, value)

    try:
        with urllib.request.urlopen(
            request, timeout=timeout, context=ssl_context()
        ) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise HttpStatusError(exc.code, _read_error_body(exc), url) from exc
    except urllib.error.URLError as exc:
        raise HttpTransportError(f"无法连接 {url}：{exc.reason}") from exc
    except TimeoutError as exc:  # socket.timeout 自 3.10 起是 TimeoutError 的别名
        raise HttpTransportError(f"请求超时（{timeout:g}s）：{url}") from exc
    except ssl.SSLError as exc:
        raise HttpTransportError(f"TLS 握手失败（{url}）：{exc}") from exc
    except OSError as exc:
        raise HttpTransportError(f"网络故障（{url}）：{exc}") from exc

    text = raw.decode("utf-8", errors="replace")
    if not text.strip():
        raise HttpTransportError(f"响应体为空（{url}）")

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise HttpTransportError(
            f"响应不是合法 JSON（{url}）：{exc.msg}（前 200 字符：{text[:200]}）"
        ) from exc

    if not isinstance(data, dict):
        raise HttpTransportError(f"响应顶层不是 JSON 对象（{url}）：{type(data).__name__}")
    return data


# --------------------------------------------------------------------------- #
# 内部
# --------------------------------------------------------------------------- #

def _has_ca_certificates(context: ssl.SSLContext) -> bool:
    try:
        stats = context.cert_store_stats()
    except (AttributeError, ssl.SSLError):  # pragma: no cover - 平台差异
        return True
    return bool(stats.get("x509_ca"))


def _read_error_body(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read()
    except Exception:  # noqa: BLE001 - 读错误体失败不该掩盖原始错误
        return ""
    return raw.decode("utf-8", errors="replace")[:_MAX_ERROR_BODY]
