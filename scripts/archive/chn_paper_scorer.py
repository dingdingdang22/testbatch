# -*- coding: utf-8 -*-
"""语文候选卷评分：挑出最适合入库的 5 套。

AI 抽检的 FAIL 主要来自两类源卷缺陷：
  1) 解析缺失 → 落进兜底套话模板（EXPLANATION_TEMPLATE_ONLY）
  2) 结构性残缺（选项缺项、表格丢、加点字/画线标记丢、注释编号错）

闸门只保证格式合规，这里把「套话率」和「结构缺陷数」量化，用于横向选卷。

用法:
    python scripts/chn_paper_scorer.py --dir work_chn8_scan/papers/question_bank
"""
import argparse
import glob
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chn_structure_audit import STUB_MARK, audit_record


def score_file(path: str) -> dict:
    rows = [json.loads(l) for l in io.open(path, encoding="utf-8") if l.strip()]
    n_q = len(rows)
    n_sub = 0
    n_stub = 0
    n_issue = 0
    for r in rows:
        content = r.get("content") or {}
        items = content.get("sub_questions") or []
        if items:
            for s in items:
                n_sub += 1
                if STUB_MARK in str(s.get("solution") or ""):
                    n_stub += 1
        else:
            n_sub += 1
            if STUB_MARK in str((r.get("solution") or {}).get("explanation") or ""):
                n_stub += 1
        # 结构缺陷只统计 A1~A4；A5（套话解析）单独用 stub_rate 表达，
        # 否则 issues 恒等于 stub 数，两个指标退化成同一个。
        n_issue += len([x for x in audit_record(r) if x[0] != "A5"])
    rate = (n_stub / n_sub) if n_sub else 0.0
    return {
        "paper": os.path.basename(path),
        "rows": n_q,
        "subs": n_sub,
        "stub": n_stub,
        "stub_rate": round(rate, 3),
        "issues": n_issue,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--top", type=int, default=8)
    args = ap.parse_args()

    files = sorted(f for f in glob.glob(os.path.join(args.dir, "*.jsonl"))
                   if not re.search(r"全量汇总|月考全集|\.bak$|\.dup", f))
    stats = [score_file(f) for f in files]
    # 排序：结构缺陷少优先，其次套话率低，其次题量多
    stats.sort(key=lambda x: (x["issues"], x["stub_rate"], -x["subs"]))

    print("%-30s %5s %5s %6s %7s %6s" % ("试卷", "题数", "小题", "套话", "套话率", "结构错"))
    print("-" * 66)
    for s in stats:
        print("%-30s %5d %5d %6d %6.1f%% %6d"
              % (s["paper"], s["rows"], s["subs"], s["stub"], s["stub_rate"] * 100, s["issues"]))

    clean = [s for s in stats if s["issues"] == 0]
    print("\n结构零缺陷候选 %d 套；建议取前 %d 套（按套话率升序）：" % (len(clean), args.top))
    for s in clean[:args.top]:
        print("   %-30s 小题 %-3d 套话率 %.1f%%"
              % (s["paper"], s["subs"], s["stub_rate"] * 100))
    return 0


if __name__ == "__main__":
    sys.exit(main())
