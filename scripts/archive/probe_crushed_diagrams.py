# -*- coding: utf-8 -*-
"""
probe_crushed_diagrams.py — 探测全库「整幅题图被压成 35px 行内小图」现状
"""
import sys
import os
import json
import re
import urllib.request
from collections import Counter, defaultdict

sys.path.insert(0, r"D:\zy\project\testbatch")
import core.turso_writer as tw

IMG_TAG = re.compile(r'<img\b[^>]*>', re.I)
SRC_RE = re.compile(r'src=["\']([^"\']+)["\']', re.I)
STYLE_RE = re.compile(r'style=["\']([^"\']*)["\']', re.I)
CLASS_RE = re.compile(r'class=["\']([^"\']*)["\']', re.I)
MAX_H_EM = re.compile(r'max-height\s*:\s*([0-9.]+)\s*em', re.I)
HEIGHT_PX = re.compile(r'(?:^|;)\s*height\s*:\s*([0-9.]+)\s*px', re.I)
MAX_H_PX = re.compile(r'(?:^|;)\s*max-height\s*:\s*([0-9.]+)\s*px', re.I)

def analyze_tag(tag: str):
    m_src = SRC_RE.search(tag)
    src = m_src.group(1) if m_src else ""
    m_st = STYLE_RE.search(tag)
    style = m_st.group(1) if m_st else ""
    m_cls = CLASS_RE.search(tag)
    cls_name = m_cls.group(1) if m_cls else ""

    # 计算声明的最大高度（转换为大概的 px）
    em_m = MAX_H_EM.search(style)
    h_px_m = HEIGHT_PX.search(style)
    max_h_px_m = MAX_H_PX.search(style)

    declared_h = None
    unit = None
    if em_m:
        val = float(em_m.group(1))
        declared_h = val * 16.0
        unit = f"{val}em"
    elif h_px_m:
        val = float(h_px_m.group(1))
        declared_h = val
        unit = f"{val}px"
    elif max_h_px_m:
        val = float(max_h_px_m.group(1))
        declared_h = val
        unit = f"max{val}px"

    is_small_crushed = bool(declared_h and declared_h <= 40.0)  # 2.5em ≈ 40px
    return {
        "src": src,
        "style": style,
        "class": cls_name,
        "declared_h": declared_h,
        "unit": unit,
        "is_small_crushed": is_small_crushed,
    }

def main():
    print("正在拉取线上包含 img 标签的所有题目...")
    rows = tw._exec("SELECT id, subject, grade, content, solution FROM questions WHERE content LIKE '%<img%' OR solution LIKE '%<img%'")
    print(f"线上含图题目: {len(rows)}")

    stem_crushed = []
    sol_crushed = []

    for r in rows:
        qid = r["id"]
        subj = r["subject"]
        content = json.loads(r["content"]) if isinstance(r["content"], str) else (r["content"] or {})
        sol = json.loads(r["solution"]) if isinstance(r["solution"], str) else (r["solution"] or {})
        
        stem = str(content.get("stem") or "")
        svg = str(content.get("svg_diagram") or "")
        has_svg = bool(svg and svg != "[]" and svg != '""')

        # 检查题干
        for m in IMG_TAG.finditer(stem):
            tag = m.group(0)
            info = analyze_tag(tag)
            if info["is_small_crushed"]:
                stem_crushed.append({
                    "id": qid,
                    "subject": subj,
                    "tag": tag,
                    "src": info["src"],
                    "unit": info["unit"],
                    "has_svg": has_svg,
                    "svg": svg,
                    "class": info["class"],
                    "region": "stem",
                })

        # 检查解析
        expl = str(sol.get("explanation") or "") + " " + str(sol.get("answer") or "")
        for m in IMG_TAG.finditer(expl):
            tag = m.group(0)
            info = analyze_tag(tag)
            if info["is_small_crushed"]:
                sol_crushed.append({
                    "id": qid,
                    "subject": subj,
                    "tag": tag,
                    "src": info["src"],
                    "unit": info["unit"],
                    "class": info["class"],
                    "region": "solution",
                })

    print("\n" + "=" * 60)
    print("【1】题干中被压制为 <= 40px (约 <= 2.5em) 的图片标签:")
    print(f"  总数: {len(stem_crushed)}")
    subj_cnt = Counter(x["subject"] for x in stem_crushed)
    unit_cnt = Counter(x["unit"] for x in stem_crushed)
    cls_cnt = Counter(x["class"] for x in stem_crushed)
    svg_cnt = Counter("有独立svg_diagram" if x["has_svg"] else "无独立svg_diagram(即原图已丢)" for x in stem_crushed)
    print("  按学科:", dict(subj_cnt))
    print("  按限制尺寸:", dict(unit_cnt))
    print("  按类名:", dict(cls_cnt.most_common(5)))
    print("  独立配图状态:", dict(svg_cnt))

    print("\n抽样查看题干中无独立 svg_diagram 且被压成小图的题目:")
    no_svg_samples = [x for x in stem_crushed if not x["has_svg"]]
    for x in no_svg_samples[:8]:
        print(f"  {x['subject']} {x['id']}: [{x['unit']}] class={x['class']}")
        print(f"    src: {x['src']}")

    print("\n" + "=" * 60)
    print("【2】解析中被压制为 <= 40px (约 <= 2.5em) 的图片标签:")
    print(f"  总数: {len(sol_crushed)}")
    sol_subj_cnt = Counter(x["subject"] for x in sol_crushed)
    sol_unit_cnt = Counter(x["unit"] for x in sol_crushed)
    sol_cls_cnt = Counter(x["class"] for x in sol_crushed)
    print("  按学科:", dict(sol_subj_cnt))
    print("  按限制尺寸:", dict(sol_unit_cnt))
    print("  按类名:", dict(sol_cls_cnt.most_common(5)))

    print("\n抽样查看解析中被压成小图的题目:")
    for x in sol_crushed[:8]:
        print(f"  {x['subject']} {x['id']}: [{x['unit']}] class={x['class']}")
        print(f"    src: {x['src']}")

if __name__ == "__main__":
    main()
