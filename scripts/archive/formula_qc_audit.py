# -*- coding: utf-8 -*-
"""数学段公式级抽检（发布版）：回译公式图 + 判据校验 + 灵敏度自检。

用法：
  python scripts/formula_qc_audit.py --session <qc_session 目录>
  python scripts/formula_qc_audit.py --session <dir> --sensitivity

输出：
  <session>/formula_text.json      每个 imageN 的回译文本
  <session>/formula_wmf_only.json  每卷的 .wmf 图清单（区分公式图与几何插图）
  <session>/formula_audit.json     每题引用的公式与回译
  <session>/formula_xcheck.json    判据命中明细

判据（已消除三轮误报，见 SKILL.md §6.0）：
  F1 公式图（.wmf 源）回译不得为空
  F2 四选项「文字 + 回译公式」完整文本不得完全重复
  F3 单选答案指向的选项文本不得为空
  F4 解析公式须能在选项公式中定位（分式压平归一，阈值 3）

★ 重要：本工具证明的是「公式可回译、选项可区分、解析与选项有交集」，
  不能证明「答案字母正确」。答案正确性由「故选X vs 答案字段」探针保证。
"""
import argparse
import io
import json
import os
import re
import sys
import zipfile
from collections import Counter

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from core.wmf_math_text import extract_wmf_text            # noqa: E402

LETTERS = 'ABCDEF'
IMG_RE = re.compile(r'<img[^>]*media/(?:image)?(\d+)\.png[^>]*>')
SRC_ROOT = r'D:\BaiduSyncdisk\数学\M13-1初中数学人教版试卷\9上初中数学试卷'
PAPERS = os.path.join(BASE, 'work_math9_scan', 'papers')


def canon(s):
    t = str(s or '')
    t = re.sub(r'\^\{([^{}]*)\}', r'^\1', t)
    t = re.sub(r'_\{([^{}]*)\}', r'_\1', t)
    t = re.sub(r'\(([^()]*)\)/\(([^()]*)\)', r'\1\2', t)   # 分式压平
    t = t.replace('{', '').replace('}', '')
    t = t.replace('−', '-').replace('×', '*').replace('⋅', '*').replace('·', '*')
    t = t.replace('（', '(').replace('）', ')')
    return re.sub(r'\s+', '', t)


def opt_full_text(opt, formulas):
    def rep(m):
        t = formulas.get(m.group(1))
        return ('{%s}' % t) if t else '{}'
    return canon(IMG_RE.sub(rep, str(opt or '')))


def has_common(a, o, minlen=3):
    """互相包含或存在 >= minlen 公共片段。minlen 必须小：`k>-14` 仅 5 字符。"""
    if not a or not o:
        return False
    if a in o or o in a:
        return True
    for L in range(min(len(a), len(o)), minlen - 1, -1):
        for i in range(0, len(a) - L + 1):
            if a[i:i + L] in o:
                return True
    return False


def load_paper(paper):
    """-> (formulas{imageN:text}, wmf_only[set])"""
    meta_fp = os.path.join(PAPERS, paper, 'paper_meta.json')
    if not os.path.isfile(meta_fp):
        return {}, set()
    meta = json.load(open(meta_fp, encoding='utf-8'))
    src = os.path.join(SRC_ROOT, (meta.get('todo_orig') or '').replace('/', '\\'))
    if not os.path.isfile(src):
        return {}, set()
    z = zipfile.ZipFile(src)
    formulas, wmf = {}, set()
    for name in z.namelist():
        if not name.startswith('word/media/') or not name.lower().endswith('.wmf'):
            continue
        m = re.search(r'image(\d+)\.wmf$', name)
        if not m:
            continue
        wmf.add(m.group(1))
        try:
            formulas[m.group(1)] = extract_wmf_text(z.read(name))['text']
        except Exception:
            formulas[m.group(1)] = ''
    return formulas, wmf


def judge(rec, q, formulas, wmf):
    fired = []
    opts = q.get('content', {}).get('options') or []
    ans = str(q.get('solution', {}).get('answer') or '').strip()

    bad = [f['img'] for g in ('stem_formulas', 'option_formulas', 'analysis_formulas')
           for f in rec[g] if f['img'] in wmf and not (f['text'] or '').strip()]
    if bad:
        fired.append('F1:公式图回译空白 %s' % bad)

    if q.get('q_type') == 'single_choice':
        if len(opts) != 4:
            fired.append('F2:单选题选项数=%d≠4' % len(opts))
        elif all(opts):
            full = [opt_full_text(o, formulas) for o in opts]
            dup = [LETTERS[i] for i in range(4) if full[i] and full[i].count(full[i]) > 1]
            if dup:
                fired.append('F2:选项文本重复 %s' % sorted(set(dup)))
            cnt = Counter(x for x in full if x)
            if cnt and cnt.most_common(1)[0][1] >= 3:
                fired.append('F2:%d 个选项完全相同' % cnt.most_common(1)[0][1])

    if len(ans) == 1 and ans.upper() in LETTERS and opts:
        idx = LETTERS.index(ans.upper())
        if idx >= len(opts):
            fired.append('F3:答案%s 超出选项数 %d' % (ans, len(opts)))
        elif not opt_full_text(opts[idx], formulas):
            fired.append('F3:答案指向选项文本为空')

    ana = [canon(f['text']) for f in rec['analysis_formulas'] if canon(f['text'])]
    optc = [canon(f['text']) for f in rec['option_formulas'] if canon(f['text'])]
    if ana and optc and not any(has_common(a, o) for a in ana for o in optc):
        fired.append('F4:解析与选项公式无交集')
    return fired


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--session', required=True, help='qc_session/<batch>_数学 目录')
    ap.add_argument('--sensitivity', action='store_true',
                    help='对已淘汰题做灵敏度自检（验证判据不是摆设）')
    args = ap.parse_args()
    sess = args.session

    pack = json.load(open(os.path.join(sess, 'pending.json'), encoding='utf-8'))
    v = json.load(open(pack['verdicts_file'], encoding='utf-8'))
    rows = {}
    for fp in pack['paper_paths']:
        for line in open(fp, encoding='utf-8'):
            if line.strip():
                q = json.loads(line)
                rows[str(q.get('question_id') or q.get('id'))] = q
    papers = sorted({(q.get('_provenance') or {}).get('paper') for q in rows.values()} - {None})

    allf, allw = {}, {}
    for p in papers:
        f, w = load_paper(p)
        allf[p], allw[p] = f, sorted(w, key=lambda x: int(x) if x.isdigit() else 0)

    report, findings = [], []
    checked = imgs = 0
    for qid, q in rows.items():
        if not v.get(qid, {}).get('is_pass'):
            continue
        paper = (q.get('_provenance') or {}).get('paper')
        fb = allf.get(paper) or {}
        c, s = q.get('content') or {}, q.get('solution') or {}
        rec = {
            'qid': qid, 'paper': paper,
            'number': (q.get('_provenance') or {}).get('number'),
            'stem_formulas': [{'img': n, 'text': fb.get(n, '')}
                              for n in IMG_RE.findall(str(c.get('stem') or ''))],
            'option_formulas': [{'img': n, 'text': fb.get(n, '')}
                                for o in (c.get('options') or [])
                                for n in IMG_RE.findall(str(o))],
            'analysis_formulas': [{'img': n, 'text': fb.get(n, '')}
                                  for n in (IMG_RE.findall(str(s.get('explanation') or ''))
                                            + IMG_RE.findall(str(s.get('answer') or '')))],
            'answer': str(s.get('answer') or '')[:120],
        }
        report.append(rec)
        checked += 1
        imgs += len({f['img'] for g in ('stem_formulas', 'option_formulas', 'analysis_formulas')
                     for f in rec[g]})
        fired = judge(rec, q, fb, allw.get(paper) or set())
        if fired:
            findings.append({'qid': qid, 'fired': fired})

    json.dump(allf, open(os.path.join(sess, 'formula_text.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    json.dump({k: sorted(v, key=lambda x: int(x) if x.isdigit() else 0)
               for k, v in allw.items()},
              open(os.path.join(sess, 'formula_wmf_only.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    json.dump(report, open(os.path.join(sess, 'formula_audit.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    json.dump(findings, open(os.path.join(sess, 'formula_xcheck.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)

    total_f = sum(len(f) for f in allf.values())
    print('源卷公式图总数 = %d   抽检题数 = %d   引用公式图（去重）= %d'
          % (total_f, checked, imgs))
    print('判据命中 = %d' % len(findings))
    for f in findings:
        print('  %s  %s' % (f['qid'], '; '.join(f['fired'])))

    if args.sensitivity:
        failed = [q for q, x in v.items() if not x['is_pass']]
        hit = 0
        print('\n灵敏度自检（%d 道已淘汰题）：' % len(failed))
        for qid in failed:
            q = rows.get(qid)
            if not q:
                print('  [跳过] %s 已移出工作区' % qid)
                continue
            paper = (q.get('_provenance') or {}).get('paper')
            fb = allf.get(paper) or {}
            c, s = q.get('content') or {}, q.get('solution') or {}
            rec = {
                'qid': qid, 'paper': paper,
                'stem_formulas': [], 'option_formulas': [], 'analysis_formulas': [],
                'answer': str(s.get('answer') or ''),
            }
            fired = judge(rec, q, fb, allw.get(paper) or set())
            if fired:
                hit += 1
                print('  [检出] %s -> %s' % (qid, '; '.join(fired)))
            else:
                print('  [漏检] %s（该判据抓不到这类缺陷，需靠文字层探针）' % qid)
        print('灵敏度 = %d/%d' % (hit, len(failed)))
        print('★ 灵敏度低不代表题目有问题，说明本判据的适用范围有限，不得据此宣称题目全部合格。')


if __name__ == '__main__':
    main()
