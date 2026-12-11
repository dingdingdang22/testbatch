# -*- coding: utf-8 -*-
r"""
push_turso_hub.py - 本地题库唯一指定官方上传入口
=============================================================================
核心铁律（强制执行）：
1. 唯一合法数据源：本脚本强制且仅从当前工程的 hub 目录（默认 D:\zy\project\testbatch\hub）读取试题数据与配图，
   任何来自外部分散路径（如 work_*_scan 或 local_question_bank）的直接上传请求
   将被一律就地阻断，严防私自绕过归集源直接上库！
2. 自闭环质检：逐卷逐题通过 G1~G13 门禁，对双树映射原子 C_ 概念缺失做自愈修复；
   出现裂图、空答案等严重违规的试卷自动隔离至 <hub_root>\quarantine\。
3. 媒体并发上云：真实读取本地配图上传至 Cloudflare R2 diagrams/ 桶，
   并将相对路径全面重写为 https://test.zyddff.top CDN 绝对直链。
4. 18 列规范入库：以完备的 18 列契约分批推送到 Turso exam-db-dofee 数据库。
5. 成功自动归档：入库成功后将 incoming/ 试卷包移动至 repository/<学科>/papers/ 归档，
   并同步增量刷新本地权威镜像。

变更记录：
  v1.2.1（2026-12-07 · R34）入库学科名强约束拦截（防数学7/数学8等学段键入库）。
    症状：数学7/8 切题阶段误将「数学7」「数学8」写入 JSONL subject 并顺畅入库 Turso。
    修法：validate_single_question 与 to_turso_record 强制校验 subject 必须属于
          VALID_SUBJECTS 且与目标学科完全一致，否则阻断并隔离至 quarantine。
  v1.2.0（2026-12-07 · R21）复合题 sub_questions 配图未 CDN 化。
    症状：语文阅读/综合性学习等复合题的子题 stem 仍为 <img src="media/imageN.png">，入库后学生端子题配图裂图；
          终态门禁 [1/8]「本地相对路径残留」只扫顶层 content/solution 字段，恒报 0，属假绿。
    根因：collect_images_from_record() 与 to_turso_record() 均未遍历 sub_questions，
          子题内的 <?img> 既不收集上传也不重写路径，原样透传入库。
    修法：新增 iter_sub_texts()；两函数均补 sub_questions（stem/options/answer/analysis/explanation）；
          「改写后仍残留相对路径」硬断言因 content 含 sub_questions 而自然覆盖到子题。
    影响面：线上存量 38 题（全为语文）已被探针锁定，待原位修复。
   v1.4.0（2026-12-11 · 体检 R3/G4.7）入库前 `_sol_` 命名空间护栏。
     症状：历史 Q_MATH9 / Q_CHEM9 / Q_PHY9 卷族 556 题、1,491 次 G4.7 命中；
           题干与解析复用完全相同的 CDN URL，解析图未走 `_sol_` 隔离命名空间。
     根因：to_turso_record 改写后直接组装 18 列记录，validate_single_question 只校验
           本地物理配图，未复用 qc_gate.check_media_namespace_integrity(phase='push')；
           CDN 化后的「同题同裸文件名未 _sol_ 隔离」可穿透入库。
     修法：新增 assert_media_namespace_integrity()，对改写后的线上记录调用同一判据，
           命中即硬失败并阻断该卷入库；入库阶段解析图 URL 必须带 `_sol_` 隔离。
     影响面：只拦截/隔离新的错配记录，不放宽任何既有闸门阈值；存量按外置证据台账修复。
  v1.3.0（2026-12-10 · M182 事故全链路根治）入库强隔离、句中公式禁剥离与解析截图硬阻断。
    症状：1) `p_media_tasks` 用卷级 `task_key` 作键，同卷多题共用 `image6.png` 时后者覆盖前者 QID 命名
            （线上 543 题出现跨题 QID 图片 URL），且 `rewrite_qid_scoped_urls` 正则误写 `\\d`/`\\s` 失效；
          2) `to_turso_record` 无条件剥离题干句中 `qb-block-figure` 到 `svg_diagram` 致「方程的根是（）」断句；
          3) `validate_single_question` 未校验【解析】截图混入题干/选项及陈旧 PNG 未随 WMF 刷新。
    修法：1) 媒体上传任务与映射表改为 `(qid, task_key)` 题级隔离并修复 `rewrite_qid_scoped_urls` 正则；
          2) 句中混排块图禁止剥离进 `svg_diagram`，原位降级为 `inline-img qb-inline-formula` 保留；
          3) `validate_single_question` 同步接入 G4.18（解析截图/陈旧 PNG/纯章节标题伪题）。
=============================================================================
"""

from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import json
import mimetypes
import os
import re
import shutil
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional, Set, Tuple

__version__ = "1.4.0"  # 2026-12-11 体检 R3/G4.7：入库前 `_sol_` 命名空间护栏

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = HERE
DEFAULT_HUB_ROOT = os.path.join(HERE, "hub")

# 加载 .env
_CANDIDATE_ENVS = [
    os.path.join(HERE, ".env"),
]
for _env in _CANDIDATE_ENVS:
    if os.path.exists(_env):
        try:
            import dotenv
            dotenv.load_dotenv(_env)
        except ImportError:
            with open(_env, "r", encoding="utf-8") as _f:
                for _line in _f:
                    _line = _line.strip()
                    if not _line or _line.startswith("#") or "=" not in _line:
                        continue
                    _k, _v = _line.split("=", 1)
                    os.environ.setdefault(_k.strip(), _v.strip().strip("\"'"))

while HERE in sys.path:
    sys.path.remove(HERE)
sys.path.insert(0, HERE)

import boto3
import core.turso_writer as tw
from core.cloudflare_publisher import CloudflarePublisher
from core.topic_dual_mapper import TopicDualMapper
from core.score_cleaner import clean_stem, clean_option
from core.ad_filter_module import clean_ad_text
from core.image_enhancer import clean_image_file
from core.table_render import md_tables_to_html, has_md_table
import qc_gate

# ★ 2026-11-12 源卷章节保留：入库前兜底补齐 + 双树映射优先证据
_SC_DIR = os.path.dirname(os.path.abspath(__file__))
if _SC_DIR not in sys.path:
    sys.path.insert(0, _SC_DIR)
try:
    from source_chapter import (
        load_paper_source_chapter, attach_source_chapter, resolve_atree,
        read_source_chapter_from_record,
    )
except ImportError:
    try:
        from core.source_chapter import (
            load_paper_source_chapter, attach_source_chapter, resolve_atree,
            read_source_chapter_from_record,
        )
    except ImportError:
        load_paper_source_chapter = attach_source_chapter = None
        resolve_atree = read_source_chapter_from_record = None

# 学科映射与标识
SUBJECT_SLUGS = {
    "物理": "phy9",
    "数学": "math9",
    "化学": "chem9",
    "语文": "chi9",
    "英语": "eng9",
}
VALID_SUBJECTS = tuple(SUBJECT_SLUGS.keys())
VALID_DIFF = {"易", "较易", "中", "较难", "难"}
CTYPES = {
    "png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg",
    "gif": "image/gif", "webp": "image/webp", "svg": "image/svg+xml"
}

_MAPPERS: Dict[str, TopicDualMapper] = {}
_CACHE_LOCK = threading.Lock()
_UPLOAD_CACHE: Dict[str, str] = {}
# 媒体清洗/远端一致性告警：旧实现用 `except: pass` 静默吞掉清洗异常，
# 导致水印是否真的被清掉无从追溯。此处全部留痕，收尾时统一打印。
MEDIA_WARNINGS: List[str] = []


def get_topic_mapper(subject: str) -> TopicDualMapper:
    global _MAPPERS
    if subject not in _MAPPERS:
        _MAPPERS[subject] = TopicDualMapper(subject)
    return _MAPPERS[subject]


def ensure_record_dual_mapping(subject: str, rec: dict) -> None:
    """双树映射入库前自愈防护网（v2.2.0：topic_names 只由模型唯一真源解析）。

    修复记录 2026-12-11：现象=线上 topic_names 大面积为概念全称/专题描述/旁路标签（G3 13,412 命中）；
    根因=写入端接受调用方传入的 topic_names 与本地字典/启发式兜底链；修法=topic_names 一律由
    core.topic_dual_mapper.resolve_model_topic_names() 按 topic_ids 重算，不接受 rec 自带值；
    模型缺概念/主名超长 → ModelTopicNameError 向上传播，落 MODEL_UPDATE_REQUIRED 队列并保持 staged。
    影响面：push_turso_hub.ensure_record_dual_mapping；G3/G3.3 闸门阈值零改动。
    """
    raw_tids = rec.get("topic_ids") or []
    has_c = any(str(x).startswith("C_") for x in raw_tids)
    has_path = bool(rec.get("chapter_path"))

    if not has_c or not has_path:
        mapper = get_topic_mapper(subject)
        if mapper:
            content = rec.get("content") or {}
            stem = str(content.get("stem", "") if isinstance(content, dict) else "")
            domain = str(rec.get("domain", ""))
            sc = read_source_chapter_from_record(content) if read_source_chapter_from_record else None
            try:
                dual_res = mapper.resolve_dual_tree_all(
                    raw_tids, stem=stem, domain=domain, source_chapter=sc)
            except TypeError:
                # core 版 mapper 尚未同步新参数 → 显式降级留痕，绝不静默吞掉
                dual_res = mapper.resolve_dual_tree_all(raw_tids, stem=stem, domain=domain)
                rec.setdefault("_provenance", {})["dual_mapper_source_chapter_degraded"] = True
            rec["topic_ids"] = dual_res["topic_ids"]
            if dual_res["textbook_node_id"] and not rec.get("textbook_node_id"):
                rec["textbook_node_id"] = dual_res["textbook_node_id"]
            if dual_res["chapter_path"] and not rec.get("chapter_path"):
                rec["chapter_path"] = dual_res["chapter_path"]
            rec["mapping_source"] = dual_res["mapping_source"]
            rec["mapping_score"] = dual_res["mapping_score"]

    # ★ 唯一真源收口：无论是否触发上面的重映射，topic_names 一律由模型按 topic_ids 重算。
    # 绝不沿用 rec 自带 topic_names、绝不回退本地字典/domain、绝不截断。
    from core.topic_dual_mapper import resolve_model_topic_names, ModelTopicNameError, model_topic_name_evidence, emit_model_update_required
    try:
        rec["topic_names"] = resolve_model_topic_names(subject, rec.get("topic_ids") or [],
                                                       evidence={"paper": rec.get("question_id") or rec.get("id")})
        rec["mapping_source"] = rec.get("mapping_source") or "dual_model_recompute"
    except ModelTopicNameError as e:
        emit_model_update_required(subject, model_topic_name_evidence(
            subject, e, {"question_id": rec.get("question_id") or rec.get("id"),
                         "domain": rec.get("domain"), "entry": "push_turso_hub"}))
        raise  # 模型补齐并回读通过前，该题绝不入库


def ensure_record_source_chapter(subject: str, rec: dict, pid: str, paper_dir: str) -> None:
    """历史卷/外部入口兜底：没挂 content.source_chapter 时从卷目录补回。

    只在能读到卷首证据时写字段；绝不用题干关键词或 AI 猜一个章节补上。
    """
    if not load_paper_source_chapter or not attach_source_chapter:
        return
    content = rec.get("content")
    if isinstance(content, str):
        try:
            content = json.loads(content)
            rec["content"] = content
        except Exception:
            return
    if not isinstance(content, dict):
        return
    if isinstance(content.get("source_chapter"), dict):
        return
    papers_root = os.path.dirname(paper_dir)
    work_root = os.path.dirname(papers_root)
    sc = load_paper_source_chapter(
        pid, papers_root,
        todo_data_path=os.path.join(work_root, "todo_data.json"))
    if not sc:
        return
    mapper = get_topic_mapper(subject)
    if mapper and resolve_atree:
        resolve_atree(sc, mapper, subject=subject)
    attach_source_chapter(rec, sc)
    resolved = sc.get("resolved")
    if isinstance(resolved, dict) and resolved.get("textbook_node_id"):
        cur_nid = str(rec.get("textbook_node_id") or "")
        cur_cp = str(rec.get("chapter_path") or "")
        keep_finer = False
        if resolved.get("matched_by") == "unit_only" and cur_cp and mapper and getattr(mapper, "model", None):
            u_node = (mapper.model.textbook_nodes or {}).get(resolved["textbook_node_id"])
            if isinstance(u_node, dict):
                child_nids = {c.get("node_id") for c in (u_node.get("children") or [])}
                keep_finer = cur_nid in child_nids
        if not keep_finer:
            rec["textbook_node_id"] = resolved["textbook_node_id"]
            rec["chapter_path"] = resolved.get("chapter_path") or ""


def load_hub_cache(hub_root: str):
    global _UPLOAD_CACHE
    cache_file = os.path.join(hub_root, "cache", "r2_upload_cache.json")
    if os.path.exists(cache_file):
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                _UPLOAD_CACHE = json.load(f)
            print(f"[CACHE] 已加载 Hub R2 缓存 {len(_UPLOAD_CACHE)} 条")
        except Exception as e:
            print(f"[WARN] 加载缓存失败: {e}")
            _UPLOAD_CACHE = {}


def save_hub_cache(hub_root: str):
    global _UPLOAD_CACHE
    cache_file = os.path.join(hub_root, "cache", "r2_upload_cache.json")
    with _CACHE_LOCK:
        try:
            os.makedirs(os.path.dirname(cache_file), exist_ok=True)
            with open(cache_file + ".tmp", "w", encoding="utf-8") as f:
                json.dump(_UPLOAD_CACHE, f, ensure_ascii=False, indent=2)
            if os.path.exists(cache_file):
                os.remove(cache_file)
            os.rename(cache_file + ".tmp", cache_file)
        except Exception as e:
            print(f"[WARN] 保存 Hub 缓存失败: {e}")


def iter_sub_texts(sub_list) -> List[str]:
    """R21（2026-12-07）：遍历复合题 sub_questions 内所有可能承载 <img> 的文本字段。

    旧实现只处理顶层 content/solution 字段，子题（stem/answer/analysis/solution/options）
    里的 <img src="media/..."> 既不收集也不改写 → 相对路径原样入库、学生端子题配图裂图，
    且终态门禁 [1/8] 只扫顶层字段，检不出该残留（实测线上 38 题受影响）。
    """
    out: List[str] = []
    if not isinstance(sub_list, list):
        return out
    for s in sub_list:
        if not isinstance(s, dict):
            continue
        for k in ("stem", "answer", "analysis", "explanation"):
            v = s.get(k)
            if isinstance(v, str) and v:
                out.append(v)
        for o in s.get("options") or []:
            if isinstance(o, str) and o:
                out.append(o)
    return out


def collect_images_from_record(rec: dict) -> List[Tuple[str, str]]:
    """提取试题内容与解析中的所有 (subdir, img_name) 媒体引用二元组。"""
    items = []
    c = rec.get("content") or {}
    for k in ["stem", "shared_passage", "shared_material"]:
        for m in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', str(c.get(k) or "")):
            items.append((m.group(1), m.group(2)))
    for o in c.get("options", []) or []:
        for m in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', str(o)):
            items.append((m.group(1), m.group(2)))
    for t in c.get("tables", []) if isinstance(c.get("tables"), list) else []:
        for m in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', str(t)):
            items.append((m.group(1), m.group(2)))
    # R21：复合题子题内的配图引用（语文阅读/综合性学习为主）
    for st in iter_sub_texts(c.get("sub_questions")):
        for m in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', st):
            items.append((m.group(1), m.group(2)))
    s = rec.get("solution") or {}
    for k in ["answer", "explanation"]:
        for m in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', str(s.get(k) or "")):
            items.append((m.group(1), m.group(2)))
    seen = set()
    res = []
    for pair in items:
        if pair not in seen:
            seen.add(pair)
            res.append(pair)
    return res


def rewrite_text(text: str, url_map: Dict[str, str]) -> str:
    out = text
    for sub_fname, url in url_map.items():
        out = out.replace(f'src="{sub_fname}"', f'src="{url}"')
        # 兼容高清目录前缀映射
        if sub_fname.startswith("media_sol/"):
            raw_fn = sub_fname.split("/", 1)[1]
            out = out.replace(f'src="media_sol_hd/{raw_fn}"', f'src="{url}"')
    return out


def rewrite_qid_scoped_urls(text: str, qid: str) -> str:
    """把历史同名碰撞产生的跨题 CDN URL 归一到当前题目命名空间。

    R2 key 必须按 QID 隔离；旧数据可能把 Q_other_imageN 写进当前题。
    仅处理 diagrams URL 的图片文件名，不修改普通文本中的 QID。
    """
    if not text or not qid:
        return text
    return re.sub(
        r'(https?://[^"\s]+/diagrams/[^/"\s]+/)Q_[A-Z]+\d*_[A-F0-9]{10}_(image[^/"\s]+)',
        lambda m: m.group(1) + qid + '_' + m.group(2),
        text,
    )


def to_turso_record(subject: str, rec: dict, url_map: Dict[str, str], url_list: List[str]) -> dict:
    if subject not in VALID_SUBJECTS:
        raise ValueError(f"非法入库目标学科: {subject!r}，必须属于 {VALID_SUBJECTS}")
    rec_sub = str(rec.get("subject") or "").strip()
    if rec_sub != subject:
        raise ValueError(f"拒绝入库非标准或跨学科记录 {rec.get('question_id')}: subject={rec_sub!r} != {subject!r}")
    ensure_record_dual_mapping(subject, rec)
    qid = str(rec.get("question_id") or rec.get("id") or "")
    content = dict(rec.get("content") or {})
    raw_stem = rewrite_qid_scoped_urls(rewrite_text(str(content.get("stem", "")), url_map), qid)

    # 智能图文解析：分离题干中的独立大图与行内公式，杜绝独立大图以内联方式混排在文本流中
    diagram_urls = []

    # 1. 如果已有合法的 svg_diagram 且为独立图，优先保留
    orig_svg = str(content.get("svg_diagram") or "")
    if orig_svg and not orig_svg.startswith("<svg"):
        try:
            items = json.loads(orig_svg) if orig_svg.startswith("[") else [orig_svg]
        except Exception:
            items = [orig_svg]
        for u in items:
            u_rewritten = rewrite_text(str(u), url_map)
            # ★ 防御：rewrite_text 只替换 src="..."，纯文本 "media/xxx.png"
            #   不会被重写。若本地误填了相对路径，绝不能让它进线上 svg_diagram。
            if u_rewritten and not u_rewritten.startswith(("http://", "https://", "<svg")):
                continue
            if u_rewritten and not any(x in u_rewritten for x in ("sol_image", "_fml", "inline")):
                if u_rewritten not in diagram_urls:
                    diagram_urls.append(u_rewritten)

    # 2. 从题干中将独立大图（非行内公式大图）剥离出来，题干只保留文字与行内公式
    def _is_inline_sentence_img(raw_str: str, start: int, end: int) -> bool:
        """若 <img> 嵌在同一自然行句中（前后紧邻同行文本而非换行独立段），判定为句内公式，禁剥离。"""
        line_start = raw_str.rfind("\n", 0, start) + 1
        line_end = raw_str.find("\n", end)
        if line_end == -1:
            line_end = len(raw_str)
        before = re.sub(r"<[^>]+>", "", raw_str[line_start:start]).strip()
        after = re.sub(r"<[^>]+>", "", raw_str[end:line_end]).strip()
        # 剔除仅纯题号前缀或图注括号
        return bool(before or after)

    def _extract_and_strip_block_img(m):
        full_tag = m.group(0)
        src = m.group(1)
        # ★ 2026-11-08 M168#Q2 & 2026-11-10 大图专项：块级题图显式优先，绝不能被当成行内公式。
        # ★ 2026-12-10 M182 事故：若图片嵌入在同行文本句中（如「方程<img...>的根是」），
        #   绝对禁止剥离为 svg_diagram 导致题干断句，必须原位保留并归一为行内公式！
        if any(c in full_tag for c in ('qb-block-figure', 'qfig', 'sol_fig')) or 'display:block' in full_tag:
            is_inline = False
        else:
            is_inline = bool(re.search(r'\b(inline-img|qb-inline-formula|inline-formula|qfml|sol_formula)\b', full_tag)) or \
                        'max-height:1.8em' in full_tag or ('display:inline-block' in full_tag and 'display:block' not in full_tag)
        if not is_inline and _is_inline_sentence_img(raw_stem, m.start(), m.end()):
            if src in diagram_urls:
                diagram_urls.remove(src)
            return (f'<img src="{src}" '
                    f'style="display:inline-block;max-height:2.8em;vertical-align:-0.2em;margin:0 0.15em;width:auto;" '
                    f'class="inline-img qb-inline-formula">')
        if is_inline:
            return full_tag
        else:
            if src and src not in diagram_urls:
                diagram_urls.append(src)
            return ""

    stem_without_block_img = re.sub(r'<img[^>]*src="([^"]+)"[^>]*>', _extract_and_strip_block_img, raw_stem)
    clean_stem_str = clean_stem(stem_without_block_img)
    clean_stem_str = re.sub(r'\n{3,}', '\n\n', clean_stem_str).strip()
    if has_md_table(clean_stem_str):
        clean_stem_str = md_tables_to_html(clean_stem_str)

    content["stem"] = clean_stem_str
    content["options"] = [clean_option(rewrite_qid_scoped_urls(rewrite_text(str(o), url_map), qid)) for o in content.get("options", []) or []]

    # 选项内联图不能进入独立配图区，避免重复渲染与错位。
    option_srcs = set(re.findall(r'<img[^>]*src="([^"]+)"', json.dumps(content["options"], ensure_ascii=False)))
    diagram_urls = [u for u in diagram_urls if u not in option_srcs]

    # 严格过滤：剔除误塞入的解析图与纯公式切片
    final_diagram_urls = [u for u in diagram_urls if "sol_image" not in u]

    if len(final_diagram_urls) == 1:
        content["svg_diagram"] = final_diagram_urls[0]
    elif len(final_diagram_urls) > 1:
        content["svg_diagram"] = json.dumps(final_diagram_urls, ensure_ascii=False)
    else:
        content["svg_diagram"] = ""

    for k in ("shared_material", "shared_passage"):
        if isinstance(content.get(k), str):
            content[k] = clean_ad_text(rewrite_qid_scoped_urls(rewrite_text(content[k], url_map), qid))
    # R21（2026-12-07）：复合题 sub_questions 逐字段 CDN 改写。
    #   旧实现只改顶层字段，子题 stem/options/answer/analysis 内的 <img src="media/...">
    #   原样入库 → 学生端子题配图裂图（线上实测 38 题，含本批 Q_CHN8_411EED23EF）。
    #   ★ 子题答案/解析内容一律不改语义，仅做路径重写与广告清理。
    if isinstance(content.get("sub_questions"), list):
        new_subs = []
        for s in content["sub_questions"]:
            if not isinstance(s, dict):
                new_subs.append(s)
                continue
            ns = dict(s)
            for k in ("stem", "answer", "analysis", "explanation"):
                if isinstance(ns.get(k), str):
                    ns[k] = rewrite_qid_scoped_urls(rewrite_text(ns[k], url_map), qid)
            if isinstance(ns.get("options"), list):
                ns["options"] = [
                    rewrite_qid_scoped_urls(rewrite_text(str(o), url_map), qid) if isinstance(o, str) else o
                    for o in ns["options"]
                ]
            new_subs.append(ns)
        content["sub_questions"] = new_subs
    if isinstance(content.get("assets"), list):
        for a in content["assets"]:
            if isinstance(a, dict) and "url" in a:
                u = str(a["url"])
                fname = os.path.basename(u)
                if fname in url_map:
                    a["url"] = url_map[fname]

    solution = dict(rec.get("solution") or {})
    for k in ("explanation", "answer"):
        if isinstance(solution.get(k), str):
            text_k = clean_ad_text(rewrite_qid_scoped_urls(rewrite_text(solution[k], url_map), qid))
            if has_md_table(text_k):
                text_k = md_tables_to_html(text_k)
            solution[k] = text_k

    return {
        "question_id": rec["question_id"],
        "subject": rec["subject"],
        "grade": rec["grade"],
        "domain": rec.get("domain", ""),
        "q_type": rec["q_type"],
        "difficulty": rec["difficulty"],
        "content": content,
        "solution": solution,
        "topic_ids": rec.get("topic_ids") or [],
        "topic_names": rec.get("topic_names") or [],
        "ai_quality_score": float(rec.get("ai_quality_score", 95.0)),
        "status": rec.get("status", "published"),
        "version": rec.get("version", 1),
        "created_by": rec.get("created_by", "hub_uploader"),
        "textbook_node_id": rec.get("textbook_node_id"),
        "chapter_path": rec.get("chapter_path"),
        "mapping_source": rec.get("mapping_source", "dual_mapping"),
        "mapping_score": rec.get("mapping_score", 1.0),
    }


def assert_media_namespace_integrity(trec: dict) -> List[str]:
    """G4.7 入库前护栏：复用 qc_gate 唯一判据，禁止题干/解析同 URL 未 `_sol_` 隔离。

    与 scripts/qc_gate.py#check_media_namespace_integrity(phase='push') 同口径，
    不另造阈值、不放宽判定；只把线上体检发现的穿透点前移到 to_turso_record 之后。
    """
    rep = qc_gate.GateReport(subject=str(trec.get("subject") or ""), subject_dir="turso://questions")
    check_rec = {
        "question_id": trec.get("question_id"),
        "subject": trec.get("subject"),
        "content": trec.get("content") or {},
        "solution": trec.get("solution") or {},
    }
    qc_gate.check_media_namespace_integrity(check_rec, str(trec.get("question_id") or ""), rep, "", phase="push")
    return [f"G4.7:media_namespace_collision={x}" for x in rep.samples.get("G4.7", [])]


def validate_single_question(subject: str, rec: dict, paper_dir: str) -> List[str]:
    """单题质检门禁。"""
    reasons = []
    rec_sub = str(rec.get("subject") or "").strip()
    if subject not in VALID_SUBJECTS or rec_sub not in VALID_SUBJECTS or rec_sub != subject:
        reasons.append(f"G10:invalid_or_mismatched_subject={rec_sub!r}!=expected:{subject!r}")
    content = rec.get("content") or {}
    # 复合大题（嵌套 material + sub_questions，如语文阅读题）：答案落在 sub_questions 内，
    # 顶层 answer 本就为空，跳过 G1 顶层答案必填校验（数理化及语文平铺题仍为普通单题，不受影响）。
    is_compound = (rec.get("category") == "compound") or (
        isinstance(content.get("sub_questions"), list) and len(content["sub_questions"]) > 0
    )
    if rec.get("difficulty") not in VALID_DIFF:
        reasons.append(f"G5:invalid_diff={rec.get('difficulty')!r}")
    if not is_compound:
        ans = str(rec.get("solution", {}).get("answer", "")).strip()
        raw_ans = re.sub(r"[\s$]", "", ans)
        _is_ph = qc_gate.is_placeholder_answer(ans) if hasattr(qc_gate, "is_placeholder_answer") else (not ans or ans in qc_gate.PLACEHOLDER_ANSWERS)
        if bool(re.fullmatch(r"[或与及和、，,;/\\\·\-_~^]+", raw_ans)) or _is_ph:
            reasons.append(f"G1:bad_answer={ans[:20]!r}")
    stem_plain = re.sub(r"<[^>]+>", "", str(content.get("stem") or "")).strip()
    _sm = re.search(r"(?:^|\n)\s*(?:解|证明)\s*[：:]\s*([^\n]{6,})|(?:^|\n)\s*【\s*(?:解析|解答|详解|分析|答案)\s*】", stem_plain)
    if _sm and ("【" in _sm.group(0) or re.search(r"[∵∴＝]|连接|过点|证法|解得|可得|相切|全等|△|∠|⊙", stem_plain[_sm.start():])):
        reasons.append(f"G8.13:sol_in_stem={_sm.group(0).strip()[:24]!r}")

    # 检查 Word EQ 域源码残余（如 \b\lc\{、\o(AB,\s\up8(︵))、\r(...)）
    try:
        from score_cleaner import has_eq_field_residual as _has_eq_res
    except ImportError:
        from core.score_cleaner import has_eq_field_residual as _has_eq_res
    _eq_fields = [
        str(content.get("stem") or ""),
        " ".join(str(x) for x in (content.get("options") or [])),
        str((rec.get("solution") or {}).get("answer") or ""),
        str((rec.get("solution") or {}).get("explanation") or ""),
    ]
    for _ef in _eq_fields:
        _eh = _has_eq_res(_ef)
        if _eh:
            reasons.append(f"G4.17:eq_field_residual={_eh!r}")
            break
    
    raw_tids = rec.get("topic_ids") or []
    if not raw_tids:
        reasons.append("G3:no_topic_ids")
    elif not any(str(x).startswith("C_") for x in raw_tids):
        reasons.append(f"G3.1:non_c_topic_ids={raw_tids!r}")
    if not rec.get("topic_names"):
        reasons.append("G3.2:missing_topic_names")

    cp = str(rec.get("chapter_path") or "")
    if ">" in cp or "＞" in cp:
        reasons.append(f"G13:invalid_arrow_in_chapter_path={cp[:30]!r}")

    # 检查配图物理存在性（区分 media 与 media_sol）
    try:
        from core.strip_watermark_images import check_solution_screenshot_image as _chk_sol_img
    except ImportError:
        _chk_sol_img = None
    _content_pairs = set()
    for _ck in ["stem", "shared_passage", "shared_material"]:
        for _cm in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', str(content.get(_ck) or "")):
            _content_pairs.add((_cm.group(1), _cm.group(2)))
    for _co in content.get("options", []) or []:
        for _cm in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', str(_co)):
            _content_pairs.add((_cm.group(1), _cm.group(2)))
    imgs = collect_images_from_record(rec)
    for subdir, img_name in imgs:
        if img_name.lower().endswith((".wmf", ".emf")):
            reasons.append(f"G6.1:unrenderable_wmf_image={img_name}")
        cands = [
            os.path.join(paper_dir, subdir, img_name)
        ]
        if subdir in ("media_sol", "media_sol_hd"):
            cands.append(os.path.join(paper_dir, "media_sol", img_name))
            cands.append(os.path.join(paper_dir, "media_sol_hd", img_name))
        
        found = any(os.path.exists(p) for p in cands)
        if not found:
            reasons.append(f"G6:missing_physical_image={subdir}/{img_name}")
        else:
            img_path = [p for p in cands if os.path.exists(p)][0]
            if img_path.lower().endswith(".png"):
                _snoext = os.path.splitext(img_path)[0]
                for _ve in (".wmf", ".emf"):
                    _vp = _snoext + _ve
                    if os.path.isfile(_vp) and os.path.getmtime(_vp) > os.path.getmtime(img_path) + 2.0:
                        reasons.append(f"G4.18:stale_png_older_than_{_ve}={subdir}/{img_name}")
                        break
            if _chk_sol_img and (subdir, img_name) in _content_pairs:
                _sbad, _sdet = _chk_sol_img(img_path)
                if _sbad:
                    reasons.append(f"G4.18:solution_screenshot_in_content={subdir}/{img_name}:{_sdet[:40]}")
            # G4.16 教辅分栏横幅图拦截（阻断级，2026-11-20 事故）
            banner_bad, banner_detail = qc_gate.check_section_banner_image(img_path)
            if banner_bad:
                reasons.append(f"G4.16:section_banner={subdir}/{img_name}:{banner_detail[:40]}")
            # G4.9 第三方广告水印图拦截（阻断级）
            if qc_gate.is_watermark_image(img_path):
                reasons.append(f"G4.9:watermark_image={subdir}/{img_name}")
            # G4.6 扫描黑边拦截
            border_bad, border_detail = qc_gate.check_media_border(img_path)
            if border_bad:
                reasons.append(f"G4.6:black_border={subdir}/{img_name}:{border_detail[:30]}")
            # G4 空白废图/畸形超巨图拦截
            deformed_bad, deformed_detail = qc_gate.check_deformed_formula_image(img_path)
            if deformed_bad:
                reasons.append(f"G4:deformed_or_blank_image={subdir}/{img_name}:{deformed_detail[:36]}")

    return reasons


def upload_single_media_task(
    item: tuple, publisher: CloudflarePublisher, s3_client, bucket: str, dry_run: bool
) -> Tuple[str, str]:
    key, src, ctype = item

    # 0. 上传前执行高保真去浅灰水印（必须在缓存检查之前，保证每次调用都幂等执行）。
    #    旧实现把清洗放在缓存 return 之后，同一进程内 key 一命中缓存就跳过清洗。
    #    2026-11-08 分级：高置信水印(strict=True) 由本地 G4.9 硬阻断并要求先清洗；
    #    宽判据命中的低置信浅灰纹理仍做 best-effort 清洗（清洗器自带 stroke /
    #    white-bg 安全门，洗不动就原样放行），只留痕不阻断，避免误伤合法灰填图。
    try:
        wm_high, wm_detail = qc_gate.check_light_watermark(src, strict=True)
        wm_wide, _ = qc_gate.check_light_watermark(src, strict=False)
        cleaned, report = clean_image_file(src)
        if report.get("error"):
            # clean_image_file 会把异常吞进 report，旧实现只看返回值 True/False，
            # 异常被静默忽略 —— 这里必须显式留痕。
            with _CACHE_LOCK:
                MEDIA_WARNINGS.append(f"[CLEAN_FAILED] {key}: {report['error']}")
        elif cleaned:
            level = "HIGH" if wm_high else ("WIDE" if wm_wide else "PREVENTIVE")
            with _CACHE_LOCK:
                MEDIA_WARNINGS.append(
                    f"[CLEANED:{level}] {key}: 浅灰水印已清洗 "
                    f"({report.get('wm_cleaned_pixels', 0)} px)")
        if wm_high:
            # 清洗后同图复检（缓存键含 size/mtime，文件被改写会重新计算）。
            # 洗不掉就返回空 URL —— 下游会因「配图上传失败」整卷阻断，不再静默入库。
            still_bad, still_detail = qc_gate.check_light_watermark(src, strict=True)
            if still_bad:
                with _CACHE_LOCK:
                    MEDIA_WARNINGS.append(
                        f"[WATERMARK_UNCLEANED] {key}: 高置信水印清洗后仍命中 {still_detail}，禁止入库")
                return key, ""
    except Exception as e:
        with _CACHE_LOCK:
            MEDIA_WARNINGS.append(f"[CLEAN_FAILED] {key}: {type(e).__name__}: {e}")

    if dry_run:
        url = f"https://test.zyddff.top/{key}"
        return key, url

    # 1. 远端已存在时比对字节一致性，而不是无条件复用旧对象。
    #    2026-11-08 M164 事故：旧实现 head_object 一命中就直接 return，
    #    同卷重跑时本地清洗后的新字节永远传不上去，CDN 上带水印的旧图纹丝不动。
    #    ★ 二次修复：缓存命中原先在 head_object 之前就 return，持久化缓存里的
    #      key 会让「强制覆盖」分支永远进不去。缓存只作 URL 提示，字节校验必须
    #      每次都做，否则同卷重跑的清洗结果依旧上不了云。
    is_overwrite = False
    local_md5 = ""
    try:
        head = s3_client.head_object(Bucket=bucket, Key=key)
        with open(src, "rb") as fh:
            data = fh.read()
        local_md5 = hashlib.md5(data).hexdigest()
        remote_etag = str(head.get("ETag") or "").strip('"').lower()
        remote_len = head.get("ContentLength")
        # 单部分上传 ETag 即 MD5；multipart ETag 含 "-N"，退化为长度判据。
        etag_ok = ("-" in remote_etag) or (remote_etag == local_md5)
        len_ok = (remote_len is None) or (remote_len == len(data))
        if etag_ok and len_ok:
            with _CACHE_LOCK:
                cached_u = _UPLOAD_CACHE.get(key)
            url = cached_u if (cached_u and cached_u.startswith("https://")) else f"https://test.zyddff.top/{key}"
            with _CACHE_LOCK:
                _UPLOAD_CACHE[key] = url
            return key, url
        is_overwrite = True
        with _CACHE_LOCK:
            MEDIA_WARNINGS.append(
                f"[FORCE_OVERWRITE] {key}: 远端对象与本地清洗后字节不一致 "
                f"(etag={remote_etag[:16]} vs {local_md5[:16]}, "
                f"len={remote_len} vs {len(data)})，强制覆盖")
    except Exception:
        pass  # head 失败视为对象不存在，走正常上传

    # 2. 真实并发上传（带指数退避 3 次重试）
    for attempt in range(3):
        try:
            with open(src, "rb") as fh:
                data = fh.read()
            if not local_md5:
                local_md5 = hashlib.md5(data).hexdigest()
            s3_client.put_object(
                Bucket=bucket,
                Key=key,
                Body=data,
                ContentType=ctype,
            )
            target_key = key
            if is_overwrite:
                # CDN 边缘节点对同名路径可能持有 max-age=31536000 缓存，覆盖同时生成短哈希版本 Key 保证即时刷新
                _base, _ext = os.path.splitext(key)
                target_key = f"{_base}_v{local_md5[:6]}{_ext}"
                s3_client.put_object(
                    Bucket=bucket,
                    Key=target_key,
                    Body=data,
                    ContentType=ctype,
                    CacheControl="public, max-age=31536000, immutable",
                )
            url = f"https://test.zyddff.top/{target_key}"
            with _CACHE_LOCK:
                _UPLOAD_CACHE[key] = url
            return key, url
        except Exception as e:
            if attempt < 2:
                time.sleep(1.0 * (attempt + 1))
            else:
                print(f"[ERROR] 上传 R2 失败 {key} (3次重试全败): {e}")
                with _CACHE_LOCK:
                    MEDIA_WARNINGS.append(f"[UPLOAD_FAILED] {key}: {e}")
                return key, ""
    return key, ""


def push_incoming_papers(
    subject: str = "全部",
    paper_id: Optional[str] = None,
    hub_root: str = DEFAULT_HUB_ROOT,
    dry_run: bool = True,
    workers: int = 16,
) -> int:
    """
    核心执行器：从 hub_root/incoming 扫描试题，质检、上传 R2、推送 Turso、归档至 repository。
    """
    # ── 铁律断言：强制校验源目录位于 hub_root 内部 ──
    norm_hub = os.path.abspath(hub_root)
    incoming_dir = os.path.join(norm_hub, "incoming")
    if not os.path.isdir(incoming_dir):
        print(f"❌ 严重错误：Hub incoming 目录不存在: {incoming_dir}")
        return 1

    print("=" * 80)
    print(" 🚀 本地题库统一上传入口 (Turso Hub Uploader)")
    print(f"    源目录锁: {incoming_dir} [强制且唯一]")
    print(f"    运行模式: {'【演练模式 DRY-RUN】(不写库/不传媒体/不污缓存)' if dry_run else '【正式执行 EXECUTE】(真实上云发布)'}")
    print(f"    目标学科: {subject} | 指定试卷: {paper_id or '全部待发布'}")
    print("=" * 80)

    load_hub_cache(norm_hub)

    targets = list(VALID_SUBJECTS) if subject in ("全部", "ALL") else [subject]
    unknown = [s for s in targets if s not in VALID_SUBJECTS]
    if unknown:
        print(f"❌ 未知学科: {unknown}，可选: {VALID_SUBJECTS}")
        return 1

    # 建立独立的 S3 Client
    s3_client = boto3.client(
        "s3",
        endpoint_url=f"https://{os.getenv('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com",
        aws_access_key_id=os.getenv("R2_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("R2_SECRET_ACCESS_KEY"),
    )
    bucket = os.getenv("R2_BUCKET", "englishtest")
    publisher = CloudflarePublisher()

    # 1. 扫描待处理试卷包
    papers_to_process = []  # list of (sub, pid, p_dir, jsonl_file)
    for sub in targets:
        sub_incoming = os.path.join(incoming_dir, sub)
        if not os.path.isdir(sub_incoming):
            continue
        for p_name in sorted(os.listdir(sub_incoming)):
            if paper_id and p_name.upper() != paper_id.upper():
                continue
            p_dir = os.path.join(sub_incoming, p_name)
            if not os.path.isdir(p_dir):
                continue
            # 查找 jsonl
            # 2026-11-13：语文跨年级同名卷号（如语文9 CH020 与语文7 CH020 同归集到
            #   incoming/语文/CH020/）时，旧逻辑只取 jsonls[0]，会把另一个年级整卷静默丢弃
            #   （本次演练 161 题只入库 134 题）。改为逐 jsonl 打包。
            jsonls = sorted(f for f in os.listdir(p_dir) if f.endswith(".jsonl"))
            for jf in jsonls:
                papers_to_process.append((sub, p_name.upper(), p_dir, os.path.join(p_dir, jf)))

    if not papers_to_process:
        print(f"ℹ️ 在 {incoming_dir} 中未发现待处理的试卷包。")
        return 0

    print(f"📦 发现待处理试卷包: {len(papers_to_process)} 套")
    for sub, pid, _, jf in papers_to_process:
        print(f"   - 【{sub}】试卷 {pid} -> {os.path.basename(jf)}")

    # 2. 逐卷质检与数据预处理
    valid_papers = []      # list of (sub, pid, p_dir, jsonl_file, records, media_tasks)
    quarantine_papers = [] # list of (sub, pid, p_dir, reasons)
    all_media_tasks = {}

    for sub, pid, p_dir, jf in papers_to_process:
        recs = []
        with open(jf, "r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    recs.append(json.loads(line))

        paper_reasons = []
        for r in recs:
            r_errs = validate_single_question(sub, r, p_dir)
            if r_errs:
                paper_reasons.append((r.get("question_id", "NO_ID"), r_errs))

        if paper_reasons:
            quarantine_papers.append((sub, pid, p_dir, paper_reasons))
        else:
            # 收集该卷配图上传任务（严密区分 media 与 media_sol，解析卷带 _sol_ 隔离命名空间）
            slug = f"{SUBJECT_SLUGS[sub]}_{pid.lower()}"
            p_media_tasks = {}
            for r in recs:
                for subdir, fname in collect_images_from_record(r):
                    if subdir in ("media_sol", "media_sol_hd"):
                        cands = [
                            os.path.join(p_dir, "media_sol_hd", fname),
                            os.path.join(p_dir, "media_sol", fname),
                        ]
                        role = "sol"
                    else:
                        cands = [
                            os.path.join(p_dir, "media", fname),
                        ]
                        role = "orig"

                    src = None
                    for c in cands:
                        if os.path.exists(c):
                            src = c
                            break

                    if src:
                        ext = os.path.splitext(fname)[1].lower().lstrip(".")
                        ctype = CTYPES.get(ext, "application/octet-stream")
                        key = f"diagrams/{slug}/{r['question_id']}_{role}_{fname}" if role == "sol" else f"diagrams/{slug}/{r['question_id']}_{fname}"
                        task_key = f"{subdir}/{fname}"
                        p_media_tasks[(r["question_id"], task_key)] = (key, src, ctype)
                        all_media_tasks[key] = (key, src, ctype)
            valid_papers.append((sub, pid, p_dir, jf, recs, p_media_tasks))

    # 处理被阻断的隔离卷
    if quarantine_papers:
        print("\n⚠️ 以下试卷因质检门禁未通过，将被隔离至 quarantine/ 目录:")
        for sub, pid, p_dir, errs in quarantine_papers:
            print(f"   ❌ 【{sub}】试卷 {pid} 拦截原因数: {len(errs)} 条，如: {errs[0]}")
            if not dry_run:
                q_dest = os.path.join(norm_hub, "quarantine", sub, f"{pid}_failed")
                if os.path.exists(q_dest):
                    shutil.rmtree(q_dest)
                shutil.move(p_dir, q_dest)
                with open(os.path.join(q_dest, "failure_report.json"), "w", encoding="utf-8") as rep_f:
                    json.dump(errs, rep_f, ensure_ascii=False, indent=2)
                print(f"      已移入隔离区: {q_dest}")

    if not valid_papers:
        print("❌ 没有通过质检的合格试卷可供上传，流程中止。")
        return 1

    # 3. 并发处理配图上传
    print(f"\n🖼️ 待检查/上传 R2 配图: {len(all_media_tasks)} 张 (线程数: {workers})")
    url_result_map = {}
    if all_media_tasks:
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(upload_single_media_task, item, publisher, s3_client, bucket, dry_run)
                       for item in all_media_tasks.values()]
            for fut in futures:
                k, u = fut.result()
                if u:
                    url_result_map[k] = u
        print(f"✅ R2 媒体同步完成，耗时: {time.time() - t0:.2f} 秒，成功: {len(url_result_map)}/{len(all_media_tasks)}")
        if MEDIA_WARNINGS:
            _cleaned_n = sum(1 for w in MEDIA_WARNINGS if w.startswith("[CLEANED"))
            _others = [w for w in MEDIA_WARNINGS if not w.startswith("[CLEANED")]
            print(f"🧹 媒体清洗留痕: {_cleaned_n} 张图已去浅灰水印；异常/强制覆盖 {len(_others)} 条")
            for _w in _others[:10]:
                print(f"   - {_w}")
            if len(_others) > 10:
                print(f"   ... 其余 {len(_others) - 10} 条")
        if not dry_run:
            save_hub_cache(norm_hub)

    # 4. 组装 Turso 标准记录并写入
    print("\n📝 正在组装 18 列标准入库数据并写入 Turso...")
    all_turso_records = []
    paper_records_map = {}

    for sub, pid, p_dir, jf, recs, p_tasks in valid_papers:
        p_recs = []
        paper_upload_failed = False
        for r in recs:
            # ★ 源卷章节兜底：历史卷 / 外部归集入口未挂 content.source_chapter 时补回
            ensure_record_source_chapter(sub, r, pid, p_dir)
            r_fname_map = {}
            r_urls = []
            for subdir, fname in collect_images_from_record(r):
                task_key = f"{subdir}/{fname}"
                scoped_k = (r.get("question_id"), task_key)
                if scoped_k in p_tasks:
                    k = p_tasks[scoped_k][0]
                    u = url_result_map.get(k)
                    if not u:
                        print(f"❌ [致命阻断] 试卷 {pid} 题目 {r.get('question_id')} 配图上传失败: {task_key} (Key: {k})")
                        paper_upload_failed = True
                        break
                    # G4.7：解析图必须落在 `_sol_` 隔离命名空间，禁止与题干图同名复用。
                    if task_key.startswith(("media_sol/", "media_sol_hd/")) and "_sol_" not in u:
                        print(f"❌ [致命阻断] 试卷 {pid} 题目 {r.get('question_id')} 解析图 URL 未 `_sol_` 隔离: {u}")
                        paper_upload_failed = True
                        break
                    r_fname_map[task_key] = u
                    # 兼容可能在其它字段出现裸 fname 替换
                    r_fname_map[fname] = u
                    r_urls.append(u)
            if paper_upload_failed:
                break
            trec = to_turso_record(sub, r, r_fname_map, r_urls)

            # G4.7 入库前护栏：CDN 化后复用 qc_gate 同一判据，命中即整卷阻断。
            g47_errs = assert_media_namespace_integrity(trec)
            if g47_errs:
                print(f"❌ [致命阻断] 试卷 {pid} 题目 {r.get('question_id')} 解析图未 `_sol_` 隔离: {g47_errs[0]}")
                paper_upload_failed = True
                break

            # 严格断言：改写后绝对不允许残留任何相对路径！
            trec_blob = json.dumps(trec["content"], ensure_ascii=False) + json.dumps(trec["solution"], ensure_ascii=False)
            if 'src="media/' in trec_blob or 'src="media_sol/' in trec_blob or 'src="media_sol_hd/' in trec_blob:
                print(f"❌ [致命阻断] 试卷 {pid} 题目 {r.get('question_id')} 改写后仍残留相对路径！")
                paper_upload_failed = True
                break

            p_recs.append(trec)

        if paper_upload_failed:
            print(f"⚠️ 试卷 {pid} 因媒体上传失败或相对路径残留被阻断，跳过入库！")
            continue

        # 2026-11-13：语文跨年级同卷号（语文9 CH020 / 语文7 CH020）会共用同一个 pid，
        # 旧写法 paper_records_map[pid] = p_recs 直接覆盖，学科 repo 只留后一个年级的记录。
        paper_records_map.setdefault(pid, []).extend(p_recs)
        all_turso_records.extend(p_recs)

    print(f"✅ 试题数据组装完毕，合格待入库试题总量: {len(all_turso_records)} 题")

    if dry_run:
        print("\n✨ 【演练模式结束】质检全部通过，媒体与数据库模拟写入就绪。如需正式入库请带上 --execute 参数！")
        return 0

    # 5. 正式分批入库 Turso
    print(f"\n⚡ 正在分批写入 Turso exam-db-dofee (共 {len(all_turso_records)} 题)...")
    stmts = [{"q": tw._SQL_UPSERT, "params": tw._to_row(row)} for row in all_turso_records]
    batch_size = 50
    t0 = time.time()
    total_batches = (len(stmts) + batch_size - 1) // batch_size
    for i in range(0, len(stmts), batch_size):
        chunk = stmts[i : i + batch_size]
        curr_batch = i // batch_size + 1
        tw.exec_many(chunk, batch=batch_size)
        print(f"   [批次 {curr_batch:2d}/{total_batches}] 写入 {len(chunk)} 题成功")
    print(f"🎉 Turso 批量写入完成！耗时: {time.time() - t0:.2f} 秒")

    # 6. 回读对账与归档
    print("\n🔍 正在从 Turso 回读最新在线题量统计...")
    try:
        sql = """
        SELECT subject, count(*) as cnt,
               sum(case when difficulty in ('易', '较易') then 1 else 0 end) as easy_cnt,
               sum(case when difficulty in ('中', '较难', '难') then 1 else 0 end) as hard_cnt,
               sum(case when topic_names is not null and topic_names != '[]' and topic_names != '' then 1 else 0 end) as tn_cnt,
               sum(case when content like '%https://test.zyddff.top%' then 1 else 0 end) as cdn_cnt
        FROM questions
        GROUP BY subject
        ORDER BY cnt DESC
        """
        rows = tw._exec(sql)
        print("┌────────┬──────────┬──────────┬──────────┬────────────┬──────────┐")
        print("│ 学科   │ 在线总数 │ 基础难度 │ 提升难度 │ 双树中文名 │ CDN 配图 │")
        print("├────────┼──────────┼──────────┼──────────┼────────────┼──────────┤")
        for r in rows:
            print(f"│ {r['subject']:<6} │ {r['cnt']:>8} │ {r['easy_cnt']:>8} │ {r['hard_cnt']:>8} │ {r['tn_cnt']:>10} │ {r['cdn_cnt']:>8} │")
        print("└────────┴──────────┴──────────┴──────────┴────────────┴──────────┘")
    except Exception as e:
        print(f"[WARN] 回读对账失败: {e}")

    print("\n📦 正在将已入库试卷归档至 repository/ 并更新权威镜像...")
    repo_dir = os.path.join(norm_hub, "repository")
    mirror_file = os.path.join(repo_dir, "全量题库_turso_mirror.jsonl")

    # 写入全量镜像与分学科镜像
    with open(mirror_file, "a", encoding="utf-8") as mf:
        for r in all_turso_records:
            mf.write(json.dumps(r, ensure_ascii=False) + "\n")

    for sub, pid, p_dir, jf, _, _ in valid_papers:
        # 2026-12-03 根治（R17 · 批次 20261203 物理段实证）：
        #   `valid_papers` 是「通过归集门禁」的卷，不等于「已入库」的卷。
        #   本批 PEX075/PEX076/PEX095 因 R2 上传 SSL 抖动被 `paper_upload_failed`
        #   跳过入库（未进 paper_records_map），但旧逻辑仍把它们 move 进 repository/，
        #   于是：① 工作区出现「已归档但从未入库」的卷；② 下方审计日志
        #   `paper_records_map[pid]` 直接 KeyError 崩掉整个 push（首轮 exit=6）。
        #   归档必须以「本卷确有记录入库」为前提；未入库的卷留在 incoming/ 待重推。
        if pid not in paper_records_map:
            print(f"   - 试卷 {pid} 未入库（已阻断），保留在 incoming/ 待重推，不归档")
            continue
        # 更新学科 repo
        sub_repo_file = os.path.join(repo_dir, sub, f"{sub}_repo.jsonl")
        os.makedirs(os.path.dirname(sub_repo_file), exist_ok=True)
        with open(sub_repo_file, "a", encoding="utf-8") as srf:
            for r in paper_records_map.get(pid, []):
                srf.write(json.dumps(r, ensure_ascii=False) + "\n")

        # 移动试卷包到 repository/<学科>/papers/<试卷ID>/
        # 2026-11-13：同一 pid 下可能有多个年级的 jsonl（共用一个归集目录），目录只能移动
        # 一次，重复 move 会抛 FileNotFoundError 并中断整个归档（本次 152 题入库后崩在这里）。
        if not os.path.isdir(p_dir):
            continue
        target_arch = os.path.join(repo_dir, sub, "papers", pid)
        if os.path.exists(target_arch):
            # 2026-11-14：语文 7/8/9 三档共用同一套试卷编号（各档都有 CH001/CH002…），
            #   归档目录 repository/语文/papers/<pid> 因此会被多档复用。原来的
            #   `shutil.rmtree(target_arch)` 会把上一档已归档的 jsonl 与配图整目录抹掉
            #   （语文9 入库后再归集语文7，CH001 归档即被语文7 覆盖、语文9 的包丢失）。
            #   改为逐文件合并：同名文件覆盖，不同名文件（语文9年级_CH001.jsonl 与
            #   语文7年级_CH001.jsonl）共存保留。
            for _root, _dirs, _files in os.walk(p_dir):
                _rel = os.path.relpath(_root, p_dir)
                _dst_dir = target_arch if _rel == "." else os.path.join(target_arch, _rel)
                os.makedirs(_dst_dir, exist_ok=True)
                for _fn in _files:
                    shutil.copy2(os.path.join(_root, _fn), os.path.join(_dst_dir, _fn))
            shutil.rmtree(p_dir, ignore_errors=True)
            print(f"   - 试卷 {pid} 合并归档至: {target_arch}")
        else:
            shutil.move(p_dir, target_arch)
            print(f"   - 试卷 {pid} 归档至: {target_arch}")

    # 7. 写审计日志
    log_file = os.path.join(norm_hub, "logs", f"deploy_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
    os.makedirs(os.path.dirname(log_file), exist_ok=True)
    with open(log_file, "w", encoding="utf-8") as log_f:
        log_f.write(f"时间: {datetime.datetime.now().isoformat()}\n")
        log_f.write(f"处理试卷数: {len(valid_papers)}\n")
        log_f.write(f"入库试题数: {len(all_turso_records)}\n")
        log_f.write(f"上传媒体数: {len(all_media_tasks)}\n")
        for sub, pid, _, _, _, _ in valid_papers:
            # 与归档同口径：未入库的卷不写「N 题」行（否则 KeyError 崩掉整个 push，
            # 把已成功的 Turso 写入变成一个 rc=1 的假失败）。
            n = len(paper_records_map.get(pid, []))
            if not n:
                log_f.write(f"  - {sub} {pid}: 未入库（阻断），保留在 incoming/\n")
                continue
            log_f.write(f"  - {sub} {pid}: {n} 题\n")
    print(f"📄 审计日志已生成: {log_file}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=f"本地题库唯一指定官方上传入口 (强制锁定 {DEFAULT_HUB_ROOT})")
    parser.add_argument("--subject", default="全部", help="学科：物理/数学/化学/语文/英语/全部")
    parser.add_argument("--paper", default=None, help="可选：指定单套试卷ID，如 P056")
    parser.add_argument("--hub-root", default=DEFAULT_HUB_ROOT, help=f"Hub 根目录 (默认 {DEFAULT_HUB_ROOT})")
    parser.add_argument("--dry-run", action="store_true", help="演练模式（仅校验门禁与选题，不上传媒体/不入库）")
    parser.add_argument("--execute", action="store_true", help="正式入库执行开关")
    parser.add_argument("--workers", type=int, default=16, help="并发媒体上传线程数")

    args = parser.parse_args()

    # 硬核安全拦截：禁止从非 DEFAULT_HUB_ROOT 传入源路径
    norm_hub = os.path.abspath(args.hub_root.strip())
    if norm_hub.lower() != os.path.abspath(DEFAULT_HUB_ROOT).lower():
        print(f"❌ 严重安全阻断：本上传器唯一允许操作的 Hub 根目录为 {DEFAULT_HUB_ROOT}，拒绝执行外部路径: {norm_hub}")
        return 2

    if not args.dry_run and not args.execute:
        print("❌ 参数错误：请显式指定 --dry-run（演练验证）或 --execute（正式发布入库）！")
        return 1

    return push_incoming_papers(
        subject=args.subject.strip(),
        paper_id=args.paper.strip() if args.paper else None,
        hub_root=norm_hub,
        dry_run=args.dry_run,
        workers=args.workers,
    )


if __name__ == "__main__":
    sys.exit(main())
