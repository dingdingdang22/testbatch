import json

with open("abnormal_18_details.json", "r", encoding="utf-8") as f:
    rows = json.load(f)

print(f"Loaded {len(rows)} rows.")

for idx, r in enumerate(rows, 1):
    qid = r['id']
    subj = r['subject']
    grade = r['grade']
    status = r['status']
    q_type = r['q_type']
    diff = r['difficulty']
    chap = r['chapter_path']
    domain = r['domain']
    topics = r['topic_names']
    c_raw = r['content']
    s_raw = r['solution']
    
    try:
        content = json.loads(c_raw) if isinstance(c_raw, str) else c_raw
    except:
        content = {}
    try:
        sol = json.loads(s_raw) if isinstance(s_raw, str) else s_raw
    except:
        sol = {}

    stem = content.get('stem', '') if isinstance(content, dict) else str(content)
    options = content.get('options', []) if isinstance(content, dict) else []
    mat = content.get('material', {}) if isinstance(content, dict) else {}
    if mat:
        stem = f"[材料: {mat.get('title', '')}] " + mat.get('text', '')[:100] + "... " + stem

    ans = sol.get('answer', '') if isinstance(sol, dict) else str(sol)
    exp = sol.get('explanation', '') if isinstance(sol, dict) else ''

    print(f"=== [{idx}] {qid} ===")
    print(f"Subject: {subj} | Grade: {grade} | Status: {status} | Q_Type: {q_type}")
    print(f"Chapter: {chap} | Domain: {domain} | Topics: {topics}")
    print(f"Stem (len={len(stem)}): {stem[:150]}")
    if options:
        print(f"Options: {options}")
    print(f"Answer: {str(ans)[:100]}")
    print(f"Exp: {str(exp)[:150]}")
    print()
