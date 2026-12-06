# -*- coding: utf-8 -*-
"""
scripts/05_sync_turso_to_local.py
=============================================================================
流水线阶段：从远程 Turso 题库数据同步至本地题库（包装脚本）。
=============================================================================
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from sync_turso_to_local import main

if __name__ == "__main__":
    main()
