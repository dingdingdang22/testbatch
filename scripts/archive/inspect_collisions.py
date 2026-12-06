# -*- coding: utf-8 -*-
import sys
import os
import json
import re

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core.turso_writer import _exec

def inspect_39():
    rows = _exec("SELECT id, subject, grade, q_type, content, solution FROM questions")
    punct_collisions = []
    for r in rows:
        qid = r["id"]
        subj = r.get("subject", "")
        qt = r.get("q_type", "")
        c_raw = r.get("content") or "{}"
        try:
            content = json.loads(c_raw) if isinstance(c_raw, str) else c_raw
        except:
            continue
            
        stem = content.get("stem", "")
        m_punct = re.search(r"[\u4e00-\u9fa5][，。！？；][，。！？；]", stem)
        if m_punct and "……" not in m_punct.group(0):
            sol_raw = r.get("solution") or "{}"
            try:
                sol = json.loads(sol_raw) if isinstance(sol_raw, str) else sol_raw
            except:
                sol = {}
            punct_collisions.append({
                "id": qid,
                "subj": subj,
                "q_type": qt,
                "match": m_punct.group(0),
                "stem": stem,
                "answer": sol.get("answer", ""),
                "explanation": sol.get("explanation", "")
            })
            
    print(f"Total collision questions: {len(punct_collisions)}")
    for item in punct_collisions:
        print("="*60)
        print(f"ID: {item['id']} | Subj: {item['subj']} | Type: {item['q_type']} | Match: {item['match']}")
        print("Stem:")
        print(item['stem'])
        print("Answer:")
        print(item['answer'][:100])

if __name__ == "__main__":
    inspect_39()
