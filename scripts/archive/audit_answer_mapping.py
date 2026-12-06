# -*- coding: utf-8 -*-
"""
audit_answer_mapping.py — 全库「答案=题干污染 / 双树映射未匹配 / 章节错挂」只读审计器。

背景（2026-11-10 M174 事故）：
  make_html.parse_solution 的「纯答案填空题补标」启发式把解答题的题干首行
  贴成【答案】，随后 make_jsonl 的 G1 兜底经 answer_extract.P0_tag 将题干整段
  回灌为 solution.answer，且 explanation 里残留伪【答案】段。
  同时 META 缺配置 → UNMAPPED_NO_MATCH 哨兵 → 双树映射器走章节编码推导，
  把第 25 章概率卷挂到第 24 章圆章节概念上（A/B 树自相矛盾）。

本脚本只读、可复跑，用于：
  1) 定位同类污染的确切范围（本地单卷 / Hub 归档 / Turso 线上三侧）；
  2) 修复前后做「同一判据」的回归对比；
  3) 输出结构化 JSON 报告，供门禁与交付验收引用。

用法：
  python scripts/audit_answer_mapping.py                    # 默认 all
  python scripts/audit_answer_mapping.py --scope local
  python scripts/audit_answer_mapping.py --scope online
  python scripts/audit_answer_mapping.py --json _tmp_audit/after.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HUB_ROOT = r"D:\zy\project\testbatch\hub"
REPORT_DIR = os.path.join(ROOT, "_tmp_audit")

# ── 归一化：去 HTML/图片标签、空白、全半角标点差异 ────────────────────────
_TAG = re.compile(r"<[^>]+>")
_IMG = re.compile(r"\[IMG:[^\]]+\]")
_WS = re.compile(r"[\s\u3000]+")
_PUNC = str.maketrans("．。，、；：？！（）()［］[]", "..,,;:?!()()[][]")


def norm(s) -> str:
    if not isinstance(s, str):
        s = str(s or "")
    s = _TAG.sub("", s)
    s = _IMG.sub("", s)
    s = re.sub(r"\[来源:[^\]\r\n]+\]?", "", s)
    s = s.replace("【答案】", "").replace("【解析】", "")
    s = _WS.sub("", s)
    return s.translate(_PUNC)


def split_answer_segments(ans: str):
    return [x for x in re.split(r"[；;]", ans or "") if norm(x)]


# ── A 类：答案被题干污染 ───────────────────────────────────────────────────
def detect_answer_intrusion(ans: str, stem: str, expl: str = ""):
    """返回 (是否命中, 判据, 相似度)。

    A1/A2 直接复用 answer_echoes_stem —— 与 make_jsonl 生成期硬拦截、
    qc_gate.G4.14 阻断闸门共用同一真源，保证「审计/生成/门禁」判据零漂移。
    A3 为审计专用的可疑补充（不纳入阻断）。
    """
    a, s = norm(ans), norm(stem)
    try:
        from answer_extract import answer_echoes_stem
    except ImportError:
        from core.answer_extract import answer_echoes_stem

    if answer_echoes_stem(ans, stem):
        segs = split_answer_segments(ans)
        if len(segs) >= 3:
            ratio = sum(1 for x in segs if norm(x) and norm(x) in s) / len(segs)
            if ratio >= 0.7:
                return True, "A1_multi_segment_stem_echo", ratio
        return True, "A2_head_is_stem", 1.0

    if a and s and len(a) >= 45 and re.search(
            r"(下列|哪些|为何值|请回答|设计一个|当n为|下列说法正确的是)", a) \
            and ("?" in a or "？" in (ans or "")):
        return True, "A3_question_like_answer", 0.8

    return False, "", 0.0


def detect_answer_table_dump(ans: str) -> bool:
    """A4（审计专用、告警级）：整段分节答案表被塞进单题 answer。

    2026-11-11 全库补录时发现的一类新污染：`2. towards, path  3. rose
    4.until…`，answer_echoes_stem 拦不住（不是题干回灌）。本判据是**宽口径
    可疑筛选**，合法的多小问答案（含 `(1)…(2)…` 与公式图）也可能命中，
    因此只做审计计数，不纳入 qc_gate 阻断，命中项须人工复核。
    """
    a = str(ans or "")
    nums = re.findall(r"(?:^|[\s　])(\d{1,3})\s*[．.、]\s*\S", a)
    if len(nums) >= 3 and len(a) > 60:
        return True
    if re.search(r"(?:^|[\s　])\d{1,3}\s*[．.、]", a) and (a.count("；") >= 2 or a.count(";") >= 2):
        return True
    return False


def detect_expl_intrusion(expl: str, stem: str):
    """解析开头伪【答案】段 = 题干。"""
    if not expl or "【答案】" not in expl:
        return False
    m = re.search(r"【答案】\s*(.*?)(?=【(?:解析|分析|解答|详解|点评|考点)|$)", expl, re.S)
    if not m:
        return False
    first = [x for x in m.group(1).splitlines() if norm(x)]
    if not first:
        return False
    head = norm(first[0])
    return len(head) >= 12 and head in norm(stem)


# ── B 类：映射未匹配 / 兜底留痕 ────────────────────────────────────────────
UNMAPPED_MARKS = ("unmapped_no_match", "安全兜底收敛", "空值防御兜底", "unmatched")
FALLBACK_REASON_MARKS = ("章节编码推导", "题干高置信度召回", "本地ai二次语义分析映射")

_CHAPTER_BAN = {
    "概率": ("圆内接四边形", "圆心角", "圆周角", "垂径", "切线", "弧长", "扇形", "反比例", "双曲线"),
    "圆": ("必然事件", "随机事件", "概率", "树状图", "频率估计"),
    "一元二次方程": ("概率", "圆心角", "切线"),
}


def detect_mapping_issues(rec: dict):
    """返回 (errors, traces)：
       errors = 真正的映射错误（哨兵/未匹配/章节错挂）
       traces = 兜底路径留痕（本身不算错，但需要评估精确映射率）
    """
    errors, traces = [], []
    blob = json.dumps(rec, ensure_ascii=False).lower()
    for mk in UNMAPPED_MARKS:
        if mk.lower() in blob:
            errors.append("B1_unmapped_marker:" + mk)
            break

    prov = rec.get("_provenance") or {}
    audit = prov.get("_topic_mapping") or {}
    reason = str(audit.get("reason") or "")
    orig = [str(x) for x in (audit.get("orig_topic_ids") or [])]
    if any("UNMAPPED_NO_MATCH" in x.upper() for x in orig):
        errors.append("B2_sentinel_orig_topic")
    for mk in FALLBACK_REASON_MARKS:
        if mk.lower() in reason.lower():
            traces.append("B3_fallback_mapping:" + mk)
            break
    if str(prov.get("mapping_source") or "") == "dual_mapping":
        traces.append("B4_dual_mapping_path")
    if str(prov.get("mapping_source") or "") == "dual_mapping" and not orig:
        errors.append("B4b_dual_mapping_without_orig")

    # A/B 树语义冲突
    cp = str(rec.get("chapter_path") or "")
    names = rec.get("topic_names") or []
    if isinstance(names, str):
        try:
            names = json.loads(names)
        except Exception:
            names = [names]
    for topic_kw, banned in _CHAPTER_BAN.items():
        if topic_kw in cp:
            for nm in names:
                if any(b in str(nm) for b in banned):
                    errors.append(f"B5_chapter_topic_conflict:{topic_kw}<->{nm}")
                    break
    return errors, traces


# ── 记录标准化（兼容本地 JSONL 与线上行） ──────────────────────────────────
def parse_rec(obj: dict, source: str, paper_hint: str = "") -> dict:
    content = obj.get("content")
    solution = obj.get("solution")
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except Exception:
            content = {"stem": content}
    if isinstance(solution, str):
        try:
            solution = json.loads(solution)
        except Exception:
            solution = {"answer": solution}
    content = content or {}
    solution = solution or {}
    stem = content.get("stem") or ""
    ans = solution.get("answer") or ""
    expl = solution.get("explanation") or ""
    rec = dict(obj)
    rec["content"] = content
    rec["solution"] = solution
    prov = rec.get("_provenance") or {}
    rec["_src_file"] = source
    rec["_paper"] = str(prov.get("paper") or paper_hint or os.path.basename(source))
    return rec


def iter_jsonl(paths):
    for fp in paths:
        try:
            with open(fp, encoding="utf-8", errors="ignore") as f:
                for ln, line in enumerate(f, 1):
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    yield fp, ln, obj
        except OSError:
            continue


def scan_local():
    files = sorted(glob.glob(os.path.join(ROOT, "work_*_scan", "papers", "question_bank", "*.jsonl")))
    # 汇总文件与单卷重叠，仅做「去重后」的独立统计标记
    for fp, ln, obj in iter_jsonl(files):
        yield parse_rec(obj, fp)


def scan_hub():
    files = sorted(glob.glob(os.path.join(HUB_ROOT, "repository", "*", "papers", "*", "*.jsonl")))
    for fp, ln, obj in iter_jsonl(files):
        hint = os.path.basename(os.path.dirname(fp))
        yield parse_rec(obj, fp, hint)


def scan_online():
    import core.turso_writer as tw
    sql = ("SELECT id, subject, grade, domain, q_type, content, solution, topic_ids, topic_names, "
           "chapter_path, textbook_node_id, mapping_source, mapping_score, status FROM questions")
    rows = tw._exec(sql)
    for obj in rows:
        yield parse_rec(obj, "turso:questions")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", default="all", choices=["local", "hub", "online", "all"])
    ap.add_argument("--json", default=os.path.join(REPORT_DIR, "answer_mapping_report.json"))
    ap.add_argument("--max-detail", type=int, default=400)
    args = ap.parse_args()

    scanners = {"local": scan_local, "hub": scan_hub, "online": scan_online}
    scopes = list(scanners) if args.scope == "all" else [args.scope]

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "scope": scopes,
        "by_scope": {},
        "answer_intrusion": [],
        "answer_table_suspect": [],
        "expl_intrusion": [],
        "mapping_issues": [],
        "unmapped_by_paper": {},
        "counters": {},
    }
    cnt_all = Counter()
    for scope in scopes:
        total = unique = ans_hit = expl_hit = map_hit = trace_hit = table_hit = 0
        criteria = Counter()
        unmapped_papers = Counter()
        conflict_papers = Counter()
        paper_total = Counter()
        paper_precise = Counter()
        seen = set()
        for rec in scanners[scope]():
            total += 1
            qid = str(rec.get("question_id") or rec.get("id") or "")
            if qid and qid in seen:
                continue          # 汇总文件与单卷重复，按 qid 只计一次
            if qid:
                seen.add(qid)
            unique += 1
            stem = rec["content"].get("stem") or ""
            ans = rec["solution"].get("answer") or ""
            expl = rec["solution"].get("explanation") or ""
            ok, why, ratio = detect_answer_intrusion(ans, stem, expl)
            base = {
                "scope": scope,
                "qid": qid,
                "paper": rec["_paper"],
                "file": rec["_src_file"],
                "stem_head": stem[:70],
                "answer_head": str(ans)[:100],
            }
            if ok:
                ans_hit += 1
                criteria[why] += 1
                if len(report["answer_intrusion"]) < args.max_detail:
                    report["answer_intrusion"].append({**base, "criteria": why, "ratio": round(ratio, 3)})
            if detect_answer_table_dump(ans):
                table_hit += 1
                if len(report["answer_table_suspect"]) < args.max_detail:
                    report["answer_table_suspect"].append({**base, "criteria": "A4_answer_table_suspect"})
            if detect_expl_intrusion(expl, stem):
                expl_hit += 1
                if len(report["expl_intrusion"]) < args.max_detail:
                    report["expl_intrusion"].append(base)
            errors, traces = detect_mapping_issues(rec)
            if errors:
                map_hit += 1
                for it in errors:
                    if it.startswith("B1") or it.startswith("B2"):
                        unmapped_papers[rec["_paper"]] += 1
                    if it.startswith("B5"):
                        conflict_papers[rec["_paper"]] += 1
                if len(report["mapping_issues"]) < args.max_detail:
                    report["mapping_issues"].append({**base, "issues": errors,
                                                     "topic_ids": rec.get("topic_ids"),
                                                     "topic_names": rec.get("topic_names"),
                                                     "chapter_path": rec.get("chapter_path")})
            if traces:
                trace_hit += 1
            paper_total[rec["_paper"]] += 1
            if not traces:
                paper_precise[rec["_paper"]] += 1
            cnt_all[f"{scope}.total"] = total
        report["by_scope"][scope] = {
            "total_rows": total,
            "unique_questions": unique,
            "answer_intrusion": ans_hit,
            "answer_table_suspect": table_hit,
            "expl_intrusion": expl_hit,
            "mapping_errors": map_hit,
            "fallback_traces": trace_hit,
            "precise_mapping_rate": round(1 - trace_hit / unique, 4) if unique else 0.0,
            "criteria": dict(criteria),
            "unmapped_top_papers": unmapped_papers.most_common(20),
            "chapter_conflict_top_papers": conflict_papers.most_common(20),
            "mapping_accuracy": {
                # 指标 1：精确映射率（未走任何兜底路径）
                "precise_mapping_rate": round(1 - trace_hit / unique, 4) if unique else 0.0,
                # 指标 2：哨兵残留率（UNMAPPED_NO_MATCH / unmapped_no_match 落在 topic_ids）
                "sentinel_count": sum(unmapped_papers.values()),
                "sentinel_rate": round(sum(unmapped_papers.values()) / unique, 6) if unique else 0.0,
                # 指标 3：A/B 树章节一致率
                "chapter_conflict_count": sum(conflict_papers.values()),
                "chapter_consistency_rate": round(1 - sum(conflict_papers.values()) / unique, 4) if unique else 0.0,
                # 指标 4：按卷精确映射率（用于 M174 等目标卷的定点验收）
                "target_papers": {
                    p: {"questions": paper_total[p],
                        "precise": paper_precise[p],
                        "rate": round(paper_precise[p] / paper_total[p], 4)}
                    for p in ("M174", "M175", "M176", "M177", "M179") if paper_total[p]
                },
            },
        }
        report["unmapped_by_paper"][scope] = unmapped_papers.most_common(30)

    report["counters"] = dict(cnt_all)
    os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
    with open(args.json, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("=" * 74)
    print("全库答案 / 双树映射污染审计（只读）")
    print("=" * 74)
    for scope, d in report["by_scope"].items():
        print(f"[{scope:6s}] 行数 {d['total_rows']:6d} | 去重题 {d['unique_questions']:6d} | "
              f"答案=题干 {d['answer_intrusion']:5d} | 解析伪答案 {d['expl_intrusion']:5d}")
        print(f"         答案表可疑(宽口径,需人工复核) {d['answer_table_suspect']:5d}")
        print(f"         [映射] 错误 {d['mapping_errors']:5d} | 兜底留痕 {d['fallback_traces']:6d} | "
              f"精确映射率 {d['precise_mapping_rate']:.2%}")
        if d["criteria"]:
            print("         答案污染判据:", d["criteria"])
        if d["unmapped_top_papers"]:
            print("         unmapped 集中卷:", d["unmapped_top_papers"][:8])
        if d["chapter_conflict_top_papers"]:
            print("         章节错挂集中卷:", d["chapter_conflict_top_papers"][:8])
    print("-" * 74)
    print("报告:", args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
