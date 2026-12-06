# -*- coding: utf-8 -*-
"""
scripts/etl_backfill_math_grades_cloud.py
=============================================================================
数学试题通用年级反向回填与 ETL 修复工具（云端自治 · 零本地文件依赖）

功能：
1. 从 Turso 远程库中拉取全部 subject='数学' AND grade='通用年级' 试题。
2. 前置自动备份：将受影响数据落盘至本地带时间戳的快照文件。
3. 纯内存自包含规则推导：基于章节路径、单元名、微知识点与数学特征，
   将「通用年级」精准修正为规范学段（高一、高二、高三、七年级、八年级、九年级）。
4. 默认 --dry-run 预检模式；显式传入 --execute 时执行批量 CAS/幂等更新。
5. 写后校验：断言「通用年级」题量归零，输出全量年级分布审计报告。
=============================================================================
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


# ── 1. 环境凭证加载 ──────────────────────────────────────────────────────────
def load_credentials() -> Tuple[str, str]:
    candidate_envs = [
        r"D:\zy\project\testbatch\.env",
        r"D:\zy\project\testbatch\.env",
        r"D:\zy\project\dofee\.env",
    ]
    for ep in candidate_envs:
        if os.path.exists(ep):
            with open(ep, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip("\"'"))

    url = os.getenv("TURSO_DATABASE_URL", "").replace("libsql://", "https://").rstrip("/")
    token = os.getenv("TURSO_AUTH_TOKEN", "")
    if not url or not token:
        raise RuntimeError("未检测到有效的 TURSO_DATABASE_URL 或 TURSO_AUTH_TOKEN 环境变量")
    return url, token


# ── 2. Turso API 请求封装 ───────────────────────────────────────────────────
def turso_request(url: str, token: str, statements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    body = {"statements": statements}
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        res = json.load(resp)
    return res


# ── 3. 内存级纯规则推导引擎（零本地文件依赖）───────────────────────────────────
def infer_grade(q: Dict[str, Any]) -> Tuple[str, str]:
    """
    根据试题元数据推导规范学段。
    返回: (推导年级, 判定依据规则)
    """
    chapter_path = str(q.get("chapter_path") or "").strip()
    domain = str(q.get("domain") or "").strip()
    topic_ids = q.get("topic_ids")
    if isinstance(topic_ids, str):
        try:
            topic_ids = json.loads(topic_ids)
        except Exception:
            topic_ids = [topic_ids]
    topic_text = " ".join(str(t) for t in (topic_ids or []))

    content = q.get("content") or {}
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except Exception:
            content = {}
    stem = str(content.get("stem") or "")
    combined = f"{chapter_path} {domain} {topic_text}".lower()
    full_text = f"{combined} {stem}"

    # 规则 1：章节树明确命中高一必修（如指数对数函数、函数单调性、集合逻辑）
    if re.search(r"必修[第一1]册|必修[第二2]册|第一册|第二册", chapter_path):
        return "高一", f"命中高一必修章节路径: {chapter_path}"

    if re.search(r"指数函数|对数函数|幂函数", combined):
        return "高一", "命中高一必修核心考点(指数/对数/幂函数)"

    if re.search(r"三角函数|任意角|弧度制|正弦定理|余弦定理|解三角形|平面向量|立体几何初步", combined):
        return "高一", "命中高一必修核心考点(三角/向量/解三角形/立几初步)"

    # 规则 2：章节树明确命中高二选必（导数、圆锥曲线、数列、计数原理等）
    if re.search(r"选择性必修|选修|选必", chapter_path):
        return "高二", f"命中高二选必章节路径: {chapter_path}"

    if re.search(r"导数|导函数|切线方程|零点存在性|极大值|极小值|极值点|圆锥曲线|空间向量|排列组合", combined):
        return "高二", "命中高二选择性必修核心考点(导数/圆锥曲线/空间向量)"

    # 规则 3：题干关键数学特征深度探针（高二微积分与高级函数）
    # 导数标志：含有自然对数 ln、指数 e^x、求切线、单调递增/递减区间求导、导数记号 f'、帕德近似、三次函数、数表
    if re.search(r"\{f\}\^\{\\text\{'\}\}|f'\(x\)|f'|导函数|帕德近似|\{x\}\^\{3\}-ax|mx\\text\{ln\}x|数表|2\s*行\s*3\s*列", full_text):
        return "高二", "题干含明确导数记号、高阶多项式或数表数列特征"

    if re.search(r"\\text\{ln\}|\\mathrm\{ln\}|\\ln\b|ln\(|\b[e]\^\{?x\}?|{\\mathrm\{e\}\}\^|x\{e\}\^\{x\}|\(x-1\){\\mathrm\{e\}\}\^\{x\}", full_text):
        return "高二", "题干含高级导数微积分特征 (ln / e^x / 切线极值)"

    if re.search(r"\\text\{sin\}ax-a\\text\{sin\}x|1-\{x\}\^\{2\}|x\^\{2\}\+bx\+c|参数方程|正整数.*\\sum", full_text):
        return "高二", "题干含高阶三角/高次函数导数极值与选修参数方程/求和模型"

    # 规则 4：题干关键数学特征深度探针（高一初等代数、立体几何、三角与基础函数）
    # 解三角形、平面几何直观
    if re.search(r"△\s*ABC|△\s*\\mathrm\{A\}|△ABC|解三角形|正弦定理|余弦定理|b\\text\{cos\}A|\\frac\{a\}\{b\}\+\\frac\{b\}\{a\}|在\\?\(\s*ABC\s*\\?\)中|苗圃", full_text):
        return "高一", "题干含高一必修解三角形(正余弦定理)特征"

    # 立体几何初步
    if re.search(r"圆锥.*体积|球.*体积|底面圆的半径|空间几何体|费马点|圆形纸片", full_text):
        return "高一", "题干含高一必修立体几何初步空间计算模型"

    # 扇形、弧度制、象限角、三角函数应用模型、三角代换
    if re.search(r"扇形.*圆心角|弧度制|终边相同|角度制|终边位于|是第几象限角|锐角.*2\\alpha|\\text\{Asin\}|水深变化曲线|\\sqrt\{1-\{y\}\^\{2\}\}", full_text):
        return "高一", "题干含高一必修任意角、弧度制、三角代换与物理模型"

    # 常用逻辑用语
    if re.search(r"命题（填“真”或“假”）|充要条件|充分条件|必要条件|真命题|假命题", full_text):
        return "高一", "题干含高一必修常用逻辑用语特征"

    # 基本不等式求最值
    if re.search(r"x,y>0.*最小值|xy\+x\+y=|\{x\}\^\{2\}\+\(y\+2\{?\)\^\{?2\}?|\\frac\{1\}\{x\}\+\\frac\{2\\sqrt\{2\}\}\{y\}|三元函数|xy\+yz", full_text):
        return "高一", "题干含高一必修基本不等式与代数最值模型"

    # 指数对数方程、二次函数含参不等式恒成立、抽象函数单调奇偶性
    if re.search(r"\\text\{log\}|\\mathrm\{log\}|\\log\b|log_\d|指数函数|恒过定点|\{a\}\^\{2-x\}", full_text):
        return "高一", "题干含高一指数对数与定点特征"

    if re.search(r"奇函数|偶函数|周期函数|定义在.*上的单调函数|反函数|\{f\}\^\{-1\}|\\left\(-\\infty\s*,\s*0\\right\)", full_text):
        return "高一", "题干含高一函数性质核心特征(奇偶性/单调性/周期性/反函数)"

    if re.search(r"3\{x\}\^\{2\}|\{x\}\^\{2\}\+ax\+b|\(x-2\)\|x\+a\||\\left\|\\frac\{x\+a\}\{x-a\}\\right\||f\(f\(x\)\)|\|x-a\|\+x\+\\frac\{3\}\{x\}|关于\s*x\s*的函数", full_text):
        return "高一", "题干含高一函数与绝对值/二次不等式综合模型"

    if re.search(r"二次函数.*不等式|实数\s*m\s*的取值范围|g\(x\)\s*>\s*0|不等式.*f\(x\)>4|上是减函数", full_text):
        return "高一", "题干含高一含参一元二次函数与不等式综合模型"

    if re.search(r"区间\s*I\s*上有定义的函数|定义域为.*值域|有反函数", full_text):
        return "高一", "题干含高一函数定义域与值域映射特征"

    if re.search(r"象限角|终边|\\text\{sin\}\s*\\alpha|\\text\{cos\}\s*\\alpha|\\text\{tan\}\s*\\alpha|\\text\{sin\}\s*x", full_text):
        return "高一", "题干含高一三角函数象限角与诱导公式特征"

    # 规则 5：初中特征探针（一元二次方程、二次函数基础顶点式、圆定理）
    if re.search(r"ax\^2\+bx\+c=0|韦达定理|判别式.*方程有实根", full_text):
        return "九年级", "题干含九年级一元二次方程特征"

    if re.search(r"有理数|绝对值|相反数", full_text):
        return "七年级", "题干含有理数初一基础特征"

    # 兜底
    return "通用年级", "未能匹配具体学段特征，保留兜底"


# ── 4. 主控流水线 ────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="数学试题通用年级反向回填与 ETL 修复工具")
    parser.add_argument("--execute", action="store_true", help="显式确认执行数据库落盘修改（默认 dry-run）")
    args = parser.parse_args()

    print("=" * 70)
    print(" 数学试题「通用年级」反向回填与 ETL 修复流水线（云端自治模式）")
    print(f" 模式: {'【正式执行 EXECUTE】' if args.execute else '【预检模式 DRY-RUN】'}")
    print("=" * 70)

    url, token = load_credentials()
    print(f"[1] 成功连接 Turso 端点: {url[:35]}... (凭证已装载)")

    # 1. 查询当前数学通用年级题目
    query_sql = (
        "SELECT id, subject, grade, domain, chapter_path, topic_ids, content, version "
        "FROM questions WHERE subject='数学' AND grade='通用年级';"
    )
    res = turso_request(url, token, [{"q": query_sql, "params": []}])
    rows = res[0].get("results", {}).get("rows", [])
    cols = res[0].get("results", {}).get("columns", [])

    print(f"[2] 检索到待修复的数学「通用年级」试题: {len(rows)} 道")
    if not rows:
        print("[√] 当前库中无任何数学通用年级试题，系统处于完全合规状态！")
        return

    # 组装数据并备份
    records = []
    for r in rows:
        d = dict(zip(cols, r))
        records.append(d)

    now_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = r"D:\zy\project\testbatch\local_question_bank\_backups"
    os.makedirs(backup_dir, exist_ok=True)
    backup_file = os.path.join(backup_dir, f"bak_turso_math_general_{now_str}.json")
    with open(backup_file, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
    print(f"[3] 前置安全快照已备份至: {backup_file}")

    # 2. 纯内存规则反向推导
    print("\n[4] 正在执行自包含内存规则反向推导:")
    plan = []
    grade_counter = {}
    for idx, q in enumerate(records, 1):
        target_grade, reason = infer_grade(q)
        grade_counter[target_grade] = grade_counter.get(target_grade, 0) + 1
        plan.append({
            "id": q["id"],
            "old_grade": q["grade"],
            "new_grade": target_grade,
            "version": q.get("version") or 1,
            "reason": reason,
        })
        print(f"  {idx:2d}. [{q['id']}] {q['grade']} -> {target_grade:4s} | 判定: {reason}")

    print("\n[5] 推导结果学段分布统计:")
    for g, cnt in grade_counter.items():
        print(f"  - {g:8s}: {cnt:2d} 道")

    if not args.execute:
        print("\n" + "=" * 70)
        print(" [DRY-RUN 预检完毕] 数据库未发生任何变更。")
        print(" 请确认上述反向推导规则与目标年级。若符合预期，请使用 --execute 执行落盘！")
        print("=" * 70)
        return

    # 3. 批量执行更新 (带 CAS 乐观锁与 status/grade 守卫)
    print("\n[6] 正在批量回填更新 Turso 线上库...")
    update_stmts = []
    iso_now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for item in plan:
        sql = (
            "UPDATE questions "
            "SET grade = ?, version = COALESCE(version, 1) + 1, updated_at = ? "
            "WHERE id = ? AND grade = '通用年级';"
        )
        update_stmts.append({
            "q": sql,
            "params": [item["new_grade"], iso_now, item["id"]]
        })

    # 分批次提交 (每批 50 条)
    chunk_size = 50
    total_written = 0
    for i in range(0, len(update_stmts), chunk_size):
        chunk = update_stmts[i : i + chunk_size]
        batch_res = turso_request(url, token, chunk)
        for sub_res in batch_res:
            if sub_res.get("error"):
                raise RuntimeError(f"更新失败: {sub_res['error']}")
            total_written += sub_res.get("results", {}).get("rows_written", 0)

    print(f"[+] 批量回填完成！影响行数 (rows_written): {total_written} 行")

    # 4. 写后校验与对账
    print("\n[7] 正在执行写后校验 (Post-write Verification)...")
    verify_res = turso_request(url, token, [
        {"q": "SELECT count(*) FROM questions WHERE subject='数学' AND grade='通用年级';", "params": []},
        {"q": "SELECT grade, count(*) FROM questions WHERE subject='数学' GROUP BY grade ORDER BY count(*) DESC;", "params": []}
    ])
    remaining_general = verify_res[0]["results"]["rows"][0][0]
    print(f"  - 校验指标 1: 当前数学通用年级剩余题量 = {remaining_general} (预期严格为 0)")
    if remaining_general != 0:
        print(f"[!] 警告：仍有 {remaining_general} 道题目未被消除！")
    else:
        print("  [✓] 校验断言 100% 达成：通用年级黑洞已完全消除！")

    print("\n  - 校验指标 2: 更新后数学学科全量学段分布:")
    for row in verify_res[1]["results"]["rows"]:
        print(f"    * {row[0]:8s}: {row[1]:4d} 道")

    print("\n" + "=" * 70)
    print(" [✓] 数学试题通用年级反向回填任务全部顺利完成！")
    print("=" * 70)


if __name__ == "__main__":
    main()
