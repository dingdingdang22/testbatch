# -*- coding: utf-8 -*-
"""CH004（语文9）12 条：从 orig.txt 重建题干骨架 + 答案归位，三侧一致。

背景（2026-11-11 实证）：
  work_chn9_scan/papers/CH004/ 四份源料（orig.txt / solution.txt /
  orig_stream.json / CH004.html）全部是同一份「九年级语文·参考答案」页，
  media/image1.png 为空白图，全库检索无试题卷正文。切题器把答案页的
  `N．（X分）答案正文` 当成了题干，于是：
      content.stem      = 答案正文
      solution.answer   = 人工补录占位
      solution.explanation = `N．答案正文` 伪解析
  且同一答案页被切过两次，产生两套 qid（本地汇总 12 条 + remote_sync/线上影子）。

因此「重建题干」的可证范围是：用 orig.txt 里真实存在的「题号 / 分值 /
所属板块」重建题目骨架（绝不编造题目问法），并把答案正文归位到
solution.answer。若不先换 stem 就回填答案，answer==stem 会被
answer_echoes_stem / qc_gate G4.11、G4.14 直接阻断。

用法：
  python scripts/rebuild_ch004.py --dry-run                 # 默认，只出清单
  python scripts/rebuild_ch004.py --execute                # 三侧写入（强制备份）
  python scripts/rebuild_ch004.py --verify                 # 三侧复核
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

PAPER_DIR = os.path.join(ROOT, 'work_chn9_scan', 'papers', 'CH004')
ORIG = os.path.join(PAPER_DIR, 'orig.txt')
REMAINING = os.path.join(ROOT, '_tmp_audit', 'refill_remaining.json')
HUB_GLOB = r'D:\zy\project\testbatch\hub\repository\*\papers\*\*.jsonl'
LOCAL_GLOB = os.path.join(ROOT, 'work_*_scan', 'papers', 'question_bank', '*.jsonl')

PLACEHOLDERS = (
    '（源卷答案见解析/配图，本题答案需补录；请对照下方解析作答）',
    '（源卷未提供可提取的答案，请对照原题求解；解析见下方）',
    '（源卷未提供答案',
)

SECTION = re.compile(r'^\s*([一二三四五六七八九十]+)\s*、\s*(.+?)\s*$')
SUBSECTION = re.compile(r'^\s*[（(]\s*([一二三四五六七八九十]+)\s*[)）]')
ITEM = re.compile(r'^\s*(\d{1,2})\s*[．.]\s*[（(]\s*(\d+)\s*分\s*[)）]\s*(.*)$')


def jl(v, dv):
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v) if isinstance(v, str) and v.strip() else dv
    except Exception:
        return dv


def norm(s):
    s = re.sub(r'<[^>]+>', '', str(s or ''))
    return re.sub(r'[\s\u3000　]+', '', s)


def squash(s):
    return re.sub(r'[\s\u3000　]+', ' ', str(s or '')).strip()


def parse_orig():
    """从 orig.txt 按题号提取答案正文 + 所属板块/分值/行号（唯一真源）。"""
    lines = io.open(ORIG, encoding='utf-8', errors='replace').read().splitlines()
    section, subsection, items = '', '', {}
    for i, line in enumerate(lines, 1):
        m = SECTION.match(line)
        if m and not ITEM.match(line):
            section = '%s、%s' % (m.group(1), m.group(2))
            subsection = ''
            continue
        m2 = SUBSECTION.match(line)
        if m2 and len(line.strip()) <= 12:
            subsection = '（%s）' % m2.group(1)
            continue
        m3 = ITEM.match(line)
        if not m3:
            continue
        n, score, body = int(m3.group(1)), int(m3.group(2)), squash(m3.group(3))
        if not body:
            continue  # 如 1．/5．：答案在后续分行，不在本轮 12 条内
        label = (section + subsection).strip()
        items.setdefault(n, []).append({
            'num': n, 'score': score, 'answer': body, 'section': label,
            'line': i, 'raw': line,
        })
    return items


def load_targets():
    """12 条清单：qid + 题号，题号用本地 _provenance.number 交叉验证。"""
    d = json.load(io.open(REMAINING, encoding='utf-8'))
    ch = [x for x in d['items'] if x.get('paper') == 'CH004']
    prov = {}
    for fp in glob.glob(LOCAL_GLOB):
        for line in io.open(fp, encoding='utf-8', errors='replace'):
            if not line.strip():
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            q = str(o.get('question_id') or '')
            pv = jl(o.get('_provenance'), {}) or {}
            if q and pv.get('paper') == 'CH004':
                prov[q] = pv.get('number')
    out = []
    for x in ch:
        qid = x['qid']
        n = (x.get('evidence') or {}).get('qnum')
        pn = prov.get(qid)
        if n is None:
            n = pn
        out.append({'qid': qid, 'num': n, 'prov_number': pn,
                    'match': (pn is None or pn == n),
                    'status': x.get('status'), 'reason': x.get('reason')})
    return out


def new_stem(it):
    return ('第%d题（%d分）｜%s｜源卷仅提供参考答案页，试题正文缺失，'
            '请对照原试卷第%d题作答。' % (it['num'], it['score'], it['section'], it['num']))


def is_placeholder(a):
    return not a or any(p in a for p in PLACEHOLDERS)


def fingerprint_ok(stem, ans):
    """影子记录识别：题干以该题答案正文开头（归一化后取前 24 字）。"""
    a, s = norm(ans), norm(stem)
    if not a or not s:
        return False
    key = a[:24]
    return s.startswith(key)


def scan_records(orig_items, targets):
    """扫描三侧，按答案正文指纹收拢所有「答案正文当题干」的记录。"""
    wanted = {}
    for t in targets:
        n = t['num']
        its = orig_items.get(n) or []
        if len(its) != 1:
            raise SystemExit('题号 %s 在 orig.txt 命中 %d 条，拒绝执行' % (n, len(its)))
        wanted[n] = its[0]
    by_num = collections.defaultdict(lambda: collections.defaultdict(list))

    def consider(side, fp, qid, o, where):
        content = jl(o.get('content'), {}) or {}
        stem = content.get('stem', '') if isinstance(content, dict) else ''
        for n, it in wanted.items():
            if not fingerprint_ok(stem, it['answer']):
                continue
            sol = jl(o.get('solution'), {}) or {}
            a = str(sol.get('answer') or '')
            if is_placeholder(a):
                mode = 'refill_answer_and_stem'
            elif norm(a) and norm(a)[:24] == norm(it['answer'])[:24]:
                mode = 'rebuild_stem_only'
            else:
                mode = 'skip_answer_not_placeholder'
            by_num[n][side].append({
                'qid': qid, 'file': fp, 'where': where, 'mode': mode,
                'stem_before': squash(stem)[:160], 'answer_before': squash(a)[:160],
                'primary': qid in {t['qid'] for t in targets},
            })
            break

    for fp in glob.glob(LOCAL_GLOB):
        for ln, line in enumerate(io.open(fp, encoding='utf-8', errors='replace'), 1):
            if not line.strip():
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            consider('local', fp, str(o.get('question_id') or o.get('id') or ''), o, 'line %d' % ln)

    for fp in glob.glob(HUB_GLOB):
        for ln, line in enumerate(io.open(fp, encoding='utf-8', errors='replace'), 1):
            if not line.strip():
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            consider('hub', fp, str(o.get('question_id') or o.get('id') or ''), o, 'line %d' % ln)

    import core.turso_writer as tw
    rows = tw._exec('SELECT * FROM questions')
    for r in rows:
        consider('online', '(turso questions)', str(r.get('id') or ''), r, 'id=%s' % r.get('id'))
    return wanted, by_num


def build_plan(wanted, by_num, targets):
    plan = []
    for n in sorted(wanted):
        it = wanted[n]
        stem = new_stem(it)
        ans = it['answer']
        echo = answer_echoes_stem(ans, stem)
        recs = []
        for side, rs in by_num[n].items():
            for r in rs:
                d = dict(r)
                d['side'] = side
                d['action'] = ('write' if r['mode'] in
                               ('refill_answer_and_stem', 'rebuild_stem_only') else 'skip')
                recs.append(d)
        plan.append({
            'num': n, 'score': it['score'], 'section': it['section'],
            'orig_line': it['line'], 'orig_raw': it['raw'][:200],
            'answer': ans, 'new_stem': stem,
            'answer_echoes_stem': echo,
            'primary_qids': [t['qid'] for t in targets if t['num'] == n],
            'records': recs,
        })
    return plan


def guard(plan, targets):
    """硬护栏：任一不满足即拒绝 execute。"""
    errs = []
    primary = {t['qid'] for t in targets}
    seen = set()
    for p in plan:
        if p['answer_echoes_stem']:
            errs.append('Q%s 新答案回灌新题干' % p['num'])
        if not p['answer'] or len(p['answer']) > 500:
            errs.append('Q%s 答案长度异常' % p['num'])
        if re.search(r'\[IMG:|<img\s', p['answer'], re.I):
            errs.append('Q%s 答案含图片/公式' % p['num'])
        for r in p['records']:
            seen.add(r['qid'])
            if r['side'] == 'online' and r['mode'] == 'skip_answer_not_placeholder':
                errs.append('Q%s 线上 %s 答案非占位且非同源，需人工' % (p['num'], r['qid']))
    miss = primary - seen
    if miss:
        errs.append('主清单 qid 未在三侧出现：%s' % sorted(miss))
    for t in targets:
        if not t['match']:
            errs.append('%s 题号不一致 evidence=%s provenance=%s'
                        % (t['qid'], t['num'], t['prov_number']))
    return errs


def rewrite_files(paths, changes, bak_dir, label):
    """按 qid 改 content.stem / solution.answer；整文件备份后原子替换。"""
    changed = []
    for fp in paths:
        targets = changes.get(os.path.normcase(os.path.abspath(fp)))
        if not targets:
            continue
        lines = io.open(fp, encoding='utf-8', errors='replace').readlines()
        out, recs = [], []
        for line in lines:
            if line.strip():
                try:
                    o = json.loads(line)
                except Exception:
                    out.append(line)
                    continue
                q = str(o.get('question_id') or o.get('id') or '')
                if q in targets:
                    t = targets[q]
                    content = jl(o.get('content'), {}) or {}
                    sol = jl(o.get('solution'), {}) or {}
                    was_str_c = isinstance(o.get('content'), str)
                    was_str_s = isinstance(o.get('solution'), str)
                    c2, s2 = dict(content), dict(sol)
                    before = {'stem': squash(c2.get('stem'))[:100],
                              'answer': squash(s2.get('answer'))[:100]}
                    c2['stem'] = t['stem']
                    if t['mode'] == 'refill_answer_and_stem':
                        s2['answer'] = t['answer']
                    o['content'] = json.dumps(c2, ensure_ascii=False) if was_str_c else c2
                    o['solution'] = json.dumps(s2, ensure_ascii=False) if was_str_s else s2
                    line = json.dumps(o, ensure_ascii=False) + '\n'
                    recs.append({'qid': q, 'mode': t['mode'],
                                 'before': before, 'after_stem': t['stem'],
                                 'after_answer': t['answer']})
            out.append(line)
        if not recs:
            continue
        rel = os.path.relpath(fp, ROOT).replace('..', '__').replace('\\', '__')
        dst = os.path.join(bak_dir, label, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(fp, dst)
        tmp = fp + '.tmp_ch004'
        with io.open(tmp, 'w', encoding='utf-8') as f:
            f.writelines(out)
        os.replace(tmp, fp)
        changed.append({'file': fp, 'rows': len(recs), 'records': recs})
    return changed


def execute(plan):
    import core.turso_writer as tw
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    bak = os.path.join(ROOT, '_tmp_audit', 'backup_ch004_' + stamp)
    os.makedirs(bak, exist_ok=True)

    # ① 本地 + Hub 的按文件变更表
    changes = collections.defaultdict(dict)
    online = []
    for p in plan:
        for r in p['records']:
            if r['action'] != 'write':
                continue
            if r['side'] == 'online':
                online.append((p, r))
            else:
                changes[os.path.normcase(os.path.abspath(r['file']))][r['qid']] = {
                    'stem': p['new_stem'], 'answer': p['answer'], 'mode': r['mode']}
    local_changed = rewrite_files(glob.glob(LOCAL_GLOB), changes, bak, 'local')
    hub_changed = rewrite_files(glob.glob(HUB_GLOB), changes, bak, 'hub')

    # ② 线上：逐条参数化 UPDATE，执行前整行备份
    rows = tw._exec('SELECT * FROM questions')
    by_id = {str(r.get('id')): r for r in rows}
    before_lines, online_changes = [], []
    for p, r in online:
        q = r['qid']
        old = by_id.get(q)
        if old is None:
            continue
        before_lines.append(json.dumps(old, ensure_ascii=False))
        content = jl(old.get('content'), {}) or {}
        sol = jl(old.get('solution'), {}) or {}
        c2, s2 = dict(content), dict(sol)
        c2['stem'] = p['new_stem']
        if r['mode'] == 'refill_answer_and_stem':
            s2['answer'] = p['answer']
        nc = json.dumps(c2, ensure_ascii=False) if isinstance(old.get('content'), str) else c2
        ns = json.dumps(s2, ensure_ascii=False) if isinstance(old.get('solution'), str) else s2
        tw._exec('UPDATE questions SET content=?, solution=?, '
                 'updated_at=CURRENT_TIMESTAMP WHERE id=?', [nc, ns, q], fetch=False)
        online_changes.append({'qid': q, 'num': p['num'], 'mode': r['mode'],
                               'before_stem': r['stem_before'],
                               'before_answer': r['answer_before'],
                               'after_answer': p['answer']})
    with io.open(os.path.join(bak, 'online_before.jsonl'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(before_lines) + ('\n' if before_lines else ''))

    return {
        'generated_at': datetime.datetime.now().isoformat(timespec='seconds'),
        'backup_dir': bak,
        'summary': {
            'questions': len(plan),
            'online_rows': len(online_changes),
            'online_modes': dict(collections.Counter(x['mode'] for x in online_changes)),
            'local_rows': sum(x['rows'] for x in local_changed),
            'local_files': len(local_changed),
            'hub_rows': sum(x['rows'] for x in hub_changed),
            'hub_files': len(hub_changed),
        },
        'online_changes': online_changes,
        'local_changed': local_changed,
        'hub_changed': hub_changed,
    }


def verify(plan):
    """三侧复核：占位残留、答案与 orig 一致、题干骨架、回灌。"""
    import core.turso_writer as tw
    want = {}
    for p in plan:
        for r in p['records']:
            if r['action'] == 'write':
                want[r['qid']] = p
    rows = tw._exec('SELECT id, content, solution FROM questions')
    stat = collections.Counter()
    bad = []
    for r in rows:
        q = str(r.get('id') or '')
        if q not in want:
            continue
        p = want[q]
        c = jl(r.get('content'), {}) or {}
        s = jl(r.get('solution'), {}) or {}
        stem, ans = str(c.get('stem') or ''), str(s.get('answer') or '')
        stat['online_checked'] += 1
        if stem != p['new_stem']:
            bad.append((q, 'stem_mismatch', stem[:60]))
        if norm(ans) != norm(p['answer']):
            bad.append((q, 'answer_mismatch', ans[:60]))
        if is_placeholder(ans):
            bad.append((q, 'placeholder_remaining', ans[:60]))
        if answer_echoes_stem(ans, stem):
            bad.append((q, 'stem_echo', ans[:60]))
    # 本地 / Hub 占位残留
    for label, paths in (('local', glob.glob(LOCAL_GLOB)), ('hub', glob.glob(HUB_GLOB))):
        for fp in paths:
            for line in io.open(fp, encoding='utf-8', errors='replace'):
                if not line.strip():
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                q = str(o.get('question_id') or o.get('id') or '')
                if q not in want:
                    continue
                s = jl(o.get('solution'), {}) or {}
                c = jl(o.get('content'), {}) or {}
                stat[label + '_checked'] += 1
                if is_placeholder(str(s.get('answer') or '')):
                    bad.append((q, label + '_placeholder', ''))
                if str(c.get('stem') or '') != want[q]['new_stem']:
                    bad.append((q, label + '_stem_mismatch', ''))
    return {'stat': dict(stat), 'bad': bad[:50], 'bad_count': len(bad),
            'ok': len(bad) == 0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--execute', action='store_true')
    ap.add_argument('--verify', action='store_true')
    ap.add_argument('--report', default='_tmp_audit/ch004_rebuild.json')
    args = ap.parse_args()

    orig_items = parse_orig()
    targets = load_targets()
    wanted, by_num = scan_records(orig_items, targets)
    plan = build_plan(wanted, by_num, targets)
    errs = guard(plan, targets)

    report = {
        'generated_at': datetime.datetime.now().isoformat(timespec='seconds'),
        'source_of_truth': ORIG,
        'fact': 'CH004 源卷四份文件均为参考答案页，media/image1.png 为空白图，'
                '全库无试题卷正文；题干只能按「题号/分值/板块」重建骨架，不编造题目问法。',
        'targets': targets,
        'guards': {'errors': errs, 'pass': not errs},
        'summary': {
            'questions': len(plan),
            'records_by_side': dict(collections.Counter(
                r['side'] for p in plan for r in p['records'])),
            'records_by_mode': dict(collections.Counter(
                r['mode'] for p in plan for r in p['records'])),
            'primary_qids_present': len({t['qid'] for t in targets} &
                                        {r['qid'] for p in plan for r in p['records']}),
        },
        'questions': [{
            'num': p['num'], 'score': p['score'], 'section': p['section'],
            'orig_line': p['orig_line'], 'orig_raw': p['orig_raw'],
            'new_stem': p['new_stem'], 'answer': p['answer'],
            'answer_echoes_stem': p['answer_echoes_stem'],
            'primary_qids': p['primary_qids'],
            'records': p['records'],
        } for p in plan],
    }
    out = args.report if os.path.isabs(args.report) else os.path.join(ROOT, args.report)
    os.makedirs(os.path.dirname(out), exist_ok=True)

    if args.verify:
        report['verify'] = verify(plan)
    elif args.execute:
        if errs:
            report['execute'] = {'blocked': True, 'errors': errs}
        else:
            report['execute'] = execute(plan)
            report['verify'] = verify(plan)
    else:
        report['mode'] = 'dry-run'

    with io.open(out, 'w', encoding='utf-8') as f:
        f.write(json.dumps(report, ensure_ascii=False, indent=1))

    print('QUESTIONS', len(plan), '| GUARD', 'PASS' if not errs else 'FAIL')
    if errs:
        for e in errs:
            print('  !', e)
    print('SUMMARY', json.dumps(report['summary'], ensure_ascii=False))
    print('\n%-4s %-6s %-34s %s' % ('NUM', 'LINE', 'SECTION', 'ANSWER'))
    for p in plan:
        print('%-4d %-6d %-34s %s' % (p['num'], p['orig_line'], p['section'][:32],
                                       squash(p['answer'])[:70]))
    if 'verify' in report:
        print('\nVERIFY', json.dumps(report['verify'], ensure_ascii=False)[:900])
    if 'execute' in report:
        ex = report['execute']
        print('\nEXECUTE', json.dumps(ex.get('summary', ex), ensure_ascii=False))
        print('BACKUP', ex.get('backup_dir', '(blocked)'))
    else:
        print('\n(dry-run: 未写入任何文件/数据库)')
    print('REPORT', out)


if __name__ == '__main__':
    main()
