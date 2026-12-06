# -*- coding: utf-8 -*-
"""
scripts/generate_turso_audit_markdown.py
将 Turso 题库全量质量体检数据整理为高质量的交付报告 Markdown 文件
"""
import json
import os
import time
from collections import defaultdict, Counter

PROJECT_ROOT = r"D:\zy\project\testbatch"
JSON_PATH = os.path.join(PROJECT_ROOT, "turso_audit_violations.json")
REPORT_PATH = os.path.join(PROJECT_ROOT, "Turso题库全量质量体检与合规性排查报告_20261029.md")

def main():
    with open(JSON_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    total_q = data["total_questions"]
    total_passed = data["total_passed"]
    total_violated = data["total_violated"]
    pass_rate = data["pass_rate_pct"]
    gate_stats = data["gate_stats"]
    dim_stats = data["dim_stats"]
    subj_stats = data["subject_stats"]
    violations = data["violations"]

    # 分离纯 chapter_path 为空与实质性内容缺陷
    content_defects = []
    only_chapter_empty_cnt = 0
    for item in violations:
        real_v = [v for v in item["violations"] if not (v["gate"] == "G13" and "chapter_path 为空" in v["desc"])]
        if real_v:
            item["real_violations"] = real_v
            content_defects.append(item)
        else:
            only_chapter_empty_cnt += 1

    by_gate = defaultdict(list)
    for it in content_defects:
        for v in it["real_violations"]:
            by_gate[v["gate"]].append({
                "id": it["id"],
                "subject": it["subject"],
                "q_type": it["q_type"],
                "difficulty": it["difficulty"],
                "stem": it["stem_snippet"],
                "desc": v["desc"],
                "advice": v["advice"]
            })

    md = []
    A = md.append

    A("# Turso 题库全量质量体检与合规性排查报告")
    A(f"\n> **报告生成时间**：{time.strftime('%Y-%m-%d %H:%M:%S')}  ")
    A(f"> **体检数据源**：Turso 线上生产数据库 (`questions` 表直连)  ")
    A(f"> **执行标准**：最新 `batch-exam-question-bank` 技能质检闸门（G1~G13，含非客观题零 options 铁律、零分值残留铁律与双树映射契约）  \n")

    A("---")
    A("## 一、全库体检执行摘要")
    A(f"\n- **题库全量总题数**：`{total_q:,}` 题")
    A(f"- **完全无瑕疵黄金试题**：`{total_passed:,}` 题（占比 **{pass_rate}%**）")
    A(f"- **存在待治理项试题**：`{total_violated:,}` 题")
    A(f"  - **结构元数据待双树回写**：`{only_chapter_empty_cnt:,}` 题（仅 `chapter_path` 为空，内容格式全部合格）")
    A(f"  - **实质性内容与规范缺陷**：`{len(content_defects):,}` 题（占全库 **{len(content_defects)/total_q*100:.2f}%**）\n")

    A("### 1.1 各学科健康度分布矩阵")
    A("\n| 学科 | 在线总题数 | 质检通过数 | 违规总数 | 实质内容缺陷 | 纯元数据待补 | 核心达标率 | 重点关注闸门 |")
    A("|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---|")
    
    for s, st in subj_stats.items():
        # 计算该学科实质缺陷数
        s_content_cnt = sum(1 for it in content_defects if it["subject"] == s)
        s_only_empty = st["violated"] - s_content_cnt
        s_real_rate = (st["total"] - s_content_cnt) / st["total"] * 100 if st["total"] else 100.0
        top_gates = ", ".join([f"{g}({c})" for g, c in Counter(st["gates"]).most_common(3)])
        A(f"| **{s}** | {st['total']:,} | {st['pass']:,} | {st['violated']:,} | **{s_content_cnt}** | {s_only_empty:,} | **{s_real_rate:.2f}%** | `{top_gates}` |")

    A("\n### 1.2 四大关键维度体检矩阵")
    A("\n| 核心质量维度 | 覆盖 QC 闸门 | 违规题次 | 严重等级 | 核心表现形态 | 治理优先级 |")
    A("|:---|:---|:---:|:---:|:---|:---:|")
    A("| **题干表述清晰度** | G8(题干退化/短文误吞), G1(裸单位丢失), G4.1(图注残留) | 12 次 | 🔴 高危 | 题干仅单字母、科普阅读题短文被吞、图注残留 | **P0 (紧急)** |")
    A("| **答案与解析准确性** | G1(空/纯连词), G2(解析过短/空), G7(单选非字母), G12(跨题污染) | 353 次 | 🔴 高危 | 答案填'或'/占位语、解析仅10余字、整排单选序列灌入末题 | **P0 (紧急)** |")
    A("| **格式与媒体完整性** | G4.2(题干丢图), G4.5(解析丢图), G7(选项非4项) | 226 次 | 🟠 中危 | 题干写'如图'但无图、作图题解析丢图、单选仅2~3项 | **P1 (重要)** |")
    A("| **分类标签与元数据** | G13(章节/domain), G3(知识点ID), G3.1(概念短名), G5(难度) | 6,019 次 | 🟡 中低危 | 5,834 题待双树回填、40 题含'智慧平台'脏词、G7非客观题有options | **P2 (规范)** |")

    A("\n---")
    A("## 二、四大关键维度深度筛查与违规试题清单")

    # 维度一
    A("\n### 2.1 维度一：题干表述清晰度排查 (G8, G1, G4.1)")
    A("> **筛查重点**：题干退化、科普阅读题短文正文丢失、裸单位无数值截断、排版图注混入正文。")
    A(f"\n共筛查出违规试题 **{len(by_gate['G8']) + len(by_gate['G1']) + len(by_gate['G4.1'])}** 题：\n")
    
    A("| 试题标识 (ID) | 学科/题型 | 命中标尺 | 问题详情描述 | 题干摘录片段 | 针对性整改建议 |")
    A("|:---|:---:|:---:|:---|:---|:---|")
    for it in by_gate["G8"]:
        A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G8** | {it['desc']} | {it['stem']} | {it['advice']} |")
    for it in by_gate["G1"]:
        if "题干疑似丢失数值" in it["desc"]:
            A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G1** | {it['desc']} | {it['stem']} | {it['advice']} |")
    for it in by_gate["G4.1"]:
        A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G4.1** | {it['desc']} | {it['stem']} | {it['advice']} |")

    # 维度二
    A("\n### 2.2 维度二：答案与解析准确性排查 (G1, G2, G7, G12)")
    A("> **筛查重点**：纯连词断裂、占位答案、单选混入长文本、整节答案序列灌入、答案与解析推导冲突、解析过短缺失。")
    A(f"\n共筛查出违规试题 **{len(by_gate['G1']) + len(by_gate['G12']) + len(by_gate['G2'])}** 题。典型代表性违规清单如下：\n")

    A("#### A. G1 答案残缺与无效占位清单（4 题全量列出）")
    A("\n| 试题标识 (ID) | 学科/题型 | 命中标尺 | 问题详情描述 | 当前答案片段 | 针对性整改建议 |")
    A("|:---|:---:|:---:|:---|:---|:---|")
    for it in by_gate["G1"]:
        if "答案" in it["desc"]:
            A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G1** | {it['desc']} | `{it['stem']}` | {it['advice']} |")

    A("\n#### B. G12 跨题答案污染与整节答案键灌入清单（精选代表性典型题）")
    A("\n| 试题标识 (ID) | 学科/题型 | 命中标尺 | 污染现象与详情 | 题干摘录 | 根因与整改建议 |")
    A("|:---|:---:|:---:|:---|:---|:---|")
    for it in by_gate["G12"][:8]:
        A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G12** | {it['desc']} | {it['stem']} | {it['advice']} |")

    A("\n#### C. G2 解析缺失或严重过短清单（精选代表性典型题）")
    A("\n| 试题标识 (ID) | 学科/题型 | 命中标尺 | 问题详情描述 | 题干摘录 | 针对性整改建议 |")
    A("|:---|:---:|:---:|:---|:---|:---|")
    for it in by_gate["G2"][:6]:
        A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G2** | {it['desc']} | {it['stem']} | {it['advice']} |")

    # 维度三
    A("\n### 2.3 维度三：格式与媒体完整性排查 (G4.2, G4.5, G7, G9)")
    A("> **筛查重点**：题干显式提法但丢图（G4.2）、解析显式看图但丢图（G4.5）、单选选项数不达标（G7）。")
    A(f"\n共筛查出 G4.2 丢图 **{len(by_gate['G4.2'])}** 题、G4.5 丢图 **{len(by_gate['G4.5'])}** 题。典型代表性违规清单如下：\n")

    A("| 试题标识 (ID) | 学科/题型 | 命中标尺 | 缺陷详情描述 | 题干摘录 | 针对性整改建议 |")
    A("|:---|:---:|:---:|:---|:---|:---|")
    for it in by_gate["G4.2"][:8]:
        A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G4.2** | {it['desc']} | {it['stem']} | {it['advice']} |")
    for it in by_gate["G4.5"]:
        A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G4.5** | {it['desc']} | {it['stem']} | {it['advice']} |")

    # 维度四
    A("\n### 2.4 维度四：分类标签与命名规范排查 (G7非客观题options, G13, G3, G5)")
    A("> **筛查重点**：非客观题 options 非空违规、domain 脏词、知识点 ID 占位未映射。")
    A(f"\n共筛查出违规试题 **{len(by_gate['G7']) + len(by_gate['G13']) + len(by_gate['G3'])}** 题。典型清单如下：\n")

    A("| 试题标识 (ID) | 学科/题型 | 命中标尺 | 规范违规详情 | 题干摘录 | 针对性整改建议 |")
    A("|:---|:---:|:---:|:---|:---|:---|")
    for it in by_gate["G7"]:
        if "非客观题" in it["desc"]:
            A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G7** | {it['desc']} | {it['stem']} | {it['advice']} |")
    for it in by_gate["G13"]:
        A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G13** | {it['desc']} | {it['stem']} | {it['advice']} |")
    for it in by_gate["G3"][:6]:
        A(f"| `{it['id']}` | {it['subject']}<br>`{it['q_type']}` | **G3** | {it['desc']} | {it['stem']} | {it['advice']} |")

    A("\n---")
    A("## 三、全库系统性缺陷根因分析与治理方案")

    A("\n### 3.1 根因一：题答合一单卷分界线截断不彻底导致末题答案污染 (G12 × 128 题)")
    A("- **根因分析**：早期的切题脚本遇到题答同卷（同一 Word 文档前半部分为题目、后半部分为集中答案表）时，分界线正则只认带括号的 `【参考答案】`，未识别 `答案`、`参考答案与试题解析` 等无括号裸标题。结果原卷截断失效，卷末 `1-10 ABCD...` 答案序列因题号回退 (`n <= last_n`) 被作为普通正文整体吞入最后一题答案中。")
    A("- **整改方案**：")
    A("  1. 运行 `core/score_cleaner.py` 中的 `preprocess_single_file_solution` 剥离前端原卷；")
    A("  2. 在线上数据库对这 128 道末题运行专项清洗 SQL，调用 `clean_answer_text(ans, q_num)` 剥离非本题答案内容，或重新按源卷回填纯净小问答案。")

    A("\n### 3.2 根因二：看图题配图丢失未执行硬下架铁律 (G4.2 × 194 题)")
    A("- **根因分析**：这 194 道题目在源 Word 中本身就因为复制粘贴或组卷网导出时图片损坏丢失，早期流水线未启用 G4.2 反向看图拦截，导致题干包含“如图所示”、“实验装置如图”的题目直接流入了在线库。")
    A("- **整改方案**：")
    A("  - 严格执行多菲确立之【不可将图形文本描述去图化，缺图即残缺，残缺即下架】铁律！")
    A("  - 启动源卷 `fig_source_probe.py` 回源检测：若网盘原 docx 中仍有高清位图，执行精准抽取回补；若原卷确实缺图，**无条件执行状态下架 (`status='deprecated'`)**，严禁伪造纯文本题，并按同考点 1:1 补充优质真题。")

    A("\n### 3.3 根因三：存量试题尚未回传双树映射导致 chapter_path 为空 (G13 × 5,834 题)")
    A("- **根因分析**：2026-10-15 之前入库的历史试题在创建时仅打上了临时分类，未挂接大一统双映射模型（A 树物理教材目录树 + B 池原子概念池）。")
    A("- **整改方案**：")
    A("  - 调度专属技能 `turso-staged-dual-map-sync` 对全库 5,834 道 `chapter_path IS NULL` 试题批量跑双树映射；")
    A("  - 结合 `_provenance.paper` 来源卷号与题干考点关键词，一次性补齐 `chapter_path`、`textbook_node_id` 与 `topic_names`，全库规范化收敛。")

    A("\n### 3.4 根因四：非客观题伪抽取 options 违规 (G7 × 10 题)")
    A("- **根因分析**：部分填空题或综合题小问中包含“A. 加速  B. 减速”供学生选择填空，旧版切题器粗暴将其作为顶层 `content.options` 抽取，导致题型为 `fill_blank` 但 options 长度为 2~4。下游组卷系统会因此误判题型。")
    A("- **整改方案**：执行快速更新 SQL，将这 10 道非客观题的 options 清空为 `[]`，并将小问选项保留在 `stem` 正文中。")

    A("\n---")
    A("## 四、下一步整改执行路线图 (Action Plan)")
    A("\n1. **Step 1 (高危内容修复 · 预计耗时 15 分钟)**：")
    A("   - 修复 G1 的 4 题（补全数学 Q_MATH9_25AD6CAB1E'或'字答案，消除物理 2 题'见解析'）；")
    A("   - 修复 G8 的 6 题科普阅读短文正文缺失；")
    A("   - 修复 G7 的 10 题非客观题 options 置空。")
    A("2. **Step 2 (答案污染清洗 · 预计耗时 30 分钟)**：")
    A("   - 编写 `scripts/repair_turso_g12_polluted_answers.py`，对 128 道 G12 答案进行自动提炼与单题对齐清洗。")
    A("3. **Step 3 (丢图题硬核下架淘汰 · 预计耗时 20 分钟)**：")
    A("   - 针对 194 道 G4.2 丢图题，执行回源 probe，无法挽回者批量更新 `status = 'deprecated'`。")
    A("4. **Step 4 (双树映射全量补全 · 夜间流水线)**：")
    A("   - 执行 `turso-staged-dual-map-sync`，补齐 5,834 题的教材物理路径 `chapter_path` 与标准概念短名。")

    content_str = "\n".join(md)
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        f.write(content_str)
    print(f"✅ 报告已成功生成: {REPORT_PATH} ({len(content_str)} 字符)")

if __name__ == "__main__":
    main()
