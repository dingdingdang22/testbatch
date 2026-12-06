# -*- coding: utf-8 -*-
"""R16 根治模块：Word EQ 域（w:instrText）→ 文本/Unicode 上下标。

背景（2026-12-06 化学高一/高二批次实证）：
    源 docx 中 `SO₄²⁻` 写作 `SO` + EQ 域 `eq \\o\\al(2－,4)`，
    反应箭头写作 `eq \\o(=====,\\s\\up7(高温))`。
    `build_papers.para_mixed()` 只遍历 w:t / m:t，**完全忽略 w:instrText**，
    于是化学式退化为裸 `SO`，反应箭头与条件（高温/催化剂/△）整体消失。
    实测 CG1076 卷 7 题、CG1078/CG1085/CG1093/CG1095 多题受影响。

设计原则（严格遵守 SOP §0.3 / §6.2.6）：
    1. 纯函数、无副作用：只接受 instrText 字符串，返回文本，不读写文件；
    2. 只做「还原」，不做「猜测」：无法识别的指令原样返回空串并计数（交由上层记录），
       绝不臆造化学式或答案；
    3. 优先输出 Unicode 上下标（与 build_papers 既有 SUP_MAP/SUB_MAP 一致），
       保证下游 make_html / make_jsonl / 前端渲染路径零改动；
    4. 反应箭头输出 `→` 并在其上/下方用括号注明条件，形如 `―→(高温)`，
       与源卷语义等价且可被文本化渲染。
"""
import re

SUP_MAP = str.maketrans(
    "0123456789+-=()n.",
    "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ.",
)
SUB_MAP = str.maketrans(
    "0123456789+-=()",
    "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎",
)

# Word EQ 中表示「减号/负号」的多种写法，统一成 ASCII '-'
_MINUS_TABLE = str.maketrans({
    "－": "-", "—": "-", "−": "-", "–": "-", "﹣": "-",
    "＋": "+",
})


def _find_matching(s, open_idx):
    depth = 0
    for i in range(open_idx, len(s)):
        ch = s[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _split_top(s):
    parts, depth, buf = [], 0, []
    for ch in s:
        if ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


def _to_sup(text):
    """把上标内容转为 Unicode 上标；不可映射字符原样保留。"""
    t = str(text).translate(_MINUS_TABLE).strip()
    out = []
    for ch in t:
        mapped = ch.translate(SUP_MAP)
        out.append(mapped)
    return "".join(out)


def _to_sub(text):
    t = str(text).translate(_MINUS_TABLE).strip()
    return "".join(ch.translate(SUB_MAP) for ch in t)


def _clean_condition(text):
    """反应条件文本清理：去空白、统一全角括号。"""
    t = str(text).replace("\u3000", " ").strip()
    t = re.sub(r"\s+", " ", t)
    return t


# ---------------------------------------------------------------------------
# 各 EQ 指令的还原器
# ---------------------------------------------------------------------------

def _conv_o_al(inner):
    """`\\o\\al(上标,下标)` → 化学式上下标（Unicode）。

    例：`\\o\\al(2－,4)` → `²⁻₄`；`\\o\\al(－,3)` → `⁻₃`
    """
    parts = _split_top(inner)
    if len(parts) != 2:
        return None
    sup_raw, sub_raw = parts[0], parts[1]
    sup = _to_sup(sup_raw) if sup_raw.strip() else ""
    sub = _to_sub(sub_raw) if sub_raw.strip() else ""
    if not sup and not sub:
        return None
    return sub + sup          # 化学式习惯：先下标后电荷（SO₄²⁻）


def _conv_o(inner):
    """`\\o(base, over, under)` → 反应箭头 / 上标 / 下标 叠置。

    三种真实形态（本批实测）：
      A. `\\o(=====,\\s\\up7(高温))`            → `==(高温)==`  (等号+条件)
      B. `\\o(――→,\\s\\up7(光照))`              → `―→(光照)`
      C. `\\o(――→,\\s\\up7(NaOH),\\s\\do5(△))`  → `―→(NaOH/△)`  上条件+下条件
      D. `\\o(,\\s\\up7(催化剂),\\s\\do5(△))`   → `(催化剂/△)`   仅条件，无箭头
    """
    parts = _split_top(inner)
    if not parts:
        return None
    base = parts[0].strip()
    overs, unders = [], []
    for extra in parts[1:]:
        e = extra.strip()
        m = re.match(r"\\s\\up\d*\s*\((.*)\)\s*$", e, re.S)
        if m:
            overs.append(_clean_condition(m.group(1)))
            continue
        m = re.match(r"\\s\\do\d*\s*\((.*)\)\s*$", e, re.S)
        if m:
            unders.append(_clean_condition(m.group(1)))
            continue
        if e:
            overs.append(_clean_condition(e))

    cond = "/".join([c for c in overs + unders if c])

    # 无底符（纯条件槽）：输出条件括号
    if not base:
        return "(%s)" % cond if cond else None

    # 等号型：`=====` / `===`
    if re.fullmatch(r"=+", base):
        arrow = "=" * len(base)
        return "%s(%s)%s" % (arrow, cond, arrow) if cond else arrow

    # 箭头型：`――→` / `―→` / `→`
    if "→" in base or "←" in base or "⇌" in base:
        core = base.replace("―", "―")
        # 收敛为单箭头形态：`―→`
        if "⇌" in core:
            sym = "⇌"
        elif "←" in core:
            sym = "←"
        else:
            sym = "―→"
        return "%s(%s)" % (sym, cond) if cond else sym

    # 其它底符（分式线、长横等）：保留底符并附条件
    return "%s(%s)" % (base, cond) if cond else base


def _conv_s(inner, kind):
    """`\\s\\up N(...)` / `\\s\\do N(...)` → Unicode 上/下标。"""
    if kind == "up":
        return _to_sup(inner)
    return _to_sub(inner)


def _conv_f(inner):
    """`\\f(分子,分母)` → `分子/分母`（文本化，避免引入 LaTeX 依赖）。"""
    parts = _split_top(inner)
    if len(parts) < 2:
        return None
    num = _conv1(parts[0]).strip()
    den = _conv1(",".join(parts[1:])).strip()
    if not num or not den:
        return None
    # 简单分子/分母直接写 a/b；含运算或空格时加括号
    wrap = lambda s: s if re.fullmatch(r"[A-Za-z0-9₀-₉⁰-⁹⁺⁻²³⁴.]+", s) else "(%s)" % s
    return "%s/%s" % (wrap(num), wrap(den))


def _conv_r(inner):
    """`\\r(被开方数)` → `√(...)`；`\\r(根指数,被开方数)` → `根指数√(...)`。"""
    parts = _split_top(inner)
    if not parts:
        return None
    if len(parts) >= 2:
        idx = _conv1(parts[0]).strip()
        rad = _conv1(",".join(parts[1:])).strip()
        return "%s√(%s)" % (idx, rad)
    return "√(%s)" % _conv1(parts[0]).strip()



def _conv1(expr, _depth=0):
    """便利包装：只取还原文本；不可还原时返回空串（丢弃）。"""
    t, ok = _convert(expr, _depth)
    return t if ok else ""


def _conv_b(inner):
    """`\\b\\lc(\\{)\\rc(\\})...(body)` 定界符：剥壳保留内容。

    真实形态（CG1085 实证）：`\\b\\lc\\(\\rc\\)(\\a\\vs4\\al\\co1(x＋\\f(y,4)))`
    —— lc/rc 的定界符本身就是括号，body 在**最后一个**顶层括号内。
    旧实现把整段当 body，会把 `\\rc\\(\\a\\vs4...` 源码泄露出去。
    """
    s = inner.strip()
    # 形态 `\\(\\rc\\)(BODY)` → 取 BODY
    m = re.match(r"^\\\(\s*\\rc\s*\\\)\s*\((.*)\)\s*$", s, re.S)
    if m:
        return _conv1(m.group(1))
    # 形态 `(BODY)` → 取 BODY
    m = re.match(r"^\((.*)\)\s*$", s, re.S)
    if m:
        return _conv1(m.group(1))
    return _conv1(s)


def _strip_residual(expr):
    """清除无法识别的 EQ 残余源码（绝不泄露到正文）。

    安全底线：宁可丢一个公式，也不能让学生看到 `\\f(V2V4` 这类源码。
    """
    # 去掉所有 `\\xx` 形式的控制字与 `\\xxN`
    out = re.sub(r"\\\\(?:[a-zA-Z]+\d*)+\s*", "", expr)
    # 去掉孤立的反斜杠
    out = out.replace("\\", "")
    return out


def _convert(expr, _depth=0):
    """递归还原一段 EQ 指令体（不含前导 `eq `）。

    返回 (text, ok)：ok=False 表示存在无法完整还原的片段（括号未闭合 /
    未知指令 / 残留控制字），调用方必须**整体丢弃**，绝不泄露源码。
    """
    if not expr or _depth > 12:
        return "", False

    out, pos = [], 0
    ok = True
    pat = re.compile(
        r"\\o\\al\s*\("          # 1 化学式上下叠置
        r"|\\o\s*\("             # 2 上下叠置（箭头/等号）
        r"|\\s\\(up|do)\d*\s*\("  # 3 上/下标
        r"|\\f\s*\("             # 4 分式
        r"|\\r\s*\("             # 5 根式
        r"|\\b\\lc[^(]*\("        # 6 定界
        r"|\\a(?:\\[a-z]+\d*)*\s*\("  # 7 阵列（\a\vs4\al\co1(...)）
    )
    while pos < len(expr):
        m = pat.search(expr, pos)
        if not m:
            tail = expr[pos:]
            if "\\" in tail:
                ok = False
            else:
                out.append(tail)
            break
        lead = expr[pos:m.start()]
        if "\\" in lead:
            ok = False
        else:
            out.append(lead)
        open_idx = m.end() - 1
        close_idx = _find_matching(expr, open_idx)
        if close_idx == -1:
            # 括号未闭合（源 docx 本身损坏，CG1085 实证 `eq \\f(V2V4`）：整体丢弃
            return "", False
        inner = expr[open_idx + 1:close_idx]
        token = m.group(0)
        pos = close_idx + 1

        conv = None
        if token.startswith("\\o\\al"):
            conv = _conv_o_al(inner)
        elif token.startswith("\\o"):
            conv = _conv_o(inner)
        elif token.startswith("\\s\\"):
            kind = "up" if "up" in token else "do"
            sub_t, sub_ok = _convert(inner, _depth + 1)
            if not sub_ok:
                return "", False
            conv = _conv_s(sub_t, kind)
        elif token.startswith("\\f"):
            conv = _conv_f(inner)
        elif token.startswith("\\r"):
            conv = _conv_r(inner)
        elif token.startswith("\\b\\lc"):
            conv = _conv_b(inner)
        elif token.startswith("\\a"):
            conv, sub_ok = _convert(inner, _depth + 1)
            if not sub_ok:
                return "", False
        if conv is None or "\\" in conv:
            return "", False
        out.append(conv)
    return "".join(out), ok


def eq_instr_to_text(instr):
    """把一段 `w:instrText` 内容（形如 `eq \\o\\al(2－,4)`）还原为可读文本。

    返回 (text, unknown_flag)：
        text         还原结果（无法识别时为空串）
        unknown_flag 是否存在无法识别的指令（供上层统计，不改变判定）
    """
    if not instr:
        return "", False
    s = str(instr).strip()
    if not s:
        return "", False
    # 一条 instrText 里可能串联多条 `eq ...`（实测 CG1076#4 有 3 条）
    pieces = re.split(r"(?i)\beq\s+(?=\\)", s)
    texts, unknown = [], False
    for piece in pieces:
        p = re.sub(r"(?i)^\s*eq\s+", "", piece).strip()
        if not p:
            continue
        if not p.startswith("\\"):
            unknown = True
            continue
        res, ok = _convert(p)
        # 安全底线：无法完整还原（括号未闭合 / 未知指令 / 残留控制字）时整体丢弃，
        # 宁可少一个公式，也绝不让 `\\f(V2V4` 这类 EQ 源码流入正文。
        if res and ok and "\\" not in res:
            texts.append(res)
        else:
            unknown = True
    return "".join(texts), unknown


def _selftest():
    """内置自测：每次改动本模块必须全绿（SOP §0.4 / §6.2.6）。"""
    cases = [
        ("eq \\o\\al(2－,4)", "₄²⁻"),
        ("eq \\o\\al(－,3)", "₃⁻"),
        ("eq \\o\\al(2－,3)eq \\o\\al(2－,4)", "₃²⁻₄²⁻"),
        ("eq \\o(=====,\\s\\up7(高温))", "=====(高温)====="),
        ("eq \\o(――→,\\s\\up7(光照))", "―→(光照)"),
        ("eq \\o(――→,\\s\\up7(NaOH),\\s\\do5(△))", "―→(NaOH/△)"),
        ("eq \\o(,\\s\\up7(催化剂),\\s\\do5(△))", "(催化剂/△)"),
        ("eq \\f(1,2)", "1/2"),
        ("eq \\r(3)", "√(3)"),
    ]
    ok = 0
    for src, want in cases:
        got, unk = eq_instr_to_text(src)
        flag = "OK " if got == want else "BAD"
        if got == want:
            ok += 1
        print("%s  %-46r -> %-24r want %-24r unk=%s" % (flag, src, got, want, unk))
    print("PASS %d/%d" % (ok, len(cases)))
