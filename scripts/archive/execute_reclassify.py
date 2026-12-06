# -*- coding: utf-8 -*-
import os
import sys
import json
from datetime import datetime

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

def run():
    print("=== 1. 备份待修改试题的原始数据 ===")
    sql_fetch = """
        SELECT * FROM questions 
        WHERE subject = '通用' OR grade = '通用年级' OR grade = '9' OR grade = '' OR grade IS NULL
    """
    rows = turso_writer._exec(sql_fetch)
    print(f"待处理试题总数: {len(rows)}")
    backup_file = f"backup_abnormal_questions_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(backup_file, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print(f"原始数据已备份至: {backup_file}")

    print("\n=== 2. 执行更新 ===")
    
    # 2.1 更新 4 道年级为 '9' 的语文题 -> '九年级'
    sql_g9 = "UPDATE questions SET grade = '九年级', updated_at = CURRENT_TIMESTAMP WHERE grade = '9'"
    ch_g9 = turso_writer._exec(sql_g9, fetch=False)
    print(f"[1] 年级 '9' -> '九年级' 更新行数: {ch_g9}")

    # 2.2 更新 5 道年级为空 '' 的物理题 -> '九年级'
    sql_empty = "UPDATE questions SET grade = '九年级', updated_at = CURRENT_TIMESTAMP WHERE grade = '' OR grade IS NULL"
    ch_empty = turso_writer._exec(sql_empty, fetch=False)
    print(f"[2] 年级为空 '' -> '九年级' 更新行数: {ch_empty}")

    # 2.3 逐条精确更新 9 道 '通用年级' / '通用' 试题
    updates = [
        # 1. 圆明园的灯火 (初中语文现代文/议论文阅读)
        {
            "id": "smartedu:02e60874-fff9-4bb3-b8f9-e3c49a663665",
            "subject": "语文",
            "grade": "九年级",
            "domain": "现代文阅读",
            "q_type": "essay",
            "chapter_path": "九年级上册 / 第一单元 活动•探究 / 任务一 学习鉴赏：《沁园春·雪》的意象与情感",
            "topic_names": json.dumps(["议论文中心论点与论据分析"], ensure_ascii=False),
            "status": "published"
        },
        # 2. 梅岭之恋 (初中语文现代文/散文阅读)
        {
            "id": "smartedu:16e38a28-2767-4ee3-a7a0-8d6e6b1aaa66",
            "subject": "语文",
            "grade": "九年级",
            "domain": "现代文阅读",
            "q_type": "essay",
            "chapter_path": "九年级下册 / 课外现代文阅读拓展 / 散文与文学类文本精读",
            "topic_names": json.dumps(["现代文散文阅读与词句赏析"], ensure_ascii=False),
            "status": "published"
        },
        # 3. 空题 06b87c78 (抓取失败空题，原 subject 为 chi 语文)
        {
            "id": "smartedu:06b87c78-a127-4145-952e-3594829bed21",
            "subject": "语文",
            "grade": "九年级",
            "domain": "数据清洗",
            "q_type": "other",
            "chapter_path": None,
            "topic_names": json.dumps(["综合考点"], ensure_ascii=False),
            "status": "deprecated"
        },
        # 4. 空题 dc5b4f35 (抓取失败空题)
        {
            "id": "smartedu:dc5b4f35-c897-4b42-bbaa-3a7e8186f85b",
            "subject": "语文",
            "grade": "九年级",
            "domain": "数据清洗",
            "q_type": "other",
            "chapter_path": None,
            "topic_names": json.dumps(["综合考点"], ensure_ascii=False),
            "status": "deprecated"
        },
        # 5. 三次函数与切线 (高中数学导数)
        {
            "id": "smartedu:bb54df97-5109-41b4-bd90-528db7ee4d9e",
            "subject": "数学",
            "grade": "高二",
            "domain": "导数及其应用",
            "q_type": "blank",
            "chapter_path": "高中数学选择性必修第二册 / 第五章 一元函数的导数及其应用 / 5.1 导数的概念及其几何意义",
            "topic_names": json.dumps(["导数的几何意义与切线方程"], ensure_ascii=False),
            "status": "published"
        },
        # 6. 圆形纸片对折求面积最值 (九年级数学圆)
        {
            "id": "smartedu:b474b6aa-8590-4015-a5f6-6fb5727c2255",
            "subject": "数学",
            "grade": "九年级",
            "domain": "几何综合",
            "q_type": "essay",
            "chapter_path": "九年级上册 / 第二十四章 圆 / 24.1 圆的有关性质",
            "topic_names": json.dumps(["圆与几何折叠最值综合"], ensure_ascii=False),
            "status": "published"
        },
        # 7. x+y>0 命题真假 (高一数学集合与常用逻辑用语)
        {
            "id": "smartedu:759ee10a-748a-40f4-be80-c877aba39cae",
            "subject": "数学",
            "grade": "高一",
            "domain": "常用逻辑用语",
            "q_type": "blank",
            "chapter_path": "高中数学必修第一册 / 第一章 集合与常用逻辑用语 / 1.4 充分条件与必要条件",
            "topic_names": json.dumps(["命题的真假判断与逆否命题"], ensure_ascii=False),
            "status": "published"
        },
        # 8. alpha锐角，2alpha象限 (高一数学三角函数)
        {
            "id": "smartedu:4bcccbca-086b-4055-9b7c-5e5385fc1e0e",
            "subject": "数学",
            "grade": "高一",
            "domain": "三角函数",
            "q_type": "choice",
            "chapter_path": "高中数学必修第一册 / 第五章 三角函数 / 5.1 任意角和弧度制",
            "topic_names": json.dumps(["任意角与象限角的概念"], ensure_ascii=False),
            "status": "published"
        },
        # 9. 第三象限角哪个三角函数值为正 (高一数学三角函数)
        {
            "id": "smartedu:ca9c013c-f0ca-43fe-a125-4926df2c4ef0",
            "subject": "数学",
            "grade": "高一",
            "domain": "三角函数",
            "q_type": "choice",
            "chapter_path": "高中数学必修第一册 / 第五章 三角函数 / 5.2 三角函数的概念",
            "topic_names": json.dumps(["三角函数在各象限的正负符号"], ensure_ascii=False),
            "status": "published"
        }
    ]

    for item in updates:
        sql = """
            UPDATE questions 
            SET subject = ?, grade = ?, domain = ?, q_type = ?, chapter_path = ?, topic_names = ?, status = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """
        params = [
            item["subject"],
            item["grade"],
            item["domain"],
            item["q_type"],
            item["chapter_path"],
            item["topic_names"],
            item["status"],
            item["id"]
        ]
        cnt = turso_writer._exec(sql, params=params, fetch=False)
        print(f"更新试题 {item['id']} -> {item['subject']} | {item['grade']} (修改行数: {cnt})")

    print("\n=== 3. 校验更新结果 ===")
    subjects_after = turso_writer._exec("SELECT DISTINCT subject, COUNT(*) as cnt FROM questions GROUP BY subject")
    print("更新后学科分布 (Subjects):", subjects_after)

    grades_after = turso_writer._exec("SELECT DISTINCT grade, COUNT(*) as cnt FROM questions GROUP BY grade")
    print("更新后年级分布 (Grades):", grades_after)

    remain_abnormal = turso_writer._exec("""
        SELECT COUNT(*) as cnt FROM questions 
        WHERE subject = '通用' OR grade = '通用年级' OR grade = '通用' OR grade = '9' OR grade = '' OR grade IS NULL
    """)
    print("剩余异常数据数量:", remain_abnormal[0]['cnt'])

if __name__ == '__main__':
    run()
