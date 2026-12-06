# -*- coding: utf-8 -*-
"""缺陷分类画像与归因路由器 (attribution_router.py)

核心职责:
--------
1. 分类画像 (Taxonomy):
   - 将来自 qc_gate_ai_v2 的 DefectItem 归纳至 5 大工程领域分类:
     * FORMAT_STYLE: 格式/排版/公式未闭合
     * DATA_INTEGRITY: 跨题污染/分界切题失误/答案泄露
     * KNOWLEDGE_TOPIC: 知识点漂移/双树概念映射失准
     * SEMANTIC_LOGIC: 科学性/答案-解析自洽/因果倒置/条件缺失
     * PEDAGOGY_DIFFICULTY: 认知超纲/难度梯度失调
2. 归因路由 (Attribution Routing):
   - 路由 A (ROUTE_A_CODE_RULE): 确定性代码与正则修复 (由 scripts/ 确定性模块承担，禁止赌 Prompt)
   - 路由 B (ROUTE_B_KNOWLEDGE_DICT): 规则字典/知识库扩充 (M 映射表/词库/黑名单)
   - 路由 C (ROUTE_C_PROMPT_EVOLUTION): 提示词与模型进化 (Few-Shot 负样本注入/Prompt Patch)
   - 路由 D (ROUTE_MANUAL_AUDIT): 人工复合介入
3. 坏例库沉淀 (Bad Case Vault):
   - 维护 references/bad_case_vault.json，记录缺陷案例及其指纹
   - 统计指纹频次，当同类指纹频次达到阈值 (默认 >= 3) 自动激活进化就绪态 (READY_FOR_EVOLUTION)。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

# 路径常量
_HERE = os.path.dirname(os.path.abspath(__file__))
_SKILL_ROOT = os.path.dirname(_HERE)
_DEFAULT_VAULT_PATH = os.path.join(_SKILL_ROOT, "references", "bad_case_vault.json")

# 缺陷类别常量
CAT_FORMAT_STYLE = "FORMAT_STYLE"                  # 格式排版与符号规范
CAT_DATA_INTEGRITY = "DATA_INTEGRITY"              # 数据完整性与跨题污染
CAT_KNOWLEDGE_TOPIC = "KNOWLEDGE_TOPIC"            # 知识点与章节挂载
CAT_SEMANTIC_LOGIC = "SEMANTIC_LOGIC"              # 科学真伪与因果闭环
CAT_PEDAGOGY_DIFFICULTY = "PEDAGOGY_DIFFICULTY"    # 教学认知与难度控制

ALL_CATEGORIES = (
    CAT_FORMAT_STYLE,
    CAT_DATA_INTEGRITY,
    CAT_KNOWLEDGE_TOPIC,
    CAT_SEMANTIC_LOGIC,
    CAT_PEDAGOGY_DIFFICULTY,
)

# 路由目标常量
ROUTE_A_CODE_RULE = "ROUTE_A_CODE_RULE"            # 确定性代码/正则处理
ROUTE_B_KNOWLEDGE_DICT = "ROUTE_B_KNOWLEDGE_DICT"  # 知识库/映射字典更新
ROUTE_C_PROMPT_EVOLUTION = "ROUTE_C_PROMPT_EVOLUTION" # Prompt/Few-shot 自进化
ROUTE_MANUAL_AUDIT = "ROUTE_MANUAL_AUDIT"          # 人工复核

ROUTING_TARGET_NAMES = {
    ROUTE_A_CODE_RULE: "确定性代码与清洗修复",
    ROUTE_B_KNOWLEDGE_DICT: "规则字典与知识映射扩充",
    ROUTE_C_PROMPT_EVOLUTION: "提示词与负样本动态进化",
    ROUTE_MANUAL_AUDIT: "人工兜底复核",
}


@dataclass
class RoutedDefect:
    """经过画像与路由裁决后的缺陷"""
    dimension: str
    severity: str
    target_field: str
    fingerprint: str
    category: str
    assigned_route: str
    evidence: str
    root_cause_guess: str
    suggested_fix: str
    rule_id: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BadCaseRecord:
    """坏例库持久化记录单元"""
    case_id: str
    subject: str
    q_type: str
    question_snapshot: Dict[str, Any]
    verdict: str
    quality_score: float
    defects: List[Dict[str, Any]]
    primary_fingerprint: str
    primary_category: str
    primary_route: str
    created_at: str
    status: str = "PENDING_EVOLUTION"  # PENDING_EVOLUTION | READY_FOR_EVOLUTION | PATCHED | IGNORED

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ── 核心画像与路由决策逻辑 ─────────────────────────────────────────────────

def classify_and_route_defect(dim: str, target_field: str, rc: str, sev: str) -> Tuple[str, str]:
    """根据缺陷维度、命中字段与根因推断，确定其所属工程分类和处置路由"""
    dim_upper = dim.upper()
    rc_upper = rc.upper()

    # 1. 格式排版类 (确定性代码修补)
    if (
        "TIER1_FORMAT" in dim_upper
        or "SCORE" in rc_upper
        or "LATEX" in dim_upper
        or "DOLLAR" in rc_upper
        or "DUP_OPTION" in rc_upper
    ):
        return CAT_FORMAT_STYLE, ROUTE_A_CODE_RULE

    # 2. 结构与跨题污染类
    if (
        "TIER1_STRUCTURE" in dim_upper
        or "OPTION_COUNT" in rc_upper
        or "POLLUTION" in rc_upper
        or "CONTAMINATION" in dim_upper
        or "C7_ANTICONTAMINATION" in dim_upper
        or "ANSWER_PARSING" in rc_upper
    ):
        if "WATERMARK" in rc_upper or "CROSS_STEM" in rc_upper:
            return CAT_DATA_INTEGRITY, ROUTE_A_CODE_RULE
        return CAT_DATA_INTEGRITY, ROUTE_A_CODE_RULE

    # 3. 知识点与章节映射类
    if "TOPIC" in dim_upper or "TOPIC" in rc_upper or "C5_COGNITIVE" in dim_upper:
        if "DRIFT" in rc_upper or "UNMAPPED" in rc_upper:
            return CAT_KNOWLEDGE_TOPIC, ROUTE_B_KNOWLEDGE_DICT
        return CAT_KNOWLEDGE_TOPIC, ROUTE_C_PROMPT_EVOLUTION

    # 4. 难度与教学超纲
    if "DIFFICULTY" in dim_upper or "COGNITIVE" in dim_upper or "OUT_OF_SYLLABUS" in rc_upper:
        return CAT_PEDAGOGY_DIFFICULTY, ROUTE_C_PROMPT_EVOLUTION

    # 5. 核心语义、科学真伪、因果倒置 (由提示词/模型自进化解决)
    if (
        "C1_TRUTH" in dim_upper
        or "C2_SELF" in dim_upper
        or "C3_SOLV" in dim_upper
        or "C4_OPTION" in dim_upper
        or "NEGATION" in rc_upper
        or "INVERSION" in rc_upper
        or "LOGIC" in rc_upper
    ):
        return CAT_SEMANTIC_LOGIC, ROUTE_C_PROMPT_EVOLUTION

    # 兜底
    return CAT_SEMANTIC_LOGIC, ROUTE_C_PROMPT_EVOLUTION


def route_qc_report(report_dict: Dict[str, Any]) -> List[RoutedDefect]:
    """对 QC 报告中的所有缺陷逐一执行画像分类与路由裁决"""
    routed_items: List[RoutedDefect] = []
    defects = report_dict.get("defects") or []
    for d in defects:
        dim = str(d.get("dimension") or "UNKNOWN")
        sev = str(d.get("severity") or "MAJOR")
        target_field = str(d.get("target_field") or "content.stem")
        fp = str(d.get("fingerprint") or f"FP_{dim}_UNKNOWN")
        ev = str(d.get("evidence") or "")
        rc = str(d.get("root_cause_guess") or "LOGIC_GAP")
        fix = str(d.get("suggested_fix") or "")
        rule = str(d.get("rule_id") or "")

        cat, route = classify_and_route_defect(dim, target_field, rc, sev)
        routed_items.append(RoutedDefect(
            dimension=dim,
            severity=sev,
            target_field=target_field,
            fingerprint=fp,
            category=cat,
            assigned_route=route,
            evidence=ev,
            root_cause_guess=rc,
            suggested_fix=fix,
            rule_id=rule
        ))
    return routed_items


# ── 坏例库管理器 (BadCaseVaultManager) ──────────────────────────────────────

class BadCaseVaultManager:
    """管理坏例库的读写、去重、聚类统计与任务生成"""

    def __init__(self, vault_path: Optional[str] = None):
        self.vault_path = vault_path or _DEFAULT_VAULT_PATH
        self._ensure_dir()
        self.data: Dict[str, Any] = self._load()

    def _ensure_dir(self):
        os.makedirs(os.path.dirname(self.vault_path), exist_ok=True)

    def _load(self) -> Dict[str, Any]:
        if not os.path.isfile(self.vault_path):
            return {
                "version": "1.0.0",
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "cases": [],
                "fingerprint_stats": {}
            }
        try:
            with open(self.vault_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {
                "version": "1.0.0",
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "cases": [],
                "fingerprint_stats": {}
            }

    def save(self):
        self.data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(self.vault_path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def record_bad_case(
        self,
        question: Dict[str, Any],
        qc_report: Dict[str, Any],
        subject: str = "物理",
        case_id: Optional[str] = None,
        cluster_threshold: int = 3
    ) -> BadCaseRecord:
        """录入单道坏例，并实时刷新指纹频次与状态"""
        routed_defects = route_qc_report(qc_report)
        cid = case_id or f"CASE_{int(time.time() * 1000)}"
        q_type = str(question.get("q_type") or "single_choice")

        primary_fp = routed_defects[0].fingerprint if routed_defects else f"FP_NONE_{cid}"
        primary_cat = routed_defects[0].category if routed_defects else CAT_SEMANTIC_LOGIC
        primary_route = routed_defects[0].assigned_route if routed_defects else ROUTE_C_PROMPT_EVOLUTION

        rec = BadCaseRecord(
            case_id=cid,
            subject=subject,
            q_type=q_type,
            question_snapshot={
                "stem": (question.get("content") or {}).get("stem", "")[:200],
                "options": (question.get("content") or {}).get("options", []),
                "answer": (question.get("solution") or {}).get("answer", ""),
                "explanation": (question.get("solution") or {}).get("explanation", "")[:300],
            },
            verdict=qc_report.get("verdict", "FAIL"),
            quality_score=float(qc_report.get("quality_score", 0.0)),
            defects=[d.to_dict() for d in routed_defects],
            primary_fingerprint=primary_fp,
            primary_category=primary_cat,
            primary_route=primary_route,
            created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            status="PENDING_EVOLUTION"
        )

        # 录入案例列表 (按 case_id 幂等防重)
        existing_idx = next((i for i, c in enumerate(self.data["cases"]) if c["case_id"] == cid), None)
        if existing_idx is not None:
            self.data["cases"][existing_idx] = rec.to_dict()
        else:
            self.data["cases"].append(rec.to_dict())

        # 更新指纹统计聚类
        stats = self.data.setdefault("fingerprint_stats", {})
        fp_entry = stats.setdefault(primary_fp, {
            "count": 0,
            "category": primary_cat,
            "route": primary_route,
            "sample_case_ids": [],
            "status": "ACCUMULATING"
        })
        fp_entry["count"] += 1
        if cid not in fp_entry["sample_case_ids"]:
            fp_entry["sample_case_ids"].append(cid)

        # 达到阈值，触发自进化就绪标记
        if fp_entry["count"] >= cluster_threshold:
            fp_entry["status"] = "READY_FOR_EVOLUTION"
            rec.status = "READY_FOR_EVOLUTION"
            # 批量刷新同指纹下所有 case 的状态
            for c in self.data["cases"]:
                if c["primary_fingerprint"] == primary_fp and c["status"] == "PENDING_EVOLUTION":
                    c["status"] = "READY_FOR_EVOLUTION"

        self.save()
        return rec

    def get_ready_clusters(self) -> Dict[str, Dict[str, Any]]:
        """获取所有已达聚类阈值、亟待进化的缺陷特征集群"""
        stats = self.data.get("fingerprint_stats", {})
        ready = {}
        for fp, info in stats.items():
            if info.get("status") == "READY_FOR_EVOLUTION":
                # 收集样本快照
                cases = [c for c in self.data["cases"] if c["case_id"] in info.get("sample_case_ids", [])]
                ready[fp] = {
                    "count": info["count"],
                    "category": info["category"],
                    "route": info["route"],
                    "cases": cases
                }
        return ready

    def mark_fingerprint_patched(self, fingerprint: str, patch_notes: str = ""):
        """当自进化打补丁成功后，将该指纹及相关案例标记为 PATCHED"""
        stats = self.data.get("fingerprint_stats", {})
        if fingerprint in stats:
            stats[fingerprint]["status"] = "PATCHED"
            stats[fingerprint]["patch_notes"] = patch_notes
            stats[fingerprint]["patched_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

        for c in self.data["cases"]:
            if c["primary_fingerprint"] == fingerprint:
                c["status"] = "PATCHED"
        self.save()

    def generate_report(self) -> str:
        """生成格式化统计报告"""
        cases = self.data.get("cases", [])
        stats = self.data.get("fingerprint_stats", {})
        total = len(cases)

        route_counter = Counter(c["primary_route"] for c in cases)
        cat_counter = Counter(c["primary_category"] for c in cases)

        lines = [
            "=" * 60,
            f" 坏例库 (Bad Case Vault) 审计分析报告 - 总数: {total} 道",
            "=" * 60,
            "\n[1. 归因路由分布]:",
        ]
        for route, count in route_counter.most_common():
            name = ROUTING_TARGET_NAMES.get(route, route)
            pct = (count / total * 100.0) if total else 0
            lines.append(f"  - {route} ({name}): {count} 题 ({pct:.1f}%)")

        lines.append("\n[2. 缺陷领域分布]:")
        for cat, count in cat_counter.most_common():
            pct = (count / total * 100.0) if total else 0
            lines.append(f"  - {cat}: {count} 题 ({pct:.1f}%)")

        lines.append("\n[3. 核心缺陷特征指纹 Top 5 (聚类排行)]:")
        sorted_fps = sorted(stats.items(), key=lambda x: x[1].get("count", 0), reverse=True)
        for idx, (fp, info) in enumerate(sorted_fps[:5], 1):
            st = info.get("status", "ACCUMULATING")
            lines.append(f"  {idx}. [{st}] {fp} (频次: {info.get('count', 0)}) -> 归属: {info.get('route')}")

        lines.append("=" * 60)
        return "\n".join(lines)


# ── 便捷 CLI 测试入口 ──────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="缺陷分类画像与归因路由器 CLI")
    parser.add_argument("--report", action="store_true", help="打印当前坏例库统计报告")
    parser.add_argument("--demo-record", action="store_true", help="模拟录入测试坏例")
    args = parser.parse_args()

    mgr = BadCaseVaultManager()

    if args.demo_record:
        dummy_q = {
            "q_type": "single_choice",
            "content": {"stem": "下列现象中利用热辐射的是", "options": ["A. x", "B. y", "C. z", "D. w"]},
            "solution": {"answer": "A", "explanation": "故选C。"}
        }
        dummy_qc = {
            "verdict": "FAIL",
            "quality_score": 60.0,
            "defects": [{
                "dimension": "C2_SelfConsistency",
                "severity": "BLOCKER",
                "target_field": "solution.answer",
                "fingerprint": "FP_C2_SelfConsistency_NEGATION_INVERSION",
                "evidence": "标称答案A，但解析明确得出故选C",
                "root_cause_guess": "NEGATION_INVERSION",
                "suggested_fix": "将答案修正为C",
                "rule_id": "C2"
            }]
        }
        for i in range(3):
            rec = mgr.record_bad_case(dummy_q, dummy_qc, subject="物理", case_id=f"TEST_CASE_{i+1}")
        print("已成功模拟录入 3 次坏例！当前就绪集群:")
        ready = mgr.get_ready_clusters()
        print(json.dumps(ready, ensure_ascii=False, indent=2))

    if args.report or not sys.argv[1:]:
        print(mgr.generate_report())
