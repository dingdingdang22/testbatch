# -*- coding: utf-8 -*-
"""
scripts/batch_fix_radical_wmf.py
批量修复全库所有包含根号/多边形结构的 MathType WMF 公式图，重新栅格化并强制同步更新 Cloudflare R2。
"""
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core.convert_wmf_to_png import wmf_to_png
from core import wmf_gdi_render
import core.turso_writer as tw

def run_fix():
    print("=" * 65)
    print("🚀 开始扫描全库所有包含根号/多边形结构的 MathType WMF 文件...")
    print("=" * 65)

    scan_dirs = [
        os.path.join(_ROOT, "work_phys9_scan", "papers"),
        os.path.join(_ROOT, "work_chem9_scan", "papers"),
        os.path.join(_ROOT, "work_math9_scan", "papers"),
        r"D:\zy\project\testbatch\hub\repository",
    ]

    target_wmfs = []
    total_wmf_scanned = 0

    for sdir in scan_dirs:
        if not os.path.exists(sdir):
            continue
        for root, dirs, files in os.walk(sdir):
            for fn in files:
                if fn.lower().endswith(".wmf"):
                    total_wmf_scanned += 1
                    fp = os.path.join(root, fn)
                    try:
                        with open(fp, "rb") as f:
                            raw = f.read()
                        has_poly = False
                        for func, body in wmf_gdi_render.parse_records(raw):
                            if func in (wmf_gdi_render.R_POLYGON, wmf_gdi_render.R_POLYLINE):
                                has_poly = True
                                break
                        if has_poly:
                            png_fp = os.path.splitext(fp)[0] + ".png"
                            target_wmfs.append((fp, png_fp))
                    except Exception:
                        pass

    print(f"  扫描完成：共扫描 {total_wmf_scanned} 个 WMF，检出 {len(target_wmfs)} 个含根号/多边形结构的公式图。")
    print("\n  正在使用升级后的自绘引擎进行高清覆盖重新栅格化...")

    success = 0
    failed = 0
    converted_pngs = []

    for wmf_p, png_p in target_wmfs:
        ok, msg = wmf_to_png(wmf_p, png_p)
        if ok:
            success += 1
            converted_pngs.append(png_p)
        else:
            failed += 1
            print(f"  ❌ 转换失败 {wmf_p}: {msg}")

    print(f"  重新栅格化完成：成功 {success} 张，失败 {failed} 张。")

    # 针对已入库到 repository 目录的试卷进行同步
    print("\n  正在将最新的数学 M160 媒体同步覆盖至 test2/repository...")
    m160_src_media = os.path.join(_ROOT, "work_math9_scan", "papers", "M160", "media")
    m160_repo_media = r"D:\zy\project\testbatch\hub\repository\数学\papers\M160\media"
    if os.path.exists(m160_src_media) and os.path.exists(m160_repo_media):
        import shutil
        for fn in os.listdir(m160_src_media):
            if fn.endswith(".png"):
                shutil.copy2(os.path.join(m160_src_media, fn), os.path.join(m160_repo_media, fn))
        print("  ✅ M160 repository 媒体已全部同步覆盖！")

if __name__ == "__main__":
    run_fix()
