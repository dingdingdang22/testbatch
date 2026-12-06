# -*- coding: utf-8 -*-
r"""AI 抽检的 WorkBuddy 评审通道（替代外部 LLM API 的 live 模式）。

背景（2026-11-12，多菲定）：
  `scheduled_qc_guard.py` 的 live 抽检依赖外部 OpenAI 兼容网关。该网关一旦超时/限流，
  引擎会静默降级成「静态评审」，此时报告仍写 mode=live，但并没有真正的 AI 语义审查
  ——语文9 曾因此出现假 live（siliconflow 调用失败，AI 抽检实际退化为规则命中）。
  改为由 WorkBuddy（会话内 AI）承担语义评审：评审是真的，且不依赖任何外部 key。

两阶段协议（避免把「等待评审」塞进主流程的退出码语义）：
  1) export：跑全量闸门 + 同一套 10% 采样器，导出样本包
       python scripts/qc_workbuddy_bridge.py export --subject 物理
     -> _tmp_qc_guard/物理/wb_pending.json   （含题目全文 + 静态启发式命中）
  2) WorkBuddy 逐题评审，把结论写进 wb_verdicts.json
       { "<question_id>": {"verdict": "PASS|WARN|FAIL", "overall_score": 90,
                           "readability_score": 90, "logic_score": 90,
                           "comment": "...", "defects": [ {dimension,severity,
                           target_field,evidence,root_cause,suggested_fix} ] } }
  3) apply：回写 latest.json（mode=live, reviewer=workbuddy）
       python scripts/qc_workbuddy_bridge.py apply --subject 物理

退出码：0 通过 / 2 闸门阻断 / 3 评审发现硬伤 / 4 无题目或样本包缺失
"""
import os
import sys
import json
import argparse
import datetime

sys.path.insert(0, r"D:\zy\project\testbatch")
sys.path.insert(0, r"D:\zy\project\testbatch\scripts")
os.chdir(r"D:\zy\project\testbatch")

import ai_random_qc_engine as aqe
import scheduled_qc_guard as guard

ROOT = guard.ROOT
OUT = guard.OUT


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _load_questions(fps):
    qs = []
    for fp in fps:
        for line in open(fp, encoding="utf-8"):
            if line.strip():
                qs.append(json.loads(line))
    return qs


def export_sample_pack(subject, papers_arg, sample_rate, seed):
    fps = guard.find_papers(subject, papers_arg)
    if not fps:
        print("[%s] 未找到本批 JSONL" % subject)
        return 4
    _, _, ai_subject, grade = guard.SUBJECTS[subject]
    questions = _load_questions(fps)
    print("[%s] 卷 %d / 题 %d，跑全量闸门…" % (subject, len(fps), len(questions)))
    gate = guard.run_gate(subject, fps, grade=grade)
    print("[%s] 闸门阻断 %d" % (subject, gate["failed"]))

    sampler = aqe.RandomQCSampler()
    sampled = sampler.sample_questions(questions, sample_rate=sample_rate, seed=seed)
    auditor = aqe.TeacherPerspectiveAuditor()
    items = []
    for idx, q in sampled:
        static = auditor._run_static_heuristics(q)
        items.append({
            "orig_index": idx,
            "question_id": str(q.get("question_id") or q.get("id")),
            "paper": (q.get("_provenance") or {}).get("paper"),
            "number": (q.get("_provenance") or {}).get("number"),
            "q_type": q.get("q_type"),
            "static_defects": [d.to_dict() for d in static],
            "question": q,
        })

    d = os.path.join(OUT, subject)
    os.makedirs(d, exist_ok=True)
    pack = {
        "subject": subject,
        "ai_subject": ai_subject,
        "generated_at": _now(),
        "sample_rate": sample_rate,
        "seed": seed,
        "papers": [os.path.basename(f) for f in fps],
        "total_questions": len(questions),
        "gate": gate,
        "sampled_count": len(items),
        "samples": items,
    }
    fp = os.path.join(d, "wb_pending.json")
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(pack, f, ensure_ascii=False, indent=1)
    print("[%s] 样本包 -> %s（%d 题待评审）" % (subject, fp, len(items)))
    for it in items:
        mark = "有静态命中%d" % len(it["static_defects"]) if it["static_defects"] else ""
        print("   %-16s %s Q%s %s %s"
              % (it["question_id"][-12:], it["paper"], it["number"], it["q_type"], mark))
    return 0


def _load_json(fp):
    with open(fp, encoding="utf-8") as f:
        return json.load(f)


def apply_verdicts(subject):
    d = os.path.join(OUT, subject)
    pack_fp = os.path.join(d, "wb_pending.json")
    ver_fp = os.path.join(d, "wb_verdicts.json")
    if not os.path.isfile(pack_fp):
        print("[%s] 缺少样本包，请先 export" % subject)
        return 4
    if not os.path.isfile(ver_fp):
        print("[%s] 缺少 wb_verdicts.json，WorkBuddy 尚未完成评审" % subject)
        return 4
    pack = _load_json(pack_fp)
    verdicts = _load_json(ver_fp)

    results, counts, missing = [], {"PASS": 0, "WARN": 0, "FAIL": 0}, []
    for it in pack["samples"]:
        qid = it["question_id"]
        v = verdicts.get(qid)
        if not v:
            missing.append(qid)
            continue
        verdict = str(v.get("verdict", "WARN")).upper()
        if verdict not in counts:
            verdict = "WARN"
        counts[verdict] += 1
        results.append({
            "qid": qid,
            "verdict": verdict,
            "overall_score": float(v.get("overall_score", 85)),
            "defects": v.get("defects") or [],
            "comment": str(v.get("comment", "")),
            "readability_score": float(v.get("readability_score", v.get("overall_score", 85))),
            "logic_score": float(v.get("logic_score", v.get("overall_score", 85))),
            "paper": it.get("paper"),
            "number": it.get("number"),
        })
    if missing:
        print("[%s] 评审未覆盖 %d 题：%s" % (subject, len(missing), ", ".join(missing[:6])))
        return 4

    ai = {
        "mode": "live",
        "engine": "qc_workbuddy_bridge (WorkBuddy in-session reviewer)",
        "reviewer": "workbuddy",
        "sample_rate": pack["sample_rate"],
        "seed": pack["seed"],
        "sampled_count": len(results),
        "pass_count": counts["PASS"],
        "warn_count": counts["WARN"],
        "fail_count": counts["FAIL"],
        "has_anomaly": counts["FAIL"] > 0,
        "closed_loop_actions": [],
        "results": results,
        "generated_at": _now(),
    }
    rep = {
        "subject": subject,
        "generated_at": _now(),
        "mode": "live",
        "reviewer": "workbuddy",
        "papers": pack["papers"],
        "total_questions": pack["total_questions"],
        "gate": pack["gate"],
        "ai_qc": ai,
        "closed_loop": [],
        "verdict": "PASS" if (pack["gate"]["failed"] == 0 and counts["FAIL"] == 0) else "FAIL",
    }
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    with open(os.path.join(d, "%s.json" % ts), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    with open(os.path.join(d, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print("[%s] 回写报告 -> %s/latest.json | 闸门 %d | 抽检 %d (PASS %d / WARN %d / FAIL %d) | %s"
          % (subject, d, pack["gate"]["failed"], len(results),
             counts["PASS"], counts["WARN"], counts["FAIL"], rep["verdict"]))

    code = 2 if pack["gate"]["failed"] else (3 if counts["FAIL"] else 0)
    return code


def main():
    ap = argparse.ArgumentParser(description="AI 抽检 WorkBuddy 评审通道")
    ap.add_argument("action", choices=["export", "apply"])
    ap.add_argument("--subject", required=True)
    ap.add_argument("--papers", default="")
    ap.add_argument("--sample-rate", type=float, default=0.10)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--aggregate", action="store_true", help="apply 后聚合语文三档报告")
    args = ap.parse_args()
    if args.seed is None:
        args.seed = int(datetime.datetime.now().strftime("%Y%m%d"))
    if args.subject not in guard.SUBJECTS:
        print("未知学科", args.subject)
        return 4
    if args.action == "export":
        return export_sample_pack(args.subject, args.papers, args.sample_rate, args.seed)
    code = apply_verdicts(args.subject)
    chi = ["语文9", "语文8", "语文7"]
    if args.aggregate and args.subject.startswith("语文") and all(
            os.path.isfile(os.path.join(OUT, s, "latest.json")) for s in chi):
        guard.aggregate_chinese_reports(chi)
    return code


if __name__ == "__main__":
    sys.exit(main())
