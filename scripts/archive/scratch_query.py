import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import json
import turso_writer

print("=== 1. 检查 DISTINCT subject 和 DISTINCT grade ===")
subjects = turso_writer._exec("SELECT DISTINCT subject, COUNT(*) as cnt FROM questions GROUP BY subject")
print("Subjects:", subjects)

grades = turso_writer._exec("SELECT DISTINCT grade, COUNT(*) as cnt FROM questions GROUP BY grade")
print("Grades:", grades)

print("\n=== 2. 查询 subject LIKE '%通用%' OR grade LIKE '%通用%' ===")
tongyong = turso_writer._exec("SELECT id, subject, grade, domain, q_type, textbook_node_id, chapter_path, topic_names, content, solution FROM questions WHERE subject LIKE '%通用%' OR grade LIKE '%通用%'")
print(f"Total 通用 count: {len(tongyong)}")
for r in tongyong:
    print(f"ID: {r['id']}, Subj: {r['subject']}, Grade: {r['grade']}, Path: {r['chapter_path']}, Topic: {r['topic_names']}")
    print(f"Content: {str(r['content'])[:150]}")
    print("-" * 50)

print("\n=== 3. 查询 grade = '9' ===")
grade9 = turso_writer._exec("SELECT id, subject, grade, domain, q_type, textbook_node_id, chapter_path, topic_names, content, solution FROM questions WHERE grade = '9'")
print(f"Total grade='9' count: {len(grade9)}")
for r in grade9:
    print(f"ID: {r['id']}, Subj: {r['subject']}, Grade: {r['grade']}, Path: {r['chapter_path']}, Topic: {r['topic_names']}")
    print(f"Content: {str(r['content'])[:150]}")
    print("-" * 50)
