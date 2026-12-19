"""报告仓储的空实现。

**这不是占位符，而是一个有意的生产配置。**

现阶段服务端不持久化任何报告：报告生成完，随任务表一起在
30 分钟后消失。这样做换来三件事：

1. **成本最低**：不需要数据库、不需要备份、不需要运维。
2. **合规风险最小**：出生时间与地点属于个人信息，不存储就不产生
   "存储个人信息"的一整套义务（告知、授权、留存期限、删除响应）。
3. **口径最清晰**：用户可以确信"服务端不留我的盘"。

将来要加历史记录时，实现 `ReadingRepository` 协议即可 ——
注意接口以 `cache_key` 而非报告 ID 为主键，因为持久化的首要目的
是"同盘复用"（省 token），其次才是"用户翻历史"。
"""

from __future__ import annotations

from ...domain.models.report import ReadingReport

__all__ = ["NullReadingRepository"]


class NullReadingRepository:
    """什么都不做的报告仓储。符合 `ReadingRepository` 协议。"""

    def save(self, report: ReadingReport, *, cache_key: str) -> None:
        return None

    def find_by_cache_key(self, cache_key: str) -> ReadingReport | None:
        return None

    def delete(self, report_id: str) -> None:
        return None
