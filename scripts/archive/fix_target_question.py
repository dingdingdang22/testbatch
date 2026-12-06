import sys
import os
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from turso_writer import _exec

TARGET_ID = 'Q_CHN9_E42F85777C'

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

def fix():
    # 1. 查询原有题目
    old = _exec("SELECT * FROM questions WHERE id = ?", [TARGET_ID])
    if not old:
        print(f"Error: Question {TARGET_ID} not found!")
        return
    q = old[0]
    old_sol = json.loads(q['solution'])
    
    # 铁律：原试题题干与答案一字不改
    sub_stem = "选文的标题有什么深刻的含义？"
    sub_answer = old_sol['answer']
    sub_explanation = old_sol['explanation']
    sub_rubric = old_sol.get('rubric', "单题评分标准：按要点给分。")

    # 构建 dofee2 标准复合大题 content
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
                "answer": sub_answer,
                "solution": sub_explanation
            }
        ]
    }
    
    new_solution = {
        "answer": sub_answer,
        "explanation": sub_explanation,
        "rubric": sub_rubric
    }

    # 修正元数据：移出《沁园春·雪》，归入现代文阅读
    new_domain = "现代文阅读"
    new_q_type = "reading"
    new_topic_ids = '["C_053"]'
    new_topic_names = '["中考现代文阅读与写作"]'
    new_chapter_path = "课外现代文阅读拓展 / 记叙文与小小说精读"
    new_textbook_node_id = "T_SEC_READING_EXT"
    
    sql = """
    UPDATE questions 
    SET domain = ?,
        q_type = ?,
        content = ?,
        solution = ?,
        topic_ids = ?,
        topic_names = ?,
        chapter_path = ?,
        textbook_node_id = ?,
        version = version + 1,
        updated_at = datetime('now')
    WHERE id = ?
    """
    params = [
        new_domain,
        new_q_type,
        json.dumps(new_content, ensure_ascii=False),
        json.dumps(new_solution, ensure_ascii=False),
        new_topic_ids,
        new_topic_names,
        new_chapter_path,
        new_textbook_node_id,
        TARGET_ID
    ]
    
    changes = _exec(sql, params, fetch=False)
    print(f"Updated question {TARGET_ID}, changes: {changes}")
    
    # 验证回读
    updated = _exec("SELECT * FROM questions WHERE id = ?", [TARGET_ID])[0]
    print("Verification:")
    print("domain:", updated['domain'])
    print("q_type:", updated['q_type'])
    print("chapter_path:", updated['chapter_path'])
    c = json.loads(updated['content'])
    print("category:", c.get('category'))
    print("material title:", c.get('material', {}).get('title'))
    print("sub_questions count:", len(c.get('sub_questions', [])))
    print("sub_question 1 stem:", c['sub_questions'][0]['stem'])
    print("sub_question 1 answer:", c['sub_questions'][0]['answer'])

if __name__ == "__main__":
    fix()
