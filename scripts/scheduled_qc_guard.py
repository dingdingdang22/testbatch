# -*- coding: utf-8 -*-
r"""定时任务质检编排器：全量落库闸门 + 100% AI 全量逐题质检 + 自愈/淘汰闭环。

背景（2026-11-18 升级）：
  · 所有定时出题段默认执行 100% (sample_rate=1.0) 真实 AI 逐题质检；
  · AI 按 K12 质检协议返回 is_pass / review_flags / fixed_data / root_cause：
    - 可由安全补丁无副作用修复的（契约校验 + 闸门复检双绿），先备份再安全落盘修复；
    - 存在高风险问题（TRUNCATED_TEXT/FORMULA_CORRUPTED/IMAGE_MISMATCH/MISSING_TABLE_OR_DIAGRAM/
      ANSWER_MISALIGNED/MATERIAL_STRUCTURE_ERROR/SUSPECT_ANSWER 等）且脚本无法无副作用自动修正的，
      经 `quarantine_gate.quarantine_by_qids` 淘汰剔除（单卷全淘汰则退场），绝不带病入库；
    - 每次 FAIL 同步沉淀 root_cause 与负样本闭环报告，驱动上游脚本修复与技能升级。

用法：
  python scripts/scheduled_qc_guard.py --subject 物理
  python scripts/scheduled_qc_guard.py --subject ALL
  python scripts/scheduled_qc_guard.py --subject 数学 --papers M164,M165 --dry-run

退出码：0 通过 / 2 闸门阻断 / 3 AI 质检发现硬伤（未能隔离需人工复核）/ 4 无题目 / 5 网关降级
"""
import os
import re
import sys
import json
import glob
import time
import shutil
import argparse
import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, _HERE)
os.chdir(ROOT)
import qc_gate
import ai_random_qc_engine as aqe
import quarantine_gate as qg
from core.subject_norm import canonical_subject

OUT = os.path.join(ROOT, "_tmp_qc_guard")
SESSION_QC_OUT = os.path.join(
    os.environ.get("QUESTION_BANK_PREVIEW_ROOT", r"D:\zy\project\scheduled-outputs\question-bank"),
    "qc_session",
)
SUBJECTS = {
    "物理":    ("work_phys9_scan",   "物理9年级_", "初中物理", "九年级"),
    "物理8":   ("work_phys8_scan",   "物理8年级_", "初中物理", "八年级"),
    "物理高一": ("work_phys_g1_scan", "物理高一_",  "高中物理", "高一"),
    "物理高二": ("work_phys_g2_scan", "物理高二_",  "高中物理", "高二"),
    "物理高三": ("work_phys_g3_scan", "物理高三_",  "高中物理", "高三"),
    "化学":    ("work_chem9_scan",   "化学9年级_", "初中化学", "九年级"),
    "化学高一": ("work_chem_g1_scan", "化学高一_",  "高中化学", "高一"),
    "化学高二": ("work_chem_g2_scan", "化学高二_",  "高中化学", "高二"),
    "化学高三": ("work_chem_g3_scan", "化学高三_",  "高中化学", "高三"),
    "数学":    ("work_math9_scan",   "数学9年级_", "初中数学", "九年级"),
    "数学8":   ("work_math8_scan",   "数学8年级_", "初中数学", "八年级"),
    "数学7":   ("work_math7_scan",   "数学7年级_", "初中数学", "七年级"),
    "数学高一": ("work_math_g1_scan", "数学高一_",  "高中数学", "高一"),
    "数学高二": ("work_math_g2_scan", "数学高二_",  "高中数学", "高二"),
    "数学高三": ("work_math_g3_scan", "数学高三_",  "高中数学", "高三"),
    "语文9":   ("work_chn9_scan",    "语文9年级_", "初中语文", "九年级"),
    "语文8":   ("work_chn8_scan",    "语文8年级_", "初中语文", "八年级"),
    "语文7":   ("work_chn7_scan",    "语文7年级_", "初中语文", "七年级"),
    "语文高一": ("work_chn_g1_scan",  "语文高一_",  "高中语文", "高一"),
    "语文高二": ("work_chn_g2_scan",  "语文高二_",  "高中语文", "高二"),
    "语文高三": ("work_chn_g3_scan",  "语文高三_",  "高中语文", "高三"),
}


def find_papers(subject, papers_arg, limit=5):
    work, prefix, _, _ = SUBJECTS[subject]
    qdir = os.path.join(ROOT, work, "papers", "question_bank")
    if papers_arg:
        fps = [os.path.join(qdir, "%s%s.jsonl" % (prefix, p.strip())) for p in papers_arg.split(",")]
    else:
        cand = [f for f in glob.glob(os.path.join(qdir, prefix + "*.jsonl"))
                if not re.search(r"全量|汇总|全集|月考|期中", os.path.basename(f))]
        fps = sorted(cand, key=os.path.getmtime, reverse=True)[:limit]
    fps = [f for f in fps if os.path.isfile(f)]
    return sorted(fps)


def run_gate(subject, fps, grade="九年级", batch=""):
    detail, failed, rows = [], 0, 0
    # ★ 2026-12-07 R34：JSONL 的 subject 永远是标准基础学科名（如「数学」），
    #   G10 校验必须传入折叠后的标准学科名；而 gaps 台账与 _tmp_qc_guard 目录仍按学段键隔离。
    clean_sub = canonical_subject(subject)
    gaps_map = qg.load_gaps(subject, batch) if batch else {}
    for fp in fps:
        gap_allow = set(gaps_map.get(os.path.basename(fp), []))
        rep = qc_gate.gate_file(fp, subject=clean_sub, grade=grade,
                                gap_allow=gap_allow)
        rows += rep.total_rows
        failed += rep.failed
        detail.append({"paper": os.path.basename(fp), "rows": rep.total_rows,
                       "failed": rep.failed, "warned": rep.warned,
                       "blocking_hits": {g: n for g, n in rep.gates.items()
                                        if g in rep.BLOCKING and n},
                       "samples": {g: v[:3] for g, v in rep.samples.items()
                                   if g in rep.BLOCKING and v}})
    return {"papers": len(fps), "rows": rows, "failed": failed, "detail": detail}


DEGRADED_MARK = "AI 网络审计不可用降级为静态评审"


def _collect_audit_summary(subject, questions, sampled, audited, sample_rate, seed,
                          dry_run, provider="", model="", reviewer=""):
    """将逐题 TeacherAuditResult 列表汇总为标准 ai_qc 字典并执行负样本闭环。"""
    loop = aqe.AnomalyClosedLoopEngine(read_only=dry_run)
    results, actions = [], []
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    flag_counts = {}
    root_causes = []
    safe_fixes = {}
    for i, ((orig_idx, q), r) in enumerate(zip(sampled, audited), 1):
        counts[r.verdict] = counts.get(r.verdict, 0) + 1
        flags = list(getattr(r, "review_flags", []) or [])
        for fl in flags:
            flag_counts[fl] = flag_counts.get(fl, 0) + 1
        rc = str(getattr(r, "root_cause", "") or "").strip()
        if rc:
            root_causes.append({"qid": r.question_id, "verdict": r.verdict,
                                "flags": flags, "root_cause": rc})
        is_degraded = DEGRADED_MARK in str(r.teacher_comment or "")
        safe_rec = getattr(r, "_safe_fixed_record", None)
        fixed_flag = bool(getattr(r, "fixed_applied", False) and safe_rec is not None)
        if not dry_run and not is_degraded and r.verdict != "FAIL" and safe_rec is not None:
            safe_fixes[str(r.question_id)] = safe_rec
        print("    AI 质检 %d/%d  %s → %s (%.1f)%s"
              % (i, len(sampled), r.question_id[-10:], r.verdict, r.overall_score,
                 " [fixed]" if fixed_flag else (" [" + ",".join(flags) + "]" if flags else "")),
              flush=True)
        if r.verdict == "FAIL":
            if is_degraded:
                results.append({"qid": r.question_id, "verdict": r.verdict,
                                "is_pass": bool(getattr(r, "is_pass", False)),
                                "review_flags": flags, "root_cause": rc,
                                "fixed_applied": False,
                                "overall_score": r.overall_score,
                                "defects": [d.to_dict() for d in r.defects],
                                "comment": r.teacher_comment})
                continue
            log = loop.handle_audit_anomaly(failed_q=q, audit_res=r, read_only=dry_run)
            verb = "仿真提炼（未写生产库）" if dry_run else "已注入"
            actions.append("题目 %s 查出硬伤(%s)，%s %d 条负样本规则并启动全库排查（台账 %s）"
                           % (r.question_id, ",".join(flags) or "FAIL", verb,
                              len(log.get("evolved_rules", [])),
                              log.get("closed_loop_report_path", "-")))
        results.append({"qid": r.question_id, "verdict": r.verdict,
                        "is_pass": bool(getattr(r, "is_pass", r.verdict != "FAIL")),
                        "review_flags": flags, "root_cause": rc,
                        "fixed_applied": fixed_flag,
                        "overall_score": r.overall_score,
                        "defects": [d.to_dict() for d in r.defects],
                        "comment": r.teacher_comment})
    degraded = sum(1 for r in results
                   if DEGRADED_MARK in str(r.get("comment") or ""))
    mode = "dry-run" if dry_run else "live"
    if not dry_run and results and degraded * 2 >= len(results):
        mode = "degraded"
    return {
        "mode": mode,
        "degraded_count": degraded,
        "engine": ("ai_random_qc_engine.TeacherPerspectiveAuditor (agent_session)"
                   if provider == "agent_session" else "ai_random_qc_engine.TeacherPerspectiveAuditor"),
        "provider": provider or "remote",
        "model": model or "",
        "reviewer": reviewer or ("automation-agent" if provider == "agent_session" else ""),
        "sample_rate": sample_rate, "seed": seed,
        "sampled_count": len(sampled),
        "coverage": round(len(sampled) / len(questions), 4) if questions else 0.0,
        "pass_count": counts.get("PASS", 0), "warn_count": counts.get("WARN", 0),
        "fail_count": counts.get("FAIL", 0), "has_anomaly": bool(actions),
        "flag_counts": flag_counts,
        "root_causes": root_causes,
        "fixed_applied_count": 0,
        "fixed_qids": [],
        "closed_loop_actions": actions,
        "results": results,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "_safe_fixes": safe_fixes,
    }


def run_ai(subject, fps, sample_rate, seed, dry_run, questions):
    """逐题可观测的 100% AI 质检（兼容按比例抽样参数）；与引擎同一套 sampler/auditor/closed_loop。"""
    _, _, ai_subject, grade = SUBJECTS[subject]
    from concurrent.futures import ThreadPoolExecutor
    sampler = aqe.RandomQCSampler()
    auditor = aqe.TeacherPerspectiveAuditor(timeout=60)
    sampled = sampler.sample_questions(questions, sample_rate=sample_rate, seed=seed)
    with ThreadPoolExecutor(max_workers=8) as pool:
        audited = list(pool.map(
            lambda item: auditor.evaluate_question(item[1], subject=ai_subject, dry_run=dry_run),
            sampled))
    return _collect_audit_summary(
        subject, questions, sampled, audited, sample_rate, seed, dry_run,
        provider=getattr(auditor, "provider", "remote"),
        model=getattr(auditor, "model", ""),
    )


def _extract_pid(filename, prefix):
    base = os.path.basename(filename)
    if base.startswith(prefix):
        base = base[len(prefix):]
    if base.endswith(".jsonl"):
        base = base[:-6]
    return base


def _finalize_subject_report(subject, fps, questions, gate, ai, args):
    """应用安全修复、逐题淘汰 FAIL 题、重跑闸门并写入 _tmp_qc_guard/<subject>/latest.json。"""
    _, prefix, _, grade = SUBJECTS[subject]
    safe_fixes = ai.pop("_safe_fixes", {})
    original_total = len(questions)

    applied_fixes = None
    if safe_fixes and not args.dry_run and ai.get("mode") != "degraded":
        fx = qg.apply_ai_fixes(fps, safe_fixes, subject, grade, args.batch)
        applied_fixes = fx
        ai["fixed_applied_count"] = len(fx.get("applied_qids") or [])
        ai["fixed_qids"] = fx.get("applied_qids") or []
        applied_set = set(ai["fixed_qids"])
        ai["results"] = [
            dict(r, fixed_applied=(r["qid"] in applied_set))
            for r in ai["results"]
        ]
        if applied_set:
            gate = run_gate(subject, fps, grade=grade, batch=args.batch)

    quarantine = None
    retired_papers = []
    real_fails = [r["qid"] for r in ai["results"]
                  if r.get("verdict") == "FAIL"
                  and DEGRADED_MARK not in str(r.get("comment") or "")]
    if (real_fails and not args.dry_run and not args.no_quarantine_fail
            and ai.get("mode") != "degraded"):
        qr = qg.quarantine_by_qids(fps, real_fails, subject, grade,
                                   args.batch, min_rows=0)
        if qr.get("ok"):
            quarantine = qr
            removed_ids = {x for e in qr["entries"] for x in e["qids"]}
            retired_files = set(qr.get("retired_files") or [])
            retired_papers = [_extract_pid(fn, prefix) for fn in sorted(retired_files)]
            ai["original_fail_count"] = ai["fail_count"]
            ai["quarantined_fail_count"] = len(removed_ids)
            ai["fail_count"] = 0
            ai["results"] = [dict(r, quarantined=(r["qid"] in removed_ids))
                             for r in ai["results"]]
            fps = [fp for fp in fps if os.path.isfile(fp)]
            questions = []
            for fp in fps:
                for line in open(fp, encoding="utf-8"):
                    if line.strip():
                        questions.append(json.loads(line))
            gate = run_gate(subject, fps, grade=grade, batch=args.batch)
        else:
            quarantine = {
                "ok": False, "mode": "qids", "reason": qr.get("reason"),
                "requested_fails": len(real_fails),
                "removed": 0, "rolled_back": True,
            }
            ai["quarantine_failed"] = True
            ai["quarantine_failed_reason"] = qr.get("reason")
            ai["unquarantined_fails"] = len(real_fails)
            print("    [quarantine] 隔离失败，按原口径冻结：%s" % qr.get("reason"))
            print("    [quarantine] !! %d 道 FAIL 题仍留在工作区，本段强制判 FAIL"
                  % len(real_fails))

    rep = {
        "subject": subject,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mode": ai["mode"],
        "papers": [os.path.basename(f) for f in fps],
        "retired_papers": retired_papers,
        "total_questions": len(questions),
        "original_total_questions": original_total,
        "applied_fixes": applied_fixes,
        "quarantine": quarantine,
        "gate": gate,
        "ai_qc": ai,
        "closed_loop": ai["closed_loop_actions"],
        "verdict": "PASS" if (gate["failed"] == 0 and ai["fail_count"] == 0
                               and ai.get("degraded_count", 0) == 0
                               and not ai.get("quarantine_failed")
                               and len(questions) > 0) else "FAIL",
    }
    d = os.path.join(OUT, subject)
    os.makedirs(d, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    with open(os.path.join(d, "%s.json" % ts), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    with open(os.path.join(d, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    return rep, None, (2 if gate["failed"] else
                       (3 if (ai["fail_count"] or ai.get("quarantine_failed")) else
                        (5 if ai.get("degraded_count", 0) else 0)))


def _session_dir(batch, subject):
    d = os.path.join(SESSION_QC_OUT, "%s_%s" % (batch, subject))
    os.makedirs(d, exist_ok=True)
    return d


def export_agent_session(subject, args):
    """导出 100% 质检样本包至外置目录，由当前 Automation 会话 Agent 在对话内逐题评审。"""
    fps = find_papers(subject, args.papers)
    if not fps:
        return None, {"subject": subject, "error": "未找到本批 JSONL"}, 4
    _, _, ai_subject, grade = SUBJECTS[subject]
    questions = []
    for fp in fps:
        for line in open(fp, encoding="utf-8"):
            if line.strip():
                questions.append(json.loads(line))
    gate = run_gate(subject, fps, grade=grade, batch=args.batch)
    if gate["failed"] > 0:
        return None, {"subject": subject, "error": "静态闸门存在 %d 项阻断" % gate["failed"]}, 2

    sampler = aqe.RandomQCSampler()
    sampled = sampler.sample_questions(questions, sample_rate=args.sample_rate, seed=args.seed)
    auditor = aqe.TeacherPerspectiveAuditor(timeout=60)
    active_neg_rules = aqe._load_active_negative_rules(subject=ai_subject, limit=12)
    items = []
    for orig_idx, q in sampled:
        static_defects = auditor._run_static_heuristics(q)
        _, ph_map, extracted, raw_context = auditor._build_review_payload(q, subject=ai_subject)
        img_legend = {
            ph: ("行内公式贴片" if info.get("is_inline_formula") else "插图/配图")
            for ph, info in ph_map.items()
        }
        items.append({
            "orig_index": orig_idx,
            "question_id": str(q.get("question_id") or q.get("id")),
            "paper": (q.get("_provenance") or {}).get("paper"),
            "number": (q.get("_provenance") or {}).get("number"),
            "q_type": q.get("q_type"),
            "static_defects": [d.to_dict() for d in static_defects],
            "img_legend": img_legend,
            "extracted": extracted,
            "raw_context": raw_context,
        })

    sdir = _session_dir(args.batch, subject)
    for old_name in os.listdir(sdir):
        if old_name.startswith("chunk_") and old_name.endswith(".json"):
            try:
                os.remove(os.path.join(sdir, old_name))
            except OSError:
                pass
    verdicts_fp = os.path.abspath(args.verdicts) if args.verdicts else os.path.join(sdir, "verdicts.json")
    if not args.verdicts and os.path.isfile(verdicts_fp):
        try:
            os.remove(verdicts_fp)
        except OSError:
            pass

    chunk_size = 15
    chunk_files = []
    for idx in range(0, len(items), chunk_size):
        cno = idx // chunk_size + 1
        cfp = os.path.join(sdir, "chunk_%02d.json" % cno)
        with open(cfp, "w", encoding="utf-8") as f:
            json.dump({
                "subject": subject,
                "ai_subject": ai_subject,
                "chunk_index": cno,
                "active_negative_rules": active_neg_rules,
                "items": items[idx:idx + chunk_size],
            }, f, ensure_ascii=False, indent=1)
        chunk_files.append(cfp)

    pending_fp = os.path.join(sdir, "pending.json")
    pack = {
        "batch": args.batch,
        "subject": subject,
        "ai_subject": ai_subject,
        "grade": grade,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "sample_rate": args.sample_rate,
        "seed": args.seed,
        "papers": [os.path.basename(f) for f in fps],
        "paper_paths": fps,
        "total_questions": len(questions),
        "sampled_count": len(items),
        "gate": gate,
        "session_model": aqe.resolve_automation_task_model(),
        "chunks": chunk_files,
        "verdicts_file": verdicts_fp,
        "output_schema": {
            "<question_id>": {
                "is_pass": True,
                "readability_score": 95.0,
                "logic_score": 95.0,
                "overall_score": 95.0,
                "teacher_comment": "一句话总评",
                "root_cause": "OK 或根因编码",
                "review_flags": [],
                "fixed_data": None,
            }
        },
    }
    with open(pending_fp, "w", encoding="utf-8") as f:
        json.dump(pack, f, ensure_ascii=False, indent=1)
    print("QC_PENDING_FILE=%s" % pending_fp)
    print("QC_VERDICTS_FILE=%s" % verdicts_fp)
    print("QC_CHUNKS=%d (%d 题待当前会话 Agent 评审)" % (len(chunk_files), len(items)))
    return pack, None, 10


def apply_agent_session(subject, args):
    """读取当前会话 Agent 写入的 verdicts.json，完成安全校验、修复落盘、逐题淘汰与门禁报告生成。"""
    sdir = _session_dir(args.batch, subject)
    pending_fp = os.path.join(sdir, "pending.json")
    if not os.path.isfile(pending_fp):
        return None, {"subject": subject, "error": "缺少待评审样本包: %s" % pending_fp}, 4
    pack = json.load(open(pending_fp, encoding="utf-8"))
    verdicts_fp = os.path.abspath(args.verdicts) if args.verdicts else pack.get("verdicts_file") or os.path.join(sdir, "verdicts.json")
    if not os.path.isfile(verdicts_fp):
        return None, {"subject": subject, "error": "缺少会话评审结果: %s" % verdicts_fp}, 4
    verdicts = json.load(open(verdicts_fp, encoding="utf-8"))

    fps = [fp for fp in (pack.get("paper_paths") or find_papers(subject, args.papers)) if os.path.isfile(fp)]
    if not fps:
        return None, {"subject": subject, "error": "未找到本批 JSONL"}, 4
    _, _, ai_subject, grade = SUBJECTS[subject]
    questions = []
    for fp in fps:
        for line in open(fp, encoding="utf-8"):
            if line.strip():
                questions.append(json.loads(line))
    gate = run_gate(subject, fps, grade=grade, batch=args.batch)

    sampler = aqe.RandomQCSampler()
    sampled = sampler.sample_questions(
        questions,
        sample_rate=float(pack.get("sample_rate") or args.sample_rate),
        seed=int(pack.get("seed") or args.seed),
    )
    missing = []
    for _, q in sampled:
        qid = str(q.get("question_id") or q.get("id"))
        if qid not in verdicts:
            missing.append(qid)
    if missing:
        return None, {
            "subject": subject,
            "error": "会话评审未覆盖 %d 题（示例: %s）" % (len(missing), ", ".join(missing[:6])),
        }, 4

    auditor = aqe.TeacherPerspectiveAuditor(timeout=60)
    audited = [
        auditor.evaluate_question_from_verdict(
            q, verdicts[str(q.get("question_id") or q.get("id"))], subject=ai_subject
        )
        for _, q in sampled
    ]
    session_model = aqe.resolve_automation_task_model()
    ai = _collect_audit_summary(
        subject, questions, sampled, audited,
        float(pack.get("sample_rate") or args.sample_rate),
        int(pack.get("seed") or args.seed),
        args.dry_run,
        provider="agent_session",
        model=session_model,
        reviewer="automation-agent",
    )
    return _finalize_subject_report(subject, fps, questions, gate, ai, args)


def run_subject(subject, args):
    fps = find_papers(subject, args.papers)
    if not fps:
        return None, {"subject": subject, "error": "未找到本批 JSONL"}, 4
    _, _, _, grade = SUBJECTS[subject]
    questions = []
    for fp in fps:
        for line in open(fp, encoding="utf-8"):
            if line.strip():
                questions.append(json.loads(line))
    gate = run_gate(subject, fps, grade=grade, batch=args.batch)
    ai = run_ai(subject, fps, args.sample_rate, args.seed, args.dry_run, questions)
    return _finalize_subject_report(subject, fps, questions, gate, ai, args)


def aggregate_chinese_reports(chi_subs):
    """将 语文9/语文8/语文7 各自 latest.json 合并为 _tmp_qc_guard/语文/latest.json，供终态门禁统一硬卡。"""
    parts = []
    for s in chi_subs:
        p = os.path.join(OUT, s, "latest.json")
        if os.path.isfile(p):
            try:
                parts.append(json.load(open(p, encoding="utf-8")))
            except Exception:
                pass
    if not parts:
        return
    merged_flags = {}
    for r in parts:
        for k, v in (r.get("ai_qc", {}).get("flag_counts") or {}).items():
            merged_flags[k] = merged_flags.get(k, 0) + v
    modes = [r.get("ai_qc", {}).get("mode") for r in parts]
    agg_mode = ("degraded" if "degraded" in modes
                else ("dry-run" if "dry-run" in modes else (modes[0] if modes else "unknown")))
    orig_total = sum(r.get("original_total_questions", r.get("total_questions", 0)) for r in parts)
    sampled_total = sum(r.get("ai_qc", {}).get("sampled_count", 0) for r in parts)
    combined = {
        "subject": "语文",
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mode": agg_mode,
        "papers": sorted({pp for r in parts for pp in r.get("papers", [])}),
        "retired_papers": sorted({pp for r in parts for pp in (r.get("retired_papers") or [])}),
        "total_questions": sum(r.get("total_questions", 0) for r in parts),
        "original_total_questions": orig_total,
        "gate": {
            "papers": sum(r.get("gate", {}).get("papers", 0) for r in parts),
            "rows": sum(r.get("gate", {}).get("rows", 0) for r in parts),
            "failed": sum(r.get("gate", {}).get("failed", 0) for r in parts),
        },
        "ai_qc": {
            "mode": agg_mode,
            "sample_rate": min((r.get("ai_qc", {}).get("sample_rate", 0.0) for r in parts), default=0.0),
            "sampled_count": sampled_total,
            "coverage": round(sampled_total / orig_total, 4) if orig_total else 0.0,
            "pass_count": sum(r.get("ai_qc", {}).get("pass_count", 0) for r in parts),
            "warn_count": sum(r.get("ai_qc", {}).get("warn_count", 0) for r in parts),
            "fail_count": sum(r.get("ai_qc", {}).get("fail_count", 0) for r in parts),
            "quarantined_fail_count": sum(r.get("ai_qc", {}).get("quarantined_fail_count", 0) for r in parts),
            "fixed_applied_count": sum(r.get("ai_qc", {}).get("fixed_applied_count", 0) for r in parts),
            "flag_counts": merged_flags,
            "degraded_count": sum(r.get("ai_qc", {}).get("degraded_count", 0) for r in parts),
            "has_anomaly": any(r.get("ai_qc", {}).get("has_anomaly") for r in parts),
        },
        "quarantine": [r.get("quarantine") for r in parts if r.get("quarantine")],
        "closed_loop": [c for r in parts for c in r.get("closed_loop", [])],
        "verdict": "PASS" if all(r.get("verdict") == "PASS" for r in parts) else "FAIL",
        "detail_by_grade": {r.get("subject"): r for r in parts},
    }
    d = os.path.join(OUT, "语文")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(combined, f, ensure_ascii=False, indent=1)
    print(" 语文聚合报告 ->", os.path.join(d, "latest.json"))


def main():
    ap = argparse.ArgumentParser(description="定时任务质检编排器（闸门 + 100% AI 质检 + 修复/淘汰闭环）")
    ap.add_argument("--subject", default="ALL",
                    help="物理/化学/数学/语文(9·8·7)/ALL（语文=三档全扫）")
    ap.add_argument("--papers", default="", help="逗号分隔的卷号，默认按 mtime 取最近 5 卷")
    ap.add_argument("--sample-rate", type=float, default=1.0)
    ap.add_argument("--allow-partial-sample", action="store_true",
                    help="仅调试用：显式允许 sample_rate < 1.0（生产定时任务禁用）")
    ap.add_argument("--seed", type=int, default=None, help="默认按日期固定，保证可复现")
    ap.add_argument("--dry-run", action="store_true", help="AI 质检走静态仿真（终态门禁会拒绝此模式）")
    ap.add_argument("--batch", default="", help="批次号 YYYYMMDD，默认按跨零点规则推断")
    ap.add_argument("--mode", choices=["auto", "agent-export", "agent-apply", "direct"], default="auto",
                    help="质检执行模式：agent-export 导出待审包 / agent-apply 应用会话评审 / direct 仅显式兼容")
    ap.add_argument("--verdicts", default="", help="agent-apply 时可选指定 verdicts.json 路径")
    ap.add_argument("--no-quarantine-fail", action="store_true",
                    help="禁用 AI FAIL 逐题隔离（回到旧的一题冻结整段口径）")
    args = ap.parse_args()
    if args.sample_rate < 1.0 and not args.allow_partial_sample:
        print("错误: 生产级 100% AI 质检要求 sample_rate >= 1.0（仅可调试传 --allow-partial-sample）。")
        return 4
    if args.seed is None:
        args.seed = int(datetime.datetime.now().strftime("%Y%m%d"))
    if not args.batch:
        t = datetime.datetime.now()
        if t.hour >= 20:
            t += datetime.timedelta(days=1)
        args.batch = t.strftime("%Y%m%d")
    if args.subject.upper() == "ALL":
        subs = list(SUBJECTS)
    elif args.subject == "语文":
        subs = ["语文9", "语文8", "语文7"]
    else:
        subs = [args.subject]
    for s in subs:
        if s not in SUBJECTS:
            print("未知学科", s)
            return 4

    eff_mode = args.mode
    if eff_mode == "auto":
        prov = (os.environ.get("AI_QC_PROVIDER") or "agent_session").strip().lower()
        if args.dry_run:
            eff_mode = "direct"
        elif prov in ("", "agent_session", "session", "workbuddy_session"):
            print("错误: 当前处于 agent_session 模式（禁止脚本内调外部 AI 模型），请使用 --mode agent-export / agent-apply。")
            return 4
        else:
            eff_mode = "direct"

    t0 = time.time()
    print("=" * 74)
    print(" 定时任务质检编排器 | 学科 %s | AI质检 %.0f%% | seed=%s | 模式 %s"
          % ("/".join(subs), args.sample_rate * 100, args.seed,
             "DRY-RUN(仿真)" if args.dry_run else eff_mode.upper()))
    print("=" * 74)
    overall = 0
    for s in subs:
        if eff_mode == "agent-export":
            rep, err, code = export_agent_session(s, args)
            if err:
                print(" [%s] ❌ %s" % (s, err))
            overall = max(overall, code)
            continue
        if eff_mode == "agent-apply":
            rep, err, code = apply_agent_session(s, args)
        else:
            rep, err, code = run_subject(s, args)
        if err:
            print(" [%s] ❌ %s" % (s, err))
            overall = max(overall, code)
            continue
        print(" [%s] 卷 %d / 题 %d | 闸门阻断 %d | AI 抽检 %d 题 (PASS %d / WARN %d / FAIL %d) | 闭环 %d 次 | %s"
              % (s, rep["gate"]["papers"], rep["total_questions"], rep["gate"]["failed"],
                 rep["ai_qc"]["sampled_count"], rep["ai_qc"]["pass_count"],
                 rep["ai_qc"]["warn_count"], rep["ai_qc"]["fail_count"],
                 len(rep["closed_loop"]), rep["verdict"]))
        if rep["gate"]["failed"]:
            for d in rep["gate"]["detail"]:
                if d["failed"]:
                    print("    闸门:", d["paper"], d["blocking_hits"])
        if rep["closed_loop"]:
            for c in rep["closed_loop"]:
                print("    闭环:", c[:110])
        print("    报告 -> %s" % os.path.join(OUT, s, "latest.json"))
        overall = max(overall, code)
    if eff_mode == "agent-export":
        print("待评审包已就绪（退出码 %d），请当前 Automation 会话 Agent 评审后执行 --mode agent-apply。" % overall)
        return overall
    print("总判定:", "PASS" if overall == 0 else "FAIL(%d)" % overall,
          "| 耗时 %.1fs" % (time.time() - t0))
    # 语文聚合：将各分档报告合并为 _tmp_qc_guard/语文/latest.json
    chi_subs = [s for s in subs if s.startswith("语文")]
    if chi_subs:
        aggregate_chinese_reports(chi_subs)
    # 物理/化学/数学非基准分档：同步写入 _tmp_qc_guard/<基础学科>/latest.json，供终态门禁统一硬卡
    #
    # 2026-12-04 修复（R15「分档报告覆盖基准学科报告」）：
    #   旧口径 `shutil.copy2(src_p, <base>/latest.json)`，src_p 取 sub_list[-1]（最后一个分档）。
    #   当同一批次内先跑基准学科（数学，58 题 → 48 题入库 → 32 PASS/16 WARN/10 QUAR），
    #   再跑分档（数学7，62 题 → 41 题入库），基准学科自己的 latest.json（真实结论）
    #   会被后者的报告整份覆盖 → 事后按 `_tmp_qc_guard/数学/latest.json` 复核时读到的是
    #   `subject=数学7` 的报告，数学段真实 coverage/quarantine 全部丢失（本批实测命中）。
    #   现在改为：基准学科自身有本批报告时**绝不覆盖**；只有基准学科缺失时才用分档补，
    #   且补写时保留 subject 原值并在 extra 字段标注来源，避免再次张冠李戴。
    for base_sub in ("物理", "化学", "数学"):
        sub_list = [s for s in subs if s.startswith(base_sub) and s != base_sub]
        if not sub_list:
            continue
        base_p = os.path.join(OUT, base_sub, "latest.json")
        base_ok = False
        if os.path.isfile(base_p):
            try:
                bj = json.load(open(base_p, encoding="utf-8"))
                base_ok = (str(bj.get("subject") or "") == base_sub)
            except Exception:
                base_ok = False
        if base_ok:
            print(" %s聚合报告保持基准学科本体（不覆盖） -> %s" % (base_sub, base_p))
            continue
        src_p = os.path.join(OUT, sub_list[-1], "latest.json")
        if os.path.isfile(src_p):
            os.makedirs(os.path.join(OUT, base_sub), exist_ok=True)
            try:
                sj = json.load(open(src_p, encoding="utf-8"))
            except Exception:
                sj = {}
            sj["_aggregate_source"] = sub_list[-1]
            with open(base_p, "w", encoding="utf-8") as f:
                json.dump(sj, f, ensure_ascii=False, indent=1)
            print(f" {base_sub}聚合报告（基准学科缺失，补自分档 {sub_list[-1]}） ->", base_p)
    return overall


if __name__ == "__main__":
    sys.exit(main())
