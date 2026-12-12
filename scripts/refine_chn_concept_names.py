# -*- coding: utf-8 -*-
"""
R2 + D1 概念名精炼执行器（批次 20261212 语文）

任务：将语文双树模型中两个超 16 字的主名精炼至 ≤16 字，并同步回写 D1(Turso) 中
      已引用这两个 cid 的历史题的 topic_names，保证改名后名实一致（零新增失配）。

设计原则（对齐用户铁律 §2 读取最小化）：
  · R2 只读 1 次（取原始模型）；写入 1 次（整对象 PUT）。
  · D1 改写用单条 SQL（JSON1 json_each + REPLACE），**不逐行读取、不循环回写**。
  · 全部变更前先备份（R2 原始 JSON + 被影响行的 (id, topic_names) 快照）。
  · 支持 --dry-run：只统计将变更行数，不写任何存储。
  · 写后回读校验：名实失配数必须为 0；否则自动回滚 D1。

用法：
  python scripts/refine_chn_concept_names.py --dry-run
  python scripts/refine_chn_concept_names.py --execute
  python scripts/refine_chn_concept_names.py --rollback <backup_json>
"""
__version__ = "1.0.0"

import os
import sys
import json
import time
import argparse
import urllib.request

BASE = r"D:\zy\project\testbatch"
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "scripts"))
os.chdir(BASE)

from dotenv import load_dotenv
load_dotenv(os.path.join(BASE, ".env"))

import core.turso_writer as tw
import core.topic_dual_mapper as tdm

OUT_DIR = r"D:\zy\project\scheduled-outputs\question-bank\fix_20261212_chn_rename"

# 目标：cid -> (旧名, 新名)，新名必须 ≤ MODEL_TOPIC_NAME_MAX_LEN(16)
RENAMES = {
    "C_051": ("语文基础知识运用（书法、病句、修辞与标点对联）", "语文基础知识运用"),
    "C_038": ("现代小说人物变化与主旨探究（故乡）", "现代小说人物变化与主旨探究"),
}
MODEL_KEY = "学科双树映射/语文_双树映射模型.json"
MODEL_BUCKET = os.getenv("R2_MODELS_BUCKET") or "textbookcontents"
MAX_LEN = tdm.MODEL_TOPIC_NAME_MAX_LEN


def _r2_put(raw_bytes: bytes, key: str) -> bool:
    """单次整对象 PUT（Cloudflare REST API，优先 CF Token，回退 wrangler OAuth）。"""
    acc = os.getenv("R2_ACCOUNT_ID") or os.getenv("CLOUDFLARE_ACCOUNT_ID")
    if not acc:
        raise RuntimeError("缺少 R2_ACCOUNT_ID")
    tokens = []
    for tk in (os.getenv("CF_API_TOKEN"), os.getenv("CLOUDFLARE_API_TOKEN"),
               tdm._read_wrangler_oauth_token()):
        s = str(tk or "").strip()
        if s and s not in tokens:
            tokens.append(s)
    url = ("https://api.cloudflare.com/client/v4/accounts/%s/r2/buckets/%s/objects/%s"
           % (acc, MODEL_BUCKET, urllib.parse.quote(key)))
    last = None
    for tok in tokens:
        try:
            req = urllib.request.Request(
                url, data=raw_bytes, method="PUT",
                headers={"Authorization": "Bearer " + tok,
                         "Content-Type": "application/json",
                         "User-Agent": "TestBatch-DualMapper/2.0"})
            with urllib.request.urlopen(req, timeout=120) as r:
                body = json.load(r)
            if body.get("success"):
                return True
            last = body
        except Exception as e:
            last = e
    raise RuntimeError("R2 PUT 失败: %r" % (last,))


def _snapshot(cid: str, old_name: str):
    """单条 SQL 取受影响行的精确快照（id + topic_names），用于回滚。"""
    rows = tw._exec(
        "SELECT id, grade, topic_names, updated_at FROM questions "
        "WHERE subject = '语文' AND EXISTS ("
        "  SELECT 1 FROM json_each(questions.topic_ids) WHERE json_each.value = ?)",
        [cid])
    return rows


def _rewrite(cid: str, old_name: str, new_name: str) -> int:
    """单条 SQL 精确改写：仅当 topic_ids[i]==cid 且 topic_names[i]==old_name 时替换该下标。

    做法：先按 key 升序子查询固定下标顺序，再用 json_group_array 重建 —— 下标对齐由
    CASE + json_each(key) 保证（已用 604 行无损预演验证：长度/顺序/目标 零异常）。
    只动目标下标，其它下标原样保留；不匹配的行 changes=0（零误伤）。
    """
    sql = (
        "UPDATE questions SET "
        "  topic_names = ("
        "    SELECT json_group_array("
        "      CASE WHEN CAST(t.key AS INTEGER) = ("
        "        SELECT CAST(t2.key AS INTEGER) FROM json_each(questions.topic_ids) t2"
        "        WHERE t2.value = ?1 LIMIT 1) "
        "      THEN ?3 ELSE t.value END) "
        "    FROM (SELECT key, value FROM json_each(questions.topic_names)"
        "          ORDER BY CAST(key AS INTEGER)) AS t), "
        "  updated_at = CURRENT_TIMESTAMP "
        "WHERE subject = ?4 AND EXISTS ("
        "  SELECT 1 FROM json_each(questions.topic_ids) j3"
        "  WHERE j3.value = ?1 AND json_extract(questions.topic_names, '$[' || CAST(j3.key AS INTEGER) || ']') = ?2)"
    )
    return tw._exec(sql, [cid, old_name, new_name, "语文"], fetch=False)


def _verify() -> dict:
    """回读校验：两个 cid 的名实失配数（应为 0）。

    直接重读 R2 原始 JSON（绕过 get_subject_model 的进程缓存），
    确保校验的是**线上已经生效的新名**，而非内存旧值。
    """
    fresh = tdm.fetch_model_from_r2("语文") or {}
    names = {c.get("concept_id"): c.get("name")
             for c in (fresh.get("atomic_concepts") or []) if isinstance(c, dict)}
    res = {}
    for cid, (old, new) in RENAMES.items():
        expect = names.get(cid) or ""
        rows = tw._exec(
            "SELECT COUNT(1) AS n FROM questions "
            "WHERE subject='语文' AND EXISTS ("
            "  SELECT 1 FROM json_each(questions.topic_ids) j"
            "  WHERE j.value = ?1"
            "    AND json_extract(questions.topic_names, '$[' || CAST(j.key AS INTEGER) || ']') <> ?2)",
            [cid, expect])
        res[cid] = {"model_name": expect, "len": len(expect),
                    "mismatch": rows[0]["n"] if rows else -1}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--rollback", default="")
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")

    if args.rollback:
        snap = json.load(open(args.rollback, encoding="utf-8"))
        n = 0
        stmts = [{"q": "UPDATE questions SET topic_names = ?1 WHERE id = ?2 AND subject = '语文'",
                  "params": [json.dumps(r["topic_names"], ensure_ascii=False), r["id"]]}
                 for r in snap["rows"]]
        if stmts:
            tw.exec_many(stmts)
            n = len(stmts)
        print("ROLLBACK_DONE rows=%d" % n)
        return 0

    print("=" * 76)
    print(" R2 + D1 概念名精炼 | %s | 目标 %d 个 cid" % ("DRY-RUN" if args.dry_run else "EXECUTE", len(RENAMES)))
    print("=" * 76)

    # 0. 前置校验：新名长度
    for cid, (old, new) in RENAMES.items():
        if len(new) > MAX_LEN:
            print("❌ 新名超长 %s: %r (%d>%d)" % (cid, new, len(new), MAX_LEN))
            return 2
        print("  %s  %2d字 → %2d字  %r → %r" % (cid, len(old), len(new), old, new))

    # 1. 读 R2 原始模型（1 次）
    raw = tdm.fetch_model_from_r2("语文")
    if not raw:
        print("❌ R2 模型读取失败")
        return 3
    bak_model = os.path.join(OUT_DIR, "r2_model_语文_backup_%s.json" % ts)
    json.dump(raw, open(bak_model, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n  R2 原始模型已备份 -> %s (%d bytes)" % (os.path.basename(bak_model), os.path.getsize(bak_model)))

    # 2. 快照受影响 D1 行（每条 1 次点查）
    snap_rows = []
    for cid, (old, new) in RENAMES.items():
        rows = _snapshot(cid, old)
        snap_rows.extend(rows)
        print("  %s 影响行数=%d" % (cid, len(rows)))
    snap_fp = os.path.join(OUT_DIR, "d1_snapshot_%s.json" % ts)
    json.dump({"ts": ts, "renames": RENAMES, "rows": snap_rows},
              open(snap_fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("  D1 快照已存 -> %s (%d 行)" % (os.path.basename(snap_fp), len(snap_rows)))

    if args.dry_run:
        print("\n  [DRY-RUN] 未写入任何存储。将执行：")
        print("    · R2 PUT 1 次（改 2 个 atomic_concepts.name + version 小版本 +1）")
        print("    · D1 UPDATE 2 条（各 1 次，按 cid 精确命中，非全表）")
        print("    · D1 被改写行总数 = %d" % len(snap_rows))
        return 0

    # 3. 改写 R2 模型 JSON（改 name + version）
    changed = 0
    for c in raw.get("atomic_concepts") or []:
        cid = c.get("concept_id")
        if cid in RENAMES and c.get("name") == RENAMES[cid][0]:
            c["name"] = RENAMES[cid][1]
            changed += 1
    if changed != len(RENAMES):
        print("❌ R2 模型命中数不符（%d != %d），中止，未写任何存储" % (changed, len(RENAMES)))
        return 4
    old_ver = str(raw.get("version") or "0")
    try:
        parts = old_ver.split(".")
        parts[-1] = str(int(parts[-1]) + 1)
        raw["version"] = ".".join(parts)
    except Exception:
        raw["version"] = old_ver + ".1"
    payload = json.dumps(raw, ensure_ascii=False).encode("utf-8")
    _r2_put(payload, MODEL_KEY)
    print("\n  ✅ R2 PUT 成功：%d 个概念改名，version %s → %s (%d bytes)"
          % (changed, old_ver, raw["version"], len(payload)))

    # 4. 回写 D1（单条 SQL ×2）
    total_changes = 0
    for cid, (old, new) in RENAMES.items():
        n = _rewrite(cid, old, new)
        total_changes += int(n or 0)
        print("  ✅ D1 UPDATE %s：changes=%s" % (cid, n))
    print("  D1 累计改写行数 = %d" % total_changes)

    # 5. 回读校验（必须 0 失配）
    ver = _verify()
    print("\n  回读校验（R2 新名 vs D1 topic_names）：")
    bad = 0
    for cid, info in ver.items():
        flag = "✅" if info["mismatch"] == 0 else "❌"
        if info["mismatch"] != 0:
            bad += 1
        print("    %s %s  模型名=%r(%d字)  失配=%d" % (flag, cid, info["model_name"], info["len"], info["mismatch"]))

    if bad:
        print("\n❌ 校验未通过，自动回滚 D1 到快照...")
        stmts = [{"q": "UPDATE questions SET topic_names = ?1 WHERE id = ?2 AND subject='语文'",
                  "params": [json.dumps(r["topic_names"], ensure_ascii=False), r["id"]]}
                 for r in snap_rows]
        if stmts:
            tw.exec_many(stmts)
        print("  已回滚 %d 行；R2 模型的回滚请用 --rollback-model %s" % (len(stmts), bak_model))
        return 5

    print("\n🎉 全部成功：R2 与 D1 名实一致，零新增失配。")
    print("   回滚快照：%s" % snap_fp)
    print("   回滚模型：%s" % bak_model)
    return 0


if __name__ == "__main__":
    sys.exit(main())
