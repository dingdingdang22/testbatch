import os, sys, json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

rows = turso_writer._exec("SELECT id, content FROM questions WHERE q_type = 'reading' AND subject='语文' AND status != 'deprecated' LIMIT 5")
for r in rows:
    c = json.loads(r['content'])
    print("ID:", r['id'])
    print("Content keys:", list(c.keys()))
    print("Sub_questions:", len(c.get('sub_questions', [])))
    if c.get('sub_questions'):
        print(c.get('sub_questions')[0])
    print("-" * 50)
