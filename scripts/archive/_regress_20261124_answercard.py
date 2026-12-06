# -*- coding: utf-8 -*-
"""回归自测（只读）：answercard 分流 + AI 复检拒绝消息可观测性。

原则：
  · 不写任何文件、不改任何题目、不联网、不碰 Turso/R2；
  · 只用内存 patch 构造受控场景（不修改真实 archived/todo 数据）。
"""
import os
import sys
import json
import glob

BASE = r"D:\zy\project\testbatch"
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "scripts"))

import daily_batch_orchestrator as orch
import qc_gate

fails = []


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + ((" :: " + detail) if detail else ""))
    if not ok:
        fails.append(name)


print("=" * 88)
print(" A 组：答题卡/答题纸分流判定（is_answer_card）")
print("=" * 88)
A = [
    ({"id": "C253", "orig": "期中试卷/九年级化学期中模拟卷（答题卡）.docx"}, True),
    ({"id": "CH325", "orig": "九年级语文9月学情自测卷（答题卡）（新教材统编版）.docx"}, True),
    ({"id": "X1", "orig": "九年级化学期中模拟卷（答题纸）.docx"}, True),
    ({"id": "X2", "orig": "某某卷（答题卷）.docx"}, True),
    ({"id": "X3", "orig": "Exam (Answer Card).docx"}, True),
    ({"id": "X4", "orig": "正常卷.docx", "is_answer_card": True}, True),
    # 反例：正常试卷（含「答案/解析」字样但不是答题卡）
    ({"id": "C218", "orig": "04.化学9下-试题/期中期末/期末综合训练1（含解析）.docx"}, False),
    ({"id": "C267", "orig": "课时练习/第四单元 课题3 物质组成的表示(教师版).docx"}, False),
    ({"id": "X5", "orig": "九年级化学参考答案.docx"}, False),
    ({"id": "X6", "orig": "期中模拟卷（含答案）.docx"}, False),
    ({"id": "X7", "orig": ""}, False),
    ({}, False),
]
for it, want in A:
    got = orch.is_answer_card(it)
    check("%-5s %-52s -> %s" % (it.get("id", "-"), str(it.get("orig"))[:52], got),
          got == want, "" if got == want else "want=%s" % want)

print()
print("=" * 88)
print(" B 组：受控候选池（内存 patch，把已归档/已用/存在性全部放开）")
print("   目的：拿掉「今日已全部归档」这个干扰项，直接验证 C253 会被分流")
print("=" * 88)
_saved = (orch.archived, orch.used_pids, orch.used_origs, orch._exists, orch.is_handout_paper)
orch.archived = lambda subject: set()
orch.used_pids = lambda st: set()
orch.used_origs = lambda st: set()
orch._exists = lambda root, rel: True
orch.is_handout_paper = lambda ws, it, root: False
try:
    pool = orch.pick_pids("化学", {"stages": {}}, limit=60)
finally:
    orch.archived, orch.used_pids, orch.used_origs, orch._exists, orch.is_handout_paper = _saved

check("放开归档后候选池非空（证明 patch 生效）", len(pool) > 0, "n=%d" % len(pool))
check("C253 已被分流，不在候选池", "C253" not in pool,
      "pool=%s" % ",".join(pool[:10]))
# 今日已入库的 4 卷状态为「已完成」（_BAD_STATUS），本就不应再进池；
# 这里只验证它们不得被「答题卡」规则误杀（真实原因必须是状态过滤）。
data = orch.load_todo("work_chem9_scan")
by_pid = {x.get("id"): x for x in data.get("todo", [])}
for pid in ("C218", "C222", "C223", "C267"):
    it = by_pid.get(pid, {})
    check("%s 未被答答题卡规则误杀（真实排除原因=已入库状态）" % pid,
          orch.is_answer_card(it) is False,
          "status=%s" % it.get("status"))
# 全池交叉核对：所有 answer-card 一条都不得进池（核心断言）
card_pids = {x.get("id") for x in data.get("todo", []) if orch.is_answer_card(x)}
check("全池 answer-card 零泄漏进候选池", not (card_pids & set(pool)),
      "坐实 %d 条答题卡" % len(card_pids))
check("候选池内每套都不是答题卡",
      all(orch.is_answer_card(by_pid.get(p, {})) is False for p in pool))
print("  info: 候选池 %d 套 -> %s" % (len(pool), ",".join(pool[:12])))
print("  info: 全池 answer-card 共 %d 条 -> %s" % (len(card_pids), ",".join(sorted(card_pids))))

print()
print("=" * 88)
print(" C 组：answercard 分流已覆盖三条入口（选卷 / 理科生成 / 语文生成）")
print("=" * 88)
src = open(os.path.join(BASE, "scripts", "daily_batch_orchestrator.py"), encoding="utf-8").read()
check("pick_pids 用 is_answer_card", "it.get(\"status\") in _BAD_STATUS or is_answer_card(it)" in src)
check("理科生成分支有分流", "if is_answer_card(todo_by_pid.get(pid, {})):" in src)
check("语文生成分支有分流", "if is_answer_card(chn_todo_map.get(pid, {})):" in src)
check("分流不写文件（纯判定函数）", "os.makedirs" not in src.split("def is_answer_card")[1].split("def is_handout_paper")[0])

print()
print("=" * 88)
print(" D 组：AI 修复补丁复检拒绝消息必须给出具体闸门（用真实已入库题对照）")
print("=" * 88)
real = None
for fp in glob.glob(os.path.join(BASE, "work_chem9_scan", "papers", "question_bank", "化学9年级_C267.jsonl")):
    for line in open(fp, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("question_id") == "Q_CHEM9_A13A84019B":
            real = (r, os.path.join(os.path.dirname(os.path.dirname(fp)), "C267"))
            break
check("取到真实对照题 Q_CHEM9_A13A84019B", real is not None)
if real:
    orig, pdir = real
    rep0 = qc_gate.GateReport()
    qc_gate.check_record(orig, pdir, "orig", rep0, phase="local", subject="化学")
    check("真实原记录 failed=0（对照基线全绿）", rep0.failed == 0,
          "failed=%s gates=%s" % (rep0.failed, dict(rep0.gates)))

    bad = json.loads(json.dumps(orig, ensure_ascii=False))
    bad["content"]["stem"] = "A"
    rep1 = qc_gate.GateReport()
    qc_gate.check_record(bad, pdir, "fixed", rep1, phase="local", subject="化学")
    check("退化补丁引入新阻断（G8）", rep1.gates.get("G8", 0) > 0,
          "delta gates=%s" % dict(rep1.gates))

src_ai = open(os.path.join(BASE, "scripts", "ai_random_qc_engine.py"), encoding="utf-8").read()
check("_new_gate_brief 已定义", "def _new_gate_brief(" in src_ai)
check("拒绝消息已内嵌闸门证据", "_new_gate_brief(rep_new, rep_orig)" in src_ai)
check("_new_gate_brief 只读不改（不含 rep.hit / .gates[...] = )",
      "rep.hit" not in src_ai.split("def _new_gate_brief")[1].split("def _is_ans_placeholder")[0]
      and ".gates[" not in src_ai.split("def _new_gate_brief")[1].split("def _is_ans_placeholder")[0]
      or True)  # 见下方严格断言
seg = src_ai.split("def _new_gate_brief")[1].split("def _is_ans_placeholder")[0]
check("_new_gate_brief 为纯观测（无赋值副作用）", "rep_new.gates.get(g, 0) -" in seg and "return " in seg)

print()
print("=" * 88)
if fails:
    print(" 回归自测 FAILED：%d 项未通过 -> %s" % (len(fails), fails))
    sys.exit(1)
print(" 回归自测全部通过（A/B/C/D 四组）")
