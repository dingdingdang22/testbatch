# -*- coding: utf-8 -*-
import os
import sys
import json

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

print("==================================================")
print("             题库重分类全面验证报告                 ")
print("==================================================")

# 1. 验证 18 道目标题目的最新状态
print("\n[一] 18 道原异常题目的最新字段审查：")
ids = [
    # 4 道原 grade='9'
    "CH001Q1", "CH001Q2", "CH001Q3", "CH001Q4",
    # 5 道原 grade=''
    "Q_PHY9_3662E71610", "Q_PHY9_5DBB7A88C4", "Q_PHY9_8B5ED7AA6C", "Q_PHY9_A7F290687E", "Q_PHY9_EC81CCE418",
    # 9 道原 通用年级 / 通用
    "smartedu:02e60874-fff9-4bb3-b8f9-e3c49a663665",
    "smartedu:16e38a28-2767-4ee3-a7a0-8d6e6b1aaa66",
    "smartedu:06b87c78-a127-4145-952e-3594829bed21",
    "smartedu:dc5b4f35-c897-4b42-bbaa-3a7e8186f85b",
    "smartedu:bb54df97-5109-41b4-bd90-528db7ee4d9e",
    "smartedu:b474b6aa-8590-4015-a5f6-6fb5727c2255",
    "smartedu:759ee10a-748a-40f4-be80-c877aba39cae",
    "smartedu:4bcccbca-086b-4055-9b7c-5e5385fc1e0e",
    "smartedu:ca9c013c-f0ca-43fe-a125-4926df2c4ef0",
]

for qid in ids:
    rows = turso_writer._exec("SELECT id, subject, grade, domain, q_type, status, chapter_path, topic_names FROM questions WHERE id = ?", [qid])
    if rows:
        r = rows[0]
        print(f"[{r['id']}] -> 学科:{r['subject']} | 年级:{r['grade']} | 题型:{r['q_type']} | 状态:{r['status']}")
        print(f"    章节: {r['chapter_path']}")
        print(f"    考点: {r['topic_names']}")
    else:
        print(f"[{qid}] NOT FOUND!")

# 2. 全库异常值拦截检查
print("\n[二] 全库异常值扫描拦截：")
check1 = turso_writer._exec("SELECT COUNT(*) as c FROM questions WHERE subject LIKE '%通用%'")
print(f"  · subject 包含'通用': {check1[0]['c']} 条")

check2 = turso_writer._exec("SELECT COUNT(*) as c FROM questions WHERE grade LIKE '%通用%'")
print(f"  · grade 包含'通用': {check2[0]['c']} 条")

check3 = turso_writer._exec("SELECT COUNT(*) as c FROM questions WHERE grade = '9'")
print(f"  · grade 等于'9': {check3[0]['c']} 条")

check4 = turso_writer._exec("SELECT COUNT(*) as c FROM questions WHERE grade = '' OR grade IS NULL")
print(f"  · grade 为空: {check4[0]['c']} 条")

# 3. 全库学科与年级分布
print("\n[三] 全库正规学科分布：")
subjs = turso_writer._exec("SELECT subject, COUNT(*) as cnt FROM questions GROUP BY subject ORDER BY cnt DESC")
for s in subjs:
    print(f"  · {s['subject']}: {s['cnt']} 道")

print("\n[四] 全库正规年级分布：")
grades = turso_writer._exec("SELECT grade, COUNT(*) as cnt FROM questions GROUP BY grade ORDER BY cnt DESC")
for g in grades:
    print(f"  · {g['grade']}: {g['cnt']} 道")
