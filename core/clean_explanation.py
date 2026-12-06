# -*- coding: utf-8 -*-
"""
clean_explanation.py
用于消除题目解析开头冗余重复的题干与选项文本。

背景（2026-10-04 P0-4）：
试卷在解析卷排版时，出卷人常把整道题的题干和选项原封不动重排在答案解析开头。
导致 48% 的题目解析前数十到数百字符充斥着与题干完全相同的文字。
这不仅浪费存储与渲染流量、影响学生端阅读体验，还会严重干扰大模型语义质检（C1/C2 会误判为串题或矛盾）。

本模块提供确定性剥离逻辑：
当且仅当解析中【考点】/【分析】/【解答】/【详解】等真正解析标记之前的内容确实包含题干前缀，
且剥离后的解析正文长度不少于安全阈值（15字，避免触发 G2）时，才执行剥离。
"""
import re

_WS_RE = re.compile(r"\s+")
_EXPL_START = re.compile(
    r"(?=(?:【(?:考点|分析|解答|详解|点评|解答与分析|试题解析|思路点拨|知识拓展|方法归纳|答案与解析|解析|参考答案|答案)】"
    r"|考点[:：]|分析[:：]|解答[:：]|思路[:：]|详解[:：]|参考答案[:：]|答案[:：]"
    r"|(?:^|\n)[\s　]*解\s*[:：]"
    r"|(?:^|\n)[\s　]*【?解答】?))"
)

def _norm(s: str) -> str:
    """去空白与 HTML 标签后的纯文本，用于文字比对。"""
    return _WS_RE.sub("", re.sub(r"<[^>]+>", "", str(s or "")))

def clean_explanation(stem: str, expl: str, qtype: str = "") -> tuple[str, bool]:
    """
    清洗解析开头冗余的题干。
    参数:
      stem: 题干文本（可含 HTML）
      expl: 解析文本
      qtype: 题型（可选，用于特殊题型长度阈值判定）
    返回:
      (清洗后的解析文本, 是否发生了清洗)
    """
    if not expl or not stem:
        return expl, False

    stem_norm = _norm(stem)
    if len(stem_norm) < 8:
        return expl, False

    m = _EXPL_START.search(expl)

    # ★ 2026-11-10 M174 事故根因②：_EXPL_START 的 lookahead 也匹配「【答案】」，
    #   当解析以【答案】开头时 search() 返回位置 0，旧逻辑直接 return 放弃清洗，
    #   于是上游误贴的「【答案】+题干复述」整块残留在 explanation 里。
    #   这里只针对「【答案】块内容确实是题干」的伪答案做精准剥离，
    #   真实答案块（如「【答案】C\n【解析】…」）保持原样，绝不误伤。
    if m and m.start() == 0:
        lead = re.match(r"^\s*【答案】", expl)
        if lead:
            m2 = _EXPL_START.search(expl, lead.end())
            if m2:
                daan_body = expl[lead.end():m2.start()].strip()
                first_line = next((l for l in daan_body.splitlines() if l.strip()), "")
                nb = _norm(first_line)
                if len(nb) >= 12 and nb in stem_norm:
                    tail = expl[m2.start():].lstrip(" 　\r\n")
                    min_len_guard = 6 if qtype in ("word_filling", "fill_blank") else 15
                    if len(tail) >= min_len_guard:
                        return tail, True
        return expl, False

    if not m:
        return expl, False

    head = expl[:m.start()]
    tail = expl[m.start():].lstrip(" 　\r\n")

    # 前缀必须切实包含题干前 10~12 字符，避免误伤其他排版
    probe_len = min(12, len(stem_norm))
    if stem_norm[:probe_len] not in _norm(head):
        return expl, False

    # 安全底线：清洗后的解析正文必须满足质检 G2 阈值（默认 15 字符，小题填空 6 字符）
    # 绝不能为了清洗冗余而导致题目在 G2 被阻断！
    min_len = 6 if qtype in ("word_filling", "fill_blank") else 15
    if len(tail) < min_len:
        return expl, False

    return tail, True
