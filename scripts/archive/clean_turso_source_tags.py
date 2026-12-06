# -*- coding: utf-8 -*-
"""
scripts/clean_turso_source_tags.py
对 Turso 数据库全量题库执行题干题源标签（如（2024·枣庄）、（2024·广州一模）、（·阜新）等）清洗。
"""
import sys
import os
import json
import time
from collections import defaultdict, Counter

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import core.turso_writer as tw
from core.score_cleaner import strip_source_tags

def run_clean():
    print("=" * 60)
    print("[1/4] 正在拉取 Turso 全量题目进行题源标签扫描...")
    rows = tw._exec("SELECT id, subject, content FROM questions")
    total_db = len(rows)
    print(f"  Turso 在线试题总数: {total_db} 题")

    stmts = []
    subject_counts = defaultdict(int)
    examples = []

    for r in rows:
        qid = r["id"]
        subj = r.get("subject", "未知")
        c = r.get("content")
        if isinstance(c, str):
            try:
                c = json.loads(c)
            except Exception:
                continue
        elif not isinstance(c, dict):
            continue

        stem = c.get("stem", "")
        cleaned = strip_source_tags(stem)
        if cleaned != stem:
            c["stem"] = cleaned
            subject_counts[subj] += 1
            new_content_json = json.dumps(c, ensure_ascii=False)
            stmts.append({
                "q": "UPDATE questions SET content = ? WHERE id = ?",
                "params": [new_content_json, qid]
            })
            if len(examples) < 15:
                examples.append((subj, qid, stem[:45], cleaned[:45]))

    print(f"\n[2/4] 扫描完成: 共发现 {len(stmts)} 道试题包含题源标签需要清洗。")
    print("  分学科分布:")
    for subj, cnt in sorted(subject_counts.items(), key=lambda x: -x[1]):
        print(f"    - {subj}: {cnt} 题")

    print("\n  典型清洗样本预览:")
    for subj, qid, old_s, new_s in examples[:8]:
        print(f"    [{subj}] {qid}")
        print(f"      清洗前: {old_s}...")
        print(f"      清洗后: {new_s}...")

    if not stmts:
        print("\n[!] 题库中无需要清洗的题源标签，流程结束。")
        return

    print(f"\n[3/4] 开始批量分批写入 Turso (共 {len(stmts)} 条更新，批次大小 100)...")
    t0 = time.time()
    batch_size = 100
    total_batches = (len(stmts) + batch_size - 1) // batch_size

    for b_idx in range(total_batches):
        chunk = stmts[b_idx * batch_size : (b_idx + 1) * batch_size]
        tw.exec_many(chunk, batch=len(chunk))
        processed = min((b_idx + 1) * batch_size, len(stmts))
        pct = processed / len(stmts) * 100
        print(f"  进度: [{processed}/{len(stmts)}] ({pct:.1f}%) 批次 {b_idx + 1}/{total_batches} 已提交...")

    elapsed = time.time() - t0
    print(f"\n[+] Turso 批量更新全部完成！耗时: {elapsed:.2f} 秒")

    print("\n[4/4] 正在执行全库复验...")
    check_rows = tw._exec("SELECT id, subject, content FROM questions")
    residual = 0
    for r in check_rows:
        c = r.get("content")
        if isinstance(c, str):
            try: c = json.loads(c)
            except: continue
        stem = c.get("stem", "")
        if strip_source_tags(stem) != stem:
            residual += 1

    print(f"  复核结论: Turso 全库题源标签残留数 = {residual} 处")
    if residual == 0:
        print("  🎉 验收通过: 题源标签已 100% 全部清零！")
    else:
        print(f"  ⚠️ 警示: 仍有 {residual} 道题目存在残留，请排查！")

if __name__ == "__main__":
    run_clean()
