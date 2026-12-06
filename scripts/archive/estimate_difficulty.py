# -*- coding: utf-8 -*-
"""K12 试题难度评估与 P 值预估标定工具（基于 BARS 四维量规与三层群体认知仿真）。

在无真实海量作答数据可用的冷启动阶段，通过构造强约束 Prompt 与自洽性验证器，
避免大语言模型的知识诅咒、尾数偏好（吉利数）、方差压缩和内部逻辑断层。
详细规范参见 @references/difficulty_estimation_spec.md。
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

VALID_DIFFICULTIES = ("易", "较易", "中", "较难", "难")

# 难度档位到预估 P 值的理论自洽区间 [min_p, max_p)
DIFF_TO_P_RANGE = {
    "易": (0.85, 1.00),
    "较易": (0.70, 0.85),
    "中": (0.50, 0.70),
    "较难": (0.30, 0.50),
    "难": (0.00, 0.30),
}

# BARS 四维总分 (4~20分) 到难度的参考基准
BARS_TOTAL_TO_DIFF = {
    (4, 7): "易",
    (8, 10): "较易",
    (11, 14): "中",
    (15, 17): "较难",
    (18, 20): "难",
}


@dataclass
class DifficultyEvaluationResult:
    """试题难度评估结构化结果。"""
    raw_response: Dict[str, Any]
    difficulty: str
    estimated_p_value: float
    bars_dimensions: Dict[str, int]
    bars_total: int
    cohort_e: Tuple[float, float, float]  # (e1, e2, e3)
    calculated_p: float
    bloom_level: str
    misconceptions: List[str]
    is_valid: bool
    validation_errors: List[str] = field(default_factory=list)


def build_difficulty_prompt(
    subject: str,
    grade: str,
    stem: str,
    options: Optional[List[str]] = None,
    solution: Optional[str] = None,
    q_type: str = "single_choice",
    semester: str = "全学年",
) -> str:
    """构造用于评估试题难度与 P 值的强约束 Prompt。"""
    opt_str = ""
    if options:
        opt_str = "\n【选项】：\n" + "\n".join(options)

    sol_str = ""
    if solution:
        sol_str = f"\n【参考解析/答案】：\n{solution}"

    prompt = f"""你是一名拥有15年一线教学经验的 K12 学科命题与教育测量学权威专家。
你的任务是对以下一道【{grade} {subject}（{semester}）】试题进行深度认知特征解构，并严格评定其单题精细难度（5档枚举）与预估通过率/得分率（P值）。

【待评估试题】：
题型：{q_type}
题干：{stem}{opt_str}{sol_str}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
【核心评估铁律（必须严格执行，违规将导致输出被系统驳回）】：
1. 【挂载认知沙箱】：
   - 必须严格锁死在【{grade} {subject}】课标与教材定理库内解题。
   - 严禁调用高年级/大学超纲工具（如初中几何禁止建系/余弦定理、代数禁止洛必达/微积分，初中物理禁止动量守恒/电桥微积分）。
   - 必须以真实中等学生的推导步数与运算负荷为准，严禁以成人的跳步直觉低估难度。

2. 【双通道解题扫描】：
   - 通道 A：提炼破题关键思维拐点（Aha Moment）与模型构建路径。
   - 通道 B：排查考场非智力失分点（文字阅读负荷、否定式设问、隐蔽单位换算、代数负号负迁移、学生典型伪前概念冲突）。

3. 【四维 BARS 行为锚定量规评分（各 1~5 整数）】：
   - reasoning_steps（思维推导步数）：1分单步代入公式；2分双步串联；3分3~4步联立网络；4分5步以上含分类讨论；5分多状态极值/复杂开放探究。
   - knowledge_integration（知识融合度）：1分单一原子考点；2分同单元相邻两考点；3分同模块多知识点融合；4分跨两大模块交叉；5分跨三大模块或数理综合。
   - condition_obscurity（条件隐蔽性与转化成本）：1分全显性直接给数值；2分简单读图/单位换算；3分含1个关键隐含条件/临界点；4分多重干扰/滑片未知临界；5分深层逆向反推或实验故障证伪。
   - reading_load（阅读与符号抽象负荷）：1分<60字极简单一设问；2分60~150字标准原理图；3分150~300字生活情境建模；4分300~500字高密度多图表；5分>500字长篇材料/复杂新定义。

4. 【三层群体认知加权仿真推演】：
   - 基础层学生（下分位 25%）：公式直觉驱动、易受前概念误导，预估得分期望 e1_basic (0.0~1.0)
   - 中等层学生（中分位 50%）：常规模型熟练、隐蔽条件或3+步推导易卡壳，预估得分期望 e2_medium (0.0~1.0)
   - 拔尖层学生（上分位 25%）：突破 Aha Moment、具备逆向抽象推导力，预估得分期望 e3_advanced (0.0~1.0)
   - 【综合 P 值计算公式】：estimated_p_value = 0.25 * e1_basic + 0.50 * e2_medium + 0.25 * e3_advanced（保留两位小数）

5. 【难度 5 档与 P 值区间绝对自洽】：
   - "易": P in [0.85, 1.00]（BARS 总分通常 4~7 分）
   - "较易": P in [0.70, 0.85)（BARS 总分通常 8~10 分）
   - "中": P in [0.50, 0.70)（BARS 总分通常 11~14 分）
   - "较难": P in [0.30, 0.50)（BARS 总分通常 15~17 分）
   - "难": P in [0.00, 0.30]（BARS 总分通常 18~20 分）
   严禁出现难度标签与 P 值脱节，严禁敷衍输出 0.50、0.60、0.70 等粗暴整十吉利数。

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
【输出格式要求】：
必须输出且仅输出严格符合下述 JSON 结构的合法 JSON 字符串，禁止包裹任何 Markdown 说明：
{{
  "sandbox_check": "沙箱合规确认说明",
  "solution_analysis": {{
    "aha_moment": "思维突破关键点说明",
    "step_count": 3,
    "solution_outline": "解题核心脉络简述"
  }},
  "bars_dimensions": {{
    "reasoning_steps": 3,
    "knowledge_integration": 2,
    "condition_obscurity": 3,
    "reading_load": 2,
    "total_score": 10
  }},
  "cohort_simulation": {{
    "e1_basic": 0.20,
    "e2_medium": 0.65,
    "e3_advanced": 0.90,
    "simulation_rationale": "三层群体失分推演说明"
  }},
  "difficulty": "较易",
  "estimated_p_value": 0.60,
  "bloom_level": "应用",
  "misconceptions": ["常见错误1", "常见错误2"]
}}
"""
    return prompt


def validate_difficulty_evaluation(data: Dict[str, Any]) -> DifficultyEvaluationResult:
    """严格校验大模型输出的评估结果是否自洽，发现幻觉与断层。"""
    errors: List[str] = []

    # 1. 基础字段完整性校验
    required_keys = (
        "difficulty", "estimated_p_value", "bars_dimensions",
        "cohort_simulation", "bloom_level",
    )
    for k in required_keys:
        if k not in data:
            errors.append(f"缺失必填键: {k}")

    diff = str(data.get("difficulty", "")).strip()
    if diff not in VALID_DIFFICULTIES:
        errors.append(f"难度标签非法: '{diff}'，必须严格为 {VALID_DIFFICULTIES} 之一")

    try:
        p_val = float(data.get("estimated_p_value", -1.0))
    except (ValueError, TypeError):
        p_val = -1.0
        errors.append("estimated_p_value 无法转换为有效浮点数")

    if not (0.0 <= p_val <= 1.0):
        errors.append(f"estimated_p_value 超出合法范围 [0, 1]: {p_val}")

    # 2. BARS 维度得分校验
    bars = data.get("bars_dimensions", {})
    r_step = bars.get("reasoning_steps", 0)
    k_int = bars.get("knowledge_integration", 0)
    c_obs = bars.get("condition_obscurity", 0)
    r_load = bars.get("reading_load", 0)
    total_bars = bars.get("total_score", 0)

    for dim_name, val in [
        ("reasoning_steps", r_step),
        ("knowledge_integration", k_int),
        ("condition_obscurity", c_obs),
        ("reading_load", r_load),
    ]:
        if not isinstance(val, int) or not (1 <= val <= 5):
            errors.append(f"BARS 维度 {dim_name} 必须为 1~5 整数，实测: {val}")

    calc_total = r_step + k_int + c_obs + r_load
    if total_bars != calc_total:
        errors.append(f"BARS total_score 算术不一致: 声明={total_bars}, 实算={calc_total}")

    # 3. 三层群体仿真算术校验
    cohort = data.get("cohort_simulation", {})
    e1 = float(cohort.get("e1_basic", -1.0))
    e2 = float(cohort.get("e2_medium", -1.0))
    e3 = float(cohort.get("e3_advanced", -1.0))

    for e_name, e_val in [("e1_basic", e1), ("e2_medium", e2), ("e3_advanced", e3)]:
        if not (0.0 <= e_val <= 1.0):
            errors.append(f"群体期望 {e_name} 必须在 [0.0, 1.0]，实测: {e_val}")

    # 认知能力单调递增约束: e1 <= e2 <= e3
    if not (e1 <= e2 + 0.05 and e2 <= e3 + 0.05):
        errors.append(f"群体得分期望违背认知常理 (应 e1 <= e2 <= e3): e1={e1}, e2={e2}, e3={e3}")

    calc_p = round(0.25 * e1 + 0.50 * e2 + 0.25 * e3, 2)
    if abs(p_val - calc_p) > 0.03:
        errors.append(
            f"预估 P 值与群体加权算术不一致: 声明 P={p_val}, 实算 0.25*e1+0.5*e2+0.25*e3 = {calc_p}"
        )

    # 4. 难度枚举与 P 值区间映射一致性
    if diff in DIFF_TO_P_RANGE:
        min_p, max_p = DIFF_TO_P_RANGE[diff]
        # 允许微小浮动 0.02
        if not (min_p - 0.02 <= p_val <= max_p + 0.02):
            errors.append(
                f"难度 '{diff}' 与预估 P 值 {p_val} 脱节 (应落在 [{min_p}, {max_p}])"
            )

    # 5. 常见吉利数警示（软性或硬性检查）
    # 若恰好落入整十数，记录留痕
    is_round_ten = abs(p_val * 10 - round(p_val * 10)) < 1e-4

    is_valid = len(errors) == 0
    return DifficultyEvaluationResult(
        raw_response=data,
        difficulty=diff,
        estimated_p_value=p_val,
        bars_dimensions=bars,
        bars_total=calc_total,
        cohort_e=(e1, e2, e3),
        calculated_p=calc_p,
        bloom_level=str(data.get("bloom_level", "")),
        misconceptions=list(data.get("misconceptions", [])),
        is_valid=is_valid,
        validation_errors=errors,
    )


def parse_and_validate_ai_response(text: str) -> DifficultyEvaluationResult:
    """从大模型原始文本中提取 JSON 并执行严谨校验。"""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
    except Exception as e:
        # 正则贪婪匹配首个完整 JSON 对象
        m = re.search(r"\{[\s\S]*\}", cleaned)
        if m:
            try:
                parsed = json.loads(m.group(0))
            except Exception as e2:
                return DifficultyEvaluationResult(
                    raw_response={},
                    difficulty="中",
                    estimated_p_value=0.6,
                    bars_dimensions={},
                    bars_total=0,
                    cohort_e=(0.0, 0.0, 0.0),
                    calculated_p=0.0,
                    bloom_level="应用",
                    misconceptions=[],
                    is_valid=False,
                    validation_errors=[f"JSON 解析失败: {e2}"],
                )
        else:
            return DifficultyEvaluationResult(
                raw_response={},
                difficulty="中",
                estimated_p_value=0.6,
                bars_dimensions={},
                bars_total=0,
                cohort_e=(0.0, 0.0, 0.0),
                calculated_p=0.0,
                bloom_level="应用",
                misconceptions=[],
                is_valid=False,
                validation_errors=[f"未找到有效 JSON 结构: {e}"],
            )
    return validate_difficulty_evaluation(parsed)


# ── 自测 Demo ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    demo_sample = {
        "sandbox_check": "初中九年级物理欧姆定律与串联电路，符合沙箱范围",
        "solution_analysis": {
            "aha_moment": "识别滑片向右移动导致总电阻增大，分析定值电阻两端电压降低",
            "step_count": 3,
            "solution_outline": "R_p增大 -> R_total增大 -> I减小 -> U_1=I*R_1减小",
        },
        "bars_dimensions": {
            "reasoning_steps": 3,
            "knowledge_integration": 2,
            "condition_obscurity": 3,
            "reading_load": 2,
            "total_score": 10,
        },
        "cohort_simulation": {
            "e1_basic": 0.20,
            "e2_medium": 0.65,
            "e3_advanced": 0.92,
            "simulation_rationale": "基础生常在动态电路反向变化时误选电流增大；中等生多能正向判断",
        },
        "difficulty": "中",
        "estimated_p_value": 0.61,
        "bloom_level": "应用",
        "misconceptions": ["误以为滑片向右滑动电阻变小", "漏看电压表测量对象"],
    }

    res = validate_difficulty_evaluation(demo_sample)
    print("Demo 自检结果:")
    print(f"  通过: {res.is_valid}")
    print(f"  难度: {res.difficulty}")
    print(f"  预估 P 值: {res.estimated_p_value} (实算: {res.calculated_p})")
    print(f"  BARS 总分: {res.bars_total}")
    if res.validation_errors:
        print(f"  错误清单: {res.validation_errors}")
    else:
        print("  所有规则与算术闭环完全自洽！")
