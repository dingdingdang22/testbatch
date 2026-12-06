# -*- coding: utf-8 -*-
"""知识点定义：直接读权威 JSON（70 个原子知识点），名称逐字取自 JSON。"""
import json, os, re

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JSON_PATH = os.path.join(_ROOT, "data", "textbook_catalogs", "物理人教9年级2024版全一册.json")

# 按“节”配色（同一节内 a/b/c 同色系）
SECTION_COLOR = {
    "13_01": "#2563eb",
    "13_02": "#0891b2",
    "13_03": "#7c3aed",
    "14_01": "#059669",
    "14_02": "#d97706",
    "14_03": "#dc2626",
    "14_04": "#db2777",
    "15_01": "#0284c7",
    "15_02": "#0d9488",
    "15_03": "#16a34a",
    "15_04": "#ea580c",
    "15_05": "#9333ea",
    "16_01": "#4338ca",
    "16_02": "#6366f1",
    "16_03": "#8b5cf6",
    "16_04": "#a855f7",
    "16_05": "#d946ef",
    "17_01": "#0f766e",
    "17_02": "#14b8a6",
    "17_03": "#06b6d4",
    "17_04": "#3b82f6",
    "18_01": "#b45309",
    "18_02": "#f59e0b",
    "18_03": "#eab308",
    "18_04": "#ca8a04",
}

_NODES = None
_MAP = None

def _load():
    global _NODES, _MAP
    if _MAP is not None:
        return
    with open(JSON_PATH, encoding="utf-8") as f:
        _NODES = json.load(f)
    _MAP = {x["id"]: x for x in _NODES}

def color_for(code):
    m = re.search(r"9a(\d{2})_(\d{2})", code)
    if m:
        key = "%s_%s" % (int(m.group(1)), m.group(2))
        return SECTION_COLOR.get(key, "#64748b")
    return "#64748b"

def name_for(code):
    _load()
    node = _MAP.get(code)
    if node:
        return node["name"]
    # 兼容节级编码（无 a/b/c 后缀）
    return code

def all_codes():
    _load()
    return list(_MAP.keys())

def exists(code):
    _load()
    return code in _MAP
