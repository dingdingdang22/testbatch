import os
import sys
import json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

rows = turso_writer._exec("""
    SELECT id, subject, grade, domain, q_type, difficulty, textbook_node_id, chapter_path, topic_names, content, solution, status, created_by, created_at, updated_at
    FROM questions 
    WHERE subject = '通用' OR grade = '通用年级' OR grade = '9' OR grade = '' OR grade IS NULL
    ORDER BY grade, id
""")

with open("abnormal_18_details.json", "w", encoding="utf-8") as f:
    json.dump(rows, f, ensure_ascii=False, indent=2)

print(f"Dumped {len(rows)} questions to abnormal_18_details.json")
