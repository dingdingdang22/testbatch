# -*- coding: utf-8 -*-
"""存量 todo_data.json 配对纠正与脏待办治理脚本（--plan / --execute）。

背景（2026-11-26 排查）：
  旧版 auto_replenish_todo.py 在配对时存在两个漏洞：
  1) 未前置剥离「答题卡/答题纸」且只对 target_src 查答题卡，导致「答题卡+参考答案」
     被标成待入库（化学 C253、语文 CH325/327/328、CH201~216 等 17 条）；
  2) 把纯参考答案/答案及解析当成单边 sol 并回填为 orig，导致：
     - 纯参考答案孤立进 todo（化学 C244~C258 10 条、语文 CH005/CH219/CH324）；
     - 同一套卷的「原卷版」被标成无答案进 excluded（CHEX023~028），而「答案及解析」
       自己占了 todo（CH210~215）导致 orig 指错文件！

本脚本按 SOP 原则：
  - 绝不动任何已归档 / 已完成 / 本地已入库条目；
  - 仅针对未归档的「待入库」条目：
    * orig 为答题卡 -> 移入 excluded（答题卡(非题源)）；
    * orig 为纯参考答案 -> 若同目录同主干存在未被占用的真实原卷，纠偏配对救回；
      否则移入 excluded（纯参考答案(无题源)）。
"""
import argparse
import datetime
import json
import os
import shutil
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
if os.path.join(BASE, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(BASE, "scripts"))

import auto_replenish_todo as art
import daily_batch_orchestrator as dbo

BACKUP_ROOT = r"D:\zy\project\scheduled-outputs\question-bank\backups"


def norm_abs(p):
    return os.path.normcase(os.path.abspath(p))


def make_rel(p, todo_root, scan_root):
    try:
        rel = os.path.relpath(p, todo_root).replace("\\", "/")
        if rel.startswith("../"):
            rel = os.path.relpath(p, scan_root).replace("\\", "/")
        return rel
    except Exception:
        return p.replace("\\", "/")


def inspect_and_plan(ws, stage_sub):
    conf = art.SUBJECT_CONFIGS[stage_sub]
    todo_path = conf["todo_json"]
    data = json.load(open(todo_path, "r", encoding="utf-8"))
    root = dbo.norm_root(data.get("root", ""))
    scan_root = conf["scan_root"]
    arch = dbo.archived(conf["subject_name"])

    # 预构建 O(N) 路径占用索引与 stem_key 组占用索引
    todo_list = data.get("todo", [])
    path_owners = {}
    stem_owners = {}
    for it in todo_list:
        pid_i = it.get("id")
        for k in ("orig", "solution_src"):
            p = it.get(k)
            if p:
                rp = dbo.resolve_path(root, p)
                if rp:
                    path_owners.setdefault(norm_abs(rp), set()).add(pid_i)
                    stem_owners.setdefault(art.stem_key_from_path(rp), set()).add(pid_i)

    def is_occupied_by_other(fp_norm, self_pid):
        owners = path_owners.get(fp_norm)
        return bool(owners and (owners - {self_pid}))

    def group_has_other_pid(stem_key, self_pid):
        owners = stem_owners.get(stem_key)
        return bool(owners and (owners - {self_pid}))

    actions = []
    for it in todo_list:
        pid = it.get("id")
        if it.get("status") != "待入库" or pid in arch:
            continue
        orig_rel = it.get("orig") or ""
        if not orig_rel:
            continue

        # 1. orig 命中答题卡 -> 移出 todo
        if art.is_answer_card_path(orig_rel):
            actions.append({
                "ws": ws, "stage_sub": stage_sub, "pid": pid,
                "action": "EXCLUDE_CARD", "orig": orig_rel,
            })
            continue

        bn_orig = os.path.basename(orig_rel)
        # 快速预筛：只有文件名疑似参考答案/答案版/评分标准时才解压 docx
        if art._FULL_SOURCE_NAME_RE.search(bn_orig) or not (
            art._PURE_ANS_STRICT_RE.search(bn_orig) or art._PURE_ANS_MAYBE_RE.search(bn_orig)
        ):
            continue

        rp_orig = dbo.resolve_path(root, orig_rel)
        if not rp_orig or not os.path.isfile(rp_orig):
            # 路径不存在且文件名是严格纯参考答案 -> 移出 todo
            if art._PURE_ANS_STRICT_RE.search(bn_orig):
                actions.append({
                    "ws": ws, "stage_sub": stage_sub, "pid": pid,
                    "action": "EXCLUDE_PURE_ANS_MISSING", "orig": orig_rel,
                })
            continue

        meta = art.extract_docx_metadata(rp_orig)
        if not art.is_pure_answer_doc(meta):
            continue

        # 2. orig 是纯参考答案 / 纯答案及解析：
        #    首先检查同目录同主干是否已有其它 todo PID（例如 C043/CH026 已收录全解全析），
        #    若有，则本条为附属纯答案重复条目，直接排除，严禁拿 A3/A4 考试版配对造成重复入库！
        target_key = art.stem_key_from_path(rp_orig)
        if group_has_other_pid(target_key, pid):
            actions.append({
                "ws": ws, "stage_sub": stage_sub, "pid": pid,
                "action": "EXCLUDE_PURE_ANS_DUP", "orig": orig_rel,
            })
            continue

        dd = os.path.dirname(rp_orig)
        cands = []
        for fn in sorted(os.listdir(dd)):
            if not fn.lower().endswith(".docx") or fn.startswith("~$"):
                continue
            fp = os.path.join(dd, fn)
            if is_occupied_by_other(norm_abs(fp), pid):
                continue
            if art.is_answer_card_path(fp):
                continue
            if art.stem_key_from_path(fp) != target_key:
                continue
            m2 = art.extract_docx_metadata(fp)
            if m2.get("read_error") or art.is_pure_answer_doc(m2):
                continue
            # 优先级：原卷版/考试版/试题版/学生版 > 全解全析/解析版 > 其他
            is_full_orig = bool(art._FULL_SOURCE_NAME_RE.search(fn) and not art.re.search(r"全解全析|解析版|教师版", fn))
            cands.append((0 if is_full_orig else 1, -int(m2.get("char_len") or 0), fp, m2))

        if cands:
            cands.sort()
            _, _, best_fp, best_meta = cands[0]
            new_orig_rel = make_rel(best_fp, data.get("root", scan_root), scan_root)
            actions.append({
                "ws": ws, "stage_sub": stage_sub, "pid": pid,
                "action": "FIX_PAIR",
                "old_orig": orig_rel,
                "new_orig": new_orig_rel,
                "new_orig_abs": norm_abs(best_fp),
                "new_meta": best_meta,
            })
        else:
            actions.append({
                "ws": ws, "stage_sub": stage_sub, "pid": pid,
                "action": "EXCLUDE_PURE_ANS", "orig": orig_rel,
            })

    return conf, data, actions


def apply_actions(conf, data, actions, ts):
    if not actions:
        return 0
    todo_path = conf["todo_json"]
    root = dbo.norm_root(data.get("root", ""))
    bak_dir = os.path.join(BACKUP_ROOT, f"todo-pairing-{ts}")
    os.makedirs(bak_dir, exist_ok=True)
    shutil.copy2(todo_path, os.path.join(bak_dir, f"{os.path.basename(conf['work_dir'])}.todo_data.json"))

    act_by_pid = {a["pid"]: a for a in actions}
    new_todo = []
    excluded = data.get("excluded") or []
    remove_excl_abs = set()

    for it in data.get("todo", []):
        pid = it.get("id")
        a = act_by_pid.get(pid)
        if not a:
            new_todo.append(it)
            continue
        if a["action"] == "FIX_PAIR":
            it["orig"] = a["new_orig"]
            m2 = a["new_meta"]
            if m2.get("q_est"):
                it["q_est"] = max(int(it.get("q_est") or 0), int(m2["q_est"]))
            remove_excl_abs.add(a["new_orig_abs"])
            new_todo.append(it)
        elif a["action"] == "EXCLUDE_CARD":
            it["is_answer_card"] = True
            it["status"] = "答题卡(非题源)"
            excluded.append(it)
        else:
            it["status"] = "纯参考答案(无题源)"
            excluded.append(it)

    if remove_excl_abs:
        cleaned_excl = []
        for ex in excluded:
            rp = dbo.resolve_path(root, ex.get("orig") or "") if ex.get("orig") else None
            if rp and norm_abs(rp) in remove_excl_abs and ex.get("status") == "无答案":
                continue
            cleaned_excl.append(ex)
        excluded = cleaned_excl

    data["todo"] = new_todo
    data["excluded"] = excluded
    tmp = todo_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, todo_path)
    art.render_markdown_for_subject(conf, data)
    return len(actions)


def main():
    ap = argparse.ArgumentParser(description="存量 todo_data.json 配对纠正与脏待办治理")
    ap.add_argument("--plan", action="store_true", help="只读预览")
    ap.add_argument("--execute", action="store_true", help="实际写盘")
    args = ap.parse_args()
    if not args.plan and not args.execute:
        args.plan = True

    targets = [
        ("work_chem9_scan", "化学"),
        ("work_phys9_scan", "物理"),
        ("work_math9_scan", "数学"),
        ("work_chn9_scan", "语文9"),
        ("work_chn8_scan", "语文8"),
        ("work_chn7_scan", "语文7"),
    ]
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    total_changes = 0
    for ws, sub in targets:
        conf, data, actions = inspect_and_plan(ws, sub)
        print(f"=== {ws} ({sub}): 待处置 {len(actions)} 条 ===")
        for a in actions:
            if a["action"] == "FIX_PAIR":
                print(f"  [FIX_PAIR] {a['pid']}: {os.path.basename(a['old_orig'])} -> {os.path.basename(a['new_orig'])}")
            else:
                print(f"  [{a['action']}] {a['pid']}: {os.path.basename(a['orig'])}")
        if args.execute and actions:
            total_changes += apply_actions(conf, data, actions, ts)

    if args.execute and total_changes:
        art.sync_global_root_todo()
        print(f"\n[DONE] 共治理 {total_changes} 条并同步全局 todo_data.json（备份目录: {BACKUP_ROOT}/todo-pairing-{ts}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
