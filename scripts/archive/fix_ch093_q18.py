# -*- coding: utf-8 -*-
"""修复语文7年级 CH093 题18 (Q_CHN9_D0B1ABF45D) 仿写题横线丢失问题。"""
import json
import sys
import os

# 确保能加载 core
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core.turso_writer import _exec

QID = "Q_CHN9_D0B1ABF45D"

new_stem = (
    "如果在生活中面临选择，你将如何应对？请参照下面的一句小诗，再仿写一句，体现你的思考。\n"
    "既然选择了远方，便只顾风雨兼程。\n"
    "既然选择了________，________。"
)

new_content = {
    "stem": new_stem,
    "options": [],
    "svg_diagram": ""
}

new_solution = {
    "answer": "示例：既然选择了高山，便只顾奋力登攀。（或：既然选择了大海，便只顾迎风破浪。）",
    "explanation": (
        "本题考查仿写句子的能力。要求参照汪国真小诗《热爱生命》中的名句“既然选择了远方，便只顾风雨兼程”进行仿写。仿写时需注意：\n"
        "1. 句式结构要严格保持“既然选择了……，便只顾……”；\n"
        "2. 前后语义需对应且符合逻辑，“远方”与“风雨兼程”是目标与执着付出的关系，所选词语需具备积极向上的奋斗精神。\n"
        "示例一：既然选择了高山，便只顾奋力登攀。\n"
        "示例二：既然选择了大海，便只顾迎风破浪。\n"
        "示例三：既然选择了蓝天，便只顾展翅翱翔。"
    ),
    "rubric": "句式完整且符合“既然选择了……，便只顾……”结构给1分；所选意象积极、搭配得当、富有哲理思考给1分。"
}

# 1. 更新 Turso 线上数据库
content_str = json.dumps(new_content, ensure_ascii=False)
solution_str = json.dumps(new_solution, ensure_ascii=False)
res = _exec(
    "UPDATE questions SET content = ?, solution = ?, updated_at = datetime('now') WHERE id = ?",
    [content_str, solution_str, QID],
    fetch=False
)
print(f"[Turso] Updated {QID}, changes: {res}")

# 验证 Turso
rows = _exec("SELECT id, content, solution, updated_at FROM questions WHERE id = ?", [QID])
if rows:
    print("[Turso] Verified successfully:")
    print("  Content:", rows[0]["content"])
    print("  Solution:", rows[0]["solution"])
    print("  UpdatedAt:", rows[0]["updated_at"])
else:
    print("[Turso] Error: record not found after update!")

# 2. 更新本地 question_bank 中的 jsonl 文件
local_jsonl = os.path.join(ROOT_DIR, "work_chn7_scan", "papers", "question_bank", "语文7年级_CH093.jsonl")
if os.path.exists(local_jsonl):
    lines = []
    found = False
    with open(local_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            item = json.loads(line)
            if item.get("question_id") == QID:
                item["content"] = new_content
                item["solution"] = new_solution
                found = True
            lines.append(json.dumps(item, ensure_ascii=False) + "\n")
    if found:
        with open(local_jsonl, "w", encoding="utf-8") as f:
            f.writelines(lines)
        print(f"[Local] Successfully updated {local_jsonl}")
    else:
        print(f"[Local] Warning: {QID} not found in {local_jsonl}")
