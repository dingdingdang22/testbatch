# -*- coding: utf-8 -*-
"""
扫描题库中所有题目的题干，发现未渲染空格填空位与病态标点粘连。
"""
import sys
import os
import json
import re

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core.turso_writer import _exec
from core.blank_render import mark_blanks

CHOICE_TAIL_RE = re.compile(r"[（(][　 ]{2,}[)）]\s*$")
PUNCT_COLLISION_RE = re.compile(r"[\u4e00-\u9fa5][，。！？；][，。！？；]")
BLANK_RE = re.compile(r"[ ]{4,}|\u3000|[\u00a0]{2,}")

def needs_fix(text: str) -> tuple[bool, str]:
    if not text:
        return False, ""
    
    # 检查标点粘连
    m_punct = PUNCT_COLLISION_RE.search(text)
    if m_punct:
        return True, f"PUNCT_COLLISION:{m_punct.group(0)}"
    
    # 检查空白（排除行末选择题答题括号）
    clean_tail = CHOICE_TAIL_RE.sub("", text)
    m_blank = BLANK_RE.search(clean_tail)
    if m_blank:
        # 特殊情况：如果全是表格格式或者纯排版，需验证 mark_blanks 是否产生变化
        fixed = mark_blanks(text, html_mode=False)
        if fixed != text:
            return True, f"UNRENDERED_BLANK:{repr(m_blank.group(0))}"
            
    return False, ""

def scan_turso():
    print("=== Scanning Turso Database ===")
    subjects_res = _exec("SELECT DISTINCT subject FROM questions")
    subjects = [r["subject"] for r in subjects_res if r.get("subject")]
    print("Subjects found:", subjects)
    
    affected_by_subject = {}
    sample_affected = {}
    
    for subj in subjects:
        rows = _exec("SELECT id, subject, grade, q_type, content FROM questions WHERE subject = ?", [subj])
        print(f"Subject '{subj}': fetched {len(rows)} questions")
        subj_affected = []
        for r in rows:
            qid = r["id"]
            content_raw = r.get("content") or "{}"
            try:
                content = json.loads(content_raw) if isinstance(content_raw, str) else content_raw
            except Exception:
                continue
            
            stem = content.get("stem", "")
            hit, reason = needs_fix(stem)
            if hit:
                subj_affected.append((qid, "stem", reason, stem))
                continue
                
            # 检查 sub_questions
            sub_qs = content.get("sub_questions", [])
            if isinstance(sub_qs, list):
                for sq in sub_qs:
                    sq_stem = sq.get("stem", "")
                    hit_sq, reason_sq = needs_fix(sq_stem)
                    if hit_sq:
                        subj_affected.append((qid, f"sub_q_{sq.get('sub_id')}", reason_sq, sq_stem))
                        break
        
        affected_by_subject[subj] = len(subj_affected)
        sample_affected[subj] = subj_affected[:5]
        print(f"  -> Affected in '{subj}': {len(subj_affected)}")
        
    print("\nTotal affected summary in Turso:")
    for subj, cnt in affected_by_subject.items():
        print(f"  {subj}: {cnt}")
        for qid, target, reason, txt in sample_affected[subj]:
            first_line = txt.strip().split("\n")[0][:60]
            print(f"    [{qid}] {target} ({reason}): {first_line}")

if __name__ == "__main__":
    scan_turso()
