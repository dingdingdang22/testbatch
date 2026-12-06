# -*- coding: utf-8 -*-
"""scan_punct_fragment_images.py — 扫描各学科 media 目录里的「纯标点碎片图」。

MathType 常把「（」「）」等纯标点单独导出成矢量图（WMF/EMF），转码成 PNG 后
只剩一张 36×68 的小碎片。语义上它是文字标点，却以图片形态入题，
在前端被当成独立大图后会被放大到 28rem 高，视觉上凭空竖出两个巨大括号。

判据（同时满足才判定为标点碎片）：
  1. 物理宽度 ≤ 60px 且高度 ≤ 100px（窄条形）
  2. 墨迹占比 < 15%（几乎全是空白）
  3. 墨迹连通区域只有一个（单笔画，不是插图）
"""
import os
import sys
import glob

from PIL import Image
import numpy as np

MAX_W = 60
MAX_H = 100
MAX_INK = 0.15


def scan_dir(media_dir):
    hits = []
    if not os.path.isdir(media_dir):
        return hits
    for fp in sorted(glob.glob(os.path.join(media_dir, "*.png"))):
        try:
            with Image.open(fp) as im:
                w, h = im.size
                if w > MAX_W or h > MAX_H:
                    continue
                arr = np.array(im.convert("L"))
        except Exception:
            continue
        ink = arr < 128
        ratio = float(ink.mean())
        if ratio >= MAX_INK:
            continue
        ys, xs = np.where(ink)
        if len(xs) == 0:
            continue
        bbox = (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))
        bw, bh = bbox[2] - bbox[0] + 1, bbox[3] - bbox[1] + 1
        # 单笔画判定：墨迹在垂直方向上连通（同一列上贯穿）
        col_hits = []
        for x in range(bbox[0], bbox[2] + 1):
            col = ink[:, x]
            ys_c = np.where(col)[0]
            col_hits.append((int(ys_c.min()), int(ys_c.max())) if len(ys_c) else None)
        connected = sum(1 for c in col_hits if c is not None)
        hits.append({
            "file": os.path.basename(fp),
            "size": f"{w}x{h}",
            "ink": round(ratio, 4),
            "bbox": f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}",
            "glyph_wh": f"{bw}x{bh}",
            "ink_cols": connected,
        })
    return hits


def main():
    roots = sys.argv[1:] or [
        r"D:\zy\project\testbatch\work_chem9_scan\papers",
        r"D:\zy\project\testbatch\work_math9_scan\papers",
        r"D:\zy\project\testbatch\work_phys9_scan\papers",
        r"D:\zy\project\testbatch\work_chn9_scan\papers",
        r"D:\zy\project\testbatch\work_chn8_scan\papers",
        r"D:\zy\project\testbatch\work_chn7_scan\papers",
    ]
    total = 0
    per_paper = {}
    for root in roots:
        for paper_dir in sorted(glob.glob(os.path.join(root, "*"))):
            if not os.path.isdir(paper_dir):
                continue
            for sub in ("media", "media_sol"):
                hits = scan_dir(os.path.join(paper_dir, sub))
                if hits:
                    key = f"{os.path.basename(paper_dir)}/{sub}"
                    per_paper[key] = hits
                    total += len(hits)
    print(f"=== 标点碎片图扫描：共 {total} 张 ===")
    for key, hits in per_paper.items():
        print(f"\n[{key}] {len(hits)} 张")
        for h in hits:
            print(f"   {h['file']:<18} {h['size']:<10} ink={h['ink']:.3f} glyph={h['glyph_wh']:<9} cols={h['ink_cols']}")


if __name__ == "__main__":
    main()
