import os, sys, json, re
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

rows = turso_writer._exec("""
    SELECT id, subject, grade, domain, q_type, chapter_path, content, solution, status
    FROM questions
    WHERE status != 'deprecated'
""")

guidance_pattern = re.compile(r'^(?:阅读|阅读下面|阅读下文|阅读选文|请阅读).*?(?:完成|回答|做).*?第?\s*\d+.*?[题号]|[（(]\d+分[)）]\s*(?:阅读|完成)')

pseudo_compounds = []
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
            pseudo_compounds.append({
                'id': qid,
                'subject': r['subject'],
                'grade': r['grade'],
                'domain': r['domain'],
                'stem': stem,
                'ans': ans[:100],
                'material_text': (c.get('material', {}).get('text') or '')[:100]
            })

print(f"Total pseudo compounds found: {len(pseudo_compounds)}")
for i, item in enumerate(pseudo_compounds[:10]):
    print(f"[{i+1}] ID: {item['id']} ({item['subject']}-{item['grade']})")
    print(f"    Stem: {item['stem']}")
    print(f"    Material: {item['material_text']}")
    print(f"    Ans: {item['ans']}")
    print("-" * 50)
