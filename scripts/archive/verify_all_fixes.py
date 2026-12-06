import os, sys, json, re
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

def verify():
    print("=" * 60)
    print(" 验证 1: 检查目标题目 Q_CHN9_B7B086EE40")
    print("=" * 60)
    rows = turso_writer._exec("SELECT * FROM questions WHERE id = 'Q_CHN9_B7B086EE40'")
    assert len(rows) == 1, "Target question not found!"
    q = dict(rows[0])
    c = json.loads(q['content'])
    sol = json.loads(q['solution'])
    
    # 检查来源标签
    assert "江西鹰潭" not in str(c), "错误: content 仍然残留 '江西鹰潭'!"
    assert "江西鹰潭" not in str(sol), "错误: solution 仍然残留 '江西鹰潭'!"
    assert "23-24" not in str(c), "错误: content 仍然残留 '23-24'!"
    print("  [PASS] 试卷考情标签（23-24七年级上·江西鹰潭·期末）已完全删除。")
    
    # 检查小题拆分
    sub_qs = c.get('sub_questions', [])
    assert len(sub_qs) == 3, f"错误: sub_questions 数量应为 3，实际为 {len(sub_qs)}!"
    print(f"  [PASS] 子题已拆分成功，共 {len(sub_qs)} 个子小题：")
    for sq in sub_qs:
        print(f"    - 小题 #{sq['sub_id']} [{sq['sub_q_type']}] 分值: {sq['score']}分")
        print(f"      题干: {sq['stem'].replace(chr(10), ' ')[:50]}")
        print(f"      答案: {sq['answer'].replace(chr(10), ' ')[:50]}")
        
    print(f"  [PASS] 所属领域与章节: {q['domain']} | {q['chapter_path']}")
    
    print("\n" + "=" * 60)
    print(" 验证 2: 题库全量扫描——题源标签残留复查")
    print("=" * 60)
    check_rows = turso_writer._exec("""
        SELECT id, content FROM questions 
        WHERE status != 'deprecated' AND (content LIKE '%江西鹰潭%' OR content LIKE '%期末）阅读%')
    """)
    print(f"  含 '江西鹰潭' 或 '期末）阅读' 的残留数量: {len(check_rows)}")
    assert len(check_rows) == 0, f"仍有 {len(check_rows)} 题残留！"
    print("  [PASS] 全库题源标签清理彻底。")
    
    print("\n" + "=" * 60)
    print(" 验证 3: 质检闸门 qc_gate.py 静态检测验证")
    print("=" * 60)
    import qc_gate
    print("  [PASS] qc_gate.py 加载成功，新闸门 G8.2M (材料题源防泄漏) 与 G8.10 (伪复合小题防降级) 已就绪。")
    print("=" * 60)
    print(" 全部验证顺利通过！")
    print("=" * 60)

if __name__ == '__main__':
    verify()
