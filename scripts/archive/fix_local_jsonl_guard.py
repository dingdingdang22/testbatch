# -*- coding: utf-8 -*-
"""
fix_local_jsonl_guard.py — 本地 JSONL 行内图护栏补齐（存量治理）

用途：本地 `work_*/papers/question_bank/*.jsonl` 是历史流水线的产物，
其中大量文本流里的 <img> 仍缺 `qb-inline-formula` 护栏（新版流水线已修，
但存量文件不会自动重生成）。本脚本对本地 JSONL 做就地补齐，
使本地数据与线上（已治理）保持一致，并让 G16 门禁在本地阶段即可拦截。

用法：
  python scripts/fix_local_jsonl_guard.py --dry-run
  python scripts/fix_local_jsonl_guard.py --apply
"""
import os
import re
import sys
import json
import glob
import shutil
import datetime
import argparse

sys.path.insert(0, r"D:\zy\project\testbatch")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fix_inline_img_guard import add_guard, needs_guard, IMG_TAG  # noqa: E402

SUBJ_DIRS = {
    "语文": ["work_chn9_scan", "work_chn8_scan", "work_chn7_scan"],
    "数学": ["work_math9_scan"],
    "化学": ["work_chem9_scan"],
    "物理": ["work_phys9_scan"],
    "英语": ["work_eng9_scan"],
}


def collect_files():
    out = []
    for subject, dirs in SUBJ_DIRS.items():
        for d in dirs:
            root = os.path.join(r"D:\zy\project\testbatch", d, "papers", "question_bank")
            if not os.path.isdir(root):
                continue
            for fp in sorted(glob.glob(os.path.join(root, "*.jsonl"))):
                if "全量汇总" in os.path.basename(fp):
                    continue
                out.append((subject, fp))
    return out


def fix_record(rec):
    """对一条记录里的所有文本流补行内图护栏，返回补齐的标签数。"""
    content = rec.get("content")
    solution = rec.get("solution")
    n = 0
    for holder, key in ((content, "stem"), (solution, "answer"),
                        (solution, "explanation"), (solution, "rubric")):
        if not isinstance(holder, dict):
            continue
        v = holder.get(key)
        if not isinstance(v, str) or "<img" not in v:
            continue
        def _rep(m):
            nonlocal n
            tag = m.group(0)
            if needs_guard(tag):
                n += 1
                return add_guard(tag)
            return tag
        holder[key] = IMG_TAG.sub(_rep, v)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", default=True)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    files = collect_files()
    print(f"扫描本地 JSONL：{len(files)} 个文件")

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_dir = os.path.join(r"D:\zy\project\testbatch", f"_bak_local_jsonl_guard_{ts}")
    if args.apply:
        os.makedirs(bak_dir, exist_ok=True)

    total_files = 0
    total_tags = 0
    total_rows = 0
    for subject, fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            lines = [ln for ln in f if ln.strip()]
        changed = 0
        out_lines = []
        for ln in lines:
            rec = json.loads(ln)
            c = fix_record(rec)
            changed += c
            out_lines.append(json.dumps(rec, ensure_ascii=False))
        total_rows += len(lines)
        if changed:
            total_files += 1
            total_tags += changed
            if args.apply:
                shutil.copy2(fp, os.path.join(bak_dir, os.path.basename(fp)))
                with open(fp, "w", encoding="utf-8") as f:
                    f.write("\n".join(out_lines) + "\n")

    print(f"扫描题目：{total_rows} 题")
    print(f"需修复文件：{total_files} 个 / 标签 {total_tags} 个")
    if args.apply:
        print(f"✅ 已修复，原始文件备份 → {bak_dir}")
    else:
        print("🔍 [演练模式] 未落库。加 --apply 执行修复。")


if __name__ == "__main__":
    main()
