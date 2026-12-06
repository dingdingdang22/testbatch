import os
import sys
import json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

print("=== 1. 所有非正常 grade 和 subject 的数据 ===")
rows = turso_writer._exec("""
    SELECT id, subject, grade, domain, q_type, textbook_node_id, chapter_path, topic_names, content, solution, status
    FROM questions 
    WHERE subject LIKE '%通用%' OR grade LIKE '%通用%' OR grade = '9' OR grade = '' OR grade IS NULL
""")
print(f"Total found: {len(rows)}")
for i, r in enumerate(rows, 1):
    print(f"\n--- [{i}] ID: {r['id']} ---")
    print(f"Subject: {r['subject']} | Grade: {r['grade']} | Status: {r['status']}")
    print(f"Domain: {r['domain']} | Q_Type: {r['q_type']}")
    print(f"Chapter: {r['chapter_path']}")
    print(f"Topic: {r['topic_names']}")
    print(f"Content: {r['content']}")
    print(f"Solution: {r['solution']}")
