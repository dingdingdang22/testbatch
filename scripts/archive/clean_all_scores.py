# -*- coding: utf-8 -*-
"""
全量清洗现有 JSONL 题库与更新 C070 HTML 预览：
识别并移除所有题目中附带的分值标注（如 "(12分)"、"（10分）"、"[5分]" 等），
同时保持题干与选项内容完整无损。
"""
import os
import sys
import json
import glob
import shutil

sys.path.insert(0, r"D:\zy\project\testbatch")
from core.score_cleaner import strip_score_annotations, clean_answer_text

def clean_all_jsonl_files():
    target_files = (
        glob.glob(r"D:\zy\project\testbatch\hub\repository\**\*.jsonl", recursive=True)
        + glob.glob(r"D:\zy\project\testbatch\work_*_scan\papers\question_bank\*.jsonl")
    )
    # 去重
    target_files = sorted(set(os.path.normpath(p) for p in target_files))
    print(f"[*] 共发现 {len(target_files)} 个 JSONL 题库文件待扫描清洗...")

    modified_files = 0
    modified_questions = 0

    for fp in target_files:
        try:
            with open(fp, "r", encoding="utf-8") as f:
                raw_lines = [line for line in f if line.strip()]
        except Exception as e:
            print(f"  [-] 读取失败 {fp}: {e}")
            continue

        file_changed = False
        new_lines = []

        for line in raw_lines:
            try:
                q = json.loads(line)
            except Exception:
                new_lines.append(line if line.endswith("\n") else line + "\n")
                continue

            q_changed = False
            content = q.get("content", {})
            solution = q.get("solution", {})

            # 1. 清洗 stem
            old_stem = content.get("stem", "")
            if old_stem:
                new_stem = strip_score_annotations(old_stem).strip()
                if new_stem != old_stem:
                    content["stem"] = new_stem
                    q_changed = True

            # 2. 清洗 shared_material / shared_passage
            for mat_key in ("shared_material", "shared_passage"):
                old_mat = content.get(mat_key, "")
                if isinstance(old_mat, str) and old_mat:
                    new_mat = strip_score_annotations(old_mat).strip()
                    if new_mat != old_mat:
                        content[mat_key] = new_mat
                        q_changed = True

            # 3. 清洗 options
            old_opts = content.get("options", [])
            if isinstance(old_opts, list) and old_opts:
                new_opts = [strip_score_annotations(o).strip() if isinstance(o, str) else o for o in old_opts]
                if new_opts != old_opts:
                    content["options"] = new_opts
                    q_changed = True

            # 4. 清洗 explanation 与 answer（含全学科跨题答案前缀与粘连清洗）
            prov = q.get("_provenance", {}) or {}
            q_num = prov.get("local_no") or prov.get("number") or 0
            q_type = q.get("q_type", "")

            old_expl = solution.get("explanation", "")
            if isinstance(old_expl, str) and old_expl:
                new_expl = strip_score_annotations(old_expl).strip()
                if new_expl != old_expl:
                    solution["explanation"] = new_expl
                    q_changed = True

            old_ans = solution.get("answer", "")
            if isinstance(old_ans, str) and old_ans:
                new_ans = clean_answer_text(old_ans, q_num=q_num if isinstance(q_num, int) else 0, q_type=q_type, expl=solution.get("explanation", ""))
                if new_ans != old_ans:
                    solution["answer"] = new_ans
                    q_changed = True

            if q_changed:
                modified_questions += 1
                file_changed = True
                new_lines.append(json.dumps(q, ensure_ascii=False) + "\n")
            else:
                new_lines.append(line if line.endswith("\n") else line + "\n")

        if file_changed:
            with open(fp, "w", encoding="utf-8") as f:
                f.writelines(new_lines)
            modified_files += 1

    print(f"[+] 全量清洗完成：共更新 {modified_files} 个文件，清洗 {modified_questions} 道含分值标注的题目。")
    return modified_files, modified_questions

if __name__ == "__main__":
    clean_all_jsonl_files()
