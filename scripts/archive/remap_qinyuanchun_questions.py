import sys
import os
import json
import re

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from turso_writer import _exec, _host, TURSO_TOKEN
from scripts.migrate_shared_passages_to_compound import exec_batch_statements

def classify_question(stem: str, passage: str, domain: str, topic_names: str):
    full_text = (passage + "\n" + stem).strip()
    
    # 1. 真实沁园春本课（保留）
    QIN_KEYWORDS = ["沁园春", "毛泽东", "北国风光", "千里冰封", "万里雪飘", "望长城内外", "山舞银蛇", "原驰蜡象", "欲与天公试比高", "须晴日", "红装素裹", "江山如此多娇", "引无数英雄竞折腰", "秦皇汉武", "唐宗宋祖", "一代天骄", "成吉思汗", "只识弯弓射大雕", "数风流人物", "还看今朝"]
    if any(k in full_text for k in QIN_KEYWORDS):
        return {
            "keep": True,
            "chapter_path": "第一单元 活动•探究 / 任务一 学习鉴赏：《沁园春·雪》的意象与情感",
            "textbook_node_id": "T_SEC_13_01",
            "domain": "现代诗词精读",
            "topic_ids": '["C_031"]',
            "topic_names": '["现代诗词精读与鉴赏"]'
        }
        
    # 2. 初中文言文名篇
    CLASSIC_PROSE = [
        ("诫子书", "第四单元 / 阅读：诫子书", "T_SEC_43_04", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("世说新语", "第二单元 / 阅读：《世说新语》二则", "T_SEC_41_04", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("陈太丘与友期行", "第二单元 / 阅读：《世说新语》二则", "T_SEC_41_04", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("咏雪", "第二单元 / 阅读：《世说新语》二则", "T_SEC_41_04", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("论语", "第三单元 / 阅读：《论语》十二章", "T_SEC_42_04", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("狼", "第五单元 / 任务一 体会人与动物的关系：狼", "T_SEC_44_04", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("活板", "第五单元 / 阅读：活板", "T_SEC_47_05", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("爱莲说", "第五单元 / 阅读：陋室铭与爱莲说", "T_SEC_47_03", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("陋室铭", "第五单元 / 阅读：陋室铭与爱莲说", "T_SEC_47_03", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("桃花源记", "第三单元 / 古诗文名篇：桃花源记", "T_SEC_48_01", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("小石潭记", "第三单元 / 古诗文名篇：小石潭记", "T_SEC_48_05", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("三峡", "第三单元 / 古诗文名篇：三峡", "T_SEC_48_02", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("答谢中书书", "第三单元 / 古诗文名篇：答谢中书书", "T_SEC_48_03", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("记承天寺夜游", "第三单元 / 古诗文名篇：记承天寺夜游", "T_SEC_48_04", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("岳阳楼记", "第三单元 / 任务一 游目骋怀：岳阳楼记", "T_SEC_53_01", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("醉翁亭记", "第三单元 / 任务一 游目骋怀：醉翁亭记", "T_SEC_53_02", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("湖心亭看雪", "第三单元 / 任务一 游目骋怀：湖心亭看雪", "T_SEC_53_03", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("富贵不能淫", "第六单元 / 富贵不能淫", "T_SEC_50_01", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("生于忧患", "第六单元 / 生于忧患，死于安乐", "T_SEC_50_02", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("得道多助", "第六单元 / 得道多助，失道寡助", "T_SEC_50_03", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("鱼我所欲也", "第六单元 / 鱼我所欲也", "T_SEC_54_01", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("曹刿论战", "第六单元 / 曹刿论战", "T_SEC_54_02", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("邹忌讽齐王纳谏", "第六单元 / 邹忌讽齐王纳谏", "T_SEC_54_03", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
        ("出师表", "第六单元 / 出师表", "T_SEC_54_04", "文言文阅读", '["C_041"]', '["文言文文意理解与字词"]'),
    ]
    for kw, cp, nid, dom, tid, tnm in CLASSIC_PROSE:
        if kw in full_text:
            return {"keep": False, "chapter_path": cp, "textbook_node_id": nid, "domain": dom, "topic_ids": tid, "topic_names": tnm}

    # 3. 现代文课文名篇
    MODERN_LESSONS = [
        ("春", "第一单元 / 阅读：春", "T_SEC_41_01", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("济南的冬天", "第一单元 / 阅读：济南的冬天", "T_SEC_41_02", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("雨的四季", "第一单元 / 阅读：雨的四季", "T_SEC_41_03", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("秋天的怀念", "第二单元 / 阅读：秋天的怀念", "T_SEC_42_01", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("散步", "第二单元 / 阅读：散步", "T_SEC_42_02", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("猫", "第五单元 / 任务一 体会人与动物的关系：猫", "T_SEC_44_01", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("我的白鸽", "第五单元 / 任务一 体会人与动物的关系：我的白鸽", "T_SEC_44_02", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("大雁归来", "第五单元 / 任务一 体会人与动物的关系：大雁归来", "T_SEC_44_03", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("皇帝的新装", "第六单元 / 阅读：皇帝的新装", "T_SEC_45_01", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("女娲造人", "第六单元 / 阅读：女娲造人", "T_SEC_45_02", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("背影", "第四单元 / 阅读：背影", "T_SEC_47_01", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("白杨礼赞", "第四单元 / 阅读：白杨礼赞", "T_SEC_47_02", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("昆明的雨", "第四单元 / 阅读：昆明的雨", "T_SEC_47_04", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("敬业与乐业", "第二单元 / 阅读：观点确定与论据的使用——以《敬业与乐业》为例", "T_SEC_52_01", "议论文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("中国人失掉自信力了吗", "第五单元 / 阅读：《中国人失掉自信力了吗》的论证方式", "T_SEC_55_01", "议论文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
        ("孤独之旅", "第四单元 / 阅读：小说赏析与人物成长——《孤独之旅》", "T_SEC_53_04", "现代文阅读", '["C_053"]', '["中考现代文阅读与写作"]'),
    ]
    for kw, cp, nid, dom, tid, tnm in MODERN_LESSONS:
        # 朱自清《春》注意防单字“春”误伤
        if kw == "春":
            if any(ck in full_text for ck in ["朱自清", "盼望着，盼望着，东风来了", "小草偷偷地从土里钻出来", "桃树、杏树、梨树"]):
                return {"keep": False, "chapter_path": cp, "textbook_node_id": nid, "domain": dom, "topic_ids": tid, "topic_names": tnm}
        elif kw in full_text:
            return {"keep": False, "chapter_path": cp, "textbook_node_id": nid, "domain": dom, "topic_ids": tid, "topic_names": tnm}

    # 4. 名著阅读
    CLASSIC_BOOKS = ["水浒", "西游记", "骆驼祥子", "朝花夕拾", "红星照耀中国", "简·爱", "艾青诗选", "儒林外史", "格列佛游记", "海底两万里", "童年", "钢铁是怎样炼成的"]
    if any(b in full_text for b in CLASSIC_BOOKS):
        return {
            "keep": False,
            "chapter_path": "名著导读与整本书阅读拓展 / 经典名著与文化常识",
            "textbook_node_id": "T_SEC_CLASSIC_EXT",
            "domain": "名著导读",
            "topic_ids": '["C_050"]',
            "topic_names": '["综合性学习与名著导读"]'
        }

    # 5. 作文 / 写作
    if any(w in stem for w in ["写一篇作文", "自拟题目", "写一篇文章", "按要求作文", "写作。", "以“", "以《"]) and len(stem) > 50:
        return {
            "keep": False,
            "chapter_path": "初中语文综合素养 / 专题写作与表达训练",
            "textbook_node_id": "T_SEC_WRITING_TRAIN",
            "domain": "写作",
            "topic_ids": '["C_053"]',
            "topic_names": '["中考现代文阅读与写作"]'
        }

    # 6. 古诗词阅读（但非沁园春）
    if any(w in full_text for w in ["唐诗", "宋词", "首联", "颔联", "颈联", "尾联", "诗眼", "词牌", "白居易", "杜甫", "李白", "苏轼", "辛弃疾"]):
        return {
            "keep": False,
            "chapter_path": "古代诗歌阅读与鉴赏拓展 / 经典诗词群文对比精读",
            "textbook_node_id": "T_SEC_POETRY_EXT",
            "domain": "古代诗歌鉴赏",
            "topic_ids": '["C_031"]',
            "topic_names": '["现代诗词精读与鉴赏"]'
        }

    # 7. 课外文言文阅读
    if any(w in full_text for w in ["【甲】", "【乙】", "文言文阅读", "两文", "画线句子翻译成现代汉语", "解释下列句中加点"]):
        return {
            "keep": False,
            "chapter_path": "文言文阅读与文意理解 / 课外文言文拓展对比阅读",
            "textbook_node_id": "T_SEC_CLASSICAL_EXT",
            "domain": "文言文阅读",
            "topic_ids": '["C_041"]',
            "topic_names": '["文言文文意理解与字词"]'
        }

    # 8. 课外现代文阅读（有材料）
    if passage or "选文" in stem or "阅读下面的文字" in stem:
        if any(w in full_text for w in ["论点", "论据", "论证"]):
            return {
                "keep": False,
                "chapter_path": "课外现代文阅读拓展 / 议论文与思辨文本阅读",
                "textbook_node_id": "T_SEC_EXT_ARGUMENT",
                "domain": "现代文阅读",
                "topic_ids": '["C_053"]',
                "topic_names": '["中考现代文阅读与写作"]'
            }
        return {
            "keep": False,
            "chapter_path": "课外现代文阅读拓展 / 记叙文与文学类文本精读",
            "textbook_node_id": "T_SEC_EXT_NARRATIVE",
            "domain": "现代文阅读",
            "topic_ids": '["C_053"]',
            "topic_names": '["中考现代文阅读与写作"]'
        }

    # 9. 基础积累与运用
    return {
        "keep": False,
        "chapter_path": "初中语文基础积累与运用 / 基础语法与核心素养精练",
        "textbook_node_id": "T_SEC_BASE_TRAIN",
        "domain": "基础积累与运用",
        "topic_ids": '["C_001"]',
        "topic_names": '["语文核心考点"]'
    }

def run_remap():
    print("=" * 60)
    print("任务 3: 处理错挂至《沁园春·雪》的语文题目精细化重映射")
    print("=" * 60)
    
    rows = _exec("SELECT id, subject, q_type, domain, content, solution, topic_names FROM questions WHERE subject='语文' AND chapter_path LIKE '%沁园春·雪%' AND status != 'deprecated'")
    total = len(rows)
    print(f"查出挂在《沁园春·雪》下的语文题目总数: {total}")
    
    kept_count = 0
    remapped_count = 0
    stat_by_category = {}
    
    BATCH_SIZE = 50
    stmts = []
    
    for r in rows:
        qid = r['id']
        c = json.loads(r['content']) if isinstance(r['content'], str) else (r['content'] or {})
        passage = (c.get('material', {}).get('text') if isinstance(c.get('material'), dict) else '') or c.get('shared_passage') or c.get('shared_material') or ''
        stem = c.get('stem') or ''
        
        info = classify_question(stem, passage, r['domain'], r['topic_names'])
        if info.get('keep'):
            kept_count += 1
            continue
            
        remapped_count += 1
        cat_key = info['chapter_path'].split('/')[0].strip()
        stat_by_category[cat_key] = stat_by_category.get(cat_key, 0) + 1
        
        update_sql = """
        UPDATE questions
        SET chapter_path = ?,
            textbook_node_id = ?,
            domain = ?,
            topic_ids = ?,
            topic_names = ?,
            version = version + 1,
            updated_at = datetime('now')
        WHERE id = ?
        """
        params = [
            info['chapter_path'],
            info['textbook_node_id'],
            info['domain'],
            info['topic_ids'],
            info['topic_names'],
            qid
        ]
        stmts.append((update_sql, params))
        
    print(f"\n分类统计: 真正归属《沁园春·雪》本课保留数: {kept_count}")
    print(f"需纠正重映射题目数: {remapped_count}")
    print("重映射目标分布:")
    for k, v in sorted(stat_by_category.items(), key=lambda x: x[1], reverse=True):
        print(f"  - {k}: {v} 道")
        
    for i in range(0, len(stmts), BATCH_SIZE):
        batch = stmts[i : i + BATCH_SIZE]
        exec_batch_statements(batch)
        print(f"Remap progress: {min(i + BATCH_SIZE, len(stmts))} / {len(stmts)}...")
        
    print("\n任务 3 重映射全部完成！")

if __name__ == "__main__":
    run_remap()
