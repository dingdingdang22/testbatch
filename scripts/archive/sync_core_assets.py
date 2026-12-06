# -*- coding: utf-8 -*-
"""core 与项目根目录模块之间的自包含资产同步器（单一真源：testbatch/core/）。"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CORE = os.path.join(ROOT, "core")
SKILL_ROOT = ROOT
REVERSE_ASSETS: dict[str, str] = {}

# 需要从技能包同步进 core 的资产。
# 值为技能包中的文件名；键为同步后在 core 中的文件名（保持一致，便于 import）。
ASSETS: dict[str, str] = {
    # ── 已在 core 中、需保持同源的模块 ──
    "qc_gate.py": "qc_gate.py",
    "convert_wmf_to_png.py": "convert_wmf_to_png.py",
    "ad_filter_module.py": "ad_filter_module.py",
    # ── 旧管线在用、新管线此前完全没接的关键清洗/提取能力 ──
    "answer_extract.py": "answer_extract.py",        # extract_answer：占位答案兜底
    "clean_explanation.py": "clean_explanation.py",  # clean_explanation：解析正文冗余剥离
    "trim_media_borders.py": "trim_media_borders.py",  # 去图片黑边（阅览 Graphs 关键）
    "strip_watermark_images.py": "strip_watermark_images.py",  # 水印图剔除
    "check_formula_image_gate.py": "check_formula_image_gate.py",  # 公式图闸门
    "wmf_gdi_render.py": "wmf_gdi_render.py",        # WMF → PNG 的 GDI 自绘引擎
    "topics_math.py": "topics_math.py",              # 学科 domain 映射样本
    "record_builder.py": "record_builder.py",        # 13 字段落库记录单一出口（含双映射模型对齐）
    "topic_dual_mapper.py": "topic_dual_mapper.py",  # 双映射模型 (SubjectMappingModel) 转换引擎
    "source_chapter.py": "source_chapter.py",        # 2026-11-12 源卷章节证据契约与统一接入
}


def md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check(diffs: list[str]) -> None:
    """把差异明细打到 stdout。"""
    if not diffs:
        print("  ✅ core 与技能包资产完全一致（%d 个文件）" % len(ASSETS))
        return
    print("  ❌ 检测到 %d 处资产漂移：" % len(diffs))
    for d in diffs:
        print("     · " + d)


def _sync_pair(src: str, dst: str, label: str, check_only: bool,
               diffs: list[str], stats: dict) -> None:
    """比对单个 (src, dst) 并在非体检模式下复制。"""
    if not os.path.exists(src):
        diffs.append("源缺失：%s" % label)
        return
    if not os.path.exists(dst):
        diffs.append("目标缺失：%s（需同步）" % label)
        if not check_only:
            shutil.copy2(src, dst)
            stats["copied"] += 1
            diffs[-1] += " → 已复制"
        return
    a, b = md5(src), md5(dst)
    if a != b:
        diffs.append("内容漂移：%s（源=%s 目标=%s）" % (label, a[:8], b[:8]))
        if not check_only:
            shutil.copy2(src, dst)
            stats["copied"] += 1
            diffs[-1] += " → 已覆盖"


def locate_core(explicit_root: str = "") -> str:
    """定位 core/ 目录。

    默认取「本脚本所在目录的父目录/core」，便于随技能包一起分发；
    可用 --root 显式指定，在本脚本被拷到别的项目根目录时也成立。
    """
    if explicit_root:
        return os.path.join(explicit_root, "core")
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "core")


def run(check_only: bool, core_dir: str) -> int:
    global CORE
    CORE = core_dir
    print("=" * 72)
    print("  core 资产同步器 · 技能包 scripts/ ⇄ core/")
    print("=" * 72)
    print("  技能包目录：%s" % SKILL_ROOT)
    print("  core   目录：%s" % CORE)
    if not os.path.isdir(SKILL_ROOT):
        print("  ❌ 技能包 scripts/ 不存在，无法同步。")
        return 2

    diffs: list[str] = []
    stats = {"copied": 0}

    print("\n  ── 方向 A：技能包 → core（%d 项）──" % len(ASSETS))
    for dst_name, src_name in ASSETS.items():
        _sync_pair(os.path.join(SKILL_ROOT, src_name),
                   os.path.join(CORE, dst_name),
                   "core/%s" % dst_name, check_only, diffs, stats)

    print("  ── 方向 B：core → 技能包（%d 项，core 独有修复）──" % len(REVERSE_ASSETS))
    for src_name, dst_name in REVERSE_ASSETS.items():
        _sync_pair(os.path.join(CORE, src_name),
                   os.path.join(SKILL_ROOT, dst_name),
                   "skill/%s" % dst_name, check_only, diffs, stats)

    print()
    total = len(ASSETS) + len(REVERSE_ASSETS)
    if not diffs:
        print("  ✅ 两侧资产完全一致（%d 个文件）" % total)
    else:
        print("  ❌ 检测到 %d 处资产漂移：" % len(diffs))
        for d in diffs:
            print("     · " + d)
    if not check_only and stats["copied"]:
        print("  📥 已实际同步 %d 个文件" % stats["copied"])
    return 1 if diffs and check_only else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="同步技能包资产到 core/")
    ap.add_argument("--check", action="store_true", help="只比对不复制")
    ap.add_argument("--root", default="", help="项目根目录（core/ 的父目录），缺省自动推导")
    args = ap.parse_args()
    return run(args.check, locate_core(args.root))


if __name__ == "__main__":
    sys.exit(main())
