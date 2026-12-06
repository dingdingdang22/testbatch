# -*- coding: utf-8 -*-
"""全量汇总 JSONL（*_全量汇总.jsonl）单一真源同步器。

问题根因（2026-11-25 化学/数学批次实证）：
  make_jsonl.py 在执行 qc_gate 与 quarantine_gate **之前** 就生成了
  `*_全量汇总.jsonl`。随后 quarantine_gate.py 原地剔除静态闸门阻断题、
  AI 安全写回修复题目、AI 隔离淘汰 FAIL 题或整卷退场删除单卷时，
  `*_全量汇总.jsonl` 从不更新，导致汇总文件长期残留已淘汰坏题
  （化学多出 10 题、数学多出 19 题）且与 AI 安全修复后的内容不一致
  （化学 35 题内容陈旧、数学 23 题内容陈旧）。

解决原则：
  所有会增删改单卷 `*_*.jsonl` 的入口（make_jsonl / quarantine_gate /
  orchestrator clean_paper）在变更落盘后统一调用 `sync_master_jsonl(qb_dir)`，
  从当前留存的合法单卷原子重建已存在的 `*_全量汇总.jsonl`。
  若某工作区原本没有 `*_全量汇总.jsonl`（如物理、语文7/8），不凭空新建。
"""
import argparse
import json
import os
import re
import sys

__version__ = "1.0.0"

# 仅排除非单卷文件（全量汇总/历史合集/远端镜像/备份）
_NON_SINGLE_RE = re.compile(r"(全量汇总|全集|remote_sync|\.orig|\.bak|\.tmp)", re.I)


def find_single_files(qb_dir, prefix):
    """返回目录下属于该 prefix 的所有单卷 jsonl 文件名列表（已排序）。"""
    pat = re.compile(rf"^{re.escape(prefix)}_[A-Za-z]+\d+\.jsonl$")
    out = []
    for fn in sorted(os.listdir(qb_dir)):
        if _NON_SINGLE_RE.search(fn):
            continue
        if pat.match(fn):
            out.append(fn)
    return out


def sync_master_jsonl(qb_dir, create_if_missing_prefix=None):
    """若 qb_dir 中存在 `*_全量汇总.jsonl`，从当前单卷原子重建它。

    参数:
      qb_dir: `.../papers/question_bank` 目录路径
      create_if_missing_prefix: 可选；仅当需要首次创建指定前缀的汇总文件时传入
    返回:
      {master_filename: {"singles": int, "rows": int}}
    """
    if not qb_dir or not os.path.isdir(qb_dir):
        return {}

    masters = sorted(
        fn for fn in os.listdir(qb_dir)
        if fn.endswith("_全量汇总.jsonl")
    )
    if not masters and create_if_missing_prefix:
        masters = [f"{create_if_missing_prefix}_全量汇总.jsonl"]

    summary = {}
    for mf in masters:
        prefix = mf[:-len("_全量汇总.jsonl")]
        singles = find_single_files(qb_dir, prefix)
        rows = []
        for fn in singles:
            fp = os.path.join(qb_dir, fn)
            with open(fp, "r", encoding="utf-8") as f:
                for line in f:
                    s = line.strip()
                    if not s:
                        continue
                    rows.append(json.loads(s))

        merged = os.path.join(qb_dir, mf)
        tmp = merged + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(tmp, merged)
        summary[mf] = {"singles": len(singles), "rows": len(rows)}
    return summary


def audit_master_jsonl(qb_dir):
    """只读审计 qb_dir 中 `*_全量汇总.jsonl` 与单卷的一致性。"""
    if not qb_dir or not os.path.isdir(qb_dir):
        return {}
    masters = sorted(
        fn for fn in os.listdir(qb_dir)
        if fn.endswith("_全量汇总.jsonl")
    )
    report = {}
    for mf in masters:
        prefix = mf[:-len("_全量汇总.jsonl")]
        singles = find_single_files(qb_dir, prefix)
        s_map = {}
        for fn in singles:
            with open(os.path.join(qb_dir, fn), "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        r = json.loads(line)
                        s_map[r["question_id"]] = r

        m_rows = []
        with open(os.path.join(qb_dir, mf), "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    m_rows.append(json.loads(line))
        m_map = {r["question_id"]: r for r in m_rows}

        extra = sorted(set(m_map) - set(s_map))
        missing = sorted(set(s_map) - set(m_map))
        common = set(m_map) & set(s_map)
        content_diff = sum(1 for q in common if m_map[q] != s_map[q])
        dup = len(m_rows) - len(m_map)
        report[mf] = {
            "master_rows": len(m_rows),
            "single_files": len(singles),
            "single_rows": len(s_map),
            "dup": dup,
            "extra_in_master": len(extra),
            "missing_in_master": len(missing),
            "content_diff": content_diff,
            "extra_sample": extra[:5],
            "ok": (dup == 0 and len(extra) == 0 and len(missing) == 0 and content_diff == 0),
        }
    return report


def main():
    ap = argparse.ArgumentParser(description="全量汇总 JSONL 一致性检查与重建")
    ap.add_argument("--scan", action="store_true", help="只读检查全部工作区")
    ap.add_argument("--execute", action="store_true", help="重建全部已存在的 *_全量汇总.jsonl")
    args = ap.parse_args()

    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    workspaces = [
        "work_chem9_scan", "work_math9_scan", "work_phys9_scan",
        "work_chn9_scan", "work_chn8_scan", "work_chn7_scan",
    ]
    all_ok = True
    for ws in workspaces:
        qb = os.path.join(base, ws, "papers", "question_bank")
        if args.execute:
            res = sync_master_jsonl(qb)
            if res:
                print(f"[SYNC] {ws}: {res}")
        rep = audit_master_jsonl(qb)
        for mf, info in rep.items():
            mark = "OK" if info["ok"] else "DRIFT"
            if not info["ok"]:
                all_ok = False
            print(f"[{mark}] {ws}/{mf}: master={info['master_rows']} singles={info['single_files']}({info['single_rows']}) "
                  f"dup={info['dup']} extra={info['extra_in_master']} missing={info['missing_in_master']} diff={info['content_diff']}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
