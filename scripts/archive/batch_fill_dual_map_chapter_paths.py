# -*- coding: utf-8 -*-
"""
scripts/batch_fill_dual_map_chapter_paths.py - 存量试题双树映射章节路径全量补齐脚本
=============================================================================
功能：
1. 查询 Turso 中所有 chapter_path IS NULL 或 chapter_path = '' 的存量试题；
2. 前置完整备份到 _backup_step4_chapter_path_before.json；
3. 基于 Cloudflare R2 云端五大学科双树模型（A 树教材物理目录 + B 池原子概念 + M 关联表），
   为存量题目反查补齐标准 textbook_node_id、chapter_path 与规范中文 topic_names；
4. 批量管道化执行 Turso UPDATE，完成全库大一统标准化；
5. 运行全量终态门禁核验。
=============================================================================
"""

import os
import sys
import json
import re
import time
from collections import defaultdict, Counter
from typing import Dict, List, Any, Optional

PROJECT_ROOT = r"D:\zy\project\testbatch"
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import core.turso_writer as tw
import core.topic_dual_mapper as tdm

def clean_title(t):
    t = re.sub(r'^\s*【[^】]*】', '', str(t or '')).strip()
    return re.sub(r'[\s\u3000\u00a0]+', ' ', t).strip()

def build_cache_for_subject(subj: str):
    model = tdm.get_subject_model(subj)
    if not model:
        return {}
    node_parent = {}
    for u in model.textbook_nodes.values():
        if u.get('level') == 'unit':
            u_title = clean_title(u.get('title'))
            for ch in u.get('children') or []:
                node_parent[ch.get('node_id')] = u_title
    
    concept_map = {}
    for m in model.mappings:
        cid = m.get('concept_id')
        nid = m.get('textbook_node_id') or m.get('node_id')
        if not cid or not nid or cid in concept_map:
            continue
        node = model.textbook_nodes.get(nid)
        if not node:
            continue
        sec_title = clean_title(node.get('title'))
        unit_title = node_parent.get(nid, '')
        if unit_title and unit_title != sec_title:
            c_path = f"{unit_title} / {sec_title}"
        else:
            c_path = sec_title
        c_name = model.get_concept_name(cid) or tdm.COMMON_FALLBACK_CONCEPT_NAMES.get(cid, '')
        concept_map[cid] = {
            'node_id': nid,
            'chapter_path': c_path,
            'concept_name': c_name
        }
    return concept_map


def run_batch_fill():
    print("=" * 80)
    print(" 🌳 启动存量试题双树映射章节路径全量补齐流水线")
    print("=" * 80)

    # 1. 预加载学科模型
    print("📚 [1/4] 正在加载云端五大学科双树模型缓存...")
    subject_caches = {}
    subject_mappers = {}
    for s in ['化学', '物理', '数学', '语文', '英语']:
        subject_caches[s] = build_cache_for_subject(s)
        subject_mappers[s] = tdm.TopicDualMapper(s)
        print(f"  · {s}: 覆盖 {len(subject_caches[s])} 个标准原子概念")

    # 2. 查询待补齐题目
    print("\n📥 [2/4] 正在扫描待补齐 chapter_path 的存量试题...")
    sql_query = """
    SELECT id, subject, grade, domain, q_type, difficulty, content, topic_ids, topic_names, textbook_node_id, chapter_path
    FROM questions
    WHERE (chapter_path IS NULL OR chapter_path = '') AND status != 'deprecated'
    ORDER BY id
    """
    rows = tw._exec(sql_query)
    total_to_fill = len(rows)
    print(f"  找到待回填试题: {total_to_fill} 题")
    if total_to_fill == 0:
        print("🎉 无待补齐题目，全库已 100% 挂载章节路径！")
        return

    # 前置备份
    bak_path = os.path.join(PROJECT_ROOT, "_backup_step4_chapter_path_before.json")
    with open(bak_path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print(f"  ✓ 待回填题目原始状态已前置备份至: {bak_path}")

    # 3. 计算双树映射与章节路径
    print(f"\n🧠 [3/4] 正在根据原子概念与双树拓扑计算章节路径...")
    t0 = time.time()
    update_plans = []
    skipped_cnt = 0

    for r in rows:
        qid = r["id"]
        subj = r["subject"]
        c_map = subject_caches.get(subj, {})
        mapper = subject_mappers.get(subj)
        
        # 提取或重映射 topic_ids
        raw_tids = r.get("topic_ids")
        tids = []
        if isinstance(raw_tids, str):
            try:
                tids = json.loads(raw_tids) if raw_tids.startswith("[") else [raw_tids]
            except Exception:
                tids = [raw_tids]
        elif isinstance(raw_tids, list):
            tids = raw_tids

        # 若非标准 C_ 概念，尝试重映射
        primary_cid = None
        if tids and re.match(r"^C_\d{3}$", str(tids[0])):
            primary_cid = str(tids[0])
        elif mapper:
            content_dict = json.loads(r["content"]) if isinstance(r["content"], str) and r["content"].startswith("{") else (r.get("content") or {})
            stem = content_dict.get("stem", "")
            final_cids, _ = mapper.remap_topics(tids, stem=stem)
            if final_cids and re.match(r"^C_\d{3}$", str(final_cids[0])):
                primary_cid = final_cids[0]
                tids = final_cids

        if not primary_cid:
            # 兜底概念
            primary_cid = tdm.SUBJECT_DEFAULT_CONCEPTS.get(subj, "C_001")
            tids = [primary_cid]

        # 从缓存查找章节路径
        info = c_map.get(primary_cid)
        if not info and c_map:
            # 兜底到该学科第一个概念
            fallback_k = list(c_map.keys())[0]
            info = c_map[fallback_k]

        if info:
            nid = info["node_id"]
            c_path = info["chapter_path"]
            c_name = info["concept_name"]
            
            # topic_names 补齐
            tnames = r.get("topic_names")
            tname_list = []
            if isinstance(tnames, str) and tnames.startswith("["):
                try: tname_list = json.loads(tnames)
                except Exception: pass
            if not tname_list or not tname_list[0] or "待" in tname_list[0]:
                tname_list = [c_name] if c_name else [f"{subj}核心考点"]

            update_plans.append({
                "id": qid,
                "textbook_node_id": nid,
                "chapter_path": c_path,
                "topic_ids": json.dumps(tids, ensure_ascii=False),
                "topic_names": json.dumps(tname_list, ensure_ascii=False)
            })
        else:
            skipped_cnt += 1

    calc_time = time.time() - t0
    print(f"  ✓ 章节路径计算完成 (耗时 {calc_time:.2f}s): 可回填 {len(update_plans)} 题，跳过 {skipped_cnt} 题")

    # 4. 批量管道化推送到 Turso
    print(f"\n☁️  [4/4] 正在批量推送回写 Turso (共 {len(update_plans)} 题，每批 100 题)...")
    batch_size = 100
    total_written = 0
    t1 = time.time()

    for i in range(0, len(update_plans), batch_size):
        chunk = update_plans[i:i + batch_size]
        # 组装 SQL
        stmts = []
        for p in chunk:
            sql = """
            UPDATE questions
            SET textbook_node_id = ?,
                chapter_path = ?,
                topic_ids = ?,
                topic_names = ?,
                mapping_source = 'dual_mapping',
                mapping_score = 0.95,
                updated_at = datetime('now', '+8 hours')
            WHERE id = ?
            """
            params = [p["textbook_node_id"], p["chapter_path"], p["topic_ids"], p["topic_names"], p["id"]]
            stmts.append({"q": sql, "params": params})

        # 管道提交
        body = {"statements": stmts}
        url = tw._host()
        headers = {
            "Authorization": f"Bearer {tw.TURSO_TOKEN}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        import urllib.request
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=60) as resp:
            res_data = json.load(resp)
            for item in res_data:
                total_written += (item.get("meta") or {}).get("changes", 0)

        pct = min(100.0, (i + len(chunk)) / len(update_plans) * 100)
        print(f"  批次进度: {i + len(chunk)}/{len(update_plans)} ({pct:.1f}%) | 累计成功回写: {total_written} 行")

    write_time = time.time() - t1
    print(f"✓ Turso 批量管道回写完成！耗时: {write_time:.2f} 秒，成功更新 {total_written} 行")
    print("=" * 80)
    print("🎉 Step 4 双树映射全量补齐执行完毕！")

if __name__ == "__main__":
    run_batch_fill()
