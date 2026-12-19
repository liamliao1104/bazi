"""bazi_paipan 测试套件。

全部使用标准库 `unittest`，**不引入任何第三方测试依赖**，
与「核心库零第三方依赖」的设计目标保持一致。

运行方式::

    cd services/paipan
    PYTHONPATH=src python -m unittest discover -s tests -v
"""

from __future__ import annotations

import os
import sys

# 允许直接 `python -m unittest discover -s tests` 而无需先 pip install
_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
