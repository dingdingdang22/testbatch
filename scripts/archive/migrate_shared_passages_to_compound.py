import sys
import os
import json
import re
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from turso_writer import _exec, _host, TURSO_TOKEN
from score_cleaner import strip_source_tags

def exec_batch_statements(statements: list):
    """单次 HTTP 请求执行多个 SQL 语句"""
    if not statements:
        return
    body = {"statements": [{"q": stmt[0], "params": stmt[1]} for stmt in statements]}
    req = urllib.request.Request(
        _host(),
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {TURSO_TOKEN}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        res = json.loads(resp.read().decode())
        for idx, item in enumerate(res):
            if "error" in item:
                raise RuntimeError(f"Stmt {idx} error: {item['error']}")
    return len(statements)

def extract_material_title(passage: str, subject: str) -> str:
    lines = [line.strip() for line in passage.strip().split("\n") if line.strip()]
    if not lines:
        return "阅读材料" if subject == "语文" else "Reading Passage"
    
    first_line = lines[0]
    first_clean = re.sub(r"^[（(][一二三四五六七八九十\d]+[）)]\s*", "", first_line).strip()
    first_clean = re.sub(r"^【(?:文本|材料|选文)[一二三四\d]*】\s*", "", first_clean).strip()
    
    if first_clean.startswith("阅读") and len(lines) > 1:
        second_line = lines[1].strip()
        if len(second_line) < 40 and not second_line.startswith("①") and not second_line.startswith("1."):
            return second_line
            
    m_book = re.search(r"《([^》]+)》", first_clean)
    if m_book:
        return m_book.group(1)
        
    if len(first_clean) < 45 and not first_clean.startswith("①") and not first_clean.startswith("1.") and not first_clean.endswith("。"):
        return first_clean
        
    return "阅读材料" if subject == "语文" else "Reading Passage"

def run_migration():
    print("=" * 60)
    print("任务 2: 将带有 shared_passage/material 的题目升级为标准复合题")
    print("=" * 60)
    
    # 1. 语文科目
    rows_chn = _exec("SELECT id, subject, q_type, domain, content, solution FROM questions WHERE subject='语文' AND status != 'deprecated'")
    chn_targets = []
    for r in rows_chn:
        try:
            c = json.loads(r['content'])
        except:
            c = {}
        if (c.get('shared_passage') or c.get('shared_material')) and c.get('category') != 'compound':
            chn_targets.append(r)
            
    print(f"语文待升级复合题数量: {len(chn_targets)}")
    
    # 2. 英语科目
    rows_eng = _exec("SELECT id, subject, q_type, domain, content, solution FROM questions WHERE subject='英语' AND status != 'deprecated'")
    eng_targets = []
    for r in rows_eng:
        try:
            c = json.loads(r['content'])
        except:
            c = {}
        if (c.get('shared_passage') or c.get('shared_material')) and c.get('category') != 'compound':
            eng_targets.append(r)
            
    print(f"英语待升级复合题数量: {len(eng_targets)}")
    
    all_targets = chn_targets + eng_targets
    total = len(all_targets)
    print(f"总计待升级题目数量: {total}")
    
    BATCH_SIZE = 50
    updated_count = 0
    
    for i in range(0, total, BATCH_SIZE):
        batch = all_targets[i : i + BATCH_SIZE]
        stmts = []
        for r in batch:
            qid = r['id']
            subject = r['subject']
            c = json.loads(r['content'])
            sol = json.loads(r['solution']) if r.get('solution') else {}
            
            passage = strip_source_tags((c.get('shared_passage') or c.get('shared_material') or '').strip())
            if not passage:
                continue
                
            title = extract_material_title(passage, subject)
            stem = c.get('stem') or ''
            options = c.get('options') or []
            
            sub_q_type = 'single_choice' if options else ('blank' if '_' in stem or '（' in stem else 'essay')
            ans = sol.get('answer') or ''
            expl = sol.get('explanation') or ''
            
            material = {
                "title": title,
                "text": passage,
                "genre": "narrative" if subject == "语文" else "exposition",
                "word_count": len(passage) if subject == "语文" else len(passage.split())
            }
            
            sub_q = {
                "sub_id": 1,
                "sub_q_type": sub_q_type,
                "score": 3,
                "stem": stem,
                "options": options,
                "answer": ans,
                "solution": expl
            }
            
            c['category'] = 'compound'
            c['material'] = material
            c['sub_questions'] = [sub_q]
            
            new_q_type = 'reading'
            if subject == '英语' and ('cloze' in stem.lower() or 'blank' in stem.lower() or '完形' in str(r.get('domain'))):
                new_q_type = 'cloze'
                
            update_sql = """
            UPDATE questions 
            SET q_type = ?,
                content = ?,
                version = version + 1,
                updated_at = datetime('now')
            WHERE id = ?
            """
            stmts.append((update_sql, [new_q_type, json.dumps(c, ensure_ascii=False), qid]))
            
        exec_batch_statements(stmts)
        updated_count += len(stmts)
        print(f"Progress: {updated_count} / {total} upgraded...")
        
    print(f"\n全部升级完成！共计将 {updated_count} 道题目升级为标准复合大题结构。")

if __name__ == "__main__":
    run_migration()
