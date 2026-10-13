"""基础设施层：端口的具体实现。

本层是唯一允许接触外部世界的层：

    config.py              配置装配（环境变量 → Settings）
    http.py                标准库 HTTP 客户端（零依赖）
    llm/zhipu.py           智谱 GLM 适配器
    llm/mock.py            确定性假模型（离线测试）
    guard/rules.py         规则层内容安全（黑名单 + 正则，始终开启）
    guard/zhipu_moderation.py  模型层内容安全复核（可选，需额外调用）
    store/*                任务表 / 报告缓存 / 报告仓储
    obs/redact.py          PII 脱敏日志过滤器

**依赖方向**：本层依赖 `domain` 与 `application` 声明的协议，
反向绝不成立 —— `domain` 与 `application` 的代码里不出现任何本层的名字
（唯一例外是组合根 `application/service.py::create_default_service()`，
它在函数内部做局部导入，这是有意为之的"接线处"）。
"""

from __future__ import annotations

__all__: list[str] = []
