# -*- coding: utf-8 -*-
r"""

2026-12-07 v2.3.2（讲义/专项卷零题目根治，数学8/数学7 段 60 卷实证）：
  现象：数学8 42/60 卷、数学7 多卷 make_jsonl 报 FAIL(EMPTY) rows=0；
        同卷 orig.txt 有 89~194 行、题号齐全（M8002/M8004/M8011/M8013/M8014…）；
        同一卷用 work_math9_scan 版解析器可切出 41 题 → 差异在节标题与题头识别。
  根因：本文件（物理9 基准）is_section() 不认人教版讲义/专项卷的三类过渡节标题
        「题型01 …」「知识点01 …」「专题01 …」→ started 恒 False → 整卷被 continue 吞掉；
        部分纯标签卷还用「【典例1】/【变式1】/【例1】」作题目起点、全无 `N．` 题号。
  修法：R25.1/2/d 三条节标题窄口径 + R25.3c 逐段题头归一（仅当该节内无 `NN．` 题号
        时才改写）+ 标签行永不并入 body。普通期末卷（一、选择题 / 1．题号）零影响。
  影响面：parse_paper 的节识别与题头归一；选项拆分、答案解析对齐、图片归属、
        闸门阈值零改动。

2026-11-24 v2.1.0（物理段解析器四类根因根治，批次 20261124 实证）：
  R1 复合题小问选项误收为整题选项 → _split_opts() 两级判据分流
  R2 解析分节后题号重启覆盖同名槽位 → (n,k) 独立槽位 + _solkey 精确对齐
  R3 行首 [IMG:...] 粘住题号致整题吞并 → 剥离行首图前缀再判题号
  R4 多行答案只取首行 / 缺「故答案为、答：」标签 → ans_open 续拼 + 补两种标签
  验证：284 卷 / 6930 题，题号集合 0 变化、答案与源卷 6457/6459 一致、
        选项分流 106 条全部确认为复合题、无新增选项。

2026-11-24 v2.2.0（R5 整卷无分节标题 → 切出 0 题，批次 20261125 实证）：
  现象：PEX015/PEX206/PEX208 等卷 build_papers 正常、make_html 恒输出 0 题，
        被 orchestrator 以 "empty jsonl" 淘汰，白占候选名额；
        同一批卷在多个历史批次反复被选中又反复淘汰（_stale_papers 可见 5~6 份副本）。
  根因：SECTHEAD / SECTHEAD_ZX 只认「带题型关键词的大题标题」与「（共N小题）」，
        而「题型训练 / 类型一　… / 专题训练 / 《…》课节减负作业」这类
        专项卷与同步课时卷的定稿标题一个都不匹配 → started 恒为 False
        → 所有正文被 `if not started: continue` 丢弃 → 0 题。
  修法（只扩分节识别，不动切题/答案/选项任何逻辑）：
        新增 4 条窄口径分节标题，必须自带「训练 / 类型N / 例题」语义：
          R5.1 训练类：「题型训练 / 专题训练 / 训练」
          R5.2 类型类：「类型一　…」「类型一：电学图像相关计算」
          R5.3 例题类：「二、单元重要例题及其解析」
          R5.4 课时类：「专题17.1 《…》课节减负作业」
  回归：340 卷题签（题号+选项数+图片数）对照，6 卷 0→有题（共 74 题），
        其余 334 卷 100% 不变，零误伤；6 卷切出的题人工抽检污染 0（不含考点讲解行）。

2026-12-06 v2.3.0（R6 答案解析区起点误判，批次 20261206 实证）：
  现象：P8232#32 的 answer 被整段题干残片污染——
        '。（选填“能”或“不能”）\n你的理由是：…\n（3）…\n【答案】（1）变小；变大；…'
        即切题/解析污染判别都正常，唯独标准答案区起点错了。
  根因（两处叠加）：
    R6.1 「答：」标签无实质内容也被当成答案标签。源卷题干填空位写作
         「答：　    　。（选填“能”或“不能”）」，^答[：:] 后无实质内容也会命中，
         group(1) 为空 → 写入占位语「（见下方解析）」并把 ans_open 置真，
         其后题干剩余行与真正的【答案】段被逐行拼进 answer。
    R6.2 ans_open 续拼收口词表缺「【答案】/【参考答案】」与「答：」。
         旧表只有【解析】/【解答】/【分析】/【点评】/【详解】/【考点】/「解：」，
         遇到「题干行 → [IMG] → 【答案】→ 【解析】」排版时，答案已在 R6.1 被污染，
         【答案】处又再拼一次，形成整段串行。
  修法（只收紧答案区起点与续拼边界，不动切题/题号/选项/配图任何逻辑）：
    R6.1 「答：」仅在冒号后去空白与分隔符长度 >= 1 时才认作答案标签。
    R6.2 续拼收口词表新增「【答案】/【参考答案】」「参考答案：/答案：」「答：」。
  影响面：仅当答案区出现「空内容的答：」或「题干行后紧跟【答案】」时行为改变，
        其余行路径不变；命中即从「污染答案」变为「正确起点」。
2026-12-06 v2.3.1（迁出扫描工作区，纳入版本控制）：
  现象：本文件是全物理学段（9年级/8年级/高一/高二/高三）共用的唯一解析器，
        却长住在 `work_phys9_scan/`；该目录被 `.gitignore` 的 `work_*_scan/`
        整体忽略，导致生产代码长期游离在版本控制之外，任何修改都无法审计。
  修法：文件迁至 `scripts/make_html.py`（已 git 跟踪）。同时解除位置耦合：
        旧代码 `WORK = QB_WORK_DIR or 脚本自身目录`，只有在「脚本恰好住在
        工作区」时才正确；迁到 scripts/ 后会错指 `scripts/papers`。
        现改为：_ROOT_DIR 按自身位置推算（在 scripts/ 下取父目录），
        工作区仍严格由 QB_WORK_DIR 指定，无该变量时保持旧行为。
  加载链：`core/ws_proxy.py` v1.2.0 对 make_html/make_jsonl 优先加载
        `<root>/scripts/`，文件不存在才回退旧的 `work_*_scan` 布局。
  影响面：零行为变化。物理9段 333 卷 + 物理8段 16 卷全量 parse_solution
        answer 与 full 逐槽位差异均为 0。

2026-12-07 v2.3.3（R35 根治「题号行兜底答案抢占权威答案」→ 多小问答案被截断）：
  现象：物理8 P8271#33「使用天平测量质量」共 4 小问，源卷【答案】行为
    「（1）右、（2）5、（3）34、（4）BC」（权威完整答案），但入库答案栏
    只有孤立值「5g」，其余 3 小问答案全部丢失。
  根因：R26（题号行括号内嵌字母）/R27（题号行 <u>…</u>）/R28b（题号行末
    纯数值）三种「题号行兜底提取」在 QHEAD 分支内**立即**写入 answer；
    而后续【答案】行的写入条件是 `mm and not res[cur]["answer"]`，
    兜底值抢先占位后权威答案被整块跳过。
    本案具体触发点：题号行正文含「则应取下10g砝码，加上 5g 砝码」，
    被 R28b 的「谓词…短数值。」判据捕获 → answer='5g' → 权威 4 小问答案被吞。
  修法（零阈值放宽、零判定变更）：三种题号行兜底结果一律**暂存**到
    `_inline_answer`，不立即写 answer；待整块解析结束、确认该槽位仍无
    任何权威答案时才回填。权威答案（【答案】/【参考答案】/答案：/答：）
    出现时永远优先。
  影响面：仅调整「题号行兜底」与「显式答案标签」的优先级；R26/R27/R28b
    原本命中的题答合一卷（无任何显式答案标签）行为完全不变。

2026-12-08 v2.4.0（R38 根治「切题吞题致 G8 断号假缺陷」三机制）：
  现象：批次 20261209 物理9段 PEX235 / PEX194 两卷被 G8「小题编号出现跳跃中断」
    阻断而整卷淘汰；物理8段 P8047 / P8268 / P8420 同因被拒。
    实测 PEX235 缺失 Q4「1MHz=___ kHz. 1 kHz=___Hz…」、
    PEX194 缺失 Q2「除了飞机、汽车、摩托车之外…」、Q5「用天然气烧水…」。
  根因：parse_paper 只按 **Word 段落**（tk['t']=='p'）逐条处理，
    一行 = 一题。但真实源卷存在三类「一行多题 / 题号被污染」的版式：
    M1 【一行多题】同一 Word 段落里用换行符分隔了多道题（题号各起一行）。
      旧逻辑把整段当一条 line 送进 QHEAD，QHEAD 用 `([\\s\\S]*)$` 贪婪吞掉
      整段 → 只匹配到**第一行**题号，其余行（如 PEX194 的 Q2）被当作
      上一题的 body 吞掉 → 题号断号 → G8 报「源卷漏排题号」。
    M2 【题号后紧跟小数】题号行以 `4.1MHz=…` 开头，QHEAD 的
      `\.(?!\d)` 负向断言（为避免把「11.2 g」当题号）导致 `4.` 不被当题号，
      整题并入上一题 body → 同样造成断号。
    M3 【行首非题号前缀污染】题号行被第三方站点 URL 前缀污染
      （`http://www.21cnjy.com/5．用天然气烧水…`），行首不再是数字，
      QHEAD 失配 → 该题被吞。
  修法（零闸门放宽、零阈值变更、只改切题侧）：
    M1：在 parse_paper 的段落处理入口，对含换行的段落**按行拆分为多条逻辑行**
      再逐行走既有 QHEAD / 选项 / body 分支；对单行段落行为完全不变。
    M2：新增「题号后紧跟小数」专用判据 —— 行首形如 `N.` 且其后紧跟
      字母/单位（非空格数字）时，视为题号行（如 `4.1MHz=`、`3.5mol` 的题号
      形态 `4.` + `1MHz`）。仅在**行首**且`N≤99` 时生效，绝不改变
      正文中「11.2 g」这类物理量的切分（正文中该形态不处于行首）。
    M3：剥离行首的第三方 URL 前缀（`https?://…` 或 `www.…`）后再判题号，
      被剥离的前缀不写入题干（它是站点水印，不是题目内容）。
  影响面：仅恢复此前被吞的题目，不改任何已切出题的题干/选项/答案；
    闸门 G8 判定逻辑与阈值完全不动。

2026-12-10 v2.4.1（防行内扁长公式条/解析截图在题干或选项中被误打 qb-block-figure / qb-option-img）：
  现象：题干中行内混排公式图若高>=100或面积较大，或选项图混入解析截图/扁长公式条时，可能被误赋块级或选项大图样式，
        进而在入库阶段被剥离进 svg_diagram 造成题干断句。
  修法：在 resolve_orig_inline_imgs 中对非纯图行/扁长公式条禁止误打 qb-block-figure，选项大图剔除横幅/水印/解析截图。

2026-12-10 v2.4.2（兼容 `tk["t"] == "table"` 表格 token 方言，根治数学7/8表格静默丢失）：
  现象：数学7/8经 ws_proxy 走本解析器时，M7053#20、M7066#23、M8167#24、M8172#20 等正文中包含数据表的题目丢失整张表格。
  根因：数学切题器 build_papers.py 写入 `orig_stream.json` 的表格 token 类型为 `"table"`，而本文件 `parse_paper` 与讲义分支仅识别 `"tbl"`，导致所有 `"table"` token 被静默跳过。
  修法：将两处 `tk["t"] == "tbl"` 扩展为 `tk["t"] in ("tbl", "table")`。
  影响面：仅恢复此前被静默跳过的 `"table"` 数据表；对物理 `"tbl"` 及无表题目行为零变化。

2026-12-12 v2.4.3（R40 根治「题答合一卷题干侧吞入答案区」→ G8.13/G1 整卷零留存）：
  现象：批次 20261212 物理高一 PG1043/PG1042/PG1034/PG1053/PG1032 五卷
        build_papers rc=0、make_html questions=34~36 全绿，但 make_jsonl 整卷阻断：
        G8.13「题干混入【解析】」60~74 项 + G1「答案为空或占位语『见解析』」×24，
        quarantine 逐题隔离后剩余 0 题 < 下限 5 → 五卷全部 reject，段产 0 题。
  根因（解析侧正常、题干侧单侧缺陷）：
        这五卷是题答合一单文件卷（orig == solution_src，文件名「Word版含答案」），
        文档结构为「原卷题干 1..18」+ 独立一行「答案」+「第一部分」…+ 答案区 1..18。
        解析侧 `score_cleaner.preprocess_single_file_solution()` 已有该分界剥离逻辑，
        实测对 PG1043 正确命中（pos=4484/ratio=0.55 → out 3855 字，首行 `1．【答案】C`），
        故 solution 侧槽位齐备；**唯独题干侧 `parse_paper` 从不截断答案区**：
        答案区的「四、实验题」等分节标题被 is_section() 认作新分节，
        答案区的 1..18 题号被当作新题切出 → questions 36 = 原卷 18 + 答案区 18，
        且答案区的【解析】正文经 body 逐行拼进末题题干 → G8.13 触发；
        同时 _solkey 计数器被答案区重号污染 → parse_solution 对齐失效（实测 slots=0）。
  修法（只加题干侧截断，不动切题/题号/选项/配图/答案提取任何既有逻辑）：
        在 parse_paper 的 R25.3b 题头归一之前，调用 `_truncate_answer_tail()`：
        仅当 orig_stream 中出现与 `score_cleaner._ANS_DIVIDER_RE` 完全同口径的分界行、
        且该行位置 > 全文 35%、且其前已存在 `1．` 式题号行时，才截断到分界行之前。
        判据与解析侧逐字同源，两侧口径永不漂移；未命中的卷令牌序列零变化。
  影响面：仅题答合一卷（题干含独立答案分界行）行为改变，且改变方向唯一 ——
        由「题干吞答案区」变为「题干只含原卷部分」；分节/题号/选项/表格/图片零改动。

2026-12-12 v2.4.4 候选修改（R41 多小问答案跨【解析】续拼）—— **已完整回退，未生效**：
  尝试：把【解析】块之后形如「（N） 内容」的行追加为分问答案，以补齐多小问答案。
  实测反例（物理9 337 卷全量审计）：P020#29 本体已有完整（1）~（4）答案，
        却被把紧随其后的**下一题解析正文**追加为分问答案（污染）；
        P021#11 把第 12/13 题的分问吞成本题答案。
  根因：源卷答案区「本题分问行」与「其他题解析行」行形态完全同构（都形如「（N） …」），
        仅靠行形态无法区分归属；需答案区题号分块边界信息，超出本函数可见范围。
  结论：无法做到零误伤 → 整体回退，仅保留 R40。
  遗留问题（如实登记）：题答合一卷的多小问答案目前仅留存首问，待专门治理。
"""
__version__ = "2.4.3"  # ★ 2026-12-12 v2.4.3：题干侧答案区截断，根治题答合一卷 G8.13 整卷零留存

import os, re, json, html, sys
# ★ 2026-12-06 v2.3.1：脱离「脚本必须住在工作区」的位置耦合。
#   本文件已迁到 scripts/ 下由多学段共用，脚本自身目录再也不能当作工作区。
#   工作区（含 papers/ 与 grade_spec.json）必须由 QB_WORK_DIR 显式指定；
#   未指定时保持旧行为（自身目录）以兼容直接单卷调试。
WORK = os.environ.get("QB_WORK_DIR") or os.path.dirname(os.path.abspath(__file__))
# _ROOT_DIR：项目根。旧口径取 WORK 的父目录；现在脚本可能在 <root>/scripts，
# 优先按「自身位置」推算项目根，失败时回退旧口径，两种调用方式都不变。
_SELF_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT_DIR = (os.path.dirname(_SELF_DIR) if os.path.basename(_SELF_DIR).lower() == "scripts"
             else os.path.dirname(WORK))
for _p in (WORK, _ROOT_DIR, os.path.join(_ROOT_DIR, "core"), os.path.join(_ROOT_DIR, "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from blank_render import mark_blanks, mark_blanks_html_esc, BLANK_CSS
from score_cleaner import (strip_score_annotations, preprocess_single_file_solution,
                           clean_answer_text, clean_stem, _ANS_DIVIDER_RE)
import topics as T
from mapping import META, TITLES, DIFF_LABEL, IMG_FIX, ANS_OVERRIDE, STEM_FIX, OPT_OVERRIDE

# 本批新增 10 套（P150 P152 P153 P154 P156 P162 P166 P167 P169 P170）的映射合并
try:
    from meta_new import (META_NEW, TITLES_NEW, IMG_FIX_NEW,
                          ANS_OVERRIDE_NEW, STEM_FIX_NEW, OPT_OVERRIDE_NEW)
    META.update(META_NEW); TITLES.update(TITLES_NEW); IMG_FIX.update(IMG_FIX_NEW)
    ANS_OVERRIDE.update(ANS_OVERRIDE_NEW); STEM_FIX.update(STEM_FIX_NEW); OPT_OVERRIDE.update(OPT_OVERRIDE_NEW)
except ImportError:
    pass

PAPERS = os.path.join(WORK, "papers")

QHEAD = re.compile(r"^(\d{1,2})\s*(?:[．、]|\.(?!\d))\s*([\s\S]*)$")
# ★ 2026-12-08 v2.4.0 R38-M2：题号后**紧跟小数/单位**的题号行。
#   起因：QHEAD 的 `\.(?!\d)` 负向断言（为避免把正文「11.2 g」当题号），
#   把真实题号行「4.1MHz=_____ kHz」判为非题号 → 整题并入上一题 body →
#   题号断号 → G8 报「源卷漏排题号」而整卷淘汰（PEX235#Q4 实证）。
#   判据极窄：必须位于**行首**、题号 ≤ 99、且小数点后紧跟字母（单位/量纲）
#   或非空白字符。正文中的「11.2 g」不在行首，行为不变。
QHEAD_DECIMAL = re.compile(r"^(?P<num>\d{1,2})\.(?P<body>\d*[A-Za-zα-ωΑ-Ωµμ°℃].*)$", re.S)
# ★ 2026-12-08 v2.4.0 R38-M3：行首第三方站点 URL 前缀污染题号行。
#   实证：`http://www.21cnjy.com/5．用天然气烧水…`（PEX194#Q5）。
#   剥离前缀后再判题号；被剥离的前缀是站点水印，不写入题干。
#   形如 `http://www.21cnjy.com/5．…` 的前缀整体（含域名与末尾斜杠）被剥离。
URL_PREFIX = re.compile(r"^\s*(?:https?://|www\.)[^\s]*?(?=\d{1,2}\s*[．、])")
SECTHEAD = re.compile(r"^([一二三四五六七八九十])\s*[、．.]\s*.*?(选择|单选|多选|填空|实验|计算|解答|作图|简答|综合|阅读|探究|应用|问答)")
# 专项卷（B卷）按「考点」分节，标题形如「一、电磁波（共7小题）」，不含题型关键词。
# 既有 SECTHEAD 抓不到，这里补一条窄口径分支（必须带「共N小题」），不放宽上面的题型匹配。
SECTHEAD_ZX = re.compile(r"^[一二三四五六七八九十]+\s*[、．.]\s*.*（共\s*\d+\s*小题）")

# 2026-11-24 v2.2.0（R5）：整卷无分节标题 → started 恒 False → 全卷 0 题。
# 下面 4 条只补「专项卷 / 同步课时卷」的定稿标题，必须自带训练语义，不放宽题型匹配：
#   R5.1 「题型训练 / 专题训练 / 训练」
#   R5.2 「类型一　探究电阻…」「类型一：电学图像相关计算」
#   R5.3 「二、单元重要例题及其解析」（讲义型卷唯一含真题的节）
#   R5.4 「专题17.1 《电流与电压和电阻的关系》课节减负作业」（同步课时卷无大题号）
SECTHEAD_DRILL = re.compile(r"^(?:专题|题型)?训练$")
SECTHEAD_TYPE = re.compile(r"^类型\s*[一二三四五六七八九十]+\s*[：:　 ]")
SECTHEAD_EXAMPLE = re.compile(
    r"^[一二三四五六七八九十]+\s*[、．.]\s*(?:单元)?(?:重要)?例题")
SECTHEAD_HOMEWORK = re.compile(
    r"^专题\s*[\d.]+\s*《[^》]{2,40}》\s*(?:课节减负作业|课时作业|同步练习)")

# ★ 2026-12-07 R25：人教版讲义/专项卷节标题（数学8/数学7 段 42 卷 FAIL(EMPTY) 根因）。
#   现象：M8002/M8011/M8014… 的 orig.txt 有 89~194 行、题号齐全，但 make_jsonl 切出 0 题；
#         同一卷用 work_math9_scan 版解析器可切出 41 题 → 差异就在节标题与题头识别。
#   根因：本文件的 SECTHEAD* 系列（物理9 基准）不认「题型01 …」过渡标题与
#         「【即学即练1】/【典例1】/【变式1】」题头 → started 恒 False → 整卷被 continue 吞掉。
#   修法：补两条节标题窄口径 + 一段题头归一（见 parse_paper 内的 R25.3）。
SECTHEAD_TOPIC = re.compile(r"^题型\s*\d{1,3}\b")
# R29（2026-12-07）：`知识点1：<公式>` 这种带序号+冒号的形态（M8116 实测）。
#   旧口径 `^知识点\s*\S[^。？?]{0,40}$` 要求空白后接非空白且不超 40 字，
#   遇到 `知识点1：二次根式的除法法则：$\frac{\sqrt{a}}{\sqrt{b}}=…$` 直接失配。
SECTHEAD_ZSDTOP = re.compile(
    r"^知识点\s*\d{0,3}\s*[：:]?"
    r"|^知识点\s*\S[^。？?]{0,40}$")
# R29.2：章节课时卷标题（`19.2二次根式的乘法与除法（第2课时）`）。
SECTHEAD_LESSON = re.compile(r"^\d{1,2}\.\d{1,2}\s*\S{0,40}$")
# R25d（2026-12-07）：「专题01 分式化简求值的五种类型」这类过渡节标题
#   实测 M8013：orig.txt 首行即此形态，旧判据不认 → started 恒 False → 整卷 0 题。
SECTHEAD_ZHUANTI = re.compile(r"^专题\s*\d{1,3}\b")
# 讲义题头：可带前缀（如「【即学即练1】」「【典例2】」「【变式2-1】」「【例3】」）
QHEAD_TAG = re.compile(r"^【\s*(?:即学即练|典例|变式|例)\s*\d+(?:\s*[-－]\s*\d+)?\s*】"
                       r"|^【\s*(?:典例|变式|例)\s*\d+(?:\s*[-－]\s*\d+)?\s*】?")
OPT_SPLIT = re.compile(r"(?=(?:^|[\s　])([ABCD])\s*[．.])")

# 2026-11-15：源卷硬伤隔离名单（题目本身逻辑自相矛盾、无法在不篡改题面的前提下修正，
# 宁可整卷暂缓入库，也不把错答案喂给学生 / 前端）。
# PEX041#Q25（2026-11-15）：实景连接图 + 解析自述「S₁ 短接 L₂、电流不经 S₁」，但 C 项
#   「只闭合 S₁，L₁ 发光，有电流经过 S₁」在该接线方式下为真，与标称答案 D「同时闭合 S₁、S₂
#   电源短路」不能共存 —— 同一题存在两个正确项。AI 抽检 BLOCKER 实证
#   （Q_PHY9_84A0E2B92F）。整套 PEX041 已暂缓入库，本批以 PEX046 顶替；修复后再启用。
DROP_Q = {}


def drop_questions(pid, sections):
    """按 DROP_Q 剔除源卷硬伤题（HTML 预览与 JSONL 口径一致）。"""
    dead = DROP_Q.get(pid)
    if not dead:
        return sections
    kept = []
    for sec in sections:
        sec["qs"] = [q for q in sec["qs"] if q["n"] not in dead]
        if sec["qs"]:
            kept.append(sec)
    return kept


VEC_EXT = (".wmf", ".emf", ".tif", ".tiff")

# 2026-11-29 v2.3.0（R15）：Word 题图注「第1题图  第2题图  第3题图  第5题图」常把
# **多张题图并排**放在一行图注上方，图注本身与图片一一对应。
# 旧 parse_paper 把图注行当普通正文塞进 body，前面那组连续 img 又全部 append 给
# 当前题（=图注区之前的那道题），于是「一组图全挂上一题、被点名的题反而无图」。
# 本批物理 5 卷 90 题里 18 题配图错挂、2 题彻底缺图，全部由此产生（详见 SKILL §6.17）。
CAPTION_RE = re.compile(r"第\s*(\d{1,2})\s*题图")


def _caption_targets(line):
    """图注行 -> [(题号, 列位置)]；按列位置升序，与并排图片的左右顺序一一对应。"""
    return [(int(m.group(1)), m.start()) for m in CAPTION_RE.finditer(line or "")]


def _apply_caption_ownership(questions, pending):
    """把图注区「暂存」的图片按题号归还给真正属于它的题（失败则回退给原题）。

    pending 元素：{"n": 图注题号, "img": 图片名, "from_idx": 图注出现时的题序号,
                   "owner_idx": 图片原本被挂上去的题序号}
    匹配规则：从图注位置往后找**第一道**题号为 n 且尚未占用该图的题；
    这样多课时卷「同一题号重复出现」时不会跨课时错借（与 §6.15.2 R13 同口径）。
    """
    for ent in pending:
        n, img, owner_idx = ent["n"], ent["img"], ent["owner_idx"]
        target_idx = None
        for j in range(ent["from_idx"], len(questions)):
            q = questions[j]
            if q["n"] == n and img not in q["imgs"]:
                target_idx = j
                break
        if target_idx is None:
            # 找不到对应题（该题已被 drop_questions 淘汰/源卷漏排）→ 原样还给原题，绝不丢图
            if owner_idx is not None and img not in questions[owner_idx]["imgs"]:
                questions[owner_idx]["imgs"].append(img)
            continue
        questions[target_idx]["imgs"].append(img)

def _resolve_media(pid, name, sub="media", borrow=True):
    """把 .wmf/.emf 引用重定向到已转换的 .png（浏览器不支持 WMF/EMF）。

    borrow=False 时**只在本目录内找同名 .png**，绝不跨目录借。
    2026-10-14 修复：原实现无条件沿 (sub, media, media_sol, media_sol_hd) 降级，
    于是原卷里的 image15.wmf（media/ 下没有 image15.png）会从 media_sol/ 借到
    同名 image15.png 并返回 —— 但调用方（parse_paper / make_jsonl.build_stem）
    把结果硬编码渲染成 `media/<name>`，那个文件并不存在 → 落库图裂。
    实测仅 P048 受影响（4 张），历史 75 卷 0 处，故按窄口径只关掉 borrow。
    解析版图片（sub="media_sol"）仍保留借图能力：resolve_sol_imgs 会按
    hd/sol/media 逐级判定实际存在的目录，不依赖本函数的跨目录兜底。
    """
    if not name or not name.lower().endswith(VEC_EXT):
        return name
    png = os.path.splitext(name)[0] + ".png"
    subs = (sub,) if not borrow else (sub, "media", "media_sol", "media_sol_hd")
    for s in subs:
        cand = os.path.join(PAPERS, pid, s, png)
        if os.path.exists(cand) and os.path.getsize(cand) > 0:
            return png
        # ★ 2026-10-18 流程节点重构：若发现 .wmf/.emf 尚未转 PNG，实时触发高保真自绘转码！
        wmf_src = os.path.join(PAPERS, pid, s, name)
        if os.path.exists(wmf_src):
            try:
                from core.convert_wmf_to_png import wmf_to_png
                ok, _ = wmf_to_png(wmf_src, cand)
                if ok and os.path.exists(cand):
                    return png
            except Exception:
                pass
    return name

# ── R1：复合题小问选项误收为整题选项 ─────────────────────────────────────
# 2026-11-24 实证（PEX050#26 收 8 个、PEX051#27 收 8 个、PEX040#26、PEX090#13 收 10 个）：
# 实验/计算类复合题的小问体内自带 A．B．C．D 选项，旧实现无差别 extend 进
# q["opts"]，于是题被 make_jsonl「选项齐备即选择题」误升为 single_choice，
# answer_of() 按单选规则只抽孤立字母 → 答案与解析整体错位（SUSPECT_ANSWER）。
#
# 判据必须**同时**满足以下三条才判为「小问内部选项」，否则一律保留为整题选项
# （宁可漏判，也绝不清空真题选项）：
#   ① 不在选择题分节（选择/单选/多选/不定项）——P061#4、P228#2 是反例，必须放行；
#   ② 出现重复选项字母（唯一能证明收了多组小问选项的硬证据），或选项数 ≥6；
#   ③ 本题小问标记（（1）（2）…）≥2。
_SUBQ_MARK_RE = re.compile(r"（\s*[1-9]\s*）|\(\s*[1-9]\s*\)")
_SEC_CHOICE_RE = re.compile(r"选择|单选|多选|不定项")


def _subq_marks(q):
    txt = (q.get("stem") or "") + "\n" + "\n".join(q.get("body") or [])
    return len(_SUBQ_MARK_RE.findall(txt))


def _split_opts(q, sec_title=""):
    """把 q["opts"] 按「整题选项 / 小问内部选项」分流，返回 (opts, tail_lines)。

    只做保守收窄：判为小问选项时，把整题选项**清空**并把全部选项行退回正文；
    否则原样返回，行为与旧口径完全一致。

    判据分两级（都必须先排除选择题分节）：
      一级（硬证据）：重复选项字母，或选项数 ≥6 → 一定是多组小问选项；
      二级（结构证据）：① 本题有 ≥2 个小问标记；② 最后一个「（N）」小问标记出现在
        这些选项行**之前**（说明它们在某个小问之后，是该小问的选项/结论，而不是
        整题的 A/B/C/D 四个选项）。PEX083#21、PEX052#26 属二级。
    反例保护：P061#4 / P228#2 的小问标记在题干里但位于选项之前且只有一组 ABCD，
    因其所在分节是「单项选择题」，被第①条直接放行。
    """
    opts = list(q.get("opts") or [])
    if len(opts) < 2:
        return opts, []
    if _SEC_CHOICE_RE.search(str(sec_title or "")):
        return opts, []          # 选择题分节一律不动
    marks = _subq_marks(q)
    if marks < 2:
        return opts, []          # 无多小问特征，不动
    letters = [str(o).strip()[:1] for o in opts]
    dup = len(letters) != len(set(letters))
    if dup or len(opts) >= 6:
        return [], opts          # 一级：多组选项硬证据
    # 二级：最后一个小问标记之后，body 里只允许出现「选项行本身」与空行。
    # 若最后小问之后还有别的实质正文（如「（6）…其原因可能是____」），
    # 说明选项不是该小问的附属项，不当小问选项处理。
    body = [b for b in (q.get("body") or []) if str(b).strip()]
    last_idx = -1
    for i, b in enumerate(body):
        if _SUBQ_MARK_RE.search(b):
            last_idx = i
    if last_idx < 0:
        return opts, []
    for b in body[last_idx + 1:]:
        if not re.match(r"^\s*[ABCD]\s*[．.]", str(b)):
            return opts, []      # 小问之后还有非选项正文 → 不动
    return [], opts


def is_section(line):
    # R25e（2026-12-07）：Word 常把题图锚在标题行首，para_text 内联成
    #   `[IMG:image1.png]专题01 …` → ^专题/^题型 必然失配（M8013 实测 0 题）。
    #   判定前统一剥离图片标记；不改任何题型关键词判据。
    s = re.sub(r"\[IMG:[^\]]+\]", "", line or "").strip()
    return bool(SECTHEAD.match(s) or SECTHEAD_ZX.match(s)
                or SECTHEAD_DRILL.match(s) or SECTHEAD_TYPE.match(s)
                or SECTHEAD_EXAMPLE.match(s) or SECTHEAD_HOMEWORK.match(s)
                or SECTHEAD_TOPIC.match(s) or SECTHEAD_ZSDTOP.match(s)
                or SECTHEAD_ZHUANTI.match(s) or SECTHEAD_LESSON.match(s))



def split_options(text):
    """把含 A．B．C．D． 的行拆成选项列表。"""
    parts = [p.strip() for p in re.split(r"[\t]+", text) if p.strip()]
    out = []
    for p in parts:
        # 在中间的 B．/C．/D． 处再切
        segs = re.split(r"\s+(?=[BCD]\s*[．.])", p)
        for s in segs:
            s = s.strip()
            if s:
                out.append(s)
    # 仅当确实像选项才返回
    if out and all(re.match(r"^[ABCD]\s*[．.]", x) for x in out):
        return out
    if len(out) >= 2 and re.match(r"^[ABCD]\s*[．.]", out[0]):
        return out
    return None

def _is_handout_tokens(toks):
    """判断是否为「考点精讲 + 典例分析 + 随堂训练」讲义型文档（与普通试卷分流，零误伤常规试卷）。"""
    texts = [tk["v"].strip() for tk in toks if tk.get("t") == "p" and tk.get("v")]
    has_kp = any(re.match(r"^(?:考点精讲|典例分析|考点\s*1\s*[：:])", t) for t in texts)
    has_ex1 = any(re.match(r"^【\s*例\s*1\s*】", t) for t in texts)
    return has_kp and has_ex1


def _is_handout_note_head(s):
    """讲义内的知识梳理标题（进入 NOTES 态，忽略知识点数字条）。"""
    if re.match(r"^(?:考点精讲|知识点\s*\d*|知识梳理|考点\s*\d+\s*[：:])", s):
        return True
    # 如「一、磁现象」「二、电能的测量和计算：」「一、电功率（P）：」（非正式考试大题标题）
    if re.match(r"^[一二三四五六七八九十]{1,2}\s*[、．.]", s):
        if not re.match(r"^[一二三四五六七八九十]{1,2}\s*[、．.]\s*(?:选择|单选|多选|填空|计算|解答|作图|实验探究|综合应用)题\s*(?:[（(]|$)", s):
            return True
    return False


_HANDOUT_EX_HEAD = re.compile(r"^【\s*例\s*(\d+)\s*】\s*([\s\S]*)$")


def _is_tip_box_block(qs_batch, has_sol=None):
    """讲义例题后的「1. 注意事项… 2. …」规律总结条，若后紧跟重启的 `1．` 练习题且无任何解答/作答特征，则判定为笔记提示框而非真题。"""
    if not qs_batch:
        return False
    # 只要任一题含选项、作答括号/下划线/问号、或对应解析非空，即为真题
    for q in qs_batch:
        if q.get("opts"):
            return False
        s = (q.get("stem") or "") + " " + " ".join(q.get("body") or [])
        if re.search(r"[？?]|（\s*）|____|如图|下列|请|求|计算|判断|选填", s):
            return False
        if has_sol and has_sol(q):
            return False
    return True


def _parse_handout_paper(pid, toks):
    """讲义型文档专用解析器：过滤知识点笔记行与总结提示框，保留【例N】与训练题并重编全局题号。"""
    # 若存在 solution.txt，先解析出无编号的原始练习块（含是否拥有解析内容）用于辅助区分「总结条 1.2.」与真题
    sol_raw_items = _parse_handout_sol_items(pid)
    has_sol_by_block = {item["_raw_key"]: bool(item["full"]) for item in sol_raw_items}

    sections = []
    cur_sec = {"title": "一、典例与训练", "qs": []}
    sections.append(cur_sec)
    cur_q = None
    mode = "NOTES"  # NOTES | EXAMPLES | EXERCISES
    block_idx = 0
    sub_run = 0
    pending_ex_batch = []
    from collections import Counter
    img_freq = Counter(tk["v"] for tk in toks if tk.get("t") == "img")
    deco_imgs = {k for k, v in img_freq.items() if v >= 12}

    def _flush_batch(restarted=False):
        nonlocal pending_ex_batch
        if not pending_ex_batch:
            return
        if restarted and _is_tip_box_block(
            pending_ex_batch,
            has_sol=lambda q: has_sol_by_block.get(q.get("_raw_key"), False),
        ):
            pending_ex_batch = []
            return
        cur_sec["qs"].extend(pending_ex_batch)
        pending_ex_batch = []

    for tk in toks:
        if tk["t"] == "p":
            line = tk["v"].strip()
            if not line:
                continue
            if re.match(r"^(?:典例分析|规律总结|方法归纳|易错点拨|知识归纳|本考点考查的重点是|注\s*[：:])", line):
                if cur_q and (cur_q.get("opts") or cur_q.get("_is_ex")):
                    cur_q = None
                continue
            if _is_handout_note_head(line):
                _flush_batch(restarted=False)
                mode = "NOTES"
                cur_q = None
                block_idx += 1
                sub_run = 0
                if re.match(r"^考点\s*\d+", line):
                    sec_title = line
                    if cur_sec["qs"]:
                        cur_sec = {"title": sec_title, "qs": []}
                        sections.append(cur_sec)
                    else:
                        cur_sec["title"] = sec_title
                continue
            m_ex = _HANDOUT_EX_HEAD.match(line)
            if m_ex:
                _flush_batch(restarted=False)
                mode = "EXAMPLES"
                sub_run += 1
                raw_no = "例" + m_ex.group(1)
                cur_q = {"n": 0, "_orig_no": raw_no, "_is_ex": True,
                         "_raw_key": (block_idx, sub_run, raw_no),
                         "stem": clean_stem(m_ex.group(2)), "opts": [], "body": [], "imgs": [], "tables": []}
                cur_sec["qs"].append(cur_q)
                continue
            if mode == "NOTES":
                continue
            m = QHEAD.match(line)
            if m and 1 <= int(m.group(1)) <= 99:
                num = int(m.group(1))
                if num == 1 and pending_ex_batch:
                    _flush_batch(restarted=True)
                    sub_run += 1
                elif mode == "EXAMPLES":
                    sub_run += 1
                mode = "EXERCISES"
                cur_q = {"n": 0, "_orig_no": str(num), "_is_ex": False,
                         "_raw_key": (block_idx, sub_run, str(num)),
                         "stem": clean_stem(m.group(2)), "opts": [], "body": [], "imgs": [], "tables": []}
                pending_ex_batch.append(cur_q)
                continue
            if cur_q is not None:
                line_c = strip_score_annotations(line).strip()
                opts = split_options(line_c)
                if opts:
                    cur_q["opts"].extend(opts)
                elif cur_q.get("_is_ex") and cur_q.get("opts") and len(line_c) >= 18 and not re.match(r"^[A-D]\s*[．.]", line_c):
                    cur_q = None
                else:
                    cur_q["body"].append(line_c)
        elif tk["t"] == "img":
            if mode != "NOTES" and cur_q is not None:
                img_name = _resolve_media(pid, tk["v"], "media", borrow=False)
                if tk["v"] not in deco_imgs and img_name not in deco_imgs:
                    if not cur_q["imgs"] or cur_q["imgs"][-1] != img_name:
                        cur_q["imgs"].append(img_name)
        elif tk["t"] in ("tbl", "table"):
            if mode != "NOTES" and cur_q is not None:
                if cur_q.get("_is_ex") and cur_q.get("opts"):
                    cur_q = None
                else:
                    cur_q["tables"].append(tk["v"])
    _flush_batch(restarted=False)
    # 连续重编全局题号 1..M
    seq = 0
    out_secs = [s for s in sections if s["qs"]]
    for s in out_secs:
        for q in s["qs"]:
            seq += 1
            q["n"] = seq
    return out_secs


def _parse_handout_sol_items(pid):
    """解析讲义 solution.txt 题目列表，保留空/非空【解答】以便与 orig 对齐并剔除纯总结框。"""
    spath = os.path.join(PAPERS, pid, "solution_inline.txt")
    if not os.path.exists(spath):
        spath = os.path.join(PAPERS, pid, "solution.txt")
    if not os.path.exists(spath):
        return []
    lines = preprocess_single_file_solution(open(spath, encoding="utf-8").read()).splitlines()
    # ★ 2026-12-12 v2.4.3 R40：题答合一卷答案区无分节标题 → started 恒 False →
    #   解析全部被跳过（实测 PG1043 slots=0）。preprocess_single_file_solution()
    #   只有在「题答合一 + 独立答案分界线 + 后段题号从 1 重新开始」三条件全命中时
    #   才剥离前段原卷题干；一旦它真动过文本，说明剩下的就是纯答案区，必须开始收集。
    #   未命中的卷（绝大多数）行为零变化。
    _sol_raw = open(spath, encoding="utf-8").read()
    _sol_pre = preprocess_single_file_solution(_sol_raw)
    _ans_only_mode = (_sol_pre != _sol_raw)
    lines = _sol_pre.splitlines()
    items = []
    mode = "NOTES"
    block_idx = 0
    sub_run = 0
    cur = None
    in_sol = False
    pending = []

    def _flush_sol(restarted=False):
        nonlocal pending
        if not pending:
            return
        if restarted and all(not it["full"] for it in pending):
            pending = []
            return
        items.extend(pending)
        pending = []

    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        if _is_handout_note_head(s):
            _flush_sol(restarted=False)
            mode = "NOTES"
            cur = None
            in_sol = False
            block_idx += 1
            sub_run = 0
            continue
        if re.match(r"^(?:典例分析|规律总结|方法归纳|易错点拨|知识归纳|本考点考查的重点是)", s):
            in_sol = False
            continue
        m_ex = _HANDOUT_EX_HEAD.match(s)
        if m_ex:
            _flush_sol(restarted=False)
            mode = "EXAMPLES"
            sub_run += 1
            raw_no = "例" + m_ex.group(1)
            cur = {"_raw_key": (block_idx, sub_run, raw_no), "_orig_no": raw_no,
                   "stem": m_ex.group(2).strip(), "answer": "", "full": []}
            items.append(cur)
            in_sol = False
            continue
        if mode == "NOTES":
            continue
        if s.startswith("[[IMG"):
            m_img = re.match(r"^\[\[IMG\s+([^\]]+)\]\]$", s)
            if m_img and cur is not None and in_sol:
                img_name = _resolve_media(pid, m_img.group(1), "media_sol")
                cur["full"].append(f"[IMG:{img_name}]")
            continue
        m = QHEAD.match(s)
        if m and 1 <= int(m.group(1)) <= 99 and (not in_sol or mode == "EXERCISES" or int(m.group(1)) == 1):
            if not (in_sol and mode == "EXAMPLES" and int(m.group(1)) > 1):
                num = int(m.group(1))
                if num == 1 and pending:
                    _flush_sol(restarted=True)
                    sub_run += 1
                elif mode == "EXAMPLES":
                    sub_run += 1
                mode = "EXERCISES"
                cur = {"_raw_key": (block_idx, sub_run, str(num)), "_orig_no": str(num),
                       "stem": m.group(2).strip(), "answer": "", "full": []}
                pending.append(cur)
                in_sol = False
                continue
        if cur is not None:
            if s.startswith(("【解答】", "【解析】", "【分析】", "【答案】", "【参考答案】")) or re.match(r"^(?:答案|参考答案)\s*[：:]", s):
                in_sol = True
            if in_sol:
                cur["full"].append(s)
                mm = (re.match(r"^【(?:参考)?答案】\s*(.*)$", s)
                      or re.match(r"^(?:参考答案|答案)\s*[：:]\s*(.*)$", s))
                if mm and not cur["answer"]:
                    ans = mm.group(1).strip().rstrip("。．.")
                    cur["answer"] = ans if ans else "（见下方解析）"
    _flush_sol(restarted=False)
    return items


def _parse_handout_solution(pid):
    """按连续全局题号对齐讲义解析，优先按原位置序列对齐，缺项时按 _raw_key/题干前12字精确对齐。"""
    toks = json.load(open(os.path.join(PAPERS, pid, "orig_stream.json"), encoding="utf-8"))
    orig_secs = _parse_handout_paper(pid, toks)
    orig_qs = [q for s in orig_secs for q in s["qs"]]
    sol_items = _parse_handout_sol_items(pid)
    res = {}
    if len(orig_qs) == len(sol_items):
        for q, it in zip(orig_qs, sol_items):
            res[q["n"]] = {"answer": it["answer"], "full": it["full"]}
        return res
    by_key = {it["_raw_key"]: it for it in sol_items}
    used = set()
    for q in orig_qs:
        it = by_key.get(q.get("_raw_key"))
        if it is None:
            st12 = re.sub(r"\s+", "", q["stem"])[:12]
            for idx, cand in enumerate(sol_items):
                if idx not in used and st12 and st12 in re.sub(r"\s+", "", cand["stem"]):
                    it = cand
                    used.add(idx)
                    break
        if it:
            res[q["n"]] = {"answer": it["answer"], "full": it["full"]}
    return res


def _preprocess_tokens_for_swallow(toks):
    """R38 M1/M2/M3：切题前把「会被吞的题」从源卷令牌里救回来。

    只做三件事，**不改任何闸门阈值、不改任何已切出题的题干/选项/答案**：
      M1 同一 Word 段落内含多道题（换行分隔）→ 拆成多个段落 token；
      M2 题号后紧跟小数/单位（`4.1MHz=…`）→ 重写为 `4．1MHz=…`，使 QHEAD 命中；
      M3 题号行行首被第三方站点 URL 污染 → 剥离前缀（站点水印，不写入题干）。

    判据均在**行首**生效，正文中间的「11.2 g」等物理量形态完全不受影响。
    """
    out = []
    for tk in toks:
        if tk.get("t") != "p":
            out.append(tk)
            continue
        raw = tk.get("v") or ""
        # M1：含换行的段落按行拆分（拆分后每行仍是段落 token，逐一走既有分支）
        if "\n" in raw:
            parts = [x for x in raw.split("\n") if x.strip()]
            if len(parts) > 1:
                for p in parts:
                    out.append({"t": "p", "v": p})
                continue
        out.append(tk)

    # M2 / M3：逐段落修正题号行形态
    for tk in out:
        if tk.get("t") != "p":
            continue
        s = tk.get("v") or ""
        if not s:
            continue
        # M3：剥离行首 URL / www 前缀
        if re.match(r"^\s*(?:https?://|www\.)", s):
            u = URL_PREFIX.match(s)
            if u:
                s = s[u.end():]
                if not s.strip():
                    tk["v"] = ""
                    continue
                tk["v"] = s          # ★ 必须写回，否则剥离结果被丢弃
        # M2：题号后紧跟小数/单位 → 把 `N.` 改写成 `N．`（全角），使 QHEAD 命中
        if not QHEAD.match(s.strip()):
            md = QHEAD_DECIMAL.match(s.strip())
            if md:
                n = int(md.group(1))
                if 1 <= n <= 99:
                    # 只把「题号.」的半角点改成全角「．」，小数部分原样保留，
                    # 保证题干内容（4.1MHz=… → 4．1MHz=…）零丢失。
                    tk["v"] = "%d．%s" % (n, md.group("body"))
    return out


def _truncate_answer_tail(toks, pid=""):
    """R40（2026-12-12）：题干侧答案区截断（题答合一单文件卷）。

    与解析侧 `score_cleaner.preprocess_single_file_solution()` 的分界判据**逐字同源**：
      ① 分界行必须匹配 `_ANS_DIVIDER_RE`（【参考答案】/【答案与解析】/参考答案/答案 等）；
      ② 分界行位置 > 全文 35%（避免卷首出现「答案」二字被误裁）；
      ③ 分界行之前必须已有 `1．` 式题号行（确认前面确实是原卷部分）；
      ④ 分界行之前不得已有【解析】/【详解】等解析标签（否则不是题答合一形态）。

    命中则返回截断后的令牌列表（截断点之前），否则原样返回同一对象。
    零副作用：只读、不改写传入令牌；不涉及题号/选项/表格/图片任何处理。
    """
    if not toks:
        return toks
    # 用「\n」拼接全部段落文本，与 solution 侧同一套行语义对齐
    ps = [tk for tk in toks if tk.get("t") == "p" and tk.get("v")]
    if len(ps) < 8:
        return toks
    text = "\n".join(tk["v"] for tk in ps)
    if not text.strip():
        return toks

    cut_p_idx = None
    for m in _ANS_DIVIDER_RE.finditer(text):
        pre = text[:m.start()]
        if m.start() <= len(text) * 0.35:
            continue
        if not re.search(r"(?m)^\s*1\s*[．.、]", pre):
            continue
        if re.search(r"(?m)【\s*(?:解析|详解|解答|分析|点拨|考点)\s*】"
                     r"|^\s*1\s*[．.、]\s*(?:答案|【答案】)", pre):
            continue
        cut_p_idx = m.start()
        break
    if cut_p_idx is None:
        return toks

    # 把字符偏移映回「第几个 p 令牌内的哪个字符位置」
    acc = 0
    for i, tk in enumerate(toks):
        if tk.get("t") != "p" or not tk.get("v"):
            continue
        v = tk["v"]
        if acc + len(v) >= cut_p_idx:
            off = cut_p_idx - acc
            if off <= 0:
                out = toks[:i]
            else:
                head = v[:off].rstrip()
                out = list(toks[:i])
                if head:
                    tk2 = dict(tk)
                    tk2["v"] = head
                    out.append(tk2)
            if pid:
                print("[%s] R40 题干侧截断答案区：%d -> %d 个令牌"
                      % (pid, len(toks), len(out)))
            return out
        acc += len(v) + 1  # 与 text 拼接使用的 "\n" 保持一致
    return toks


def parse_paper(pid):
    toks = json.load(open(os.path.join(PAPERS, pid, "orig_stream.json"), encoding="utf-8"))
    if _is_handout_tokens(toks):
        return _parse_handout_paper(pid, toks)

    # ★ 2026-12-12 v2.4.3 R40：题干侧答案区截断。
    #   题答合一单文件卷（orig == solution_src）在 orig_stream 里同样含有
    #   「答案 / 参考答案」分界行与后续答案区；旧逻辑从不截断 → 答案区被
    #   is_section() 认作新分节、答案区题号被当新题切出 → 末题题干混入
    #   【解析】正文（G8.13 整卷阻断）且 _solkey 重号污染致解析对齐失效。
    #   判据与 score_cleaner 解析侧逐字同源，未命中的卷零变化。
    toks = _truncate_answer_tail(toks, pid)

    # ── R25.3b（2026-12-07）：讲义/专项卷题头归一 ────────────────────────
    #   ① 源卷用「【即学即练1】」「【典例1】」「【变式2】」「【例1】」作题目起点，
    #      **且整卷没有** `1．`式题号时才需要改写（如 M8013 专题卷）。
    #      M8011 等卷本来就有题号，标签只是过渡行 —— 无条件改写会造成
    #      同节内 n=[1,1,2,2] 重复题号，答案解析整体错位（实测）。
    #   ② 逐段判定（R25.3c，2026-12-07 二次修正）：
    #      「从当前节标题到下一节标题之前」若存在任一 `NN．` 题号 → 本节不改写；
    #      若整段都没有数字题号 → 本节内标签行按连续编号改写。
    #      实测依据：M8002/M8011 的「题型01…」小节里，部分小节用 `N．`、
    #      部分小节只用「【典例1】【变式1】」；整卷级开关会把后者整节切空（0 题）。
    #   ③ 改写后仍走原有 QHEAD 链路，选项拆分/答案对齐语义不变。
    _tag_cnt = 0
    _seg_start = 0
    _n_tok = len(toks)
    _i_tk = 0
    while _i_tk <= _n_tok:
        _is_edge = _i_tk == _n_tok
        if not _is_edge:
            _t2 = toks[_i_tk]
            _is_edge = (_t2.get("t") == "p" and _t2.get("v")
                        and is_section(_t2["v"].strip()))
        if _is_edge:
            _seg = toks[_seg_start:_i_tk]
            _has_num = any(_x.get("t") == "p" and _x.get("v")
                           and QHEAD.match(_x["v"].strip()) for _x in _seg)
            if not _has_num:
                for _x in _seg:
                    if _x.get("t") != "p" or not _x.get("v"):
                        continue
                    _mt = QHEAD_TAG.match(_x["v"].strip())
                    if _mt:
                        _tag_cnt += 1
                        _x["v"] = _x["v"].replace(_mt.group(0), "%d．" % _tag_cnt, 1)
            _seg_start = _i_tk + 1
        _i_tk += 1

    # 自动补齐源卷漏排题号（2026-11-02 专项治理：P118 漏 11，P119 漏 16，P122 漏 4、12）
    if pid == "P118":
        for tk in toks:
            if tk.get("t") == "p" and "如图甲所示电路中的两个电灯是" in tk.get("v", ""):
                if not re.match(r"^\s*11\s*[．.]", tk["v"]):
                    tk["v"] = "11．" + tk["v"].lstrip()
    elif pid == "P119":
        for tk in toks:
            if tk.get("t") == "p" and "创建生态文明城市需要我们共同关注环境" in tk.get("v", ""):
                if not re.match(r"^\s*16\s*[．.]", tk["v"]):
                    tk["v"] = "16．" + tk["v"].lstrip()
    elif pid == "P122":
        for tk in toks:
            if tk.get("t") == "p" and "月初小明家中的电能表示数为" in tk.get("v", ""):
                if not re.match(r"^\s*4\s*[．.]", tk["v"]):
                    tk["v"] = "4．" + tk["v"].lstrip()
            elif tk.get("t") == "p" and "如果把两灯串联在220V 的电路中" in tk.get("v", ""):
                if not re.match(r"^\s*12\s*[．.]", tk["v"]):
                    tk["v"] = "12．" + tk["v"].lstrip()

    # ★ 2026-12-08 v2.4.0 R38 M1/M2/M3：切题前预处理源卷令牌（不改主循环结构）。
    #   M1 【一行多题】：同一 Word 段落内用换行分隔了多道题（题号各起一行）。
    #     旧逻辑整段送 QHEAD，`([\s\S]*)$` 贪婪吞掉整段 → 只认第一行题号，
    #     其余行被当作上一题的 body 吞掉 → 题号断号 → G8 报「源卷漏排题号」
    #     （PEX194 Q2「除了飞机、汽车、摩托车之外…」实证）。
    #     修法：把这类段落拆成多个独立段落 token，逐段走既有分支。
    #   M2 【题号后紧跟小数/单位】：题号行以 `4.1MHz=…` 开头，QHEAD 的
    #     `\.(?!\d)` 负向断言（为避免把正文「11.2 g」当题号）导致 `4.` 不被当题号，
    #     整题并入上一题 body → 断号（PEX235 Q4「1MHz=___ kHz」实证）。
    #     修法：仅在**行首**且题号 ≤99 且小数点后紧跟字母/单位时，认定为题号行。
    #     正文中间的「11.2 g」不处于行首，绝不受影响。
    #   M3 【行首 URL 前缀污染】：题号行被第三方站点 URL 前缀污染
    #     （`http://www.21cnjy.com/5．用天然气烧水…`），行首不是数字 →
    #     QHEAD 失配 → 该题被吞（PEX194 Q5 实证）。
    #     修法：剥离行首 URL/www 前缀（站点水印），被剥离部分不写入题干。
    toks = _preprocess_tokens_for_swallow(toks)

    sections = []          # [(sec_title, [questions])]
    cur_sec = None
    cur_q = None
    started = False
    # R15：图注区暂存。图注行出现时把「并排那组图」暂存下来，最后按题号归还。
    cap_pending = []
    cap_stage = []         # 图注行之前连续出现的 img（尚未决定归属）
    cap_owner_idx = [None]

    def _flush_cap():
        """图注区收口：按列顺序把暂存图配给被点名的题号。"""
        if not cap_pending and not cap_stage:
            return
        if cap_stage:
            # 有图无图注（或图注数对不上）→ 保守回退：全部还给图注前那道题
            if cap_owner_idx[0] is not None:
                for im in cap_stage:
                    if im not in questions_all[cap_owner_idx[0]]["imgs"]:
                        questions_all[cap_owner_idx[0]]["imgs"].append(im)
        cap_stage.clear()
        cap_pending.clear()
        cap_owner_idx[0] = None

    questions_all = []

    for tk in toks:
        if tk["t"] == "p":
            line = tk["v"].strip()
            if is_section(line):
                _flush_cap()
                started = True
                cur_sec = {"title": re.sub(r"\[IMG:[^\]]+\]", "", line).strip(),
                           "qs": []}
                sections.append(cur_sec)
                cur_q = None
                continue
            # R25f（2026-12-07）：知识点梳理块内的编号条不是真题。
            #   实测 M8002：`知识点  三角形的三边关系` 之后紧跟
            #   `1．三角形的三边关系：` + 定义正文，然后才到 `【即学即练1】`。
            #   旧逻辑把该条当题 -> 题干只有小标题、无选项无答案 ->
            #   G1/G1.1/G7 连锁阻断，且本节后续题号整体错位一位。
            #   判据三重收窄：① 本节是「知识点…」类；② 行形如 `N．短标题：`
            #   （冒号收尾、<=20 字、无选项/作答括号/「如图」）；③ 本节尚无题。
            if (cur_sec is not None and not cur_sec["qs"]
                    and SECTHEAD_ZSDTOP.match(cur_sec["title"])):
                _mnote = re.match(r"^\d{1,2}\s*[．.、]\s*([^（(]{2,20})[：:]\s*$",
                                  line)
                if _mnote and not re.search(r"[A-D]\s*[．.]|如图", line):
                    cur_sec["title"] += " / " + _mnote.group(1).strip()
                    continue
            # R25.3b：讲义过渡标签行（【即学即练N】/【典例N】/【变式N】/【例N】）
            #   绝不并入上一题 body —— 否则题干尾部会粘上「【变式2】」这类残留
            #   （G8 相邻异常标点同源）。此判定与是否改写无关，始终生效。
            if QHEAD_TAG.match(line):
                continue
            if not started:
                continue
            caps = _caption_targets(line)
            if len(caps) >= 2:
                # 题图注行：本身不是题干正文（旧版会塞进 body 污染题干），
                # 且此刻 cur_q["imgs"] 里最后 len(caps) 张才是题图区那组图。
                if cur_q is not None and len(cap_stage) >= len(caps):
                    take = cap_stage[-len(caps):]
                    del cap_stage[len(cap_stage) - len(caps):]
                    for (n_c, _pos), im in zip(caps, take):
                        if im in cur_q["imgs"]:
                            cur_q["imgs"].remove(im)
                        cap_pending.append({
                            "n": n_c, "img": im,
                            "from_idx": len(questions_all) - 1,
                            "owner_idx": len(questions_all) - 1 if questions_all else None,
                        })
                # 图注行不写入 body
                continue
            m = QHEAD.match(line)
            # 上界 99：QHEAD 本身只允许 1~2 位数字，此处原为 50，
            # 会把 51 题起的卷（P033 第十八章 B 卷共 55 题）整段静默丢弃 —— 题号不匹配即当正文吞进上一题。
            # 超过 50 题的专项卷在 2026-10-11 之前从未入库（历史最大 45 题），故此 bug 一直隐形。
            if m and 1 <= int(m.group(1)) <= 99:
                _flush_cap()
                num = int(m.group(1))
                cur_q = {"n": num, "stem": clean_stem(m.group(2)), "opts": [],
                         "body": [], "imgs": [], "tables": []}
                cur_sec["qs"].append(cur_q)
                questions_all.append(cur_q)
                continue
            if cur_q is not None:
                line = strip_score_annotations(line).strip()
                opts = split_options(line)
                if opts:
                    cur_q["opts"].extend(opts)
                else:
                    cur_q["body"].append(line)
        elif tk["t"] == "img":
            if cur_q is not None:
                img_name = _resolve_media(pid, tk["v"], "media", borrow=False)
                # Word 里同一张图被重复锚定（如 P025 Q7 的 image12）时只保留一张，
                # 否则题干会渲染出两幅完全相同的插图。
                if not cur_q["imgs"] or cur_q["imgs"][-1] != img_name:
                    cur_q["imgs"].append(img_name)
                    cap_stage.append(img_name)
                    cap_owner_idx[0] = len(questions_all) - 1
        elif tk["t"] in ("tbl", "table"):
            if cur_q is not None:
                cur_q["tables"].append(tk["v"])
    _flush_cap()
    _apply_caption_ownership(questions_all, cap_pending)
    # R1：复合题小问选项分流（判据见 _split_opts；不满足时零行为变化）
    for _sec in sections:
        for _q in _sec["qs"]:
            _opts, _tail = _split_opts(_q, _sec["title"])
            if _tail:
                _q["opts"] = _opts
                _q["body"].extend(_tail)
    # R2：给每题挂上「解析侧槽位键」，与 parse_solution 的同名计数器口径一致
    # （跨分节题号重复时用 (n, k)，否则用 int(n)）。之后即使 drop_questions
    # 删题，_solkey 也不会漂移，取答案/解析时零歧义。
    occ = {}
    for _sec in sections:
        for _q in _sec["qs"]:
            k = occ.get(_q["n"], 0)
            occ[_q["n"]] = k + 1
            _q["_solkey"] = _q["n"] if k == 0 else (_q["n"], k)
    return sections

def _normalize_solution_qhead(lines):
    """R38-2：解析侧题号形态归一（与题干侧 M2/M3 判据完全一致）。

    返回新列表；对每行：
      M3：剥离行首第三方 URL / www 前缀（站点水印，不属于题目内容）；
      M2：行首形如 `N.` 且小数点后紧跟字母/单位时，把半角点改写为全角 `．`，
          使 QHEAD 能识别为题号行（否则该行会并入上一题解析）。
    行内其它位置一律不动。
    """
    out = []
    for line in lines:
        s = line
        if re.match(r"^\s*(?:https?://|www\.)", s):
            u = URL_PREFIX.match(s)
            if u:
                s = s[u.end():]
        st = s.strip()
        if st and not QHEAD.match(st):
            md = QHEAD_DECIMAL.match(st)
            if md:
                n = int(md.group("num"))
                if 1 <= n <= 99:
                    s = "%d．%s" % (n, md.group("body"))
        out.append(s)
    return out


def parse_solution(pid):
    """按题号切解析，返回 {n: {'answer':..., 'full':[...]}}。
    引入单调递增护栏（Monotonic Guard）：非新分节下，后出现的非递增题号（如表格数据行 '1.4 | 1.4' 或小问）
    不得回退覆盖已有题目的解析与答案。
    """
    _orig_s = os.path.join(PAPERS, pid, "orig_stream.json")
    if os.path.exists(_orig_s):
        try:
            _toks = json.load(open(_orig_s, encoding="utf-8"))
            if _is_handout_tokens(_toks):
                return _parse_handout_solution(pid)
        except Exception:
            pass
    # 优先读「内联保位版」solution_inline.txt（由 build_sol_inline.py 生成，
    # 段内公式图已回到文字原位）；不存在时回退旧 solution.txt，历史卷不受影响。
    spath = os.path.join(PAPERS, pid, "solution_inline.txt")
    if not os.path.exists(spath):
        spath = os.path.join(PAPERS, pid, "solution.txt")
    lines = preprocess_single_file_solution(open(spath, encoding="utf-8").read()).splitlines()
    # ★ 2026-12-12 v2.4.3 R40：题答合一卷答案区无分节标题 → started 恒 False →
    #   解析全部被跳过（实测 PG1043 slots=0）。preprocess_single_file_solution()
    #   只有在「题答合一 + 独立答案分界线 + 后段题号从 1 重新开始」三条件全命中时
    #   才剥离前段原卷题干；一旦它真动过文本，说明剩下的就是纯答案区，必须开始收集。
    #   未命中的卷（绝大多数）行为零变化。
    _sol_raw = open(spath, encoding="utf-8").read()
    _sol_pre = preprocess_single_file_solution(_sol_raw)
    _ans_only_mode = (_sol_pre != _sol_raw)
    lines = _sol_pre.splitlines()
    # ★ 2026-12-08 v2.4.1 R38-2：解析侧同步 R38 的 M2/M3 题号形态归一。
    #   背景：R38 v2.4.0 只修了**题干侧**（orig_stream 令牌预处理），
    #   解析侧走的是 solution_inline.txt 按行路径，未同步 —— 于是
    #   「4.1MHz=___kHz. …」这类「题号后紧跟小数」的题号行在解析侧失配，
    #   整段并入上一题解析（PEX235 Q3 analysis 尾部混入 Q4 题干与解析，
    #   而 Q4 解析槽位为空；AI 质检判 STEM_LEAK）。
    #   修法：解析侧对每行套用与题干侧**完全相同**的 M2/M3 判据，
    #   使两侧题号形态一致，解析才能正确归位到各自题目。
    #   判据零放宽：仅在行首、题号 ≤99、小数点后紧跟字母/单位时改写；
    #   正文中的「11.2 g」等物理量形态（不在行首）完全不受影响。
    lines = _normalize_solution_qhead(lines)
    res = {}
    seq = []            # 题号出现序列（含跨分节重复），用于与 parse_paper 精确对齐
    cur = None          # 当前槽位键：首次出现 int(n)，重复出现 (n, k)
    cur_num = None      # 当前题号整数（单调护栏用；分节后重置）
    occ_ct = {}         # 每个题号已出现的次数
    started = _ans_only_mode   # R40：题答合一卷剥离后只剩答案区，直接开始收集
    in_example = False
    ans_open = False    # R4：答案多行续拼状态
    for line in lines:
        s = line.strip()
        # 讲义「典例分析」里的【例N】自带【答案】，不属于任何真题。整段标记跳过，
        # 否则会被挂到讲义小编号题号上，制造错位答案（PEX090 / PEX015 实证）。
        if s.startswith("【例") or re.match(r"^例\s*\d+", s):
            in_example = True
        if is_section(s):
            started = True
            cur = None
            cur_num = None
            in_example = False
            ans_open = False
            continue
        if not started:
            continue
        if s.startswith("[[IMG"):
            m_img = re.match(r"^\[\[IMG\s+([^\]]+)\]\]$", s)
            if m_img and cur is not None:
                img_name = _resolve_media(pid, m_img.group(1), "media_sol")
                res[cur]["full"].append(f"[IMG:{img_name}]")
            continue
        # ★ 2026-11-24 R3 修复（PEX083#2/#5/#6 实证）：
        #   solution_inline.txt 里公式/题图常以 `[IMG:image3.jpeg]2．如图…` 的形式
        #   内联**粘在题号前面**。旧实现因行首不是数字而 QHEAD 失配，于是该题整段
        #   （题干+选项+【答案】）被并入上一题 —— 该题答案槽位永久缺失，上一题解析
        #   里混进下一题正文，正是 ANSWER_MISALIGNED / TRUNCATED_TEXT 的源头。
        #   现先剥离行首连续 [IMG:...] 前缀，再按题号归属。
        lead_imgs = []
        while True:
            m_lead = re.match(r"^\[IMG:([^\]]+)\]\s*", s)
            if not m_lead:
                break
            lead_imgs.append(m_lead.group(1))
            s = s[m_lead.end():].strip()
        if lead_imgs and not s:
            if cur is not None:
                res[cur]["full"].extend(f"[IMG:{x}]" for x in lead_imgs)
            continue
        m = QHEAD.match(s)
        if m and 1 <= int(m.group(1)) <= 99:
            num = int(m.group(1))
            in_example = False
            ans_open = False
            if cur is not None and cur_num is not None and num <= cur_num:
                # 题号未单调递增（多为表格数据行 1.4 | 3.1 等），视为当前题正文，不切新题
                if cur in res and s:
                    res[cur]["full"].extend(f"[IMG:{x}]" for x in lead_imgs)
                    res[cur]["full"].append(s)
                continue
            # ★ 2026-11-23 R2 修复（PEX083#19 实证）：
            #   源卷解析尾部混入他卷时，分节后题号会**重启**（「五、计算题」里再次出现
            #   16、19）。旧实现 `res[num] = {...}` 直接覆盖前一个同名槽位，导致「四、
            #   实验题」的 Q19（测电阻 Rx）拿到「五、计算题」Q19（电源电压）的答案与解析
            #   —— ANSWER_MISALIGNED「答案和解析整体串入另一道题」的真实根因。
            #   现改为：首次出现用 int(n)，重复出现用 (n, k) 独立槽位，绝不覆盖。
            k = occ_ct.get(num, 0)
            occ_ct[num] = k + 1
            cur = num if k == 0 else (num, k)
            cur_num = num
            res[cur] = {"answer": "", "full": []}
            seq.append(cur)
            # ★ 2026-12-07 R26：题号行括号内嵌答案（题答合一卷）。
            #   现象：数学7 M7013 的 solution.txt 逐行照抄源卷，答案只写在题号行：
            #     `1.下列各式中是方程的是（C）`
            #   全卷没有【答案】/答案：/答： 任何标签 → 26 题里 24 题 answer 为空
            #   → make_jsonl 落占位「见解析」→ G1/G1.1/G7 连锁阻断（31 项）。
            #   判据与 core/answer_extract.py R24b 完全一致，三重收窄：
            #     ① 必须是题号行（本节已在 QHEAD 分支内）；
            #     ② 该行**以** `（X）`/`(X)` 收尾（其后只允许标点/空白/图片标记）；
            #     ③ 括号内仅一个 A-F 字母（排除「（1）」小问编号、「（AB）」多选）。
            # ★ 2026-12-07 v1.9.3 R35：题号行兜底答案改为**延迟回填**。
            #   现象：物理8 P8271#33「使用天平测量质量」共 4 小问，源卷【答案】行为
            #     「（1）右、（2）5、（3）34、（4）BC」（权威完整答案）。
            #     但题号行正文含「则应取下10g砝码，加上 5g 砝码」，被 R28b 的
            #     「题号行末纯数值答案」判据捕获 → answer 被抢先写成 '5g'；
            #     随后【答案】行因 `mm and not res[cur]["answer"]` 条件不成立而被跳过，
            #     其余 3 小问答案全部丢失（4 小问题只剩 1 个值）。
            #   根因：R26/R27/R28b 属「题号行兜底提取」，权威度**低于**【答案】/【参考答案】/
            #     答案：/答： 等显式答案标签，却先于它们写入，导致抢占。
            #   修法（零阈值放宽、零判定变更）：三种题号行兜底结果一律**暂存**到
            #     `_inline_answer`，不立即写 answer；等整块解析完成、确认该槽位
            #     仍无任何权威答案时，才回填。权威答案出现时永远优先。
            #   影响面：仅改变「题号行兜底」与「显式答案标签」的优先级，
            #     不改变任一判据本身；R26/R27/R28b 原本命中的题答合一卷
            #     （无任何显式答案标签）行为完全不变。
            _inline_answer = ""
            # ★ 2026-12-12 v2.4.3 R40：题号行同行显式答案 `1．【答案】C`。
            #   背景：题答合一卷的答案区经 preprocess_single_file_solution() 后，
            #   选择题被展开为「题号 + 【答案】X」同行写法（如 PG1043 全 18 题）。
            #   旧逻辑只在**续行**（line 1231+）识别【答案】标签，题号行本身
            #   的 group(2) 仅用于 R26/R27/R28b 内联兜底提取，因此【答案】C 被
            #   直接丢弃 → 全卷 answer 为空 → make_jsonl 落占位「见解析」→
            #   G1/G1.1/G7 整卷阻断（本批五卷实测 slots=18 但 answer 全空）。
            #   判据极窄：仅题号行 group(2) **以** 显式答案标签开头。
            _m_head_ans = re.match(r"^\s*【(?:参考)?答案】\s*(.*)$", m.group(2) or "")
            if _m_head_ans:
                _hv = _m_head_ans.group(1).strip().rstrip("。．.")
                # ★ R40b：源卷排版会把下一分节标题挤在同一行（实测 PG1043#8
                #   `8．【答案】A；第二部分`，而下一行才是真答案区标题）。
                #   判据极窄：仅当尾部形如「；第N部分/第N卷」才切掉，且切后非空。
                _hv = re.split(r"[；;，,]\s*第\s*[一二三四五六七八九十\d]+\s*(?:部分|卷)\s*$",
                               _hv)[0].strip().rstrip("。．.")
                # ★ R40e：同行内已接【详解】/【解析】全文时，只取标签前的真实答案。
                #   实测 PG2098#12/#13：源卷写成
                #     `12．【答案】(1) M→P；(2)…；(3)…，方向向左；【详解】；(1) …`
                #   整个详解正文被拼进 answer（长 472~591 字），answer 与解析完全重复，
                #   学生端「答案」处会看到整段推导。
                #   判据极窄：仅当同行出现 `【详解】`/`【解析】`/`【解答】`/`【分析】`
                #   标签且标签前已有实质内容时，截断到标签之前。
                _hv = re.split(r"[；;]?\s*【(?:详解|解析|解答|分析)】",
                               _hv)[0].strip().rstrip("。．.；;，,")
                if _hv:
                    res[cur]["answer"] = _hv
                    ans_open = False
            _m_embed = re.search(
                r"[（(]\s*([A-F])\s*[）)]"
                r"(?:\s|[。．.，,；;、]|\[IMG:[^\]]+\]|<img[^>]*>)*$", s)
            if _m_embed:
                _inline_answer = _m_embed.group(1)
            # ★ 2026-12-07 R27：题号行内 <u>…</u> 填空答案（题答合一填空/解答卷）。
            #   现象：M7013 的填空题答案直接写在题号行，用 Word 下划线标记：
            #     `13.…则 m＝1/3，变形的依据是<u>等式的性质</u>2.`
            #     `18.…解为<u>110</u>.`
            #   这些行没有【答案】/答案：/答： 标签 → answer 为空 → G1/G1.1 阻断。
            #   判据三重收窄：① 仅题号行；② 行内 1~3 个 <u>…</u>（多于 3 个多为整段
            #   划重点，不作答案）；③ 内容非空、<=30 字、非纯标点/下划线。
            # ★ 2026-12-07 R28b：题号行末「纯数值」答案（极窄口径）。
            #   背景：R28① 初版宽松尾部提取会把 `<u>x＝－27</u>`、`y₁比y₂大5` 整串
            #   当答案，污染 R26/R27 的正确结果（实测）。
            #   判据（极窄，三重收窄）：
            #     ① 只有 R26（括号）/R27（<u>）都未命中时才走；
            #     ② 行末必须是「谓词 … <短数值>。」，且值部分 <=12 字；
            #     ③ 值部分只能是「数字+单位/百分号」或「字母＝数字」，禁止中文连接词、
            #        禁止 <u>/[IMG 残留。
            if not _inline_answer:
                _m_tail = re.search(
                    r"(?:则|当|得|为|时|等于)[^，,。；;：:<]{0,20}?"
                    r"((?:[A-Za-z]\s*[＝=]\s*)?[－\-]?\d+(?:\.\d+)?\s*(?:cm|m|km|kg|g|元|个|箱|袋|人|度|°|%|％)?)"
                    r"[。．.]\s*$", s)
                if _m_tail:
                    _tv = _m_tail.group(1).strip(" 　")
                    if (len(_tv) <= 12 and "<u>" not in _tv and "IMG" not in _tv
                            and not re.search(r"[比是则]|，|,", _tv)):
                        _inline_answer = _tv
            if not _inline_answer:
                _us = [u.strip() for u in re.findall(r"<u>([^<]{1,60})</u>", s)]
                _us = [u for u in _us if u and len(u) <= 30
                       and not re.fullmatch(r"[\s_＿．。，,、；;：:（）()\-—－]*", u)]
                if 1 <= len(_us) <= 3:
                    _ans_u = ("；".join("（%d）%s" % (i, t) for i, t in enumerate(_us, 1))
                              if len(_us) > 1 else _us[0])
                    _inline_answer = _ans_u
            if _inline_answer:
                res[cur]["_inline_answer"] = _inline_answer
            # 题号前缀图属于新题（题干配图），不得留在上一题解析里
            if lead_imgs:
                res[cur]["full"].extend(f"[IMG:{x}]" for x in lead_imgs)
            continue
        if cur is not None and s:
            res[cur]["full"].append(s)
            # ★ 2026-11-24 R4 修复（PEX052#26/#29、PEX083#19/#21 实证）：
            #   ① 源卷多小问答案常在「答案：」后**分多行续写**，续行会重新起小问编号
            #     （PEX052#26 续行把小问③写成 (2)），不能靠编号判断边界 → 用 ans_open
            #     状态续拼，遇【解析】/【解答】/【分析】/「解：」收口。
            #   ② 多小问实验/计算题的收尾标准答案常用「故答案为：」「答：」两种标签，
            #     旧口径只认【答案】与「答案：」，导致答案整条落空（G1「见解析」阻断
            #     或 AI 判 MISSING_ANSWER）。
            #   2026-11-16 源卷治理：答案标签兼容。
            #   ① 【答案】/【参考答案】  ② 纯文本「答案：」/「参考答案：」
            #
            # ★ 2026-12-06 v2.3.0 R6 修复（P8232#32 实证）：
            #   ① 「答：」必须带实质内容才算答案标签。源卷题干填空位常写成
            #     「答：　    　。（选填“能”或“不能”）」「答：　　　　」，旧口径
            #     ^答\s*[：:]\s*(.*)$ 命中后 group(1) 为空 → 写入「（见下方解析）」并把
            #     ans_open 置真，随后题干剩余行与真正的【答案】段被逐行拼进 answer，
            #     形成「answer 被题干残片污染」的 ANSWER_MISALIGNED。
            #   ② 续拼收口词表补上「【答案】」「【参考答案】」。旧表只有【解析】/【解答】/
            #     【分析】等，遇到「题干行 → [IMG] → 【答案】→ 【解析】」的排版，答案会在
            #     【答案】处被再拼一次，整段串行。
            _ANS_TAG_RE = (r"^【(?:参考)?答案】\s*(.*)$")
            _ANS_PLAIN_RE = (r"^(?:故)?(?:参考答案|答案)(?:为)?\s*[：:]\s*(.*)$")
            mm = (re.match(_ANS_TAG_RE, s)
                  or re.match(_ANS_PLAIN_RE, s))
            if mm is None:
                m_da = re.match(r"^答\s*[：:]\s*(.*)$", s)
                # ★ R6.1 收紧（P8232#32 实证）：只看「冒号后首个非空白字符」。
                #   · 答：　    　。（选填“能”或“不能”） → 首字是句读标点「。」
                #     → 题干填空位，不得当作答案起点；
                #   · 答：______。（P115#21）→ 首字是纯填空下划线
                #     → 同样是题干填空位，真答案在后续【答案】行；
                #   · 答：（1）中药壶在文火状态下的电流1A。 → 首字是设问编号/实义
                #     → 正常答案，必须放行（P032/P033/P042 等 188 卷体例）；
                #   · 答：（单独一行，答案在后续行）→ 首字为空
                #     → 放行，保持 P047#29 多行答案体例零变化。
                if m_da:
                    _rest = (m_da.group(1) or "").lstrip()
                    if not re.match(r"^[。．.，,；;、_＿]+", _rest):
                        mm = m_da
            if mm and not res[cur]["answer"] and not in_example:
                ans = mm.group(1).strip().rstrip("。．.")
                res[cur]["answer"] = ans if ans else "（见下方解析）"
                ans_open = bool(ans)
            # ★ 2026-12-12 v2.4.4 R41（**已回退**）：多小问答案跨【解析】续拼。
            #   实测反例：P020#29 本体已有完整的（1）~（4）答案，但本修复把
            #   紧随其后的**下一题解析正文**追加为分问答案，造成污染；
            #   P021#11 同样把第 12/13 题的分问吞成本题答案。
            #   根因：源卷答案区「本题分问行」与「其他题解析行」在行形态上
            #   完全同构（都形如 `（N） …`），仅靠行形态无法区分归属。
            #   结论：该改法无法做到零误伤，**整体回退**，仅保留 R40（题干侧截断）。
            #   遗留问题如实登记：题答合一卷多小问答案仅留存首问，待专门治理。
            elif ans_open and not in_example:
                # 续拼边界：解析/解答/分析/答案标签、独立图片行（[[IMG ...]] / [IMG:...]）、
                # 空行都不属于答案正文。2026-11-24 实测：P125#29 / P182#30 / P184#31
                # 等 29 题的答案被 ``[[IMG image94.wmf]]`` 这类图片行撑成占位符，
                # 必须挡在续拼之外（图片仍留在 full 里，不影响解析渲染）。
                # 2026-12-06 v2.3.0 R6：补「【答案】/【参考答案】」显式标签。
                # 注意：“答：”不得参与收口——它既是答案起点（答：（1）…），
                # 也是【答案】块内的续行标签（P075#21 / P081#22 实证），
                # 更是题干填空位（P8232#32）；加进收口会误截断正常答案。
                if re.match(r"^【(?:参考)?答案】", s) \
                        or re.match(r"^【(?:解析|解答|分析|点评|详解|考点|名师点睛)", s) \
                        or re.match(r"^(?:故)?(?:参考答案|答案)(?:为)?\s*[：:]", s) \
                        or re.match(r"^解\s*[：:]", s) \
                        or s.startswith("[[IMG") \
                        or re.match(r"^\[IMG:", s):
                    ans_open = False
                else:
                    res[cur]["answer"] = (res[cur]["answer"].rstrip("。．.；;，,")
                                          + "\n" + s.strip())
    # ★ 2026-12-07 v1.9.3 R35：题号行兜底答案延迟回填（权威答案优先）。
    #   只有当该槽位在整块解析结束后仍无任何答案时，才把题号行兜底值写回；
    #   显式答案标签（【答案】/【参考答案】/答案：/答：）出现时永远优先。
    for _k, _v in res.items():
        _ia = _v.pop("_inline_answer", "")
        if _ia and not _v.get("answer"):
            _v["answer"] = _ia

    # ★ 2026-12-07 R28②：解答题结论句兜底（无【答案】/答：标签，只有「解得…」）。
    #   实测 M7013#23：full = ['解：解方程…得x＝1.', …, '解得m＝－3/5.']，answer 为空。
    #   判据：本题 full 非空且 answer 仍为空；取**最后一个**「解得/所以/故/∴ … ＝」
    #   结论句的等号右侧值（<=30 字）。绝不覆盖已提取到的答案。
    for _k, _v in res.items():
        if _v.get("answer") or not _v.get("full"):
            continue
        _last = ""
        for _ln in _v["full"]:
            for _mm in re.finditer(
                    r"(?:解得|所以|故|因此|∴|可得|得到)\s*([A-Za-z])\s*[＝=]\s*([^，,。；;\n]{1,30})",
                    _ln):
                _last = f"{_mm.group(1)}＝{_mm.group(2).strip()}"
        if _last:
            _v["answer"] = _last.rstrip("。．.")

    # _seq 记录题号出现序列（不参与 JSON 序列化：以不可见键挂在 dict 上）
    _SOL_SEQ[pid] = seq
    return res


# ── R2：跨分节重复题号的精确对齐 ──────────────────────────────────────────
# 物理卷普遍存在「每个大题从 1 重新编号」的排版（P198 一卷内 5 个 Q1、
# P203 有 5 个 Q1）。旧实现 sol 用 int 作键，同号题互相覆盖 → 取到别题答案。
# 现 parse_solution 保留 (n, k) 独立槽位，并由 sol_get() 按「题号出现次序」取用。
# 安全闸：仅当解析侧题号序列与试卷侧完全一致时才启用次序对齐；否则退回旧口径
# （int 键），绝不引入新的错位风险。
_SOL_SEQ = {}
_SOL_MODE = {}


def _sol_mode(pid, paper_nums):
    """决定该卷用 seq（次序精确对齐）还是 legacy（旧 int 键）。"""
    key = (pid, tuple(paper_nums))
    if key in _SOL_MODE:
        return _SOL_MODE[key]
    seq = _SOL_SEQ.get(pid)
    mode = "seq" if (seq is not None and list(seq) == list(paper_nums)) else "legacy"
    _SOL_MODE[key] = mode
    return mode


def sol_get(sol, pid, q, default=None):
    """按题目挂载的 _solkey 取解析记录（R2 精确对齐）。

    优先用 q["_solkey"]（parse_paper 已按同一计数器分配，跨分节重号时形如 (n, k)）；
    该键在 sol 中不存在时，退回旧口径 sol.get(n)，保证历史卷零行为变化。
    """
    key = q.get("_solkey")
    if key is not None:
        rec = sol.get(key)
        if rec is not None:
            return rec
    return sol.get(q["n"], default if default is not None else {"answer": "", "full": []})

def default_mapping(pid, mapping):
    """缺题号时的知识点兜底：优先按卷标题推断章号，其次取卷内主章节，最后退回 13 章。

    2026-11-16 源卷治理：此前 make_jsonl 把缺题号一律写死 phy_2024_9a13_01a（第13章），
    于是第16/18/22章卷被贴上内能与电功率错配（PEX204「源卷16章→映射18章」实证）。
    所有候选 ID 均经 topics.exists 校验，避免 validate() 抛「未知知识点ID」。
    """
    title = str(TITLES.get(pid, "") or "")
    mt = (re.search(r"第\s*(\d{2})\s*章", title)
          or re.match(r"^\s*(\d{2})\s*[.\-—]", title)
          or re.search(r"第\s*([一二三四五六七八九十]+)\s*章", title))
    ch = None
    if mt:
        raw = mt.group(1)
        if raw.isdigit():
            ch = int(raw)
        else:
            cn = {"十三": 13, "十四": 14, "十五": 15, "十六": 16,
                  "十七": 17, "十八": 18, "十九": 19, "二十": 20,
                  "二十一": 21, "二十二": 22}
            ch = cn.get(raw)
    if ch is None:
        cnt = {}
        for v in (mapping or {}).values():
            main = v[0] if isinstance(v, (list, tuple)) else ""
            mm = re.search(r"9a(\d{2})", str(main))
            if mm:
                c = int(mm.group(1))
                cnt[c] = cnt.get(c, 0) + 1
        if cnt:
            ch = max(cnt, key=cnt.get)
    if ch:
        # 各章首节 ID 后缀不统一：13/16/17/18 是 _01a，19/22 是 _01（无字母后缀）。
        # 逐个候选校验，避免第22章卷因找不到 _01a 而退回第13章（PEX274 实证）。
        base = "phy_2024_9a%02d_" % ch
        for suf in ("01a", "01", "01b", "02a", "02"):
            code = base + suf
            if T.exists(code):
                return (code, [], 3)
    for v in (mapping or {}).values():
        main = v[0] if isinstance(v, (list, tuple)) else ""
        if main and T.exists(str(main)):
            return (str(main), [], 3)
    if hasattr(T, "default_code"):
        return (T.default_code(), [], 3)
    return ("phy_2024_9a13_01a", [], 3)

def esc(t):
    return html.escape(t)

_SIZE_CACHE = {}


def load_fig_sizes(pid):
    """读 build_sol_inline.py 产出的图片像素表 {name: [w, h]}，用于区分行内公式图 / 整图。"""
    if pid in _SIZE_CACHE:
        return _SIZE_CACHE[pid]
    p = os.path.join(PAPERS, pid, "sol_fig_sizes.json")
    d = {}
    if os.path.exists(p):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            d = {}
    _SIZE_CACHE[pid] = d
    return d


def is_inline_formula(pid, raw_name):
    """像素矮 ≤64px 且宽 ≤420px 判为行内公式图（分式/下标等），否则按整图显示。"""
    sz = load_fig_sizes(pid).get(raw_name)
    return bool(sz and sz[1] <= 64 and sz[0] <= 420)


def resolve_sol_imgs(text, pid, is_ans=False):
    """解析卷图片走 media_sol_hd/（2x 高清，gen_sol_hd.py 产出）→ media_sol/ → media/ 降级链。
    行内公式图按 2x 原始像素显示（字高 ~15px 可读，满足 G4.4 ≥16px）；整图保持原口径。"""
    if not text or "[IMG:" not in text:
        return text
    sizes = load_fig_sizes(pid)
    def _rep(m):
        raw_name = m.group(1)
        raw_name = _resolve_media(pid, raw_name, "media_sol")
        hd_p = os.path.join(PAPERS, pid, "media_sol_hd", raw_name)
        sol_p = os.path.join(PAPERS, pid, "media_sol", raw_name)
        orig_p = os.path.join(PAPERS, pid, "media", raw_name)
        if os.path.exists(hd_p):
            sub = "media_sol_hd"
        elif os.path.exists(sol_p):
            sub = "media_sol"
        elif os.path.exists(orig_p):
            sub = "media"
        else:
            sub = "media_sol"
        target_file = hd_p if os.path.exists(hd_p) else (sol_p if os.path.exists(sol_p) else (orig_p if os.path.exists(orig_p) else None))
        real_sz = None
        if target_file:
            try:
                from PIL import Image
                with Image.open(target_file) as im:
                    real_sz = (im.width, im.height)
            except Exception:
                pass

        base_name = os.path.splitext(raw_name)[0]
        sz = real_sz or (sizes.get(raw_name) or
                         sizes.get(base_name + ".png") or
                         sizes.get(base_name + ".wmf") or
                         sizes.get(base_name + ".emf"))

        # 三级分流防压碎策略（2026-11-10 物理大图压成35px小图专项治理）：
        # ① 独立大图（电路图/实验装置图/坐标图）：w>=100且h>=100，或面积>=15000 -> 强制 sol_fig 块级自适应大图
        # ② 多层分式公式算式（宽扁长条，高 60~160px，长宽比 >= 2.2）-> sol_formula 但样式放宽至 max-height:4.5em（约 72px）
        # ③ 单行公式/小符号贴片（h < 60 且 w <= 420）-> sol_formula 行内小图 max-height:2.5em（约 40px）
        if sz and ((sz[0] >= 100 and sz[1] >= 100) or (sz[0] * sz[1] >= 15000)):
            # 独立大图
            cls = "sol_fig"
            style = ("vertical-align:middle;max-height:48px;max-width:100%;" if is_ans
                     else "display:block;margin:8px auto;max-width:100%;height:auto;max-height:480px;object-fit:contain;")
        elif sz and (60 <= sz[1] <= 160 and (sz[0] / max(1, sz[1])) >= 2.0):
            # 多层分式公式算式：放宽到 4.5em（约 72px），绝不压制为 2.2em（35px）
            cls = "sol_formula"
            style = "height:auto;max-height:4.5em;vertical-align:middle;margin:0 2px;"
        elif sz and sz[0] <= 64 and sz[1] <= 64:
            # 微型单字符号（℃、Ω、单字母变量等）：保持正常字号高度，防止撑开行高
            cls = "sol_formula"
            style = "height:auto;max-height:1.25em;vertical-align:-0.15em;margin:0 1px;"
        elif sz and sz[1] < 60 and sz[0] <= 420:
            # 单行公式/小符号
            cls = "sol_formula"
            style = "height:auto;max-height:2.5em;vertical-align:middle;margin:0 2px;"
        else:
            cls = "sol_fig"
            style = ("vertical-align:middle;max-height:48px;max-width:100%;" if is_ans
                     else "display:block;margin:8px auto;max-width:100%;height:auto;max-height:480px;object-fit:contain;")
        return f'<img class="{cls}" src="{sub}/{raw_name}" alt="{raw_name}" style="{style}">'
    return re.sub(r"\[IMG:([^\]]+)\]", _rep, text)

def resolve_orig_inline_imgs(text, pid, is_option=False):
    """将物理 orig 段落里 OLE 回退生成的 [IMG:xxx] 转为内联公式/图片 HTML（带 qb-inline-formula 护栏）。
    对摄氏度、欧姆等常见微型单字符单位/符号做自适应分流，防止行高被撑开过大；
    当 is_option=True 时，仅对独立电路图/装置图等真大图打 qb-option-img，行内公式保持 qb-inline-formula。
    """
    if not text or "[IMG:" not in text:
        return text

    def _rep(m):
        raw_name = m.group(1).strip()
        res_name = _resolve_media(pid, raw_name, "media", borrow=False)
        target_p = os.path.join(PAPERS, pid, "media", res_name)
        real_sz = None
        if os.path.exists(target_p):
            try:
                from PIL import Image
                with Image.open(target_p) as im:
                    real_sz = (im.width, im.height)
            except Exception:
                pass

        # 选项真大图（电路图/坐标图/装置图）走 qb-option-img 卡片，跳过扁长单行公式条与解析/横幅图
        _is_bad_opt_img = False
        if is_option and os.path.exists(target_p):
            try:
                from strip_watermark_images import is_watermark_image, check_solution_screenshot_image
                if is_watermark_image(target_p) or check_solution_screenshot_image(target_p)[0]:
                    _is_bad_opt_img = True
            except Exception:
                pass
        is_opt_big = bool(
            is_option
            and not _is_bad_opt_img
            and real_sz
            and not (real_sz[1] <= 120 and (real_sz[0] / max(1, real_sz[1])) >= 1.8)
            and ((real_sz[0] >= 100 and real_sz[1] >= 100) or (real_sz[0] * real_sz[1] >= 15000))
        )
        if is_opt_big:
            return (f'<img src="media/{res_name}" '
                    f'class="qb-option-img" data-option-image="true" '
                    f'style="max-height:140px;object-fit:contain;" alt="选项图">')

        # ★ 2026-12-07 R23：题干/正文内嵌的「物理大图」必须走块级，绝不当公式贴片压成 2.8em。
        # ★ 2026-12-10 v2.4.1：排除扁长单行公式条（w/h >= 1.8 且 h <= 120）与同行前后带中文句子上下文的公式，
        #   防止句中公式被误打 qb-block-figure 后在入库侧剥离成 svg_diagram 导致题干断句。
        _is_pure_img_line = bool(re.fullmatch(r"(?:\s*\[IMG:[^\]]+\]\s*)+", text.strip()))
        _is_flat_formula = bool(real_sz and real_sz[1] <= 120 and (real_sz[0] / max(1, real_sz[1])) >= 1.8)
        if real_sz and real_sz[0] >= 100 and real_sz[1] >= 100 and (_is_pure_img_line or not _is_flat_formula):
            return (f'<img src="media/{res_name}" class="qb-block-figure" alt="题图" '
                    f'style="display:block;margin:8px auto;max-width:100%;height:auto;'
                    f'max-height:480px;object-fit:contain;">')

        # 微型单字符/符号贴片智能分流：
        # 若为单字微型符号 (w <= 64 且 h <= 64)：max-height 限制在 1.25em，垂直对齐 -0.15em，与文字高度自然协调
        if real_sz and real_sz[0] <= 64 and real_sz[1] <= 64:
            style = "display:inline-block;max-height:1.25em;vertical-align:-0.15em;margin:0 0.1em;width:auto;"
        elif real_sz and real_sz[1] <= 120 and (real_sz[0] / max(1, real_sz[1])) >= 1.8:
            style = "display:inline-block;max-height:2.5em;vertical-align:middle;margin:0 0.15em;width:auto;"
        else:
            style = "display:inline-block;max-height:2.8em;vertical-align:-0.2em;margin:0 0.15em;width:auto;"

        return (f'<img src="media/{res_name}" '
                f'style="{style}" '
                f'class="inline-img qb-inline-formula" alt="公式">')

    return re.sub(r"\[IMG:([^\]]+)\]", _rep, text)

def badge(code):
    name = T.name_for(code)
    color = T.color_for(code)
    return '<span class="kp" style="--c:%s"><b>%s</b>%s</span>' % (color, code, esc(name))

def answer_short(ans, sol):
    if ans and ans != "（见下方解析）":
        return ans
    # 选择题兜底：在解析里找“故选：X”
    for l in sol["full"]:
        m = re.search(r"故选[：: ]*\s*([ABCD])", l)
        if m:
            return m.group(1)
    return "见解析"

def render_table(rows):
    h = ['<table class="data"><tbody>']
    for r in rows:
        h.append("<tr>" + "".join("<td>%s</td>" % esc(c) for c in r) + "</tr>")
    h.append("</tbody></table>")
    return "".join(h)

def apply_img_fix(pid, sections):
    fix = IMG_FIX.get(pid, {})
    qmap = {q["n"]: q for sec in sections for q in sec["qs"]}
    # 移动
    for img, target in fix.get("move", {}).items():
        for q in qmap.values():
            if img in q["imgs"]:
                q["imgs"].remove(img)
                tq = qmap.get(target)
                if tq is not None and img not in tq["imgs"]:
                    tq["imgs"].insert(0, img)
    # 剔除（广告/二维码/页眉）
    for n, imgs in fix.get("drop", {}).items():
        q = qmap.get(n)
        if q is not None:
            q["imgs"] = [x for x in q["imgs"] if x not in imgs]

    # ★ 自动修复浮动图锚点上漂（如 P033#Q32：图片锚在 Q31 选项之后、Q32 题号之前，导致 Q31 多图而 Q32 丢图）
    all_qs = [q for sec in sections for q in sec["qs"]]
    for idx in range(1, len(all_qs)):
        q_prev, q_curr = all_qs[idx - 1], all_qs[idx]
        if (not q_curr["imgs"] and "<img" not in q_curr["stem"]
                and re.search(r"如图|图甲|图乙|下图", q_curr["stem"])
                and len(q_prev["imgs"]) >= 2):
            moved_img = q_prev["imgs"].pop()
            q_curr["imgs"].append(moved_img)

def apply_stem_fix(pid, sections):
    sfix = STEM_FIX.get(pid, {})
    ofix = OPT_OVERRIDE.get(pid, {})
    qmap = {q["n"]: q for sec in sections for q in sec["qs"]}
    for n, rule in sfix.items():
        q = qmap.get(n)
        if q is not None:
            if "stem" in rule:
                q["stem"] = rule["stem"]
            if "opts" in rule:
                q["opts"] = rule["opts"]
            if "drop_body_contains" in rule:
                for kw in rule["drop_body_contains"]:
                    q["body"] = [b for b in q["body"] if kw not in b]
            # 2026-11-14：源卷把与题干无关的公式图/残留图挂在题目上，需精确摘除
            if "drop_img" in rule:
                _drop = set(rule["drop_img"])
                q["imgs"] = [im for im in q["imgs"] if im not in _drop]
            if "replace" in rule:
                for old_s, new_s in rule["replace"]:
                    q["stem"] = q["stem"].replace(old_s, new_s)
                    q["body"] = [b.replace(old_s, new_s) for b in q["body"]]
                q["body"] = [b for b in q["body"] if b.strip()]
    for n, opt_tuples in ofix.items():
        q = qmap.get(n)
        if q is not None:
            q["opts"] = [tex for tex, _ in opt_tuples]
            drop_imgs = {img for _, img in opt_tuples}
            q["imgs"] = [im for im in q["imgs"] if im not in drop_imgs]

def borrow_missing_fig_from_sol(pid, sections, sol):
    """★ 异常处理节点：当原卷漏掉题图（如 P049#Q3 / P051#Q9 题干含'如图'却无图），
    而教师解析卷开头重印题干时保留了该题原图（位于选项与【解析】之前），自动从 media_sol 借回并落盘至 media/。
    """
    import shutil
    for sec in sections:
        for q in sec["qs"]:
            if q["imgs"] or "<img" in q["stem"]:
                continue
            if not re.search(r"如图|下图|示意图|电路图", q["stem"]):
                continue
            n = q["n"]
            s_full = sol.get(n, {}).get("full", [])
            for line in s_full[:3]:
                if line.startswith("【") or re.match(r"^[ABCD]\s*[．.]", line):
                    break
                m_img = re.search(r"\[IMG:([^\]]+)\]", line)
                if m_img:
                    img_fn = _resolve_media(pid, m_img.group(1), "media_sol")
                    src_p = os.path.join(PAPERS, pid, "media_sol", img_fn)
                    if os.path.exists(src_p):
                        dst_fn = f"sol_q{n}_{img_fn}"
                        dst_p = os.path.join(PAPERS, pid, "media", dst_fn)
                        os.makedirs(os.path.dirname(dst_p), exist_ok=True)
                        if not os.path.exists(dst_p):
                            shutil.copy2(src_p, dst_p)
                        q["imgs"].append(dst_fn)
                        break

def render(pid):
    sections = parse_paper(pid)
    apply_img_fix(pid, sections)
    apply_stem_fix(pid, sections)
    sections = drop_questions(pid, sections)
    sol = parse_solution(pid)
    borrow_missing_fig_from_sol(pid, sections, sol)
    mapping = META.get(pid) or {}
    default_map = default_mapping(pid, mapping)
    blocks = []
    n_total = 0
    for sec in sections:
        blocks.append('<h2 class="sec">%s</h2>' % esc(sec["title"]))
        for q in sec["qs"]:
            n = q["n"]
            n_total += 1
            # 2026-11-16：META 缺题号不再整卷 KeyError 崩溃（PEX049 缺 Q20、
            # PEX056 缺 Q18/19/21、PEX057 缺 Q17 实证），按卷章节兜底。
            if n in mapping:
                main_t, rel_t, diff = mapping[n]
            elif hasattr(T, "match_topic") and (os.environ.get("QB_GRADE") or "九年级") != "九年级":
                main_t, rel_t, diff = (T.match_topic(q.get("stem", "") + " " + " ".join(q.get("opts", []))), [], 3)
            else:
                main_t, rel_t, diff = default_map
            s = sol_get(sol, pid, q)
            ans = clean_answer_text(ANS_OVERRIDE.get(pid, {}).get(n) or answer_short(s["answer"], s), q_num=n)
            imgs_html = "".join(
                '<figure><img src="media/%s" alt="%s"><figcaption>图（%s）</figcaption></figure>'
                % (esc(i), esc(i), esc(i)) for i in q["imgs"])
            opts_html = ""
            if q["opts"]:
                opt_items = []
                for o in q["opts"]:
                    o_disp = resolve_orig_inline_imgs(esc(o), pid, is_option=True) if "[IMG:" in o else (o if "<img" in o else esc(o))
                    opt_items.append('<div class="opt">%s</div>' % o_disp)
                opts_html = '<div class="opts">' + "".join(opt_items) + "</div>"
            body_html = "".join(
                '<p class="body">%s</p>' % (resolve_orig_inline_imgs(mark_blanks_html_esc(b), pid) if "[IMG:" in b else mark_blanks_html_esc(b))
                for b in q["body"] if b.strip())
            tables_html = "".join(render_table(t) for t in q["tables"])
            kp_html = '<div class="kps">' + badge(main_t) + "".join(badge(c) for c in rel_t) + "</div>"
            sol_items = []
            for x in s["full"]:
                if re.match(r"^\s*(?:第\s*\d+\s*题)?图\s*[0-9甲乙丙丁①②③④-]+\s*$", x):
                    continue
                if "[IMG:" in x:
                    if re.fullmatch(r"^\s*\[IMG:[^\]]+\]\s*$", x):
                        rendered = resolve_sol_imgs(x, pid)
                        if 'class="sol_formula"' in rendered:
                            sol_items.append(f'<div class="formula_row">{rendered}</div>')
                        else:
                            sol_items.append(f'<figure>{rendered}</figure>')
                    else:
                        sol_items.append(f'<p>{resolve_sol_imgs(esc(x), pid)}</p>')
                else:
                    sol_items.append(f'<p>{esc(x)}</p>')
            sol_html = '<div class="soldetail">' + "".join(sol_items) + "</div>"
            ans_str = resolve_sol_imgs(esc(ans), pid, is_ans=True) if "[IMG:" in str(ans) else esc(ans)
            block = f'''
<div class="qcard" id="q{n}">
  <div class="qhead">
    <span class="qnum">{n}</span>
    <span class="diff d{diff}">{DIFF_LABEL[diff]}</span>
    <a class="toplink" href="#top">顶部</a>
  </div>
  <div class="qstem">{resolve_orig_inline_imgs(mark_blanks_html_esc(q["stem"]), pid) if "[IMG:" in q["stem"] else mark_blanks_html_esc(q["stem"])}</div>
  {imgs_html}
  {opts_html}
  {body_html}
  {tables_html}
  {kp_html}
  <div class="ansrow"><span class="anslabel">答案</span><span class="ansval">{ans_str}</span></div>
  <details class="sol"><summary>查看解析</summary>{sol_html}</details>
</div>'''
            blocks.append(block)

    # 动态聚合本卷覆盖的所有原子考点
    used_kps = []
    for n in sorted(mapping.keys()):
        main_t, rel_t, _ = mapping.get(n, default_map)
        for c in [main_t] + rel_t:
            if c not in used_kps:
                used_kps.append(c)
    if not used_kps:                      # META 为空卷（PEX274 实证）也纳入兜底章节
        used_kps = [default_map[0]] + list(default_map[1])
    head_meta = "".join(badge(c) for c in used_kps)
    chaps = sorted({int(re.search(r'9a(\d{2})', c).group(1)) for c in used_kps if re.search(r'9a(\d{2})', c)})
    # 2026-11-16：META 为空 / 知识点不含 9aNN 时，chaps[0] 会 IndexError 整卷淘汰。
    if len(chaps) > 1:
        chap_str = f"第{chaps[0]}~{chaps[-1]}章"
    elif chaps:
        chap_str = f"第{chaps[0]}章"
    else:
        chap_str = "（章节映射待复核）"

    css = BLANK_CSS + """
:root{--ink:#1f2937;--mut:#6b7280;--line:#e5e7eb;--bg:#f8fafc;--card:#fff}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
 color:var(--ink);background:var(--bg);line-height:1.7}
.wrap{max-width:920px;margin:0 auto;padding:28px 20px 80px}
header.pg{background:linear-gradient(135deg,#1d4ed8,#0891b2);color:#fff;border-radius:16px;
 padding:26px 28px;box-shadow:0 8px 24px rgba(29,78,216,.18)}
header.pg h1{margin:0 0 6px;font-size:22px}
header.pg .meta{font-size:13px;opacity:.92}
.legend{margin:18px 0 6px;background:var(--card);border:1px solid var(--line);border-radius:12px;
 padding:14px 16px}
.legend .lt{font-size:12px;color:var(--mut);margin-bottom:8px}
h2.sec{margin:34px 0 14px;padding:8px 14px;background:#eef2ff;border-left:4px solid #4f46e5;
 border-radius:6px;font-size:17px}
.qcard{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;
 margin:14px 0;box-shadow:0 1px 3px rgba(0,0,0,.04)}
.qhead{display:flex;align-items:center;gap:10px;margin-bottom:8px}
.qnum{display:inline-flex;width:30px;height:30px;align-items:center;justify-content:center;
 background:#1d4ed8;color:#fff;border-radius:50%;font-weight:700;font-size:15px}
.diff{font-size:12px;padding:2px 9px;border-radius:999px;border:1px solid currentColor}
.d1{color:#15803d}.d2{color:#0284c7}.d3{color:#a16207}.d4{color:#c2410c}.d5{color:#b91c1c}
.toplink{margin-left:auto;font-size:12px;color:var(--mut);text-decoration:none}
.qstem{font-weight:600;margin:2px 0 10px}
figure{margin:12px 0;text-align:center}
figure img{max-width:100%;border:1px solid var(--line);border-radius:8px;background:#fff}
figure figcaption{font-size:12px;color:var(--mut);margin-top:6px}
.formula_row{margin:6px 0 6px 12px;display:flex;align-items:center}
.formula_row img, img.sol_formula{border:none!important;border-radius:0!important;background:transparent!important;box-shadow:none!important}
.opts{display:grid;grid-template-columns:1fr 1fr;gap:6px 18px;margin:8px 0}
.opt{padding:6px 10px;border-radius:8px;background:#f9fafb}
@media(max-width:640px){.opts{grid-template-columns:1fr}}
p.body{margin:6px 0}
table.data{border-collapse:collapse;margin:10px 0;font-size:14px;width:100%}
table.data td{border:1px solid var(--line);padding:6px 10px;text-align:center}
.kps{margin:12px 0 4px;display:flex;flex-wrap:wrap;gap:6px}
.kp{font-size:12px;border:1px solid var(--c);color:var(--c);border-radius:999px;padding:2px 10px;
 background:#fff;text-decoration:none}
.kp b{font-weight:700;margin-right:5px}
.ansrow{display:flex;align-items:center;gap:10px;margin:14px 0 6px;padding:10px 12px;
 background:#ecfdf5;border:1px solid #a7f3d0;border-radius:8px}
.anslabel{font-size:12px;background:#059669;color:#fff;border-radius:6px;padding:1px 8px}
.ansval{font-weight:700;color:#065f46}
details.sol{margin-top:8px;border-top:1px dashed var(--line);padding-top:8px}
details.sol summary{cursor:pointer;font-size:13px;color:#1d4ed8}
.soldetail{font-size:14px;margin-top:8px;color:#374151}
.soldetail p{margin:5px 0}
"""
    nav = "".join(
        f'<a class="navbtn" href="#q{q["n"]}">{q["n"]}</a>'
        for sec in sections for q in sec["qs"])
    nav_css = (".qnav{display:flex;flex-wrap:wrap;gap:6px}"
               ".navbtn{min-width:30px;text-align:center;font-size:12px;padding:2px 6px;"
               "border:1px solid var(--line);border-radius:6px;text-decoration:none;"
               "color:#374151;background:#f9fafb}")
    out = f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(TITLES.get(pid, pid))} · 题库映射</title><style>{css}</style></head>
<body id="top"><div class="wrap">
<header class="pg">
  <h1>{esc(TITLES.get(pid, pid))}</h1>
  <div class="meta">{esc(os.environ.get("QB_META_DESC") or "月考 · 考试时间90分钟 · 满分100分 · 知识点对接：人教版物理九年级全一册（2025秋新版）")} · 共 {n_total} 题{chap_str}</div>
</header>
<div class="legend">
  <div class="lt">本卷覆盖知识点（题号徽标颜色与各题一致）：</div>
  <div class="kps">{head_meta}</div>
</div>
<nav class="legend"><div class="lt">题号速跳：</div><div class="qnav">{nav}</div></nav>
{''.join(blocks)}
</div>
<style>{nav_css}</style>
</body></html>'''
    fp = os.path.join(PAPERS, pid, pid + ".html")
    open(fp, "w", encoding="utf-8").write(out)
    return fp, n_total

def validate():
    bad = []
    for pid, mp in META.items():
        for n, (main_t, rel_t, diff) in mp.items():
            for code in [main_t] + rel_t:
                if not T.exists(code):
                    bad.append((pid, n, code))
    if bad:
        raise SystemExit("未知知识点ID: " + "; ".join("%s Q%d %s" % b for b in bad))

if __name__ == "__main__":
    import sys
    validate()
    target_pids = sys.argv[1:] if len(sys.argv) > 1 else list(META.keys())
    for pid in target_pids:
        fp, n = render(pid)
        print(pid, "questions=", n, "->", fp)
