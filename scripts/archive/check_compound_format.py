import os, sys, json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

rows = turso_writer._exec("SELECT id, content FROM questions WHERE subject='语文' AND status != 'deprecated' LIMIT 300")
for r in rows:
    c = json.loads(r['content'])
    sub_qs = c.get('sub_questions', [])
    if len(sub_qs) >= 3:
        print('Found multi-sub compound:', r['id'])
        print(f"sub_questions count: {len(sub_qs)}")
        print("sub_questions sample:")
        print(json.dumps(sub_qs[:3], ensure_ascii=False, indent=2))
        print("material:")
        print(json.dumps(c.get('material'), ensure_ascii=False, indent=2))
        break
