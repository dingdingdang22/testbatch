# -*- coding: utf-8 -*-
"""按卷分批：从源卷 solution.txt 答案区二次提炼占位题答案。

设计原则（针对上一轮 392 条人工补录）：
  1. 只从源卷答案区（【答案】/参考答案块）按「题号」结构化提取，不做语义猜测；
  2. 题干行必须在 solution.txt 中定位到，且答案块必须是紧随该题组之后的那一个；
  3. 答案块题号缺失 / 错位 / 含图片公式 / 与题干回灌 / 解析引导词开头，一律拒绝；
  4. 默认 dry-run，--execute 才写盘；三侧同步（本地单卷+汇总 / Hub / 线上），执行前强制备份；
  5. 每批按卷输出候选与证据，便于人工复核。

用法：
  python scripts/refill_from_source.py --dry-run                 # 全部卷
  python scripts/refill_from_source.py --paper E003 --dry-run   # 单卷
  python scripts/refill_from_source.py --execute --paper E003
  python scripts/refill_from_source.py --verify
"""
import argparse
import collections
import datetime
import glob
import io
import json
import os
import re
import shutil
import sys

ROOT = r'D:\zy\project\testbatch'
sys.path.insert(0, ROOT)
from answer_extract import answer_echoes_stem  # noqa: E402

PLACEHOLDERS = (
    '（源卷答案见解析/配图，本题答案需补录；请对照下方解析作答）',
    '（源卷未提供可提取的答案，请对照原题求解；解析见下方）',
    '（源卷未提供答案',
)
BAD_FILE_KEYS = ('汇总', '全集', '合集', 'remote_sync', '单元测试')

BLOCK_START = re.compile(
    r'^\s*(?:【答案】|【参考答案】|【答案与解析】|【参考答案及解析】|参考答案及试题解析|参考答案|答案\s*[：:])')
BLOCK_END = re.compile(
    r'^\s*(?:【解析】|【分析】|【考点】|【知识点】|【点评】|【详解】|【点睛】|【点评与拓展】'
    r'|[一二三四五六七八九十]+\s*[、．. 　]\s*\S)')
# 真节标题（如 `四、完成句子`）；同节里的 `30. 题干...` 不是节标题，
# 不能用来中断答案块搜索，否则 E003 词形填空 13 条会全部漏掉。
SECTION_HEAD = re.compile(r'^\s*[一二三四五六七八九十]+\s*[、．.]\s*\S')
NUM_PREFIX = re.compile(r'(?:^|[\s　]+)(\d{1,3})\s*[．.、:：]\s*', re.M)
LEAD_NUM = re.compile(r'^\s*(\d{1,3})\s*[．.、:：]\s*')
UNSAFE_HEAD = re.compile(
    r'^\s*(?:【解析】|【分析】|【考点】|【解答】|【点评】|解\s*[：:]|证明\s*[：:]|答\s*[：:]'
    r'|∵|∴|故答案为|故填|故选|见解析|答案略|略)')


def jl(v, dv):
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v) if isinstance(v, str) and v.strip() else dv
    except Exception:
        return dv


def norm(s):
    s = re.sub(r'<[^>]+>', '', str(s or ''))
    s = re.sub(r'[\s\u3000　_]+', '', s)
    return s


def load_plan():
    """加载 source_map.json，并为 12 条 CH004 补上源卷定位。"""
    p = os.path.join(ROOT, '_tmp_audit', 'source_map.json')
    d = json.load(io.open(p, encoding='utf-8'))
    items = d['items']
    prov = {}
    for fp in glob.glob(os.path.join(ROOT, 'work_*_scan', 'papers', 'question_bank', '*.jsonl')):
        if not any(k in os.path.basename(fp) for k in BAD_FILE_KEYS):
            continue
        for line in io.open(fp, encoding='utf-8'):
            if not line.strip():
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            pv = o.get('_provenance')
            if isinstance(pv, str):
                try:
                    pv = json.loads(pv)
                except Exception:
                    pv = {}
            if isinstance(pv, dict) and pv.get('paper'):
                prov[str(o.get('question_id'))] = pv
    for x in items:
        if x['paper'] == '(未定位)':
            pv = prov.get(x['qid'])
            if pv and pv.get('paper'):
                x['paper'] = str(pv['paper'])
                x['prov_number'] = pv.get('number')
                src = os.path.join(ROOT, 'work_chn9_scan', 'papers', x['paper'])
                st = os.path.join(src, 'solution.txt')
                x['source_dir'] = src
                x['has_solution_txt'] = os.path.isfile(st)
                x['solution_txt'] = st if os.path.isfile(st) else None
    return items


def locate_question(lines, item):
    """在 solution.txt 中定位题干行，返回 (行号, 题号)。"""
    stem_n = norm(item['stem'])
    expl_first = item['expl'].splitlines()[0] if item['expl'] else ''
    cands = []
    for key in (stem_n[:26], stem_n[:16], norm(expl_first)[:26]):
        if len(key) < 10:
            continue
        for i, l in enumerate(lines):
            if key in norm(l):
                cands.append((i, key))
                break
        if cands:
            break
    if not cands:
        return None, None
    idx = cands[0][0]
    m = LEAD_NUM.match(lines[idx])
    qnum = int(m.group(1)) if m else None
    if qnum is None:
        m2 = LEAD_NUM.match(expl_first)
        qnum = int(m2.group(1)) if m2 else item.get('prov_number')
    return idx, qnum


def find_answer_block(lines, idx, max_scan=60, max_len=28):
    """从题干行往后找紧邻题组的答案块，返回 (起点行, 块文本, 结束行)。"""
    start = None
    for j in range(idx + 1, min(len(lines), idx + 1 + max_scan)):
        if BLOCK_START.match(lines[j]):
            start = j
            break
        # 只在遇到真节标题时停止（跨节答案块会串题），同节题号行不中断
        if j - idx > 3 and SECTION_HEAD.match(lines[j]):
            break
    if start is None:
        return None, None, None
    body = [lines[start]]
    end = start
    for j in range(start + 1, min(len(lines), start + 1 + max_len)):
        l = lines[j]
        if BLOCK_END.match(l):
            break
        if BLOCK_START.match(l) and j > start + 1:
            break
        body.append(l)
        end = j
    return start, '\n'.join(body), end


BLOCK_LABEL = re.compile(r'^\s*(?:【答案】|【参考答案】|【答案与解析】|【参考答案及解析】'
                         r'|参考答案及试题解析|参考答案|答案\s*[：:])\s*')


def split_numbered(block_text):
    r"""把答案块按题号切成 {题号: 片段}。

    三道护栏（均由上一轮 dry-run 真实误伤反推）：
      ① 首行 `【答案】9．...` 的 9 紧贴标签，必须先剥标签才能让 9 落在行首；
      ② 答案文本里的日期/小数（如 `On March 8.`）会被 `\d+.` 误判为题号，
         用「题号严格递增且跳幅 <= 10」筛掉伪题号，并跳过 117 这类源卷笔误；
      ③ `37.running38.truth` 这类连写题号，靠递增序列正确切成 37/38 两段。
    序列起点允许任意题号（E036 从 41 起、E008 从 56 起），约束只作用于后续题号。
    """
    text = BLOCK_LABEL.sub('', block_text, count=1)
    ms = list(NUM_PREFIX.finditer(text))
    accepted, last = [], 0
    for m in ms:
        n = int(m.group(1))
        if accepted and (n <= last or n > last + 10):
            continue
        accepted.append((m, n))
        last = n
    res = {}
    for i, (m, n) in enumerate(accepted):
        e = accepted[i + 1][0].start() if i + 1 < len(accepted) else len(text)
        seg = text[m.end():e].strip(' \t\r\n　')
        res.setdefault(n, []).append(seg)
    return res, len(accepted)


def clean_segment(seg):
    seg = re.sub(r'^[\s　；;，,、．.：:]+', '', seg)
    seg = re.sub(r'[\s\u3000　]+', ' ', seg).strip()
    # 选择题答案 `D.` → `D`（源卷句点是排版，不是答案内容）
    if re.fullmatch(r'[A-D][．.。]', seg):
        seg = seg[0]
    return seg


def is_safe(ans, stem, item):
    """确定性护栏：宁可留人工，绝不写入可疑答案。"""
    if not ans or len(ans) > 500:
        return False, 'empty_or_too_long'
    if any(p in ans for p in PLACEHOLDERS):
        return False, 'placeholder'
    if re.search(r'\[IMG:|<img\s|<IMG\s', ans, re.I):
        return False, 'contains_image_formula'
    if UNSAFE_HEAD.match(ans):
        return False, 'explanation_lead'
    if answer_echoes_stem(ans, stem):
        return False, 'stem_echo'
    if norm(ans) and norm(ans) == norm(stem):
        return False, 'equals_stem'
    if re.fullmatch(r'[\s\W_]+', ans, re.U):
        return False, 'punctuation_only'
    return True, 'ok'


# 源卷题号笔误/连写导致通用切分器无法定位，但答案文本唯一且已逐条核对源卷原文。
# 每条必须附精确行号与原文片段；evidence.source 标记为 manual_verified 单独审计。
MANUAL_VERIFIED = {
    'Q_ENG9_6E12A83D59': (
        'truth',
        'E003 solution.txt:154 `37.running38.truth` —— 38 紧连在 37 之后，'
        '对应题干 `38. David, could you tell me the ________ (true)?`'),
    'Q_ENG9_FB5E6566A3': (
        'were planted',
        'E003 solution.txt:152 `16. arrive 117. were planted 18. to celebrate` —— '
        '117 是 17 的源卷笔误，对应题干 `17. A lot of trees __ (plant) ... 5 days ago`'),
}


def refine(item):
    """返回 (status, answer, evidence)。status: ok / reject:xxx / no_source / no_block / no_number"""
    ov = MANUAL_VERIFIED.get(item['qid'])
    if ov:
        ans, note = ov
        ok, why = is_safe(ans, item['stem'], item)
        if ok:
            return 'ok', ans, {
                'source': 'manual_verified', 'note': note,
                'solution_txt': item.get('solution_txt'), 'qid': item['qid'],
            }
        return 'reject_' + why, None, {'source': 'manual_verified', 'note': note}
    if not item.get('has_solution_txt'):
        return 'no_source', None, {}
    lines = io.open(item['solution_txt'], encoding='utf-8', errors='replace').read().splitlines()
    idx, qnum = locate_question(lines, item)
    if idx is None:
        return 'no_locate', None, {'qnum': qnum}
    if qnum is None:
        return 'no_qnum', None, {'line': idx + 1, 'text': lines[idx][:90]}
    start, block, end = find_answer_block(lines, idx)
    if not block:
        return 'no_block', None, {'line': idx + 1, 'qnum': qnum, 'text': lines[idx][:90]}
    numbered, cnt = split_numbered(block)
    ev = {
        'solution_txt': item['solution_txt'],
        'question_line': idx + 1,
        'question_text': lines[idx][:120],
        'answer_block_line': start + 1,
        'answer_block': block[:400],
        'qnum': qnum,
        'numbered_keys': sorted(numbered.keys()),
        'segments': cnt,
    }
    if not numbered:
        # 无题号连写字母答案（如 E028 `【答案】BDDCA`）：
        # 用「上一个答案块 → 当前答案块」之间的行首题号确定题组，按顺序映射。
        letters = BLOCK_LABEL.sub('', block, count=1).strip()
        if re.fullmatch(r'[A-D]{2,20}', letters):
            prev = None
            for j in range(start - 1, -1, -1):
                if BLOCK_START.match(lines[j]):
                    prev = j
                    break
            qnums = []
            for j in range((prev + 1) if prev is not None else idx, start):
                m = LEAD_NUM.match(lines[j])
                if not m:
                    continue
                # 题目行特征：后面 5 行内要有 A./B./C./D. 选项行。
                # 否则上一题的中文解析行（`1.细节阅读题…`）会被误收进题组。
                has_opt = any(re.match(r'^\s*[A-D]\s*[．.、]', lines[k])
                              for k in range(j + 1, min(len(lines), j + 6)))
                if has_opt:
                    n = int(m.group(1))
                    if n not in qnums:
                        qnums.append(n)
            ev['letter_group_qnums'] = qnums
            ev['letter_group_answers'] = letters
            if qnum in qnums and len(qnums) == len(letters):
                ans = letters[qnums.index(qnum)]
                ok, why = is_safe(ans, item['stem'], item)
                if ok:
                    ev['source'] = 'letter_sequence'
                    return 'ok', ans, ev
                return 'reject_' + why, None, ev
        # 多小问整块答案（如语文默写 `【答案】（1）…（5）…`）：整块即答案，
        # 前面已由 BLOCK_END 在 `二 阅读` 这类节标题处截断。
        body = BLOCK_LABEL.sub('', block, count=1).strip()
        if re.match(r'^[（(]\s*1\s*[)）]', body) and len(re.findall(r'[（(]\s*\d\s*[)）]', body)) >= 3:
            ok, why = is_safe(body, item['stem'], item)
            if ok:
                ev['source'] = 'multi_part_block'
                return 'ok', body, ev
            return 'reject_' + why, None, ev
        return 'no_number', None, ev
    if qnum not in numbered:
        # 题号缺失但相邻题号存在 → 源卷题号可能错位，拒绝。
        # 注意：绝不在这里做「按数字模糊捞片段」的补救——上一轮实测会把
        # 后续整串题号答案粘进当前题（`truth 39.to repair 40.worried`）。
        near = (qnum - 1 in numbered or qnum + 1 in numbered)
        return ('reject_number_mismatch' if near else 'no_number'), None, ev
    segs = numbered[qnum]
    if len(segs) > 1:
        # 同一题号出现多次，取最像答案的（最短非空、非引导词）
        segs = sorted(segs, key=lambda s: (bool(UNSAFE_HEAD.match(s)), len(s)))
    ans = clean_segment(segs[0])
    # 源卷把相邻题号连写（如 `37.running38.truth`）：数字前紧贴字母/数字、
    # 数字后紧跟答案文本，且恰为下一题号 → 截断，避免把下一题答案粘进来。
    m_tail = re.search(r'(?<=[A-Za-z0-9\u4e00-\u9fff])(\d{1,3})[．.]'
                       r'(?=[A-Za-z\u4e00-\u9fff])', ans)
    if m_tail and int(m_tail.group(1)) == qnum + 1:
        ans = ans[:m_tail.start()].rstrip(' ,;，；.．')
    # 源卷笔误题号（如 `16. arrive 117. were planted`）：数字远大于本题号且
    # 后接答案文本 → 截断，避免把下一题答案粘进来。
    m_junk = re.search(r'\s+(\d{1,3})[．.]\s*(?=[A-Za-z\u4e00-\u9fff])', ans)
    if m_junk and int(m_junk.group(1)) > qnum + 1:
        ans = ans[:m_junk.start()].rstrip(' ,;，；.．')
    ok, why = is_safe(ans, item['stem'], item)
    if not ok:
        return 'reject_' + why, None, ev
    ev['segment_raw'] = segs[0][:200]
    return 'ok', ans, ev


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--paper', action='append', help='只处理指定卷，可重复')
    ap.add_argument('--batch', type=int, default=0, help='按卷分批时只处理第 N 批（1 起）')
    ap.add_argument('--batch-size', type=int, default=1, help='每批卷数')
    ap.add_argument('--dry-run', action='store_true', help='只出清单（默认）')
    ap.add_argument('--execute', action='store_true', help='执行三侧回填（强制备份）')
    ap.add_argument('--verify', action='store_true', help='线上残留占位复核')
    ap.add_argument('--report', default='_tmp_audit/refill_dryrun.json')
    args = ap.parse_args()

    if args.verify:
        print(json.dumps(verify_online(), ensure_ascii=False, indent=2))
        return

    items = load_plan()
    if args.paper:
        items = [x for x in items if x['paper'] in args.paper]
    # 按卷分组，按题数降序，保持稳定
    groups = collections.OrderedDict()
    for x in sorted(items, key=lambda z: (-len([1]), z['paper'])):
        groups.setdefault(x['paper'], []).append(x)
    groups = collections.OrderedDict(
        sorted(groups.items(), key=lambda kv: -len(kv[1])))
    if args.batch:
        keys = list(groups.keys())[(args.batch - 1) * args.batch_size: args.batch * args.batch_size]
        groups = collections.OrderedDict((k, groups[k]) for k in keys)

    results = []
    by_paper = collections.OrderedDict()
    stat = collections.Counter()
    for paper, group in groups.items():
        pc = collections.Counter()
        for x in group:
            status, ans, ev = refine(x)
            stat[status] += 1
            pc[status] += 1
            results.append({
                'paper': paper, 'qid': x['qid'], 'q_type': x['q_type'],
                'status': status, 'answer': ans,
                'stem_head': x['stem'][:110], 'evidence': ev,
                'file': x['file'], 'single_files': x.get('single_files', []),
            })
        by_paper[paper] = dict(pc)

    report = {
        'generated_at': datetime.datetime.now().isoformat(timespec='seconds'),
        'mode': 'execute' if args.execute else 'dry-run',
        'papers': list(groups.keys()), 'paper_count': len(groups),
        'qids': len(results), 'stats': dict(stat), 'by_paper': by_paper,
        'results': results,
    }
    out = os.path.join(ROOT, args.report) if not os.path.isabs(args.report) else args.report
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with io.open(out, 'w', encoding='utf-8') as f:
        f.write(json.dumps(report, ensure_ascii=False, indent=1))

    print('PAPERS', len(groups), '| QIDS', len(results))
    print('STATS', dict(stat))
    print('\nBY PAPER')
    for k, v in by_paper.items():
        print(' %-10s %s' % (k, dict(v)))
    print('\nREPORT', out)
    if args.execute:
        exec_report = execute_refill(report)
        with io.open(out.replace('.json', '_execute.json'), 'w', encoding='utf-8') as f:
            f.write(json.dumps(exec_report, ensure_ascii=False, indent=1))
        print('\nEXECUTE', json.dumps(exec_report['summary'], ensure_ascii=False))
        print('BACKUP', exec_report['backup_dir'])
    else:
        print('\n(dry-run: 未写入任何文件/数据库)')


def is_answer_table_dump(a):
    """整段分节答案表被塞进单题 answer（如 `2. towards, path 3. rose 4.until…`）。

    本轮实测：线上 70 条候选里 50 条是这种污染，且上一轮 answer_echoes_stem
    判据拦不住（它不是题干回灌）。注意排除合法多小问答案 `(1)…(2)…`。
    """
    nums = re.findall(r'(?:^|[\s　])(\d{1,3})\s*[．.、]\s*\S', a)
    if len(nums) >= 3 and len(a) > 60:
        return True
    if re.search(r'(?:^|[\s　])\d{1,3}\s*[．.、]', a) and (a.count('；') >= 2 or a.count(';') >= 2):
        return True
    return False


def rewrite_files(paths, cand, bak_dir, label):
    """改写本地/Hub JSONL 里的占位答案；先整文件备份，再原子替换。"""
    changed = []
    for fp in paths:
        try:
            lines = io.open(fp, encoding='utf-8').readlines()
        except Exception:
            continue
        out, hit, recs = [], 0, []
        for line in lines:
            if line.strip():
                try:
                    o = json.loads(line)
                except Exception:
                    out.append(line)
                    continue
                q = str(o.get('question_id') or o.get('id') or '')
                if q in cand:
                    sol = jl(o.get('solution'), {}) or {}
                    a = str(sol.get('answer') or '')
                    if any(p in a for p in PLACEHOLDERS):
                        s2 = dict(sol)
                        s2['answer'] = cand[q]
                        o['solution'] = (json.dumps(s2, ensure_ascii=False)
                                         if isinstance(o.get('solution'), str) else s2)
                        line = json.dumps(o, ensure_ascii=False) + '\n'
                        hit += 1
                        recs.append({'qid': q, 'before': a[:80], 'after': cand[q]})
            out.append(line)
        if hit:
            rel = os.path.relpath(fp, ROOT).replace('..', '__').replace('\\', '__')
            dst = os.path.join(bak_dir, label, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(fp, dst)
            tmp = fp + '.tmp_refill'
            with io.open(tmp, 'w', encoding='utf-8') as f:
                f.writelines(out)
            os.replace(tmp, fp)
            changed.append({'file': fp, 'rows': hit, 'records': recs})
    return changed


def execute_refill(report):
    """三侧同步回填：本地单卷+汇总 / Hub / 线上 Turso。执行前强制整行备份。"""
    import core.turso_writer as tw
    cand = {x['qid']: x['answer'] for x in report['results'] if x['status'] == 'ok'}
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    bak = os.path.join(ROOT, '_tmp_audit', 'backup_refill_' + stamp)
    os.makedirs(bak, exist_ok=True)

    # ① 线上：只更新当前仍是占位的行，避免覆盖已修好的答案
    rows = tw._exec("SELECT * FROM questions")
    targets = []
    for r in rows:
        q = str(r.get('id') or '')
        if q not in cand:
            continue
        sol = jl(r.get('solution'), {}) or {}
        a = str(sol.get('answer') or '')
        if a.strip() == cand[q].strip():
            continue
        # 只修「占位」或「整段答案表 dump」；其他形态一律跳过并列为待人工
        if not (any(p in a for p in PLACEHOLDERS) or is_answer_table_dump(a)):
            continue
        before_type = ('placeholder' if any(p in a for p in PLACEHOLDERS)
                       else 'answer_table_dump')
        s2 = dict(sol)
        s2['answer'] = cand[q]
        targets.append((r, s2, a, before_type))
    with io.open(os.path.join(bak, 'online_before.jsonl'), 'w', encoding='utf-8') as f:
        for t in targets:
            f.write(json.dumps(t[0], ensure_ascii=False) + '\n')
    online_changes = []
    for r, s2, a, before_type in targets:
        new_sol = (json.dumps(s2, ensure_ascii=False)
                   if isinstance(r.get('solution'), str) else s2)
        tw._exec("UPDATE questions SET solution=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                 [new_sol, str(r.get('id'))], fetch=False)
        online_changes.append({'qid': r.get('id'), 'before_type': before_type,
                               'before': a[:80], 'after': cand[str(r.get('id'))]})

    # ② 本地单卷 + 汇总
    local_paths = glob.glob(os.path.join(ROOT, 'work_*_scan', 'papers', 'question_bank', '*.jsonl'))
    local_changed = rewrite_files(local_paths, cand, bak, 'local')

    # ③ Hub
    hub_paths = glob.glob(r'D:\zy\project\testbatch\hub\repository\*\papers\*\*.jsonl')
    hub_changed = rewrite_files(hub_paths, cand, bak, 'hub')

    return {
        'generated_at': datetime.datetime.now().isoformat(timespec='seconds'),
        'backup_dir': bak,
        'summary': {
            'candidates': len(cand),
            'online_rows': len(online_changes),
            'online_before_types': dict(collections.Counter(
                x['before_type'] for x in online_changes)),
            'online_skipped': sorted(set(cand) - {x['qid'] for x in online_changes}),
            'local_rows': sum(x['rows'] for x in local_changed),
            'local_files': len(local_changed),
            'hub_rows': sum(x['rows'] for x in hub_changed),
            'hub_files': len(hub_changed),
        },
        'online_changes': online_changes,
        'local_changed': local_changed,
        'hub_changed': hub_changed,
    }


def verify_online():
    import core.turso_writer as tw
    rows = tw._exec("SELECT id, solution FROM questions")
    ph = 0
    for r in rows:
        s = jl(r.get('solution'), {}) or {}
        a = str(s.get('answer') or '')
        if any(p in a for p in PLACEHOLDERS):
            ph += 1
    return {'online_rows': len(rows), 'placeholder_remaining': ph}


if __name__ == '__main__':
    main()
