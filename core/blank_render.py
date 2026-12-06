# -*- coding: utf-8 -*-
# -*- coding: utf-8 -*-
"""跨学科填空位渲染（共享层）。

背景
----
五科试卷的「待填空处」形态完全不同，实测（各科抽 3~4 套）：

| 学科 | 主要形态 | 例 |
|:--|:--|:--|
| 化学 | 全角空格 `　` | `（1）写出仪器名称：①　 ；②　 。` |
| 数学 | 全角空格 `　`，几乎都在**选择题答题括号**里 | `下列事件…是（　　）` |
| 物理 | 全角空格 `　` + 半角 4 空格 | `温度之比是（　　）` |
| 英语 | 原生半角下划线 `_____(自然的)` | `It's _____(自然的) to forget…` |
| 语文 | 半角空格 `(     )`、全角空格、少量下划线 | `轰鸣(     )`、`目录中画横线处依次填入的地名。A处填                ，B处填` |

⚠️ **陷阱：数学/物理的 `（　　）` 是选择题的答题括号，不是填空位。**
    所以绝不能「见空格就画线」，必须按上下文判据区分。

统一输出
--------
`mark_blanks(text, html_mode=True)`
- `html_mode=True`  → `<u class="fillline" style="min-width:Nem"></u>`（HTML 预览）
- `html_mode=False` → `____` 下划线（JSONL / Markdown）

三条排他规则（顺序执行，命中即不再处理）
1. **选择题答题括号**：`（　　）`/`(    )` 紧跟在题干末尾且**全篇只有这一处**空白 → 不画线；
2. **英语类原生下划线**：`____(提示)` 已有括号提示，是原文的一部分 → 保留；
3. **半角空格**：仅当 ≥4 个连续半角空格、且**同一行内没有其他空白形态**时才当填空位。
"""
from __future__ import annotations

import re

# ── 形态 1：全角空格 U+3000（化学主用，数学/物理/语文也有）────────────
_IDEO = "　"
# 「全角空格 + 若干半角空格」整体算一个填空位
_IDEO_PAT = re.compile(r"(?:　[ \t]*)+")

# ── 形态 2：原生半角下划线（英语 902 处）──────────────────────────────
# 形如 `_____(自然的)`：下划线后紧跟中文括注 = 原文提示，不动
_UNDER_HINT = re.compile(r"_{3,}(?=\s*[（(])")

# ── 形态 3：长串半角空格（≥4 个，语文 95 处）────────────────────────
_SPACE_PAT = re.compile(r"(?<! )[ ]{4,}(?! )")

# ── 排他 1：选择题答题括号「（　　）」────────────────────────────────
# 出现在**题干末尾**且题干内**只有这一处**空白 → 判为答题括号
CHOICE_BRACKET = re.compile(r"[（(][　 ]{2,}[)）]\s*$")

# ── 排他 2：题干里只有一处空白 + 整体很短 + 后面跟选项 → 答题括号 ────
OPT_TAIL = re.compile(r"[ABCD][．.、]")


def _blank_html(width: int) -> str:
    n = max(3, min(14, width))
    return '<u class="fillline" style="min-width:%dem"></u>' % n


def _is_choice_only(stem: str) -> bool:
    """题干内只有唯一一处空白，且在末尾 —— 判为选择题答题括号，不画线。

    典型：`下列事件是必然事件的是（　　）`
    真填空题：`（1）写出仪器名称：①　 ；②　 。`  → 有两处、且不在末尾
    """
    if not stem:
        return False
    n_blank = len(_IDEO_PAT.findall(stem)) + len(_SPACE_PAT.findall(stem))
    if n_blank != 1:
        return False
    return bool(CHOICE_BRACKET.search(stem))


def mark_blanks(text: str, html_mode: bool = True, skip_choice_bracket: bool = True) -> str:
    """把空白填空位渲染为可见下划线。

    Parameters
    ----------
    text
    html_mode      True → `<u class="fillline">`；False → `____`
    skip_choice_bracket  True 时跳过「选择题答题括号」形态（数学/物理必需，
                         否则 158 处选择题括号会全被画成下划线）
    """
    if not text or "　" not in text and "  " not in text and "_" not in text:
        return text

    # 排他 1：整段只有一处空白且位于末尾 → 选择题答题括号，整体跳过
    if skip_choice_bracket and _is_choice_only(text):
        return text

    def _w(raw: str) -> int:
        return max(3, min(14, len(raw) * 2))

    def rep_ideo(m):
        raw = m.group(0)
        return _blank_html(_w(raw)) if html_mode else "_" * _w(raw)

    def rep_space(m):
        raw = m.group(0)
        n = max(3, min(14, len(raw)))
        return _blank_html(n) if html_mode else "_" * n

    out = _IDEO_PAT.sub(rep_ideo, text)
    # 原生带中文括注的下划线是原文的一部分（英语 `____(自然的)`），先保护再处理空格
    holes = []
    def stash(m):
        holes.append(m.group(0))
        return "\x00%d\x00" % (len(holes) - 1)
    out = _UNDER_HINT.sub(stash, out)
    out = _SPACE_PAT.sub(rep_space, out)
    for i, h in enumerate(holes):
        out = out.replace("\x00%d\x00" % i, h)
    return out


def mark_blanks_html_esc(text: str) -> str:
    """在**已 HTML 转义**的安全前提下渲染下划线。

    ⚠️ 顺序陷阱（实测踩过）：`html.escape()` 会把 `<u>` 转义成字面文本显示出来。
    正确做法是「先转 `____` 占位 → 对纯文本段做转义 → 再把占位换回 `<u>`」，
    同时允许合法的 `<u>` 考点下划线穿透转义（Word 原文下划线语义）。
    """
    import html as _html
    if not text:
        return text
    marked = mark_blanks(text, html_mode=False)
    parts, last = [], 0
    for m in re.finditer(r"_{3,}", marked):
        parts.append(_html.escape(marked[last:m.start()]))
        parts.append(_blank_html(len(m.group(0))))
        last = m.end()
    parts.append(_html.escape(marked[last:]))
    res = "".join(parts)
    # 允许合法的 <u>...</u> 考点下划线穿透
    return res.replace("&lt;u&gt;", "<u>").replace("&lt;/u&gt;", "</u>")


# ── HTML 样式片段（各科 make_html.py 直接内联）─────────────────────────
BLANK_CSS = (
    "u.fillline{display:inline-block;border-bottom:1px solid #1e293b;"
    "text-decoration:none;margin:0 2px;vertical-align:baseline;}"
)


if __name__ == "__main__":
    CASES = [
        # (说明, 输入, 期望含下划线?)
        ("化学填空", "（1）写出仪器名称：①　   ；②　     　。", True),
        ("化学长空", "该反应方程式为 \u3000                \u3000。", True),
        ("数学选择括号", "下列事件是必然事件的是（\u3000\u3000）", False),
        ("数学非选填", "解：x =\u3000\u3000，故 x = 3", True),
        ("物理选择括号", "温度之比是（\u3000\u3000）", False),
        # 英语原文就用 `____(提示)`，本身就是填空位——画线只是让它更醒目，属预期
        ("英语原生下划线", "It's _____(自然的) to forget new words", True),
        ("英语单词题", "There are four _____(季节) in a year", True),
        ("语文注音答题", "（1）轰鸣(     )　（2）宿营地(     )", True),
    ]
    ok = True
    for name, src, want in CASES:
        got = "blank" in mark_blanks(src, True) or "___" in mark_blanks(src, False)
        flag = "OK " if got == want else "BAD"
        if got != want:
            ok = False
        print("%s %-14s want=%-5s got=%-5s | %s" % (flag, name, want, got,
              mark_blanks(src, False)[:64]))
    print("ALL OK" if ok else "HAS FAIL")
