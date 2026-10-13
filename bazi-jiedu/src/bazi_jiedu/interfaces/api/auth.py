"""身份识别：把请求头翻译成"这是谁"。

## 为什么鉴权必须**可配**，而不是默认开启

最直觉的做法是"缺 `X-WX-OPENID` 就 401"—— 小程序云托管会自动注入这个头，
看起来严丝合缝。但 `router.handle` 是**全部 HTTP 入口的公共内核**，
`bazi-web` 走公网直连、CLI 与 Skill 走进程内调用，它们都拿不到那个头。
硬性 fail-closed 的结果是 Web 端全线 401，而不是"更安全"。

所以模式做成配置项，且**默认 `none`**：默认值要保证"谁都没配也能跑"。
代价是"忘了配就裸奔"，这个代价用启动警告来偿还（与 `llm=mock` 同一套
做法）—— 宁可吵，不可静默敞开。

## 为什么身份要哈希后再当限流键

`token` 模式下，身份键若直接用密钥本身，它就会出现在 `/health` 的
快照、限流日志、以及任何 dump 出来的状态里 —— 一处日志泄漏就把密钥
送出去了。只取哈希前若干位，既能稳定区分不同密钥，又不泄任何东西。
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping

from ...application.ports import ANONYMOUS_IDENTITY
from ...domain.errors import UnauthorizedError

__all__ = ["ANONYMOUS_IDENTITY", "identity_from_headers"]

# 未启用鉴权时的身份键。所有匿名调用共用一个桶 —— 这是刻意的：
# 默认模式下唯一能做的就是"全局限流"，编造一个每请求不同的假身份
# 只会让限流形同虚设。（取值定义在端口层，供应用层同用一份。）
_OPENID_HEADER = "x-wx-openid"
_AUTHORIZATION_HEADER = "authorization"
_API_TOKEN_HEADER = "x-api-token"


def _lowered(headers: Mapping[str, str]) -> dict[str, str]:
    return {str(key).lower(): str(value) for key, value in headers.items()}


def identity_from_headers(
    headers: Mapping[str, str], *, mode: str, token: str = ""
) -> str:
    """按模式解析身份。解析不出合法身份即抛 `UnauthorizedError`。

    `mode` 必须是已校验的合法取值（配置层保证），因此这里不做兜底 ——
    兜底会把"配置写错"变成"安静地放行"，而那正是鉴权最不该有的失败方式。
    """
    lookup = _lowered(headers)

    if mode == "none":
        return ANONYMOUS_IDENTITY

    if mode == "wx-openid":
        openid = (lookup.get(_OPENID_HEADER) or "").strip()
        if not openid:
            raise UnauthorizedError(
                "缺少调用者身份：本服务已开启微信鉴权，请通过微信云托管调用"
                "（容器会自动注入 X-WX-OPENID）",
                detail={"mode": mode, "expectedHeader": "X-WX-OPENID"},
            )
        return openid

    if mode == "token":
        presented = _bearer(lookup) or (lookup.get(_API_TOKEN_HEADER) or "").strip()
        if not presented:
            raise UnauthorizedError(
                "缺少访问令牌：请在 Authorization: Bearer <token> 或 X-Api-Token 中携带",
                detail={"mode": mode, "expectedHeader": "Authorization: Bearer <token>"},
            )
        # 定长比较，避免用响应时间反推密钥（`==` 会在首个不同字节处短路）。
        if not hmac.compare_digest(presented, token):
            raise UnauthorizedError(
                "访问令牌无效",
                detail={"mode": mode},
            )
        return f"token:{hashlib.sha256(presented.encode('utf-8')).hexdigest()[:12]}"

    # 走不到：配置层已把 mode 限定在 AUTH_MODES 里。真到了这里说明
    # 有人绕过配置直接调用，报错比放行安全。
    raise UnauthorizedError(
        f"未知的鉴权模式：{mode!r}", detail={"mode": mode}
    )


def _bearer(lookup: Mapping[str, str]) -> str:
    raw = lookup.get(_AUTHORIZATION_HEADER) or ""
    prefix = "bearer "
    if raw[: len(prefix)].lower() != prefix:
        return ""
    return raw[len(prefix) :].strip()
