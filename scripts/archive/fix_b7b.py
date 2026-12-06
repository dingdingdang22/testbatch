import os, sys, json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import turso_writer

def fix_b7b():
    qid = "Q_CHN9_B7B086EE40"
    rows = turso_writer._exec(f"SELECT * FROM questions WHERE id = '{qid}'")
    if not rows:
        print(f"Error: {qid} not found")
        return
    r = dict(rows[0])
    
    # 清洗材料文本
    mat_text = """阅读下面文言文，完成各题。
孔子家语
孔子曰：“吾死之后，则商①也日<span class=\"qb-em-dot\" style=\"text-emphasis:dot;-webkit-text-emphasis:dot;text-emphasis-position:under\">益</span>，赐<span class=\"qb-em-dot\" style=\"text-emphasis:dot;-webkit-text-emphasis:dot;text-emphasis-position:under\">②</span>也日损<span class=\"qb-em-dot\" style=\"text-emphasis:dot;-webkit-text-emphasis:dot;text-emphasis-position:under\">③</span>。”曾子曰：“何谓也？”子曰：“商好与贤己者处，赐好说不若己者。不知其子，视其父；不知其人，视其友；不知其君，视其所使；不识其地，视其草木。”<span class=\"qb-em-dot\" style=\"text-emphasis:dot;-webkit-text-emphasis:dot;text-emphasis-position:under\">故</span>曰：“<u>与善人居，如入芝兰之室，久而不闻其香，即与之化矣</u>。与不善人居，如入鲍鱼之肆<u>④</u>久而不闻其臭，亦与之化矣。丹之所藏者赤，漆<u>⑤</u>之所藏者黑，<span class=\"qb-em-dot\" style=\"text-emphasis:dot;-webkit-text-emphasis:dot;text-emphasis-position:under\">是</span>以君子必慎其所与处者焉。”
【注释】①商：卜商，字子夏。②赐：端木赐，字子贡。③损：退步，消减。④鲍鱼之肆：指代污浊的环境，也比喻恶人聚集的地方。鲍鱼，咸鱼；⑤肆，店铺。漆：墨漆。"""

    sub_questions = [
        {
            "sub_id": 1,
            "sub_q_type": "blank",
            "score": 3,
            "stem": "34．解释文中加点的词。\n（1）益(     )    （2）故(     )    （3）是(     )",
            "options": [],
            "answer": "34．进步     因此，所以     这",
            "solution": "【第34题解析】考查文言词语理解。\n（1）句意：子夏会比以前更进一步。益：进步；\n（2）句意：所以说。故：因此，所以；\n（3）句意：因此君子选择与什么样的人相处，一定要慎重。是：这。"
        },
        {
            "sub_id": 2,
            "sub_q_type": "essay",
            "score": 4,
            "stem": "35．翻译文中画线语句。\n（1）商好与贤己者处，赐好说不若己者。\n（2）与善人居，如入芝兰之室，久而不闻其香，即与之化矣。",
            "options": [],
            "answer": "35．（1）子夏喜爱同比自己贤明的人在一起，子贡喜欢谈论才质比不上自己的人。（2）常和品行高尚的人在一起，就像沐浴在种植芝兰散满香气的屋子里一样，时间长了便闻不到香味，但本身已经充满香气了。",
            "solution": "【第35题解析】考查文言句子翻译。重点词语有：\n（1）好：喜欢；与：和；不若：比不上。\n（2）善人：品德高尚的人；室：房屋；化：融为一体。"
        },
        {
            "sub_id": 3,
            "sub_q_type": "essay",
            "score": 3,
            "stem": "36．读完《孔子家语》之后，请用自己的话说说带给你怎样的启示？",
            "options": [],
            "answer": "36．生活中要善于和品德高尚的人结交，多学习他们的优点和长处，避免受到道德品行恶劣人的影响。",
            "solution": "【第36题解析】考查阅读启示。答案不唯一。\n示例：交朋友要谨慎，要交益友，不交损友。"
        }
    ]

    total_ans = (
        "34．进步     因此，所以     这\n"
        "35．（1）子夏喜爱同比自己贤明的人在一起，子贡喜欢谈论才质比不上自己的人。（2）常和品行高尚的人在一起，就像沐浴在种植芝兰散满香气的屋子里一样，时间长了便闻不到香味，但本身已经充满香气了。\n"
        "36．生活中要善于和品德高尚的人结交，多学习他们的优点和长处，避免受到道德品行恶劣人的影响。"
    )

    total_expl = (
        "【第34题解析】考查文言词语理解。\n（1）句意：子夏会比以前更进一步。益：进步；\n（2）句意：所以说。故：因此，所以；\n（3）句意：因此君子选择与什么样的人相处，一定要慎重。是：这。\n\n"
        "【第35题解析】考查文言句子翻译。重点词语有：\n（1）好：喜欢；与：和；不若：比不上。\n（2）善人：品德高尚的人；室：房屋；化：融为一体。\n\n"
        "【第36题解析】考查阅读启示。答案不唯一。\n示例：交朋友要谨慎，要交益友，不交损友。"
    )

    content_dict = {
        "stem": "阅读下面的文言文，完成下面各题。",
        "material": {
            "title": "孔子家语",
            "text": mat_text,
            "genre": "classical",
            "word_count": len(mat_text)
        },
        "sub_questions": sub_questions,
        "svg_diagram": "",
        "shared_passage": mat_text,
        "shared_material": mat_text,
        "options": [],
        "category": "compound"
    }

    sol_dict = {
        "answer": total_ans,
        "explanation": total_expl,
        "rubric": "阅读理解复合大题评分标准：小题要点完整、紧扣主旨即可得分。"
    }

    new_content_json = json.dumps(content_dict, ensure_ascii=False)
    new_sol_json = json.dumps(sol_dict, ensure_ascii=False)
    new_domain = "古代诗文阅读"
    new_chapter_path = "课外文言文拓展 / 诸子散文与史传文学"

    print("Updating question", qid)
    turso_writer._exec("""
        UPDATE questions
        SET content = ?,
            solution = ?,
            domain = ?,
            chapter_path = ?,
            version = version + 1,
            updated_at = datetime('now')
        WHERE id = ?
    """, (new_content_json, new_sol_json, new_domain, new_chapter_path, qid))

    print("Update complete! Verifying...")
    v_rows = turso_writer._exec(f"SELECT * FROM questions WHERE id = '{qid}'")
    v_r = dict(v_rows[0])
    v_c = json.loads(v_r['content'])
    print("Verification:")
    print("  Material Title:", v_c['material']['title'])
    print("  Material Text Preview:", v_c['material']['text'][:80].replace('\n', ' '))
    print("  Sub Questions Count:", len(v_c['sub_questions']))
    for sq in v_c['sub_questions']:
        print(f"    Sub #{sq['sub_id']} [{sq['sub_q_type']}] {sq['stem'][:40].replace(chr(10), ' ')}")

if __name__ == '__main__':
    fix_b7b()
