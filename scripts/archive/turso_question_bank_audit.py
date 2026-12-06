# -*- coding: utf-8 -*-
"""
scripts/turso_question_bank_audit.py - Turso 题库全量质量体检与合规性筛查工具
=============================================================================
全面排查 Turso questions 表中全量试题在：
1. 题干表述清晰度 (G8 题干退化/阅读材料丢失, G8 零分值残留, G1 题干公式/数值截断, G4.1 图注残留)
2. 答案与解析准确性 (G1 答案空/占位/纯连词, G2 解析空/过短/占位, G7 单选答案非字母, G12 整节答案键/跨题污染/答案解析冲突)
3. 分类标签规范 (G5 难度5档, G7 题型合规与非客观题零options, G3 知识点ID规范, G3.1 概念短名非空且<=16字, G13 章节无箭头/domain无脏词)
4. 格式完整性 (G9/G4 本地相对路径media残留, G4 WMF/EMF裸图, G4.2 题干丢图, G4.5 解析丢图, G7 选择题非4选项)

输出结构化体检矩阵与详细违规清单（含题号/违规闸门/问题详情/整改建议）。
=============================================================================
"""

from __future__ import annotations

import os
import sys
import json
import re
import time
from collections import defaultdict, Counter
from typing import Dict, List, Any, Tuple, Optional

PROJECT_ROOT = r"D:\zy\project\testbatch"
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import core.turso_writer as tw
import qc_gate
from core.score_cleaner import has_score_annotation

# 白名单与常量
VALID_DIFF = ("易", "较易", "中", "较难", "难")
VALID_QTYPE = (
    "single_choice", "multiple_choice", "fill_blank", "short_answer",
    "calculation", "proof", "experiment_essay", "essay", "cloze",
    "reading_comprehension", "listening", "word_filling"
)
CHOICE_TYPES = ("single_choice", "multiple_choice", "cloze", "reading_comprehension")
NON_CHOICE_TYPES = ("fill_blank", "short_answer", "calculation", "proof", "experiment_essay", "essay", "word_filling")

PLACEHOLDER_ANSWERS = {
    "见解析", "略", "解析略。", "无", "见详细解析", "见详细解答过程",
    "见详细答案", "见详细参考答案", "见答案", "见解答", "见解析图", "（见下方解析）",
    "（见详细解析）", "见详细参考答案与范文", "略。"
}

FORBIDDEN_DOMAIN_WORDS = ("智慧平台题库", "全集", "月考", "期中", "期末", "模拟卷", "真题精选")

STEM_FORMULA_LEAK = re.compile(
    r"(?:面积|体积|距离|速度|长度|相距|质量|密度|功率|压强|电压|电流|电阻|时间)"
    r"(?:为|是|等于)\s*(?:cm²|m²|cm³|m³|cm|km|min|kg|Pa|kW|°C|℃|度|°|元)(?![A-Za-z0-9])"
)
BLANK_SLOT = re.compile(r"　|＿|__|[\s]{2,}")


def check_question_record(rec: dict) -> List[Dict[str, Any]]:
    """对单条在线试题执行 QC 闸门体检，返回违规列表。"""
    violations = []
    qid = rec.get("id") or "UNKNOWN_ID"
    subj = rec.get("subject") or "未知学科"
    qtype = rec.get("q_type") or "未知题型"
    diff = rec.get("difficulty")
    domain = rec.get("domain") or ""
    c_path = rec.get("chapter_path") or ""
    t_node = rec.get("textbook_node_id") or ""
    
    # 1. content 与 solution 反序列化校验
    content_raw = rec.get("content")
    solution_raw = rec.get("solution")
    
    content = {}
    solution = {}
    if isinstance(content_raw, str):
        try:
            content = json.loads(content_raw)
        except Exception as e:
            violations.append({
                "gate": "G9",
                "dim": "格式完整性",
                "desc": f"content 字段 JSON 反序列化失败: {e}",
                "advice": "修复 content 字符串中未转义的控制字符或引号，重新格式化为标准 JSON"
            })
    elif isinstance(content_raw, dict):
        content = content_raw
    else:
        violations.append({
            "gate": "G9",
            "dim": "格式完整性",
            "desc": "content 字段非 JSON 字符串或 dict 类型",
            "advice": "确保 content 字段为序列化后的标准 JSON 字符串"
        })

    if isinstance(solution_raw, str):
        try:
            solution = json.loads(solution_raw)
        except Exception as e:
            violations.append({
                "gate": "G9",
                "dim": "格式完整性",
                "desc": f"solution 字段 JSON 反序列化失败: {e}",
                "advice": "修复 solution 字符串中未转义的控制字符或引号，重新格式化为标准 JSON"
            })
    elif isinstance(solution_raw, dict):
        solution = solution_raw
    else:
        violations.append({
            "gate": "G9",
            "dim": "格式完整性",
            "desc": "solution 字段非 JSON 字符串或 dict 类型",
            "advice": "确保 solution 字段为序列化后的标准 JSON 字符串"
        })

    stem = str(content.get("stem") or "")
    stem_text = qc_gate._visible_text(stem).strip()
    options = content.get("options") or []
    svg_diagram = content.get("svg_diagram")
    shared_mat = content.get("shared_material") or content.get("shared_passage") or ""
    
    ans = str(solution.get("answer") or "").strip()
    expl = str(solution.get("explanation") or "").strip()

    # ──────────────────────────────────────────────────────────
    # 维度一：题干表述清晰度 (G8, G1, G4.1)
    # ──────────────────────────────────────────────────────────
    # 1.1 题干退化/空
    if not stem_text:
        if not (shared_mat if isinstance(shared_mat, str) else " ".join(map(str, shared_mat))).strip():
            violations.append({
                "gate": "G8",
                "dim": "题干清晰度",
                "desc": "题干正文为空且无 shared_material（题目正文完全缺失）",
                "advice": "从源卷对应题目中补齐题干描述，或将篇章阅读材料挂载至 shared_material"
            })
    elif len(stem_text) < 5 and not shared_mat:
        violations.append({
            "gate": "G8",
            "dim": "题干清晰度",
            "desc": f"题干文本严重退化过短（仅 {len(stem_text)} 字符: {stem_text!r}）",
            "advice": "核实原卷是否发生切题断裂，从源卷补齐完整题干内容"
        })
    elif qc_gate.OPT_TAIL_ONLY.match(stem_text):
        violations.append({
            "gate": "G8",
            "dim": "题干清晰度",
            "desc": f"题干退化为单个选项字母 {stem_text!r}（选项行被误提取为题干）",
            "advice": "修复切题器题号与选项正则，重新提取题干正文并挂载对应选项"
        })

    # 1.2 阅读短文误吞丢弃
    if re.search(r"阅读(?:下面|下列)的?(?:科普)?(?:短文|材料|文段)[^。\n]*[。：:]\s*\n\s*(?:<img[^>]+>\s*\n\s*)*[（(]\s*1\s*[）)]", stem):
        if not (shared_mat if isinstance(shared_mat, str) else " ".join(map(str, shared_mat))).strip():
            violations.append({
                "gate": "G8",
                "dim": "题干清晰度",
                "desc": "阅读题题干缺失短文正文（导语后直接跳至 (1) 小问，短文被误吞）",
                "advice": "从源卷中抽取阅读材料并挂载至 shared_material，避免导语与小问悬空"
            })

    # 1.3 题干/选项/解析/答案 零分值残留 (Zero Score Annotations)
    for field_name, val in [("题干", stem), ("答案", ans), ("解析", expl)] + [(f"选项{idx}", str(o)) for idx, o in enumerate(options)]:
        sc = has_score_annotation(val)
        if sc:
            violations.append({
                "gate": "G8",
                "dim": "题干清晰度",
                "desc": f"{field_name}中残留未清洗的分值标注: {sc!r}",
                "advice": "使用 strip_score_annotations 剥离中英文括号分值标注，保持正文纯净"
            })
            break

    # 1.4 题干公式/数值丢失 (裸单位截断)
    m_leak = STEM_FORMULA_LEAK.search(stem_text)
    if m_leak and not BLANK_SLOT.search(m_leak.group(0)):
        violations.append({
            "gate": "G1",
            "dim": "题干清晰度",
            "desc": f"题干疑似丢失数值或公式（出现裸单位无前置数值: {m_leak.group(0)!r}）",
            "advice": "检查原卷 OMML/LaTeX 公式转换过程，恢复单位前丢失的数值或公式符号"
        })

    # 1.5 排版图注残留 (第N题图)
    parts_to_check = [("题干", stem_text), ("答案", qc_gate._visible_text(ans)), ("解析", qc_gate._visible_text(expl))]
    for lbl, txt in parts_to_check:
        for rx in qc_gate.CAPTION_JUNK_ITEMS:
            m_junk = rx.search(txt)
            if m_junk:
                violations.append({
                    "gate": "G4.1",
                    "dim": "题干清晰度",
                    "desc": f"{lbl}中残留排版图注文本: {m_junk.group(0)!r}",
                    "advice": "使用 STEM_FIX 清洗题干或解析中的合并排版图注，防止多余文字混入正文"
                })
                break

    # 1.6 KaTeX / LaTeX 单数美元未闭合
    dollar_count = stem.count("$")
    if dollar_count % 2 != 0:
        violations.append({
            "gate": "G8",
            "dim": "题干清晰度",
            "desc": f"题干中包含未闭合的 LaTeX 公式定界符（$ 出现 {dollar_count} 次，为奇数）",
            "advice": "检查题干公式，补齐配对的 $ 符号，防止前端 KaTeX 渲染引擎语法解析崩溃"
        })

    # ──────────────────────────────────────────────────────────
    # 维度二：答案与解析准确性 (G1, G2, G7, G12)
    # ──────────────────────────────────────────────────────────
    # 2.1 答案为空或占位
    raw_ans = re.sub(r"[\s$]", "", ans)
    is_broken_conjunction = bool(re.fullmatch(r"[或与及和、，,;/\\·\-_~^]+", raw_ans))
    if not ans or ans in PLACEHOLDER_ANSWERS or is_broken_conjunction:
        if is_broken_conjunction:
            violations.append({
                "gate": "G1",
                "dim": "答案准确性",
                "desc": f"答案残缺为纯连词或标点符号: {ans!r}",
                "advice": "从源卷解析或标准答案中回填被误吞的实词或选项，严禁输出破碎连词"
            })
        else:
            violations.append({
                "gate": "G1",
                "dim": "答案准确性",
                "desc": f"答案为空或无效占位语: {ans!r}",
                "advice": "从源卷全解全析或答案表中提取真实答案，消灭'见解析'等空话"
            })

    # 2.2 解析为空或过短
    min_expl_len = 6 if qtype in ("fill_blank", "word_filling") else 15
    if not expl or expl in PLACEHOLDER_ANSWERS:
        violations.append({
            "gate": "G2",
            "dim": "解析准确性",
            "desc": f"解析为空或无效占位语: {expl[:30]!r}",
            "advice": "从全解全析版本补充完整解析推导过程，说明解题思路与考查逻辑"
        })
    elif len(expl) < min_expl_len:
        violations.append({
            "gate": "G2",
            "dim": "解析准确性",
            "desc": f"解析文本过短（{len(expl)} 字符 < {min_expl_len}）: {expl!r}",
            "advice": "扩充解析内容，提供完整的思路入口、关键步骤与结论说明"
        })

    # 2.3 单选答案必须为单个选项大写字母 A~F
    if qtype == "single_choice":
        if not re.fullmatch(r"[A-F]", ans):
            violations.append({
                "gate": "G7",
                "dim": "答案准确性",
                "desc": f"单选题答案非法: {ans[:40]!r}（单选题答案必须为单个字母 A-F，疑似混入长文解析）",
                "advice": "提炼单选题纯字母答案，将附带的长文本推导移入 explanation 解析字段"
            })

    # 2.4 G12 跨题答案污染、整节答案键或单选序列灌入
    ans_vis = re.sub(r"<[^>]+>", " ", ans).strip()
    if len(qc_gate._ANS_KEY_RUN.findall(ans_vis)) >= 2:
        violations.append({
            "gate": "G12",
            "dim": "答案准确性",
            "desc": f"答案包含整节/多题连续答案键（≥2 个题号+选项）: {ans_vis[:45]!r}",
            "advice": "使用 clean_answer_text 或按小题题号切分单题答案，消除整排答案键泄露"
        })
    elif len(re.findall(r"[（(]\d{1,2}[）)]\s*[A-D](?=[；;\s]|$)", ans_vis)) >= 5:
        violations.append({
            "gate": "G12",
            "dim": "答案准确性",
            "desc": f"答案包含连续编号单选答案序列（≥5 题，疑似卷末单选答案整段灌入末题）: {ans_vis[:45]!r}",
            "advice": "修复题答合一单卷分界线截断逻辑，将卷末答案序列正确对齐回填到各题"
        })

    # 2.5 客观单选答案与解析结论冲突
    if qtype == "single_choice" and len(options) >= 2 and len(ans) == 1 and ans in "ABCDEF":
        # 寻找解析末尾的结论
        m_concl = re.search(r"(?:故选|故答案为|因此选|故选[：:]|答案为)\s*[:：]?\s*([A-F])(?![A-Za-z0-9])", expl)
        if m_concl:
            expl_choice = m_concl.group(1).upper()
            if expl_choice != ans:
                violations.append({
                    "gate": "G12",
                    "dim": "答案准确性",
                    "desc": f"单选题答案与解析结论明确冲突（答案为 {ans!r}，但解析明确得出 {expl_choice!r}）",
                    "advice": "核实原题逻辑，统一修正 answer 与 explanation 的结论选项"
                })

    # ──────────────────────────────────────────────────────────
    # 维度三：分类标签规范 (G5, G7, G3, G3.1, G13)
    # ──────────────────────────────────────────────────────────
    # 3.1 难度 5 档
    if diff not in VALID_DIFF:
        violations.append({
            "gate": "G5",
            "dim": "标签规范",
            "desc": f"难度值非法: {diff!r}（必须为标准5档: 易/较易/中/较难/难）",
            "advice": "使用 RecordBuilder.normalize_difficulty 归一化为标准5档枚举"
        })

    # 3.2 题型合规
    if qtype not in VALID_QTYPE:
        violations.append({
            "gate": "G7",
            "dim": "标签规范",
            "desc": f"题型名称非法: {qtype!r}（不在系统白名单题型中）",
            "advice": f"映射至系统合法题型枚举: {VALID_QTYPE}"
        })

    # 3.3 非客观题零 options 铁律 (2026-10-28 多菲立)
    if qtype in NON_CHOICE_TYPES and len(options) > 0:
        violations.append({
            "gate": "G7",
            "dim": "标签规范",
            "desc": f"非客观题（{qtype}）options 列表非空（包含 {len(options)} 个选项），违反非客观题零 options 铁律",
            "advice": "将非客观大题小问中的选择项保留在 stem 题干正文中，并将 options 严格置为空列表 []"
        })

    # 3.4 知识点 ID 规范
    topic_ids_raw = rec.get("topic_ids")
    tids = []
    if isinstance(topic_ids_raw, str):
        try:
            tids = json.loads(topic_ids_raw) if topic_ids_raw.startswith("[") else [topic_ids_raw]
        except Exception:
            tids = [topic_ids_raw]
    elif isinstance(topic_ids_raw, list):
        tids = topic_ids_raw

    if not tids or (len(tids) == 1 and not tids[0]):
        violations.append({
            "gate": "G3",
            "dim": "标签规范",
            "desc": "topic_ids 为空或无有效知识点挂载",
            "advice": "通过双树映射模型或关键词匹配挂载对应的标准原子概念 C_xxx 或教材节点"
        })
    else:
        for tid in tids:
            tid_s = str(tid).strip()
            if "UNMAPPED" in tid_s or "UNKNOWN" in tid_s or not tid_s:
                violations.append({
                    "gate": "G3",
                    "dim": "标签规范",
                    "desc": f"知识点 ID 包含未映射占位标记: {tid_s!r}",
                    "advice": "通过 TopicDualMapper 对齐为原子概念池标准 ID（如 C_001~C_xxx）"
                })
                break
            elif not re.match(r"^C_\d{3}$", tid_s) and \
                 not re.match(r"^[a-z]{2,4}_(?:[a-z]{2,4}_)?(19|20)\d{2}_[a-z0-9]+", tid_s) and \
                 not re.match(r"^mt_[a-z]{2}_[a-z]{3,4}_[a-z0-9]+", tid_s) and \
                 not re.match(r"^T_SEC_\d{2}_\d{2}", tid_s):
                violations.append({
                    "gate": "G3",
                    "dim": "标签规范",
                    "desc": f"知识点 ID 命名格式异常: {tid_s!r}",
                    "advice": "转换对齐为大一统原子概念 ID（C_xxx）或标准教材微节点编码"
                })
                break

    # 3.5 概念中文短名规范 (topic_names)
    topic_names_raw = rec.get("topic_names")
    tnames = []
    if isinstance(topic_names_raw, str):
        try:
            tnames = json.loads(topic_names_raw) if topic_names_raw.startswith("[") else [topic_names_raw]
        except Exception:
            tnames = [topic_names_raw]
    elif isinstance(topic_names_raw, list):
        tnames = topic_names_raw

    if not tnames or (len(tnames) == 1 and not tnames[0]):
        violations.append({
            "gate": "G3.1",
            "dim": "标签规范",
            "desc": "topic_names 中文短名为空或未挂载",
            "advice": "调用 TopicDualMapper.resolve_topic_names 前置固化概念中文名，避免前端 C_xxx 闪烁"
        })
    else:
        for tn in tnames:
            tn_s = str(tn).strip()
            if not tn_s:
                violations.append({
                    "gate": "G3.1",
                    "dim": "标签规范",
                    "desc": "topic_names 包含空白项",
                    "advice": "移除 topic_names 中的空白空值项"
                })
                break
            if len(tn_s) > 16:
                violations.append({
                    "gate": "G3.1",
                    "dim": "标签规范",
                    "desc": f"topic_names 概念名称超长 ({len(tn_s)} 字 > 16 字限制): {tn_s[:25]!r}",
                    "advice": "剥离认知层级或修饰词，将概念名称收敛至 4~12 字的核心概念短语"
                })
                break

    # 3.6 章节路径与领域脏词规范 (G13)
    if not c_path:
        violations.append({
            "gate": "G13",
            "dim": "标签规范",
            "desc": "chapter_path 为空（缺失教材章节路径）",
            "advice": "依据试卷来源与双树模型回填标准教材章节路径（如 '初中_物理_人教版 / 第十五章 / ...'）"
        })
    elif ">" in c_path or "＞" in c_path:
        violations.append({
            "gate": "G13",
            "dim": "标签规范",
            "desc": f"chapter_path 包含非标准箭头符号（> / ＞）: {c_path!r}",
            "advice": "统一将箭头符号替换为标准斜杠分隔符 ' / '"
        })

    for fw in FORBIDDEN_DOMAIN_WORDS:
        if fw in domain:
            violations.append({
                "gate": "G13",
                "dim": "标签规范",
                "desc": f"domain 包含非教学脏词: {fw!r}（位于 '{domain}'）",
                "advice": "将采集来源移入 _provenance，将 domain 修正为学科知识二级模块（如'力学'、'物质的化学变化'）"
            })
            break

    if re.search(r"[\s\u3000]{2,}", domain):
        violations.append({
            "gate": "G13",
            "dim": "标签规范",
            "desc": f"domain 包含异常连续空白字符: {domain!r}",
            "advice": "使用单个空格或连接符规范化 domain 字符串"
        })

    # ──────────────────────────────────────────────────────────
    # 维度四：格式与媒体完整性 (G9, G4, G4.2, G4.5, G7)
    # ──────────────────────────────────────────────────────────
    # 4.1 在线库本地相对路径残留与 WMF 裸图引用
    full_blob = json.dumps(content, ensure_ascii=False) + " " + json.dumps(solution, ensure_ascii=False)
    if 'src="media/' in full_blob or 'src="media_sol/' in full_blob or 'src="media_sol_hd/' in full_blob:
        violations.append({
            "gate": "G9",
            "dim": "格式完整性",
            "desc": "试题在线内容或解析中残留本地相对路径 (src=\"media/...)",
            "advice": "使用 push_turso_hub 将本地图片推送到 Cloudflare R2 并重写为 CDN 绝对直链"
        })
    if re.search(r'src="[^"]+\.(?:wmf|emf)"', full_blob, re.I):
        violations.append({
            "gate": "G4",
            "dim": "格式完整性",
            "desc": "试题中直接引用了未经光栅化转码的裸 WMF/EMF 矢量图",
            "advice": "使用 convert_wmf_to_png.py 将 WMF/EMF 转换为高清晰度 PNG 并更新引用"
        })

    # 4.2 丢图漏检反向拦截 (G4.2)
    has_img = bool(qc_gate.IMG_TAG.search(stem)) or bool(qc_gate.IMG_TAG.findall(" ".join(str(o) for o in options)))
    if isinstance(svg_diagram, list):
        has_img = has_img or any(str(x).strip() for x in svg_diagram)
    elif isinstance(svg_diagram, str):
        has_img = has_img or bool(svg_diagram.strip())
    if shared_mat and qc_gate.IMG_TAG.search(shared_mat if isinstance(shared_mat, str) else " ".join(map(str, shared_mat))):
        has_img = True

    if not has_img:
        strict_kw = qc_gate.FIG_STRICT.get(subj, qc_gate.FIG_STRICT_DEFAULT)
        hits = [k for k in strict_kw if (k.lower() in stem_text.lower() if k.isascii() else k in stem_text)]
        if hits and not any(k in stem_text for k in qc_gate.SELF_DRAW_KW):
            # 排除纯文字作品词（如地图/漫画/图书等）
            concept_kw = qc_gate.FIG_CONCEPT.get(subj, qc_gate.FIG_CONCEPT_DEFAULT)
            concept_hits = [k for k in concept_kw if (k.lower() in stem_text.lower() if k.isascii() else k in stem_text)]
            is_exempt = False
            if concept_hits and concept_hits[0] not in ("图象", "图像", "曲线图", "关系图", "变化图", "轨迹图", "图表"):
                if any(t in stem_text for t in qc_gate.TEXT_ONLY_KW) and not re.search(r"如图所示|下图所示", stem_text):
                    is_exempt = True
            if not is_exempt:
                violations.append({
                    "gate": "G4.2",
                    "dim": "格式完整性",
                    "desc": f"题干包含显式看图提法 {hits[0]!r} 但题目中无任何配图（非自画作图题，存在丢图缺陷）",
                    "advice": "核查原卷 media 目录补全对应配图，若原卷真实缺图则执行硬性淘汰下架"
                })

    # 4.3 解析丢图反向拦截 (G4.5)
    has_sol_img = bool(qc_gate.IMG_TAG.search(expl) or qc_gate.IMG_TAG.search(ans))
    m_raw = qc_gate.RAW_IMG_FILE_PAT.search(expl) or qc_gate.RAW_IMG_FILE_PAT.search(ans)
    if m_raw and not has_sol_img:
        violations.append({
            "gate": "G4.5",
            "dim": "格式完整性",
            "desc": f"解析/答案中残留裸图片文件名 {m_raw.group(0)!r} 未解析为 <img> 标签",
            "advice": "在解析渲染器中将裸文件名格式化为标准 <img> 标签并上传对应图片"
        })
    elif not has_sol_img:
        for rx in qc_gate.SOL_FIG_STRICT:
            m_fig = rx.search(expl) or rx.search(ans)
            if m_fig:
                violations.append({
                    "gate": "G4.5",
                    "dim": "格式完整性",
                    "desc": f"解析/答案含强指示性看图提法 {m_fig.group(0)!r} 但无任何配图",
                    "advice": "从全解全析解析卷提取对应作图或解析插图，补齐 media_sol 配图"
                })
                break

    # 4.4 选择题选项数与重复字母前缀
    if qtype in ("single_choice", "multiple_choice"):
        if len(options) < 2:
            violations.append({
                "gate": "G7",
                "dim": "格式完整性",
                "desc": f"选择题选项数严重不足（仅 {len(options)} 个选项）",
                "advice": "检查选项切分正则与 Word 自动编号，从原卷补齐完整的 4 个选项"
            })
        elif len(options) != 4 and qtype == "single_choice":
            # 常见为3选项或5选项（若非英语听力3选1，应预警）
            if subj not in ("英语", "语文") or len(options) < 3:
                violations.append({
                    "gate": "G7",
                    "dim": "格式完整性",
                    "desc": f"单选题选项数不等于标准 4 项（当前为 {len(options)} 项）",
                    "advice": "核实原卷选项数量，剔除冗余碎片或补全缺失选项"
                })
        for o in options:
            if qc_gate.OPT_LETTER_DUP.match(str(o).strip()):
                violations.append({
                    "gate": "G7",
                    "dim": "格式完整性",
                    "desc": f"选项字母出现双重前缀重复: {str(o)[:25]!r}",
                    "advice": "清洗 split_options 逻辑，避免在拼接选项时重复注入 A．/B．前缀"
                })
                break

    return violations


def run_full_audit(limit_per_batch: int = 1000):
    print("=" * 80)
    print(" 🏥 启动 Turso 全量题库质量体检与合规性筛查")
    print("=" * 80)
    
    # 统计总数
    stat_rows = tw._exec("SELECT subject, COUNT(*) as cnt FROM questions GROUP BY subject ORDER BY cnt DESC")
    total_q = sum(r["cnt"] for r in stat_rows)
    print(f"📊 数据库全量试题总数: {total_q} 题")
    for r in stat_rows:
        print(f"   · {r['subject']}: {r['cnt']} 题")
    print("-" * 80)

    all_violations = []  # 存所有违规试题详细
    stats_by_gate = Counter()
    stats_by_dim = Counter()
    stats_by_subj = defaultdict(lambda: {"total": 0, "violated": 0, "pass": 0, "gates": Counter()})
    
    t_start = time.time()
    offset = 0
    batch_idx = 1
    
    while offset < total_q:
        batch_t0 = time.time()
        sql = f"""
        SELECT id, subject, grade, domain, q_type, difficulty, content, solution,
               topic_ids, topic_names, textbook_node_id, chapter_path, status
        FROM questions
        ORDER BY id
        LIMIT {limit_per_batch} OFFSET {offset}
        """
        rows = tw._exec(sql)
        if not rows:
            break
            
        print(f"⏳ 正在拉取并体检批次 [{batch_idx}] (条目: {offset+1} ~ {offset+len(rows)})...", end="", flush=True)
        
        for r in rows:
            subj = r.get("subject") or "未知"
            stats_by_subj[subj]["total"] += 1
            v_list = check_question_record(r)
            if v_list:
                stats_by_subj[subj]["violated"] += 1
                for v in v_list:
                    stats_by_gate[v["gate"]] += 1
                    stats_by_dim[v["dim"]] += 1
                    stats_by_subj[subj]["gates"][v["gate"]] += 1
                all_violations.append({
                    "id": r["id"],
                    "subject": subj,
                    "grade": r.get("grade") or "九年级",
                    "q_type": r.get("q_type"),
                    "domain": r.get("domain"),
                    "chapter_path": r.get("chapter_path"),
                    "difficulty": r.get("difficulty"),
                    "stem_snippet": qc_gate._visible_text(json.loads(r["content"]).get("stem") if isinstance(r["content"], str) and r["content"].startswith("{") else (r.get("content") or {}).get("stem", ""))[:55],
                    "violations": v_list
                })
            else:
                stats_by_subj[subj]["pass"] += 1
                
        print(f" 完成 (耗时 {time.time()-batch_t0:.2f}s, 当前累计违规题: {len(all_violations)})")
        offset += len(rows)
        batch_idx += 1

    total_time = time.time() - t_start
    total_violated = len(all_violations)
    total_passed = total_q - total_violated
    overall_pass_rate = (total_passed / total_q * 100) if total_q else 100.0

    print("=" * 80)
    print(f" 🏁 全量题库体检完成！总耗时: {total_time:.2f} 秒")
    print(f"    总题量: {total_q} 题 | 质检通过: {total_passed} 题 ({overall_pass_rate:.2f}%) | 违规试题: {total_violated} 题")
    print("=" * 80)

    # 导出全量违规数据至 JSON
    out_json = os.path.join(PROJECT_ROOT, "turso_audit_violations.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump({
            "audit_time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "total_questions": total_q,
            "total_passed": total_passed,
            "total_violated": total_violated,
            "pass_rate_pct": round(overall_pass_rate, 2),
            "gate_stats": dict(stats_by_gate),
            "dim_stats": dict(stats_by_dim),
            "subject_stats": {
                s: {
                    "total": d["total"],
                    "violated": d["violated"],
                    "pass": d["pass"],
                    "pass_rate": round(d["pass"] / d["total"] * 100, 2) if d["total"] else 100.0,
                    "gates": dict(d["gates"])
                } for s, d in stats_by_subj.items()
            },
            "violations": all_violations
        }, f, ensure_ascii=False, indent=2)
    print(f"💾 详细违规清单 JSON 已持久化落盘: {out_json}")

    return {
        "total_q": total_q,
        "total_passed": total_passed,
        "total_violated": total_violated,
        "pass_rate": overall_pass_rate,
        "stats_by_gate": stats_by_gate,
        "stats_by_dim": stats_by_dim,
        "stats_by_subj": stats_by_subj,
        "all_violations": all_violations,
    }


if __name__ == "__main__":
    run_full_audit()
