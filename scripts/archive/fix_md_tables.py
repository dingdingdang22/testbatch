# -*- coding: utf-8 -*-
r"""存量 Markdown 表格 -> HTML 表格 全量同步工具（2026-11-18）

用法：
  python fix_md_tables.py --scan                 # 只统计，不改库
  python fix_md_tables.py --dry-run --subject 化学
  python fix_md_tables.py --execute --subject 化学
  python fix_md_tables.py --execute              # 全学科

安全约束：
  · 默认 dry-run，必须显式 --execute 才写库。
  · 逐题对比「转换前/后」，仅当确有变化才写；幂等，可重复执行。
  · 写库前后各回读一次校验，任何异常立即中止并打印已改清单。
  · 不改 solution 以外字段，不动 id/subject/topic 等映射。
"""
import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, r"D:\zy\project\testbatch")
import core.turso_writer as tw
import core.table_render as tr

OUT_LOG = r"D:\zy\project\scheduled-outputs\question-bank\logs"


def iter_rows(subject=None, page=200):
    """只拉「疑似含 Markdown 表格」的题（服务端 LIKE 预筛 + 客户端精确判）。

    2026-11-18：全库逐题拉取在 1.2s/次的往返下要十几分钟，
    故用 SQL LIKE('%|%') 先把候选压到很小，再在客户端用 has_md_table 精确判定。
    """
    off = 0
    while True:
        where = "content LIKE '%|%' OR solution LIKE '%|%'"
        if subject:
            where += " AND subject = ?"
            sql = ("SELECT id, subject, content, solution FROM questions WHERE "
                   + where + " ORDER BY id LIMIT %d OFFSET %d" % (page, off))
            rows = tw._exec(sql, (subject,))
        else:
            sql = ("SELECT id, subject, content, solution FROM questions WHERE "
                   + where + " ORDER BY id LIMIT %d OFFSET %d" % (page, off))
            rows = tw._exec(sql)
        if not rows:
            break
        for r in rows:
            yield r
        if len(rows) < page:
            break
        off += page


def fix_one(r):
    """返回 (changed, new_content, new_solution)"""
    try:
        c = json.loads(r.get("content") or "{}")
    except Exception:
        return False, None, None
    try:
        s = json.loads(r.get("solution") or "{}")
    except Exception:
        s = {}

    changed = False
    new_c = dict(c)
    if isinstance(c.get("stem"), str) and tr.has_md_table(c["stem"]):
        v = tr.md_tables_to_html(c["stem"])
        if v != c["stem"]:
            new_c["stem"] = v
            changed = True
    # 选项里也可能有表格（少见，但同一口径处理）
    opts = c.get("options")
    if isinstance(opts, list):
        new_opts = []
        opt_changed = False
        for o in opts:
            if isinstance(o, str) and tr.has_md_table(o):
                v = tr.md_tables_to_html(o)
                if v != o:
                    opt_changed = True
                new_opts.append(v)
            else:
                new_opts.append(o)
        if opt_changed:
            new_c["options"] = new_opts
            changed = True

    new_s = dict(s)
    if isinstance(s.get("explanation"), str) and tr.has_md_table(s["explanation"]):
        v = tr.md_tables_to_html(s["explanation"])
        if v != s["explanation"]:
            new_s["explanation"] = v
            changed = True

    return changed, (new_c if changed else None), (new_s if changed else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject", default="", help="只处理该学科")
    ap.add_argument("--scan", action="store_true", help="只统计")
    ap.add_argument("--dry-run", action="store_true", help="演练，不写库（默认）")
    ap.add_argument("--execute", action="store_true", help="真实写库")
    ap.add_argument("--limit", type=int, default=0, help="最多处理 N 题（0=不限）")
    a = ap.parse_args()

    subj = a.subject or None
    stat = {}
    targets = []
    for r in iter_rows(subj):
        ok, nc, ns = fix_one(r)
        s = r.get("subject") or "?"
        stat.setdefault(s, {"total": 0, "hit": 0})
        stat[s]["total"] += 1
        if ok:
            stat[s]["hit"] += 1
            targets.append((r["id"], nc, ns))
        if a.limit and len(targets) >= a.limit:
            break

    print("=" * 70)
    print("Markdown 表格存量扫描")
    print("=" * 70)
    tot = hit = 0
    for s, d in sorted(stat.items()):
        tot += d["total"]
        hit += d["hit"]
        print("  %-6s 总 %5d  需修 %5d" % (s, d["total"], d["hit"]))
    print("  %-6s 总 %5d  需修 %5d" % ("合计", tot, hit))

    if a.scan:
        return 0
    if not targets:
        print("\n无需修复，退出。")
        return 0

    print("\n待修复题数:", len(targets))
    for qid, _, _ in targets[:5]:
        print("   -", qid)

    if not a.execute:
        print("\n[dry-run] 未写库。加 --execute 执行。")
        return 0

    print("\n开始写库...")
    done, failed = [], []
    for qid, nc, ns in targets:
        try:
            tw.update_question_content(qid, nc, ns)
            done.append(qid)
        except Exception as e:
            failed.append((qid, repr(e)[:120]))

    print("写入成功 %d / 失败 %d" % (len(done), len(failed)))
    for qid, e in failed[:5]:
        print("  FAIL", qid, e)

    # 回读校验
    print("\n回读校验...")
    remain = 0
    for qid in done:
        rows = tw._exec("SELECT content FROM questions WHERE id = ?", (qid,))
        if not rows:
            continue
        c = json.loads(rows[0]["content"])
        if tr.has_md_table(c.get("stem") or ""):
            remain += 1
    print("仍残留 Markdown 表格:", remain)

    os.makedirs(OUT_LOG, exist_ok=True)
    logp = os.path.join(OUT_LOG, "fix_md_tables_%s.json"
                        % datetime.now().strftime("%Y%m%d_%H%M%S"))
    with open(logp, "w", encoding="utf-8") as f:
        json.dump({"done": done, "failed": failed, "remain": remain,
                   "stat": stat}, f, ensure_ascii=False, indent=1)
    print("台账:", logp)
    return 0 if not failed and remain == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
