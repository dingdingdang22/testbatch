import os, sys, json, re
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

def scan_database():
    print("=== 开始扫描题库中类似问题 ===")
    
    # 1. 扫描所有非 deprecated 的题目
    rows = turso_writer._exec("""
        SELECT id, subject, grade, domain, q_type, chapter_path, content, solution, status
        FROM questions
        WHERE status != 'deprecated'
    """)
    print(f"有效题目总数: {len(rows)}")
    
    # 问题分类统计
    source_tag_pattern = re.compile(r'^[（(]\s*\d{2}[-–~]\d{2}.*?(?:期末|期中|中考|月考|调研|模拟).*?[)）]')
    guidance_stem_pattern = re.compile(r'^(?:阅读|阅读下面|阅读下文|阅读选文|请阅读).*?(?:完成|回答|做).*?第?\s*\d+.*?[题号]|[（(]\d+分[)）]\s*(?:阅读|完成)')
    
    issue_source_tags = []      # 含有来源标签未清洗
    issue_guidance_as_substem = [] # sub_question 的 stem 只是指导语
    issue_multi_ans_in_single_sub = [] # 单个 sub_question 却塞了多个题号的答案
    
    for r in rows:
        qid = r['id']
        c_str = r.get('content') or '{}'
        try:
            c = json.loads(c_str) if isinstance(c_str, str) else c_str
        except:
            continue
            
        sol_str = r.get('solution') or '{}'
        try:
            sol = json.loads(sol_str) if isinstance(sol_str, str) else sol_str
        except:
            sol = {}
            
        # 检查来源标签（在 material.text 或 stem 或 shared_passage 里）
        mat = c.get('material', {}) or {}
        mat_text = mat.get('text', '') if isinstance(mat, dict) else ''
        stem = c.get('stem', '')
        shared_pass = c.get('shared_passage', '')
        
        has_src_tag = False
        for text_check in [mat_text, stem, shared_pass]:
            if text_check and (source_tag_pattern.search(text_check.strip()) or '江西鹰潭' in text_check):
                has_src_tag = True
                break
        if has_src_tag:
            issue_source_tags.append(qid)
            
        # 检查 sub_questions
        sub_qs = c.get('sub_questions', [])
        if sub_qs and len(sub_qs) == 1:
            sq = sub_qs[0]
            sq_stem = (sq.get('stem') or '').strip()
            sq_ans = (sq.get('answer') or '').strip()
            # 检查 sub_stem 是否只是指导语
            if guidance_stem_pattern.search(sq_stem) or '完成第' in sq_stem or '完成各题' in sq_stem:
                issue_guidance_as_substem.append((qid, sq_stem, sq_ans[:60]))
            # 检查单小题却包含多个编号答案
            num_matches = re.findall(r'(?:^|\n)\s*(\d{1,2})[．.、]', sq_ans)
            if len(num_matches) >= 2:
                issue_multi_ans_in_single_sub.append((qid, num_matches, sq_ans[:60]))

    print(f"\n1. 包含未清洗的来源标签 (如 23-24...期末/江西鹰潭): {len(issue_source_tags)} 题")
    for qid in issue_source_tags[:10]:
        print("  ", qid)
        
    print(f"\n2. sub_question 的 stem 仅为指导语: {len(issue_guidance_as_substem)} 题")
    for qid, stem_sub, ans_sub in issue_guidance_as_substem:
        print(f"   [{qid}] Stem: {stem_sub} | Ans: {ans_sub}")
        
    print(f"\n3. 单小题内塞入多题答案 (如 34. ... 35. ...): {len(issue_multi_ans_in_single_sub)} 题")
    for qid, nums, ans_sub in issue_multi_ans_in_single_sub:
        print(f"   [{qid}] Nums: {nums} | Ans: {ans_sub}")

if __name__ == '__main__':
    scan_database()
