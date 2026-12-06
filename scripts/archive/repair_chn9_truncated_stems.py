# -*- coding: utf-8 -*-
"""语文9 本批残缺题干的原位修复（SOP §5.1 / §6.3 口径）。

铁律：
  · make_qid = sha256(f"{pid}#{n}#{stem}")，改 stem 会变 qid。
  · 因此本脚本**保留原 question_id 不动**，只 UPDATE content.stem。
  · 若重切重推会生成新 qid → 旧题残留 + 新题另插 = 重复入库、题量虚增，严禁。

用法：
  --plan     只读，打印将要改的内容与影响面
  --apply    执行（先备份 → 改线上 Turso → 改本地 JSONL 镜像 → 回读校验）
"""
import argparse
import json
import os
import shutil
import sys
import time

BASE = r"D:\zy\project\testbatch"
sys.path.insert(0, BASE)

OUT_ROOT = r"D:\zy\project\scheduled-outputs\question-bank"
LEDGER_DIR = os.path.join(OUT_ROOT, "quarantine", "20261124")

# qid -> (paper, 正确题干, 源稿依据)
TARGETS = {
    "Q_CHN9_4870BDF298": (
        "CH136",
        "《南乡子・登京口北固亭有怀》作者____，字____，号____，派词人；南乡子是，借孙权讽南宋。",
        "solution.txt Q3: 《南乡子・登京口北固亭有怀》作者____，字____，号____，派词人；南乡子是，借孙权讽南宋。",
    ),
    "Q_CHN9_1F345BF536": (
        "CH136",
        "《十五从军征》选自《________》，____代叙事乐府诗。",
        "solution.txt Q5: 《十五从军征》选自《________》，____代叙事乐府诗。",
    ),
    "Q_CHN9_4094BB63F9": (
        "CH147",
        "《丑奴儿・书博山道中壁》作者____，字____，____代词人，派，丑奴儿是，博山为隐居之地。",
        "solution.txt Q1: 《丑奴儿・书博山道中壁》作者____，字____，____代词人，派，丑奴儿是，博山为隐居之地。",
    ),
    "Q_CHN9_7A2953617D": (
        "CH147",
        "《浣溪沙（漠漠轻寒上小楼）》作者____，____代词人，婉约词代表，擅长写细微春愁。",
        "solution.txt Q2: 《浣溪沙（漠漠轻寒上小楼）》作者____，____代词人，婉约词代表，擅长写细微春愁。",
    ),
    "Q_CHN9_FD760B794F": (
        "CH147",
        "《咸阳城东楼》作者____，____代诗人，登楼怀古，借眼前萧瑟之景写晚唐乱世。",
        "solution.txt Q4: 《咸阳城东楼》作者____，____代诗人，登楼怀古，借眼前萧瑟之景写晚唐乱世。",
    ),
}


def load_local():
    """按 qid 索引本地 JSONL 终态记录。"""
    idx = {}
    for p in ["CH136", "CH147", "CH199", "CH200"]:
        fp = os.path.join(BASE, "work_chn9_scan", "papers", "question_bank",
                          "语文9年级_%s.jsonl" % p)
        if not os.path.isfile(fp):
            continue
        with open(fp, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                o = json.loads(line)
                qid = o.get("question_id")
                if qid in TARGETS:
                    idx[qid] = (fp, o)
    return idx


def plan():
    idx = load_local()
    print("=== 本地 JSONL 命中 %d / %d ===" % (len(idx), len(TARGETS)))
    changed = 0
    for qid, (paper, new_stem, src) in TARGETS.items():
        if qid not in idx:
            print("!! 本地未找到", qid)
            continue
        fp, o = idx[qid]
        old = str((o.get("content") or {}).get("stem") or "")
        if old == new_stem:
            print("[SKIP] %s 已正确" % qid)
            continue
        changed += 1
        print()
        print("QID  :", qid, "|", paper)
        print("  旧  :", old[:100])
        print("  新  :", new_stem[:100])
        print("  依据:", src[:80])
    print()
    print("需要修改 =", changed)
    return changed


def apply():
    import core.turso_writer as tw

    idx = load_local()
    ts = time.strftime("%Y%m%d_%H%M%S")
    os.makedirs(LEDGER_DIR, exist_ok=True)

    # 1) 备份本地 JSONL（唯一递增名，禁止覆盖）
    backups = {}
    for qid, (fp, _o) in idx.items():
        if fp in backups:
            continue
        base = fp + ".bak_stemfix_%s" % ts
        n = 0
        while os.path.exists(base if n == 0 else "%s.%d" % (base, n)):
            n += 1
        dst = base if n == 0 else "%s.%d" % (base, n)
        shutil.copy2(fp, dst)
        backups[fp] = dst
        print("备份:", dst)

    ledger = []
    patched_files = {}

    for qid, (paper, new_stem, src) in TARGETS.items():
        if qid not in idx:
            print("!! 跳过（本地未找到）", qid)
            continue
        fp, o = idx[qid]
        old = str((o.get("content") or {}).get("stem") or "")
        if old == new_stem:
            print("[SKIP]", qid, "已正确")
            continue

        # 2) 线上原位 UPDATE（保留 id）
        rows = tw._exec("SELECT content FROM questions WHERE id=?", [qid])
        if not rows:
            print("!! 线上无此 id，跳过:", qid)
            continue
        content = json.loads(rows[0]["content"] or "{}")
        content["stem"] = new_stem
        tw._exec(
            "UPDATE questions SET content=? WHERE id=?",
            [json.dumps(content, ensure_ascii=False), qid],
        )

        # 3) 回读校验
        chk = tw._exec("SELECT content FROM questions WHERE id=?", [qid])
        got = json.loads(chk[0]["content"] or "{}").get("stem", "")
        ok = (got == new_stem)
        print(("OK  " if ok else "FAIL"), "线上", qid, "->", got[:70])

        # 4) 内存里同步，供后面写回本地
        o["content"]["stem"] = new_stem
        patched_files.setdefault(fp, []).append(o)

        ledger.append({
            "qid": qid,
            "paper": paper,
            "old_stem": old,
            "new_stem": new_stem,
            "source_evidence": src,
            "online_readback_ok": ok,
            "ts": ts,
        })

    # 5) 写回本地 JSONL（保持行序），并同步 hub/repository 权威归档镜像
    for fp, updated in patched_files.items():
        upd = {o["question_id"]: o for o in updated}
        lines = []
        with open(fp, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                o = json.loads(line)
                qid = o.get("question_id")
                lines.append(json.dumps(upd[qid], ensure_ascii=False) if qid in upd else line.rstrip("\n"))
        with open(fp, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        print("写回本地:", fp, "替换", len(upd), "题")

        # 同步 hub/repository 镜像
        bname = os.path.basename(fp)
        paper_code = os.path.splitext(bname)[0].rsplit("_", 1)[-1]
        repo_fp = os.path.join(BASE, "hub", "repository", "语文", "papers", paper_code, bname)
        if os.path.isfile(repo_fp):
            shutil.copy2(repo_fp, repo_fp + ".bak_stemfix_%s" % ts)
            shutil.copy2(fp, repo_fp)
            print("同步归档:", repo_fp)

    # 6) 重新单段渲染外置 HTML 预览（严禁整批渲染）
    import subprocess
    pv_script = os.path.join(BASE, "scripts", "render_batch_preview.py")
    if os.path.isfile(pv_script):
        r = subprocess.run([sys.executable, pv_script, "--batch", "20261124", "--stage", "语文9"],
                           cwd=BASE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace")
        print("预览重渲染 rc=%s" % r.returncode)
        for ln in (r.stdout or "").splitlines()[-4:]:
            print(" ", ln)

    # 7) 外置台账
    lp = os.path.join(LEDGER_DIR, "stem_fix_ledger_%s.json" % ts)
    with open(lp, "w", encoding="utf-8") as fh:
        json.dump(ledger, fh, ensure_ascii=False, indent=2)
    print()
    print("台账:", lp)
    print("修复题数 =", len(ledger))
    print("线上回读全绿 =", all(x["online_readback_ok"] for x in ledger) if ledger else "N/A")
    return 0 if all(x["online_readback_ok"] for x in ledger) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if a.apply:
        sys.exit(apply())
    else:
        plan()
