# -*- coding: utf-8 -*-
"""动态负样本自进化注入与生成闭环引擎 (dynamic_evolution_injector.py)

核心职责:
--------
1. Meta-Reflector 元反思引擎:
   - 消费来自 BadCaseVaultManager 的 READY_FOR_EVOLUTION 缺陷集群；
   - 调用本地 LLM (gemini-3.8-flash-high) 逆向推导失误根因，提炼出:
     * negative_instruction: 一句话高严密反面禁令
     * minimal_contrast_pair: 最小对比正负样本对 (Bad vs Corrected)
     * prompt_patch: 针对生成器约束分支的精准 Diff
2. 动态负样本检索与装配 (Level 1 热更新):
   - 维护 references/active_negative_bank.json 动态激活负样本库；
   - 在题目生成期，根据 (学科, 题型, 考点/关键词) 动态召回 Top-K 相关负样本，
     注入到 Prompt 的 <negative_constraints> 上下文，达成无感防御。
3. 试题生成闭环包装器 (EvolvingQuestionGenerator):
   - 动态拼接「基础大纲 + 检索到的负样本对 + 双映射概念要求」，生成候选试题；
   - 返回结构化试题 JSON，打通与 qc_gate_ai_v2 的全自动自愈闭环。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))
_SKILL_ROOT = os.path.dirname(_HERE)
_DEFAULT_BANK_PATH = os.path.join(_SKILL_ROOT, "references", "active_negative_bank.json")
_DEFAULT_VAULT_PATH = os.path.join(_SKILL_ROOT, "references", "bad_case_vault.json")

# 引入已有基础设施
try:
    from attribution_router import BadCaseVaultManager
except ImportError:
    from scripts.attribution_router import BadCaseVaultManager

try:
    from qc_gate_ai_v2 import LLMClientAdapter
except ImportError:
    from scripts.qc_gate_ai_v2 import LLMClientAdapter


@dataclass
class NegativeExampleItem:
    """标准动态负样本条目"""
    fingerprint: str
    subject: str
    q_type: str
    category: str
    negative_instruction: str       # 一句话高压禁令
    bad_snippet: str                # 典型错误片段 (题干/解析/答案)
    corrected_snippet: str          # 修正后标准示范
    reflection_notes: str           # 根因深度剖析
    match_keywords: List[str]       # 匹配关键词，供运行期召回
    activation_count: int = 0
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ActiveNegativeBank:
    """管理活跃负样本库 (references/active_negative_bank.json) 的检索与更新"""

    def __init__(self, bank_path: Optional[str] = None):
        self.bank_path = bank_path or _DEFAULT_BANK_PATH
        self._ensure_dir()
        self.data: Dict[str, Any] = self._load()

    def _ensure_dir(self):
        os.makedirs(os.path.dirname(self.bank_path), exist_ok=True)

    def _load(self) -> Dict[str, Any]:
        if not os.path.isfile(self.bank_path):
            return {
                "version": "1.0.0",
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "rules": []
            }
        try:
            with open(self.bank_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"version": "1.0.0", "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "rules": []}

    def save(self):
        self.data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(self.bank_path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def upsert_rule(self, item: NegativeExampleItem):
        """插入或更新负样本规则"""
        rules = self.data.setdefault("rules", [])
        idx = next((i for i, r in enumerate(rules) if r.get("fingerprint") == item.fingerprint), None)
        if idx is not None:
            rules[idx] = item.to_dict()
        else:
            rules.append(item.to_dict())
        self.save()

    def retrieve_relevant_negatives(
        self,
        subject: str,
        q_type: str,
        query_text: str = "",
        top_k: int = 2
    ) -> List[NegativeExampleItem]:
        """根据学科、题型与查询意图，精准召回 Top-K 负样本规则"""
        rules = self.data.get("rules", [])
        matched: List[Tuple[float, NegativeExampleItem]] = []

        q_lower = query_text.lower()
        for r in rules:
            # 基础学科学段匹配 (支持 '通用'、'all' 与跨学科对齐)
            r_subj = str(r.get("subject") or "").strip()
            s_subj = str(subject or "").strip()
            if r_subj and s_subj and r_subj not in ("all", "通用", "*") and s_subj not in ("all", "通用", "*"):
                if (r_subj not in s_subj) and (s_subj not in r_subj):
                    continue
            if r.get("q_type") and r["q_type"] != q_type and q_type != "all" and r["q_type"] != "all":
                continue

            score = 1.0  # 基础分
            keywords = r.get("match_keywords") or []
            for kw in keywords:
                if kw and kw.lower() in q_lower:
                    score += 2.0

            item = NegativeExampleItem(
                fingerprint=r["fingerprint"],
                subject=r["subject"],
                q_type=r["q_type"],
                category=r["category"],
                negative_instruction=r["negative_instruction"],
                bad_snippet=r["bad_snippet"],
                corrected_snippet=r["corrected_snippet"],
                reflection_notes=r.get("reflection_notes", ""),
                match_keywords=keywords,
                activation_count=r.get("activation_count", 0) + 1,
                created_at=r.get("created_at", "")
            )
            matched.append((score, item))

        matched.sort(key=lambda x: x[0], reverse=True)
        return [m[1] for m in matched[:top_k]]


# ── Meta-Reflector · 元反思执行器 ───────────────────────────────────────────

class MetaReflector:
    """负责将聚类的 Bad Cases 转化为标准负样本规则的自省引擎"""

    def __init__(self, llm_client: Optional[LLMClientAdapter] = None):
        self.llm_client = llm_client or LLMClientAdapter()

    def reflect_on_cluster(
        self,
        fingerprint: str,
        cluster_info: Dict[str, Any],
        dry_run: bool = False
    ) -> NegativeExampleItem:
        """针对单一缺陷特征集群执行自省反思与规则蒸馏"""
        cases = cluster_info.get("cases") or []
        cat = cluster_info.get("category", "SEMANTIC_LOGIC")
        subject = cases[0]["subject"] if cases else "物理"
        q_type = cases[0]["q_type"] if cases else "single_choice"

        if dry_run or not cases:
            # 离线确定性仿真蒸馏
            if "NEGATION" in fingerprint.upper() or "INVERSION" in fingerprint.upper():
                instruction = "遇到否定式设问（如'下列说法错误的是'）时，必须在草稿区列出所有选项真假，解析末尾必须显式给出'故选X'结论，绝对严禁答案与解析相反！"
                bad_snip = "【解析】A正确，B正确，C错误，D正确。本题应选C。\n【答案】A  <-- 错误！正反倒置"
                good_snip = "【解析】A正确，B正确，C错误，D正确。本题应选C。\n【答案】C  <-- 答案与解析推导结论严格统一"
                notes = "模型在否定设问下容易发生注意力漂移，误将推导过程中首个判断为'正确'的选项填入答案。"
                kws = ["错误的是", "不正确的是", "不符合", "说法错误", "下列哪项不对"]
            elif "SCORE" in fingerprint.upper():
                instruction = "严禁在题干、解析、选项任何位置输出分值标记（如(10分)、[2分]、分值：5分），必须全部剔除！"
                bad_snip = "题干：如图所示的电路（10分）"
                good_snip = "题干：如图所示的电路"
                notes = "试卷排版切题时分值标记残留污染题库。"
                kws = ["分", "分值", "小题"]
            else:
                instruction = f"针对 {fingerprint}：严格校验推导链条与输入字段一致性，杜绝跳步与假定条件！"
                bad_snip = "题干条件不足，推导跳步"
                good_snip = "题干明确给出全部必要条件，推导步步有据"
                notes = "模型逻辑短路与条件盲区。"
                kws = ["计算", "证明", "条件"]

            return NegativeExampleItem(
                fingerprint=fingerprint,
                subject=subject,
                q_type=q_type,
                category=cat,
                negative_instruction=instruction,
                bad_snippet=bad_snip,
                corrected_snippet=good_snip,
                reflection_notes=notes,
                match_keywords=kws,
                created_at=time.strftime("%Y-%m-%d %H:%M:%S")
            )

        # 在线调用本地 LLM 进行元反思
        prompt = f"""你是一名资深命题专家与系统反思架构师。
我们的人工智能试题生成流水线在以下【缺陷特征指纹】上反复出现严重缺陷：
- 特征指纹: {fingerprint}
- 学科: {subject} | 题型: {q_type}
- 缺陷领域: {cat}
- 聚类样本数: {len(cases)}

以下是拦截到的典型坏例片段:
"""
        for i, c in enumerate(cases[:3], 1):
            q_snap = c.get("question_snapshot") or {}
            defects = c.get("defects") or []
            ev_list = [d.get("evidence", "") for d in defects]
            prompt += f"\n--- 样本 {i} ---\n题干: {q_snap.get('stem')}\n答案: {q_snap.get('answer')}\n解析: {q_snap.get('explanation')}\n质检指控: {'; '.join(ev_list)}\n"

        prompt += """
请对上述失败模式进行根本原因深度反思，并输出标准 JSON 格式（不要包含任何额外多余文本）：
{
  "negative_instruction": "一句话强效禁止令（50字以内，极度严密明确）",
  "bad_snippet": "极简坏例片段（标明错在何处）",
  "corrected_snippet": "对应的正确示范片段",
  "reflection_notes": "根因分析说明",
  "match_keywords": ["触发关键词1", "触发关键词2", "触发关键词3"]
}
"""
        resp = self.llm_client.call_chat_completion(prompt)
        # 鲁棒提取 JSON
        cleaned = re.sub(r"^```(?:json)?\s*", "", resp.strip(), flags=re.I)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        data = json.loads(cleaned)

        return NegativeExampleItem(
            fingerprint=fingerprint,
            subject=subject,
            q_type=q_type,
            category=cat,
            negative_instruction=str(data.get("negative_instruction", "")),
            bad_snippet=str(data.get("bad_snippet", "")),
            corrected_snippet=str(data.get("corrected_snippet", "")),
            reflection_notes=str(data.get("reflection_notes", "")),
            match_keywords=list(data.get("match_keywords", [])),
            created_at=time.strftime("%Y-%m-%d %H:%M:%S")
        )


# ── 试题生成闭环包装器 (EvolvingQuestionGenerator) ──────────────────────────

class EvolvingQuestionGenerator:
    """集成自进化动态负样本注入机制的生成器包装类"""

    def __init__(
        self,
        bank: Optional[ActiveNegativeBank] = None,
        llm_client: Optional[LLMClientAdapter] = None
    ):
        self.bank = bank or ActiveNegativeBank()
        self.llm_client = llm_client or LLMClientAdapter()

    def build_generation_prompt(
        self,
        subject: str,
        topic_name: str,
        difficulty: str = "中",
        q_type: str = "single_choice",
        extra_req: str = ""
    ) -> Tuple[str, List[str]]:
        """装配 Base Prompt + 动态召回的负样本高压禁令"""
        # 1. 动态检索相关的负样本规则
        negatives = self.bank.retrieve_relevant_negatives(
            subject=subject,
            q_type=q_type,
            query_text=f"{topic_name} {extra_req}",
            top_k=2
        )
        injected_fps = [n.fingerprint for n in negatives]

        negative_blocks = []
        if negatives:
            negative_blocks.append("【⚠️ 动态防退化高压禁令（历史失误自进化拦截）】:")
            for idx, n in enumerate(negatives, 1):
                negative_blocks.append(f"{idx}. 核心禁令: {n.negative_instruction}")
                negative_blocks.append(f"   [反面错误典型]:\n   {n.bad_snippet}")
                negative_blocks.append(f"   [正确规范示范]:\n   {n.corrected_snippet}")

        neg_text = "\n".join(negative_blocks) if negative_blocks else "无特殊负向禁令。"

        prompt = f"""你是一名国家级 K12 {subject} 命题专家。请生成一道高质量、符合教学大纲与考试规范的试题。

【命题任务约束】
- 学科: {subject}
- 核心知识点: {topic_name}
- 目标难度: {difficulty}
- 目标题型: {q_type}
- 附加要求: {extra_req or '无'}

{neg_text}

【通用铁律】
1. 科学性100%绝对严密无常识硬伤；
2. 选项两两互斥，干扰项具有高度教学诱惑力，针对典型学生误区；
3. 单选四项 A/B/C/D，答案必须是单字母 A-D，且与解析推导结论 100% 闭环一致；
4. 严禁出现任何形如 '(10分)' 的零分值残留；
5. 数学公式统一使用标准 KaTeX 格式（行内 $...$），保证美元符号严格成对闭合。

【交付格式】
必须严格输出单个合法 JSON 对象，格式如下：
{{
  "q_type": "{q_type}",
  "content": {{
    "stem": "题干完整陈述（包含必要已知量与设问）",
    "options": ["A. xxx", "B. xxx", "C. xxx", "D. xxx"]
  }},
  "solution": {{
    "answer": "单个正确选项字母",
    "explanation": "详尽的分析、考点说明与推导过程，末尾明确指出'故选X'。"
  }},
  "difficulty": "{difficulty}",
  "topic_ids": ["{topic_name}"]
}}
"""
        return prompt, injected_fps

    def generate_question(
        self,
        subject: str,
        topic_name: str,
        difficulty: str = "中",
        q_type: str = "single_choice",
        extra_req: str = "",
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """执行端到端生成，产出包含自进化留痕元数据的试题 JSON"""
        prompt, injected_fps = self.build_generation_prompt(
            subject=subject,
            topic_name=topic_name,
            difficulty=difficulty,
            q_type=q_type,
            extra_req=extra_req
        )

        if dry_run:
            # 仿真生成一道合规试题
            return {
                "q_type": q_type,
                "content": {
                    "stem": f"关于{topic_name}，下列说法中正确的是",
                    "options": [
                        "A. 错误选项甲：混淆了基本概念",
                        "B. 正确选项乙：符合物理定律客观事实",
                        "C. 错误选项丙：忽略了外界条件限制",
                        "D. 错误选项丁：颠倒了因果关系"
                    ]
                },
                "solution": {
                    "answer": "B",
                    "explanation": f"分析可知：A选项违背客观定律，故A错误；B选项严格符合{topic_name}的科学定义，故B正确；C与D选项推导逻辑不成立，故C、D错误。综上所述，本题应选B。"
                },
                "difficulty": difficulty,
                "topic_ids": [topic_name],
                "_evolution_provenance": {
                    "injected_fingerprints": injected_fps,
                    "bank_version": self.bank.data.get("version", "1.0.0"),
                    "generated_at": time.strftime("%Y-%m-%d %H:%M:%S")
                }
            }

        # 真实在线调用
        resp_text = self.llm_client.call_chat_completion(prompt)
        cleaned = re.sub(r"^```(?:json)?\s*", "", resp_text.strip(), flags=re.I)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        data = json.loads(cleaned)
        data["_evolution_provenance"] = {
            "injected_fingerprints": injected_fps,
            "bank_version": self.bank.data.get("version", "1.0.0"),
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S")
        }
        return data


# ── 便捷 CLI 测试入口 ──────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="动态负样本自进化注入与生成闭环 CLI")
    parser.add_argument("--trigger-evolution", action="store_true", help="从坏例库扫描并触发元反思自进化")
    parser.add_argument("--test-gen", action="store_true", help="测试带有自进化注入的试题生成")
    parser.add_argument("--dry-run", action="store_true", help="离线仿真模式")
    args = parser.parse_args()

    vault_mgr = BadCaseVaultManager()
    bank = ActiveNegativeBank()
    reflector = MetaReflector()

    if args.trigger_evolution:
        ready_clusters = vault_mgr.get_ready_clusters()
        print(f"扫描到 {len(ready_clusters)} 个就绪自进化集群:")
        for fp, info in ready_clusters.items():
            print(f"\n[正在对集群执行元反思]: {fp} (含 {info['count']} 道样本)")
            item = reflector.reflect_on_cluster(fp, info, dry_run=args.dry_run)
            bank.upsert_rule(item)
            vault_mgr.mark_fingerprint_patched(fp, patch_notes="已通过 MetaReflector 蒸馏入活跃负样本库")
            print(f"  ✅ 成功提炼高压禁令: {item.negative_instruction}")
            print(f"  ✅ 注入匹配关键词: {item.match_keywords}")

    if args.test_gen or not sys.argv[1:]:
        gen = EvolvingQuestionGenerator(bank=bank)
        print("\n正在装配并生成包含自进化负样本注入的试题 (初中物理 - 电路与欧姆定律)...")
        res = gen.generate_question(
            subject="初中物理",
            topic_name="欧姆定律与滑动变阻器",
            difficulty="较易",
            q_type="single_choice",
            extra_req="关于错误说法辨析",
            dry_run=True
        )
        print("\n生成试题 JSON 结果:")
        print(json.dumps(res, ensure_ascii=False, indent=2))
