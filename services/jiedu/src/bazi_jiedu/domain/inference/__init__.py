"""确定性推断引擎。

排盘结果给出的是「数据」，本包把它推成「判断」——
而且每条判断都带着可核对的依据。

组织方式：

    base         规则协议 + 注册表（拓扑排序、环检测、跳过登记）
    foundation   四柱、历法、扩展分析的引用型事实
    elements     五行力量分布
    relations    刑冲合害
    strength     日主旺衰（三要法）—— 全篇的推理示范
    ten_god_pattern  十神统计、格局定性、组合模式
    yong_shen    喜用神与调候
    palace       六亲宫位
    luck         大运与流年

扩展方式：写一个满足 `InferenceRule` 协议的类，注册进注册表，不改既有代码。
"""

from __future__ import annotations

from .base import InferenceContext, InferenceRegistry, InferenceRule, default_registry, make_fact
from .luck import annual_window

__all__ = [
    "InferenceContext",
    "InferenceRegistry",
    "InferenceRule",
    "default_registry",
    "make_fact",
    "annual_window",
]
