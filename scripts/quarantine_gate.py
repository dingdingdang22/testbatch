# -*- coding: utf-8 -*-
r"""逐题检疫（quarantine gate）：坏题剔除、好题保留、全链路留痕。

背景（2026-11-17 批次复盘）：
  数学 60 卷 0 通过、语文9 生成 43 题却 0 入库。共同根因不是「没有好题」，
  而是闸门颗粒度停在【卷 / 段】：make_jsonl 一条 G1/G7 阻断就整卷淘汰，
  scheduled_qc_guard 一条 AI FAIL 就整段 BLOCKED_QC。

本模块把颗粒度降到【题】：
  · quarantine_by_gate：静态闸门命中的行剔除（卷级 G8/G9 不参与剔除），
    复跑闸门必须 failed=0，剩余题数须 >= min_rows，否则原样回滚。
  · quarantine_by_qids：AI 抽检 FAIL 的 question_id 剔除，复跑静态闸门。
  · 所有剔除都备份原 JSONL、写台账、记录 gap_allow（隔离产生的合法断号），
    供后续 scheduled_qc_guard / 终态门禁以同一口径复检。

绝不放宽任何题目缺陷判定：被剔除的题不入库，保留的题必须独立全绿。

用法（CLI，供编排器调用）：
  python scripts/quarantine_gate.py --file <jsonl> --subject 数学 \
         --grade 九年级 --batch 20261117 --min-rows 5

退出码：0 隔离成功（或本就无缺陷） / 2 无法隔离（原文件已回滚）
修复记录 2026-12-07 R32（批次 20261207 数学8 Finalize 实证）：
  现象：qc_apply 报 quarantine_by_qids 失败「M8078 隔离后复检有 24 项阻断，全批已回滚」，
        AI FAIL 题无法剔除、Finalize 卡 BLOCKED_QC。
  根因：本模块 3 处 sub = clean_subject(subject) 把「数学8」折叠成「数学」，
        而 JSONL 行 subject 是「数学8」 → qc_gate G10 把每一行都判 subject 不符。
  修法：sub = subject（学段键透传），与 scheduled_qc_guard.run_gate 的 R31 同口径。
  影响面：只影响隔离/修复阶段的闸门复检口径，不改任何题目判定阈值。
"""
import os
import re
import sys
import json
import shutil
import argparse
import datetime

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)
import qc_gate
from core.master_sync import sync_master_jsonl

__version__ = "1.2.1"   # 2026-12-07 R32：subject 一律透传学段键（数学8/数学7），禁再 clean_subject 折叠成学科名，否则 qc_gate G10 全行误杀

OUT_ROOT = r"D:\zy\project\scheduled-outputs\question-bank\quarantine"
# 卷级/文件级闸门不能靠「剔某一行」修复；G8 断号由 gap_allow 白名单处理
NON_ROW_GATES = {"G8", "G9"}


def clean_subject(subject):
    s = str(subject)
    for base in ("语文", "化学", "物理", "数学"):
        if s.startswith(base):
            return base
    return subject


def out_dir(batch):
    d = os.path.join(OUT_ROOT, str(batch))
    os.makedirs(d, exist_ok=True)
    return d


def gaps_path(subject, batch):
    return os.path.join(out_dir(batch), "gaps_%s.json" % subject)


def load_gaps(subject, batch):
    p = gaps_path(subject, batch)
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_gaps(subject, batch, new_map):
    cur = load_gaps(subject, batch)
    for k, v in new_map.items():
        old = set(cur.get(k) or [])
        cur[k] = sorted(old | set(int(x) for x in v))
    tmp = gaps_path(subject, batch) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=1)
    os.replace(tmp, gaps_path(subject, batch))
    return cur


def ledger(batch, subject, mode, entries):
    p = os.path.join(out_dir(batch), "quarantine_ledger.jsonl")
    rec = {
        "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "batch": str(batch), "subject": subject, "mode": mode,
        "entries": entries,
    }
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return p


def _load(fp):
    with open(fp, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def _write(fp, rows):
    tmp = fp + ".qtmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, fp)


def _backup(fp, batch):
    """每次隔离生成唯一备份，回滚只回到「本次隔离前」的状态。

    2026-11-17 事故：曾用固定名 <file>.orig，生成期静态隔离已写过一次，
    AI 隔离阶段复用到旧备份 → 回滚把静态隔离成果覆盖回最原始坏版本，
    导致 5 卷里 3 卷重新出现 G7 占位答案、复检失败、整段冻结。
    """
    stem = os.path.basename(fp) + ".orig"
    dst = os.path.join(out_dir(batch), stem)
    i = 0
    while os.path.exists(dst):
        i += 1
        dst = os.path.join(out_dir(batch), "%s.%d" % (stem, i))
    shutil.copy2(fp, dst)
    return dst


def _numbers(rec):
    """被剔除题覆盖的题号（含复合题 sub_id），用于 G8 合法断号白名单。"""
    out = set()
    n = (rec.get("_provenance") or {}).get("number")
    if isinstance(n, int):
        out.add(n)
    subs = (rec.get("content") or {}).get("sub_questions")
    if isinstance(subs, list):
        for s in subs:
            if isinstance(s, dict) and isinstance(s.get("sub_id"), int):
                out.add(s["sub_id"])
    return out


def quarantine_by_gate(fp, subject, grade, batch, min_rows=5):
    """静态闸门逐行隔离。返回 {ok, mode, kept, removed, gates, reason}。"""
    # ★ 2026-12-07 R32：G10 要求「JSONL 行 subject == 传入 subject」，
    #   必须用学段键（数学8/数学7），不能折叠成学科名（数学）。
    sub = subject
    rows = _load(fp)
    rep = qc_gate.gate_file(fp, subject=sub, grade=grade)
    if rep.failed == 0:
        return {"ok": True, "mode": "gate", "kept": len(rows), "removed": 0,
                "changed": False, "reason": "静态闸门本就全绿，无需隔离"}
    # 2026-11-23 修复 G8 题干行级阻断被误判为卷级断号：
    # G8 包含行级题干缺陷（空格/标点/退化/标签）与卷级题号跳跃断号两类；
    # 仅当 detail 命中「小题编号出现跳跃中断」时才属于源卷固有断号；其他行级 G8 必须允许逐题隔离。
    gap_rows = set()
    for w, g, d in rep.fatal:
        if g == "G8" and "小题编号出现跳跃中断" in d:
            row_idx = int(w.split("#")[-1]) if "#" in w else 0
            if row_idx > 0:
                gap_rows.add(row_idx)

    bad = {}
    for ln, gs in rep.row_hits.items():
        actionable_gates = [g for g in gs if g != "G9" and not (g == "G8" and ln in gap_rows)]
        if actionable_gates:
            bad[ln] = actionable_gates

    if not bad:
        return {"ok": False, "mode": "gate", "kept": len(rows), "removed": 0,
                "reason": "仅命中卷级 G8断号/G9，无法靠逐题剔除修复",
                "gates": dict(rep.gates)}
    kept, removed = [], []
    gaps = set()
    for i, r in enumerate(rows, 1):
        if i in bad:
            removed.append({"line": i, "qid": r.get("question_id"),
                            "gates": bad[i],
                            "number": (r.get("_provenance") or {}).get("number")})
            gaps |= _numbers(r)
        else:
            kept.append(r)
    if len(kept) < min_rows:
        return {"ok": False, "mode": "gate", "kept": len(kept),
                "removed": len(removed),
                "reason": "隔离后剩余 %d 题 < 下限 %d" % (len(kept), min_rows)}
    bak = _backup(fp, batch)
    _write(fp, kept)
    prev_gaps = set(load_gaps(subject, batch).get(os.path.basename(fp), []))
    rep2 = qc_gate.gate_file(fp, subject=sub, grade=grade,
                             gap_allow=gaps | prev_gaps)
    if rep2.failed:
        shutil.copy2(bak, fp)
        return {"ok": False, "mode": "gate", "kept": len(kept),
                "removed": len(removed),
                "reason": "隔离后复检仍有 %d 项阻断，已回滚" % rep2.failed,
                "gates": dict(rep2.gates)}
    save_gaps(subject, batch, {os.path.basename(fp): sorted(gaps)})
    sync_master_jsonl(os.path.dirname(fp))
    info = {"ok": True, "mode": "gate", "kept": len(kept), "removed": len(removed),
            "changed": True, "file": os.path.basename(fp), "gaps": sorted(gaps),
            "removed_detail": removed, "gates_before": dict(rep.gates),
            "reason": "逐题隔离成功，剩余题静态闸门全绿"}
    ledger(batch, subject, "static_gate", [info])
    return info


def _has_cross_question_bleed(rows):
    """检测解析正文里串入了**另一道题**的题号+解析标签（ANSWER_MISALIGNED 确定性判据）。

    2026-11-24 批次实证（Q_MATH9_F3FEBAA097 / Q_MATH9_462D96D89F，同为 M324#14）：
    `solution.explanation` 里出现了「… 9．【解析】 画草图…」「 【解析】 二次函数
    y＝(x－1)²＋2…」等属于其它题的内容，静态闸门全绿，AI 又判 PASS 且走了安全写回，
    于是错解析被写库。本题号锚点正则只看「段落中间（非开头）」的 `N．【解析】`，
    开头位置是正常的本题解析标签，不误伤。

    返回命中的 qid 列表（空表示无串扰）。
    """
    bad = []
    pat = re.compile(r"[。．.；;，,]\s*\d{1,2}\s*[．.、]\s*【\s*(?:解析|分析|解答|详解)\s*】")
    pat2 = re.compile(r"【\s*解析\s*】\s*[^\n]{0,200}【\s*解析\s*】")
    for r in rows:
        sol = r.get("solution") or {}
        expl = str(sol.get("explanation") or "")
        if not expl:
            continue
        # 同段落里出现第二个【解析】标签 → 两题解析被拼在一起
        if pat.search(expl) or pat2.search(expl):
            bad.append(str(r.get("question_id") or ""))
    return bad


def apply_ai_fixes(fps, fixed_map, subject, grade, batch):
    """把通过契约与闸门单题复检的 AI 修复记录安全落盘（先备份，文件级闸门恶化则单卷回滚）。"""
    if not fixed_map:
        return {"ok": True, "applied_qids": [], "rejected_files": []}
    # ★ 2026-12-07 R32：G10 要求「JSONL 行 subject == 传入 subject」，
    #   必须用学段键（数学8/数学7），不能折叠成学科名（数学）。
    sub = subject
    prev_gaps = load_gaps(subject, batch)
    applied_qids, rejected_files = [], []
    entries = []
    for fp in [p for p in fps if os.path.isfile(p)]:
        rows = _load(fp)
        changed_qids = []
        new_rows = []
        for r in rows:
            qid = str(r.get("question_id") or "")
            if qid in fixed_map:
                new_rows.append(fixed_map[qid])
                changed_qids.append(qid)
            else:
                new_rows.append(r)
        if not changed_qids:
            continue
        gaps = set(prev_gaps.get(os.path.basename(fp), []))
        before_rep = qc_gate.gate_file(fp, subject=sub, grade=grade, gap_allow=gaps)
        # ★ 2026-11-24 新增（批次 20261124 实证 Q_MATH9_F3FEBAA097 / 462D96D89F）：
        #   `after_rep.failed <= before_rep.failed` 只能挡住「静态闸门恶化」，
        #   挡不住**语义错位**——AI 把解析写成别的题的内容（隧道卡车题/三角形面积题）
        #   时静态闸门全绿，于是这条错解析被「安全写回」进库，构成
        #   ANSWER_MISALIGNED 却无人拦截。
        #   这里补一道确定性判据：解析正文里出现「另一道题」的题号锚点
        #   （`9．【解析】` 这类嵌在段中的新题号 + 解析标签）即判定为跨题串扰。
        _misaligned = _has_cross_question_bleed(new_rows)
        bak = _backup(fp, batch)
        _write(fp, new_rows)
        after_rep = qc_gate.gate_file(fp, subject=sub, grade=grade, gap_allow=gaps)
        if after_rep.failed > before_rep.failed or _misaligned:
            shutil.copy2(bak, fp)
            rejected_files.append({
                "file": os.path.basename(fp),
                "before_failed": before_rep.failed,
                "after_failed": after_rep.failed,
                "misaligned_qids": _misaligned,
            })
        else:
            applied_qids.extend(changed_qids)
            entries.append({
                "file": os.path.basename(fp),
                "fixed": len(changed_qids),
                "qids": changed_qids,
            })
    if entries:
        ledger(batch, subject, "ai_fix", entries)
        dirs = {os.path.dirname(p) for p in fps if p}
        for d in sorted(dirs):
            sync_master_jsonl(d)
    return {"ok": True, "applied_qids": applied_qids, "rejected_files": rejected_files, "entries": entries}


def quarantine_by_qids(fps, qids, subject, grade, batch, min_rows=0):
    """AI 质检 FAIL 题隔离（可跨多卷）；允许单卷全题淘汰退场，但整批至少保留 1 题。"""
    # ★ 2026-12-07 R32：G10 要求「JSONL 行 subject == 传入 subject」，
    #   必须用学段键（数学8/数学7），不能折叠成学科名（数学）。
    sub = subject
    qids = set(str(x) for x in qids)
    existing_fps = [p for p in fps if os.path.isfile(p)]
    plans, gaps_map = [], {}
    kept_counts = {}
    for fp in existing_fps:
        rows = _load(fp)
        removed = [r for r in rows if str(r.get("question_id")) in qids]
        if not removed:
            kept_counts[fp] = len(rows)
            continue
        kept = [r for r in rows if str(r.get("question_id")) not in qids]
        if len(kept) < min_rows:
            return {"ok": False, "mode": "qids", "reason":
                    "%s 隔离后仅剩 %d 题 < 下限 %d" % (os.path.basename(fp), len(kept), min_rows)}
        kept_counts[fp] = len(kept)
        gaps = set()
        for r in removed:
            gaps |= _numbers(r)
        plans.append({"fp": fp, "rows": rows, "kept": kept,
                      "gaps": gaps, "removed": removed, "retired": (len(kept) == 0)})
        if kept:
            gaps_map[os.path.basename(fp)] = sorted(gaps)
    if not plans:
        return {"ok": False, "mode": "qids", "reason": "FAIL 题均未在 JSONL 中定位到，拒绝伪造通过"}
    if sum(kept_counts.values()) < 1:
        return {"ok": False, "mode": "qids", "reason": "全批隔离后无剩余合格题目（0 题），拒绝伪造通过"}

    baks = {}
    retired_fps = set()
    for p in plans:
        baks[p["fp"]] = _backup(p["fp"], batch)
        if p["retired"]:
            retired_fps.add(p["fp"])
            os.remove(p["fp"])
        else:
            _write(p["fp"], p["kept"])
    # 全批复检（含未改动的文件，跳过全卷退场文件）：本次隔离断号 + 生成期静态隔离已登记断号
    prev_gaps = load_gaps(subject, batch)
    for fp in existing_fps:
        if fp in retired_fps or not os.path.isfile(fp):
            continue
        gaps = (set(gaps_map.get(os.path.basename(fp), []))
                | set(prev_gaps.get(os.path.basename(fp), [])))
        rep = qc_gate.gate_file(fp, subject=sub, grade=grade, gap_allow=gaps)
        if rep.failed:
            for p in plans:
                shutil.copy2(baks[p["fp"]], p["fp"])
            return {"ok": False, "mode": "qids",
                    "reason": "%s 隔离后复检有 %d 项阻断，全批已回滚"
                              % (os.path.basename(fp), rep.failed)}
    if gaps_map:
        save_gaps(subject, batch, gaps_map)
    for d in sorted({os.path.dirname(p["fp"]) for p in plans}):
        sync_master_jsonl(d)
    entries = [{"file": os.path.basename(p["fp"]), "kept": len(p["kept"]),
                "removed": len(p["removed"]), "retired": p["retired"],
                "qids": [r.get("question_id") for r in p["removed"]],
                "gaps": sorted(p["gaps"])} for p in plans]
    retired_files = [os.path.basename(p["fp"]) for p in plans if p["retired"]]
    info = {"ok": True, "mode": "qids", "files": len(plans),
            "removed": sum(len(p["removed"]) for p in plans),
            "kept_total": sum(len(p["kept"]) for p in plans),
            "retired_files": retired_files,
            "entries": entries, "reason": "AI FAIL 题已剔除，剩余题静态闸门全绿"}
    ledger(batch, subject, "ai_fail", [info])
    return info


def main():
    ap = argparse.ArgumentParser(description="逐题检疫：坏题剔除、好题保留")
    ap.add_argument("--file", required=True, help="待隔离的 JSONL 绝对路径")
    ap.add_argument("--subject", required=True)
    ap.add_argument("--grade", default="九年级")
    ap.add_argument("--batch", default=datetime.datetime.now().strftime("%Y%m%d"))
    ap.add_argument("--min-rows", type=int, default=5)
    a = ap.parse_args()
    if not os.path.isfile(a.file):
        print("QUARANTINE_FAIL 文件不存在: %s" % a.file)
        return 2
    r = quarantine_by_gate(a.file, a.subject, a.grade, a.batch, a.min_rows)
    if r.get("ok"):
        print("QUARANTINE_OK kept=%s removed=%s changed=%s reason=%s" %
              (r.get("kept"), r.get("removed"), r.get("changed"), r.get("reason")))
        return 0
    print("QUARANTINE_FAIL reason=%s" % r.get("reason"))
    return 2


if __name__ == "__main__":
    sys.exit(main())
