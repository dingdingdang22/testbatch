# -*- coding: utf-8 -*-
import re

CHOICE_STEM_KEYWORDS = re.compile(
    r"(?:正确|错误|不正确|最恰当|符合|不符合|相同|不同|合适|不合适|相符|下列|下列各|下列关于|"
    r"哪一项|哪项|哪一个|哪两种|哪两项|选项|属于|不属于|判断|理解|分析|推断|概括)的(?:[一两12]项)?(?:是)?[（(]"
)

CHOICE_BRACKET_ALL = re.compile(r"[（(][ \t　\u00a0]{1,8}[)）]")

def normalize_brackets_and_blanks(stem: str, q_type: str = "") -> str:
    if not stem:
        return ""
    
    s = stem
    
    # 1. 修复病态重复标点粘连
    s = re.sub(r"([。\.]{4,})", "……", s)
    s = re.sub(r"([。]){2,}", "。", s)
    s = re.sub(r"([，,]){2,}", "，", s)
    s = re.sub(r"[，,]；", "；", s)
    s = re.sub(r"[。]；", "。", s)
    s = re.sub(r"[，,][。]", "。", s)
    
    # 2. 识别并标准化选择题答题括号 -> `（   ）`
    is_choice_type = q_type in ("single_choice", "multiple_choice")
    protected = []
    
    def replace_choice_bracket(m):
        start = m.start()
        prefix = s[max(0, start - 30):start + 1]
        suffix = s[m.end():min(len(s), m.end() + 30)]
        
        # 判断是否为选择题答题括号
        is_choice = (
            is_choice_type or
            bool(CHOICE_STEM_KEYWORDS.search(prefix)) or
            bool(re.search(r"^\s*(?:[A-D][．.、\s]|\n[A-D]|<table|<img|$)", suffix)) or
            bool(re.search(r"[（(][ \t　\u00a0]{1,8}[)）]\s*$", s))
        )
        
        if is_choice:
            protected.append("（   ）")
            return f"\x00CHOICE_{len(protected)-1}\x00"
        else:
            # 属于注音/词义填空题的括号，如 轰鸣(     )
            return "(________)"
            
    s = CHOICE_BRACKET_ALL.sub(replace_choice_bracket, s)
    
    # 3. 填空位标准化（无括号的自由空格）
    # 3.1 复合形态：全角空格+半角空格串
    s = re.sub(r"(?:[　\u00a0][ \t　\u00a0]*)+", "________", s)
    # 3.2 连续 3 个及以上半角空格
    s = re.sub(r"(?<![a-zA-Z0-9])[ ]{3,}(?![a-zA-Z0-9])", "________", s)
    
    # 4. 还原受保护的选择题括号
    for i, b in enumerate(protected):
        s = s.replace(f"\x00CHOICE_{i}\x00", b)
        
    return s

test_samples = [
    ("下列变化中，属于化学变化的是（ \xa0\xa0）", "single_choice"),
    ("下列说法不正确的一项是（\u3000\u3000）", "reading"),
    ("你认为乙诗的诗眼是\u3000     \u3000与标题的“寄”相呼应的诗句是\u3000               \u3000，\u3000               \u3000。（用原文回答）", "reading"),
    ("解释下列句子中加点的词语。\n（1）连月不开    开：\n（2）沙鸥翔集    集：", "reading"),
    ("（1）轰鸣(     )  （2）宿营地(     )", "fill_blank"),
    ("电流表A₁和A₂的差值        （选填“变大、“变小”或“不变”）。", "fill_blank"),
    ("既然选择了远方，便只顾风雨兼程。\n既然选择了                         ，                          。", "short_answer"),
    ("电源电压保持不变，，滑动变阻器", "calculation"),
]

for src, qt in test_samples:
    dst = normalize_brackets_and_blanks(src, qt)
    print(f"[{qt}]")
    print("  SRC:", repr(src))
    print("  DST:", repr(dst))
    print("-" * 50)
