"""申请 DTO：把外部传入的松散请求归一化成稳定结构。

与 `bazi-paipan` 的做法一致：**只做语法归一化，不做业务判断**。
真正决定"能不能解读"的判断（契约校验、章节是否存在）分别在
`chart_view` 与 `SectionRegistry` 里做，各司其职。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from ..domain.constants import (
    SUPPORTED_AUDIENCES,
    SUPPORTED_LENGTHS,
)
from ..domain.errors import InvalidOptionError
from ..domain.sections import resolve_section_set, section_set_key

__all__ = ["ReadingRequest", "SUPPORTED_STRATEGIES"]

SUPPORTED_STRATEGIES: Final[tuple[str, ...]] = ("sectioned", "skeleton_first")

# 视为"假"的取值。HTTP query 参数天然是字符串，
# 直接当真值用会让 `?cache=false` 失效。
_FALSE_TOKENS: Final[frozenset[str]] = frozenset(
    {"false", "0", "no", "n", "off", "none", "null", ""}
)


def _opt_bool(value: Any, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() not in _FALSE_TOKENS


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _pick(data: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return None


def _cascade(
    explicit: tuple[Any, ...], *layers: Mapping[str, Any], keys: tuple[str, ...]
) -> Any:
    """按「顶层显式键 → 各子对象」的顺序返回第一个非 None 值。

    这里刻意不用 `a or b` 的写法：布尔选项的显式 `False` 是假值，
    用 `or` 会被短路掉，导致「显式关闭」被忽略 —— 这是个很隐蔽的 bug。
    """
    for value in explicit:
        if value is not None:
            return value
    for layer in layers:
        found = _pick(layer, *keys)
        if found is not None:
            return found
    return None


@dataclass(frozen=True, slots=True)
class ReadingRequest:
    """一次解读请求。"""

    chart: Mapping[str, Any]
    sections: tuple[str, ...] | None = None
    audience: str = "beginner"
    length: str = "standard"
    strategy: str = "sectioned"
    show_verdicts: bool = True
    include_terms: bool = True
    # 依据（`evidence`）默认**不带**，要的显式开口。三条理由：
    # ① 它占响应体积约 57%~70%，而消费它的只有校验链路与机器消费方 ——
    #    版面与小程序一次都用不到，为它付流量和内存不值；
    # ② 依据由 Python 推导、与模型无关，换 provider 也不会变，是笔硬开销；
    # ③ 默认"不带"比默认"带"更抗遗忘：默认带意味着每个前端都要记得关，
    #    而需要记得做的事一定会有人漏 —— 漏掉的那一端就是两三倍流量。
    #
    # 它**不进缓存键**：只影响出站序列化，不改变生成内容（见 `_cache_key_for`）。
    # 加进键里会让同一份命盘因为"要不要带证据"各生成一次，白烧一遍 token。
    include_evidence: bool = False
    use_cache: bool = True
    redacted: bool = False
    client_request_id: str | None = None

    # ------------------------------------------------------------ 解析入口 --
    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> ReadingRequest:
        if not isinstance(data, Mapping):
            raise InvalidOptionError(
                f"请求体必须是对象，收到 {type(data).__name__}",
                detail={"field": "body"},
            )

        chart = _pick(data, "chart", "chartResult", "paipan", "排盘结果")
        if not isinstance(chart, Mapping):
            raise InvalidOptionError(
                "缺少 chart —— 请把 bazi-paipan 的排盘结果放在 chart 字段中传入",
                detail={"field": "chart", "contract": "docs/api-contract.md#2"},
            )

        style = _as_mapping(_pick(data, "style", "风格"))
        options = _as_mapping(_pick(data, "options", "选项"))

        audience = (
            _opt_str(_pick(data, "audience", "reader"))
            or _opt_str(_pick(style, "audience", "reader"))
            or "beginner"
        )
        if audience not in SUPPORTED_AUDIENCES:
            raise InvalidOptionError(
                f"不支持的读者类型: {audience!r}",
                detail={"field": "style.audience", "accepted": list(SUPPORTED_AUDIENCES)},
            )

        length = (
            _opt_str(_pick(data, "length"))
            or _opt_str(_pick(style, "length"))
            or "standard"
        )
        if length not in SUPPORTED_LENGTHS:
            raise InvalidOptionError(
                f"不支持的篇幅档位: {length!r}",
                detail={"field": "style.length", "accepted": list(SUPPORTED_LENGTHS)},
            )

        strategy = (
            _opt_str(_pick(data, "strategy"))
            or _opt_str(_pick(options, "strategy"))
            or "sectioned"
        )
        if strategy not in SUPPORTED_STRATEGIES:
            raise InvalidOptionError(
                f"不支持的生成策略: {strategy!r}",
                detail={"field": "options.strategy", "accepted": list(SUPPORTED_STRATEGIES)},
            )

        return cls(
            chart=chart,
            sections=_parse_sections(_pick(data, "sections", "维度")),
            audience=audience,
            length=length,
            strategy=strategy,
            show_verdicts=_opt_bool(
                _cascade(
                    # 同时接受旧名 `showReasoning`：报告结构从「推理步骤」改成
                    # 「断语 + 理由」之后，这个开关的语义没变（要不要返回正文条目），
                    # 只是名字对不上了。为一次改名让老调用方失败不值得。
                    (_pick(data, "showVerdicts", "showReasoning"),),
                    options,
                    keys=("showVerdicts", "show_verdicts", "showReasoning", "show_reasoning"),
                ),
                default=True,
            ),
            include_terms=_opt_bool(
                _cascade(
                    (_pick(data, "includeTerms"),),
                    options,
                    keys=("includeTerms", "include_terms"),
                ),
                default=True,
            ),
            include_evidence=_opt_bool(
                _cascade(
                    (_pick(data, "includeEvidence"),),
                    options,
                    keys=("includeEvidence", "include_evidence"),
                ),
                default=False,
            ),
            use_cache=_opt_bool(
                _cascade(
                    (_pick(data, "cache"),),
                    options,
                    keys=("cache", "use_cache"),
                ),
                default=True,
            ),
            redacted=_opt_bool(
                _cascade((_pick(data, "redacted"),), options, keys=("redacted",)),
                default=False,
            ),
            client_request_id=_opt_str(
                _pick(data, "clientRequestId", "client_request_id", "requestId")
            ),
        )

    # -------------------------------------------------------------- 派生 --
    @property
    def section_keys(self) -> tuple[str, ...]:
        """最终要生成的章节。

        未显式指定 `sections` 时**按读者类型取默认章节集**（ADR-19b）：
        新手走「人生维度」，命理师走「分析手法」。

        显式指定时不受章节集限制（ADR-19a）—— `sections` 的产品语义
        本就是「我要哪几节」，强行限制在某一集里只会让既有的
        `--sections overview` 直接失效，换不来任何好处。
        """
        return self.sections if self.sections else resolve_section_set(self.audience)

    @property
    def section_set_key(self) -> str:
        """本次实际使用的章节集 key（供接口层如实暴露）。"""
        return section_set_key(self.audience)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sections": list(self.sections) if self.sections else None,
            "style": {"audience": self.audience, "length": self.length},
            "options": {
                "strategy": self.strategy,
                "showVerdicts": self.show_verdicts,
                "includeTerms": self.include_terms,
                # 回显实际生效值：体积没降下来时，第一件要确认的就是这个开关
                # 到底有没有被收到。静默忽略未知选项会让排障变成猜谜。
                "includeEvidence": self.include_evidence,
                "cache": self.use_cache,
                "redacted": self.redacted,
            },
            "clientRequestId": self.client_request_id,
        }


def _parse_sections(value: Any) -> tuple[str, ...] | None:
    """解析 sections 参数。

    支持字符串形式（`"overview,elements"`）与列表形式。
    **保留调用方传入的顺序没有意义** —— 章节顺序由服务端按 order 决定，
    因为章节之间存在依赖，顺序不能被打乱。这里只去重。
    """
    if value is None:
        return None
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",")]
    elif isinstance(value, Sequence):
        items = [str(part).strip() for part in value]
    else:
        raise InvalidOptionError(
            f"sections 必须是字符串或数组，收到 {type(value).__name__}",
            detail={"field": "sections"},
        )

    cleaned: list[str] = []
    for item in items:
        if item and item not in cleaned:
            cleaned.append(item)
    return tuple(cleaned) or None
