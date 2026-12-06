# -*- coding: utf-8 -*-
"""
全题库扫描与模拟纠正脚本（Dry Run 模式）。
验证全科所有题目的纠正准确率与安全性。
"""
import sys
import os
import json
import re

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core.turso_writer import _exec

# 识别选择题末尾或选项前的答题括号 (   ) 或 （   ）
CHOICE_BRACKET_PAT = re.compile(r"([（(][　 ]{2,}[)）])")

def clean_and_normalize_stem(stem: str, q_type: str = "") -> str:
    if not stem:
        return ""
    
    s = stem
    
    # 1. 修复病态重复标点粘连
    # 4个及以上句号转为标准中文省略号
    s = re.sub(r"([。\.]{4,})", "……", s)
    # 纯重复句号
    s = re.sub(r"([。]){2,}", "。", s)
    # 纯重复逗号
    s = re.sub(r"([，,]){2,}", "，", s)
    # 逗号分号粘连
    s = re.sub(r"[，,]；", "；", s)
    s = re.sub(r"[。]；", "。", s)
    s = re.sub(r"[，,][。]", "。", s)
    
    # 2. 保护选择题答题括号
    is_choice = q_type in ("single_choice", "multiple_choice")
    protected_brackets = []
    
    def stash_bracket(m):
        protected_brackets.append(m.group(0))
        return f"\x00BRACKET_{len(protected_brackets)-1}\x00"

    if is_choice:
        # 选择题中的答题括号整体保护
        s = CHOICE_BRACKET_PAT.sub(stash_bracket, s)
    else:
        # 非选择题：如果位于行末且全文只有一处括号，可能是被误标题型的选择题括号
        m_list = list(CHOICE_BRACKET_PAT.finditer(s))
        if len(m_list) == 1 and re.search(r"[（(][　 ]{2,}[)）]\s*$", s):
            s = CHOICE_BRACKET_PAT.sub(stash_bracket, s)

    # 3. 填空位标准化
    # 3.1 复合形态：全角空格+半角空格串，如 `\u3000     \u3000` 或 `\u3000\u3000`
    s = re.sub(r"(?:[　\u00a0][ \t　\u00a0]*)+", "________", s)
    
    # 3.2 括号内空白填空位，如 `(     )` 或 `（     ）` -> `(________)`
    s = re.sub(r"([（(])[ ]{2,}([)）])", r"\1________\2", s)
    
    # 3.3 正文中连续 4 个以上半角空格（填空横线）
    s = re.sub(r"(?<![a-zA-Z0-9])[ ]{4,}(?![a-zA-Z0-9])", "________", s)
    
    # 4. 还原受保护的答题括号
    for i, b in enumerate(protected_brackets):
        s = s.replace(f"\x00BRACKET_{i}\x00", b)
        
    return s

def run_dry_run():
    print("Fetching all questions from Turso for Dry Run...")
    rows = _exec("SELECT id, subject, grade, q_type, content, solution FROM questions")
    print(f"Total questions loaded: {len(rows)}")
    
    changed_by_subject = {}
    samples_by_subject = {}
    
    for r in rows:
        qid = r["id"]
        subj = r.get("subject", "其他")
        qt = r.get("q_type", "")
        c_raw = r.get("content") or "{}"
        try:
            content = json.loads(c_raw) if isinstance(c_raw, str) else c_raw
        except:
            continue
            
        stem = content.get("stem", "")
        new_stem = clean_and_normalize_stem(stem, qt)
        
        # 检查 sub_questions
        sub_changed = False
        new_sub_qs = []
        for sq in content.get("sub_questions", []):
            sq_stem = sq.get("stem", "")
            sq_new_stem = clean_and_normalize_stem(sq_stem, sq.get("q_type", qt))
            if sq_new_stem != sq_stem:
                sub_changed = True
            sq_copy = dict(sq)
            sq_copy["stem"] = sq_new_stem
            new_sub_qs.append(sq_copy)
            
        if new_stem != stem or sub_changed:
            changed_by_subject[subj] = changed_by_subject.get(subj, 0) + 1
            if subj not in samples_by_subject:
                samples_by_subject[subj] = []
            if len(samples_by_subject[subj]) < 8:
                samples_by_subject[subj].append((qid, qt, stem, new_stem))

    print("\n" + "="*60)
    print("=== DRY RUN SUMMARY: Questions to be corrected by Subject ===")
    print("="*60)
    total_changed = sum(changed_by_subject.values())
    for subj, cnt in changed_by_subject.items():
        print(f"  {subj:6s}: {cnt:5d} questions to be corrected")
    print(f"  {'TOTAL':6s}: {total_changed:5d} questions in total")
    print("="*60)
    
    for subj, samples in samples_by_subject.items():
        print(f"\n--- Samples for {subj} ({len(samples)} shown) ---")
        for qid, qt, old, new in samples:
            print(f"[{qid}] ({qt})")
            old_first = old.strip().split("\n")[0][:70]
            new_first = new.strip().split("\n")[0][:70]
            print(f"  OLD: {repr(old_first)}")
            print(f"  NEW: {repr(new_first)}")

if __name__ == "__main__":
    run_dry_run()
