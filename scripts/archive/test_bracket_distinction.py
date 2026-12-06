# -*- coding: utf-8 -*-
import re

CHOICE_BRACKET_IN_STEM = re.compile(r"[（(][　 ]{2,}[)）](?=\s*(?:$|<table|<img|\n[A-D]|\n\([1-9]\)|$))")

def is_choice_bracket(m, text, q_type):
    # 如果题目本身是选择题，且该括号形如 (   ) 或 （   ）
    if q_type in ("single_choice", "multiple_choice"):
        return True
    # 如果后面紧跟着选项
    rest = text[m.end():]
    if re.search(r"^\s*(?:[A-D][．.、\s]|<table|<img)", rest):
        return True
    return False

test_stems = [
    ("密闭容器内有甲、乙、丙、丁四种物质，充分反应后，下列说法不正确的是（　　）\n<table...", "single_choice"),
    ("下列关于原子的说法中，正确的是（　　）\nA．原子不能直接构成物质\nB．...", "single_choice"),
    ("如图所示电路，电流表A₁和A₂的差值        （选填“变大、“变小”或“不变”）。", "fill_blank"),
    ("你认为乙诗的诗眼是\u3000     \u3000与标题的“寄”相呼应的诗句是\u3000               \u3000，\u3000               \u3000。（用原文回答）", "reading"),
    ("既然选择了远方，便只顾风雨兼程。\n既然选择了                         ，                          。", "short_answer"),
    ("定义：...则n的取值范围为（　　）", "single_choice"),
    ("对称中心E点的坐标是\u3000\u3000．", "fill_blank")
]

for s, qt in test_stems:
    m = re.search(r"[（(][　 ]{2,}[)）]", s)
    if m:
        is_cb = is_choice_bracket(m, s, qt)
        print(f"[{qt}] '{m.group(0)}' is_choice_bracket={is_cb} in: {s[:50]}...")
