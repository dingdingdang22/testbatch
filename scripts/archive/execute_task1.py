import sys
import os
import json
import re

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from turso_writer import _exec

ARTICLE_TEXT = """开阔、坦荡的田野里，一位农民正在种高粱。他把那些瘪种子一一挑了出来，只拣饱满的种子种到地里。

这时，一位到乡下游玩的城里人，带着儿子路过这里。城里人的儿子第一次看到有人种庄稼，感到非常新鲜，拽着父亲停了下来，目不转睛地盯着农民的一举一动。农民宽厚地望了他们一眼，报之友好一笑，继续挑他的种子、种他的地。

城里人的儿子把嘴巴附在城里人耳边，父子俩嘀嘀咕咕了半天，不知在说些啥。

不一会儿，他们停止了嘀咕。城里人靠近农民身边，小心翼翼地恳求说：“那些瘪种子，你把它们也种到地里好吗？”

城里人怎么会有这种想法？农民很奇怪。他摇了摇头，果断地说：“不可以！我指望着庄稼吃饭呢，瘪种子长出的庄稼怎么能保证产量？”

城里人回头望了儿子一眼，沉默了起来。半晌，他以极其隐蔽的动作，掏出一张百元钞票，悄悄塞到农民手中，压低声音说：“因为一场医疗事故，我儿子的两个耳朵听力严重受损，非要附耳说话才能听清。在同龄的小朋友面前，他总是感到自卑。今天，他看到了那些被你抛弃在一边的瘪种子，感到很难过，就问我它们为什么受冷落，难道是它们不能发芽吗？……所以，我希望你能把那些瘪种子也种到地里，给我儿子一次鼓励、一个希望。这一百元钱，就算是对你播种瘪种子造成减产的补偿吧。”

农民听了，心中一热，忙把百元钞票推了回去，毫不犹豫地说：“这钱我不能收！不过，这瘪种子我种！咱绝不能让孩子们的希望落空！”

说着，农民真的把那些瘪种子均匀地播撒在了一块地角里，并覆上了厚厚的泥土。看到这一幕，城里人及其儿子开心地笑了。

几年过去了，那块地角里的高粱苗虽然比别处的高粱矮了许多，稀稀拉拉的，但它们终究还是顽强地抽出了穗，在秋风中摇曳。

看着那些历经风雨、顽强长大的瘪高粱，农民的心被深深地触动了：“再弱的种子，也要发芽；再嫩的幼苗，也渴望长大！”作为一名种地的老手，这个道理他懂！

此后不久，这位农民做出了一个让全村人震惊的决定：他不再把那个因患病而导致双腿残疾、常年自闭的儿子关在家里。他决心拿出自己所有的积蓄，去最好的医院，为儿子安装最好的假肢！他要让儿子开开心心地走出家门，大大方方地发芽、开花，直至结出属于他自己的、或大或小的果实。"""

def fix_sibling_questions():
    print("=" * 60)
    print("1.1 修复《弱种子也要发芽》两道同源孤立小题")
    print("=" * 60)
    
    siblings = ['Q_CHN9_B6405749B1', 'Q_CHN9_8FFAA41C55']
    for qid in siblings:
        rows = _exec("SELECT * FROM questions WHERE id = ?", [qid])
        if not rows:
            print(f"Question {qid} not found")
            continue
        q = rows[0]
        c = json.loads(q['content'])
        sol = json.loads(q['solution'])
        
        # 铁律：原题干、原答案一字不改
        stem = c.get('stem', '')
        # 如果题干有前置引导语 "阅读文段完成下面小题。\n\n"，保留作为小题题干或清洗
        sub_stem = stem.replace("阅读文段完成下面小题。\n\n", "").strip() if "阅读文段完成下面小题。\n\n" in stem else stem
        sub_ans = sol.get('answer', '')
        sub_expl = sol.get('explanation', '')
        sub_rubric = sol.get('rubric', '单题评分标准：按要点给分。')
        
        new_content = {
            "category": "compound",
            "stem": "阅读下面的文字，回答问题。",
            "options": [],
            "svg_diagram": "",
            "material": {
                "title": "弱种子也要发芽",
                "author": "刘克升",
                "genre": "narrative",
                "word_count": len(ARTICLE_TEXT),
                "text": ARTICLE_TEXT
            },
            "sub_questions": [
                {
                    "sub_id": 1,
                    "sub_q_type": "essay",
                    "score": 4,
                    "stem": sub_stem,
                    "options": [],
                    "answer": sub_ans,
                    "solution": sub_expl
                }
            ]
        }
        
        sql = """
        UPDATE questions
        SET domain = '现代文阅读',
            q_type = 'reading',
            content = ?,
            topic_ids = '["C_053"]',
            topic_names = '["中考现代文阅读与写作"]',
            chapter_path = '课外现代文阅读拓展 / 记叙文与小小说精读',
            textbook_node_id = 'T_SEC_READING_EXT',
            version = version + 1,
            updated_at = datetime('now')
        WHERE id = ?
        """
        _exec(sql, [json.dumps(new_content, ensure_ascii=False), qid], fetch=False)
        print(f"Successfully fixed sibling question: {qid}")

def deprecate_broken_questions():
    print("=" * 60)
    print("1.2 批量淘汰（状态下架）缺失语篇材料的严重残缺题")
    print("=" * 60)
    
    with open('scripts/audit_dependent_questions_report.json', 'r', encoding='utf-8') as f:
        data = json.load(f)
        
    broken_ids = []
    # 过滤出真正的残缺小题（排除已修复的弱种子三道题、排除作文题、排除常识填空题）
    skip_ids = {'Q_CHN9_E42F85777C', 'Q_CHN9_B6405749B1', 'Q_CHN9_8FFAA41C55'}
    
    for item in data['missing_material_cases']:
        qid = item['id']
        if qid in skip_ids:
            continue
        stem = item['stem']
        if any(k in stem for k in ['按要求作文', '自拟题目', '自拟文题', '写一篇文章', '写一篇议论文', '写一篇作文', '文学文化常识填空', '阅读《水浒传》的部分目录']):
            continue
        broken_ids.append(qid)
        
    # 加入英语 3 道残缺题
    eng_broken = ['Q_ENG9_21FA62898F', 'Q_ENG9_7CC9C1CCFE', 'Q_ENG9_804BEC7D74']
    broken_ids.extend(eng_broken)
    
    print(f"准备淘汰下架无材料残缺题数量: {len(broken_ids)}")
    
    # 执行批量状态更新为 deprecated
    deprecate_sql = f"UPDATE questions SET status = 'deprecated', updated_at = datetime('now') WHERE id IN ({','.join(['?']*len(broken_ids))})"
    _exec(deprecate_sql, broken_ids, fetch=False)
    print(f"成功将 {len(broken_ids)} 道残缺题标记为 deprecated (下架淘汰)")
    
    # 保存下架题清单存档
    with open('scripts/deprecated_broken_questions_list.json', 'w', encoding='utf-8') as f:
        json.dump(broken_ids, f, indent=2)

if __name__ == "__main__":
    fix_sibling_questions()
    deprecate_broken_questions()
