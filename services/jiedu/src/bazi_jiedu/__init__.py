"""八字解读引擎。

消费排盘结果（bazi-paipan 的 chart JSON），先由 Python 确定性地推导出
**可展示、可追溯的依据**，再调用大模型完成「依据 → 推理 → 结论」的解读，
产出结构可校验、过程可追溯的报告。

分层与 bazi-paipan 同构：

    domain/          命理知识与确定性推导，零依赖，不知道大模型的存在
    application/     用例编排；在此声明 LLM / 存储 / 审核等端口
    infrastructure/  端口实现：智谱客户端、内容安全、内存缓存与任务表
    interfaces/      薄壳：REST 内核、stdlib 服务器、CLI、Skill

依赖方向严格单向向内，唯一组合根是
`application.service.create_default_service()`。

与 bazi-paipan 的**唯一**耦合是 chart JSON 数据契约 —— 不 import `bazi_paipan` 包，
也不在运行时调用 bazi-paipan 服务。
"""

from __future__ import annotations

__version__ = "0.1.0"
__all__ = ["__version__"]
