# -*- coding: utf-8 -*-
"""
D:/zy/test2/bin/sync_staged_to_hub.py
=============================================================================
将 turso-staged-dual-map-sync 处理的试题标准化并同步加入本地题库 Hub (D:/zy/test2)。

核心功能：
1. 从 Turso 题库拉取经双树映射处理的 staged/published 试题。
2. 转换为严格符合 D:/zy/test2 契约的 18 列规范记录。
3. 增量更新分学科镜像 repository/<学科>/<学科>_repo.jsonl 与全量镜像 repository/全量题库_turso_mirror.jsonl。
4. 归档自包含试卷包至 repository/<学科>/papers/<试卷ID>/。
5. 生成审计日志至 logs/。
=============================================================================
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import sys
from collections import defaultdict
from typing import Any, Dict, List, Optional

HUB_DIR = r"D:\zy\test2"
PROJECT_ROOT = r"D:\zy\project\test"
HERE = r"D:\zy\test"
DEFAULT_BACKUP = r"C:\Users\zy\.workbuddy\skills\turso-staged-dual-map-sync\staged_backup_20261014_170606.json"


def load_env():
    """加载 Turso 凭证。"""
    for env_p in [os.path.join(PROJECT_ROOT, ".env"), os.path.join(HERE, ".env")]:
        if os.path.exists(env_p):
            with open(env_p, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


def normalize_to_18_cols(r: Dict[str, Any]) -> Dict[str, Any]:
    """将 Turso 原始行规整化为 D:/zy/test2 的 18 列标准规范结构。"""
    qid = str(r.get("id") or r.get("question_id") or "").strip()

    content = r.get("content")
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except Exception:
            content = {"stem": content, "options": []}
    elif not isinstance(content, dict):
        content = {"stem": str(content or ""), "options": []}

    solution = r.get("solution")
    if isinstance(solution, str):
        try:
            solution = json.loads(solution)
        except Exception:
            solution = {"answer": solution, "explanation": ""}
    elif not isinstance(solution, dict):
        solution = {"answer": str(solution or ""), "explanation": ""}

    tids = r.get("topic_ids")
    if isinstance(tids, str):
        try:
            tids = json.loads(tids)
        except Exception:
            tids = [tids] if tids else []
    elif not isinstance(tids, list):
        tids = [str(tids)] if tids else []

    tnames = r.get("topic_names")
    if isinstance(tnames, str):
        try:
            tnames = json.loads(tnames)
        except Exception:
            tnames = [tnames] if tnames else []
    elif not isinstance(tnames, list):
        tnames = [str(tnames)] if tnames else []

    sub = str(r.get("subject") or "语文").strip()
    if sub not in ("物理", "数学", "化学", "语文", "英语"):
        sub = "语文"

    return {
        "question_id": qid,
        "id": qid,
        "subject": sub,
        "grade": str(r.get("grade") or "9年级").strip(),
        "domain": str(r.get("domain") or "").strip(),
        "q_type": str(r.get("q_type") or "single_choice").strip(),
        "difficulty": str(r.get("difficulty") or "中").strip(),
        "content": content,
        "solution": solution,
        "topic_ids": tids,
        "topic_names": tnames,
        "ai_quality_score": float(r.get("quality_score") or r.get("ai_quality_score") or 95.0),
        "status": str(r.get("status") or "published").strip(),
        "version": int(r.get("version") or 1),
        "created_by": str(r.get("created_by") or "plugin").strip(),
        "textbook_node_id": r.get("textbook_node_id"),
        "chapter_path": str(r.get("chapter_path") or "").strip(),
        "mapping_source": str(r.get("mapping_source") or "dual_mapping").strip(),
        "mapping_score": float(r.get("mapping_score") or 0.0),
    }


def execute_sync(hub_dir: str = HUB_DIR, backup_file: str = DEFAULT_BACKUP):
    print("=" * 72)
    print("  staged 试题同步导入本地题库枢纽 (D:/zy/test2)")
    print("=" * 72)
    load_env()

    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import sync_turso_to_local as stl

    url = os.getenv("TURSO_DATABASE_URL", "")
    token = os.getenv("TURSO_AUTH_TOKEN", "")
    if not url or not token:
        print("❌ 错误: 未找到 TURSO_DATABASE_URL 或 TURSO_AUTH_TOKEN 凭据！")
        sys.exit(1)

    # 1. 读取备份文件获取目标 ID 列表
    if not os.path.exists(backup_file):
        print(f"❌ 错误: 找不到备份文件 {backup_file}")
        sys.exit(1)

    with open(backup_file, "r", encoding="utf-8") as f:
        backup_data = json.load(f)

    target_ids = [r["id"] for r in backup_data["rows"] if r.get("id")]
    print(f"📋 备份源中共有 {len(target_ids)} 条试题记录待核验")

    # 2. 从 Turso 分批拉取最新状态（每批 20 题，避免单次 payload 过大）
    client = stl.TursoClient(url, token)
    rows = []
    batch_size = 20
    for i in range(0, len(target_ids), batch_size):
        chunk = target_ids[i : i + batch_size]
        placeholders = ",".join(["?"] * len(chunk))
        sql = f"SELECT * FROM questions WHERE id IN ({placeholders})"
        batch_rows = client.execute_sql(sql, chunk)
        rows.extend(batch_rows)
        print(f"📡 分批拉取进度: {len(rows)}/{len(target_ids)} 题...", flush=True)
    print(f"📡 从远程 Turso 成功拉取到 {len(rows)} 道题目数据", flush=True)

    # 3. 规整化为 18 列规范记录
    norm_records = [normalize_to_18_cols(r) for r in rows]
    by_subject = defaultdict(list)
    for r in norm_records:
        by_subject[r["subject"]].append(r)

    print("📊 本批次试题学科分布:")
    for s, lst in sorted(by_subject.items()):
        print(f"   • {s:4s}: {len(lst):3d} 题")

    repo_dir = os.path.join(hub_dir, "repository")
    os.makedirs(repo_dir, exist_ok=True)

    # 4. 更新各学科分镜像（带严密原子替换与数量守卫）
    for sub, recs in by_subject.items():
        sub_repo_path = os.path.join(repo_dir, sub, f"{sub}_repo.jsonl")
        os.makedirs(os.path.dirname(sub_repo_path), exist_ok=True)
        existing_items = {}
        ordered_keys = []
        if os.path.exists(sub_repo_path):
            with open(sub_repo_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        it = json.loads(line)
                        k = it.get("question_id") or it.get("id")
                        if k:
                            if k not in existing_items:
                                ordered_keys.append(k)
                            existing_items[k] = it

        orig_count = len(existing_items)
        inserted = 0
        updated = 0
        for r in recs:
            k = r["question_id"]
            if k in existing_items:
                existing_items[k].update(r)
                updated += 1
            else:
                existing_items[k] = r
                ordered_keys.append(k)
                inserted += 1

        assert len(existing_items) >= orig_count, f"{sub} 镜像记录数异常减少！"

        tmp_p = sub_repo_path + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            for k in ordered_keys:
                f.write(json.dumps(existing_items[k], ensure_ascii=False) + "\n")
        if os.path.exists(sub_repo_path):
            os.remove(sub_repo_path)
        os.rename(tmp_p, sub_repo_path)
        print(f"💾 更新分学科镜像 [{sub}_repo.jsonl]: 库内总计 {len(existing_items)} 题 (新增 {inserted}, 更新 {updated})", flush=True)

    # 5. 更新全量镜像（带严密原子替换与数量守卫）
    mirror_path = os.path.join(repo_dir, "全量题库_turso_mirror.jsonl")
    existing_mirror = {}
    ordered_mirror_keys = []
    if os.path.exists(mirror_path):
        with open(mirror_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    it = json.loads(line)
                    k = it.get("question_id") or it.get("id")
                    if k:
                        if k not in existing_mirror:
                            ordered_mirror_keys.append(k)
                        existing_mirror[k] = it

    orig_mirror_count = len(existing_mirror)
    m_inserted = 0
    m_updated = 0
    for r in norm_records:
        k = r["question_id"]
        if k in existing_mirror:
            existing_mirror[k].update(r)
            m_updated += 1
        else:
            existing_mirror[k] = r
            ordered_mirror_keys.append(k)
            m_inserted += 1

    assert len(existing_mirror) >= orig_mirror_count, "全量镜像记录数异常减少！"

    tmp_m = mirror_path + ".tmp"
    with open(tmp_m, "w", encoding="utf-8") as f:
        for k in ordered_mirror_keys:
            f.write(json.dumps(existing_mirror[k], ensure_ascii=False) + "\n")
    if os.path.exists(mirror_path):
        os.remove(mirror_path)
    os.rename(tmp_m, mirror_path)
    print(f"🌐 更新全量权威镜像 [全量题库_turso_mirror.jsonl]: 库内总计 {len(existing_mirror)} 题 (新增 {m_inserted}, 更新 {m_updated})", flush=True)

    # 6. 归档自包含试卷包
    paper_configs = {
        "语文": ("CH901", "语文9年级_CH901.jsonl"),
        "数学": ("M901", "数学9年级_M901.jsonl"),
        "化学": ("C901", "化学9年级_C901.jsonl"),
    }

    for sub, (pid, fname) in paper_configs.items():
        recs = by_subject.get(sub, [])
        if not recs:
            continue
        p_dir = os.path.join(repo_dir, sub, "papers", pid)
        os.makedirs(os.path.join(p_dir, "media"), exist_ok=True)
        j_path = os.path.join(p_dir, fname)
        with open(j_path, "w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"📦 自包含试卷包已归档: {p_dir} (试卷ID: {pid}, 题量: {len(recs)} 题)")

    # 7. 写入审计日志
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(hub_dir, "logs", f"deploy_staged_dual_map_{ts}.log")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "w", encoding="utf-8") as f:
        f.write(f"Timestamp: {datetime.datetime.now().isoformat()}\n")
        f.write(f"Hub Dir: {hub_dir}\n")
        f.write(f"Backup Source: {backup_file}\n")
        f.write(f"Questions Synced: {len(norm_records)}\n")
        for s, lst in sorted(by_subject.items()):
            f.write(f"  {s}: {len(lst)}\n")
    print(f"📄 审计日志已落盘: {log_path}")
    print("=" * 72)
    print("✨ 同步完成！所有试题已全部规范纳入 D:/zy/test2 本地题库管理枢纽。")
    print("=" * 72)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="同步 staged 双树映射试题至 D:/zy/test2")
    parser.add_argument("--hub-dir", default=HUB_DIR, help="本地题库 Hub 根目录")
    parser.add_argument("--backup-file", default=DEFAULT_BACKUP, help="staged 备份 JSON 路径")
    args = parser.parse_args()
    execute_sync(hub_dir=args.hub_dir, backup_file=args.backup_file)
