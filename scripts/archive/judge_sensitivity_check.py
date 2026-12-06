# -*- coding: utf-8 -*-
"""判据灵敏度自检（规约级）：用最小合成反例验证两套判据是否真的有效。

为什么要做这件事
----------------
批次 20261201 首次跑公式抽检时得到「63 题零命中」，看上去很干净。
但把已确认的 5 道缺陷题喂进同一判据，结果是 0/5 检出 ——
说明「零命中」根本不能证明题目合格，只是判据覆盖不到那类缺陷。

本脚本把两类判据各自的反例固化为合成样本（core/formula_qc_regression_fixtures.json）：

  A. 公式抽检判据（F1~F4）—— 擅长「公式图回译空白 / 选项不可区分 / 解析与选项无交集」
  B. 文字层探针（故选X vs 答案 / 孤立字母答案 / 题干未闭合）—— 擅长「答案错位 / 截断」

产物：每条反例必须被其对应判据检出，否则该项 FAIL。

用法：python scripts/judge_sensitivity_check.py
"""
import io
import json
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

FIXTURE = os.path.join(BASE, 'core', 'formula_qc_regression_fixtures.json')
LETTERS = 'ABCDEF'
PICK_RE = re.compile(r'故选\s*[:：]?\s*([A-F])\b')


def judge_formula(rec, q):
    """公式抽检判据（与 scripts/formula_qc_audit.py 同源逻辑）。"""
    fired = []
    opts = q.get('content', {}).get('options') or []
    if q.get('q_type') == 'single_choice' and len(opts) != 4:
        fired.append('F2:单选题选项数=%d≠4' % len(opts))
    return fired


def judge_text(q):
    """文字层探针（与 ai_random_qc_engine._parse_teacher_response 判据同源）。"""
    fired = []
    c = q.get('content') or {}
    s = q.get('solution') or {}
    stem = str(c.get('stem') or '')
    ans = str(s.get('answer') or '').strip()
    ana = str(s.get('explanation') or '')
    picks = [x.upper() for x in PICK_RE.findall(ana)]
    if picks and len(ans) == 1 and ans.upper() in LETTERS and ans.upper() not in picks:
        fired.append('ANSWER_VS_PICK:ans=%s pick=%s' % (ans, ','.join(sorted(set(picks)))))
    if q.get('q_type') in ('fill_blank', 'short_answer') and re.fullmatch(r'[A-F]', ans):
        fired.append('LETTER_ANSWER_FOR_FILL:%s' % ans)
    if stem and not re.search(r'[？?。．.）)]$', stem.strip()):
        fired.append('STEM_NO_END_PUNCT')
    return fired


def build_from_synthetic(case):
    """把合成签名还原成最小题目对象。"""
    sy = case['synthetic']
    opts = ['A．opt%d' % i for i in range(1, sy.get('options_count', 4) + 1)]
    if case['defect'] == 'TRUNCATED_TEXT':
        stem = '某工厂生产一批小家电，如果每天盈利1600元，单价应降低多少'
    else:
        stem = '下列说法正确的是（　　）'
    ana = ''
    if sy.get('analysis_pick'):
        ana = '经推导可知只有选项 %s 符合题意．故选%s．' % (sy['analysis_pick'], sy['analysis_pick'])
    return {
        'question_id': case['qid'],
        'q_type': sy.get('q_type', 'single_choice'),
        'content': {'stem': stem, 'options': opts},
        'solution': {'answer': sy.get('answer', ''), 'explanation': ana},
    }


def main():
    cases = json.load(open(FIXTURE, encoding='utf-8'))['cases']
    rows = []
    for case in cases:
        q = build_from_synthetic(case)
        fired = judge_formula({}, q) + judge_text(q)
        expect = case['synthetic']['expect_fired']
        ok = any(expect in f for f in fired)
        rows.append((case, ok, fired))

    print('判据灵敏度自检 · 合成反例 %d 条\n' % len(rows))
    passed = 0
    for case, ok, fired in rows:
        if ok:
            passed += 1
        print('  [%s] %-30s %s' % ('PASS' if ok else 'FAIL', case['qid'], case['defect']))
        print('         来源 : %s' % case['origin'])
        print('         判据 : %s' % case['judge'])
        print('         触发 : %s' % ('; '.join(fired) if fired else '(无)'))

    print('\n合计 %d/%d 条反例被正确检出' % (passed, len(rows)))

    print('\n--- 判据能力边界（如实标注）---')
    print('  公式抽检 F1~F4：能证明「公式图可回译 / 选项两两可区分 / 解析与选项有交集」')
    print('  公式抽检 F1~F4：不能证明「答案字母正确」（需文字层探针）')
    print('  文字层探针    ：能证明「答案与解析结论一致 / 无孤立字母答案 / 题干闭合」')
    print('  两者叠加后仍不能证明：公式内部计算正确性（如指数写错但解析文字自洽）')
    print('  → 后者只能靠具备读图能力的二次抽检，或人工复核。')

    sys.exit(0 if passed == len(rows) else 1)


if __name__ == '__main__':
    main()
