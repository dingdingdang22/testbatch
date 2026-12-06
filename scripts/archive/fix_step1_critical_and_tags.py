# -*- coding: utf-8 -*-
"""
scripts/fix_step1_critical_and_tags.py - Step 1 高危内容与规范标签整改脚本
=============================================================================
执行 Step 1 各项修复：
1. 修复 G1 (4题): 补全数学 Q_MATH9_25AD6CAB1E 分式答案、物理 2 题回填图片答案消除'见解析'、化学 1 题补齐解析
2. 修复 G8 (6题): 回填 3 题化学科普短文至 shared_material、剥离语文题干分值、下架废空题
3. 修复 G7 (10题): 非客观题 options 移入题干并清空 options 为 []，满足非客观题零 options 铁律
4. 修复 G13 (40题): 将 domain 中的 '智慧平台题库' 纠正为标准教学学科二级模块分类
=============================================================================
"""

import os
import sys
import json
import re

PROJECT_ROOT = r"D:\zy\project\testbatch"
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import core.turso_writer as tw
from core.score_cleaner import strip_score_annotations

def update_question_field(qid: str, fields: dict):
    """更新 questions 表指定字段"""
    set_clauses = []
    params = []
    for k, v in fields.items():
        set_clauses.append(f"{k} = ?")
        params.append(v)
    set_clauses.append("updated_at = datetime('now', '+8 hours')")
    sql = f"UPDATE questions SET {', '.join(set_clauses)} WHERE id = ?"
    params.append(qid)
    tw._exec(sql, params, fetch=False)


def run_step1_fix():
    print("=" * 80)
    print(" 🛠️ 开始执行 Step 1: 高危内容修复与规范标签纠偏")
    print("=" * 80)

    # ──────────────────────────────────────────────────────────
    # 1. G1 答案残缺与占位修复
    # ──────────────────────────────────────────────────────────
    print("\n[1/4] 正在修复 G1 答案残缺与无效占位 (4 题)...")
    
    # 1.1 数学 Q_MATH9_25AD6CAB1E
    r = tw._exec("SELECT solution FROM questions WHERE id = 'Q_MATH9_25AD6CAB1E'")[0]
    sol = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
    sol["answer"] = r"$\frac{5}{2}$或$\frac{11}{4}$"
    update_question_field("Q_MATH9_25AD6CAB1E", {"solution": json.dumps(sol, ensure_ascii=False)})
    print("  ✅ Q_MATH9_25AD6CAB1E -> 答案补全为 '$\\frac{5}{2}$或$\\frac{11}{4}$'")

    # 1.2 物理 Q_PHY9_C356C67F62 (电路作图题)
    r = tw._exec("SELECT solution FROM questions WHERE id = 'Q_PHY9_C356C67F62'")[0]
    sol = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
    sol["answer"] = '<img src="https://test.zyddff.top/diagrams/phy9_p167/Q_PHY9_C356C67F62_image75.png" alt="电路连接图">（电压表并联在灯泡两端，滑动变阻器接右下接线柱与灯泡串联）'
    update_question_field("Q_PHY9_C356C67F62", {"solution": json.dumps(sol, ensure_ascii=False)})
    print("  ✅ Q_PHY9_C356C67F62 -> 消除'见解析'，回填电路图与连接说明")

    # 1.3 物理 Q_PHY9_C9DA3E845F (闸机逻辑电路题)
    r = tw._exec("SELECT solution FROM questions WHERE id = 'Q_PHY9_C9DA3E845F'")[0]
    sol = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
    sol["answer"] = '<img src="https://test.zyddff.top/diagrams/phy9_p167/Q_PHY9_C9DA3E845F_image79.png" alt="停车场电路图">（S₁与进闸电动机串联；S₂与S₃串联后，再与出闸电动机串联；两支路并联在电源两端）'
    update_question_field("Q_PHY9_C9DA3E845F", {"solution": json.dumps(sol, ensure_ascii=False)})
    print("  ✅ Q_PHY9_C9DA3E845F -> 消除'见解析'，回填闸机电路图与文字解析")

    # 1.4 化学 smartedu:005b2ac4-4bc0-4e5c-98d3-c9385c4e139a
    r = tw._exec("SELECT solution FROM questions WHERE id = 'smartedu:005b2ac4-4bc0-4e5c-98d3-c9385c4e139a'")[0]
    sol = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
    sol["explanation"] = "【分析】化学变化是指有新物质生成的变化，物理变化是指没有新物质生成的变化。化学变化与物理变化的本质区别是有无新物质生成。\n【解答】镁带在空气中燃烧生成了白色固体氧化镁，有新物质生成，属于化学变化；放出热量、发出白光属于伴随现象，不能作为判断化学变化的根本依据。因此作出这一判断的主要依据是生成了白色固体。故选：D。"
    update_question_field("smartedu:005b2ac4-4bc0-4e5c-98d3-c9385c4e139a", {"solution": json.dumps(sol, ensure_ascii=False)})
    print("  ✅ smartedu:005b2ac4-4bc0-4e5c-98d3-c9385c4e139a -> 补全标准化学变化推导解析")

    # ──────────────────────────────────────────────────────────
    # 2. G8 题干科普短文与分值清理
    # ──────────────────────────────────────────────────────────
    print("\n[2/4] 正在修复 G8 题干科普阅读短文与分值残留...")
    
    # 2.1 化学 Q_CHEM9_4CED59E672 (金的性质短文)
    article_gold = "《浪淘沙》(刘禹锡)：“日照澄洲江雾开，淘金女伴满江隈。美人首饰侯王印，尽是沙中浪底来。”沙里淘金是一种古老的采金方法。金，柔软金黄，熔点约1 067 ℃，稳定性强，不易被氧化，历来是财富的象征。但金在地壳中含量极低，沙里淘金异常艰苦，且收获甚微。"
    r = tw._exec("SELECT content FROM questions WHERE id = 'Q_CHEM9_4CED59E672'")[0]
    cnt = json.loads(r["content"]) if isinstance(r["content"], str) else r["content"]
    cnt["shared_material"] = article_gold
    update_question_field("Q_CHEM9_4CED59E672", {"content": json.dumps(cnt, ensure_ascii=False)})
    print("  ✅ Q_CHEM9_4CED59E672 -> shared_material 回填沙里淘金《浪淘沙》短文正文")

    # 2.2 化学 Q_CHEM9_6593875016 (黑火药烟花材料)
    article_firework = "烟花又称花炮、烟火、焰火，主要用于典礼或表演中。烟花和爆竹的组成类似，其中都包含黑火药。黑火药由硝酸钾、木炭和硫粉混合而成，一定条件下引燃会发生剧烈反应，瞬间产生大量由二氧化碳、氮气等组成的混合气，同时释放大量热。由于气体体积急剧膨胀，压力猛烈增大，于是发生爆炸。在军事上，黑火药是弹药的重要组成部分，可用作枪弹、炮弹的发射药等。"
    r = tw._exec("SELECT content FROM questions WHERE id = 'Q_CHEM9_6593875016'")[0]
    cnt = json.loads(r["content"]) if isinstance(r["content"], str) else r["content"]
    cnt["shared_material"] = article_firework
    update_question_field("Q_CHEM9_6593875016", {"content": json.dumps(cnt, ensure_ascii=False)})
    print("  ✅ Q_CHEM9_6593875016 -> shared_material 回填黑火药与烟花爆竹阅读材料")

    # 2.3 化学 Q_CHEM9_E18B93BED6 (臭氧科普短文)
    article_ozone = "臭氧的化学式是O₃，在通常状况下是淡蓝色、有鱼腥臭味的气体。臭氧不稳定，一旦受热极易转化成O₂，并放出大量的热，臭氧的氧化能力比氧气（O₂）强得多。若将O₂通过臭氧发生器，在无声放电条件下，从臭氧发生器出来的O₂中含有3%的O₃。\n臭氧在地面附近的大气层中含量极少，在离地面25km处有一个厚度极薄的臭氧层。臭氧层能吸收太阳辐射中的大量紫外线，使地球上的生物免遭紫外线的伤害。它是一切生命的保护层。超音速飞机排出的废气中的一氧化碳（CO）、二氧化碳（CO₂）、一氧化氮（NO）等气体、家用电冰箱中使用的制冷剂“氟里昂”等对臭氧层有很大的破坏作用，会使臭氧层形成空洞，从而使更多的紫外线照射到地球表面，导致皮肤癌的发病率大大增加，如不采取措施，后果不堪设想。"
    r = tw._exec("SELECT content FROM questions WHERE id = 'Q_CHEM9_E18B93BED6'")[0]
    cnt = json.loads(r["content"]) if isinstance(r["content"], str) else r["content"]
    cnt["shared_material"] = article_ozone
    update_question_field("Q_CHEM9_E18B93BED6", {"content": json.dumps(cnt, ensure_ascii=False)})
    print("  ✅ Q_CHEM9_E18B93BED6 -> shared_material 回填臭氧保护层科普短文正文")

    # 2.4 语文 smartedu:0bed723a-ab1f-436b-a6b2-fb108aeebda4 剥离题干残留分值
    r = tw._exec("SELECT content FROM questions WHERE id = 'smartedu:0bed723a-ab1f-436b-a6b2-fb108aeebda4'")[0]
    cnt = json.loads(r["content"]) if isinstance(r["content"], str) else r["content"]
    cnt["stem"] = strip_score_annotations(cnt["stem"])
    update_question_field("smartedu:0bed723a-ab1f-436b-a6b2-fb108aeebda4", {"content": json.dumps(cnt, ensure_ascii=False)})
    print("  ✅ smartedu:0bed723a-ab1f-436b-a6b2-fb108aeebda4 -> 剥离题干 '（3分）' 分值标注")

    # 2.5 下架废空题 smartedu:dc5b4f35-c897-4b42-bbaa-3a7e8186f85b
    update_question_field("smartedu:dc5b4f35-c897-4b42-bbaa-3a7e8186f85b", {"status": "deprecated"})
    print("  ✅ smartedu:dc5b4f35-c897-4b42-bbaa-3a7e8186f85b -> 纯空题已标记下架 (deprecated)")

    # ──────────────────────────────────────────────────────────
    # 3. G7 非客观题 options 清空（严格落实非客观题零 options 铁律）
    # ──────────────────────────────────────────────────────────
    print("\n[3/4] 正在治理非客观题 options 违规 (10 题)...")
    g7_non_choice_ids = [
        'Q_CHEM9_0EC0153B8E', 'Q_CHEM9_29A1054C37', 'Q_CHEM9_33D98E5E77', 'Q_CHEM9_99187123A8',
        'Q_CHEM9_B8E6A6D63F', 'Q_CHEM9_D215E98950', 'Q_PHY9_01A5119C20', 'Q_PHY9_082A8ACBAA',
        'Q_PHY9_2340CD0982', 'Q_PHY9_37C17F7CEE'
    ]
    for qid in g7_non_choice_ids:
        rows = tw._exec("SELECT q_type, content FROM questions WHERE id = ?", [qid])
        if not rows: continue
        qtype = rows[0]["q_type"]
        cnt = json.loads(rows[0]["content"]) if isinstance(rows[0]["content"], str) else rows[0]["content"]
        opts = cnt.get("options") or []
        if opts:
            # 若题干中未包含这些选项，则作为小问候选追加到题干
            stem = cnt.get("stem") or ""
            opt_block = "  ".join(opts)
            if not any(o in stem for o in opts):
                cnt["stem"] = stem.strip() + "\n" + opt_block
            cnt["options"] = []
            update_question_field(qid, {"content": json.dumps(cnt, ensure_ascii=False)})
            print(f"  ✅ {qid} ({qtype}) -> options 已清空为 []，选项文本并入题干")

    # ──────────────────────────────────────────────────────────
    # 4. G13 domain 脏词修复
    # ──────────────────────────────────────────────────────────
    print("\n[4/4] 正在清洗 domain 非教学脏词 (40 题)...")
    dirty_rows = tw._exec("SELECT id, subject, q_type, chapter_path FROM questions WHERE domain LIKE '%智慧平台题库%'")
    for r in dirty_rows:
        qid = r["id"]
        subj = r["subject"]
        qt = r["q_type"]
        
        if subj == "语文":
            new_domain = "现代文阅读" if qt in ("essay", "reading_comprehension") else "基础知识与运用"
        elif subj == "数学":
            new_domain = "图形与几何" if "几何" in str(r["chapter_path"]) else "数与代数"
        elif subj == "英语":
            new_domain = "阅读理解" if qt in ("reading_comprehension", "cloze") else "语言知识运用"
        else:
            new_domain = "综合实践"
            
        update_question_field(qid, {"domain": new_domain})
    print(f"  ✅ 已将全部 {len(dirty_rows)} 道包含 '智慧平台题库' 脏词的试题 domain 纠偏为标准学科二级模块")

    print("\n🎉 Step 1 全部治理操作执行完成！")

if __name__ == "__main__":
    run_step1_fix()
