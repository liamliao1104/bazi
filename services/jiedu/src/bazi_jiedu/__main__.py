"""`python -m bazi_jiedu` 的入口。

等价于 `bazi-jiedu`，只是多了一条不必先安装 console script 就能跑的路径 ——
在"克隆下来先试试"的场景里，少一步安装就少一道门槛。
"""

from __future__ import annotations

from .interfaces.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
