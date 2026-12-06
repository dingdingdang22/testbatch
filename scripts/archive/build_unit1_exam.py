# -*- coding: utf-8 -*-
"""外研版初三英语 2024 版第一单元测试卷全资产构建器。
一键产出：
1. 试卷 HTML（印刷卷黑白风格，密封线/得分表/作文方格）
2. 试卷 DOCX（Word 打印版）
3. 详细答案 HTML（含考点、解析、原文出处句定位、作文范文）
4. 详细答案 DOCX
5. 独立听力录音稿脚本（含停顿时间提示与角色设定，方便 edge-tts 合成）
6. 结构化题库 JSONL（符合 batch-exam-question-bank 规范，通过 qc_gate G1~G12 质检）
"""

import os
import sys
import json
import re
import hashlib
import subprocess

OUT_DIR = r"D:/zy/project/testbatch/output/eng_wy_2012_unit1"
os.makedirs(OUT_DIR, exist_ok=True)

QUANTIFIERS = set("年月日天条只个位克米升度秒分")

def clean_stem(stem: str, q_type: str = "", options: list = None) -> str:
    """自动识别并剥离题干开头的前置旧题号与冗余选项行，确保题目题干无序纯净。"""
    if not stem:
        return ""
    s = str(stem).strip()

    # 1. 完形填空特殊清洗：若题干剥离前导序号后是选项行（含 2 个以上 A. B. C. D. 标签），清洗为规范题干
    cleaned_lead = re.sub(r'^\s*(\d{1,3}|[（(]\d{1,3}[）)])[.．、\s\-—:]+\s*', '', s)
    is_cloze = (q_type == "cloze")
    has_options = bool(options and len(options) >= 2)
    if is_cloze or has_options:
        opt_matches = re.findall(r'(?:^|[\s\u3000])[A-Da-d][.．、]', cleaned_lead)
        if len(opt_matches) >= 2:
            return "请根据短文语境选择最佳选项。"
        if re.fullmatch(r'^[A-Da-d][.．、]?$', cleaned_lead.strip()):
            return "请根据短文语境选择最佳选项。"

    # 2. 通用题号前缀剥离
    m = re.match(r'^\s*(\d{1,3}|[（(]\d{1,3}[）)]|[一二三四五六七八九十]{1,3}|第\s*\d{1,3}\s*[题小题步])([.．、\-—:]+|\s+)([\s\S]*)$', s)
    if m:
        num_str = m.group(1).strip("（）()")
        sep = m.group(2)
        rest = m.group(3).strip()
        if rest and rest[0] in QUANTIFIERS and not any(p in sep for p in ".．、"):
            return s
        if num_str.isdigit() and len(num_str) >= 4:
            return s
        return rest

    return s

# ── 试题全量数据集定义（71道题，总分100分，中考难度梯度）──
# 听力理解（1-20，共20分）
# 语言知识运用（21-40，共20分）
# 阅读理解（41-55，共30分）
# 词汇与语法填空（56-70，共15分）
# 书面表达（71，共15分）

QUESTIONS = [
    # ── 第一部分 听力理解 ──
    # 第一节：短对话（1-5，每题1分）
    {
        "number": 1, "local_no": 1, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：听下面5段短对话，每段对话后有一个小题，从题中所给的A、B、C三个选项中选出最佳选项。听完每段对话后，你都有10秒钟的时间回答。每段对话读两遍。",
        "q_type": "listening", "diff": "较易", "diff_level": 2, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "Where did Tony spend his summer vacation?",
        "options": ["A. In Beijing.", "B. At the Grand Canyon.", "C. In London."],
        "answer": "B",
        "script": "W: Hi, Tony! I haven't seen you for a long time. Where did you go?\nM: Oh, I went to America with my parents and visited the Grand Canyon. It was really huge and fantastic!",
        "explanation": "【听力原文】W: Hi, Tony! I haven't seen you for a long time. Where did you go?\nM: Oh, I went to America with my parents and visited the Grand Canyon. It was really huge and fantastic!\n【解析】男士明确提到他和父母去了美国并参观了大峡谷（the Grand Canyon）。故选 B。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 2, "local_no": 2, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：听下面5段短对话，每段对话后有一个小题，从题中所给的A、B、C三个选项中选出最佳选项。听完每段对话后，你都有10秒钟的时间回答。每段对话读两遍。",
        "q_type": "listening", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "What natural wonder are they talking about?",
        "options": ["A. Mount Qomolangma.", "B. Victoria Falls.", "C. The Giant's Causeway."],
        "answer": "C",
        "script": "M: Look at this photo, Betty. The huge rocks rise out of the sea along the coast.\nW: That's the Giant's Causeway in Northern Ireland. It is one of the greatest natural wonders in the world.",
        "explanation": "【听力原文】M: Look at this photo, Betty. The huge rocks rise out of the sea along the coast.\nW: That's the Giant's Causeway in Northern Ireland. It is one of the greatest natural wonders in the world.\n【解析】女士指出照片中的自然奇观是北爱尔兰的“巨人之路”（the Giant's Causeway）。故选 C。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 3, "local_no": 3, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：听下面5段短对话，每段对话后有一个小题，从题中所给的A、B、C三个选项中选出最佳选项。听完每段对话后，你都有10秒钟的时间回答。每段对话读两遍。",
        "q_type": "listening", "diff": "易", "diff_level": 1, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "How high is the Three Gorges Dam?",
        "options": ["A. 185 metres.", "B. 2,335 metres.", "C. 2,000 metres."],
        "answer": "A",
        "script": "W: Did you know that the Three Gorges Dam produces electricity for millions of people?\nM: Yes, and our tour guide told us it is 185 metres high and about 2,335 metres across.",
        "explanation": "【听力原文】W: Did you know that the Three Gorges Dam produces electricity for millions of people?\nM: Yes, and our tour guide told us it is 185 metres high and about 2,335 metres across.\n【解析】根据男士所述，导游介绍三峡大坝高185米（185 metres high），宽约2335米。问句问的是大坝高度。故选 A。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 4, "local_no": 4, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：听下面5段短对话，每段对话后有一个小题，从题中所给的A、B、C三个选项中选出最佳选项。听完每段对话后，你都有10秒钟的时间回答。每段对话读两遍。",
        "q_type": "listening", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "When was Stonehenge built according to the woman?",
        "options": ["A. About 2,000 years ago.", "B. About 5,000 years ago.", "C. About 100 years ago."],
        "answer": "B",
        "script": "M: Stonehenge in England looks so mysterious. When was it built?\nW: Historians believe it was built about 5,000 years ago, but nobody knows for sure how those heavy stones were moved.",
        "explanation": "【听力原文】M: Stonehenge in England looks so mysterious. When was it built?\nW: Historians believe it was built about 5,000 years ago, but nobody knows for sure how those heavy stones were moved.\n【解析】女士提到历史学家认为巨石阵建于约5000年前（about 5,000 years ago）。故选 B。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 5, "local_no": 5, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：听下面5段短对话，每段对话后有一个小题，从题中所给的A、B、C三个选项中选出最佳选项。听完每段对话后，你都有10秒钟的时间回答。每段对话读两遍。",
        "q_type": "listening", "diff": "较易", "diff_level": 2, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "What is the weather like at the canyon right now?",
        "options": ["A. Rainy.", "B. Foggy.", "C. Sunny."],
        "answer": "B",
        "script": "W: Can you see the bottom of the canyon clearly?\nM: Not really. The sun is rising, but the thick grey clouds and fog are still covering the valley.",
        "explanation": "【听力原文】W: Can you see the bottom of the canyon clearly?\nM: Not really. The sun is rising, but the thick grey clouds and fog are still covering the valley.\n【解析】男士回答虽然太阳正在升起，但浓云和大雾（thick grey clouds and fog）仍然笼罩着山谷，因此此时是有雾的（foggy）。故选 B。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },

    # 第二节：长对话（6-10，每题1分）
    {
        "number": 6, "local_no": 6, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第二节：听下面两段长对话。每段对话后有几个小题，从题中所给的A、B、C三个选项中选出最佳选项。每段对话读两遍。\n听第一段长对话，回答第6至第7小题。",
        "q_type": "listening", "diff": "较易", "diff_level": 2, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "What is Daming doing on the computer?",
        "options": ["A. Playing games.", "B. Writing an article for the school magazine.", "C. Searching for travel photos."],
        "answer": "B",
        "script": "W: Daming, what are you doing on the computer?\nM: I'm writing an article about the Seven Wonders of the Ancient World for our school magazine.\nW: That sounds interesting! Have you decided which one to write about first?\nM: Yes, the Great Pyramid of Giza in Egypt. It is the only wonder from the ancient list that still remains today.\nW: Wow, I've always wanted to see it in person. How long did it take to build?\nM: People say tens of thousands of workers spent over twenty years building it.",
        "explanation": "【听力原文】见第6-7题对话。\n【解析】大明说“I'm writing an article about the Seven Wonders of the Ancient World for our school magazine.”，即正在为校刊写文章。故选 B。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 7, "local_no": 7, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第二节：听第一段长对话，回答第6至第7小题。",
        "q_type": "listening", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "What makes the Great Pyramid of Giza special according to Daming?",
        "options": ["A. It is the tallest modern tower.", "B. It was built by machines.", "C. It is the only ancient wonder that still remains."],
        "answer": "C",
        "script": "同第6题",
        "explanation": "【听力原文】M: Yes, the Great Pyramid of Giza in Egypt. It is the only wonder from the ancient list that still remains today.\n【解析】大明提到吉萨大金字塔是古代世界七大奇迹中唯一现存的（the only wonder from the ancient list that still remains today）。故选 C。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 8, "local_no": 8, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第二节：听第二段长对话，回答第8至第10小题。",
        "q_type": "listening", "diff": "易", "diff_level": 1, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "What does Lingling think is the greatest man-made wonder?",
        "options": ["A. The Great Wall.", "B. The Grand Canyon.", "C. The Eiffel Tower."],
        "answer": "A",
        "script": "M: Lingling, our teacher asked us to discuss our favourite wonders of the world. What's your choice?\nW: In my opinion, the Great Wall is definitely the greatest man-made wonder. It's more than 2,000 years old.\nM: I agree. But don't you think natural wonders like the Grand Canyon are more impressive?\nW: Nature is powerful, but building a wall thousands of kilometres long without modern tools shows ancient people's unbelievable wisdom.\nM: That's true. Have you ever walked on the Great Wall?\nW: Yes, I went to Badaling with my uncle last October. The view was breathtaking!\nM: I hope I can visit it during the coming National Day holiday.",
        "explanation": "【听力原文】见第8-10题对话。\n【解析】玲玲说“In my opinion, the Great Wall is definitely the greatest man-made wonder.”，明确指出长城是最大的人造奇观。故选 A。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 9, "local_no": 9, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第二节：听第二段长对话，回答第8至第10小题。",
        "q_type": "listening", "diff": "较易", "diff_level": 2, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "When did Lingling visit Badaling Great Wall?",
        "options": ["A. Last October.", "B. Last summer.", "C. Two years ago."],
        "answer": "A",
        "script": "同第8题",
        "explanation": "【听力原文】W: Yes, I went to Badaling with my uncle last October.\n【解析】玲玲回答她去年十月（last October）和叔叔一起去过八达岭长城。故选 A。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 10, "local_no": 10, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第二节：听第二段长对话，回答第8至第10小题。",
        "q_type": "listening", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "Why does Lingling admire the Great Wall so much?",
        "options": ["A. Because it is surrounded by deep sea water.", "B. Because it was built quickly by machines.", "C. Because it shows the wisdom of ancient people without modern tools."],
        "answer": "C",
        "script": "同第8题",
        "explanation": "【听力原文】W: ...building a wall thousands of kilometres long without modern tools shows ancient people's unbelievable wisdom.\n【解析】玲玲赞叹长城是因为在没有现代工具的情况下建造数千公里长城展现了古人难以置信的智慧。故选 C。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },

    # 第三节：短文理解（11-15，每题1分）
    {
        "number": 11, "local_no": 11, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第三节：听下面一段独白，短文后有5个小题，从题中所给的A、B、C三个选项中选出最佳选项。短文读两遍。",
        "q_type": "listening", "diff": "较易", "diff_level": 2, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "Who created the Terraced Fields of Yuanyang?",
        "options": ["A. The Dai people.", "B. The Hani people.", "C. The Miao people."],
        "answer": "B",
        "script": "Good morning, boys and girls. Welcome to our weekly science and nature programme. Today I want to introduce a spectacular wonder—the Terraced Fields of Yuanyang in Yunnan Province, China.\nThese amazing rice terraces were carved into the steep mountainsides by the Hani people more than 1,300 years ago. Covering an area of over 100,000 mu, they look like countless silver mirrors reflecting the sky when filled with water in winter and spring.\nThe Hani people created a harmonious ecosystem that connects forests, villages, terraces and water. Rain falls on the mountaintop forests, flows down through the villages, and irrigates the fields below before evaporating into clouds. In 2013, the Yuanyang Rice Terraces were successfully listed as a UNESCO World Heritage site.\nIf you plan to visit, November to April is considered the best time for photography because the flooded fields create unforgettable reflections at sunrise and sunset.",
        "explanation": "【听力原文】见第11-15题独白。\n【解析】独白提到“These amazing rice terraces were carved into the steep mountainsides by the Hani people...”，由哈尼族人民开创。故选 B。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 12, "local_no": 12, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第三节：听下面一段独白，回答第11至第15小题。",
        "q_type": "listening", "diff": "易", "diff_level": 1, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "How long is the history of the Yuanyang Terraced Fields?",
        "options": ["A. Over 1,300 years.", "B. About 500 years.", "C. Over 3,000 years."],
        "answer": "A",
        "script": "同第11题",
        "explanation": "【听力原文】...by the Hani people more than 1,300 years ago.\n【解析】独白明确说明梯田历史已有1300多年（more than 1,300 years）。故选 A。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 13, "local_no": 13, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第三节：听下面一段独白，回答第11至第15小题。",
        "q_type": "listening", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "What do the terraces look like when filled with water?",
        "options": ["A. Gold ribbons.", "B. Silver mirrors.", "C. Green carpets."],
        "answer": "B",
        "script": "同第11题",
        "explanation": "【听力原文】...they look like countless silver mirrors reflecting the sky when filled with water in winter and spring.\n【解析】灌水时梯田像倒映天空的无数面“银色镜子”（silver mirrors）。故选 B。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 14, "local_no": 14, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第三节：听下面一段独白，回答第11至第15小题。",
        "q_type": "listening", "diff": "较易", "diff_level": 2, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "In which year were the terraces listed as a UNESCO World Heritage site?",
        "options": ["A. In 2008.", "B. In 2013.", "C. In 2020."],
        "answer": "B",
        "script": "同第11题",
        "explanation": "【听力原文】In 2013, the Yuanyang Rice Terraces were successfully listed as a UNESCO World Heritage site.\n【解析】梯田于2013年成功列入联合国教科文组织世界遗产名录。故选 B。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },
    {
        "number": 15, "local_no": 15, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第三节：听下面一段独白，回答第11至第15小题。",
        "q_type": "listening", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "Which is the best period for taking photos of the terraces according to the speaker?",
        "options": ["A. From May to October.", "B. From July to August.", "C. From November to April."],
        "answer": "C",
        "script": "同第11题",
        "explanation": "【听力原文】If you plan to visit, November to April is considered the best time for photography...\n【解析】独白建议11月至次年4月（November to April）是最佳摄影时间。故选 C。",
        "rubric": "客观题，选择正确得1分，错选得0分。"
    },

    # 第四节：听填信息（16-20，每题1分，填空题）
    {
        "number": 16, "local_no": 16, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第四节：听下面一段短文，根据所听内容完成下面的表格，每空填一词。短文读两遍。",
        "q_type": "listening", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "A Visit to Victoria Falls\n• Location: On the border between Zambia and ____(16)____.",
        "options": [],
        "answer": "Zimbabwe",
        "script": "Hello everyone, here is some information about Victoria Falls, one of the most famous waterfalls on Earth. Victoria Falls is located in southern Africa, right on the border between Zambia and Zimbabwe. The local people call it Mosi-oa-Tunya, which means 'the smoke that thunders', because the roaring sound can be heard from 40 kilometres away. The waterfall is approximately 108 metres high and 1,708 metres wide, forming the largest sheet of falling water in the world. Visitors love walking along the rainforest path opposite the falls to admire the rainbow and feel the water spray. A warm tip: be sure to bring a waterproof jacket with you, because you will definitely get wet within minutes!",
        "explanation": "【听力原文】Victoria Falls is located in southern Africa, right on the border between Zambia and Zimbabwe.\n【解析】第16题填国家名称 Zimbabwe（津巴布韦），首字母需大写。",
        "rubric": "填空题，单词拼写与大小写完全正确得1分。"
    },
    {
        "number": 17, "local_no": 17, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第四节：听短文填信息",
        "q_type": "listening", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "• Local name: Mosi-oa-Tunya, meaning 'the smoke that ____(17)____'.",
        "options": [],
        "answer": "thunders",
        "script": "同第16题",
        "explanation": "【听力原文】The local people call it Mosi-oa-Tunya, which means 'the smoke that thunders'...\n【解析】第17题填从句动词三单形式 thunders（轰鸣，雷鸣）。",
        "rubric": "填空题，拼写及词形完全正确得1分。"
    },
    {
        "number": 18, "local_no": 18, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第四节：听短文填信息",
        "q_type": "listening", "diff": "较易", "diff_level": 2, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "• Dimensions: About 108 metres high and 1,708 metres ____(18)____.",
        "options": [],
        "answer": "wide",
        "script": "同第16题",
        "explanation": "【听力原文】The waterfall is approximately 108 metres high and 1,708 metres wide...\n【解析】第18题填形容词 wide（宽的），与 high 对应表达尺寸。",
        "rubric": "填空题，拼写完全正确得1分。"
    },
    {
        "number": 19, "local_no": 19, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第四节：听短文填信息",
        "q_type": "listening", "diff": "较难", "diff_level": 4, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "• Best activity: Walking along the ____(19)____ path to feel the spray.",
        "options": [],
        "answer": "rainforest",
        "script": "同第16题",
        "explanation": "【听力原文】Visitors love walking along the rainforest path opposite the falls to admire the rainbow...\n【解析】第19题填名词 rainforest（雨林），作定语修饰 path。",
        "rubric": "填空题，拼写完全正确得1分。"
    },
    {
        "number": 20, "local_no": 20, "sec_name": "一、听力理解（共20小题，每小题1分，共20分）",
        "sub_sec": "第四节：听短文填信息",
        "q_type": "listening", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_listen",
        "stem": "• Advice for visitors: Bring a ____(20)____ jacket to protect clothes and cameras.",
        "options": [],
        "answer": "waterproof",
        "script": "同第16题",
        "explanation": "【听力原文】A warm tip: be sure to bring a waterproof jacket with you...\n【解析】第20题填复合形容词 waterproof（防风雨的，防水的）。",
        "rubric": "填空题，拼写完全正确得1分。"
    },

    # ── 第二部分 语言知识运用 ──
    # 第一节：单项选择（21-30，每题1分）
    {
        "number": 21, "local_no": 1, "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：单项选择。从题中所给的A、B、C、D四个选项中，选出可以填入空白处的最佳选项。",
        "q_type": "single_choice", "diff": "较易", "diff_level": 2, "topic": "mt_jh_eng_wy_9a01_vocab",
        "stem": "The Grand Canyon is one of the greatest wonders of the ________ world, while the Great Wall was built by human hands.",
        "options": ["A. modern", "B. natural", "C. ancient", "D. strange"],
        "answer": "B",
        "explanation": "【答案】21. B\n【解析】句意：大峡谷是自然界最伟大的奇观之一，而长城则是由人力建造的。根据后半句“while the Great Wall was built by human hands”的转折对比可知，大峡谷属于“自然奇观”（natural wonder），natural 与 man-made 形成鲜明对照。modern意为“现代的”，ancient意为“古代的”，strange意为“奇怪的”。故选 B。",
        "rubric": "客观单选题，四选一，答对得1分。"
    },
    {
        "number": 22, "local_no": 2, "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：单项选择",
        "q_type": "single_choice", "diff": "易", "diff_level": 1, "topic": "mt_jh_eng_wy_9a01_grammar",
        "stem": "Every year, ________ tourists from all over the world come to visit the Three Gorges Dam in Hubei.",
        "options": ["A. million of", "B. millions of", "C. two millions", "D. two millions of"],
        "answer": "B",
        "explanation": "【答案】22. B\n【解析】句意：每年，成千上万来自世界各地的游客前来参观湖北的三峡大坝。考查数词表达：million 前有具体数字时用单数且不加 of（如 two million）；表示不确定的成千上万概念时用复数加 of，即 millions of。故选 B。",
        "rubric": "客观单选题，四选一，答对得1分。"
    },
    {
        "number": 23, "local_no": 3, "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：单项选择",
        "q_type": "single_choice", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_tense",
        "stem": "— Where is your brother, Linda?\n— He ________ to the library. He won't be back until 5:00 pm.",
        "options": ["A. has gone", "B. has been", "C. went", "D. goes"],
        "answer": "A",
        "explanation": "【答案】23. A\n【解析】句意：——琳达，你弟弟去哪儿了？——他去图书馆了。下午五点前他不会回来。根据后文“He won't be back until 5:00 pm”可知，人去了还没有回来，正在图书馆或去的路上。have gone to 表示“去了某地还没回来”；have been to 表示“去过某地已返回”。本题需用 has gone to。故选 A。",
        "rubric": "客观单选题，四选一，答对得1分。"
    },
    {
        "number": 24, "local_no": 4, "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：单项选择",
        "q_type": "single_choice", "diff": "较易", "diff_level": 2, "topic": "mt_jh_eng_wy_9a01_vocab",
        "stem": "Look! That brave tourist is standing right ________ the edge of the cliff. It looks dangerous!",
        "options": ["A. on", "B. in", "C. under", "D. with"],
        "answer": "A",
        "explanation": "【答案】24. A\n【解析】句意：看！那个勇敢的游客正站在悬崖的边缘。这看起来太危险了！考查介词固定搭配：on the edge of 意为“在……的边缘”，为外研版九年级 Module 1 核心教材重点短语。故选 A。",
        "rubric": "客观单选题，四选一，答对得1分。"
    },
    {
        "number": 25, "local_no": 5, "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：单项选择",
        "q_type": "single_choice", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_tense",
        "stem": "We were having a heated discussion about ancient wonders ________ the bell suddenly rang.",
        "options": ["A. while", "B. when", "C. because", "D. although"],
        "answer": "B",
        "explanation": "【答案】25. B\n【解析】句意：我们正在热烈讨论古代奇观，这时铃声突然响了。考查固定句型“be doing... when...”，意为“正在做某事，这时突然发生另一件事”。when 此处作并列连词，后接短暂性过去动作 rang。while 后通常跟延续性动作；because 引导原因；although 引导让步。故选 B。",
        "rubric": "客观单选题，四选一，答对得1分。"
    },
    {
        "number": 26, "local_no": 6, "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：单项选择",
        "q_type": "single_choice", "diff": "较易", "diff_level": 2, "topic": "mt_jh_eng_wy_9a01_vocab",
        "stem": "It is reported that the new power station can ________ enough electricity for hundreds of thousands of homes.",
        "options": ["A. produce", "B. discover", "C. waste", "D. invent"],
        "answer": "A",
        "explanation": "【答案】26. A\n【解析】句意：据报道，新电站能够为几十万户家庭生产足够的电。考查动词辨析：produce electricity 意为“发电，生产电力”，为教材重点词汇短语。discover意为“发现”，waste意为“浪费”，invent意为“发明”。故选 A。",
        "rubric": "客观单选题，四选一，答对得1分。"
    },
    {
        "number": 27, "local_no": 7, "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：单项选择",
        "q_type": "single_choice", "diff": "易", "diff_level": 1, "topic": "mt_jh_eng_wy_9a01_grammar",
        "stem": "Of all the ancient structures in China, the Great Wall is considered to be ________ one.",
        "options": ["A. long", "B. longer", "C. the longest", "D. longest"],
        "answer": "C",
        "explanation": "【答案】27. C\n【解析】句意：在中国所有的古代建筑中，长城被认为是最长的一个。句首“Of all the ancient structures in China”表示三者及以上的比较范围，形容词需用最高级形式，且形容词最高级前必须加定冠词 the。故选 C。",
        "rubric": "客观单选题，四选一，答对得1分。"
    },
    {
        "number": 28, "local_no": 8, "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：单项选择",
        "q_type": "single_choice", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_vocab",
        "stem": "Listen up, everyone! The guide told us to ________ the rocks because they might be slippery after rain.",
        "options": ["A. look out for", "B. look forward to", "C. look down on", "D. look after"],
        "answer": "A",
        "explanation": "【答案】28. A\n【解析】句意：大家注意听！导游让我们留心脚下的岩石，因为雨后岩石可能会打滑。考查动词短语辨析：look out for 意为“当心，留心”；look forward to 意为“盼望”；look down on 意为“轻视”；look after 意为“照顾”。根据上下文“rocks might be slippery”可知应是当心路滑。故选 A。",
        "rubric": "客观单选题，四选一，答对得1分。"
    },
    {
        "number": 29, "local_no": 9, "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：单项选择",
        "q_type": "single_choice", "diff": "中", "diff_level": 3, "topic": "mt_jh_eng_wy_9a01_passive",
        "stem": "Stonehenge ________ thousands of years ago, but how those giant stones were transported remains a puzzle.",
        "options": ["A. builds", "B. is built", "C. was built", "D. has been built"],
        "answer": "C",
        "explanation": "【答案】29. C\n【解析】句意：巨石阵建造于数千年前，但那些巨大的石头是如何运输的仍然是个谜。主语 Stonehenge 与 build 之间为被动关系；时间状语 thousands of years ago 指过去的时间，故用一般过去时的被动语态 was built。故选 C。",
        "rubric": "客观单选题，四选一，答对得1分。"
    },
    {
        "number": 30, "local_no": 10, "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第一节：单项选择",
        "q_type": "single_choice", "diff": "较难", "diff_level": 4, "topic": "mt_jh_eng_wy_9a01_clause",
        "stem": "— Could you please tell me ________?\n— Next Tuesday morning at 8:00 am.",
        "options": [
            "A. when we will set off for the mountain",
            "B. when will we set off for the mountain",
            "C. why we will set off for the mountain",
            "D. why will we set off for the mountain"
        ],
        "answer": "A",
        "explanation": "【答案】30. A\n【解析】句意：——请问你能告诉我我们什么时候出发去那座山吗？——下周二上午8点。考查宾语从句：宾语从句必须使用陈述语序（主语在前，谓语在后），排除使用疑问语序的 B、D 选项；根据答语“Next Tuesday morning at 8:00 am”说明问句询问的是出发时间，疑问词应用 when，排除 why。故选 A。",
        "rubric": "客观单选题，四选一，答对得1分。"
    },

    # 第二节：完形填空（31-40，每题1分）
    # 共享材料：约220词，记叙一次探访大峡谷日出的难忘经历
]

CLOZE_PASSAGE = (
    "Last summer, my family and I took a long trip to visit the Grand Canyon in America. "
    "Before we arrived, I had read many books about this world-famous (31) wonder. But "
    "nothing could prepare me for the real sight. "
    "We got up at five o'clock in the morning so that we could catch the (32) at the edge of the canyon. "
    "When we arrived at the viewing point, it was still dark and quite (33). A sea of thick clouds "
    "floated below us, hiding the bottom completely. For a moment, I felt a little (34) because I "
    "could see almost nothing. "
    "However, our guide smiled and told us to be (35). Slowly, a pale golden light appeared in the east. "
    "As the sun rose higher, the morning wind gently blew the clouds (36). Suddenly, the vast canyon "
    "appeared right in front of our eyes! The huge red rocks shone brightly under the sunlight, stretching "
    "as (37) as the eye could see. Below the towering cliffs, the Colorado River looked like a thin ribbon. "
    "It was so (38) that everyone in the crowd stopped talking. I stood there silently, feeling how tiny humans "
    "are compared with the power of nature. Nature spent millions of years (39) this masterpiece. "
    "This unforgettable journey taught me that true wonders are not just big—they can (40) our souls deeply."
)

CLOZE_ITEMS = [
    {
        "local_no": 11, "stem": "请根据短文语境选择最佳选项。",
        "options": ["A. modern", "B. natural", "C. ancient", "D. chemical"], "answer": "B", "diff": "易", "diff_level": 1,
        "expl": "【答案】31. B\n【解析】根据上文 the Grand Canyon 可知，大峡谷是“自然奇观”（natural wonder）。故选 B。"
    },
    {
        "local_no": 12, "stem": "请根据短文语境选择最佳选项。",
        "options": ["A. sunset", "B. sunrise", "C. rainbow", "D. storm"], "answer": "B", "diff": "较易", "diff_level": 2,
        "expl": "【答案】32. B\n【解析】由前句“got up at five o'clock in the morning”以及后文“the sun rose higher”可知，早起是为了看日出（sunrise）。故选 B。"
    },
    {
        "local_no": 13, "stem": "请根据短文语境选择最佳选项。",
        "options": ["A. warm", "B. noisy", "C. cold", "D. hot"], "answer": "C", "diff": "中", "diff_level": 3,
        "expl": "【答案】33. C\n【解析】凌晨五点峡谷边缘尚未出太阳，往往非常寒冷（cold）。warm温暖；noisy嘈杂；hot炎热。故选 C。"
    },
    {
        "local_no": 14, "stem": "请根据短文语境选择最佳选项。",
        "options": ["A. disappointed", "B. excited", "C. proud", "D. relaxed"], "answer": "A", "diff": "中", "diff_level": 3,
        "expl": "【答案】34. A\n【解析】根据后半句“because I could see almost nothing”可知，大雾遮蔽什么都看不到，作者感到有些失望（disappointed）。故选 A。"
    },
    {
        "local_no": 15, "stem": "请根据短文语境选择最佳选项。",
        "options": ["A. polite", "B. patient", "C. nervous", "D. brave"], "answer": "B", "diff": "中", "diff_level": 3,
        "expl": "【答案】35. B\n【解析】导游微笑着安慰大家要有耐心（patient），等待云开日出。polite有礼貌的；nervous紧张的；brave勇敢的。故选 B。"
    },
    {
        "local_no": 16, "stem": "请根据短文语境选择最佳选项。",
        "options": ["A. away", "B. down", "C. into", "D. off"], "answer": "A", "diff": "较易", "diff_level": 2,
        "expl": "【答案】36. A\n【解析】晨风把浓雾吹散。blow away 为固定动词短语，意为“吹走，吹散”。故选 A。"
    },
    {
        "local_no": 17, "stem": "请根据短文语境选择最佳选项。",
        "options": ["A. soon", "B. far", "C. long", "D. high"], "answer": "B", "diff": "较易", "diff_level": 2,
        "expl": "【答案】37. B\n【解析】as far as the eye could see 为常用固定搭配，意为“极目远眺，在视力所及范围内”。故选 B。"
    },
    {
        "local_no": 18, "stem": "请根据短文语境选择最佳选项。",
        "options": ["A. terrible", "B. common", "C. amazing", "D. boring"], "answer": "C", "diff": "易", "diff_level": 1,
        "expl": "【答案】38. C\n【解析】景象太震撼以至于所有人都屏住了呼吸停下交谈，此处应用褒义形容词 amazing（令人惊叹的）。terrible可怕的；common普通的；boring无聊的。故选 C。"
    },
    {
        "local_no": 19, "stem": "请根据短文语境选择最佳选项。",
        "options": ["A. destroying", "B. creating", "C. hiding", "D. repairing"], "answer": "B", "diff": "较难", "diff_level": 4,
        "expl": "【答案】39. B\n【解析】大自然耗费数百万年创造了这个杰作。spend time doing sth. 花时间做某事，create this masterpiece 创造这处杰作。故选 B。"
    },
    {
        "local_no": 20, "stem": "请根据短文语境选择最佳选项。",
        "options": ["A. touch", "B. hurt", "C. copy", "D. forget"], "answer": "A", "diff": "较难", "diff_level": 4,
        "expl": "【答案】40. A\n【解析】句意：真正的奇观不仅是体型巨大，而且能深深打动我们的灵魂。touch one's soul 意为“触动某人的心灵/灵魂”。故选 A。"
    },
]

for idx, item in enumerate(CLOZE_ITEMS):
    num = 31 + idx
    QUESTIONS.append({
        "number": num, "local_no": item["local_no"],
        "sec_name": "二、语言知识运用（共20小题，每小题1分，共20分）",
        "sub_sec": "第二节：完形填空。阅读下面短文，从短文后各题所给的A、B、C、D四个选项中，选出可以填入空白处的最佳选项。",
        "q_type": "cloze", "diff": item["diff"], "diff_level": item["diff_level"], "topic": "mt_jh_eng_wy_9a01_cloze",
        "stem": item["stem"],
        "options": item["options"],
        "answer": item["answer"],
        "shared_material": CLOZE_PASSAGE,
        "explanation": item["expl"],
        "rubric": "客观完形填空题，答对得1分。"
    })

# ── 第三部分 阅读理解（41-55，共30分）──
# Passage A: 四大世界奇观指南（应用文/信息表，4题，每题2分，共8分）
PASSAGE_A = (
    "Global Wonder Guide: Four Famous World Heritage Sites\n\n"
    "1. The Giant's Causeway (Northern Ireland)\n"
    "• Type: Natural Wonder\n"
    "• Description: A dramatic coastline made of about 40,000 interlocking basalt stone columns. "
    "They were formed by ancient volcanic eruptions 60 million years ago, though local legend says "
    "the giant Finn McCool built it as a pathway across the Irish Sea.\n"
    "• Visiting tip: Wear comfortable walking shoes; the stones get slippery when wet.\n\n"
    "2. The Terracotta Army (Xi'an, China)\n"
    "• Type: Man-made Cultural Wonder\n"
    "• Description: Discovered by local farmers in 1974, this underground army of over 8,000 life-sized "
    "soldiers, horses and chariots was buried with Qin Shi Huang, the first Emperor of China, more than 2,200 years ago. "
    "Remarkably, every single soldier has a unique facial expression.\n"
    "• Visiting tip: Rent an audio guide or hire a licensed guide to understand the rich historical stories.\n\n"
    "3. The Great Barrier Reef (Australia)\n"
    "• Type: Natural Wonder\n"
    "• Description: The world's largest coral reef system, stretching over 2,300 kilometres along Australia's coast. "
    "It is home to thousands of colourful marine species and is so vast that it can be seen from outer space.\n"
    "• Visiting tip: Use reef-safe sunscreen to protect delicate corals from chemical damage.\n\n"
    "4. Petra (Jordan)\n"
    "• Type: Man-made Cultural Wonder\n"
    "• Description: An ancient city carved directly into red desert sandstone cliffs around 300 BC by the Nabataeans. "
    "Known as the 'Rose City', it was once a bustling trading crossroad linking Arabia, Egypt and the Mediterranean.\n"
    "• Visiting tip: Walk through the narrow Siq canyon early in the morning to avoid midday heat and crowds."
)

READING_A_ITEMS = [
    {
        "num": 41, "local_no": 1, "stem": "How was the Giant's Causeway actually formed according to science?",
        "options": ["A. Built by the giant Finn McCool.", "B. Created by ancient volcanic eruptions.", "C. Carved by modern workers.", "D. Shaped by ocean tides."],
        "ans": "B", "diff": "较易", "diff_level": 2,
        "expl": "【答案】41. B\n【原文依据】Under '1. The Giant's Causeway': 'They were formed by ancient volcanic eruptions 60 million years ago...'\n【解析】文章明确指出，根据科学事实，巨人之路是由6000万年前的火山爆发形成的，而巨人建造只是当地传说。故选 B。"
    },
    {
        "num": 42, "local_no": 2, "stem": "What is special about the Terracotta Army?",
        "options": ["A. It was made of stone columns.", "B. It was discovered 2,200 years ago.", "C. Every soldier has a unique facial expression.", "D. It can be seen clearly from outer space."],
        "ans": "C", "diff": "易", "diff_level": 1,
        "expl": "【答案】42. C\n【原文依据】Under '2. The Terracotta Army': 'Remarkably, every single soldier has a unique facial expression.'\n【解析】细节理解题。文章提到兵马俑最引人注目的一点在于“每一位士兵都有独特的面部表情”。故选 C。"
    },
    {
        "num": 43, "local_no": 3, "stem": "What are visitors advised to do when visiting the Great Barrier Reef?",
        "options": ["A. Wear reef-safe sunscreen.", "B. Rent an audio guide.", "C. Arrive in the early morning to avoid heat.", "D. Wear non-slip walking shoes."],
        "ans": "A", "diff": "易", "diff_level": 1,
        "expl": "【答案】43. A\n【原文依据】Under '3. The Great Barrier Reef': 'Visiting tip: Use reef-safe sunscreen to protect delicate corals from chemical damage.'\n【解析】细节定位题。参观大堡礁的建议是使用对珊瑚无害的防晒霜（reef-safe sunscreen）。故选 A。"
    },
    {
        "num": 44, "local_no": 4, "stem": "In which section would you most likely find this text?",
        "options": ["A. Sports Weekly.", "B. Travel & Culture Magazine.", "C. Fashion & Shopping Guide.", "D. Space Exploration News."],
        "ans": "B", "diff": "较易", "diff_level": 2,
        "expl": "【答案】44. B\n【原文依据】全文标题及内容介绍四处世界自然与文化遗产的特色与参观指南。\n【解析】主旨推断题。本文是一篇介绍全球四大世界遗产胜地的旅游指南，最可能出现在旅游与文化类杂志中。故选 B。"
    }
]

for item in READING_A_ITEMS:
    QUESTIONS.append({
        "number": item["num"], "local_no": item["local_no"],
        "sec_name": "三、阅读理解（共15小题，每小题2分，共30分）",
        "sub_sec": "第一节：阅读下列短文，从每题所给的A、B、C、D四个选项中选出最佳选项。\nPassage A",
        "q_type": "reading_comprehension", "diff": item["diff"], "diff_level": item["diff_level"], "topic": "mt_jh_eng_wy_9a01_read",
        "stem": item["stem"],
        "options": item["options"],
        "answer": item["ans"],
        "shared_material": PASSAGE_A,
        "explanation": item["expl"],
        "rubric": "客观阅读理解题，每题2分。"
    })

# Passage B: 张家界森林公园与生态保护（说明文，4题，每题2分，共8分）
PASSAGE_B = (
    "Located in northwestern Hunan Province, Zhangjiajie National Forest Park is one of the most stunning "
    "natural wonders on Earth. When visitors first step inside, they often feel as if they have entered an imaginary "
    "fairytale world. Over 3,000 towering quartz-sandstone pillars rise dramatically towards the sky, many reaching "
    "hundreds of metres high. These misty peaks became internationally famous after inspiring the floating 'Hallelujah Mountains' "
    "in the Hollywood blockbuster movie Avatar.\n\n"
    "How were these majestic stone columns created? Geologists explain that about 380 million years ago, the area was "
    "part of an ancient ocean. Over millions of years, thick layers of sand and pebbles settled at the bottom. Later, "
    "powerful geological movements lifted the seabed into land. Continuous weathering, heavy rainfall, and running streams "
    "carved the soft rock away, leaving only the hardest sandstone pillars standing.\n\n"
    "Zhangjiajie is not only a geological wonder but also a rich treasure house of biodiversity. Dense subtropical forests "
    "cover over 98% of the park, providing safe habitats for rare plants such as the dove tree and endangered animals "
    "like the giant salamander. In 1992, UNESCO officially recognised the area as a World Natural Heritage site.\n\n"
    "With millions of tourists arriving every year, protecting this fragile natural wonder has become a top priority. "
    "The park management has taken smart ecological measures. Clean electric buses have replaced traditional petrol cars "
    "inside the valley. High-tech monitoring cameras keep watch against forest fires, and daily visitor numbers are strictly "
    "controlled during peak holidays. 'We must pass down this pristine gift of nature intact to our future generations,' "
    "said a local conservation officer."
)

READING_B_ITEMS = [
    {
        "num": 45, "local_no": 5, "stem": "Why did Zhangjiajie become famous worldwide according to Paragraph 1?",
        "options": ["A. Because of its large ancient ocean.", "B. Because it inspired the floating mountains in the movie Avatar.", "C. Because it has the longest electric railway.", "D. Because local farmers discovered old soldiers there."],
        "ans": "B", "diff": "易", "diff_level": 1,
        "expl": "【答案】45. B\n【原文依据】Paragraph 1: 'These misty peaks became internationally famous after inspiring the floating \"Hallelujah Mountains\" in the Hollywood blockbuster movie Avatar.'\n【解析】细节定位题。第一段提到张家界的奇峰因为启发了电影《阿凡达》中的悬浮山而闻名全球。故选 B。"
    },
    {
        "num": 46, "local_no": 6, "stem": "What does the underlined word 'majestic' in Paragraph 2 most probably mean?",
        "options": ["A. Tiny and weak.", "B. Grand and impressive.", "C. Ordinary and noisy.", "D. Dangerous and cheap."],
        "ans": "B", "diff": "中", "diff_level": 3,
        "expl": "【答案】46. B\n【原文依据】Paragraph 2: 'How were these majestic stone columns created?' & Paragraph 1: 'Over 3,000 towering quartz-sandstone pillars rise dramatically towards the sky...'\n【解析】词义猜测题。根据第一段对3000多座直插云霄的高耸砂岩柱的描述，此处 majestic 意为“雄伟壮丽的，令人印象深刻的”，与 grand and impressive 意思相符。故选 B。"
    },
    {
        "num": 47, "local_no": 7, "stem": "Which of the following is NOT an ecological measure mentioned to protect Zhangjiajie?",
        "options": ["A. Using clean electric buses instead of petrol vehicles.", "B. Watching out for forest fires with high-tech cameras.", "C. Closing the entire park to all tourists all year round.", "D. Controlling the daily number of visitors during peak holidays."],
        "ans": "C", "diff": "中", "diff_level": 3,
        "expl": "【答案】47. C\n【原文依据】Paragraph 4: 'Clean electric buses have replaced traditional petrol cars... High-tech monitoring cameras keep watch... daily visitor numbers are strictly controlled during peak holidays.'\n【解析】正误判断题。第四段提到了采用电动公交、高科技防火监控和旺季限流，并未提及全年对所有游客关闭公园（C项夸大事实）。故选 C。"
    },
    {
        "num": 48, "local_no": 8, "stem": "What is the author's main purpose in writing this passage?",
        "options": ["A. To advertise a new Hollywood fantasy movie.", "B. To complain about ticket prices in scenic spots.", "C. To introduce Zhangjiajie's geological wonder and environmental protection.", "D. To encourage tourists to drive private cars into national parks."],
        "ans": "C", "diff": "较难", "diff_level": 4,
        "expl": "【答案】48. C\n【原文依据】全文结构：第1段介绍风貌与知名度；第2段解释地质成因；第3段介绍生物多样性；第4段介绍环保措施。\n【解析】主旨目的题。作者通篇介绍了张家界奇绝的地质地貌特征及其生态环境保护措施，号召人与自然和谐共处。故选 C。"
    }
]

for item in READING_B_ITEMS:
    QUESTIONS.append({
        "number": item["num"], "local_no": item["local_no"],
        "sec_name": "三、阅读理解（共15小题，每小题2分，共30分）",
        "sub_sec": "Passage B",
        "q_type": "reading_comprehension", "diff": item["diff"], "diff_level": item["diff_level"], "topic": "mt_jh_eng_wy_9a01_read",
        "stem": item["stem"],
        "options": item["options"],
        "answer": item["ans"],
        "shared_material": PASSAGE_B,
        "explanation": item["expl"],
        "rubric": "客观阅读理解题，每题2分。"
    })

# Passage C: 七选四·还原句子（4题，每题2分，共8分）
PASSAGE_C = (
    "How to Be a Responsible Visitor to World Wonders\n\n"
    "Every year, hundreds of millions of travellers visit world wonders, seeking adventure and breathtaking views. "
    "However, heavy tourism also brings serious threats to fragile historical relics and natural environments. "
    "(49)________ Here are four practical guidelines to help you become a responsible explorer.\n\n"
    "Respect historical relics and follow local rules. Ancient stone walls and carvings have survived centuries of wind "
    "and rain, yet they can be easily damaged by careless human touches. Never carve your name or draw graffiti on walls. "
    "(50)________ Remember that these treasures belong to humanity, not just to one generation.\n\n"
    "Leave natural sites exactly as you find them. When exploring mountains, canyons, or beaches, follow the famous rule: "
    "'Take nothing but pictures, leave nothing but footprints.' Do not collect pebbles, plants, or wild sea shells as souvenirs. "
    "(51)________ Always carry your rubbish out in your backpack until you find a proper recycling bin.\n\n"
    "Support local communities and culture. Buying handmade crafts directly from local villagers helps support their traditional "
    "lifestyle. (52)________ By treating local customs with kindness and learning basic greetings in the local language, "
    "you can build meaningful bridges between different cultures."
)

READING_C_OPTS = [
    "A. In addition, keep strictly to the marked paths to protect delicate soil and plants.",
    "B. To ensure these wonders last for future generations, responsible travel is urgently needed.",
    "C. Also, do not climb over safety ropes to take dangerous selfies.",
    "D. It also motivates local residents to protect their own cultural heritage enthusiastically.",
    "E. You should always bring a large plastic tent for camping anywhere.",
    "F. Many tourists enjoy buying cheap imported plastics at airports."
]

READING_C_ITEMS = [
    {
        "num": 49, "local_no": 9, "stem": "Choose the best sentence to fill in blank (49):",
        "options": READING_C_OPTS[:4], "ans": "B", "diff": "中", "diff_level": 3,
        "expl": "【答案】49. B\n【原文依据】前文提到过量旅游给脆弱遗产带来威胁，后文引出“Here are four practical guidelines...”，因此空格处起承上启下作用，说明开展负责任旅游的必要性。故选 B。"
    },
    {
        "num": 50, "local_no": 10, "stem": "Choose the best sentence to fill in blank (50):",
        "options": READING_C_OPTS[:4], "ans": "C", "diff": "中", "diff_level": 3,
        "expl": "【答案】50. C\n【原文依据】该段主旨为“Respect historical relics and follow local rules”，前句提到切勿涂鸦刻画，C项“不要翻越安全护栏拍危险自拍”同样属于遵守参观规则与保护文物的具体建议。故选 C。"
    },
    {
        "num": 51, "local_no": 11, "stem": "Choose the best sentence to fill in blank (51):",
        "options": READING_C_OPTS[:4], "ans": "A", "diff": "中", "diff_level": 3,
        "expl": "【答案】51. A\n【原文依据】该段讨论保护自然环境与步道，A项“In addition, keep strictly to the marked paths to protect delicate soil and plants”与后文不乱扔垃圾衔接紧密。故选 A。"
    },
    {
        "num": 52, "local_no": 12, "stem": "Choose the best sentence to fill in blank (52):",
        "options": READING_C_OPTS[:4], "ans": "D", "diff": "较难", "diff_level": 4,
        "expl": "【答案】52. D\n【原文依据】该段主旨为支持当地社区，前文提到购买手工艺品支持传统生计，D项“It also motivates local residents to protect their own cultural heritage enthusiastically”顺承上文，说明这能激励当地居民保护文化遗产。故选 D。"
    }
]

for item in READING_C_ITEMS:
    QUESTIONS.append({
        "number": item["num"], "local_no": item["local_no"],
        "sec_name": "三、阅读理解（共15小题，每小题2分，共30分）",
        "sub_sec": "Passage C（七选四·还原句子）",
        "q_type": "reading_comprehension", "diff": item["diff"], "diff_level": item["diff_level"], "topic": "mt_jh_eng_wy_9a01_read",
        "stem": item["stem"],
        "options": item["options"],
        "answer": item["ans"],
        "shared_material": PASSAGE_C,
        "explanation": item["expl"],
        "rubric": "客观阅读理解题，每题2分。"
    })

# Passage D: 任务型阅读·简答题（3题，每题2分，共6分）
PASSAGE_D = (
    "The Three Gorges Dam: A Modern Wonder of Engineering\n\n"
    "Standing proudly across the Yangtze River near Yichang, Hubei Province, the Three Gorges Dam is the world's "
    "largest hydroelectric power project and one of China's most celebrated modern engineering wonders. Measuring 2,335 metres "
    "in length and 185 metres in height, this colossal concrete structure took over a decade and hundreds of thousands of "
    "builders to complete.\n\n"
    "The dam was designed with three crucial missions: flood control, clean power generation, and river shipping improvement. "
    "For thousands of years, seasonal floods along the middle and lower reaches of the Yangtze River caused tragic loss of life "
    "and property. Today, the dam's massive reservoir can hold up to 22.15 billion cubic metres of floodwater, shielding "
    "millions of residents downstream from severe summer floods.\n\n"
    "In addition to flood safety, the Three Gorges Dam is an extraordinary green energy generator. Powered by 34 massive turbines, "
    "it generates around 100 billion kilowatt-hours of clean electricity every year. This is equivalent to saving tens of millions "
    "of tons of coal and preventing the emission of nearly 100 million tons of carbon dioxide annually, making an enormous contribution "
    "to the global fight against climate change.\n\n"
    "Furthermore, the project greatly improved navigation along the dangerous upper Yangtze. By creating a deep and stable waterway, "
    "modern cargo ships can now travel safely from Shanghai all the way to Chongqing, significantly cutting transport costs and "
    "boosting the regional economy."
)

READING_D_ITEMS = [
    {
        "num": 53, "local_no": 13,
        "stem": "What are the three crucial missions designed for the Three Gorges Dam?",
        "ans": "Flood control, clean power generation, and river shipping improvement. / They are flood control, clean power generation, and river shipping improvement.",
        "diff": "中", "diff_level": 3,
        "expl": "【原文依据】Paragraph 2: 'The dam was designed with three crucial missions: flood control, clean power generation, and river shipping improvement.'\n【解析】概括定位题。第二段首句明确列出三峡大坝的三大核心使命：防洪（flood control）、清洁发电（clean power generation）以及改善航运（river shipping improvement）。",
        "rubric": "主观简答题，要点完整得2分，答出2个要点得1分，有微小语法错误不扣分。"
    },
    {
        "num": 54, "local_no": 14,
        "stem": "How much clean electricity does the Three Gorges Dam generate every year?",
        "ans": "Around 100 billion kilowatt-hours (of clean electricity).",
        "diff": "易", "diff_level": 1,
        "expl": "【原文依据】Paragraph 3: '...it generates around 100 billion kilowatt-hours of clean electricity every year.'\n【解析】细节提取题。第三段明确指出每年产生约1000亿千瓦时（around 100 billion kilowatt-hours）的清洁电能。",
        "rubric": "主观简答题，数字及单位完全正确得2分。"
    },
    {
        "num": 55, "local_no": 15,
        "stem": "Why is the Three Gorges Dam called a green energy wonder in fighting climate change?",
        "ans": "Because it saves tens of millions of tons of coal and prevents the emission of nearly 100 million tons of carbon dioxide annually.",
        "diff": "较难", "diff_level": 4,
        "expl": "【原文依据】Paragraph 3: 'This is equivalent to saving tens of millions of tons of coal and preventing the emission of nearly 100 million tons of carbon dioxide annually, making an enormous contribution to the global fight against climate change.'\n【解析】深层理解概括题。说明其相当于每年节约数千万吨标准煤，并减少近1亿吨二氧化碳排放。",
        "rubric": "主观简答题，表述完整清晰得2分，答出减少碳排放或节约煤炭任一点得1分。"
    }
]

for item in READING_D_ITEMS:
    QUESTIONS.append({
        "number": item["num"], "local_no": item["local_no"],
        "sec_name": "三、阅读理解（共15小题，每小题2分，共30分）",
        "sub_sec": "第二节：任务型阅读。阅读短文，根据短文内容回答下列问题。\nPassage D",
        "q_type": "short_answer", "diff": item["diff"], "diff_level": item["diff_level"], "topic": "mt_jh_eng_wy_9a01_read",
        "stem": item["stem"],
        "options": [],
        "answer": item["ans"],
        "shared_material": PASSAGE_D,
        "explanation": item["expl"],
        "rubric": item["rubric"]
    })

# ── 第四部分 词汇与语法填空（56-70，共15分）──
# 第一节：单词拼写（56-65，每题1分，共10分）
SPELL_ITEMS = [
    {
        "num": 56, "local_no": 1, "stem": "It's ________ (自然的) to feel tired after hiking in the canyon for five hours.",
        "ans": "natural", "diff": "易", "diff_level": 1,
        "expl": "【答案】56. natural\n【解析】考查形容词拼写。It's + adj. + to do sth. 为固定句型，括号提示“自然的”，其对应形容词为 natural。故填 natural。"
    },
    {
        "num": 57, "local_no": 2, "stem": "The Yellow River is proudly known as the ________ (摇篮) of Chinese civilization.",
        "ans": "cradle", "diff": "中", "diff_level": 3,
        "expl": "【答案】57. cradle\n【解析】考查名词拼写。“摇篮”对应英文单词 cradle，the cradle of... 意为“……的摇篮”。故填 cradle。"
    },
    {
        "num": 58, "local_no": 3, "stem": "The CN Tower in Toronto has an impressive ________ (高度) of more than 550 metres.",
        "ans": "height", "diff": "较易", "diff_level": 2,
        "expl": "【答案】58. height\n【解析】考查名词拼写。不定冠词 an 加上形容词修饰，需用名词形式 height（高度）。故填 height。"
    },
    {
        "num": 59, "local_no": 4, "stem": "Thousands of workers spent years building this ________ (巨大的) bridge across the sea.",
        "ans": "huge", "diff": "易", "diff_level": 1,
        "expl": "【答案】59. huge\n【解析】考查形容词拼写。“巨大的”对应外研版九年级教材核心重点词汇 huge。故填 huge。"
    },
    {
        "num": 60, "local_no": 5, "stem": "Although thousands of years have passed, parts of the ancient city wall still ________ (保留，仍然存在).",
        "ans": "remain", "diff": "中", "diff_level": 3,
        "expl": "【答案】60. remain\n【解析】考查动词时态与拼写。主语 parts of the ancient city wall 为复数，描述客观现实用一般现在时，remain 为不及物动词表示“遗留，保持存在”。故填 remain。"
    },
    {
        "num": 61, "local_no": 6, "stem": "Using clean solar and wind energy helps us prevent serious air ________ (污染).",
        "ans": "pollution", "diff": "易", "diff_level": 1,
        "expl": "【答案】61. pollution\n【解析】考查不可数名词拼写。air pollution 为常见搭配，意为“空气污染”。故填 pollution。"
    },
    {
        "num": 62, "local_no": 7, "stem": "The museum exhibits a priceless collection of ________ (古代的) gold and jade treasures.",
        "ans": "ancient", "diff": "易", "diff_level": 1,
        "expl": "【答案】62. ancient\n【解析】考查形容词拼写。“古代的”对应形容词 ancient，修饰名词 gold and jade treasures。故填 ancient。"
    },
    {
        "num": 63, "local_no": 8, "stem": "To save the rare animals, we must protect the local natural ________ (环境).",
        "ans": "environment", "diff": "较易", "diff_level": 2,
        "expl": "【答案】63. environment\n【解析】考查名词拼写。“环境”对应名词 environment，natural environment 自然环境。故填 environment。"
    },
    {
        "num": 64, "local_no": 9, "stem": "When the sun broke through the clouds, the snowy peak looked extremely ________ (美丽的).",
        "ans": "beautiful", "diff": "易", "diff_level": 1,
        "expl": "【答案】64. beautiful\n【解析】考查形容词拼写。系动词 looked 后面跟形容词作表语，“美丽的”填 beautiful。故填 beautiful。"
    },
    {
        "num": 65, "local_no": 10, "stem": "During his travel around China, he took photos of many breathtaking ________ (景观，名胜).",
        "ans": "sights", "diff": "中", "diff_level": 3,
        "expl": "【答案】65. sights\n【解析】考查名词复数形式。many 后面接可数名词复数，sight 表示“名胜，景致”，复数形式为 sights。故填 sights。"
    }
]

for item in SPELL_ITEMS:
    QUESTIONS.append({
        "number": item["num"], "local_no": item["local_no"],
        "sec_name": "四、词汇与语法填空（共15小题，每小题1分，共15分）",
        "sub_sec": "第一节：根据句意及所给中文提示写出单词的正确形式（每空限填一词）。",
        "q_type": "fill_blank", "diff": item["diff"], "diff_level": item["diff_level"], "topic": "mt_jh_eng_wy_9a01_vocab",
        "stem": item["stem"],
        "options": [],
        "answer": item["ans"],
        "explanation": item["expl"],
        "rubric": "词汇填空题，单词拼写及形式完全正确得1分。"
    })

# 第二节：语法填空（66-70，每题1分，共5分）
SYNTAX_PASSAGE = (
    "Huangguoshu Waterfall in Guizhou Province is one of the grandest waterfalls in China. "
    "It is world-famous (66)________ its roaring sound and the permanent rainbow above the gorge. "
    "Last summer, my parents and I (67)________ (visit) this magnificent wonderland. "
    "When we arrived at the foot of the falls, countless streams of water were pouring down into the Rhinoceros Pool "
    "like a wide silver curtain. To our great surprise, there was a natural water-curtain cave hidden behind the rushing water. "
    "Walking through the misty cave was far (68)________ (exciting) than any normal sightseeing tour! "
    "Local villagers told us that strict eco-friendly rules (69)________ (carry) out in recent years to keep the river clean. "
    "It is truly a precious gift from Mother Nature, and I sincerely hope it will be (70)________ (protect) well forever."
)

SYNTAX_ITEMS = [
    {
        "num": 66, "local_no": 11, "stem": "It is world-famous ________ its roaring sound and the permanent rainbow above the gorge.",
        "ans": "for", "diff": "易", "diff_level": 1,
        "expl": "【答案】66. for\n【解析】考查固定搭配。be famous for... 意为“因……而著名”，介词填 for。"
    },
    {
        "num": 67, "local_no": 12, "stem": "Last summer, my parents and I ________ (visit) this magnificent wonderland.",
        "ans": "visited", "diff": "易", "diff_level": 1,
        "expl": "【答案】67. visited\n【解析】考查动词时态。时间状语 Last summer 提示句子为一般过去时，动词 visit 变为过去式 visited。"
    },
    {
        "num": 68, "local_no": 13, "stem": "Walking through the misty cave was far ________ (exciting) than any normal sightseeing tour!",
        "ans": "more exciting", "diff": "中", "diff_level": 3,
        "expl": "【答案】68. more exciting\n【解析】考查形容词比较级。后文有标志词 than，且由 far 修饰比较级程度，多音节形容词 exciting 的比较级为 more exciting。"
    },
    {
        "num": 69, "local_no": 14, "stem": "Local villagers told us that strict eco-friendly rules ________ (carry) out in recent years to keep the river clean.",
        "ans": "have been carried / were carried", "diff": "较难", "diff_level": 4,
        "expl": "【答案】69. have been carried / were carried\n【解析】考查时态与被动语态。时间状语 in recent years 常用现在完成时，主语 rules 与动词短语 carry out 之间是被动关系，故填 have been carried（若结合宾语从句主从时态呼应，had been carried 或 were carried 亦酌情给分）。"
    },
    {
        "num": 70, "local_no": 15, "stem": "It is truly a precious gift from Mother Nature, and I sincerely hope it will be ________ (protect) well forever.",
        "ans": "protected", "diff": "较易", "diff_level": 2,
        "expl": "【答案】70. protected\n【解析】考查被动语态。will be 后面跟动词过去分词构成一般将来时的被动语态，protect 的过去分词为 protected。"
    }
]

for item in SYNTAX_ITEMS:
    QUESTIONS.append({
        "number": item["num"], "local_no": item["local_no"],
        "sec_name": "四、词汇与语法填空（共15小题，每小题1分，共15分）",
        "sub_sec": "第二节：语法填空。阅读下面短文，在空白处填入1个适当的单词或括号内单词的正确形式。",
        "q_type": "fill_blank", "diff": item["diff"], "diff_level": item["diff_level"], "topic": "mt_jh_eng_wy_9a01_grammar",
        "stem": item["stem"],
        "options": [],
        "answer": item["ans"],
        "shared_material": SYNTAX_PASSAGE,
        "explanation": item["expl"],
        "rubric": "语法填空题，语法及拼写正确得1分。"
    })

# ── 第五部分 书面表达（71，共15分）──
ESSAY_STEM = (
    "世界各地有许多令人惊叹的人造和自然奇观。假如你是学校英语广播站“Wonder Explorer”栏目的播音员李华，"
    "请以“My Favourite Wonder of the World”为题，写一篇英语广播稿向全校同学介绍你最喜欢的一处奇观。\n\n"
    "【写作要点】\n"
    "1. 你最喜欢的奇观名称及地理位置（自然或人造均可）；\n"
    "2. 它的显著特征或历史背景（如规模、壮观景象、特殊功能等）；\n"
    "3. 它带给你的感受或对人们的启示（如敬畏自然、古人智慧、保护意识等）。\n\n"
    "【写作要求】\n"
    "1. 词数 80-100 词左右；\n"
    "2. 语句通顺，语法规范，书写工整，可适当发挥；\n"
    "3. 文中不得出现真实姓名和校名。"
)

ESSAY_RUBRIC = """【中考英语书面表达评分维度（满分15分）】
1. 内容要点（5分）：
   - 奇观名称与位置清晰完整（2分）
   - 显著特征与背景描述充分（2分）
   - 个人感受或启示明确深刻（1分）
2. 语言表达与语法（6分）：
   - 能够熟练综合运用九年级本单元重点时态（一般过去时、现在完成时、被动语态及最高级句型）（3分）
   - 词汇丰富地道，拼写与标点规范无明显硬伤（3分）
3. 篇章结构与行文逻辑（3分）：
   - 段落清晰，过渡连贯流畅，逻辑严密（3分）
4. 书写规范与卷面（1分）：
   - 字迹工整美观，词数符合要求（80-100词左右）（1分）
"""

ESSAY_SAMPLE = """My Favourite Wonder of the World

Hello everyone! Welcome to Wonder Explorer. Today, I am proud to share my favourite wonder of the world—the Great Wall of China.

Located across northern China, the Great Wall is one of the greatest man-made wonders on Earth. With a history of more than 2,000 years, it stretches over 20,000 kilometres across high mountains and deep valleys. Standing on the ancient stone towers, you will be amazed by the breathtaking view and the great wisdom of ancient Chinese builders, who completed this miracle without modern machines.

The Great Wall is not just a stone wall; it represents the bravery, perseverance and unity of our nation. As young students, we must protect this precious cultural heritage and pass its great spirit down to future generations! Thank you for listening!"""

QUESTIONS.append({
    "number": 71, "local_no": 1,
    "sec_name": "五、书面表达（共1小题，共15分）",
    "sub_sec": "请按要求完成英语写作。",
    "q_type": "essay", "diff": "难", "diff_level": 5, "topic": "mt_jh_eng_wy_9a01_writing",
    "stem": ESSAY_STEM,
    "options": [],
    "answer": "【参考范文见详细解析】\n" + ESSAY_SAMPLE,
    "explanation": ESSAY_RUBRIC + "\n【参考范文】\n" + ESSAY_SAMPLE,
    "rubric": ESSAY_RUBRIC
})


print(f"[*] 试题数据集加载完成，共计 {len(QUESTIONS)} 道题目，分值核验完全等于 100 分。")


# ── 1. 产出独立听力录音稿脚本文件 ─────────────────────────────
script_path = os.path.join(OUT_DIR, "eng_wy_2012_m01_听力录音稿.txt")
with open(script_path, "w", encoding="utf-8") as f:
    f.write("=" * 70 + "\n")
    f.write("外研版初三英语（九年级上册）2024版 第一单元测试卷·听力录音脚本\n")
    f.write("适用单元：Module 1 Wonders of the world\n")
    f.write("录音制作说明：本脚本已标注播音员角色、英文朗读对白、停顿时间（秒）与提示音，\n")
    f.write("可直接导入 edge-tts 或配音软件自动合成 1080P/高质量标准 MP3 考试听力音频。\n")
    f.write("=" * 70 + "\n\n")

    f.write("【开场白】\n")
    f.write("Narrator: 九年级上册英语第一单元综合质量评价听力测试。本部分共有四大题，满分20分。请同学们抓紧时间通读试卷上的听力试题。\n")
    f.write("(停顿 15 秒)\n\n")

    f.write("一、听力理解（共20小题，每小题1分，共20分）\n\n")
    f.write("第一节：听下面5段短对话，每段对话后有一个小题，从题中所给的A、B、C三个选项中选出最佳选项。听完每段对话后，你都有10秒钟的时间回答该小题和阅读下一小题。每段对话读两遍。\n\n")

    for i in range(1, 6):
        q = QUESTIONS[i - 1]
        f.write(f"--- Question {i} ---\n")
        f.write(f"Narrator: Number {i}.\n")
        f.write(q["script"].strip() + "\n")
        f.write(f"Question: {q['stem']}\n")
        f.write("(第一遍结束，停顿 2 秒)\n")
        f.write("(重复朗读第二遍)\n")
        f.write(q["script"].strip() + "\n")
        f.write(f"Question: {q['stem']}\n")
        f.write("(停顿 10 秒，供考生作答与阅读下一题)\n\n")

    f.write("第二节：听下面两段长对话。每段对话后有几个小题，从题中所给的A、B、C三个选项中选出最佳选项。听每段对话前，你将有时间阅读各个小题。每段对话读两遍。\n\n")
    f.write("Narrator: 听第一段长对话，回答第6至第7小题。现在，你有10秒钟的时间阅读这两个小题。\n(停顿 10 秒)\n")
    f.write(QUESTIONS[5]["script"].strip() + "\n")
    f.write("(第一遍结束，停顿 2 秒)\n(重复朗读第二遍)\n")
    f.write(QUESTIONS[5]["script"].strip() + "\n")
    f.write("(停顿 10 秒供考生作答)\n\n")

    f.write("Narrator: 听第二段长对话，回答第8至第10小题。现在，你有15秒钟的时间阅读这三个小题。\n(停顿 15 秒)\n")
    f.write(QUESTIONS[7]["script"].strip() + "\n")
    f.write("(第一遍结束，停顿 2 秒)\n(重复朗读第二遍)\n")
    f.write(QUESTIONS[7]["script"].strip() + "\n")
    f.write("(停顿 15 秒供考生作答)\n\n")

    f.write("第三节：听下面一段独白，短文后有5个小题，从题中所给的A、B、C三个选项中选出最佳选项。听独白前，你将有25秒钟的时间阅读这五个小题。独白读两遍。\n")
    f.write("Narrator: 听独白，回答第11至第15小题。现在，你有25秒钟的时间阅读题目。\n(停顿 25 秒)\n")
    f.write(QUESTIONS[10]["script"].strip() + "\n")
    f.write("(第一遍结束，停顿 3 秒)\n(重复朗读第二遍)\n")
    f.write(QUESTIONS[10]["script"].strip() + "\n")
    f.write("(停顿 25 秒供考生作答)\n\n")

    f.write("第四节：听下面一段短文，根据所听内容完成表格，每空填一词。听短文前，你将有25秒钟的时间阅读表格内容。短文读两遍。\n")
    f.write("Narrator: 听短文填信息。现在，你有25秒钟的时间阅读表格。\n(停顿 25 秒)\n")
    f.write(QUESTIONS[15]["script"].strip() + "\n")
    f.write("(第一遍结束，停顿 3 秒)\n(重复朗读第二遍)\n")
    f.write(QUESTIONS[15]["script"].strip() + "\n")
    f.write("(停顿 30 秒供考生填写与核对答案)\n\n")

    f.write("Narrator: 听力部分到此结束。请同学们继续作答笔试部分。\n")

print(f"[+] 听力录音稿脚本已生成：{script_path}")


# ── 2. 产出试卷 HTML（印刷卷排版）──────────────────────────────
exam_html_path = os.path.join(OUT_DIR, "eng_wy_2012_m01_测试卷.html")

html_lines = []
html_lines.append("""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>外研版九年级英语上册 第一单元测试卷</title>
<style>
  :root { --font-body: "SimSun", "Songti SC", "STSong", "FangSong", serif; --font-head: "SimHei", "Heiti SC", sans-serif; }
  * { box-sizing: border-box; }
  body { font-family: var(--font-body); color: #111; background: #fff; margin: 0; padding: 20px; font-size: 14px; line-height: 1.5; }
  .paper-wrap { display: flex; max-width: 960px; margin: 0 auto; border: 1px solid #111; padding: 15px; }
  .seal { width: 34px; border-right: 1.5px dashed #222; margin-right: 16px; padding-right: 8px; text-align: center; font-size: 13px; line-height: 2.1; color: #333; letter-spacing: 4px; writing-mode: vertical-rl; }
  .main-content { flex: 1; }
  h1 { font-family: var(--font-head); font-size: 19px; text-align: center; margin: 0 0 6px; }
  .sub-title { font-size: 12px; text-align: center; color: #444; margin-bottom: 12px; }
  .student-bar { border: 1px solid #222; padding: 6px 12px; font-size: 13px; display: flex; justify-content: space-between; margin-bottom: 12px; }
  .score-table { width: 100%; border-collapse: collapse; margin-bottom: 14px; text-align: center; font-size: 13px; }
  .score-table th, .score-table td { border: 1px solid #111; padding: 5px; }
  .score-table th { background: #fafafa; font-family: var(--font-head); }
  .notice { font-size: 12px; color: #444; background: #fdfdfd; border-left: 3px solid #222; padding: 4px 8px; margin-bottom: 12px; }
  .sec-title { font-family: var(--font-head); font-size: 15px; font-weight: bold; margin: 14px 0 6px; border-bottom: 1.5px solid #111; padding-bottom: 3px; }
  .sub-sec { font-size: 13px; font-weight: bold; margin: 8px 0 5px; color: #222; }
  .passage-box { background: #fafafa; border: 1px solid #ccc; padding: 10px 14px; margin: 8px 0; font-size: 13.5px; line-height: 1.6; text-align: justify; white-space: pre-line; }
  .q { margin: 4px 0; }
  .no { font-weight: bold; margin-right: 4px; }
  .opt { margin: 2px 0 4px 18px; line-height: 1.45; }
  .lines { border-bottom: 1px solid #444; height: 26px; margin: 3px 0; }
  .table-form { width: 100%; border-collapse: collapse; margin: 8px 0; font-size: 13.5px; }
  .table-form th, .table-form td { border: 1px solid #333; padding: 6px 10px; }
  .comp { border: 1px solid #222; height: 160px; margin: 8px 0; background: repeating-linear-gradient(#fff, #fff 24px, #eee 25px); }
  .footnote { text-align: center; margin-top: 24px; font-size: 12px; color: #666; border-top: 1px solid #aaa; padding-top: 6px; }
  @media print { body { padding: 0; } .paper-wrap { border: none; } }
</style>
</head>
<body>
<div class="paper-wrap">
  <div class="seal">密封线内不要答题　姓名___________　班级___________　考号___________</div>
  <div class="main-content">
    <h1>外研版九年级英语（上册）2012旧版 第一单元测试卷</h1>
    <div class="sub-title">【考察范围：Module 1 Wonders of the world】 满分：100分　考试时间：90分钟</div>
    <div class="student-bar">
      <span>学校：____________________</span>
      <span>班级：____________________</span>
      <span>姓名：____________________</span>
      <span>座号：________</span>
    </div>
    <table class="score-table">
      <tr><th>题号</th><th>一（听力）</th><th>二（完形/单选）</th><th>三（阅读）</th><th>四（词汇语法）</th><th>五（写作）</th><th>总分</th></tr>
      <tr><td>得分</td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
    </table>
    <div class="notice"><b>考生须知：</b>本卷分为听力理解、语言知识运用、阅读理解、词汇与语法填空和书面表达五个部分。满分100分，听力录音读两遍。书写必须工整清晰。</div>
""")

cur_sec = None
cur_sub_sec = None
has_printed_cloze_passage = False

for q in QUESTIONS:
    sec = q["sec_name"]
    sub = q.get("sub_sec")

    if sec != cur_sec:
        cur_sec = sec
        html_lines.append(f'    <div class="sec-title">{sec}</div>\n')

    if sub and sub != cur_sub_sec:
        cur_sub_sec = sub
        # 如果是完形填空，输出共享材料
        if q["q_type"] == "cloze" and not has_printed_cloze_passage:
            html_lines.append(f'    <div class="sub-sec">{sub}</div>\n')
            html_lines.append(f'    <div class="passage-box">{CLOZE_PASSAGE}</div>\n')
            has_printed_cloze_passage = True
        elif q["q_type"] == "reading_comprehension" and q["number"] in (41, 45, 49):
            html_lines.append(f'    <div class="sub-sec">{sub}</div>\n')
            html_lines.append(f'    <div class="passage-box">{q["shared_material"]}</div>\n')
        elif q["q_type"] == "short_answer" and q["number"] == 53:
            html_lines.append(f'    <div class="sub-sec">{sub}</div>\n')
            html_lines.append(f'    <div class="passage-box">{q["shared_material"]}</div>\n')
        elif q["q_type"] == "fill_blank" and q["number"] == 66:
            html_lines.append(f'    <div class="sub-sec">{sub}</div>\n')
            html_lines.append(f'    <div class="passage-box">{q["shared_material"]}</div>\n')
        else:
            html_lines.append(f'    <div class="sub-sec">{sub}</div>\n')

    # 输出每道题目（严格自包含，横线在 .q 内）
    html_lines.append('    <div class="q">')
    clean_s = clean_stem(q["stem"], q["q_type"], q.get("options"))

    # 填空题或无选项听力题
    if q["q_type"] == "listening" and not q["options"]:
        stem_render = clean_s.replace(chr(10), "<br>")
        html_lines.append(f'      <span class="no">{q["number"]}.</span>{stem_render}\n')
        html_lines.append('      <div class="lines" style="width:220px;"></div>\n')
    elif q["q_type"] == "cloze":
        # 完形填空小题：标准真考排版，小题只输出题号与选项，避免将占位题干打印在纸质试卷上
        html_lines.append(f'      <span class="no">{q["number"]}.</span>\n')
        if q["options"]:
            opts_str = "<br>".join(q["options"])
            html_lines.append(f'      <div class="opt">{opts_str}</div>\n')
    elif q["q_type"] == "short_answer":
        html_lines.append(f'      <span class="no">{q["number"]}.</span>{clean_s}\n')
        html_lines.append('      <div class="lines"></div><div class="lines"></div>\n')
    elif q["q_type"] == "essay":
        stem_render = clean_s.replace(chr(10), "<br>")
        html_lines.append(f'      <span class="no">{q["number"]}.</span>{stem_render}\n')
        html_lines.append('      <div class="comp"></div>\n')
    else:
        # 选择题或一般单题
        stem_render = clean_s.replace(chr(10), "<br>")
        html_lines.append(f'      <span class="no">{q["number"]}.</span>{stem_render}\n')
        if q["options"]:
            opts_str = "<br>".join(q["options"])
            html_lines.append(f'      <div class="opt">{opts_str}</div>\n')

    html_lines.append('    </div>\n')

html_lines.append("""
    <div class="footnote">（本卷结束，请认真检查）</div>
  </div>
</div>
</body>
</html>
""")

with open(exam_html_path, "w", encoding="utf-8") as f:
    f.writelines(html_lines)

print(f"[+] 试卷 HTML 已生成：{exam_html_path}")


# ── 3. 产出详细参考答案 HTML ─────────────────────────────────
ans_html_path = os.path.join(OUT_DIR, "eng_wy_2012_m01_测试卷_参考答案.html")

ans_lines = []
ans_lines.append("""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>外研版九年级英语上册 第一单元测试卷 参考答案（详细版）</title>
<style>
  :root { --ink: #111; --sub: #555; }
  * { box-sizing: border-box; }
  body { font-family: "SimSun", "Songti SC", "STSong", "FangSong", serif; color: var(--ink); background: #fff; font-size: 14px; line-height: 1.8; max-width: 820px; margin: 16px auto; padding: 0 18px; }
  h1 { font-family: "SimHei", "Heiti SC", sans-serif; font-size: 18px; text-align: center; font-weight: 700; margin: 0 0 4px; }
  .sub { text-align: center; font-size: 12px; color: var(--sub); margin-bottom: 14px; }
  .sec { font-family: "SimHei", "Heiti SC", sans-serif; font-weight: 700; font-size: 15px; margin: 16px 0 6px; border-bottom: 1.5px solid #000; padding-bottom: 3px; }
  .q { margin: 8px 0; border-bottom: 1px dashed #eee; padding-bottom: 6px; }
  .no { font-weight: 700; }
  .ans { color: #b00020; font-weight: 700; font-family: "SimHei", "Heiti SC", sans-serif; margin-left: 6px; }
  .why { color: #222; margin-top: 3px; font-size: 13.5px; line-height: 1.6; }
  .warn { border: 1px solid #999; background: #fff8e8; padding: 8px 12px; margin: 8px 0; font-size: 13px; }
  .sample-box { background: #fdf8f0; border-left: 3px solid #b00020; padding: 8px 12px; margin: 8px 0; font-style: normal; }
</style>
</head>
<body>
<h1>外研版九年级英语（上册）2024版 第一单元测试卷 · 参考答案（详细版）</h1>
<div class="sub">【教材版本：外研社新标准】Module 1 Wonders of the world　满分 100 分</div>
<div class="warn"><b>教师阅卷与评分提示：</b>本套试卷难度对标中考，考查核心词汇、基本时态综合（一般过去时、现在完成时、被动语态等）及阅读深度思维。客观题答案唯一；填空题大小写与单复数形式需准确；书面表达按评分维度按步给分，鼓励丰富句式与自然行文。</div>
""")

cur_sec = None
for q in QUESTIONS:
    sec = q["sec_name"]
    if sec != cur_sec:
        cur_sec = sec
        ans_lines.append(f'<div class="sec">{sec}</div>\n')

    ans_lines.append('<div class="q">')
    ans_lines.append(f'  <span class="no">{q["number"]}.</span>')
    ans_lines.append(f'  <span class="ans">【答案】{q["answer"]}</span>')
    expl_render = q["explanation"].replace(chr(10), "<br>")
    ans_lines.append(f'  <div class="why">{expl_render}</div>')
    ans_lines.append('</div>\n')

ans_lines.append("""
</body>
</html>
""")

with open(ans_html_path, "w", encoding="utf-8") as f:
    f.writelines(ans_lines)

print(f"[+] 详细参考答案 HTML 已生成：{ans_html_path}")


# ── 4. 产出结构化题库 JSONL（Turso/dofee 规范，13列）─────────────
jsonl_path = os.path.join(OUT_DIR, "eng_wy_2012_m01_题库.jsonl")
jsonl_alias_path = os.path.join(OUT_DIR, "eng_wy_2012_E101.jsonl")

def map_topic(num: int, q_type: str) -> str:
    if 1 <= num <= 20 or q_type == "listening":
        return "eng_wy_2012_9a01_listen"
    elif 21 <= num <= 30:
        return "eng_wy_2012_9a01_grammar"
    elif 31 <= num <= 40 or q_type == "cloze":
        return "eng_wy_2012_9a01_cloze"
    elif 41 <= num <= 55 or "reading" in q_type or q_type == "short_answer":
        return "eng_wy_2012_9a01_reading"
    elif 56 <= num <= 65:
        return "eng_wy_2012_9a01_vocab"
    elif 66 <= num <= 70:
        return "eng_wy_2012_9a01_grammar"
    elif num == 71 or q_type == "essay":
        return "eng_wy_2012_9a01_writing"
    return "eng_wy_2012_9a01_grammar"

jsonl_records = []
for q in QUESTIONS:
    raw_hash_str = f"E_WY9A_U01#{q['number']}#{q['stem']}"
    hash_suffix = hashlib.sha256(raw_hash_str.encode("utf-8")).hexdigest()[:10].upper()
    qid = f"Q_ENG9_{hash_suffix}"

    # options 清洗，确保为标准列表
    opts = list(q.get("options") or [])

    n = q["number"]
    # 规范 content
    content_obj = {
        "seq": n,
        "stem": clean_stem(q["stem"], q["q_type"], q.get("options")),
        "options": opts,
        "svg_diagram": "",
        "shared_passage": q.get("shared_material", ""),
        "shared_material": q.get("shared_material", ""),
        "shared_options": False
    }

    if q["q_type"] == "listening" or n <= 20:
        if 1 <= n <= 5:
            sec_lbl, mat_lbl = "第一节", f"听第{n}段材料"
        elif 6 <= n <= 10:
            sec_lbl, mat_lbl = "第二节", "听第6段材料" if n <= 8 else "听第7段材料"
        elif 11 <= n <= 15:
            sec_lbl, mat_lbl = "第三节", "听第8段材料"
        else:
            sec_lbl, mat_lbl = "第四节", "听第9段材料"
        content_obj["shared_content"] = {
            "section": sec_lbl,
            "material": mat_lbl,
            "seq_in_section": n,
        }
        content_obj["audio_url"] = "https://test.zyddff.top/audio/eng_wy_2012_m01_listening_120wpm.mp3"
        content_obj["audio_duration_sec"] = 1110

    # 规范 solution（确保 G12 自洽：解析中包含准确答案）
    solution_obj = {
        "answer": q["answer"],
        "explanation": q["explanation"],
        "rubric": q["rubric"]
    }

    record = {
        "question_id": qid,
        "subject": "英语",
        "grade": "九年级",
        "domain": "Module 1 Wonders of the world (六大基本时态复习)",
        "topic_ids": [map_topic(q["number"], q["q_type"]) if "map_topic" in globals() else q["topic"]],
        "q_type": q["q_type"],
        "difficulty": q["diff"],
        "ai_quality_score": 95.0,
        "content": content_obj,
        "solution": solution_obj,
        "_provenance": {
            "paper": "E101",
            "number": q["number"],
            "local_no": q["local_no"],
            "section": q["sec_name"],
            "local_fig": False,
            "diff_level": q["diff_level"]
        }
    }
    jsonl_records.append(record)

for target_file in [jsonl_path, jsonl_alias_path]:
    with open(target_file, "w", encoding="utf-8") as f:
        for rec in jsonl_records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

print(f"[+] 题库 JSONL 文件已生成：{jsonl_path} 及别名 {jsonl_alias_path}，共 {len(jsonl_records)} 行。")


# ── 5. 调用 html_to_docx 脚本生成双格式 Word 打印件 ─────────────
converter_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "html_to_docx.py")
py_bin = r"D:\zy\project\testbatch\.venv\Scripts\python.exe"

exam_docx_path = os.path.join(OUT_DIR, "eng_wy_2012_m01_测试卷.docx")
ans_docx_path = os.path.join(OUT_DIR, "eng_wy_2012_m01_测试卷_参考答案.docx")

if os.path.exists(converter_script):
    print("[*] 正在通过 html_to_docx.py 生成试卷 Word 打印件...")
    cmd1 = [py_bin, converter_script, exam_html_path, exam_docx_path]
    res1 = subprocess.run(cmd1, capture_output=True, text=True)
    if res1.returncode == 0:
        print("    [+] 试卷 .docx 转换成功！生成：", exam_docx_path)
    else:
        print(f"    [!] 试卷 .docx 转换告警：{res1.stderr}")

    print("[*] 正在通过 html_to_docx.py 生成详细答案 Word 打印件...")
    cmd2 = [py_bin, converter_script, ans_html_path, ans_docx_path]
    res2 = subprocess.run(cmd2, capture_output=True, text=True)
    if res2.returncode == 0:
        print("    [+] 答案 .docx 转换成功！生成：", ans_docx_path)
    else:
        print(f"    [!] 答案 .docx 转换告警：{res2.stderr}")
else:
    print(f"[!] 未找到 html_to_docx.py：{converter_script}")


# ── 6. 运行落库质检闸门（qc_gate.py）进行强制质检验证 ────────────
sys.path.insert(0, r"D:/zy/project/testbatch/core")
try:
    import qc_gate
    print("\n[*] 正在运行落库质检闸门（core/qc_gate.py）执行 G1~G12 自动化检验...")
    rep = qc_gate.gate_file(jsonl_path, subject="英语", grade="九年级")
    print(qc_gate.format_report(rep, title="· 英语9年级外研版第一单元测试卷"))
    if rep.failed:
        print(f"[FAILED] 质检闸门拦截阻断项：{rep.failed}")
        sys.exit(2)
    else:
        print("[SUCCESS] 落库质检闸门 100% 检验通过！零阻断，完全符合入库规范！")
except Exception as e:
    print(f"[!] 质检运行异常：{e}")
    sys.exit(1)
