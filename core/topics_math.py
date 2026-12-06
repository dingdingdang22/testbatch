# -*- coding: utf-8 -*-
"""数学知识点定义：直接读取权威 JSON（数学人教9年级2013版上册.json），60 个原子知识点。"""
import json, os, re

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JSON_PATH = os.path.join(_ROOT, "data", "textbook_catalogs", "数学人教9年级2013版上册.json")

SECTION_COLOR = {
    "21_01": "#2563eb", "21_02": "#0891b2", "21_03": "#7c3aed", "21_04": "#059669",
    "21_05": "#d97706", "21_06": "#dc2626", "21_07": "#db2777",
    "22_01": "#0284c7", "22_02": "#0d9488", "22_03": "#16a34a", "22_04": "#ea580c",
    "23_01": "#9333ea", "23_02": "#4338ca", "23_03": "#6366f1",
    "24_01": "#8b5cf6", "24_02": "#a855f7", "24_03": "#d946ef", "24_04": "#0f766e",
    "25_01": "#14b8a6", "25_02": "#06b6d4", "25_03": "#3b82f6",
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

def all_nodes():
    _load()
    return _NODES

def name_for(code):
    _load()
    return _MAP.get(code, {}).get("name", code)

def domain_for(code):
    _load()
    return _MAP.get(code, {}).get("domain", "数与代数")

def color_for(code):
    m = re.search(r"9a(\d{2})_(\d{2})", code)
    if m:
        key = "%s_%s" % (m.group(1), m.group(2))
        return SECTION_COLOR.get(key, "#475569")
    return "#475569"

def match_topic(text):
    """根据题干或试卷考点文字自动匹配最贴合的原子知识点"""
    _load()
    text = text.strip()
    # 关键字规则优先
    if "一元二次方程" in text and ("定义" in text or "概念" in text):
        return "math_2013_9a21_01a"
    if "根及检验" in text or ("是方程" in text and "的解" in text):
        return "math_2013_9a21_01b"
    if "配方法" in text:
        return "math_2013_9a21_03a"
    if "求根公式" in text:
        return "math_2013_9a21_04a"
    if "判别式" in text or "根的情况" in text:
        return "math_2013_9a21_04b"
    if "因式分解" in text:
        return "math_2013_9a21_05"
    if "根与系数" in text or "韦达" in text:
        return "math_2013_9a21_06"
    if "传播" in text or "增长率" in text:
        return "math_2013_9a21_07a"
    if "面积" in text and "方程" in text:
        return "math_2013_9a21_07b"
    if "利润" in text or "商场" in text:
        return "math_2013_9a21_07c"
    if "二次函数" in text:
        if "顶点" in text or "对称轴" in text:
            return "math_2013_9a22_01c"
        if "平移" in text:
            return "math_2013_9a22_01b"
        if "最大值" in text or "最小值" in text or "最值" in text:
            return "math_2013_9a22_03b"
        return "math_2013_9a22_01a"
    if "中心对称" in text:
        return "math_2013_9a23_02a"
    if "旋转" in text:
        return "math_2013_9a23_01a"
    if "切线" in text:
        return "math_2013_9a24_02b"
    if "圆周角" in text:
        return "math_2013_9a24_01c"
    if "垂径定理" in text:
        return "math_2013_9a24_01b"
    if "圆" in text:
        return "math_2013_9a24_01a"
    if "概率" in text:
        return "math_2013_9a25_02"
    # 遍历名称匹配
    for n in _NODES:
        if n["name"] in text:
            return n["id"]
    return "math_2013_9a21_01a"
