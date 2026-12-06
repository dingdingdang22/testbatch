import os, sys, json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

rows = turso_writer._exec("SELECT * FROM questions WHERE id = 'Q_CHN9_B7B086EE40'")
if not rows:
    rows = turso_writer._exec("SELECT * FROM questions WHERE id LIKE '%B7B086EE40%'")
print(f"Found {len(rows)} rows")
for r in rows:
    d = dict(r)
    # truncate very long fields
    print("ID:", d.get('id'))
    print("Subject:", d.get('subject'))
    print("Grade:", d.get('grade'))
    print("Domain:", d.get('domain'))
    print("Q_Type:", d.get('q_type'))
    print("Chapter_path:", d.get('chapter_path'))
    print("Content:", d.get('content'))
    print("Solution:", d.get('solution'))
    print("Sub_questions:", d.get('sub_questions'))
    print("Status:", d.get('status'))
    print("="*60)
