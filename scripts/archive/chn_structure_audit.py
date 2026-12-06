# -*- coding: utf-8 -*-
"""语文 JSONL 结构体检（闸门之外的实质缺陷扫描）。

闸门 G1~G16 只看字段与格式，看不出「答案其实是题干回显」「材料是空壳」
「答案尾巴带着下一篇的指导语」这类语义缺陷——这些恰好是 AI 抽检的重点。
本脚本把语文9 CH007 踩过的四类坑固化成可复用的体检项：

  A1 空材料     compound 但 material.text 为空（含纯空白）
  A2 题干回显   answer 与 stem 高度重合（去空白后相等或前 20 字相同）
  A3 跨篇污染   answer/solution 尾巴带「（四）非连续性文本阅读」「三 作文」等下一节标题
  A4 小题断号   sub_id 不连续（与组内最小/最大之间的缺号）
  A5 套话解析   solution 命中兜底模板句

用法:
    python scripts/chn_structure_audit.py --dir work_chn8_scan/papers/question_bank
    python scripts/chn_structure_audit.py --file work_chn9_scan/papers/question_bank/语文9年级_CH007.jsonl
"""
import argparse
import glob
import io
import json
import os
import re
import sys

STUB_MARK = "结合语境与文本内容分析推导"

# 下一节的小标题：全角括号大节号 / 无括号大题号 + 板块词
_SECTION_RE = re.compile(
    r"(?:[（(][一二三四五六七八九十]{1,3}[)）][^\n]{0,24}?(?:阅读|导读|文本|材料|作文))"
    r"|(?:^[ \t　]*[一二三四五六七八九十]{1,3}[ \t　]+(?:作文|写作|阅读|基础|积累|运用|综合性学习))",
    re.M)


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", str(s or ""))


def audit_record(r: dict) -> list:
    """返回 [(code, detail), ...]。"""
    issues = []
    content = r.get("content") or {}
    cat = r.get("category")
    sol = r.get("solution") or {}
    prov = r.get("_provenance") or {}
    num = prov.get("number")

    items = content.get("sub_questions") or []
    if cat == "compound":
        mat = content.get("material") or {}
        if not _norm(mat.get("text")):
            issues.append(("A1", "material.text 为空 (word_count=%s)" % mat.get("word_count")))
        ids = [s.get("sub_id") for s in items if isinstance(s.get("sub_id"), int)]
        if ids:
            lo, hi = min(ids), max(ids)
            missing = [i for i in range(lo, hi + 1) if i not in ids]
            if missing:
                issues.append(("A4", "sub_id 断号 缺 %s" % missing))

    pairs = [(s.get("sub_id"), s.get("stem"), s.get("answer"), s.get("solution"))
             for s in items]
    if not pairs:
        pairs = [(num, content.get("stem"), sol.get("answer"), sol.get("explanation"))]

    for sid, stem, ans, expl in pairs:
        sa, ss = _norm(ans), _norm(stem)
        if sa and ss:
            if sa == ss:
                issues.append(("A2", "sub %s 答案与题干完全一致" % sid))
            elif min(len(sa), len(ss)) >= 20 and sa[:20] == ss[:20]:
                issues.append(("A2", "sub %s 答案与题干前20字相同: %s" % (sid, sa[:30])))
        for label, val in (("answer", ans), ("solution", expl)):
            m = _SECTION_RE.search(str(val or ""))
            if m:
                issues.append(("A3", "sub %s %s 串入下节标题「%s」" % (sid, label, m.group(0).strip())))
        if STUB_MARK in str(expl or ""):
            issues.append(("A5", "sub %s 解析为兜底套话" % sid))
    return issues


def audit_file(path: str) -> tuple:
    rows = [json.loads(l) for l in io.open(path, encoding="utf-8") if l.strip()]
    all_issues = []
    for r in rows:
        for code, detail in audit_record(r):
            all_issues.append((r.get("question_id"), code, detail))
    return len(rows), all_issues


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="", help="扫描目录下所有 *.jsonl")
    ap.add_argument("--file", default="", help="只体检单文件")
    ap.add_argument("--only", default="", help="只报某几类，如 A1,A2")
    args = ap.parse_args()

    files = []
    if args.file:
        files = [args.file]
    elif args.dir:
        files = sorted(f for f in glob.glob(os.path.join(args.dir, "*.jsonl"))
                       if not re.search(r"全量汇总|月考全集|\.bak$|\.dup", f))
    else:
        print("需要 --dir 或 --file")
        return 2

    show = {c.strip().upper() for c in args.only.split(",") if c.strip()}
    total_q = total_i = 0
    fail_files = []
    for f in files:
        n, issues = audit_file(f)
        if show:
            issues = [x for x in issues if x[1] in show]
        total_q += n
        total_i += len(issues)
        name = os.path.basename(f)
        if not issues:
            print("[OK] %-34s rows=%-3d" % (name, n))
            continue
        fail_files.append(name)
        print("[!!] %-34s rows=%-3d issues=%d" % (name, n, len(issues)))
        for qid, code, detail in issues:
            print("       %s %-8s %s" % (code, qid, detail))

    print("-" * 72)
    print("合计: 文件 %d | 题 %d | 问题 %d | 需修 %d 个文件"
          % (len(files), total_q, total_i, len(fail_files)))
    return 0 if total_i == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
