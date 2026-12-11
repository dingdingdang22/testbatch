# -*- coding: utf-8 -*-
"""D:/zy/test2/bin/collect_to_hub.py - 官方统一归集工具快捷转发"""
import os
import sys

_MAIN_SCRIPT = r"D:\zy\test\scripts\collect_to_hub.py"
if os.path.exists(_MAIN_SCRIPT):
    with open(_MAIN_SCRIPT, "r", encoding="utf-8") as f:
        code = compile(f.read(), _MAIN_SCRIPT, "exec")
        exec(code)
else:
    print(f"❌ 找不到主脚本: {_MAIN_SCRIPT}")
    sys.exit(1)
