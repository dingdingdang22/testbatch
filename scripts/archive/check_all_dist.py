import os
import sys
import json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

print("=== 1. 所有 subject 分布 ===")
subjs = turso_writer._exec("SELECT subject, COUNT(*) as cnt FROM questions GROUP BY subject")
for r in subjs:
    print(r)

print("\n=== 2. 所有 grade 分布 ===")
grades = turso_writer._exec("SELECT grade, COUNT(*) as cnt FROM questions GROUP BY grade")
for r in grades:
    print(r)

print("\n=== 3. 检查是否有 status != 'published' 的情况 ===")
stats = turso_writer._exec("SELECT status, COUNT(*) as cnt FROM questions GROUP BY status")
for r in stats:
    print(r)
