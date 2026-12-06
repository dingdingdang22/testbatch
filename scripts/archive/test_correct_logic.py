# -*- coding: utf-8 -*-
"""
测试批量修复规则，验证转换安全性与边界情况。
"""
import re
import sys
import os

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core.blank_render import mark_blanks

CHOICE_TAIL_RE = re.compile(r"([（(][　 ]{2,}[)）]\s*)$")

def correct_text(text: str, q_type: str = "") -> str:
    if not text:
        return ""
    
    s = text
    
    # 1. 修复病态重复标点粘连
    # 伪省略号转为标准中文省略号
    s = re.sub(r"([。\.]{4,})", "……", s)
    # 纯重复句号
    s = re.sub(r"([。]){2,}", "。", s)
    # 纯重复逗号
    s = re.sub(r"([，,]){2,}", "，", s)
    # 逗号分号粘连
    s = re.sub(r"[，,]；", "；", s)
    s = re.sub(r"[。]；", "。", s)
    s = re.sub(r"[，,][。]", "。", s)
    
    # 2. 保护行末选择题答题括号（如果是选择题，且只有末尾这一处答题括号）
    is_choice = q_type in ("single_choice", "multiple_choice")
    tail_bracket = ""
    if is_choice:
        m_tail = CHOICE_TAIL_RE.search(s)
        if m_tail:
            tail_bracket = m_tail.group(1)
            s = s[:m_tail.start()]
            
    # 3. 填空位标准化
    # 3.1 复合形态：全角空格+半角空格串，如 `\u3000     \u3000` 或 `\u3000\u3000`
    s = re.sub(r"(?:[　\u00a0][ \t　\u00a0]*)+", "________", s)
    
    # 3.2 连续 4 个及以上半角空格 (排除行首缩进与行末空白)
    # 如果括号内是空白，如 `(     )` -> `(________)`
    s = re.sub(r"[（(][ ]{2,}[)）]", "(________)", s)
    
    # 正文中的连续 4 个以上半角空格
    s = re.sub(r"(?<![a-zA-Z0-9])[ ]{4,}(?![a-zA-Z0-9])", "________", s)
    
    # 3.3 恢复选择题末尾答题括号
    if tail_bracket:
        s = s + tail_bracket
        
    return s

test_cases = [
    # 语文古诗与仿写
    ("你认为乙诗的诗眼是\u3000     \u3000与标题的“寄”相呼应的诗句是\u3000               \u3000，\u3000               \u3000。（用原文回答）", "reading"),
    ("（1）但愿人长久，\u3000           \u3000。（《水调歌头》）", "short_answer"),
    ("此时你不禁吟道：“前不见古人，           。念天地之悠悠，    ", "fill_blank"),
    ("解释下列句子中加点的词语。\n（1）连月不开    开：\n（2）沙鸥翔集    集：", "reading"),
    ("（1）轰鸣(     )  （2）宿营地(     )", "fill_blank"),
    
    # 选择题末尾答题括号（必须完好保留）
    ("下列说法不正确的一项是（\u3000\u3000）", "single_choice"),
    ("下列说法正确的是(    )", "single_choice"),
    
    # 物理/化学填空
    ("电流表A₁和A₂的差值        （选填“变大、“变小”或“不变”）。", "fill_blank"),
    ("电阻之比为        。", "fill_blank"),
    ("对称中心E点的坐标是\u3000\u3000．", "fill_blank"),
    
    # 病态标点
    ("电源电压保持不变，，滑动变阻器", "calculation"),
    ("直到听到闹钟的铃声我才醒来。。", "fill_blank"),
    ("“天和”遨游星辰。。。。。中国从航天大国", "short_answer"),
    ("正好跟刻度相平。；", "short_answer")
]

for src, qt in test_cases:
    dst = correct_text(src, qt)
    print(f"[{qt}]")
    print("  IN :", repr(src))
    print("  OUT:", repr(dst))
    print("-" * 50)
