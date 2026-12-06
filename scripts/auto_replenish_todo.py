# -*- coding: utf-8 -*-
"""
试题源自动补充与严格去重服务
====================================================================
功能：
1. 触发补充机制：自动检测物理、化学、数学三个科目待办队列（todolist）是否耗尽（<= 阈值），
   耗尽时自动扫描本地路径 D:\\BaiduSyncdisk 下对应科目的文件夹，检索未处理试题并追加至 todolist。
2. 严格去重校验：
   - 路径查重（多源路径/规范化绝对路径比对）
   - 内容指纹查重（SHA-256 文本指纹防副本/改名重入）
   - 历史题库查重（题目级题干哈希防已入库题目重组卷）
   - 原卷/解析智能配对（防单边重入与版本重复）
3. 状态与边界管理：
   - 合法试题标记为「待入库」，缺失答案标记「无答案」，答题卡标记「答题卡(非题源)」
   - 目标路径不存在、无可用新试题等边界异常安全处理不崩溃
   - 修改前自动生成带时间戳备份文件（安全审计与可回滚）
   - 自动重新渲染更新对应科目的 Markdown 任务清单
   - 输出统一结构化执行日志，便于定时任务审计
====================================================================
"""

import os
import sys
import re
import json
import time
import zipfile
import hashlib
import shutil
import argparse
from datetime import datetime
from collections import defaultdict, Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed

# 尝试优先导入 lxml 获得更高解析性能，否则平滑降级至内置 xml.etree
try:
    from lxml import etree
    USE_LXML = True
except ImportError:
    import xml.etree.ElementTree as etree
    USE_LXML = False

# ============================
# 全局常量与配置
# ============================
__version__ = "2.3.0"  # 2026-12-03：补齐物理8/数学7/数学8分档与物理scan_root全景覆盖；修复detect_grade_from_path优先显式年级与选择性必修误入高一；缺失todo_json自动初始化
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOGS_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOGS_DIR, "auto_replenish.log")

SUBJECT_CONFIGS = {
    "物理": {
        "subject_name": "物理", "grade_label": "九年级", "grade_filter": "9",
        "work_dir": os.path.join(BASE_DIR, "work_phys9_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_phys9_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_phys9_scan", "物理9年级_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\物理",
        "id_prefix": "P",
        "ex_prefix": "PEX",
        "qb_dir": os.path.join(BASE_DIR, "work_phys9_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元试卷", "专项练习", "课时练习", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元试卷": "单元测试卷", "专项练习": "专项训练",
            "课时练习": "课时/随堂练习", "其他": "其他"
        }
    },
    "物理8": {
        "subject_name": "物理", "grade_label": "八年级", "grade_filter": "8",
        "work_dir": os.path.join(BASE_DIR, "work_phys8_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_phys8_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_phys8_scan", "物理8年级_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\物理",
        "id_prefix": "P8",
        "ex_prefix": "P8EX",
        "qb_dir": os.path.join(BASE_DIR, "work_phys8_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元试卷", "专项练习", "课时练习", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元试卷": "单元测试卷", "专项练习": "专项训练",
            "课时练习": "课时/随堂练习", "其他": "其他"
        }
    },
    "化学": {
        "subject_name": "化学", "grade_label": "九年级", "grade_filter": "9",
        "work_dir": os.path.join(BASE_DIR, "work_chem9_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_chem9_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_chem9_scan", "化学9年级_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\化学",
        "id_prefix": "C",
        "ex_prefix": "CEX",
        "qb_dir": os.path.join(BASE_DIR, "work_chem9_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元试卷", "课时练习", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元试卷": "单元测试卷", "课时练习": "课时/同步练习", "其他": "其他"
        }
    },
    "化学高一": {
        "subject_name": "化学", "grade_label": "高一", "grade_filter": "高一",
        "work_dir": os.path.join(BASE_DIR, "work_chem_g1_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_chem_g1_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_chem_g1_scan", "化学高一_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\化学",
        "id_prefix": "CG1",
        "ex_prefix": "CG1EX",
        "qb_dir": os.path.join(BASE_DIR, "work_chem_g1_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元试卷", "课时练习", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元试卷": "单元测试卷", "课时练习": "课时/同步练习", "其他": "其他"
        }
    },
    "化学高二": {
        "subject_name": "化学", "grade_label": "高二", "grade_filter": "高二",
        "work_dir": os.path.join(BASE_DIR, "work_chem_g2_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_chem_g2_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_chem_g2_scan", "化学高二_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\化学",
        "id_prefix": "CG2",
        "ex_prefix": "CG2EX",
        "qb_dir": os.path.join(BASE_DIR, "work_chem_g2_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元试卷", "课时练习", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元试卷": "单元测试卷", "课时练习": "课时/同步练习", "其他": "其他"
        }
    },
    "数学": {
        "subject_name": "数学", "grade_label": "九年级", "grade_filter": "9",
        "work_dir": os.path.join(BASE_DIR, "work_math9_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_math9_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_math9_scan", "数学9年级_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\数学",
        "id_prefix": "M",
        "ex_prefix": "MEX",
        "qb_dir": os.path.join(BASE_DIR, "work_math9_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元试卷", "专项练习", "课时练习", "赠送试卷", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元试卷": "单元测试卷", "专项练习": "专项拔高训练",
            "课时练习": "课时/同步练习", "赠送试卷": "赠送试卷（考点讲练与真题）", "其他": "其他"
        }
    },
    "数学8": {
        "subject_name": "数学", "grade_label": "八年级", "grade_filter": "8",
        "work_dir": os.path.join(BASE_DIR, "work_math8_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_math8_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_math8_scan", "数学8年级_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\数学",
        "id_prefix": "M8",
        "ex_prefix": "M8EX",
        "qb_dir": os.path.join(BASE_DIR, "work_math8_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元试卷", "专项练习", "课时练习", "赠送试卷", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元试卷": "单元测试卷", "专项练习": "专项拔高训练",
            "课时练习": "课时/同步练习", "赠送试卷": "赠送试卷（考点讲练与真题）", "其他": "其他"
        }
    },
    "数学7": {
        "subject_name": "数学", "grade_label": "七年级", "grade_filter": "7",
        "work_dir": os.path.join(BASE_DIR, "work_math7_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_math7_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_math7_scan", "数学7年级_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\数学",
        "id_prefix": "M7",
        "ex_prefix": "M7EX",
        "qb_dir": os.path.join(BASE_DIR, "work_math7_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元试卷", "专项练习", "课时练习", "赠送试卷", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元试卷": "单元测试卷", "专项练习": "专项拔高训练",
            "课时练习": "课时/同步练习", "赠送试卷": "赠送试卷（考点讲练与真题）", "其他": "其他"
        }
    },
    # ===== 语文：按年级拆分为 语文9 / 语文8 / 语文7 三个独立学科项 =====
    # 共享 scan_root=D:\BaiduSyncdisk\语文，通过 grade_filter 按路径识别年级，
    # 各自独立 work_dir / 任务清单 / 题库目录，互不串档。
    "语文9": {
        "subject_name": "语文", "grade_label": "九年级", "grade_filter": "9",
        "work_dir": os.path.join(BASE_DIR, "work_chn9_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_chn9_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_chn9_scan", "语文9年级_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\语文",
        "id_prefix": "CH", "ex_prefix": "CHEX",
        "qb_dir": os.path.join(BASE_DIR, "work_chn9_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元测试", "专项练习", "课时练习", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元测试": "单元测试卷", "专项练习": "专项训练", "课时练习": "课时/同步练习", "其他": "其他"
        }
    },
    "语文8": {
        "subject_name": "语文", "grade_label": "八年级", "grade_filter": "8",
        "work_dir": os.path.join(BASE_DIR, "work_chn8_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_chn8_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_chn8_scan", "语文8年级_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\语文",
        "id_prefix": "CH", "ex_prefix": "CHEX",
        "qb_dir": os.path.join(BASE_DIR, "work_chn8_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元测试", "专项练习", "课时练习", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元测试": "单元测试卷", "专项练习": "专项训练", "课时练习": "课时/同步练习", "其他": "其他"
        }
    },
    "语文7": {
        "subject_name": "语文", "grade_label": "七年级", "grade_filter": "7",
        "work_dir": os.path.join(BASE_DIR, "work_chn7_scan"),
        "todo_json": os.path.join(BASE_DIR, "work_chn7_scan", "todo_data.json"),
        "todo_md": os.path.join(BASE_DIR, "work_chn7_scan", "语文7年级_题库生成任务清单.md"),
        "scan_root": r"D:\BaiduSyncdisk\语文",
        "id_prefix": "CH", "ex_prefix": "CHEX",
        "qb_dir": os.path.join(BASE_DIR, "work_chn7_scan", "papers", "question_bank"),
        "cat_order": ["期末", "期中", "月考", "单元测试", "专项练习", "课时练习", "其他"],
        "cat_title": {
            "期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷",
            "单元测试": "单元测试卷", "专项练习": "专项训练", "课时练习": "课时/同步练习", "其他": "其他"
        }
    }
}

# 统一注册 物理/化学(高三)/数学/语文 高中分档（高一/高二/高三），互不污染初中台账
_HIGH_GRADE_SPECS = [
    ("物理", "phys", "P", ["期末", "期中", "月考", "单元试卷", "专项练习", "课时练习", "其他"],
     {"期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷", "单元试卷": "单元测试卷", "专项练习": "专项训练", "课时练习": "课时/随堂练习", "其他": "其他"}),
    ("化学", "chem", "C", ["期末", "期中", "月考", "单元试卷", "课时练习", "其他"],
     {"期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷", "单元试卷": "单元测试卷", "课时练习": "课时/同步练习", "其他": "其他"}),
    ("数学", "math", "M", ["期末", "期中", "月考", "单元试卷", "专项练习", "课时练习", "其他"],
     {"期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷", "单元试卷": "单元测试卷", "专项练习": "专项拔高训练", "课时练习": "课时/同步练习", "其他": "其他"}),
    ("语文", "chn", "CH", ["期末", "期中", "月考", "单元测试", "专项练习", "课时练习", "其他"],
     {"期末": "期末模拟卷", "期中": "期中模拟卷", "月考": "月考模拟卷", "单元测试": "单元测试卷", "专项练习": "专项训练", "课时练习": "课时/同步练习", "其他": "其他"}),
]
for _sub, _slug, _pfx, _order, _titles in _HIGH_GRADE_SPECS:
    for _g_idx, _g_label in (("g1", "高一"), ("g2", "高二"), ("g3", "高三")):
        _key = f"{_sub}{_g_label}"
        if _key in SUBJECT_CONFIGS:
            continue
        _ws = f"work_{_slug}_{_g_idx}_scan"
        _id_pfx = f"{_pfx}G{_g_idx[1:]}"
        SUBJECT_CONFIGS[_key] = {
            "subject_name": _sub,
            "grade_label": _g_label,
            "grade_filter": _g_label,
            "work_dir": os.path.join(BASE_DIR, _ws),
            "todo_json": os.path.join(BASE_DIR, _ws, "todo_data.json"),
            "todo_md": os.path.join(BASE_DIR, _ws, f"{_key}_题库生成任务清单.md"),
            "scan_root": rf"D:\BaiduSyncdisk\{_sub}",
            "id_prefix": _id_pfx,
            "ex_prefix": f"{_id_pfx}EX",
            "qb_dir": os.path.join(BASE_DIR, _ws, "papers", "question_bank"),
            "cat_order": _order,
            "cat_title": _titles,
        }

VER_LABELS = (
    r"原卷版\+?", r"解析版", r"含解析", r"含答案", r"答案版", r"全解全析",
    r"答案及评分标准", r"答案及解析", r"答案全解全析", r"答案解析", r"评分标准",
    r"学生版", r"教师版", r"参考答案", r"答题纸", r"答题卡", r"答题卷",
    r"试题版A3", r"试题版A4", r"试题版", r"试卷版A3", r"试卷版A4", r"试卷版",
    r"A3考试版", r"A4考试版", r"考试版A3", r"考试版A4", r"考试版",
    r"教师用", r"学生用", r"答案", r"A3版?", r"A4版?"
)
VER_RE = re.compile(r"[（(【\[]\s*(?:" + "|".join(VER_LABELS) + r")\s*[)）】\]]")
PLAIN_VER = [
    "原卷版", "解析版", "全解全析", "含答案解析", "含解析", "含答案",
    "答案及评分标准", "答案及解析", "答案全解全析", "答案解析", "答案版",
    "评分标准", "答题纸", "答题卡", "答题卷", "参考答案",
    "试题版A3", "试题版A4", "试题版", "试卷版A3", "试卷版A4", "试卷版",
    "考试版A3", "考试版A4", "考试版", "学生版", "教师版", "答案"
]

_ANSWER_CARD_RE = re.compile(r"答题卡|答题纸|答题卷|answer\s*card", re.I)
_FULL_SOURCE_NAME_RE = re.compile(r"原卷版|考试版|试题版|试卷版|学生版|全解全析|解析版|教师版|含答案|含解析|原卷版\+答案版")
_PURE_ANS_STRICT_RE = re.compile(r"参考答案|答案及评分标准|评分标准")
_PURE_ANS_MAYBE_RE = re.compile(r"答案版|答案及解析|答案全解全析|答案解析")
_SCOPE_RE = re.compile(r"【\s*测试范围[^】]*】")
_EDITION_PAREN_RE = re.compile(r"[（(]\s*(?:新教材|统编版|部编版|人教版|通用|全国通用|北京专用)[^)）]*[)）]")
_PAPER_SIZE_RE = re.compile(r"[（(]?\s*A[34]版?\s*[)）]?")

ANS_KW = [
    "参考答案", "答案与解析", "【答案】", "【解析】", "【解析", "[解析]",
    "详解", "解：", "解:", "故选", "答：", "故答案为"
]

WATERMARK_RE = re.compile(r"学科网|组卷网|页眉|版权所有|试卷第\s*\d+\s*页|学易大联考")
Q_NUM_RE = re.compile(r"^\s*(\d{1,2})\s*(?:[．、]|\.(?!\d))")

# ============================
# 日志系统
# ============================
def log(msg, level="INFO", subject="ALL"):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    formatted = f"[{now}] [{level.upper():<7}] [{subject}] {msg}"
    print(formatted, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(formatted + "\n")
    except Exception:
        pass


# ============================
# 辅助函数：路径规范化与哈希
# ============================
def normalize_path(p):
    """将物理路径转为小写规范的正斜杠路径"""
    if not p:
        return ""
    p = os.path.abspath(p).replace("\\", "/").lower()
    return re.sub(r"/+", "/", p)

def stem_key_from_path(path):
    """从文件绝对路径中提取用于配对的主干 key: (父目录名, 清洗后的主干文件名)"""
    norm = path.replace("\\", "/")
    parent_dir = os.path.dirname(norm)
    base = os.path.splitext(os.path.basename(norm))[0]
    base = _SCOPE_RE.sub("", base)
    base = VER_RE.sub("", base)
    base = _EDITION_PAREN_RE.sub("", base)
    base = _PAPER_SIZE_RE.sub("", base)
    for vl in PLAIN_VER:
        base = base.replace(vl, "")
    base = re.sub(r"[\s\-_—－–·]+$", "", base)
    base = re.sub(r"\s+", " ", base).strip()
    return (parent_dir, base)


def is_answer_card_path(path):
    """判定路径是否属于答题卡/答题纸/答题卷（非题源）。"""
    return bool(_ANSWER_CARD_RE.search(str(path or "")))


def is_pure_answer_doc(meta):
    """判定文档是否为仅含参考答案/评分标准、缺乏完整试题题干的纯答案载体。

    严格区分：
      - 题答合一完整卷（如化学 `单元质量评价 答案版.docx` 含 75+ 选项及满分时间题头）-> False
      - 纯参考答案 / 答案页 / 答案及评分标准（仅答案列表，无题干）-> True
    """
    if not meta or not meta.get("path") or meta.get("read_error"):
        return False
    fname = os.path.basename(meta["path"])
    if _FULL_SOURCE_NAME_RE.search(fname):
        return False
    if _PURE_ANS_STRICT_RE.search(fname):
        return True
    if _PURE_ANS_MAYBE_RE.search(fname):
        chars = int(meta.get("char_len") or 0)
        opts = int(meta.get("opt_count") or 0)
        head = str(meta.get("head_text") or "")
        if opts < 8 and chars < 3000:
            return True
        has_ans_title = bool(re.search(
            r"(?:^|\n)\s*(?:参考答案|答案版|答案[·・]?全解全析|答案及解析|试题答案|评分标准)\s*(?:$|\n)",
            head,
        ))
        has_exam_header = bool(re.search(r"时间[:：]\s*\d+\s*分钟|满分[:：]\s*\d+\s*分", head))
        if has_ans_title and not has_exam_header:
            return True
    return False

def category_from_path(rel_path):
    """根据文件路径推断试卷类别"""
    if "期末" in rel_path: return "期末"
    if "期中" in rel_path: return "期中"
    if "月考" in rel_path: return "月考"
    if "单元" in rel_path: return "单元试卷"
    if "专项" in rel_path: return "专项练习"
    if "课时" in rel_path: return "课时练习"
    if "赠送" in rel_path: return "赠送试卷"
    return "其他"


_RE_COMPULSORY_G1 = re.compile(r"(?<!选择性)必修(?:一|二|1|2|第一册|第二册|上|下)")
_RE_COMPULSORY_G2 = re.compile(r"选择性必修|选修[123一二三上中下]|必修(?:三|3|第三册)")


def _detect_grade_text(s: str):
    """在单段文本中识别显式年级/册次，优先级：高三 > 显式高二/高一 > 选择性必修/选修 > 必修一二 > 初中9/8/7。"""
    if not s:
        return None
    if any(k in s for k in ("高三", "高考", "一轮复习", "二轮复习")):
        return "高三"
    if "高二" in s:
        return "高二"
    if "高一" in s:
        return "高一"
    if _RE_COMPULSORY_G2.search(s):
        return "高二"
    if _RE_COMPULSORY_G1.search(s):
        return "高一"
    if "9上" in s or "9下" in s or "9年级" in s or "九年级" in s:
        return "9"
    if "8上" in s or "8下" in s or "8年级" in s or "八年级" in s:
        return "8"
    if "7上" in s or "7下" in s or "7年级" in s or "七年级" in s:
        return "7"
    m = re.search(r"(?:语文|数学|物理|化学)(\d)", s)
    if m:
        return m.group(1)
    m = re.search(r"(\d)年级", s)
    return m.group(1) if m else None


def detect_grade_from_path(path):
    """根据文件路径推断年级（7/8/9/高一/高二/高三）；文件名显式年级优先于目录名。"""
    p = path.replace("\\", "/")
    fname = os.path.basename(p)
    return _detect_grade_text(fname) or _detect_grade_text(p)


# ============================
# 轻量 DOCX 解析与指纹提取
# ============================
def extract_docx_metadata(docx_path):
    """
    使用 zipfile + XML 轻量解析 docx 文本、配图、题量和 SHA-256 内容指纹。
    耗时毫秒级，不依赖 Word COM。
    """
    res = {
        "path": docx_path,
        "char_len": 0,
        "n_media": 0,
        "n_ole": 0,
        "n_wmf": 0,
        "has_answer": False,
        "q_est": 0,
        "opt_count": 0,
        "head_text": "",
        "content_fingerprint": "",
        "stem_samples": [],
        "read_error": None
    }
    
    try:
        with zipfile.ZipFile(docx_path, "r") as z:
            names = z.namelist()
            res["n_media"] = len([n for n in names if n.startswith("word/media/") and not n.endswith(".wmf")])
            res["n_wmf"] = len([n for n in names if n.startswith("word/media/") and n.endswith(".wmf")])
            res["n_ole"] = len([n for n in names if "word/embeddings/" in n])
            
            if "word/document.xml" not in names:
                res["read_error"] = "缺少 word/document.xml"
                return res
            
            xml_data = z.read("word/document.xml")
            if USE_LXML:
                root = etree.fromstring(xml_data)
                w_p = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"
                paras = []
                for p in root.iter(w_p):
                    t = "".join(p.itertext()).strip()
                    if t and not WATERMARK_RE.search(t):
                        paras.append(re.sub(r"\s+", " ", t))
            else:
                root = etree.fromstring(xml_data)
                w_p = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"
                paras = []
                for p in root.iter(w_p):
                    t = "".join(p.itertext() if hasattr(p, "itertext") else p.text or "").strip()
                    if t and not WATERMARK_RE.search(t):
                        paras.append(re.sub(r"\s+", " ", t))
            
            full_text = "\n".join(paras)
            res["char_len"] = len(full_text)
            res["opt_count"] = len(re.findall(r"(?:^|\s)[A-D]\s*[．.、]", full_text))
            res["head_text"] = "\n".join(paras[:6])
            
            # 1. 计算内容 SHA-256 指纹（去除空格换行与标点后取前16位）
            clean_str = re.sub(r"[\s\W_]+", "", full_text)
            if clean_str:
                res["content_fingerprint"] = hashlib.sha256(clean_str.encode("utf-8")).hexdigest()[:16]
            
            # 2. 答案关键字与特征检测
            fname = os.path.basename(docx_path)
            if re.search(r"解析版|全解全析|参考答案|答案版|含答案|含解析", fname):
                res["has_answer"] = True
            else:
                for kw in ANS_KW:
                    if kw in full_text:
                        res["has_answer"] = True
                        break
            
            # 3. 题量估算与前若干题题干样本抽取
            q_count = 0
            stem_samples = []
            for p in paras:
                m = Q_NUM_RE.match(p)
                if m:
                    q_count += 1
                    if len(stem_samples) < 5:
                        stem_clean = re.sub(r"[\s\W_]+", "", p)
                        if len(stem_clean) >= 8:
                            stem_samples.append(hashlib.md5(stem_clean.encode("utf-8")).hexdigest())
            
            res["q_est"] = q_count
            res["stem_samples"] = stem_samples
            
    except zipfile.BadZipFile:
        res["read_error"] = "BadZipFile: 文件非标准 docx 或已损坏"
    except Exception as e:
        res["read_error"] = f"解析异常: {str(e)}"
        
    return res


# ============================
# 历史已入库题目指纹加载
# ============================
def load_historical_stem_hashes(qb_dir):
    """从 papers/question_bank/ 下的所有 jsonl 中抽取已生成的题干指纹"""
    stem_hashes = set()
    if not os.path.isdir(qb_dir):
        return stem_hashes
        
    for fname in os.listdir(qb_dir):
        if fname.endswith(".jsonl") and not re.search(r"全量汇总|全集|remote_sync|\.orig|\.bak", fname, re.I):
            jpath = os.path.join(qb_dir, fname)
            try:
                with open(jpath, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                            stem = obj.get("content", {}).get("stem", "")
                            # 剔除 HTML 标签与空白标点
                            clean_stem = re.sub(r"<[^>]+>", "", stem)
                            clean_stem = re.sub(r"[\s\W_]+", "", clean_stem)
                            if len(clean_stem) >= 10:
                                h = hashlib.md5(clean_stem.encode("utf-8")).hexdigest()
                                stem_hashes.add(h)
                        except Exception:
                            continue
            except Exception:
                continue
                
    return stem_hashes


# ============================
# 待办队列状态检查
# ============================
def check_todo_status(todo_data):
    """
    检查 todo_data 中的待办试卷情况。
    返回: (total_count, completed_count, pending_count, pending_items)
    """
    todo_list = todo_data.get("todo", [])
    completed_items = [
        it for it in todo_list
        if it.get("status") in ("已完成", "本地已入库", "源缺陷(部分完成)")
    ]
    pending_items = [
        it for it in todo_list
        if it.get("status") not in ("已完成", "本地已入库", "源缺陷(部分完成)")
    ]
    return len(todo_list), len(completed_items), len(pending_items), pending_items


# ============================
# 严格去重与配对补充核心流程
# ============================
def replenish_subject(subject: str, threshold: int = 0, force: bool = False, dry_run: bool = False, limit: int = 100):
    """
    针对单学科执行待办检测与自动扫描补充流程。
    """
    conf = SUBJECT_CONFIGS.get(subject)
    if not conf:
        log(f"未知的学科名称: {subject}", level="ERROR", subject=subject)
        return False
        
    log(f"======== 开始执行试题源状态检查与自动补充 ========", level="INFO", subject=subject)
    
    todo_json_path = conf["todo_json"]
    if not os.path.exists(todo_json_path):
        if dry_run:
            log(f"todolist 文件不存在，dry-run 按空队列预览: {todo_json_path}", level="INFO", subject=subject)
            todo_data = {"root": conf["scan_root"], "todo": [], "excluded": []}
        else:
            os.makedirs(os.path.dirname(todo_json_path), exist_ok=True)
            todo_data = {"root": conf["scan_root"], "todo": [], "excluded": []}
            with open(todo_json_path, "w", encoding="utf-8") as f:
                json.dump(todo_data, f, ensure_ascii=False, indent=2)
            log(f"自动初始化空 todolist: {todo_json_path}", level="INFO", subject=subject)
    else:
        with open(todo_json_path, "r", encoding="utf-8") as f:
            todo_data = json.load(f)
        
    total_cnt, done_cnt, pending_cnt, pending_items = check_todo_status(todo_data)
    log(f"当前待办状态: 总量={total_cnt} 份, 已完成={done_cnt} 份, 待处理={pending_cnt} 份 (触发阈值={threshold})",
        level="INFO", subject=subject)
    
    # 1. 触发判断：如果待处理任务数 > 阈值且非强制模式，说明试题源充盈，安全退出
    if pending_cnt > threshold and not force:
        log(f"待办队列充足（剩余待办 {pending_cnt} > 阈值 {threshold}），未耗尽，无需触发自动补充。",
            level="INFO", subject=subject)
        return True
        
    log(f"⚠️ 触发自动补充机制！原因: {'待办队列已耗尽 (剩余 ' + str(pending_cnt) + ' <= ' + str(threshold) + ')' if pending_cnt <= threshold else '强制模式 --force 触发'}",
        level="TRIGGER", subject=subject)
    
    # 2. 目标网盘扫描路径边界检查
    scan_root = conf["scan_root"]
    if not os.path.exists(scan_root):
        log(f"目标试题源路径不存在: {scan_root}，可能网盘未同步或路径变更。优雅跳过，不阻断主流程。",
            level="WARN", subject=subject)
        return True
        
    # 3. 构建多维历史去重索引库
    known_abs_paths = set()
    known_rel_paths = set()
    known_filenames = set()
    known_fingerprints = set()
    
    def register_known_item(it):
        fp = it.get("content_fingerprint")
        if fp:
            known_fingerprints.add(fp)
        for field in ("orig", "solution_src"):
            p = it.get(field)
            if p:
                norm_p = p.replace("\\", "/").lower()
                known_rel_paths.add(norm_p)
                known_filenames.add(os.path.basename(norm_p))
                # 尝试与 todo_data root 拼接绝对路径
                root_dir = todo_data.get("root", "")
                if root_dir:
                    abs_p = normalize_path(os.path.join(root_dir, p))
                    known_abs_paths.add(abs_p)
                    # 兼容物理向下探一层（【2025秋】...）与跨目录相对路径
                    for cand_dir in [os.path.join(root_dir, "【2025秋】9年级全一册物理新版试题试卷"), os.path.dirname(root_dir)]:
                        known_abs_paths.add(normalize_path(os.path.join(cand_dir, p)))
                if os.path.isabs(p):
                    known_abs_paths.add(normalize_path(p))
                    
    for it in todo_data.get("todo", []):
        register_known_item(it)
    for it in todo_data.get("excluded", []):
        register_known_item(it)
        
    # 加载已入库的题目题干哈希库
    historical_stems = load_historical_stem_hashes(conf["qb_dir"])
    log(f"已建立去重防线: 已有路径条目={len(known_rel_paths)}, 已有文件指纹={len(known_fingerprints)}, 历史题干库={len(historical_stems)}",
        level="INFO", subject=subject)
        
    # 4. 递归扫描本地路径下的全部 docx
    t0 = time.time()
    discovered_files = []
    FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x00400000
    FILE_ATTRIBUTE_OFFLINE = 0x1000
    for dp, dn, fn in os.walk(scan_root):
        for f in fn:
            if f.lower().endswith(".docx") and not f.startswith("~$") and ".baiduyun.p" not in f:
                fp = os.path.join(dp, f)
                try:
                    at = os.stat(fp).st_file_attributes
                    if at & (FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS | FILE_ATTRIBUTE_OFFLINE):
                        continue
                except Exception:
                    pass
                discovered_files.append(fp)
    t_scan = time.time() - t0
    log(f"扫描路径: {scan_root} 完成，耗时 {t_scan:.2f}s，共发现有效 docx 文件 {len(discovered_files)} 个",
        level="SCAN", subject=subject)

    # 4.1 年级过滤（语文按 grade_filter 仅保留本年级文件；物化数无 grade_filter 不受影响）
    gf = conf.get("grade_filter")
    if gf:
        before = len(discovered_files)
        discovered_files = [f for f in discovered_files if detect_grade_from_path(f) == gf]
        log(f"年级过滤(grade_filter={gf}): 由 {before} 降至 {len(discovered_files)} 个文件",
            level="SCAN", subject=subject)
        
    if not discovered_files:
        log("未在扫描目录下发现任何可用 docx 文件，保持当前待办队列不变。", level="INFO", subject=subject)
        return True
        
    # 5. 关卡 A：快速基于绝对路径去重（无需解压解析，毫秒级）
    unseen_files = []
    dedup_path_count = 0
    for fpath in discovered_files:
        abs_norm = normalize_path(fpath)
        if abs_norm in known_abs_paths:
            dedup_path_count += 1
            continue
        unseen_files.append(fpath)
        
    log(f"关卡 A (路径查重) 完成: 拦截已知路径 {dedup_path_count} 个, 待深入特征比对文件 {len(unseen_files)} 个",
        level="DEDUP", subject=subject)
        
    if not unseen_files:
        log("所有扫描文件均已被收录，未发现新试题源。待办队列保持不变。", level="INFO", subject=subject)
        return True
        
    # 6. 多线程并发轻量提取 DOCX 特征与内容指纹（16并发极速处理）
    log(f"启动 16 线程并发特征抽取与哈希计算（共 {len(unseen_files)} 个文件）...", level="INFO", subject=subject)
    t_feat_start = time.time()
    
    parsed_metadata = []
    with ThreadPoolExecutor(max_workers=16) as executor:
        futures = {executor.submit(extract_docx_metadata, fp): fp for fp in unseen_files}
        for future in as_completed(futures):
            try:
                meta = future.result()
                parsed_metadata.append(meta)
            except Exception as e:
                fp = futures[future]
                parsed_metadata.append({
                    "path": fp,
                    "read_error": f"并发解析异常: {e}",
                    "content_fingerprint": "",
                    "has_answer": False,
                    "q_est": 0,
                    "stem_samples": []
                })
    t_feat = time.time() - t_feat_start
    log(f"并发特征抽取完成，耗时 {t_feat:.2f}s", level="INFO", subject=subject)
    
    # 7. 关卡 B & C：内容指纹查重与历史题干重合查重
    dedup_fp_count = 0
    dedup_stem_count = 0
    candidate_metadata = []
    
    for meta in parsed_metadata:
        # 关卡 B：SHA-256 内容指纹查重
        if meta["content_fingerprint"] and meta["content_fingerprint"] in known_fingerprints:
            dedup_fp_count += 1
            continue
            
        # 关卡 C：历史题干哈希高比例重合拦截（题目级查重）
        if meta["stem_samples"] and len(meta["stem_samples"]) >= 3:
            overlap = sum(1 for h in meta["stem_samples"] if h in historical_stems)
            if overlap / len(meta["stem_samples"]) >= 0.7:
                dedup_stem_count += 1
                continue
                
        candidate_metadata.append(meta)
        
    log(f"深度指纹查重拦截完成: 内容指纹拦截={dedup_fp_count}, 题目指纹拦截={dedup_stem_count}, 剩余候选试卷文档={len(candidate_metadata)}",
        level="DEDUP", subject=subject)
        
    if not candidate_metadata:
        log("所有未处理文件内容指纹或题目已在历史题库中存在，无可用新试题。待办队列保持不变。", level="INFO", subject=subject)
        return True
        
    # 8. 原卷与解析成对配对（Pairing）
    #    - 答题卡/答题纸前置剔出配对池，直接分流，严禁与参考答案组合成待入库卷；
    #    - 纯参考答案（ans_only）仅可作为双文件卷的 sol，严禁充当 orig 或独立成卷。
    groups = defaultdict(lambda: {"orig": None, "sol": None, "ans_only": None, "single": None})
    card_metas = []
    for meta in candidate_metadata:
        fpath = meta["path"]
        if is_answer_card_path(fpath):
            card_metas.append(meta)
            continue
        k = stem_key_from_path(fpath)
        g = groups[k]
        
        # 判定原卷/完整解析/纯参考答案
        fname = os.path.basename(fpath)
        if is_pure_answer_doc(meta):
            if g["ans_only"] is None or meta["char_len"] > g["ans_only"]["char_len"]:
                g["ans_only"] = meta
        elif re.search(r"解析版|全解全析|教师版|含答案|含解析", fname):
            if g["sol"] is None or meta["char_len"] > g["sol"]["char_len"]:
                g["sol"] = meta
        elif re.search(r"原卷版|考试版|试题版|试卷版|学生版", fname):
            if g["orig"] is None or meta["char_len"] > g["orig"]["char_len"]:
                g["orig"] = meta
        else:
            if meta["has_answer"]:
                if g["sol"] is None:
                    g["sol"] = meta
                else:
                    g["single"] = meta
            else:
                if g["orig"] is None:
                    g["orig"] = meta
                else:
                    g["single"] = meta

    log(f"成对配对完成，形成试卷候选组合共 {len(groups)} 套（前置分流答题卡 {len(card_metas)} 份）", level="PAIR", subject=subject)
    
    # 7. 计算现有 ID 最大序号，准备分配全新递增 ID
    def extract_max_id_num(items, prefix):
        nums = []
        for it in items:
            it_id = it.get("id", "")
            if it_id.startswith(prefix):
                m = re.search(r"\d+", it_id)
                if m:
                    nums.append(int(m.group(0)))
        return max(nums) if nums else 0

    cur_max_todo_num = extract_max_id_num(todo_data.get("todo", []), conf["id_prefix"])
    cur_max_ex_num = extract_max_id_num(todo_data.get("excluded", []), conf["ex_prefix"])
    
    new_todo_items = []
    new_excluded_items = []
    
    # 8. 试卷有效性分类与条目构造
    todo_root = todo_data.get("root", scan_root)

    def make_rel(p):
        if not p:
            return None
        try:
            rel = os.path.relpath(p, todo_root).replace("\\", "/")
            # 若跨了根目录导致出现 ../，则保存以 scan_root 为基准的标准相对路径
            if rel.startswith("../"):
                rel = os.path.relpath(p, scan_root).replace("\\", "/")
            return rel
        except Exception:
            return p.replace("\\", "/")

    # 8.1 前置分流的答题卡直接进 excluded（不与参考答案配对）
    for cm in card_metas:
        fp = cm.get("content_fingerprint", "")
        if fp and fp in known_fingerprints:
            continue
        if fp:
            known_fingerprints.add(fp)
        cur_max_ex_num += 1
        rel = make_rel(cm["path"])
        new_excluded_items.append({
            "category": category_from_path(cm["path"]),
            "is_answer_card": True,
            "orig": rel,
            "solution_src": rel,
            "has_answer": bool(cm.get("has_answer")),
            "q_est": cm.get("q_est", 0),
            "n_media": cm.get("n_media", 0),
            "n_ole": cm.get("n_ole", 0),
            "n_wmf": cm.get("n_wmf", 0),
            "char_len": cm.get("char_len", 0),
            "read_error": cm.get("read_error"),
            "content_fingerprint": fp,
            "id": f"{conf['ex_prefix']}{cur_max_ex_num:03d}",
            "status": "答题卡(非题源)",
        })
    
    for k, g in groups.items():
        if len(new_todo_items) >= limit:
            log(f"达到单次自动补充上限 ({limit} 套)，暂停本批次追加，保留其余在后续轮次补充。", level="INFO", subject=subject)
            break
            
        orig_meta = g["orig"]
        sol_meta = g["sol"]
        ans_only_meta = g["ans_only"]
        single_meta = g["single"]

        # 纯参考答案只可作 sol，不可作 orig；只有组内无完整题源时才 fallback 到 ans_only（用于 excluded 留痕）
        effective_orig = orig_meta or sol_meta or single_meta
        effective_sol = sol_meta or ans_only_meta or single_meta
        target_src = sol_meta or single_meta or orig_meta or ans_only_meta
        if not target_src:
            continue
                
        orig_rel = make_rel(effective_orig["path"]) if effective_orig else make_rel(ans_only_meta["path"])
        sol_rel = make_rel(effective_sol["path"]) if effective_sol else orig_rel
        
        cat = category_from_path(target_src["path"])
        is_card = bool(
            is_answer_card_path(target_src["path"])
            or (effective_orig and is_answer_card_path(effective_orig["path"]))
        )
        pure_ans_only = (effective_orig is None and ans_only_meta is not None)
        has_ans = bool(
            (sol_meta and sol_meta["has_answer"])
            or (ans_only_meta and ans_only_meta["has_answer"])
            or (single_meta and single_meta["has_answer"])
        )
        q_est = max(
            orig_meta["q_est"] if orig_meta else 0,
            sol_meta["q_est"] if sol_meta else 0,
            single_meta["q_est"] if single_meta else 0,
            ans_only_meta["q_est"] if (pure_ans_only and ans_only_meta) else 0,
        )
        
        # 构造标准数据条目
        item = {
            "category": cat,
            "is_answer_card": is_card,
            "orig": orig_rel,
            "solution_src": sol_rel,
            "has_answer": has_ans,
            "q_est": q_est,
            "n_media": target_src.get("n_media", 0),
            "n_ole": target_src.get("n_ole", 0),
            "n_wmf": target_src.get("n_wmf", 0),
            "char_len": target_src.get("char_len", 0),
            "read_error": target_src.get("read_error"),
            "content_fingerprint": target_src.get("content_fingerprint", ""),
        }
        
        # 再次校验内容指纹是否与本次批次内已录入的重复
        if item["content_fingerprint"] and item["content_fingerprint"] in known_fingerprints:
            continue
        if item["content_fingerprint"]:
            known_fingerprints.add(item["content_fingerprint"])
            
        # 状态判定
        if item["read_error"]:
            cur_max_ex_num += 1
            item["id"] = f"{conf['ex_prefix']}{cur_max_ex_num:03d}"
            item["status"] = "读取失败"
            new_excluded_items.append(item)
        elif item["is_answer_card"]:
            cur_max_ex_num += 1
            item["id"] = f"{conf['ex_prefix']}{cur_max_ex_num:03d}"
            item["status"] = "答题卡(非题源)"
            new_excluded_items.append(item)
        elif pure_ans_only:
            cur_max_ex_num += 1
            item["id"] = f"{conf['ex_prefix']}{cur_max_ex_num:03d}"
            item["status"] = "纯参考答案(无题源)"
            new_excluded_items.append(item)
        elif not has_ans:
            cur_max_ex_num += 1
            item["id"] = f"{conf['ex_prefix']}{cur_max_ex_num:03d}"
            item["status"] = "无答案"
            new_excluded_items.append(item)
        elif q_est == 0:
            cur_max_ex_num += 1
            item["id"] = f"{conf['ex_prefix']}{cur_max_ex_num:03d}"
            item["status"] = "未识别到题"
            new_excluded_items.append(item)
        else:
            cur_max_todo_num += 1
            item["id"] = f"{conf['id_prefix']}{cur_max_todo_num:03d}"
            item["status"] = "待入库"
            new_todo_items.append(item)
            
    log(f"试卷分类与去重完成: 成功产生合格待入库试卷={len(new_todo_items)} 份, 产生排除/暂缓试卷={len(new_excluded_items)} 份",
        level="APPEND", subject=subject)
        
    if not new_todo_items and not new_excluded_items:
        log("未发现有效新试题，待办队列保持不变。", level="INFO", subject=subject)
        return True
        
    # 如果是 dry-run 模式，直接打印摘要
    if dry_run:
        log(f"[DRY-RUN] 预览追加内容: 待入库 {len(new_todo_items)} 份, 排除 {len(new_excluded_items)} 份 (未实际写入磁盘)", level="INFO", subject=subject)
        return True
        
    # 9. 写入前带时间戳严格备份（遵守硬性纪律）
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_json_path = os.path.join(conf["work_dir"], f"todo_data.json.bak_replenish_{timestamp}")
    try:
        shutil.copyfile(todo_json_path, backup_json_path)
        log(f"已创建安全备份副本: {backup_json_path}", level="INFO", subject=subject)
    except Exception as e:
        log(f"备份失败: {e}，为保证安全终止写入操作！", level="ERROR", subject=subject)
        return False
        
    # 10. 追加合并并原子写入 todo_data.json
    todo_data.setdefault("todo", []).extend(new_todo_items)
    todo_data.setdefault("excluded", []).extend(new_excluded_items)
    
    tmp_json_path = todo_json_path + ".tmp"
    with open(tmp_json_path, "w", encoding="utf-8") as f:
        json.dump(todo_data, f, ensure_ascii=False, indent=1)
    os.replace(tmp_json_path, todo_json_path)
    log(f"已成功将新试题追加写入 {todo_json_path}！", level="INFO", subject=subject)
    
    # 11. 重新渲染更新对应科目的 Markdown 任务清单
    try:
        render_markdown_for_subject(conf, todo_data)
        log(f"已成功重新生成并同步任务清单: {conf['todo_md']}", level="SYNC", subject=subject)
    except Exception as e:
        log(f"任务清单 Markdown 重新渲染失败: {e}", level="ERROR", subject=subject)
        
    # 12. 同步更新全局根目录 todo_data.json（如果存在）
    sync_global_root_todo()
    
    # 输出最终指标
    new_total, new_done, new_pending, _ = check_todo_status(todo_data)
    log(f"🎉 补充完成！最新队列状态: 总量={new_total} 份, 已完成={new_done} 份, 待处理={new_pending} 份 (新增待办={len(new_todo_items)} 份)",
        level="INFO", subject=subject)
    return True


# ============================
# Markdown 任务清单渲染器
# ============================
def render_markdown_for_subject(conf, data):
    """
    根据最新的 todo_data 重新生成高可读 Markdown 任务清单，并写盘。
    """
    todo = data.get("todo", [])
    excluded = data.get("excluded", [])
    placeholders = data.get("placeholders_not_downloaded", [])
    
    completed_items = [it for it in todo if it.get("status") in ("已完成", "本地已入库", "源缺陷(部分完成)")]
    pending_items = [it for it in todo if it.get("status") not in ("已完成", "本地已入库", "源缺陷(部分完成)")]
    
    n_completed = len(completed_items)
    n_pending = len(pending_items)
    n_total = len(todo)
    actual_q_total = sum(it.get("actual_q", 0) for it in completed_items)
    pending_q_est = sum(int(it.get("q_est", 0)) for it in pending_items if it.get("q_est"))
    progress_pct = (n_completed / n_total * 100) if n_total else 0.0
    
    sub_name = conf["subject_name"]
    cat_order = conf["cat_order"]
    cat_title = conf["cat_title"]
    
    lines = []
    A = lines.append
    A(f"# {sub_name}{conf.get('grade_label', '九年级')} · 题库生成任务清单")
    A("")
    A(f"- 源目录：`{data.get('root', conf['scan_root'])}`")
    A(f"- 任务总数：**{n_total}** 份文档（均为 .docx）")
    A(f"- 当前进度：**{n_completed} / {n_total}** 份已完成（**{progress_pct:.1f}%**）")
    A(f"  - **已完成入库**：**{n_completed}** 份，实产 **{actual_q_total}** 题")
    A(f"  - **待处理入库**：**{n_pending}** 份，预估约 **{pending_q_est}** 题")
    A(f"- 排除/暂缓：**{len(excluded)}** 份；未下载占位：**{len(placeholders)}** 份")
    A("")
    A("> 说明：每份均已确认含参考答案/解析。完成项已带勾选 `[x]`，附带 HTML 预览与题库 JSONL 文件路径。")
    A("")
    
    if completed_items:
        A("---")
        A("")
        A(f"## 🏆 最近已完成（{n_completed} 份）")
        A("")
        for it in completed_items[-100:]:  # 最近完成项
            q_str = f"实产 **{it.get('actual_q', 0)}** 题（原估 {it.get('q_est')} 题 · {it.get('n_media', 0)} 图）"
            html_link = f"[查看 HTML 预览]({it['output_html']})" if it.get("output_html") else "（无HTML）"
            jsonl_link = f"`{it['output_jsonl']}`" if it.get("output_jsonl") else "（无JSONL）"
            A(f"- [x] **{it['id']}** {it.get('category')} · {q_str}")
            A(f"  - 题库产物：{jsonl_link} ｜ {html_link}")
            if it.get("orig"):
                A(f"  - 原卷来源：`{it['orig']}`")
            if it.get("solution_src"):
                A(f"  - 解析来源：`{it['solution_src']}`")
        A("")
        
    A("---")
    A("")
    
    # 按分类分组展示
    def group_by_cat(items):
        g = OrderedDict((c, []) for c in cat_order)
        for it in items:
            c = it.get("category", "其他")
            g.setdefault(c, []).append(it)
        return g
        
    by = group_by_cat(todo)
    for cat in cat_order:
        items = by.get(cat, [])
        if not items:
            continue
        c_done = sum(1 for x in items if x.get("status") in ("已完成", "本地已入库", "源缺陷(部分完成)"))
        cat_badge = f"（共 {len(items)} 份 · 已完成 {c_done} 份）"
        A(f"## {cat_title.get(cat, cat)} {cat_badge}")
        A("")
        for it in items:
            is_done = it.get("status") in ("已完成", "本地已入库", "源缺陷(部分完成)")
            mark = "x" if is_done else " "
            if is_done:
                q = f"**[{it.get('status')} · 实产 {it.get('actual_q', 0)} 题]** (原估 {it.get('q_est', 0)}题 · {it.get('n_media', 0)}图)"
            else:
                q = f"{it.get('q_est', 0)}题 · {it.get('n_media', 0)}图"
            A(f"- [{mark}] **{it['id']}** {q}")
            if is_done:
                html_link = f"[预览HTML]({it['output_html']})" if it.get("output_html") else ""
                jsonl_link = f"[题库JSONL]({it['output_jsonl']})" if it.get("output_jsonl") else ""
                links = " ｜ ".join(filter(None, [html_link, jsonl_link]))
                if links:
                    A(f"  - 产物链接：{links}")
            if it.get("orig"):
                A(f"  - 题目：`{it['orig']}`")
            if it.get("solution_src"):
                A(f"  - 答案解析来源：`{it['solution_src']}`")
        A("")
        
    A("---")
    A("")
    A("## 暂缓 / 排除明细")
    A("")
    cnt = Counter(x.get("status", "未知") for x in excluded)
    for st, c in cnt.items():
        A(f"- **{st}**：{c} 份")
    A("")
    A("<details>")
    A("<summary>展开查看逐份清单</summary>")
    A("")
    for x in excluded:
        src = x.get("orig") or x.get("solution_src") or "(无路径)"
        A(f"- [{x.get('status', '排除')}] `{src}`")
    A("")
    A("</details>")
    A("")
    
    with open(conf["todo_md"], "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


# ============================
# 同步全局根目录 todo_data.json
# ============================
def sync_global_root_todo():
    """将三个子目录最新的 todo 项同步回根 todo_data.json"""
    global_todo_path = os.path.join(BASE_DIR, "todo_data.json")
    if not os.path.exists(global_todo_path):
        return
        
    try:
        combined = []
        for sub, conf in SUBJECT_CONFIGS.items():
            if os.path.exists(conf["todo_json"]):
                with open(conf["todo_json"], "r", encoding="utf-8") as f:
                    sub_d = json.load(f)
                for it in sub_d.get("todo", []):
                    item_copy = dict(it)
                    item_copy["_legacy_source"] = os.path.basename(conf["work_dir"])
                    item_copy["subject"] = conf.get("subject_name", sub)
                    combined.append(item_copy)
                    
        tmp_p = global_todo_path + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            json.dump({"todo": combined}, f, ensure_ascii=False, indent=1)
        os.replace(tmp_p, global_todo_path)
    except Exception as e:
        log(f"同步全局 todo_data.json 出现异常: {e}", level="WARN")


# ============================
# CLI 入口
# ============================
def main():
    parser = argparse.ArgumentParser(description="物理/化学/数学/语文(9·8·7)试题源自动补充与严格查重服务")
    parser.add_argument("--subject",
                        choices=list(SUBJECT_CONFIGS.keys()) + ["语文", "ALL"],
                        default="ALL",
                        help="目标科目名称（默认 ALL；语文=9/8/7 三档全扫）")
    parser.add_argument("--threshold", type=int, default=0,
                        help="触发自动补充的待办剩余阈值（默认 0，即耗尽时触发）")
    parser.add_argument("--force", action="store_true",
                        help="忽略待办阈值，强制执行扫描与去重补充")
    parser.add_argument("--dry-run", action="store_true",
                        help="仅预览检测和去重结果，不写入磁盘")
    parser.add_argument("--limit", type=int, default=100,
                        help="单学科单次最大补充试卷套数（默认 100）")

    args = parser.parse_args()

    if args.subject == "ALL":
        subjects = list(SUBJECT_CONFIGS.keys())
    elif args.subject == "语文":
        subjects = ["语文9", "语文8", "语文7"]
    else:
        subjects = [args.subject]

    success_all = True
    for sub in subjects:
        ok = replenish_subject(
            subject=sub,
            threshold=args.threshold,
            force=args.force,
            dry_run=args.dry_run,
            limit=args.limit
        )
        if not ok:
            success_all = False

    sys.exit(0 if success_all else 1)

if __name__ == "__main__":
    main()
