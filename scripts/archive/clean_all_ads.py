# -*- coding: utf-8 -*-
"""
scripts/clean_all_ads.py
全库全链路广告清洗与题干/选项/解析净化脚本。
涵盖范围：
1. 本地所有 HTML 预览文件 (work_*_scan/papers/**/*.html 与 test2/repository/**/*.html)
2. 本地所有 JSONL 题库文件 (work_*_scan/papers/question_bank/*.jsonl 与 test2/incoming, test2/repository)
3. 线上 Turso 数据库全量 14,889 题 (content.stem, content.options, solution.explanation, solution.answer)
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

from core.ad_filter_module import clean_ad_text
from core.score_cleaner import clean_stem, clean_option
import core.turso_writer as tw

def clean_html_files():
    print("\n" + "=" * 65)
    print(" [1/3] 开始全量扫描与清洗本地所有 HTML 预览文件中的广告...")
    print("=" * 65)
    scan_dirs = [
        os.path.join(_ROOT, "work_phys9_scan", "papers"),
        os.path.join(_ROOT, "work_chem9_scan", "papers"),
        os.path.join(_ROOT, "work_math9_scan", "papers"),
        r"D:\zy\project\testbatch\hub\repository",
    ]
    html_count = 0
    cleaned_html_count = 0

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
                        
                        modified = False

                        # 1. 清洗 options 中的广告
                        def _repl_opt(m):
                            nonlocal modified
                            raw = m.group(1)
                            cln = clean_ad_text(raw)
                            if cln != raw:
                                modified = True
                                return f'<div class="opt">{cln}</div>'
                            return m.group(0)

                        new_content = re.sub(r'<div class="opt">([\s\S]*?)</div>', _repl_opt, content)

                        # 2. 清洗 qstem 中的广告与 M162 Q4 遗留
                        def _repl_stem(m):
                            nonlocal modified
                            raw = m.group(1)
                            cln = clean_ad_text(raw)
                            if "image5.png" in cln and "ABCD" in cln:
                                cln = re.sub(r'<img[^>]*image5\.png[^>]*>', '▱', cln)
                            if cln != raw:
                                modified = True
                                return f'<div class="qstem">{cln}</div>'
                            return m.group(0)

                        new_content = re.sub(r'<div class="qstem">([\s\S]*?)</div>', _repl_stem, new_content)

                        if modified:
                            with open(fp, "w", encoding="utf-8") as f:
                                f.write(new_content)
                            cleaned_html_count += 1
                    except Exception as e:
                        print(f"  [warn] 清洗 HTML 失败 {fp}: {e}")

    print(f"  HTML 扫描完成：共扫描 {html_count} 份 HTML，成功清洗 {cleaned_html_count} 份文件！")


def clean_jsonl_files():
    print("\n" + "=" * 65)
    print(" [2/3] 开始全量扫描与清洗本地所有 JSONL 题库文件中的广告...")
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
                            rec_mod = False
                            c = rec.get("content")
                            if isinstance(c, dict):
                                # 1. 清洗 options
                                opts = c.get("options")
                                if isinstance(opts, list):
                                    new_opts = [clean_option(o) for o in opts]
                                    if new_opts != opts:
                                        c["options"] = new_opts
                                        rec_mod = True
                                # 2. 清洗 stem
                                stem = c.get("stem")
                                if isinstance(stem, str):
                                    new_stem = clean_stem(stem)
                                    if "image5.png" in new_stem and "ABCD" in new_stem:
                                        new_stem = re.sub(r'<img[^>]*image5\.png[^>]*>', '▱', new_stem)
                                        rec_mod = True
                                    if new_stem != stem:
                                        c["stem"] = new_stem
                                        rec_mod = True
                                rec["content"] = c

                            # 3. 清洗 solution
                            s = rec.get("solution")
                            if isinstance(s, dict):
                                for k in ("explanation", "answer"):
                                    val = s.get(k)
                                    if isinstance(val, str):
                                        new_val = clean_ad_text(val)
                                        if new_val != val:
                                            s[k] = new_val
                                            rec_mod = True
                                rec["solution"] = s

                            # 4. 针对 Q_MATH9_9C94533B36 的特殊净化
                            if rec.get("question_id") == "Q_MATH9_9C94533B36":
                                rec["content"]["stem"] = "如图，▱ABCD中，△AOD可以看作是由下列哪个三角形旋转而得到的（　　）"
                                rec["content"]["svg_diagram"] = "https://test.zyddff.top/diagrams/math9_m162/Q_MATH9_9C94533B36_image6.png"
                                rec["solution"]["explanation"] = "【答案】B\n【解析】在▱ABCD中，对角线AC与BD相交于点O。根据中心对称的性质，点A与点C关于点O成中心对称，点D与点B关于点O成中心对称，所以△AOD可以看作是由△COB绕点O旋转180°得到的。故选B。"
                                rec_mod = True

                            if rec_mod:
                                modified = True
                                cleaned_records_total += 1
                            new_lines.append(json.dumps(rec, ensure_ascii=False) + "\n")
                        if modified:
                            with open(fp, "w", encoding="utf-8") as f:
                                f.writelines(new_lines)
                            cleaned_jsonl_count += 1
                    except Exception as e:
                        print(f"  [warn] 清洗 JSONL 失败 {fp}: {e}")

    print(f"  JSONL 扫描完成：共扫描 {jsonl_count} 份题库，成功清洗 {cleaned_jsonl_count} 份文件，累计清除 {cleaned_records_total} 条试题广告！")


def clean_turso_database():
    print("\n" + "=" * 65)
    print(" [3/3] 开始全量拉取并清洗 Turso 数据库题干/选项/解析广告...")
    print("=" * 65)
    rows = tw._exec("SELECT id, subject, content, solution FROM questions")
    total_db = len(rows)
    print(f"  Turso 数据库在线试题总数: {total_db} 题")

    stmts = []
    subject_counts = defaultdict(int)
    examples = []

    for r in rows:
        qid = r["id"]
        subj = r.get("subject", "未知")
        c = r.get("content")
        s = r.get("solution")
        if isinstance(c, str):
            try: c = json.loads(c)
            except Exception: continue
        if isinstance(s, str):
            try: s = json.loads(s)
            except Exception: s = {}

        mod = False

        # 特殊修正 Q_MATH9_9C94533B36
        if qid == "Q_MATH9_9C94533B36":
            c["stem"] = "如图，▱ABCD中，△AOD可以看作是由下列哪个三角形旋转而得到的（　　）"
            c["svg_diagram"] = "https://test.zyddff.top/diagrams/math9_m162/Q_MATH9_9C94533B36_image6.png"
            s["explanation"] = "【答案】B\n【解析】在▱ABCD中，对角线AC与BD相交于点O。根据中心对称的性质，点A与点C关于点O成中心对称，点D与点B关于点O成中心对称，所以△AOD可以看作是由△COB绕点O旋转180°得到的。故选B。"
            mod = True
            examples.append((subj, qid, "Q_MATH9_9C94533B36 题干与几何配图剥离修正", c["stem"]))

        # 清洗 options
        if isinstance(c, dict) and "options" in c and isinstance(c["options"], list):
            new_opts = [clean_option(o) for o in c["options"]]
            if new_opts != c["options"]:
                if len(examples) < 10:
                    examples.append((subj, qid, str(c["options"]), str(new_opts)))
                c["options"] = new_opts
                mod = True

        # 清洗 stem
        if isinstance(c, dict) and "stem" in c and isinstance(c["stem"], str):
            new_stem = clean_stem(c["stem"])
            if "image5.png" in new_stem and "ABCD" in new_stem:
                new_stem = re.sub(r'<img[^>]*image5\.png[^>]*>', '▱', new_stem)
                mod = True
            if new_stem != c["stem"]:
                if len(examples) < 10:
                    examples.append((subj, qid, c["stem"][:45], new_stem[:45]))
                c["stem"] = new_stem
                mod = True

        # 清洗 solution
        if isinstance(s, dict):
            for k in ("explanation", "answer"):
                val = s.get(k)
                if isinstance(val, str):
                    new_val = clean_ad_text(val)
                    if new_val != val:
                        s[k] = new_val
                        mod = True

        if mod:
            subject_counts[subj] += 1
            new_c_json = json.dumps(c, ensure_ascii=False)
            new_s_json = json.dumps(s, ensure_ascii=False)
            stmts.append({
                "q": "UPDATE questions SET content = ?, solution = ? WHERE id = ?",
                "params": [new_c_json, new_s_json, qid]
            })

    print(f"  Turso 扫描完成：共发现 {len(stmts)} 道试题包含广告/格式缺陷需要清洗。")
    if subject_counts:
        print("  分学科分布:")
        for subj, cnt in sorted(subject_counts.items(), key=lambda x: -x[1]):
            print(f"    - {subj}: {cnt} 题")

    if examples:
        print("\n  典型清洗样本预览:")
        for subj, qid, old_s, new_s in examples[:6]:
            print(f"    [{subj}] {qid}")
            print(f"      清洗前: {repr(old_s)}")
            print(f"      清洗后: {repr(new_s)}")

    if not stmts:
        print("  ✅ Turso 数据库当前无残留广告，状态全绿！")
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

    print("  🎉 Turso 数据库全量广告清洗完毕！")


def main():
    t0 = time.time()
    print("=" * 65)
    print("🚀 启动全库全链路广告清洗与题干/选项/解析净化")
    print("=" * 65)
    clean_html_files()
    clean_jsonl_files()
    clean_turso_database()
    print(f"\n✅ 全部清洗任务圆满完成！总耗时: {time.time() - t0:.2f} 秒。")

if __name__ == "__main__":
    main()
