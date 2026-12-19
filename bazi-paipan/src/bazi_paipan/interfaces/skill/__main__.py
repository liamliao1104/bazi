"""让 `python -m bazi_paipan.interfaces.skill` 可直接执行的入口。

`__init__.py` 里的 `if __name__ == "__main__"` 分支只在把该文件当脚本运行时
才生效；以「包」的方式用 `-m` 调用时，Python 找的是包内的 `__main__.py`。
两者都需要，因此这里做一层极薄的转发。
"""

from __future__ import annotations

import sys

from . import main

if __name__ == "__main__":
    sys.exit(main())
