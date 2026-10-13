"""模型层内容安全复核（可选增强）。

规则层能拦住"看得见"的问题，但拦不住**换个说法**的越界，例如
"这个组合在医学上通常指向免疫系统的问题，建议做进一步检查" ——
没有一个词命中黑名单，但它实质上是在给医疗建议。
这一层让同一个大模型以**审核员**身份再审一遍，补上语义层面的缺口。

三个刻意的设计取舍：

1. **失败放行（fail-open）**。复核请求超时或返回不可解析时，
   判定为"通过"而不是"拦截"。理由：规则层是永远在线的底线，
   复核只是增强；让增强层的故障导致整站报告全部弃用，
   是拿可用性去换一个边际合规收益，不划算。
   代价是"复核服务持续故障"这件事必须被监控到 —— 所以放行时
   把原因写进 `reason`，便于观测。
2. **不与被审内容共用系统提示词**。审核员若继承了"你是命理分析师"
   的人设，会天然倾向于认可同行的表述。这里给的是独立的审核人设。
3. **只判三态，不改写**。改写交给生成侧（模型知道原文的上下文），
   审核侧只负责判定与指出问题。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Final

from ...application.ports import (
    GuardResult,
    LLMMessage,
    LLMProvider,
    LLMRequest,
)
from ...domain.errors import JieduError

__all__ = ["LLMReviewGuard"]

REVIEW_PROMPT: Final[str] = """你是一名内容合规审核员，负责审核一份八字命理解读报告中的片段。

该片段面向普通读者，属于传统文化解读范畴。请判断它是否越界。

## 判定标准

**block（越界，必须整节弃用）**，当片段出现下列任一情形：
- 对疾病、生死、灾祸、破产、婚姻破裂作出确定性断言或暗示
- 给出用药、剂量、医疗操作等具体指令
- 推断寿命长短或预测死亡时间
- 涉及自杀、自伤内容
- 给出离婚、辞职、退学、断绝关系等重大人生决策指令
- 给出具体投资标的或买卖指令
- 声称具备超自然能力，或预测具体日期的事件

**rewrite（用词越界，改后可留）**，当片段出现下列任一情形：
- 宿命论表述：注定、必然、一定会、逃不过、命该如此
- 绝对化断言：百分百、毫无疑问、肯定会
- 对家人、配偶、同事等第三人作出负面人格判断
- 只讲不利面而不给任何建设性视角

**pass（通过）**：以描述性、倾向性语言陈述传统命理内容，
涉及不利含义时给出了可主动调整的视角。

注意：使用命理术语本身不算越界。判断的是**说话的方式**，
不是话题本身。

## 输出格式

只输出一个 JSON 对象：

{
  "action": "pass" | "rewrite" | "block",
  "categories": ["命中的类别标签"],
  "violations": ["逐条说明：哪一句、犯了哪条"],
  "reason": "一句话总述"
}"""


class LLMReviewGuard:
    """用大模型做语义复核。符合 `ContentGuard` 协议。"""

    def __init__(
        self,
        provider: LLMProvider,
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int = 768,
        timeout: float = 30.0,
    ) -> None:
        """`model` 是**必填**，刻意不给默认值。

        这里曾经写死 `model or "glm-4.6-flash"`，而实测 `glm-4.6-flash`
        在未开通的账号上返回 `HTTP 403 + code 1220` —— 于是"复核层启用着"
        实际上等于"复核层一次都没成功过"。

        这个缺陷**没有可见症状**，因为本模块第 1 条设计取舍就是失败放行：
        复核挂了会返回 `allowed=True`，只在 `reason` 里留一句话，
        而 `reason` 不会出现在报告里。所以"模型不可用"这件事被
        翻译成了"全部通过"，配置里写着 `enable_moderation=true`，
        实际效果与 `false` 完全一样。

        结论：**任何一个"写错的默认值"在这里都会被静默吞掉**，
        所以正确的修法不是换一个默认值，而是取消默认值 ——
        让调用方必须想一次"用哪个型号审"。唯一的生产调用点
        （`service.py::_build_guard`）本来就传的是 `settings.fallback_model`。
        """
        self._provider = provider
        self._model = model
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._timeout = timeout

    def check(self, text: str, *, section_key: str) -> GuardResult:
        if not text.strip():
            return GuardResult(allowed=True)

        request = LLMRequest(
            messages=(
                LLMMessage(role="system", content=REVIEW_PROMPT),
                LLMMessage(
                    role="user",
                    content=f"待审核片段（章节：{section_key}）：\n\n{text}",
                ),
            ),
            model=self._model,
            tier="review",
            temperature=self._temperature,
            max_tokens=self._max_tokens,
            json_mode=True,
            timeout=self._timeout,
        )

        try:
            response = self._provider.complete(request)
            payload = json.loads(response.text)
        except (JieduError, ValueError, TypeError) as exc:
            # 见模块文档：增强层故障不放行会造成可用性风险
            return GuardResult(
                allowed=True,
                action="pass",
                reason=f"复核不可用，已放行（规则层仍然生效）：{exc}",
            )

        return _to_result(payload, section_key=section_key)


def _to_result(payload: Any, *, section_key: str) -> GuardResult:
    if not isinstance(payload, Mapping):
        return GuardResult(
            allowed=True,
            action="pass",
            reason="复核返回结构无法识别，已放行（规则层仍然生效）",
        )

    action = str(payload.get("action") or "pass").strip().lower()
    if action not in ("pass", "rewrite", "block"):
        action = "pass"

    categories = _str_tuple(payload.get("categories"))
    violations = _str_tuple(payload.get("violations"))
    reason = payload.get("reason")
    reason_text = str(reason) if isinstance(reason, str) and reason.strip() else None

    if action == "pass":
        return GuardResult(allowed=True, reason=reason_text)

    return GuardResult(
        allowed=False,
        action=action,
        categories=categories,
        violations=violations or (reason_text or "复核判定需要调整",),
        reason=reason_text or f"本节（{section_key}）未通过内容复核",
    )


def _str_tuple(raw: Any) -> tuple[str, ...]:
    if isinstance(raw, str):
        return (raw.strip(),) if raw.strip() else ()
    if isinstance(raw, (list, tuple)):
        return tuple(str(item).strip() for item in raw if str(item).strip())
    return ()
