import os
import sys
import json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

rows = turso_writer._exec("""
    SELECT id, subject, grade, domain, q_type, difficulty, textbook_node_id, chapter_path, topic_names, content, solution, status, created_at, updated_at
    FROM questions 
    WHERE subject LIKE '%通用%' OR grade LIKE '%通用%' OR grade = '9' OR grade = '' OR grade IS NULL
""")

print(f"Total count: {len(rows)}")
for i, r in enumerate(rows, 1):
    try:
        c = json.loads(r['content']) if isinstance(r['content'], str) else r['content']
    except:
        c = r['content']
    try:
        s = json.loads(r['solution']) if isinstance(r['solution'], str) else r['solution']
    except:
        s = r['solution']
    
    stem = ""
    if isinstance(c, dict):
        stem = c.get('stem') or c.get('material', {}).get('title') or ''
        options = c.get('options')
    else:
        stem = str(c)
        options = []
    
    ans = ""
    exp = ""
    if isinstance(s, dict):
        ans = s.get('answer', '')
        exp = s.get('explanation', '')
    else:
        ans = str(s)
        
    print(f"[{i}] ID: {r['id']}")
    print(f"    Subject: {r['subject']} | Grade: {r['grade']} | Status: {r['status']} | Type: {r['q_type']}")
    print(f"    Chapter: {r['chapter_path']}")
    print(f"    Topic: {r['topic_names']}")
    print(f"    Stem Preview: {stem[:120]}")
    print(f"    Ans: {str(ans)[:80]}")
    print(f"    Exp Preview: {str(exp)[:120]}")
    print()
