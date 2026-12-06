# -*- coding: utf-8 -*-
"""通用纯云端 R2 概念索引与匹配器（供物理/化学/数学跨学段 workspace 共享）。

__version__ = "1.0.0"

消除各 work_*_scan/topics.py 的重复逻辑：按 (subject, grade) 读取云端 R2 双树模型，
筛选对应学段（初中/高中）及册次偏好（七/八/九/高一/高二/高三）进行题干关键词匹配。
"""
import re
from typing import Dict, List, Optional, Tuple

try:
    from core.topic_dual_mapper import get_subject_model, SUBJECT_DEFAULT_CONCEPTS
except ImportError:
    from topic_dual_mapper import get_subject_model, SUBJECT_DEFAULT_CONCEPTS

__version__ = "1.0.0"

_STOP_WORDS = {
    "的", "与", "和", "及", "中", "在", "是", "为", "对", "等", "了", "有", "用",
    "法", "性", "质", "原理", "概念", "应用", "理解", "掌握", "分析", "综合",
    "及其", "有关", "基本", "问题", "方法", "关系", "特点", "规律", "现象",
}

_STAGE_OF_GRADE = {
    "七年级": "初中", "7": "初中",
    "八年级": "初中", "8": "初中",
    "九年级": "初中", "9": "初中",
    "高一": "高中",
    "高二": "高中",
    "高三": "高中",
}

_VOL_HINTS: Dict[str, Tuple[str, ...]] = {
    "七年级": ("七年级", "7上", "7下"),
    "八年级": ("八年级", "8上", "8下"),
    "九年级": ("九年级", "9上", "9下"),
    "高一": ("必修一", "必修二", "必修第一册", "必修第二册", "必修_第一册", "必修_第二册", "高一", "必修上", "必修下"),
    "高二": ("选择性必修", "选修", "必修三", "必修第三册", "高二"),
    "高三": ("选择性必修", "选修", "复习", "综合", "高三"),
}

_INDEX_CACHE: Dict[Tuple[str, str], List[Tuple[str, set, bool]]] = {}


def _stage_matches(stage_val, target_stage: str) -> bool:
    if not target_stage:
        return True
    s = str(stage_val or "")
    return (target_stage in s) or (not s)


def build_grade_index(subject: str, grade: str) -> List[Tuple[str, set, bool]]:
    key = (subject, grade)
    if key in _INDEX_CACHE:
        return _INDEX_CACHE[key]

    sm = get_subject_model(subject)
    target_stage = _STAGE_OF_GRADE.get(grade, "")
    vol_hints = _VOL_HINTS.get(grade, ())
    idx: List[Tuple[str, set, bool]] = []
    if sm and sm.concepts:
        cid_to_vols: Dict[str, List[str]] = {}
        for mp in (sm.mappings or []):
            nid = mp.get("textbook_node_id") or ""
            cid = mp.get("concept_id") or ""
            if not cid:
                continue
            if target_stage and sm.node_stages.get(nid) and sm.node_stages.get(nid) != target_stage:
                continue
            node = sm.textbook_nodes.get(nid)
            if isinstance(node, dict):
                cid_to_vols.setdefault(cid, []).append(str(node.get("title") or ""))

        for cid, cobj in sm.concepts.items():
            if target_stage and sm.concept_stages.get(cid):
                if target_stage not in str(sm.concept_stages.get(cid, "")):
                    continue
            full_text = f"{cobj.get('name', '')} {cobj.get('core_target', '')}"
            tokens = set(re.findall(r"[\u4e00-\u9fa5]{2,6}|[A-Za-z][A-Za-z0-9]{1,8}", full_text))
            tokens = {t for t in tokens if t not in _STOP_WORDS}
            vols_str = " ".join(cid_to_vols.get(cid, []))
            prefer = any(h in vols_str for h in vol_hints) if vol_hints else False
            idx.append((cid, tokens, prefer))

    _INDEX_CACHE[key] = idx
    return idx


def default_concept_for(subject: str, grade: str) -> str:
    idx = build_grade_index(subject, grade)
    for cid, _tokens, prefer in idx:
        if prefer:
            return cid
    if idx:
        return idx[0][0]
    return SUBJECT_DEFAULT_CONCEPTS.get(subject, "C_001")


def name_for(subject: str, code: str) -> str:
    sm = get_subject_model(subject)
    if sm and code in sm.concepts:
        return sm.concepts[code].get("name", code)
    return str(code or f"{subject}")


def match_topic(subject: str, grade: str, text: str) -> str:
    idx = build_grade_index(subject, grade)
    if not idx:
        return SUBJECT_DEFAULT_CONCEPTS.get(subject, "C_001")
    s = str(text or "")
    best_cid: Optional[str] = None
    best_score = 0
    for cid, tokens, prefer in idx:
        score = sum(len(t) for t in tokens if t in s)
        if score <= 0:
            continue
        if prefer:
            score += 6
        if score > best_score:
            best_score = score
            best_cid = cid
    if best_cid:
        return best_cid
    return default_concept_for(subject, grade)
