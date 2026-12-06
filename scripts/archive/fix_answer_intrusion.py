# -*- coding: utf-8 -*-
"""
fix_answer_intrusion.py — 全库「答案=题干污染 / 解析伪答案 / 第25章 A-B 树错挂」批量修复器。

配套 audit_answer_mapping.py（同一判据、修复前后可回归对比）。

根因（2026-11-10 M174）：
  make_html.parse_solution 误把解答题「题干复述」贴成【答案】→
  answer_extract.P0_tag 把题干整段回灌 solution.answer → 线上出现答案即题干。
  另：第 25 章教材编码缺精确规则，走章节编码推导撞上第 24 章圆章节概念。

三侧一致性：local（各 work_*_scan 单卷）/ hub（D:/zy/project/testbatch/hub/repository）/ online（Turso）。
  只修 hub 不修线上 → 下次 push_turso_hub 会把旧数据盖回来，故必须三侧同步。

安全约束：
  * 默认 --dry-run，只出清单不写盘；
  * --execute 前强制全量备份（local/hub 原文件 + online 受影响整行 JSONL）；
  * 逐条参数化 UPDATE，绝不整表 DROP/REPLACE；
  * 自动提炼不出真答案的题，写显式占位并进入《人工补录清单》，绝不静默跳过。

用法：
  python scripts/fix_answer_intrusion.py                          # dry-run 全三侧
  python scripts/fix_answer_intrusion.py --scope online --dry-run
  python scripts/fix_answer_intrusion.py --execute               # 备份 + 落盘
  python scripts/fix_answer_intrusion.py --verify                # 只读复核线上残留
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from answer_extract import answer_echoes_stem, extract_answer  # noqa: E402
from core.clean_explanation import clean_explanation           # noqa: E402

HUB_ROOT = r"D:\zy\project\testbatch\hub"
AUDIT_DIR = os.path.join(ROOT, "_tmp_audit")
BACKUP_DIR = os.path.join(AUDIT_DIR, "backup_fix")

ANSWER_PLACEHOLDER = "（源卷答案见解析/配图，本题答案需补录；请对照下方解析作答）"

# 第 25 章「统计与概率」规范名（与 core.topic_dual_mapper.MATH_PROBABILITY_DISPLAY_NAMES 对齐）
CH25_NAME_MAP = {
    "C_069": "必然事件、不可能事件与随机事件",
    "C_070": "列举法求概率与用频率估计概率",
}
OLD_NAME_MAP = {
    "圆内接四边形性质": ("C_071", "C_070"),
    "圆心角弧弦弦心距关系": ("C_069", "C_069"),
    "圆周角定理及其推论": ("C_070", "C_070"),
}

# ── 答案洁净度护栏（2026-11-10 dry-run3 复核后新增）──────────────────────
# 实证证据（fix_dryrun3.json）：
#   ① build_local_index() 只排除了「全量汇总 / 单元测试全集」，没排除「月考全集」，
#      而排序上月考全集最后覆盖 → "】解：（1）方程整理得…" 被当成权威答案回填线上；
#   ② 旧占位「（源卷未提供可提取的答案，请对照原题求解；解析见下方）」同样被回填；
#   ③ extract_answer() 会把解析卷卷首「（2022春•桐城市期末）题干首句…」当答案写回，
#      因前面多了出处括号，answer_echoes_stem() 的 stem.startswith(head) 拦不住，
#      等于修复器自己制造新的题干回灌（M174 同类污染）。
#   ④ 纯 <img> 标签多为解析推导过程中的公式图，不是可读答案。
# 以下判据统一拦住这四类伪答案，宁可降级为显式占位 + 人工清单，绝不写脏数据。
LEGACY_PLACEHOLDER_TOKENS = (
    "源卷未提供", "请对照原题", "答案见解析", "见详细解析", "见详细答案",
    "答案略", "待补充", "TODO",
)
_EXPL_LEAD = re.compile(
    r"^\s*(?:】|\[|【|(?:解|证明|答|可设|由题意|设|因为|根据|由题可知|分析|∵|∴)\s*[:：]?)"
)
_SOURCE_PREFIX = re.compile(r"^(?:（\d{4}[^）]{0,24}）|\(\d{4}[^)]{0,24}\))")
_SUMMARY_FILE = re.compile(r"汇总|全集|合集|remote_sync|单元测试", re.I)


def _norm_text(s: str) -> str:
    """去 HTML 标签、去空白，仅用于文字包含比对。"""
    return re.sub(r"[\s\u3000]+", "", re.sub(r"<[^>]+>", "", str(s or "")))


def is_clean_answer(ans: str, stem: str) -> bool:
    """判断一个候选值能否安全写入 solution.answer（供本地索引与自动提炼共用）。"""
    a = str(ans or "").strip()
    if not a or a == ANSWER_PLACEHOLDER or a in ("见解析", "略", "解析略。", "无"):
        return False
    if any(k in a for k in LEGACY_PLACEHOLDER_TOKENS):
        return False
    if re.fullmatch(r"<img[^>]*>", a, re.I):
        return False
    if answer_echoes_stem(a, stem):
        return False
    core = _SOURCE_PREFIX.sub("", _norm_text(a))
    if _EXPL_LEAD.match(core):
        return False
    st = _norm_text(stem)
    # 卷首出处剥离后，长候选的前 25 字仍落在题干里 → 判定为题干/解析片段回灌
    if len(core) >= 20 and (st.startswith(core[:25]) or core[:25] in st[:120]):
        return False
    return True


def _loads(v, default):
    if isinstance(v, (dict, list)):
        return v
    if isinstance(v, str) and v.strip():
        try:
            return json.loads(v)
        except Exception:
            return default
    return default


def build_local_index():
    """以本地单卷 JSONL 为权威候选，建 qid -> 干净版本 索引。

    只用于「线上记录已被判定为污染、且本地同 qid 有合法答案」时回填，
    避免 M174 这类「源头已修好但线上仍是旧数据」的题被误写成占位。
    只认单卷文件：汇总/全集/remote_sync 一律排除（月考全集里存有解析片段式
    脏答案，旧版因排序靠后会覆盖单卷正确值，实证见 fix_dryrun3.json）。
    """
    idx = {}
    for fp in local_files():
        if _SUMMARY_FILE.search(os.path.basename(fp)):
            continue
        try:
            with open(fp, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    qid = r.get("question_id") or r.get("id")
                    sol = _loads(r.get("solution"), {}) or {}
                    content = _loads(r.get("content"), {}) or {}
                    ans = str(sol.get("answer") or "")
                    stem = str(content.get("stem") or "")
                    if not qid or not is_clean_answer(ans, stem):
                        continue
                    idx[str(qid)] = {
                        "answer": ans,
                        "explanation": str(sol.get("explanation") or ""),
                        "topic_ids": r.get("topic_ids"),
                        "topic_names": r.get("topic_names"),
                    }
        except OSError:
            continue
    return idx


def fix_record(obj: dict, local_index=None):
    """就地修正一条记录，返回 (新记录, 变更列表, 是否需人工补录)。"""
    changes = []
    need_manual = False
    use_local_topic = False
    qid = str(obj.get("question_id") or obj.get("id") or "")

    content = _loads(obj.get("content"), {}) or {}
    solution = _loads(obj.get("solution"), {}) or {}
    if not isinstance(content, dict) or not isinstance(solution, dict):
        return obj, changes, False

    stem = str(content.get("stem") or "")
    ans = str(solution.get("answer") or "")
    expl = str(solution.get("explanation") or "")
    qtype = str(obj.get("q_type") or "short_answer")

    # ① 只剥除「伪【答案】+ 题干复述」块（M174 事故形态）。
    #    普通「解析开头冗余题干」属于历史版式遗留的改善项，不是错误，
    #    不纳入批量改写，避免大范围动生产库；但可作为答案提炼的输入源。
    import re as _re
    cleaned = expl
    if _re.match(r"^\s*【答案】", expl):
        cleaned, stripped = clean_explanation(stem, expl, qtype)
        if stripped:
            expl = cleaned
            changes.append("expl_strip_fake_answer")

    # ② 答案=题干：优先采用本地已核定版本 → 其次从解析提炼 → 最后显式占位
    if answer_echoes_stem(ans, stem):
        authoritative = (local_index or {}).get(qid)
        auth_ans = str((authoritative or {}).get("answer") or "")
        if auth_ans and is_clean_answer(auth_ans, stem):
            solution["answer"] = auth_ans
            if authoritative.get("explanation"):
                solution["explanation"] = authoritative["explanation"]
                expl = authoritative["explanation"]
            # 本地权威版本同时携带第 25 章 A/B 树字段：直接采用，跳过下面的
            # 粗粒度 C071→C070 规则。实证：M174/M175 源头核定为 C_069，
            # 旧规则会把线上统一收敛成 C_070（74 条过度收敛，见 _tmp_audit/topic_realign_all.json）。
            for fld in ("topic_ids", "topic_names"):
                v = authoritative.get(fld)
                if not v:
                    continue
                if isinstance(obj.get(fld), str):
                    obj[fld] = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
                else:
                    obj[fld] = _loads(v, v)
            use_local_topic = True
            changes.append("answer_local_authoritative")
        else:
            if auth_ans:
                changes.append("authoritative_rejected_unsafe")
            cand = extract_answer(cleaned, qtype)
            if is_clean_answer(cand, stem):
                solution["answer"] = cand
                changes.append("answer_auto_extract")
            else:
                if cand:
                    changes.append("auto_extract_rejected_unsafe")
                solution["answer"] = ANSWER_PLACEHOLDER
                changes.append("answer_placeholder_needs_manual")
                need_manual = True

    if expl != str(_loads(obj.get("solution"), {}).get("explanation") or ""):
        solution["explanation"] = expl

    # ③ 第 25 章 A/B 树错挂（仅收敛到「概率初步」章，其它章不动，避免误伤）
    cp = str(obj.get("chapter_path") or "")
    if not use_local_topic and ("第二十五章" in cp or "概率初步" in cp):
        tids = _loads(obj.get("topic_ids"), [])
        tnames = _loads(obj.get("topic_names"), [])
        if isinstance(tids, list) and "C_071" in tids:
            tids = ["C_070" if x == "C_071" else x for x in tids]
            obj["topic_ids"] = tids if not isinstance(obj.get("topic_ids"), str) else json.dumps(tids, ensure_ascii=False)
            changes.append("topic_C071_to_C070")
        if isinstance(tnames, list):
            new_names = []
            for nm in tnames:
                if nm in OLD_NAME_MAP:
                    new_names.append(CH25_NAME_MAP[OLD_NAME_MAP[nm][1]])
                    changes.append("topic_name_normalized")
                elif nm in CH25_NAME_MAP.values():
                    new_names.append(nm)
                else:
                    new_names.append(nm)
            if new_names != tnames:
                obj["topic_names"] = (json.dumps(new_names, ensure_ascii=False)
                                      if isinstance(obj.get("topic_names"), str) else new_names)

    # 写回（保持原字段是 dict 还是 JSON 字符串）
    if isinstance(obj.get("content"), str):
        obj["content"] = json.dumps(content, ensure_ascii=False)
    else:
        obj["content"] = content
    if isinstance(obj.get("solution"), str):
        obj["solution"] = json.dumps(solution, ensure_ascii=False)
    else:
        obj["solution"] = solution

    return obj, changes, need_manual


# ── 三侧扫描与写回 ────────────────────────────────────────────────────────
def local_files():
    return sorted(glob.glob(os.path.join(ROOT, "work_*_scan", "papers", "question_bank", "*.jsonl")))


def hub_files():
    return sorted(glob.glob(os.path.join(HUB_ROOT, "repository", "*", "papers", "*", "*.jsonl")))


def process_jsonl(files, backup_root, execute, report, local_index=None):
    touched = 0
    for fp in files:
        try:
            with open(fp, encoding="utf-8") as f:
                lines = f.readlines()
        except OSError:
            continue
        out, changed_here = [], 0
        for line in lines:
            if not line.strip():
                out.append(line)
                continue
            try:
                obj = json.loads(line)
            except Exception:
                out.append(line)
                continue
            ans_before = str((_loads(obj.get("solution"), {}) or {}).get("answer") or "")
            new, changes, manual = fix_record(obj, local_index)
            if changes:
                changed_here += 1
                report["changes"].append({
                    "scope": "file", "file": fp,
                    "qid": new.get("question_id") or new.get("id"),
                    "changes": changes, "manual": manual,
                    "answer_before": ans_before[:120],
                    "answer_after": str(_loads(new.get("solution"), {}).get("answer") or "")[:120],
                })
                report["counters"].update(changes)
                if manual:
                    report["manual_backlog"].append({
                        "qid": new.get("question_id") or new.get("id"),
                        "file": fp,
                        "stem_head": str(_loads(new.get("content"), {}).get("stem") or "")[:100],
                        "expl_head": str(_loads(new.get("solution"), {}).get("explanation") or "")[:150],
                    })
                out.append(json.dumps(new, ensure_ascii=False) + "\n")
            else:
                out.append(line if line.endswith("\n") else line + "\n")
        if changed_here and execute:
            rel = os.path.relpath(fp, ROOT).replace("..", "__EXT__")
            bak = os.path.join(backup_root, "files", rel)
            os.makedirs(os.path.dirname(bak), exist_ok=True)
            shutil.copy2(fp, bak)
            tmp = fp + ".tmp_fix"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(out)
            os.replace(tmp, fp)
        touched += changed_here
        if changed_here:
            report["files_touched"].append({"file": fp, "rows": changed_here})
    return touched


def online_rows():
    import core.turso_writer as tw
    return tw._exec(
        "SELECT id, subject, grade, domain, q_type, difficulty, content, solution, "
        "topic_ids, topic_names, chapter_path, textbook_node_id, mapping_source, "
        "mapping_score, quality_score, status FROM questions")


def process_online(backup_root, execute, report, local_index=None):
    rows = online_rows()
    updates = []
    for r in rows:
        ans_before = str((_loads(r.get("solution"), {}) or {}).get("answer") or "")
        new, changes, manual = fix_record(dict(r), local_index)
        if not changes:
            continue
        updates.append((new, changes, manual))
        report["counters"].update(changes)
        report["changes"].append({
            "scope": "online", "qid": new.get("id"), "changes": changes, "manual": manual,
            "answer_before": ans_before[:120],
            "answer_after": str(_loads(new.get("solution"), {}).get("answer") or "")[:120],
        })
        if manual:
            report["manual_backlog"].append({
                "qid": new.get("id"), "subject": new.get("subject"),
                "stem_head": str(_loads(new.get("content"), {}).get("stem") or "")[:100],
                "expl_head": str(_loads(new.get("solution"), {}).get("explanation") or "")[:150],
            })

    if execute and updates:
        # 备份：受影响行的完整字段（含修复前原值）
        os.makedirs(backup_root, exist_ok=True)
        bak = os.path.join(backup_root, "online_rows_before.jsonl")
        with open(bak, "w", encoding="utf-8") as f:
            for r in rows:
                if any(u[0].get("id") == r.get("id") for u in updates):
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
        report["online_backup"] = bak

        import core.turso_writer as tw
        sql = ("UPDATE questions SET solution=?, topic_ids=?, topic_names=?, updated_at=CURRENT_TIMESTAMP "
               "WHERE id=?")
        done = 0
        for new, changes, _ in updates:
            tw._exec(sql, [new.get("solution"), new.get("topic_ids"), new.get("topic_names"), new.get("id")],
                     fetch=False)
            done += 1
            if done % 25 == 0:
                print(f"  [online] 已更新 {done}/{len(updates)} ...")
        report["online_updated"] = done
    return len(updates)


def verify_online():
    import core.turso_writer as tw
    rows = tw._exec("SELECT id, subject, content, solution, topic_ids, topic_names, chapter_path FROM questions")
    echo = fake_all = fake_targeted = conflict = placeholder = 0
    for r in rows:
        c = _loads(r.get("content"), {}) or {}
        s = _loads(r.get("solution"), {}) or {}
        stem, ans, expl = str(c.get("stem") or ""), str(s.get("answer") or ""), str(s.get("explanation") or "")
        if answer_echoes_stem(ans, stem):
            echo += 1
        if ans == ANSWER_PLACEHOLDER:
            placeholder += 1
        _, stripped = clean_explanation(stem, expl)
        if stripped:
            # 宽口径：所有「解析开头冗余题干」历史版式遗留（不属本次批量改写范围）
            fake_all += 1
            # 窄口径：本次修复目标「以【答案】开头的伪答案块」，验收应归零
            if re.match(r"^\s*【答案】", expl):
                fake_targeted += 1
        cp = str(r.get("chapter_path") or "")
        tids = str(r.get("topic_ids") or "")
        if ("第二十五章" in cp or "概率初步" in cp) and "C_071" in tids:
            conflict += 1
    return {"online_rows": len(rows), "answer_echo_remaining": echo,
            "fake_answer_expl_all_historical": fake_all,
            "fake_answer_expl_targeted": fake_targeted,
            "ch25_C071_remaining": conflict,
            "placeholder_pending_manual": placeholder}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", default="all", choices=["local", "hub", "online", "all"])
    ap.add_argument("--execute", action="store_true", help="真正落盘（默认仅 dry-run）")
    ap.add_argument("--dry-run", action="store_true", help="显式声明只出清单不写盘（默认行为）")
    ap.add_argument("--verify", action="store_true", help="只读复核线上残留，不做任何修改")
    ap.add_argument("--backup-dir", default=BACKUP_DIR)
    ap.add_argument("--report", default=os.path.join(AUDIT_DIR, "fix_report.json"))
    args = ap.parse_args()

    if args.verify:
        print(json.dumps(verify_online(), ensure_ascii=False, indent=2))
        return 0

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_root = os.path.join(args.backup_dir, stamp) if args.execute else None
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "mode": "execute" if args.execute else "dry-run",
        "scope": args.scope,
        "counters": Counter(), "changes": [], "files_touched": [],
        "manual_backlog": [], "online_backup": None, "online_updated": 0,
    }
    scopes = ["local", "hub", "online"] if args.scope == "all" else [args.scope]
    local_index = build_local_index() if ("hub" in scopes or "online" in scopes) else None
    report["local_authoritative_index"] = len(local_index or {})
    if "local" in scopes:
        n = process_jsonl(local_files(), backup_root, args.execute, report)
        report["local_rows_changed"] = n
    if "hub" in scopes:
        n = process_jsonl(hub_files(), backup_root, args.execute, report, local_index)
        report["hub_rows_changed"] = n
    if "online" in scopes:
        n = process_online(backup_root, args.execute, report, local_index)
        report["online_rows_changed"] = n

    report["counters"] = dict(report["counters"])
    report["backup_dir"] = backup_root
    os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("=" * 74)
    print(f"批量修复 [{'EXECUTE' if args.execute else 'DRY-RUN'}] scope={args.scope}")
    print("=" * 74)
    for k in ("local_rows_changed", "hub_rows_changed", "online_rows_changed"):
        print(f"  {k:24s} = {report.get(k, 0)}")
    print("  变更类型:", report["counters"])
    print(f"  需人工补录: {len(report['manual_backlog'])} 条")
    if backup_root:
        print("  备份目录:", backup_root)
    print("  报告:", args.report)
    if not args.execute:
        print("\n  ⚠️ 当前为 dry-run，未写任何数据。确认清单后加 --execute 执行。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
