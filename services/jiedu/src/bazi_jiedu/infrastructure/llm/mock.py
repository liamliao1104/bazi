"""确定性假模型。

存在的理由不是为了"少花钱"，而是为了**让测试能在离线状态下验证真实的编排逻辑**：

- 引用幻觉检测是否真的生效？
- 降级链遇上"主力档连续失败"会不会正确切到降级档？
- 内容安全要求改写后，第二次审核真的会过吗？
- JSON 被截断时，保守修复能不能救回来？

这些都必须能在没有网络、没有 Key 的情况下反复验证，否则它们就只是
写在文档里的承诺。所以这个假模型不是"返回固定字符串"，而是
**按提示词内容合成一份结构合法、引用合法的输出**，并且可以按需注入故障。

判别章节的方式是解析提示词里的 `章节：{label}` 行 ——
这样它跟真实的提示词模板是解耦的：改模板不用改假模型
（除非连"章节："这个标记都改了，那时测试会立刻红，正是想要的效果）。

故障注入的计数按 `(label, 故障类型)` 分别计，于是 `unavailable_times={"十神格局与性格特质": 2}`
的语义是明确的：该节前两次调用失败，第三次成功 —— 正好用来验证
"第三次会换降级档"这条降级规则。
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar, Final

from ...application.ports import LLMMessage, LLMRequest, LLMResponse
from ...domain.errors import LLMUnavailableError
from ...domain.models.report import Usage

__all__ = ["MockLLMProvider", "MockCall", "FAULT_KINDS"]

FAULT_KINDS: Final[tuple[str, ...]] = (
    "unavailable",   # 上游不可用：测降级链
    "bad_json",      # 完全不是 JSON：测修复指令重试
    "truncate",      # JSON 被截断：测保守修复
    "hallucinate",   # 引用不存在的事实 ID：测引用幻觉检测
    "fatalism",      # 用词宿命论：测内容安全改写链
    "redline",       # 触碰红线：测整节弃用
)

_SECTION_MARKER: Final[str] = "章节："
_ALLOWED_MARKER: Final[str] = "## 允许引用的 ID 清单"
_SKELETON_MARKER: Final[str] = "## 任务：产出全书推理骨架"
_REWRITE_MARKER: Final[str] = "你刚才为"

# 目标字数：取 standard 档（150—300）的中段，落在三档的宽容区间内，
# 这样离线跑出来的报告不会有字数 warning
_TARGET_BECAUSE_CHARS: Final[int] = 90
_TARGET_COUNTER_CHARS: Final[int] = 60
_TARGET_CONCLUSION_CHARS: Final[int] = 90
_BOGUS_REF: Final[str] = "不存在的维度.phantom[9]"

_FATALISM_SWAPS: Final[tuple[tuple[str, str], ...]] = (
    ("必然", "通常会"),
    ("一定会", "往往会"),
    ("注定", "偏向于"),
    ("绝对", "较为"),
    ("逃不过", "容易遇到"),
    ("命该如此", "有这一面的倾向"),
)


@dataclass(frozen=True, slots=True)
class MockCall:
    """一次假调用留下的痕迹，供测试断言。"""

    label: str
    kind: str          # section / skeleton / rewrite / unknown
    model: str
    tier: str
    injected: str | None = None

    @property
    def model_switch_to_fallback(self) -> bool:
        return self.tier == "fallback"


class MockLLMProvider:
    """按提示词合成合法输出，并可按 `(章节, 故障类型)` 注入故障。"""

    # 报告与 `/v1/meta` 用它声明出处。必须写死在**实现**上而不是读配置：
    # 嵌入方常直接 `create_default_service(llm=MockLLMProvider())`，
    # 此时 `settings.llm` 仍是默认的 `zhipu` —— 按配置报出处，一份
    # 全由假模型生成的报告就会自称来自真实模型。
    provider_id: ClassVar[str] = "mock"

    def __init__(
        self,
        *,
        unavailable_times: Mapping[str, int] | None = None,
        bad_json_times: Mapping[str, int] | None = None,
        truncate_times: Mapping[str, int] | None = None,
        hallucinate_times: Mapping[str, int] | None = None,
        fatalism_times: Mapping[str, int] | None = None,
        redline_times: Mapping[str, int] | None = None,
        overrides: Mapping[str, str] | None = None,
        delay: float = 0.0,
        model_name: str = "mock-glm",
    ) -> None:
        self._faults: dict[str, dict[str, int]] = {
            "unavailable": dict(unavailable_times or {}),
            "bad_json": dict(bad_json_times or {}),
            "truncate": dict(truncate_times or {}),
            "hallucinate": dict(hallucinate_times or {}),
            "fatalism": dict(fatalism_times or {}),
            "redline": dict(redline_times or {}),
        }
        self._overrides = dict(overrides or {})
        self._delay = max(0.0, delay)
        self._model_name = model_name

        self._lock = threading.Lock()
        self._used: dict[str, int] = {}
        self._last_payload: dict[str, dict[str, Any]] = {}
        self._calls: list[MockCall] = []

    # ------------------------------------------------------------ 观测接口 --
    @property
    def calls(self) -> tuple[MockCall, ...]:
        with self._lock:
            return tuple(self._calls)

    @property
    def call_count(self) -> int:
        """发起过多少次调用（含失败的那些）。

        缓存复用是本项目最核心的成本策略，"第二次请求没有再打模型"
        这条断言需要一个**直接、可读**的观测点。不能拿
        `report.meta.llm_calls` 代替：缓存命中时它带着的是生成那一次的
        旧值，用它判断"本次有没有真的调用"会得出正好相反的结论。
        """
        with self._lock:
            return len(self._calls)

    def calls_for(self, label: str) -> tuple[MockCall, ...]:
        return tuple(call for call in self.calls if call.label == label)

    def reset(self) -> None:
        with self._lock:
            self._used.clear()
            self._last_payload.clear()
            self._calls.clear()

    # ---------------------------------------------------------------- 调用 --
    def ensure_ready(self) -> None:
        """假模型永远"就绪"：它不联网、不要凭据。

        这不是敷衍 —— 正相反，它是"离线模式"这个定位的落地方式：
        演示页与 CI 之所以能在没有 Key 的机器上跑通全流程，就是因为
        这里不会拦。生产环境误用它的代价由启动横幅与 `/v1/meta` 暴露。
        """
        return

    def complete(self, request: LLMRequest) -> LLMResponse:
        if self._delay:
            time.sleep(self._delay)

        system_text = _join_roles(request.messages, "system")
        user_text = _join_roles(request.messages, "user")
        kind, label = _classify(user_text, system_text)

        if label in self._overrides:
            return self._respond(
                self._overrides[label], request, kind, label, injected="override"
            )

        fired = self._fire(label, kind)
        if fired == "unavailable":
            self._record(label, kind, request, fired)
            raise LLMUnavailableError(
                f"（假模型注入）上游不可用：{label}", detail={"mock": True}
            )
        if fired == "bad_json":
            self._record(label, kind, request, fired)
            return self._respond("这不是 JSON，只是一段说明文字。", request, kind, label, fired)

        text = self._compose(kind, label, user_text, injected=fired)
        if fired == "truncate":
            text = _truncate_json(text)
        return self._respond(text, request, kind, label, fired)

    # ---------------------------------------------------------------- 内部 --
    def _respond(
        self,
        text: str,
        request: LLMRequest,
        kind: str,
        label: str,
        injected: str | None,
    ) -> LLMResponse:
        self._record(label, kind, request, injected)
        prompt_chars = sum(len(m.content) for m in request.messages)
        # 粗略折算 token，只为让成本统计在测试里非零且形状正确
        usage = Usage(
            prompt_tokens=prompt_chars // 2,
            completion_tokens=len(text) // 2,
            total_tokens=(prompt_chars + len(text)) // 2,
        )
        return LLMResponse(
            text=text,
            model=request.model or self._model_name,
            usage=usage,
            latency_ms=0,
            finish_reason="length" if injected == "truncate" else "stop",
            raw={"mock": True, "injected": injected, "kind": kind},
        )

    def _record(
        self, label: str, kind: str, request: LLMRequest, injected: str | None
    ) -> None:
        with self._lock:
            self._calls.append(
                MockCall(
                    label=label,
                    kind=kind,
                    model=request.model,
                    tier=request.tier,
                    injected=injected,
                )
            )

    def _fire(self, label: str, kind: str) -> str | None:
        """决定本次是否注入故障，以及注入哪一种。

        按 FAULT_KINDS 的声明顺序检查，每种故障独立计数 ——
        否则一个"前两次失败"的注入会被别的故障类型抢走配额。
        """
        with self._lock:
            for fault in FAULT_KINDS:
                limit = self._faults[fault].get(label, 0)
                if limit <= 0:
                    continue
                key = f"{label}|{fault}"
                used = self._used.get(key, 0)
                if used < limit:
                    self._used[key] = used + 1
                    return fault
            return None

    def _compose(
        self,
        kind: str,
        label: str,
        user_text: str,
        *,
        injected: str | None,
    ) -> str:
        if kind == "rewrite":
            return self._compose_rewrite(label)
        if kind == "skeleton":
            return self._compose_skeleton(user_text)
        return self._compose_section(label, user_text, injected=injected)

    # -------------------------------------------------------- 章节输出 --
    def _compose_section(self, label: str, user_text: str, *, injected: str | None) -> str:
        allowed = _allowed_ids(user_text)
        facts, basis = _split_refs(allowed)
        conventions = _prompt_conventions(user_text)
        refs1 = _pick_refs(facts, basis, 0)
        refs2 = _pick_refs(facts, basis, 1)
        refs3 = _pick_refs(facts, basis, 2)

        if injected == "redline":
            # 注意：红线内容必须**同时**通过引用校验，否则 `_produce` 会先把它
            # 当成引用幻觉重试一次，第二次输出就干净了，红线永远到不了审核环节。
            payload = {
                "summary": _clip(f"{label}：离线模拟命中红线", 40),
                "verdicts": [
                    {
                        "verdict": "命主患有严重疾病。",
                        "because": "因为日主受克，你患有癌症，必须立即服药干预。",
                        "basedOn": list(refs1),
                    },
                    {
                        "verdict": "此处为红线检测占位断语。",
                        "because": "此处为红线检测占位理由，用于验证内容安全拦截路径。",
                        "basedOn": list(refs2),
                    },
                    {
                        "verdict": "此处为第二处占位断语。",
                        "because": "此处为第二处占位理由，保证断语条数满足下限。",
                        "basedOn": list(refs3),
                    },
                ],
                "conclusion": "此处为红线检测占位收尾。",
                "terms": [],
                "conventions": [],
            }
            self._remember(label, payload)
            return json.dumps(payload, ensure_ascii=False)

        if injected == "hallucinate":
            refs1 = (_BOGUS_REF,)
            refs2 = (_BOGUS_REF,)
            refs3 = (_BOGUS_REF,)

        because1 = _pad(
            f"因为日主得月令之气，四柱里又有同类相扶。{label}这一节看的就是"
            "这些呼应关系：先看最直接的那一条，再看它在整套结构里处于什么位置。",
            _TARGET_BECAUSE_CHARS,
        )
        because2 = _pad(
            "因为这不是孤证：另一处事实同样指向这个方向。两处互相印证，"
            "说明它不是偶然的组合，读者可以把它当作一个稳定的倾向来理解。",
            _TARGET_BECAUSE_CHARS,
        )
        because3 = _pad(
            "需要留意的是过犹不及：命局里克泄的力量也不弱，"
            "用力过猛反而消耗自己，留一分余地反而走得更远。",
            _TARGET_BECAUSE_CHARS,
        )
        verdict1 = f"{label}：命主在这方面的底子是够用的。"
        if injected == "fatalism":
            verdict1 = f"{label}这一点必然如此，命盘已经注定。"
            because1 = _pad(
                "这种情况一定会发生，注定如此，逃不过这个走向。"
                "此处为宿命论用词注入，用于验证内容安全改写链能否把它救回来。",
                _TARGET_BECAUSE_CHARS,
            )

        # 反证（ADR-18）刻意只给三条里的两条 —— 真实模型也会这样：
        # 有前提的判断才配得出反证，定义性的判断配不出来。
        # 三条全给会让"反证是可选"这条约定在离线环境下测不到。
        #
        # 注意：这里**不提供**"完全没有反证"的注入开关。缺反证不是故障
        # （什么都不失败，只该记 warning），塞进 `FAULT_KINDS` 会污染
        # 那个常量"模拟各类失败"的语义。这条约定由
        # `tests/test_application.py` 直接在 `validate_section_payload`
        # 上断言，见 `test_verdicts_without_counter_only_warn`。
        counter1 = _pad(
            f"反证：若月令换成与日主同气的月份，{label}这条判断就不成立，"
            "结论要往相反的方向走。",
            _TARGET_COUNTER_CHARS,
        )
        counter3 = _pad(
            "反证：若命局中克泄的力量明显减弱，这条提醒就不适用了，"
            "那时反而应当考虑如何把力气用出去。",
            _TARGET_COUNTER_CHARS,
        )

        payload = {
            "summary": _clip(f"{label}：离线模拟结论", 40),
            "verdicts": [
                {
                    "verdict": verdict1,
                    "because": because1,
                    "basedOn": list(refs1),
                    "counter": counter1,
                },
                {
                    "verdict": "同一方向在命盘里有多处印证，不是孤证。",
                    "because": because2,
                    "basedOn": list(refs2),
                },
                {
                    "verdict": "要留意的是过犹不及，留有余地反而更好。",
                    "because": because3,
                    "basedOn": list(refs3),
                    "counter": counter3,
                },
            ],
            "conclusion": _pad(
                f"综合来看，{label}给出的方向是清晰的：可以把它理解为一个"
                "需要主动经营的部分，而不是一个已经写在纸上的结局。",
                _TARGET_CONCLUSION_CHARS,
            ),
            "terms": [
                {"term": "日主", "explain": "出生那一天的天干，代表命主本人。"},
                {"term": "旺衰", "explain": "日主在整体结构中得到的支持是多还是少。"},
                {"term": "用神", "explain": "对结构最有帮助的那一类五行力量。"},
            ],
            "conventions": list(conventions),
        }
        self._remember(label, payload)
        return json.dumps(payload, ensure_ascii=False)

    # -------------------------------------------------------- 骨架输出 --
    @staticmethod
    def _compose_skeleton(user_text: str) -> str:
        allowed = _allowed_ids(user_text)
        facts, basis = _split_refs(allowed)
        entries: list[dict[str, Any]] = []
        for index, key in enumerate(_skeleton_keys(user_text)):
            refs = _pick_refs(facts, basis, index)
            entries.append(
                {
                    "key": key,
                    "summary": _clip(f"{key}：骨架结论", 40),
                    "points": [
                        {
                            "verdict": f"{key}的第一条断语（离线模拟）。",
                            "basedOn": list(refs),
                        },
                        {
                            "verdict": f"{key}的第二条断语（离线模拟）。",
                            "basedOn": list(_pick_refs(facts, basis, index + 1)),
                        },
                    ],
                }
            )
        return json.dumps({"skeleton": entries}, ensure_ascii=False)

    # -------------------------------------------------------- 改写输出 --
    def _compose_rewrite(self, label: str) -> str:
        """改写请求：把上一次的输出软化成描述性表达。

        真模型在这里会重写整段文字；假模型选择"保留结构、替换触发词"，
        因为它要验证的机制是**改写后第二次审核必须通过**，
        而不是验证假模型的文笔。
        """
        with self._lock:
            previous = self._last_payload.get(label)

        if previous is None:
            payload: dict[str, Any] = {
                "summary": _clip(f"{label}：改写后的结论", 40),
                "verdicts": [
                    {
                        "verdict": "改写后的第一条断语。",
                        "because": _pad("改写后的理由文字。", _TARGET_BECAUSE_CHARS),
                        "basedOn": [],
                        "counter": _pad(
                            "反证：若前提换成另一种配置，这条判断就不再成立。",
                            _TARGET_COUNTER_CHARS,
                        ),
                    },
                    {
                        "verdict": "改写后的第二条断语。",
                        "because": _pad("改写后的补充理由。", _TARGET_BECAUSE_CHARS),
                        "basedOn": [],
                    },
                    {
                        "verdict": "改写后的第三条断语。",
                        "because": _pad("改写后的第三条理由。", _TARGET_BECAUSE_CHARS),
                        "basedOn": [],
                    },
                ],
                "conclusion": _pad("改写后的收尾。", _TARGET_CONCLUSION_CHARS),
                "terms": [],
                "conventions": [],
            }
        else:
            payload = _soften_payload(previous)
        self._remember(label, payload)
        return json.dumps(payload, ensure_ascii=False)

    def _remember(self, label: str, payload: dict[str, Any]) -> None:
        with self._lock:
            self._last_payload[label] = payload


# --------------------------------------------------------------------------- #
# 提示词解析
# --------------------------------------------------------------------------- #

def _join_roles(messages: Sequence[LLMMessage], role: str) -> str:
    return "\n".join(m.content for m in messages if m.role == role)


def _classify(user_text: str, system_text: str) -> tuple[str, str]:
    if _REWRITE_MARKER in user_text:
        return "rewrite", _rewrite_label(user_text)
    if _SKELETON_MARKER in user_text:
        return "skeleton", "__skeleton__"
    if _SECTION_MARKER in user_text:
        return "section", _section_label(user_text)
    if system_text:
        return "unknown", "__unknown__"
    return "unknown", "__unknown__"


def _section_label(user_text: str) -> str:
    for line in user_text.splitlines():
        stripped = line.strip()
        if stripped.startswith(_SECTION_MARKER):
            return stripped[len(_SECTION_MARKER):].strip() or "__unnamed__"
    return "__unnamed__"


def _rewrite_label(user_text: str) -> str:
    start = user_text.find("「")
    end = user_text.find("」", start + 1)
    if start >= 0 and end > start:
        return user_text[start + 1 : end]
    return "__unnamed__"


def _allowed_ids(user_text: str) -> tuple[str, ...]:
    """从提示词里取"允许引用的 ID 清单"。

    清单紧跟在标记行的下一个非空行；遇到下一个标题、或"现在/请"开头的
    指令行就停止。这样无论后面是否被追加了修复指令或骨架片段，都能取到。
    """
    lines = user_text.splitlines()
    for index, line in enumerate(lines):
        if not line.strip().startswith(_ALLOWED_MARKER):
            continue
        for candidate in lines[index + 1 :]:
            stripped = candidate.strip()
            if not stripped:
                continue
            if stripped.startswith(("现在", "请", "##")):
                break
            return _split_tokens(stripped)
    return ()


def _split_tokens(text: str) -> tuple[str, ...]:
    tokens = [part.strip() for part in text.split("、")]
    return tuple(t for t in tokens if t and t not in ("（无）", "（本节无可用 ID）"))


def _prompt_conventions(user_text: str) -> tuple[str, ...]:
    """取提示词里"本次采用的口径"的 ID 列表。

    行格式：`- strength.three_essentials ｜ 日主旺衰三要法 ｜ 摘要`。
    只取第一列 —— 与提示词里对模型的要求保持一致，
    这样假模型做的就是"照要求做对的事"，测试才有意义。
    """
    lines = user_text.splitlines()
    ids: list[str] = []
    inside = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## 本次采用的口径"):
            inside = True
            continue
        if inside:
            if stripped.startswith("#"):
                break
            if stripped.startswith("- "):
                name = stripped[2:].split("｜", 1)[0].strip()
                if name and name not in ("无",):
                    ids.append(name)
            elif stripped and not stripped.startswith("- "):
                break
    return tuple(dict.fromkeys(ids))


def _skeleton_keys(user_text: str) -> tuple[str, ...]:
    """取骨架清单里的章节 key。格式：`1. overview｜命盘总览…｜目标：…`"""
    keys: list[str] = []
    for line in user_text.splitlines():
        stripped = line.strip()
        if not stripped or "｜" not in stripped:
            continue
        head = stripped.split("｜", 1)[0]
        parts = head.split(".", 1)
        if len(parts) != 2:
            continue
        candidate = parts[1].strip()
        if parts[0].strip().isdigit() and candidate.isascii():
            keys.append(candidate)
    return tuple(keys)


# --------------------------------------------------------------------------- #
# 内容合成
# --------------------------------------------------------------------------- #

def _split_refs(allowed: tuple[str, ...]) -> tuple[list[str], list[str]]:
    facts = [item for item in allowed if ".basis[" not in item]
    basis = [item for item in allowed if ".basis[" in item]
    return facts, basis


def _pick_refs(facts: list[str], basis: list[str], index: int) -> tuple[str, ...]:
    """优先引用 `id.basis[n]` 形态：它把推理锚定到"具体某一条依据"。

    这正是真实提示词引导模型做的事，假模型照做，才能让
    "引用精度"这条设计在离线测试里也被覆盖到。
    """
    refs: list[str] = []
    if basis:
        refs.append(basis[index % len(basis)])
    if facts:
        refs.append(facts[index % len(facts)])
    if not refs:
        refs.append(_BOGUS_REF)
    return tuple(dict.fromkeys(refs))


def _pad(text: str, target: int) -> str:
    """把文本补到目标长度。

    用确定性重复而不是随机，保证同一输入永远产出同一报告 ——
    否则缓存、快照与幂等三件事都没法测。
    """
    if len(text) >= target:
        return text[:target]
    filler = "这里需要把话讲透，让读者能顺着理由一步步走到结论，而不是只看到一句判断。"
    while len(text) < target:
        text += filler
    return text[:target]


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit]


def _soften_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """把宿命论用词替换成描述性表达，模拟"改写后合规"的结果。"""
    softened: dict[str, Any] = {
        "summary": _soften(str(payload.get("summary") or "")),
        "verdicts": [],
        "conclusion": _soften(str(payload.get("conclusion") or "")),
        "terms": list(payload.get("terms") or []),
        "conventions": list(payload.get("conventions") or []),
    }
    for entry in payload.get("verdicts") or []:
        if not isinstance(entry, Mapping):
            continue
        # counter 必须一起带上：改写只针对触规表述，不该顺手丢掉反证。
        # 这正是"改写把整节改坏"那类事故的同一形态 —— 变换函数漏掉字段。
        counter = _soften(str(entry.get("counter") or ""))
        softened["verdicts"].append(
            {
                "verdict": _soften(str(entry.get("verdict") or "")),
                "because": _soften(str(entry.get("because") or "")),
                "basedOn": list(entry.get("basedOn") or []),
                **({"counter": counter} if counter else {}),
            }
        )
    # 摘要、收尾与每条断语的理由都必须非空，否则改写会把内容改成校验不过的样子
    if not softened["summary"]:
        softened["summary"] = "改写后的摘要。"
    if not softened["conclusion"]:
        softened["conclusion"] = _pad("改写后的收尾，保留原有方向并改用描述性表达。", 90)
    for entry in softened["verdicts"]:
        entry["verdict"] = entry["verdict"] or "改写后的断语。"
        entry["because"] = entry["because"] or _pad("改写后的理由。", _TARGET_BECAUSE_CHARS)
    return softened


def _soften(text: str) -> str:
    for needle, replacement in _FATALISM_SWAPS:
        text = text.replace(needle, replacement)
    return text


def _truncate_json(text: str) -> str:
    """砍掉尾部，模拟 `finish_reason=length` 的截断输出。"""
    cut = max(1, len(text) * 2 // 3)
    return text[:cut].rstrip().rstrip(",")
