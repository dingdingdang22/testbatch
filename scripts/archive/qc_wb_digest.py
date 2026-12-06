# -*- coding: utf-8 -*-
"""打印 WorkBuddy 抽检样本包的紧凑评审摘要（供会话内人工/模型评审使用）。"""
import sys
import os
import json
import re

sys.path.insert(0, r"D:\zy\project\testbatch")


def clean(t, n):
    """剥标签但保留图片/公式痕迹——否则会误判「公式丢失」。"""
    t = str(t or "")
    n_img = len(re.findall(r"<img\b", t))
    t = re.sub(r"<img[^>]*>", "【图】", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if n_img:
        t = t + (" …[共%d图]" % n_img)
    return t[:n]


def main():
    subject = sys.argv[1]
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 9999
    fp = os.path.join(r"D:\zy\project\testbatch\_tmp_qc_guard", subject, "wb_pending.json")
    pack = json.load(open(fp, encoding="utf-8"))
    print("### 学科 %s | 卷 %s | 总题 %d | 抽检 %d"
          % (subject, ",".join(pack["papers"]), pack["total_questions"], pack["sampled_count"]))
    for i, it in enumerate(pack["samples"][:limit], 1):
        q = it["question"]
        c = q.get("content") or {}
        s = q.get("solution") or {}
        print("\n[%d] %s | %s Q%s | %s | 难度 %s"
              % (i, it["question_id"], it["paper"], it["number"], it["q_type"], q.get("difficulty")))
        stem = clean(c.get("stem"), 420)
        print("  题干: %s" % stem)
        mat = c.get("material") or {}
        if mat:
            print("  材料<%s|%s字>: %s" % (mat.get("title") or "-", len(str(mat.get("text") or "")),
                                        clean(mat.get("text"), 260)))
        opts = c.get("options") or []
        for o in opts:
            print("    %s" % clean(o, 110))
        subs = c.get("sub_questions") or []
        for sq in subs:
            print("    ◦ 小题%s: %s" % (sq.get("sub_id"), clean(sq.get("stem"), 130)))
            print("       答: %s" % clean(sq.get("answer"), 200))
            print("       解: %s" % clean(sq.get("solution"), 150))
        print("  答案: %s" % clean(s.get("answer"), 320))
        print("  解析: %s" % clean(s.get("explanation"), 420))
        if it["static_defects"]:
            for d in it["static_defects"]:
                print("  ⚠ 静态命中 %s/%s @%s: %s" % (d["dimension"], d["severity"],
                                                   d["target_field"], clean(d["evidence"], 90)))


if __name__ == "__main__":
    main()
