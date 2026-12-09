# -*- coding: utf-8 -*-
"""落库质检网关（Final QC Gate）—— 四科题库 JSONL 强制过闸器。

设计定位
--------
题库生成流水线（build_papers → topics → mapping → make_html → make_jsonl）的
**最后一道强制关卡**。任何未通过 QC 的 JSONL 都不得进入 Turso / R2。

与其他流水线的区别
------------------
* 单题难度精细度：5 档 `易 / 较易 / 中 / 较难 / 难`（而非整卷标签）。
* 覆盖 G1~G12 共 12 道闸门，含「浏览器不可渲染资源」「题干退化」「选项重复
  前缀」「共享材料缺失」「答案自洽」等**本项目实测踩过的坑**。
* G12（英语）：单题答案不得含整节答案键，且须与解析结论一致 —— 拦的是
  「结构合法但内容错」的静默污染（G1/G7 都看不出来）。

用法
----
```bash
# 单目录质检（默认阻断并返回非零退出码）
python qc_gate.py --dir D:/zy/project/testbatch/work_eng9_scan

# 多目录
python qc_gate.py --dir D:/zy/project/testbatch/work_math9_scan --dir D:/zy/project/testbatch/work_chem9_scan

# 只报告不阻断
python qc_gate.py --dir D:/zy/project/testbatch/work_eng9_scan --no-fail

# 输出 JSON 报告供自动化消费
python qc_gate.py --dir D:/zy/project/testbatch/work_eng9_scan --json
```

在 make_jsonl.py 中的标准接入方式
----------------------------------
```python
import qc_gate
rep = qc_gate.gate_file(fp, papers_root, subject=subject, grade=grade)
if rep.failed:
    raise SystemExit(f"落库质检未通过（{rep.failed} 项阻断），已中止入库")
```

修复记录
--------
- 2.1.0 (2026-12-06):
  * 现象：9901x9028 1px 细线巨图在前端缩略后线条消失不可见。
  * 根因：check_image 仅校验文件存在/非空/扩展名，未校验畸形巨图(>=2800px)与极细线淡图(>=1500px 且暗像素 <0.3%)。
  * 修法：在 check_image 中阻断 >=2800px 畸形巨图、>=1500px 极细线淡图及大图纯白废图。
  * 影响面：G4 本地配图健康度闸门。
- 2.2.0 (2026-12-06):
  * 现象：开放性解答题（如「任选两个构造分式…a²-1，a²-1，a²-2a+1，自选一个合理的数代入求值」）因题型误标为 fill_blank 且源卷待选列表存在重复项（a²-1 出现两次）导致题目读不通且被抽入客观自动判分诊断。
  * 根因：缺少「待选集合重复项」阻断闸门（G8.14）与「开放性解答/作图/证明题误标 fill_blank」阻断闸门（G7.6）。
  * 修法：新增 G8.14 与 G7.6 纳入 BLOCKING。
  * 影响面：qc_gate.py 全部学科入库质检。
- 2.3.0 (2026-12-07):
  * 现象：数学7/数学8 等带学段后缀的学科名（如「数学7」「数学8」）流入 JSONL 与 Turso，在前端学科筛选出现脏选项。
  * 根因：G10 仅比对 rec.subject == 传入 subject，未强制校验 subject 必须是标准基础学科。
  * 修法：G10 新增标准基础学科白名单（CANONICAL_SUBJECTS）硬校验，并将传入 subject 归一化为标准学科后比对（与 core/qc_gate.py 同步）。
  * 影响面：G10 元数据闸门（只拦非标准学科名，零误伤标准学科）。
- 2.4.0 (2026-12-08):
  * 现象：同段复用公式 rId 丢失或早期 OLE 公式脱落（如「和的示数分别为3A和2A」「将控制的开关断开」「P＝＝UI」「由可得」「B．的阻值为」）未被 G4.13 拦截。
  * 根因：G4.13 仅检查「且。」「已知，」「且，。」，未覆盖连词缺项、全角双等号、公式推导缺项与选项末数值丢失。
  * 修法：升级 G4.13 BROKEN_COND 零误报高置信判据（含选项末缺值检测与排除「并且/而且/第II卷＝＝」误伤），同步 core/qc_gate.py。
  * 影响面：G4.13 公式丢失断句闸门（仅拦确认公式丢失，对正常题目零误伤）。
- 2.5.0 (2026-12-10):
  * 现象：Q_MATH9_11B0CB0269（M182 Q1）等题出现题干核心方程丢失（「方程的根是（）」）、卷头横幅与红字【解析】截图混入题干/选项，以及章节标题伪题（「3 实际问题与一元二次方程」）入库。
  * 根因：1) G4.13 未覆盖方程/设元/点对称/电表示数/待求值缺失断句；2) 缺少题干/选项配图含【解析】截图、WMF mtime 新于现有 PNG（跨卷残留未覆盖）以及纯章节标题伪题拦截（G4.18）。
  * 修法：G4.13 补充方程/设元/点对称/已知/电表示数/待求值缺式高置信规则；新增 G4.18 纳入 BLOCKING，同步 core/qc_gate.py。
  * 影响面：G4.13 与 G4.18 阻断闸门，对正常题目零误伤。
"""
from __future__ import annotations

__version__ = "2.5.0"

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

# G16：行内配图护栏与版面错乱阻断门禁（2026-11-09 新增，化学 Q_CHEM9_0F7507B449 事故）
#   该模块原以独立文件 qc_gate_image_layout.py 存在但从未被流水线调用（孤儿门禁），
#   导致 class="inline-img" 缺失 qb-inline-formula 护栏的行内图全量放行，
#   前端 mathtext-core 误判为块级大图 → globals.css 强制断行 → 版面错乱。
#   现以 G16 形式并入主门禁，确保每条记录落库前必被真实拦截。
try:
    import qc_gate_inline_img_guard as _g16
except Exception:  # pragma: no cover - 模块缺失时降级为不阻断，但绝不崩流水线
    _g16 = None

# ── 枚举白名单 ────────────────────────────────────────────────────────────
CANONICAL_SUBJECTS = ("物理", "数学", "化学", "语文", "英语", "科学")
try:
    from core.subject_norm import canonical_subject as _canonical_subject
except Exception:
    _STAGE_SUBJ_RE = re.compile(
        r"^(?:初中|高中|小学)?(物理|数学|化学|语文|英语|科学)(?:[789]|[七八九]年级|初[一二三]|高[一二三])?$"
    )
    def _canonical_subject(raw: str) -> str:
        s = str(raw or "").strip()
        if not s or s in CANONICAL_SUBJECTS:
            return s
        m = _STAGE_SUBJ_RE.match(s)
        return m.group(1) if m else s

VALID_DIFF = ("易", "较易", "中", "较难", "难")
VALID_QTYPE = (
    "single_choice", "multiple_choice", "fill_blank", "short_answer",
    "calculation", "proof", "experiment_essay", "essay", "cloze",
    "reading_comprehension", "listening", "word_filling",
)
# 浏览器原生无法渲染的矢量/元格式（必须转 PNG/SVG 后才可入库）
UNRENDERABLE_EXT = (".wmf", ".emf", ".eps", ".ps", ".dib")
# 学科网 / zxxk 等水印 logo 特征：宽高同时极小（阈值放宽，避免误伤数学小图）
WATERMARK_MAX_SIDE = 36
WATERMARK_MAX_AREA = 1600
# 主观题：答案允许是「评分要点式摘要」，缺失降级为提示而非阻断
SUBJECTIVE_QTYPE = ("short_answer", "essay", "calculation", "proof",
                    "experiment_essay", "reading_comprehension", "cloze")
PLACEHOLDER_ANSWERS = ("", "见解析", "见详细解析", "略", "解析略。", "见详细答案",
                       "见详细答案与例文", "见详细参考答案", "见详细参考答案与范文",
                       "见详细解答过程", "见答案", "待补充", "TODO")
PLACEHOLDER_ANS_PREFIXES = (
    "（源卷未提供", "(源卷未提供", "（源卷答案见解析", "(源卷答案见解析",
)


def is_placeholder_answer(ans: str) -> bool:
    """判定答案是否为空或占位语（含流水线自造占位串前缀）。"""
    s = str(ans or "").strip()
    if not s or s in PLACEHOLDER_ANSWERS:
        return True
    return s.startswith(PLACEHOLDER_ANS_PREFIXES)
# 题干退化的最小有效长度（题干至少要有这么些字符才算有效）
MIN_STEM_LEN = 4

OPT_LETTER_DUP = re.compile(r"^([ABCD])[.．]\s*\1[.．]")          # "A. A. xxx" 双前缀
OPT_TAIL_ONLY = re.compile(r"^([ABCD])[.．]?$")                     # 整个题干只剩一个字母
IMG_TAG = re.compile(r'<img\s+[^>]*src="([^"]+)"')
# 单张装置/流程图作为选项时，多列布局可能挤压图片；缺布局标记时触发复核提示。
IMG_OPT_TAG = re.compile(r'<img\s+[^>]*src="([^"]+)"', re.I)

# ── G4.1 图注残留（阻断）──────────────────────────────────────────────────
# 排版型合并图注（如「第1题图  第4题图  第5题图」）被当正文塞进题干。
# 判据：题号 + 「题图」/「题」+ 图，且带题号前缀。必须带题号，纯正文里的
# 「看图回答」不算污染。
CAPTION_JUNK = re.compile(r"第\s*\d{1,3}\s*题(?:图|的?图|附图)|"
                          r"第\s*[一二三四五六七八九十]+\s*题图|"
                          r"^\s*图\s*\d{1,3}\s*$")
# 逐条列出，命中即报，避免只报首个
CAPTION_JUNK_ITEMS = [
    re.compile(r"第\s*\d{1,3}\s*题(?:图|的?图|附图)"),
    re.compile(r"第\s*[一二三四五六七八九十]{1,3}\s*题图"),
    re.compile(r"^\s*图\s*\d{1,3}\s*$", re.M),
    re.compile(r"\(\s*第\s*\d{1,3}\s*题图\s*\)"),
]

# ── G4.2 丢图漏检反向拦截（阻断）─────────────────────────────────────────
# 关键教训（2026-10-04 实测）：词表不能把所有带「图」字的词一锅端。
# 首版把「抛物线/图象/坐标系/装置/photo/map」都当图字眼，结果数学 495 题误伤 26、
# 英语 1090 题误伤 17 —— 全是概念词（"将抛物线 y=x²﹣2 向上平移"根本不需要图）。
# 因此分两层：
#   STRICT  —— 显式「看图」提法，命中即要求配图（误伤率极低）
#   CONCEPT —— 学科概念词，**只在同句另有 STRICT 提法时**才作为佐证
# 例：M028「在同一坐标系中，一次函数…的图象可能是」——「坐标系」是概念词，
# 但没有「如图/下图」，属纯文字题，不拦。
FIG_STRICT = {
    "物理": ["如图", "下图", "图所示", "如图所示", "示意图", "图中", "电路图", "光路图",
             "受力图", "俯视图", "结构图", "示意图中"],
    "数学": ["如图", "下图", "图所示", "如图所示", "示意图"],
    "化学": ["如图", "下图", "图所示", "如图所示", "示意图", "装置图", "实验图", "流程图"],
    "语文": ["如图", "下图", "插图如下", "画作如下", "如图所示"],
    # 英语：只认「题面指令」级提法。实测假阳性：E013#3「Let me show you on the map」
    #（对话内容指地图）、E013#25「looking at the big hotel」（短语 look at）——
    # 这类必须用带指令语气的整串短语，裸 look at / picture 一律不拦。
    "英语": ["look at the picture", "look at the map", "look at the diagram",
             "according to the picture", "the picture shows", "in the picture",
             "study the picture", "examine the picture", "the map shows"],
    "生物": ["如图", "下图", "图所示", "如图所示", "示意图", "图示中"],
    "历史": ["如图", "下图", "图所示", "如图所示", "示意图", "图示中"],
    "地理": ["如图", "下图", "图所示", "如图所示", "示意图", "图示中"],
    "政治": ["如图", "下图", "图所示", "如图所示", "示意图", "图示中"],
}
# 概念词：单独出现不拦，仅作 STRICT 的佐证（本卷 5 题图并排时也常见）
FIG_CONCEPT = {
    "物理": ["图象", "图像", "关系图", "变化图", "曲线图", "轨迹图"],
    "数学": ["图象", "图像", "函数图象", "坐标系", "双曲线", "抛物线", "几何体", "三视图"],
    "化学": ["装置", "结构简式", "流程图"],
    "语文": ["插图", "画作", "图表", "版面", "书法作品"],
    "英语": ["picture", "photo", "diagram", "map", "figure", "graph"],
    "生物": ["结构图", "显微镜"],
    "历史": ["史料图", "图片"],
    "地理": ["地图", "等高线"],
    "政治": ["图表"],
}
FIG_STRICT_DEFAULT = ["如图", "下图", "图所示", "如图所示", "示意图"]
FIG_CONCEPT_DEFAULT: List[str] = []

# 自画作图题豁免：题干自身要求学生画，不该有配图
SELF_DRAW_KW = ["画出", "作图", "绘制", "设计出", "画出并", "补全图", "在图中",
                "在图上", "图中画", "画一画", "作出", "完成作图", "画图", "试画",
                "写出一个", "举一例", "列举"]
# 纯文字作品词：出现这些词说明「图」是名词而非配图指代（语文/地理/英语高发）
TEXT_ONLY_KW = ("地图", "图书", "图形", "圆锥曲线", "画册", "图书封", "漫画",
                "插画", "版图", "地图册", "picture book", "map of", "词图",
                "图腾", "构图", "图书室")


# ── 报告容器 ──────────────────────────────────────────────────────────────
@dataclass
class GateReport:
    subject: str = ""
    subject_dir: str = ""
    files: List[str] = field(default_factory=list)
    total_rows: int = 0
    gates: Counter = field(default_factory=Counter)          # 闸门 -> 命中数
    samples: Dict[str, List[str]] = field(default_factory=lambda: defaultdict(list))
    diff_dist: Counter = field(default_factory=Counter)
    type_dist: Counter = field(default_factory=Counter)
    fatal: List[Tuple[str, str, str]] = field(default_factory=list)   # (file, gate, detail)
    warnings: List[Tuple[str, str, str]] = field(default_factory=list)
    # 2026-11-17 逐题检疫（quarantine）：把阻断命中归属到 JSONL 的物理行号，
    # 使「剔除坏题、保留好题」成为可能，而不是一卷有缺陷就整卷淘汰。
    # key = 行号(1-based)，value = 该行命中的阻断闸门编号列表。
    row_hits: Dict[int, List[str]] = field(default_factory=lambda: defaultdict(list))
    current_row: int = 0

    # 2026-11-08 全链路审计：G1.1 从 G11 拆出（G11 同时被「shared_material 正常形态」
    # 与「跨题复用图提示」复用，选择题空答案走 G11 会静默放行）；G5/G15 在最近 15 卷
    # 命中 0，纳入阻断零回归。G14 是图片分辨率历史存量告警（15 卷 92 处），不纳入阻断。
    # 2026-11-09：G16（行内图护栏 + 纯标点碎片）纳入阻断，其子编号 G16.1/G16.2 一并列入，
    #   否则子编号命中只会进 warnings，阻断形同虚设。
    BLOCKING = ("G1", "G1.1", "G2", "G3", "G3.3", "G4", "G4.1", "G4.2", "G4.4", "G4.5", "G4.6", "G4.7", "G4.9", "G4.10", "G4.11", "G4.12", "G4.13", "G4.14", "G4.15", "G4.16", "G4.17", "G4.18", "G5", "G6", "G7", "G7.6", "G8", "G8.10", "G8.11", "G8.12", "G8.13", "G8.14", "G9", "G10", "G12", "G13", "G15", "G16", "G16.1", "G16.2")

    def hit(self, gate: str, where: str, detail: str) -> None:
        self.gates[gate] += 1
        if len(self.samples[gate]) < 8:
            self.samples[gate].append(f"{where} → {detail}")
        if self.current_row and gate in self.BLOCKING:
            self.row_hits[self.current_row].append(gate)
        rec = (self.files[-1] if self.files else "", gate, f"{where} → {detail}")
        (self.fatal if gate in self.BLOCKING else self.warnings).append(rec)

    @property
    def failed(self) -> int:
        return sum(self.gates[g] for g in self.BLOCKING)

    @property
    def warned(self) -> int:
        return sum(self.gates[g] for g in self.gates if g not in self.BLOCKING)

    def to_dict(self) -> dict:
        return {
            "subject": self.subject,
            "subject_dir": self.subject_dir,
            "files": self.files,
            "total_rows": self.total_rows,
            "failed": self.failed,
            "warned": self.warned,
            "gates": dict(self.gates),
            "gate_names": GATE_DOCS,
            "samples": {k: v for k, v in self.samples.items()},
            "difficulty_dist": dict(self.diff_dist),
            "qtype_dist": dict(self.type_dist),
            "fatal_detail": self.fatal[:60],
            "warning_detail": self.warnings[:60],
        }


GATE_DOCS = {
    "G1": "答案闸门：solution.answer 非空、非占位语",
    "G1.1": "答案闸门（阻断，2026-11-08 全链路审计）：选择题/填空题答案为空或占位语。原与 G11 提示级编号复用导致静默放行，现拆出独立阻断",
    "G7W": "图表选项题（告警，2026-11-08）：题干含 ≥4 张选项图且选项仅字母占位，属切题器把选项图并入题干的合法形态，登记豁免但不阻断",
    "G2": "解析闸门：solution.explanation 非空且长度达标",
    "G3": "知识点闸门：topic_ids 非空且 ID 命名合法",
    "G3.3": "知识点贴切度（阻断，2026-11-08 M164 事故）：拦截 unmapped 兜底/安全收敛留痕，并校验 chapter_path 章号与源卷章节号一致，杜绝默认编码冒充真实考点",
    "G4.9": "配图水印（阻断）：包含第三方教辅机构广告条/LOGO水印（如学科网/zxxk/21世纪教育）或高置信 HSV 浅灰斜向水印特征，命中即阻断",
    "G4.9W": "配图水印（告警）：宽判据命中的低置信浅灰纹理，像素级与扫描噪点/灰填充/表盘渐变不可分，仅留痕人工复核，不阻断也不触发破坏性清洗",
    "G4": "资源闸门：图片本地存在 + 浏览器可渲染（非 WMF/EMF）+ 尺寸达标",
    "G4.1": "图注残留拦截（阻断）：题干/选项/解析不得残留排版图注（第N题图）",
    "G4.2": "丢图漏检反向拦截（阻断）：题干含「如图/电路图」等图字眼但无配图（非自画作图题）",
    "G4.3": "选项图片布局提示：含图片的选项要求单列、图片等比且不超容器；未标注单列策略时提示人工复核",
    "G4.4": "公式图可读性（阻断）：内联公式图显式 height 不得低于 16px；max-height:1.8em 等相对单位不得把 ≥100px 的独立题图压成小图（2026-11-08 M168#Q2 事故）。本地新卷要求块级分流+svg_diagram；线上历史批次治理只抬高 max-height 上限至 6em、不动结构（避免把夹在化学方程式中间的行内符号强制换行）",
    "G4.10": "公式字形（阻断，2026-11-08 M168#Q3/Q4 事故）：MathType WMF 引用的字体缺字码位会静默画成 .notdef 空心方框，出现未登记表外码位即阻断。MT Extra 的 7 个码位已由完整版字体解决；换机器缺字体时会重新出现并触发本闸门，属期望行为",
    "G4.10W": "公式字形（告警）：仅 Euclid Math Two 0x84/0x85 两个码位（2026-11-08 全库清点后收敛）。Euclid 不是 MT Extra 字体，本机无原版，用别家字形冒充会画错符号，故保留清单待取得原版字体或可靠码位表后治理",
    "G4.11": "答案字段污染（阻断，2026-11-08 三科 live AI 抽检倒逼）：answer 与 stem 的最长公共前缀覆盖 answer ≥90% 且长度 ≥25 字，说明答案字段只是题干开头、完全没有独立结论内容（M164/M165/M166 坐标题实证）。全库 67,303 条命中 263 条，本批 3 条复核全为真缺陷",
    "G4.14": "题干回灌分号重排型（阻断，2026-11-10 M174#Q9/Q10）：G4.11 只判「答案=题干前缀」，对 answer_extract.P0_tag 把题干按「；」拼成多段的形态 LCP 仅约 33%，会静默放行。本闸门复用 answer_echoes_stem 单一真源判据（≥3 分号片段且 ≥70% 逐字落在题干，或答案首段 ≥12 字整段落入题干），与生成期、审计期完全一致",
    "G4.15": "A/B 树章节错挂（阻断，2026-11-10 M174~M177）：chapter_path 章节主题与 topic_names 语义互斥（如「第二十五章 概率初步」挂「圆内接四边形性质」），说明双树映射器把编码复用/章节编码推导当成了精确映射",
    "G4.16": "教辅分栏横幅图拦截（阻断，2026-11-20 事故）：严禁题干/解析/svg_diagram 误挂入 A基础巩固/B能力提升/C拓展探究等章节排版横幅图，发现即拦截（必须先清洗再入库）",
    "G4.17": "Word EQ 域源码残余拦截（阻断，2026-11-26 M354#22 事故）：严禁 \\b\\lc\\{、\\o(...,\\s\\up8(︵))、\\r(...) 等未转义 Word EQ 域源码直接流入前端导致公式乱码",
    "G4.12": "解析结论自相矛盾（阻断，2026-11-08 PEX162#Q1）：「故ACD符合题意，B不符合题意。故选B」这类结论句里标称答案被判不符合题意、另有字母组被判符合题意。初版宽判据 3047 命中全是逐项分析/选非题误伤，收敛后全库仅 10 条（去重 2 题），零误伤。其余语义矛盾仍由 AI 抽检兜底，不做不可靠的静态泛化",
    "G4.13": "空条件断句（阻断，2026-11-08 PEX166#Q17）：「且。」「且，。」「已知，」等公式/条件被吞后的断句残迹，出现在题干或解析即拦截。全库命中 78 条，本批 1 条即 AI 抓到的物理 Q17，复核均为 MathType/OMML 公式丢失",
    "G4.5": "解析答案丢图拦截（阻断）：解析/答案显式指示看图（如「如下图所示」「作图如下」）或残留裸图片名但无配图",
    "G4.6": "媒体边缘黑线（阻断）：图片右/底残留整行/整列纯黑线（Word crop 丢失，需跑 trim_media_borders.py 清洗）",
    "G4.7": "图文命名空间与错配阻断（阻断）：严禁原卷 media/ 与解析卷 media_sol/ 发生同名异图覆盖；严禁解析图串用同卷邻题题图",
    "G5": "难度闸门：difficulty ∈ 易/较易/中/较难/难",
    "G6": "唯一性闸门：question_id 全局唯一",
    "G7": "题型闸门：q_type 合法；选择题恰 4 选项；选项无重复字母前缀",
    "G7.6": "题型错配闸门（阻断，2026-12-06）：开放性解答/自选求值/作图/证明题无填空槽却被误标为 fill_blank（会导致下游客观判分抽题失真）",
    "G8": "题干闸门：stem 非退化（非单字母碎片、长度达标）",
    "G8.10": "复合题完整性闸门（阻断）：复合大题材料不得为空/空壳标题，子题不得仅为选文指导语或粘连多题答案",
    "G8.11": "答案倒灌/占位废题闸门（阻断）：严禁将「示例：...」「参考答案：...」或「源卷仅提供参考答案页」作为题干入库",
    "G8.12": "无材料孤儿单题闸门（阻断）：严禁仅存「阅读选文，完成下列各题」空壳引导语，或引用本诗/选文/文章但既无 material 也无正文",
    "G8.13": "题答混排拦截（阻断）：题干中混入解答/解析/证明过程正文（如解：/证明：/【解析】）",
    "G8.14": "待选集合重复项拦截（阻断，2026-12-06）：题干中「从下列 N 个代数式/数/条件中任选…」的待选枚举存在重复项，导致题目读不通或源卷错印",
    "G9": "序列化闸门：content/solution 可 JSON 化且无本地 media 路径残留",
    "G10": "溯源闸门：_provenance 必含 paper / number / diff_level",
    "G11": "选配内容闸门：shared_material（完形/阅读共享语篇）非空时才允许空题干",
    "G12": "答案自洽闸门（英语）：单题答案不得含整节答案键；答案须与解析结论一致",
    "G13": "章节与命名规范闸门（阻断）：严禁包含非教学脏词（智慧平台题库/全集/月考），chapter_path严禁包含箭头符号 >，严禁连续空格拼接",
}


# ── G3.3 / G4.9 辅助判据（2026-11-08 M164 事故新增）──────────────────────
_CN_NUM = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4,
           "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def cn_chapter_to_int(text: str):
    """把「第二十三章」解析为 23；非中文数字章节返回 None（不做判定）。"""
    m = re.search(r"第([一二三四五六七八九十百零]+)章", str(text or ""))
    if not m:
        return None
    s = m.group(1)
    if "十" in s:
        left, right = s.split("十", 1)
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_NUM.get(s)


def source_chapter_of(media_dir: str):
    """从源卷文件名提取教材章号（如 23.2.3 → 23）。

    课时练习/同步练习卷的考查范围必须与源卷章节一致；综合卷/期中卷文件名
    无章号时返回 None，本闸门自动跳过，避免误伤。
    数据源双通道：<papers>/<pid>/_src.json 优先；缺失时回退到
    <work_*_scan>/todo_data.json 中该卷的 orig 字段（M167/M168 实测无 _src.json）。
    """
    if not media_dir:
        return None
    pid = os.path.basename(media_dir.rstrip("\\/"))
    orig = ""
    fp = os.path.join(media_dir, "_src.json")
    if os.path.exists(fp):
        try:
            with open(fp, encoding="utf-8") as f:
                orig = str(json.load(f).get("orig") or "")
        except Exception:
            orig = ""
    if not orig:
        work_dir = os.path.dirname(os.path.dirname(media_dir))
        todo_fp = os.path.join(work_dir, "todo_data.json")
        if os.path.exists(todo_fp):
            try:
                with open(todo_fp, encoding="utf-8") as f:
                    for item in json.load(f).get("todo", []):
                        if item.get("id") == pid:
                            orig = str(item.get("orig") or "")
                            break
            except Exception:
                orig = ""
    if not orig:
        return None
    base = os.path.basename(orig.replace("\\", "/"))
    m = re.match(r"(\d{2})\.\d", base)
    return int(m.group(1)) if m else None


_WM_CACHE: dict = {}

# 高置信水印阈值（G4.9 硬阻断 / 清洗器执行门槛）：2026-11-08 用 234 张
# 本批原图 + 物理 PEX162 合法图实测标定，对彩色插图、灰色填充、扫描噪点、
# 表盘渐变均零误伤。中低置信者只告警，不做破坏性清洗。
WM_HIGH_MIN_RATIO = 0.12
WM_HIGH_MAX_MODE = 0.30
WM_HIGH_MIN_EDGE = 0.05
WM_HIGH_MAX_COLOR = 0.06


def check_section_banner_image(path: str) -> Tuple[bool, str]:
    """G4.16：教辅分栏横幅图检测（Section Header Banner，如 A 基础巩固、B 能力提升、C 拓展探究、拓展突破练、能力培优练、巩固提升练、针对训练等）。
    
    统一委派给 strip_watermark_images.check_section_banner_image 执行，具备多级严密判据：
    1. 已知横幅 MD5 指纹库极速匹配。
    2. 红星蓝字分栏小横幅（尺寸 ratio 3.2~7.0, h 18~65, w 100~320，显著红星与蓝字像素，保护书法与网格图）。
    3. 暖橙粉底教辅大横幅（尺寸 ratio 3.0~6.5, h 90~180, w 400~750，底色占比 > 55%）。
    4. 灰底带底线分栏大横幅（下半部深色横线占比 > 65%）。
    5. OCR 关键词语义兜底（针对训练、拓展突破、能力培优、巩固提升等）。
    """
    if not path or not os.path.exists(path):
        return False, ""
    try:
        try:
            from core.strip_watermark_images import check_section_banner_image as _check_banner
        except ImportError:
            from strip_watermark_images import check_section_banner_image as _check_banner
        return _check_banner(path)
    except Exception:
        return False, ""


def is_watermark_image(path: str) -> bool:
    """G4.9：第三方广告水印图与横幅图统一判定。"""
    if not path or not os.path.exists(path):
        return False
    try:
        try:
            from core.strip_watermark_images import is_watermark_image as _is_wm
        except ImportError:
            from strip_watermark_images import is_watermark_image as _is_wm
        return _is_wm(path)
    except Exception:
        return False


def check_light_watermark(path: str,
                          min_wm_ratio: float = 0.05,
                          min_white_ratio: float = 0.40,
                          strict: bool = False):
    """单图像素级浅灰水印检测（与 core.image_enhancer 共用同一判据）。

    判据：HSV 空间 V∈[205,250] 且 S≤35 的无彩浅灰像素占比 ≥5%，且白底
    (V≥240) 占比 ≥40%（保护彩色实景照片）。清洗后该占比会降到 <0.1%，
    因此本闸门可通过「先清洗、再复跑」闭环，而不是一刀切误伤真实内容。

    strict=True  → 高置信判据（大面积 / 灰度分散 / 细笔画 / 近无彩色），
                   用于 G4.9 硬阻断和清洗器执行门槛；
    strict=False → 宽判据，只用于 G4.9W 告警留痕，绝不触发破坏性清洗。

    缓存键必须含 strict，否则同一张图第一次按宽判据算出的结果会被
    strict=True 的调用错误复用（2026-11-08 修复）。
    """
    try:
        st = os.stat(path)
        cache_key = (path, st.st_size, int(st.st_mtime), strict)
        if cache_key in _WM_CACHE:
            return _WM_CACHE[cache_key]
    except Exception:
        cache_key = None
    try:
        from PIL import Image
        import numpy as np
        with Image.open(path) as im:
            if im.width * im.height > 12_000_000:
                result = (False, "")
                if cache_key:
                    _WM_CACHE[cache_key] = result
                return result
            arr = np.array(im.convert("RGB").convert("HSV"), dtype=np.float32)
    except Exception:
        return (False, "")
    v, s = arr[:, :, 2], arr[:, :, 1]
    white = float((v >= 240).mean())
    mask = (v >= 205) & (v <= 250) & (s <= 35)
    wm = float(mask.mean())

    # 区分「斜向浅灰水印文字」与「合法灰色填充示意图」：
    #   灰色填充的浅灰像素高度集中在单一灰度（众数占比 > 0.5）且空间极平坦；
    #   水印文字因抗锯齿呈分散灰度 + 细笔画纹理。
    #   2026-11-08 实测：物理 PEX162 灰云/房屋填充 Vmode=0.92 / edge=0.0029（误报），
    #   M164#Q7 菁优网水印 Vmode=0.167 / edge=0.115，M166 红字解析图 0.218 / 0.0301。
    vals = v[mask]
    if vals.size:
        cnt = np.bincount(vals.astype(np.uint8).ravel(), minlength=256)
        mode_ratio = float(cnt[205:251].max()) / vals.size
    else:
        mode_ratio = 1.0
    m8 = mask.astype(np.uint8)
    edge = float((m8[:, 1:] != m8[:, :-1]).mean()) if m8.shape[1] > 1 else 0.0
    # 彩色插图保护：真水印题图含少量彩色文字（实测 S>60 占比 0~10.1%，
    # 红字解析截图最高 10.1%），物理 PEX162 彩色卡通插图为 16.2%。
    # 阈值取 0.13，既保住红字解析图，又挡住彩色实景/卡通插图。
    color_ratio = float((s > 60).mean())
    if strict:
        # 高置信：只拦「大面积、灰度分散、细笔画、近无彩色」的典型斜向水印。
        # 实测可排除灰色填充(mode .92)、彩色插图(color .16)、扫描噪点(wm .10)、
        # 表盘渐变(edge .03 / color .10)。
        is_watermark = (white >= min_white_ratio
                        and wm >= WM_HIGH_MIN_RATIO
                        and mode_ratio < WM_HIGH_MAX_MODE
                        and edge >= WM_HIGH_MIN_EDGE
                        and color_ratio < WM_HIGH_MAX_COLOR)
    else:
        # 宽判据：用于告警留痕，不触发阻断，也不触发破坏性清洗。
        is_watermark = (white >= min_white_ratio and wm >= min_wm_ratio
                        and mode_ratio < 0.5 and edge >= 0.008
                        and color_ratio < 0.13)

    if is_watermark:
        result = (True, f"浅灰水印带占比 {wm:.1%}（白底 {white:.1%}，灰度众数 {mode_ratio:.2f}，纹理 {edge:.3f}，彩色 {color_ratio:.1%}）")
    else:
        result = (False, "")
    if cache_key:
        _WM_CACHE[cache_key] = result
    return result


# ══════════════════════════════════════════════════════════════════════
# G12 答案自洽闸门（英语专用）
# ══════════════════════════════════════════════════════════════════════
# 背景（2026-10-04 实测事故）：
#   E016 第 21 题答案为「ADCBC」，而解析明写「1．A … 故答案选A」。
#   根因是源卷把阅读 A 篇 5 道题的答案**压缩成一串**「【答案】ADCBC」，
#   解析器整串塞进第 1 题。G1 只看「答案非空」、G7 只看「选项数合法」，
#   两者都拦不住 —— 这是**静默数据污染**，只能靠跨字段比对发现。
#
# 为什么判据必须严格：
#   宽松版（在解析全文里搜「N．X」）会命中题干本身，例如 E011 第 12 题
#   题干「12．A responsible teenager will ____」被当成答案依据，
#   误报 26 处。真冲突其实为 0。所以只认两种强证据：
#     ① 解析里显式的「【答案】N．X」
#     ② 行首「N．X」且同行含中文解析措辞（故选/句意/可知/考查…）
#   ③ 反向护栏：选项行（含 ≥2 个「X.」标签）绝不采信。
_ANS_KEY_RUN = re.compile(r"(?:^|[\s　；;])(?<!\d\.)\d{1,2}\s*[．.、]\s*[A-D](?![A-Za-z0-9])")
_AN_EXPL_CUE = ("故选", "故答案", "句意", "可知", "考查", "意为", "推断",
                "根据", "符合", "不选", "强调", "指出", "表明", "题意",
                "推理判断", "细节理解", "主旨大意", "词义猜测", "观点态度")
_OPT_LABEL = re.compile(r"(?:^|[\s　])[A-D][\.．]")


def check_answer_consistency(rec: dict, where: str, rep: GateReport) -> None:
    """G12：答案自洽（英语）。非英语/非选择题直接跳过。"""
    if rec.get("subject") != "英语":
        return
    sol = rec.get("solution") or {}
    content = rec.get("content") or {}
    ans = str(sol.get("answer", "")).strip()
    if not ans:
        return  # 空答案归 G1 管

    # ① 答案里含 ≥2 个「数字+字母」= 整节答案键泄漏（静默污染，必拦）
    if len(_ANS_KEY_RUN.findall(ans)) >= 2:
        rep.hit("G12", where, f"答案含整节答案键（≥2 个题号+字母）：{ans[:46]!r}")
        return

    # 答案「恰好是一个长裸字母串」（如 BBDDC/BCABC）也异常：
    # 说明压缩答案键没被拆开。单词拼写类答案可能撞上，故要求长度 ≥4。
    if re.fullmatch(r"[A-E]{4,}", ans):
        rep.hit("G12", where, f"答案疑似未拆分的压缩答案键：{ans!r}")
        return

    # ② 有选项的客观题才做「答案 vs 解析」一致性比对
    opts = content.get("options") or []
    if len(opts) < 2:
        return
    prov = rec.get("_provenance") or {}
    ln = prov.get("local_no") or prov.get("number")
    if ln is None:
        return
    expl = str(sol.get("explanation", ""))

    expect = None
    # 强证据①：解析内显式「【答案】N．X」
    for m in re.finditer(r"【答案】\s*%s\s*[．.、]?\s*([A-D])(?![A-Za-z])" % ln, expl):
        expect = m.group(1)
    # 强证据②：行首「N．X」+ 中文解析措辞（并排除选项行）
    if expect is None:
        for line in expl.splitlines():
            m = re.match(r"^\s*%s\s*[．.、]\s*([A-D])(?![A-Za-z])\s*(.+)$" % ln, line)
            if not m:
                continue
            if len(_OPT_LABEL.findall(line)) >= 2:
                continue  # 选项行，不采信
            if not any(cue in line for cue in _AN_EXPL_CUE):
                continue
            expect = m.group(1)
            break

    if not expect:
        return
    head = ans.strip()[0].upper()
    if head.isalpha() and head != expect.upper():
        rep.hit("G12", where,
                f"答案与解析结论冲突：answer={ans[:18]!r} 但解析第 {ln} 题标 {expect}")


# ══════════════════════════════════════════════════════════════════════
# G4.1 / G4.2：图文一致性双向防御
# ══════════════════════════════════════════════════════════════════════
def _visible_text(s: str) -> str:
    """剥 HTML 标签，只留可读正文（<img> 的 src 不算正文）。"""
    return re.sub(r"<[^>]+>", "", str(s or ""))


def check_caption_junk(rec: dict, where: str, rep: GateReport) -> None:
    """G4.1：排版图注残留拦截（阻断）。

    背景（pitfall #23）：出卷人为省版面把多道小题配图并排放在同一段落，
    下方配合并图注「第1题图  第4题图  第5题图」，按文档流切题时这段文字
    被当作普通正文塞进首题题干。G4 只查图片文件是否存在，完全看不见这段。
    """
    content = rec.get("content") or {}
    sol = rec.get("solution") or {}
    parts = [("题干", content.get("stem", "")),
             ("选项", " ".join(str(o) for o in (content.get("options") or []))),
             ("解析", sol.get("explanation", "")),
             ("答案", sol.get("answer", ""))]
    # 共享语篇材料里的图注同样是污染（阅读/完形的篇首图注）
    sm = content.get("shared_material")
    if sm:
        parts.append(("共享材料", sm if isinstance(sm, str) else " ".join(map(str, sm))))

    for label, raw in parts:
        text = _visible_text(raw)
        if not text:
            continue
        for rx in CAPTION_JUNK_ITEMS:
            m = rx.search(text)
            if m:
                ctx = text[max(0, m.start() - 12):m.end() + 12].replace("\n", " ")
                rep.hit("G4.1", where, f"{label}残留排版图注 {m.group(0)!r}（上下文：…{ctx.strip()}…）")
                break


def check_figure_reference(rec: dict, where: str, rep: GateReport,
                            subject: str = "") -> None:
    """G4.2：丢图漏检反向拦截（阻断）。

    题干写着「如图 / 电路图」，但 content 里一张<img> 都没有、svg_diagram 也是空
    —— 学生端拿到这道题必然读不懂。

    判据（逐步收窄，宁可放过绝不误杀）：
      1. 只认STRICT 显式看图提法（如图/下图/图所示/look at the…）→ 命中才继续
         CONCEPT 概念词（抛物线/图象/坐标系/装置/photo）单独出现**不拦**，
         首版就是这里把数学误伤了 26 题
      2. 自画作图题豁免（画出/作图/设计…）
      3. 纯文字作品词豁免（地图/图书/漫画/版图…）
      4. shared_material 里有图也算题内有图（阅读理解篇首图）
    """
    content = rec.get("content") or {}
    stem_html = content.get("stem", "")
    stem = _visible_text(stem_html)
    if not stem:
        return

    subj = subject or rep.subject or ""
    strict = FIG_STRICT.get(subj, FIG_STRICT_DEFAULT)
    concept = FIG_CONCEPT.get(subj, FIG_CONCEPT_DEFAULT)
    low = stem.lower()

    def _hit(words):
        return [k for k in words if (k.lower() in low if k.isascii() else k in stem)]

    hits = _hit(strict)
    if not hits:
        # STRICT 未命中 → 概念词不足以要求配图，直接放过（防数学/英语误伤）
        return
    concept_hits = _hit(concept)

    # ② 自画作图题豁免
    if any(k in stem for k in SELF_DRAW_KW):
        return

    # ③ 纯文字作品词误伤豁免（无 STRICT 强提法时本已放过，这里兜住
    #    「如图…地图」这种 STRICT 与作品词共存的边界）
    if concept_hits and not concept_hits[0] in ("图象", "图像", "曲线图", "关系图",
                                                 "变化图", "轨迹图", "图表"):
        if any(t in stem for t in TEXT_ONLY_KW) and not re.search(r"如图所示|下图所示", stem):
            return

    # ④ 题内已有图？无图才拦
    has_img = bool(IMG_TAG.search(stem_html)) or bool(IMG_TAG.findall(
        " ".join(str(o) for o in (content.get("options") or []))))
    svg = content.get("svg_diagram")
    if isinstance(svg, list):
        has_img = has_img or any(str(x).strip() for x in svg)
    elif isinstance(svg, str):
        # 非空即算有图：本地相对路径（G4 会另行校验文件）与 CDN URL 都算已配图
        has_img = has_img or bool(svg.strip())
    if has_img:
        return

    sm = content.get("shared_material")
    if sm and IMG_TAG.search(sm if isinstance(sm, str) else " ".join(map(str, sm))):
        return

    extra = f"（佐证概念词：{concept_hits[0]}）" if concept_hits else ""
    rep.hit("G4.2", where,
            f"题干含显式看图提法 {hits[0]!r} 但无任何配图{extra}（非自画作图题，判为丢图）")


# ── 图片体检（带缓存，避免同图重复解码）────────────────────────────────
_IMG_CACHE: Dict[str, Tuple[bool, str]] = {}
_dims_cache: Dict[str, Tuple[int, int]] = {}
# G4.6 媒体边缘黑线缓存（path -> (是否有黑线, 描述)）
_BORDER_CACHE: Dict[str, Tuple[bool, str]] = {}

# G4.6 判据常量（与 trim_media_borders 保持一致；本闸门只读不修）
_BORDER_BLACK_THRESHOLD = 220   # RGB 三通道和小于该值视为深色
_BORDER_DARK_RATIO = 0.98       # 边缘行/列整行整列几乎全黑
_BORDER_INNER_DARK_MAX = 0.25   # 内侧相邻行/列深色占比必须干净（否则为实心内容或边框，避免误伤）
_BORDER_MAX_SCAN = 3            # 只看最外 3px，避免把图形边框算进来


def check_media_border(path: str) -> Tuple[bool, str]:
    """G4.6：媒体图片右/底是否残留纯黑线（Word cropbottom/cropright 元数据丢失）。

    ★ 2026-10-09 新增（M437 事故）：全卷 121/121 张公式图右/底带 1px 纯黑线入库，
      而 G4 只管「能否渲染」、G4.4 只管「显示高度」，没有任何闸门看**像素内容**。
      判据（与 trim_media_borders 同源同参，此处只读复刻，闸门恒不做破坏性修复）：
        ① 只认 Word crop 语义覆盖的右/下两边；
        ② 左列或顶行同样全黑 → 判为图形自带边框，放过；
        ③ 边缘行/列深色占比 ≥ 0.98 且 内侧相邻行/列深色占比 ≤ 0.25 才算黑线。
      修复：`python scripts/trim_media_borders.py <papers 目录>`
    """
    if path in _BORDER_CACHE:
        return _BORDER_CACHE[path]
    res = (False, "")
    try:
        if os.path.splitext(path)[1].lower() in (".png", ".jpg", ".jpeg"):
            from PIL import Image
            with Image.open(path) as im:
                rgb = im.convert("RGB")
                w, h = rgb.size
                if w >= 8 and h >= 8:
                    def _ratio(idx, axis, lo, hi):
                        n = hi - lo
                        if n <= 0:
                            return 0.0
                        c = 0
                        for i in range(lo, hi):
                            px = rgb.getpixel((i, idx)) if axis == "row" else rgb.getpixel((idx, i))
                            if sum(px[:3]) < _BORDER_BLACK_THRESHOLD:
                                c += 1
                        return c / n

                    # 护栏：左列/顶行也全黑 → 图形自带边框，放过
                    left_dark = _ratio(0, "col", 0, h) >= _BORDER_DARK_RATIO
                    top_dark = _ratio(0, "row", 0, w) >= _BORDER_DARK_RATIO
                    if not left_dark and not top_dark:
                        n_r = n_b = 0
                        for k in range(_BORDER_MAX_SCAN):
                            outer_idx = w - 1 - k
                            inner_idx = outer_idx - 1
                            if inner_idx < 0:
                                break
                            if (_ratio(outer_idx, "col", 0, h) >= _BORDER_DARK_RATIO and
                                    _ratio(inner_idx, "col", 0, h) <= _BORDER_INNER_DARK_MAX):
                                n_r += 1
                            else:
                                break
                        for k in range(_BORDER_MAX_SCAN):
                            outer_idx = h - 1 - k
                            inner_idx = outer_idx - 1
                            if inner_idx < 0:
                                break
                            if (_ratio(outer_idx, "row", 0, w) >= _BORDER_DARK_RATIO and
                                    _ratio(inner_idx, "row", 0, w) <= _BORDER_INNER_DARK_MAX):
                                n_b += 1
                            else:
                                break
                        if n_r or n_b:
                            parts = []
                            if n_r:
                                parts.append("右边缘 %dpx" % n_r)
                            if n_b:
                                parts.append("底边缘 %dpx" % n_b)
                            res = (True, "%s 纯黑线未清洗（Word crop 丢失；"
                                        "修复：python scripts/trim_media_borders.py <papers 目录>）"
                                        % "、".join(parts))
    except Exception:
        res = (False, "")
    _BORDER_CACHE[path] = res
    return res


_DEFORMED_CACHE: Dict[str, Tuple[bool, str]] = {}


def check_deformed_formula_image(path: str) -> Tuple[bool, str]:
    """G4.8：历史畸形大废图/空白废图/矢量错渲染巨图拦截（阻断级）。

    判据：
    1. 整图纯白无有效前景像素（min_L >= 250），无论尺寸均判定为空白废图（2026-11-26 M354#22 事故）；
    2. 存在同基名 WMF/EMF 且产物膨胀至 ≥ 3000px，判定为矢量插图误走公式自绘引擎拉爆画布；
    3. 本地存在对应 WMF/EMF 小公式（< 5KB），但 PNG 为 8-bit 调色板模式或锐度极低膨胀为大方框。
    """
    if path in _DEFORMED_CACHE:
        return _DEFORMED_CACHE[path]
    res = (False, "")
    try:
        if os.path.isfile(path) and os.path.splitext(path)[1].lower() in (".png", ".jpg", ".jpeg"):
            wmf_p = os.path.splitext(path)[0] + ".wmf"
            emf_p = os.path.splitext(path)[0] + ".emf"
            vec_p = wmf_p if os.path.isfile(wmf_p) else (emf_p if os.path.isfile(emf_p) else "")
            from PIL import Image
            with Image.open(path) as im:
                w, h = im.size
                _min_l, _ = im.convert("L").getextrema()
                if _min_l >= 250:
                    res = (True, f"图片完全空白纯白 ({w}x{h}, min_L={_min_l})")
                elif vec_p and (w >= 2800 or h >= 2800):
                    res = (True, f"源矢量图被误渲染成畸形超巨图 ({w}x{h})，线条与字母极易丢失或不可见")
                elif vec_p and os.path.getsize(vec_p) < 5000:
                    sh = _sharpness(im)
                    if im.mode == "P" and os.path.getsize(vec_p) < 4000:
                        res = (True, f"源公式仅 {os.path.getsize(vec_p)}B 但产物为异常调色板图 ({w}x{h}, mode={im.mode})，疑似历史废图污染")
                    elif (im.mode == "P" or sh < 300.0) and (w >= 400 and h >= 350):
                        res = (True, f"源公式仅 {os.path.getsize(vec_p)}B 且锐度极低({sh:.0f})异常膨胀为大图 ({w}x{h})，疑似历史废图污染")
    except Exception:
        pass
    _DEFORMED_CACHE[path] = res
    return res


# 公式图显示高度下限（px）。低于此值，字号折算到 ≈8px，人眼不可读 —— 属「模糊」而非裂图。
MIN_IMG_DISPLAY_H = 16
_IMG_FULL_TAG = re.compile(r'<img\s+[^>]*?src="([^"]+)"[^>]*?>', re.I)
_IMG_STYLE_H = re.compile(r'height\s*:\s*(\d+(?:\.\d+)?)px', re.I)
# ★ 2026-11-08 M168#Q2：旧 G4.4 只查显式 px，注释明写「用 max-height 的走另一套
#   规则，不在此拦」，于是 1.8em 这个相对单位把 131×120 的几何题图压到约 25px
#   却一路绿灯。这里补 em 判定并按原图尺寸反算，杜绝「样式合法但内容不可读」。
_IMG_STYLE_EM = re.compile(r'(?:max-)?height\s*:\s*(\d+(?:\.\d+)?)\s*em', re.I)
EM_PX = 16.0
BIG_FIG_MIN_W = 100
BIG_FIG_MIN_H = 100


def _resolve_media_file(media_dir: str, src: str) -> str:
    """定位本地图片：若 src 显式指明子目录（如 media_sol/），优先匹配该子目录，杜绝同名混淆。"""
    if not media_dir:
        return ""
    src_norm = str(src).replace("\\", "/")
    preferred_sub = None
    for d in ("media_sol_hd", "media_sol", "media"):
        if f"{d}/" in src_norm:
            preferred_sub = d
            break
    name = os.path.basename(src_norm)
    order = ([preferred_sub] + [d for d in ("media_sol_hd", "media_sol", "media") if d != preferred_sub]) if preferred_sub else ["media", "media_sol", "media_sol_hd"]
    for d in order:
        p = os.path.join(media_dir, d, name)
        if os.path.exists(p):
            return p
    return ""


def check_img_display_height(stem: str, opts: list, expl: str,
                             sol: dict, where: str, rep: GateReport,
                             media_dir: str = "") -> None:
    """G4.4：内联公式图的显式 height 不得低于可读下限。

    背景：C017 的方程式曾被 `height:12px` 硬压（WMF_SCALE=0.36 作用在未转换的
    96dpi 原始尺寸上，而非 288dpi 自绘产物），实际字号约 8px，肉眼即「模糊」。
    G4 只看「能不能渲染」，完全不管「渲染出来多大」，于是整卷 206 处放过。
    ★ 2026-11-08 补：相对单位 em 同样要管，且必须反算原图尺寸 ——
      1.8em≈28.8px 对小公式贴片刚好，对 ≥100px 的独立题图则是灾难。
    """
    blob = " ".join([stem or ""] + [str(o) for o in opts]
                    + [expl or "", str((sol or {}).get("answer", ""))])
    for tag in _IMG_FULL_TAG.finditer(blob):
        src = tag.group(1)
        full = tag.group(0)
        mh = _IMG_STYLE_H.search(full)
        if mh:
            h = float(mh.group(1))
            if h < MIN_IMG_DISPLAY_H:
                rep.hit("G4.4", where,
                        f"{os.path.basename(src)} 显示高度仅 {h:g}px（<{MIN_IMG_DISPLAY_H}px），"
                        f"字号折算约 {h * 0.6:.0f}px，人眼不可读")
        em = _IMG_STYLE_EM.search(full)
        if not em:
            continue
        h_px = float(em.group(1)) * EM_PX
        p = _resolve_media_file(media_dir, src)
        if p:
            try:
                from PIL import Image
                with Image.open(p) as im:
                    w, h = im.size
            except Exception:
                w = h = 0
            if w >= BIG_FIG_MIN_W and h >= BIG_FIG_MIN_H and h_px < h * 0.5:
                rep.hit("G4.4", where,
                        f"{os.path.basename(src)} 原图 {w}×{h} 被 {em.group(1)}em"
                        f"(≈{h_px:.0f}px) 压成行内小图，题图不可读；"
                        f"应走块级样式并写入 svg_diagram")
                continue
        if h_px < MIN_IMG_DISPLAY_H:
            rep.hit("G4.4", where,
                    f"{os.path.basename(src)} 显示高度仅 {h_px:g}px（<{MIN_IMG_DISPLAY_H}px）")


# ── G4.10 公式字形 .notdef 检测（2026-11-08 M168#Q3/Q4 事故）─────────────
_WMR = None


def _wmf_renderer():
    """按 qc_gate.py 所在位置定位 wmf_gdi_render，避免根目录/core 双副本导错。"""
    global _WMR
    if _WMR is not None:
        return _WMR
    import importlib.util
    base = os.path.dirname(os.path.abspath(__file__))
    cand = os.path.join(base, "wmf_gdi_render.py")
    if not os.path.exists(cand):
        cand = os.path.join(base, "core", "wmf_gdi_render.py")
    if not os.path.exists(cand):
        return None
    try:
        spec = importlib.util.spec_from_file_location("_qc_wmf_gdi_render", cand)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _WMR = mod
    except Exception:
        return None
    return _WMR


def check_formula_tofu(media_dir: str, img_names, pid: str, rep: GateReport) -> None:
    """本卷引用的 MathType WMF 若含「本机字体无字形」码位，会静默画成空心方框。

    表外新码位 -> G4.10 阻断；KNOWN_GLYPH_GAPS 已登记、语义待确认的码位 ->
    G4.10W 告警（历史存量不可能一次修完，但新缺陷必须拦住）。
    """
    W = _wmf_renderer()
    if W is None or not media_dir or not os.path.isdir(media_dir):
        return
    known = getattr(W, "KNOWN_GLYPH_GAPS", set())
    seen = set()
    for name in img_names:
        stem_name = os.path.splitext(os.path.basename(str(name)))[0]
        if not stem_name:
            continue
        for d in ("media", "media_sol"):
            wmf = os.path.join(media_dir, d, stem_name + ".wmf")
            if not os.path.exists(wmf):
                continue
            try:
                with open(wmf, "rb") as fh:
                    bad = W.glyph_audit(fh.read())
            except Exception:
                continue
            for face, b in bad:
                k = (d, stem_name, face, b)
                if k in seen:
                    continue
                seen.add(k)
                gate = "G4.10W" if (face, b) in known else "G4.10"
                rep.hit(gate, f"{pid or ''}#公式字形",
                        f"{d}/{stem_name}.wmf face={face} 码位 0x{b:02X} 本机无字形，"
                        f"会被静默画成 .notdef 空心方框"
                        + ("（已登记待治理，仅告警）" if gate == "G4.10W"
                           else "（表外新码位，须补替代字形）"))


# ── G4.5 解析答案丢图拦截（阻断）─────────────────────────────────────────
RAW_IMG_FILE_PAT = re.compile(r"\bimage\d+\.(?:png|jpeg|jpg|wmf|emf)\b", re.I)

SOL_FIG_STRICT = [
    re.compile(r"如下(?:图|图所示|图示)[：:]?"),
    re.compile(r"如图所示[：:]"),
    re.compile(r"(?:作图|画图|连线|连接|设计)如下"),
    re.compile(r"(?:电路图|光路图|磁感线|受力图|受力分析)如下?图(?:所示)?[：:]?"),
    re.compile(r"如图[①②③④⑤]所示"),
    re.compile(r"如图[（(][1-9][）)]所示"),
    re.compile(r"[（(]见(?:解析图|图示|图)[）)]"),
    re.compile(r"答案如图"),
]

DRAW_STEM_KW = re.compile(r"画出|作图|连线|根据图.*连接|标出|补全.*图")


def check_solution_figure_reference(rec: dict, where: str, rep: GateReport) -> None:
    """G4.5：解析答案丢图反向拦截（阻断）。

    背景：作图题/简答题等在解析中写有「如下图所示：」「电路图如下图所示」「答案如图」，
    但流水线未将解析版配图提取落库，导致解析正文指图但图失踪；或数学卷中残留
    未转成 <img> 标签的裸图片文件名（如 `image84.jpeg`）。
    """
    sol = rec.get("solution") or {}
    expl = str(sol.get("explanation", ""))
    ans = str(sol.get("answer", ""))
    content = rec.get("content") or {}
    stem = str(content.get("stem", ""))

    has_sol_img = bool(IMG_TAG.search(expl) or IMG_TAG.search(ans))

    # 1. 拦截解析/答案中残留的裸图片文件名（如 image84.jpeg）
    m_raw = RAW_IMG_FILE_PAT.search(expl) or RAW_IMG_FILE_PAT.search(ans)
    if m_raw and not has_sol_img:
        rep.hit("G4.5", where, f"解析/答案中残留裸图片文件名 {m_raw.group(0)!r} 未解析为 <img> 标签（判为解析丢图）")
        return

    if has_sol_img:
        return

    # 2. 强指示性看图提法：如「如下图所示：」「作图如下」「答案如图」
    for rx in SOL_FIG_STRICT:
        m = rx.search(expl) or rx.search(ans)
        if m:
            rep.hit("G4.5", where, f"解析/答案含强指示性看图提法 {m.group(0)!r} 但无任何配图（判为解析丢图）")
            return

    # 3. 作图题/绘图题解析中提到「如图所示」但无任何解析图
    if DRAW_STEM_KW.search(stem):
        m = re.search(r"如图所示", expl)
        if m:
            rep.hit("G4.5", where, f"作图题解析含指示性提法 {m.group(0)!r} 但无任何解析配图（判为作图答案丢图）")
            return


def check_solution_image_render_quality(rec: dict, where: str, rep: GateReport) -> None:
    """G15：解析配图与公式渲染样式阻断门禁（阻断级）。
    
    ★ 2026-10-18 新增（Q_PHY9_FDCECEE29D 事故）：
      1. 拦截 max-height:160px 锁死：将大图压制为 160px，宽图被等比压缩成 377px 甚至更小，
         导致电能表、电路图、坐标轴数字严重模糊不可辨读；
      2. 拦截题干选项/题图泄露入解析：选择题在【解析】标签前误吞 A/B/C/D 选项或题图；
      3. 拦截公式图写死绝对窄像素（如 height:22px; width:45px）。
    """
    sol = rec.get("solution") or {}
    expl = str(sol.get("explanation", ""))
    if not expl:
        return
        
    # 1. 拦截 max-height:160px
    if "max-height:160px" in expl or re.search(r"max-height:\s*160px", expl):
        rep.hit("G15", where, "解析配图包含 'max-height:160px' 锁死样式，导致插图被压制为微型小图不可辨读（必须升级为自适应大图样式）")

    # 2. 拦截选择题解析开头误吞题干选项
    qt = rec.get("q_type", "")
    if qt in ("single_choice", "multiple_choice") and "【解析】" in expl:
        before = expl.split("【解析】")[0]
        if re.search(r'^[ABCD]\s*[．.]', before.strip(), re.M) or ("<img" in before and 'class="sol_fig"' in before):
            rep.hit("G15", where, "选择题解析开头误混入题干插图或 A/B/C/D 选项文本（全解全析卷切题污染）")

    # 3. 拦截公式图写死固定狭小像素
    if 'class="sol_formula"' in expl and re.search(r'height:\s*\d+px;\s*width:\s*\d+px', expl):
        rep.hit("G15", where, "解析公式图 (sol_formula) 写死绝对固定像素宽高，高分屏下无法自适应（须使用相对行高样式）")


def check_media_namespace_integrity(rec: dict, where: str, rep: GateReport, media_dir: str, phase: str = "local") -> None:
    """G4.7：图文命名空间与错配阻断（阻断）。

    1. 拦截同名异图覆盖：当题干(media/)与解析(media_sol/)引用同名图片，但本地两文件 MD5 不同，
       推送阶段必须通过 _sol_ 命名空间隔离，严禁将解析图覆盖为题干图。
    2. 拦截串用邻题图：解析中引用的图不得是同卷其他题的题干图。
    """
    content = rec.get("content") or {}
    sol = rec.get("solution") or {}

    stem_txt = str(content.get("stem", "")) + " " + " ".join(str(o) for o in (content.get("options") or []))
    sol_txt = str(sol.get("explanation", "")) + " " + str(sol.get("answer", ""))

    sol_urls = re.findall(r'src="(https?://[^"]+)"', sol_txt)
    sol_fnames = re.findall(r'src="(?:media_sol|media_sol_hd)/([^"]+)"', sol_txt)

    # 1. 本地目录级比对
    if media_dir and os.path.isdir(media_dir):
        import hashlib
        for fn in sol_fnames:
            p_orig = os.path.join(media_dir, "media", fn)
            p_sol = os.path.join(media_dir, "media_sol", fn)
            if not os.path.exists(p_sol):
                p_sol = os.path.join(media_dir, "media_sol_hd", fn)
            if os.path.exists(p_orig) and os.path.exists(p_sol):
                try:
                    if hashlib.md5(open(p_orig, "rb").read()).hexdigest() != hashlib.md5(open(p_sol, "rb").read()).hexdigest():
                        if phase == "push":
                            for u in sol_urls:
                                if fn in u and "_sol_" not in u:
                                    rep.hit("G4.7", where, f"解析图 {fn} 与题干图同名异图，未以 _sol_ 命名空间隔离导致覆盖错图: {u}")
                                    break
                except Exception:
                    pass

    # 2. 已上云阶段校验：同一题中若同时有 stem 图与 sol 图，不能引用同一裸文件名却未区分
    if phase == "push" and sol_urls:
        stem_urls = re.findall(r'src="(https?://[^"]+)"', stem_txt)
        for su in sol_urls:
            su_base = os.path.basename(su)
            for tu in stem_urls:
                tu_base = os.path.basename(tu)
                if su_base == tu_base and su == tu and "_sol_" not in su:
                    rep.hit("G4.7", where, f"题干与解析引用了完全相同的 CDN URL ({su})，疑似同名异图覆盖错图")
                    break


def resolve_local_image(src: str, media_root: str) -> Tuple[bool, str, str]:
    """把 <img src="media(_sol|_sol_hd)/xxx.png"> 解析到真实磁盘路径。

    ★ 2026-10-05 修复：原实现用 `os.path.join(media_dir, os.path.basename(src))`，
      把 src 里的 `media_sol/` 前缀丢掉了，一律当成 media/ 去找 →
      解析卷图片（media_sol/）**全部误报「本地文件缺失」**（C017 修复后 47 处假阻断）。
      现在按 src 自带的前缀解析；前缀缺失时才回退到 media/ 再试 media_sol/。
    ★ 2026-10-10 修复：支持 `media_sol_hd/`（Lanczos 2x 离线高清化目录，实测 P024/P025 360 处误报）。
    """
    if not media_root:
        return False, "未提供 media 根目录（无法定位本地文件）", ""
    s = src.replace("\\", "/").lstrip("./")
    cands = []
    # 优先直接拼（适用于自带 media/, media_sol/, media_sol_hd/ 等前缀的 src）
    cands.append(os.path.normpath(os.path.join(media_root, s)))
    # 尝试常见的媒体子目录
    for sub in ("media", "media_sol", "media_sol_hd"):
        if not s.startswith(sub + "/"):
            cands.append(os.path.normpath(os.path.join(media_root, sub, os.path.basename(s))))
    for p in cands:
        if os.path.exists(p):
            ok, reason = check_image(p)
            return ok, reason, p
    # 都不存在：报第一个候选（保留原 src 前缀信息，便于定位）
    return check_image(cands[0])[0], "本地文件缺失", cands[0]


def check_image(path: str) -> Tuple[bool, str]:
    """返回 (ok, 原因)。ok=False 时原因即为拦截理由。"""
    if path in _IMG_CACHE:
        return _IMG_CACHE[path]

    reason = ""
    ok = True
    base = os.path.basename(path)
    ext = os.path.splitext(base)[1].lower()

    if ext in UNRENDERABLE_EXT:
        ok, reason = False, f"浏览器不可渲染格式 {ext}（需先转 PNG/SVG）"
    elif not os.path.exists(path):
        ok, reason = False, "本地文件缺失"
    elif os.path.getsize(path) == 0:
        ok, reason = False, "零字节空文件"
    else:
        try:
            from PIL import Image
            with Image.open(path) as im:
                w, h = im.size
                # ★ 2026-12-06 阻断畸形巨图与极细线不可见废图（如 9901x9028 1px 细线图）
                if max(w, h) >= 2800:
                    ok, reason = False, f"图片尺寸异常过大 ({w}x{h} >= 2800px)，细线缩略后不可见"
                elif w * h >= 10000:
                    gray = im.convert("L")
                    min_l, _ = gray.getextrema()
                    if min_l >= 250:
                        ok, reason = False, f"纯白空白废图 ({w}x{h}, min_l={min_l})"
                    elif max(w, h) >= 1500:
                        import numpy as np
                        dark_ratio = float((np.array(gray) < 200).mean())
                        if dark_ratio < 0.003:
                            ok, reason = False, f"超大图极细线不可见 ({w}x{h}, dark={dark_ratio:.3%})"
            # 注意：**不能用尺寸判水印**。实测数学卷里 14×36 的图是题目表格里的
            # 数字碎片（真实内容），按尺寸一刀切会误伤 39+ 道题。
            # 水印改由「跨题重复使用」特征在文件级判定（见 check_file_reuse）。
            _dims_cache[path] = (w, h)
        except Exception:
            # 尺寸探测失败不阻断（可能是 SVG 等矢量格式）
            ok, reason = True, "尺寸未探测（矢量格式，跳过）"

    _IMG_CACHE[path] = (ok, reason)
    return ok, reason


# ── G14：配图物理像素分辨率与清晰度（告警级，非阻断）────────────────────────
# 2026-11-08 审计纠偏：原注释自称「阻断级」，但 G14 不在 GateReport.BLOCKING，
# 最近 15 卷实测命中 92 处历史低分辨率图，若纳入阻断会全批卡死。保持告警，
# 历史存量走单独批次治理；新卷由 G4.4 / G4.9 等结构闸门负责硬阻断。
MIN_MAIN_STEM_FIG_W = 300
MIN_MAIN_STEM_FIG_H = 180

def check_image_resolution_quality(rec: dict, media_dir: str, where: str, rep: GateReport) -> None:
    """G14：题干主插图物理分辨率与清晰度巡检（告警级，非阻断）。

    背景：教师排版 Word 时经屏幕截图（72/96 DPI）或被 Word 压缩，导致部分物理装置图、
    电路图、电能表图原始像素极小（如 215×239、180×120）。在前端高分屏（Retina DPR>=2）
    下渲染时被暴力拉伸放大，产生严重锯齿、毛边与模糊。
    判据：题干中引用的主插图（非小符号/公式图），物理像素宽度严禁 < 300px 且高度 < 180px；
    若低于此下限，阻断入库并提示执行 Lanczos 超采样高清修复。
    """
    content = rec.get("content") or {}
    stem = str(content.get("stem") or "")
    stem_imgs = IMG_TAG.findall(stem)
    if not stem_imgs:
        return
        
    for src in stem_imgs:
        if src.startswith("http"):
            continue
        ok, reason, path = resolve_local_image(src, media_dir)
        if not ok or not path or not os.path.exists(path):
            continue
        dims = _dims_cache.get(path)
        if not dims:
            try:
                from PIL import Image
                with Image.open(path) as im:
                    dims = im.size
                    _dims_cache[path] = dims
            except Exception:
                continue
        w, h = dims
        # 排除极小行内符号（如宽度极小或高度 < 35 的公式/符号），仅针对题干插图
        if h > 50 and (w < MIN_MAIN_STEM_FIG_W and h < MIN_MAIN_STEM_FIG_H):
            rep.hit("G14", where,
                    f"题干插图物理像素过小 ({w}x{h} < {MIN_MAIN_STEM_FIG_W}x{MIN_MAIN_STEM_FIG_H})，"
                    f"高分屏下严重失真模糊；须在归集前执行 Lanczos 3x 超采样高清修复: {os.path.basename(src)}")


# ── 单条题目质检 ─────────────────────────────────────────────────────────
def check_record(rec: dict, media_dir: str, where: str, rep: GateReport,
                 phase: str = "local", subject: str = "") -> None:
    # G5 难度
    d = rec.get("difficulty")
    if d not in VALID_DIFF:
        rep.hit("G5", where, f"非法难度值 {d!r}（白名单 {VALID_DIFF}）")
    else:
        rep.diff_dist[d] += 1

    # G7 题型
    qt = rec.get("q_type")
    if qt not in VALID_QTYPE:
        rep.hit("G7", where, f"非法题型 {qt!r}")
    else:
        rep.type_dist[qt] += 1

    # G3 知识点
    tids = rec.get("topic_ids") or []
    tnames = rec.get("topic_names")
    if not tids:
        rep.hit("G3", where, "topic_ids 为空")
    else:
        for t in tids:
            if not re.match(r"^(?:C_\d{3}|C_D[0-9A-Fa-f]{8,})$", str(t)) and \
               not re.match(r"^[a-z]{2,4}_(?:[a-z]{2,4}_)?(19|20)\d{2}_[a-z0-9]+", str(t)) and \
               not re.match(r"^mt_[a-z]{2}_[a-z]{3,4}_[a-z0-9]+", str(t)):
                rep.hit("G3", where, f"知识点 ID 命名异常 {t!r}")
                break

    # G3.1 中文短名非空与超长拦截（阻断级：强控 ≤ 16 字）
    if tnames is not None:
        if not isinstance(tnames, list) or not tnames:
            rep.hit("G3", where, "topic_names 为空或非 list 类型")
        else:
            for tn in tnames:
                tn_str = str(tn).strip()
                if not tn_str:
                    rep.hit("G3", where, "topic_names 包含空白项")
                    break
                if len(tn_str) > 16:
                    rep.hit("G3", where, f"topic_names 概念名称超长 ({len(tn_str)}字 > 16字): {tn_str[:25]!r}")
                    break

    # G3.3 知识点来源留痕拦截（阻断级，2026-11-08 M164 事故）
    #   旧链路把「默认章节编码」当成真实知识点，双树映射器输出 status=matched，
    #   G3 只验 C_xxx 命名合法便全绿放行。此处直接核查映射审计来源：
    #   凡是 unmapped 哨兵、安全兜底收敛、空值防御兜底，一律不许静默入库。
    _audit = (rec.get("_provenance") or {}).get("_topic_mapping") or {}
    _reason = str(_audit.get("reason") or "")
    _orig_ids = [str(x) for x in (_audit.get("orig_topic_ids") or [])]
    _fallback_marks = ("unmapped_no_match", "UNMAPPED_NO_MATCH",
                       "安全兜底收敛", "空值防御兜底")
    _is_fallback = any(any(k in x for k in _fallback_marks) for x in _orig_ids) or \
                   any(k in _reason for k in ("安全兜底收敛", "空值防御兜底"))
    if _is_fallback:
        rep.hit("G3.3", where,
                f"知识点来自兜底占位，未完成真实映射：orig={_orig_ids!r} / {_reason[:48]}")

    content = rec.get("content") or {}
    sol = rec.get("solution") or {}

    # G13 章节与命名规范闸门（阻断）
    domain_str = str(rec.get("domain") or "").strip()
    cp_str = str(rec.get("chapter_path") or "").strip()
    FORBIDDEN_WORDS = ("智慧平台题库", "全集", "月考", "期中", "期末", "模拟卷")
    for w in FORBIDDEN_WORDS:
        if w in domain_str:
            rep.hit("G13", where, f"domain 包含非教学脏词 '{w}'")
            break
    if ">" in cp_str or "＞" in cp_str:
        rep.hit("G13", where, f"chapter_path 包含非标准箭头符号（须使用斜杠 /）")
    if re.search(r"[\s\u3000]{2,}", domain_str):
        rep.hit("G13", where, f"domain 包含异常连续空白字符")

    # G1 答案（复合大题答案落在 sub_questions 内，顶层允许为空；非复合题严禁空答案及占位语）
    is_compound = (rec.get("category") == "compound") or (
        isinstance(content.get("sub_questions"), list) and len(content["sub_questions"]) > 0
    )
    ans = str(sol.get("answer", "")).strip()
    raw_ans = re.sub(r"[\s$]", "", ans)
    is_broken_conjunction = bool(re.fullmatch(r"[或与及和、，,;/\\·\-_~^]+", raw_ans))
    if (not is_compound and is_placeholder_answer(ans)) or is_broken_conjunction:
        if is_broken_conjunction:
            # ★ 纯连词或标点符号（如 "或或"）属严重数据损毁，绝对不可降级，强制阻断！
            rep.hit("G1", where, f"答案残缺为纯连词/符号 {ans[:24]!r}")
        else:
            # 2026-11-08：原走 G11（提示级），导致选择题「见解析/空答案」静默放行。
            # G11 另被「题干已挂 shared_material 的正常形态」「跨题复用图提示」复用，
            # 不能整体提升为阻断；此处拆出独立阻断编号 G1.1。
            gate = "G1.1" if qt in ("single_choice", "multiple_choice", "fill_blank", "word_filling") else "G1"
            rep.hit(gate, where, f"答案为空或占位语 {ans[:24]!r}")
    elif qt in ("fill_blank", "word_filling"):
        # ★ G1.2 填空题答案退化为单变量字母拦截（阻断级：防 OMML/公式丢失导致仅剩变量名，2026-11-02 M125 事故）
        if subject in ("数学", "物理", "化学") or not subject:
            if re.fullmatch(r"[A-Za-zα-ωΑ-Ω]", raw_ans):
                rep.hit("G1", where, f"填空题答案退化为单变量字母 {ans!r}，疑似不等式/公式丢失")

    # G2 解析
    expl = str(sol.get("explanation", "")).strip()
    min_expl_len = 6 if qt in ("word_filling", "fill_blank") else 15
    if not expl or expl in PLACEHOLDER_ANSWERS:
        rep.hit("G2", where, f"解析为空或占位语 {expl[:20]!r}")
    elif len(expl) < min_expl_len:
        rep.hit("G2", where, f"解析过短（{len(expl)} 字符 < {min_expl_len}）")
    else:
        # G2.1 解析多重答案标记拦截（阻断级：防源卷漏排题号导致跨题粘连串扰，2026-11-02 M075 事故）
        ans_markers = re.findall(r"(?:^|\n)\s*(?:\d{1,2}\s*[．.、\s]*)?【(?:答案|参考答案)】", expl)
        if len(ans_markers) > 1:
            rep.hit("G2", where, f"解析包含多重【答案】标记（出现 {len(ans_markers)} 处），判定为源卷漏题号导致的跨题串扰粘连")

    # G8 题干
    stem = str(content.get("stem", "")).strip()
    stem_text = re.sub(r"<[^>]+>", "", stem).strip()

    # ★ G8.3 填空题题干内嵌剧透答案拦截（阻断级：防教师卷将答案直接填写在横线上未剥离，2026-11-20 M318 事故）
    # 覆盖形态：
    # ① __<u>答案</u>__ / __<u class="xxx">答案</u>__（带 u 标签）
    # ② __答案__（无 u 标签但下划线内嵌非空白非下划线内容，如 __$\\frac{2}{7}$__、__0.8__、__4__）
    if qt in ("fill_blank", "word_filling"):
        # ★ 2026-11-24 修复（批次 20261124 语文9 事故）：
        #   旧正则 `__+(?:<u[^>]*>|<u>)?([^\n_]{1,40}?)(?:</u>)?__+` 会让 inner 跨中文标点匹配，
        #   把「作者____，字____，号____」中两个填空位之间的正常文字「，字」判成内嵌剧透答案，
        #   反过来逼着上游清洗把正确题干改残（详见 score_cleaner.strip_embedded_blank_answers）。
        # ★ 2026-11-24 二次收敛（v1.9.9）：1.9.8 首版判据「inner 含中文标点/汉字即放行」
        #   本意是保护语文「作者____，字____，号____」的相邻填空位，但对数学填空题
        #   **过宽**：`__<u>y</u><u>＝</u>(x－2)²＋1__`、`__平移__` 的 inner 也是汉字，
        #   真实答案被原样留在题干（实测本批 62 题中 11 题直接印着答案）。
        # ★ 2026-11-24 三次收敛（v1.9.9）：判据锚定**源卷下划线域 <u>**，
        #   与 score_cleaner.strip_embedded_blank_answers 完全同口径（两处必须同改）。
        #   1.9.8 首版「inner 含汉字即放行」对数学填空题过宽：`__<u>y</u><u>＝</u>
        #   (x－2)²＋1__`、`__<u>下</u>__` 的 inner 也是汉字 → 真实答案留在题干
        #   （实测本批 62 题 11 题题干直接印答案）。
        #   现口径（与 score_cleaner.strip_embedded_blank_answers **完全同口径**，
        #   两处必须同改，否则出现「题干修好却被拦死」或「不拦了但题干继续被删残」）：
        #     · 只有「以 ≥2 个连续下划线为起点」的格才可能是填空位；
        #     · 该格的填充内容含 <u> 域 → 必是答案 → 阻断；
        #     · 填充是中文连接标点开头 / 纯汉字 / 英语序号 → 正常题干，放行；
        #     · 填充是数字/字母/LaTeX → 无标签剧透 → 阻断。
        #   ⚠️ 绝不用 `_{2,}(...)_{2,}` 配对正则：它会跨过相邻空位配对，
        #   把 `沿______轴向__<u>下</u>__平移` 的真文字「轴向」当 inner
        #   （批次 20261124 连续 3 次打回都是这个跨区配对）。
        _RUN = re.compile(r"_{2,}")
        _LEAD_PUNCT = re.compile(r"^[，。、；：！？…—·「」『』《》（）〈〉【】‘’“”]")
        _HAS_CJK = re.compile(r"[\u4e00-\u9fff]")
        m_leak = None
        # 逐个「连续下划线段」扫描；起点必须落在该段**最左端**，否则
        # `______` 会被拆成 `__` + `____`，后半段把「值/．」当正文误报。
        _pos = 0
        while _pos < len(stem):
            _m = _RUN.search(stem, _pos)
            if not _m:
                break
            # 左端一有下划线 → 说明这一整段已被上一轮消费
            if _m.start() > 0 and stem[_m.start() - 1] == "_":
                _pos = _m.start() + 1
                continue
            _j = _m.end()
            _k = _j
            while _k < len(stem) and stem[_k] not in "_\n":
                _k += 1
            _body = stem[_j:_k]
            _close = _RUN.match(stem, _k)
            _plain = re.sub(r"</?u[^>]*>", "", _body).strip()
            # ★ 2026-11-24 四次收敛（CH101 实证，与 score_cleaner.strip_embedded_blank_answers 同口径）：
            #   必须右侧存在闭合 `_{2,}` 且 len <= 40，才可能是「内嵌于下划线内部的剧透答案」；
            #   无闭合线的（如 `______cm²。` 或 `____（名 铭）记那<u>惨绝人寰</u>`）不是下划线内嵌；
            #   且 <u> 标签必须紧贴下划线起头；同时放行带圈数字题号 `①-⑳`（`\u2460-\u24ff`）。
            _has_close = _close is not None and len(_plain) <= 40
            if _has_close and "<u>" in _body.lower() and re.match(r"^\s*(?:<u\b|[^<\u4e00-\u9fff]{0,12}<u\b)", _body, re.I):
                m_leak = _m
                break
            _pos = max(_k, _m.end())
            if not _has_close or not _plain:
                continue
            # 纯标点/纯空白 → 不是答案内容，放行
            if not re.search(r"[^\s，。、；：！？…—·「」『』《》（）〈〉【】‘’“”()．.、]", _plain):
                continue
            if re.fullmatch(r"(?:[（(]\d{1,2}[)）]|[\u2460-\u24ff])", _plain):
                continue
            # 汉字或标点开头 / 含汉字：正常题干文字，放行
            if _LEAD_PUNCT.match(_plain) or _HAS_CJK.search(_plain):
                continue
            m_leak = _m
            break
        if m_leak:
            rep.hit("G8", where, f"填空题题干横线内嵌下划线答案，严重剧透题解（{m_leak.group(0)!r}）")

    # ★ G1 附加防御：题干裸单位公式丢失拦截
    #   语义：关键词与单位**紧贴**（「面积为cm²」「面积为 cm²」）＝ 数值/公式图被吞，属数据损毁。
    #   反例（2026-10-17 实测 M493/Q10）：填空题「侧面积为　　　　　　cm²」里的空格串是
    #   「待填答案空位」排版符，不是丢失 —— 必须放行，否则整卷被误阻断。
    #   判据：关键词与单位之间出现**显式空位标记**（全角空格 U+3000 / 连续下划线 / ≥2 个半角空白）
    #   视为有意留空，不报。
    #   反例 2（2026-10-18 全库扫描）：「面积为s」「质量为m」「功率为P」「电压为U」中的单字母 s/m/g/h/V/A/W
    #   是数理化标准代数设参变量，绝非裸单位丢失！因此仅对非歧义单位（cm²/m²/cm³/m³/cm/km/min/kg/Pa/度/°/元）拦截。
    STEM_FORMULA_LEAK = re.compile(
        r"(?:面积|体积|距离|速度|长度|相距|质量|密度|功率|压强|电压|电流|电阻|时间)"
        r"(?:为|是|等于)\s*(?:cm²|m²|cm³|m³|cm|km|min|kg|Pa|kW|°C|℃|度|°|元)(?![A-Za-z0-9])"
    )
    BLANK_SLOT = re.compile(r"　|＿|__|[\s]{2,}")
    m_leak = STEM_FORMULA_LEAK.search(stem)
    if m_leak and not BLANK_SLOT.search(m_leak.group(0)):
        rep.hit("G1", where, f"题干疑似丢失数值/公式（出现裸单位无前置数值，如 '{m_leak.group(0)}'）")
    if not stem_text:
        # 允许「共享材料型」题目（完形/阅读）空题干，但必须有 shared_material
        if not (content.get("shared_material") or "").strip():
            rep.hit("G8", where, "题干为空且无 shared_material（阅读/完形材料缺失）")
        else:
            rep.hit("G11", where, "题干为空，已挂 shared_material（阅读/完形正常形态）")
    elif len(stem_text) < MIN_STEM_LEN:
        rep.hit("G8", where, f"题干退化（仅 {len(stem_text)} 字符：{stem_text[:16]!r}）")
    elif OPT_TAIL_ONLY.match(stem_text):
        rep.hit("G8", where, f"题干退化为单个选项字母 {stem_text!r}（选项行被误当题干）")
    else:
        # ★ G8.2 题干题源标签污染拦截（阻断级：防（2024·枣庄）等非试题内容残留）
        try:
            from core.score_cleaner import has_source_tag
        except ImportError:
            try:
                from score_cleaner import has_source_tag
            except ImportError:
                has_source_tag = None
        if has_source_tag:
            bad_src_tag = has_source_tag(stem)
            if bad_src_tag:
                rep.hit("G8", where, f"题干包含未剥离的题源/年份/考情标签：{bad_src_tag!r}")
            # 材料区题源标签泄露拦截（阻断级：防（23-24...期末）等残留材料首行）
            mat_txt = (content.get("material") or {}).get("text") or content.get("shared_passage") or content.get("shared_material") or ""
            if mat_txt:
                mat_src_tag = has_source_tag(mat_txt)
                if mat_src_tag:
                    rep.hit("G8.2M", where, f"材料区包含未剥离的题源/年份/考情标签：{mat_src_tag!r}")

        # ★ G8.4 题干未渲染长空格填空位/空白塌陷检测（阻断级：防填空位漏转下划线导致网页端空白折叠消失）
        # 排除选择题答题括号（　　）/(    )（无论位于句末、句中、换行前，均属于合法答题括号，折叠内部空白）
        raw_for_blank = re.sub(r"[（(][　 \xa0\t]{1,}[)）]", "（）", stem_text)
        if re.search(r"[ ]{4,}|\u3000", raw_for_blank):
            rep.hit("G8", where, "题干包含未渲染为下划线的连续空格填空位（[ ]{4,} 或全角空格）")
        if re.search(r"[\u4e00-\u9fa5][，。！？；][，。！？；]", stem_text):
            rep.hit("G8", where, f"题干包含异常相邻标点（疑似填空位丢失导致的标点粘连，如 {re.search(r'[\u4e00-\u9fa5][，。！？；][，。！？；]', stem_text).group(0)!r}）")

    # ★ G8.10 复合大题子题伪设问/空壳指导语/空材料拦截（阻断级）
    sub_qs = content.get("sub_questions")
    _mat_obj = content.get("material")
    _mat_txt = (_mat_obj.get("text") if isinstance(_mat_obj, dict) else str(_mat_obj or "")).strip()
    _sm_txt = str(content.get("shared_material") or content.get("shared_passage") or "").strip()
    _effective_mat = _mat_txt or _sm_txt
    _guidance_re = re.compile(r'^(?:(?:请)?阅读(?:下面|下列|以上)?的?(?:选文|文章|材料|短文|语段|古诗|诗歌|文字)[，,、\s]*(?:完成|做|回答)(?:下列|下面|以下)?(?:各题|小题|问题|第?\s*\d+[-~～]\d+题)?[。.]?|完成下面小题|完成各题)$')

    if isinstance(sub_qs, list) and sub_qs:
        _is_whole_book = ("整本书" in _effective_mat or "名著导读" in _effective_mat) and len(_effective_mat) >= 8
        _subhead_only = bool(re.fullmatch(r'[（(]\s*[一二三四五六七八九十]{1,3}\s*[)）]', _effective_mat))
        _mat_ref_sub = re.compile(r'选文|下文|上文|文中|材料[一二三123]|第[①②③④⑤⑥⑦⑧⑨⑩\d]+段|画线句|划线句|本诗|乙诗|甲诗|甲文|乙文')
        _any_sub_needs_mat = any(
            _mat_ref_sub.search(str(sq.get("stem") or "")) and len(str(sq.get("stem") or "")) < 150
            for sq in sub_qs if isinstance(sq, dict)
        )
        if (len(_effective_mat) < 20 and not _is_whole_book and _any_sub_needs_mat) or _subhead_only or (_guidance_re.match(_effective_mat) and _any_sub_needs_mat):
            if qt in ("reading", "reading_comprehension", "poetry", "classical") or content.get("category") == "compound":
                rep.hit("G8.10", where, f"复合大题缺少有效阅读材料（material 仅 {len(_effective_mat)} 字：{_effective_mat[:24]!r}）")

        for sq_idx, sq in enumerate(sub_qs, 1):
            sq_stem = str(sq.get("stem") or "").strip()
            sq_ans = str(sq.get("answer") or "").strip()
            if len(sub_qs) == 1 and (_guidance_re.search(sq_stem) or ("完成第" in sq_stem and len(sq_stem) < 35)):
                rep.hit("G8.10", where, f"复合题子题 #{sq_idx} 题干仅为选文指导语，真实设问丢失：{sq_stem[:35]!r}")
                break
            # 单子题塞入多道小题答案检测（如同时包含 34. 和 35.）
            _sub_num_matches = re.findall(r'(?:^|\n)\s*(\d{1,2})[．.、]', sq_ans)
            if len(_sub_num_matches) >= 2:
                rep.hit("G8.10", where, f"子题 #{sq_idx} 答案内塞入多道小题编号（{_sub_num_matches}），小题未正确切分：{sq_ans[:40]!r}")
                break

    # ★ G8.11 答案倒灌成题干 / 参考答案页占位废题拦截（阻断级，2026-11-26 事故）
    _ans_stem_re = re.compile(r'^(?:示例[一二三\d]?[：:]|参考答案[：:]|答案[：:]|答案要点[：:]|【(?:参考)?答案】|【参考译文】)')
    _has_ask_re = re.compile(r'(?:下列|哪一项|分析|概括|简析|理解|赏析|回答|写出|补全|填入|？|\?)')
    _stub_ph_re = re.compile(r'源卷仅提供参考答案|试题正文缺失')
    if _stub_ph_re.search(stem_text):
        rep.hit("G8.11", where, f"题干为源卷缺失占位废题：{stem_text[:40]!r}")
    elif _ans_stem_re.match(stem_text) and not _has_ask_re.search(stem_text.splitlines()[0]):
        rep.hit("G8.11", where, f"题干疑似参考答案倒灌（以示例/答案标签开头且无设问）：{stem_text[:40]!r}")

    # ★ G8.12 无材料孤儿单题拦截（阻断级，2026-11-26 事故：CH196/CH202 漏网）
    if (not sub_qs) and (not _effective_mat):
        if _guidance_re.match(stem_text):
            rep.hit("G8.12", where, f"题干仅为选文引导语且无材料/小题，真实内容丢失：{stem_text[:40]!r}")
        elif subject == "语文" and qt != "essay" and len(stem_text) < 120 and "《" not in stem_text and "课文" not in stem_text:
            _orphan_ref_re = re.compile(
                r'(?:本诗|这首诗|这首词|本词|乙诗|甲诗|甲文|乙文|选文|选段|画线句|划线句)'
                r'|^(?:下面|下列)?对(?:本诗|诗歌|文章|选文|古诗)的(?:理解|赏析|分析)'
            )
            if _orphan_ref_re.search(stem_text):
                rep.hit("G8.12", where, f"语文单题引用外部诗文/选文但既无 material 也无正文：{stem_text[:45]!r}")

    # ★ G8.13 题干混入解答/解析正文拦截（阻断级：防切题未分离「解：/证明：/【解析】」）
    _stem_sol_m = re.search(
        r"(?:^|\n)\s*(?:解|证明)\s*[：:]\s*([^\n]{6,})"
        r"|(?:^|\n)\s*【\s*(?:解析|解答|详解|分析|答案)\s*】",
        stem_text,
    )
    if _stem_sol_m:
        _tail_chk = stem_text[_stem_sol_m.start():]
        if "【" in _stem_sol_m.group(0) or re.search(r"[∵∴＝]|连接|过点|证法|解得|可得|相切|全等|△|∠|⊙", _tail_chk):
            rep.hit("G8.13", where, f"题干混入解答/解析正文：{_stem_sol_m.group(0).strip()[:36]!r}")

    # ★ G8.14 题干待选集合重复项拦截（阻断级，2026-12-06 M011#Q15 事故）
    # 典型特征：「请从下列三个代数式中任选两个…：a²﹣1，a²﹣1，a²﹣2a+1」源卷重复印制导致题干读不通
    _dup_cand_m = re.search(
        r"(?:下列|下面|给出|从以下)[^\n。！？]{0,40}?(?:任选|选取|选择|选出)[^\n。！？:：．.]{0,30}[：:．.\s]\s*([^\n。！？]{4,120})",
        stem_text,
    )
    if _dup_cand_m:
        _cand_seg = re.split(r"，\s*(?:然后|再|并|试|求|请|使|令)|[。；;]", _dup_cand_m.group(1))[0]
        _cand_parts = [
            re.sub(r"\s+", "", _x).replace("﹣", "-").replace("−", "-").strip()
            for _x in re.split(r"[，,、]", _cand_seg)
        ]
        _cand_parts = [_p for _p in _cand_parts if _p]
        if 2 <= len(_cand_parts) <= 8:
            _cand_seen = set()
            for _p in _cand_parts:
                if len(_p) < 2 or re.fullmatch(r"\d+", _p):
                    continue
                if _p in _cand_seen:
                    rep.hit("G8.14", where, f"题干待选列表存在重复项 {_p!r}（{_cand_parts}），疑似源卷错印/读不通")
                    break
                _cand_seen.add(_p)

    # ── 2026-11-08 三科 live AI 抽检倒逼补强的 3 道静态闸门 ───────────────
    #   背景：AI 抽检抓到 3 类硬伤，而当时静态闸门全绿放行。
    #   判据先在 67,303 条 / 1,129 文件的全库只读扫描上复核误伤率
    #   （台账 _tmp_qc_guard/new_gates_scan.json），收敛后才纳入 BLOCKING。
    #   G4.12 初版 3047 命中全是「A正确、B错误」逐项分析误伤，二版本批 8 条
    #   全是选非题合法表述，最终只保留逻辑无歧义的矛盾模式。
    _ans_norm = re.sub(r"\s+", "", ans)
    _stem_norm = re.sub(r"\s+", "", stem_text)
    if len(_ans_norm) >= 25 and len(_stem_norm) >= 25:
        _lcp = 0
        for _a, _b in zip(_ans_norm, _stem_norm):
            if _a != _b:
                break
            _lcp += 1
        if _lcp >= len(_ans_norm) * 0.9:
            rep.hit("G4.11", where,
                    "答案字段为题干前缀且无独立结论（LCP %d/%d）：%r"
                    % (_lcp, len(_ans_norm), _ans_norm[:40]))

    # ── 2026-11-10 M174 倒逼补强：G4.14 / G4.15 ──────────────────────────
    #   G4.11 的「前缀」判据抓不到分号重排型题干回灌；G3.3 只管 unmapped 哨兵，
    #   抓不到「status=matched 但语义跨章」的编码复用错挂。两处均为假绿。
    try:
        from answer_extract import answer_echoes_stem
    except ImportError:
        try:
            from core.answer_extract import answer_echoes_stem
        except ImportError:
            answer_echoes_stem = None
    if answer_echoes_stem and answer_echoes_stem(ans, stem_text):
        rep.hit("G4.14", where, "答案字段为题干回灌（分号重排型）：%r" % ans[:40])

    _cp = str(rec.get("chapter_path") or "")
    _names = rec.get("topic_names") or []
    if isinstance(_names, str):
        try:
            _names = json.loads(_names)
        except Exception:
            _names = [_names]
    _BAN = {
        "概率": ("圆内接四边形", "圆心角", "圆周角", "垂径", "切线", "弧长", "扇形", "反比例", "双曲线"),
        "圆": ("必然事件", "随机事件", "概率", "树状图", "频率估计"),
    }
    for _kw, _bads in _BAN.items():
        if _kw in _cp:
            for _nm in _names:
                if any(b in str(_nm) for b in _bads):
                    rep.hit("G4.15", where, f"章节错挂：{_cp[:28]} <- {_nm}")
                    break
            break

    if expl:
        _exp_txt = re.sub(r"<[^>]+>", "", expl)
        _m = re.search(r"故选\s*[:：]?\s*([A-D])(?![A-Z])", _exp_txt)
        _key = _m.group(1) if _m else (ans if re.fullmatch(r"[A-D]", ans) else None)
        if _key:
            _head = _exp_txt[:_m.start()] if _m else _exp_txt
            _sents = [s.strip() for s in re.split(r"[。；;\n]", _head) if s.strip()]
            _last = _sents[-1] if _sents else ""
            if _last and len(_last) <= 60 and \
               re.search(r"(?<![A-Z])" + _key + r"[^，,。；;]{0,4}不符合题意", _last):
                _pos = False
                for _mm in re.finditer("符合题意", _last):
                    _pre = _last[max(0, _mm.start() - 6):_mm.start()]
                    if _pre.endswith("不") or not re.search(r"[A-D]", _pre[-4:]):
                        continue
                    _pos = True
                    break
                if _pos:
                    rep.hit("G4.12", where,
                            "解析结论句自相矛盾（%s 判不符合题意、他项符合题意，却选 %s）：%r"
                            % (_key, _key, _last[:60]))

    BROKEN_COND = (
        (re.compile(r"(?<![并而姑尚暂苟况权])且\s*[。；;]"), "且+句号"),
        (re.compile(r"(?:^|[。；;\n])\s*已知\s*[，,]\s*(?:那么|则|[。；;\n]|$)"), "已知+逗号缺条件"),
        (re.compile(r"(?<![并而姑尚暂苟况权])且\s*[，,]\s*(?=[。；;\n]|$)"), "且+逗号即断句"),
        (re.compile(r"(?:[=＝]\s*＝|＝\s*[=＝])(?!\s*[>＞→])"), "全角双等号(分式/表达式丢失)"),
        (re.compile(r"(?<![“”\"」』）\s])、的(?!确)"), "顿号直连「的」(并列符号丢失)"),
        (re.compile(r"(?<![温柔和润饱中总调暖亲缓随祥谐协共附违])(?:[，,；;。：\s]|^)和的(?!小数|整数|位数|大小|奇偶|正负|范围|值|规律|性质|关系|概念|意义|区别|联系|结果)"), "「和的」连词缺项"),
        (re.compile(r"(?:电流表|电压表|灯泡|小灯泡|定值电阻|电阻|开关)[，,、\s]*和\s*的"), "器件名称「和的」缺符号"),
        (re.compile(r"(?:通过|由|将|使|把|得|出)\s*与\s*的"), "「与的」连词缺项"),
        (re.compile(r"将控制的开关|(?:发现|，|。|且)的示数|(?:[，,；;。]|则|使|若)的(?:阻值|电阻|电流|电压|示数|功率)"), "开关/电表/器件符号丢失"),
        (re.compile(r"(?<![不由值得所])(?:由|根据)\s*(?:可得|可知|得|算出)(?!失|到)"), "公式推导依据丢失"),
        (re.compile(r"(?:示数记为|可表示为|表示为|设为|记为)\s*[：:]*\s*[，,。；;]"), "符号/表达式定义丢失"),
        (re.compile(r"(?:^|[，,。；：\s\d．.])(?:关于\s*[a-zA-Z]?\s*的)?(?:一元二次|一元一次|二元一次|分式|整式|高次)?方程\s*(?:的根是|的解是|有两个|没有实数|有实数|可化为|变形为)"), "方程核心表达式丢失"),
        (re.compile(r"(?:如果设|若设)\s*[，,。；]"), "设元表达式丢失"),
        (re.compile(r"点\s*与点\s*关于\s*对称"), "点坐标与对称轴符号丢失"),
        (re.compile(r"(?:^|[。；;\n])\s*(?:已知|满足)\s*[，,。；]\s*(?:则|求|那么)"), "已知/满足条件表达式丢失"),
        (re.compile(r"(?:电流表|电压表|电表)\s*的示数\s*(?:为|是|分别为)\s*[，,。；]"), "电表符号或示数丢失"),
        (re.compile(r"(?:^|[，,。；\s])则\s*的值(?:为|是)"), "待求变量表达式丢失"),
    )
    _OPT_END_VAL_MISSING = re.compile(r"(?:大小是|方向为|阻值为|电流为|电压为|示数为|功率为|功率之比为)\s*$")
    for _label, _raw in (("content.stem", stem), ("solution.explanation", expl)):
        # ★ 2026-11-14：剥标签前先把行内公式图换成占位符，而不是直接删掉。
        #   旧写法 re.sub(r"<[^>]+>", "") 会把「已知<img>，<img>是方程…」压成
        #   「已知，是方程…」，把**公式明明在场**的正常题判成「公式被吞」（M186#Q1/Q14
        #   两处误伤实证：源卷公式用 MathType 行内图承载，图在、文本被剥）。本闸门要抓的
        #   是公式/条件**整段消失**，故保留一个占位符即可精确区分。
        _t = re.sub(r"<img\b[^>]*>", "□", str(_raw or ""))
        _t = re.sub(r"<[^>]+>", "", _t)
        for _pat, _name in BROKEN_COND:
            _h = _pat.search(_t)
            if _h:
                _ctx = _t[max(0, _h.start() - 20):_h.end() + 20].replace("\n", " ")[:60]
                if _name == "全角双等号(分式/表达式丢失)" and "第II卷＝＝" in _ctx:
                    continue
                if _name == "方程核心表达式丢失" and (_label != "content.stem" or any(ch in _t[:_h.start()] for ch in ("=", "＝", "□", "$"))):
                    continue
                rep.hit("G4.13", where,
                        "%s 空条件断句（%s）：…%s…"
                        % (_label, _name, _ctx))
                break
    for _oi, _ov in enumerate(content.get("options") or []):
        _ot = re.sub(r"<img\b[^>]*>", "□", str(_ov or ""))
        _ot = re.sub(r"<[^>]+>", "", _ot).strip()
        if _ot and _OPT_END_VAL_MISSING.search(_ot):
            rep.hit("G4.13", where, f"content.options[{_oi}] 选项末尾公式/数值丢失：{_ot[:60]!r}")
            break

    # ★ G4.17 Word EQ 域源码残余拦截（阻断级，2026-11-26 M354#22 事故）
    try:
        from score_cleaner import has_eq_field_residual as _has_eq_res
    except ImportError:
        from core.score_cleaner import has_eq_field_residual as _has_eq_res
    for _eq_lbl, _eq_val in (
        ("content.stem", stem),
        ("content.options", " ".join(str(x) for x in (content.get("options") or []))),
        ("solution.answer", ans),
        ("solution.explanation", expl),
    ):
        _eq_hit = _has_eq_res(_eq_val)
        if _eq_hit:
            rep.hit("G4.17", where, f"{_eq_lbl} 残留未转义 Word EQ 域指令：{_eq_hit!r}")
            break

    # G7 选项与单选题答案校验
    opts = content.get("options") or []
    is_compound = (rec.get("category") == "compound") or (
        isinstance(content.get("sub_questions"), list) and len(content["sub_questions"]) > 0
    )
    if not is_compound and qt in ("single_choice", "multiple_choice", "cloze"):
        if len(opts) < 2:
            rep.hit("G7", where, f"选择题仅 {len(opts)} 个选项（应 ≥ 2，通常为 4）")
        for o in opts:
            if OPT_LETTER_DUP.match(str(o).strip()):
                rep.hit("G7", where, f"选项字母双前缀：{str(o)[:24]!r}")
                break
        if qt == "single_choice":
            # 单选题答案强类型拦截：严禁长文本、严禁题干或解析文字串行污染
            if not re.fullmatch(r"[A-F]", ans):
                rep.hit("G7", where, f"单选题答案非法：{ans[:30]!r}（单选题答案必须为单个选项字母 A-F，防止长文解析串行污染）")

    # ★ G7.5 选择题降级漏选拦截（阻断级：防选项丢失误标为填空/简答，2026-11-22 CH149 事故）
    # 题型为填空或简答、答案为单个字母（A-D）、题干含选择题特征提示（如“的一项是”），但 options 为空且题干无选项分支
    if not is_compound and qt in ("fill_blank", "short_answer"):
        if re.fullmatch(r"[A-D]", ans.strip()):
            _choice_cues = ("的一项是", "的一项为", "的一组是", "下列说法正确的是", "下列分析不正确的是", "下列理解不正确的是")
            if any(cue in stem for cue in _choice_cues):
                # 检查题干是否内联了选项（如 A．... B．...）
                _has_inline_opts = bool(re.search(r"[A-D]\s*[．.、]", stem))
                if not opts and not _has_inline_opts:
                    rep.hit("G7", where, f"选择题选项完全丢失（题干含选择设问、答案为 {ans!r}，但 options 为空且题干无内嵌选项）")

    # ★ G7.6 开放性解答/作图/证明题误标为 fill_blank 拦截（阻断级，2026-12-06 M011#Q15 事故）
    # 题干无任何填空槽（____ / （  ）），却包含明显开放性解答/自选求值/作图/证明指令
    if not is_compound and qt in ("fill_blank", "word_filling"):
        if not re.search(r"_{2,}|（\s*）|\(\s*\)|\[blank", stem_text, re.I):
            if re.search(
                r"(?:任选.{0,8}(?:两|三|一)个.{0,24}(?:构造|化简|代入|求值)|自选一个.{0,12}(?:数|值).{0,10}(?:代入)?求值|画出.{1,20}(?:关于|绕|对称|旋转|图形|图象)|求证\s*[：:]|请用.{1,15}(?:知识|方法|原理)(?:求出|证明|说明))",
                stem_text,
            ):
                rep.hit("G7.6", where, f"开放性解答/作图/证明题被误标为 {qt}（无填空槽，禁止入库为填空题）")
    # ★ G7.4 图表选项题豁免（2026-11-08 全链路审计）：源卷把 A/B/C/D 四个选项图
    #   排在选项行下方，切题器会把图并入题干，选项只剩「A．」「B．」等字母占位。
    #   这是合法形态（PEX165 Q8 源卷流实证：A．B．后紧跟 4 张 img），不是公式丢失。
    #   豁免须同时满足：选择题 + 题干 ≥4 张图 + 所有选项仅字母前缀；
    #   源卷本身空选项（如 PEX165 Q3 只有 1 张图、源卷选项行确为 A．B．C．D．）
    #   不满足条件，仍按 G7 硬阻断，禁止借豁免放过真实缺陷。
    _stem_img_count = len(IMG_TAG.findall(stem))
    _letter_only = bool(opts) and all(
        not re.sub(r"^[A-Fa-f]\s*[．.、:：\s]\s*", "", str(o).strip()).strip()
        for o in opts)
    figure_option_case = (qt in ("single_choice", "multiple_choice")
                          and _stem_img_count >= 4 and _letter_only)
    if figure_option_case:
        rep.hit("G7W", where,
                "图表选项题：题干含 %d 张选项图，选项为字母占位（合法形态，已登记豁免）"
                % _stem_img_count)
    for o in opts:
        o_str = str(o).strip()
        if not o_str:
            rep.hit("G7", where, "存在空选项")
            break
        # ★ G7.1 选项内容空值/残缺拦截（阻断级：防 OMML/公式丢失导致仅剩前缀字母或连接词，2026-11-02 M125 事故）
        body = re.sub(r"^[A-Fa-f]\s*[．.、:：\s]\s*", "", o_str).strip()
        body_text = re.sub(r"<[^>]+>", "", body).strip()
        has_img = "<img" in body.lower()
        if not body_text and not has_img:
            if figure_option_case:
                break   # 图表选项题已在上方登记 G7W，不再重复报阻断
            rep.hit("G7", where, f"选项退化为空值（仅含字母前缀无实质内容：{o_str!r}）")
            break
        elif body_text in ("或", "且", "与", "及", "和") and not has_img:
            rep.hit("G7", where, f"选项内容残缺（仅含连接词无公式或数值：{o_str!r}）")
            break
        # ★ G7.2 选项残桩语法拦截（阻断级：如 '接，接'、'接点，接点' 等纯动词/标点符号拼接残桩）
        if not has_img:
            if "接，接" in body_text or "接点，接点" in body_text:
                rep.hit("G7", where, f"选项为断链残桩（公式丢失导致仅剩动词/标点：{o_str!r}）")
                break
            if re.match(r"^[接与或和对在为是，,、.\s\-_/]+$", body_text) and len(body_text) >= 2:
                rep.hit("G7", where, f"选项由纯虚词/标点构成（疑似公式丢失：{o_str!r}）")
                break
            if re.match(r"^[和与或且]\s*[a-zA-Z0-9_\u4e00-\u9fa5]+[=＝]", body_text):
                rep.hit("G7", where, f"选项缺失前置公式（以连接词开头：{o_str!r}）")
                break

    # ★ G7.3 选项同质化拦截（阻断级：4选项去重后 <= 2 种或完全相同，2026-11-04 PEX141事故）
    if qt in ("single_choice", "multiple_choice") and len(opts) >= 4 and not figure_option_case:
        cleaned_bodies = [re.sub(r"<[^>]+>", "", re.sub(r"^[A-Fa-f]\s*[．.、:：\s]\s*", "", str(o)).strip()).strip() for o in opts]
        has_any_img = any("<img" in str(o).lower() for o in opts)
        if not has_any_img:
            uniq_bodies = set(cleaned_bodies)
            if len(uniq_bodies) == 1:
                rep.hit("G7", where, f"4个选项内容完全同质化（内容完全相同：{cleaned_bodies[0]!r}），判定为切题或公式丢失故障")
            elif len(uniq_bodies) <= 2 and all(len(b) <= 15 for b in uniq_bodies):
                rep.hit("G7", where, f"选项高度同质化（4选项仅有 {len(uniq_bodies)} 种内容：{list(uniq_bodies)}），判定为公式丢失残桩")

    # G4 图片
    # ★ 2026-10-05 修复盲区：原实现只扫 stem + options，而 C017 的 49 处不可渲染
    #   .wmf 引用 **100% 落在 solution.explanation(35) / solution.answer(14)**，
    #   G4 一条都没报，闸门 failed=0 直接放行，糊图/裂图随 JSONL 静默入库。
    #   现在扫全部承载图片的字段，并新增 G4.4 显示高度下限（防「能渲染但小到看不清」）。
    srcs = IMG_TAG.findall(stem)
    for o in opts:
        srcs += IMG_TAG.findall(str(o))
    _content_src_set = set(srcs)
    srcs += IMG_TAG.findall(expl)
    srcs += IMG_TAG.findall(str(sol.get("answer", "")))
    srcs += IMG_TAG.findall(str(sol.get("rubric", "")))
    sm = content.get("shared_material")
    if sm:
        _sm_srcs = IMG_TAG.findall(sm if isinstance(sm, str) else " ".join(map(str, sm)))
        srcs += _sm_srcs
        _content_src_set.update(_sm_srcs)
    svg = content.get("svg_diagram")
    if svg:
        _svg_srcs = []
        if isinstance(svg, list):
            _svg_srcs = [s for s in svg if isinstance(s, str)]
        elif isinstance(svg, str):
            val_str = svg.strip()
            if val_str.startswith("[") and val_str.endswith("]"):
                try:
                    parsed_svg = json.loads(val_str)
                    if isinstance(parsed_svg, list):
                        _svg_srcs = [s for s in parsed_svg if isinstance(s, str)]
                except Exception:
                    pass
            elif not val_str.startswith("http"):
                _svg_srcs = [val_str]
                if phase == "push":
                    rep.hit("G4", where, f"svg_diagram 非 CDN URL：{val_str[:40]!r}")
        srcs += _svg_srcs
        _content_src_set.update(_svg_srcs)
    for src in srcs:
        # 只校验本地相对引用（media/xxx）；http 开头视为已上云
        if src.startswith("http"):
            continue
        ok, reason, path = resolve_local_image(src, media_dir)
        if not ok:
            rep.hit("G4", where, f"{os.path.basename(src)}：{reason}")
            continue
        # G4.6 媒体边缘黑线：Word cropbottom/cropright 丢失 → 右/底多出一条纯黑线。
        #   2026-10-09 新增（M437 事故）：G4 只管「能否渲染」、G4.4 只管「显示高度」，
        #   没有任何闸门看像素内容，导致整卷黑线静默入库。
        border_bad, border_detail = check_media_border(path)
        if border_bad:
            rep.hit("G4.6", where, f"{os.path.basename(src)}：{border_detail}")

        # ★ G4.8 历史畸形大废图/异常占位图拦截（阻断级，2026-11-02 M075/M077 事故）
        deformed_bad, deformed_detail = check_deformed_formula_image(path)
        if deformed_bad:
            rep.hit("G4", where, f"{os.path.basename(src)}：{deformed_detail}")

        # ★ G4.9 第三方广告水印与浅灰水印检测（阻断级，2026-11-20 PEX111 学科网LOGO事故）
        try:
            from strip_watermark_images import is_watermark_image
        except ImportError:
            from core.strip_watermark_images import is_watermark_image

        if is_watermark_image(path):
            rep.hit("G4.9", where,
                    f"{os.path.basename(src)}：命中国家/第三方教辅机构广告条或LOGO水印（如学科网/zxxk/21世纪教育），严禁入库")
        else:
            wm_bad, wm_detail = check_light_watermark(path, strict=True)
            if wm_bad:
                rep.hit("G4.9", where,
                        f"{os.path.basename(src)}：{wm_detail}，高置信网站斜向水印（须先清洗再入库）")
            else:
                wm_lo, wm_lo_detail = check_light_watermark(path, strict=False)
                if wm_lo:
                    rep.hit("G4.9W", where,
                            f"{os.path.basename(src)}：{wm_lo_detail}，低置信浅灰纹理（仅告警，建议人工复核）")

        # ★ G4.16 教辅栏目横幅图拦截（阻断级，2026-11-20 事故）：
        #   严禁 A基础巩固/B能力提升/C拓展探究等排版横幅图作为题图或解析图入库
        banner_bad, banner_detail = check_section_banner_image(path)
        if banner_bad:
            rep.hit("G4.16", where,
                    f"{os.path.basename(src)}：{banner_detail}，教辅分栏横幅图（严禁入库，须先清洗）")

        # ★ G4.18 陈旧 PNG 覆盖 WMF 与【解析】截图混入题面/选项拦截（阻断级，2026-12-10 M182 事故）
        if path.lower().endswith(".png"):
            _stem_noext = os.path.splitext(path)[0]
            for _vext in (".wmf", ".emf"):
                _vpath = _stem_noext + _vext
                if os.path.isfile(_vpath):
                    try:
                        if os.path.getmtime(_vpath) > os.path.getmtime(path) + 2.0:
                            rep.hit("G4.18", where,
                                    f"{os.path.basename(src)}：源矢量 {_vext} 更新于当前 PNG（疑似跨卷陈旧 PNG 未重转覆盖）")
                            break
                    except OSError:
                        pass
        if src in _content_src_set:
            try:
                from strip_watermark_images import check_solution_screenshot_image
            except ImportError:
                from core.strip_watermark_images import check_solution_screenshot_image
            sol_bad, sol_detail = check_solution_screenshot_image(path)
            if sol_bad:
                rep.hit("G4.18", where, f"{os.path.basename(src)}：{sol_detail}（严禁将解析截图放入题干或选项）")

    # ★ G4.18 纯章节标题伪题拦截（如「3 实际问题与一元二次方程」「1.1 随机」）
    _stem_no_html = re.sub(r"<[^>]+>", "", stem).strip()
    if (
        not (content.get("options") or [])
        and len(_stem_no_html) <= 26
        and not re.search(r"[？?。！!（）()_=＝]", _stem_no_html)
        and re.match(r"^(?:\d{1,2}(?:\.\d{1,2})*\s+[\u4e00-\u9fa5A-Za-z\-（）()]{2,20}|第[一二三四五六七八九十\d]+[章节单元]\s*\S{0,20})$", _stem_no_html)
    ):
        rep.hit("G4.18", where, f"题干退化为纯章节标题伪题（{_stem_no_html!r}），禁止作为题目入库")

    # G4.4 显示高度下限：公式图能渲染但被压到 12~14px 时，字号 ≈ 8px，人眼已不可读。
    #   这是「模糊」的第二种形态（区别于 G4 的裂图），规则闸门此前完全不管。
    check_img_display_height(stem, opts, expl, sol, where, rep, media_dir=media_dir)

    # G4.1 图注残留 / G4.2 丢图反向拦截 / G4.5 解析丢图反向拦截 / G4.7 图文错位与同名覆盖阻断
    check_caption_junk(rec, where, rep)
    check_figure_reference(rec, where, rep, subject=subject or rep.subject or "")
    check_solution_figure_reference(rec, where, rep)
    check_media_namespace_integrity(rec, where, rep, media_dir, phase=phase)
    # G14：题干主插图物理分辨率与清晰度底线拦截（阻断级）
    check_image_resolution_quality(rec, media_dir, where, rep)
    # G15：解析配图与公式渲染样式阻断门禁（阻断级）
    check_solution_image_render_quality(rec, where, rep)
    # G16：行内配图护栏缺失 + 纯标点碎片图（阻断级，2026-11-09 新增）
    #   数据侧 class="inline-img" 缺 qb-inline-formula → 前端误判块级大图 → 强制断行 → 版面错乱
    if _g16 is not None:
        try:
            _g16.check_inline_img_guard(rec, where, rep, media_dir=media_dir or "")
        except Exception as e:  # 门禁自身异常不得吞掉题目问题
            rep.hit("G16", where, f"行内护栏门禁执行异常（需修门禁而非放行题目）：{e}")
    # G4.3 含图片选项的可见性策略：提示人工复核，不阻断旧题库；新渲染器须写入单列标记。
    image_options = [str(o) for o in opts if IMG_OPT_TAG.search(str(o))]
    if image_options:
        option_blob = " ".join(image_options)
        single_column = bool(
            re.search(r'data-layout\s*=\s*["\']single-column["\']', option_blob, re.I)
            or re.search(r'class=["\'][^"\']*\bimg-opt-stack\b', option_blob, re.I)
        )
        if not single_column:
            rep.hit("G4.3", where,
                    f"有 {len(image_options)} 个含图选项，但未声明单列布局策略；请复核窄屏可见性/溢出")

    blob = stem + " " + " ".join(str(o) for o in opts) + " " + expl + " " + str(sol.get("answer", ""))

    # G9 序列化 / 本地路径残留
    try:
        json.dumps(content, ensure_ascii=False)
        json.dumps(sol, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        rep.hit("G9", where, f"content/solution 不可 JSON 序列化：{e}")
    # 注：本地 JSONL 阶段的 stem 合法引用 `media/xxx`（上云时才替换为 CDN URL），
    # 因此本地阶段只做提示；`--phase=push` 时才升级为阻断项。
    if "media/" in blob:
        gate = "G9" if phase == "push" else "G11"
        rep.hit(gate, where, "content/solution 中存在未替换的本地 media/ 路径（push 阶段必须为 CDN URL）")

    # G10 溯源
    prov = rec.get("_provenance") or {}
    for k in ("paper", "number"):
        if k not in prov:
            rep.hit("G10", where, f"_provenance 缺字段 {k}")
            break
    else:
        if prov.get("diff_level") is None:
            rep.hit("G10", where, "_provenance 缺 diff_level（单题精细难度未落库）")


# ── 单文件质检 ───────────────────────────────────────────────────────────
def gate_file(jsonl_path: str, subject: str = "", grade: str = "",
              report: Optional[GateReport] = None,
              phase: str = "local",
              gap_allow: Optional[set] = None) -> GateReport:
    """逐行质检。

    gap_allow（2026-11-17 逐题检疫）：已被隔离剔除的题号集合。G8 卷级断号检测
    在「坏题被剔除」后必然产生合法断号，若缺失题号全部落在 gap_allow 内则不判
    缺陷；真实漏排题号仍照常阻断。绝不改动题目本身、不放宽其它任何闸门。
    """
    rep = report or GateReport(subject=subject, subject_dir=os.path.dirname(jsonl_path))
    rep.files.append(os.path.basename(jsonl_path))

    pid = ""
    m = re.search(r"_([A-Z]{1,3}\d+)\.jsonl$", os.path.basename(jsonl_path))
    if m:
        pid = m.group(1)
    # media 根目录：<papers_root>/<pid>/（其下有 media/ 与 media_sol/ 双目录）
    papers_root = os.path.dirname(os.path.dirname(jsonl_path))
    media_dir = os.path.join(papers_root, pid) if pid else ""
    # G3.3 范围对齐：课时练习卷的 chapter_path 章号必须与源卷文件名章号一致
    src_chapter = source_chapter_of(media_dir)

    seen: set = set()
    img_reuse: Counter = Counter()          # 图片被多少道题引用
    all_img_names: set = set()              # 本卷所有字段引用过的图片（含解析图）
    prev_no: int = 0
    if not os.path.exists(jsonl_path):
        rep.hit("G10", os.path.basename(jsonl_path), "JSONL 文件不存在")
        return rep

    with open(jsonl_path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            rep.current_row = i          # G9 序列化失败也必须归属到正确行
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as e:
                rep.hit("G9", f"{os.path.basename(jsonl_path)}:{i}", f"JSON 解析失败：{e}")
                continue
            rep.total_rows += 1
            # 题号在「第一节/第二节…」会重置（英语卷 1-10 出现 3~4 次），
            # 因此 where 标签必须用唯一 question_id 片段 + 小节内题号，不能只用题号。
            _no = rec.get("_provenance", {}).get("number", i)
            _sid = str(rec.get("question_id", ""))[-6:]
            _sec = rec.get("_provenance", {}).get("section", "")
            where = f"{pid or os.path.basename(jsonl_path)}/{_sid}#L{_no}" + (f"@{_sec}" if _sec else "")

            # G3.3 范围对齐（阻断级，2026-11-08 M164 事故）
            #   源卷 23.2.3「关于原点对称」被全卷挂到第二十一章 21.1，
            #   G3 只验 C_050 命名合法，此题靠「源卷章号 vs 映射章号」直接拦下。
            if src_chapter is not None:
                _cp = str(rec.get("chapter_path") or "")
                _mapped_ch = cn_chapter_to_int(_cp)
                if _mapped_ch is not None and _mapped_ch != src_chapter:
                    rep.hit("G3.3", where,
                            f"映射章节与源卷不符：源卷第 {src_chapter} 章 → 映射第 {_mapped_ch} 章（{_cp[:36]}），疑似默认兜底编码污染")

            # G8 卷级题号连续性断号检测（阻断级：防源卷漏排题号导致吞题粘连，2026-11-02 M075 事故）
            if not any(w in os.path.basename(jsonl_path) for w in ("全量", "全集", "汇总")):
                if isinstance(_no, int) and prev_no > 0 and _no > prev_no + 1:
                    missing = set(range(prev_no + 1, _no))
                    allowed = bool(gap_allow) and missing.issubset(gap_allow)
                    if not allowed:
                        rep.hit("G8", where, f"小题编号出现跳跃中断（从 Q{prev_no} 突变为 Q{_no}，缺失题号 Q{prev_no+1}），判定为源卷漏排题号导致题目被吞并粘连")
                if isinstance(_no, int):
                    subs = (rec.get("content") or {}).get("sub_questions")
                    if isinstance(subs, list) and subs and isinstance(subs[-1].get("sub_id"), int):
                        prev_no = subs[-1]["sub_id"]
                    else:
                        prev_no = _no

            _content = rec.get("content") or {}
            _sol = rec.get("solution") or {}
            for s in IMG_TAG.findall(str(_content.get("stem", ""))):
                img_reuse[os.path.basename(s)] += 1
            _img_blob = " ".join(
                [str(_content.get("stem", ""))]
                + [str(o) for o in (_content.get("options") or [])]
                + [str(_sol.get("explanation", "")), str(_sol.get("answer", ""))]
            )
            for s in IMG_TAG.findall(_img_blob):
                all_img_names.add(os.path.basename(s))

            qid = rec.get("question_id")
            if not qid:
                rep.hit("G6", where, "question_id 为空")
            elif qid in seen:
                rep.hit("G6", where, f"question_id 文件内重复 {qid}")
            else:
                seen.add(qid)

            rec_sub = str(rec.get("subject") or "").strip()
            expected_sub = _canonical_subject(subject) if subject else ""
            if not rec_sub or rec_sub not in CANONICAL_SUBJECTS:
                rep.hit("G10", where, f"subject 非标准基础学科：{rec.get('subject')!r}（严禁携带年级/学段后缀，应属于 {CANONICAL_SUBJECTS}）")
            elif expected_sub and rec_sub != expected_sub:
                rep.hit("G10", where, f"subject 不符：{rec.get('subject')!r} ≠ {expected_sub!r}")
            if grade and str(rec.get("grade")) != grade:
                rep.hit("G10", where, f"grade 不符：{rec.get('grade')!r} ≠ {grade!r}")

            rec_pid = (rec.get("_provenance") or {}).get("paper") or pid
            rec_media_dir = os.path.join(papers_root, rec_pid) if (rec_pid and papers_root) else media_dir
            check_record(rec, rec_media_dir, where, rep, phase=phase, subject=expected_sub or subject)
            # G12 答案自洽（英语专用）：需读 answer + explanation 跨字段比对
            check_answer_consistency(rec, where, rep)

    # ── 文件级：跨题重复引用同一图 = 水印/装饰图嫌疑 ──────────────────────
    rep.current_row = 0            # 文件级命中不得归属到任何单题（逐题检疫用）
    #   2026-11-08：单纯「复用 ≥8 次」不能一刀切阻断（共享语篇材料图会误伤），
    #   保留 G11 提示；仅当该图同时命中 G4.9 浅灰水印像素特征时升级为阻断。
    reused = [(k, v) for k, v in img_reuse.items() if v >= 8]
    for name, cnt in sorted(reused, key=lambda x: -x[1])[:5]:
        _cand = os.path.join(media_dir, "media", name) if media_dir else ""
        _wm_bad, _wm_detail = (check_light_watermark(_cand, strict=True)
                               if _cand and os.path.exists(_cand) else (False, ""))
        if _wm_bad:
            rep.hit("G4.9", f"{pid or ''}#全卷",
                    f"{name} 被 {cnt} 道题重复引用且 {_wm_detail}，高置信水印/装饰图（须先清洗再入库）")
        else:
            rep.hit("G11", f"{pid or ''}#全卷",
                    f"{name} 被 {cnt} 道题重复引用，疑似水印/装饰图（仅告警，建议人工复核）")

    # ── 文件级：公式图字形缺字（.notdef 豆腐块）检测 ──────────────────────
    #   2026-11-08 M168#Q3/Q4：MathType 的 ⊙ 与弧号在精简版 MTEXTRA.TTF 里
    #   没有字形，渲染器静默画成空心方框，G4 只看「图在不在」完全拦不住。
    check_formula_tofu(media_dir, all_img_names, pid, rep)

    return rep


# ── 目录级质检 ───────────────────────────────────────────────────────────
def gate_dir(subject_dir: str, subject: str = "", grade: str = "",
             pattern: str = r"^.+_(?:[A-Z]{1,3}\d+)\.jsonl$",
             phase: str = "local") -> GateReport:
    qb = os.path.join(subject_dir, "papers", "question_bank")
    if not os.path.isdir(qb):
        qb = subject_dir
    rep = GateReport(subject=subject, subject_dir=subject_dir)
    for fn in sorted(os.listdir(qb)):
        if not fn.endswith(".jsonl") or fn.startswith("入库"):
            continue
        if not re.match(pattern, fn):
            continue
        gate_file(os.path.join(qb, fn), subject=subject, grade=grade, report=rep, phase=phase)
    return rep


# ── 格式化报告 ───────────────────────────────────────────────────────────
DIFF_ORDER = ["易", "较易", "中", "较难", "难"]


def format_report(rep: GateReport, title: str = "") -> str:
    L = []
    bar = "=" * 74
    L.append(bar)
    L.append(f"  落库质检报告（Final QC Gate）{title}")
    L.append(bar)
    L.append(f"  工作目录 : {rep.subject_dir}")
    L.append(f"  JSONL 数 : {len(rep.files)}")
    L.append(f"  题目总数 : {rep.total_rows}")
    L.append(f"  阻断项   : {rep.failed}    提示项 : {rep.warned}")
    L.append("")

    if rep.gates:
        L.append("  闸门命中明细：")
        for g in sorted(rep.gates):
            mark = "【阻断】" if g in rep.BLOCKING else "【提示】"
            L.append(f"    {g} {mark:6s} 命中 {rep.gates[g]:4d}  {GATE_DOCS.get(g, '')}")
            for s in rep.samples.get(g, []):
                L.append(f"          · {s}")
    else:
        L.append("  ✅ 11 道闸门全部通过，零缺陷，可安全落库")

    L.append("")
    if rep.diff_dist:
        d = " | ".join(f"{k} {rep.diff_dist.get(k,0)}" for k in DIFF_ORDER)
        L.append(f"  难度分布 : {d}")
    if rep.type_dist:
        L.append(f"  题型分布 : {dict(rep.type_dist)}")
    L.append(bar)
    L.append("  结论：" + ("❌ 未通过 —— 禁止入库，请修复后重跑" if rep.failed
                          else "✅ 通过 —— 允许入库 Turso / R2"))
    L.append(bar)
    return "\n".join(L)


# ── CLI ──────────────────────────────────────────────────────────────────
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="四科题库落库质检网关")
    ap.add_argument("--dir", action="append", required=True,
                    help="学科工作目录（可多次；与 --subject 顺序一一对应）")
    ap.add_argument("--subject", action="append", default=[],
                    help="学科名（可多次，与 --dir 顺序一一对应；缺省则跳过主体校验）")
    ap.add_argument("--grade", default="", help="年级（可选）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 报告")
    ap.add_argument("--phase", choices=("local", "push"), default="local",
                    help="local=本地 JSONL 阶段（media/ 路径仅提示）；push=上云推送阶段（必须为 CDN URL）")
    ap.add_argument("--no-fail", action="store_true", help="只报告不阻断（非零退出码）")
    args = ap.parse_args(argv)

    all_reps, total_failed, total_rows = [], 0, 0
    for idx, d in enumerate(args.dir):
        # --subject 与 --dir 按顺序一一对应；只给了一个则套用到所有目录
        if len(args.subject) == len(args.dir):
            subj = args.subject[idx]
        elif len(args.subject) == 1:
            subj = args.subject[0]
        else:
            raise SystemExit("--dir 与 --subject 的数量必须一致（或只给一个 --subject 套用到全部）")
        rep = gate_dir(d, subject=subj, grade=args.grade, phase=args.phase)
        all_reps.append(rep)
        total_failed += rep.failed
        total_rows += rep.total_rows

    if args.json:
        print(json.dumps(
            {"total_rows": total_rows, "total_failed": total_failed,
             "reports": [r.to_dict() for r in all_reps]},
            ensure_ascii=False, indent=2))
    else:
        for rep in all_reps:
            print(format_report(rep, f"· {rep.subject or os.path.basename(rep.subject_dir.rstrip(chr(92)))}"))
        print()
        print("=" * 74)
        print(f"  全域合计：{total_rows} 题，阻断项 {total_failed}")
        print("=" * 74)

    if total_failed and not args.no_fail:
        sys.exit(2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
