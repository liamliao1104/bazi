"""多个审核器的合成策略。

组合（而非替换）规则层与模型层，并规定**短路顺序**：

    1. 按顺序执行各审核器
    2. 一旦有审核器判定 block，立即返回，**不再执行后续审核器**
    3. 否则把各审核器的 rewrite 违规合并返回
    4. 全部通过则放行

短路的意义在成本：规则层是毫秒级零成本的，模型层是一次真实调用。
规则层已经判定"这一节必须弃用"时，再花钱请模型复核一遍毫无意义。

合并 rewrite 违规而不"取第一个"的意义在改写质量：
`SectionGenerator` 会把 violations 全部带进改写指令，
让模型一次改到位，而不是改完一处、下一轮又命中另一处，
白白多烧两轮 token。
"""

from __future__ import annotations

from collections.abc import Sequence

from ...application.ports import ContentGuard, GuardResult

__all__ = ["CompositeGuard"]


class CompositeGuard:
    """按顺序执行多个审核器，取最严结论。"""

    def __init__(self, guards: Sequence[ContentGuard]) -> None:
        if not guards:
            raise ValueError("CompositeGuard 至少需要一个审核器")
        self._guards: tuple[ContentGuard, ...] = tuple(guards)

    @property
    def guards(self) -> tuple[ContentGuard, ...]:
        return self._guards

    def check(self, text: str, *, section_key: str) -> GuardResult:
        categories: list[str] = []
        violations: list[str] = []
        reasons: list[str] = []

        for guard in self._guards:
            result = guard.check(text, section_key=section_key)
            if result.blocked:
                return GuardResult(
                    allowed=False,
                    action="block",
                    categories=tuple(dict.fromkeys((*categories, *result.categories))),
                    violations=tuple(dict.fromkeys((*violations, *result.violations))),
                    reason=result.reason or "内容未通过审核，已弃用本节",
                )
            if result.needs_rewrite:
                categories.extend(result.categories)
                violations.extend(result.violations)
                if result.reason:
                    reasons.append(result.reason)
            elif result.reason:
                # 放行但有话要说（例如复核不可用时的降级说明），转成提示
                reasons.append(result.reason)

        if violations:
            return GuardResult(
                allowed=False,
                action="rewrite",
                categories=tuple(dict.fromkeys(categories)),
                violations=tuple(dict.fromkeys(violations)),
                reason="；".join(reasons) if reasons else "内容用词需要调整",
            )
        return GuardResult(allowed=True, reason="；".join(reasons) if reasons else None)
