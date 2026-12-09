# -*- coding: utf-8 -*-
"""
ai_random_qc_engine.py - 基于本地 AI 的试题全量质检与异常自进化闭环引擎 (v2.2.0)
=============================================================================
核心功能规范：
1. 质检覆盖率 (Full 100% QC Coverage):
   - 默认实现 100% (sample_rate=1.0) 全量 AI 逐题质检（兼容按比例抽样参数）；
   - 输入双源证据：scripts 提取的 `extracted_json`（图片已替换为 `{{IMG_xxx}}` 占位符）
     与原 Word 文档上下文片段 `raw_context`（orig.txt / solution.txt 相邻文本）。

2. 质检与修复标准 (Teacher Perspective Audit):
   - 严格校验完整性与边界（防串题/断题、复合阅读 material+sub_questions）、
     学科专项（数理 LaTeX/公式图与配图、化学上下标与反应式、语英填空与换行）、
     配图/表格校验（严禁篡改/捏造 {{IMG_xxx}} 编号）、忠于原卷答案与解析容错。
   - 对可无副作用安全修复的格式/归位问题，经静态闸门复核后应用 `fixed_data`；
   - 对高风险问题（`is_pass=false`、答案存疑 `SUSPECT_ANSWER`、关键图表缺失等），
     归因 `root_cause` / `review_flags` 并交由隔离闸门淘汰该题。

3. 异常闭环机制 (Anomaly Closed-Loop):
   - 一旦质检发现缺陷 (FAIL 或包含 BLOCKER 缺陷)：
     * 自动分析根因，注入活跃负样本库 (active_negative_bank.json)；
     * 触发全库历史试题排查与根因修复/淘汰闭环。

修复记录：
- v2.2.0 (2026-12-06):
  * 现象：源卷错印重复项（「任选两个…a²-1，a²-1，a²-2a+1」）与开放性解答题误标 fill_blank 漏过质检进入客观诊断池。
  * 修法：静态守卫新增 DUPLICATE_CANDIDATE_IN_STEM 与 Q_TYPE_MISCLASSIFIED（无填空槽开放解答误标 fill_blank）；Prompt 补充源卷待选重复与题型错配硬拦规则。
- v2.3.0 (2026-12-10):
  * 现象：M182 Q1 等出现核心方程表达式丢失（「方程的根是（）」）、卷头横幅/【解析】截图混入题干或选项、陈旧 PNG 覆盖 WMF 及纯章节标题伪题（「3 实际问题与一元二次方程」）入库。
  * 修法：静态守卫新增陈旧 PNG mtime 倒挂校验、题干/选项配图横幅与解析截图（OCR）校验、方程缺式断句与纯章节标题伪题拦截；Prompt 同步增补红线规则。
=============================================================================
"""
from __future__ import annotations

__version__ = "2.3.0"

import argparse
import copy
import datetime
import hashlib
import json
import math
import os
import random
import re
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

# ─────────────────────────────────────────────────────────────────────────────
# 路径与环境加载
# ─────────────────────────────────────────────────────────────────────────────
_HERE = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(_HERE)
_SKILL_ROOT = _PROJECT_ROOT
_SKILL_REFERENCES = os.path.join(_PROJECT_ROOT, "references")
_DEFAULT_BANK_PATH = os.path.join(_SKILL_REFERENCES, "active_negative_bank.json")
_DEFAULT_VAULT_PATH = os.path.join(_SKILL_REFERENCES, "bad_case_vault.json")
_QC_GUARD_DIR = os.path.join(_PROJECT_ROOT, "_tmp_qc_guard")
_DEFAULT_REPO_DIR = os.path.join(_PROJECT_ROOT, "hub", "repository")
_PROD_SKILL_BATCH_DIR = os.environ.get(
    "BATCH_EXAM_SKILL_DIR",
    r"D:\zy\project\skill\skills\user-level\batch-exam-question-bank",
)
_PROD_SKILL_DAILY_DIR = os.environ.get(
    "DAILY_BATCH_SKILL_DIR",
    r"D:\zy\project\skill\skills\user-level\question-bank-daily-batch",
)


def _load_active_negative_rules(
    subject: str = "",
    bank_path: str = _DEFAULT_BANK_PATH,
    limit: int = 8,
) -> List[str]:
    """从活跃负样本库召回高频、非守卫侧的高压禁令供 AI 质检动态挂载。"""
    if not os.path.isfile(bank_path):
        return []
    try:
        with open(bank_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    rules = data.get("rules") or []
    sub_short = str(subject or "").replace("初中", "").strip()
    cands = []
    for r in rules:
        inst = str(r.get("negative_instruction") or "").strip()
        if not inst or any(k in inst for k in ("试图修改标准答案", "未通过安全守卫", "源卷未提供")):
            continue
        r_sub = str(r.get("subject") or "")
        sub_hit = 1 if (not sub_short or not r_sub or sub_short in r_sub or r_sub in str(subject or "")) else 0
        cnt = int(r.get("activation_count") or 0)
        ts = str(r.get("last_seen_at") or r.get("created_at") or "")
        cands.append((sub_hit, cnt, ts, inst))
    cands.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    seen = set()
    out: List[str] = []
    for _, _, _, inst in cands:
        if inst not in seen:
            seen.add(inst)
            out.append(inst)
            if len(out) >= limit:
                break
    return out

# 纯 Python 安全加载环境变量（兼容未安装 python-dotenv 的环境）
_ENV_CANDIDATES = [
    os.path.join(_PROJECT_ROOT, ".env"),
]
for _env_f in _ENV_CANDIDATES:
    if os.path.isfile(_env_f):
        try:
            with open(_env_f, "r", encoding="utf-8") as _f:
                for _line in _f:
                    _line = _line.strip()
                    if not _line or _line.startswith("#") or "=" not in _line:
                        continue
                    _k, _v = _line.split("=", 1)
                    os.environ.setdefault(_k.strip(), _v.strip().strip("\"'"))
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# 图片真伪判定（防盗水印图标 vs 正图）
# ─────────────────────────────────────────────────────────────────────────────
_SUBJECT_WORK_DIRS = {
    "初中物理": ("work_phys9_scan", "work_phys8_scan"),
    "高中物理": ("work_phys_g1_scan", "work_phys_g2_scan", "work_phys_g3_scan"),
    "初中化学": ("work_chem9_scan",),
    "高中化学": ("work_chem_g1_scan", "work_chem_g2_scan", "work_chem_g3_scan"),
    "初中数学": ("work_math9_scan", "work_math8_scan", "work_math7_scan"),
    "高中数学": ("work_math_g1_scan", "work_math_g2_scan", "work_math_g3_scan"),
    "初中语文": ("work_chn9_scan", "work_chn8_scan", "work_chn7_scan"),
    "高中语文": ("work_chn_g1_scan", "work_chn_g2_scan", "work_chn_g3_scan"),
}
_TINY_IMG_CACHE: Dict[str, bool] = {}
_RAW_TEXT_CACHE: Dict[Tuple[str, str], List[str]] = {}
_CACHE_LOCK = threading.Lock()


def _resolve_paper_dir(question: Dict[str, Any]) -> Optional[str]:
    """根据题目 _provenance.paper、subject 与 grade 定位试卷工作目录 (<work_dir>/papers/<pid>)。"""
    prov = question.get("_provenance") or {}
    paper = str(prov.get("paper") or "").strip()
    if not paper:
        return None
    subject = str(question.get("subject") or "")
    grade = str(question.get("grade") or "")
    is_high = grade in ("高一", "高二", "高三") or "高" in grade
    if "语文" in subject:
        if "高一" in grade:
            work_dirs: Tuple[str, ...] = ("work_chn_g1_scan", "work_chn_g2_scan", "work_chn_g3_scan")
        elif "高二" in grade:
            work_dirs = ("work_chn_g2_scan", "work_chn_g1_scan", "work_chn_g3_scan")
        elif "高三" in grade:
            work_dirs = ("work_chn_g3_scan", "work_chn_g2_scan", "work_chn_g1_scan")
        elif "七" in grade:
            work_dirs = ("work_chn7_scan", "work_chn8_scan", "work_chn9_scan")
        elif "八" in grade:
            work_dirs = ("work_chn8_scan", "work_chn7_scan", "work_chn9_scan")
        else:
            work_dirs = ("work_chn9_scan", "work_chn8_scan", "work_chn7_scan")
    else:
        prefix = "高中" if is_high else "初中"
        key = prefix + subject if (prefix + subject) in _SUBJECT_WORK_DIRS else subject
        work_dirs = _SUBJECT_WORK_DIRS.get(key, ())
        if not work_dirs:
            work_dirs = tuple(d for v in _SUBJECT_WORK_DIRS.values() for d in v)
    for wd in work_dirs:
        pdir = os.path.join(_SKILL_ROOT, wd, "papers", paper)
        if os.path.isdir(pdir):
            return pdir
    return None


def _is_tiny_watermark_image(question: Dict[str, Any], fname: str,
                             max_side: int = 40) -> bool:
    """判断某题引用的图片是否为「微型防盗水印图标」。"""
    prov = question.get("_provenance") or {}
    paper = str(prov.get("paper") or "").strip()
    if not paper:
        return True
    cache_key = "|".join([paper, fname])
    with _CACHE_LOCK:
        if cache_key in _TINY_IMG_CACHE:
            return _TINY_IMG_CACHE[cache_key]
    pdir = _resolve_paper_dir(question)
    tiny = True
    if pdir:
        fp = os.path.join(pdir, "media", fname)
        if os.path.isfile(fp):
            try:
                from PIL import Image as _Image
                with _Image.open(fp) as _im:
                    w, h = _im.size
                tiny = (w <= max_side and h <= max_side)
            except Exception:
                tiny = True
    with _CACHE_LOCK:
        _TINY_IMG_CACHE[cache_key] = tiny
    return tiny


# ─────────────────────────────────────────────────────────────────────────────
# K12 全科 AI 质检辅助：图片占位符可逆映射 & 原卷上下文切片 (raw_context)
# ─────────────────────────────────────────────────────────────────────────────
_IMG_HTML_RE = re.compile(r"<img\b[^>]*>", re.I)
_IMG_SRC_RE = re.compile(r"""\bsrc=["']([^"']+)["']""", re.I)
_PH_IMG_RE = re.compile(r"\{\{IMG_\d{3}\}\}")

_QTYPE_TO_CN = {
    "single_choice": "单选",
    "multiple_choice": "多选",
    "fill_blank": "填空",
    "word_filling": "填空",
    "short_answer": "解答",
    "calculation": "解答",
    "experiment_essay": "解答",
    "reading_comprehension": "阅读理解",
    "cloze": "完形填空",
    "essay": "作文",
}

HIGH_RISK_FLAGS = frozenset({
    "SUSPECT_ANSWER",
    "MISSING_TABLE_OR_DIAGRAM",
    "ANSWER_MISALIGNED",
    "MATERIAL_STRUCTURE_ERROR",
    "TRUNCATED_TEXT",
    "FORMULA_CORRUPTED",
})


def _read_lines_cached(pdir: str, fname: str) -> List[str]:
    key = (pdir, fname)
    with _CACHE_LOCK:
        if key in _RAW_TEXT_CACHE:
            return _RAW_TEXT_CACHE[key]
    fp = os.path.join(pdir, fname)
    lines: List[str] = []
    if os.path.isfile(fp):
        try:
            with open(fp, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except Exception:
            lines = []
    with _CACHE_LOCK:
        _RAW_TEXT_CACHE[key] = lines
    return lines


def prepare_extracted_with_placeholders(
    q: Dict[str, Any]
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], Dict[str, str]]:
    """将题干/选项/材料/答案/解析中的所有 <img> 替换为 {{IMG_001}} 占位符，返回可逆映射表。"""
    ph_map: Dict[str, Dict[str, Any]] = {}
    tag_to_ph: Dict[str, str] = {}
    base_to_ph: Dict[str, str] = {}
    counter = [0]

    def _alloc(tag_html: str) -> str:
        if tag_html in tag_to_ph:
            return tag_to_ph[tag_html]
        counter[0] += 1
        ph = f"{{{{IMG_{counter[0]:03d}}}}}"
        m_src = _IMG_SRC_RE.search(tag_html)
        src = m_src.group(1) if m_src else ""
        base = os.path.basename(src.split("?")[0]) if src else ""
        tag_to_ph[tag_html] = ph
        if base and base not in base_to_ph:
            base_to_ph[base] = ph
        ph_map[ph] = {
            "tag": tag_html,
            "src": src,
            "basename": base,
            "is_inline_formula": ("qb-inline-formula" in tag_html or "inline-img" in tag_html or "sol_formula" in tag_html),
        }
        return ph

    def _sub(text: Any) -> str:
        if not text:
            return ""
        return _IMG_HTML_RE.sub(lambda m: _alloc(m.group(0)), str(text))

    c = q.get("content") or {}
    s = q.get("solution") or {}
    prov = q.get("_provenance") or {}
    q_type = str(q.get("q_type") or "short_answer")

    mat_raw = c.get("material")
    if isinstance(mat_raw, dict):
        mat_text = _sub(mat_raw.get("text") or "")
    elif mat_raw:
        mat_text = _sub(mat_raw)
    else:
        mat_text = _sub(c.get("shared_passage") or c.get("shared_material") or "")
    mat_val: Optional[str] = mat_text if mat_text.strip() else None

    stem_ph = _sub(c.get("stem") or "")
    opts_ph = [_sub(o) for o in (c.get("options") or [])]
    ans_ph = _sub(s.get("answer") or "")
    expl_ph = _sub(s.get("explanation") or "")

    subs_out = []
    for sq in (c.get("sub_questions") or []):
        sq_stem = _sub(sq.get("stem") or "")
        sq_opts = [_sub(o) for o in (sq.get("options") or [])]
        sq_ans = _sub(sq.get("answer") or "")
        sq_expl = _sub(sq.get("solution") or "")
        sq_blob = " ".join([sq_stem] + sq_opts + [sq_ans, sq_expl])
        sq_imgs = sorted(set(_PH_IMG_RE.findall(sq_blob)))
        subs_out.append({
            "question_number": str(sq.get("sub_id") or ""),
            "stem": sq_stem,
            "options": sq_opts,
            "images": sq_imgs,
            "answer": sq_ans,
            "analysis": sq_expl,
            "sub_questions": [],
        })

    extracted = {
        "question_number": str(prov.get("number") or ""),
        "subject": str(q.get("subject") or ""),
        "question_type": _QTYPE_TO_CN.get(q_type, q_type),
        "material": mat_val,
        "stem": stem_ph,
        "options": opts_ph,
        "images": list(ph_map.keys()),
        "answer": ans_ph,
        "analysis": expl_ph,
        "sub_questions": subs_out,
    }
    return extracted, ph_map, base_to_ph


def extract_raw_context(q: Dict[str, Any], base_to_ph: Dict[str, str], max_chars: int = 2400) -> str:
    """从原 Word 解析流 (orig.txt / solution.txt) 截取该题前后上下文作为 AI 核对基准。"""
    pdir = _resolve_paper_dir(q)
    if not pdir:
        return "(未定位到原卷解析流目录，仅基于结构化试题 JSON 自洽性核验)"

    c = q.get("content") or {}
    prov = q.get("_provenance") or {}
    num = prov.get("number")
    # 提取题干纯文本关键锚点（兼容讲义重编题号后按题面定位）
    raw_stem = str(c.get("stem") or "")
    if not raw_stem and c.get("sub_questions"):
        raw_stem = str((c["sub_questions"][0] or {}).get("stem") or "")
    plain_stem = re.sub(r"<[^>]+>", "", raw_stem).strip()
    plain_lines = [ln.strip() for ln in plain_stem.splitlines() if len(re.sub(r"[\s_＿]+", "", ln)) >= 6]
    anchor_str = re.sub(r"\s+", "", plain_lines[0])[:14] if plain_lines else re.sub(r"\s+", "", plain_stem)[:14]

    def _replace_raw_imgs(text: str) -> str:
        def _rep_one(name: str) -> str:
            b = os.path.basename(name.strip())
            if b in base_to_ph:
                return base_to_ph[b]
            stem_png = os.path.splitext(b)[0] + ".png"
            if stem_png in base_to_ph:
                return base_to_ph[stem_png]
            return f"[RAW_IMG:{b}]"
        text = re.sub(r"\[\[IMG\s+([^\]]+)\]\]", lambda m: _rep_one(m.group(1)), text)
        text = re.sub(r"\[IMG:([^\]]+)\]", lambda m: _rep_one(m.group(1)), text)
        return text

    def _locate_window(lines: List[str], num_val: Any, before: int, after: int, prefer_sol: bool = False) -> str:
        if not lines:
            return "(空)"
        hit_idx = None
        if anchor_str and len(anchor_str) >= 6:
            for idx, ln in enumerate(lines):
                if anchor_str in re.sub(r"\s+", "", ln):
                    hit_idx = idx
                    break
        if hit_idx is None and num_val is not None:
            pat = re.compile(rf"^\s*(?:【例)?\s*{re.escape(str(num_val))}\s*(?:】|[．.、])")
            for idx, ln in enumerate(lines):
                if pat.match(ln):
                    hit_idx = idx
                    if not prefer_sol:
                        break
        if hit_idx is None:
            return "\n".join(lines[:min(15, len(lines))])[:max_chars]
        lo = max(0, hit_idx - before)
        hi = min(len(lines), hit_idx + after)
        chunk = _replace_raw_imgs("\n".join(lines[lo:hi]))
        if len(chunk) > max_chars:
            chunk = chunk[:max_chars] + "\n...(上下文截断)"
        return chunk

    orig_lines = _read_lines_cached(pdir, "orig.txt")
    if not orig_lines:
        stream_fp = os.path.join(pdir, "orig_stream.json")
        if os.path.isfile(stream_fp):
            try:
                toks = json.load(open(stream_fp, encoding="utf-8"))
                orig_lines = [str(tk.get("v") or "") for tk in toks if tk.get("t") == "p"]
            except Exception:
                orig_lines = []
    sol_lines = _read_lines_cached(pdir, "solution_inline.txt") or _read_lines_cached(pdir, "solution.txt")

    orig_snip = _locate_window(orig_lines, num, before=6, after=16, prefer_sol=False)
    sol_snip = _locate_window(sol_lines, num, before=4, after=18, prefer_sol=True)

    # 检测是否有原卷页面截图（若有则标注，无则诚实告知）
    page_imgs = []
    pages_dir = os.path.join(pdir, "pages")
    if os.path.isdir(pages_dir):
        page_imgs = [fn for fn in sorted(os.listdir(pages_dir)) if fn.lower().endswith((".png", ".jpg", ".jpeg"))][:3]

    screen_note = f"已有页面截图: {page_imgs}" if page_imgs else "无原卷整页截图（已附原 Word 文本流及公式/图片对应片段）"
    return (
        f"[原卷文本片段 (orig.txt 附近)]\n{orig_snip}\n\n"
        f"[原卷答案解析片段 (solution.txt 附近)]\n{sol_snip}\n\n"
        f"[页面截图状态]: {screen_note}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# 数据结构定义
# ─────────────────────────────────────────────────────────────────────────────
SEVERITY_BLOCKER = "BLOCKER"  # 阻断性缺陷（如答案相反、题干读不懂、公式乱码）
SEVERITY_MAJOR = "MAJOR"      # 严重缺陷（如选项不完全互斥、设问有微小歧义）
SEVERITY_MINOR = "MINOR"      # 轻微瑕疵（排版标点小瑕疵）


@dataclass
class TeacherDefect:
    """质检教师指出的单项试题缺陷"""
    dimension: str              # READABILITY | LOGIC_RIGOR | SCIENTIFIC_TRUTH
    severity: str               # BLOCKER | MAJOR | MINOR
    target_field: str           # content.stem | solution.answer | solution.explanation 等
    evidence: str               # 违规证据片段/原文摘录
    root_cause: str             # 根因分析诊断
    suggested_fix: str          # 教师修改建议

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TeacherAuditResult:
    """单道试题的专业质检评审结果"""
    question_id: str
    verdict: str                # PASS | WARN | FAIL
    readability_score: float    # 可读性得分 (0.0 ~ 100.0)
    logic_score: float          # 逻辑严谨性得分 (0.0 ~ 100.0)
    overall_score: float        # 综合质量评分 (0.0 ~ 100.0)
    defects: List[TeacherDefect] = field(default_factory=list)
    teacher_comment: str = ""   # 教师评审总结
    audited_at: str = ""
    is_pass: bool = True
    review_flags: List[str] = field(default_factory=list)
    fixed_data: Optional[Dict[str, Any]] = None
    root_cause: str = ""
    fixed_applied: bool = False

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["defects"] = [item.to_dict() for item in self.defects]
        return d


@dataclass
class BatchSamplingQCReport:
    """批次抽检全景报告"""
    batch_name: str
    total_questions: int
    sample_rate: float
    sampled_count: int
    pass_count: int
    warn_count: int
    fail_count: int
    audit_results: List[TeacherAuditResult] = field(default_factory=list)
    has_anomaly: bool = False
    closed_loop_actions: List[str] = field(default_factory=list)
    generated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["audit_results"] = [item.to_dict() for item in self.audit_results]
        return d


# ─────────────────────────────────────────────────────────────────────────────
# 模块 1：抽检配置与随机抽样调度器 (RandomQCSampler)
# ─────────────────────────────────────────────────────────────────────────────
class RandomQCSampler:
    """试题质检采样调度器，默认 100% 全量质检（sample_rate=1.0），兼容按比例抽检"""

    @staticmethod
    def calculate_sample_size(total_count: int, sample_rate: float = 1.0) -> int:
        """根据题量与抽检率计算需抽样题数（>=1.0 即 100% 全量质检）。"""
        if total_count <= 0:
            return 0
        if sample_rate >= 1.0:
            return total_count
        if total_count == 1:
            return 1
        return max(1, round(total_count * sample_rate))

    @staticmethod
    def sample_questions(
        questions: List[Dict[str, Any]],
        sample_rate: float = 1.0,
        seed: Optional[int] = None
    ) -> List[Tuple[int, Dict[str, Any]]]:
        """对传入的试题列表进行全量（默认）或随机抽样，返回 [(原始索引, 试题字典), ...]。"""
        total = len(questions)
        k = RandomQCSampler.calculate_sample_size(total, sample_rate)
        if k == 0:
            return []

        all_indices = list(range(total))
        if k >= total:
            sampled_indices = all_indices
        else:
            rng = random.Random(seed) if seed is not None else random.Random()
            sampled_indices = sorted(rng.sample(all_indices, k))

        sampled_items: List[Tuple[int, Dict[str, Any]]] = []
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        for idx in sampled_indices:
            q_copy = dict(questions[idx])
            q_copy["_sampling_info"] = {
                "is_sampled": True,
                "sample_rate": sample_rate,
                "original_index": idx,
                "sampled_at": now_str,
            }
            sampled_items.append((idx, q_copy))

        return sampled_items


def resolve_automation_task_model() -> str:
    """从当前 Automation 会话对应的 sidecar.json 中读取用户手动指定的 --model。

    不硬编码任何 AI 模型名称；若未在 Automation 上下文中运行，则返回环境变量
    AI_QC_MODEL 或回退标识 'automation-session-agent'。
    """
    env_model = (os.environ.get("AI_QC_MODEL") or "").strip()
    if env_model:
        return env_model

    project_id = (os.environ.get("ANTIGRAVITY_PROJECT_ID") or "").strip()
    if project_id and project_id != "outside-of-project":
        cfg_root = os.path.join(os.path.expanduser("~"), ".gemini", "config")
        cfg_path = os.path.join(cfg_root, "config.json")
        if os.path.isfile(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                sidecar_name = None
                for name, meta in (cfg.get("sidecars") or {}).items():
                    if isinstance(meta, dict) and meta.get("projectId") == project_id:
                        sidecar_name = name
                        break
                if sidecar_name:
                    sc_path = os.path.join(cfg_root, "sidecars", sidecar_name, "sidecar.json")
                    if os.path.isfile(sc_path):
                        with open(sc_path, "r", encoding="utf-8") as f:
                            sc = json.load(f)
                        for arg in sc.get("args") or []:
                            if isinstance(arg, str) and arg.startswith("--model="):
                                m = arg.split("=", 1)[1].strip()
                                if m:
                                    return m
            except Exception:
                pass
    return "automation-session-agent"


# ─────────────────────────────────────────────────────────────────────────────
# 模块 2：专业质检教师视角审查员 (TeacherPerspectiveAuditor)
# ─────────────────────────────────────────────────────────────────────────────
class TeacherPerspectiveAuditor:
    """模拟专业质检教师视角，深度审查试题的可读性与逻辑严谨性"""

    # 本机 AI 运行时端口（仅在显式启用 local_runtime 模式时使用）
    LOCAL_BASE_URL = "http://127.0.0.1:8321"

    @staticmethod
    def _local_runtime_alive(host: str = "127.0.0.1", port: int = 8321,
                             timeout: float = 0.6) -> bool:
        """探测本机运行时是否在线：socket 优先，失败再用 HTTP 复核。"""
        import socket
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            pass
        try:
            import urllib.request
            import urllib.error
            url = "http://%s:%d/v1/models" % (host, port)
            op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            req = urllib.request.Request(url, method="GET")
            try:
                with op.open(req, timeout=2.0) as resp:
                    return resp.status < 600
            except urllib.error.HTTPError:
                return True
        except Exception:
            return False
        return False

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: int = 45
    ):
        # 供应商选择（默认改为 agent_session，由当前 Automation 会话 Agent 在对话内评审）：
        #   1) AI_QC_PROVIDER=agent_session / workbuddy_session（默认推荐，不调外部模型 API）
        #   2) AI_QC_PROVIDER=local_runtime / remote 仅作显式手动兼容
        _prov = (os.environ.get("AI_QC_PROVIDER") or "").strip().lower()
        if not _prov or _prov in ("agent_session", "session", "workbuddy_session"):
            _prov = "agent_session"
        elif _prov in ("workbuddy", "local", "localhost"):
            _prov = "local_runtime"
        elif _prov not in ("local_runtime", "remote"):
            _prov = "agent_session"
        self.provider = _prov

        resolved_model = model or resolve_automation_task_model()
        if self.provider == "agent_session":
            self.api_key = "agent-session"
            self.base_url = ""
            self.model = resolved_model
            self.timeout = timeout
            return

        if self.provider == "local_runtime":
            self.api_key = api_key or os.environ.get("AI_GATE_API_KEY") or "local-runtime"
            _explicit = (base_url or "").strip()
            _lb = _explicit if "8321" in _explicit else self.LOCAL_BASE_URL
            _lb = _lb.rstrip("/")
            for _suf in ("/v1beta", "/v1"):
                if _lb.endswith(_suf):
                    _lb = _lb[: -len(_suf)]
            self.base_url = _lb
            self.model = resolved_model
            self.timeout = max(timeout, 240)
            return

        self.api_key = (
            api_key
            or os.environ.get("AI_GATE_API_KEY")
            or os.environ.get("AI_API_KEY")
            or os.environ.get("ARK_API_KEY")
            or os.environ.get("SILICONFLOW_API_KEY")
            or ""
        )
        _env_base = (
            base_url
            or os.environ.get("AI_GATE_BASE_URL")
            or os.environ.get("AI_BASE_URL")
            or ""
        ).strip()
        self.base_url = (
            _env_base
            or os.environ.get("ARK_BASE_URL")
            or ""
        ).rstrip("/")
        self.model = (
            model
            or os.environ.get("AI_QC_MODEL")
            or os.environ.get("AI_MODEL")
            or ""
        )
        self.timeout = timeout

    def _build_review_payload(
        self, q: Dict[str, Any], subject: str = "初中数学"
    ) -> Tuple[str, Dict[str, Dict[str, Any]], Dict[str, Any], str]:
        """构建 K12 全科 AI 质检 prompt，附带 extracted_json ({{IMG_xxx}} 占位) 与 raw_context。"""
        extracted, ph_map, base_to_ph = prepare_extracted_with_placeholders(q)
        raw_context = extract_raw_context(q, base_to_ph)
        extracted_str = json.dumps(extracted, ensure_ascii=False, indent=2)

        img_notes = []
        for ph, info in ph_map.items():
            kind = "行内公式贴片(qb-inline-formula)" if info.get("is_inline_formula") else "插图/配图"
            img_notes.append(f"- {ph}: {kind} ({info.get('basename') or 'image'})")
        img_legend = "\n".join(img_notes) if img_notes else "(本题无图片占位符)"

        # 2026-12-01：公式图回译接入（数学段 100% 质检盲区根治）
        #   数学公式在题库里是 <img src="media/imageN.png">，评审时看不到内容。
        #   这里用 core.wmf_math_text 把源 WMF 矢量公式还原成文本，直接写进 prompt，
        #   使评审能真正读到 x^{2}−2x−1=0 这类公式，而不是只看到占位符。
        #   失败时静默跳过（绝不影响质检链路）。
        formula_sec = ""
        try:
            from core.formula_text_cache import get_formula_text
            fmap = get_formula_text(q) or {}
            if fmap:
                lines = [f"- {name}: `{txt}`" for name, txt in fmap.items()]
                formula_sec = (
                    "\n【公式回译（由源 WMF 矢量公式确定性还原，可作判据）】:\n"
                    + "\n".join(lines)
                    + "\n"
                )
        except Exception:
            formula_sec = ""
        neg_rules = _load_active_negative_rules(subject=subject, limit=8)
        evolved_sec = ""
        if neg_rules:
            evolved_sec = "\n## 5. 动态自演化高危红线（来自历史线上质检自动沉淀）\n" + "\n".join(
                f"- {rule}" for rule in neg_rules
            ) + "\n"

        prompt = f"""# 角色定位
你是一个高精度的 K12 全科试卷数据质检专家（当前学科：{subject}；覆盖语文、数学、物理、化学、英语）。你的任务是审核 Python 脚本从 Word 试卷中初步提取的结构化试题数据，修复可安全自动修复的解析/排版错误，并对无法自动修复的疑难杂症打上人工复核/淘汰标记。

# 输入数据说明
你将收到两部分输入：
1. `extracted_json`: 脚本初步提取的题目 JSON 数据（图片已替换为 `{{{{IMG_xxx}}}}` 占位符，公式已转为 LaTeX 或规范 Unicode）。
2. `raw_context`: 该题目在原 Word 文档中的上下文片段（含前后相邻文本及原卷页面截图状态说明，如有）。

【图片占位符图例】：
{img_legend}
{formula_sec}

【extracted_json】:
```json
{extracted_str}
```

【raw_context】:
```text
{raw_context}
```

# 质检与修复规则（严格执行）

## 1. 完整性与边界校验（最高优先级）
- **防串题/断题/题答混排**：核对题号连续性与上下文。检查是否把上一题的解析、知识点笔记、或本题的「解：/证明：/【解析】/【解答】」正文误并入 `stem`，或把本题的选项（A/B/C/D）截断到了下一题。若 `stem` 中混入了解答/证明正文，必须将其剥离并归位至 `analysis`（属于解答过程的答图 `{{{{IMG_xxx}}}}` 也必须一并移入 `analysis`）。同时必须删除 `stem` 中残留的题源年份地区标签（如 `[2013·锦州]`、`(2021·重庆月考)`）与分值标注（如 `(3分)`），绝不要重新补回 `stem`。
- **复合题结构（重点：语文/英语）**：遇到现代文阅读、古诗文阅读、完形填空、阅读理解、语法填空时，必须将共用文章/材料放入 `material` 字段，将下面的小题放入 `sub_questions` 数组中，严禁将阅读材料作为独立的一道试题。

## 2. 学科专项校验
- **数学/物理**：
  - 检查 LaTeX 公式是否完整（如分式、根号、积分、矢量箭头、上下标是否丢失或变成乱码，如 `R===15Ω`、`由I=可得`）。
  - 检查题干是否存在源卷错印/不可读缺陷：如「从下列 N 个代数式/条件中任选…」列表出现重复项（如 `a²-1，a²-1，a²-2a+1`），或题干末尾残留未切分的大题标题（如 `\n四、`、`\n五、`），或开放性解答/作图/证明题被错标为 `fill_blank` 填空题（`question_type` 错配）。存在源卷错印重复或题干读不通时必须置 `is_pass: false`（`root_cause: SOURCE_FACT_ERROR` / `Q_TYPE_MISCLASSIFIED`）。
  - 检查图片占位符 `{{{{IMG_xxx}}}}` 是否与题干描述一致（如题干提到“如图1所示”，必须有对应的图片占位符；若某图片占位符实为页眉横线、卷头横幅（如「课时同步检测」「班级：姓名：」）、装订线、防盗水印或误混入题干/选项的【解析】/故选截图，或题干只剩纯章节标题如「3 实际问题与一元二次方程」、核心方程/表达式丢失如「方程的根是（）」，必须置 `is_pass: false` 并标记 `IMAGE_MISMATCH` / `FORMULA_CORRUPTED` / `TRUNCATED_TEXT`）。
  - 注意兼容性约定：标注为「行内公式贴片(qb-inline-formula)」的 `{{{{IMG_xxx}}}}` 属于本项目合法行内公式图，不可仅因“看不到图内算式符号”就直接判定残缺；仅有文本断句残迹（如「已知，」「且，」）或关键几何/电路整图缺失时才判缺陷。
- **化学**：
  - 重点核查化学式下标（如因脚本失误导致的公式粘连、或需规范的下标如 `H2O` 修正为 `$\\text{{H}}_2\\text{{O}}$`，原有规范 Unicode 下标 `H₂O` 与 `$\\frac{{a}}{{b}}$` 等合法 LaTeX 均可保留）、离子电荷上标、可逆符号、反应条件（加热、催化剂等）及沉淀/气体符号（$\\downarrow$、$\\uparrow$）是否因换行而错位、粘连或丢失。
- **英语/语文**：
  - 检查完形填空、选词填空的题号占位符（如 `___1___`）在原文中是否保留完整；检查选项文本是否存在多余的硬回车换行，将其合并为流畅段落。
  - 注意兼容性约定：文本中的 `<u>…</u>`（原文画线句）、`<span class="qb-em-dot"...>…</span>`（加点词着重号）、`<table ...>…</table>`（HTML 数据表）均属于本项目合法富文本标注，不得误判为 HTML 残留。

## 3. 配图与表格校验
- **严禁篡改 ID**：绝对禁止修改或凭空捏造 `{{{{IMG_xxx}}}}` 的编号，仅可调整其归属字段（如将原本误归入 `stem` 的解析配图移动到 `analysis` 中）或剔除明确的页眉/防盗水印占位符。
- **表格与组合图形**：对比 `raw_context`，如果原卷中包含数据表格、流程图、或 Word 自选图形拼凑的几何/电路图，而 `extracted_json` 中缺失或排版完全错乱且无法无损文本化修复，请在 `review_flags` 中标记 `MISSING_TABLE_OR_DIAGRAM` 并置 `is_pass: false`。

## 4. 答案与解析处理原则
- **忠于原卷且严禁空答案/占位答案**：绝对禁止篡改原卷给出的标准答案（即使你认为原卷答案有误，也只能维持原样，并在 `review_flags` 中标记 `SUSPECT_ANSWER` 且置 `is_pass: false`）。当 `extracted_json.answer` 为空或明显是脚本未提取到答案的占位语（如 `""`、`见解析`、`见详细解答过程` 或 `（源卷未提供可提取的答案…）`）时，**必须从解析正文或 `raw_context` 中精准提取标准答案补回**（多小问解答题用 `(1)...；(2)...` 分列，纯证明题且解析完整可填 `证明见解析`），**严禁保留占位语直接放行**；若原卷解析中也确实没有任何可提取的答案或结论，必须置 `is_pass: false` 并在 `review_flags` 中标记 `ANSWER_MISALIGNED` 或 `TRUNCATED_TEXT`。
- **解析容错**：解析为非硬性要求。若原卷无解析，保持 `analysis` 为空字符串 `""` 即可，**不要自行编造长篇解析**；若原卷有解析但被脚本截断或错位，请根据 `raw_context` 补全归位。若确实无法仅靠 `raw_context` 无副作用修复，请如实设置 `is_pass: false`。
{evolved_sec}
# 输出格式要求
必须严格输出合法的 JSON，不包含任何 Markdown 代码块以外的解释性文字，结构如下：

{{
  "is_pass": true,
  "readability_score": 95.0,
  "logic_score": 95.0,
  "overall_score": 95.0,
  "teacher_comment": "一句话精炼总评（如有问题须指出具体表现与根因）",
  "root_cause": "若存在问题填写根因编码（如 FORMULA_CORRUPTED / BOUNDARY_MIXING / ANSWER_MISALIGNED / MISSING_DOT_OR_UNDERLINE / MISSING_DIAGRAM / SUSPECT_ANSWER / OK）",
  "review_flags": [],
  "fixed_data": {{
    "question_number": {json.dumps(extracted["question_number"], ensure_ascii=False)},
    "subject": {json.dumps(extracted["subject"], ensure_ascii=False)},
    "question_type": {json.dumps(extracted["question_type"], ensure_ascii=False)},
    "material": "共用阅读材料（非复合题则为 null）",
    "stem": "修复后的题干（严格保留合法的 {{{{IMG_xxx}}}}、LaTeX 与合法 HTML 标注）",
    "options": ["A. ...", "B. ..."],
    "images": ["{{{{IMG_001}}}}"],
    "answer": "标准答案（严禁篡改）",
    "analysis": "解析内容（无则为空字符串，不自行编造）",
    "sub_questions": []
  }}
}}
注意：若发现不可自动无副作用修复的高风险问题（如 `SUSPECT_ANSWER`、`MISSING_TABLE_OR_DIAGRAM`、`ANSWER_MISALIGNED`、`MATERIAL_STRUCTURE_ERROR`、`FORMULA_CORRUPTED` 且 `raw_context` 也缺失、`TRUNCATED_TEXT` 且 `raw_context` 无法补全），必须将 `"is_pass"` 设为 `false`，`overall_score < 70`！仅当无需人工干预即可直接安全入库时，才设 `"is_pass": true`。
"""
        return prompt, ph_map, extracted, raw_context

    def build_teacher_review_prompt(self, q: Dict[str, Any], subject: str = "初中数学") -> str:
        """构建 K12 全科 AI 质检专家审核 Prompt"""
        prompt, _, _, _ = self._build_review_payload(q, subject=subject)
        return prompt

    def _call_local_runtime(self, prompt: str) -> str:
        """直连本机运行时模型（Gemini generateContent 协议，免密钥）。

        返回体形如 candidates[0].content.parts = [{text, thought:true}, {text}]，
        思维链片段必须丢弃，否则 JSON 解析会被思考文本污染。
        """
        import urllib.request

        url = f"{self.base_url}/v1/models/{self.model}:generateContent"
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.0,
                # 该模型默认思维链极长（实测单题思考 1.3 万 token），预算不足会只返回
                # 思维链、正文为空。thinkingBudget=0 可压到 ~5k，同时留足正文额度。
                "maxOutputTokens": 16000,
                "thinkingConfig": {"thinkingBudget": 0, "includeThoughts": False},
            },
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key and self.api_key not in ("local-runtime", "workbuddy-local"):
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        last_err = None
        for attempt in range(3):
            try:
                req = urllib.request.Request(url=url, data=body, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                cands = data.get("candidates") or []
                if not cands:
                    raise RuntimeError(f"运行时无候选返回: {str(data)[:200]}")
                texts = []
                for part in (cands[0].get("content") or {}).get("parts") or []:
                    if part.get("thought"):
                        continue
                    if part.get("text"):
                        texts.append(part["text"])
                out = "".join(texts).strip()
                if not out:
                    raise RuntimeError("运行时返回空正文（仅思维链）")
                return out
            except Exception as e:
                last_err = e
                if attempt == 2:
                    break
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(
            f"本机运行时模型调用失败 (3次, {url}, model={self.model}): {last_err}"
        )

    def call_ai_audit(self, prompt: str) -> str:
        """调用本地/云端 LLM 执行质检，支持多源配置与错误重试"""
        import urllib.request
        import urllib.error

        if self.provider == "agent_session":
            raise RuntimeError(
                "当前处于 agent_session 模式：禁止在脚本中调用外部/本地 LLM API，"
                "请使用 scheduled_qc_guard.py --mode agent-export / agent-apply 由当前会话 Agent 完成质检。"
            )

        if self.provider == "local_runtime":
            return self._call_local_runtime(prompt)

        if not self.api_key or not self.base_url or not self.model:
            raise RuntimeError("remote 模式缺少 AI_API_KEY / AI_BASE_URL / AI_QC_MODEL，无法调用大模型质检服务")

        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "max_tokens": 4096,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        req = urllib.request.Request(
            url=url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST"
        )

        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    return data["choices"][0]["message"]["content"]
            except Exception as e:
                if attempt == 2:
                    raise RuntimeError(f"AI 质检服务调用失败 (尝试3次, {url}): {e}")
                time.sleep(1.5 * (attempt + 1))

    def evaluate_question_from_verdict(
        self,
        q: Dict[str, Any],
        verdict_obj: Union[str, Dict[str, Any]],
        subject: str = "初中数学",
    ) -> TeacherAuditResult:
        """基于当前会话 Agent 产出的评审结论（字典或 JSON 字符串）完成契约校验与安全修复还原。"""
        qid = str(q.get("question_id") or q.get("id") or "UNKNOWN_QID")
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        static_defects = self._run_static_heuristics(q)
        _, ph_map, extracted, _ = self._build_review_payload(q, subject=subject)
        raw_resp = (
            json.dumps(verdict_obj, ensure_ascii=False)
            if isinstance(verdict_obj, dict)
            else str(verdict_obj or "")
        )
        return self._parse_teacher_response(
            raw_resp, qid, static_defects, now_str,
            orig_q=q, ph_map=ph_map, extracted=extracted
        )

    def evaluate_question(
        self,
        q: Dict[str, Any],
        subject: str = "初中数学",
        dry_run: bool = False
    ) -> TeacherAuditResult:
        """对单道试题执行专业质检审查"""
        qid = str(q.get("question_id") or q.get("id") or "UNKNOWN_QID")
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # 1. 前置确定性静态审查（纳秒级拦截明显格式硬伤，与 LLM 形成双轨防护）
        static_defects = self._run_static_heuristics(q)

        # 2. 若指定 dry_run，走仿真评估
        if dry_run or not self.api_key:
            return self._simulate_teacher_evaluation(q, static_defects, now_str)

        prompt, ph_map, extracted, raw_context = self._build_review_payload(q, subject=subject)
        try:
            raw_resp = self.call_ai_audit(prompt)
            return self._parse_teacher_response(
                raw_resp, qid, static_defects, now_str,
                orig_q=q, ph_map=ph_map, extracted=extracted
            )
        except Exception as e:
            # 当远程网络异常时，诚实降级并附带告警
            verdict = "FAIL" if any(d.severity == SEVERITY_BLOCKER for d in static_defects) else "WARN"
            return TeacherAuditResult(
                question_id=qid,
                verdict=verdict,
                readability_score=75.0 if not static_defects else 50.0,
                logic_score=75.0 if not static_defects else 50.0,
                overall_score=75.0 if not static_defects else 50.0,
                defects=static_defects,
                teacher_comment=f"AI 网络审计不可用降级为静态评审: {str(e)[:80]}",
                audited_at=now_str,
                is_pass=(verdict != "FAIL"),
            )

    def _run_static_heuristics(self, q: Dict[str, Any]) -> List[TeacherDefect]:
        """确定性规则启发式核验"""
        defects: List[TeacherDefect] = []
        c = q.get("content") or {}
        s = q.get("solution") or {}
        stem = str(c.get("stem") or "")
        opts = c.get("options") or []
        ans = str(s.get("answer") or "")
        expl = str(s.get("explanation") or "")
        q_type = str(q.get("q_type") or "single_choice")

        # 检查是否包含学科网微型防盗水印残留
        # 2026-11-12 修：旧判据「stem 里出现 media/image2.png 且无 class 即判防盗图」是纯文件名猜测，
        # 把语文 CH003 Q4 的「中国旅游·马踏飞燕」标志（516×543 正图）误判成 BLOCKER 水印。
        # 改为按真实像素尺寸判定：防盗水印图标必然极小（宽或高 <= 80px），正图则不是。
        has_zxxk_icon = False
        if re.search(r"学科网\(www\.zxxk\.com\)", stem):
            has_zxxk_icon = True
        elif re.search(r"media(?:_sol)?/image2\.png", stem):
            # 2026-11-14 修：旧写法「image2.png + class="inline-img" → 判防盗水印」逻辑是反的，
            # 已归类为行内公式的图恰恰是**正常公式承载**（M186#Q1 的 image2.png 实测是 44×48
            # 的字母 a）。防盗图标一律以像素为准（双维 <=40px），不再按文件名/类名一刀切。
            if 'class="qfig"' not in stem and _is_tiny_watermark_image(q, "image2.png"):
                has_zxxk_icon = True

        if has_zxxk_icon:
            defects.append(TeacherDefect(
                dimension="READABILITY",
                severity=SEVERITY_BLOCKER,
                target_field="content.stem",
                evidence="题干中检测到第三方防盗水印小图标残留 (image2.png 或 zxxk 标记)，严重撕裂题干",
                root_cause="WATERMARK_ICON_INTRUSION",
                suggested_fix="在 build_papers 阶段过滤 width/height<=3pt 的防盗 shape"
            ))

        # 检查是否连续出现重复图片
        if re.search(r"(<img[^>]+src=[\"'][^\"']+[\"'][^>]*>)\s*\1", stem):
            defects.append(TeacherDefect(
                dimension="READABILITY",
                severity=SEVERITY_BLOCKER,
                target_field="content.stem",
                evidence="题干中连续出现两次完全相同的图片标签（幽灵双图）",
                root_cause="COMPLEX_FIELD_DUPLICATE_EXTRACTION",
                suggested_fix="对 Word 复杂域 (fldChar) 指令区与结果区图片进行消费去重"
            ))

        # 检查零分值标注残留
        if re.search(r"[(（]\s*\d+(?:\.\d+)?\s*分\s*[)）]|\[\s*\d+(?:\.\d+)?\s*分\s*\]", stem + " " + expl):
            defects.append(TeacherDefect(
                dimension="READABILITY",
                severity=SEVERITY_BLOCKER,
                target_field="content.stem",
                evidence="检测到未剥离的题目分值标注残留（如 (10分)）",
                root_cause="SCORE_ANNOTATION_RESIDUAL",
                suggested_fix="调用 strip_score_annotations 剥离所有分值标注"
            ))

        # 检查单选题答案与选项
        if q_type == "single_choice":
            if len(opts) != 4:
                defects.append(TeacherDefect(
                    dimension="LOGIC_RIGOR",
                    severity=SEVERITY_BLOCKER,
                    target_field="content.options",
                    evidence=f"单选题选项数必须恰为 4 项，当前为 {len(opts)} 项",
                    root_cause="INVALID_OPTIONS_COUNT",
                    suggested_fix="确保单选题提供 A/B/C/D 四个规范互斥选项"
                ))
            if not re.fullmatch(r"[A-D]", ans.strip()):
                defects.append(TeacherDefect(
                    dimension="LOGIC_RIGOR",
                    severity=SEVERITY_BLOCKER,
                    target_field="solution.answer",
                    evidence=f"单选题答案必须是单字母 A-D，当前为: '{ans}'",
                    root_cause="INVALID_ANSWER_FORMAT",
                    suggested_fix="提炼规范答案单字母，杜绝长文串行污染"
                ))

        # 检查题干是否混入解答/解析正文（题答混排）
        stem_plain = re.sub(r"<[^>]+>", "", stem).strip()
        m_sol_in_stem = re.search(
            r"(?:^|\n)\s*(?:解|证明)\s*[：:]\s*([^\n]{6,})"
            r"|(?:^|\n)\s*【\s*(?:解析|解答|详解|分析|答案)\s*】",
            stem_plain,
        )
        if m_sol_in_stem:
            tail_chk = stem_plain[m_sol_in_stem.start():]
            if "【" in m_sol_in_stem.group(0) or re.search(r"[∵∴＝]|连接|过点|证法|解得|可得|相切|全等|△|∠|⊙", tail_chk):
                defects.append(TeacherDefect(
                    dimension="READABILITY",
                    severity=SEVERITY_BLOCKER,
                    target_field="content.stem",
                    evidence=f"题干中混入解答/解析正文: {m_sol_in_stem.group(0).strip()[:40]!r}",
                    root_cause="BOUNDARY_MIXING",
                    suggested_fix="将混入题干的解答过程及答图剥离归位至 solution.explanation，并从中提取答案"
                ))

        # 检查题干是否残留题源年份地区标签（如 [2013·锦州]）
        try:
            from core.score_cleaner import has_source_tag as _has_src_tag
        except ImportError:
            try:
                from score_cleaner import has_source_tag as _has_src_tag
            except ImportError:
                _has_src_tag = None
        if _has_src_tag:
            _bad_tag = _has_src_tag(stem)
            if _bad_tag:
                defects.append(TeacherDefect(
                    dimension="READABILITY",
                    severity=SEVERITY_BLOCKER,
                    target_field="content.stem",
                    evidence=f"题干残留未剥离的题源标签: {_bad_tag!r}",
                    root_cause="SOURCE_TAG_RESIDUAL",
                    suggested_fix="调用 strip_source_tags 剥离题源年份/地区标签"
                ))

        # 检查非复合题答案是否为空或占位语（禁止带占位答案直接放行）
        is_compound = (q.get("category") == "compound") or (
            isinstance(c.get("sub_questions"), list) and len(c["sub_questions"]) > 0
        )
        if not is_compound:
            ans_s = ans.strip()
            is_ph_ans = (
                not ans_s
                or ans_s in ("见解析", "见详细解析", "略", "解析略。", "见详细答案",
                             "见详细答案与例文", "见详细参考答案", "见详细参考答案与范文",
                             "见详细解答过程", "见答案", "待补充", "TODO", "无")
                or ans_s.startswith(("（源卷未提供", "(源卷未提供", "（源卷答案见解析", "(源卷答案见解析"))
            )
            if is_ph_ans:
                defects.append(TeacherDefect(
                    dimension="LOGIC_RIGOR",
                    severity=SEVERITY_BLOCKER,
                    target_field="solution.answer",
                    evidence=f"答案为空或占位语: {ans_s[:30]!r}",
                    root_cause="ANSWER_MISSING_BLOCKER",
                    suggested_fix="从解析中提取有效结论写入 solution.answer；若解析无结论则淘汰或待人工补录"
                ))

        # 检查题干待选枚举重复（如「任选两个：a²-1，a²-1，a²-2a+1」）与开放解答误标 fill_blank
        if not is_compound:
            _dup_m = re.search(
                r"(?:下列|下面|给出|从以下)[^\n。！？]{0,40}?(?:任选|选取|选择|选出)[^\n。！？:：．.]{0,30}[：:．.\s]\s*([^\n。！？]{4,120})",
                stem_plain,
            )
            if _dup_m:
                _seg = re.split(r"，\s*(?:然后|再|并|试|求|请|使|令)|[。；;]", _dup_m.group(1))[0]
                _parts = [re.sub(r"\s+", "", _x).replace("﹣", "-").replace("−", "-").strip() for _x in re.split(r"[，,、]", _seg)]
                _parts = [_p for _p in _parts if _p]
                if 2 <= len(_parts) <= 8:
                    _seen = set()
                    for _p in _parts:
                        if len(_p) < 2 or re.fullmatch(r"\d+", _p):
                            continue
                        if _p in _seen:
                            defects.append(TeacherDefect(
                                dimension="READABILITY",
                                severity=SEVERITY_BLOCKER,
                                target_field="content.stem",
                                evidence=f"题干待选列表存在重复项 {_p!r}（{_parts}），源卷疑似错印导致读不通",
                                root_cause="DUPLICATE_CANDIDATE_IN_STEM",
                                suggested_fix="核对原卷或淘汰该错印题目，严禁将重复待选列表题入库"
                            ))
                            break
                        _seen.add(_p)

            if q_type in ("fill_blank", "word_filling") and not re.search(r"_{2,}|（\s*）|\(\s*\)|\[blank", stem_plain, re.I):
                if re.search(
                    r"(?:任选.{0,8}(?:两|三|一)个.{0,24}(?:构造|化简|代入|求值)|自选一个.{0,12}(?:数|值).{0,10}(?:代入)?求值|画出.{1,20}(?:关于|绕|对称|旋转|图形|图象)|求证\s*[：:]|请用.{1,15}(?:知识|方法|原理)(?:求出|证明|说明))",
                    stem_plain,
                ):
                    defects.append(TeacherDefect(
                        dimension="LOGIC_RIGOR",
                        severity=SEVERITY_BLOCKER,
                        target_field="q_type",
                        evidence=f"开放性解答/自选求值/作图/证明题无填空槽却被标为 {q_type}",
                        root_cause="Q_TYPE_MISCLASSIFIED",
                        suggested_fix="识别无关键词大题头（如「三、（本大题…）」）并正确归类为 short_answer，严禁按 fill_blank 入库"
                    ))

        # 检查是否残留未转义 Word EQ 域源码
        try:
            from core.score_cleaner import has_eq_field_residual as _has_eq_res
        except ImportError:
            try:
                from score_cleaner import has_eq_field_residual as _has_eq_res
            except ImportError:
                _has_eq_res = None
        if _has_eq_res:
            for _lbl, _val in (
                ("content.stem", stem),
                ("content.options", " ".join(str(x) for x in opts)),
                ("solution.answer", ans),
                ("solution.explanation", expl),
            ):
                _eq_h = _has_eq_res(_val)
                if _eq_h:
                    defects.append(TeacherDefect(
                        dimension="READABILITY",
                        severity=SEVERITY_BLOCKER,
                        target_field=_lbl,
                        evidence=f"检测到未转义 Word EQ 域指令残余: {_eq_h!r}",
                        root_cause="EQ_FIELD_RESIDUAL",
                        suggested_fix="调用 score_cleaner.eq_to_latex 将 Word EQ 域源码转为标准 LaTeX"
                    ))
                    break

        # 检查纯章节标题伪题与核心方程缺式断句（M182 / M378 事故）
        _stem_plain_only = re.sub(r"<[^>]+>", "", stem).strip()
        if (
            not opts
            and len(_stem_plain_only) <= 26
            and not re.search(r"[？?。！!（）()_=＝]", _stem_plain_only)
            and re.match(r"^(?:\d{1,2}(?:\.\d{1,2})*\s+[\u4e00-\u9fa5A-Za-z\-（）()]{2,20}|第[一二三四五六七八九十\d]+[章节单元]\s*\S{0,20})$", _stem_plain_only)
        ):
            defects.append(TeacherDefect(
                dimension="BOUNDARY",
                severity=SEVERITY_BLOCKER,
                target_field="content.stem",
                evidence=f"题干退化为纯章节标题伪题（{_stem_plain_only!r}）",
                root_cause="TRUNCATED_TEXT",
                suggested_fix="跳过章节标题并淘汰该伪题记录"
            ))

        _stem_with_ph = re.sub(r"<img\b[^>]*>", "□", stem)
        _stem_with_ph = re.sub(r"<[^>]+>", "", _stem_with_ph).strip()
        _broken_eq_pat = re.compile(
            r"(?:^|[，,。；：\s\d．.])(?:关于\s*[a-zA-Z]?\s*的)?(?:一元二次|一元一次|二元一次|分式|整式|高次)?方程\s*(?:的根是|的解是|有两个|没有实数|有实数|可化为|变形为)"
            r"|(?:如果设|若设)\s*[，,。；]"
            r"|点\s*与点\s*关于\s*对称"
            r"|(?:^|[。；;\n])\s*(?:已知|满足)\s*[，,。；]\s*(?:则|求|那么)"
        )
        if _broken_eq_pat.search(_stem_with_ph):
            defects.append(TeacherDefect(
                dimension="READABILITY",
                severity=SEVERITY_BLOCKER,
                target_field="content.stem",
                evidence=f"题干核心公式/方程表达式缺失（{_stem_with_ph[:60]!r}）",
                root_cause="FORMULA_CORRUPTED",
                suggested_fix="从原卷恢复行内公式图片或禁止剥离句中公式至 svg_diagram"
            ))

        # 检查本地引用的图片是否存在纯白空白图、畸形超巨图、陈旧 PNG 或【解析】截图/横幅污染
        pdir = _resolve_paper_dir(q)
        if pdir:
            try:
                from qc_gate import check_deformed_formula_image as _chk_def
            except ImportError:
                try:
                    from core.qc_gate import check_deformed_formula_image as _chk_def
                except ImportError:
                    _chk_def = None
            try:
                from core.strip_watermark_images import (
                    check_section_banner_image as _chk_bnr,
                    check_solution_screenshot_image as _chk_sol_sc,
                )
            except ImportError:
                _chk_bnr = _chk_sol_sc = None
            if _chk_def or _chk_bnr or _chk_sol_sc:
                _content_html = "\n".join([stem] + [str(o) for o in opts])
                _content_srcs = set(_IMG_SRC_RE.findall(_content_html))
                _all_html = "\n".join([stem, expl, ans] + [str(o) for o in opts])
                for _src in _IMG_SRC_RE.findall(_all_html):
                    if _src.startswith("http"):
                        continue
                    _sn = _src.replace("\\", "/").lstrip("/")
                    _cand = os.path.join(pdir, _sn)
                    if os.path.isfile(_cand):
                        if _cand.lower().endswith(".png"):
                            _snoext = os.path.splitext(_cand)[0]
                            for _ve in (".wmf", ".emf"):
                                _vp = _snoext + _ve
                                if os.path.isfile(_vp) and os.path.getmtime(_vp) > os.path.getmtime(_cand) + 2.0:
                                    defects.append(TeacherDefect(
                                        dimension="READABILITY",
                                        severity=SEVERITY_BLOCKER,
                                        target_field="content.stem",
                                        evidence=f"图片 {os.path.basename(_cand)} 存在更新的 {_ve} 源文件，当前 PNG 为跨卷陈旧残留",
                                        root_cause="IMAGE_MISMATCH",
                                        suggested_fix="清理旧媒体目录并用 convert_wmf_to_png 重新渲染"
                                    ))
                                    break
                        if _chk_sol_sc and _src in _content_srcs:
                            _sbad, _sdet = _chk_sol_sc(_cand)
                            if _sbad:
                                defects.append(TeacherDefect(
                                    dimension="BOUNDARY",
                                    severity=SEVERITY_BLOCKER,
                                    target_field="content.options" if any(_src in str(o) for o in opts) else "content.stem",
                                    evidence=f"题面/选项混入【解析】截图 ({os.path.basename(_cand)}): {_sdet[:60]}",
                                    root_cause="IMAGE_MISMATCH",
                                    suggested_fix="检查源卷解包媒体目录残留并重新切题渲染"
                                ))
                                break
                        if _chk_bnr:
                            _bbad, _bdet = _chk_bnr(_cand)
                            if _bbad:
                                defects.append(TeacherDefect(
                                    dimension="READABILITY",
                                    severity=SEVERITY_BLOCKER,
                                    target_field="content.stem",
                                    evidence=f"题面混入卷头/分栏横幅图 ({os.path.basename(_cand)}): {_bdet[:60]}",
                                    root_cause="IMAGE_MISMATCH",
                                    suggested_fix="通过 strip_watermark_images 清除卷头横幅"
                                ))
                                break
                        if _chk_def:
                            _bad, _detail = _chk_def(_cand)
                            if _bad:
                                defects.append(TeacherDefect(
                                    dimension="READABILITY",
                                    severity=SEVERITY_BLOCKER,
                                    target_field="content.stem",
                                    evidence=f"本地图片异常 ({os.path.basename(_cand)}): {_detail}",
                                    root_cause="BLANK_OR_DEFORMED_IMAGE",
                                    suggested_fix="用 convert_wmf_to_png 重新高质量栅格化非 MathType 矢量图"
                                ))
                                break

        return defects

    @staticmethod
    def _validate_and_restore_fixed_data(
        orig_q: Dict[str, Any],
        fixed_data: Dict[str, Any],
        ph_map: Dict[str, Dict[str, Any]],
        extracted: Dict[str, Any],
    ) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        """安全校验并还原 fixed_data：
        1. 严禁出现 ph_map 之外的捏造/篡改 {{IMG_xxx}} 占位符；
        2. 严禁篡改原卷标准答案（answer 若实质变动则拒绝覆写/判不安全）；
        3. 将 {{IMG_xxx}} 无损还原回原始 <img> 标签并通过 qc_gate.check_record 复检。
        """
        if not isinstance(fixed_data, dict):
            return False, None, "fixed_data 非对象"

        # Collect all strings inside fixed_data to check image ID integrity
        def _collect_phs(val: Any, out: Set[str]) -> None:
            if isinstance(val, str):
                out.update(_PH_IMG_RE.findall(val))
            elif isinstance(val, list):
                for x in val:
                    _collect_phs(x, out)
            elif isinstance(val, dict):
                for v in val.values():
                    _collect_phs(v, out)

        used_phs: Set[str] = set()
        _collect_phs(fixed_data, used_phs)
        unknown_phs = used_phs - set(ph_map.keys())
        if unknown_phs:
            return False, None, f"检测到篡改或捏造的图片占位符: {sorted(unknown_phs)}"

        def _restore_imgs(txt: Any) -> str:
            if txt is None:
                return ""
            s = str(txt)
            return _PH_IMG_RE.sub(lambda m: ph_map[m.group(0)]["tag"], s)

        def _norm_ans(s: Any) -> str:
            """把答案归一化为「同一数学写法的唯一文本」，用于判定是否仅格式变化。

            2026-11-19 修正（化学段 20 题误淘汰 10 题的根因）：
              原实现只剥离 \\text{} / 空白 / ${}_^，不识别 \\frac{}{}、\\% 、\\times 等
              LaTeX 等价写法。当解析器把分式压平成 `80g×10%80g+20g×100%=8%`、
              AI 依据原卷补回 `$\\frac{80g\\times10\\%}{80g+20g}\\times100\\%=8\\%$` 时，
              两侧归一化结果不等 → 被判成「试图篡改标准答案」→ 强制 FAIL → 整题淘汰。
              实际内容完全一致，属误杀。现补全 LaTeX 等价归一。
            """
            st = str(s or "")
            # 反斜杠转义：先还原 \% \& \# 等，避免后面被当命令吃掉
            st = re.sub(r"\\([%&#$_{}])", r"\1", st)
            # \frac{A}{B} / \dfrac / \tfrac → (A)/(B)（允许嵌套，最多 6 层）
            _frac = re.compile(r"\\(?:d|t)?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
            for _ in range(6):
                st2 = _frac.sub(r"(\1)/(\2)", st)
                if st2 == st:
                    break
                st = st2
            # 常见符号命令 → 等价 Unicode
            for _cmd, _rep in (
                (r"\\times", "×"), (r"\\cdot", "·"), (r"\\div", "÷"),
                (r"\\pm", "±"), (r"\\approx", "≈"), (r"\\geq?", "≥"),
                (r"\\leq?", "≤"), (r"\\neq?", "≠"), (r"\\to", "→"),
                (r"\\rightarrow", "→"), (r"\\uparrow", "↑"), (r"\\downarrow", "↓"),
                (r"\\left", ""), (r"\\right", ""), (r"\\,", ""), (r"\\;", ""),
                (r"\\!", ""), (r"\\quad", ""), (r"\\qquad", ""),
            ):
                st = re.sub(_cmd, _rep, st)
            # 剩余 \text{}/\mathrm{}/\operatorname{} 之类：只保留花括号里的内容
            _wrap = re.compile(
                r"\\(?:text|mathrm|mathbf|mathit|operatorname|ce|pu)\s*\{([^{}]*)\}")
            for _ in range(4):
                st2 = _wrap.sub(r"\1", st)
                if st2 == st:
                    break
                st = st2
            # 其它残留命令名直接去掉（如 \xrightarrow{MnO_2} → MnO_2 由下面处理）
            st = re.sub(r"\\[A-Za-z]+", "", st)
            st = re.sub(r"[\s${}_^]", "", st)
            return st.strip().rstrip("。．.")

        # 仅「标点/空白」差异：全角半角、逗号分号句号冒号、空格与破折号。
        # 两侧去掉这些后完全相同 → 语义未变，可安全落盘（不含 ()/ 等数学结构符）。
        _PUNCT_ONLY_RE = re.compile(r"[\s，,。．.；;：:、'\"“”‘’\-—–~～]")

        # 仅「结构/排版」差异的字符：分数线、括号、斜杠、各类标点与空白。
        # 两侧去掉这些字符后完全相同 → 内容未变，只是分数结构被还原。
        _STRUCT_ONLY_RE = re.compile(r"[()（）\[\]【】/|，,。．.；;：:、\s\-—–~～]")

        def _ans_punct_only(a: Any, b: Any) -> bool:
            na, nb = _norm_ans(a), _norm_ans(b)
            pa, pb = _PUNCT_ONLY_RE.sub("", na), _PUNCT_ONLY_RE.sub("", nb)
            return bool(pa) and pa == pb

        def _ans_struct_only(a: Any, b: Any) -> bool:
            na, nb = _norm_ans(a), _norm_ans(b)
            sa = _STRUCT_ONLY_RE.sub("", na)
            sb = _STRUCT_ONLY_RE.sub("", nb)
            return bool(sa) and sa == sb

        def _flatten_latex_back(s: Any) -> str:
            """把 LaTeX 答案「反扁平化」成解析器压平后的同构文本（严格可证等价用）。

            \\frac{A}{B} → AB（与解析器丢分数线后的拼接同构）；
            \\xrightarrow{条件} 整体丢弃（原文常无反应条件）；\\% → %；\\times → ×；
            下标 H_{2}/H₂ → H2；全角减号 − → -。比较前两侧都做同样归一。
            """
            t = str(s or "")
            # 反应条件保留其内容（\xrightarrow{MnO_2} → MnO_2），否则会把
            # 原文里真实存在的催化剂条件凭空删掉，导致等价判定失败
            t = re.sub(r"\\xrightarrow\s*\{([^{}]*)\}", r"\1", t)
            t = re.sub(r"\\overset\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"\1\2", t)
            t = re.sub(r"\\%", "%", t)
            t = re.sub(r"\\times", "×", t)
            t = re.sub(r"\\cdot", "·", t)
            t = re.sub(r"\\div", "÷", t)
            t = re.sub(r"\\uparrow", "↑", t)
            t = re.sub(r"\\downarrow", "↓", t)
            t = re.sub(r"\\rightarrow|\\to", "", t)
            t = re.sub(r"\\left|\\right", "", t)
            _frac = re.compile(r"\\(?:d|t)?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
            for _ in range(8):
                t2 = _frac.sub(r"\1\2", t)
                if t2 == t:
                    break
                t = t2
            t = re.sub(r"\\(?:text|mathrm|mathbf|operatorname)\s*\{([^{}]*)\}", r"\1", t)
            t = re.sub(r"\\[A-Za-z]+", "", t)
            t = t.replace("$", "").replace("{", "").replace("}", "")
            # 下标/上标：_{2} / _2 / ₂ 统一成普通数字，便于与被压平原文比对
            t = t.replace("_", "").replace("^", "")
            _SUB = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4",
                    "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9"}
            for k, v in _SUB.items():
                t = t.replace(k, v)
            # 统一符号与空白
            t = t.replace("−", "-").replace("—", "-").replace("–", "-")
            t = t.replace("：", ":").replace("；", ";").replace("，", ",")
            t = re.sub(r"\s+", "", t)
            return t

        def _ans_frac_restore_only(a: Any, b: Any) -> bool:
            """AI 只是把丢失的分数线补回（分子分母数字/运算符一字未改）。

            必须同时满足：b 用了 \\frac（补分数线）；或 b 用 LaTeX 重排但反扁平化后
            与原文逐字符一致（如化学方程式补下标与反应条件箭头，内容不变）。
            反扁平化把 \\frac{A}{B} 还原成 AB，因此「8g/200g」这类真改答案
            不会被判为等价。
            """
            fa = _flatten_latex_back(a)
            fb = _flatten_latex_back(b)
            if not fa or fa != fb:
                return False
            # 必须是 LaTeX 化（含 \frac 或 \$...\$）才算「补回排版」；
            # 纯文本改写（如 28% -> 15%）由上面的 punct 判定与下方拒绝分支处理
            sb = str(b)
            return ("\\frac" in sb) or ("$" in sb)

        def _only_answer_gate_hits(rep_new, rep_orig) -> bool:
            """新增阻断是否全部由「答案缺失」引起（源卷无答案的唯一豁免判据）。"""
            ANS_GATES = {"G1", "G1.1", "G7"}
            delta = {}
            for g in set(rep_new.gates) | set(rep_orig.gates):
                d = rep_new.gates.get(g, 0) - rep_orig.gates.get(g, 0)
                if d > 0:
                    delta[g] = d
            return bool(delta) and all(g in ANS_GATES for g in delta)

        def _new_gate_brief(rep_new, rep_orig) -> str:
            """列出「补丁新引入」的阻断闸门及其首条证据（纯观测信息，不改变判定）。

            2026-11-24 批次 20261124 化学段实证：4 道题的 AI 修复补丁被拒，报告里只写
            `fixed_data 未通过 qc_gate 复检 (failed=1)`，无法判断到底是 G1 答案、
            G2 解析还是 G8 题干退化 —— 根因定位被迫回放整条 49 题质检。补上闸门编号与
            证据后，WARN 台账自证，无需再翻 AI 原始响应。
            """
            delta = {}
            for g in set(rep_new.gates) | set(rep_orig.gates):
                d = rep_new.gates.get(g, 0) - rep_orig.gates.get(g, 0)
                if d > 0:
                    delta[g] = d
            if not delta:
                return ""
            parts = []
            for g in sorted(delta, key=lambda x: (-delta[x], x)):
                ev = ""
                for _f, _g, _d in (rep_new.fatal or []):
                    if _g == g:
                        ev = str(_d).split("→", 1)[-1].strip()[:70]
                        break
                parts.append("%s×%d%s" % (g, delta[g], ("(" + ev + ")") if ev else ""))
            return "；新增阻断 " + "；".join(parts)

        cand = copy.deepcopy(orig_q)
        c = cand.setdefault("content", {})
        sol = cand.setdefault("solution", {})
        changed = False
        missing_ans_only = False

        def _is_ans_placeholder(s: Any) -> bool:
            """判定答案是否为「源卷未给出可提取答案」的占位语。

            2026-11-24 修复（批次 20261124 语文8 事故）：旧白名单只有
            「见详细解析 / 见详细答案 / 见详细解答过程」，**漏了最常用的
            「见详细解答」**（无「过程」二字）与「参考解答见第N题解析」变体。
            后果：语文8 实测 6 题答案为 `见详细解答`，AI 依原卷解析精准补全后，
            被判「试图修改标准答案」→ BLOCKER → 整题淘汰。
            按 §6.1 铁律「源卷无答案 ≠ 题目有缺陷」，这类题应补全答案后保留。

            判据保持**严格白名单 + 明确模式**，绝不做宽泛的「长度短就当中占位」
            之类模糊判定（那会把真实短答案 A/B/C 误判成占位）。
            """
            st = str(s or "").strip()
            if not st:
                return True
            # 精确白名单
            if st in ("见解析", "见详细解析", "见答案", "见详细答案", "见详细解答过程",
                      "见详细解答", "见详解", "见解答", "详见解析", "详见答案",
                      "详见解答", "略", "解析略。", "略。", "无", "答案略", "答案略。"):
                return True
            # 前缀型占位
            if st.startswith("（源卷未提供") or st.startswith("(源卷未提供"):
                return True
            # 「参考解答见第N题解析」及其多行变体（源卷把答案集中放在他处）
            if re.fullmatch(r"(?:\d{1,2}\s*[．.、]\s*)?(?:参考|详细)?(?:解答|答案|解析)见第\s*\d{1,2}\s*题(?:的)?(?:解析|解答|答案)[。.]?",
                            st):
                return True
            # 多行全部由上述形态组成
            _lines = [x.strip() for x in st.splitlines() if x.strip()]
            if len(_lines) > 1 and all(
                re.fullmatch(r"(?:\d{1,2}\s*[．.、]\s*)?(?:参考|详细)?(?:解答|答案|解析)见第\s*\d{1,2}\s*题(?:的)?(?:解析|解答|答案)[。.]?",
                             x)
                for x in _lines
            ):
                return True
            return False

        # Safe answer check: NEVER overwrite real standard answer unless formatting-only;
        # only allow recovering from explicit extraction placeholder when grounded in solution/raw_context.
        orig_ans_ph = str(extracted.get("answer") or "")
        new_ans_ph = fixed_data.get("answer")
        if new_ans_ph is not None and isinstance(new_ans_ph, str) and new_ans_ph.strip() != orig_ans_ph.strip():
            # Allow formatting-only normalization (e.g. H2O -> $\text{H}_2\text{O}$ or stripping spaces)
            if _ans_punct_only(orig_ans_ph, new_ans_ph):
                sol["answer"] = _restore_imgs(new_ans_ph)
                changed = True
            elif _is_ans_placeholder(orig_ans_ph) and not _is_ans_placeholder(new_ans_ph):
                sol["answer"] = _restore_imgs(new_ans_ph).strip()
                changed = True
            elif _is_ans_placeholder(orig_ans_ph) and _is_ans_placeholder(new_ans_ph):
                # 2026-11-19 修（数学段 22 题误杀）：源卷本身没有答案时，脚本会填
                # 「（源卷未提供可提取的答案，请对照原题求解…）」这种占位语；
                # AI 提议把它清空（改成 ''）——两侧都仍是占位状态，**没改任何答案**。
                # 旧逻辑因 strip 后不相等落入 else → 判「篡改标准答案」→ 淘汰整题。
                # 题干完整的题因此被删，属误杀。正确处置：按 AI 意图清空占位语，
                # 记录 ANSWER_MISSING 待人工补录答案（题目本身保留、不淘汰）。
                sol["answer"] = _restore_imgs(new_ans_ph).strip()
                changed = True
                missing_ans_only = True
            elif _ans_frac_restore_only(orig_ans_ph, new_ans_ph):
                # 2026-11-19：AI 把解析器丢失的分数线补回（\frac{A}{B}）。
                # 反扁平化后与原文逐字符一致 → 数字、运算符、单位一字未改，
                # 属「排版还原」而非「改答案」，可安全落盘。
                sol["answer"] = _restore_imgs(new_ans_ph)
                changed = True
            elif _ans_struct_only(orig_ans_ph, new_ans_ph):
                # 仅分数结构吻合但无法严格逐字符证明（如 12 vs 1/2 也可通过）。
                # 不做自动落盘：显式拒绝，交由 AUTOFIX_REJECTED 分支标 WARN 留痕，
                # 原答案一字不动，人工复核后决定。
                return False, None, (f"fixed_data 仅分数结构不同（疑似补回丢失的分数线），"
                                     f"需人工复核，不自动改写答案: {orig_ans_ph[:30]!r} -> {new_ans_ph[:30]!r}")
            else:
                return False, None, f"fixed_data 试图修改标准答案: {orig_ans_ph[:30]!r} -> {new_ans_ph[:30]!r}"

        # Safe options update (placed before stem update so stem guard can verify restored options)
        new_opts_ph = fixed_data.get("options")
        orig_opts = c.get("options") or []
        if isinstance(new_opts_ph, list) and len(new_opts_ph) == len(orig_opts) and orig_opts:
            restored_opts = [_restore_imgs(o) for o in new_opts_ph]
            if restored_opts != list(orig_opts):
                c["options"] = restored_opts
                changed = True
        elif isinstance(new_opts_ph, list) and (not orig_opts) and len(new_opts_ph) in (3, 4):
            # 2026-11-22 修复：切题器未识别表格选项时 orig_opts 为空，AI 抽检时正确还原 options
            # 允许从空选项恢复为 3-4 个标准选项，并同步将题型升级为 single_choice
            restored_opts = [_restore_imgs(o) for o in new_opts_ph]
            if all(isinstance(o, str) and re.match(r"^\s*[A-D][．.、\s]", o.strip()) for o in restored_opts):
                c["options"] = restored_opts
                if cand.get("q_type") in ("fill_blank", "short_answer"):
                    cand["q_type"] = "single_choice"
                changed = True

        # Safe material & sub_questions write-back BEFORE stem overwrite check:
        # 2026-11-26 根治（CH196 Q_CHN9_85999B2F5A / CH202 Q_CHN9_D38F0327E2 事故）：
        #   旧逻辑仅当 orig_q 已有 dict 类型 material 或 str 类型 shared_material 时才写回材料，
        #   且仅当 len(new_subs) == len(orig_subs) > 0 时才写回 sub_questions；
        #   结果 AI 将平铺阅读题拆成复合结构或为平铺诗歌题补回 material 时，
        #   material 与 sub_questions 被静默丢弃，同时 c["stem"] 又被覆盖成 12 字引导语，
        #   造成原文与设问全部蒸发！
        new_mat_ph = fixed_data.get("material")
        new_subs = fixed_data.get("sub_questions")
        orig_subs = c.get("sub_questions") or []
        material_applied = False
        subs_upgraded = False

        if isinstance(new_mat_ph, str) and new_mat_ph.strip():
            restored_mat = _restore_imgs(new_mat_ph).strip()
            if isinstance(c.get("material"), dict):
                if restored_mat != str(c["material"].get("text") or ""):
                    c["material"]["text"] = restored_mat
                    c["material"]["word_count"] = len(restored_mat)
                    if "shared_passage" in c:
                        c["shared_passage"] = restored_mat
                    if "shared_material" in c:
                        c["shared_material"] = restored_mat
                    changed = True
                material_applied = True
            else:
                # 平铺单题补回缺失材料（如古诗鉴赏原文）或升格为复合大题
                c["material"] = {
                    "text": restored_mat,
                    "title": "",
                    "genre": str(cand.get("domain") or ""),
                    "word_count": len(restored_mat),
                    "translation": "",
                }
                c["shared_material"] = restored_mat
                if "shared_passage" in c:
                    c["shared_passage"] = restored_mat
                material_applied = True
                changed = True

        # Safe sub_questions update / upgrade
        if isinstance(new_subs, list) and orig_subs and len(new_subs) == len(orig_subs):
            for idx_sq, (osq, nsq) in enumerate(zip(orig_subs, new_subs)):
                if not isinstance(nsq, dict):
                    continue
                if isinstance(nsq.get("stem"), str) and nsq["stem"].strip():
                    rs = _restore_imgs(nsq["stem"])
                    if rs != str(osq.get("stem") or ""):
                        osq["stem"] = rs
                        changed = True
                if isinstance(nsq.get("options"), list) and len(nsq["options"]) == len(osq.get("options") or []):
                    ropts = [_restore_imgs(x) for x in nsq["options"]]
                    if ropts != list(osq.get("options") or []):
                        osq["options"] = ropts
                        changed = True
                if isinstance(nsq.get("analysis"), str) and nsq["analysis"] != osq.get("solution"):
                    osq["solution"] = _restore_imgs(nsq["analysis"])
                    changed = True
                # Guard sub-question answer against tampering
                orig_sa = str(osq.get("answer") or "")
                new_sa = nsq.get("answer")
                if isinstance(new_sa, str) and new_sa.strip() != orig_sa.strip():
                    if _norm_ans(new_sa) == _norm_ans(orig_sa):
                        osq["answer"] = _restore_imgs(new_sa)
                        changed = True
                    elif _is_ans_placeholder(orig_sa) and not _is_ans_placeholder(new_sa):
                        # 2026-11-27 修复（批次 20261127 语文9 实证）：
                        #   小题答案常是「参考解答见第N题解析」占位（源卷把答案放在解析里），
                        #   而顶层 answer 早有同一豁免（见上方 _is_ans_placeholder 分支），
                        #   小题却缺这条 → AI 依解析精准补全也被判「试图修改小题标准答案」，
                        #   整个 fixed_data 被拒、好题带占位入库。
                        #   按 §6.1「源卷无答案 ≠ 题目有缺陷」放宽到与顶层同口径：
                        #   仅在「原值是严格白名单占位、新值不是占位」时放行，其余一律拒绝。
                        osq["answer"] = _restore_imgs(new_sa).strip()
                        changed = True
                    else:
                        return False, None, f"fixed_data 试图修改小题 {osq.get('sub_id')} 标准答案"
        elif isinstance(new_subs, list) and (not orig_subs) and len(new_subs) >= 2:
            # 平铺大题升格为复合阅读大题：必须有非空 material 且所有子题结构完整
            mat_now = (c.get("material") or {}).get("text") if isinstance(c.get("material"), dict) else ""
            if not str(mat_now or "").strip():
                return False, None, "fixed_data 试图拆分 sub_questions 但未提供有效 material，拒绝降级覆盖"
            built_subs = []
            for idx_sq, nsq in enumerate(new_subs, 1):
                if not isinstance(nsq, dict):
                    continue
                sq_stem = _restore_imgs(str(nsq.get("stem") or "")).strip()
                if not sq_stem:
                    continue
                sq_opts = [_restore_imgs(x) for x in (nsq.get("options") or []) if str(x).strip()]
                sq_ans = _restore_imgs(str(nsq.get("answer") or "")).strip()
                sq_sol = _restore_imgs(str(nsq.get("analysis") or nsq.get("solution") or "")).strip()
                if not sq_ans:
                    sq_ans = f"参考解答见第{idx_sq}题解析"
                if not sq_sol:
                    sq_sol = f"【第{idx_sq}题解析】结合选文与题意分析作答。"
                qno_raw = str(nsq.get("question_number") or idx_sq).strip()
                sub_id_val: Any = int(qno_raw) if qno_raw.isdigit() else idx_sq
                built_subs.append({
                    "sub_id": sub_id_val,
                    "stem": sq_stem,
                    "options": sq_opts,
                    "answer": sq_ans,
                    "solution": sq_sol,
                    "score": 3 if sq_opts else 4,
                    "target_paragraph": "",
                })
            if len(built_subs) >= 2:
                c["sub_questions"] = built_subs
                c["category"] = "compound"
                cand["category"] = "compound"
                if cand.get("q_type") in ("short_answer", "fill_blank", "essay"):
                    cand["q_type"] = "reading_comprehension"
                subs_upgraded = True
                changed = True

        # Safe stem update (with anti-hollowing guard)
        new_stem_ph = fixed_data.get("stem")
        if isinstance(new_stem_ph, str) and new_stem_ph.strip():
            restored_stem = _restore_imgs(new_stem_ph)
            orig_stem_str = str(c.get("stem") or "")
            if restored_stem != orig_stem_str:
                # Guard 1: never silently drop non-inline figure referenced by 如图
                orig_fig_phs = {k for k, v in ph_map.items() if not v.get("is_inline_formula") and k in str(extracted.get("stem") or "")}
                missing_figs = orig_fig_phs - set(_PH_IMG_RE.findall(new_stem_ph)) - set(_PH_IMG_RE.findall(str(fixed_data.get("analysis") or "")))
                if missing_figs and re.search(r"如图|下图|图\d", restored_stem):
                    return False, None, f"fixed_data 误删题干关键配图 {sorted(missing_figs)}"

                # Guard 2 (2026-11-22 & 2026-11-26): 严禁题干删除真实表格/成组选项但 options 未被成功写入
                # 注意：几何解答题正文里常有「连接OC.」「BE＝2.」等字母+句号，绝不能用单个 [A-D][．.、] 误判为选项。
                _orig_opt_lets = set(re.findall(r"(?:^|[\s\n])([A-D])\s*[．.、]", orig_stem_str))
                _new_opt_lets = set(re.findall(r"(?:^|[\s\n])([A-D])\s*[．.、]", restored_stem))
                had_table_or_opts = ("<table" in orig_stem_str) or (len(_orig_opt_lets) >= 2 and "A" in _orig_opt_lets)
                has_table_or_opts = ("<table" in restored_stem) or (len(_new_opt_lets) >= 2 and "A" in _new_opt_lets)
                if had_table_or_opts and not has_table_or_opts and not subs_upgraded:
                    if not c.get("options"):
                        return False, None, "fixed_data 剔除了题干中的表格/选项，但未提供有效的 options，拒绝更新题干以防数据丢失"

                # Guard 3 (2026-11-26): 严禁把长题干替换为空壳短引导语，却未同步落盘 material/sub_questions
                _mat_txt_now = str((c.get("material") or {}).get("text") if isinstance(c.get("material"), dict) else (c.get("shared_material") or "")).strip()
                if len(orig_stem_str.strip()) >= 80 and len(restored_stem.strip()) < 40:
                    if not (len(_mat_txt_now) >= 40 and (subs_upgraded or len(c.get("sub_questions") or []) >= 1 or material_applied)):
                        return False, None, "fixed_data 缩水覆盖长题干但未同步落盘有效 material/sub_questions，拒绝写入以防原文丢失"

                c["stem"] = restored_stem
                changed = True

        # Safe analysis update (when AI moved misplaced image or restored truncated analysis)
        new_ana_ph = fixed_data.get("analysis")
        if isinstance(new_ana_ph, str):
            restored_ana = _restore_imgs(new_ana_ph)
            if restored_ana != str(sol.get("explanation") or "") and (restored_ana.strip() or not str(sol.get("explanation") or "").strip()):
                sol["explanation"] = restored_ana
                changed = True

        if not changed:
            return True, None, "unchanged"

        # Validate candidate against qc_gate.check_record
        try:
            if _SKILL_ROOT not in sys.path:
                sys.path.insert(0, _SKILL_ROOT)
            import qc_gate
            rep_orig = qc_gate.GateReport()
            rep_new = qc_gate.GateReport()
            pdir = _resolve_paper_dir(orig_q) or ""
            subj_s = str(orig_q.get("subject") or "")
            qc_gate.check_record(orig_q, pdir, "orig", rep_orig, phase="local", subject=subj_s)
            qc_gate.check_record(cand, pdir, "fixed", rep_new, phase="local", subject=subj_s)
            if rep_new.failed > rep_orig.failed:
                # 唯一豁免（2026-11-19）：源卷本就无答案，清空占位语后必然新增
                # 「答案为空」阻断，这不是补丁引入的缺陷，而是源卷的既有缺口。
                # 若阻断全部由答案缺失引起，则放行（答案留空 + ANSWER_MISSING 待补录）；
                # 其它任何新增阻断一律拒绝。
                if not (missing_ans_only
                        and _only_answer_gate_hits(rep_new, rep_orig)):
                    return False, None, (f"fixed_data 未通过 qc_gate 复检 "
                                         f"(failed={rep_new.failed}){_new_gate_brief(rep_new, rep_orig)}")
        except Exception as ge:
            return False, None, f"fixed_data 复检异常: {ge}"

        return True, cand, ("applied_answer_missing" if missing_ans_only else "applied")

    def _parse_teacher_response(
        self,
        raw_text: str,
        qid: str,
        static_defects: List[TeacherDefect],
        now_str: str,
        orig_q: Optional[Dict[str, Any]] = None,
        ph_map: Optional[Dict[str, Dict[str, Any]]] = None,
        extracted: Optional[Dict[str, Any]] = None,
    ) -> TeacherAuditResult:
        """解析 AI 质检专家返回的 JSON（is_pass / review_flags / fixed_data），并做安全校验。"""
        cleaned = raw_text.strip()
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
        cleaned = re.sub(r"\s*```$", "", cleaned)

        data: Dict[str, Any] = {}
        try:
            data = json.loads(cleaned)
        except Exception:
            m = re.search(r"\{[\s\S]*\}", cleaned)
            if m:
                try:
                    data = json.loads(m.group(0))
                except Exception:
                    pass

        if not isinstance(data, dict) or not data:
            return TeacherAuditResult(
                question_id=qid,
                verdict="FAIL",
                readability_score=60.0,
                logic_score=60.0,
                overall_score=60.0,
                defects=list(static_defects) + [TeacherDefect(
                    dimension="READABILITY", severity=SEVERITY_BLOCKER,
                    target_field="ai_response", evidence=cleaned[:120],
                    root_cause="INVALID_AI_JSON", suggested_fix="AI 响应非合法 JSON，淘汰或复检该题"
                )],
                teacher_comment="AI 质检输出格式异常，无法完成可靠审核。",
                audited_at=now_str,
                is_pass=False,
                review_flags=["INVALID_AI_JSON"],
                root_cause="INVALID_AI_JSON",
            )

        raw_flags = [str(f).strip().upper() for f in (data.get("review_flags") or []) if str(f).strip()]
        has_is_pass = "is_pass" in data
        is_pass = bool(data.get("is_pass")) if has_is_pass else (str(data.get("verdict") or "WARN").upper() != "FAIL")
        root_cause = str(data.get("root_cause") or (raw_flags[0] if raw_flags else "")).strip()
        comment = str(data.get("teacher_comment") or ("AI 质检通过" if is_pass else "存在影响作答的高风险缺陷")).strip()
        fixed_data = data.get("fixed_data") if isinstance(data.get("fixed_data"), dict) else None

        # 规则 3/4 硬校验：SUSPECT_ANSWER / MISSING_TABLE_OR_DIAGRAM 等高风险标记不可直接通过入库
        if any(fl in HIGH_RISK_FLAGS for fl in raw_flags):
            if "SUSPECT_ANSWER" in raw_flags or "MISSING_TABLE_OR_DIAGRAM" in raw_flags or not is_pass:
                is_pass = False

        safe_cand = None
        fixed_applied = False
        parsed_defects: List[TeacherDefect] = list(static_defects)

        # 旧格式 defects 兼容
        for raw_d in data.get("defects") or []:
            if not isinstance(raw_d, dict):
                continue
            dim = str(raw_d.get("dimension") or "LOGIC_RIGOR").upper()
            sev = str(raw_d.get("severity") or "MAJOR").upper()
            parsed_defects.append(TeacherDefect(
                dimension=dim,
                severity=sev if sev in (SEVERITY_BLOCKER, SEVERITY_MAJOR, SEVERITY_MINOR) else SEVERITY_MAJOR,
                target_field=str(raw_d.get("target_field") or "content.stem"),
                evidence=str(raw_d.get("evidence") or ""),
                root_cause=str(raw_d.get("root_cause") or root_cause or "UNKNOWN_DEFECT"),
                suggested_fix=str(raw_d.get("suggested_fix") or "修改或淘汰问题试题")
            ))

        # 若 is_pass=True 且存在 fixed_data，校验是否安全无副作用可自动修复
        autofix_rejected = None
        if is_pass and fixed_data and orig_q is not None and ph_map is not None and extracted is not None:
            ok_fix, cand_q, fix_msg = self._validate_and_restore_fixed_data(orig_q, fixed_data, ph_map, extracted)
            if not ok_fix:
                autofix_rejected = fix_msg
                if "试图修改标准答案" in str(fix_msg):
                    is_pass = False
                    root_cause = root_cause or "SUSPECT_ANSWER"
                    parsed_defects.append(TeacherDefect(
                        dimension="LOGIC_RIGOR",
                        severity=SEVERITY_BLOCKER,
                        target_field="solution.answer",
                        evidence=fix_msg,
                        root_cause="SUSPECT_ANSWER",
                        suggested_fix="AI 主张的答案与源卷标准答案实质不同，须人工复核后决定改答案或淘汰该题"
                    ))
                else:
                    # 2026-11-26 根治（100% AI质检链路失效漏洞）：
                    # 若原题存在静态硬伤，或 fixed_data 对题干/答案/结构做了实质修改却被安全守卫拒绝，
                    # 说明题目“必须依赖修复才能合格但未能成功修复”，严禁降级成 WARN 带病放行！
                    orig_has_blocker = any(d.severity == SEVERITY_BLOCKER for d in static_defects)
                    substantive_edit = (
                        str(fixed_data.get("stem") or "").strip() != str(extracted.get("stem") or "").strip()
                        or str(fixed_data.get("answer") or "").strip() != str(extracted.get("answer") or "").strip()
                        or bool(fixed_data.get("material")) != bool(extracted.get("material"))
                        or len(fixed_data.get("sub_questions") or []) != len(extracted.get("sub_questions") or [])
                    )
                    if orig_has_blocker or substantive_edit:
                        is_pass = False
                        if "AUTOFIX_REJECTED" not in raw_flags:
                            raw_flags.append("AUTOFIX_REJECTED")
                        root_cause = root_cause or "AUTOFIX_REJECTED"
                        parsed_defects.append(TeacherDefect(
                            dimension="READABILITY",
                            severity=SEVERITY_BLOCKER,
                            target_field="fixed_data",
                            evidence=fix_msg,
                            root_cause="AUTOFIX_REJECTED",
                            suggested_fix="AI 实质性修复补丁未通过安全守卫且原题存在缺陷，禁止带病入库"
                        ))
                    else:
                        if "AUTOFIX_REJECTED" not in raw_flags:
                            raw_flags.append("AUTOFIX_REJECTED")
                        parsed_defects.append(TeacherDefect(
                            dimension="READABILITY",
                            severity=SEVERITY_MINOR,
                            target_field="fixed_data",
                            evidence=fix_msg,
                            root_cause=root_cause or "AUTOFIX_REJECTED",
                            suggested_fix="AI 排版微调补丁未通过安全守卫，已保留原记录入库；请人工复核呈现"
                        ))
            elif cand_q is not None:
                safe_cand = cand_q
                fixed_applied = True
                # 修复成功后，以修复后的记录为准重算静态确定性缺陷，避免已修好的老问题仍触发 BLOCKER 误杀
                rechecked_static = self._run_static_heuristics(cand_q)
                parsed_defects = list(rechecked_static) + [d for d in parsed_defects if d not in static_defects]
                if fix_msg == "applied_answer_missing":
                    if "ANSWER_MISSING" not in raw_flags:
                        raw_flags.append("ANSWER_MISSING")
                    parsed_defects.append(TeacherDefect(
                        dimension="LOGIC_RIGOR",
                        severity=SEVERITY_MINOR,
                        target_field="solution.answer",
                        evidence="源卷未提供该题答案与解析，已清除提取占位语；题干完整可入库，答案待人工补录",
                        root_cause="ANSWER_MISSING",
                        suggested_fix="人工补录标准答案后回写该题；在此之前保留题目本体"
                    ))

        if not is_pass:
            verdict = "FAIL"
            if not any(d.severity == SEVERITY_BLOCKER for d in parsed_defects):
                rc_code = root_cause or (raw_flags[0] if raw_flags else "AI_QC_FAILED")
                parsed_defects.append(TeacherDefect(
                    dimension="LOGIC_RIGOR" if any(f in ("SUSPECT_ANSWER", "ANSWER_MISALIGNED") for f in raw_flags) else "READABILITY",
                    severity=SEVERITY_BLOCKER,
                    target_field="content.stem",
                    evidence=comment or ", ".join(raw_flags) or "is_pass=false",
                    root_cause=rc_code,
                    suggested_fix=f"review_flags={raw_flags}; 若脚本可无副作用修复请修脚本升级技能，否则淘汰该题"
                ))
        elif autofix_rejected is not None or raw_flags:
            # 修复补丁被拒 / AI 给出提示级 flags：都算「可入库但需人工复核」→ WARN
            verdict = "WARN"
        else:
            verdict = str(data.get("verdict") or "PASS").upper()
            if verdict not in ("PASS", "WARN", "FAIL"):
                verdict = "PASS"

        # 阻断保护：静态或 AI BLOCKER 均强制 FAIL
        if any(d.severity == SEVERITY_BLOCKER for d in parsed_defects):
            verdict = "FAIL"
            is_pass = False

        r_score = float(data.get("readability_score") or (95.0 if is_pass else 55.0))
        l_score = float(data.get("logic_score") or (95.0 if is_pass else 55.0))
        ov_score = float(data.get("overall_score") or (r_score * 0.4 + l_score * 0.6))
        if verdict == "FAIL":
            ov_score = min(ov_score, 59.0)

        res = TeacherAuditResult(
            question_id=qid,
            verdict=verdict,
            readability_score=r_score,
            logic_score=l_score,
            overall_score=ov_score,
            defects=parsed_defects,
            teacher_comment=comment,
            audited_at=now_str,
            is_pass=is_pass,
            review_flags=raw_flags,
            fixed_data=fixed_data if fixed_applied else None,
            root_cause=root_cause,
            fixed_applied=fixed_applied,
        )
        res._safe_fixed_record = safe_cand
        return res

    def _simulate_teacher_evaluation(
        self,
        q: Dict[str, Any],
        static_defects: List[TeacherDefect],
        now_str: str
    ) -> TeacherAuditResult:
        """离线仿真教师评估器（供单元测试或脱机门禁使用）"""
        qid = str(q.get("question_id") or q.get("id") or "UNKNOWN_QID")
        c = q.get("content") or {}
        s = q.get("solution") or {}
        stem = str(c.get("stem") or "")
        expl = str(s.get("explanation") or "")
        ans = str(s.get("answer") or "")

        defects = list(static_defects)

        # 检查否定设问是否因果倒置（经典坏例探针）
        is_negation = bool(re.search(r"错误的是|不正确的是|不符合", stem))
        if is_negation and ("故选" in expl):
            m_pick = re.search(r"故(?:选|答案为)[：:\s]*([A-D])", expl)
            if m_pick and m_pick.group(1) != ans:
                defects.append(TeacherDefect(
                    dimension="LOGIC_RIGOR",
                    severity=SEVERITY_BLOCKER,
                    target_field="solution.answer",
                    evidence=f"否定设问解析推导得出'故选{m_pick.group(1)}'，但标称答案为'{ans}'，因果倒置矛盾",
                    root_cause="NEGATION_INVERSION",
                    suggested_fix="确保否定设问中解析结论与答案完全闭环一致"
                ))

        if any(d.severity == SEVERITY_BLOCKER for d in defects):
            return TeacherAuditResult(
                question_id=qid,
                verdict="FAIL",
                readability_score=60.0,
                logic_score=50.0,
                overall_score=55.0,
                defects=defects,
                teacher_comment="评审不通过：存在阻断性逻辑或排版硬伤，必须立即退回修正。",
                audited_at=now_str
            )
        elif defects:
            return TeacherAuditResult(
                question_id=qid,
                verdict="WARN",
                readability_score=80.0,
                logic_score=80.0,
                overall_score=80.0,
                defects=defects,
                teacher_comment="存在轻微瑕疵，已给予具体修改建议，放行入库。",
                audited_at=now_str
            )
        else:
            return TeacherAuditResult(
                question_id=qid,
                verdict="PASS",
                readability_score=95.0,
                logic_score=95.0,
                overall_score=95.0,
                defects=[],
                teacher_comment="试题语言通顺，题意清晰，逻辑严谨，解析自洽，完全符合命题标准！",
                audited_at=now_str
            )


# ─────────────────────────────────────────────────────────────────────────────
# 模块 3：异常闭环机制与自愈进化引擎 (AnomalyClosedLoopEngine)
# ─────────────────────────────────────────────────────────────────────────────
class AnomalyClosedLoopEngine:
    """一旦质检发现问题，自动分析根因并调整修正当前技能的生成规则或提示词；
    同时触发对全库历史试题的批量排查与修复流程。
    """

    def __init__(
        self,
        bank_path: Optional[str] = None,
        vault_path: Optional[str] = None,
        read_only: bool = False
    ):
        self.bank_path = bank_path or _DEFAULT_BANK_PATH
        self.vault_path = vault_path or _DEFAULT_VAULT_PATH
        # 2026-11-08 审计修复：dry-run / 仿真抽检只能出报告，绝不允许写生产负样本库。
        # 此前仿真轮次把同一道题的重复规则写进 active_negative_bank.json，
        # 造成生成期装配读到未复核的伪规则（19 条被污染到 28 条）。
        self.read_only = read_only

    def handle_audit_anomaly(
        self,
        failed_q: Dict[str, Any],
        audit_res: TeacherAuditResult,
        historical_repo_dir: str = _DEFAULT_REPO_DIR,
        read_only: Optional[bool] = None
    ) -> Dict[str, Any]:
        """执行端到端异常闭环动作：
        1. 根因深度分析与负样本规则自适应注入；
        2. 触发全库历史题库批量排查与排查审计报告产出。

        read_only=True 时只做根因提炼 + 全库只读排查 + 台账留痕，
        不写 active_negative_bank.json / bad_case_vault.json（供 dry-run 抽检使用）。
        """
        ro = self.read_only if read_only is None else read_only
        closed_loop_log: Dict[str, Any] = {
            "question_id": audit_res.question_id,
            "trigger_time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "read_only": ro,
            "root_causes": [],
            "evolved_rules": [],
            "historical_scan_report": None,
        }

        # 1. 自动分析根因并调整当前技能规则/提示词
        # 2026-11-19 闸门（100% 全量质检实测事故）：闭环会把「守卫自身的判断结果」
        # 当成题目缺陷注入负样本库，形成自我强化的假规则。实测 255 条注入里 59 条是
        # 这类假规则（内容全是「fixed_data 试图修改标准答案」「未通过安全守卫」
        # 「源卷未提供」——这些是**守卫的处置结论**，不是题目的缺陷特征）。
        # 生成期会把这些禁令当命题规范装配，等于把守卫 bug 固化成规则。
        # 处置：凡根因属于「守卫侧」的一律不注入，只留在 closed_loop 报告里。
        GUARD_SIDE_ROOT_CAUSES = {
            "AUTOFIX_REJECTED", "UNSAFE_AUTOFIX", "ANSWER_MISSING", "MISSING_ANSWER",
        }

        # 2026-11-19 二次加固：仅靠关键词黑名单会漏掉措辞变体。
        # 实测本批仍漏 3 条（02:15 / 03:01 的数学段），描述形如
        # 「答案栏为脚本占位语且 raw_context 无标准答案可补，需人工补充答案」
        # ——语义与「源卷未提供答案」完全一致，但没有命中旧正则。
        # 改为「守卫侧特征族 + 真实缺陷特征族」双向判定：
        #   命中守卫侧特征且不含任何真实缺陷特征 → 判为守卫侧，禁止注入。
        GUARD_SIDE_PAT = re.compile(
            r"试图修改标准答案|仅分数结构不同|未通过安全守卫|源卷未提供"
            r"|未提供(?:标准)?答案|无标准答案|缺少标准答案|脚本占位|占位语"
            r"|答案.{0,4}为.{0,6}占位|raw_context\s*未提供"
            r"|需人工补录(?:答案|解析)?|人工补充.{0,6}答案"
        )
        REAL_DEFECT_PAT = re.compile(
            r"公式.{0,8}(?:缺失|丢失|残缺)|分式.{0,6}(?:丢失|缺失)|连续等号"
            r"|串题|误并入|混入|错位|跳跃|截断|并非试题|知识点笔记|不是试题"
            r"|答案.{0,8}(?:错位|误置|不对应)"
        )

        def _is_guard_side(defect) -> bool:
            if str(defect.root_cause or "").upper() in GUARD_SIDE_ROOT_CAUSES:
                return True
            blob = f"{defect.evidence} {defect.suggested_fix}"
            if REAL_DEFECT_PAT.search(blob):
                return False
            return bool(GUARD_SIDE_PAT.search(blob))

        for defect in audit_res.defects:
            if defect.severity not in (SEVERITY_BLOCKER, SEVERITY_MAJOR):
                continue
            if _is_guard_side(defect):
                closed_loop_log["root_causes"].append({
                    "defect": defect.to_dict(),
                    "evolved_rule": None,
                    "skipped": "GUARD_SIDE_DEFECT（守卫处置结论，不是题目缺陷，禁止注入负样本）",
                })
                continue
            rule_item = self._evolve_rule_from_defect(failed_q, defect, read_only=ro)
            closed_loop_log["root_causes"].append({
                "defect": defect.to_dict(),
                "evolved_rule": rule_item,
            })
            closed_loop_log["evolved_rules"].append(rule_item["fingerprint"])

        # 2. 触发对全库历史试题的批量排查与修复
        scan_report = self.scan_and_audit_historical_bank(
            defects=audit_res.defects,
            repo_dir=historical_repo_dir
        )
        closed_loop_log["historical_scan_report"] = scan_report
        # 闭环日志落盘：负样本注入 + 全库排查的每次触发都必须可追溯
        try:
            os.makedirs(_QC_GUARD_DIR, exist_ok=True)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            out = os.path.join(_QC_GUARD_DIR, "closed_loop_%s_%s.json"
                               % (audit_res.question_id[-8:], ts))
            with open(out, "w", encoding="utf-8") as f:
                json.dump(closed_loop_log, f, ensure_ascii=False, indent=1)
            closed_loop_log["closed_loop_report_path"] = out
        except Exception as e:
            closed_loop_log["closed_loop_report_error"] = str(e)[:120]

        return closed_loop_log

    def _evolve_rule_from_defect(
        self,
        q: Dict[str, Any],
        defect: TeacherDefect,
        read_only: Optional[bool] = None
    ) -> Dict[str, Any]:
        """将缺陷逆向提炼为活跃负样本规则并沉淀持久化（read_only 时只返回不落盘）"""
        ro = self.read_only if read_only is None else read_only
        subject = str(q.get("subject") or "初中数学")
        q_type = str(q.get("q_type") or "single_choice")
        fp = f"FP_{defect.dimension}_{hashlib.md5((defect.root_cause + defect.evidence).encode('utf-8')).hexdigest()[:10].upper()}"

        bad_snip = defect.evidence or str(q.get("content", {}).get("stem", ""))[:120]
        suggested = defect.suggested_fix or "必须严格遵循命题逻辑自洽与排版规范"

        # 提炼一句话高压反面禁令
        instruction = f"【质检教师高压禁令】针对 {defect.root_cause} 缺陷：{suggested}！严禁在生成中出现类似违规！"

        new_rule = {
            "fingerprint": fp,
            "subject": subject,
            "q_type": q_type,
            "category": defect.dimension,
            "negative_instruction": instruction,
            "bad_snippet": bad_snip,
            "corrected_snippet": f"遵从标准：{suggested}",
            "reflection_notes": f"抽检查获硬伤，根因：{defect.root_cause}。通过专业质检教师审计自愈触发。",
            "match_keywords": [subject, q_type, defect.root_cause.lower()],
            "activation_count": 1,
            "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }

        # 写入 references/active_negative_bank.json 并同步更新生产技能（仿真抽检不落盘）
        if not ro:
            bank_data = self._upsert_active_bank(new_rule)
            # 沉淀坏例库 references/bad_case_vault.json
            self._record_vault_case(q, defect, fp)
            # 自动同步更新生产技能规则清单与 SKILL.md 自演化规则区
            self._sync_to_production_skills(bank_data)
        else:
            new_rule["read_only"] = True

        return new_rule

    def _upsert_active_bank(self, rule_item: Dict[str, Any]) -> Dict[str, Any]:
        """持久化更新活跃负样本规则库（同指纹累加 activation_count）"""
        os.makedirs(os.path.dirname(self.bank_path), exist_ok=True)
        data = {"version": "1.1.0", "updated_at": "", "rules": []}
        if os.path.isfile(self.bank_path):
            try:
                with open(self.bank_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass

        existing_fps = {r["fingerprint"]: i for i, r in enumerate(data.get("rules", []))}
        fp = rule_item["fingerprint"]
        now_s = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if fp in existing_fps:
            old = data["rules"][existing_fps[fp]]
            rule_item["activation_count"] = int(old.get("activation_count") or 1) + 1
            rule_item["created_at"] = old.get("created_at") or rule_item["created_at"]
            rule_item["last_seen_at"] = now_s
            data["rules"][existing_fps[fp]] = rule_item
        else:
            rule_item["last_seen_at"] = now_s
            data.setdefault("rules", []).append(rule_item)

        data["updated_at"] = now_s
        with open(self.bank_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return data

    def _sync_to_production_skills(self, bank_data: Dict[str, Any]) -> List[str]:
        """将 AI 质检新沉淀的规则自动同步写入生产技能目录与 SKILL.md 自演化区块。"""
        synced: List[str] = []
        rules = bank_data.get("rules") or []
        now_s = bank_data.get("updated_at") or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ranked = sorted(
            [
                r for r in rules
                if str(r.get("negative_instruction") or "").strip()
                and not any(k in str(r.get("negative_instruction")) for k in ("试图修改标准答案", "未通过安全守卫", "源卷未提供"))
            ],
            key=lambda r: (int(r.get("activation_count") or 0), str(r.get("last_seen_at") or r.get("created_at") or "")),
            reverse=True,
        )
        top_lines = [
            f"<!-- AUTO_EVOLVED_RULES_START -->",
            f"## 自动自演化质检红线（自动更新于 `{now_s}` · 累计有效规则 {len(ranked)} 条）",
            "",
            "> 本区块由 `AnomalyClosedLoopEngine` 在 AI 质检捕获阻断级/高危缺陷后自动刷新，与 `references/active_negative_bank.json` 保持单源同步。",
            "",
        ]
        for r in ranked[:25]:
            sub = r.get("subject") or "全学科"
            cat = r.get("category") or "GENERAL"
            cnt = int(r.get("activation_count") or 1)
            inst = str(r.get("negative_instruction") or "").replace("\n", " ").strip()
            top_lines.append(f"- **[{sub} · {cat} ×{cnt}]** `{r.get('fingerprint')}`：{inst}")
        top_lines.append("<!-- AUTO_EVOLVED_RULES_END -->")
        block = "\n".join(top_lines)

        for skill_dir in (_PROD_SKILL_BATCH_DIR, _PROD_SKILL_DAILY_DIR):
            if not skill_dir or not os.path.isdir(skill_dir):
                continue
            ref_dir = os.path.join(skill_dir, "references")
            os.makedirs(ref_dir, exist_ok=True)
            # 1. 同步 active_negative_bank.json 到 batch-exam-question-bank
            if skill_dir == _PROD_SKILL_BATCH_DIR:
                bank_dst = os.path.join(ref_dir, "active_negative_bank.json")
                try:
                    with open(bank_dst, "w", encoding="utf-8") as f:
                        json.dump(bank_data, f, ensure_ascii=False, indent=2)
                    synced.append(bank_dst)
                except Exception:
                    pass
                rules_md = os.path.join(ref_dir, "auto_evolved_rules.md")
                try:
                    with open(rules_md, "w", encoding="utf-8") as f:
                        f.write(block + "\n")
                    synced.append(rules_md)
                except Exception:
                    pass

            # 2. 更新生产技能 SKILL.md 内的自演化区块
            skill_md = os.path.join(skill_dir, "SKILL.md")
            if os.path.isfile(skill_md):
                try:
                    md_txt = open(skill_md, "r", encoding="utf-8").read()
                    pat = re.compile(r"<!-- AUTO_EVOLVED_RULES_START -->.*?<!-- AUTO_EVOLVED_RULES_END -->", re.S)
                    if pat.search(md_txt):
                        new_txt = pat.sub(lambda _: block, md_txt)
                    else:
                        new_txt = md_txt.rstrip() + "\n\n---\n\n" + block + "\n"
                    if new_txt != md_txt:
                        with open(skill_md, "w", encoding="utf-8") as f:
                            f.write(new_txt)
                    synced.append(skill_md)
                except Exception:
                    pass
        return synced

    def _record_vault_case(self, q: Dict[str, Any], defect: TeacherDefect, fp: str):
        """持久化记录坏例沉淀"""
        os.makedirs(os.path.dirname(self.vault_path), exist_ok=True)
        data = {"cases": [], "clusters": {}}
        if os.path.isfile(self.vault_path):
            try:
                with open(self.vault_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass

        case_entry = {
            "case_id": f"CASE_{fp}_{int(time.time())}",
            "fingerprint": fp,
            "defect": defect.to_dict(),
            "question_snapshot": q,
            "recorded_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        data.setdefault("cases", []).append(case_entry)
        data.setdefault("clusters", {}).setdefault(fp, []).append(case_entry["case_id"])

        with open(self.vault_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def scan_and_audit_historical_bank(
        self,
        defects: List[TeacherDefect],
        repo_dir: str = _DEFAULT_REPO_DIR
    ) -> Dict[str, Any]:
        """根据本次抽检发现的缺陷特征模式，自动对全库历史试题进行全量批量排查"""
        import glob

        scan_result = {
            "scanned_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "target_repo_dir": repo_dir,
            "patterns_checked": [],
            "matched_historical_issues": [],
            # 2026-11-08 去掉硬编码的 repaired_count / quarantined_count：
            # 原实现只排查不修复，却恒返回 0，属假绿字段。改为真实命中计数 +
            # 审计台账落盘；数据层修复需单独批次批准，不在抽检环节回写历史库。
        }

        # 提炼排查探针特征
        probe_regexes: List[Tuple[str, re.Pattern]] = []
        for d in defects:
            if "WATERMARK" in d.root_cause:
                probe_regexes.append(("第三方防盗小图标/水印残留", re.compile(r"media(?:_sol)?/image2\.png|学科网\(www\.zxxk\.com\)")))
            elif "DUPLICATE" in d.root_cause:
                probe_regexes.append(("连续重复图片标签（幽灵双图）", re.compile(r"(<img[^>]+src=[\"'][^\"']+[\"'][^>]*>)\s*\1")))
            elif "SCORE" in d.root_cause:
                probe_regexes.append(("零分值标注残留", re.compile(r"[(（]\s*\d+(?:\.\d+)?\s*分\s*[)）]|\[\s*\d+(?:\.\d+)?\s*分\s*\]")))

        if not probe_regexes:
            probe_regexes.append(("常规逻辑与格式健康度巡检", re.compile(r"media(?:_sol)?/image2\.png")))

        scan_result["patterns_checked"] = [name for name, _ in probe_regexes]

        if not os.path.isdir(repo_dir):
            scan_result["note"] = f"历史库目录不存在: {repo_dir}，跳过全库物理排查"
            return scan_result

        all_jsonl_files = glob.glob(os.path.join(repo_dir, "**", "*.jsonl"), recursive=True)
        # 排除备份
        all_jsonl_files = [f for f in all_jsonl_files if "_bak" not in f and "trash" not in f]

        for jf in all_jsonl_files:
            try:
                with open(jf, "r", encoding="utf-8", errors="ignore") as f:
                    lines = f.readlines()
                for lno, line in enumerate(lines):
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    c = rec.get("content") or {}
                    stem = c.get("stem", "") if isinstance(c, dict) else str(c or "")
                    opts = c.get("options", []) if isinstance(c, dict) else []
                    full_text = stem + " " + " ".join(str(o) for o in opts)

                    for name, pat in probe_regexes:
                        if pat.search(full_text):
                            scan_result["matched_historical_issues"].append({
                                "file": os.path.basename(jf),
                                "line_number": lno + 1,
                                "question_id": rec.get("question_id") or rec.get("id") or "UNKNOWN",
                                "issue_pattern": name,
                                "sample_snippet": full_text[:80] + "..."
                            })
            except Exception:
                pass

        issues = scan_result["matched_historical_issues"]
        scan_result["matched_count"] = len(issues)
        scan_result["scanned_files"] = len(all_jsonl_files)
        scan_result["note"] = ("只排查不回写：命中项如需数据层修复，须另行备份并单独批准；"
                               "本环节完成的是负样本注入（生成期自愈）+ 全库审计留痕")
        # 审计台账落盘（原实现只返回 dict，进程结束即丢失，无法证明闭环真的跑过）
        try:
            os.makedirs(_QC_GUARD_DIR, exist_ok=True)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            out = os.path.join(_QC_GUARD_DIR, "historical_scan_%s.json" % ts)
            with open(out, "w", encoding="utf-8") as f:
                json.dump(scan_result, f, ensure_ascii=False, indent=1)
            scan_result["audit_report_path"] = out
        except Exception as e:
            scan_result["audit_report_error"] = str(e)[:120]
        return scan_result


# ─────────────────────────────────────────────────────────────────────────────
# 模块 4：统一执行流水线入口 (run_random_qc_pipeline)
# ─────────────────────────────────────────────────────────────────────────────
def run_random_qc_pipeline(
    questions: List[Dict[str, Any]],
    subject: str = "初中数学",
    batch_name: str = "默认生成批次",
    sample_rate: float = 1.0,
    seed: Optional[int] = None,
    dry_run: bool = False,
    historical_repo_dir: str = _DEFAULT_REPO_DIR
) -> BatchSamplingQCReport:
    """对一组试题执行全量 (默认 100%) 或按比例 AI 质检、安全修复归位，并在发现不可修复异常时触发闭环"""
    sampler = RandomQCSampler()
    auditor = TeacherPerspectiveAuditor()
    closed_loop = AnomalyClosedLoopEngine(read_only=dry_run)

    total_q = len(questions)
    sampled_items = sampler.sample_questions(questions, sample_rate=sample_rate, seed=seed)

    report = BatchSamplingQCReport(
        batch_name=batch_name,
        total_questions=total_q,
        sample_rate=sample_rate,
        sampled_count=len(sampled_items),
        pass_count=0,
        warn_count=0,
        fail_count=0,
        audit_results=[],
        has_anomaly=False,
        closed_loop_actions=[],
        generated_at=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )

    for orig_idx, q in sampled_items:
        audit_res = auditor.evaluate_question(q, subject=subject, dry_run=dry_run)
        report.audit_results.append(audit_res)

        if audit_res.verdict == "PASS":
            report.pass_count += 1
        elif audit_res.verdict == "WARN":
            report.warn_count += 1
        else:
            report.fail_count += 1
            report.has_anomaly = True

            # 触发异常闭环处理！
            action_log = closed_loop.handle_audit_anomaly(
                failed_q=q,
                audit_res=audit_res,
                historical_repo_dir=historical_repo_dir,
                read_only=dry_run
            )
            tag = "仿真提炼（未写生产库）" if dry_run else "已注入"
            report.closed_loop_actions.append(
                f"题目 {audit_res.question_id} 查出硬伤，{tag}规则指纹 {action_log['evolved_rules']} 并启动全库排查"
            )

    return report


# ─────────────────────────────────────────────────────────────────────────────
# CLI 测试与运行入口
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="基于本地 AI 的试题全量质检与自进化闭环引擎 CLI")
    parser.add_argument("--file", type=str, default="", help="待质检的试题 JSONL 文件路径")
    parser.add_argument("--subject", type=str, default="初中数学", help="学科名称")
    parser.add_argument("--sample-rate", type=float, default=1.0, help="AI 质检比例 (默认 1.0 即 100% 全量质检)")
    parser.add_argument("--seed", type=int, default=None, help="随机种子 (默认随机)")
    parser.add_argument("--dry-run", action="store_true", help="离线仿真教师评估模式")
    parser.add_argument("--demo-anomaly", action="store_true", help="演示异常触发闭环全链路")
    args = parser.parse_args()

    print("\n" + "=" * 70)
    print(" 🛡️ 基于本地 AI 的试题随机抽检与自进化闭环引擎 (AI Random QC Engine)")
    print("=" * 70)

    if args.demo_anomaly:
        print("\n[演示模式] 构造一道典型带防盗水印与答案矛盾的试题进行抽检闭环测试...")
        demo_questions = [
            {
                "question_id": "DEMO_Q01",
                "q_type": "single_choice",
                "subject": "初中数学",
                "content": {
                    "stem": "方程$2x^{2}+3x-1=0$的两个根为$x_{1}$、$x_{2}$，则$\frac{1}{x_{1}}+\frac{1}{x_{2}}$的值等于__________．",
                    "options": ["A. 3", "B. -3", "C. 1.5", "D. -1.5"]
                },
                "solution": {"answer": "A", "explanation": "根据根与系数的关系直接求解，故选A。"}
            },
            {
                "question_id": "DEMO_Q02_BAD",
                "q_type": "single_choice",
                "subject": "初中数学",
                "content": {
                    "stem": "关于x<img src=\"media/image2.png\">的方程x<img src=\"media/image2.png\">²﹣ax﹣2=0的两根，下列结论一定错误的是（10分）",
                    "options": ["A. 两根异号", "B. 两根之和大于0", "C. 两根之积小于0", "D. 判别式大于0"]
                },
                "solution": {
                    "answer": "A",  # 实际分析选B，答案故意设为A颠倒
                    "explanation": "由两根之积等于-2小于0可知两根必异号，A正确；由已知无法判断两根之和符号，B错误；故选B。"
                }
            }
        ]
        res = run_random_qc_pipeline(
            demo_questions,
            subject="初中数学",
            batch_name="演示异常自愈批次",
            sample_rate=0.50,  # 2题抽1题
            dry_run=True
        )
        print("\n【抽检评审总结】:")
        print(f"总题数: {res.total_questions} | 抽检题数: {res.sampled_count} | 合格: {res.pass_count} | 不合格: {res.fail_count}")
        for r in res.audit_results:
            print(f"\n[题目 {r.question_id}] 判定: {r.verdict} (可读性: {r.readability_score}, 逻辑严谨性: {r.logic_score})")
            print(f"  评语: {r.teacher_comment}")
            for d in r.defects:
                print(f"  ⚠️ [{d.severity}] {d.dimension}: {d.evidence}")
                print(f"     💡建议: {d.suggested_fix}")
        if res.closed_loop_actions:
            print("\n【异常闭环动作已触发】:")
            for act in res.closed_loop_actions:
                print(f"  ⚡ {act}")
        sys.exit(0)

    if args.file and os.path.isfile(args.file):
        with open(args.file, "r", encoding="utf-8") as f:
            qs = [json.loads(line) for line in f if line.strip()]
        bname = os.path.basename(args.file)
        rep = run_random_qc_pipeline(
            qs,
            subject=args.subject,
            batch_name=bname,
            sample_rate=args.sample_rate,
            seed=args.seed,
            dry_run=args.dry_run
        )
        print(f"\n======================================================================")
        print(f" 📋 【抽检结果】: {bname}")
        print(f"    总题量: {rep.total_questions} 题 | 抽检比例: {rep.sample_rate*100:.1f}% | 抽检数: {rep.sampled_count} 题")
        print(f"    评级分布: PASS={rep.pass_count} | WARN={rep.warn_count} | FAIL={rep.fail_count}")
        print(f"======================================================================")
        
        # 建立题号快速查找映射
        q_map = {str(q.get("question_id") or q.get("id")): q for q in qs}

        for idx, r in enumerate(rep.audit_results, 1):
            q_src = q_map.get(r.question_id, {})
            stem = (q_src.get("content") or {}).get("stem") or q_src.get("stem") or ""
            print(f"\n🔍 [抽检题目 {idx}/{rep.sampled_count}] {r.question_id}")
            print(f"   【题干摘录】: {stem[:90]}...")
            print(f"   【评审判定】: {r.verdict} (综合分: {r.overall_score:.1f} | 可读性: {r.readability_score:.1f} | 逻辑严谨性: {r.logic_score:.1f})")
            print(f"   【教师总评】: {r.teacher_comment}")
            if r.defects:
                print(f"   【发现缺陷 ({len(r.defects)} 项)】:")
                for d in r.defects:
                    print(f"     · [{d.severity}] 维度: {d.dimension} | 证据: {d.evidence}")
                    print(f"       💡 建议: {d.suggested_fix}")
            else:
                print(f"   【缺陷核验】: ✅ 语言流畅规范，逻辑严密自洽，无任何缺陷。")

        if rep.closed_loop_actions:
            print(f"\n⚡ 【触发异常闭环动作】:")
            for act in rep.closed_loop_actions:
                print(f"   * {act}")
        print("======================================================================\n")
    else:
        print("请指定 --file <jsonl路径>，或使用 --demo-anomaly 查看异常闭环演示。")
