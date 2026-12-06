# -*- coding: utf-8 -*-
"""
scripts/batch_clean_all_source_tags.py
全库全链路题干考情题源标签（如“（23-24九年级上·云南昆明·期中）”、“（2024·湖北·中考真题）”等）深度清洗工具。
覆盖范围：
1. 本地所有 HTML 预览文件 (work_*_scan/papers/**/*.html 与 test2/repository/**/*.html)
2. 本地所有 JSONL 题库文件 (work_*_scan/papers/question_bank/*.jsonl 与 test2/incoming, test2/repository)
3. 线上 Turso 数据库全量 14,889 题 content.stem
"""
import os
import sys
import re
import json
import time
from collections import defaultdict

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core.score_cleaner import clean_stem, strip_source_tags
import core.turso_writer as tw

def clean_html_files():
    print("\n" + "=" * 65)
    print(" [1/3] 开始全量扫描与清洗本地所有 HTML 预览文件...")
    print("=" * 65)
    scan_dirs = [
        os.path.join(_ROOT, "work_phys9_scan", "papers"),
        os.path.join(_ROOT, "work_chem9_scan", "papers"),
        os.path.join(_ROOT, "work_math9_scan", "papers"),
        r"D:\zy\project\testbatch\hub\repository",
    ]
    html_count = 0
    cleaned_html_count = 0
    cleaned_stems_total = 0

    def _repl(m):
        nonlocal cleaned_stems_total
        raw = m.group(1)
        cln = clean_stem(raw)
        if cln != raw:
            cleaned_stems_total += 1
            return f'<div class="qstem">{cln}</div>'
        return m.group(0)

    for sdir in scan_dirs:
        if not os.path.exists(sdir):
            continue
        for root, dirs, files in os.walk(sdir):
            for fn in files:
                if fn.endswith(".html"):
                    html_count += 1
                    fp = os.path.join(root, fn)
                    try:
                        with open(fp, "r", encoding="utf-8") as f:
                            content = f.read()
                        if '<div class="qstem">' not in content:
                            continue
                        new_content = re.sub(r'<div class="qstem">([\s\S]*?)</div>', _repl, content)
                        if new_content != content:
                            with open(fp, "w", encoding="utf-8") as f:
                                f.write(new_content)
                            cleaned_html_count += 1
                    except Exception as e:
                        print(f"  [warn] 清洗 HTML 失败 {fp}: {e}")

    print(f"  HTML 扫描完成：共扫描 {html_count} 份 HTML，成功清洗 {cleaned_html_count} 份文件，累计清除 {cleaned_stems_total} 处题干题源标签！")


def clean_jsonl_files():
    print("\n" + "=" * 65)
    print(" [2/3] 开始全量扫描与清洗本地所有 JSONL 题库文件...")
    print("=" * 65)
    scan_dirs = [
        os.path.join(_ROOT, "work_phys9_scan", "papers", "question_bank"),
        os.path.join(_ROOT, "work_chem9_scan", "papers", "question_bank"),
        os.path.join(_ROOT, "work_math9_scan", "papers", "question_bank"),
        r"D:\zy\project\testbatch\hub\incoming",
        r"D:\zy\project\testbatch\hub\repository",
    ]
    jsonl_count = 0
    cleaned_jsonl_count = 0
    cleaned_records_total = 0

    for sdir in scan_dirs:
        if not os.path.exists(sdir):
            continue
        for root, dirs, files in os.walk(sdir):
            for fn in files:
                if fn.endswith(".jsonl") and not fn.startswith("remote_sync") and not fn.startswith("_bak"):
                    jsonl_count += 1
                    fp = os.path.join(root, fn)
                    try:
                        with open(fp, "r", encoding="utf-8") as f:
                            lines = f.readlines()
                        modified = False
                        new_lines = []
                        for l in lines:
                            st = l.strip()
                            if not st:
                                new_lines.append(l)
                                continue
                            rec = json.loads(st)
                            c = rec.get("content")
                            if isinstance(c, dict) and "stem" in c:
                                stem = c["stem"]
                                cln = clean_stem(stem)
                                if cln and cln != stem:
                                    c["stem"] = cln
                                    rec["content"] = c
                                    modified = True
                                    cleaned_records_total += 1
                            new_lines.append(json.dumps(rec, ensure_ascii=False) + "\n")
                        if modified:
                            with open(fp, "w", encoding="utf-8") as f:
                                f.writelines(new_lines)
                            cleaned_jsonl_count += 1
                    except Exception as e:
                        print(f"  [warn] 清洗 JSONL 失败 {fp}: {e}")

    print(f"  JSONL 扫描完成：共扫描 {jsonl_count} 份题库，成功清洗 {cleaned_jsonl_count} 份文件，累计清除 {cleaned_records_total} 条试题题源标签！")


def clean_turso_database():
    print("\n" + "=" * 65)
    print(" [3/3] 开始全量拉取并清洗 Turso 在线数据库题干...")
    print("=" * 65)
    rows = tw._exec("SELECT id, subject, content FROM questions")
    total_db = len(rows)
    print(f"  Turso 数据库在线试题总数: {total_db} 题")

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
        # 处理可能在段落前后的题源标签
        cleaned = clean_stem(stem)
        # 兼容性兜底：换行后的题源标签（如英语完型/阅读中可能包含的换行标签）
        lines = cleaned.split("\n")
        new_lines = []
        line_mod = False
        for line in lines:
            cl = strip_source_tags(line.strip())
            if cl != line.strip():
                line_mod = True
            new_lines.append(cl)
        if line_mod:
            cleaned = "\n".join(new_lines).strip()

        if cleaned and cleaned != stem:
            c["stem"] = cleaned
            subject_counts[subj] += 1
            new_content_json = json.dumps(c, ensure_ascii=False)
            stmts.append({
                "q": "UPDATE questions SET content = ? WHERE id = ?",
                "params": [new_content_json, qid]
            })
            if len(examples) < 10:
                examples.append((subj, qid, stem[:50], cleaned[:50]))

    print(f"  Turso 扫描完成：共发现 {len(stmts)} 道试题包含题源标签需要清洗。")
    if subject_counts:
        print("  分学科分布:")
        for subj, cnt in sorted(subject_counts.items(), key=lambda x: -x[1]):
            print(f"    - {subj}: {cnt} 题")

    if examples:
        print("\n  典型清洗样本预览:")
        for subj, qid, old_s, new_s in examples[:5]:
            print(f"    [{subj}] {qid}")
            print(f"      清洗前: {repr(old_s)}")
            print(f"      清洗后: {repr(new_s)}")

    if not stmts:
        print("  ✅ Turso 数据库当前无残留题源标签，状态优良！")
        return

    print(f"\n  开始批量分批更新 Turso (共 {len(stmts)} 条更新，批次大小 100)...")
    batch_size = 100
    total_batches = (len(stmts) + batch_size - 1) // batch_size

    for b_idx in range(total_batches):
        chunk = stmts[b_idx * batch_size : (b_idx + 1) * batch_size]
        tw.exec_many(chunk, batch=len(chunk))
        processed = min((b_idx + 1) * batch_size, len(stmts))
        pct = processed / len(stmts) * 100
        print(f"    进度: [{processed}/{len(stmts)}] ({pct:.1f}%) 批次 {b_idx + 1}/{total_batches} 已提交...")

    print("  🎉 Turso 数据库全量题源标签清洗完毕！")


def main():
    t0 = time.time()
    print("=" * 65)
    print("🚀 启动全库全链路题干考情标签深度清洗与治理")
    print("=" * 65)
    clean_html_files()
    clean_jsonl_files()
    clean_turso_database()
    print(f"\n✅ 全部清洗任务圆满完成！总耗时: {time.time() - t0:.2f} 秒。")

if __name__ == "__main__":
    main()
