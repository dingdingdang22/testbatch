import os, sys, json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer
from score_cleaner import strip_source_tags

def clean_all_material_source_tags():
    print("=== 全量扫描并清理材料中的题源标签 ===")
    rows = turso_writer._exec("""
        SELECT id, content FROM questions
        WHERE status != 'deprecated'
    """)
    print(f"扫描题目总数: {len(rows)}")
    
    modified_records = []
    
    for r in rows:
        qid = r['id']
        c_str = r.get('content') or '{}'
        try:
            c = json.loads(c_str)
        except:
            continue
            
        is_changed = False
        
        # 1. 检查 material.text
        if isinstance(c.get('material'), dict) and 'text' in c['material']:
            raw_text = c['material']['text']
            if raw_text:
                cln_text = strip_source_tags(raw_text)
                if cln_text != raw_text:
                    c['material']['text'] = cln_text
                    is_changed = True
                    
        # 2. 检查 shared_passage
        if c.get('shared_passage'):
            raw_sp = c['shared_passage']
            cln_sp = strip_source_tags(raw_sp)
            if cln_sp != raw_sp:
                c['shared_passage'] = cln_sp
                is_changed = True
                
        # 3. 检查 shared_material
        if c.get('shared_material'):
            raw_sm = c['shared_material']
            cln_sm = strip_source_tags(raw_sm)
            if cln_sm != raw_sm:
                c['shared_material'] = cln_sm
                is_changed = True
                
        if is_changed:
            modified_records.append((qid, json.dumps(c, ensure_ascii=False)))
            
    print(f"发现需要清理材料题源标签的题目数量: {len(modified_records)}")
    
    for qid, new_content in modified_records:
        print(f"Cleaning source tags in: {qid}")
        turso_writer._exec("""
            UPDATE questions
            SET content = ?,
                version = version + 1,
                updated_at = datetime('now')
            WHERE id = ?
        """, (new_content, qid))
        
    print("=== 材料题源标签清理完毕 ===")

if __name__ == '__main__':
    clean_all_material_source_tags()
