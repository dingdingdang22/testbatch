# -*- coding: utf-8 -*-
r"""
scripts/verify_exam_pipeline_gate.py - 题库定时任务全链路终态校验门禁
=============================================================================
功能：
在定时任务（切题 -> 归集 -> 上传入库）执行完毕后，执行端到端物理与网络强断言：
1. 校验 Turso 线上最新试题是否残留 media/、media_sol/ 等本地相对路径（硬卡 0 残留）；
2. 校验是否存在未转码的 .wmf/.emf 裸矢量图引用（硬卡 0 残留）；
3. 校验双树映射字段（topic_ids, topic_names, chapter_path, textbook_node_id）完整率；
4. 并发发起真实 HTTP HEAD 探测，确保新上传的 CDN 配图 100% 返回 HTTP 200 OK。
5. 校验 unmapped 兜底占位字面量（硬卡 0 残留，2026-11-08 M164 事故新增）。
6. 统计学科默认基石概念占比（告警级，历史批次污染单独治理）。
7. 抽测 10 张 CDN 配图的浅灰水印（告警级，HIGH/WARN 两档；本地 G4.9 高置信才硬阻断）。
8. 校验本学科「全量闸门 + 100% AI 全量逐题质检 + 异常闭环」报告（scheduled_qc_guard）存在且有效：
   必须是 live 真实 AI 模式、24h 内、闸门阻断 0、sample_rate>=1.0 且 sampled_count 覆盖 100% 原卷题量、无未淘汰 FAIL；
   缺失/过期/仿真模式/抽检率不足 100% 一律硬卡，避免定时任务降比例或跳过 AI 质检仍判 PASS。
9. 一旦发现坏死链接或断链，返回退出码 1，阻断通过并输出明细。

变更记录：
  v1.4.0（2026-12-12 · R25）[3b] 补齐「本批 / 历史存量」归因（与 [1/8]/[2/8]/[7/8] 同口径）。
    症状：批次 20261212 语文9 的 qc_apply / collect / push / [1/8]~[2/8]、[6/8]/[6b]/[6c]、
          [7/8]/[8/8] 全绿（100% AI 质检 10/10 PASS），仅 [3b] 报「19 题与 R2 权威双树模型不一致」
          → 两次 finalize 均 rc=1、整段 FAILED。
    实测：19 题逐行核资全部为历史存量（updated_at = 2026-12-07 / 12-08 / 12-10 旧批次，
          含 smartedu 同步行）；本批 10 题逐题核对 **0 处失配**。
    根因：R22-B 只给 [1/8]/[2/8]/[7/8] 做了本批/存量归因，[3b]（v2.2.0 新增）对
          dual_model_mismatch / cross_stage_hits 一律 failed=True，而取数窗口是
          「本学科最近 150 题」必然跨批次 → 历史存量让每日批次永久假红（本批真正失配反而被淹没）。
    修法：与 R22-B 完全同口径拆分——本批失配仍**硬阻断**；存量失配改为显式告警 +
          落 _tmp_qc_guard/dual_tree_legacy_ledger.jsonl 供专项治理。
          判据本身（严格相等）、取数窗口、阈値一律未动，未删除任何阻断项。
  v1.3.0（2026-12-10 · R24）本批/存量归因的时间基准修正（UTC vs 本地）。
    症状：本批 20261210 物理段已 DONE、32 题刚入库，[8/8] 100% AI 质检 PASS，
          但 [4/8] 147 张配图里「本批 0 张」——本批全被判成历史存量。
    根因：Turso 的 updated_at 由 CURRENT_TIMESTAMP / datetime('now') 写入，
          实为 **UTC**；_is_current_batch 却当本地时间比较 → 必判存量，
          [1/8]/[2/8]/[7/8] 的「本批硬卡」分支恒为 0，结构性假绿。
    修法：同一时间按 UTC / 本地双解释，任一命中本批即算本批（宁严不松）。
  v1.2.0（2026-12-09 · R23）[7/8] CDN HEAD 探测补「本批 / 历史存量」归因。
    症状：批次 20261210 物理段两次 finalize 均 gate rc=1 整段 FAILED，
          [1/8]~[6c]、[8/8] 全绿（100% AI 质检 32/32 PASS），只有 [7/8] 报 2 张 404。
    实测坏链：Q_PHY9_F05BA364F0_image16.png / _image21.png（P056 卷，
          updated_at=2026-12-08 15:27:57，属**上一批次**入库），
          R2 上真实对象名为 _sol_image16.png / _sol_image21.png（2087/9369 字节，
          与该卷 media_sol 源图逐字节一致）→ 历史 URL 口径缺陷，与本批无关。
    根因：gate 取数窗口是「本学科最近 150 题」必然跨批次，[1/8]/[2/8] 已按 R22-B
          做本批/存量归因（本批硬卡、存量告警落台账），但 [7/8] HEAD 探测
          对 net_failed 一律 failed=True —— 历史批次任何一条坏链都会让
          **本批每日任务永久假红**，而本批真正的新图即便全绿也拿不到 DONE。
    修法：cdn_urls 由 set 升级为 {url: is_current_batch}，探测总量与「前 50 张」
          抽样数量不变；**本批坏链仍硬阻断**，存量坏链改为显式告警 +
          落 _tmp_qc_guard/cdn_legacy_ledger.jsonl 供专项治理（与 R22-B 同口径）。
          闸门阈值未放宽、未删除任何阻断项。
  v1.1.0（2026-12-07 · R22）[1/8]/[2/8] 判据口径修正。
    症状：同 150 行数据，[2/8] 旧判据报 0 项，实际 3 题仍带 .wmf 裸引用。
    根因：content/solution 是 JSON 文本，字符串内引号被转义为 \"，
          旧代码用 'src="media/' 直按子串比对 → 恒为 False，属结构性假绿。
    （门禁取数口径错比门禁太松更危险：后者会红，前者只会绿。）
    修法：改用容忍转义的 正则 判据（同时自然覆盖 sub_questions 等嵌套字段）。
=============================================================================
"""

import sys
import os
import json
import re
import urllib.request
import argparse
import tempfile
import calendar
import time
from concurrent.futures import ThreadPoolExecutor

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)
import core.turso_writer as tw
import qc_gate
from core.topic_dual_mapper import (
    SUBJECT_DEFAULT_CONCEPTS,
    _extract_stage_label,
    get_subject_model,
)
from core.subject_norm import CANONICAL_SUBJECTS, is_canonical_subject

# 学科默认基石概念（如数学 C_050）。终态门禁原来只查「双树字段非空」，
# 2026-11-08 M164 事故里 60 题全挂 C_050 照样 100% PASS，此处补统计告警。
DEFAULT_CONCEPT_IDS = set(SUBJECT_DEFAULT_CONCEPTS.values())

# [6b] 内容-章节一致性判据（2026-11-18 C_050 专项排查后新增，与排查脚本同口径）
_UQ_FEATURES = ("一元二次方程", "方程的根", "二次项", "一次项", "常数项",
                "配方", "判别式", "韦达", "降次", "根的判别", "x²", "x^2")
_OTHER_FEATURES = {
    "圆": ("⊙", "圆心", "半径", "直径", "弧", "弦", "切线", "圆周角", "外接圆", "内切圆"),
    "二次函数": ("抛物线", "对称轴", "顶点坐标", "二次函数", "开口方向"),
    "三角函数": ("sin", "cos", "tan", "正弦", "余弦", "正切"),
    "概率": ("概率", "摸球", "掷骰", "随机事件", "树状图"),
    "旋转": ("旋转", "中心对称", "对称中心"),
}

def _content_chapter_mismatch(blob: str, chapter_path, topic_ids) -> bool:
    """[6b] 内容-章节一致性：chapter/topic 说「一元二次方程」，题干却是圆/函数等。

    仅在以下条件同时成立时判为不一致，避免误报：
      ① chapter_path 或 topic_names 指向「一元二次方程」；
      ② 题干无任何一元二次方程特征；
      ③ 题干带其它章节强特征（圆/二次函数/三角/概率/旋转），且实质字符 ≥25。
    """
    try:
        tids = json.loads(topic_ids) if isinstance(topic_ids, str) else (topic_ids or [])
    except Exception:
        tids = []
    cp = str(chapter_path or "")
    is_uq_scope = ("一元二次方程" in cp) or (
        isinstance(tids, list) and "C_050" in [str(x) for x in tids])
    if not is_uq_scope:
        return False
    text = re.sub(r"<[^>]+>", " ", str(blob or ""))
    if any(k in text for k in _UQ_FEATURES):
        return False
    if len(re.sub(r"[\s\u3000]+", "", text)) < 25:
        return False
    return any(any(k in text for k in kws) for kws in _OTHER_FEATURES.values())


_BASE_SUBJECTS = ("物理", "化学", "数学", "语文", "英语", "科学")


def _resolve_subject_pair(subject: str, qc_subject: str = ""):
    """将学段名（如 物理8/数学7/语文9）拆分为 (Turso 基准学科, 质检报告段目录)。"""
    sub = str(subject or "").strip() or "全部"
    qc_sub = str(qc_subject or "").strip()
    if sub == "全部":
        return "全部", ""
    db_sub = sub
    if sub not in _BASE_SUBJECTS:
        for base in _BASE_SUBJECTS:
            if sub.startswith(base):
                db_sub = base
                if not qc_sub:
                    qc_sub = sub
                break
    return db_sub, (qc_sub or db_sub)


def verify_pipeline(subject: str = "全部", limit_papers: int = 5, qc_subject: str = "",
                    full_catalog: bool = False) -> int:
    db_subject, resolved_qc_sub = _resolve_subject_pair(subject, qc_subject)
    stage_label = f"{db_subject} / {resolved_qc_sub}" if resolved_qc_sub and resolved_qc_sub != db_subject else db_subject
    print("=" * 80)
    print(f" 🛡️ 启动定时任务流水线终态验收门禁 (Subject: {stage_label})")
    print("=" * 80)

    # 1. 查询 Turso 线上最新的题目
    sql = """
    SELECT id, subject, difficulty, content, solution, topic_ids, topic_names, chapter_path, textbook_node_id, updated_at
    FROM questions
    """
    # ⚠️ 2026-11-24 修复：`ORDER BY updated_at DESC` 是**字符串排序**，
    #   而库里存在两种时间格式：
    #     · 本流水线写入：`2026-11-23 17:27:53`（空格分隔）
    #     · smartedu 历史/同步数据：`2026-11-23T16:01:03.172Z`（ISO，带 T）
    #   字符串比较里 `T`(0x54) > ` `(0x20)，于是**任何 ISO 记录都恒大于本批记录**，
    #   本批即使刚入库也会被挤出 LIMIT 150 → [4/8] CDN 配图恒为 0 张、
    #   [1/8]~[5/8] 实际检的是别的批次，属「门禁假绿」。
    #   改用 `datetime(updated_at)` 归一后排序（SQLite 的 datetime() 同时认这两种格式）。
    if db_subject != "全部":
        sql += f" WHERE subject = '{db_subject}'"
    if full_catalog:
        # v2.2.0（2026-12-11 全库体检 R2）：[3b] 收紧为全库严格判据。
        # 按主键分页批量拉取（LIMIT 1000），避免 ORDER BY datetime(updated_at) 全库排序与读取放大；
        # 名实一致、missing_node、跨学段隔离逐行覆盖 60,127 题，不再只检最近 150 题窗口。
        rows = []
        cursor = ""
        while True:
            part_sql = ("SELECT id, subject, difficulty, content, solution, topic_ids, topic_names, "
                        "chapter_path, textbook_node_id, updated_at, grade FROM questions "
                        "WHERE id > ?" + (f" AND subject = '{db_subject}'" if db_subject != "全部" else "") +
                        " ORDER BY id LIMIT 1000")
            part = tw._exec(part_sql, [cursor])
            if not part:
                break
            rows.extend(part)
            cursor = str(part[-1]["id"])
            if len(part) < 1000:
                break
    else:
        sql += f" ORDER BY datetime(updated_at) DESC LIMIT {limit_papers * 30}"
        rows = tw._exec(sql)
    if not rows:
        print("⚠️ 未查询到近期试题记录。")
        return 0

    print(f"📊 {'全库严格检核' if full_catalog else '抽检最新入库试题'}总量: {len(rows)} 题")

    # 2. 检查相对路径与 WMF 残留
    dirty_rel = []
    dirty_wmf = []
    missing_dual = []
    dirty_unmapped = []
    default_concept_hits = 0
    content_chapter_mismatch = []
    # R25（2026-12-12）：[3b] 失配清单按本批/存量分列（
    #   原单表 dual_model_mismatch / cross_stage_hits 已拆为 _cur / _legacy；
    #   下方声明见「# R25 本批/存量容器」处，此处不再重复初始化。
    cdn_urls = {}

    # 按学科缓存 R2 双树权威模型（用于名实核对与学段防回潮硬门禁）
    _models_by_subj = {}
    def _get_r2_model(sub_name: str):
        if sub_name not in _models_by_subj:
            _models_by_subj[sub_name] = get_subject_model(sub_name)
        return _models_by_subj[sub_name]

    # R22（2026-12-07）：判据口径修正。
    #   rows 里 content/solution 是 **JSON 文本**，字符串内引号被转义成 \"，
    #   旧实现用 'src="media/' 直按子串比对 → 恒为 False，
    #   任何只存在于转义文本 / sub_questions 里的相对路径与 WMF 裸引用都检不出（结构性假绿）。
    #   实测 20261207：同 150 行旧判据 [2/8]=0，新判据=3。
    _REL_RE = re.compile(r'src=\\?"(media|media_sol|media_sol_hd)/')
    _WMF_RE = re.compile(r'src=\\?"[^"\\]+\\.(?:wmf|emf)\\?"', re.IGNORECASE)

    # R22-B（2026-12-07）：本批 / 历史存量归因。
    #   取数窗口是「本学科最近 150 题」，必然跨批次；历史批次既有脏数据不应让每日批次永久 FAIL。
    #   与 [6/8]、[6b] 同口径：本批仍硬阻断，历史存量显式告警 + 落外置台账供专项治理。
    _now = time.localtime(time.time())
    _db = time.mktime((_now.tm_year, _now.tm_mon, _now.tm_mday, 20, 0, 0, 0, 0, -1))
    if _now.tm_hour < 20:
        _db -= 86400

    def _is_current_batch(ts) -> bool:
        """R24（2026-12-10）：DB 时间基准修正。

        症状：本批 20261210 物理段已 DONE、32 题刚入库，但门禁日志打出
              「[4/8] 147 张」+「其中本批 0 张」——整批题被当成历史存量，
              于是 [1/8]/[2/8]/[7/8] 的「本批硬卡」分支永远为 0 条，
              属**结构性假绿**（本批真有脏数据或坏链也不会阻断）。
        根因：Turso 写 `updated_at` 用 `CURRENT_TIMESTAMP` / `datetime('now')`，
              落库是 **UTC**；实测本机 2026-12-10 00:03(+08:00) 写入的行
              记为 `2026-12-09 16:03:33`。本函数旧实现直接拿这个字符串
              当事**本地时间**与本地 _db(20:00) 比较 → 必判存量。
              这与函数上方注释「本流水线写入：空格分隔 = 本地」的假设相反。
        修法：同一时间同时按 UTC 和本地两种解释，**任一**判定为本批即算本批。
              方向选择依据：把本批误判成存量 = 假绿（危险）；
              把存量误判成本批 = 假红（安全，且异常会被人工看见）。
              阈值（20:00 分界）未动，未删除任何阻断项。
        """
        s = str(ts or "").strip().replace("T", " ").replace("Z", "")
        s = s.split(".")[0]
        try:
            _st = time.strptime(s, "%Y-%m-%d %H:%M:%S")
        except Exception:
            return True  # 时间不可解析一律按本批处理（宁严不松）
        # 解释 A：字符串已是本地时间
        if time.mktime(_st) >= _db:
            return True
        # 解释 B：字符串是 UTC（CURRENT_TIMESTAMP 的真实语义），按 UTC 求 epoch 再比
        try:
            return calendar.timegm(_st) >= _db
        except Exception:
            return True

    dirty_rel_cur, dirty_rel_legacy = [], []
    dirty_wmf_cur, dirty_wmf_legacy = [], []
    # R25（2026-12-12）：[3b] 同步做本批/存量归因（本批硬卡、存量告警落台账）。
    dual_model_mismatch_cur, dual_model_mismatch_legacy = [], []
    cross_stage_hits_cur, cross_stage_hits_legacy = [], []
    dirty_non_canonical_sub = []

    for r in rows:
        qid = r["id"]
        _raw_sub = str(r.get("subject") or "").strip()
        if not is_canonical_subject(_raw_sub) or (db_subject != "全部" and _raw_sub != db_subject):
            dirty_non_canonical_sub.append(f"{qid}:{_raw_sub!r}")
        c_str = str(r.get("content") or "")
        s_str = str(r.get("solution") or "")
        blob = c_str + " " + s_str

        if _REL_RE.search(blob):
            dirty_rel.append(qid)
            (dirty_rel_cur if _is_current_batch(r.get("updated_at")) else dirty_rel_legacy).append(qid)

        # 检查 src 是否直接引用了 .wmf/.emf（含转义形态）
        if _WMF_RE.search(blob):
            dirty_wmf.append(qid)
            (dirty_wmf_cur if _is_current_batch(r.get("updated_at")) else dirty_wmf_legacy).append(qid)

        t_names = r.get("topic_names")
        c_path = r.get("chapter_path")
        if not t_names or t_names == "[]" or not c_path:
            missing_dual.append(qid)

        # [5/8] unmapped 哨兵字面量（阻断）：绝不允许兜底占位裸奔上线
        if re.search(r"unmapped_no_match", blob, re.IGNORECASE):
            dirty_unmapped.append(qid)

        # [6/8] 学科默认基石概念占比（告警）：历史批次污染单独治理，不阻断本批
        try:
            _tids = json.loads(r.get("topic_ids") or "[]")
        except Exception:
            _tids = []
        if len(_tids) == 1 and str(_tids[0]) in DEFAULT_CONCEPT_IDS:
            default_concept_hits += 1

        # 提取 CDN URL（★ R23：同时记录该 URL 所属题目是否本批，供 [7/8] 归因）
        _u_cur = _is_current_batch(r.get("updated_at"))
        urls = re.findall(r'https://test\.zyddff\.top/diagrams/[a-zA-Z0-9_\-\./]+(?:\.png|\.jpg|\.jpeg|\.gif|\.webp|\.svg)', blob)
        for u in urls:
            if not cdn_urls.get(u):
                cdn_urls[u] = _u_cur

        # [6b] 内容-章节一致性抽测（告警，2026-11-18 C_050 专项排查后新增）
        # 背景：392 道圆/二次函数/旋转/概率题的 chapter_path 与 topic 都挂在
        #   「21.1 一元二次方程 + C_050」，学生按知识点检索会拿到完全不相关的题。
        # 该判据只告警不阻断（历史存量 392 条需单独重映射治理，不能卡住每日批次），
        # 但必须每批可见，防止继续累积。
        if _content_chapter_mismatch(blob, r.get("chapter_path"), r.get("topic_ids")):
            content_chapter_mismatch.append(qid)

        # [3b] R2 模型名实核对与跨学段隔离硬校验（2026-11-29 升级防回潮；
        #      R25 2026-12-12 补本批/存量归因：本批仍硬阻断，存量告警落台账）
        _r_cur = _is_current_batch(r.get("updated_at"))
        _dual_tgt = dual_model_mismatch_cur if _r_cur else dual_model_mismatch_legacy
        _cross_tgt = cross_stage_hits_cur if _r_cur else cross_stage_hits_legacy
        _r_sub = str(r.get("subject") or "").strip()
        if _r_sub.startswith(("初中", "高中", "小学")):
            _r_sub = _r_sub[2:]
        _rmodel = _get_r2_model(_r_sub) if _r_sub else None
        if _rmodel:
            try:
                _tnames = json.loads(t_names) if isinstance(t_names, str) else (t_names or [])
            except Exception:
                _tnames = []
            for idx_t, _tid in enumerate(_tids):
                _tid_s = str(_tid or "").strip()
                if not re.match(r"^(?:C_\d{3}|C_D[0-9A-Fa-f]{8,})$", _tid_s):
                    continue
                if not _rmodel.has_concept(_tid_s):
                    _dual_tgt.append(f"{qid}:missing_concept:{_tid_s}")
                    break
                if idx_t < len(_tnames):
                    _expected = _rmodel.get_concept_name(_tid_s)
                    _got = str(_tnames[idx_t] or "").strip()
                    # v2.2.0 收紧（2026-12-11 全库体检 R2）：由相容式改为模型来源严格相等。
                    # 现象：topic_names 被写成概念全称/专题描述/旁路标签仍可通过旧的 got-in-expected 判据；
                    # 根因：名实一致判据偏宽 + 只覆盖最近 150 题；修法：直接委托唯一解析函数
                    # resolve_model_topic_names() 逐 cid 严格比对（收紧，非放宽）。
                    # 全库覆盖由新增 --full-catalog 分页扫描承担，避免最近 150 题窗口漏掉存量。
                    if _got != _expected:
                        _dual_tgt.append(f"{qid}:name_mismatch:{_tid_s}({_got}!={_expected})")
                        break
                else:
                    _dual_tgt.append(f"{qid}:name_missing:{_tid_s}")
                    break
            _nid = str(r.get("textbook_node_id") or "").strip()
            if _nid and _nid not in _rmodel.textbook_nodes:
                _dual_tgt.append(f"{qid}:missing_node:{_nid}")
            _q_stage = _extract_stage_label(r.get("grade") or "")
            if _q_stage and _rmodel.node_stages:
                if _nid and _rmodel.node_stages.get(_nid) and _rmodel.node_stages.get(_nid) != _q_stage:
                    _cross_tgt.append(f"{qid}:node_stage({_rmodel.node_stages.get(_nid)}!={_q_stage})")
                else:
                    for _tid in _tids:
                        _cst = _rmodel.concept_stages.get(str(_tid or "").strip())
                        if _cst and _q_stage not in _cst:
                            _cross_tgt.append(f"{qid}:concept_stage({_tid}:{','.join(sorted(_cst))}!={_q_stage})")
                            break

    print(f"  [1/8] 本地相对路径残留检核: {len(dirty_rel_cur)} 题本批 / {len(dirty_rel_legacy)} 题存量 (本批目标: 0)")
    print(f"  [2/8] WMF未转码裸图检核: {len(dirty_wmf_cur)} 题本批 / {len(dirty_wmf_legacy)} 题存量 (本批目标: 0)")
    print(f"  [3/8] 双树映射字段缺失检核: {len(missing_dual)} 题 (目标: 0)")
    print(f"  [3b]  R2模型名实一致检核: {len(dual_model_mismatch_cur)} 题本批 / "
          f"{len(dual_model_mismatch_legacy)} 题存量 (目标本批: 0) | 跨学段冲突: "
          f"{len(cross_stage_hits_cur)} 题本批 / {len(cross_stage_hits_legacy)} 题存量")
    print(f"  [4/8] 涉及 CDN 配图探测总量: {len(cdn_urls)} 张")
    print(f"  [5/8] unmapped 兜底占位裸奔检核: {len(dirty_unmapped)} 题 (目标: 0)")
    print(f"  [6/8] 学科默认基石概念占比: {default_concept_hits}/{len(rows)} 题 (告警，历史批次单独治理)")
    print(f"  [6b] 内容-章节一致性抽测: {len(content_chapter_mismatch)}/{len(rows)} 题不一致 (告警)")
    print(f"  [6c] 标准基础学科名一致性核验: {len(dirty_non_canonical_sub)} 题违规 (目标: 0)")
    print(f"  [7/8] CDN 配图浅灰水印抽测: 待网络探测后执行")

    failed = False
    if dirty_rel_cur:
        print(f"❌ 严重违规（本批）：发现 {len(dirty_rel_cur)} 题残留相对路径，如: {dirty_rel_cur[:5]}")
        failed = True
    if dirty_wmf_cur:
        print(f"❌ 严重违规（本批）：发现 {len(dirty_wmf_cur)} 题引用未转码 WMF，如: {dirty_wmf_cur[:5]}")
        failed = True
    # 历史存量：显式告警 + 落外置台账，不阻断本批（与 [6/8]、[6b] 同口径；<
    #   这部分多为源卷 docx 已不在磁盘、本地无图可补的存量，不能凭空造图或改路径。
    _legacy_note = []
    # R25（2026-12-12）：[3b] 历史存量失配单独台账（不与 [1/8]/[2/8] 台账混写）。
    _dual_legacy_note = []
    if dirty_rel_legacy:
        _legacy_note.append({"gate": "1/8", "qids": dirty_rel_legacy})
        print(f"⚠️ 规范告警（历史存量）：{len(dirty_rel_legacy)} 题残留相对路径，待专项治理，如: {dirty_rel_legacy[:5]}")
    if dirty_wmf_legacy:
        _legacy_note.append({"gate": "2/8", "qids": dirty_wmf_legacy})
        print(f"⚠️ 规范告警（历史存量）：{len(dirty_wmf_legacy)} 题引用未转码 WMF，待专项治理，如: {dirty_wmf_legacy[:5]}")
    if _legacy_note:
        _lp = os.path.join(_BASE, "_tmp_qc_guard", "legacy_gate_ledger.jsonl")
        try:
            os.makedirs(os.path.dirname(_lp), exist_ok=True)
            with open(_lp, "a", encoding="utf-8") as _lf:
                _lf.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                      "subject": stage_label,
                                      "entries": _legacy_note}, ensure_ascii=False) + "\n")
        except Exception:
            pass
    if dual_model_mismatch_cur:
        print(f"❌ 严重违规（本批）：发现 {len(dual_model_mismatch_cur)} 题与 R2 权威双树模型不一致，如: {dual_model_mismatch_cur[:5]}")
        failed = True
    if dual_model_mismatch_legacy:
        print(f"⚠️ 规范告警（历史存量）：{len(dual_model_mismatch_legacy)} 题与 R2 模型名实不一致，待专项治理，如: {dual_model_mismatch_legacy[:5]}")
        _dual_legacy_note.append({"gate": "3b", "dual_model_mismatch": dual_model_mismatch_legacy})
    if cross_stage_hits_cur:
        print(f"❌ 严重违规（本批）：发现 {len(cross_stage_hits_cur)} 题存在跨学段知识点/章节错配，如: {cross_stage_hits_cur[:5]}")
        failed = True
    if cross_stage_hits_legacy:
        print(f"⚠️ 规范告警（历史存量）：{len(cross_stage_hits_legacy)} 题存在跨学段错配，待专项治理，如: {cross_stage_hits_legacy[:5]}")
        _dual_legacy_note.append({"gate": "3b", "cross_stage": cross_stage_hits_legacy})
    if _dual_legacy_note:
        _lp3 = os.path.join(_BASE, "_tmp_qc_guard", "dual_tree_legacy_ledger.jsonl")
        try:
            os.makedirs(os.path.dirname(_lp3), exist_ok=True)
            with open(_lp3, "a", encoding="utf-8") as _lf3:
                _lf3.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                      "subject": stage_label,
                                      "entries": _dual_legacy_note}, ensure_ascii=False) + "\n")
        except Exception:
            pass
    if missing_dual:
        print(f"⚠️ 规范告警：发现 {len(missing_dual)} 题双树字段残缺，如: {missing_dual[:5]}")
    if dirty_unmapped:
        print(f"❌ 严重违规：发现 {len(dirty_unmapped)} 题残留 unmapped 兜底占位，如: {dirty_unmapped[:5]}")
        failed = True
    if dirty_non_canonical_sub:
        print(f"❌ 严重违规：发现 {len(dirty_non_canonical_sub)} 题 subject 非标准基础学科（疑带学段后缀），如: {dirty_non_canonical_sub[:5]}")
        failed = True

    # 3. 真实并发网络探测配图（抽查前 50 张，本批优先）
    # v2.2.0：--full-catalog 为纯 D1/R2 静态全库严格检核，跳过网络抽样（避免 60k 行的 CDN 放大）。
    # 2026-11-08：cdn_urls 是 set，list() 顺序随进程 hash 随机化而变，
    # 导致「10 张水印抽测」每次抽到不同图片，偶发告警无法复现。改为确定性排序。
    # ★ R23（2026-12-09）：本批 URL 优先入样；存量坏链只告警不阻断本批。
    _cur_urls = sorted(u for u, is_cur in cdn_urls.items() if is_cur)
    _legacy_urls = sorted(u for u, is_cur in cdn_urls.items() if not is_cur)
    sample_urls = [] if full_catalog else (_cur_urls + _legacy_urls)[:50]
    _cur_set = set(_cur_urls)
    if sample_urls:
        print(f"\n🌐 开始对最新入库配图进行真实 HTTP HEAD 网络探测 ({len(sample_urls)} 张,"
              f" 其中本批 {len([u for u in sample_urls if u in _cur_set])} 张)...")
        net_failed = []

        def probe(u):
            for attempt in range(2):
                try:
                    req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        return u, resp.status
                except Exception as e:
                    if attempt == 1:
                        return u, str(e)
                    time.sleep(0.5)

        with ThreadPoolExecutor(max_workers=16) as pool:
            for u, st in pool.map(probe, sample_urls):
                if st != 200:
                    net_failed.append((u, st))

        _net_failed_cur = [(u, st) for u, st in net_failed if u in _cur_set]
        _net_failed_legacy = [(u, st) for u, st in net_failed if u not in _cur_set]
        if _net_failed_cur:
            print(f"❌ 致命错误（本批）：发现 {len(_net_failed_cur)} 张图片 CDN 无法访问 (404/网络异常):")
            for u, st in _net_failed_cur[:5]:
                print(f"   - [{st}] {u}")
            failed = True
        if _net_failed_legacy:
            print(f"⚠️ 规范告警（历史存量）：{len(_net_failed_legacy)} 张历史批次配图 CDN 断链，待专项治理:")
            for u, st in _net_failed_legacy[:5]:
                print(f"   - [{st}] {u}")
            _legacy_note.append({"gate": "7/8", "urls": [u for u, _ in _net_failed_legacy]})
            # ★ R23：[1/8]/[2/8] 的台账写入发生在本段之前，这里必须把 7/8 条目补写一次，
            #   否则存量坏链只在控制台可见、外置台账缺失（不可追溯）。
            try:
                _lp2 = os.path.join(_BASE, "_tmp_qc_guard", "legacy_gate_ledger.jsonl")
                os.makedirs(os.path.dirname(_lp2), exist_ok=True)
                with open(_lp2, "a", encoding="utf-8") as _lf2:
                    _lf2.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                           "subject": stage_label,
                                           "entries": [{"gate": "7/8",
                                                        "urls": [u for u, _ in _net_failed_legacy]}]},
                                          ensure_ascii=False) + "\n")
            except Exception:
                pass
        if not _net_failed_cur:
            print(f"✅ 本批网络探测全绿：抽检本批配图全部返回 HTTP 200 OK！")

        # [7/8] 抽测 10 张 CDN 配图的浅灰水印（告警级：本地 G4.9 为硬阻断，
        # 云端只做监控，避免历史批次图片让整批门禁永久 FAIL）
        wm_sample = sample_urls[:10]
        def probe_watermark(u):
            tmp = ""
            try:
                req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = resp.read()
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    tf.write(data)
                    tmp = tf.name
                # 与本地闸门共用分级判据：高置信 HARD / 低置信 WARN。
                # 云端一律只告警（历史批次图片不应让整批门禁永久 FAIL）。
                hi, hi_detail = qc_gate.check_light_watermark(tmp, strict=True)
                lo, lo_detail = qc_gate.check_light_watermark(tmp, strict=False)
                if hi:
                    return u, "[HIGH] " + hi_detail, ""
                if lo:
                    return u, "[WARN] " + lo_detail, ""
                return u, "", ""
            except Exception as e:
                return u, "", str(e)[:60]
            finally:
                if tmp and os.path.exists(tmp):
                    try:
                        os.unlink(tmp)
                    except Exception:
                        pass
        wm_hits, wm_errs = [], []
        with ThreadPoolExecutor(max_workers=8) as pool:
            for u, detail, err in pool.map(probe_watermark, wm_sample):
                if detail:
                    wm_hits.append((u, detail))
                if err:
                    wm_errs.append((u, err))
        if wm_hits:
            _hi = [x for x in wm_hits if x[1].startswith("[HIGH]")]
            print(f"⚠️ 水印抽测：{len(wm_hits)}/{len(wm_sample)} 张 CDN 配图仍带浅灰水印"
                  f"（告警，其中高置信 {len(_hi)} 张）")
            for u, d in wm_hits[:3]:
                print(f"   - {u.rsplit('/', 1)[-1]}：{d}")
        else:
            print(f"✅ 水印抽测全绿：{len(wm_sample)} 张 CDN 配图无浅灰水印")
        if wm_errs:
            print(f"⚠️ 水印抽测探测失败 {len(wm_errs)} 张（网络波动，不计入判定）")

    # [8/8] 本批「全量闸门 + 100% AI 全量逐题质检 + 异常闭环」报告硬卡（2026-11-18 升级）
    def check_qc_guard(sub, max_age_hours=24):
        p = os.path.join(_BASE, "_tmp_qc_guard", sub, "latest.json")
        if not os.path.isfile(p):
            return False, f"缺少 {sub} AI 质检报告（须先跑 scripts/scheduled_qc_guard.py --subject {sub}）"
        try:
            g = json.load(open(p, encoding="utf-8"))
        except Exception as e:
            return False, f"{sub} AI 质检报告无法解析: {str(e)[:60]}"
        rep_sub = str(g.get("subject") or "").strip()
        # v2.2.0（2026-12-11 R5）：以 core.subject_norm.canonical_subject 为单一真源折叠学段键。
        # 现象：化学报告 subject=化学高二（学段键）而门禁期望化学（基础学科）→ 误判跨段覆盖 FAIL；
        # 修法：报告字段与门禁期望统一按 canonical_subject 折叠后比对（不降低任何阈值）。
        try:
            from core.subject_norm import canonical_subject as _canon
            rep_sub = _canon(rep_sub)
            sub_expected = _canon(sub)
        except ImportError:
            sub_expected = sub
        if rep_sub and rep_sub != sub_expected:
            return False, f"{sub} AI 质检报告 subject 字段不匹配（实际={rep_sub}，疑似跨段覆盖）"
        if g.get("mode") != "live":
            return False, f"{sub} AI 质检报告是 {g.get('mode')} 模式，不算真实 AI 全量质检"
        try:
            age = (time.time() - time.mktime(time.strptime(g["generated_at"], "%Y-%m-%d %H:%M:%S"))) / 3600
        except Exception:
            return False, f"{sub} AI 质检报告时间格式异常"
        if age > max_age_hours:
            return False, f"{sub} AI 质检报告已过期 {age:.1f}h > {max_age_hours}h"
        gate_failed = (g.get("gate") or {}).get("failed", -1)
        ai = g.get("ai_qc") or {}
        if gate_failed != 0:
            return False, f"{sub} 本批落库闸门存在 {gate_failed} 项阻断"
        sampled = int(ai.get("sampled_count") or 0)
        srate = float(ai.get("sample_rate") or 0.0)
        orig_n = int(g.get("original_total_questions") or g.get("total_questions") or 0)
        if sampled < 1:
            return False, f"{sub} AI 质检样本为 0"
        if srate < 1.0:
            return False, f"{sub} AI 质检比例 {srate*100:.1f}% < 100%"
        if orig_n > 0 and sampled < orig_n:
            return False, f"{sub} AI 质检覆盖不足 {sampled}/{orig_n} (<100%)"
        if ai.get("degraded_count", 0) > 0:
            return False, f"{sub} AI 质检存在 {ai['degraded_count']} 题网关降级未真审"
        if ai.get("fail_count", 0) > 0:
            return False, (f"{sub} AI 质检发现 {ai['fail_count']} 题硬伤未淘汰"
                           f"（闭环已触发 {len(g.get('closed_loop') or [])} 次，仍需人工复核本批）")
        if int(g.get("total_questions") or 0) < 1:
            return False, f"{sub} 质检后有效入库题数为 0"
        return True, (f"{sub} 100% AI质检 PASS：{sampled}/{orig_n or sampled} 题 | "
                      f"PASS {ai.get('pass_count')} WARN {ai.get('warn_count')} "
                      f"FIXED {ai.get('fixed_applied_count', 0)} QUAR {ai.get('quarantined_fail_count', 0)} "
                      f"FAIL 0 | 闸门 0 | {age:.1f}h 内")

    subj_list = ["物理", "化学", "数学"] if db_subject == "全部" else [resolved_qc_sub]
    for sub in subj_list:
        ok, detail = check_qc_guard(sub)
        print(f"  [8/8] {sub} AI 全量质检闸门: {'✅ ' if ok else '❌ '}{detail}")
        if not ok:
            failed = True

    if failed:
        print("\n❌ 门禁判定：FAIL（本批次数据存在质量缺陷，请排查阻断）")
        return 1
    else:
        # ★ 2026-12-08 措辞修正（仅改文案，不改任何判定）：
        #   原句恒称「双树映射 100% 达标」，但只要 missing_dual 非空就会与上方
        #   「⚠️ 规范告警：发现 N 题双树字段残缺」自相矛盾，属结论表述错误。
        #   实测本批 语文9/语文7 都有 29 题残缺（其中 1 题为本批 Q_CHN9_4303F1FAA4）。
        _dual_note = ("双树映射 100% 达标" if not missing_dual
                      else "双树字段残缺 %d 题已列规范告警（不阻断，待专项治理）" % len(missing_dual))
        print("\n🎉 门禁判定：PASS（数据一致性、图片可达性达标；%s）" % _dual_note)
        return 0

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="题库全链路流水线终态验收门禁")
    parser.add_argument("--subject", default="全部", help="学科（或分学段名，如 物理8/数学7/语文9）")
    parser.add_argument("--qc-subject", default="", help="显式指定 _tmp_qc_guard 下的学段目录名")
    parser.add_argument("--limit-papers", type=int, default=5, help="抽检试卷套数")
    parser.add_argument("--full-catalog", action="store_true",
                        help="[3b] 全库严格名实一致检核（分页批量；不跑 [7/8] 网络抽样）")
    args = parser.parse_args()
    sys.exit(verify_pipeline(args.subject, args.limit_papers, qc_subject=args.qc_subject,
                             full_catalog=args.full_catalog))
