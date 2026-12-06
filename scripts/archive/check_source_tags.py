import os, sys, json, re
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

qids = ['Q_CHN9_F643EBDD3F', 'Q_CHN9_206437B56B', 'Q_CHN9_B7B086EE40', 'Q_CHN9_AE7332C69A', 'Q_CHN9_3147BA768D']
placeholders = ','.join(['?' for _ in qids])
sql = f"SELECT id, content FROM questions WHERE id IN ({placeholders})"
# turso_writer._exec accepts sql with formatted params or directly
rows = turso_writer._exec(f"SELECT id, content FROM questions WHERE id IN ('" + "','".join(qids) + "')")

for r in rows:
    c = json.loads(r['content'])
    mat = c.get('material', {}).get('text', '')
    stem = c.get('stem', '')
    shared_pass = c.get('shared_passage', '')
    print(r['id'])
    print('  Mat text snippet:', repr(mat[:120]))
    print('  Stem snippet:', repr(stem[:80]))
    print('  Shared passage snippet:', repr(shared_pass[:80]))
