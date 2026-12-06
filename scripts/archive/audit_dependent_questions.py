import sys
import os
import json
import re

# 引入项目环境
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from turso_writer import _exec

def main():
    print("=" * 60)
    print("排查题库中题干依赖阅读材料但材料缺失/未复合化的题目")
    print("=" * 60)
    
    # 1. 扫描语文
    rows = _exec("SELECT id, subject, grade, domain, q_type, content, solution, chapter_path, topic_names FROM questions WHERE subject='语文'")
    print(f"语文科目总题数: {len(rows)}")
    
    PATTERNS = [
        r'选文',
        r'这首词|这首诗',
        r'画线[句子词]|划线[句子词]|画横线|划横线',
        r'第[一二三四五六七八九十\d]+段',
        r'阅读下文|阅读下面的?文|阅读选文',
        r'本文',
        r'两文|乙文|甲文|乙诗|甲诗',
        r'文中',
    ]
    regex = re.compile('|'.join(PATTERNS))
    
    missing_material = []
    has_shared_passage = []
    already_compound = 0
    
    for r in rows:
        try:
            content = json.loads(r['content']) if isinstance(r['content'], str) else (r['content'] or {})
        except Exception:
            content = {}
            
        stem = content.get('stem', '') or ''
        has_mat = bool(content.get('material') and (content.get('material', {}).get('text') or '').strip())
        has_shared = bool(content.get('shared_passage') or content.get('shared_material'))
        is_compound = content.get('category') == 'compound' or bool(content.get('sub_questions'))
        
        if is_compound or has_mat:
            already_compound += 1
            continue
            
        if has_shared:
            has_shared_passage.append({
                'id': r['id'],
                'stem': stem[:80],
                'passage_len': len(content.get('shared_passage') or content.get('shared_material') or ''),
                'chapter': r['chapter_path'],
            })
        elif regex.search(stem) and len(stem) < 200:
            missing_material.append({
                'id': r['id'],
                'stem': stem,
                'chapter': r['chapter_path'],
                'topic': r['topic_names'],
                'domain': r['domain']
            })

    print(f"\n【统计结果】")
    print(f"1. 现已具备标准复合/材料结构的题数: {already_compound}")
    print(f"2. 存在 shared_passage/shared_material 但未转为标准复合题结构的题数: {len(has_shared_passage)}")
    print(f"3. 题干包含指代词但材料【完全彻底缺失】（类似原题残缺）的题数: {len(missing_material)}")
    
    print("\n【完全缺失材料的典型残缺题目清单（前 20 条）】:")
    for idx, c in enumerate(missing_material[:20], 1):
        print(f"{idx}. [{c['id']}] [{c['domain']}] 题干: {c['stem'][:70]}... (章节: {c['chapter']})")
        
    # 保存完整分析产物
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit_dependent_questions_report.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "missing_material_count": len(missing_material),
            "has_shared_passage_count": len(has_shared_passage),
            "missing_material_cases": missing_material,
            "has_shared_passage_cases": has_shared_passage
        }, f, ensure_ascii=False, indent=2)
    print(f"\n完整审计产物已保存至: {out_path}")

if __name__ == "__main__":
    main()
