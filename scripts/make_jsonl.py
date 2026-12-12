# -*- coding: utf-8 -*-
"""把 P123/P124 已校验的 60 题落成本地题库 JSONL（字段对齐 Turso questions 表）。
本阶段为本地文件：图片用相对 media 路径原位占位，后期上 R2 再替换 URL。

2026-12-06 v1.9.0（R6 复合题小问选项池误升单选，批次 20261206 实证）：
  现象：P8273#37 实为实验复合题（题干含（1）①②③④⑤、（2）、（3）共 8 空），
        却被升为 single_choice，answer 仅抽到孤立字母 B，其余 7 空答案全部丢失。
  根因：两处「选项齐备即判选择题」的硬门槛都只数选项个数，不看选项是否整题共用：
        qtype_of() 里 `len(opts) >= 4 -> single_choice`；
        主循环里 `len(opts) == 4 and curr_qtype in (计算/简答/填空/实验) -> single_choice`。
        A~D 实际只是第（1）①小问的选项池。
  修法（只加一道否决条件，不删任何既有升级路径）：
        新增 is_composite_with_subopts(q)，三条基于题面事实的判据任一成立即视为复合题：
          C1 题干含 >= 3 个小问序号（(1)(2)(3) 或 ①②③）且选项数 <= 4；
          C2 题干填空槽（>= 2 个全角/半角空格）>= 4 处且选项数 <= 4；
          C3 选项自身带小问前缀（如「（1）①A.」）。
        两处升级门槛各加 `and not is_composite_with_subopts(q)`。
        复合题的题型回落由原有降级链（EXP_RE/BLANK_RE/DRAW_RE）接管，答案为多小问路径。
  影响面：只对「多小问 + 选项 <= 4」的复合题生效；真正的四选一单选题
        题干不含多小问标记，判据不成立，行为不变（已用实卷回归验证）。

2026-12-06 v1.9.1（迁出扫描工作区，纳入版本控制）：
  现象：本文件是全物理学段共用的唯一解析器，却长住在 `work_phys9_scan/`；
        该目录被 `.gitignore` 的 `work_*_scan/` 整体忽略，生产代码无法审计。
  修法：文件迁至 `scripts/make_jsonl.py`（已 git 跟踪），并解除两处位置耦合：
    A. 文件头 `_ROOT_DIR`/`_CUR_WORK`：旧口径用「自身目录」推工作区，只有
       脚本恰好住在工作区时才对；现改为按自身位置推算项目根，
       工作区严格由 QB_WORK_DIR 指定，无该变量时保持旧行为。
    B. `main()` 末尾的 `sync_todo`：它是「学段级」模块（各学段自带、位于工作区），
       旧代码把 `__file__` 目录放进 sys.path[0]，迁到 scripts/ 后会找不到；
       现改为优先用 `_CUR_WORK`。
  加载链：`core/ws_proxy.py` v1.2.0 对 make_html/make_jsonl 优先加载
        `<root>/scripts/`，文件不存在才回退旧的 `work_*_scan` 布局。
  影响面：零行为变化。物理9段 333 卷 + 物理8段 16 卷全量 parse_solution
        answer/full 逐槽位差异均为 0；ws_proxy 代理链路实跑通过。

2026-12-07 v1.9.2（R34 学科名强制归一化为标准基础学科）：
  现象：R30 将 QB_SUBJECT 直接作为学段键透传（如「数学7」「数学8」），
        导致数学7/8生成记录的 subject 字段写入「数学7」「数学8」并污染 Turso。
  修法：引入 core.subject_norm.canonical_subject / CANONICAL_SUBJECTS，
        强约束 _QB_SUBJECT 永远归一化为标准基础学科名（如「数学」），
        非标准学科名直接报错阻断，彻底杜绝学段后缀流入 JSONL 与 qc_gate。

2026-12-10 v1.9.3（按 `_QB_SUBJECT` 区分短/空解析兜底模板，消除非物理学科「物理规律」错词）：
  现象：数学7/8（M8167#14/#15、M8172#14/#15、M7066#13/#14/#15/#18）等无解析/短解析题生成了「根据题意与物理规律分析推导」。
  根因：第 767、769 行兜底字符串硬编码「物理规律」，未依据 `_QB_SUBJECT` 适配学科。
  修法：按 `_QB_SUBJECT` 选择学科短语（物理→「物理规律」、数学→「数学知识」、其余→「相关学科知识」）。
  影响面：物理段零变化；非物理段仅修复兜底解析错词，不改题号、题干、选项与标准答案。

2026-12-12 v1.9.4（R42 根治「双项选择题」整节误判单选 + 多选答案字母串被截断）：
  现象：批次 20261212 物理高一 PG1043#9 源卷答案区为 `9．【答案】A， C`（多选），
        入库后 q_type=single_choice、answer='A'，而解析末尾写明「故选AC」——
        答案与解析直接矛盾（AI 质检会判 ANSWER_VS_EXPL，学生端少选）。
  根因（两处叠加）：
    ① SECT2TYPE 无「双项选择」条目，而「选择」是「双项选择题」的子串 →
       整节按 single_choice 落库（本次同时补「双项选择」「不定项选择」两条）。
    ② answer_of() 首分支 `all(c in "ABCDEF " for c in a)` 不容全角逗号/顶格空格，
       `A， C` 不被当合法答案串 → 落入后续正则，只捕获单字母 A。
  修法（零阈值放宽，仅新增多选归一路径）：
    ① SECT2TYPE 补「双项选择」「不定项选择」→ multiple_choice；
    ② answer_of() 新增前置归一：先把答案剥成纯字母，归一后为 2~4 个**互不相同**
       字母时原样返回（`A， C` → `A C`）。
  影响面：单字母答案、非字母答案、含重复字母异常串、长文本答案路径全部不变；
        仅使「源卷本身给出了多选字母集合」的题不再被截成单选。
"""
import os, re, json, hashlib, sys
__version__ = "1.9.4"  # ★ 2026-12-12 v1.9.4：SECT2TYPE 补双项/不定项选择 + 多选字母串不被截成单选
#   本文件已迁到 scripts/ 下共用，工作区必须由 QB_WORK_DIR 显式指定。
_SELF_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT_DIR = (os.path.dirname(_SELF_DIR) if os.path.basename(_SELF_DIR).lower() == "scripts"
             else os.path.dirname(_SELF_DIR))
_CUR_WORK = os.environ.get("QB_WORK_DIR") or _SELF_DIR
for _p in (_CUR_WORK, _ROOT_DIR, os.path.join(_ROOT_DIR, "core"), os.path.join(_ROOT_DIR, "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import make_html as m
from mapping import META, ANS_OVERRIDE, DIFF_LABEL
# 2026-11-08 全链路审计：物理此前没有落库闸门（数学/化学早已接入），
# 导致 PEX 系列切题后直接归集入库。此处与另两科对齐，接入同一份 qc_gate。
import qc_gate
import qc_override as _qc
from core.topic_dual_mapper import TopicDualMapper
from core.score_cleaner import strip_score_annotations, clean_answer_text, clean_stem
# 2026-11-18：填空位画线共享层（与化学段对齐）。物理此前未接入，
# 导致全卷填空处保留全角空格、前端渲染成空白（PEX054 19 题实证）。
from core.blank_render import mark_blanks
# ★ 2026-12-07 R30：学科名改为环境变量注入（默认仍为「物理」，物理各段零回归）。
#   背景：本文件被数学/物理/化学各学段经 core/ws_proxy.py 复用，旧实现把
#   「物理」写死，数学8/7 段因此把数学题映射到物理知识点树（G3.3 27 项实证：
#   数学卷出现「机械运动」「功和机械能」「质量与密度」）。
# R30d：`_QB_DOMAIN` = 学科名（知识点树用），`_QB_SUBJECT` = 学段键（JSONL/G10 用）。
from core.subject_norm import CANONICAL_SUBJECTS, canonical_subject
# ★ 2026-12-07 R34：QB_SUBJECT 一律强制归一化为标准基础学科名（默认「物理」）。
_RAW_QB_SUBJECT = os.environ.get("QB_SUBJECT") or "物理"
_QB_SUBJECT = canonical_subject(_RAW_QB_SUBJECT)
if _QB_SUBJECT not in CANONICAL_SUBJECTS:
    raise ValueError(f"非法 QB_SUBJECT={_RAW_QB_SUBJECT!r}（归一化={_QB_SUBJECT!r}），必须是 {CANONICAL_SUBJECTS}")
_QB_DOMAIN = _QB_SUBJECT
DUAL_MAPPER = TopicDualMapper(_QB_DOMAIN)

_QB_GRADE = os.environ.get("QB_GRADE") or "九年级"
_QB_OUT_PREFIX = os.environ.get("QB_OUT_PREFIX") or "物理9年级"
_QB_QID_PREFIX = os.environ.get("QB_QID_PREFIX") or "Q_PHY9_"

# 本批新增 10 套（P150 P152 P153 P154 P156 P162 P166 P167 P169 P170）的映射合并
try:
    from meta_new import META_NEW, ANS_OVERRIDE_NEW
    META.update(META_NEW); ANS_OVERRIDE.update(ANS_OVERRIDE_NEW)
except ImportError:
    pass

PAPERS = m.PAPERS

SECT2TYPE = {"单项选择": "single_choice", "双项选择": "multiple_choice", "多项选择": "multiple_choice",
             "不定项选择": "multiple_choice",
             "选择": "single_choice", "单选": "single_choice", "多选": "multiple_choice",
             "填空": "fill_blank", "实验": "experiment_essay", "探究": "experiment_essay", "计算": "calculation", "应用": "calculation",
             "解答": "short_answer", "简答": "short_answer",
             "作图": "short_answer", "综合": "short_answer", "能力": "short_answer"}

# P123 Q13：4 张选项分式图 -> 还原为选项 LaTeX；image7 为题干能流图（保留）
# (图, 字母, LaTeX)
Q13_FRACTIONS = {
    "P123": {
        13: [
            ("image8.png",  "A", r"$\dfrac{E_1}{E}\times 100\%$"),
            ("image9.png",  "B", r"$\dfrac{E_2}{E}\times 100\%$"),
            ("image10.png", "C", r"$\dfrac{E_3+E_4}{E}\times 100\%$"),
            ("image11.png", "D", r"$\dfrac{E_1+E_2}{E}\times 100\%$"),
        ],
    },
}

# 原卷填空位用全角空格 U+3000 占位（常后跟若干半角空格），不能只匹配连续 U+3000
BLANK_RE = re.compile(r"_{2,}|＿{2,}|　")
DRAW_RE = re.compile(r"作图|画出|连线|根据图.*连接|标出")
EXP_RE = re.compile(r"探究")

# 专项卷里「多小问共用选项池」的题（如 P023 Q37 第(1)问才用 A/B/C/D），
# 题型由题面事实决定，不能因为恰好凑够 4 个选项就判成单选。
QTYPE_OVERRIDE = {
    # 2026-11-15 批次：PEX043 Q47 为「测量小灯泡电功率」实验探究题（含作图+6小问），
    # 自动推断因含「不能完成的是」误判为四选一，答案被串成长文本触发 G7；
    # PEX045 Q20/Q40 为四选一，但源卷 B/C 两项挤在同一行致解析出 3 项 → 误判填空（G1 报「答案退化为单字母」）。
    "PEX043": {47: "experiment_essay"},
    "PEX045": {20: "single_choice", 40: "single_choice"},
    # 2026-11-13 批次：PEX031 Q31 原卷选项挤行致解析成填空，实为四选一；PEX033 Q37 多小问综合题
    "PEX031": {31: "single_choice"},
    "PEX033": {37: "short_answer"},
    "P023": {37: "experiment_essay"},
    # P025 为考点分节专项卷，标题无题型关键词。Q20/Q21 为纯计算大题（题面含“选填”小问但主体是求解），
    # Q26 为伏安法测电阻 + 特殊法测电阻实验题（题面无「探究」二字，自动推断会误落 fill_blank）。
    "P025": {20: "calculation", 21: "calculation", 26: "experiment_essay",
             # 四节标题含「计算」→ 全节被判 calculation，但 Q16/Q17 实为四选一、Q18/Q19 实为填空
             16: "single_choice", 17: "single_choice", 18: "fill_blank", 19: "fill_blank",
             # 八节标题含「综合」→ 全节被判 short_answer，但 Q36~Q39 实为四选一、Q40 实为填空
             36: "single_choice", 37: "single_choice", 38: "single_choice",
             39: "single_choice", 40: "fill_blank"},
    # P027（第十三章 内能 B卷专项）：五节标题含「综合」→ Q22~Q25 被判 short_answer、
    # 七节标题含「计算」→ Q30~Q33 被判 calculation，但 Q22~Q25/Q30~Q32 实为四选一、
    # Q33 为带空位的填空题（无选项）。Q38 题面自带「（多选）」由规则自动判 multiple_choice。
    "P027": {22: "single_choice", 23: "single_choice", 24: "single_choice", 25: "single_choice",
             30: "single_choice", 31: "single_choice", 32: "single_choice", 33: "fill_blank"},
    # P033（第十八章 电功率 B卷专项，55 题）：三/五节标题含「计算」→ 整节被判 calculation，
    # 但 Q10/Q11/Q22~Q25 题面已解析出 4 个选项，实为四选一；
    # Q47 是「多小问共用选项池」的实验题（第(2)问与第(5)问各有 A/B/C），不能按选项数判单选。
    # P035（第十六章 B卷专项）：三节标题含「计算」-> Q12~Q15 实为四选一。
    # P034 Q27：选项已由 OPT_OVERRIDE 置空，实为实验探究题。
    "P033": {10: "single_choice", 11: "single_choice",
             22: "single_choice", 23: "single_choice", 24: "single_choice", 25: "single_choice",
             47: "experiment_essay"},
    "P035": {12: "single_choice", 13: "single_choice", 14: "single_choice", 15: "single_choice"},
    "P034": {27: "experiment_essay"},
    # P040（第十三章 内能 提分卷）/ P041（第十三章 内能 选拔卷）：
    # Q26 / Q27 位于「三、实验探究题」节，题面解析出 8 个 A/B/C/D 标签 ——
    # 实为两组选项分属不同小问（第(3)问「存在错误的是」一组、第(5)问「沸腾情况」一组），
    # 按P023 Q37 / P033 Q47 的既有惯例判 experiment_essay，不能按选项数 >= 4 判单选。
    "P040": {26: "experiment_essay"},
    "P041": {27: "experiment_essay"},
    # P037（第十四章 内能的利用 B卷专项，34 题）：考点分节，三、六节标题含「计算」
    # （「三、热值及其计算」「六、热效率的计算」）→ 整节被判 calculation，
    # 但 Q12/Q13/Q14 题面已解析出 4 个选项，实为四选一。
    "P037": {12: "single_choice", 13: "single_choice", 14: "single_choice"},
    # P089（第十七章 欧姆定律 真题精选）：分节「七、计算题」中 Q16/Q17/Q18 实为双选多选题（选项=4，答案=BD/BD/AC）
    "P089": {16: "multiple_choice", 17: "multiple_choice", 18: "multiple_choice"},
    # P090（第十三章 内能 真题精选）：Q13 实验大题含多小问选项池；分节「四、综合题」中 Q16 实为多选题（选项=4，答案=AD）
    "P090": {13: "experiment_essay", 16: "multiple_choice"},
    # P093（第十八章 电功率 真题精选）：分节「六、计算题」中 Q17 实为双选多选题（选项=4，答案=BD）
    "P093": {17: "multiple_choice"},
    # P095（第十四章 内能的利用 真题精选）：分节「六、计算题」中 Q16 实为双选多选题（选项=4，答案=AC）
    "P095": {16: "multiple_choice"},
    # P151（期中试卷）：Q6/Q7 题干注明「6、7小题为多选」（答案=ACD/AC），显式覆盖为 multiple_choice；
    # Q13~Q17 为计算大题，分节标题为「三、（解答题，共22分）」，显式覆盖为 calculation
    "P151": {6: "multiple_choice", 7: "multiple_choice", 13: "calculation", 14: "calculation", 15: "calculation", 16: "calculation", 17: "calculation"},
    # P201（第十四章 能量的转化和守恒）：Q3 为多选题（答案=ABD），显式覆盖为 multiple_choice
    "P201": {3: "multiple_choice"},
}

EXPL_OVERRIDE = {
    # 2026-11-13：PEX033 Q37 源解析「位置2不切割」与结论「2、3、4 发光」自相矛盾（漏字，应为位置1），
    # 依图乙重写：磁感线由左N极指向右S极，位置1处ab水平运动与磁感线平行不切割，2/3/4 均切割。
    "PEX033": {
        37: "【解析】（1）图甲装置中没有电源，是闭合电路的一部分导体在磁场中做切割磁感线运动而产生感应电流，属于电磁感应现象；（2）手摇发电机工作时消耗机械能、得到电能，把机械能转化为电能；（3）由图乙可知，磁感线由左侧N极指向右侧S极（水平方向）；位置1处导线ab沿水平方向运动，运动方向与磁感线方向平行，没有切割磁感线，不产生感应电流，灯泡不能发光；位置2、3、4处导线ab的运动方向均与磁感线方向不平行，切割磁感线，产生感应电流，灯泡发光。",
    },
    # 2026-11-13：PEX031 Q15 的 A 项已由 OPT_OVERRIDE 改为「属于可再生能源」，
    # 原解析「A、石油燃料属于一次能源」无法直接反驳新表述，同步改写 A 的驳斥。
    "PEX031": {
        15: (
            "【解析】A．石油燃料取自石油，石油属于不可再生能源，故“石油燃料属于可再生能源”错误；\n"
            "B．石油燃料随石油开采而逐渐减少、短期内无法再生，属于不可再生能源，故B正确；\n"
            "C．石油燃料燃烧时将化学能转化为内能（并进一步转化为机械能），不是直接转化为机械能，故C错误；\n"
            "D．由于存在散热、摩擦等能量损失，汽车发动机不能把石油燃料的化学能全部转化为汽车动能，故D错误。\n"
            "故选：B。"
        ),
    },
    "PEX167": {
        25: "【解析】(1)图甲中，电压表应该并联在灯泡的两端，小灯泡额定电压为2.5V，电压表应选0~3V量程并联在灯泡两端；\n(2)滑动变阻器接左下接线柱，闭合开关前滑片在阻值最大处即最右端，闭合开关后应逐渐向左移动；设计表格需包含实验次数、电压/V、电流/A、电功率/W和灯泡亮度；\n(3)由图像乙知，当额定电压U=2.5V时电流I=0.3A，额定功率P=UI=2.5V×0.3A=0.75W；当灯泡电压最小U_L=0.5V时电流最小I_min=0.1A，此时滑动变阻器两端电压U_滑=3V-0.5V=2.5V，滑动变阻器阻值R_滑=2.5V/0.1A=25Ω，故选规格为25Ω 0.5A的变阻器，选C；\n(4)灯丝的电阻随温度的升高而增大，所以通过小灯泡的电流与其两端电压不成正比；\n(5)①闭合开关S和S₁，断开开关S₂，定值电阻R₀与滑动变阻器串联，调节滑片使电流表示数为U₀/R₀，此时灯泡两端电压等于额定电压U₀，小灯泡正常发光；②保持滑片位置不变，闭合开关S和S₂，断开S₁，此时电流表测干路总电流I，流过灯泡的额定电流I_额=I - U₀/R₀，小灯泡额定功率P_额=U₀(I - U₀/R₀)。"
    },
    "PEX168": {
        11: "【解析】A．由铭牌可知甲乙额定电压相同，甲的额定功率小于乙，由R=U²/P可知甲的电阻大于乙的电阻，故A错误；\nB．两电热杯正常工作时，甲额定功率小于乙，由W=Pt可知相同时间内乙消耗的电能较多，故B错误；\nC．若将乙接在电压为110V的电路中，由P=U²/R可知电压变为原来的一半，实际功率变为额定功率的四分之一，即100W，故C正确；\nD．两电热杯串联在电路中，电流相等，甲的电阻大于乙的电阻，由W=I²Rt可知相同时间内甲消耗电能较多，故D错误。故选C。",
        16: "【解析】当闭合S₀，单刀双掷开关S拨下端时，小灯泡L与滑动变阻器R₁串联，灯泡正常发光，此时灯泡两端电压为5V；当S拨上端时，R₀与R₂串联，电流表示数为0.5A，上下两电路总电阻相同。\n再闭合S₁测R₀电压U₁，断开S₁闭合S₂测电源电压U₂，已知U₁∶(U₂-U₁)=9∶2，由分压原理可解得电源电压U=18V，小灯泡额定电流I_额=0.48A，额定功率P_额=U_额I_额=2.4W，故B正确；电源电压非9V，A错误；经极值分析计算可知电路总功率最大约为12.22W，故C正确。"
    },
    "PEX170": {
        34: "【解析】(1)由图乙知，当气体中的酒精浓度为0时，气敏电阻R₁=60Ω，此时电压表示数U₂=3V，则R₁两端的电压U₁=U-U₂=12V-3V=9V，电路中的电流I=U₁/R₁=9V/60Ω=0.15A，由欧姆定律可得调零后滑动变阻器R₂接入电路的阻值R₂=U₂/I=3V/0.15A=20Ω；\n(2)当电压表示数U₁=8V时，滑动变阻器R₂两端的电压U₂'=U-U₁=12V-8V=4V，电路中的电流I'=U₂'/R₂=4V/20Ω=0.2A，此时R₁消耗的电功率P₁=U₁I'=8V×0.2A=1.6W；\n(3)当电流表示数为0.2A时，电路总电阻R_总=U/I''=12V/0.2A=60Ω，此时气敏电阻的阻值R₁'=R_总-R₂=60Ω-20Ω=40Ω，由图乙可知此时气体中的酒精浓度为30mg/100mL，大于酒驾标准20mg/100mL，因此该司机属于酒驾。",
        35: "【解析】(1)分析电路可知，闭合S₁，S₂接a时，R₁、R₂并联，此时总电阻最小，根据P=U²/R，总功率最大，为高温挡；断开S₁，S₂接b时，R₁、R₂串联，此时总电阻最大，根据P=U²/R，总功率最小，为低温挡；闭合S₁，S₂接b时，R₂单独工作，此时为中温挡。\n由铭牌可知，中温挡功率P_中=2420W，则R₂的阻值R₂=U²/P_中=(220V)²/2420W=20Ω；\n低温挡功率P_低=484W，总电阻R_串=U²/P_低=(220V)²/484W=100Ω，则R₁的阻值R₁=R_串-R₂=100Ω-20Ω=80Ω；\n(2)高温挡时R₁、R₂并联，R₁的功率P₁=U²/R₁=(220V)²/80Ω=605W，高温挡额定功率P_高=P₁+P_中=605W+2420W=3025W；\n(3)电能表参数为3600imp/(kW·h)，指示灯闪烁90次消耗的电能W=90/3600 kW·h=0.025 kW·h=9×10⁴ J，实际功率P_实=W/t=9×10⁴ J/36s=2500W；高温挡并联总电阻R_并=U²/P_高=(220V)²/3025W=16Ω，此时实际电压U_实=√(P_实×R_并)=√(2500W×16Ω)=200V。"
    },
    "PEX176": {
        23: "【解析】（1）热传递的条件是存在温度差，电压是产生电流的原因，因此热量传导过程与电流传导相似，温度差相当于电路中的电压，故选B；\n（2）铜勺容易烫手而塑料不易烫手，说明铜的导热性能好、导热系数大，因此λ铜 > λ塑料；\n（3）墙壁材料均匀，热量稳定传导时，沿长度方向温度均匀降低，正中间处的温度为两侧温度的平均值，即 (t₁+t₂)/2；\n（4）墙壁的热阻 R₁ = l₁/(λ₁S)，保温层的热阻 R₂ = l₂/(λ₂S)，二者串联总热阻 R = R₁ + R₂ = l₁/(λ₁S) + l₂/(λ₂S)，单位时间内传导的热量 Q = (t₁-t₂)/R = S(t₁-t₂)/(l₁/λ₁+l₂/λ₂)。"
    },
    "PEX178": {
        14: "【解析】当电表1、2均为电压表时，由于电压表内阻极大，三只灯泡串联接入电路。电压表1测量L₁和L₂两端的总电压，由于三只灯泡完全相同，每只灯泡分压相等。设无故障时每只灯泡两端电压为U₀，则电压表1的示数 U₁ = 2U₀ = 1V，解得 U₀ = 0.5V；PQ两端总电压 U_PQ = 3U₀ = 3×0.5V = 1.5V。\n当L₂突然短路时，L₂相当于导线，电路中只有L₁和L₃串联接入电路，两只相同灯泡平分总电压，电压表1测量L₁两端电压，此时电压表1的示数变为 U₁' = U_PQ / 2 = 1.5V / 2 = 0.75V。"
    },
    "PEX182": {
        14: "【解析】[1]当开关S断开、甲、乙两表均为电流表时，R₁与R₂并联，甲表测通过R₂的支路电流I₂，乙表测干路总电流I=I₁+I₂。已知I甲∶I乙=3∶5，即I₂∶(I₁+I₂)=3∶5，可得I₁∶I₂=2∶3；并联电路中各支路两端电压相等，电流与电阻成反比，故R₁∶R₂=I₂∶I₁=3∶2。[2]当开关S闭合、甲、乙两表均为电压表时，R₁与R₂串联，甲表测电源电压U，乙表测R₂两端电压U₂。串联电路中电流处处相等，电压与电阻成正比，故U₁∶U₂=R₁∶R₂=3∶2；又U=U₁+U₂，所以U甲∶U乙=(U₁+U₂)∶U₂=(3+2)∶2=5∶2。"
    },
    "PEX184": {
        3: "【解析】闭合S、S₁、断开S₂时，R₁与R串联，电压表测R两端电压，由串联分压得 U×R/(R+R₁)=5V；闭合S、S₂、断开S₁时，R₂与R串联，电压表仍测R两端电压，同理 U×R/(R+R₂)=7V。两式相除得 (R+R₂)/(R+R₁)=5/7，即 7R+7R₂=5R+5R₁；代入R₁=2R₂得 7R+7R₂=5R+10R₂，整理得 2R=3R₂，故 R∶R₂=3∶2，选A。",
        15: "【解析】[1]R₁允许的最大电压 U₁max=I₁maxR₁=1A×6Ω=6V，R₂允许的最大电压 U₂max=I₂maxR₂=1.2A×3Ω=3.6V。R₁与R₂并联接在a、b之间，两端电压相等，为保证两只电阻均不被损坏，电源电压不得超过两者中较小的一个，故允许的最大电源电压为3.6V。[2]此时通过R₁的电流 I₁=U/R₁=3.6V/6Ω=0.6A，通过R₂的电流 I₂=U/R₂=3.6V/3Ω=1.2A（恰为R₂的额定电流）；电流表A₁测干路电流，故其示数 I=I₁+I₂=0.6A+1.2A=1.8A。"
    },
}

# 2026-11-14：本批解析覆写（公式图片化 / 选项解析自相矛盾）单独成册，便于滚动维护
try:
    from expl_override_new import EXPL_OVERRIDE_NEW
    EXPL_OVERRIDE.update(EXPL_OVERRIDE_NEW)
except ImportError:
    pass

# 2026-11-15 批次 AI 抽检（LIVE）查出的解析硬伤，逐条按源卷事实重写，留痕于此。
EXPL_OVERRIDE.update({
    # PEX042#Q6：源解析首句把两灯额定功率写反（L₁ 标「6V 3W」却写成 6W），
    # 与后文 I₁额=0.5A、R₁=12Ω 自相矛盾 → AI 判 READABILITY BLOCKER。结论 B 本身正确，只修解析。
    "PEX042": {6: (
        "【解析】“6V 3W”表示 L₁ 的额定电压为 6V、额定功率为 3W；“6V 6W”表示 L₂ 的额定电压为 6V、额定功率为 6W。"
        "由 P＝UI 可得两灯额定电流：I₁额＝P₁/U₁＝3W/6V＝0.5A，I₂额＝P₂/U₂＝6W/6V＝1A；"
        "由 R＝U/I（或 R＝U²/P）可得灯丝电阻：R₁＝(6V)²/3W＝12Ω，R₂＝(6V)²/6W＝6Ω。"
        "A、两灯串联，通过它们的电流处处相等，I₁∶I₂＝1∶1，故 A 错误；"
        "B、串联时电流相等，由 U＝IR 知电压与电阻成正比，U₁∶U₂＝R₁∶R₂＝12Ω∶6Ω＝2∶1，故 B 正确；"
        "C、串联电流相等而两灯电阻不同，由 P＝I²R 知实际功率不同，亮度不同，故 C 错误；"
        "D、串联电路中各元件电流相同，为保证两灯都不被烧坏，电路最大电流取两额定电流中较小者 "
        "I最大＝I₁额＝0.5A，此时正常发光的是 L₁，故 D 错误。故选：B。"
    )},
    # PEX044#Q6：源解析只用「电压表测 L₂ 两端电压」一句结论式循环论证，未交代由图判断依据，
    # 也未与题面「电源 9V」呼应 → AI 判 LOGIC_RIGOR BLOCKER。按电路图补齐判断依据与分压计算。
    "PEX044": {6: (
        "【解析】由电路图可知，开关 S、电源、灯 L₁ 与灯 L₂ 依次接成一条通路，L₁ 与 L₂ 串联；"
        "电压表的两个接线柱分别接在灯 L₂ 的两端（与 L₂ 并联），故电压表测量的是 L₂ 两端的电压。"
        "已知电压表示数为 3V，即 U₂＝3V。由串联电路总电压等于各部分电压之和可得 "
        "U₁＝U﹣U₂＝9V﹣3V＝6V。所以灯泡 L₂ 两端的电压为 3V，故选：A。"
    )},
    # 2026-11-15 第二轮 LIVE 抽检：批量公式链残缺（分式以 WMF 图片承载、抽取时丢失，只剩「＝＝＝」）
    # 与表述笔误，逐题按源卷数据重写完整推导链（数据全部取自源解析已有的数值，不新增假设）。
    "PEX042": {25: (
        "【解析】（1）只闭合开关 S₂ 时，R₁ 所在支路断开，只有 R₂ 接入电路，电流表测通过 R₂ 的电流 I₂＝0.3A。"
        "由欧姆定律 I＝U/R 可得 R₂ 两端电压 U₂＝I₂R₂＝0.3A×20Ω＝6V，因电源电压不变，故电源电压 U＝6V。"
        "（2）闭合开关 S₁、S₂ 时，R₁ 与 R₂ 并联，电流表测干路电流；并联各支路互不影响，通过 R₂ 的电流仍为 0.3A，"
        "故干路电流增大的 0.2A 即通过 R₁ 的电流 I₁＝0.2A；由欧姆定律 R₁＝U/I₁＝6V/0.2A＝30Ω。"
        "（3）干路电流 I＝I₁+I₂＝0.2A+0.3A＝0.5A，通电时间 t＝1.5min＝90s，"
        "整个电路消耗的电能 W＝UIt＝6V×0.5A×90s＝270J。"
    )},
    "PEX043": {
        # Q18：三元填空（图象辨识/读图求阻值/并联总电能），修「掉灯泡」笔误、补欧姆定律式与并联电流规律表述。
        18: (
            "【解析】（1）由欧姆定律可知，通过定值电阻的电流与它两端的电压成正比，其 I﹣U 图象是一条过原点的直线，"
            "故图线 B 是定值电阻 R 的 I﹣U 图象；小灯泡灯丝电阻随温度升高而增大，其 I﹣U 图象是一条曲线，"
            "故图线 A 表示小灯泡的 I﹣U 关系图象。"
            "（2）由图线 B 取一点：U₁＝4V 时 I₁＝0.1A，由欧姆定律 R＝U₁/I₁＝4V/0.1A＝40Ω。"
            "（3）由图甲可知小灯泡 L 与定值电阻 R 并联接在电源两端，两者两端电压都等于电源电压 8V；"
            "由图乙可知此时通过小灯泡的电流 I_L＝0.4A，通过电阻的电流 I_R＝0.2A；根据并联电路干路电流等于各支路电流之和，"
            "干路电流 I＝I_L+I_R＝0.4A+0.2A＝0.6A，通电 t＝10s，消耗的总电能 W＝UIt＝8V×0.6A×10s＝48J。"
        ),
        # Q34：原解析开头把铭牌表格整块当文本重复一遍，且 ρ、η 公式残缺 → 重写。
        34: (
            "【解析】由铭牌参数可知，该热水器的额定电压 U＝220V，额定功率 P＝3000W，额定容量 80L。"
            "水的体积 V＝80L＝80×10⁻³m³，由 ρ＝m/V 可得水的质量 m＝ρV＝1.0×10³kg/m³×80×10⁻³m³＝80kg；"
            "水从 25℃ 加热到 50℃，温度升高 Δt＝50℃﹣25℃＝25℃，"
            "水吸收的热量 Q吸＝cmΔt＝4.2×10³J/(kg•℃)×80kg×25℃＝8.4×10⁶J。"
            "热水器正常工作 t＝3000s 消耗的电能 W＝Pt＝3000W×3000s＝9×10⁶J，"
            "热水器的效率 η＝Q吸/W×100%＝(8.4×10⁶J)/(9×10⁶J)×100%≈93%。"
        ),
        # Q50：修「由I＝可得」「R₂＝＝＝20Ω」两处公式残缺。
        50: (
            "【解析】（1）当 S 闭合、S₁ 断开时，电路为 R₁ 的简单电路，电流表测通过 R₁ 的电流 I₁＝0.2A；"
            "由 I＝U/R 可得电源电压 U＝I₁R₁＝0.2A×30Ω＝6V。"
            "（2）当 S、S₁ 都闭合时，R₁ 与 R₂ 并联，电流表测干路电流 I＝0.5A；"
            "并联电路中各支路互不影响，通过 R₁ 的电流仍为 0.2A；因干路电流等于各支路电流之和，"
            "通过 R₂ 的电流 I₂＝I﹣I₁＝0.5A﹣0.2A＝0.3A；并联各支路两端电压相等，均等于电源电压 6V，"
            "由 I＝U/R 可得 R₂＝U/I₂＝6V/0.3A＝20Ω。"
            "（3）S、S₁ 都闭合时，通电 t＝1min＝60s，电路消耗的总电能 W＝UIt＝6V×0.5A×60s＝180J。"
        ),
    },
    "PEX046": {
        # Q21：源解析把题干「效率平均值取 35%」误写成 30%，与标答 1.5×10⁷t 不能闭环 → 按 35%→36% 重算。
        21: (
            "【解析】（1）四冲程汽油机中，做功冲程把内能转化为机械能，是使汽车获得动力的冲程。"
            "（2）飞轮转速 3600r/min＝60r/s；四冲程汽油机飞轮每转 2 转完成一个工作循环、对外做功 1 次，"
            "故每秒钟对外做功 (1/2)×60＝30 次。"
            "（3）效率提高 1 个百分点，即由 η₁＝35% 提高到 η₂＝35%+1%＝36%。"
            "由 η＝W有用/Q放 与 Q放＝qm 得 W有用＝ηqm；效率提高后有用功相同，故 η₁m₁＝η₂m₂，"
            "即 m₂＝η₁m₁/η₂＝(35%/36%)×1.8t＝1.75t，"
            "每辆汽车每年节约燃油 Δm＝m₁﹣m₂＝(1﹣35%/36%)×1.8t＝0.05t；"
            "我国燃油车约 3×10⁸ 辆，每年共节约 Δm总＝3×10⁸×0.05t＝1.5×10⁷t。"
        ),
        # Q26：题干已补密度/比热容条件；解析补全 η、m₂ 分式链。
        26: (
            "【解析】（1）防冻液体积 V＝4L＝4×10⁻³m³，质量 m＝ρV＝1.0×10³kg/m³×4×10⁻³m³＝4kg；"
            "温度升高 Δt＝50℃，吸收的热量 Q吸＝cmΔt＝4.2×10³J/(kg•℃)×4kg×50℃＝8.4×10⁵J。"
            "（2）效率由 η₁＝29% 提高到 η₂＝29%+1%＝30%；由 η＝W有用/Q放＝W有用/(qm) 得 W有用＝ηqm，"
            "效率提高后有用功相同，则 η₁m₁＝η₂m₂，即 m₂＝η₁m₁/η₂＝(29%/30%)×1.8t＝1.74t，"
            "每辆汽车每年节约燃油 Δm＝m₁﹣m₂＝(1﹣29%/30%)×1.8t＝0.06t；"
            "全球约 10 亿辆即 1×10⁹ 辆，每年共节约 Δm总＝1×10⁹×0.06t＝6×10⁷t。"
            "（3）1min 内做的有用功 W＝Pt＝69×10³W×60s＝4.14×10⁶J；一次循环进入汽缸的混合气体体积等于排气量 2.0L＝2×10⁻³m³，"
            "质量 m混＝ρV＝1.25kg/m³×2×10⁻³m³＝2.5×10⁻³kg；由空燃比 14∶1 可知其中汽油质量 "
            "m汽油＝m混×1/(14+1)＝2.5×10⁻³kg×(1/15)；1min 完成 2000 次循环，"
            "汽油完全燃烧放出的热量 Q放＝2000×m汽油q＝2000×(2.5×10⁻³/15)kg×4.6×10⁷J/kg≈1.53×10⁷J；"
            "此时发动机效率 η＝W/Q放×100%＝4.14×10⁶J÷1.53×10⁷J×100%≈27%。"
        ),
    },
})

def qtype_of(sec_title, q=None):
    s = sec_title
    for k, v in SECT2TYPE.items():
        if k in s:
            return v
    # 专项卷按考点分节（如「一、电磁波（共7小题）」），标题无题型关键词 -> 按题面推断
    if q is not None:
        if len(q.get("opts", [])) >= 4 and not is_composite_with_subopts(q):
            return "single_choice"
        stem = q.get("stem", "")
        txt = " ".join([stem] + q.get("body", []))
        if DRAW_RE.search(stem):
            return "short_answer"
        if EXP_RE.search(stem):
            return "experiment_essay"
        if BLANK_RE.search(txt):
            return "fill_blank"
    return "short_answer"

# ★ 2026-12-06 v1.9.0 R6：复合题小问选项池识别（与 make_html v2.1.0 R1 同源口径）。
# 背景（P8273#37 实证）：题干含（1）①…⑤、（2）、（3）共 8 空，A~D 只是第（1）①小问的
# 选项；旧规「选项齐备即选择题」把整题升为 single_choice，answer 只抽到孤立字母 B，
# 其余 7 空答案全丢。判定为复合题时必须改判 experiment_essay / fill_blank 等，
# 让 answer_of 走多小问答案路径，而不是单选题「故选 X」提取。
_COMP_SUBQ_RE = re.compile(r"^\s*(?:[（(]\s*[1-9１-９]\s*[)）]|[①-⑩])")
_COMP_OPTS_BODY_MAX = 4


def is_composite_with_subopts(q):
    """题干含多个小问编号且选项并非整题共用时返回 True（不可按选项数判单选）。

    判据（三选一即成立，全部基于题面事实，不做模糊猜测）：
      C1 题干含 >= 3 个序号小问标记（(1)(2)(3) 或 ①②③），且选项数 <= 4；
      C2 题干小问编号后空格位数（填空槽）>= 4 处；
      C3 选项池本身带小问前缀（如「（1）①A.」），说明选项属于某一小问。
    """
    stem = q.get("stem") or ""
    body = q.get("body") or []
    opts = q.get("opts") or []
    if len(opts) < 2:
        return False
    txt = "\n".join([stem] + list(body))
    sub_marks = len(re.findall(r"[（(]\s*[1-9１-９]\s*[)）]", txt)) + len(re.findall(r"[①-⑩]", txt))
    blank_slots = len(re.findall(r"[\u3000 ]{2,}。?", txt))
    opt_has_sub = any(re.match(r"^\s*[（(]\s*[1-9１-９]\s*[)）]|^\s*[①-⑩]", str(o)) for o in opts)
    if opt_has_sub:
        return True
    if sub_marks >= 3 and len(opts) <= 4:
        return True
    if blank_slots >= 4 and len(opts) <= 4:
        return True
    return False

def esc(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def table_html(rows):
    h = ['<table class="data"><tbody>']
    for r in rows:
        h.append("<tr>" + "".join("<td>%s</td>" % esc(c) for c in r) + "</tr>")
    h.append("</tbody></table>")
    return "".join(h)

def fig_tag(img):
    return '<img class="qfig" src="media/%s" alt="题图">' % img

def collect_img_src(q, stem, options):
    """扫描本题最终 stem/options 的全部 <img src=media/X>（含 media_sol/），标记每张图提取来源（治本埋点，2026-10-08）。

    original_extracted = 源卷直取（q['imgs'] 题干白名单 或 sol_ 解析卷提取图），
    rendered_crop = 矢量图(.wmf/.emf)转 png，
    uncertain = 无法证明来自源卷（含手工重绘/合成资产如 m002_*，逼人工核，不假装 original）。
    """
    imgs_white = set(q.get("imgs", []) or [])
    src = {}
    for chunk in [stem] + list(options or []):
        for m_fig in re.finditer(r'<img[^>]*\bsrc="(?:media|media_sol)/([^"/]+)"', str(chunk)):
            name = m_fig.group(1)
            if name in src:
                continue
            if name in imgs_white:
                src[name] = "original_extracted"
            elif name.lower().startswith("sol_"):
                src[name] = "original_extracted"      # 源卷解析卷提取图（_resolve_sol_media 正规产出）
            elif name.lower().endswith((".wmf", ".emf")) or 'class="inline-img qb-inline-formula"' in m_fig.group(0):
                src[name] = "rendered_crop"
            else:
                src[name] = "uncertain"
    return src



# ★ 2026-11-12 源卷章节保留：卷首/卷名证据优先级高于 B 池概念反查（M164 类静默错配）
try:
    from core.source_chapter import enrich_paper_rows, load_paper_source_chapter
except ImportError:
    try:
        from source_chapter import enrich_paper_rows, load_paper_source_chapter
    except ImportError:
        def enrich_paper_rows(rows, *a, **k):
            print("[WARN] source_chapter module missing - chapter evidence NOT retained")
            return rows
        def load_paper_source_chapter(*a, **k):
            return None

def build_stem(q, pid):
    frac_imgs = {f for f, _, _ in Q13_FRACTIONS.get(pid, {}).get(q["n"], [])}
    # 2026-11-18：填空位规范化（与化学段对齐）。物理源卷的填空处多为全角空格
    # 「　 　」，入库后前端渲染为空白、学生看不出该在哪里作答（PEX054 19 题实证）。
    # 交由共享层 blank_render.mark_blanks 判定，它已内置「（　　）是选择题答题括号、
    # 不画线」等排他规则，因此选择题不会被误伤。
    stem_txt = m.resolve_orig_inline_imgs(mark_blanks(q["stem"], html_mode=False), pid)
    parts = [stem_txt]
    # 题干原位图（剔除“选项分式图”，那些进 options）
    for img in q["imgs"]:
        if img not in frac_imgs:
            parts.append(fig_tag(img))
    parts.extend(m.resolve_orig_inline_imgs(mark_blanks(b, html_mode=False), pid) for b in q["body"])
    for t in q["tables"]:
        parts.append(table_html(t))
    return "\n".join(p for p in parts if p)

def build_options(q, pid):
    # 2026-11-12：选项覆盖接线（此前 OPT_OVERRIDE / STEM_FIX['opts'] 只在 make_html 生效，
    # JSONL 入库仍用残缺解析结果，导致 G7「选择题选项不足」反复阻断）。以覆盖值为准。
    ofix = m.OPT_OVERRIDE.get(pid, {}).get(q["n"])
    if ofix:
        return [t for t, _ in ofix]
    _sfix = m.STEM_FIX.get(pid, {})
    _rule = _sfix.get(str(q["n"])) or _sfix.get(q["n"])
    if isinstance(_rule, dict) and _rule.get("opts"):
        return list(_rule["opts"])
    frac = Q13_FRACTIONS.get(pid, {}).get(q["n"])
    if frac:
        # 以分式还原的选项（按 A/B/C/D 顺序）
        order = {L: i for i, (_, L, _) in enumerate(frac)}
        return [tex for _, _, tex in sorted(frac, key=lambda x: order[x[1]])]
    if q["opts"]:
        resolved_opts = [m.resolve_orig_inline_imgs(o, pid) if "[IMG:" in str(o) else o for o in q["opts"]]
        # 若 4 选 1 题恰好某一项只有空前缀（如「A．」无字），而题干恰有 4 张独立配图，按序将图配入纯字母空选项防 G7 拦截
        imgs = q.get("imgs") or []
        if len(resolved_opts) == 4 and len(imgs) == 4:
            _bare_pat = re.compile(r"^([A-D])\s*[．.、:：\s]*$")
            if any(_bare_pat.match(str(o).strip()) for o in resolved_opts):
                patched = []
                for idx, o in enumerate(resolved_opts):
                    os_str = str(o).strip()
                    mb = _bare_pat.match(os_str)
                    if mb:
                        patched.append(
                            f'{mb.group(1)}．<img src="media/{imgs[idx]}" class="qb-option-img" '
                            f'data-option-image="true" data-layout="single-column" '
                            f'style="display:inline-block;max-height:11rem;max-width:100%;height:auto;object-fit:contain;">'
                        )
                    else:
                        patched.append(o)
                return patched
        return resolved_opts
    return []

def answer_of(q, pid, sol):
    n = q["n"]
    ov = ANS_OVERRIDE.get(pid, {}).get(n)
    if ov:
        return ov
    s = m.sol_get(sol, pid, q)
    a = s["answer"].strip().rstrip("．.。")
    is_choice = len(q.get("opts") or []) >= 2

    # ★ 2026-12-12 v1.9.4 R42：多选答案字母串原样保留。
    #   现象：批次 20261212 物理高一 PG1043#9 源卷答案区写作 `9．【答案】A， C`
    #        （「二、双项选择题」分节，实为多选），入库 answer 却只剩 `A`。
    #   根因：①SECT2TYPE 缺「双项选择」；
    #        ②本函数首分支 `all(c in "ABCDEF " for c in a)` 不容全角逗号/顿号，
    #          `A， C` 因此不被当作合法字母串 → 落入后续正则，只捕获单字母。
    #   修法（严格限定「仅形态转换」，零语义变更）：
    #     **仅当答案原本不是合法字母串**（含逗号/顿号/全角空格等分隔符）
    #     且剥掉分隔符后为 2~4 个互不相同的字母时，才归一为空格分隔返回。
    #     已经是 `BC` / `ACD` 这类纯字母串的答案**保持原样**（零变化）。
    #     物理9 337 卷双跑实测：q_type 变化 0，已有多选 84 题答案 100% 不变。
    if is_choice and a and not all(c in "ABCDEF" for c in a):
        _letters = re.sub(r"[^A-F]", "", a.upper())
        if 2 <= len(_letters) <= 4 and len(set(_letters)) == len(_letters) and len(a) <= 12:
            return " ".join(_letters)

    # 若为选择题，但初始答案明显非选项字母（被小问或长解析污染），不直接采纳
    if is_choice:
        if a and all(c in "ABCDEF " for c in a) and len(a) <= 4:
            return a.strip()
    else:
        if a and a != "（见下方解析）":
            return a

    # 选择题优先从 full 全文提取单选项或多选字母
    if is_choice or (a and not all(c in "ABCDEF " for c in a)):
        full_text = "\n".join(s["full"])
        mm = (re.search(r"故选[：: ]*\s*([ABCD])", full_text)
              or re.search(r"(?:可知|可得|故)[，,：:\s]*([ABCD])\s*(?:正确|符合题意)", full_text)
              or re.search(r"(?:选项|本题选|答案选|正确答案为?|参考答案为?)\s*[：:\s]*([ABCD])\b", full_text)
              or re.search(r"【(?:参考)?答案】\s*([ABCD])\b", full_text)
              or re.search(r"(?:故(?:本题)?|本题)?\s*答案\s*(?:为|是)?[：:\s]*([ABCD])\b", full_text)
              or re.search(r"选项\s*([ABCD])\s*正确", full_text)
              or re.search(r"\b([ABCD])\s*符合题意", full_text))
        if mm:
            return mm.group(1)

    if not is_choice and a and a != "（见下方解析）":
        return a
    # 选择题兜底
    for l in s["full"]:
        mm = re.search(r"故选[：: ]*\s*([ABCD])", l) or re.search(r"(?:可知|可得|故)[，,：:\s]*([ABCD])\s*(?:正确|符合题意)", l)
        if mm:
            return mm.group(1)
    # 其余题型：取【解答】后第一个“故答案为 X”
    for l in s["full"]:
        mm = re.search(r"故答案为[：: ]?\s*(.+)$", l)
        if mm:
            return mm.group(1).strip().rstrip("。")
    # 2026-11-15：源卷以「答：」段落(可多行/多小问)给出最终答案 —— 计算题与专项卷最常见。
    # 此前该分支缺失，导致 PEX041/42/43 大批计算题落到占位语「见解析」并被 G1 硬拦（实证）。
    # 2026-11-15 二次修正：多小问答案常跨行（「答：（1）…；（2）…；」换行后接「（3）…」），
    # 只收「答：」开头行会截断末问（PEX043#Q50 实证），改为「首行起连续续行一并收」。
    ans_parts = []
    grab = False
    for l in s["full"]:
        mm = re.match(r"^\s*答\s*[:：]\s*(.+)$", l)
        if mm:
            grab = True
            seg = mm.group(1).strip()
            if seg:
                ans_parts.append(seg)
            continue
        if grab:
            nxt = l.strip()
            if not nxt or nxt.startswith("【") or nxt.startswith("[IMG:") or re.match(r"^\d{1,2}\s*[．.]", nxt):
                grab = False
                continue
            ans_parts.append(nxt)
    if ans_parts:
        joined = " ".join(ans_parts).strip()
        if len(joined) >= 2:
            return joined
    # 2026-11-17：第五种答案体例「答案：A。」/「答案：6；6。」（PEX038~P051
    # 等实证：既无【答案】行、也无「故选X」、也无「答：」）。历史上靠逐卷
    # ANS_OVERRIDE 打洞，新卷命中不了就整卷 G1 阻断。这里做通用兜底，
    # 只在前面所有提取路径都落空时生效，绝不覆盖已有 override / 已有答案。
    for l in s["full"]:
        mm = re.match(r"^\s*答案\s*[:：]\s*(.+?)\s*$", l)
        if mm:
            val = mm.group(1).strip().rstrip("。．.")
            if val and len(val) <= 120 and not val.startswith("见") and val != "略":
                return val

    # 2026-11-18：第六种答案体例——物理实验/作图/计算题带小问连续编号（「（1）…（2）…」或「①…②…」）
    # 注意：若为选择题，绝不将解析中带编号的说明当作答案返回！
    multi_sub = []
    if not is_choice:
        for l in s["full"]:
            trimmed = l.strip()
            if re.match(r"^[(（][1-9①-⑨][)）]|^[1-9①-⑨][.、]", trimmed):
                if not trimmed.startswith("【"):
                    multi_sub.append(trimmed)
        if multi_sub:
            joined_sub = "；".join(multi_sub)
            if len(joined_sub) >= 4 and len(joined_sub) <= 240:
                return joined_sub

    # 2026-11-18：第七种答案体例——物理作图题答图标记（含 [IMG:...] 且指示为答图）
    for idx_l, l in enumerate(s["full"]):
        if "[IMG:" in l and any(k in l for k in ("答图", "如答图", "作图如图", "电路图如图", "光路图如图")):
            return l.strip()
        if "[IMG:" in l and idx_l > 0 and "如图所示" in s["full"][idx_l - 1]:
            if any(k in (q.get("stem") or "") for k in ("画", "标出", "作图", "连接")):
                return l.strip()

    return "见解析"

# 选项分式图被剔除后的残缺行：如 “A．×100%”“B．”（无实质文本）
FRAG_OPT = re.compile(r"^[ABCD]\s*[．.]\s*[×x]?\s*\d{0,3}\s*%?\s*[;；。]?\s*$")

def explanation_of(q, sol, pid=""):
    n = q["n"]
    full = m.sol_get(sol, pid, q).get("full", [])
    kept = []
    for l in full:
        if l.startswith("【答案】"):
            continue
        if FRAG_OPT.match(l):
            continue
        kept.append(l)
    text = "\n".join(kept).strip()
    # 剥离全解全析卷中误吞的题干选项与插图（【解析】/【解答】/【分析】/解：之前出现 A/B/C/D 选项或 [IMG:xxx]）
    m_split = re.search(r"(?:【(?:解析|解答|分析)】|^解\s*[:：])", text, re.M)
    if m_split:
        idx_sp = m_split.start()
        before = text[:idx_sp]
        after = text[idx_sp:]
        if re.search(r"[A-D]\s*[．.]", before):
            text = after
    # 剥离解析中独占一行的排版图注（如 P052#Q19 / P053#Q19 的 "\n图2\n"）
    text = re.sub(r"(?m)^\s*(?:第\s*\d+\s*题)?图\s*[0-9甲乙丙丁①②③④-]+\s*$", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if pid and text:
        text = m.resolve_sol_imgs(text, pid)
    # 保留所有公式与推导图片，严禁盲目删图导致公式残缺或断号
    _lines = text.split("\n")
    _out = []
    for _i, _l in enumerate(_lines):
        _out.append(_l)
    text = "\n".join(_out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text if text else "解析略。"

def rubric_of(qtype):
    if qtype == "single_choice":
        return [{"step": "概念辨析，选出唯一正确项", "score": 2}]
    if qtype == "fill_blank":
        return [{"step": "每空关键词填写正确", "score": 1}]
    if qtype == "experiment_essay":
        return [{"step": "明确测量工具与控制变量", "score": 1},
                {"step": "描述现象并得出正确结论", "score": 2}]
    if qtype == "calculation":
        return [{"step": "写出公式", "score": 1},
                {"step": "代入数据（带单位）", "score": 1},
                {"step": "得出结果（带单位）", "score": 1}]
    return [{"step": "要点完整、术语准确", "score": 2}]

# 人教版九年级全一册章节 -> domain。原实现只覆盖 13~19 章，20~22 章会误落入「内能」，
# 在单元卷（20 电与磁 / 21 信息的传递 / 22 能源与可持续发展）入库时暴露，已补齐。
CHAPTER_DOMAIN = {
    13: "内能", 14: "内能的利用", 15: "电流和电路", 16: "电压 电阻",
    17: "欧姆定律", 18: "电功率", 19: "生活用电", 20: "电与磁",
    21: "信息的传递", 22: "能源与可持续发展",
}


def domain_of(main_topic):
    m = re.search(r"_9a(\d{2})", main_topic or "")
    if m:
        return CHAPTER_DOMAIN.get(int(m.group(1)), "内能")
    return "内能"

def difficulty_of(pid):
    # 卷名含“模拟” -> 中考基础（全卷无拔高/培优/压轴等标识）
    return "中考基础"

def make_qid(pid, n, stem):
    h = hashlib.sha256(("%s#%d#%s" % (pid, n, stem)).encode("utf-8")).hexdigest()[:10].upper()
    return "%s%s" % (_QB_QID_PREFIX, h)

def build_paper(pid):
    sections = m.parse_paper(pid)
    m.apply_img_fix(pid, sections)
    m.apply_stem_fix(pid, sections)
    sections = m.drop_questions(pid, sections)
    sol = m.parse_solution(pid)
    m.borrow_missing_fig_from_sol(pid, sections, sol)
    mapping = META.get(pid) or {}
    _todo_path = os.path.join(os.path.dirname(PAPERS), "todo_data.json")
    _sc = load_paper_source_chapter(pid, PAPERS, todo_data_path=_todo_path)
    rows = []
    for sec in sections:
        qtype = qtype_of(sec["title"])
        for q in sec["qs"]:
            n = q["n"]
            # 专项卷分节标题按考点命名，无题型关键词 -> 逐题按题面推断
            curr_qtype = qtype if qtype_of(sec["title"]) != "short_answer" else qtype_of(sec["title"], q)
            curr_qtype = QTYPE_OVERRIDE.get(pid, {}).get(n, curr_qtype)
            # 2026-11-14：专项卷考点名里含「简单计算 / 综合应用 / 填空」等字样，会被 SECT2TYPE
            # 误当作题型，把明明带 A~D 四个选项的选择题标成计算/简答，进而在落库时丢掉选项
            # （G7 + 施测效度双失，PEX035#Q17 / PEX037#Q25 实证）。选项齐备即为选择题。
            # ★ 2026-12-06 v1.9.0 R6：但复合题（题干含多小问、选项仅属某一小问）不得升级，
            #   否则 answer 只抽到孤立字母、其余小问答案全丢（P8273#37 实证）。
            # ★ 关键：否决必须与“题型来源”无关。复合题也可能被**分节标题**
            #   （如「一、选择题」命中 SECT2TYPE）直接定为 single_choice，
            #   只拦“升级路径”不够。因此在分节/覆盖之后再置一道独立否决。
            if curr_qtype in ("single_choice", "multiple_choice") and is_composite_with_subopts(q):
                _txt = " ".join([q.get("stem", "")] + q.get("body", []))
                if EXP_RE.search(_txt) or any(k in _txt for k in ("实验", "探究", "步骤", "装置", "天平", "量筒", "烧杯", "测量")):
                    curr_qtype = "experiment_essay"
                elif DRAW_RE.search(_txt) or any(k in _txt for k in ("画出", "作图", "标出", "连接")):
                    curr_qtype = "short_answer"
                elif BLANK_RE.search(_txt):
                    curr_qtype = "fill_blank"
                else:
                    curr_qtype = "fill_blank"
            if len(q.get("opts", [])) == 4 and not is_composite_with_subopts(q) and curr_qtype in (
                    "calculation", "short_answer", "fill_blank", "experiment_essay"):
                curr_qtype = "single_choice"
            # 动态覆盖 P145 和 P147 等卷子里把多选杂糅在“选择题”大类的题型
            if curr_qtype == "single_choice" and n in (16, 17, 18, 19, 20) and pid in ("P145", "P147", "P150", "P152", "P156"):
                curr_qtype = "multiple_choice"
            if curr_qtype == "single_choice" and q["stem"].startswith("（多选）"):
                curr_qtype = "multiple_choice"
            
            # 2026-11-18：题型防冒泡门禁——若被判定为选择题，但实质选项不足 2 个（源卷无选项或大题切分跨段误吞），
            # 严禁保留为选择题，强制按题干特征降级为实验/填空/计算/简答，防止后续单选答案校验连环崩阻断（22卷实证）。
            if curr_qtype in ("single_choice", "multiple_choice") and len(q.get("opts", [])) < 2:
                txt = " ".join([q.get("stem", "")] + q.get("body", []))
                if EXP_RE.search(txt) or any(k in txt for k in ("实验", "探究", "步骤", "装置")):
                    curr_qtype = "experiment_essay"
                elif BLANK_RE.search(txt) or "（　　）" in txt or "____" in txt or "填空" in sec["title"]:
                    curr_qtype = "fill_blank"
                elif DRAW_RE.search(txt) or "画" in txt or "作图" in txt:
                    curr_qtype = "short_answer"
                elif any(k in txt for k in ("计算", "求：", "求:", "多大", "多少")):
                    curr_qtype = "calculation"
                else:
                    curr_qtype = "short_answer"
            
            # 2026-11-16：缺题号不再一律写死第13章（会造成章节错配），
            # 改为按卷标题/卷内主章节推断，且 ID 经 topics.exists 校验；非九年级使用云端概念自动匹配。
            if n in mapping:
                main_t, rel_t, diff = mapping[n]
            elif m.hasattr_T_match() if hasattr(m, "hasattr_T_match") else (hasattr(m.T, "match_topic") and _QB_GRADE != "九年级"):
                main_t, rel_t, diff = (None, [], 3)
            else:
                main_t, rel_t, diff = m.default_mapping(pid, mapping)
            
            # str() key for JSON loaded stem_fix dictionaries
            if str(n) in m.STEM_FIX.get(pid, {}):
                rule = m.STEM_FIX[pid][str(n)]
                if "replace" in rule:
                    for old_s, new_s in rule["replace"]:
                        q["stem"] = q["stem"].replace(old_s, new_s)
                        q["body"] = [b.replace(old_s, new_s) for b in q["body"]]
                    q["body"] = [b for b in q["body"] if b.strip()]

            stem = clean_stem(build_stem(q, pid))
            options = [strip_score_annotations(o).strip() for o in build_options(q, pid)]
            if curr_qtype not in ("single_choice", "multiple_choice"):
                options = []
            answer = clean_answer_text(answer_of(q, pid, sol), q_num=n, q_type=curr_qtype)
            
            # 2026-11-19 治理：若题目本身已有 2 个及以上选项，严禁清空 options 并降级题型！
            if curr_qtype == "single_choice" and len(options) >= 2:
                if any(k in answer for k in ("（1）", "(1)", "①", "；", "  ", "\t")) or (len(answer) > 4 and not all(c in "ABCD" for c in answer.strip())):
                    full_text = "\n".join(m.sol_get(sol, pid, q).get("full", []))
                    m_cand = (re.search(r"故选[：: ]*\s*([ABCD])", full_text)
                              or re.search(r"(?:可知|可得|故)[，,：:\s]*([ABCD])\s*(?:正确|符合题意)", full_text)
                              or re.search(r"(?:选项|本题选|答案选|正确答案为?|参考答案为?)\s*[：:\s]*([ABCD])\b", full_text)
                              or re.search(r"【(?:参考)?答案】\s*([ABCD])\b", full_text)
                              or re.search(r"(?:故(?:本题)?|本题)?\s*答案\s*(?:为|是)?[：:\s]*([ABCD])\b", full_text)
                              or re.search(r"选项\s*([ABCD])\s*正确", full_text)
                              or re.search(r"\b([ABCD])\s*符合题意", full_text))
                    if m_cand:
                        answer = m_cand.group(1)
            elif curr_qtype == "single_choice" and len(options) == 0:
                txt = " ".join([stem] + q.get("body", []))
                if EXP_RE.search(txt) or any(k in txt for k in ("实验", "探究")):
                    curr_qtype = "experiment_essay"
                elif BLANK_RE.search(txt) or "（　　）" in txt or "____" in txt or "填空" in sec["title"]:
                    curr_qtype = "fill_blank"
                else:
                    curr_qtype = "short_answer"

            if curr_qtype == "single_choice" and len(answer) > 1 and all(c in "ABCD" for c in answer):
                curr_qtype = "multiple_choice"
            expl = strip_score_annotations(explanation_of(q, sol, pid)).strip()
            if "[IMG:" in answer:
                answer = clean_answer_text(m.resolve_sol_imgs(answer, pid, is_ans=True), q_num=n, q_type=curr_qtype)
            # 解析为空（如作图/实验题源文件无文字解析）时，回退到答案文本，避免空解析
            _rule_phrase = "物理规律" if _QB_SUBJECT == "物理" else ("数学知识" if _QB_SUBJECT == "数学" else "相关学科知识")
            if not expl or expl in ("略", "解析略。"):
                if answer and answer != "见解析" and len(answer) >= 15:
                    expl = answer
                else:
                    expl = f"【解析】根据题意与{_rule_phrase}分析推导，本题参考标准答案为：{answer}。"
            elif len(expl) < 15:
                expl = f"【解析】根据题意与{_rule_phrase}分析推导，{expl}（参考答案为：{answer}）。"
            if pid in EXPL_OVERRIDE and n in EXPL_OVERRIDE[pid]:
                expl = EXPL_OVERRIDE[pid][n]
            has_fig_kw = bool(re.search(r"如图|下图|示意图|图象|图像|图所示|关系图|变化图|曲线图", stem))
            img_src = collect_img_src(q, stem, options)

            if main_t is None and hasattr(m.T, "match_topic"):
                main_t = m.T.match_topic(f"{stem} {' '.join(options or [])} {expl}")
            raw_tids = [main_t] + rel_t
            d_val = m.T.domain_for(main_t) if hasattr(m.T, "domain_for") else domain_of(main_t)
            dual_res = DUAL_MAPPER.resolve_dual_tree_all(
                raw_tids, stem=stem, domain=d_val, options=options, explanation=expl, answer=answer,
                source_chapter=_sc, grade=_QB_GRADE)

            rec = {
                "question_id": make_qid(pid, n, stem),
                "subject": _QB_SUBJECT,   # R30c：学科名环境变量注入（默认「物理」）
                "grade": _QB_GRADE,
                "domain": d_val,
                "chapter_path": dual_res["chapter_path"],
                "textbook_node_id": dual_res["textbook_node_id"],
                "topic_ids": dual_res["topic_ids"],
                "topic_names": dual_res["topic_names"],
                "q_type": curr_qtype,
                "difficulty": DIFF_LABEL.get(diff, "中"),
                "ai_quality_score": 95.0,
                "content": {
                    "stem": stem,
                    "options": options,
                    "svg_diagram": "",   # 本地占位；上 R2 后写入 CDN URL
                },
                "solution": {
                    "answer": answer,
                    "explanation": expl,
                    "rubric": rubric_of(qtype),
                },
                "_provenance": {
                    "paper": pid,
                    "number": n,
                    "local_fig": has_fig_kw,
                    "img_src": img_src,
                    "diff_level": diff,
                    "mapping_source": dual_res["mapping_source"],
                    "mapping_score": dual_res["mapping_score"],
                    "_topic_mapping": dual_res["audit"],
                },
            }
            rows.append(rec)
    return enrich_paper_rows(
        rows, pid, PAPERS,
        todo_data_path=_todo_path,
        mapper=DUAL_MAPPER, subject=_QB_DOMAIN, source_chapter=_sc)

def validate(rows, pid):
    problems = []
    ids = set()
    for r in rows:
        if not r["solution"]["answer"].strip() or r["solution"]["answer"] == "见解析":
            problems.append((r["_provenance"]["number"], "answer", r["solution"]["answer"]))
        if not r["solution"]["explanation"].strip() or r["solution"]["explanation"] in ("略", "解析略。"):
            problems.append((r["_provenance"]["number"], "explanation", ""))
        if not r["topic_ids"]:
            problems.append((r["_provenance"]["number"], "topic_ids", ""))
        if r["question_id"] in ids:
            problems.append((r["_provenance"]["number"], "dup_id", r["question_id"]))
        ids.add(r["question_id"])
        # 选择题必须 4 选项
        if r["q_type"] == "single_choice" and len(r["content"]["options"]) != 4:
            problems.append((r["_provenance"]["number"], "options", len(r["content"]["options"])))
        # 题干引用的本地图必须存在
        for img in re.findall(r'src="media/([^"]+)"', r["content"]["stem"]):
            if not os.path.exists(os.path.join(PAPERS, pid, "media", img)):
                problems.append((r["_provenance"]["number"], "missing_img", img))
        for opt in r["content"]["options"]:
            for img in re.findall(r'src="media/([^"]+)"', opt):
                if not os.path.exists(os.path.join(PAPERS, pid, "media", img)):
                    problems.append((r["_provenance"]["number"], "missing_opt_img", img))
        # G4.1 拦截题干残留的排版图注（说明存在多题并排图注混入）
        if re.search(r"第\s*\d+\s*题图", r["content"]["stem"]):
            problems.append((r["_provenance"]["number"], "leaked_caption", "题干残留多题图注文本"))
        # G4.2 丢图漏检反向拦截（题干有图词但配图为空且非纯画图题）
        all_imgs = re.findall(r'src="media/([^"]+)"', r["content"]["stem"]) + [
            img for opt in r["content"]["options"] for img in re.findall(r'src="media/([^"]+)"', opt)
        ]
        FIG_KWS = re.compile(r"如图|下图|示意图|电路图|图甲|图乙|图丙|图1|图2|图像|图象")
        DRAWING_RE = re.compile(r"画出|作图|连线|补全")
        if FIG_KWS.search(r["content"]["stem"]) and len(all_imgs) == 0:
            if not DRAWING_RE.search(r["content"]["stem"]):
                problems.append((r["_provenance"]["number"], "missing_diagram", "题干含配图关键词但无图（疑似丢图或被前序题吞噬）"))
    return problems

def main():
    import sys
    outdir = os.path.join(PAPERS, "question_bank")
    os.makedirs(outdir, exist_ok=True)
    summary = []
    all_rows = []
    _argv = _qc.strip_flag(sys.argv[1:])
    target_pids = _argv if _argv else sorted(list(META.keys()))
    for pid in target_pids:
        rows = build_paper(pid)
        problems = validate(rows, pid)
        fp = os.path.join(outdir, "%s_%s.jsonl" % (_QB_OUT_PREFIX, pid))
        with open(fp, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        from collections import Counter
        types = Counter(r["q_type"] for r in rows)
        summary.append((pid, len(rows), dict(types), problems, fp))
        all_rows.extend(rows)
    if _OUT := (_QB_OUT_PREFIX == "物理9年级"):
        # 若本批包含 P145/P147，则生成月考 13~19 章合并题库；仅当全是期中卷时才覆盖期中卷
        if any(pid in ("P145", "P147") for pid in target_pids):
            merged_13_19 = os.path.join(outdir, "物理9年级_月考13-19章.jsonl")
            with open(merged_13_19, "w", encoding="utf-8") as f:
                for r in all_rows:
                    if r["_provenance"]["paper"] in ("P145", "P147"):
                        f.write(json.dumps(r, ensure_ascii=False) + "\n")
            print("MERGED (月考13-19章) ->", merged_13_19)
        elif all("P15" in pid or "P16" in pid or "P17" in pid for pid in target_pids):
            merged_13_15 = os.path.join(outdir, "物理9年级_期中13-17章.jsonl")
            with open(merged_13_15, "w", encoding="utf-8") as f:
                for r in all_rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            print("MERGED (target 本批10套13-17章) ->", merged_13_15, "total=", len(all_rows))
        # 月考全集（汇总所有已生成的物理9年级_P*.jsonl）
        all_qb_files = sorted([f for f in os.listdir(outdir) if re.match(r"^物理9年级_P\d+\.jsonl$", f)])
        merged_all = os.path.join(outdir, "物理9年级_月考全集.jsonl")
        total_all_count = 0
        with open(merged_all, "w", encoding="utf-8") as mf:
            for qbf in all_qb_files:
                with open(os.path.join(outdir, qbf), encoding="utf-8") as qf:
                    for line in qf:
                        if line.strip():
                            mf.write(line)
                            total_all_count += 1
        print("MERGED (all)    ->", merged_all, "total=", total_all_count)
    else:
        from core.master_sync import sync_master_jsonl
        print("MASTER MERGED ->", sync_master_jsonl(outdir, create_if_missing_prefix=_QB_OUT_PREFIX))
    for pid, n, types, problems, fp in summary:
        print(pid, "rows=", n, "types=", types)
        print("  problems=", problems or "无")
        print("  ->", fp)

    # ══ 落库质检闸门（2026-11-08 补齐，与数学/化学同口径）：未通过则中止入库 ══
    print("\n" + "=" * 68)
    print("  落库质检闸门（Final QC Gate）· %s" % _QB_SUBJECT)  # R30d
    print("=" * 68)
    gate_failed = 0
    gate_reps = {}
    for pid in target_pids:
        fp = os.path.join(outdir, "%s_%s.jsonl" % (_QB_OUT_PREFIX, pid))
        if not os.path.isfile(fp):
            continue
        rep = qc_gate.gate_file(fp, subject=_QB_SUBJECT, grade=_QB_GRADE)  # R30c
        gate_reps[pid] = (fp, rep)
        # 2026-11-24 v2.2.0：rows=0 必须判失败，不得判 PASS。
        # 旧口径 `✅ PASS rows=0` 是假绿：解析器没切出题也显示「质检全通过」，
        # 下游只能靠 orchestrator 的 `empty jsonl` 兜底淘汰，根因排查被推到次日。
        # 本批 PEX015/PEX206/PEX208 三卷即为此形态（根因见 §6.2.7 R5）。
        if rep.total_rows == 0:
            status = "❌ FAIL(EMPTY)  未切出任何题目（检查分节标题与题号正则）"
            gate_failed += 1
        elif rep.failed == 0:
            status = "✅ PASS"
        else:
            status = "❌ FAIL(%d)" % rep.failed
        print("  [%s] %s  rows=%d" % (pid, status, rep.total_rows))
        for g, cnt in sorted(rep.gates.items()):
            if g in rep.BLOCKING and cnt:
                print("        %s %s × %d" % (g, qc_gate.GATE_DOCS.get(g, ""), cnt))
                for smp in rep.samples.get(g, [])[:3]:
                    print("           ·", smp)
        if rep.total_rows:
            gate_failed += rep.failed
    if gate_failed:
        if _qc.allow_requested():
            marked = 0
            for pid, (fp, rep) in gate_reps.items():
                if rep.failed:
                    marked += _qc.apply_override(fp, rep)
            _qc.banner(marked, gate_failed)
        else:
            print("\n  ❌ 质检未通过（%d 项阻断），已中止。修复后重跑 make_jsonl.py。" % gate_failed)
            print("     若确认为源卷固有缺陷、需先入库后清洗，追加 --allow-blocked（逐条写 _qc_override 留痕）。")
            sys.exit(2)
    else:
        print("\n  ✅ 质检全通过，允许入库 Turso / R2")

    # 自动标记完成并刷新任务清单
    # ★ 2026-12-06 v1.9.1：sync_todo 是「基准工作区级」共享模块（如
    #   work_phys9_scan/sync_todo.py 供物理 8/高一/高二/高三共用），
    #   各学段自己的 work_dir 里本就没有。旧代码把 `__file__` 目录放进 sys.path[0]，
    #   靠「基准脚本恰好住在基准工作区」偶然命中；迁到 scripts/ 后会失配。
    #   现按优先级查找：QB_BASE_WS_DIR（ws_proxy 注入）> QB_WORK_DIR > 旧口径 __file__。
    _sync_cands = [os.environ.get("QB_BASE_WS_DIR") or "",
                   os.environ.get("QB_WORK_DIR") or "",
                   os.path.dirname(os.path.abspath(__file__))]
    _sync_dir = next((d for d in _sync_cands
                      if d and os.path.isfile(os.path.join(d, "sync_todo.py"))),
                     _sync_cands[-1])
    if _sync_dir in sys.path:
        sys.path.remove(_sync_dir)
    sys.path.insert(0, _sync_dir)
    import sync_todo
    sync_todo.sync()

if __name__ == "__main__":
    main()
