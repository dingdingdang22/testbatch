# -*- coding: utf-8 -*-
r"""core/table_render.py — 题库数据表渲染的唯一共享层（2026-11-18 新增）

## 为什么需要这个模块（根因）

题库此前存在 **4 套彼此独立的表格实现**，各自决定落库格式：

| 位置 | 函数 | 落库产物 | 前端能否渲染 |
| --- | --- | --- | --- |
| `work_phys9_scan/make_jsonl.py` | `table_html()` | `<table class="data">` | ✅ |
| `work_math9_scan/make_jsonl.py` | `m.table_to_html()` | `<table class="qtable">` | ✅ |
| `work_chem9_scan/make_jsonl.py` | `m.table_to_md()` | **Markdown 竖线** | ❌ |
| `work_eng9_scan/make_jsonl.py` | `table_to_md()` | **Markdown 竖线** | ❌ |

前端/平台渲染的是 HTML 片段（平台既有 smartedu 数据一律 `<table border="1" ...>`），
**不解析 Markdown 表格**。因此化学段落库的 `| 实验序号 | 实验1 |` 这类文本会被当成
普通文本逐行输出，显示为裸竖线——即 `Q_CHEM9_ABBC365577` 的表格失效。

物理段之前"修好过"，但那次修复只改在**物理段自己的 `make_jsonl.py`** 里，
化学段走的是另一条 `table_to_md()` 分支，所以对化学完全不生效。

## 本模块的口径

统一产出 **HTML `<table>`**，样式对齐平台既有数据（`border/cellspacing/cellpadding`
+ `border-collapse`），并对内联图片、空单元格、列宽不齐做兜底。
同时提供 `md_tables_to_html()` 把历史遗留的 Markdown 竖线表格**就地转成 HTML**，
用于存量数据修复与预览兜底。
"""

import html
import re

__all__ = [
    "render_table_html",
    "table_html_to_jsonl",
    "md_tables_to_html",
    "has_md_table",
    "TABLE_CSS",
]

# 平台既有数据（smartedu:*）的表格样式，作为权威契约基准
TABLE_STYLE = "border-collapse:collapse;text-align:center"
TABLE_ATTRS = 'border="1" cellspacing="0" cellpadding="4" style="%s"' % TABLE_STYLE

TABLE_CSS = """
table.qtable,table.data{border-collapse:collapse;margin:10px 0;font-size:14px;
 max-width:100%;text-align:center}
table.qtable td,table.data td{border:1px solid #d1d5db;padding:6px 10px;
 vertical-align:middle;word-break:break-word}
table.qtable tr:first-child td,table.data tr:first-child td{background:#f8fafc;
 font-weight:600}
"""

# Markdown 表格识别：至少一行含 "|" 并且存在分隔行 | --- | 或 |:--:|
_MD_SEP_RE = re.compile(r"^\s*\|?[\s:\-]*-{2,}[\s:\-|]*\|[\s:\-|]*$")
_MD_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_SAFE_INLINE_HTML_RE = re.compile(
    r'(<\/?(?:span|u|dot|sup|sub|img|br|b|i|strong|em)\b[^>]*>)',
    re.I
)


def _cell_text(c):
    """单元格取值：保留内联 <img>、<span class="qb-em-dot"> 着重号、<u> 画线句等合法富文本，其余转义。"""
    if c is None:
        return ""
    if isinstance(c, dict):
        s = str(c.get("text", "")).strip()
    else:
        s = str(c).strip()
    if not s:
        return ""
    # 内联图/公式标签原样保留（下游 fix_media / resolve_inline_imgs 还要处理）
    if "[IMG:" in s:
        return s
    parts = _SAFE_INLINE_HTML_RE.split(s)
    if len(parts) > 1:
        out = []
        for p in parts:
            if _SAFE_INLINE_HTML_RE.match(p):
                out.append(p)
            else:
                out.append(html.escape(p, quote=False))
        return "".join(out)
    return html.escape(s, quote=False)


def _normalize_row_cells(r, width, is_first_row=False):
    """对单行单元格做智能对齐与 colspan 规划，保证总跨列数恰好等于 width。"""
    if not r:
        return [("", width, 1)] if width > 0 else []
    if any(isinstance(c, dict) for c in r):
        out = []
        for c in r:
            if isinstance(c, dict):
                out.append((c.get("text", ""), c.get("colspan", 1), c.get("rowspan", 1)))
            else:
                out.append((c, 1, 1))
        return out

    cells = [str(c) if c is not None else "" for c in r]
    # 单独一行且总宽大于 1 -> 大标题整行合并
    if len(cells) == 1 and width > 1:
        return [(cells[0], width, 1)]

    # 若行长比 width 短
    if len(cells) < width:
        diff = width - len(cells)
        first = cells[0].strip()
        # 若位于首行或首格含特征表头词（如温度/℃、项目、实验等），说明首格跨了多个列
        if is_first_row or any(kw in first for kw in ("温度", "项目", "实验", "时间", "物质", "序号", "方案")):
            res = [(first, diff + 1, 1)]
            for c in cells[1:]:
                res.append((c, 1, 1))
            return res
        else:
            res = [(c, 1, 1) for c in cells]
            for _ in range(diff):
                res.append(("", 1, 1))
            return res

    # 长度等于 width：检查是否有首格后跟连续空单元格（来自 gridSpan 解包的占位）
    res = []
    i = 0
    n = len(cells)
    while i < n:
        c = cells[i]
        span = 1
        if i == 0 and is_first_row and c.strip():
            while i + 1 < n and not cells[i + 1].strip():
                span += 1
                i += 1
        res.append((c, span, 1))
        i += 1
    return res


def render_table_html(rows, cls="qtable", attrs=None, header=True):
    """把二维数据表渲染成 HTML `<table>`，全学科唯一入口。

    rows: list[list[str]] 或 list[list[dict]]，第一行视为表头。
    cls:  表格 class。统一用 `qtable`；`data` 为兼容物理段旧产物保留。
    attrs: 额外属性串；默认给平台同款 border/cellspacing/cellpadding。
    """
    if not rows:
        return ""
    body = [r for r in rows if r is not None]
    if not body:
        return ""

    width = 0
    for r in body:
        w = 0
        for c in r:
            if isinstance(c, dict):
                w += c.get("colspan", 1)
            else:
                w += 1
        if w > width:
            width = w
    if width == 0:
        return ""

    a = attrs if attrs is not None else TABLE_ATTRS
    out = ['<table class="%s" %s>' % (cls, a)]
    for idx, r in enumerate(body):
        cells_with_spans = _normalize_row_cells(r, width, is_first_row=(idx == 0))
        tds = []
        for item in cells_with_spans:
            txt = item[0]
            cspan = item[1] if len(item) > 1 else 1
            rspan = item[2] if len(item) > 2 else 1
            attrs_cell = []
            if cspan > 1:
                attrs_cell.append('colspan="%d"' % cspan)
            if rspan > 1:
                attrs_cell.append('rowspan="%d"' % rspan)
            attr_str = (" " + " ".join(attrs_cell)) if attrs_cell else ""
            tds.append("<td%s>%s</td>" % (attr_str, _cell_text(txt)))
        out.append("<tr>%s</tr>" % "".join(tds))
    out.append("</table>")
    return "".join(out)


def table_html_to_jsonl(rows):
    """JSONL 落盘用：与 render_table_html 同一产物（历史函数名兼容）。"""
    return render_table_html(rows)


def has_md_table(text):
    """判断文本里是否含 Markdown 竖线表格（含分隔行）。"""
    if not text or "|" not in text:
        return False
    lines = str(text).split("\n")
    return any(_MD_SEP_RE.match(l) and "|" in l for l in lines)


def _split_md_row(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    # 保留 <img ...> / \(..\) 内的竖线：先按未转义竖线切，再清理
    cells = re.split(r"(?<!\\)\|", s)
    return [c.replace("\\|", "|").strip() for c in cells]


def _merge_broken_table(text):
    """修复「同一张表被拆成 HTML 头 + Markdown 体」的复合形态。

    2026-11-18 实测形态（24 题）：

        <table ...><tr>实验步骤</tr><tr>I.<img ...></tr></table>   <- 已转好的表头+前几行
        | --- | --- | --- | --- |                                   <- 残留分隔行
        | I | 20mL | 淀粉0.5g | a |                                  <- 残留数据行

    首轮转换因「分隔行前一行不是数据行」而没有把 SEP 当作表格起点，
    于是表头被转成 HTML、数据行原样留在外面。正确处理是把残留 SEP+数据行
    **并入前一个相邻的 <table> 的末尾**，而不是再生成一张独立小表。
    """
    lines = text.split("\n")
    out = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        # 命中：当前行是分隔行，且上一个输出块以 </table> 结尾
        if i + 1 < n and _MD_SEP_RE.match(line) and "|" in line \
                and out and out[-1].rstrip().endswith("</table>"):
            rows = []
            j = i + 1
            while j < n and _MD_ROW_RE.match(lines[j]) and not _MD_SEP_RE.match(lines[j]):
                rows.append(_split_md_row(lines[j]))
                j += 1
            if not rows:
                out.append(line)
                i += 1
                continue
            tail = "".join(
                "<tr>%s</tr>" % "".join("<td>%s</td>" % _cell_text(c) for c in r)
                for r in rows
            )
            out[-1] = out[-1].rstrip()[: -len("</table>")] + tail + "</table>"
            i = j
            continue
        out.append(line)
        i += 1
    return "\n".join(out)


def md_tables_to_html(text, cls="qtable"):
    """把文本中的 Markdown 竖线表格就地转换为 HTML `<table>`。

    - 无表格则原样返回（幂等）。
    - 已是 HTML `<table>` 的片段不受影响。
    - 先修「HTML 头 + Markdown 体」的拆裂形态，再处理完整 Markdown 表格。
    - 用于：存量数据修复、预览渲染兜底、下游渲染器防呆。
    """
    if not text or not has_md_table(text):
        return text
    lines = str(text).split("\n")
    out = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        # 需要「当前是数据行」且「下一行是分隔行」才判定为表格起点
        if _MD_ROW_RE.match(line) and i + 1 < n and _MD_SEP_RE.match(lines[i + 1]) \
                and "|" in lines[i + 1]:
            rows = [_split_md_row(line)]
            j = i + 2
            while j < n and _MD_ROW_RE.match(lines[j]) and not _MD_SEP_RE.match(lines[j]):
                rows.append(_split_md_row(lines[j]))
                j += 1
            out.append(render_table_html(rows, cls=cls))
            i = j
        else:
            out.append(line)
            i += 1
    res = "\n".join(out)
    # 第二轮：合并「HTML 头 + SEP + 数据行」的拆裂形态
    return _merge_broken_table(res)


if __name__ == "__main__":
    demo = (
        "实验数据如下：\n"
        "| 实验序号 | 实验1 | 实验2 |\n"
        "| --- | --- | --- |\n"
        "| 水的质量(g) | 100 | 100 |\n"
        "| 溶液质量(g) | 180 | 200 |\n"
        "根据数据判断。"
    )
    print("has_md_table:", has_md_table(demo))
    print(md_tables_to_html(demo))
