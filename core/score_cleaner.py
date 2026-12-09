# -*- coding: utf-8 -*-
"""
统一分值标注清洗、题源标签剥离与单卷集中答案解构模块（全学科通用）
1. strip_score_annotations(text):
   识别并移除题目题干、选项、解析、答案或共享材料中附带的各类分值标注，如：
   - (12分)、（10分）、[5分]、【6分】、（4 分）、（2+2分）
   - （每空1分，共10分）、(本大题包括3小题，共34分)、（本题满分12分）
   - （</u><u>4分</u><u>）
   同时严格保护正文中含“分”字的科学/数学术语（如：质量分数、体积分数、分子、分解、10分钟、分液漏斗等）完好无损。
2. strip_source_tags(text):
   识别并移除题目题干开头（或句末）附带的与试题测量无关的题源/年份/地区/考情标签，如：
   - （2024·枣庄）、（2024·广州一模）、（24-25九年级上·山东青岛·期中）、【2020四川广安】、(北京东城区期末)
   - [答案含评分细则]、【情境素材·科学著作】、（·阜新）、（2020年安徽卷）
   同时严格保护纯数字小题号 (1)、图号 (甲)、题型标注 (多选)、数学算式 (2015+π)、坐标点 (x, y) 等。
3. clean_stem(text):
   全学科题干统一清洗入口：先剥离题源标签，再剥离分值标注。
4. preprocess_single_file_solution(text):
   针对「题答合一」单文件试卷（前半部分为原卷题干 1..N、后半部分在独立「答案 / 参考答案 / 答案以及解析」行后给出 1..N 答案与点拨），
   自动剥离前半部分原卷题干、展开同行多道选择题答案（如 1．B　2.D　3.B），防止答案区因题号重置 (n <= last_n) 被整块吞入最后一题。
5. clean_answer_text(ans, q_num, q_type):
   清洗答案字段中的分值标注、剥离冗余的本题题号前缀（如 "10．（1）..." -> "（1）..."），
   并切出并列答案串中属于当前题号 q_num 的部分（如 "21．C  22．（1）..." 在第 22 题中只取 "（1）..."）。
"""
import re

# 1. 匹配被 <u> 标签包裹的畸形括号分值，如 （</u><u>4分</u><u>）
_U_WRAPPED_SCORE_RE = re.compile(
    r'[（(\[【]\s*(?:</u>\s*)*<u[^>]*>\s*\d+(?:\.\d+)?\s*分\s*</u>(?:\s*<u[^>]*>)*\s*[）)\]】]'
)

# 2. 匹配标准括号/方括号/书名号内的分值标注
# 核心约束：括号内部不能跨行，必须包含“数字+分”，且“分”后面不能紧跟“子/钟/数/离/析/支/类/层/布/米/秒/度/成/之/立/明/别/散/解/化/配/割/段/式/母”等实义词字尾
_BRACKET_SCORE_RE = re.compile(
    r'[（(\[【]'
    r'[^）)\]】\n]{0,45}?'
    r'\d+(?:\.\d+)?(?:\s*\+\s*\d+(?:\.\d+)?)?\s*分'
    r'(?![子钟数离析支类层布米秒度成之立明别散解化配割段式母])'
    r'[0-9a-zA-Z\u4e00-\u9fa5，,、；;。．.！!？?\s/／+<>=-]{0,25}?'
    r'[）)\]】]'
)

# 3. 题源标签清洗特征词库
EXAM_KEYWORDS = (
    r'中考|高考|会考|学考|小升初|统考|联考|调考|调研|模拟|仿真|预测|诊断|'
    r'一模|二模|三模|四模|期末|期中|月考|周考|阶段|月测|开学|结业|毕业|学业水平|'
    r'真题|试卷|试题|练习|课时|单元|专项|常考|必刷|新题|基础卷|能力卷|选拔卷|提高卷|培优|'
    r'自主招生|竞赛|名校|实验班|重点班|提升|冲刺|素养|情境素材|新考法|新原创|原创|创新装置'
)
YEAR_PATTERN = r'(?:19\d{2}|20\d{2}|2[1-9]0\d|\d{2}[-~—_]\d{2}(?:学年)?|\d{2,4}[春秋]|\d{2,4}[-~—_]\d{2,4}(?:学年|学年度)?)'
REGION_KEYWORDS = (
    r'全国|北京|上海|天津|重庆|河北|山西|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|'
    r'山东|河南|湖北|湖南|广东|海南|四川|贵州|云南|陕西|甘肃|青海|内蒙古|广西|西藏|宁夏|新疆|'
    r'香港|澳门|台湾|宿迁|昆明|东莞|广州|深圳|眉山|曲靖|邯郸|钦州|泸州|营口|长沙|莆田|无锡|青岛|广元|江津|烟台|浦东新区|花溪|阜新|枣庄|茂名|承德|三明|'
    r'锦州|襄阳|大连|沈阳|哈尔滨|长春|太原|石家庄|郑州|武汉|南京|苏州|杭州|合肥|福州|厦门|南昌|济南|南宁|海口|成都|贵阳|拉萨|西安|兰州|西宁|银川|乌鲁木齐'
)
GRADE_KEYWORDS = r'(?:九年级|八年级|七年级|初三|初二|初一|高三|高二|高一|初中|高中|九全|九上|九下|八上|八下|七上|七下)'

# 匹配题干前缀：可选的前置题型标记（如（多选）） + 闭合题源标签（最大长度限制 45，防跨句子误吞正文）
_SOURCE_TAG_PREFIX_RE = re.compile(
    r'(^[ \t　]*(?:[（(\[【]\s*(?:多选|多选题|双选|不定项选择)\s*[）)\]】][ \t　]*)?)'
    r'([（(\[【]([^）)\n\]】]{2,45})[）)\]】][ \t　]*)'
)

# 匹配文本中任何位置内嵌的闭合括号题源标签（如换行后的考情标注、导语前的来源等）
_BRACKET_INLINE_RE = re.compile(r'[ \t　]*[（(\[【]([^）)\n\]】]{2,45})[）)\]】][ \t　]*')

# 匹配漏掉右括号的残缺考情标签前缀（如“（23-24九年级上·广东东莞·期中两个相同的容器...”）
_UNCLOSED_SOURCE_PREFIX_RE = re.compile(
    r'^[ \t　]*'
    r'([（(\[【]\s*(?:多选|多选题|双选|不定项选择)\s*[）)\]】][ \t　]*)?'
    r'([（(\[【]\s*'
    r'(?:(?:\d{2,4}[-~—_]\d{2,4}|\d{4}|\d{2}[春秋])(?:学年|学年度)?)?'
    r'[^\n。？！；（）()]{0,35}?'
    r'(?:期中|期末|月考|中考|高考|模拟|统考|联考|调研|测试|真题|学业水平|结业|一模|二模|三模|学考|会考)'
    r'[）)\]】]?[ \t　]*)'
)

# 匹配题干末尾附带的题源标签（如 ...than before.（2020年安徽卷））
_SOURCE_TAG_TAIL_RE = re.compile(
    r'[ \t　]*([（(\[【]([^）)\n\]】]{2,45}(?:中考|高考|期末|期中|月考|统考|联考|调研|真题|一模|二模|模拟|测试|卷))[）)\]】])[ \t　]*$'
)

# 4. 题答合一单卷尾段答案分界线
_ANS_DIVIDER_RE = re.compile(
    r'(?m)^[ \t　]*(?:【\s*参考答案(?:与解析|及解析|以及解析|解析)?\s*】'
    r'|【\s*答案(?:与解析|及解析|以及解析|解析)\s*】'
    r'|\[?\s*参考(?:答案|解答)(?:与解析|及解析)?\s*\]?'
    r'|答案(?:以及解析|与解析|及解析|解析)?[：:]?)[ \t　]*$'
)


def is_source_tag_inner(inner: str) -> bool:
    """精准判断括号内部文本是否属于题源/年份/地区/考情等干扰标签。"""
    s = inner.strip()
    if not s or len(s) > 40:
        return False

    # 1. 严格保护句子标点与常见题干实词/引导词（绝对不能误吞题干正文）
    if re.search(r'[。\n？！!？；;，,：:]', s):
        return False
    if re.search(r'(?:下列|如图|已知|关于|若|如果|两个|几个|装置|探究|小明|小华|小红|为了|请回答|实验中|证明|精确到|保留|表示|平衡)', s):
        return False

    # 2. 保护试题正文序号/代号：(1), (a), (A), (I), (甲), (一)
    if re.match(r'^(?:\d{1,3}|[a-zA-Z]|[ivxIVX]+|[甲乙丙丁戊己庚辛]|[一二三四五六七八九十])$', s):
        return False

    # 3. 保护题型提示语
    if s in ('多选', '单选', '双选', '多选题', '单选题', '不定项选择', '多项选择', '单项选择', '多选/单选'):
        return False

    # 4. 保护作图/填空/分值等题面指令
    if re.search(r'^(?:作图|画图|连线|填空|简答|计算|实验|选做|必做|附加题|共\s*\d+\s*分|每空\s*\d+\s*分|满分\s*\d+\s*分)', s):
        return False

    # 5. 保护数学/物理科学算式或坐标区间：如 (2015+π), (x, y), (1, 2), (2m-1)
    if re.search(r'[=+><≤≥±×÷/\\π]', s) or re.match(r'^-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?$', s) or re.search(r'\d+[a-zA-Z]', s):
        return False

    # 6. 常见垃圾排版提示与题型标记
    if '答案含评分细则' in s or '此处可播放相关音频' in s:
        return True
    if s in ('新题型', '原创题', '改编题'):
        return True

    has_year = bool(re.search(YEAR_PATTERN, s))
    has_exam = bool(re.search(EXAM_KEYWORDS, s))
    has_dot = bool(re.search(r'[·•]', s))
    has_region = bool(re.search(REGION_KEYWORDS, s))
    has_grade = bool(re.search(GRADE_KEYWORDS, s))

    # 必须至少命中两项核心维度（如：年份+地区、年份+考试、地区+考试、学段+考试等）
    matches = sum([has_year, has_exam, has_region, has_grade])
    if matches >= 2:
        return True
    if has_dot and (has_exam or has_region or has_grade):
        return True
    if has_exam and ('卷' in s or '题' in s or '省' in s or '市' in s):
        return True
    if has_year and (has_exam or has_region or has_grade):
        return True
    # 年份 + 分隔符(·/•) + 2~16位纯汉字地名/学校名（如 [2013·锦州]、(2021·苏州高新区实验初级中学)）
    if has_year and has_dot:
        rest = re.sub(YEAR_PATTERN, '', s)
        rest = re.sub(r'[·•\-\s]+', '', rest)
        if re.fullmatch(r'[\u4e00-\u9fa5]{2,16}', rest):
            return True

    return False


def strip_source_tags(text: str) -> str:
    """
    移除题干开头、句末或多行正文中内嵌的题源/考情/年份/地区标签（如（2024·枣庄）、（23-24九年级上·云南昆明·期中）、（23-24七年级上·河北承德·期末）），
    保留前置题型标记（如（多选））及正文题号内容；支持容错切除缺少右括号的残缺考情前缀。
    """
    if not text:
        return text

    curr = text
    while True:
        prev = curr
        # 1. 尝试匹配常规闭合括号前缀（支持保留（多选））
        m = _SOURCE_TAG_PREFIX_RE.match(curr)
        if m and is_source_tag_inner(m.group(3)):
            prefix_type = m.group(1) or ''
            rest = curr[m.end():]
            curr = (prefix_type + rest).lstrip(' 　\t')
            continue

        # 2. 尝试容错剥离缺少右括号的残缺考情标签前缀
        m_unclosed = _UNCLOSED_SOURCE_PREFIX_RE.match(curr)
        if m_unclosed:
            prefix_type = m_unclosed.group(1) or ''
            rest = curr[m_unclosed.end():]
            curr = (prefix_type + rest).lstrip(' 　\t')
            continue

        # 3. 剥离题干句末的题源出处标注
        tail_m = _SOURCE_TAG_TAIL_RE.search(curr)
        if tail_m and is_source_tag_inner(tail_m.group(2)):
            curr = curr[:tail_m.start()].rstrip(' 　\t')
            continue

        # 4. 剥离段落/行首/正文内嵌的独立闭合题源考情标签（如：换行后的“（23-24七年级上·河北承德·期末）阅读下面的文言文...”）
        def _sub_inline_source(m_inline):
            inner = m_inline.group(1)
            if is_source_tag_inner(inner):
                return ""
            return m_inline.group(0)

        subbed = _BRACKET_INLINE_RE.sub(_sub_inline_source, curr)
        if subbed != curr:
            curr = subbed
            continue

        if curr == prev:
            break

    return curr


def has_source_tag(text: str) -> str:
    """检查题干是否包含题源标签，若存在则返回命中的标签内文本，否则返回空串（供质检闸门校验）。"""
    if not text:
        return ""
    m = _SOURCE_TAG_PREFIX_RE.match(text)
    if m and is_source_tag_inner(m.group(3)):
        return m.group(2)
    m_unclosed = _UNCLOSED_SOURCE_PREFIX_RE.match(text)
    if m_unclosed:
        return m_unclosed.group(2)
    tail_m = _SOURCE_TAG_TAIL_RE.search(text)
    if tail_m and is_source_tag_inner(tail_m.group(2)):
        return tail_m.group(1)
    return ""


def strip_embedded_blank_answers(text: str) -> str:
    """清洗题干中内嵌在填空下划线内的剧透答案（如 __$\\frac{2}{7}$__ 或 __<u>0.8</u>__），还原为标准下划线 ______。

    2026-11-24 修复（批次 20261124 语文9 事故）：旧正则 ``__+([^_\\n]{1,40}?)__+``
    会跨中文标点贪婪匹配，把「作者____，字____，号____」中两个填空位之间的正常
    文字「，字」误当作内嵌答案吞掉，输出「作者______，号____」（字/号两个设问消失），
    进而使题干语义残缺。更严重的是「选自《________》，____代叙事乐府诗」被压成
    「选自《______代叙事乐府诗」，题干被截断且答案块错位，触发 AI 质检
    BOUNDARY_MIXING / ANSWER_MISALIGNED 大面积淘汰（实测 70/116 题）。

    修复口径（2026-11-24 二次收敛，v1.9.9）：
    内嵌答案必须**紧贴下划线**且不含中文标点/汉字结构分隔符。
    仅当 inner 为「公式 / 带 <u> 标签 / 纯字母数字符号」时才视为剧透并替换。

    ⚠️ 2026-11-24 批次 20261124 打回的判据缺陷（必须记住）：
    1.9.8 首版把判据写成「inner 含任一汉字或中文标点即放行」，本意是保护语文
    「作者____，字____，号____」这类相邻填空位。但该判据对数学填空题**过宽**：
    `__<u>y</u><u>＝</u>(x－2)²＋1__`、`__平移__`、`__向下__` 的 inner 同样是汉字，
    于是真实答案被原样留在题干里 —— 实测本批 62 题中 **11 题**题干直接印着答案
    （`Q_MATH9_7084435C1B` → 题干露出 `y＝(x－2)²＋1`，与 solution.answer 一字不差）。

    正确判据（区分「填空位之间的正常文字」与「被填进横线的答案」）：
    · 正常文字的特征是**以中文标点开头**（`，字` / `》，` / `、号`）——它是两个
      填空位之间的连接成分，本身不是答案；
    · 被填进横线的答案特征是**以实义字符开头**（汉字/字母/数字/公式），
      哪怕它全是汉字（`平移`、`向下`）也是剧透。

  ⚠️ 2026-12-09 R40 追加放行（PEX235#Q4 实证，物理9 批次 20261209）：
    第四种形态是「**真填空位 + 单位/等式正文**」：`1MHz=_____ kHz.   1 kHz=______Hz.`
    中第一个空位后面接的是题干正文（单位 kHz 与下一个等式），不是被填进横线的答案。
    旧口径因 body 不含汉字且含非标点字符而误判为剧透 → 4 空被压成 2 空，
    且「kHz」单位丢失造成「1MHz=___Hz」的事实错误。
    现按「空格 + 拉丁字母单位（可带 ^数字 或 /单位）+ 分隔符」的极窄形态放行，
    含中文或 <u> 的形态一律不放行，内嵌答案识别能力零削弱。
    """
    if not text or "__" not in text:
        return text

    # ── 实现：单次顺序扫描，逐个空位独立判定（绝不使用跨区正则配对）──────
    #   `_{2,}([^_\n]{1,40}?)_{2,}` 这类配对正则会跨过相邻空位：
    #   `沿______轴向__<u>下</u>__平移` 中它会从 6 个下划线一路配到 `<u>下</u>`
    #   左侧的 2 个下划线，把真文字「轴向」吃掉、却把「下」留下
    #   （批次 20261124 连续 3 次打回都是这个配对跨区）。
    #   顺序扫描的口径：以「≥2 个连续下划线」为**空位起点**，其后到下一个空位
    #   起点之前的内容就是「这一格填的东西」，单格单独判，永不跨格。
    BLANK = "______"
    _RUN = re.compile(r"_{2,}")
    _LEAD_PUNCT = re.compile(r"^[，。、；：！？…—·「」『』《》（）〈〉【】‘’“”]")
    _HAS_CJK = re.compile(r"[\u4e00-\u9fff]")

    out, i, n = [], 0, len(text)
    while i < n:
        m = _RUN.match(text, i)
        if not m:
            out.append(text[i])
            i += 1
            continue
        # 这一格之后、到下一个「非闭合下划线」之前的内容 = 该格的填充内容。
        # ⚠️ 闭合下划线的归属必须按**内容**决定，不能一律并入本格：
        #   · `__<u>下</u>__` 的闭合 `__` 属本格 → 输出单个空位；
        #   · `作者____，字____` 的 `____` 是**下一格的开头** → 必须归还，
        #     否则「字」被吞、题干变 `作者____，字，号____`（实测语文被压残）。
        #   判据：若本格填充是「答案型」（<u> 域 / 数字 / 公式），闭合边归本格；
        #   若填充是「中文连接文字」，闭合边属于下一格，本格原样输出。
        j = m.end()
        k = j
        while k < n and text[k] not in "_\n":
            k += 1
        body = text[j:k]
        close = _RUN.match(text, k)
        plain_body = re.sub(r"</?u[^>]*>", "", body).strip()
        # ★ 2026-11-24 四次收敛（CH101 实证）：
        #   1. 真正的「下划线内嵌剧透」必须被右侧 `_{2,}` 闭合包裹（close is not None 且 len <= 40），
        #      防止无闭合后缀（如 `面积为______cm²。` 或 `①____（名 铭）记那<u>惨绝人寰</u>`）
        #      把横线后的正常单位与画线成语整段删光；
        #   2. <u> 标签须紧贴左侧下划线开头（不含跨正常中文句子后出现的语文修辞画线）；
        #   3. 放行带圈数字题号（`①②...⑳`，即 `[\u2460-\u24ff]`，如 `①____②____`）。
        has_close = close is not None and len(plain_body) <= 40
        has_u_leak = bool(
            has_close
            and "<u>" in body.lower()
            and re.match(r"^\s*(?:<u\b|[^<\u4e00-\u9fff]{0,12}<u\b)", body, re.I)
        )
        # ★ 2026-12-09 R40（PEX235#Q4 实证）：真填空位 + 「单位/等式正文」形态放行。
        #   源卷 `1MHz=_____ kHz.   1 kHz=______Hz. …` 的第一个空位后面跟的是
        #   **题干正文**（单位 kHz 与另一个等式），不是被填进横线的答案；
        #   但 body 不含汉字且含非标点字符 → 被误判为内嵌剧透 → 4 空被压成 2 空，
        #   且「kHz」单位丢失造成「1MHz=___Hz」的事实错误。
        #   判据极窄：body 必须形如「空格 + 拉丁字母单位(可带数字/^) + 分隔符」，
        #   且不含中文、不含 <u>、不含中文标点。
        _unit_tail = re.match(
            r"^\s*[A-Za-z]{1,4}(?:\^?[0-9]{0,3})?\s*(?:[/·][A-Za-z]{1,4})?\s*(?:[.．=＝,，;；]|$)",
            plain_body,
        )
        _is_blank_with_unit_tail = bool(
            _unit_tail
            and not _HAS_CJK.search(plain_body)
            and "<u>" not in body.lower()
            and not _LEAD_PUNCT.match(plain_body)
        )
        is_answer_fill = bool(
            has_u_leak
            or (
                has_close
                and plain_body
                and re.search(r"[^\s，。、；：！？…—·「」『』《》（）〈〉【】‘’“”()．.、]", plain_body)
                and not _LEAD_PUNCT.match(plain_body)
                and not _HAS_CJK.search(plain_body)
                and not re.fullmatch(r"(?:[（(]\d{1,2}[)）]|[\u2460-\u24ff])", plain_body)
                and not _is_blank_with_unit_tail
            )
        )
        if is_answer_fill:
            k = close.end()
            out.append(BLANK)
            i = k
            continue

        # 非剧透内嵌：本格原样输出，闭合线留给下一轮（若存在）作为新空位起点
        out.append(m.group(0) + body)
        i = k
        continue

    return "".join(out)


def clean_stem(text: str) -> str:
    """全学科通用题干清洗入口：循环剥离广告引流词 + 题源标签 + 分值标注 + 下划线内嵌剧透答案，保证无残留无相互遮挡。"""
    if not text:
        return text
    try:
        from core.ad_filter_module import clean_ad_text
    except ImportError:
        from ad_filter_module import clean_ad_text
    curr = text
    while True:
        prev = curr
        curr = clean_ad_text(curr)
        curr = strip_source_tags(curr)
        curr = strip_score_annotations(curr)
        curr = strip_embedded_blank_answers(curr)
        curr = curr.strip()
        if curr == prev:
            break
    return curr


def clean_option(opt):
    """清洗选项文本：剥离广告引流词 + 括号分值标注（兼容 string 与 dict 结构）。"""
    if not opt:
        return opt
    try:
        from core.ad_filter_module import clean_ad_text
    except ImportError:
        from ad_filter_module import clean_ad_text
    if isinstance(opt, str):
        curr = clean_ad_text(opt)
        curr = strip_score_annotations(curr)
        return curr.strip()
    elif isinstance(opt, dict):
        return {k: clean_option(v) for k, v in opt.items()}
    return opt


def has_score_annotation(text: str) -> str:
    """检查文本是否残留分值标注，若存在则返回首个命中的分值串，否则返回空串（供 qc_gate G8 校验）。"""
    if not text or "分" not in text:
        return ""
    m = _U_WRAPPED_SCORE_RE.search(text) or _BRACKET_SCORE_RE.search(text)
    return m.group(0) if m else ""


def strip_score_annotations(text: str) -> str:
    """移除文本中的所有分值标注，保持题干与选项内容完整无损。"""
    if not text or "分" not in text:
        return text
    cleaned = _U_WRAPPED_SCORE_RE.sub("", text)
    cleaned = _BRACKET_SCORE_RE.sub("", cleaned)
    # 清理因剥离行首分值后可能残留的紧贴题号/小问号后的多余空格（不破坏换行与缩进）
    cleaned = re.sub(r'(?m)^([ \t]*\d{1,2}\s*[．.、])[ \t]+', r'\1', cleaned)
    cleaned = re.sub(r'(?m)^([ \t]*[（(]\d{1,2}[）)])[ \t]+', r'\1', cleaned)
    return cleaned


def clean_answer_text(ans: str, q_num: int = 0, q_type: str = "", expl: str = "") -> str:
    """全学科通用答案后处理：剥离分值标注、切出多题粘连中的本题答案、去掉行首冗余题号前缀。"""
    if not ans:
        return ans
    try:
        from core.ad_filter_module import clean_ad_text
    except ImportError:
        from ad_filter_module import clean_ad_text
    s = clean_ad_text(strip_score_annotations(str(ans))).strip()
    if q_num and q_num > 0:
        # 1. 若答案串中粘连了上一题简短答案 + 本题题号（如 "21．C    22．“但愿人长久”..."）
        # ★ 防浮点数误伤铁律：半角点号后不得紧跟数字，防止如第8题答案为8.8时误切
        DOT_GUARD = r'(?:[．、]|\.(?!\d))'
        m_self = re.search(rf'(?:^|[\s　；;]){q_num}\s*{DOT_GUARD}\s*(.+)$', s, re.S)
        if m_self:
            s = m_self.group(1).strip()
        elif expl:
            # 2. 若 ans 开头是其它题号（如阅读题组共用【答案】块导致 Q23 误取首行 "20．C"），从 expl 的【答案】段按题号 q_num 精确提取
            m_other = re.match(rf'^\s*(\d{{1,2}})\s*{DOT_GUARD}', s)
            if m_other and int(m_other.group(1)) != q_num:
                ans_zone = expl[expl.find('【答案】'):] if '【答案】' in expl else expl
                head_expl = re.split(r'【(?:解析|详解|分析|点评)】', ans_zone)[0]
                m_in_expl = re.search(rf'(?:^|\n|(?<=[\s　])[\s　]+){q_num}\s*{DOT_GUARD}\s*([^\n]+)', head_expl)
                if m_in_expl:
                    s = m_in_expl.group(1).strip()
        # 2.5 若 ans 仍以更早的题号开头（如 CH013#Q14 源卷漏印 '14.'，把第 14 题答案紧跟在第 13 题示例之后独立成行）
        m_still_other = re.match(rf'^\s*(\d{{1,2}})\s*{DOT_GUARD}', s)
        if m_still_other and int(m_still_other.group(1)) < q_num and f"{q_num - 1}." in s.replace("．", "."):
            s_clean = re.split(r'\n\s*【(?:附|解析|详解|点睛)', s)[0].strip()
            lines_s = [ln.strip() for ln in s_clean.splitlines() if ln.strip()]
            if len(lines_s) >= 2 and not re.match(r'^(?:\d{1,2}\s*[．.、]|【示例)', lines_s[-1]):
                s = lines_s[-1]
        # 3. 若末尾粘连了下一题（q_num+1）的题号（如 Q6 答案末尾粘了 " 7．示例：..."）
        m_next = re.search(rf'\s+{q_num + 1}\s*{DOT_GUARD}\s*\S', s)
        if m_next:
            s = s[:m_next.start()].strip()
        # 4. 剥除行首残留的自身题号前缀（如 "10．（1）与民同乐" -> "（1）与民同乐"）
        s = re.sub(rf'^\s*{q_num}\s*{DOT_GUARD}\s*', '', s).strip()
    return s


def preprocess_single_file_solution(text: str) -> str:
    """
    针对「题答合一」单文件试卷的 solution.txt 预处理（全学科通用）：
    当文件前半部分是无解析的原卷题干（1..N）、后半部分（位置 > 35%）出现独立的「答案 / 参考答案 / 答案以及解析」分界线，
    且分界线后题号重新从 1 开始时：
    1) 剥离分界线之前的原卷题干，避免原卷题干占据 res[1..N] 导致真答案区因 n <= last_n 被全部塞入最后一题；
    2) 将同行多道选择题简明答案（如 '1．B　2.D　3.B'）展开为独立题号行；
    3) 将无【答案】标签的简明非选择题答案封装为标准【答案】+【解析】格式。
    """
    if not text:
        return text
    target_m = None
    for m in _ANS_DIVIDER_RE.finditer(text):
        pre = text[:m.start()]
        post = text[m.end():]
        if m.start() > len(text) * 0.35 and re.search(r'(?m)^\s*1\s*[．.、]', pre):
            if not re.search(r'(?m)【\s*(?:解析|详解|解答|分析|点拨|考点)\s*】|^\s*1\s*[．.、]\s*(?:答案|【答案】)', pre):
                if re.search(r'(?:^|\n)\s*(?:[一二三四五六七八九十]+[、.．\s]*|(?:基础|综合|创新)题\s*\n\s*)?1\s*(?:[．.、]|[-—~]\d)', post[:400]):
                    target_m = m
                    break
    if not target_m:
        return text

    post = text[target_m.end():].strip()
    out_lines = []
    for line in post.splitlines():
        s = line.strip()
        if not s:
            continue
        # 1. 同行多道选择题简明答案，如 '1．B　2.D　3.B　4.A'
        inline_choices = re.findall(r'(\d{1,2})\s*(?:[．、]|\.(?!\d))\s*([A-F])(?=\s|$)', s)
        rem = re.sub(r'(\d{1,2})\s*(?:[．、]|\.(?!\d))\s*([A-F])(?=\s|$)', '', s).strip()
        if len(inline_choices) >= 2 and not rem:
            for qn, let in inline_choices:
                out_lines.append(f'{qn}．【答案】{let}')
                out_lines.append(f'【解析】根据题意与所学知识分析，本题正确答案为：{let}。')
            continue
        # 2. 单道选择题带同行点拨/解析，如 '9．B　点拨：乙醇汽油...'
        m_dot = re.match(r'^(\d{1,2})\s*(?:[．、]|\.(?!\d))\s*([A-F])\s+(?:点拨|解析|详解)[：:]\s*(.+)$', s)
        if m_dot:
            qn, let, expl_txt = m_dot.group(1), m_dot.group(2), m_dot.group(3).strip()
            out_lines.append(f'{qn}．【答案】{let}')
            out_lines.append(f'【解析】{expl_txt}')
            continue
        # 3. '1.答案：B' 格式（如 C056~C069）
        m_ans = re.match(r'^(\d{1,2})\s*(?:[．、]|\.(?!\d))\s*答案[：:]\s*(.+)$', s)
        if m_ans:
            out_lines.append(f'{m_ans.group(1)}．【答案】{m_ans.group(2).strip()}')
            continue
        # 4. 选择题「题号范围 + 字母序列」紧凑答案表，如 '一、1-20 A D A B D C D C D B C D B D C A C C B B'
        #    （C077~C079 单元质量评价卷采用此形态；旧逻辑不展开 → 1..N 单选题整段缺失答案 → 占位兜底）
        #    ★ 仅当「范围长度 == 字母数」才展开，避免误伤非选择题答案行。
        m_rng = re.match(
            r'^(?:[一二三四五六七八九十]+\s*[、.．])?'
            r'(\d{1,2})\s*[-—~～]\s*(\d{1,2})\s+'
            r'([A-Fa-f](?:\s+[A-Fa-f]){2,})\s*$', s)
        if m_rng:
            _rs, _re = int(m_rng.group(1)), int(m_rng.group(2))
            _lets = re.findall(r'[A-Fa-f]', m_rng.group(3))
            if 0 < (_re - _rs + 1) == len(_lets):
                for _i, _l in enumerate(_lets):
                    _qn = _rs + _i
                    out_lines.append(f'{_qn}．【答案】{_l.upper()}')
                    out_lines.append(f'【解析】根据题意与所学知识分析，本题正确答案为：{_l.upper()}。')
                continue
        if re.match(r'^(?:解析|点拨)[：:]\s*', s):
            out_lines.append(re.sub(r'^(?:解析|点拨)[：:]\s*', '【解析】', s))
            continue
        out_lines.append(s)

    joined = '\n'.join(out_lines)
    QNUM = r'(?:\d{1,2}\s*[．、]|\d{1,2}\.(?!\d)\s*)'
    NOT_CALC = r'(?!\d+(?:[．.]\d+)?\s*[gGkgKmLmoltT／/·\-+×÷%]|\d+(?:[．.]\d+)?\s*[=＝])'
    SPLIT_PAT = r'(?=\n' + QNUM + NOT_CALC + r')'
    raw_chunks = re.split(SPLIT_PAT, '\n' + joined)

    # 单调递增合并（防止 6．4 t 这种全角小数点算式行切破题目）
    merged_chunks = []
    last_n = 0
    for c in raw_chunks:
        c_strip = c.strip()
        if not c_strip:
            continue
        m_head = re.match(r'^(\d{1,2})(?:[．、]|\.(?!\d))\s*(.*)$', c_strip, re.S)
        if m_head:
            qn_int = int(m_head.group(1))
            if qn_int <= last_n and merged_chunks:
                merged_chunks[-1] = (merged_chunks[-1][0], merged_chunks[-1][1] + '\n' + c_strip)
                continue
            last_n = qn_int
            merged_chunks.append((str(qn_int), m_head.group(2).strip()))
        elif merged_chunks:
            merged_chunks[-1] = (merged_chunks[-1][0], merged_chunks[-1][1] + '\n' + c_strip)

    final_chunks = []
    for qn, body in merged_chunks:
        if '【答案】' in body:
            if '【解析】' not in body:
                ans_val = re.sub(r'^.*【答案】\s*', '', body, count=1).strip()
                body += f'\n【解析】根据题意与所学知识分析，本题参考标准答案为：{ans_val}。'
            final_chunks.append(f'{qn}．{body}')
        else:
            parts = re.split(r'\n(?=【解析】)', body, maxsplit=1)
            ans_part = parts[0].strip()
            expl_part = parts[1].strip() if len(parts) > 1 else f'【解析】根据题意与所学知识分析，本题参考标准答案为：{ans_part}。'
            m_da = re.search(r'(?:^|\n)答[：:]\s*([^\n]+)', ans_part)
            if ('解：' in ans_part or '设' in ans_part) and m_da:
                pre_lines = [l.strip() for l in ans_part.splitlines() if re.match(r'^[（(]\d+[）)]', l.strip()) and '解：' not in l]
                da_str = m_da.group(1).strip()
                real_ans = ('；'.join(pre_lines) + '；' + da_str) if pre_lines else da_str
                final_chunks.append(f'{qn}．【答案】{real_ans}\n【解析】{ans_part}')
            else:
                ans_single_line = '；'.join(l.strip() for l in ans_part.splitlines() if l.strip())
                final_chunks.append(f'{qn}．【答案】{ans_single_line}\n{expl_part}')
    return '\n'.join(final_chunks)


# ==============================================================================
# Word EQ 域指令 → 标准 KaTeX/LaTeX 通用转换器（均衡括号解析，防嵌套丢失）
# ==============================================================================
_EQ_RESIDUAL_RE = re.compile(
    r"\\b\\lc"
    r"|\\o\([^)]*\\s\\(?:up|do)"
    r"|\\s\\(?:up|do)\d*\("
    r"|\\a\\(?:vs|al|co|ac|ar)"
    r"|(?<![a-zA-Z])\\(?:r|f)\("
)


def has_eq_field_residual(text: str) -> str:
    """检测文本是否仍残留未转换的 Word EQ 域源码，返回命中样本（无则返回空串）。"""
    if not text:
        return ""
    m = _EQ_RESIDUAL_RE.search(str(text))
    return m.group(0) if m else ""


def _find_matching_paren(s: str, open_idx: int) -> int:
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


def _split_top_level_commas(s: str) -> List[str]:
    parts: List[str] = []
    depth = 0
    buf: List[str] = []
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


def _convert_eq_expr(expr: str, _depth: int = 0) -> str:
    """递归把单段 Word EQ 域指令（不含外层 $）转为 KaTeX 兼容 LaTeX。"""
    if not expr or _depth > 12:
        return expr

    # 1. 处理 \b\lc...\rc...(...) 定界符与大括号方程组
    pat_b = re.compile(
        r"\\b(?:\s*\\bc\S*)?\s*\\lc(\\\{|\\\[|\\\(|\||\\\|)(?:\s*\\rc(\\\}|\\\]|\\\)|\||\\\|))?\s*\("
    )
    out = []
    pos = 0
    while pos < len(expr):
        # 在当前扫描中找出最靠前的一个 EQ token: \b\lc / \o( / \s\up|do / \a\...( / \r( / \f(
        candidates = []
        for kind, pat in (
            ("B", pat_b),
            ("O", re.compile(r"\\o\s*\(")),
            ("S", re.compile(r"\\s\\(up|do)\d*\s*\(")),
            ("A", re.compile(r"\\a(?:\\(?:vs|al|co|ac|ar|hs)\d*)+\s*\(")),
            ("R", re.compile(r"(?<![a-zA-Z])\\r\s*\(")),
            ("F", re.compile(r"(?<![a-zA-Z])\\f\s*\(")),
        ):
            m = pat.search(expr, pos)
            if m:
                candidates.append((m.start(), kind, m))
        if not candidates:
            out.append(expr[pos:])
            break
        candidates.sort(key=lambda x: x[0])
        start, kind, m = candidates[0]
        out.append(expr[pos:start])
        open_idx = m.end() - 1
        close_idx = _find_matching_paren(expr, open_idx)
        if close_idx == -1:
            out.append(expr[start:m.end()])
            pos = m.end()
            continue
        inner = expr[open_idx + 1:close_idx]
        pos = close_idx + 1

        if kind == "A":
            out.append(_convert_eq_expr(inner, _depth + 1))
        elif kind == "B":
            ldelim = m.group(1)
            rdelim = m.group(2) or ""
            # 若内容仅被单一 \a...\(...) 包裹则剥掉对齐壳
            m_a = re.fullmatch(r"\s*\\a(?:\\(?:vs|al|co|ac|ar|hs)\d*)+\s*\((.*)\)\s*", inner, re.S)
            if m_a and _find_matching_paren(inner, inner.find("(")) == len(inner.rstrip()) - 1:
                body_raw = m_a.group(1)
            else:
                body_raw = inner
            if ldelim == r"\{" and not rdelim:
                rows_raw = _split_top_level_commas(body_raw)
                rows = [_convert_eq_expr(r.strip(), _depth + 1) for r in rows_raw if r.strip()]
                out.append(r"\begin{cases}" + r" \\ ".join(rows) + r"\end{cases}")
            else:
                lmap = {r"\(": "(", r"\[": "[", r"\{": r"\{", "|": "|", r"\|": r"\|"}
                rmap = {r"\)": ")", r"\]": "]", r"\}": r"\}", "|": "|", r"\|": r"\|", "": "."}
                out.append(
                    f"\\left{lmap.get(ldelim, ldelim)}"
                    f"{_convert_eq_expr(body_raw, _depth + 1)}"
                    f"\\right{rmap.get(rdelim, rdelim)}"
                )
        elif kind == "O":
            parts = _split_top_level_commas(inner)
            base_s = _convert_eq_expr(parts[0].strip(), _depth + 1)
            top_s = parts[1].strip() if len(parts) > 1 else ""
            if any(ch in top_s for ch in ("︵", "⌒", "\uFE35", "\u2322")):
                out.append(r"\widehat{" + base_s + "}")
            elif any(ch in top_s for ch in ("→", "\u20d7")):
                out.append(r"\overrightarrow{" + base_s + "}")
            elif any(ch in top_s for ch in ("¯", "ˉ", "-")):
                out.append(r"\overline{" + base_s + "}")
            else:
                out.append(base_s)
        elif kind == "S":
            sup_or_sub = m.group(1)
            body_conv = _convert_eq_expr(inner.strip(), _depth + 1)
            op = "^" if sup_or_sub == "up" else "_"
            out.append(f"{op}{{{body_conv}}}")
        elif kind == "R":
            parts = _split_top_level_commas(inner)
            if len(parts) >= 2:
                idx_s = _convert_eq_expr(parts[0].strip(), _depth + 1)
                rad_s = _convert_eq_expr(",".join(parts[1:]).strip(), _depth + 1)
                out.append(rf"\sqrt[{idx_s}]{{{rad_s}}}")
            else:
                out.append(rf"\sqrt{{{_convert_eq_expr(inner.strip(), _depth + 1)}}}")
        elif kind == "F":
            parts = _split_top_level_commas(inner)
            if len(parts) >= 2:
                num_s = _convert_eq_expr(parts[0].strip(), _depth + 1)
                den_s = _convert_eq_expr(",".join(parts[1:]).strip(), _depth + 1)
                out.append(rf"\frac{{{num_s}}}{{{den_s}}}")
            else:
                out.append(_convert_eq_expr(inner.strip(), _depth + 1))

    return "".join(out)


def eq_to_latex(text: str, wrap_dollar: bool = False) -> str:
    """将文本中残留的 Word EQ 域源码或整条 EQ 指令安全转为标准 KaTeX/LaTeX。

    - 已在 $...$ 内的段仅转换内部语法，不重复套 $；
    - 转换 `$...$$^{2}$` 等相邻双美元碎片合并为完整公式 `$...^{2}$`；
    - `wrap_dollar=True` 时视为原始单条 `EQ ...` 指令，剥离前导 `EQ ` 并包一层 `$...$`。
    """
    if not text:
        return text
    if wrap_dollar:
        core = re.sub(r"^[Ee][Qq]\s+", "", str(text).strip())
        conv = _convert_eq_expr(core).strip()
        conv = re.sub(r"^\$+|\$+$", "", conv)
        return f"${conv}$" if conv else ""

    if not has_eq_field_residual(text):
        return text

    segs = re.split(r"(\$[^$\n]+\$)", str(text))
    rebuilt: List[str] = []
    for seg in segs:
        if not seg:
            continue
        if seg.startswith("$") and seg.endswith("$") and len(seg) >= 2:
            inner = seg[1:-1]
            rebuilt.append("$" + _convert_eq_expr(inner) + "$" if has_eq_field_residual(inner) else seg)
        else:
            if has_eq_field_residual(seg):
                # 只包裹含 EQ 指令的区域，尽量保留两侧普通中文
                conv_seg = _convert_eq_expr(seg)
                rebuilt.append(conv_seg)
            else:
                rebuilt.append(seg)
    res = "".join(rebuilt)
    # 合并 `$...$$^{2}$` / `$...$$_{k}$` 避免触发 KaTeX `$$` 块级公式解析错乱
    res = re.sub(r"\$\$\s*(\^\{[^}]+\}|_\{[^}]+\})", r"\1", res)
    return res

