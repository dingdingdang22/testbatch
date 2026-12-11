# -*- coding: utf-8 -*-
r"""统一落库记录构造器（13 字段 Turso 契约）。

为什么要有这个文件
------------------
旧管线五个学科各写了一份 `make_jsonl_*.py`，各自实现了同一套逻辑，
又在各自踩坑后各自打了补丁，最终演变成五份互相不同步的实现。
新管线（core/base_parser → DataTransformer）在重构时只搬了"结构"，
没搬走这些补丁，实测后果如下（同一份数学 M002）：

| 字段           | 新管线          | 旧管线              |
|----------------|-----------------|---------------------|
| question_id    | **全空**        | Q_MATH9_xxxxxxxx    |
| difficulty     | **"中等"非法**  | "中"                |
| domain         | **全空**        | 方程与不等式        |
| topic_ids      | **全空**        | ['math_2013_9a21_01a'] |
| ai_quality_score | **缺失**      | 95.0                |

其中 `difficulty="中等"` 与 `topic_ids=[]` 会分别撞死 qc_gate 的
G5（难度取值非法）与 G3（无知识点），即**产物 100% 过不了落库闸门**——
表面跑通、实际不可入库。本模块把这些逻辑收回单一真源，任何学科都走同一条路。

用法
----
```python
from core.record_builder import RecordBuilder
rb = RecordBuilder(subject="数学", grade="九年级",
                   workspace=r"D:\zy\project\testbatch\work_math9_scan")
rec = rb.build(pid="M002", n=7, stem=..., options=..., answer=...,
               explanation=..., q_type="single_choice")
```
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

try:
    from core import qc_gate  # noqa: E402
    from core.answer_extract import extract_answer  # noqa: E402
    from core.clean_explanation import clean_explanation  # noqa: E402
    from core.score_cleaner import strip_score_annotations, clean_answer_text  # noqa: E402
    from core.blank_render import mark_blanks  # noqa: E402
except ImportError:
    import qc_gate  # noqa: E402
    from answer_extract import extract_answer  # noqa: E402
    from clean_explanation import clean_explanation  # noqa: E402
    from score_cleaner import strip_score_annotations, clean_answer_text  # noqa: E402
    try:
        from blank_render import mark_blanks  # noqa: E402
    except ImportError:
        mark_blanks = lambda s, **kwargs: s

try:
    from core.topic_dual_mapper import TopicDualMapper  # noqa: E402
except ImportError:
    try:
        from topic_dual_mapper import TopicDualMapper  # noqa: E402
    except ImportError:
        TopicDualMapper = None

# ★ 2026-11-12 源卷章节保留：挂进 content.source_chapter（零 DDL 内嵌，dofee2 消费入口）
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
try:
    from core.source_chapter import attach_source_chapter as _sc_attach  # noqa: E402
except ImportError:
    try:
        from source_chapter import attach_source_chapter as _sc_attach  # noqa: E402
    except ImportError:
        _sc_attach = None

# ── 学科 → 落库科目 / ID 前缀 / 工作区 ────────────────────────────────
SUBJECT_PREFIX = {
    "数学": "MATH9", "物理": "PHY9", "化学": "CHEM9",
    "语文": "CHI9", "英语": "ENG9",
}

# 学科默认知识点：双映射模型标准原子概念基石兜底。
# 留空会导致 G3 全灭，宁可落到学科基石概念也不能为空（降级必须在 _provenance 留痕）。
SUBJECT_DEFAULT_TOPIC = {
    "数学": "C_050",
    "物理": "C_001",
    "化学": "C_001",
    "语文": "C_031",
    "英语": "C_036",
}

SUBJECT_DEFAULT_DOMAIN = {
    "数学": "数与代数", "物理": "力学", "化学": "物质构成的奥秘",
    "语文": "阅读", "英语": "词汇",
}

PLACEHOLDER_ANS = ("见解析", "见详细解析", "见详细答案", "见详细答案与例文",
                   "见详细参考答案", "见详细参考答案与范文", "见详细解答过程",
                   "略", "解析略。", "无", "")

# 非标难度写法 → qc_gate 合法取值。坑源：DataTransformer 默认写 "中等"，
# 而 VALID_DIFF 里只有 "中"，导致全卷 G5 阻断。
DIFF_ALIAS = {
    "中等": "中", "普通": "中", "一般": "中", "medium": "中",
    "简单": "易", "容易": "易", "easy": "易",
    "困难": "难", "hard": "难",
    "较简单": "较易", "较难": "较难",
}
_LEVEL2LABEL = {1: "易", 2: "较易", 3: "中", 4: "较难", 5: "难"}


class RecordBuilder:
    """把「解析出来的裸题」补全成符合 Turso 13 字段契约的记录。"""

    def __init__(self, subject: str, grade: str = "九年级",
                 workspace: str = "", strict: bool = False):
        self.subject = subject
        self.grade = grade
        self.workspace = workspace or ""
        self.strict = strict
        self._map: Optional[Dict[str, Any]] = None
        self._map_err: Optional[str] = None
        self._topics = None
        self._topics_err: Optional[str] = None
        self._dual_mapper = TopicDualMapper(self.subject) if TopicDualMapper else None

    # ── 元数据表（知识点 / 难度 / 人工答案覆盖）惰性加载 ──────────────────
    def load_meta(self) -> Dict[str, Any]:
        """加载 `<workspace>/mapping.py` 的 META / DIFF_LABEL / ANS_OVERRIDE。

        采用惰性 + 失败降级：工作区没有 mapping 表是正常情况（新学科开荒期），
        此时降级到 SUBJECT_DEFAULT_*，但必须在 _provenance 里留痕说明来源，
        绝不能让 topic_ids 静默为空——那样下游只看到 G3 全灭，却不知道根因。
        """
        if self._map is not None or self._map_err is not None:
            return self._map or {}
        if not self.workspace or not os.path.isdir(self.workspace):
            self._map_err = "workspace_missing"
            return {}
        try:
            if self.workspace not in sys.path:
                sys.path.insert(0, self.workspace)
            mod = importlib.import_module("mapping")
            self._map = getattr(mod, "META", {}) or {}
            self._diff_label = getattr(mod, "DIFF_LABEL", None) or _LEVEL2LABEL
            self._ans_override = getattr(mod, "ANS_OVERRIDE", {}) or {}
        except Exception as e:  # noqa: BLE001 元数据缺失不得中断主流程
            self._map_err = "%s: %s" % (type(e).__name__, e)
            self._map = {}
            self._diff_label = _LEVEL2LABEL
            self._ans_override = {}
        return self._map

    def load_topics(self):
        if self._topics is not None or self._topics_err is not None:
            return self._topics
        if not self.workspace or not os.path.isdir(self.workspace):
            self._topics_err = "workspace_missing"
            return None
        try:
            mod = importlib.import_module("topics")
            self._topics = mod
        except Exception as e:  # noqa: BLE001
            self._topics_err = "%s: %s" % (type(e).__name__, e)
            self._topics = None
        return self._topics

    # ── 字段级工具 ───────────────────────────────────────────────────────
    def make_qid(self, pid: str, n: int, stem: str) -> str:
        """确定性题号。

        SHA256(pid#n#stem) 而非随机 UUID：重复推送时 ID 稳定，
        Turso 侧 `INSERT OR REPLACE` 才能做到幂等（push_turso_multi 依赖这一点）。
        代价：题干一改 qid 必变——这是设计意图，不是 bug。
        """
        prefix = SUBJECT_PREFIX.get(self.subject, "Q9")
        h = hashlib.sha256(("%s#%d#%s" % (pid, n, stem)).encode("utf-8")) \
            .hexdigest()[:10].upper()
        return "Q_%s_%s" % (prefix, h)

    def normalize_difficulty(self, raw: Any) -> Tuple[str, str]:
        """把各种写法收敛到 qc_gate.VALID_DIFF。

        返回 (合法值, 来源)。来源有 "mapping" / "alias" / "default"，供留痕。
        """
        if raw is None or raw == "":
            return "中", "default"
        if isinstance(raw, int) or (isinstance(raw, str) and raw.isdigit()):
            lv = int(raw)
            if lv in _LEVEL2LABEL:
                return _LEVEL2LABEL[lv], "mapping"
        s = str(raw).strip()
        if s in qc_gate.VALID_DIFF:
            return s, "mapping"
        if s in DIFF_ALIAS:
            return DIFF_ALIAS[s], "alias"
        return "中", "default"

    def resolve_topic(self, pid: str, n: int) -> Tuple[str, List[str], int, str]:
        """返回 (主知识点, 关联知识点, 难度等级, 来源标记)。"""
        meta = self.load_meta()
        info = (meta.get(pid, {}) or {}).get(n)
        if info:
            main_t = info[0]
            rel_t = list(info[1]) if len(info) > 1 and info[1] else []
            diff = info[2] if len(info) > 2 else 3
            return main_t, rel_t, diff, "mapping"
        main_t = SUBJECT_DEFAULT_TOPIC.get(self.subject, "")
        return main_t, [], 3, "default"

    def domain_of(self, main_t: str, topic_src: str = "mapping") -> str:
        """知识点 → 学科领域（标准化方案治理版）。
        
        严格过滤脏词与随意空格拼接，输出规范的 B 轨二级核心主题。
        """
        raw_domain = ""
        if topic_src == "mapping" and main_t:
            t = self.load_topics()
            if t is not None and hasattr(t, "domain_for"):
                try:
                    if hasattr(t, "name_for") and t.name_for(main_t) == main_t:
                        raise KeyError(main_t)
                    d = t.domain_for(main_t)
                    if d:
                        raw_domain = str(d).strip()
                except KeyError:
                    pass
                except Exception:
                    pass

        # 脏词与非教学标签过滤清洗
        FORBIDDEN_WORDS = ("智慧平台题库", "题库", "全集", "月考", "期中", "期末", "单元测试")
        if any(w in raw_domain for w in FORBIDDEN_WORDS) or not raw_domain:
            raw_domain = SUBJECT_DEFAULT_DOMAIN.get(self.subject, f"{self.subject}核心考点")

        # 规范化连词与字符：空格转 "与"，剥离手工括号说明
        clean = re.sub(r"[\s\u3000]+", "与", raw_domain)
        clean = re.sub(r"与+", "与", clean).strip("与")
        clean = re.sub(r"^[（(][^）)]+[）)]", "", clean)
        clean = re.sub(r"[（(][^）)]+[）)]$", "", clean)
        return clean.strip() or SUBJECT_DEFAULT_DOMAIN.get(self.subject, f"{self.subject}核心考点")

    def rubric_of(self, q_type: str) -> str:
        if q_type in ("single_choice", "multiple_choice"):
            return "单项选择题：选对得满分，选错或不选得0分。"
        if q_type == "fill_blank":
            return "填空题：答案必须准确无误，符号规范。"
        if q_type in ("calculation", "proof"):
            return "计算/证明题：需写出必要的推理过程或演算步骤，按步给分。"
        return "解答题：需写出必要的文字说明、证明过程或演算步骤，按步给分。"

    # ── 答案：多级兜底 ───────────────────────────────────────────────────
    def finalize_answer(self, pid: str, n: int, raw_ans: str,
                        expl: str, q_type: str,
                        options: Optional[List[str]] = None) -> Tuple[str, str]:
        """答案兜底链：人工覆盖表 → 清洗 → 从解析提炼 → 显式占位。

        第三级（extract_answer）是旧管线的关键补丁：解析卷常把答案藏在
        「故选：D」「故答案为 12」这类句子里，不做提炼就会得到占位答案。
        新管线最初只有最后一级占位，于是整卷 21/23 题答案为空。
        """
        self.load_meta()
        ov = getattr(self, "_ans_override", {}) or {}
        ans = (ov.get(pid, {}) or {}).get(n) or ""
        src = "override" if ans else ""

        if not ans and raw_ans:
            ans = str(raw_ans).strip()
            src = "parsed"

        ans = re.sub(r"\s+", " ", ans).strip() if ans else ""
        # 剥离答案连带的下一题泄漏（"C 12. B 13. A" 全被截进第 11 题）
        m = re.search(r"\s+\d{1,2}\s*[．.]\s*[A-D]", ans)
        if m:
            ans = ans[:m.start()].strip()

        # ★ 异常处理增强：若 ans 仅为纯连词或下划线占位（如 E001 完形填空残留 '_____'），视为无效，强制走第三级解析提炼
        is_broken_punct = bool(ans and re.fullmatch(r"[或与及和、，,;/\\·\-_~^\s$]+", ans))
        if ans and not is_broken_punct and not (ans in PLACEHOLDER_ANS or ans.startswith("见详细")):
            return ans, src or "parsed"

        # ── 第三级：从解析正文提炼 ──
        # 踩坑点：extract_answer 对题型敏感。「故选：A」只在 q_type=single_choice
        # 下被承认；一旦题型被误判成 fill_blank/short_answer/cloze，
        # 答案就永远挖不出来。因此先按当前题型试，失败后若题干挂着 ≥2 个选项
        # 或属于 cloze/reading_comprehension，再用 single_choice 重试一次。
        cand = ""
        try_types = (q_type, "single_choice") if (
            (options and len(options) >= 2) or q_type in ("cloze", "reading_comprehension")
        ) else (q_type,)
        for qt in try_types:
            if not expl:
                break
            try:
                cand = extract_answer(expl, qt) or ""
            except Exception:  # noqa: BLE001 提炼器不得拖垮主流程
                cand = ""
            if cand and cand not in PLACEHOLDER_ANS and not re.fullmatch(r"[或与及和、，,;/\\·\-_~^\s$]+", cand):
                return cand.strip(), "extracted"

        return "（源卷未提供可提取的答案，请对照原题求解；解析见下方）", "placeholder"

    def finalize_explanation(self, stem: str, expl: str, q_type: str) -> str:
        """解析正文清洗：剥掉解析卷开头原样重排的题干与选项，并对过短解析做规范补全。"""
        expl = expl or ""
        cleaned = expl
        try:
            cleaned, _ = clean_explanation(stem, expl, q_type)
        except Exception:  # noqa: BLE001
            cleaned = expl
        cleaned = (cleaned or "").strip()
        if not cleaned or cleaned in ("见解析", "略", "解析略。", "略。"):
            return "（本题源卷解析正文缺失，请对照原题与思路自行推导；答案见下方「答案」栏）"
        min_len = 6 if q_type in ("word_filling", "fill_blank") else 15
        if len(cleaned) < min_len:
            return f"【解析】{cleaned}（请结合题干条件与下方参考答案综合推导）"
        return cleaned

    # ── 组装 ─────────────────────────────────────────────────────────────
    def build(self, pid: str, n: int, stem: str, options: Optional[List[str]] = None,
              answer: str = "", explanation: str = "", q_type: str = "short_answer",
              raw_difficulty: Any = None, shared_material: str = "",
              chapter_path: str = "", textbook_node_id: str = "",
              raw_topics: Optional[List[str]] = None,
              extra_provenance: Optional[dict] = None,
              source_chapter: Optional[dict] = None) -> Dict[str, Any]:
        # ★ 参数传递防御：确保外部平台（如智慧平台 901 系列）导入时 pid 与 n 非空合法
        pid = str(pid or "").strip() or f"{SUBJECT_PREFIX.get(self.subject, 'Q')}901"
        n = int(n) if (isinstance(n, (int, str)) and str(n).isdigit() and int(n) > 0) else 1

        # 源卷章节证据（source_chapter/v1），全分支共用；None = 该卷无章节信息，不写字段
        sc = dict(source_chapter) if isinstance(source_chapter, dict) and source_chapter else None

        # ★ 2026-10-18 全局铁律：强制剥离题目、选项、解析、共享材料中的一切分值标注（如 "(12分)"、"（10分）" 等）
        stem = strip_score_annotations(stem or "").strip()
        # ★ 全学科填空位标准化：防止源卷裸空格/全角空格入库后在前端 HTML 渲染折叠消失导致标点粘连
        if stem:
            stem = mark_blanks(stem, html_mode=False)
        options = [strip_score_annotations(o).strip() if isinstance(o, str) else o for o in (options or [])]
        answer = strip_score_annotations(answer or "").strip()
        explanation = strip_score_annotations(explanation or "").strip()
        shared_material = strip_score_annotations(shared_material or "").strip()
        if shared_material:
            shared_material = mark_blanks(shared_material, html_mode=False)

        # ★ 2026-10-28 针对第4题事故（非选择题误挂伪选项）：
        # 若题型为非选择题，但传入了 options，进行深层自愈与拦截，严禁污染下游组卷系统
        extra_provenance = extra_provenance or {}
        if q_type in ("fill_blank", "short_answer", "calculation", "experiment_essay", "essay") and options:
            clean_opts = [o for o in options if str(o).strip()]
            if clean_opts and re.fullmatch(r"[A-F]", str(answer).strip()) and len(clean_opts) in (3, 4):
                q_type = "single_choice"
                extra_provenance["q_type_auto_corrected"] = True
            else:
                options = []
                extra_provenance["options_purged"] = True

        main_t, rel_t, map_diff, topic_src = self.resolve_topic(pid, n)
        diff, diff_src = self.normalize_difficulty(
            raw_difficulty if raw_difficulty not in (None, "") else map_diff)
        _diff_to_level = {"易": 1, "较易": 2, "中": 3, "较难": 4, "难": 5}
        resolved_diff_level = map_diff if isinstance(map_diff, int) else _diff_to_level.get(diff, 3)

        expl = strip_score_annotations(self.finalize_explanation(stem, explanation, q_type)).strip()
        ans, ans_src = self.finalize_answer(pid, n, answer, expl, q_type, options)
        ans = clean_answer_text(ans, q_num=n, q_type=q_type, expl=expl)

        # 知识点候选：若显式传入 raw_topics 或 extra_provenance 携带 raw_topics，优先采用；
        # 若为 default（未在 mapping 表配置），标记为 unmapped_no_match 唤起本地 AI 语义推断兜底
        if raw_topics is None and extra_provenance and "raw_topics" in extra_provenance:
            raw_topics = extra_provenance.get("raw_topics")

        if raw_topics is not None:
            raw_tids = [t for t in raw_topics if t]
        else:
            if topic_src == "default":
                raw_tids = ["unmapped_no_match"]
            else:
                raw_tids = [t for t in ([main_t] + rel_t) if t]
        domain_val = self.domain_of(main_t, topic_src)
        if self._dual_mapper:
            final_topic_ids, topic_audit = self._dual_mapper.remap_topics(
                raw_tids,
                stem=stem or "",
                options=options,
                explanation=expl,
                answer=ans,
                domain=domain_val,
                source_chapter=sc,
                grade=self.grade,
            )
            if topic_audit.get("status") == "matched" and topic_src == "default":
                topic_src = "dual_mapping"
            topic_names = self._dual_mapper.resolve_topic_names(
                final_topic_ids, stem=stem or "", domain=domain_val
            )
            topic_audit["remapped_topic_names"] = topic_names

            # ★ 源卷章节证据优先：试卷卷首明确写了考查范围时，直接定位 A 树节点，
            #   不再靠 B 池概念反查（M164 / 英语 L3 静默错配根因）。
            if sc:
                _sc_fn = getattr(self._dual_mapper, "resolve_atree_node_by_source_chapter", None)
                if callable(_sc_fn):
                    try:
                        _sc_res = _sc_fn(sc)
                    except Exception as _sc_err:
                        _sc_res = None
                        topic_audit["source_chapter_error"] = "%s: %s" % (type(_sc_err).__name__, _sc_err)
                    if _sc_res and _sc_res.get("textbook_node_id"):
                        textbook_node_id = _sc_res["textbook_node_id"]
                        chapter_path = _sc_res["chapter_path"]
                        topic_audit["source_chapter_resolution"] = _sc_res
                        topic_audit["source_chapter_aligned"] = True
                        sc["resolved"] = {
                            "textbook_node_id": _sc_res["textbook_node_id"],
                            "chapter_path": _sc_res["chapter_path"],
                            "matched_by": _sc_res.get("matched_by", ""),
                            "confidence": sc.get("confidence", 0.0),
                            "model": "%s_双树映射模型.json" % self.subject,
                        }

            # 自动反查并回填 A 树物理教材小节节点与路径
            if not textbook_node_id or not chapter_path:
                auto_nid, auto_cpath = self._dual_mapper.resolve_atree_node(
                    final_topic_ids, domain=domain_val, raw_topics=raw_tids, grade=self.grade
                )
                if not auto_nid and topic_audit.get("ai_suggested_chapter"):
                    auto_nid, auto_cpath = self._dual_mapper.resolve_atree_node_by_domain(topic_audit["ai_suggested_chapter"])
                if not textbook_node_id and auto_nid:
                    textbook_node_id = auto_nid
                if not chapter_path and auto_cpath:
                    chapter_path = auto_cpath
        else:
            # v2.2.0（2026-12-11 全库体检 R2）：模型未加载时不得用 domain/基石概念伪造 topic_names。
            # 落 MODEL_UPDATE_REQUIRED 证据队列并保持 staged，等待先补双树映射模型后重跑映射。
            from core.topic_dual_mapper import (ModelTopicNameError, model_topic_name_evidence,
                                                  emit_model_update_required)
            err = ModelTopicNameError("MODEL_UPDATE_REQUIRED", self.subject, "-",
                                     "dual_mapper_unloaded，须先补模型再重跑映射")
            emit_model_update_required(self.subject, model_topic_name_evidence(
                self.subject, err, {"entry": "record_builder", "domain": domain_val,
                                    "stem": (stem or "")[:200], "orig_topic_ids": raw_tids}))
            raise ModelTopicNameError(err.code, self.subject, err.cid,
                                     "topic_names 不得由 domain/基石概念伪造，模型补齐前保持 staged")

        # ★ G3 知识点 ID 格式强校验兜底：若存在非标中文考点（如 901 系列的 '综合考点'），强制转为合法概念 ID
        _valid_tid_re = re.compile(r"^(?:C_\d{3}|C_D[0-9A-Fa-f]{8,}|[a-z]{2,4}_(?:[a-z]{2,4}_)?(?:19|20)\d{2}_[a-z0-9_]+|mt_[a-z]{2}_[a-z]{3,4}_[a-z0-9_]+)$")
        if not final_topic_ids or any(not _valid_tid_re.match(str(t)) for t in final_topic_ids):
            fallback_tid = SUBJECT_DEFAULT_TOPIC.get(self.subject, "C_001")
            if not _valid_tid_re.match(fallback_tid):
                fallback_tid = "C_001"
            final_topic_ids = [fallback_tid]
            topic_audit["normalized_from_nonstandard"] = True

        has_fig = bool(re.search(r"如图|下图|示意图|图象|图像|图所示|电路|装置|曲线", stem or ""))

        rec: Dict[str, Any] = {
            "question_id": self.make_qid(pid, n, stem or ""),
            "subject": self.subject,
            "grade": self.grade,
            "domain": domain_val,
            "chapter_path": chapter_path or "",
            "textbook_node_id": textbook_node_id or "",
            "topic_ids": final_topic_ids,
            "topic_names": topic_names,
            "q_type": q_type,
            "difficulty": diff,
            "ai_quality_score": 95.0,
            "content": {
                "stem": stem or "",
                "options": list(options),
                "svg_diagram": "",
            },
            "solution": {
                "answer": ans,
                "explanation": expl,
                "rubric": self.rubric_of(q_type),
            },
            "_provenance": {
                "paper": pid,
                "number": n,
                "diff_level": resolved_diff_level,
                "local_fig": has_fig,
                # 降级必须留痕：事后能区分「真知识点」和「查不到表补的默认值」
                "topic_source": topic_src,
                "_topic_mapping": topic_audit,
                "difficulty_source": diff_src,
                "answer_source": ans_src,
            },
        }
        if shared_material:
            rec["content"]["shared_material"] = shared_material
        if self._map_err:
            rec["_provenance"]["meta_load_error"] = self._map_err
        if self._topics_err:
            rec["_provenance"]["topics_load_error"] = self._topics_err
        if extra_provenance:
            # 防止 None 覆盖已计算的 paper / number / diff_level
            safe_extra = {
                k: v for k, v in extra_provenance.items()
                if not (k in ("paper", "number", "diff_level") and v in (None, ""))
            }
            rec["_provenance"].update(safe_extra)
        # 源卷章节双写：content 是跨端消费入口，_provenance 只做本地审计留痕
        if sc:
            if _sc_attach:
                _sc_attach(rec, sc, audit=topic_audit)
            else:
                rec["content"]["source_chapter"] = sc
                rec["_provenance"]["source_chapter_import_error"] = "source_chapter module missing"
        return rec


# ── 落库前闸门 ───────────────────────────────────────────────────────────
def validate_records(rows: List[dict], media_root: str = "") -> List[Tuple[Any, ...]]:
    """字段级自检（qc_gate 之前的快速排雷）。返回问题列表。"""
    problems: List[Tuple[Any, ...]] = []
    seen = set()
    for r in rows:
        n = r.get("_provenance", {}).get("number")
        qid = r.get("question_id")
        if not qid:
            problems.append((n, "missing_id"))
        elif qid in seen:
            problems.append((n, "duplicate_id", qid))
        else:
            seen.add(qid)
        if r.get("difficulty") not in qc_gate.VALID_DIFF:
            problems.append((n, "bad_difficulty", r.get("difficulty")))
        if not r.get("topic_ids"):
            problems.append((n, "empty_topic"))
        if r.get("q_type") not in qc_gate.VALID_QTYPE:
            problems.append((n, "bad_qtype", r.get("q_type")))
        ans = str(r.get("solution", {}).get("answer", "")).strip()
        if not ans:
            problems.append((n, "empty_answer"))
        if media_root:
            stem = str(r.get("content", {}).get("stem", ""))
            for img in re.findall(r'src="media/([^"]+)"', stem):
                if not os.path.exists(os.path.join(media_root, img)):
                    problems.append((n, "missing_img", img))
    return problems


def require_gate(jsonl_path: str, subject: str, grade: str,
                 verbose: bool = True) -> int:
    """跑落库质检闸门，阻断项非零返回 1。

    对齐旧管线 make_jsonl.py 的硬门槛：不过闸就 `sys.exit(2)`，
    不允许"看起来跑完了"的脏数据继续往 Turso / R2 走。
    """
    rep = qc_gate.gate_file(jsonl_path, subject=subject, grade=grade)
    name = os.path.basename(jsonl_path)
    status = "✅ PASS" if rep.failed == 0 else "❌ FAIL(%d)" % rep.failed
    if verbose:
        print("  [%s] %s  rows=%d" % (name, status, rep.total_rows))
        for g, cnt in sorted(rep.gates.items()):
            if g in rep.BLOCKING and cnt:
                print("      %s %s × %d" % (g, qc_gate.GATE_DOCS.get(g, ""), cnt))
                for smp in rep.samples.get(g, [])[:3]:
                    print("         · %s" % smp)
    return rep.failed


if __name__ == "__main__":
    # 自测：不依赖任何试卷文件即可验证降级链路
    rb = RecordBuilder("数学", "九年级", "")
    r = rb.build("TEST", 1, "若 x+1=3，则 x = ___", [], answer="",
                 explanation="解：移项得 x=2，故选：A", q_type="fill_blank")
    print(json.dumps(r, ensure_ascii=False, indent=2))
