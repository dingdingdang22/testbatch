# -*- coding: utf-8 -*-
"""技能效果验证套件（batch-exam-question-bank 全链路）

用法
────
    python scripts/verify_skill.py              # 抽样验证（只读，不改任何产物）
    python scripts/verify_skill.py --full       # 全库扫描（慢，只读）

★ 为什么要有这个
2026-10-05 事故的根因不是代码错，而是**没人能一眼看出它是错的**：
`04_push_turso.py` 整个是 print 桩代码，退出码恒 0，闸门形同虚设。
所以这里的核心纪律是：

1. **每项检查必须真执行**，不许只查文件存在就算通过；
2. **命中 0 个文件直接 exit 2** —— glob 路径写错导致的「假绿」是最阴的一种
   （退出码 0、输出全绿、实际什么都没验证）；
3. **每项打印实测数量**，让人能判断这检查到底覆盖了多少东西。

四层
────
L1 技能包层   文档章节 / 资产齐全 / 模块可真加载
L2 机制层     带痕放行的留痕结构合规 + 零静默放行
L3 管线层     五科闸门与放行开关在位 + 产物过闸抽样
L4 防回归层   漂移守门员 + 资产双向同步器
"""

import argparse
import glob
import importlib
import io
import json
import os
import re
import subprocess
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = r"D:\zy\project\testbatch"
SKILL_SCRIPTS = os.path.join(SKILL, "scripts")
PY = sys.executable

SUBJECTS = [
    ("数学", "math9", "work_math9_scan"),
    ("化学", "chem9", "work_chem9_scan"),
    ("英语", "eng9", "work_eng9_scan"),
    ("物理", "phys9", "work_phys9_scan"),
    ("语文", "chn9", "work_chn9_scan"),
]

RESULTS = []


def rec(layer, name, ok, detail, status=None):
    """登记一条检查结果。ok=True→PASS，False→FAIL，status 可覆盖。"""
    RESULTS.append({
        "layer": layer, "name": name,
        "status": status or ("PASS" if ok else "FAIL"),
        "detail": detail,
    })
    print(f"[{status or ('PASS' if ok else 'FAIL')}] {layer}  {name}"
          f"  ── {detail}")
    return ok


def warn(layer, name, detail):
    return rec(layer, name, True, detail, status="WARN")


# ══════════════════════════════════════════════════════════════ L1 技能包层
def l1_skill_package(full=False):
    print("\n" + "=" * 78)
    print("  L1  技能包层：文档与资产完整性")
    print("=" * 78)

    md = os.path.join(SKILL, "SKILL.md")
    if not os.path.exists(md):
        rec("L1", "SKILL.md 存在", False, f"缺失：{md}")
        return
    text = open(md, encoding="utf-8").read()
    lines = text.count("\n") + 1
    rec("L1", "SKILL.md 存在", lines > 500, f"{lines} 行")

    # 关键章节：踩坑成果必须以文档形式沉淀，不能只活在代码里
    must = {
        "带痕放行机制": "allow-blocked",
        "血肉同步": "sync_core_assets",
        "落库记录单一出口": "record_builder",
        "填空位渲染": "blank_render",
    }
    missing = [k for k, kw in must.items() if kw not in text]
    rec("L1", "关键章节齐备", not missing,
        f"实测 {len(must)} 项" + (f"，缺：{missing}" if missing else "，全部在位"))

    # 资产：不是查文件在不在，是**能不能真加载**
    critical = ["qc_gate.py", "qc_override.py", "record_builder.py",
                "answer_extract.py", "clean_explanation.py",
                "check_script_drift.py", "sync_core_assets.py"]
    pys = glob.glob(os.path.join(SKILL_SCRIPTS, "*.py"))
    if not pys:
        rec("L1", "技能包脚本资产", False, "命中 0 个 .py —— 路径错误", )
        raise SystemExit(2)
    rec("L1", "技能包脚本资产", True, f"实测 {len(pys)} 个 .py")

    absent = [c for c in critical if not os.path.exists(os.path.join(SKILL_SCRIPTS, c))]
    rec("L1", "关键资产在位", not absent,
        f"实测 {len(critical)} 项" + (f"，缺：{absent}" if absent else "，全部在位"))

    # 真加载两个纯逻辑模块（无副作用）。
    # 注意 qc_override 在项目根（各学科经 sys.path 引入），qc_gate 在 core/ 下，
    # 两者位置不同是有意的：core/ 走资产同步器，根目录模块供五科直接 import。
    from_root = importlib.import_module("qc_override")
    rec("L1", "qc_override 可加载（项目根）", True,
        f"FLAG={from_root.FLAG}，五科共享同一模块对象")
    importlib.import_module("core.qc_gate")
    rec("L1", "core.qc_gate 可加载", True, "import 成功")


# ══════════════════════════════════════════════════════════════ L2 机制层
def l2_override_mechanism(full=False):
    print("\n" + "=" * 78)
    print("  L2  机制层：带痕放行留痕合规 + 零静默放行")
    print("=" * 78)
    sys.path.insert(0, ROOT)
    from core import qc_gate
    from qc_override import _find_rows, _parse_where

    # ── 2.1 单元自检（含题号歧义用例）
    r = subprocess.run([PY, os.path.join(ROOT, "qc_override.py")],
                       capture_output=True, text=True, cwd=ROOT)
    rec("L2", "qc_override 单元自检", r.returncode == 0,
        (r.stdout.strip().splitlines() or ["(无输出)"])[-1])

    # ── 2.2 有阻断的卷必须留痕；且每条阻断都必须能定位到行
    limit = 999 if full else 4
    checked = blocked_files = 0
    silent = []        # 有阻断但零留痕 = 静默放行（最严重）
    unlocated = []     # 阻断条目定位不到行 = 漏留痕
    bad_struct = []    # 留痕结构不合规
    struct_keys = {"allowed_at", "mode", "gates", "details", "operator_note"}

    for subj, _pfx, d in SUBJECTS:
        files = sorted(glob.glob(os.path.join(
            ROOT, d, "papers", "question_bank", "*.jsonl")))
        if not files:
            continue
        for fp in files[:limit]:
            rows = [json.loads(x) for x in open(fp, encoding="utf-8")
                    if x.strip()]
            if not rows:
                continue
            checked += 1
            try:
                rep = qc_gate.gate_file(fp, subject=subj, grade="九年级")
            except Exception as e:
                bad_struct.append(f"{os.path.basename(fp)} 闸门异常 {e}")
                continue
            if rep.failed <= 0:
                continue
            blocked_files += 1
            name = os.path.basename(fp)
            marked = [x for x in rows if x.get("_qc_override")]
            if not marked:
                silent.append(f"{name} 阻断{rep.failed}项但零留痕")
                continue
            for r0 in marked:
                if not struct_keys.issubset(r0["_qc_override"]):
                    bad_struct.append(f"{name} 留痕字段缺 "
                                     f"{struct_keys - set(r0['_qc_override'])}")
            for _f, _g, det in rep.fatal:
                parsed = _parse_where(det)
                if not parsed:
                    unlocated.append(f"{name} where 解析失败：{det[:40]}")
                    continue
                _pid, q6, num = parsed
                if not _find_rows(rows, q6, num)[0]:
                    unlocated.append(f"{name} 阻断项无对应行：{det[:40]}")

    if checked == 0:
        rec("L2", "产物抽样", False, "命中 0 个 jsonl —— 假绿", )
        raise SystemExit(2)
    rec("L2", "产物抽样覆盖", True, f"实测 {checked} 卷，其中有阻断 {blocked_files} 卷")

    rec("L2", "零静默放行", not silent,
        f"实测 {blocked_files} 卷有阻断" + ("；发现静默放行：" + str(silent[:3])
                                            if silent else "，全部有留痕"))
    rec("L2", "阻断项零漏留痕", not unlocated,
        f"实测 {blocked_files} 卷全部阻断条目" + ("；漏：" + str(unlocated[:3])
                                              if unlocated else "，均能定位到行"))
    rec("L2", "留痕结构合规", not bad_struct,
        "字段齐全" if not bad_struct else str(bad_struct[:3]))


# ══════════════════════════════════════════════════════════════ L3 管线层
def l3_pipeline(full=False):
    print("\n" + "=" * 78)
    print("  L3  管线层：五科闸门与放行开关在位")
    print("=" * 78)

    hit = miss = 0
    for subj, _pfx, d in SUBJECTS:
        fp = os.path.join(ROOT, d, "make_jsonl.py")
        if not os.path.exists(fp):
            rec("L3", f"{subj} make_jsonl 存在", False, f"缺失 {fp}")
            continue
        src = open(fp, encoding="utf-8", errors="ignore").read()
        has_gate = "qc_gate" in src
        has_ovr = "allow_requested" in src and "apply_override" in src
        if has_gate and not has_ovr:
            miss += 1
        elif has_ovr:
            hit += 1
        if has_gate:
            rec("L3", f"{subj} 闸门+放行开关", has_ovr,
                "闸门与放行均在位" if has_ovr else "有闸门但缺放行开关")
        else:
            warn("L3", f"{subj} 无落库闸门",
                 "make_jsonl 未引用 qc_gate —— 产物缺少持续把关（已知缺口）")
    rec("L3", "有闸门学科均已接放行", miss == 0,
        f"实测 {hit} 科接入 / {miss} 科漏接")

    # 防假绿桩：04 当初就是纯 print 却打绿勾
    p4 = os.path.join(ROOT, "scripts", "04_push_turso.py")
    if os.path.exists(p4):
        s4 = open(p4, encoding="utf-8", errors="ignore").read()
        has_io = any(k in s4 for k in ("push_turso_multi", "push_gate", "SystemExit"))
        rec("L3", "04 非 print 桩", has_io,
            "含真实推送/闸门路径" if has_io else "疑似桩代码（无真实 IO）")


# ══════════════════════════════════════════════════════════════ L4 防回归层
def l4_guardrails(full=False):
    print("\n" + "=" * 78)
    print("  L4  防回归层：漂移守门员 + 资产双向同步器")
    print("=" * 78)
    for label, script, extra in (
            ("漂移守门员 check_script_drift", "check_script_drift.py", []),
            ("资产同步器 sync_core_assets", os.path.join("scripts", "sync_core_assets.py"),
             ["--check", "--root", ROOT])):
        p = os.path.join(ROOT, script)
        if not os.path.exists(p):
            rec("L4", label, False, f"缺失 {p}")
            continue
        r = subprocess.run([PY, p] + extra, capture_output=True,
                           text=True, cwd=ROOT)
        tail = [x for x in r.stdout.strip().splitlines() if x.strip()]
        rec("L4", label, r.returncode == 0,
            (tail[-1][:60] if tail else f"exit={r.returncode}"))


def main():
    ap = argparse.ArgumentParser(description="技能效果验证套件（只读）")
    ap.add_argument("--full", action="store_true", help="全库扫描（慢）")
    args = ap.parse_args()

    # 必须早于任何 L1 检查：L1 就要 import core.*，L2 里再插就晚了
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)

    print("╔" + "═" * 76 + "╗")
    print("║  batch-exam-question-bank 技能效果验证套件"
          + " " * 30 + "║")
    print("╚" + "═" * 76 + "╝")
    print(f"项目根：{ROOT}")
    print(f"技能包：{SKILL}")

    for fn in (l1_skill_package, l2_override_mechanism, l3_pipeline, l4_guardrails):
        try:
            fn(full=args.full)
        except SystemExit:
            raise
        except Exception:
            rec(fn.__name__[:3].upper(), fn.__name__, False,
                "异常：" + traceback.format_exc().strip().splitlines()[-1])

    # ── 汇总
    print("\n" + "=" * 78)
    print("  汇总")
    print("=" * 78)
    cnt = {}
    for x in RESULTS:
        cnt[x["status"]] = cnt.get(x["status"], 0) + 1
    print("  " + "  ".join(f"{k}={v}" for k, v in sorted(cnt.items())))
    fails = [x for x in RESULTS if x["status"] == "FAIL"]
    if fails:
        print("\n  ❌ 未通过项：")
        for x in fails:
            print(f"     [{x['layer']}] {x['name']}  {x['detail']}")
    warns = [x for x in RESULTS if x["status"] == "WARN"]
    if warns:
        print("\n  ⚠️ 已知缺口（非本次引入）：")
        for x in warns:
            print(f"     [{x['layer']}] {x['name']}  {x['detail']}")
    total = len(RESULTS)
    print(f"\n  共 {total} 项检查"
          f"（{cnt.get('PASS', 0)} 通过 / {cnt.get('FAIL', 0)} 失败"
          f" / {cnt.get('WARN', 0)} 缺口）")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
