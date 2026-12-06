import sys
import os
import json
import re

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from turso_writer import _exec

def audit_english():
    print("=" * 60)
    print("排查英语科目题库中依赖文章但材料缺失的题目")
    print("=" * 60)
    
    rows = _exec("SELECT id, subject, grade, domain, q_type, content, solution, chapter_path, topic_names FROM questions WHERE subject='英语'")
    print(f"英语科目总题数: {len(rows)}")
    
    PATTERNS = [
        r'passage',
        r'according to the',
        r'paragraph',
        r'the underlined',
        r'the text',
        r'the author',
        r'best title',
    ]
    regex = re.compile('|'.join(PATTERNS), re.IGNORECASE)
    
    missing_material = []
    compound_count = 0
    has_shared = 0
    
    for r in rows:
        try:
            content = json.loads(r['content']) if isinstance(r['content'], str) else (r['content'] or {})
        except Exception:
            content = {}
            
        stem = content.get('stem', '') or ''
        has_mat = bool(content.get('material') and (content.get('material', {}).get('text') or '').strip())
        is_compound = content.get('category') == 'compound' or bool(content.get('sub_questions'))
        has_sh = bool(content.get('shared_passage') or content.get('shared_material'))
        
        if is_compound or has_mat:
            compound_count += 1
            continue
            
        if has_sh:
            has_shared += 1
        elif regex.search(stem) and len(stem) < 250:
            missing_material.append({
                'id': r['id'],
                'domain': r['domain'],
                'stem': stem,
                'chapter': r['chapter_path']
            })
            
    print(f"标准复合/有材料题数: {compound_count}")
    print(f"有 shared_passage 题数: {has_shared}")
    print(f"依赖文章但彻底缺失材料的残缺题数: {len(missing_material)}")
    for idx, c in enumerate(missing_material[:10], 1):
        print(f"{idx}. [{c['id']}] [{c['domain']}] {c['stem'][:80]}")

if __name__ == "__main__":
    audit_english()
