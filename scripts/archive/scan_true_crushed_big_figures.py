# -*- coding: utf-8 -*-
"""
scan_true_crushed_big_figures.py
精准查找：真实物理像素为大图（w >= 100 且 h >= 100），但样式被声明为 <= 40px (约 <= 2.5em) 的题目
"""
import sys
import os
import glob
import json
import re
from PIL import Image
Image.MAX_IMAGE_PIXELS = None

sys.path.insert(0, r"D:\zy\project\testbatch")
import core.turso_writer as tw

IMG_TAG = re.compile(r'<img\b[^>]*>', re.I)
SRC_RE = re.compile(r'src=["\']([^"\']+)["\']', re.I)
STYLE_RE = re.compile(r'style=["\']([^"\']*)["\']', re.I)
CLASS_RE = re.compile(r'class=["\']([^"\']*)["\']', re.I)
MAX_H_EM = re.compile(r'max-height\s*:\s*([0-9.]+)\s*em', re.I)
HEIGHT_PX = re.compile(r'(?:^|;)\s*height\s*:\s*([0-9.]+)\s*px', re.I)
MAX_H_PX = re.compile(r'(?:^|;)\s*max-height\s*:\s*([0-9.]+)\s*px', re.I)

# 本地建立物理文件尺寸索引: (paper_id, filename) -> (w, h, full_path)
print("1. 正在建立本地图片物理像素索引...")
local_img_sizes = {} # (slug_lower, basename_lower) -> (w, h, path)

for root_dir in [
    r"D:\zy\project\testbatch\work_phys9_scan\papers",
    r"D:\zy\project\testbatch\work_math9_scan\papers",
    r"D:\zy\project\testbatch\work_chem9_scan\papers",
]:
    if not os.path.exists(root_dir):
        continue
    for pdir in glob.glob(os.path.join(root_dir, "*")):
        if not os.path.isdir(pdir):
            continue
        pid = os.path.basename(pdir).lower()
        for sub in ["media", "media_sol"]:
            sdir = os.path.join(pdir, sub)
            if not os.path.exists(sdir):
                continue
            for fn in os.listdir(sdir):
                if fn.lower().endswith((".png", ".jpg", ".jpeg")):
                    fp = os.path.join(sdir, fn)
                    try:
                        with Image.open(fp) as im:
                            local_img_sizes[(pid, fn.lower())] = (im.width, im.height, fp)
                    except Exception:
                        pass

print(f"本地索引建立完成，收录图片: {len(local_img_sizes)} 张")

def get_phys_size(src: str):
    # src 可能形如: https://test.zyddff.top/diagrams/math9_m168/Q_MATH9_xxx_image2.png
    # 或者 media/image2.png, media_sol/image5.png
    fname = os.path.basename(src).lower()
    # 找 pid / slug
    m_slug = re.search(r'diagrams/[a-z0-9_]+?([a-z]\d+)/', src, re.I)
    pid = m_slug.group(1).lower() if m_slug else ""
    
    # 尝试匹配
    if pid and (pid, fname) in local_img_sizes:
        return local_img_sizes[(pid, fname)]
    
    # 若带 QID 前缀，如 Q_MATH9_xxx_image2.png -> image2.png
    bare_name = fname.split("_")[-1] if "_" in fname else fname
    if pid and (pid, bare_name) in local_img_sizes:
        return local_img_sizes[(pid, bare_name)]
        
    return None

def analyze_tag(tag: str):
    m_src = SRC_RE.search(tag)
    src = m_src.group(1) if m_src else ""
    m_st = STYLE_RE.search(tag)
    style = m_st.group(1) if m_st else ""
    m_cls = CLASS_RE.search(tag)
    cls_name = m_cls.group(1) if m_cls else ""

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
    print("2. 正在全库扫描大图被压成小图的真实案例...")
    rows = tw._exec("SELECT id, subject, grade, content, solution FROM questions WHERE content LIKE '%<img%' OR solution LIKE '%<img%'")
    
    crushed_big_figs = []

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
                phys = get_phys_size(info["src"])
                if phys:
                    w, h, p = phys
                    if (w >= 100 and h >= 100) or (w * h >= 15000):
                        crushed_big_figs.append({
                            "id": qid,
                            "subject": subj,
                            "region": "stem",
                            "tag": tag,
                            "src": info["src"],
                            "unit": info["unit"],
                            "class": info["class"],
                            "phys_wh": (w, h),
                            "has_svg": has_svg,
                            "path": p,
                        })

        # 检查解析
        expl = str(sol.get("explanation") or "") + " " + str(sol.get("answer") or "")
        for m in IMG_TAG.finditer(expl):
            tag = m.group(0)
            info = analyze_tag(tag)
            if info["is_small_crushed"]:
                phys = get_phys_size(info["src"])
                if phys:
                    w, h, p = phys
                    if (w >= 100 and h >= 100) or (w * h >= 15000):
                        crushed_big_figs.append({
                            "id": qid,
                            "subject": subj,
                            "region": "solution",
                            "tag": tag,
                            "src": info["src"],
                            "unit": info["unit"],
                            "class": info["class"],
                            "phys_wh": (w, h),
                            "has_svg": True, # 解析图不走 svg_diagram
                            "path": p,
                        })

    print(f"\n【审计结果】全库查出「真正的大图被压制为 <= 40px」总数: {len(crushed_big_figs)}")
    from collections import Counter
    print("按区域:", Counter(x["region"] for x in crushed_big_figs))
    print("按学科:", Counter(x["subject"] for x in crushed_big_figs))
    print("按限制样式:", Counter(x["unit"] for x in crushed_big_figs))
    print("按类名:", Counter(x["class"] for x in crushed_big_figs))

    stem_cases = [x for x in crushed_big_figs if x["region"] == "stem"]
    sol_cases = [x for x in crushed_big_figs if x["region"] == "solution"]

    print("\n" + "="*60)
    print(f"--- 题干大图被压小图案例（共 {len(stem_cases)} 例）---")
    for x in stem_cases[:15]:
        print(f"  {x['subject']} {x['id']}: 物理尺寸={x['phys_wh']} -> 被压成 [{x['unit']}] (class={x['class']})")
        print(f"    has_svg={x['has_svg']} src={x['src']}")

    print("\n" + "="*60)
    print(f"--- 解析大图被压小图案例（共 {len(sol_cases)} 例）---")
    for x in sol_cases[:15]:
        print(f"  {x['subject']} {x['id']}: 物理尺寸={x['phys_wh']} -> 被压成 [{x['unit']}] (class={x['class']})")
        print(f"    src={x['src']}")

if __name__ == "__main__":
    main()
