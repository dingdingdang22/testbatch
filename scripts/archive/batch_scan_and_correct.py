# -*- coding: utf-8 -*-
"""
scripts/batch_scan_and_correct.py
全题库扫描与批量纠正引擎：
1. 修复长连续空格/全角空格填空位未渲染下划线导致的“空白塌陷”问题；
2. 修复病态重复标点粘连（如“，，”、“。；”、“了，。”）；
3. 规范化选择题答题括号（标准化为统一的“（   ）”）；
4. 双向同步：更新 Turso 线上生产数据库与本地各学科 question_bank 中的 jsonl 文件。
"""
import sys
import os
import json
import re
import time

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core.turso_writer import _exec, exec_many

CHOICE_STEM_KEYWORDS = re.compile(
    r"(?:正确|错误|不正确|最恰当|符合|不符合|相同|不同|合适|不合适|相符|下列|下列各|下列关于|"
    r"哪一项|哪项|哪一个|哪两种|哪两项|选项|属于|不属于|判断|理解|分析|推断|概括)的(?:[一两12]项)?(?:是)?[（(]"
)
CHOICE_BRACKET_ALL = re.compile(r"[（(][ \t　\u00a0]{1,8}[)）]")

def normalize_brackets_and_blanks(stem: str, q_type: str = "") -> str:
    if not stem:
        return ""
    
    s = stem
    
    # 1. 修复病态重复标点粘连
    s = re.sub(r"([。\.]{4,})", "……", s)
    s = re.sub(r"([。]){2,}", "。", s)
    s = re.sub(r"([，,]){2,}", "，", s)
    s = re.sub(r"[，,]；", "；", s)
    s = re.sub(r"[。]；", "。", s)
    s = re.sub(r"[，,][。]", "。", s)
    
    # 2. 识别并保护/规范化选择题答题括号 -> `（   ）`
    is_choice_type = q_type in ("single_choice", "multiple_choice")
    protected = []
    
    def replace_choice_bracket(m):
        start = m.start()
        prefix = s[max(0, start - 30):start + 1]
        suffix = s[m.end():min(len(s), m.end() + 30)]
        
        is_choice = (
            is_choice_type or
            bool(CHOICE_STEM_KEYWORDS.search(prefix)) or
            bool(re.search(r"^\s*(?:[A-D][．.、\s]|\n[A-D]|<table|<img|$)", suffix)) or
            bool(re.search(r"[（(][ \t　\u00a0]{1,8}[)）]\s*$", s))
        )
        
        if is_choice:
            protected.append("（   ）")
            return f"\x00CHOICE_{len(protected)-1}\x00"
        else:
            return "(________)"
            
    s = CHOICE_BRACKET_ALL.sub(replace_choice_bracket, s)
    
    # 3. 填空位标准化（无括号的自由空格）
    # 3.1 复合形态：全角空格+半角空格串，如 `\u3000     \u3000` 或 `\u3000\u3000`
    s = re.sub(r"(?:[　\u00a0][ \t　\u00a0]*)+", "________", s)
    # 3.2 连续 3 个及以上半角空格（填空横线）
    s = re.sub(r"(?<![a-zA-Z0-9])[ ]{3,}(?![a-zA-Z0-9])", "________", s)
    
    # 4. 还原受保护的选择题括号
    for i, b in enumerate(protected):
        s = s.replace(f"\x00CHOICE_{i}\x00", b)
        
    return s

def fix_content_dict(content: dict, q_type: str) -> tuple[bool, dict]:
    changed = False
    new_content = dict(content)
    
    # 1. 修复 stem
    stem = content.get("stem", "")
    new_stem = normalize_brackets_and_blanks(stem, q_type)
    if new_stem != stem:
        new_content["stem"] = new_stem
        changed = True
        
    # 2. 修复 sub_questions
    if "sub_questions" in content and isinstance(content["sub_questions"], list):
        new_sub_qs = []
        for sq in content["sub_questions"]:
            sq_stem = sq.get("stem", "")
            sq_type = sq.get("q_type", q_type)
            sq_new_stem = normalize_brackets_and_blanks(sq_stem, sq_type)
            sq_copy = dict(sq)
            if sq_new_stem != sq_stem:
                sq_copy["stem"] = sq_new_stem
                changed = True
            new_sub_qs.append(sq_copy)
        new_content["sub_questions"] = new_sub_qs
        
    # 3. 修复 material / shared_material
    for mat_key in ("material", "shared_material"):
        if mat_key in content and isinstance(content[mat_key], str):
            mat_text = content[mat_key]
            new_mat = normalize_brackets_and_blanks(mat_text, "material")
            if new_mat != mat_text:
                new_content[mat_key] = new_mat
                changed = True
        elif mat_key in content and isinstance(content[mat_key], dict) and "text" in content[mat_key]:
            mat_text = content[mat_key]["text"]
            new_mat = normalize_brackets_and_blanks(mat_text, "material")
            if new_mat != mat_text:
                new_content[mat_key] = dict(content[mat_key], text=new_mat)
                changed = True

    return changed, new_content

def run_batch_correct():
    start_time = time.time()
    print("=" * 70)
    print("🚀 [Step 1] Scanning and Correcting Turso Online Database...")
    print("=" * 70)
    
    subjects_res = _exec("SELECT DISTINCT subject FROM questions")
    subjects = [r["subject"] for r in subjects_res if r.get("subject")]
    
    total_turso_scanned = 0
    total_turso_updated = 0
    turso_stats = {}
    
    for subj in subjects:
        print(f"\nProcessing Subject: {subj} ...")
        rows = _exec("SELECT id, subject, grade, q_type, content FROM questions WHERE subject = ?", [subj])
        total_turso_scanned += len(rows)
        
        stmts_to_update = []
        sample_diffs = []
        
        for r in rows:
            qid = r["id"]
            qt = r.get("q_type", "")
            c_raw = r.get("content") or "{}"
            try:
                content = json.loads(c_raw) if isinstance(c_raw, str) else c_raw
            except Exception:
                continue
                
            changed, new_content = fix_content_dict(content, qt)
            if changed:
                new_c_str = json.dumps(new_content, ensure_ascii=False)
                stmts_to_update.append({
                    "q": "UPDATE questions SET content = ?, updated_at = datetime('now') WHERE id = ?",
                    "params": [new_c_str, qid]
                })
                if len(sample_diffs) < 3:
                    sample_diffs.append((qid, content.get("stem", "")[:60], new_content.get("stem", "")[:60]))
                    
        subj_updated = len(stmts_to_update)
        total_turso_updated += subj_updated
        turso_stats[subj] = subj_updated
        
        print(f"  Scanned {len(rows)} questions | Needs correction: {subj_updated}")
        if stmts_to_update:
            print(f"  Writing {subj_updated} updates to Turso via exec_many...")
            exec_many(stmts_to_update, batch=50)
            print(f"  ✅ Completed {subj_updated} updates in Turso for {subj}")
            for qid, old_s, new_s in sample_diffs:
                print(f"    Sample [{qid}]:\n      OLD: {repr(old_s)}\n      NEW: {repr(new_s)}")

    print("\n" + "=" * 70)
    print("📂 [Step 2] Scanning and Correcting Local JSONL Question Banks...")
    print("=" * 70)
    
    bank_dirs = [
        os.path.join(ROOT_DIR, "work_chn7_scan", "papers", "question_bank"),
        os.path.join(ROOT_DIR, "work_chn8_scan", "papers", "question_bank"),
        os.path.join(ROOT_DIR, "work_chn9_scan", "papers", "question_bank"),
        os.path.join(ROOT_DIR, "work_chem9_scan", "papers", "question_bank"),
        os.path.join(ROOT_DIR, "work_phys9_scan", "papers", "question_bank"),
        os.path.join(ROOT_DIR, "work_math9_scan", "papers", "question_bank")
    ]
    
    total_local_files_scanned = 0
    total_local_files_updated = 0
    total_local_records_updated = 0
    local_stats = {}
    
    for b_dir in bank_dirs:
        if not os.path.exists(b_dir):
            continue
        rel_dir = os.path.relpath(b_dir, ROOT_DIR)
        files = [f for f in os.listdir(b_dir) if f.endswith(".jsonl")]
        print(f"\nScanning local dir: {rel_dir} ({len(files)} files)...")
        
        dir_updated_records = 0
        dir_updated_files = 0
        
        for fname in files:
            fpath = os.path.join(b_dir, fname)
            total_local_files_scanned += 1
            file_changed = False
            new_lines = []
            
            with open(fpath, "r", encoding="utf-8") as fp:
                for line in fp:
                    line_s = line.strip()
                    if not line_s:
                        continue
                    try:
                        rec = json.loads(line_s)
                    except Exception:
                        new_lines.append(line)
                        continue
                        
                    content = rec.get("content", {})
                    qt = rec.get("q_type", "")
                    changed, new_content = fix_content_dict(content, qt)
                    if changed:
                        rec["content"] = new_content
                        file_changed = True
                        dir_updated_records += 1
                    new_lines.append(json.dumps(rec, ensure_ascii=False) + "\n")
                    
            if file_changed:
                dir_updated_files += 1
                with open(fpath, "w", encoding="utf-8") as fp:
                    fp.writelines(new_lines)
                    
        total_local_files_updated += dir_updated_files
        total_local_records_updated += dir_updated_records
        local_stats[rel_dir] = {"files": dir_updated_files, "records": dir_updated_records}
        print(f"  ✅ Updated {dir_updated_records} records across {dir_updated_files} files in {rel_dir}")

    elapsed = time.time() - start_time
    print("\n" + "=" * 70)
    print("🎉 BATCH CORRECTION COMPLETED SUCCESSFULLY!")
    print("=" * 70)
    print(f"Time Elapsed: {elapsed:.2f} seconds")
    print(f"\n[Turso Online Database Summary]:")
    print(f"  Total Questions Scanned: {total_turso_scanned}")
    print(f"  Total Questions Corrected: {total_turso_updated}")
    for subj, cnt in turso_stats.items():
        print(f"    - {subj:6s}: {cnt:5d} updated")
        
    print(f"\n[Local JSONL Question Banks Summary]:")
    print(f"  Total JSONL Files Scanned: {total_local_files_scanned}")
    print(f"  Total JSONL Files Updated: {total_local_files_updated}")
    print(f"  Total Records Corrected: {total_local_records_updated}")
    for d, st in local_stats.items():
        print(f"    - {d}: {st['records']} records in {st['files']} files")
    print("=" * 70)

if __name__ == "__main__":
    run_batch_correct()
