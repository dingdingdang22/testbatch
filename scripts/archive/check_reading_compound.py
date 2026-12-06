import os, sys, json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

rows = turso_writer._exec("SELECT id, content FROM questions WHERE q_type = 'reading' AND subject='语文' AND status != 'deprecated' LIMIT 50")
print(f"Total reading questions: {len(rows)}")
for r in rows:
    c = json.loads(r['content'])
    sub_qs = c.get('sub_questions', [])
    if len(sub_qs) > 1:
        print('Found compound question:', r['id'], 'sub count:', len(sub_qs))
        print(json.dumps(sub_qs[:2], ensure_ascii=False, indent=2))
        break
