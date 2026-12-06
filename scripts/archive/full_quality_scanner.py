# -*- coding: utf-8 -*-
"""
D:\zy\project\testbatch\scripts\full_quality_scanner.py
全量本地题库自动化质量扫描引擎
基于最新的 G1~G12 质控闸门标准执行逐题核验，统计总题数、合格数、未通过数及通过率，
输出结构化质检数据与明细清单。
"""
import os
import sys
import json
import re
import time
from collections import Counter, defaultdict
from typing import Dict, List, Any, Tuple

# 引入核心质量门禁
sys.path.insert(0, r"D:\zy\project\testbatch")
from core import qc_gate
from core.score_cleaner import has_score_annotation

def get_all_paper_targets() -> Dict[str, Dict[str, str]]:
    """收集全学科 283 套独立试卷的真源题库文件与对应媒体目录"""
    work_dirs = {
        '化学': r'D:\zy\project\testbatch\work_chem9_scan',
        '数学': r'D:\zy\project\testbatch\work_math9_scan',
        '物理': r'D:\zy\project\testbatch\work_phys9_scan',
        '语文': r'D:\zy\project\testbatch\work_chn9_scan',
        '英语': r'D:\zy\project\testbatch\work_eng9_scan',
    }
    repo_root = r'D:\zy\project\testbatch\hub\repository'

    all_papers = {}

    # 1. 扫描工作区
    for subj, wdir in work_dirs.items():
        qb = os.path.join(wdir, 'papers', 'question_bank')
        if os.path.isdir(qb):
            for fn in sorted(os.listdir(qb)):
                if not fn.endswith('.jsonl') or '全量汇总' in fn or '汇总' in fn:
                    continue
                m = re.search(r'([A-Z]{1,3}\d+)', fn)
                if m:
                    pid = m.group(1)
                    fp = os.path.join(qb, fn)
                    mdir = os.path.join(wdir, 'papers', pid)
                    all_papers[pid] = {
                        'subject': subj,
                        'paper_id': pid,
                        'file_path': fp,
                        'media_dir': mdir,
                        'source': 'work'
                    }

    # 2. 补齐 repository 独有试卷
    for subj in os.listdir(repo_root):
        sdir = os.path.join(repo_root, subj, 'papers')
        if os.path.isdir(sdir):
            for pid in sorted(os.listdir(sdir)):
                pdir = os.path.join(sdir, pid)
                if os.path.isdir(pdir):
                    for fn in os.listdir(pdir):
                        if fn.endswith('.jsonl') and not fn.endswith('.bak') and 'bak' not in fn:
                            if pid not in all_papers:
                                all_papers[pid] = {
                                    'subject': subj,
                                    'paper_id': pid,
                                    'file_path': os.path.join(pdir, fn),
                                    'media_dir': pdir,
                                    'source': 'repo'
                                }

    return all_papers

def run_full_scan():
    start_time = time.time()
    targets = get_all_paper_targets()
    print(f"[*] 启动全量本地题库自动化质量扫描，覆盖 {len(targets)} 套独立试卷...")

    # 统计容器
    total_questions = 0
    passed_questions = 0
    failed_questions = 0

    subj_stats = defaultdict(lambda: {
        'total': 0, 'passed': 0, 'failed': 0,
        'gate_hits': Counter(), 'failed_items': []
    })

    gate_totals = Counter()
    all_failed_items = []
    seen_qids = set()
    duplicate_qids = set()

    for pid, info in sorted(targets.items()):
        subj = info['subject']
        fp = info['file_path']
        mdir = info['media_dir']

        paper_report = qc_gate.GateReport(subject=subj, subject_dir=os.path.dirname(fp))
        paper_report.files.append(os.path.basename(fp))

        with open(fp, 'r', encoding='utf-8') as f:
            for line_idx, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except Exception as e:
                    item_info = {
                        'question_id': f"{pid}#L{line_idx}",
                        'paper_id': pid,
                        'number': line_idx,
                        'subject': subj,
                        'q_type': 'unknown',
                        'stem_snippet': 'JSON解析异常',
                        'violations': [('G9', f'JSON解析失败: {str(e)}')]
                    }
                    total_questions += 1
                    failed_questions += 1
                    subj_stats[subj]['total'] += 1
                    subj_stats[subj]['failed'] += 1
                    subj_stats[subj]['gate_hits']['G9'] += 1
                    gate_totals['G9'] += 1
                    subj_stats[subj]['failed_items'].append(item_info)
                    all_failed_items.append(item_info)
                    continue

                total_questions += 1
                subj_stats[subj]['total'] += 1

                qid = rec.get("question_id", "")
                q_num = rec.get("_provenance", {}).get("number", line_idx)
                q_type = rec.get("q_type", "unknown")
                stem = rec.get("content", {}).get("stem", "")
                stem_clean = re.sub(r'<[^>]+>', '', stem).strip()
                stem_snippet = (stem_clean[:60] + "...") if len(stem_clean) > 60 else stem_clean

                # 为本题创建独立的微型检查报告
                item_report = qc_gate.GateReport(subject=subj, subject_dir=os.path.dirname(fp))
                where_tag = f"{pid}/#{q_num}"

                # G6 检查全局重复
                if not qid:
                    item_report.hit("G6", where_tag, "question_id 为空")
                elif qid in seen_qids:
                    item_report.hit("G6", where_tag, f"question_id 全库重复: {qid}")
                    duplicate_qids.add(qid)
                else:
                    seen_qids.add(qid)

                # 调用底层 qc_gate 的全项质检
                qc_gate.check_record(rec, mdir, where_tag, item_report, phase="local", subject=subj)
                qc_gate.check_answer_consistency(rec, where_tag, item_report)

                # 收集本题阻断项 (BLOCKING)
                blocking_violations = []
                for _, gate, detail in item_report.fatal:
                    clean_detail = detail.split(" → ", 1)[-1] if " → " in detail else detail
                    blocking_violations.append((gate, clean_detail))
                    subj_stats[subj]['gate_hits'][gate] += 1
                    gate_totals[gate] += 1

                if blocking_violations:
                    failed_questions += 1
                    subj_stats[subj]['failed'] += 1
                    item_data = {
                        'question_id': qid or f"{pid}#{q_num}",
                        'paper_id': pid,
                        'number': q_num,
                        'subject': subj,
                        'q_type': q_type,
                        'stem_snippet': stem_snippet,
                        'violations': blocking_violations
                    }
                    subj_stats[subj]['failed_items'].append(item_data)
                    all_failed_items.append(item_data)
                else:
                    passed_questions += 1
                    subj_stats[subj]['passed'] += 1

    duration = time.time() - start_time
    pass_rate = (passed_questions / total_questions * 100) if total_questions else 0.0

    result_summary = {
        'scan_time': time.strftime("%Y-%m-%d %H:%M:%S"),
        'duration_seconds': round(duration, 2),
        'total_papers': len(targets),
        'total_questions': total_questions,
        'passed_questions': passed_questions,
        'failed_questions': failed_questions,
        'pass_rate_pct': round(pass_rate, 2),
        'gate_totals': dict(gate_totals),
        'subject_statistics': {},
        'failed_items_count': len(all_failed_items),
        'all_failed_items': all_failed_items
    }

    for s, data in sorted(subj_stats.items()):
        s_rate = (data['passed'] / data['total'] * 100) if data['total'] else 0.0
        result_summary['subject_statistics'][s] = {
            'total': data['total'],
            'passed': data['passed'],
            'failed': data['failed'],
            'pass_rate_pct': round(s_rate, 2),
            'gate_hits': dict(data['gate_hits']),
            'failed_count': len(data['failed_items'])
        }

    out_json = r"D:\zy\project\testbatch\scripts\full_scan_result.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(result_summary, f, ensure_ascii=False, indent=2)

    print(f"\n[+] 全量质检扫描完成！耗时: {duration:.2f}s")
    print(f"    总题数: {total_questions} | 合格: {passed_questions} | 未通过: {failed_questions} | 通过率: {pass_rate:.2f}%")
    print(f"    扫描结果已落盘至: {out_json}")

    return result_summary

if __name__ == "__main__":
    run_full_scan()
