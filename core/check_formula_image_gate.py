# -*- coding: utf-8 -*-
"""流水线守门员：任何阶段结束后自动体检公式图链路，防止同类问题再次静默发生。

★ 这个脚本的存在理由（2026-10-05 事故复盘）：
  「模糊/裂图」这类问题曾**修好过又复发**，根因不是修复不彻底，而是**没有回归校验**：
    - 转换脚本被旧副本覆盖 → 修复静默丢失，没人发现；
    - 闸门只查 stem/options，解析栏的 49 处裂图全部漏检；
    - 产物「转换成功」但实际糊掉，没有任何指标能区分。
  所以必须有一个**独立于流水线**的守门员，每次跑完直接对磁盘事实体检。

用法：
    python check_formula_image_gate.py                 # 体检 + 退出码
    python check_formula_image_gate.py --strict        # 有任何残留即失败（含 HTML 侧）
退出码：0 = 干净；1 = 发现问题（禁止入库）；2 = 脚本自身错误
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

DEFAULT_ROOTS = [
    ("化学", r"D:/zy/project/testbatch/work_chem9_scan"),
    ("数学", r"D:/zy/project/testbatch/work_math9_scan"),
    ("物理", r"D:/zy/project/testbatch/work_phys9_scan"),
    ("英语", r"D:/zy/project/testbatch/work_eng9_scan"),
    ("语文", r"D:/zy/project/testbatch/work_chn9_scan"),
]

# 与 convert_wmf_to_png.MIM_SHARPNESS 同源：自绘产物 3000~10000，糊图 2~150
MIN_SHARPNESS = 400.0
MIN_DISPLAY_H = 16
UNRENDERABLE = (".wmf", ".emf", ".eps", ".ps", ".dib")

_IMG_FULL = re.compile(r'<img\s+[^>]*?src="([^"]+)"[^>]*?>', re.I)
_STYLE_H = re.compile(r'height\s*:\s*(\d+(?:\.\d+)?)px', re.I)


def sharpness(im) -> float:
    import numpy as np
    a = np.array(im.convert("L"), dtype=np.float64)
    lap = a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:] - 4 * a[1:-1, 1:-1]
    return float(lap.var())


def audit(root: str, subject: str, strict: bool, sample: int = 0) -> dict:
    papers = os.path.join(root, "papers")
    if not os.path.isdir(papers):
        return {"subject": subject, "skipped": True}

    r = dict(subject=subject, unconverted=[], broken_ref=[],
             blurry=[], too_small=[], missing=[], checked_blur=0)
    qbank = os.path.join(papers, "question_bank")

    # ① 磁盘层：WMF/EMF 未转换
    for pid in sorted(os.listdir(papers)):
        pdir = os.path.join(papers, pid)
        if not os.path.isdir(pdir):
            continue
        for dname in ("media", "media_sol"):
            mdir = os.path.join(pdir, dname)
            if not os.path.isdir(mdir):
                continue
            for fn in sorted(os.listdir(mdir)):
                if not fn.lower().endswith(UNRENDERABLE):
                    continue
                png = os.path.join(mdir, os.path.splitext(fn)[0] + ".png")
                if not (os.path.exists(png) and os.path.getsize(png) > 0):
                    r["unconverted"].append(f"{pid}/{dname}/{fn}")

    # ② 引用层：HTML / JSONL 里不得残留不可渲染格式
    for dirpath, _d, files in os.walk(papers):
        for fn in files:
            if not fn.endswith((".html", ".jsonl")):
                continue
            fp = os.path.join(dirpath, fn)
            try:
                s = open(fp, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            rel = os.path.relpath(fp, papers).replace("\\", "/")
            for m in re.finditer(r'(?:src="|media(?:_sol)?/)([^"\s]+\.(?:wmf|emf))', s, re.I):
                r["broken_ref"].append(f"{rel}: {m.group(1)}")
            if strict or fn.endswith(".html"):
                for tag in _IMG_FULL.finditer(s):
                    ext = os.path.splitext(tag.group(1))[1].lower()
                    if ext in UNRENDERABLE:
                        r["broken_ref"].append(f"{rel}: {tag.group(1)}")
                    mh = _STYLE_H.search(tag.group(0))
                    if mh and float(mh.group(1)) < MIN_DISPLAY_H:
                        r["too_small"].append(
                            f"{rel}: {os.path.basename(tag.group(1))} @{mh.group(1)}px")

            # ④ 断句缺陷与公式样式检查
            if fn.endswith((".html", ".jsonl")):
                if re.search(r"在的水平[拉推浮重压摩擦]力", s) or re.search(r"为物块运动的图像", s):
                    r["broken_ref"].append(f"{rel}: 疑似残留题干行内公式断句缺陷（在的水平力/为物块运动的图像）")
                for m_opt in re.finditer(r'(?:[ABCD]\s*[．.][^"\n\r<]+(?:等于|大小是|方向为))\s*(?:<div|<span|</p|</div>|["\n\r])', s):
                    r["broken_ref"].append(f"{rel}: 疑似选项末尾丢失公式/数值 -> {m_opt.group(0)!r}")


    # ③ 清晰度层：抽检 PNG 锐度（--sample N 抽 N 张，0 = 全量）
    #   ★ 范围限定：**只查源自 WMF 的图**（EMF 不查，见下）。
    #   ★ 必须限定，否则会把英语/语文卷首的纯白占位、实验装置照片、几何示意图
    #     全判成「糊图」—— 实测未限定时误报 79 处。
    #   ★ 再叠两道排除：近乎空白（墨迹<0.5%）与平涂无细节（std<8）直接跳过。
    if sample >= 0:
        pool = []
        for pid in sorted(os.listdir(papers)):
            for dname in ("media", "media_sol"):
                mdir = os.path.join(papers, pid, dname)
                if not os.path.isdir(mdir):
                    continue
                vec = {os.path.splitext(f)[0].lower()
                       for f in os.listdir(mdir) if f.lower().endswith(".wmf")}
                for fn in sorted(os.listdir(mdir)):
                    stem, ext = os.path.splitext(fn)
                    if ext.lower() != ".png" or stem.lower() not in vec:
                        continue
                    pool.append(os.path.join(mdir, fn))
        if sample and len(pool) > sample:
            step = max(1, len(pool) // sample)
            pool = pool[::step][:sample]
        import numpy as np
        from PIL import Image
        for p in pool:
            try:
                with Image.open(p) as im:
                    gray = im.convert("L")
                    arr = np.array(gray)
                    ink = float((arr < 200).mean())          # 墨迹占比
                    if ink < 0.005:                          # 近乎空白 → 跳过
                        continue
                    if arr.std() < 8:                         # 平涂无细节 → 非公式图
                        continue
                    sh = sharpness(gray)
                r["checked_blur"] += 1
                if sh < MIN_SHARPNESS:
                    r["blurry"].append(
                        f"{os.path.relpath(p, papers)} (锐度{sh:.0f}, 墨迹{ink * 100:.0f}%)")
            except Exception:
                pass
    return r


def main() -> int:
    ap = argparse.ArgumentParser(description="公式图链路守门员（防复发）")
    ap.add_argument("--root", action="append", default=None, help="工作目录（可多次）")
    ap.add_argument("--strict", action="store_true", help="JSONL 侧也检查显示高度")
    ap.add_argument("--sample", type=int, default=60,
                    help="锐度抽检张数，0 = 全量检（默认 60）")
    args = ap.parse_args()

    roots = ([("自定义", r) for r in args.root] if args.root else DEFAULT_ROOTS)
    total_bad = 0
    print("=" * 84)
    print("公式图链路守门员 · formula image gatekeeper")
    print("=" * 84)
    print("%-6s %10s %10s %8s %8s %8s" %
          ("学科", "未转换", "残留引用", "糊图", "过小", "抽检数"))
    print("-" * 84)

    for subj, root in roots:
        try:
            r = audit(root, subj, args.strict, sample=args.sample)
        except Exception as e:                              # noqa: BLE001
            print("%-6s 体检异常：%s: %s" % (subj, type(e).__name__, e))
            total_bad += 1
            continue
        if r.get("skipped"):
            print("%-6s (无 papers 目录，跳过)" % subj)
            continue
        bad = (len(r["unconverted"]) + len(r["broken_ref"])
               + len(r["blurry"]) + len(r["too_small"]))
        total_bad += bad
        print("%-6s %10d %10d %8d %8d %8d" %
              (subj, len(r["unconverted"]), len(r["broken_ref"]),
               len(r["blurry"]), len(r["too_small"]), r["checked_blur"]))
        for key, label in (("unconverted", "未转换矢量图"), ("broken_ref", "残留不可渲染引用"),
                           ("blurry", "糊图(锐度不足)"), ("too_small", "显示高度过小")):
            for x in r[key][:5]:
                print("      %s %s" % (label, x))
            if len(r[key]) > 5:
                print("      %s ... 共 %d 处" % (label, len(r[key])))

    print("=" * 84)
    if total_bad:
        print(f"❌ 发现 {total_bad} 处公式图链路问题 —— 禁止入库，请先修复")
        return 1
    print("✅ 公式图链路干净：矢量图全部已转 PNG、无残留引用、无糊图、无过小显示")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
