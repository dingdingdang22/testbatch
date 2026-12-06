# -*- coding: utf-8 -*-
"""标准学科名归一化与校验单一真源。

所有落库 JSONL 记录、qc_gate 学科校验、Hub 归集与 Turso 入库必须且只能使用
标准基础学科名（物理 / 数学 / 化学 / 语文 / 英语 / 科学），严禁将学段键
（如「数学7」「数学8」「物理8」「语文9」「数学高一」）写入 `subject` 字段。
"""
import re

__version__ = "1.0.0"

CANONICAL_SUBJECTS = ("物理", "数学", "化学", "语文", "英语", "科学")

_STAGE_SUBJECT_RE = re.compile(
    r"^(?:初中|高中|小学)?"
    r"(物理|数学|化学|语文|英语|科学)"
    r"(?:[789]|[七八九]年级|初[一二三]|高[一二三])?$"
)


def canonical_subject(raw: str) -> str:
    """将学段键或带年级前缀/后缀的学科名归一化为标准基础学科名。

    非已知学科格式（如 '全部'、'ALL'、未知串）保持原样返回，由调用方白名单拦截。
    """
    s = str(raw or "").strip()
    if not s or s in CANONICAL_SUBJECTS:
        return s
    m = _STAGE_SUBJECT_RE.match(s)
    if m:
        return m.group(1)
    return s


def is_canonical_subject(raw: str) -> bool:
    """判定字符串是否为合法的标准基础学科名（不含学段/年级后缀）。"""
    return str(raw or "").strip() in CANONICAL_SUBJECTS
