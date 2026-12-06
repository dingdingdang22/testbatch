import os, sys, json, re
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

rows = turso_writer._exec("""
    SELECT id, subject, grade, domain, q_type, chapter_path, content, solution, status
    FROM questions
    WHERE status != 'deprecated'
""")

guidance_pattern = re.compile(r'^(?:阅读|阅读下面|阅读下文|阅读选文|请阅读).*?(?:完成|回答|做).*?第?\s*\d+.*?[题号]|[（(]\d+分[)）]\s*(?:阅读|完成)|完成各题')

pseudo_list = []
for r in rows:
    qid = r['id']
    try:
        c = json.loads(r['content'])
    except:
        continue
    sub_qs = c.get('sub_questions', [])
    if len(sub_qs) == 1:
        sq = sub_qs[0]
        stem = (sq.get('stem') or '').strip()
        ans = (sq.get('answer') or '').strip()
        if guidance_pattern.search(stem) or '完成第' in stem or '完成各题' in stem:
            pseudo_list.append((qid, r['subject'], r['grade'], stem, ans[:60]))

print(f"Total found: {len(pseudo_list)}")
from collections import Counter
print("By Subject & Grade:", Counter((x[1], x[2]) for x in pseudo_list))

# 检查前5个样本中，答案是否包含了详细小题编号
for qid, subj, grd, stem, ans in pseudo_list[:5]:
    print(f"[{qid}] ({subj}-{grd})")
    print(f"  Stem: {stem[:60]}")
    print(f"  Ans: {ans.replace(chr(10), ' ')}")
