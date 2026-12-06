# -*- coding: utf-8 -*-
"""任意 work_chn*/work_phys*/work_chem*/work_math* 工程下的
media / media_sol 浅灰斜向水印就地清洗（G4.9 阻断项自愈通用版）。

用法：
    python scripts/clean_wm_local.py --work work_chn8_scan CH006:image4.jpeg CH006:image5.jpeg
    python scripts/clean_wm_local.py --work work_chn8_scan --all CH006

说明：
    原 work_phys9_scan/_clean_wm_local.py 把工程目录写死在本文件同级，
    语文/化学/数学 无法复用。这里改为 --work 指定工程目录，
    并支持 --all <pid> 直接清洗整卷 media 与 media_sol 下的全部图片。
"""
import os
import sys
import argparse

_ROOT = r"D:\zy\project\testbatch"
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from PIL import Image

Image.MAX_IMAGE_PIXELS = 100_000_000
from core.image_enhancer import remove_light_watermark

IMG_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")


def clean_one(fp, label):
    if not os.path.exists(fp):
        print("MISS", label)
        return False
    im = Image.open(fp)
    out, changed, rep = remove_light_watermark(im)
    if changed:
        out.convert("RGB").save(fp) if fp.lower().endswith((".jpg", ".jpeg")) else out.save(fp)
    print("%-40s changed=%-5s wm_before=%.4f white=%.3f action=%s"
          % (label, changed, rep.get("wm_ratio_before", 0),
             rep.get("white_bg_ratio", 0), rep.get("action")))
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True, help="工程目录名，如 work_chn8_scan")
    ap.add_argument("--all", metavar="PID", default=None, help="清洗整卷全部图片")
    ap.add_argument("specs", nargs="*", help="PID:filename 形式，如 CH006:image4.jpeg")
    args = ap.parse_args()

    papers = os.path.join(_ROOT, args.work, "papers")
    if not os.path.isdir(papers):
        raise SystemExit(f"工程目录不存在：{papers}")

    n_changed = 0
    if args.all:
        for sub in ("media", "media_sol"):
            d = os.path.join(papers, args.all, sub)
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                if fn.lower().endswith(IMG_EXT):
                    if clean_one(os.path.join(d, fn), f"{args.all}:{sub}/{fn}"):
                        n_changed += 1
    for spec in args.specs:
        pid, fn = spec.split(":", 1)
        for sub in ("media", "media_sol"):
            fp = os.path.join(papers, pid, sub, fn)
            if os.path.exists(fp):
                if clean_one(fp, f"{pid}:{sub}/{fn}"):
                    n_changed += 1
                break
        else:
            print("MISS", spec)
    print(f"完成：清洗 {n_changed} 张")


if __name__ == "__main__":
    main()
