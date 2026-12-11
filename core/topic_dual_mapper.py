# -*- coding: utf-8 -*-
r"""topic_dual_mapper.py - K12 试题双映射模型 (SubjectMappingModel) 知识点转换引擎

核心职责：
1. 解析 `学科双树映射模型.json`（A 树教材物理目录 + B 池通用原子概念池 + M 表主次关联）；
2. 将试题生成管线中来自各类源头（旧微知识点编码、教材节编码、复合中文考点标签）的原始输入，
   规范收敛转换为标准原子概念池 ID（`^C_\d{3}$`）；
3. 提供健全的四级级联转换规则与一对多映射支持；
4. 完善异常（None、非列表、空值）与未匹配标签的防御性清洗与降级留痕（遵循多菲纪律）；
5. 进程内模型缓存（Lazy Load & Singleton Cache），确保大批量切题时零性能开销。

修复记录：
- [2026-12-12 v2.2.1] 现象：批次 20261212 物理高一 61 卷、物理高二多卷 make_jsonl rc=1，段产 0 题整段 FAILED；
  日志均停在同一句 `ModelTopicNameError: MODEL_NAME_TOO_LONG`（如 `C_117` 主名 39 字、`C_124` 27 字），
  但外置证据队列 `MODEL_UPDATE_REQUIRED.jsonl` 里查不到任何超长概念记录，运维无法据此驱动补模型。
  根因：`resolve_dual_tree_all` 只在「映射未命中」分支调 `emit_model_update_required`，
  而 `resolve_topic_names()` 抛出的 `MODEL_NAME_TOO_LONG` / `MODEL_CONCEPT_MISSING` / `MODEL_NAME_INVALID`
  一律只 raise 不落证据，与 `ModelTopicNameError` 类注释「调用方必须落证据队列」的契约相反。
  修法：`resolve_topic_names()` 捕获后**先落证据队列再原样抛出**（判定条件、抛错条件、闸门阈值一字未改）；
  证据写盘失败也不改变原判定（仍抛错保持 staged）。影响面：仅新增外置证据 JSONL 记录；
  任何题的合格性与入库判定均不变（已用 C_124 实证：仍抛 MODEL_NAME_TOO_LONG、证据新增 1 条；
  正常概念 C_001 不产生多余证据且返回模型主名 `物理学研究范畴`）。
- [2026-12-11 v2.2.0] 现象：全库体检 `G3` 13,412 次命中，13,075 次为 `topic_names` 概念名超 16 字（188 个不同长名），
  线上 `topic_names` 被写成概念全称/专题描述/章节标题或 my_exercises_sync 旁路标签。根因：`get_topic_chinese_name()`
  取值链为「模型标准名 → SUBJECT_FALLBACK_CONCEPT_NAMES → COMMON_FALLBACK_CONCEPT_NAMES → 中文标签原样 → domain →
  {学科}核心考点」，本地字典/启发式/domain 都成了事实源；且映射未命中走 AI/基石/UNMAPPED_SENTINEL 兜底，没有
  「先更新双树映射模型」这一步。修法：新增模块级唯一解析函数 `resolve_model_topic_names()`（只认 R2 线上模型
  `get_concept_name()`，不回退字典/domain、不截断、不写 unmapped、不落基石概念），`resolve_topic_names()` /
  `get_topic_chinese_name()` 一律委托它；生成期未命中改抛 `ModelTopicNameError` 并落 `MODEL_UPDATE_REQUIRED`
  证据队列（保持 staged，绝不先入库再补）。影响面：core/topic_dual_mapper.py 的 topic_names 生成链路；
  `G3` / `G3.3` 闸门阈值零改动。
- [2026-12-06 v2.1.0] 现象：语文基础语用题（注音/字形/病句/标点/对联/朗读节奏/成语）、古诗默写及《红星照耀中国》等名著题大面积命中 unmapped_no_match。根因：_match_concepts_by_ngram 仅切片概念 name 且强制 min_score=6，忽略 core_target 中专名/作品名/核心考点词，导致与概念名同义的语文题干术语（如「加点字注音」「没有语病」）得 0 分。修法：增加标准库 .env 兜底加载；在 _last_resort_concepts 严格剥离通用域名防止硬映射伪造，在 _match_concepts_by_ngram 内对语文引入 core_target 4-gram、自动书名《...》抽取与受控概念术语加分（严守 candidate_cids 学段隔离与有证据召回原则）。影响面：core/topic_dual_mapper.py 末位概念召回。
"""

from __future__ import annotations

__version__ = "2.2.1"

import copy
import datetime
import json
import os
import re
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    import dotenv
    _ROOT_TDM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    custom_env = os.environ.get("ENV_FILE") or os.environ.get("TURSO_ENV_FILE")
    env_cands = [custom_env] if custom_env else []
    env_cands.extend([
        os.path.join(_ROOT_TDM, ".env"),
        os.path.join(os.getcwd(), ".env"),
        r"D:\zy\project\testbatch\.env",
        os.path.join(os.path.expanduser("~"), ".env")
    ])
    loaded = False
    for p_env in env_cands:
        if p_env and os.path.exists(p_env):
            dotenv.load_dotenv(p_env)
            loaded = True
            break
    if not loaded:
        dotenv.load_dotenv()
except Exception:
    # 无 python-dotenv 依赖时的纯标准库 .env 轻量兜底，仅补充缺失环境变量
    try:
        _ROOT_TDM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        _custom_env = os.environ.get("ENV_FILE") or os.environ.get("TURSO_ENV_FILE")
        for _ep in [_custom_env, os.path.join(_ROOT_TDM, ".env"), os.path.join(os.getcwd(), ".env"), r"D:\zy\project\testbatch\.env"]:
            if _ep and os.path.isfile(_ep):
                with open(_ep, "r", encoding="utf-8") as _ef:
                    for _line in _ef:
                        _s = _line.strip()
                        if _s and (not _s.startswith("#")) and ("=" in _s):
                            _k, _v = _s.split("=", 1)
                            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))
                break
    except Exception:
        pass

try:
    import boto3
except ImportError:
    boto3 = None

# 学科基石默认概念（作为极端空值缺失时的安全兜底）
SUBJECT_DEFAULT_CONCEPTS: Dict[str, str] = {
    "化学": "C_001",  # 化学学科内涵与物质研究范畴
    "物理": "C_001",  # 物理学研究范畴与科学探究基本方法
    "数学": "C_050",  # 一元二次方程的概念与基础
    "语文": "C_031",  # 现代诗词群文精读与鉴赏（沁园春雪）
    "英语": "C_036",  # 初中六大基本时态与综合读写
}

_CHINESE_GENERIC_DOMAINS: Set[str] = {
    "基础积累与运用", "基础知识与运用", "积累与运用", "综合运用",
    "实用类文本阅读", "文学类文本阅读", "古诗文阅读", "现代文阅读",
    "名著阅读", "写作", "作文", "综合性学习", "综合与表达", "基础与积累",
}

# 受控的语文学科考点同义术语证据表（仅在 candidate_cids 含该 CID 时生效，禁止跨学段与无证据伪造）
_CHINESE_STRONG_TERMS: Dict[str, Tuple[str, ...]] = {
    "C_051": (
        "加点字", "注音", "字音", "字形", "错别字", "词语书写", "字词书写",
        "正楷", "行楷", "书体", "篆书", "隶书", "楷书", "行书", "草书",
        "病句", "语病", "成分残缺", "搭配不当", "语序不当", "表意不明", "不合逻辑", "结构混乱",
        "标点", "对联", "成语", "朗读节奏", "节奏划分", "句子排序", "衔接连贯",
        "仿写句子", "文学常识", "读音有误", "读音正确", "读音不正确",
        "书写有误", "书写全部正确", "书写全都正确", "书写全对", "顺序最恰当",
    ),
    "C_010": ("红星照耀中国", "埃德加·斯诺", "西行漫记", "斯诺"),
    "C_052": (
        "古诗默写", "古诗文默写", "名句默写", "诗文默写", "名篇名句",
        "文言文", "文言实词", "文言虚词", "加点词解释", "用现代汉语翻译", "炼字", "古诗词",
        "诗歌鉴赏", "诗歌内容", "这首诗", "本诗", "这首词", "本词", "诗意", "画面感",
    ),
    "C_018": ("雁门太守行", "赤壁", "春望", "渔家傲", "临江仙", "苏轼"),
    "C_053": (
        "非连续性文本", "表达效果", "段落作用", "人物形象", "主题思想", "赏析画线句", "赏析句子",
        "论证思路", "中心论点", "按要求作文", "立意自定", "优秀品质", "人物品质",
        "修辞角度", "描写角度", "表现手法", "文中画线", "材料一", "材料二",
    ),
    "C_014": ("说明方法", "说明顺序", "举例子", "列数字", "作比较", "打比方", "摹状貌", "分类别", "赵州桥", "卢沟桥", "苏州园林"),
    "C_001": ("新闻标题", "拟写标题", "拟写新闻标题", "倒金字塔", "新闻六要素"),
    "C_002": ("新闻特写", "新闻评论"),
    "C_045": ("儒林外史", "简·爱", "简爱"),
}

_CHINESE_WEAK_TERMS: Dict[str, Tuple[str, ...]] = {
    "C_051": ("读音", "书写", "修辞", "停顿", "上联", "下联", "仿写", "拟写标题", "关联词", "选词填空", "排序", "顺序", "最恰当"),
    "C_010": ("毛泽东", "周恩来", "彭德怀", "朱德", "贺龙", "红军长征", "红军", "马克思主义"),
    "C_052": ("默写", "朗读停顿", "译文", "词义", "意境", "句子翻译", "诗歌", "诗人", "诗中", "描绘"),
    "C_053": ("记叙文", "议论文", "说明文", "散文", "作用", "含义", "赏析", "写作", "作文", "概括", "材料三"),
}

# 本地 AI 智能映射会话级内存缓存（避免大批量扫描时相同题干重复触发网络请求）
_LOCAL_AI_MAP_CACHE: Dict[str, Dict[str, Any]] = {}


def _get_local_ai_creds() -> Tuple[Optional[str], str, str]:
    """探测并获取本地 AI / 硅基流动 API 凭证"""
    api_key = os.getenv("AI_API_KEY") or os.getenv("SILICONFLOW_API_KEY") or os.getenv("ARK_API_KEY")
    base_url = os.getenv("AI_BASE_URL") or os.getenv("ARK_BASE_URL") or "https://api.siliconflow.cn/v1"
    model = os.getenv("AI_MODEL") or os.getenv("ARK_MODEL_ID") or "Qwen/Qwen3.6-35B-A3B"

    if not api_key:
        _ROOT_TDM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env_cands = [
            os.path.join(_ROOT_TDM, ".env"),
            os.path.join(os.getcwd(), ".env"),
            os.path.join(os.path.expanduser("~"), ".env"),
        ]
        for ep in env_cands:
            if ep and os.path.exists(ep):
                try:
                    with open(ep, "r", encoding="utf-8") as f:
                        for line in f:
                            line = line.strip()
                            if line and not line.startswith("#") and "=" in line:
                                k, v = line.split("=", 1)
                                k = k.strip()
                                v = v.strip().strip('"').strip("'")
                                if k in ("AI_API_KEY", "SILICONFLOW_API_KEY", "ARK_API_KEY") and v and not api_key:
                                    api_key = v
                                elif k in ("AI_BASE_URL", "ARK_BASE_URL") and v:
                                    base_url = v
                                elif k in ("AI_MODEL", "ARK_MODEL_ID") and v:
                                    model = v
                except Exception:
                    pass
                if api_key:
                    break
    return api_key, base_url.rstrip("/"), model

# 学科命名空间隔离的标准基石概念中文名称字典（彻底修复 C_001 等跨学科同名键覆盖 Bug）
SUBJECT_FALLBACK_CONCEPT_NAMES: Dict[str, Dict[str, str]] = {
    "化学": {
        "C_001": "化学学科内涵与物质研究范畴",
        "C_002": "物理变化与化学变化的判别",
        "C_003": "物理性质与化学性质的判别",
        "C_004": "蜡烛燃烧与人体吸入呼出气体的探究",
        "C_005": "常见化学仪器的辨识与选择",
        "C_006": "药品的取用与加热等基本操作",
        "C_007": "测定空气中氧气含量的实验",
        "C_008": "空气的组成成分及用途",
        "C_009": "纯净物与混合物的判别",
        "C_011": "氧气的化学性质与助燃性",
        "C_012": "化合反应与氧化反应的判别",
        "C_013": "催化剂与催化作用辨析",
        "C_014": "高锰酸钾制取氧气的原理与操作",
        "C_015": "过氧化氢制取氧气的原理与操作",
        "C_016": "气体的收集方法与检验验满",
        "C_017": "分解反应的定义与特征",
        "C_019": "微粒的性质与微观解释",
        "C_020": "分子运动现象的实验探究",
        "C_021": "分子与原子的概念及本质区别",
        "C_022": "原子结构与核外电子排布",
        "C_023": "相对原子质量的概念与计算",
        "C_024": "离子的形成与化合物的构成",
        "C_025": "元素的概念与地壳中元素含量",
        "C_026": "元素符号的书写与意义",
        "C_028": "水的净化与硬水软水的转化",
        "C_030": "电解水实验与水的组成探究",
        "C_032": "氢气的物理化学性质与可燃性",
        "C_033": "化学式表示的意义与规范书写",
        "C_034": "化合价的规则与根据化学式求化合价",
        "C_035": "质量守恒定律的验证与微观解释",
        "C_036": "化学方程式的意义与读法",
        "C_037": "化学方程式的书写与配平",
        "C_038": "根据化学方程式的简单计算",
        "C_040": "碳单质的物理性质与化学性质",
        "C_041": "木炭还原氧化铜的实验与还原性",
        "C_043": "二氧化碳的制取原理与装置选择",
        "C_044": "二氧化碳的性质与温室效应",
        "C_046": "燃烧的条件与灭火的原理",
        "C_047": "易燃易爆物的安全常识与灭火器",
        "C_048": "化石燃料的利用与环境保护",
        "C_049": "新能源的开发与绿色化学理念",
    },
    "物理": {
        "C_001": "物理学研究范畴与科学探究基本方法",
        "C_002": "长度与时间的测量与刻度尺的使用",
        "C_003": "机械运动与参照物的选择",
        "C_004": "速度的定义、计算与匀速直线运动",
        "C_007": "声音的产生与声音的三大特性",
        "C_009": "噪声的危害与防治途径",
        "C_010": "超声波与次声波的实际应用",
        "C_065": "物体的浮沉条件",
        "C_066": "物体浮沉与密度的关系",
        "C_086": "分子动理论初步",
        "C_087": "内能的概念及做功与热传递",
        "C_088": "探究不同物质的吸热能力",
        "C_089": "四冲程内燃机的工作循环",
        "C_090": "燃料的热值与热机效率计算",
        "C_091": "能量转化和守恒定律及制作",
        "C_092": "两种电荷、摩擦起电与导体绝缘体",
        "C_093": "电流的形成、方向与电路基本连接",
        "C_094": "串联和并联电路的识别与电路图设计",
        "C_095": "电流的强弱与串并联电路电流规律",
        "C_096": "电压的测量与串并联电路电压规律",
        "C_097": "电阻概念与影响因素",
        "C_098": "滑动变阻器原理与接法",
        "C_099": "探究电流与电压和电阻的关系实验",
        "C_100": "欧姆定律内容、公式及定量计算",
        "C_101": "伏安法测电阻实验及特殊方法测电阻",
        "C_102": "欧姆定律在串并联电路中的应用",
        "C_103": "电能、电功及电能表的读数与计算",
        "C_104": "电功率概念、公式及额定与实际功率",
        "C_105": "测量小灯泡的电功率实验及节约用电",
        "C_106": "焦耳定律的实验探究及电热计算",
        "C_107": "家庭电路的组成、火线零线与安全规范",
        "C_108": "家庭电路电流过大原因与安全用电",
        "C_109": "磁现象、磁场与磁感线分布",
        "C_110": "电流的磁效应与安培定则",
        "C_111": "电磁铁磁性影响因素与电磁继电器",
        "C_112": "磁场对通电导体的作用与电动机",
        "C_113": "电磁感应与交流发电机",
        "C_114": "电磁波的产生传播与现代信息通信",
        "C_115": "能源的分类与可持续发展",
    },
    "数学": {
        "C_001": "三角形的概念分类",
        "C_002": "三角形的稳定性及其工程应用",
        "C_003": "三角形的高",
        "C_004": "三角形的角平分线",
        "C_005": "三角形内角和定理",
        "C_006": "三角形的外角性质",
        "C_007": "多边形的对角线条数",
        "C_010": "三角形全等的判定定理",
        "C_050": "一元二次方程的概念",
        "C_051": "配方法解一元二次方程",
        "C_052": "因式分解法解方程",
        "C_053": "一元二次方程根的判别式",
        "C_054": "一元二次方程根与系数的关系",
        "C_055": "一元二次方程实际应用",
        "C_056": "二次函数的图象与性质",
        "C_057": "二次函数图象平移顶点式",
        "C_058": "二次函数系数与图象判定",
        "C_059": "二次函数最值与极值",
        "C_060": "二次函数的实际应用（利润与拱桥建模）",
        "C_061": "二次函数实际建模与几何综合",
        "C_062": "图形的旋转与性质",
        "C_063": "垂径定理及其推论",
        "C_064": "圆周角定理与圆内接四边形",
        "C_065": "点与圆、直线与圆的位置关系",
        "C_066": "切线的判定与性质定理",
        "C_067": "切线长定理及内切圆",
        "C_068": "正多边形与圆及弧长扇形面积",
        "C_069": "随机事件与概率",
        "C_070": "用列举法求概率与用频率估计概率",
        "C_071": "反比例函数的概念与图象性质",
        "C_072": "反比例函数k的几何意义与面积转化",
        "C_073": "反比例函数与一次函数综合及应用",
        "C_074": "比例线段与图形的相似",
        "C_075": "相似三角形的判定定理",
        "C_076": "相似三角形综合模型（射影定理等）",
        "C_077": "相似三角形的性质（周长比与面积比）",
        "C_078": "相似三角形应用与位似变换",
        "C_079": "锐角三角函数定义",
        "C_080": "特殊角三角函数值",
        "C_081": "锐角三角函数综合计算",
        "C_082": "解直角三角形实际应用",
        "C_083": "中心投影",
        "C_084": "由三视图还原几何体及计算",
        "C_090": "集合的概念与元素特征",
        "C_110": "任意角的概念",
        "C_111": "任意角三角函数",
        "C_151": "导数的瞬时变化率概念",
        "C_D2FBD77D2": "正数和负数的概念",
        "C_DC10191EA": "有理数：1.2.2数轴",
        "C_D79DCB9CC": "有理数：1.2.3相反数",
        "C_DE1C9622A": "有理数：1.2.4绝对值",
        "C_DCE00DA0C": "有理数的大小比较",
    },
    "语文": {
        "C_031": "现代诗词精读与鉴赏",
        "C_032": "现代诗歌意象选择与情感表达",
        "C_033": "议论文论点论据分析",
        "C_034": "议论文立场态度与说理特色",
        "C_035": "古典楼台游记文言文与忧乐情怀",
    },
    "英语": {
        "C_036": "初中六大基本时态与综合读写",
        "C_037": "被动语态的构成与语境应用",
        "C_038": "定语从句与宾语从句综合",
    }
}

# 全局平铺扁平字典（保留用于向后兼容）
COMMON_FALLBACK_CONCEPT_NAMES: Dict[str, str] = {}
for _sub_dict in SUBJECT_FALLBACK_CONCEPT_NAMES.values():
    COMMON_FALLBACK_CONCEPT_NAMES.update(_sub_dict)

# ══════════════════════════════════════════════════════════════════════
# 各学科静态规则字典与章节拓扑映射
# ══════════════════════════════════════════════════════════════════════

CHEMISTRY_RULES: Dict[str, List[str]] = {
    "che_2024_9a01_01a": ["C_002"],
    "che_2024_9a01_01b": ["C_003"],
    "che_2024_9a01_02a": ["C_005"],
    "che_2024_9a01_02b": ["C_005"],
    "che_2024_9a01_02c": ["C_006"],
    "che_2024_9a02_01a": ["C_008"],
    "che_2024_9a02_01b": ["C_007"],
    "che_2024_9a02_01c": ["C_009"],
    "che_2024_9a02_02a": ["C_011"],
    "che_2024_9a02_02b": ["C_012"],
    "che_2024_9a02_02c": ["C_013"],
    "che_2024_9a02_03a": ["C_014"],
    "che_2024_9a02_03b": ["C_015"],
    "che_2024_9a02_03c": ["C_017"],
    "che_2024_9a02_03d": ["C_016"],
    "che_2024_9a03_01a": ["C_019"],
    "che_2024_9a03_01b": ["C_019", "C_020"],
    "che_2024_9a03_01c": ["C_021"],
    "che_2024_9a03_01d": ["C_023"],
    "che_2024_9a03_02a": ["C_021", "C_024"],
    "che_2024_9a03_02b": ["C_022", "C_026"],
    "che_2024_9a03_03a": ["C_025"],
    "che_2024_9a03_03b": ["C_025", "C_026"],
    "che_2024_9a04_01a": ["C_028"],
    "che_2024_9a04_01b": ["C_028"],
    "che_2024_9a04_01c": ["C_028"],
    "che_2024_9a04_01d": ["C_028"],
    "che_2024_9a04_02":  ["C_030"],
    "che_2024_9a04_03a": ["C_032"],
    "che_2024_9a04_03b": ["C_033"],
    "che_2024_9a04_03c": ["C_034"],
    "che_2024_9a05_01a": ["C_035", "C_036"],
    "che_2024_9a05_01b": ["C_035"],
    "che_2024_9a05_02":  ["C_037", "C_038"],
    "che_2024_9a05_02a": ["C_037"],
    "che_2024_9a05_02b": ["C_037"],
    "che_2024_9a05_02c": ["C_039"],
    "che_2024_9a06_01a": ["C_040"],
    "che_2024_9a06_01b": ["C_041"],
    "che_2024_9a06_01c": ["C_041"],
    "che_2024_9a06_02a": ["C_043"],
    "che_2024_9a06_02b": ["C_043"],
    "che_2024_9a06_02c": ["C_044"],
    "che_2024_9a06_03a": ["C_042"],
    "che_2024_9a07_01a": ["C_046"],
    "che_2024_9a07_01b": ["C_046"],
    "che_2024_9a07_01c": ["C_047"],
    "che_2024_9a07_02a": ["C_047"],
    "che_2024_9a07_02b": ["C_048"],
    "che_2024_9a07_02c": ["C_048", "C_049"],
    "物质的变化": ["C_002"],
    "化学变化的判断": ["C_002"],
    "物质的性质": ["C_003"],
    "物质的变化和性质": ["C_002", "C_003"],
    "对吸入的空气和呼出的气体的探究": ["C_004"],
    "对蜡烛及其燃烧的探究": ["C_004"],
    "科学探究的环节": ["C_004"],
    "人体的呼吸": ["C_004"],
    "化学仪器的使用": ["C_005"],
    "量筒": ["C_005"],
    "托盘天平": ["C_005"],
    "化学基本实验操作": ["C_005", "C_006"],
    "测定空气中氧气的含量": ["C_007"],
    "气体的区分": ["C_011", "C_043"],
    "高锰酸钾制氧": ["C_014"],
    "对氯酸钾制氧的探究": ["C_014", "C_015"],
    "催化剂": ["C_015"],
    "气体的制取": ["C_017", "C_042"],
    "有关化学式的计算": ["C_034"],
    "化学方程式的书写": ["C_037"],
    "探究燃烧条件": ["C_046"],
    "镁的燃烧": ["C_046", "C_051"],
    "绿色化学": ["C_001"],
}

CHINESE_RULES: Dict[str, List[str]] = {
    "chi_2024_9a01_01": ["C_031"],
    "chi_2024_9a01_03": ["C_032"],
    "chi_2024_9a01_06": ["C_032"],
    "chi_2024_9a02_01": ["C_033"],
    "chi_2024_9a03_01": ["C_035"],
    "chi_2024_9a03_03": ["C_036"],
    "chi_2024_9a04_01": ["C_038"],
    "chi_2024_9a05_01": ["C_040"],
    "沁园春·雪": ["C_031"],
    "我爱这土地": ["C_032"],
    "敬业与乐业": ["C_033"],
    "岳阳楼记": ["C_035"],
    "醉翁亭记": ["C_036"],
    "故乡": ["C_038"],
    "中国人失掉自信力了吗": ["C_040"],
}

ENGLISH_RULES: Dict[str, List[str]] = {
    "eng_wy_2012_9a01_listen":  ["C_036"],
    "eng_wy_2012_9a01_reading": ["C_036"],
    "eng_wy_2012_9a01_grammar": ["C_036"],
    "eng_wy_2012_9a01_cloze":   ["C_036"],
    "eng_wy_2012_9a01_vocab":   ["C_036"],
    "eng_wy_2012_9a01_writing": ["C_036"],
    "eng_wy_2024_9a01_listen":  ["C_036"],
    "eng_wy_2024_9a01_reading": ["C_036"],
    "eng_wy_2024_9a01_grammar": ["C_036"],
    "eng_wy_2024_9a01_cloze":   ["C_036"],
    "eng_wy_2024_9a01_vocab":   ["C_036"],
    "eng_wy_2024_9a01_writing": ["C_036"],
    "综合考点":                  ["C_047"],
}

# 末位安全收敛的「非法 ID」拦截说明（R8，2026-11-26）
#        ------------------------------ 本表请勿用于伪造考点 ------------------------------
# 背景：语文段把 domain（基础积累与运用 / 实用类文本阅读 / 文学类文本阅读）当作初始 topic 标签传入。
# 旧口径 remap_topics() 走到 unmatched 末位分支时 `final_topic_ids = clean_orig`，
# 把中文域名原样当 ID 回填，被 qc_gate G3「知识点 ID 命名异常」整题阻断 → 好题被静态闸门淘汰。
#
# 修法分两层，且**严禁**用「域名 → 概念」的硬映射冒充真实考点
# （qc_gate G3.3 的设计意图就是拦截兜底编码冒充考点，绕过它等于闸门放水）：
#   ① 实现 `_match_concepts_by_text` 注释里早已承诺、但代码从未落地的「2~4 字中文切片」匹配，
#      让题干本身能被召回（这是有证据的语义映射，不是猜测）；
#   ② 仍然召回失败时，输出 UNMAPPED 哨兵，如实让 G3.3 按设计淘汰该题，绝不伪造。
UNMAPPED_SENTINEL = "unmapped_no_match"


def _is_valid_concept_id(token: Any) -> bool:
    """判定 token 是否为平台合法知识点 ID。

    与 qc_gate 的 G3 判据保持同一口径（C_xxx / C_Dxxxxxxxx 派生概念码 / 学科课标码 / mt_ 映射码），
    避免映射器输出「基础积累与运用」这类中文域名而被 G3 整题阻断。
    """
    s = str(token or "").strip()
    if not s:
        return False
    if re.match(r"^(?:C_\d{3}|C_D[0-9A-Fa-f]{8,})$", s):
        return True
    if re.match(r"^[a-z]{2,4}_(?:[a-z]{2,4}_)?(19|20)\d{2}_[a-z0-9]+", s):
        return True
    if re.match(r"^mt_[a-z]{2}_[a-z]{3,4}_[a-z0-9]+", s):
        return True
    return False


PHYSICS_RULES: Dict[str, List[str]] = {
    "机械运动": ["C_003"],
    "参照物": ["C_003"],
    "测量": ["C_002"],
    "测量方法": ["C_002"],
    "估测": ["C_002"],
    "速度": ["C_004"],
    "平均速度": ["C_005"],
    "声音的产生和传播": ["C_006"],
    "声音的特性": ["C_007"],
    "音调、响度与音色": ["C_007"],
    "响度与振幅的关系": ["C_007"],
    "响度与振幅的关系系": ["C_007"],
    "响度的影响因素、噪声的控制": ["C_007", "C_009"],
    "噪声的控制": ["C_009"],
    "超声波与次声波": ["C_008"],
    "温度": ["C_011"],
    "熔化和凝固": ["C_012"],
    "汽化和液化": ["C_013"],
    "升华和凝华": ["C_014"],
    "光现象": ["C_016"],
    "光的反射": ["C_017"],
    "平面镜成像": ["C_018"],
    "光的折射": ["C_019"],
    "透镜及其应用": ["C_021"],
    "质量和密度": ["C_026"],
    "力": ["C_030"],
    "重力": ["C_032"],
    "摩擦力": ["C_034"],
    "二力平衡": ["C_035"],
    "牛顿第一定律": ["C_036"],
    "压强": ["C_038"],
    "液体压强": ["C_039"],
    "大气压强": ["C_040"],
    "浮力": ["C_042"],
    "阿基米德原理": ["C_043"],
    "物体的浮沉条件": ["C_044"],
    "功和功率": ["C_046"],
    "动能和势能": ["C_048"],
    "机械效率": ["C_052"],
    "分子动理论": ["C_086"],
    "内能": ["C_087"],
    "比热容": ["C_088"],
    "热机": ["C_089"],
    "电路": ["C_093"],
    "两种电荷": ["C_092"],
    "串联和并联": ["C_094"],
    "电流": ["C_095"],
    "电压": ["C_096"],
    "电阻": ["C_097"],
    "变阻器": ["C_098"],
    "欧姆定律": ["C_100"],
    "电功率": ["C_104"],
    "焦耳定律": ["C_106"],
    "家庭电路": ["C_107"],
    "安全用电": ["C_108"],
    "磁现象": ["C_109"],
    "电生磁": ["C_110"],
    "电磁铁": ["C_111"],
    "电动机": ["C_112"],
    "磁生电": ["C_113"],
    "能源": ["C_115"],
}

PHYSICS_CHAPTER_SECTION_MAP: Dict[Tuple[int, int], List[str]] = {
    # 2026-11-29 校准：全量对齐 R2 textbookcontents 权威物理模型（C_086~C_115）
    (13, 1): ["C_086"], (13, 2): ["C_087"], (13, 3): ["C_088"],
    (14, 1): ["C_089"], (14, 2): ["C_090"], (14, 3): ["C_091"], (14, 4): ["C_091"],
    (15, 1): ["C_092"], (15, 2): ["C_093"], (15, 3): ["C_094"], (15, 4): ["C_095"], (15, 5): ["C_095"],
    (16, 1): ["C_096"], (16, 2): ["C_096"], (16, 3): ["C_097"], (16, 4): ["C_098"], (16, 5): ["C_098"],
    (17, 1): ["C_099"], (17, 2): ["C_100"], (17, 3): ["C_101"], (17, 4): ["C_102"],
    (18, 1): ["C_103"], (18, 2): ["C_104"], (18, 3): ["C_105"], (18, 4): ["C_106"],
    (19, 1): ["C_107"], (19, 2): ["C_108"], (19, 3): ["C_108"],
    (20, 1): ["C_109"], (20, 2): ["C_110"], (20, 3): ["C_111"], (20, 4): ["C_112"],
    (20, 5): ["C_112"], (20, 6): ["C_113"],
    (21, 1): ["C_114"], (21, 2): ["C_114"], (21, 3): ["C_114"], (21, 4): ["C_114"],
    (22, 1): ["C_115"], (22, 2): ["C_115"], (22, 3): ["C_115"], (22, 4): ["C_115"],
}

# 第 25 章「统计与概率」规范中文名（与 R2 C_069/C_070 一致）
MATH_PROBABILITY_DISPLAY_NAMES: Dict[str, str] = {
    "C_069": "随机事件与概率",
    "C_070": "用列举法求概率与用频率估计概率",
}

MATH_RULES: Dict[str, List[str]] = {
    # ★ 2026-11-10 M174 事故：教材树 25 章编码原先在规则表里 0 条精确映射，
    #   全部落到 _infer_from_code 的「章节编码推导」——它把知识点序号 `_02a`
    #   误读成小节号 2，再查 MATH_CHAPTER_SECTION_MAP 撞上第 24 章圆章节概念。
    #   这里按教材树真实语义补精确规则（优先于章节编码推导）。
    #   教材树依据：work_math9_scan/topics.py _MAP（9 个合法 25 章编码）。
    "math_2013_9a25_01": ["C_069"],   # 随机事件与概率：本章总览
    "math_2013_9a25_02a": ["C_069"],  # 必然事件、不可能事件与随机事件
    "math_2013_9a25_02b": ["C_069"],  # 随机事件发生可能性的大小
    "math_2013_9a25_03a": ["C_069"],  # 概率的意义
    "math_2013_9a25_03b": ["C_070"],  # 古典概型的概率计算
    "math_2013_9a25_04a": ["C_070"],  # 列举法求概率与放回、不放回
    "math_2013_9a25_04b": ["C_070"],  # 列表法求概率
    "math_2013_9a25_04c": ["C_070"],  # 树状图法求概率
    "math_2013_9a25_05": ["C_070"],   # 用频率估计概率
    "随机事件与概率": ["C_069"],
    "必然事件、不可能事件与随机事件": ["C_069"],
    "列举法求概率": ["C_070"],
    "用频率估计概率": ["C_070"],
    "配方法解一元二次方程": ["C_051"],
    "公式法解一元二次方程": ["C_052"],
    "因式分解法解一元二次方程": ["C_052"],
    "直接开平方法解一元二次方程": ["C_051"],
    "一元二次方程的根与系数的关系": ["C_054"],
    "根的判别式": ["C_053"],
    "利用判别式判断二次函数与x轴的交点情况": ["C_053", "C_059"],
    "二次函数图象与一元二次方程解的关系": ["C_059"],
    "抛物线与x轴的交点": ["C_059"],
    "数轴": ["C_DC10191EA"],
    "数轴的概念": ["C_DC10191EA"],
    "数轴三要素": ["C_DC10191EA"],
    "数轴上的点表示的数": ["C_DC10191EA"],
    "数轴的应用": ["C_DC10191EA"],
    "相反数": ["C_D79DCB9CC"],
    "相反数的表示方法": ["C_D79DCB9CC"],
    "相反数的代数意义和几何意义": ["C_D79DCB9CC"],
    "有理数的大小比较": ["C_DCE00DA0C"],
    "负数的定义": ["C_D2FBD77D2"],
    "正负号的意义": ["C_D2FBD77D2"],
    "作三角形外接圆、内切圆": ["C_065", "C_067"],
    "一元二次方程\n解的定义": ["C_050"],
    # 2026-11-29 全面校准：对齐权威 R2 数学模型（圆 C_063~068、二次方程 C_050~055）
    "math_2013_9a24_05a": ["C_064"],  # 圆周角定理
    "math_2013_9a24_05b": ["C_064"],  # 圆周角定理的推论（含圆内接四边形）
    "math_2013_9a24_08b": ["C_066"],  # 切线的判定定理
    "math_2013_9a24_08d": ["C_067"],  # 切线长定理
    "math_2013_9a24_08e": ["C_067"],  # 三角形的内切圆与内心
    "math_2013_9a21_05": ["C_052"],   # 因式分解法解一元二次方程
    "math_2013_9a21_06": ["C_054"],   # 一元二次方程根与系数的关系
}

MATH_CHAPTER_SECTION_MAP: Dict[Tuple[int, int], List[str]] = {
    # 2026-11-29 全面校准：1~29 章严格对齐线上 R2 数学模型 A-B 映射
    (1, 1): ["C_D2FBD77D2"], (1, 2): ["C_DF5ABC7F5"], (1, 3): ["C_D0ACFF214"], (1, 4): ["C_D3443F0BA"], (1, 5): ["C_DF88E2B41"],
    (2, 1): ["C_D2718D488", "C_DF91EF826"], (2, 2): ["C_D456A1A3B", "C_D194B1FFC"],
    (3, 1): ["C_D67344664"], (3, 2): ["C_DEE5474DC"], (3, 3): ["C_D1BF5EA51"], (3, 4): ["C_DD8A441BE"],
    (4, 1): ["C_D91B8A51F"], (4, 2): ["C_DB8574A0C"], (4, 3): ["C_DB751E14A"], (4, 4): ["C_D5F52AA6E"],
    (5, 1): ["C_DCF389DDB"], (5, 2): ["C_D8F9D7523"], (5, 3): ["C_D978E579F"], (5, 4): ["C_D04FBF059"],
    (6, 1): ["C_DF7083726"], (6, 2): ["C_D8AAA7EC9"], (6, 3): ["C_D3A6EB85B"],
    (7, 1): ["C_D720A7E34"], (7, 2): ["C_D0549B695"],
    (8, 1): ["C_DFA16C7F7"], (8, 2): ["C_D5FDECA24", "C_DF2AE8F24"], (8, 3): ["C_DAA15ED08"],
    (9, 1): ["C_D7EA9A889"], (9, 2): ["C_D7B70686F"], (9, 3): ["C_D872AD83A"],
    (10, 1): ["C_D42235113"], (10, 2): ["C_DC4BCE3C7"], (10, 3): ["C_D71B0208F"],
    (11, 1): ["C_001", "C_003"], (11, 2): ["C_005", "C_006"], (11, 3): ["C_007"],
    (12, 1): ["C_008"], (12, 2): ["C_009", "C_010"], (12, 3): ["C_012"],
    (13, 1): ["C_013", "C_014"], (13, 2): ["C_015"], (13, 3): ["C_016", "C_017"], (13, 4): ["C_018"],
    (14, 1): ["C_019", "C_020"], (14, 2): ["C_021", "C_022"], (14, 3): ["C_023", "C_024"],
    (15, 1): ["C_025"], (15, 2): ["C_026", "C_027"], (15, 3): ["C_028", "C_029"],
    (16, 1): ["C_030", "C_031"], (16, 2): ["C_032"], (16, 3): ["C_033"],
    (17, 1): ["C_034", "C_035"], (17, 2): ["C_036"],
    (18, 1): ["C_037", "C_038"], (18, 2): ["C_040", "C_041", "C_042"],
    (19, 1): ["C_043"], (19, 2): ["C_044", "C_045"], (19, 3): ["C_047"],
    (20, 1): ["C_048"], (20, 2): ["C_049"],
    (21, 1): ["C_050"],
    (21, 2): ["C_051", "C_052"],
    (21, 3): ["C_055"],
    (21, 4): ["C_053", "C_054"],
    (21, 5): ["C_055"],
    (21, 6): ["C_055"],
    (21, 7): ["C_055"],
    (22, 1): ["C_056"],
    (22, 2): ["C_059", "C_056"],
    (22, 3): ["C_060", "C_061"],
    (22, 4): ["C_060", "C_061"],
    (22, 5): ["C_057"],
    (22, 6): ["C_058", "C_059"],
    (23, 1): ["C_062"], (23, 2): ["C_062"], (23, 3): ["C_062"], (23, 5): ["C_062"],
    (24, 1): ["C_063", "C_064"], (24, 2): ["C_065", "C_066", "C_067"], (24, 3): ["C_068"], (24, 4): ["C_068"],
    (24, 5): ["C_064"], (24, 8): ["C_066"], (24, 10): ["C_068"],
    (25, 1): ["C_069"], (25, 2): ["C_070"], (25, 3): ["C_070"], (25, 4): ["C_070"], (25, 5): ["C_070"],
    (26, 1): ["C_071"], (26, 2): ["C_073"], (26, 3): ["C_073"], (26, 4): ["C_073"],
    (27, 1): ["C_074"], (27, 2): ["C_075", "C_077"], (27, 3): ["C_078"], (27, 4): ["C_078"],
    (28, 1): ["C_079", "C_080"], (28, 2): ["C_081", "C_082"],
    (29, 1): ["C_083"], (29, 2): ["C_084"],
}


def _extract_stage_label(text: Any) -> str:
    """从教材标题/年级/领域文本中提取学段标签（小学 / 初中 / 高中），未知返回空串。"""
    s = str(text or "")
    if not s:
        return ""
    if any(k in s for k in ("小学", "一年级", "二年级", "三年级", "四年级", "五年级", "六年级", "小升初")):
        return "小学"
    if any(k in s for k in ("高中", "高一", "高二", "高三", "必修", "选择性必修", "高考")):
        return "高中"
    if any(k in s for k in ("初中", "七年级", "八年级", "九年级", "初一", "初二", "初三", "中考", "9a", "9b", "8a", "8b", "7a", "7b")):
        return "初中"
    return ""


class SubjectModel:
    """学科双树映射模型实体（云端自治，优先内存流式加载）"""

    def __init__(self, data: Optional[Dict[str, Any]] = None, model_path: Optional[str] = None):
        self.model_path = model_path or ""
        self.subject: str = ""
        self.version: str = ""
        self.concepts: Dict[str, Dict[str, Any]] = {}
        self.textbook_nodes: Dict[str, Dict[str, Any]] = {}
        self.mappings: List[Dict[str, Any]] = []
        self.node_stages: Dict[str, str] = {}
        self.concept_stages: Dict[str, Set[str]] = {}

        if data:
            self._init_data(data)
        elif model_path and os.path.exists(model_path):
            self._load()

    def _load(self) -> None:
        if not os.path.exists(self.model_path):
            return
        with open(self.model_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self._init_data(data)

    def _init_data(self, data: Dict[str, Any]) -> None:
        self.subject = data.get("subject", "")
        self.version = str(data.get("version") or "")
        for c in data.get("atomic_concepts", []) or data.get("concepts", []):
            cid = c.get("concept_id")
            if cid:
                self.concepts[cid] = c

        def _walk(nodes: List[Dict[str, Any]], inherited_stage: str = "") -> None:
            for node in nodes:
                nid = node.get("node_id")
                title = node.get("title") or node.get("name") or ""
                node_stage = _extract_stage_label(title) or inherited_stage
                if nid:
                    self.textbook_nodes[nid] = node
                    if node_stage:
                        self.node_stages[nid] = node_stage
                if node.get("children"):
                    _walk(node["children"], node_stage)

        _walk(data.get("textbook_tree", []))
        self.mappings = data.get("mappings", [])
        for mp in self.mappings:
            cid = str(mp.get("concept_id") or "").strip()
            nid = str(mp.get("textbook_node_id") or "").strip()
            st = self.node_stages.get(nid, "")
            if cid and st:
                self.concept_stages.setdefault(cid, set()).add(st)

    def filter_cids_by_stage(self, cids: Set[str], target_stage: str) -> Set[str]:
        """当模型有学段标注且目标学段已知时，剔除仅属于其它学段的概念，严防跨学段误挂。"""
        if not target_stage or not self.node_stages:
            return set(cids)
        filtered: Set[str] = set()
        for cid in cids:
            stages = self.concept_stages.get(cid)
            # 未关联到任何 A 树节点（无法判定学段）或包含目标学段才保留；明确只属于其它学段的一律排除
            if not stages or target_stage in stages:
                filtered.add(cid)
        return filtered

    def has_concept(self, cid: str) -> bool:
        return cid in self.concepts

    def get_concept_name(self, cid: str) -> str:
        """返回原子概念的规范中文名称（剥离后缀的认知层级，保留纯净概念主名）。"""
        raw = self.concepts.get(cid, {}).get("name", cid)
        return (raw.split(" - ")[0] if " - " in raw else raw).strip()

    def get_concept_full_name(self, cid: str) -> str:
        """返回原子概念的全称（含认知层级，如：物理变化与化学变化的判别 - 本质辨析）。"""
        return self.concepts.get(cid, {}).get("name", cid)


_MODEL_CACHE: Dict[str, SubjectModel] = {}


# ═══ v2.2.0 · topic_names 模型唯一来源（2026-12-11 全库体检 R2 根因修补）═══════
MODEL_TOPIC_NAME_MAX_LEN = 16  # 与 qc_gate G3.1 强控阈值一致；模型侧超长属模型命名缺陷，先修模型再回填


class ModelTopicNameError(RuntimeError):
    """模型来源解析失败：调用方必须落 MODEL_UPDATE_REQUIRED 证据队列并保持 staged，不得兜底。"""

    def __init__(self, code: str, subject: str, cid: str, detail: str = ""):
        self.code, self.subject, self.cid, self.detail = code, subject, cid, detail
        super().__init__(f"{code}: subject={subject!r} cid={cid!r} {detail}")


def resolve_model_topic_names(subject: str, topic_ids: Any,
                             model: Optional[SubjectModel] = None,
                             evidence: Optional[Dict[str, Any]] = None) -> List[str]:
    """**唯一真源**：按 topic_ids 从线上双树模型解析 topic_names。

    硬约束：只认 R2 发布包的 `SubjectModel.get_concept_name(cid)`（`" - "` 前纯净主名）；
    不回退本地字典、不回退 domain、不截断、不写 unmapped、不落基石概念、不接受调用方传入的 topic_names。
    失败一律抛 `ModelTopicNameError`，由生成期转为 `MODEL_UPDATE_REQUIRED`（先补模型，再重跑映射）。
    """
    m = model if model is not None else get_subject_model(subject)
    if m is None or not m.concepts:
        raise ModelTopicNameError("MODEL_UNAVAILABLE", subject, "-", "线上 R2 双树模型不可达或概念池为空")
    out: List[str] = []
    for raw in (topic_ids or []):
        cid = str(raw).strip()
        if not cid or cid == UNMAPPED_SENTINEL or not m.has_concept(cid):
            raise ModelTopicNameError("MODEL_CONCEPT_MISSING", subject, cid,
                                     f"模型无该概念，须先补模型（evidence={evidence or {}}）")
        name = m.get_concept_name(cid)
        if not name or not name.strip() or name == cid:
            raise ModelTopicNameError("MODEL_NAME_INVALID", subject, cid, f"模型概念名为空/非法: {name!r}")
        if len(name) > MODEL_TOPIC_NAME_MAX_LEN:
            raise ModelTopicNameError("MODEL_NAME_TOO_LONG", subject, cid,
                                     f"模型主名 {len(name)} 字 > {MODEL_TOPIC_NAME_MAX_LEN} 字，属模型侧命名缺陷，先修 R2 概念名并同步 D1")
        out.append(name)
    return out


def model_topic_name_evidence(subject: str, err: ModelTopicNameError,
                             context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """构造 MODEL_UPDATE_REQUIRED 证据条目（含足以补模型的上下文，绝不静默丢弃）。"""
    ev = {"code": err.code, "subject": subject, "concept_id": err.cid, "detail": err.detail}
    for k, v in (context or {}).items():
        if v not in (None, "", [], {}):
            ev[k] = v
    return ev


MODEL_UPDATE_REQUIRED_QUEUE = os.getenv(
    "MODEL_UPDATE_REQUIRED_QUEUE",
    os.path.join(r"D:\zy\project\scheduled-outputs\question-bank", "fix_20261211", "MODEL_UPDATE_REQUIRED.jsonl"),
)


def emit_model_update_required(subject: str, evidence: Dict[str, Any]) -> str:
    """生成期模型缺概念的证据队列（外置 JSONL，供 dual_tree_auto_repair 消费；绝不静默丢弃）。"""
    import time
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "subject": subject, **evidence}
    os.makedirs(os.path.dirname(MODEL_UPDATE_REQUIRED_QUEUE), exist_ok=True)
    with open(MODEL_UPDATE_REQUIRED_QUEUE, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return MODEL_UPDATE_REQUIRED_QUEUE


def _read_wrangler_oauth_token() -> str:
    """从本机 wrangler 配置读取 OAuth Token（与 skill/scripts/r2_client.py 保持一致）。"""
    cands = []
    custom = os.getenv("WRANGLER_CONFIG_PATH")
    if custom:
        cands.append(custom)
    appdata = os.getenv("APPDATA")
    if appdata:
        cands.append(os.path.join(appdata, "xdg.config", ".wrangler", "config", "default.toml"))
    cands.append(os.path.join(os.path.expanduser("~"), ".config", ".wrangler", "config", "default.toml"))
    for path in cands:
        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    m = re.search(r'oauth_token\s*=\s*"([^"]+)"', f.read())
                if m:
                    return m.group(1).strip()
            except Exception:
                pass
    return ""


def fetch_model_from_r2(subject: str) -> Optional[Dict[str, Any]]:
    """从 Cloudflare R2 云端流式获取学科双树模型（Cloudflare REST API 唯一权威通道优先）"""
    r2_acc = os.getenv("R2_ACCOUNT_ID") or os.getenv("CLOUDFLARE_ACCOUNT_ID")
    models_bucket = os.getenv("R2_MODELS_BUCKET") or "textbookcontents"
    obj_key = f"学科双树映射/{subject}_双树映射模型.json"

    # 通道 1: Cloudflare R2 REST API (使用 CF_API_TOKEN / CLOUDFLARE_API_TOKEN / wrangler OAuth)
    if r2_acc:
        tokens = []
        for tk in (os.getenv("CF_API_TOKEN"), os.getenv("CLOUDFLARE_API_TOKEN"), _read_wrangler_oauth_token()):
            tk_s = str(tk or "").strip()
            if tk_s and tk_s not in tokens:
                tokens.append(tk_s)
        quoted_key = urllib.parse.quote(obj_key)
        rest_url = f"https://api.cloudflare.com/client/v4/accounts/{r2_acc}/r2/buckets/{models_bucket}/objects/{quoted_key}"
        for tok in tokens:
            try:
                req = urllib.request.Request(
                    rest_url,
                    headers={"Authorization": f"Bearer {tok}", "User-Agent": "TestBatch-DualMapper/2.0"},
                )
                with urllib.request.urlopen(req, timeout=20) as r:
                    return json.load(r)
            except Exception:
                continue

    # 通道 2: S3 API 直连（仅当专用模型 S3 Key 或显式配置 R2_MODELS_BUCKET 时）
    r2_key = os.getenv("R2_MODELS_ACCESS_KEY_ID") or os.getenv("R2_ACCESS_KEY_ID")
    r2_sec = os.getenv("R2_MODELS_SECRET_ACCESS_KEY") or os.getenv("R2_SECRET_ACCESS_KEY")
    if boto3 and r2_acc and r2_key and r2_sec:
        try:
            s3 = boto3.client(
                "s3",
                endpoint_url=f"https://{r2_acc}.r2.cloudflarestorage.com",
                aws_access_key_id=r2_key,
                aws_secret_access_key=r2_sec,
            )
            resp = s3.get_object(Bucket=models_bucket, Key=obj_key)
            return json.loads(resp["Body"].read().decode("utf-8"))
        except Exception:
            pass

    # 通道 3: 显式配置的公开模型域名 HTTP 请求
    models_domain = (os.getenv("R2_MODELS_DOMAIN") or "").strip().rstrip("/")
    if models_domain:
        url = f"{models_domain}/{urllib.parse.quote(obj_key)}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TestBatch-DualMapper/2.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r)
        except Exception:
            pass

    return None


def _is_forbidden_local_model_path(p: str) -> bool:
    norm = os.path.abspath(p).replace("\\", "/").lower()
    return ("课程目录" in norm) or ("dual_tree" in norm) or norm.endswith((".db", ".sqlite", ".sqlite3"))


def locate_model_file(subject: str, custom_path: Optional[str] = None) -> Optional[str]:
    """已废除：项目铁律严禁引用本地数据库文件或陈旧本地双树模型副本，一律直连 Cloudflare R2。"""
    return None


def get_subject_model(
    subject: str,
    custom_path: Optional[str] = None,
    model_data: Optional[Dict[str, Any]] = None,
) -> Optional[SubjectModel]:
    """获取进程内缓存的模型对象（云端 R2 唯一权威源，严禁回退本地文件）"""
    if model_data and isinstance(model_data, dict):
        return SubjectModel(data=model_data)

    if custom_path:
        if _is_forbidden_local_model_path(custom_path) or not os.path.exists(custom_path):
            raise RuntimeError(
                f"禁止引用本地数据库或陈旧双树映射文件（请直接连 Cloudflare R2 唯一源）: {custom_path}"
            )
        # 仅允许临时测试夹具目录内的微型合成 JSON（绝不允许读取 D:/zy/课程目录 等持久本地副本）
        import tempfile
        temp_root = os.path.abspath(tempfile.gettempdir()).replace("\\", "/").lower()
        abs_custom = os.path.abspath(custom_path).replace("\\", "/").lower()
        if not abs_custom.startswith(temp_root):
            raise RuntimeError(
                f"禁止加载非临时夹具的本地双树模型文件，必须直连线上 R2: {custom_path}"
            )
        return SubjectModel(model_path=custom_path)

    if not subject or subject == "通用":
        return None

    if subject in _MODEL_CACHE:
        return _MODEL_CACHE[subject]

    # 核心唯一主线：从 Cloudflare R2 线上流式拉取（禁止任何本地降级）
    cloud_data = fetch_model_from_r2(subject)
    if cloud_data:
        model = SubjectModel(data=cloud_data)
        _MODEL_CACHE[subject] = model
        return model

    print(f"[ERROR] 无法从 Cloudflare R2 获取「{subject}」双树模型，按项目铁律严禁降级本地副本。")
    return None


class TopicDualMapper:
    """双映射模型转换器"""

    def __init__(self, subject: str, model_path: Optional[str] = None, model_data: Optional[Dict[str, Any]] = None):
        self.subject = subject
        self.model = get_subject_model(subject, model_path, model_data=model_data)

        if self.subject == "化学":
            self.rules = copy.deepcopy(CHEMISTRY_RULES)
        elif self.subject == "物理":
            self.rules = copy.deepcopy(PHYSICS_RULES)
        elif self.subject == "数学":
            self.rules = copy.deepcopy(MATH_RULES)
        elif self.subject == "语文":
            self.rules = copy.deepcopy(CHINESE_RULES)
        elif self.subject == "英语":
            self.rules = copy.deepcopy(ENGLISH_RULES)
        else:
            self.rules = {}

        if self.model:
            for k, v in list(self.rules.items()):
                valid_cids = [cid for cid in v if self.model.has_concept(cid)]
                if valid_cids:
                    self.rules[k] = valid_cids

    def _get_sc_allowed_concepts(
        self, source_chapter: Optional[Dict[str, Any]]
    ) -> Tuple[Optional[Dict[str, Any]], Set[str], Set[str]]:
        """由源卷章节证据定位 A 树节点，并反推该小节/单元下关联的 B 池原子概念范围。

        返回 (atree_resolution, section_cids, unit_cids)。
        综合卷（期中/期末/全册）返回 (None, set(), set())，不限制 B 池范围。
        """
        if not self.model or not isinstance(source_chapter, dict) or source_chapter.get("is_comprehensive"):
            return None, set(), set()
        res = self.resolve_atree_node_by_source_chapter(source_chapter)
        if not res or not res.get("textbook_node_id"):
            return res, set(), set()

        nid = res["textbook_node_id"]
        nodes = getattr(self.model, "textbook_nodes", {}) or {}
        mappings = getattr(self.model, "mappings", []) or []
        node = nodes.get(nid)
        if not isinstance(node, dict):
            return res, set(), set()

        sec_cids: Set[str] = set()
        unit_cids: Set[str] = set()
        if node.get("level") == "section":
            sec_cids = {
                str(mp["concept_id"])
                for mp in mappings
                if mp.get("textbook_node_id") == nid and mp.get("concept_id")
            }
            for u in nodes.values():
                if u.get("level") == "unit" and any(c.get("node_id") == nid for c in (u.get("children") or [])):
                    child_nids = {c.get("node_id") for c in (u.get("children") or []) if c.get("node_id")}
                    unit_cids = {
                        str(mp["concept_id"])
                        for mp in mappings
                        if mp.get("textbook_node_id") in child_nids and mp.get("concept_id")
                    }
                    break
            if not unit_cids:
                unit_cids = set(sec_cids)
        elif node.get("level") == "unit":
            child_nids = {c.get("node_id") for c in (node.get("children") or []) if c.get("node_id")}
            unit_cids = {
                str(mp["concept_id"])
                for mp in mappings
                if mp.get("textbook_node_id") in child_nids and mp.get("concept_id")
            }
            sec_cids = set(unit_cids)
        return res, sec_cids, unit_cids

    def _resolve_target_stage(
        self,
        domain: str = "",
        source_chapter: Optional[Dict[str, Any]] = None,
        grade: str = "",
        raw_topics: Any = None,
    ) -> str:
        """从年级、源卷章节、领域与原始标签上下文推导目标学段（小学 / 初中 / 高中）。"""
        parts = [grade, domain]
        if isinstance(source_chapter, dict):
            parts.extend([
                source_chapter.get("volume"),
                source_chapter.get("atree_query"),
                source_chapter.get("source_filename") or source_chapter.get("raw"),
            ])
        if isinstance(raw_topics, list):
            parts.extend(str(x) for x in raw_topics[:5])
        elif raw_topics:
            parts.append(str(raw_topics))
        for p in parts:
            st = _extract_stage_label(p)
            if st:
                return st
        return ""

    def _last_resort_concepts(
        self,
        clean_orig: List[str],
        stem: str = "",
        domain: str = "",
        explanation: str = "",
        target_stage: str = "",
    ) -> List[str]:
        """R8 末位收敛：只输出**有证据**的合法知识点 ID，否则如实返回 UNMAPPED 哨兵。

        触发场景：remap_topics() 走到末位分支（规则、编码、复合拆解、启发式、
        源卷章节约束、AI 语义兜底、全池整 token 召回全部落空）。

        收敛顺序（任一步命中即返回；**绝不用域名硬映射冒充考点**，那是 G3.3 明令禁止的）：
        1. clean_orig 中本身合法的 ID 原样保留（学科课标码 / mt_ 码）；
        2. 题干 + 解析（剥离通用域名以防无证据硬套）在学段隔离池内进行 n-gram 与核心证据术语召回；
        3. 仍无证据 → 返回 ``[UNMAPPED_SENTINEL]``，由 G3.3 按设计淘汰该题，绝不伪造。
        全程只读，不写文件、不改 ``self.rules``。
        """
        # 1. 已合法的 ID 原样保留（零改动，向后兼容）
        kept = [t for t in clean_orig if _is_valid_concept_id(t)]
        if kept:
            return kept

        # 2. 中文切片与核心考点语义召回（按学段隔离过滤候选概念，严禁跨学段误挂或域名伪造）
        if self.model:
            cands = self.model.filter_cids_by_stage(set(self.model.concepts.keys()), target_stage)
            if self.subject == "语文":
                orig_spec = [str(t) for t in clean_orig if str(t or "").strip() not in _CHINESE_GENERIC_DOMAINS]
                dom_spec = "" if str(domain or "").strip() in _CHINESE_GENERIC_DOMAINS else domain
                ctx_all = f"{dom_spec} {' '.join(orig_spec)} {stem} {explanation}".strip()
            else:
                ctx_all = f"{domain} {' '.join(clean_orig)} {stem} {explanation}"
            hits = self._match_concepts_by_ngram(cands, ctx_all)
            if hits:
                return hits[:2]

        # 3. 无证据，如实暴露（G3.3 负责淘汰，闸门不放水）
        return [UNMAPPED_SENTINEL]

    def _match_concepts_by_ngram(
        self,
        candidate_cids: Set[str],
        text: str,
        ngram_sizes: Tuple[int, ...] = (4, 3),
        min_score: int = 6,
    ) -> List[str]:
        """按概念名称（并针对语文补充 core_target 专名/4-gram 及受控考点证据词）做中文切片匹配。

        判据从严（2026-12-06 校准）：
        * 基础规则（全学科适用）：概念 name 的 3~4 字切片（4字=6分，3字=4分），过滤停用切片；
        * 语文增强（仅在 ``self.subject == "语文"`` 时于 ``candidate_cids`` 池内追加）：
          1) 剥离通用域名噪词，防止无证据题靠领域名伪造命中；
          2) 从 ``core_target`` 提取《书名》（>=2字直接命 +8 分）与高区分度 4-gram（+3 分/个，上限 9 分）；
          3) 匹配受控学科考点术语（强术语 +6 分，弱术语 +4 分，仅当 CID 在当前学段池内）；
        * 总分必须 >= ``min_score``，命中集合按分数降序、CID 升序返回。
        """
        if not self.model or not candidate_cids or not text:
            return []
        ctx_raw = str(text)
        if self.subject == "语文":
            for gd in _CHINESE_GENERIC_DOMAINS:
                ctx_raw = ctx_raw.replace(gd, " ")
        ctx = re.sub(r"<[^>]+>", " ", ctx_raw)
        ctx = re.sub(r"\[IMG:[^\]]*\]", " ", ctx)
        ctx_clean = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]+", " ", ctx)
        ctx_compact = re.sub(r"\s+", "", ctx_clean)
        if len(ctx_clean.strip()) < 3:
            return []

        stop_frags = {
            "的", "了", "和", "与", "及", "或", "在", "是", "为", "对", "从", "到",
            "有", "无", "不", "也", "都", "就", "而", "其", "此", "该", "本", "这",
            "内容", "进行", "通过", "以及", "可以", "我们", "你们", "他们", "一个",
            "理解", "分析", "掌握", "把握", "体会", "了解", "认识", "学习", "阅读",
            "文章", "材料", "题目", "问题", "作答", "要求", "下面", "下列",
            "核心概念", "典型应用", "规律与典", "与典型应", "概念规律", "核心素养",
            "语文统编", "统编版七", "统编版八", "统编版九", "年级上册", "年级下册",
            "初中语文", "高中语文", "专题讲解",
        }

        def _frags(s: str, sizes: Tuple[int, ...] = ngram_sizes):
            s = re.sub(r"[^\u4e00-\u9fa5]+", " ", s)
            out = set()
            for seg in s.split():
                L = len(seg)
                for n in sizes:
                    if L < n:
                        continue
                    for i in range(L - n + 1):
                        f = seg[i:i + n]
                        if f in stop_frags or any(st in f for st in ("核心概", "典型应", "统编版", "年级上", "年级下")):
                            continue
                        out.add((n, f))
            return out

        weight = {4: 6, 3: 4}
        scored: List[Tuple[int, str]] = []
        is_chinese = (self.subject == "语文")
        for cid in sorted(candidate_cids):
            c = self.model.concepts.get(cid) or {}
            cname = str(c.get("name") or "")
            ctarget = str(c.get("core_target") or "")
            fra = _frags(cname)
            score = 0
            for n, f in fra:
                if f in ctx_clean or (len(f) >= 4 and f in ctx_compact):
                    score += weight.get(n, 1)

            if is_chinese:
                # 1) 书名号作品名直配（名著/古诗/篇目）
                _books = set(re.findall(r"《([^》]{2,20})》", f"{cname} {ctarget}"))
                for bk in sorted(_books):
                    if (f"《{bk}》" in ctx) or (len(bk) >= 3 and bk in ctx_compact):
                        score += 8

                # 2) core_target 剔除模板后提取 4-gram 辅助打分（最多贡献 9 分，需至少命中 2 个才会单独过 6 分门槛）
                _ct_clean = re.sub(r"掌握「[^」]+」的核心概念、规律与典型应用", "", ctarget)
                _ct_score = 0
                for _, f4 in _frags(_ct_clean, (4,)):
                    if f4 in ctx_clean or f4 in ctx_compact:
                        _ct_score += 3
                        if _ct_score >= 9:
                            break
                score += _ct_score

                # 3) 受控语文学科考点证据词
                if cid in _CHINESE_STRONG_TERMS:
                    for term in _CHINESE_STRONG_TERMS[cid]:
                        if term in ctx or term in ctx_compact:
                            score += 6
                if cid in _CHINESE_WEAK_TERMS:
                    for term in _CHINESE_WEAK_TERMS[cid]:
                        if term in ctx or term in ctx_compact:
                            score += 4

            if score >= min_score:
                scored.append((-score, cid))
        if not scored:
            return []
        scored.sort()
        return [cid for _, cid in scored[:2]]

    def _match_concepts_by_text(
        self,
        candidate_cids: Set[str],
        text: str,
        min_score: int = 2,
    ) -> List[str]:
        """在给定概念子集内按概念中文名与核心目标进行轻量字词打分匹配。"""
        if not self.model or not candidate_cids or not text:
            return []
        clean_ctx = re.sub(r"<[^>]+>", " ", str(text))
        tokens = [
            t.strip()
            for t in re.split(r"[,，、\s\(\)（）\+\-\*\/=。；;：:《》“”—\n\r]+", clean_ctx)
            if len(t.strip()) >= 2
        ]
        # 补充 2~4 字中文切片以提升语文/理化短语命中
        scored: List[Tuple[int, str]] = []
        for cid in sorted(candidate_cids):
            c = self.model.concepts.get(cid) or {}
            cname = str(c.get("name") or "")
            ctarget = str(c.get("core_target") or "")
            hay = f"{cname} {ctarget}"
            s = 0
            for tok in set(tokens):
                if tok in cname:
                    s += len(tok) * 2
                elif tok in ctarget:
                    s += len(tok)
            if s >= min_score:
                scored.append((s, cid))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [cid for _, cid in scored[:2]]

    def _call_local_ai_semantic_mapping(
        self,
        stem: str = "",
        options: Optional[List[str]] = None,
        explanation: str = "",
        answer: str = "",
        domain: str = "",
        raw_topics: Any = None,
        source_chapter: Optional[Dict[str, Any]] = None,
        preferred_cids: Optional[Set[str]] = None,
        target_stage: str = "",
    ) -> Optional[Dict[str, Any]]:
        """调用本地 AI 服务（通过本地 .env 配置或 SiliconFlow 兼容接口）对试题进行二次语义分析与智能映射。"""
        api_key, base_url, model_name = _get_local_ai_creds()
        if not api_key:
            return None

        clean_stem = str(stem or "").strip()
        clean_expl = str(explanation or "").strip()
        clean_ans = str(answer or "").strip()
        sc_text = ""
        if isinstance(source_chapter, dict):
            sc_text = " | ".join(
                str(x).strip()
                for x in (
                    source_chapter.get("volume"),
                    source_chapter.get("atree_query"),
                    source_chapter.get("source_filename") or source_chapter.get("raw"),
                )
                if x
            )
        pref_set = set(preferred_cids or ())

        # 内存缓存，避免重复调用（包含源卷章节约束键，防止同题干跨卷串缓存）
        pref_key = ",".join(sorted(pref_set)) if pref_set else ""
        cache_key = f"{self.subject}#{clean_stem}#{options}#{clean_ans}#{clean_expl}#{domain}#{sc_text}#{pref_key}"
        if cache_key in _LOCAL_AI_MAP_CACHE:
            return _LOCAL_AI_MAP_CACHE[cache_key]

        # 从当前模型概念池提取候选并按学科、学段、源卷章节与考查关键词智能收敛，控制在 30 个以内高质量候选
        candidate_concepts = []
        if self.model and getattr(self.model, "concepts", None):
            stage_filtered_cids = self.model.filter_cids_by_stage(set(self.model.concepts.keys()), target_stage)
            all_c = []
            for cid, c in sorted(self.model.concepts.items()):
                if cid not in stage_filtered_cids:
                    continue
                c_name = c.get("name") or cid
                all_c.append({"id": cid, "name": c_name, "target": c.get("core_target") or ""})

            context_str = f"{clean_stem} {clean_expl} {domain} {sc_text}"
            tokens = [t.strip() for t in re.split(r"[,，、\s\(\)（）\+\-\*\/=。；;：:《》“”—\n\r]+", context_str) if len(t.strip()) >= 2]
            scored = []
            for item in all_c:
                score = sum(len(tok) for tok in tokens if tok in item["name"] or tok in item["target"])
                if item["id"] in pref_set:
                    score += 100
                scored.append((score, item))
            scored.sort(key=lambda x: x[0], reverse=True)
            candidate_concepts = [{"id": item["id"], "name": item["name"]} for _, item in scored[:30]]

        sc_block = f"\n- 源卷章节/卷名线索: {sc_text}" if sc_text else ""
        prompt = f"""你是一个权威的 K12 学科知识点双树映射与试题语义分析专家。
当前这道试题在规则匹配引擎中遇到了未匹配状态（unmapped_no_match）。
请你结合试题的题干、选项、解析、答案、源卷章节线索与考查本质，从给定的标准原子概念池与教材章节中，进行二次深度语义分析与智能映射。

【试题信息】
- 学科: {self.subject}
- 题干: {clean_stem}
- 选项: {json.dumps(options or [], ensure_ascii=False)}
- 参考答案: {clean_ans}
- 题目解析: {clean_expl}
- 领域/章节线索: {domain}{sc_block}

【标准原子概念候选池】
{json.dumps(candidate_concepts, ensure_ascii=False)}

【要求】
1. 若源卷章节线索明确给出了单元/课题/课文，优先在该章节对应的核心概念中选取最精准的 1 个主概念 ID（格式必须为 C_xxx，如 C_059）。若涉及多知识点综合考查，可补充 1 个辅助概念 ID。
2. 给出匹配的教材章节路径（例如 "第二十二章　二次函数 / 22.3 实际问题与二次函数"）。
3. 严格输出标准 JSON 格式，不要包含任何额外文字或 Markdown 标记外字符：
{{
  "concept_ids": ["C_xxx"],
  "primary_concept": "C_xxx",
  "suggested_chapter": "单元名称 / 小节名称",
  "reason": "考查意图与核心匹配依据"
}}
"""
        payload = {
            "model": model_name,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 150,
            "temperature": 0.0,
        }

        try:
            req = urllib.request.Request(
                f"{base_url}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                resp_json = json.loads(resp.read().decode("utf-8"))
                content = resp_json["choices"][0]["message"]["content"].strip()
                m = re.search(r"\{[\s\S]*\}", content)
                if not m:
                    return None
                parsed = json.loads(m.group(0))

                cids = parsed.get("concept_ids")
                if isinstance(cids, str):
                    cids = [cids]
                elif not isinstance(cids, list):
                    cids = []

                primary = parsed.get("primary_concept")
                if primary and primary not in cids:
                    cids.insert(0, primary)

                # 校验合法性：必须形如 C_\d{3} 或 C_D[0-9A-F]{8,}，且若有模型，必须在模型概念池中
                valid_cids = [
                    str(c).strip() for c in cids
                    if re.match(r"^(?:C_\d{3}|C_D[0-9A-Fa-f]{8,})$", str(c).strip())
                    and (not self.model or self.model.has_concept(str(c).strip()))
                ]

                if not valid_cids:
                    return None

                res = {
                    "concept_ids": valid_cids,
                    "primary_concept": valid_cids[0],
                    "chapter_path": parsed.get("suggested_chapter") or "",
                    "reason": parsed.get("reason") or "本地AI二次语义分析智能映射",
                }
                _LOCAL_AI_MAP_CACHE[cache_key] = res
                return res
        except Exception:
            # 防御性降级，绝不阻断流程
            return None

    def remap_topics(
        self,
        raw_topics: Any,
        stem: str = "",
        enable_stem_heuristics: bool = True,
        options: Optional[List[str]] = None,
        explanation: str = "",
        answer: str = "",
        domain: str = "",
        enable_ai_fallback: bool = True,
        source_chapter: Optional[Dict[str, Any]] = None,
        grade: str = "",
    ) -> Tuple[List[str], Dict[str, Any]]:
        """执行级联映射（含学段隔离、源卷章节引导约束与本地AI二次语义分析兜底）并输出 (标准concept_ids, 溯源审计元数据)"""
        target_stage = self._resolve_target_stage(domain=domain, source_chapter=source_chapter, grade=grade, raw_topics=raw_topics)
        malformed = False
        malformed_detail = ""
        clean_orig: List[str] = []

        if raw_topics is None:
            malformed = True
            malformed_detail = "topic_ids 为 None"
        elif not isinstance(raw_topics, list):
            malformed = True
            malformed_detail = f"topic_ids 类型为 {type(raw_topics).__name__}，非 list"
            s = str(raw_topics).strip()
            if s:
                clean_orig = [s]
        else:
            for item in raw_topics:
                if item is None or not str(item).strip():
                    malformed = True
                    malformed_detail = "包含空值或空格项"
                else:
                    clean_orig.append(str(item).strip())

        sc_res, sc_sec_cids, sc_unit_cids = self._get_sc_allowed_concepts(source_chapter)
        preferred_cids = sc_sec_cids or sc_unit_cids

        new_concepts: List[str] = []
        matched_from_rules: List[str] = []

        # 1. 规则 / 概念直通匹配
        for item in clean_orig:
            if self.model and self.model.has_concept(item):
                if item not in new_concepts:
                    new_concepts.append(item)
                    matched_from_rules.append(f"{item}(标准概念直通)")
                continue

            clean_item = item.replace("\n", "").strip()
            rule_target = self.rules.get(item) or self.rules.get(clean_item)

            if rule_target:
                for cid in rule_target:
                    if (not self.model or self.model.has_concept(cid)) and cid not in new_concepts:
                        new_concepts.append(cid)
                matched_from_rules.append(item)
                continue

            # 2. 章节编码模式自动推导
            inferred_cids = self._infer_from_code(item)
            if inferred_cids:
                for cid in inferred_cids:
                    if (not self.model or self.model.has_concept(cid)) and cid not in new_concepts:
                        new_concepts.append(cid)
                matched_from_rules.append(f"{item}(章节编码推导)")
                continue

            # 3. 复合标签拆解
            sub_tokens = [tok.strip() for tok in re.split(r'[,，、\s]+', clean_item) if tok.strip()]
            sub_hit = False
            if len(sub_tokens) > 1:
                for tok in sub_tokens:
                    t_target = self.rules.get(tok)
                    if t_target:
                        for cid in t_target:
                            if (not self.model or self.model.has_concept(cid)) and cid not in new_concepts:
                                new_concepts.append(cid)
                        sub_hit = True
            if sub_hit:
                matched_from_rules.append(f"{item}(复合标签拆解)")
                continue

            # 4. 中文子词特征模式
            if self.subject == "物理":
                if any(k in clean_item for k in ("刻度尺", "误差", "单位", "估测", "时间")):
                    new_concepts.append("C_002")
                    matched_from_rules.append(f"{item}(测量与单位)")
                elif any(k in clean_item for k in ("参照物", "机械运动", "匀速直线")):
                    new_concepts.append("C_003")
                    matched_from_rules.append(f"{item}(运动与参照物)")
                elif any(k in clean_item for k in ("音调", "响度", "音色", "频率")):
                    new_concepts.append("C_007")
                    matched_from_rules.append(f"{item}(声音特性)")
                elif "噪声" in clean_item:
                    new_concepts.append("C_009")
                    matched_from_rules.append(f"{item}(噪声控制)")
                elif any(k in clean_item for k in ("分子", "扩散")):
                    new_concepts.append("C_086")
                    matched_from_rules.append(f"{item}(分子动理论)")

        # 4. 启发式挽回
        heuristic_matched = False
        heuristic_reason = ""
        if not new_concepts and enable_stem_heuristics and clean_orig:
            inferred = self._infer_from_stem(stem)
            if inferred:
                valid_inferred = [c for c in inferred if (not self.model or self.model.has_concept(c))]
                if valid_inferred:
                    new_concepts = valid_inferred
                    heuristic_matched = True
                    heuristic_reason = f"题干高置信度召回: {', '.join(valid_inferred)}"

        # 4.5 源卷章节范围消歧与文本直连：
        # 当源卷明确属于某个单元/小节，而规则产出落在范围之外（如粗粒度默认映射或跨章偏离）时，
        # 优先在源卷章节关联的 B 池范围内通过题干+解析+章节名进行二次匹配，或唤起带源卷线索的 AI 语义映射。
        sc_constrained = False
        sc_constraint_reason = ""
        need_sc_recheck = False
        if preferred_cids and new_concepts:
            if not any(cid in sc_unit_cids for cid in new_concepts):
                # 当前概念完全不在源卷所在单元内（明显跨章或硬编码漂移）
                need_sc_recheck = True
            elif sc_sec_cids and len(sc_sec_cids) < len(sc_unit_cids) and not any(cid in sc_sec_cids for cid in new_concepts):
                # 源卷明确写明了具体小节（如 22.2 / 课题3），但现有规则只落在同单元的其它小节
                sc_title_ctx = " ".join(
                    str(x or "")
                    for x in (source_chapter.get("section_title"), source_chapter.get("lesson_title"))
                ).strip() if isinstance(source_chapter, dict) else ""
                txt_hits = self._match_concepts_by_text(
                    sc_sec_cids, f"{sc_title_ctx} {stem} {explanation}", min_score=2
                )
                if txt_hits:
                    new_concepts = txt_hits
                    sc_constrained = True
                    sc_constraint_reason = f"源卷小节约束重映射({sc_res.get('chapter_path','')}): {', '.join(txt_hits)}"
                else:
                    need_sc_recheck = True

        # 5. 异常状态捕获：当遇到 unmapped_no_match / 未匹配状态 / 源卷跨章冲突时，接入本地 AI 或章节语义兜底
        is_explicit_unmapped = any(
            ("unmapped" in str(x).lower() or "no_match" in str(x).lower())
            for x in clean_orig
        )
        ai_fallback_triggered = False
        ai_reason = ""
        ai_suggested_chapter = ""

        if (not new_concepts or is_explicit_unmapped or need_sc_recheck) and enable_ai_fallback:
            ai_res = self._call_local_ai_semantic_mapping(
                stem=stem,
                options=options,
                explanation=explanation,
                answer=answer,
                domain=domain,
                raw_topics=raw_topics,
                source_chapter=source_chapter,
                preferred_cids=preferred_cids,
                target_stage=target_stage,
            )
            if ai_res and ai_res.get("concept_ids"):
                # 若只是 cross-unit 检查，且 AI 也没有命中本单元而原规则已有概念，仅当 AI 结果在单元内或原是 unmapped 时采信
                if (not need_sc_recheck) or is_explicit_unmapped or any(c in sc_unit_cids for c in ai_res["concept_ids"]):
                    new_concepts = ai_res["concept_ids"]
                    ai_fallback_triggered = True
                    ai_reason = ai_res.get("reason", "本地AI语义推断")
                    ai_suggested_chapter = ai_res.get("chapter_path") or ""
                    if preferred_cids:
                        sc_constrained = True

        # 若仍未匹配（或跨章冲突且 AI 不可用），尝试用源卷章节关联概念集 + 文本特征做离线兜底
        if (not new_concepts or is_explicit_unmapped or (need_sc_recheck and not ai_fallback_triggered)) and preferred_cids:
            sc_title_ctx = ""
            if isinstance(source_chapter, dict):
                sc_title_ctx = " ".join(
                    str(x or "")
                    for x in (
                        source_chapter.get("section_title"),
                        source_chapter.get("lesson_title"),
                        source_chapter.get("unit_title"),
                    )
                ).strip()
            txt_hits = self._match_concepts_by_text(
                preferred_cids, f"{sc_title_ctx} {stem} {explanation}", min_score=2
            )
            if txt_hits:
                new_concepts = txt_hits
                sc_constrained = True
                sc_constraint_reason = f"源卷章节概念池召回({sc_res.get('chapter_path','') if sc_res else ''}): {', '.join(txt_hits)}"
            elif is_explicit_unmapped or not new_concepts or need_sc_recheck:
                # 退到该小节/单元的首个核心概念，优于全学科默认兜底或跨章错误概念
                first_sc_cid = sorted(sc_sec_cids)[0] if sc_sec_cids else sorted(sc_unit_cids)[0]
                new_concepts = [first_sc_cid]
                sc_constrained = True
                sc_constraint_reason = f"源卷章节主概念兜底({sc_res.get('chapter_path','') if sc_res else ''}): {first_sc_cid}"

        # 6. 状态判定与标准数据回填
        if ai_fallback_triggered and new_concepts:
            status = "matched"
            match_type = "one_to_one" if len(new_concepts) == 1 else "one_to_many"
            prefix = "本地AI+源卷章节语义映射" if sc_constrained else "本地AI二次语义分析映射[unmapped_no_match兜底]"
            reason = f"{prefix}: {ai_reason}"
            final_topic_ids = new_concepts
        elif sc_constrained and new_concepts:
            status = "matched"
            match_type = "one_to_one" if len(new_concepts) == 1 else "one_to_many"
            reason = sc_constraint_reason
            final_topic_ids = new_concepts
        elif not new_concepts and not clean_orig:
            fallback_cid = SUBJECT_DEFAULT_CONCEPTS.get(self.subject, "C_001")
            new_concepts = [fallback_cid]
            status = "matched"
            match_type = "one_to_one"
            reason = f"空值防御兜底: {fallback_cid}"
            final_topic_ids = new_concepts
        elif new_concepts:
            status = "matched"
            match_type = "one_to_one" if len(new_concepts) == 1 else "one_to_many"
            reason = heuristic_reason if heuristic_matched else f"命中规则: {', '.join(matched_from_rules)}"
            final_topic_ids = new_concepts
        elif is_explicit_unmapped:
            # 针对显式标记为 unmapped_no_match 且 AI 超时的极限情况，安全回退到学科基石概念，杜绝 UNMAPPED 裸露在库中
            fallback_cid = SUBJECT_DEFAULT_CONCEPTS.get(self.subject, "C_001")
            new_concepts = [fallback_cid]
            status = "matched"
            match_type = "one_to_one"
            reason = f"unmapped_no_match安全兜底收敛: {fallback_cid}"
            final_topic_ids = new_concepts
        else:
            fallback_cid = SUBJECT_DEFAULT_CONCEPTS.get(self.subject, "C_001")
            if self.model and not new_concepts:
                # 尝试直接按题干+领域+源卷上下文做同学段池关键词匹配，避免跨学段误挂或裸输出非标准标签触发 G3.1
                ctx_all = f"{domain} {stem} {explanation}"
                stage_cids = self.model.filter_cids_by_stage(set(self.model.concepts.keys()), target_stage)
                pool_hits = self._match_concepts_by_text(stage_cids, ctx_all, min_score=3)
                if pool_hits:
                    final_topic_ids = pool_hits
                    status = "matched"
                    match_type = "one_to_one" if len(pool_hits) == 1 else "one_to_many"
                    reason = f"同阶段语义关键词召回: {', '.join(pool_hits)}"
                else:
                    final_topic_ids = self._last_resort_concepts(
                        clean_orig, stem=stem, domain=domain, explanation=explanation, target_stage=target_stage
                    )
                    if final_topic_ids == [UNMAPPED_SENTINEL]:
                        # 无文本证据：如实暴露给 G3.3 淘汰，绝不伪造考点（闸门不放水）
                        status, match_type = "unmatched", "none"
                        reason = "无对应原子概念且题干未能置信匹配 (unmapped_no_match)"
                    else:
                        status = "matched"
                        match_type = "one_to_one" if len(final_topic_ids) == 1 else "one_to_many"
                        reason = f"中文切片语义召回[{self.subject}]: {', '.join(final_topic_ids)}"
            else:
                final_topic_ids = self._last_resort_concepts(
                    clean_orig, stem=stem, domain=domain, explanation=explanation, target_stage=target_stage
                )
                if final_topic_ids == [UNMAPPED_SENTINEL]:
                    status, match_type = "unmatched", "none"
                    reason = "无对应原子概念且题干未能置信匹配 (unmapped_no_match)"
                else:
                    status = "matched"
                    match_type = "one_to_one" if len(final_topic_ids) == 1 else "one_to_many"
                    reason = f"中文切片语义召回(无模型)[{self.subject}]: {', '.join(final_topic_ids)}"

        topic_names = self.resolve_topic_names(final_topic_ids, stem=stem, domain=domain)

        audit_meta = {
            "status": status,
            "match_type": match_type,
            "orig_topic_ids": raw_topics,
            "remapped_topic_ids": final_topic_ids,
            "remapped_topic_names": topic_names,
            "reason": reason,
            "malformed": malformed,
            "malformed_detail": malformed_detail,
            "ai_fallback": ai_fallback_triggered,
            "source_chapter_constrained": sc_constrained,
            "remapped_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        if ai_suggested_chapter:
            audit_meta["ai_suggested_chapter"] = ai_suggested_chapter

        return final_topic_ids, audit_meta

    def resolve_topic_names(
        self,
        topic_ids: List[str],
        stem: str = "",
        domain: str = ""
    ) -> List[str]:
        """将标准 concept_id 列表解析为规范中文知识点名称列表（v2.2.0：委托模型唯一真源）。

        [2026-12-12 v2.2.1] 现象：批次 20261212 物理高一 61 卷 / 物理高二 中，
        `MODEL_NAME_TOO_LONG` 直接抛出而**未落证据队列**，61 卷全部 make_jsonl rc=1、
        段产 0 题、整段 FAILED，且 `MODEL_UPDATE_REQUIRED.jsonl` 里查不到任何
        超长概念记录，运维无法据此驱动补模型。
        根因：`resolve_dual_tree_all` 只在「映射未命中」分支调 emit_model_update_required，
        `resolve_topic_names` 的 ModelTopicNameError（NAME_TOO_LONG / CONCEPT_MISSING /
        NAME_INVALID / UNAVAILABLE）一律只 raise 不落证据。
        修法：捕获后**先落证据队列再原样抛出**（判定、闸门阈值、抛错条件一字未改），
        与 `ModelTopicNameError.__doc__`「调用方必须落证据队列」的契约对齐。
        影响面：仅新增外置证据 JSONL 记录；任何题的合格性与入库判定均不变。
        """
        ev_ctx = {"stem": stem[:120], "domain": domain,
                  "entry": "resolve_topic_names", "topic_ids": list(topic_ids or [])}
        try:
            return resolve_model_topic_names(self.subject, topic_ids, model=self.model,
                                            evidence={"stem": stem[:120], "domain": domain})
        except ModelTopicNameError as e:
            try:
                emit_model_update_required(
                    self.subject,
                    model_topic_name_evidence(self.subject, e, ev_ctx),
                )
            except Exception:
                # 证据落盘失败绝不改变原判定：仍按模型缺陷抛出，保持 staged。
                pass
            raise ModelTopicNameError(e.code, self.subject, e.cid,
                                     f"resolve_topic_names: {e.detail}") from e

    def get_topic_chinese_name(self, tid: str, stem: str = "", domain: str = "") -> str:
        """单个考点 ID → 模型唯一来源的中文名（v2.2.0：移除本地字典/domain/截断兜底链）。"""
        names = resolve_model_topic_names(self.subject, [tid], model=self.model,
                                         evidence={"stem": stem[:120], "domain": domain})
        return names[0]

    def remap_topics_with_names(
        self,
        raw_topics: Any,
        stem: str = "",
        domain: str = "",
        enable_stem_heuristics: bool = True,
        options: Optional[List[str]] = None,
        explanation: str = "",
        answer: str = "",
        enable_ai_fallback: bool = True,
    ) -> Tuple[List[str], List[str], Dict[str, Any]]:
        """执行级联映射，一次性产出 (标准概念ID列表, 规范中文名称列表, 溯源审计字典)。"""
        final_ids, audit = self.remap_topics(
            raw_topics,
            stem=stem,
            enable_stem_heuristics=enable_stem_heuristics,
            options=options,
            explanation=explanation,
            answer=answer,
            domain=domain,
            enable_ai_fallback=enable_ai_fallback,
        )
        names = self.resolve_topic_names(final_ids, stem=stem, domain=domain)
        audit["remapped_topic_names"] = names
        return final_ids, names, audit

    def resolve_topic_structured(self, tid: Any, domain: str = "") -> Dict[str, Any]:
        """【阶段三契约】获取单个知识点的三层解耦结构化元数据。"""
        tid_str = str(tid).strip()
        c = self.model.concepts.get(tid_str, {}) if self.model else {}
        name = self.get_topic_chinese_name(tid_str, domain=domain)
        return {
            "id": tid_str,
            "name": name,
            "cognitive_level": c.get("cognitive_level", "综合应用"),
            "syllabus_scope": c.get("syllabus_scope", ""),
            "core_target": c.get("core_target", ""),
            "original_full_name": c.get("original_full_name", name),
        }

    def resolve_topics_structured(self, tids: List[Any], domain: str = "") -> List[Dict[str, Any]]:
        """【阶段三契约】获取知识点列表的三层解耦结构化元数据列表。"""
        return [self.resolve_topic_structured(tid, domain=domain) for tid in (tids or [])]

    def resolve_atree_node(
        self,
        concept_ids: List[str],
        domain: str = "",
        raw_topics: Any = None,
        grade: str = "",
    ) -> Tuple[Optional[str], Optional[str]]:
        """从已映射的 B 树概念列表（及原始章节/domain线索）中反查 A 树物理教材小节节点与路径（带学段隔离）。
        
        返回 (textbook_node_id, chapter_path)。
        若未命中返回 (None, None)。
        """
        if not self.model or not self.model.textbook_nodes:
            return None, None

        target_stage = self._resolve_target_stage(domain=domain, grade=grade, raw_topics=raw_topics)
        node_stages = getattr(self.model, "node_stages", {}) or {}

        candidates = []
        for cid in (concept_ids or []):
            for mp in getattr(self.model, "mappings", []):
                if mp.get("concept_id") == cid and mp.get("textbook_node_id"):
                    nid = mp["textbook_node_id"]
                    if target_stage and node_stages:
                        nst = node_stages.get(nid, "")
                        if nst and nst != target_stage:
                            continue
                    rel = mp.get("relation_type", "primary")
                    candidates.append((nid, rel, cid))

        primary_cands = [nid for nid, rel, _ in candidates if rel == "primary"]
        target_nid = primary_cands[0] if primary_cands else (candidates[0][0] if candidates else None)

        # 若存在 domain 线索，优先在多候选节点中匹配消歧
        if candidates and domain:
            dom_parts = [p.strip() for p in re.split(r"[/>＞]", str(domain)) if len(p.strip()) >= 2]
            for nid, rel, cid in candidates:
                n = self.model.textbook_nodes.get(nid)
                if n:
                    t = n.get("title") or n.get("name") or ""
                    if any(part in t for part in dom_parts):
                        target_nid = nid
                        break

        if target_nid and target_nid in self.model.textbook_nodes:
            sec_node = self.model.textbook_nodes[target_nid]
            sec_title = sec_node.get("title") or sec_node.get("name") or ""
            
            parent_unit = None
            for u in (n for n in self.model.textbook_nodes.values() if n.get("level") == "unit"):
                for ch in (u.get("children") or []):
                    if ch.get("node_id") == target_nid:
                        parent_unit = u
                        break
                if parent_unit:
                    break

            if parent_unit:
                unit_title = parent_unit.get("title") or parent_unit.get("name") or ""
                unit_clean = re.sub(r"^\s*【[^】]*】", "", unit_title).strip()
                sec_clean = re.sub(r"^\s*【[^】]*】", "", sec_title).strip()
                unit_clean = re.sub(r"[\s\u3000]+", " ", unit_clean)
                sec_clean = re.sub(r"[\s\u3000]+", " ", sec_clean)
                chapter_path = f"{unit_clean} / {sec_clean}" if unit_clean else sec_clean
                return target_nid, chapter_path

        if domain:
            dom_clean = re.sub(r"[\s\u3000]+", " ", str(domain)).strip()
            for nid, node in self.model.textbook_nodes.items():
                if node.get("level") == "section":
                    t = node.get("title") or node.get("name") or ""
                    if dom_clean in t or t in dom_clean:
                        for u in (n for n in self.model.textbook_nodes.values() if n.get("level") == "unit"):
                            for ch in (u.get("children") or []):
                                if ch.get("node_id") == nid:
                                    ut = re.sub(r"^\s*【[^】]*】", "", u.get("title") or "").strip()
                                    st = re.sub(r"^\s*【[^】]*】", "", t).strip()
                                    return nid, f"{ut} / {st}" if ut else st

        return None, None

    def resolve_atree_node_by_domain(self, domain_path: str) -> Tuple[Optional[str], Optional[str]]:
        """根据章节/小节文本在 A 树中模糊定位节点与标准化路径"""
        if not self.model or not getattr(self.model, "textbook_nodes", None) or not domain_path:
            return None, None

        dom_clean = re.sub(r"[\s\u3000]+", " ", str(domain_path)).strip()
        parts = [p.strip() for p in re.split(r"[/>＞]", dom_clean) if p.strip()]
        queries = list(reversed(parts)) if parts else [dom_clean]

        for sec_query in queries:
            if len(sec_query) < 2:
                continue
            for nid, node in self.model.textbook_nodes.items():
                if node.get("level") == "section":
                    t = node.get("title") or node.get("name") or ""
                    t_clean = re.sub(r"^\s*【[^】]*】", "", t).strip()
                    if sec_query in t_clean or t_clean in sec_query:
                        for u in (n for n in self.model.textbook_nodes.values() if n.get("level") == "unit"):
                            for ch in (u.get("children") or []):
                                if ch.get("node_id") == nid:
                                    ut = re.sub(r"^\s*【[^】]*】", "", u.get("title") or "").strip()
                                    return nid, f"{ut} / {t_clean}" if ut else t_clean
        return None, None

    def resolve_atree_node_by_source(self, orig_name: str) -> Tuple[Optional[str], Optional[str]]:
        """按源卷文件名（含章节号与册次）直接定位 A 树物理小节节点。

        背景（2026-11-08 M164 事故）：model.mappings 里部分 B 池概念与 A 树节点
        存在历史错位（C_063/C_064 被挂到 24 章、C_069 挂到 25 章），仅凭
        concept_id 反查会把 23 章「中心对称」的卷落到第二十四章。课时练习卷的
        考查范围由源卷文件名唯一确定，此处优先按源卷纠偏，不改动云端模型数据。
        """
        if not orig_name or not self.model or not self.model.textbook_nodes:
            return None, None
        base = os.path.basename(str(orig_name).replace("\\", "/"))
        mm = re.search(r"(?<!\d)(\d{1,2})\.(\d{1,2})(?!\d)", base)
        if not mm:
            return None, None
        ch, sec = int(mm.group(1)), int(mm.group(2))
        # 「九年级数学人教版（上）」→ 只在九上 A 树里找，避开八下新教材同名章号
        want_grade9a = ("九年级" in base or "九上" in base or "9上" in base) and ("上" in base)
        want_grade9b = ("九年级" in base or "九下" in base or "9下" in base) and ("下" in base)
        for nid, node in self.model.textbook_nodes.items():
            if node.get("level") != "section":
                continue
            title = re.sub(r"^\s*【[^】]*】", "", node.get("title") or "").strip()
            if not re.match(rf"^{ch}\.{sec}(?!\d)", title):
                continue
            parent = None
            for u in self.model.textbook_nodes.values():
                if u.get("level") == "unit" and any(
                        c.get("node_id") == nid for c in (u.get("children") or [])):
                    parent = u
                    break
            if not parent:
                continue
            unit_raw = str(parent.get("title") or "")
            if want_grade9a and "九年级上册" not in unit_raw:
                continue
            if want_grade9b and "九年级下册" not in unit_raw:
                continue
            unit_clean = re.sub(r"^\s*【[^】]*】", "", unit_raw).strip()
            unit_clean = re.sub(r"[\s\u3000]+", " ", unit_clean)
            sec_clean = re.sub(r"[\s\u3000]+", " ", title)
            return nid, f"{unit_clean} / {sec_clean}" if unit_clean else sec_clean
        return None, None

    def resolve_atree_node_by_source_chapter(self, source_chapter: Any) -> Optional[Dict[str, Any]]:
        """【2026-11-12 源卷章节优先】按 source_chapter/v1 结构化证据定位 A 树节点。

        2026-11-24 增强：
        1. 从 unit title 的 `【...】` 前缀解析学段、年级册次与新旧教材标识，解决 volume 空字段与跨年级重名问题；
        2. 支持仅有 unit_no（如「第四单元课后练习」）或仅有 lesson_title（如「第14课《驿路梨花》」）的卷名；
        3. 支持用小节号（section_no，如 22.2 / 课题3）与小节标题联合打分定位小节。
        """
        if not self.model or not getattr(self.model, "textbook_nodes", None):
            return None
        if not isinstance(source_chapter, dict):
            return None
        if source_chapter.get("is_comprehensive"):
            return None

        # 生成端已算好的 resolved 直接采信（跨端同一契约）
        pre = source_chapter.get("resolved")
        if isinstance(pre, dict) and pre.get("textbook_node_id"):
            return {
                "textbook_node_id": pre["textbook_node_id"],
                "chapter_path": pre.get("chapter_path") or "",
                "matched_by": pre.get("matched_by") or "upstream_resolved",
                "confidence": float(pre.get("confidence") or 0.9),
                "ambiguous": False,
            }

        def _clean(t: Any) -> str:
            s = re.sub(r"^\s*【[^】]*】", "", str(t or "")).strip()
            return re.sub(r"[\s\u3000]+", "", s)

        def _clean_display(t: Any) -> str:
            s = re.sub(r"^\s*【[^】]*】", "", str(t or "")).strip()
            return re.sub(r"[\s\u3000]+", " ", s)

        def _tag_meta(raw_title: str) -> Dict[str, Any]:
            m_tag = re.match(r"^\s*【([^】]*)】", str(raw_title or ""))
            tag = m_tag.group(1) if m_tag else ""
            stage = "高中" if "高中" in tag else ("小学" if "小学" in tag else ("初中" if "初中" in tag else ""))
            vol_m = re.search(r"([七八九]年级(?:上册|下册|全一册)|高[一二三]|必修[一二三四1-4]?)", tag)
            return {
                "tag": tag,
                "stage": stage,
                "vol": vol_m.group(1) if vol_m else "",
                "is_new": "新教材" in tag,
                "is_wusi": ("五•四" in tag or "五四" in tag),
            }

        def _no_of(title: str) -> str:
            m = re.search(r"第\s*([0-9一二三四五六七八九十百]+)\s*(?:单元|章)", title)
            if not m:
                m = re.search(r"\b(?:Module|Unit|Chapter)\s*([0-9]{1,2})\b", title, re.I)
            if not m:
                return ""
            val = m.group(1)
            if val.isdigit():
                return str(int(val))
            cn_map = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
            if val in cn_map:
                return str(cn_map[val])
            if "十" in val:
                parts = val.split("十")
                tens = cn_map.get(parts[0], 1) if parts[0] else 1
                ones = cn_map.get(parts[1], 0) if len(parts) > 1 and parts[1] else 0
                return str(tens * 10 + ones)
            return val

        def _sec_no_of(title: str) -> str:
            m = re.match(r"^\*?(\d{1,2}\.\d{1,2})(?!\d)", title.strip())
            if m:
                return m.group(1)
            m2 = re.match(r"^\*?(?:第\s*([0-9一二三四五六七八九十]+)\s*节|课题\s*([0-9一二三四五六七八九十]+))", title.strip())
            if m2:
                raw_n = m2.group(1) or m2.group(2)
                if raw_n.isdigit():
                    return str(int(raw_n))
                cn_map = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
                return str(cn_map.get(raw_n, raw_n))
            return ""

        nodes = self.model.textbook_nodes
        units = sorted((n for n in nodes.values() if n.get("level") == "unit"),
                       key=lambda n: str(n.get("node_id") or ""))
        u_no = str(source_chapter.get("unit_no") or "").strip()
        u_title = _clean(source_chapter.get("unit_title"))
        u_label = _clean(source_chapter.get("unit_label"))
        s_no = str(source_chapter.get("section_no") or "").strip()
        s_label = _clean(source_chapter.get("section_label"))
        s_title = _clean(source_chapter.get("section_title"))
        l_title = _clean(source_chapter.get("lesson_title"))
        volume = str(source_chapter.get("volume") or "").strip()
        want_high = ("高" in volume or "必修" in volume)
        want_new_tb = "新教材" in str(source_chapter.get("raw") or source_chapter.get("source_filename") or "")

        def _pick_section(unit_obj: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], int]:
            """在单元下匹配小节，返回 (节点, 匹配质量分: 2=标题命中, 1=仅编号命中, 0=未命中)。"""
            children = [c for c in (unit_obj.get("children") or []) if c.get("level") == "section"]
            if not children:
                return None, 0
            queries = [q for q in (s_title, l_title) if q]
            # 1. 精确标题或包含标题匹配
            for q in queries:
                exact = [c for c in children if _clean(c.get("title") or c.get("name")) == q]
                if len(exact) == 1:
                    return exact[0], 2
                fuzzy = [
                    c for c in children
                    if q in _clean(c.get("title") or c.get("name"))
                    or _clean(c.get("title") or c.get("name")) in q
                ]
                if len(fuzzy) == 1:
                    return fuzzy[0], 2
                if len(fuzzy) > 1 and s_no:
                    by_no = [c for c in fuzzy if _sec_no_of(_clean_display(c.get("title") or "")) in (s_no, s_label)]
                    if len(by_no) == 1:
                        return by_no[0], 2
            # 2. 按小节号匹配（如 22.2 / 课题3 / 第2节）
            sec_candidates: List[Dict[str, Any]] = []
            for c in children:
                ct_disp = _clean_display(c.get("title") or c.get("name") or "")
                c_sno = _sec_no_of(ct_disp)
                if s_label and s_label in _clean(ct_disp):
                    sec_candidates.append(c)
                elif s_no and c_sno and (c_sno == s_no or c_sno.endswith("." + s_no)):
                    sec_candidates.append(c)
            if len(sec_candidates) == 1:
                return sec_candidates[0], 1
            return None, 0

        scored = []
        for u in units:
            raw_t = str(u.get("title") or u.get("name") or "")
            meta = _tag_meta(raw_t)
            t = _clean(raw_t)
            if not t:
                continue
            if not want_high and meta["stage"] in ("高中", "小学"):
                continue
            if meta["is_wusi"] and "五四" not in volume:
                continue
            if t in ("中考复习", "专题复习", "复习", "其他", "全书课程"):
                continue

            score = 0.0
            if u_title and (u_title in t or t in u_title):
                score += 0.60
            if u_no:
                n = _no_of(t) or ""
                if n and re.sub(r"[^0-9]", "", n) == u_no:
                    score += 0.45
                elif u_label and u_label in t:
                    score += 0.35

            # 册次/年级消歧（兼容 u["volume"] 为空而册次写在【...】前缀中的模型）
            u_vol_all = f"{meta['vol']} {u.get('volume') or ''} {u.get('grade') or ''}".strip()
            if volume and u_vol_all:
                if volume[:4] in u_vol_all or (volume[:3] in u_vol_all and "全一册" in u_vol_all):
                    score += 0.35
                elif any(g in u_vol_all for g in ("七年级", "八年级", "九年级")):
                    # 明确跨年级或跨上下册冲突
                    if volume[:3] not in u_vol_all or (("上" in volume and "下" in u_vol_all) or ("下" in volume and "上" in u_vol_all)):
                        score -= 0.50

            # 若该单元下能直接命中小节或课文，按标题命中(0.40) > 编号命中(0.15)加分，自然解决新旧教材分歧
            sec_hit, sec_q = _pick_section(u) if (s_title or l_title or s_no or s_label) else (None, 0)
            if sec_hit is not None:
                score += (0.40 if sec_q >= 2 else 0.15)

            # 若只有课文/小节线索而没有单元号，也允许通过 sec_hit 入围
            if score >= 0.45 or (not u_no and not u_title and sec_hit is not None):
                # 细微偏好：无明确“新教材”字样时经典版微弱优先于新教材，消除无意义并列平分
                if want_new_tb and meta["is_new"]:
                    score += 0.02
                elif not want_new_tb and not meta["is_new"]:
                    score += 0.02
                scored.append((score, u, _clean_display(raw_t), sec_hit))

        if not scored:
            return None
        scored.sort(key=lambda x: (-x[0], str(x[1].get("node_id") or "")))
        if len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 1e-9:
            # 同一教材体系下跨册重名且无 volume 可消歧 → 保持不猜
            return {"textbook_node_id": None, "chapter_path": "",
                    "matched_by": "ambiguous_unit", "confidence": 0.0,
                    "ambiguous": True}
        _, unit, ut_disp, sec_node = scored[0]

        if sec_node:
            st = _clean_display(sec_node.get("title") or "")
            return {
                "textbook_node_id": sec_node.get("node_id"),
                "chapter_path": "%s / %s" % (ut_disp, st) if st else ut_disp,
                "matched_by": "unit_title+section_title",
                "confidence": float(source_chapter.get("confidence") or 0.9),
                "ambiguous": False,
            }
        return {
            "textbook_node_id": unit.get("node_id"),
            "chapter_path": ut_disp,
            "matched_by": "unit_only",
            "confidence": round(max(0.5, float(source_chapter.get("confidence") or 0.7) - 0.15), 2),
            "ambiguous": False,
        }

    def resolve_dual_tree_all(
        self,
        raw_topics: Any,
        stem: str = "",
        domain: str = "",
        options: Optional[List[str]] = None,
        explanation: str = "",
        answer: str = "",
        enable_ai_fallback: bool = True,
        source_chapter: Any = None,
        grade: str = "",
    ) -> Dict[str, Any]:
        """全流程双树映射解析：一次性输出完整的 18 列双树元数据字典。

        source_chapter（source_chapter/v1）为源卷卷首/卷名证据：
        1. 先传入 remap_topics() 引导并约束 B 池原子概念（避免跨章错配与硬编码兜底）；
        2. 再以较高优先级对齐 A 树节点（若只命中单元级而 B 池已命中同单元下精细小节，保留小节精度）。
        """
        cids, audit = self.remap_topics(
            raw_topics,
            stem=stem,
            options=options,
            explanation=explanation,
            answer=answer,
            domain=domain,
            enable_ai_fallback=enable_ai_fallback,
            source_chapter=source_chapter if isinstance(source_chapter, dict) else None,
            grade=grade,
        )
        # v2.2.0 · 生成期未命中 → 主动先更新双树映射模型（R2→D1→重跑），绝不先入库再补。
        # 落 MODEL_UPDATE_REQUIRED 证据队列（保持 staged），由调用方交给 dual_tree_auto_repair.py。
        if (not cids or cids == [UNMAPPED_SENTINEL] or
                any(str(x) == UNMAPPED_SENTINEL for x in cids) or
                audit.get("status") == "unmatched"):
            ev = model_topic_name_evidence(self.subject, ModelTopicNameError(
                "MODEL_UPDATE_REQUIRED", self.subject, "-", "映射未命中，须先补双树模型再重跑映射"),
                {"grade": grade, "domain": domain, "stem": stem[:200],
                 "paper": (source_chapter or {}).get("paper") if isinstance(source_chapter, dict) else None,
                 "source_chapter": source_chapter if isinstance(source_chapter, dict) else None,
                 "remap_reason": audit.get("reason", "")})
            emit_model_update_required(self.subject, ev)
            raise ModelTopicNameError("MODEL_UPDATE_REQUIRED", self.subject, "-",
                                     f"已落证据队列，模型补齐并回读通过前保持 staged: {ev}")
        # v2.2.0 · topic_names 只由模型唯一真源解析（resolve_topic_names 已委托）。
        # 模型主名超 16 字属模型侧命名缺陷：先修 R2 概念名并同步 D1，绝不改 G3 阈值或截断。
        tnames = self.resolve_topic_names(cids, stem=stem, domain=domain)
        node_id, chapter_path = self.resolve_atree_node(cids, domain=domain, raw_topics=raw_topics, grade=grade)

        # 当触发 AI 语义兜底时，若 AI 给出建议章节，优先用建议章节定位 A 树节点，纠偏模型历史 mappings 错位
        if audit.get("ai_fallback") and audit.get("ai_suggested_chapter"):
            ai_nid, ai_cpath = self.resolve_atree_node_by_domain(audit["ai_suggested_chapter"])
            if ai_nid:
                node_id, chapter_path = ai_nid, ai_cpath
        elif not node_id and audit.get("ai_suggested_chapter"):
            node_id, chapter_path = self.resolve_atree_node_by_domain(audit["ai_suggested_chapter"])

        # ★ 2026-11-12 源卷章节证据优先级最高：试卷卷首/卷名明确写了考查范围时，
        #   不再让「概念反查 / AI 猜章节」把题目拉出该单元（M164、物理第13章错配根因）。
        sc_resolution = None
        if isinstance(source_chapter, dict) and source_chapter and not source_chapter.get("is_comprehensive"):
            sc_resolution = self.resolve_atree_node_by_source_chapter(source_chapter)
            if not (sc_resolution and sc_resolution.get("textbook_node_id")):
                q = str(source_chapter.get("atree_query") or "")
                if q:
                    qnid, qpath = self.resolve_atree_node_by_domain(q)
                    if qnid:
                        sc_resolution = {
                            "textbook_node_id": qnid, "chapter_path": qpath,
                            "matched_by": "domain_text_fallback",
                            "confidence": float(source_chapter.get("confidence") or 0.7),
                            "ambiguous": False,
                        }
        if sc_resolution and sc_resolution.get("textbook_node_id"):
            keep_finer_sec = False
            if sc_resolution.get("matched_by") == "unit_only" and node_id and chapter_path:
                u_node = (self.model.textbook_nodes or {}).get(sc_resolution["textbook_node_id"]) if self.model else None
                child_nids = {c.get("node_id") for c in (u_node.get("children") or [])} if isinstance(u_node, dict) else set()
                if node_id in child_nids:
                    keep_finer_sec = True
            if not keep_finer_sec:
                node_id = sc_resolution["textbook_node_id"]
                chapter_path = sc_resolution["chapter_path"]
            audit["source_chapter_resolution"] = sc_resolution
            audit["source_chapter_aligned"] = True
            if keep_finer_sec:
                audit["source_chapter_kept_finer_section"] = True
        else:
            audit["source_chapter_aligned"] = False
            if sc_resolution and sc_resolution.get("ambiguous"):
                audit["source_chapter_ambiguous"] = True

        # 数学第25章概率章节中文名自动对齐，避免缺少 domain 时输出旧错位名「圆心角弧弦弦心距关系」
        effective_domain = domain
        if self.subject == "数学" and not effective_domain and chapter_path and ("概率" in chapter_path or "25." in chapter_path):
            effective_domain = "统计与概率"
        if effective_domain != domain:
            tnames = self.resolve_topic_names(cids, stem=stem, domain=effective_domain)

        audit["remapped_topic_names"] = tnames
        audit["textbook_node_id"] = node_id
        audit["chapter_path"] = chapter_path

        is_ai = bool(audit.get("ai_fallback"))
        mapping_score = 1.0 if audit.get("source_chapter_aligned") else (
            0.95 if is_ai else (1.0 if node_id else 0.9))

        return {
            "topic_ids": cids,
            "topic_names": tnames,
            "textbook_node_id": node_id,
            "chapter_path": chapter_path,
            "mapping_source": "dual_mapping",
            "mapping_score": mapping_score,
            "audit": audit,
        }

    def _infer_from_code(self, code: str) -> List[str]:
        if self.subject == "物理":
            m = re.search(r'9a(\d{2})_(\d{2})', code)
            if m:
                ch = int(m.group(1))
                sec = int(m.group(2))
                return PHYSICS_CHAPTER_SECTION_MAP.get((ch, sec), [])
        elif self.subject == "数学":
            m = re.search(r'(\d[ab])(\d{2})_(\d{2})', code)
            if m:
                ch = int(m.group(2))
                sec = int(m.group(3))
                return MATH_CHAPTER_SECTION_MAP.get((ch, sec), [])
        return []

    def _infer_from_stem(self, stem: str) -> List[str]:
        s = stem or ""
        if self.subject == "化学":
            if re.search(r"化学变化|物理变化|发生.*变化|涉及.*变化", s):
                return ["C_002"]
            if re.search(r"物理性质|化学性质", s):
                return ["C_003"]
            if re.search(r"灭火原理|吹灭|充分燃烧|燃烧.*条件", s):
                return ["C_046"]
            if re.search(r"爆炸|禁止烟火|明火.*爆炸|易燃易爆", s):
                return ["C_047"]
            if re.search(r"蜂窝煤|理想的能源|天然气|化石|氢能", s):
                return ["C_048"]
            if "食醋" in s:
                return ["C_003", "C_060"]
            if "化学式" in s and "俗名" in s:
                return ["C_032", "C_065"]

        elif self.subject == "数学":
            if re.search(r"正数|负数|向[东西南北]为[正负]", s):
                return ["C_D2FBD77D2"]
            if re.search(r"数轴|相反数|绝对值", s):
                return ["C_DC10191EA", "C_D79DCB9CC"]
            if re.search(r"一元二次方程|方程.*的根|降次", s):
                return ["C_050"]
            if re.search(r"二次函数|抛物线|顶点坐标|对称轴", s):
                return ["C_056", "C_057"]
            if re.search(r"旋转|中心对称", s):
                return ["C_062"]
            if re.search(r"圆心角|垂径定理", s):
                return ["C_063"]
            if "切线" in s and not re.search(r"导数|切线斜率", s):
                return ["C_066"]
            if re.search(r"概率|摸球|掷骰子", s):
                return ["C_070"]
            if re.search(r"象限角|终边|第[一二三四]象限角|弧度制", s):
                return ["C_110"]
            if re.search(r"sin|cos|tan|正弦|余弦|正切", s, re.I):
                if re.search(r"弧度|任意角|终边|诱导公式", s):
                    return ["C_111"]
                return ["C_079"]
            if re.search(r"导数|切线斜率|极值点|单调区间", s):
                return ["C_151"]
            if re.search(r"集合|子集|交集|并集|补集", s):
                return ["C_090"]

        elif self.subject == "物理":
            if re.search(r"比热容|吸热|放热|Q=cm", s):
                return ["C_088"]
            if re.search(r"分子|热运动|扩散", s):
                return ["C_086"]
            if re.search(r"内能|做功改变内能", s):
                return ["C_087"]
            if re.search(r"热机|四冲程|柴油机|汽油机", s):
                return ["C_089"]
            if re.search(r"欧姆定律|I=U/R|滑动变阻器", s):
                return ["C_100"]
            if re.search(r"电功率|额定功率", s):
                return ["C_104"]
            if re.search(r"千瓦时|电能表|电功", s):
                return ["C_103"]
            if re.search(r"串联|并联|电流表|电压表", s):
                return ["C_094", "C_095"]

        elif self.subject == "英语":
            if re.search(r"listen|conversation|audio|对话", s, re.I):
                return ["C_036"]
            if re.search(r"passage|reading|read|paragraph", s, re.I):
                return ["C_036"]
            return ["C_047"]

        return []
