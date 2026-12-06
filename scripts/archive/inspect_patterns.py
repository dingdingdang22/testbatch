# -*- coding: utf-8 -*-
import sys
import os
import json
import re

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core.turso_writer import _exec

def inspect_patterns():
    rows = _exec("SELECT id, subject, grade, q_type, content FROM questions")
    print(f"Total questions fetched: {len(rows)}")
    
    # 模式1: 标点粘连 (如 了，。 或 是：，)
    punct_collisions = []
    # 模式2: 裸连续半角空格 >= 4 处在非选择题或非括号中
    raw_spaces_nonchoice = []
    # 模式3: 全角空格在非选择题中
    ideo_nonchoice = []
    # 模式4: 选择题中的空格
    choice_spaces = []
    
    choice_types = {"single_choice", "multiple_choice"}
    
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
        if not stem:
            continue
            
        # 1. 检查标点粘连
        m_punct = re.search(r"[\u4e00-\u9fa5][，。！？；][，。！？；]", stem)
        if m_punct and "……" not in m_punct.group(0):
            punct_collisions.append((qid, subj, qt, m_punct.group(0), stem[:80]))
            
        # 2. 检查非选择题中的长空格或全角空格
        if qt not in choice_types:
            if re.search(r"[ ]{4,}", stem):
                raw_spaces_nonchoice.append((qid, subj, qt, stem[:80]))
            elif "\u3000" in stem:
                ideo_nonchoice.append((qid, subj, qt, stem[:80]))
        else:
            if re.search(r"[ ]{4,}|\u3000", stem):
                choice_spaces.append((qid, subj, qt, stem[:80]))
                
    print(f"\n1. 标点粘连 (Punctuation Collisions): {len(punct_collisions)}")
    for qid, subj, qt, punct, s in punct_collisions[:10]:
        print(f"   [{qid}] [{subj}|{qt}] {punct} -> {repr(s)}")
        
    print(f"\n2. 非选择题长半角空格 (>=4 spaces in non-choice): {len(raw_spaces_nonchoice)}")
    for qid, subj, qt, s in raw_spaces_nonchoice[:10]:
        print(f"   [{qid}] [{subj}|{qt}] -> {repr(s)}")
        
    print(f"\n3. 非选择题全角空格 (ideographic space in non-choice): {len(ideo_nonchoice)}")
    for qid, subj, qt, s in ideo_nonchoice[:10]:
        print(f"   [{qid}] [{subj}|{qt}] -> {repr(s)}")
        
    print(f"\n4. 选择题中的空格 (spaces in choice questions): {len(choice_spaces)}")
    for qid, subj, qt, s in choice_spaces[:5]:
        print(f"   [{qid}] [{subj}|{qt}] -> {repr(s)}")

if __name__ == "__main__":
    inspect_patterns()
