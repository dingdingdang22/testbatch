# -*- coding: utf-8 -*-
r"""source_chapter.py — 源卷章节信息提取与保留（source_chapter/v1 契约）

背景（2026-11-12 多菲立）：
    试卷卷首常明确印着考查范围（「第一单元 走进化学世界」「Module 1 Wonders of
    the world」「第21章 信息的传递」「九上 Unit 3 …」），但切题器历来在
    ``toks = toks[first_sec_idx:]`` 处把卷首整段切掉，双树映射只能靠
    B 池概念反查 + domain + AI 猜章节 → M164 / 英语 L3 同类静默错配。

本模块职责（纯函数、零第三方依赖、零本地路径绑定）：
    1. 从卷首 token / 文件名中「识别并结构化」源卷章节证据；
    2. 提供与下游三端（技能包 topic_dual_mapper / dofee2 / staged mapper）
       共用的字段契约；
    3. 把证据挂进题库记录的 ``content.source_chapter`` 与 ``_provenance``。

字段契约（JSON object，存于 ``content.source_chapter``）：
    {
      "schema": "source_chapter/v1",
      "raw": "九上 第一单元 走进化学世界 单元测试卷",   # 卷首原文（≤120字）
      "volume": "九年级上册",                          # 册次，可空
      "unit_no": "1",                                  # 单元/章号，字符串，可空
      "unit_title": "走进化学世界",                     # 单元/章标题
      "section_no": "1",                              # 节号，可空
      "section_title": "物质的变化和性质",               # 节标题，可空
      "origin": "paper_header",                       # paper_header|filename|section_header|manual
      "confidence": 0.95,
      "atree_query": "第一单元 走进化学世界 > 课题1 物质的变化和性质",
      "resolved": null                                # 由 A 树 resolver 回填，绝不伪造
    }

``resolved``（命中时）：
    {"textbook_node_id": "T_SEC_01_01",
     "chapter_path": "第一单元 走进化学世界 / 课题1 物质的变化和性质",
     "matched_by": "unit_no+unit_title+section_title", "confidence": 0.95,
     "model": "化学_双树映射模型.json"}

铁律：
    - 只在出现明确章节语义词时才提取；「一、选择题」「第Ⅰ卷」「第一部分 听力」
      「注意事项」等排版标题一律不认，绝不把题型标题当教材章节。
    - 无法确证时返回 None / 留空，绝不用统计先验或 AI 猜一个章节补上。
    - ``resolved`` 为 null 是合法状态，下游必须自行降级到旧口径并留痕。
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

SCHEMA = "source_chapter/v1"

__all__ = [
    "SCHEMA",
    "parse_chapter_text",
    "extract_from_tokens",
    "extract_from_filename",
    "load_paper_source_chapter",
    "build_atree_query",
    "attach_source_chapter",
    "resolve_atree",
    "read_source_chapter_from_record",
    "source_chapter_keywords",
    "enrich_paper_rows",
]

# ── 中文数字 ────────────────────────────────────────────────────────────
_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
              "百": 100}

# 明确不是教材章节的排版标题（题型/卷面结构/考试须知）
_NON_CHAPTER = re.compile(
    r"选择题|填空题|解答题|计算题|实验题|探究题|综合题|判断题|作图题|简答题|作文|"
    r"听力|阅读理解|完形填空|单项选择|多项选择|非选择题|第[ⅠⅡⅢⅣⅤIVX]+卷|"
    r"注意事项|考生须知|考试时间|满分|得分|评卷|姓名|班级|考号|密封线|"
    r"参考答案|答案解析|答题卡|答题纸"
)

# 卷首标题/文件名中的试卷类型与版本噪音（保留章节标题本体）
_TAIL_NOISE = re.compile(
    r"(?:课后|课前|课堂|随堂|分层|同步|单元|章节|课时|专项|专题|阶段|综合|期中|期末|月考|周测|摸底|入学|结业|"
    r"质量|达标|检测|测验|测试|练习|训练|巩固|提升|提分|提优|培优|基础|拔高|冲刺|过关|选拔|仿真|模拟|真题|"
    r"复习|自测|小卷|试卷|试题|卷|题|作业|手册|A卷|B卷|原卷版|解析版|学生版|教师版|试题版|考试版|"
    r"答案|全解全析|含答案|人教版|新人教版|部编版|统编版|新教材|A4|A3)+"
    r"[\s\-_+·（）()【\[\]】0-9A-Za-z]*$"
)

_VERSION_TAG = re.compile(
    r"[（(【\[]\s*(?:原卷版\+?|解析版|考试版A?[34]?|试题版A?[34]?|A[34]考试版|学生版|教师版|"
    r"含答案解析|含答案|含解析|参考答案|答案解析|答案|全解全析|答题纸|答题卡|"
    r"人教版|新人教版|部编版|统编版|新教材统编版|统编版\d+通用[^)）】\]]*)\s*[)）】\]]"
)

# 跨单元/全册综合卷标记（这类卷不应强锁单章/单单元）
_RANGE_CHAPTER_RE = re.compile(
    r"(?:第\s*)?(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[-~～至到、和]\s*(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*(?:单元|章|课)"
)
_COMPREHENSIVE_RE = re.compile(
    r"期中|期末|中考|毕业|学业水平|综合训练|综合模拟|全册|全一册|总复习|专题突破|摸底|开学"
)

_CN_NUM = r"[一二三四五六七八九十百零〇两0-9]{1,4}"
_EN_NUM = r"(?:[0-9]{1,2}|[IVX]{1,4})"

# ① 中文「第X单元/章/节/课 + 标题」
_RE_UNIT_ZH = re.compile(
    r"第\s*(?P<no>" + _CN_NUM + r")\s*(?P<kind>单元|章|节|课)\s*"
    r"(?P<title>[^\n：:，,。；;（()）【】\[\]>/＞+]{0,40})"
)
# ② 英文 Module / Unit / Chapter / Lesson + 编号 + 标题
_RE_UNIT_EN = re.compile(
    r"\b(?P<kind>Module|Unit|Chapter|Lesson|Section)\s*(?P<no>" + _EN_NUM + r")\b"
    r"(?P<title>[^\n：:，,。；;（()）【】\[\]]{0,60})",
    re.IGNORECASE,
)
# ③ 「课题N」「第N节」「NN.N / NN.N.M」小节（NN.N 同时带章.节号）
SEC_TITLE = r"[^\n：:，,。；;（()）【】\[\]>/＞+]{0,40}"
_RE_SECTION_ZH = re.compile(
    r"(?:课题|小节)\s*(?P<no>" + _CN_NUM + r")\s*(?:节|课时|讲)?\s*"
    r"(?P<title>" + SEC_TITLE + r")"
)
_RE_SECTION_JIE = re.compile(
    r"第\s*(?P<no>" + _CN_NUM + r")\s*节\s*(?P<title>" + SEC_TITLE + r")"
)
_RE_SECTION_DOT = re.compile(
    r"(?<!\d)(?P<chapter>\d{1,2})\.(?P<no>\d{1,2})(?:\.(?P<sub>\d{1,2}))?[\s+_·\-]*"
    r"(?P<title>[\u4e00-\u9fa5A-Za-z][^\n：:，,。；;（()）【】\[\]+]{0,40})"
)

# 册次 / 学段（兼容：九年级上册 / 9年级下 / 9年级全一册 / 语文8下 / 九年级下学期）
_RE_VOLUME = re.compile(
    r"(?P<g>[七八九789]|初[一二三]|高[一二三])\s*年级\s*(?:[\u4e00-\u9fa5]{0,4}?)\s*(?P<h>上|下|全一?)\s*(?:册|学期)|"
    r"(?P<g2>[七八九789]|初[一二三]|高[一二三])\s*(?:年级\s*)?(?P<h2>上|下)\s*(?:册|学期)?|"
    r"(?:语文|数学|物理|化学|英语)\s*(?P<g3>[七八九789])\s*(?P<h3>上|下)|"
    r"(?P<bx>必修|选择性必修)\s*(?P<bxn>[一二三四1-4])"
)


def _cn_to_int(s: str) -> Optional[str]:
    """中文数字 → 阿拉伯数字串；无法解析时原样返回。"""
    s = str(s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return str(int(s))
    if re.fullmatch(r"[IVX]{1,4}", s, re.IGNORECASE):
        return str({"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5,
                    "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}.get(s.upper(), s))
    if "百" in s or "十" in s:
        total, section, number = 0, 0, 0
        for ch in s:
            v = _CN_DIGITS.get(ch)
            if v is None:
                return s
            if v == 100:
                section = (section or 1) * 100
                total += section
                section = 0
            elif v == 10:
                section = (number or 1) * 10
                number = 0
            else:
                number = v
        return str(total + section + number)
    if all(ch in _CN_DIGITS for ch in s):
        return "".join(str(_CN_DIGITS[ch]) for ch in s)
    return s


def _clean_title(text: str) -> str:
    """剥离版本标签、尾部试卷类型噪音与多余空白，保留章节标题本体。"""
    s = _VERSION_TAG.sub(" ", str(text or ""))
    s = re.sub(r"[\s\u3000\u00a0]+", " ", s).strip()
    s = re.sub(r"^[（(【\[\s+·\-_]*|[)）】\]\s+·\-_]*$", "", s).strip()
    # 只剥尾部噪音；循环剥以处理「课后练习」「单元测试卷」这类叠加
    for _ in range(4):
        new = _TAIL_NOISE.sub("", s).strip(" -_+·:：,，")
        if new == s:
            break
        s = new
        if not s:
            break
    # 若剥离后整体变成了纯噪音词，也清空
    if s and _TAIL_NOISE.fullmatch(s):
        return ""
    return s.strip(" -_+·:：,，")


def _volume_of(text: str) -> str:
    m = _RE_VOLUME.search(text or "")
    if not m:
        return ""
    if m.group("bx"):
        return "%s%s" % (m.group("bx"), m.group("bxn"))
    g = m.group("g") or m.group("g2") or m.group("g3") or ""
    h = m.group("h") or m.group("h2") or m.group("h3") or ""
    gmap = {"七": "七年级", "八": "八年级", "九": "九年级",
            "7": "七年级", "8": "八年级", "9": "九年级",
            "初一": "七年级", "初二": "八年级", "初三": "九年级",
            "高一": "高一", "高二": "高二", "高三": "高三"}
    hmap = {"上": "上册", "下": "下册", "全": "全一册", "全一": "全一册"}
    return "%s%s" % (gmap.get(g, g), hmap.get(h, h + "册" if h in ("上", "下") else h))


def _is_noise_line(text: str) -> bool:
    """卷首里明显不是章节信息的排版行。"""
    t = str(text or "").strip()
    if not t or len(t) > 120:
        return True
    if _NON_CHAPTER.search(t):
        return True
    # 题号行 / 纯分值行 / 纯符号
    if re.match(r"^\s*\d{1,2}\s*[．.、]", t) or re.fullmatch(r"[\s\d（）()分分钟:：\-_.]+", t):
        return True
    return False


def _extract_lesson_title(text: str) -> str:
    """提取《篇名》或「第N课 标题」中的课文标题（主要用于语文）。"""
    if not text:
        return ""
    bm = re.search(r"《([^《》\n]{1,30})》", text)
    if bm:
        return bm.group(1).strip()
    km = re.search(r"(?:^|[\s/\\])(?:\d{1,2}|第\s*[一二三四五六七八九十\d]{1,2}\s*课)\s+([\u4e00-\u9fa5]{2,20})", text)
    if km:
        cand = _clean_title(km.group(1))
        if cand and not _NON_CHAPTER.search(cand):
            return cand
    return ""


def _has_chapter_evidence(sc: Optional[Dict[str, Any]]) -> bool:
    return bool(
        isinstance(sc, dict)
        and (sc.get("unit_title") or sc.get("section_title") or sc.get("unit_no") or sc.get("lesson_title"))
    )


def parse_chapter_text(text: str, origin: str = "paper_header") -> Optional[Dict[str, Any]]:
    """把一段卷首文本/文件名解析成 source_chapter/v1 结构化证据。

    无明确章节语义 → 返回 None（绝不猜）。origin 影响 confidence。
    """
    if not text or not isinstance(text, str):
        return None
    raw_line = re.sub(r"[\s\u3000\u00a0]+", " ", text).strip()[:120]
    if _is_noise_line(raw_line):
        return None

    # 剥除「第1-6单元 / 1~6单元」跨单元范围串后再提取单单元号，避免把「1-6单元」误当成单单元
    is_range_or_comp = bool(_RANGE_CHAPTER_RE.search(raw_line) or _COMPREHENSIVE_RE.search(raw_line))
    parse_line = _RANGE_CHAPTER_RE.sub(" ", raw_line)

    volume = _volume_of(raw_line)
    unit_no = ""
    unit_title = ""
    unit_label = ""       # 「第一单元」「第21章」「Module 1」——A 树模型标题的原始前缀
    section_no = ""
    section_title = ""
    section_label = ""
    hit_kind = ""

    m = _RE_UNIT_ZH.search(parse_line)
    if m:
        unit_no = _cn_to_int(m.group("no")) or ""
        unit_title = _clean_title(m.group("title"))
        unit_label = "第%s%s" % (m.group("no"), m.group("kind"))
        hit_kind = "unit_zh"
        # 「第X节」「第X课」属于小节/课文级别，不占单元槽位
        if m.group("kind") in ("节", "课"):
            section_no, section_title, unit_title = unit_no, unit_title, ""
            section_label, unit_label, unit_no = unit_label, "", ""
    if not unit_title and not unit_no:
        m = _RE_UNIT_EN.search(parse_line)
        if m:
            unit_no = _cn_to_int(m.group("no")) or ""
            unit_title = _clean_title(m.group("title"))
            unit_label = "%s %s" % (m.group("kind"), m.group("no"))
            hit_kind = "unit_en"

    # 小节：显式「课题N / 第N节 / NN.N」
    ms = _RE_SECTION_ZH.search(parse_line)
    if ms:
        section_no = _cn_to_int(ms.group("no")) or ""
        section_title = _clean_title(ms.group("title"))
        section_label = ("课题%s" if "课题" in parse_line else "小节%s") % ms.group("no")
        # 若 unit_title 把「课题N xxx」一并吞进来了，把课题部分剥离保留纯单元标题
        if unit_title and ("课题" in unit_title or "小节" in unit_title):
            unit_title = _clean_title(re.split(r"(?:课题|小节)", unit_title, maxsplit=1)[0])
    else:
        ms_jie = _RE_SECTION_JIE.search(parse_line)
        if ms_jie:
            section_no = _cn_to_int(ms_jie.group("no")) or ""
            section_title = _clean_title(ms_jie.group("title"))
            section_label = "第%s节" % ms_jie.group("no")
            # 「第N节」被 _RE_UNIT_ZH 当 unit 时，纠正为 section
            if hit_kind == "unit_zh" and not unit_title:
                unit_no = ""
                hit_kind = "section_only"
    md = _RE_SECTION_DOT.search(parse_line)
    if md:
        chapter_no = md.group("chapter")
        if not unit_no:
            unit_no = chapter_no
            unit_label = "第%s章" % chapter_no
        section_no = md.group("no")
        section_label = "%s.%s" % (chapter_no, section_no)
        sec_title_cand = _clean_title(md.group("title"))
        if not section_title and sec_title_cand:
            section_title = sec_title_cand
        if not unit_title:
            # NN.N 只给出节标题，A 树章标题常与之同名，仍可作为单元线索
            unit_title = sec_title_cand
            hit_kind = hit_kind or "section_dot"

    lesson_title = _extract_lesson_title(parse_line)
    if lesson_title and not section_title and hit_kind in ("", "section_only"):
        section_title = lesson_title

    if unit_title and _NON_CHAPTER.search(unit_title):
        return None
    if unit_title and len(unit_title) < 2:
        unit_title = ""
    if section_title and len(section_title) < 2:
        section_title = ""

    # 有效证据判定：支持仅有 unit_no（如「第四单元课后练习」）或仅有 lesson_title（如「《驿路梨花》分层作业」）
    if not (unit_title or section_title or unit_no or lesson_title):
        return None
    # 如果是全册综合卷（如期末模拟卷）且未命中任何具体单元/小节/课文，不产出伪单单元证据
    if is_range_or_comp and not (unit_no or section_no or lesson_title):
        return None

    conf = {"paper_header": 0.95, "section_header": 0.60,
            "filename": 0.70, "manual": 1.0}.get(origin, 0.5)
    if not unit_no:
        conf -= 0.10
    if not unit_title:
        conf -= 0.05
    if not section_title:
        conf -= 0.05

    sc: Dict[str, Any] = {
        "schema": SCHEMA,
        "raw": raw_line,
        "volume": volume,
        "unit_no": str(unit_no or ""),
        "unit_label": unit_label,
        "unit_title": unit_title,
        "section_no": str(section_no or ""),
        "section_label": section_label,
        "section_title": section_title,
        "lesson_title": lesson_title,
        "is_comprehensive": is_range_or_comp and not bool(section_no or lesson_title or (unit_no and not _RANGE_CHAPTER_RE.search(raw_line))),
        "origin": origin,
        "confidence": round(max(0.0, min(1.0, conf)), 2),
        "resolved": None,
    }
    sc["atree_query"] = build_atree_query(sc)
    return sc


def build_atree_query(sc: Optional[Dict[str, Any]]) -> str:
    """结构化证据 → A 树反查文本。分隔符用 `` > ``（与 atree_resolver 的 domain 契约一致）。

    ``chapter_path`` 输出仍用 ``" / "``，两者互不混淆：query 是输入，path 是输出。
    """
    if not isinstance(sc, dict):
        return ""
    parts: List[str] = []
    u = str(sc.get("unit_title") or "").strip()
    s = str(sc.get("section_title") or "").strip()
    ul = str(sc.get("unit_label") or "").strip()
    sl = str(sc.get("section_label") or "").strip()
    # A 树模型标题带「第X单元」/「Module N」等前缀，query 必须保留原标签，
    # 否则「第21章 信息的传递」会被改成「第21单元」，与模型节点永远匹配不上。
    if u or ul:
        parts.append(("%s %s" % (ul, u)).strip())
    if s or sl:
        parts.append(("%s %s" % (sl, s)).strip())
    return " > ".join(parts) if parts else str(sc.get("raw") or "")


def extract_from_tokens(tokens: Any, limit: int = 25) -> Optional[Dict[str, Any]]:
    """从 orig_stream.json 的卷首 token 中挑置信度最高的一条章节证据。

    兼容两套 token 方言（``p``/``table`` 与 ``p``/``tbl``），只取文本段落。
    """
    if not isinstance(tokens, (list, tuple)):
        return None
    best: Optional[Dict[str, Any]] = None
    checked = 0
    for tok in tokens[: max(1, limit)]:
        if not isinstance(tok, dict) or tok.get("t") not in ("p", "text", "title"):
            continue
        v = tok.get("v")
        if not isinstance(v, str):
            continue
        checked += 1
        if checked > max(1, limit):
            break
        sc = parse_chapter_text(v, origin="paper_header")
        if sc and (best is None or sc["confidence"] > best["confidence"]):
            best = sc
    return best


def _merge_evidence(primary: Optional[Dict[str, Any]],
                    secondary: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """合并卷首与源文件路径两处证据（互为补全，绝不丢失 volume/section_no/lesson_title）。"""
    if not _has_chapter_evidence(primary):
        return secondary
    if not _has_chapter_evidence(secondary):
        return primary
    assert primary is not None and secondary is not None
    merged = dict(primary)
    for k in ("volume", "unit_no", "unit_label", "unit_title",
              "section_no", "section_label", "section_title", "lesson_title"):
        if not merged.get(k) and secondary.get(k):
            merged[k] = secondary[k]
    if not merged.get("source_filename") and secondary.get("source_filename"):
        merged["source_filename"] = secondary["source_filename"]
    merged["atree_query"] = build_atree_query(merged)
    return merged


def extract_from_filename(path: str) -> Optional[Dict[str, Any]]:
    """从源卷相对路径与文件名解析章节（保留目录中的册次/单元线索）。"""
    if not path:
        return None
    norm = str(path).replace("\\", "/").strip()
    parts = [p for p in norm.split("/") if p]
    base = os.path.splitext(parts[-1] if parts else norm)[0]
    base_clean = re.sub(r"\s+", " ", _VERSION_TAG.sub(" ", base)).strip()

    sc_base = parse_chapter_text(base_clean, origin="filename")
    # 从目录层（倒数第 2~3 层）补足册次与缺失的单元/课题线索
    path_vol = _volume_of(norm)
    sc_dir = None
    for seg in reversed(parts[:-1]):
        seg_clean = re.sub(r"\s+", " ", _VERSION_TAG.sub(" ", seg)).strip()
        cand = parse_chapter_text(seg_clean, origin="filename")
        if cand:
            sc_dir = cand
            break

    sc = _merge_evidence(sc_base, sc_dir)
    if sc is None:
        # 全册综合卷或未命中章节的卷，只要路径含册次或纯文件名可作上下文仍不伪造章节
        return None
    if path_vol and not sc.get("volume"):
        sc["volume"] = path_vol
    sc["source_filename"] = parts[-1] if parts else norm
    return sc


def load_paper_source_chapter(pid: str, papers_dir: str,
                              todo_orig: Optional[str] = None,
                              todo_data_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """按优先级取源卷章节证据并与文件名/路径证据互补合并：
    paper_meta.json → orig_stream.json → todo_data.json.source_chapter_hint → 文件路径。

    全程只读，任何异常均降级到下一级，绝不因缺文件中断切题。
    """
    pid = str(pid or "").strip()
    if not pid or not papers_dir:
        return None
    paper_dir = os.path.join(papers_dir, pid)

    # 先查 todo_data.json 中的 orig 路径与 hint，用于补全册次与小节
    todo_hint: Optional[Dict[str, Any]] = None
    if todo_data_path and os.path.isfile(todo_data_path):
        try:
            with open(todo_data_path, "r", encoding="utf-8") as f:
                todo = json.load(f)
            rows = list(todo.get("todo") or []) + list(todo.get("excluded") or [])
            row = next((r for r in rows if isinstance(r, dict) and str(r.get("id") or "") == pid), None)
            if row:
                hint = row.get("source_chapter_hint")
                if _has_chapter_evidence(hint):
                    todo_hint = hint
                todo_orig = todo_orig or row.get("orig") or row.get("solution_src")
        except Exception:
            pass

    sc_file = extract_from_filename(todo_orig) if todo_orig else None
    sc_header: Optional[Dict[str, Any]] = None

    # ① Phase 4 落盘的卷首元数据
    meta_fp = os.path.join(paper_dir, "paper_meta.json")
    if os.path.isfile(meta_fp):
        try:
            with open(meta_fp, "r", encoding="utf-8") as f:
                meta = json.load(f)
            if not todo_orig and meta.get("todo_orig"):
                todo_orig = str(meta.get("todo_orig"))
                sc_file = extract_from_filename(todo_orig)
            sc = meta.get("source_chapter")
            if _has_chapter_evidence(sc):
                sc_header = sc
            else:
                head = meta.get("head_tokens")
                got = extract_from_tokens(head)
                if _has_chapter_evidence(got):
                    sc_header = got
                else:
                    title = meta.get("paper_title")
                    got = parse_chapter_text(str(title or ""), origin="paper_header")
                    if _has_chapter_evidence(got):
                        sc_header = got
        except Exception:
            pass

    # ② 原始 token 流（历史卷未跑新 build_papers 时仍可用）
    if not sc_header:
        stream_fp = os.path.join(paper_dir, "orig_stream.json")
        if os.path.isfile(stream_fp):
            try:
                with open(stream_fp, "r", encoding="utf-8") as f:
                    tokens = json.load(f)
                got = extract_from_tokens(tokens)
                if _has_chapter_evidence(got):
                    sc_header = got
            except Exception:
                pass

    # 若文件名包含明确小节号(如 22.2)或课题号(如 课题3)而卷首没有，则以小节更具体者优先补全
    if _has_chapter_evidence(sc_header) and _has_chapter_evidence(sc_file):
        assert sc_header is not None and sc_file is not None
        if sc_file.get("section_no") and not sc_header.get("section_no"):
            merged = _merge_evidence(sc_file, sc_header)
        else:
            merged = _merge_evidence(sc_header, sc_file)
    elif _has_chapter_evidence(sc_header):
        merged = sc_header
    elif _has_chapter_evidence(todo_hint):
        merged = _merge_evidence(todo_hint, sc_file)
    else:
        merged = sc_file

    if merged and todo_orig:
        vol = _volume_of(todo_orig)
        if vol and not merged.get("volume"):
            merged["volume"] = vol
        if not merged.get("source_filename"):
            merged["source_filename"] = os.path.basename(str(todo_orig).replace("\\", "/"))
    return merged


def attach_source_chapter(rec: Dict[str, Any], sc: Optional[Dict[str, Any]],
                          audit: Optional[Dict[str, Any]] = None) -> None:
    """把章节证据挂进题库记录（content + _provenance 双写）。

    ``content.source_chapter`` 是跨端唯一消费入口（零 DDL 内嵌，见 dofee2
    ingest 契约）；``_provenance.source_chapter`` 只做本地审计留痕，不入库。
    """
    if not isinstance(rec, dict) or not _has_chapter_evidence(sc):
        return
    assert sc is not None
    if audit and isinstance(audit, dict) and audit.get("source_chapter_resolution"):
        sc = dict(sc)
        sc["resolved"] = audit["source_chapter_resolution"]
    content = rec.setdefault("content", {})
    if isinstance(content, dict):
        content["source_chapter"] = sc
    prov = rec.setdefault("_provenance", {})
    if isinstance(prov, dict):
        prov["source_chapter"] = {
            "raw": sc.get("raw", ""),
            "origin": sc.get("origin", ""),
            "confidence": sc.get("confidence", 0.0),
            "atree_aligned": bool(sc.get("resolved")),
        }


def resolve_atree(sc: Optional[Dict[str, Any]], mapper: Any,
                  subject: str = "") -> Optional[Dict[str, Any]]:
    """用双树 mapper 把章节证据解析成 A 树节点，回填 ``sc['resolved']``。

    优先用 ``resolved``（生成端已算好）→ mapper 的结构化方法 → 旧的
    ``resolve_atree_node_by_domain`` 文本兜底。任何异常都留痕降级，绝不伪造节点。
    """
    if not isinstance(sc, dict) or mapper is None:
        return sc
    if isinstance(sc.get("resolved"), dict) and sc["resolved"].get("textbook_node_id"):
        return sc
    query = str(sc.get("atree_query") or build_atree_query(sc))
    if not query:
        return sc
    node_id, chapter_path, matched_by = None, None, ""
    try:
        fn = getattr(mapper, "resolve_atree_node_by_source_chapter", None)
        if callable(fn):
            res = fn(sc)
            if isinstance(res, dict):
                node_id = res.get("textbook_node_id")
                chapter_path = res.get("chapter_path")
                matched_by = res.get("matched_by", "structured")
            elif isinstance(res, (tuple, list)) and len(res) >= 2:
                node_id, chapter_path = res[0], res[1]
                matched_by = "structured"
        if not node_id:
            legacy = getattr(mapper, "resolve_atree_node_by_domain", None)
            if callable(legacy):
                node_id, chapter_path = legacy(query)
                matched_by = "domain_text_fallback" if node_id else ""
    except Exception as exc:  # 降级必须留痕
        sc["resolve_error"] = "%s: %s" % (type(exc).__name__, exc)
        return sc
    if node_id:
        sc["resolved"] = {
            "textbook_node_id": node_id,
            "chapter_path": chapter_path or "",
            "matched_by": matched_by,
            "confidence": sc.get("confidence", 0.0),
            "model": "%s_双树映射模型.json" % (subject or ""),
        }
    return sc


def read_source_chapter_from_record(content: Any) -> Optional[Dict[str, Any]]:
    """从 Turso/JSONL 的 content（对象或 JSON 字符串）里取出章节证据。"""
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except Exception:
            return None
    if not isinstance(content, dict):
        return None
    sc = content.get("source_chapter")
    if isinstance(sc, str):
        try:
            sc = json.loads(sc)
        except Exception:
            return None
    if _has_chapter_evidence(sc):
        return sc
    return None


def enrich_paper_rows(rows: Any, pid: str, papers_dir: str,
                      todo_data_path: Optional[str] = None,
                      mapper: Any = None, subject: str = "",
                      source_chapter: Optional[Dict[str, Any]] = None) -> Any:
    """生成侧统一接入点：一卷只算一次章节证据，批量挂到该卷所有题目。

    由各学科 ``make_jsonl_*.py`` 在 ``build_paper(pid)`` 的 ``return rows``
    处调用，避免六份模板各自复制一套解析/映射/写字段逻辑而再次漂移。

    - 无章节证据 → rows 原样返回（历史卷零影响）；
    - 有 mapper 且能唯一命中 A 树 →
      * 若命中了小节级节点，直接覆盖 chapter_path / textbook_node_id；
      * 若只命中了单元级 (unit_only)，且题目现有节点同属该单元下小节，保留小节精度；
        若现有节点为空或跨单元错配，则用源卷单元节点纠偏覆盖；
    - 歧义/未命中 → 保持原映射结果，只挂证据，绝不伪造节点。
    """
    if not isinstance(rows, (list, tuple)) or not rows:
        return rows
    # 调用方可直接注入（如 dofee2/外部入口已解析好的证据），否则按卷目录三级加载
    sc = source_chapter if isinstance(source_chapter, dict) else load_paper_source_chapter(
        pid, papers_dir, todo_data_path=todo_data_path)
    if not sc:
        return rows

    resolution = None
    if mapper is not None:
        try:
            fn = getattr(mapper, "resolve_atree_node_by_source_chapter", None)
            if callable(fn):
                res = fn(sc)
                if isinstance(res, dict) and res.get("textbook_node_id"):
                    resolution = res
        except Exception as exc:
            sc["resolve_error"] = "%s: %s" % (type(exc).__name__, exc)
    if resolution:
        sc["resolved"] = {
            "textbook_node_id": resolution["textbook_node_id"],
            "chapter_path": resolution.get("chapter_path") or "",
            "matched_by": resolution.get("matched_by") or "structured",
            "confidence": sc.get("confidence", 0.0),
            "model": "%s_双树映射模型.json" % (subject or ""),
        }

    # 如果只命中到单元节点，收集其子节点 ID，用于保留同单元内已有的精细小节映射
    unit_child_ids = set()
    if resolution and resolution.get("matched_by") == "unit_only" and mapper is not None:
        tb_nodes = getattr(getattr(mapper, "model", None), "textbook_nodes", None) or {}
        u_node = tb_nodes.get(resolution["textbook_node_id"])
        if isinstance(u_node, dict):
            for ch in (u_node.get("children") or []):
                if ch.get("node_id"):
                    unit_child_ids.add(ch["node_id"])

    for rec in rows:
        if not isinstance(rec, dict):
            continue
        if resolution:
            cur_nid = str(rec.get("textbook_node_id") or "")
            cur_cpath = str(rec.get("chapter_path") or "")
            keep_finer_sec = (
                resolution.get("matched_by") == "unit_only"
                and cur_cpath
                and cur_nid in unit_child_ids
            )
            if not keep_finer_sec:
                # 源卷证据 > B 池概念反查 / AI 猜章节（M164、英语 L3 同类错配）
                rec["textbook_node_id"] = resolution["textbook_node_id"]
                rec["chapter_path"] = resolution.get("chapter_path") or ""
            prov = rec.setdefault("_provenance", {})
            if isinstance(prov, dict):
                tm = prov.setdefault("_topic_mapping", {})
                if isinstance(tm, dict):
                    tm["source_chapter_aligned"] = True
                    tm["source_chapter_resolution"] = sc["resolved"]
                    if keep_finer_sec:
                        tm["source_chapter_kept_finer_section"] = True
        attach_source_chapter(rec, sc)
    return rows


def source_chapter_keywords(sc: Optional[Dict[str, Any]]) -> List[str]:
    """章节证据 → 可用于组卷 LIKE 匹配的关键词（去重、去噪、保序）。"""
    if not isinstance(sc, dict):
        return []
    out: List[str] = []
    for key in ("unit_title", "section_title", "chapter_path", "raw"):
        val = sc.get(key)
        if key == "chapter_path":
            val = (sc.get("resolved") or {}).get("chapter_path") or ""
        val = str(val or "").strip()
        if not val or len(val) < 2:
            continue
        for piece in re.split(r"[/>＞\s]+", val):
            piece = _clean_title(piece)
            if len(piece) >= 2 and piece not in out:
                out.append(piece)
    return out
