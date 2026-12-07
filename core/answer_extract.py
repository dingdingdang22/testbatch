# -*- coding: utf-8 -*-
"""共享答案短文本提取器 —— 从解析正文中提炼「可直接入库」的短答案。

背景
----
落库质检闸门 G1 要求 `solution.answer` 非空且非占位语（不能出现
「见解析」「见详细答案」这类空话）。但四科试卷的答案标注格式差异极大：

| 学科 | 典型格式 | 难点 |
|:---|:---|:---|
| 数学 | `【解答】解：…故选：D．` / `故答案为：x=3` | 选择题答案在句尾；解答题答案分散在推导过程中 |
| 化学 | `【答案】A` | 规范，直接取 |
| 语文 | `【答案】` 后**换行**才跟内容（阅读题/作文题答案很长） | 单行正则抓不到 |
| 英语 | `【答案】11. D  12. D …` / `【答案】C` | 多题并列；部分段落答案缺失 |

本模块提供 `extract_answer(chunk, qtype)` 统一兜底策略，按学科优先级尝试，
彻底消灭占位答案。

修复记录 2026-12-07 R33（批次 20261207 数学7/8 段实证）：
  现象：答案区是「题号行 + 答案行」这类答案表、解析里既无「故选」也无
        「【答案】A」、题干又无内嵌括号的选择题，extract_answer 一律返回空串，
        最终落成占位语；`单选兜底（故/则/选）` 与 `多题并列` 两条规则被彻底绕过。
  根因：`_extract_answer_raw` 的 single_choice 分支在 R24b 内嵌括号判定之后
        多了一条**无条件** `return ""`，其后两条保底规则成为不可达死代码。
  修法：删除该无条件 return（内嵌括号判定仍排在最前，保持原意）；
        同时把恢复的两条兜底规则由「全 chunk 无锚定 search」改为「逐行
        re.match 行首锚定」，避免解析残留答案表与选项行误命中；补
        `__version__` 以便后续变更可追溯。
  影响面：仅恢复原本就存在、且语义正确方向的两条兜底规则，不改任何既有
        判据的匹配条件与优先级；对已能取到答案的题目零影响（可证回归见
        _tools/regress_answer_deadcode_BEFORE.json 与 ..._FIXED2.json）。
"""
from __future__ import annotations

import re
from typing import List, Optional

__version__ = "1.2.0"   # 2026-12-08 R34：answer_echoes_stem 新增形态 C（编号段逐字复述设问）

# ── R34 形态 C 专用（答案回显判据）──────────────────────────────────────
# 答案段的编号特征：（1）/①/N. 起头。真实分点答案的编号段内容是计算结果，
# 不会逐字重现在题干里；只有「把设问抄一遍当答案」才会。
_ECHO_NUM_HEAD = re.compile(
    r"^\s*(?:[（(]\s*\d+\s*[)）]|[①②③④⑤⑥⑦⑧⑨⑩]|\d+\s*[．.、])")

# 阅读/材料/科普题型指纹：这类题答案本就要引用原文，逐字命中原文本属正常，
# 不能当「题干回灌」处理（批次 20261208 中 1 条这类样本即因此有意豁免）。
_ECHO_READING_RE = re.compile(
    r"阅读短文|阅读材料|阅读下面|阅读下列|科普短文|【阅读材料】|回答问题|阅读后"
    r"|根据短文|短文内容")

# ── 占位语黑名单（出现即视为「未取到真答案」）─────────────────────────────
PLACEHOLDER = (
    "见解析", "见详细解析", "见答案", "见详细答案", "见详细答案与例文",
    "见详细参考答案", "见详细参考答案与范文", "见详细解答过程", "略",
    "解析略。", "待补充", "TODO", "无", "略。",
)

# ── 学科无关的强模式（优先级从高到低）──────────────────────────────────
# P0 显式标注：故选 / 故本题 / 答案为 / 参考答案
# 注意：LaTeX 版解析卷（M050/M087/M088 等）写「故选：$B$．」，$ 会挡住字母匹配，
# 导致掉到 P2 兜底、把【解答】里的「答」当结论句抓出「】解：$\because …」的垃圾。
# 修复（2026-10-04）：允许「故」与「选」之间夹带行内图片标记（如 故\x01image14.png\x01选D）
# 修复（2026-10-04）：多小问/填空答案内部常以分号「；」隔开各问各空，严禁在分号处腰斩截断，应提取至换行或下一个【标签】
_RE_CHOOSE = re.compile(r"故(?:\s*|\x01[^\x01]+\x01)*选[：:\s]*[（(]?[\s$]*([ABCD])[\s$]*[）)]?")
_RE_ANSWER_IS = re.compile(r"(?:答案|参考答案)[为是：:]+[ \t　]*([^\n【]{1,200})")# P1 语文/英语：跨行捕获 【答案】后的内容（最多取 3 行）
# 化学非选择题的【答案】常跨多行：
#   【答案】（1）CaCO₃+2HCl＝CaCl₂+H₂O+CO₂↑；
#   （2）干燥二氧化碳气体；
#   （3）CO₂+2NaOH＝Na₂CO₃+H₂O；
# 只取首行会丢掉 (2)(3)… 必须把连续的（1）(2)(3) 分点行合并成一块。
_RE_ANS_TAG_NL = re.compile(r"(?:【答案】|^[ \t]*(?:故答案为|故答案|参考答案|答案)[为是：:]+|\n[ \t]*(?:故答案为|故答案|参考答案|答案)[为是：:]+)\s*\n?([^\n]{1,200})")
_SUB_LINE = r"(?:[（(]\d{1,2}[）)]|[①②③④⑤⑥⑦⑧⑨⑩]|\d{1,2}[．.、])[^\n]*\n?"
_RE_ANS_BLOCK = re.compile(
    r"(?:【答案】|^[ \t]*(?:故答案为|故答案|参考答案|答案)[为是：:]+|\n[ \t]*(?:故答案为|故答案|参考答案|答案)[为是：:]+)\s*\n?"
    rf"((?:{_SUB_LINE})+)"
)
_RE_MULTI_GU = re.compile(r"(?:故答案为|故答案|故填|答案)[为是：:]+[ \t　]*([^\n。；;\t]+(?:[；;][^\n。；;\t]+)*)")
# P2 数学解答题：结论句
# 「答」不能吃进【解答】标签本身（否则捕获到「】解：…」），故加 (?<!【解) 前置约束
# 修复：加上 (?<!回) 的排除，防止把「仔细分析并回答：」里的「答：」误判为结论
# 修复：排除“故答案为：”、“故选”等已经被其他模式覆盖的常见句式，防止把“答案为”当作答案内容
_RE_RESULT = re.compile(r"(?:^|\n|。|；|\s)(?:解得|所以|故(?![选答])|因此|∴|答(?![案]))\s*[:：]?\s*([^\n。；;]{1,80})")
# P3 作文/开放题：示例
_RE_EXAMPLE = re.compile(r"(?:例文|参考范文|示例)\s*[:：]\s*([^\n]{1,120})")


def _strip_conclusion_prefix(s: str) -> str:
    """将解答句中的推导结论前缀精简为标准短答案。"""
    t = (s or "").strip()
    t = re.sub(r"^(?:直线\s*[A-Za-z0-9₁₂₃′]+的函数解析式(?:是|为)|函数的解析式(?:是|为)|这个函数的解析式(?:是|为)|所求(?:的)?(?:图形面积|面积|角度|长度|值|关系式)(?:是|为)|答[：:]?)\s*", "", t)
    # 处理 "S＝S四边形OBEC－S扇形OBC＝4√3－4/3π＝(12√3-4π)/3" 这类链式等号，取最后一个等号后的最终结果
    if "＝" in t or "=" in t:
        parts = re.split(r"[＝=]", t)
        if len(parts) >= 3:
            lhs = parts[0].strip()
            rhs = parts[-1].strip()
            if len(rhs) >= 1 and len(rhs) <= 45:
                if len(lhs) <= 6 and re.fullmatch(r"[A-Za-z₀-₉₁-₉]+", lhs):
                    t = rhs
                else:
                    t = rhs
    return t.strip(" 。．.;；,，")


def _extract_math_multi_or_proof(chunk: str, qtype: str) -> str:
    """从数学/理化解答题或证明题解析正文中提取结论性短答案。

    规则：
    1. 支持按 (1)/(2)/(3) 小问切分，逐问取最后的结论（∴/故/因此/所以/答/解得）；
       纯证明小问（含「证明：」或以「得证/相切/平行/垂直/全等/相等」收尾且无数值/表达式赋值）标为「(k)见解析」。
    2. 单问解答题取整段最后的结论句（支持 ∴）；纯证明题且解析完整时返回「证明见解析」。
    """
    if qtype in ("single_choice", "multiple_choice"):
        return ""
    txt = (chunk or "").strip()
    if not txt or "解析正文缺失" in txt:
        return ""

    # 切分小问：(1) / （1）（兼容「解：(1)...」同行写法）
    sub_pat = re.compile(r"(?m)(?:^|\n|(?<=解[:：])|(?<=证明[:：]))\s*([（(]\d{1,2}[）)])")
    matches = list(sub_pat.finditer(txt))
    if len(matches) >= 2:
        sub_ans = []
        for idx, m in enumerate(matches):
            lbl = m.group(1)
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(txt)
            seg = txt[start:end].strip()
            if not seg:
                continue
            # 判断是否为证明小问：末尾出现「相切/平行/垂直/全等/得证/成立」且最后一个结论不含等号赋值
            concls = list(_RE_RESULT.finditer(seg))
            last_c = _clean(concls[-1].group(1)) if concls else ""
            # 若该小问本身只有简短答案，例如 "(1)x＝1，(1，3)；"
            seg_plain = re.sub(r"\s+", " ", seg).strip(" ；;。")
            is_proof_seg = (
                bool(re.search(r"^(?:证明\s*[:：]|求证)|(?:相切|平行|垂直|全等|得证|仍成立|成立)[。．.]?$", seg_plain))
                and ("＝" not in last_c and "=" not in last_c)
            )
            if is_proof_seg:
                sub_ans.append(f"{lbl}见解析")
                continue
            if last_c:
                val = _strip_conclusion_prefix(last_c)
                if val and not _is_placeholder(val):
                    sub_ans.append(f"{lbl}{val}")
                    continue
            if len(seg_plain) <= 40 and not re.search(r"^(?:解|设|连接|过点|∵)", seg_plain):
                sub_ans.append(f"{lbl}{seg_plain}")
            elif re.search(r"相切|平行|垂直|全等|得证", seg_plain):
                sub_ans.append(f"{lbl}见解析")
        # 至少存在一个非纯见解析结论，或全部为有效小问
        if len(sub_ans) >= 2 and any("见解析" not in x for x in sub_ans):
            return "；".join(sub_ans)[:240]
        if len(sub_ans) >= 2 and all("见解析" in x for x in sub_ans):
            return "；".join(sub_ans)[:240]

    # 单问或未能按多问切分：取最后一个明确结论句（优先 ∴ / 所以 / 故 / 因此 / 解得 / 答）
    concls = list(_RE_RESULT.finditer(txt))
    if concls:
        last_c = _clean(concls[-1].group(1))
        val = _strip_conclusion_prefix(last_c)
        # 如果是纯证明结论（如 "BE与⊙O相切" / "OC∥BD" / "△OCE≌△OBE"），且开头含 "证明："
        if re.match(r"^\s*(?:【?\s*解答\s*】?\s*)?证明\s*[:：]", txt) and not re.search(r"[0-9]", val):
            return "证明见解析"
        if val and not _is_placeholder(val) and len(val) >= 1 and len(val) <= 60:
            # 过滤掉纯步骤性句子（如 "连接OC"、"过点O作..."）
            if not re.match(r"^(?:连接|作|过点|设|由|因为|根据)", val):
                return val

    if re.match(r"^\s*证明\s*[:：]", txt) and len(txt) >= 15:
        return "证明见解析"
    return ""


def _clean(s: str) -> str:
    s = re.sub(r"\[来源:[^\]\r\n]+\]?", "", (s or ""))
    s = re.sub(r"\[来源:学科网[a-zA-Z0-9_\s]*", "", s)
    s = re.sub(r"学科网\(www\.zxxk\.com\).*?", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.strip("　 。．.;；,，、")
    # ★ 2026-11-14：先把 <img> 标签整体占位，避免标签 style 里的半角分号
    #   （style="vertical-align:middle;height:22px;…"）被下面的分号切句规则当成
    #   句子分隔符，把答案截成半个标签（M185#Q27 / M186#Q18 / M186#Q27 实证：
    #   answer 只落到 `<img src="media/image226.png" style="vertical-align:middle`）。
    _held: list = []

    def _hold(m):
        _held.append(m.group(0))
        return "\x00%d\x00" % (len(_held) - 1)

    s = re.sub(r"<img\b[^>]*>", _hold, s)
    # 含 ①②③④ 或 (1)(2) 分点时，保留完整分点结构（语文阅读题答案常是「①…②…③…」）
    if not re.search(r"[①②③④⑤⑥⑦⑧⑨⑩（(]\s*\d+", s):
        m = re.match(r"^(.{1,80}?)(?:[。；;]|$)", s)
        if m:
            s = m.group(1).strip()
    s = re.sub("\x00(\\d+)\x00", lambda m: _held[int(m.group(1))], s)
    return s


def _is_placeholder(s: str) -> bool:
    if not s:
        return True
    t = s.strip()
    return t in PLACEHOLDER or len(t) < 1


def answer_echoes_stem(ans: str, stem: str) -> bool:
    """单一真源：判定 solution.answer 是否被题干污染（题干回灌）。

    供 make_jsonl（生成期硬拦截）、qc_gate（门禁期阻断）、
    audit_answer_mapping（审计期回归验证）共用，保证三处判据完全一致。

    修复记录 2026-12-08 R34（批次 20261208 数学8/数学7 段实证）：
      现象：`M8110` 全卷 36 题、`M7015#19`、`M7026#17` 等 39 题的
            `solution.answer` 是「把各小问的设问原样抄一遍」，形如
            `（1）8ab+2a；；（2）x²y+2xy﹣15y；；（3）9（x+2y）²﹣…；`
            并夹带「（2）先提公因式…」这类分析句，**没有任何计算结果**；
            真实分解结果只存在于解析。学生侧看不到答案。
      根因：旧判据只有两种形态——形态 A 要求「≥3 个分号段 + 70% 逐字落入
            题干 + 设问词（？/下列/为何值…）」，形态 B 要求「答案首段 ≥12 字
            是题干前缀」。设问回显型答案用的是 `（1）…；（2）…` 的**编号**
            而不是分号重排，且题干往往先有「因式分解：」引导行 → 答案首段
            不是题干前缀，两种形态都不命中，实测召回 **0/39**。
      修法：新增形态 C「编号段逐字复述设问」——答案里以（N）/①/N．编号起头
            的段，剥掉编号后长度 ≥6 且逐字出现在题干中，满足「≥2 段命中、
            命中合计 ≥12 字」即判定回灌。实测召回 **38/39**（唯一未命中为
            `【阅读材料】` 型题，按下方排除规则有意豁免）。
      护栏（防误伤，均为可证实测）：
        ① 阅读/材料/科普题指纹（阅读材料/短文/回答问题…）一律豁免——
           这类题答案本就要引用原文，逐字命中原文本属正常；
        ② 命中段合计 ≥12 字且 ≥2 段——排除「（1）A；（2）B」类极短真实分点答案；
        ③ 形态 A/B 完全保持原样，不删不改任何既有判据的匹配条件与优先级。
      回归：全库 29436 题双跑对照，**旧版命中而新版不命中 = 0**（零误伤），
            新增命中 40 条经逐条人工确认为「答案=题干复述」类真实缺陷；
            批次 20261208 的 39 条已确认缺陷由 0/39 提升至 38/39。
    """
    def _n(s) -> str:
        s = re.sub(r"<[^>]+>", "", str(s or ""))
        s = re.sub(r"\[来源:[^\]\r\n]+\]?", "", s)
        s = s.replace("【答案】", "").replace("【解析】", "")
        return re.sub(r"[\s\u3000]+", "", s)

    a, st = _n(ans), _n(stem)
    if not a or not st or len(a) < 12:
        return False
    segs = [x for x in re.split(r"[；;]", str(ans or "")) if x.strip()]

    # 形态 A（分号重排型）：题干被拆成 ≥3 段逐字回灌，且带设问/疑问特征。
    # 加设问特征是为了避开语文/英语阅读题的「示例答案」——它们常逐句引用
    # 原材料，但不会带「？/哪些/为何值」这类题干设问词。
    if len(segs) >= 3:
        hit = sum(1 for x in segs if _n(x) and _n(x) in st)
        if hit / len(segs) >= 0.7 and re.search(r"[？?]|下列|哪些是|为何值|设计一个|当n为", a):
            return True

    # 形态 B（前缀型）：答案整段就是题干的开头一段（G4.11 的严格版）。
    # ⚠️ 绝不能用「head in st」——语文材料题答案引用材料中部会全量误伤。
    head = _n(segs[0]) if segs else a
    if len(head) >= 12 and st.startswith(head):
        return True

    # 形态 C（2026-12-08 R34 新增）：编号段逐字复述设问。
    # 阅读/材料/科普题的答案本就要引用原文，逐字命中属正常，先豁免。
    if _ECHO_READING_RE.search(str(stem or "")):
        return False
    numbered_hits = 0
    hit_chars = 0
    for seg in re.split(r"[；;\n]", str(ans or "")):
        raw = seg.strip()
        if not raw or not _ECHO_NUM_HEAD.match(raw):
            continue
        core = _n(_ECHO_NUM_HEAD.sub("", raw))
        if len(core) < 6:
            continue
        if core in st:
            numbered_hits += 1
            hit_chars += len(core)
    return numbered_hits >= 2 and hit_chars >= 12


def _looks_like_stem_block(s: str) -> bool:
    """2026-11-10 M174 事故护栏：识别「题干复述块冒充答案」。

    典型形态：上游把题干首行贴了【答案】标签，P0_tag 于是把
    「题干； （1）…； （2）…； （3）…」整段用分号拼成候选答案。
    判据从严：必须有多个分号片段 + 明确的设问/疑问特征，
    避免误伤「（1）A；（2）90°；（3）…」这类真实分点答案。
    """
    if not s:
        return False
    segs = [x for x in re.split(r"[；;]", s) if x.strip()]
    if len(segs) >= 3 and re.search(r"[？?]|下列|哪些是|为何值|设计一个|当n为|下列说法", s):
        return True
    if len(s) >= 30 and re.search(r"哪些是|为何值时|请设计一个|下列事件中", s):
        return True
    return False


_IMG_TAG_RE = re.compile(r"<img\b[^>]*>")


def extract_answer(chunk: str, qtype: str = "", max_len: int = 120) -> str:
    """对外入口：先遮罩 <img> 标签，再走原抽取逻辑，最后还原。

    ★ 2026-11-14 新增遮罩层（M185#Q27 / M186#Q18 / M186#Q27 实证）：
      各分支正则普遍用 `[^\\n。；;]{1,80}` 这类「分号即断句」的字符类，而行内公式图
      的 style 属性本身就带半角分号（style="vertical-align:middle;height:22px;…"），
      于是答案被截成半个标签：`<img src="media/image226.png" style="vertical-align:middle`。
      遮罩后每个公式图只占一个短占位符，正则按语义断句，不再被标签内容干扰。
    """
    if not chunk:
        return ""
    _held: list = []

    def _hold(m):
        _held.append(m.group(0))
        return "\x01%d\x01" % (len(_held) - 1)

    masked = _IMG_TAG_RE.sub(_hold, chunk)
    out = _extract_answer_raw(masked, qtype, max_len)
    if not _held:
        return out
    return re.sub("\x01(\\d+)\x01", lambda m: _held[int(m.group(1))], out)


def _extract_answer_raw(chunk: str, qtype: str = "", max_len: int = 120) -> str:
    """从一题的解析正文中提炼短答案。

    Parameters
    ----------
    chunk  : 该题的完整解析文本（可含多行）
    qtype  : 题型，用于选择兜底策略（选择题优先取字母）
    """
    if not chunk:
        return ""

    # ── 选择题：只认选项字母（A~F），严禁吃进多小问分点答案 ─────────────────
    if qtype == "single_choice":
        m = _RE_CHOOSE.search(chunk)
        if m:
            return m.group(1)
        # 【答案】A 形式（支持前括号残缺如 答案】C，或带空格 【答 案】）
        m = re.search(r"[【\[]?\s*答\s*案\s*[】\]]?\s*[:：]?\s*[\$]?\s*([ABCD])(?![A-Za-z0-9])", chunk)
        if m:
            return m.group(1)
        # ★ 2026-12-07 R23b：答案表版式「题号行 + 答案行」（参考答案卷最常见写法）
        #   源卷答案区：
        #     1 / 2 / 3 / … / 15
        #     C / D / A / … / A
        #   上游 parse_solution 已按 R23 合成为 `1．C` 这样的单行块，
        #   但它既无「故选」也无「【答案】」、更无题干括号，既有判据全部落空，
        #   于是 15 道选择题答案全落成占位语 → G1.1 阻断 → 整卷被淘汰（CG11130 实证）。
        #   判据极窄（四重收窄，任一不满足即不回退）：
        #     ① 块的首个非空行就是 `NN．` 题号行；
        #     ② 题号后**只有一个** A-F 字母；
        #     ③ 该行到此结束（其后仅允许标点/空白/图片标记）；
        #     ④ 整块**不得再有其它题号行**（防多题并列块被当成单题答案）。
        _first = next((l.strip() for l in chunk.splitlines() if l.strip()), "")
        m_lone = re.match(
            r"^\d{1,2}\s*(?:[．、]|\.(?!\d))\s*([A-F])\s*"
            r"(?:[。．.，,；;、]|\s|\[IMG:[^\]]+\]|<img[^>]*>)*$",
            _first)
        if m_lone:
            _rest = [l for l in chunk.splitlines() if l.strip()][1:]
            _has_other_qnum = any(
                re.match(r"^\s*\d{1,2}\s*(?:[．、]|\.(?!\d))", l) for l in _rest)
            if not _has_other_qnum:
                return m_lone.group(1)

        # ★ 2026-12-07 R24b：题干括号内嵌答案（题答合一卷最常见写法）。
        #   现象：数学7 M7013 等卷 solution.txt 逐行照抄源卷：
        #         1.下列各式中是方程的是（C） / 11.…则甲队胜（B）
        #         → 上面三条判据全部落空，18 题答案全为占位「见解析」，
        #           G1/G1.1/G7 连锁阻断，整段 60 卷淘汰。
        #   判据（三重收窄，任一不满足即不回退）：
        #     ① 首行必须是 `NN．` 题号行（本题自述，不是解析正文）；
        #     ② 该行**以** `（X）`/`(X)` 收尾（其后只允许标点/空白/图片标记）；
        #     ③ X 仅 A-F 且括号内只有一个字母（排除「（1）」小问编号、
        #        排除「（AB）」多选、排除「（答案不唯一）」说明）。
        _head_line = next((l.strip() for l in chunk.splitlines() if l.strip()), "")
        if re.match(r"^\d{1,2}\s*(?:[．、]|\.(?!\d))", _head_line):
            m_embed = re.search(
                r"[（(]\s*([A-F])\s*[）)]"
                r"(?:\s|[。．.，,；;、]|\[IMG:[^\]]+\]|<img[^>]*>)*$",
                _head_line)
            if m_embed:
                return m_embed.group(1)
        # 多题并列答案：取该题号对应的字母
        # ★ 2026-12-07 R33：此处原先多了一个**无条件** `return ""`，使本条与下面的
        #   「故/则/选」兜底规则全部变成不可达死代码（Unreachable code）。
        #   后果：答案区只写「1. B  2. D  3. C」这类答案表、解析里既无「故选」
        #   也无「【答案】A」、题干又无内嵌括号的选择题，答案一律提取为空 →
        #   落成占位语（数学9/8/7 三段合计 434 题实证）。
        # ★ 2026-12-07 R33b：恢复本条时必须同时**行首锚定收窄**。原正则
        #   r"(\d{1,2})[.．\s]+([ABCD])\b" 无行首约束，在真实卷面上有三类误命中：
        #     a) 解析残留答案表「…可得：A　9.D。故正确选项为：A。」→ 命中 9.D 返回 D
        #     b) 解析残留答案表「…可得：C．11．B．」→ 命中 11．B 返回 B
        #     c) 题干/选项行「A．y=（x﹣2）²+3\tB．y=…」→ 命中 3\tB 返回 B
        #   收窄后：必须以 `NN.` / `NN．` / `NN、` 开头（题号后**必须**是句点类分隔符，
        #   不能是空白/制表符，从而排除选项行），且字母之后不得紧跟字母数字或 `<`。
        for _ln in chunk.splitlines():
            m = re.match(r"^\s*(\d{1,2})\s*(?:[．、]|\.(?!\d))\s*([ABCD])\b(?![A-Za-z0-9<])", _ln)
            if m:
                return m.group(2)
        # 单选题兜底：只认**行首**的结论句式（故/则/选/答案/应选/故选）。
        # ★ 2026-12-07 R33b：同样加行首锚定 —— 无锚定版会把逐项排除说明
        #   「故A错误；B、…」当成结论（M218 实证：解析逐项判错，末句才给结论）。
        for _ln in chunk.splitlines():
            m_fallback = re.match(
                r"^\s*(?:(?:故选|应选|故答案|答案)(?:为|是)?|(?:故|则|选)(?:为|是|[:：]))"
                r"\s*[:：]?\s*([A-F])(?![A-Za-z0-9])", _ln)
            if m_fallback:
                return m_fallback.group(1)
        return ""

    # ── P0_tag：总括性【答案】标签优先（截取到下一个【分析/解析/详解/解答/点评/考点/名师点睛】之前）
    # 支持单行包含多小问，或多行换行分点，彻底防止答案被中间局部的「故答案为：」截胡
    m_tag = re.search(r"[【\[]答案[】\]]\s*(.*?)(?=[【\[](?:分析|解析|详解|解答|点评|考点|名师点睛|点睛|点拨|方法总结|规律总结|知识链接)|$)", chunk, re.S)
    if m_tag:
        ans_raw = m_tag.group(1).strip()
        lines_b = [l.strip().rstrip("；; ") for l in ans_raw.splitlines() if l.strip()]
        # 排除包含分析推导说明词的长句或首行已有答案后的纯图推导行
        clean_lines = []
        for l in lines_b:
            if re.search(r"^(?:根据|因为|由题可知|综上|说明|故答案|故填)[：:，,]", l) or (len(l) > 120 and "src=" not in l):
                break
            # 若已有文本答案，过滤掉后续纯图片标签行（推导图）
            if clean_lines and re.match(r"^(?:\[IMG:[^\]]+\]|<img[^>]+>|\s)+$", l):
                continue
            clean_lines.append(l)
        if clean_lines:
            cand = "；".join(clean_lines)
            cand = re.sub(r"\[来源:[^\]\r\n]+\]?", "", cand).strip(" ；;，,。")
            if not _is_placeholder(cand) and len(cand) >= 2:
                # 排除多题并列选择题答案表（如 1.B 2.D 3.C）
                if not re.fullmatch(r"(?:\d{1,2}\s*[．.、:：]\s*[A-D]\s*)+", cand):
                    # ★ 题干块冒充答案时拒绝返回，让后续规则继续找真答案；
                    #   若全无真答案，调用方会落入显式占位，绝不把题干写进 answer。
                    if not _looks_like_stem_block(cand):
                        return cand[:max_len * 3]

    # ── P0a 多行分点答案块（故答案为：\n（1）…\n（2）… 或 参考答案：\n（1）…）
    m = _RE_ANS_BLOCK.search(chunk)
    if m:
        lines_b = [l.strip().rstrip("；; ") for l in m.group(1).splitlines() if l.strip()]
        clean_lines = []
        for l in lines_b:
            if any(k in l for k in ("根据", "因为", "由题可知", "说明", "故答案：", "故填：")) or (len(l) > 120 and "src=" not in l):
                break
            clean_lines.append(l)
        # 必须是至少两行分点，或者单行内含有至少两个小问标记
        if len(clean_lines) >= 2 or (clean_lines and len(re.findall(r"[（(]\d{1,2}[）)]", clean_lines[0])) >= 2):
            cand = "；".join(clean_lines)
            if not _is_placeholder(cand) and len(cand) >= 2:
                return cand[:max_len * 3]

    # ── P0b 多小问分散答案归并（如第(1)问后写「故填：A」、第(2)问后写「故答案：B」）
    m_multi = _RE_MULTI_GU.findall(chunk)
    if len(m_multi) >= 2:
        numbered = [f"（{i}）{it.strip().rstrip('；; ')}" if not re.match(r"^[（(]\d+[）)]", it.strip()) else it.strip().rstrip("；; ") for i, it in enumerate(m_multi, 1)]
        merged_multi = "；".join(numbered)
        if not _is_placeholder(merged_multi):
            return merged_multi[:max_len * 2]

    # ── P0 显式结论单行（如「故答案为：（1）冰川融化；全球气候变暖；植树造林；（2）元素；」）
    m = _RE_ANSWER_IS.search(chunk)
    if m and not _is_placeholder(m.group(1)):
        cand = _clean(m.group(1))
        cand = cand.strip().lstrip("：:，,。.；; ").rstrip("。；; \t")
        if not _is_placeholder(cand):
            return cand[:max_len * 2]

    # ── P0_inline：题干内嵌填空答案（如 C010 Q17，解析卷在【分析】前题干中直接填好各空）
    head = re.split(r"【(?:分析|解答|解析|点评|详解|解答过程)】", chunk)[0]
    inls = [t.strip() for t in re.findall(r"　([^　]{1,60})　", head)]
    inls = [t for t in inls
            if t and not re.fullmatch(r"[（(]?\s*(填|选出|写|答案|选填)?\s*[）)]?", t)
            and not re.search(r"填[“\"]", t)
            and not re.fullmatch(r"[\s．。，、；：:（）()【】…—\-\*]*", t)]
    if len(inls) >= 2:
        numbered = [f"（{i}）{t}" if not re.match(r"^[（(]\d+[）)]", t) else t for i, t in enumerate(inls, 1)]
        merged_inl = "；".join(numbered)
        if not _is_placeholder(merged_inl):
            return merged_inl[:max_len * 2]

    # ── 计算题：无完整分点答案块时，只认最后落定的数值结论（「设…解：…」整句不能当答案）────
    if qtype == "calculation":
        # 优先取 x＝… / 分数 / 百分数 / 带单位的数值，取最后一个（结论句）
        ms = re.findall(r"[A-Za-z]?\s*=\s*\d+(?:\.\d+)?\s*[a-zA-Z%％]?|"
                        r"\d+(?:\.\d+)?\s*(?:%|％|g\b|千克|吨|t\b)", chunk)
        if ms:
            cand = _clean(ms[-1]).lstrip("＝=：:")
            if not _is_placeholder(cand):
                return cand[:max_len]
        # 其次取「为…」型结论末尾
        m = re.search(r"(?:为|是|约为)\s*([^\n。；;]{1,30})$", chunk.strip())
        if m and not _is_placeholder(m.group(1)):
            return _clean(m.group(1))[:max_len]

    # ── P1：【答案】标签单行（允许换行）────────────────────────────────────
    m = _RE_ANS_TAG_NL.search(chunk)
    if m:
        cand = _clean(m.group(1))
        if not _is_placeholder(cand):
            return cand[:max_len]

    # ── P2：结论句 ────────────────────────────────────────────────────
    if qtype in ("short_answer", "calculation", "proof"):
        math_ans = _extract_math_multi_or_proof(chunk, qtype)
        if math_ans and not _is_placeholder(math_ans):
            return math_ans[:max_len * 2]

    concls = list(_RE_RESULT.finditer(chunk))
    if concls:
        cand = _clean(concls[-1].group(1))
        if not _is_placeholder(cand) and len(cand) >= 2:
            return cand[:max_len]

    # ── P3：示例/范文 ─────────────────────────────────────────────────
    m = _RE_EXAMPLE.search(chunk)
    if m:
        cand = _clean(m.group(1))
        if not _is_placeholder(cand):
            return cand[:max_len]

    # ── P0.5：题干内嵌填空答案（解析卷无【答案】段时）────────────────
    # 形如「…都由　元素　（填"元素"、"原子"或"分子"，下同）组成。…的化学方程式为　4Fe+3O₂═2Fe₂O₃　。」
    # 或 C009 Q20：「…物质A的化学式为　KMnO₄　；反应②的类型为　分解　反应」
    # 判据：只取【分析】/【解答】/【点评】**之前**的部分（那是题干复述，填空位里就是答案），
    # 提取全角空格 `　` 夹住的短文本，拼接成答案。
    head = re.split(r"【(?:分析|解答|解析|点评|详解|解答过程)】", chunk)[0]
    inl = [t.strip() for t in re.findall(r"　([^　]{1,40})　", head)]
    # 过滤掉「填“元素”、“原子”或“分子”」这类括号说明、空括号、纯符号
    inl = [t for t in inl
           if t and not re.fullmatch(r"[（(]?\s*(填|选出|写|答案)?\s*[）)]?", t)
           and not re.search(r"填[“\"]", t)
           and not re.fullmatch(r"[\s．。，、；：:（）()【】…—\-\*]*", t)]
    if inl:
        seen = []
        for t in inl:
            if t not in seen:
                seen.append(t)
        merged = "；".join(seen)
        if len(merged) >= 2:
            return merged[:max_len * 2]

    # ── P0.6：题干后的无标签分点答案串（解析卷某些卷把答案直接排在题干下）──
    # 形如「17．CaCO₃+2HCl===CaCl₂+CO₂↑+H₂O    C    控制反应的开始与停止    量筒    b」
    # 注意：chunk 的**第一行也是「NN．」题号行**，所以必须取最后一个匹配，不能用 search。
    # 注意：chunk 的**第一行也是「NN．」题号行**，所以必须取**最后一个匹配的 group(2)**，
    # 且要用 finditer（findall 只返回 group(1) 题号，内容全丢）。
    tails = re.finditer(r"(?m)^(\d{1,2})．([^\n]{8,})$", head)
    last = None
    for mt in tails:
        last = mt.group(2)
    if last:
        cand = re.split(r"【", last)[0].strip()
        # 答案串不会以「（1）（2）」分点开头，也不会含「下列」等题干引导语
        if (len(cand) >= 4 and not _is_placeholder(cand)
                and not re.match(r"^[（(]\s*\d", cand)
                and not re.search(r"(下列|回答下列|请回答)", cand)):
            # ⚠️ 护栏：「注意事项 / 考生须知 / 填涂说明」区块的编号行（1.答卷前…）
            # 也符合 `^NN．` 形态，绝不能当答案。题干类文本一律排除。
            if re.search(r"(答卷前|答题卡|填涂|涂黑|橡皮擦|本试卷上无效|"
                         r"考试结束|注意事项|考生须知|考试时间|满分)", cand):
                pass
            else:
                return _clean(cand)[:max_len * 2]

    # ── 最终兜底：取【答案】或"故答案为："所在行的下一段非空文本 ─────────────────────
    lines = [l.strip() for l in chunk.splitlines() if l.strip()]
    
    # 支持形如 "故答案为：" 的多行答案块
    for i, l in enumerate(lines):
        if l.startswith("故答案为：") or l.startswith("答案为："):
            rest = l.split("：", 1)[-1].strip() if "：" in l else ""
            if not _is_placeholder(rest):
                return _clean(rest)[:max_len]
            # 提取后续所有的行，直到遇到【】标签或者空行
            ans_block = []
            for j in range(i + 1, len(lines)):
                if lines[j].startswith("【"):
                    break
                ans_block.append(lines[j].strip())
            if ans_block:
                return " ".join(ans_block)[:max_len]

    for i, l in enumerate(lines):
        if l.startswith("【答案】"):
            rest = l[len("【答案】"):].strip()
            if not _is_placeholder(rest):
                return _clean(rest)[:max_len]
            if i + 1 < len(lines):
                nxt = lines[i + 1]
                if not _is_placeholder(nxt) and not nxt.startswith("【"):
                    return _clean(nxt)[:max_len]

    # ── P4 语文典型版式：解析卷里 `NN．题干` 之后紧跟的一行同号内容即答案 ──
    if len(lines) >= 2:
        m0 = re.match(r"^(\d{1,2})[．.、]\s*(.+)$", lines[0])
        if m0:
            qno = m0.group(1)
            for l in lines[1:3]:
                m1 = re.match(r"^(\d{1,2})[．.、]\s*(.+)$", l)
                if m1 and m1.group(1) == qno:
                    cand = _clean(m1.group(2))
                    if not _is_placeholder(cand) and len(cand) >= 2:
                        return cand[:max_len]

    # ── P5 单行点拨型（11．等边三角形\n点拨：...）与极简【解答】单结论行 ──
    if len(lines) >= 2 and re.match(r"^(?:点拨|提示|解析|注)[：:]", lines[1]):
        m_db = re.match(r"^\d{1,2}[．.、]\s*(.+)$", lines[0])
        if m_db:
            cand = _clean(m_db.group(1))
            if cand and not _is_placeholder(cand) and not _looks_like_stem_block(cand):
                return cand[:max_len]

    m_mini_sol = re.search(r"【解答】\s*(?:解|答)\s*[：:]\s*([^\n。；;]{1,40})[。．]?\s*(?=\n【点评】|\n【|$)", chunk)
    if m_mini_sol:
        cand = _clean(m_mini_sol.group(1))
        if (
            cand
            and not _is_placeholder(cand)
            and "\x01" not in cand
            and not re.match(r"^(?:设|由|作|连接|证明)", cand)
            and not cand.endswith(("=", "＝", "为", "是"))
        ):
            return cand[:max_len]

    return ""


def extract_answers_bulk(chunks: List[str], qtypes: List[str] = None) -> List[str]:
    """批量版。"""
    qtypes = qtypes or [""] * len(chunks)
    return [extract_answer(c, t) for c, t in zip(chunks, qtypes)]
