# -*- coding: utf-8 -*-
"""D:/zy/test2/bin/push_turso_hub.py - 官方统一上传入口快捷转发"""
import os
import sys

_MAIN_SCRIPT = r"D:\zy\test\scripts\push_turso_hub.py"
if os.path.exists(_MAIN_SCRIPT):
    with open(_MAIN_SCRIPT, "r", encoding="utf-8") as f:
        code = compile(f.read(), _MAIN_SCRIPT, "exec")
        exec(code)
else:
    print(f"❌ 找不到主脚本: {_MAIN_SCRIPT}")
    sys.exit(1)
