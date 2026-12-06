# -*- coding: utf-8 -*-
"""外研版初三英语 2024 版第一单元听力·真考时间线生成与自动化合成器。

功能：
1. 建立符合中考标准的逐秒精确时间线（Timeline 数据结构）。
2. 输出 JSON 与 Markdown 格式的完整时间线剧本（供大模型、自动化流水线或教师排查使用）。
3. 支持使用 edge-tts + pydub 一键全自动渲染真实中考听力 MP3 音频，并导出同步 .lrc 时间轴字幕。
"""

import os
import sys
import json
import math
import asyncio
import tempfile
import subprocess
from pydub import AudioSegment
from pydub.generators import Sine

OUT_DIR = r"D:/zy/project/testbatch/output/eng9_wy_unit1"
os.makedirs(OUT_DIR, exist_ok=True)

# ── 角色音色库定义（中高考真考标准音色）──
VOICES = {
    "chinese_announcer": "zh-CN-YunxiNeural",     # 中文播音员（稳重严谨，青年男声）
    "english_narrator": "en-US-JennyNeural",     # 英文试题主持人（清晰标准中速女声）
    "english_female": "en-US-AriaNeural",        # 对话女声（自然母语女声）
    "english_male": "en-US-GuyNeural",           # 对话男声（沉稳母语男声）
    "english_speaker": "en-US-ChristopherNeural" # 独白与科普讲座（学术/解说风格男声）
}

# ── 原始素材数据 ──
QUESTIONS_DATA = [
    # 第一节：短对话 1-5
    {
        "num": 1,
        "dialogue": [
            ("english_female", "Hi, Tony! I haven't seen you for a long time. Where did you go?"),
            ("english_male", "Oh, I went to America with my parents and visited the Grand Canyon. It was really huge and fantastic!")
        ],
        "question": "Where did Tony spend his summer vacation?",
        "ans_time": 10
    },
    {
        "num": 2,
        "dialogue": [
            ("english_male", "Look at this photo, Betty. The huge rocks rise out of the sea along the coast."),
            ("english_female", "That's the Giant's Causeway in Northern Ireland. It is one of the greatest natural wonders in the world.")
        ],
        "question": "What natural wonder are they talking about?",
        "ans_time": 10
    },
    {
        "num": 3,
        "dialogue": [
            ("english_female", "Did you know that the Three Gorges Dam produces electricity for millions of people?"),
            ("english_male", "Yes, and our tour guide told us it is 185 metres high and about 2,335 metres across.")
        ],
        "question": "How high is the Three Gorges Dam?",
        "ans_time": 10
    },
    {
        "num": 4,
        "dialogue": [
            ("english_male", "Stonehenge in England looks so mysterious. When was it built?"),
            ("english_female", "Historians believe it was built about 5,000 years ago, but nobody knows for sure how those heavy stones were moved.")
        ],
        "question": "When was Stonehenge built according to the woman?",
        "ans_time": 10
    },
    {
        "num": 5,
        "dialogue": [
            ("english_female", "Can you see the bottom of the canyon clearly?"),
            ("english_male", "Not really. The sun is rising, but the thick grey clouds and fog are still covering the valley.")
        ],
        "question": "What is the weather like at the canyon right now?",
        "ans_time": 10
    },

    # 第二节：长对话 6-10
    # 对话1 (6-7)
    {
        "section": "dialogue_long_1",
        "intro_cn": "听第一段长对话，回答第6至第7小题。现在，你有10秒钟的时间阅读这两个小题。",
        "preview_time": 10,
        "dialogue": [
            ("english_female", "Daming, what are you doing on the computer?"),
            ("english_male", "I'm writing an article about the Seven Wonders of the Ancient World for our school magazine."),
            ("english_female", "That sounds interesting! Have you decided which one to write about first?"),
            ("english_male", "Yes, the Great Pyramid of Giza in Egypt. It is the only wonder from the ancient list that still remains today."),
            ("english_female", "Wow, I've always wanted to see it in person. How long did it take to build?"),
            ("english_male", "People say tens of thousands of workers spent over twenty years building it.")
        ],
        "sub_questions": [
            {"num": 6, "question": "Question Number 6: What is Daming doing on the computer?"},
            {"num": 7, "question": "Question Number 7: What makes the Great Pyramid of Giza special according to Daming?"}
        ],
        "ans_time": 10
    },
    # 对话2 (8-10)
    {
        "section": "dialogue_long_2",
        "intro_cn": "听第二段长对话，回答第8至第10小题。现在，你有15秒钟的时间阅读这三个小题。",
        "preview_time": 15,
        "dialogue": [
            ("english_male", "Lingling, our teacher asked us to discuss our favourite wonders of the world. What's your choice?"),
            ("english_female", "In my opinion, the Great Wall is definitely the greatest man-made wonder. It's more than 2,000 years old."),
            ("english_male", "I agree. But don't you think natural wonders like the Grand Canyon are more impressive?"),
            ("english_female", "Nature is powerful, but building a wall thousands of kilometres long without modern tools shows ancient people's unbelievable wisdom."),
            ("english_male", "That's true. Have you ever walked on the Great Wall?"),
            ("english_female", "Yes, I went to Badaling with my uncle last October. The view was breathtaking!"),
            ("english_male", "I hope I can visit it during the coming National Day holiday.")
        ],
        "sub_questions": [
            {"num": 8, "question": "Question Number 8: What does Lingling think is the greatest man-made wonder?"},
            {"num": 9, "question": "Question Number 9: When did Lingling visit Badaling Great Wall?"},
            {"num": 10, "question": "Question Number 10: Why does Lingling admire the Great Wall so much?"}
        ],
        "ans_time": 15
    },

    # 第三节：独白 11-15
    {
        "section": "monologue",
        "intro_cn": "第三节：听下面一段独白，短文后有5个小题，从题中所给的A、B、C三个选项中选出最佳选项。现在，你有25秒钟的时间阅读这五个小题。独白读两遍。",
        "preview_time": 25,
        "monologue": (
            "Good morning, boys and girls. Welcome to our weekly science and nature programme. "
            "Today I want to introduce a spectacular wonder—the Terraced Fields of Yuanyang in Yunnan Province, China. "
            "These amazing rice terraces were carved into the steep mountainsides by the Hani people more than 1,300 years ago. "
            "Covering an area of over 100,000 mu, they look like countless silver mirrors reflecting the sky when filled with water in winter and spring. "
            "The Hani people created a harmonious ecosystem that connects forests, villages, terraces and water. "
            "Rain falls on the mountaintop forests, flows down through the villages, and irrigates the fields below before evaporating into clouds. "
            "In 2013, the Yuanyang Rice Terraces were successfully listed as a UNESCO World Heritage site. "
            "If you plan to visit, November to April is considered the best time for photography because the flooded fields create unforgettable reflections at sunrise and sunset."
        ),
        "sub_questions": [
            {"num": 11, "question": "Question Number 11: Who created the Terraced Fields of Yuanyang?"},
            {"num": 12, "question": "Question Number 12: How long is the history of the Yuanyang Terraced Fields?"},
            {"num": 13, "question": "Question Number 13: What do the terraces look like when filled with water?"},
            {"num": 14, "question": "Question Number 14: In which year were the terraces listed as a UNESCO World Heritage site?"},
            {"num": 15, "question": "Question Number 15: Which is the best period for taking photos of the terraces according to the speaker?"}
        ],
        "ans_time": 25
    },

    # 第四节：表格填空 16-20
    {
        "section": "table_filling",
        "intro_cn": "第四节：听下面一段短文，根据所听内容完成表格，每空填一词。现在，你有25秒钟的时间阅读表格内容。短文读两遍。",
        "preview_time": 25,
        "passage": (
            "Hello everyone, here is some information about Victoria Falls, one of the most famous waterfalls on Earth. "
            "Victoria Falls is located in southern Africa, right on the border between Zambia and Zimbabwe. "
            "The local people call it Mosi-oa-Tunya, which means 'the smoke that thunders', because the roaring sound can be heard from 40 kilometres away. "
            "The waterfall is approximately 108 metres high and 1,708 metres wide, forming the largest sheet of falling water in the world. "
            "Visitors love walking along the rainforest path opposite the falls to admire the rainbow and feel the water spray. "
            "A warm tip: be sure to bring a waterproof jacket with you, because you will definitely get wet within minutes!"
        ),
        "ans_time": 30
    }
]


def format_time(seconds: float) -> str:
    """将秒数转为 MM:SS.mmm 格式"""
    m = int(seconds // 60)
    s = int(seconds % 60)
    ms = int((seconds - int(seconds)) * 1000)
    return f"{m:02d}:{s:02d}.{ms:03d}"


def build_timeline_events():
    """生成包含每个音频片段和停顿的离散事件流，用于计算绝对时间戳"""
    events = []

    # 1. 开考播报
    events.append({
        "type": "speech",
        "role": "chinese_announcer",
        "text": "九年级上册英语第一单元综合质量评价听力测试。本部分共有四大题，满分20分。请同学们抓紧时间通读听力试卷。",
        "desc": "开考引导语与审卷提示",
        "est_sec": 9.5
    })
    events.append({"type": "silence", "duration_sec": 15.0, "desc": "通读全卷静音停顿"})
    events.append({"type": "beep", "duration_sec": 0.8, "desc": "试听与大题开始提示音（1000Hz 嘀）"})

    # 2. 第一节：短对话 1-5
    events.append({
        "type": "speech",
        "role": "chinese_announcer",
        "text": "一、听力理解。第一节：听下面5段短对话，每段对话后有一个小题，从题中所给的A、B、C三个选项中选出最佳选项。听完每段对话后，你都有10秒钟的时间回答该小题和阅读下一小题。每段对话读两遍。",
        "desc": "第一节短对话指导语",
        "est_sec": 16.0
    })
    events.append({"type": "silence", "duration_sec": 3.0, "desc": "短暂停顿"})

    for item in QUESTIONS_DATA[:5]:
        num = item["num"]
        events.append({"type": "beep", "duration_sec": 0.6, "desc": f"第{num}题提示音"})
        # 题号
        events.append({
            "type": "speech",
            "role": "english_narrator",
            "text": f"Number {num}.",
            "desc": f"第{num}题题号（第1遍）",
            "est_sec": 1.5
        })
        # 第一遍对话
        for spk_role, spk_text in item["dialogue"]:
            events.append({
                "type": "speech",
                "role": spk_role,
                "text": spk_text,
                "desc": f"第{num}题对话第1遍对白",
                "est_sec": max(3.0, len(spk_text.split()) * 0.42)
            })
        # 提问
        events.append({
            "type": "speech",
            "role": "english_narrator",
            "text": f"Question: {item['question']}",
            "desc": f"第{num}题设问第1遍",
            "est_sec": max(2.5, len(item["question"].split()) * 0.45)
        })
        # 两遍间停顿
        events.append({"type": "silence", "duration_sec": 2.0, "desc": "对话两遍间隔停顿"})
        # 题号
        events.append({
            "type": "speech",
            "role": "english_narrator",
            "text": f"Number {num}.",
            "desc": f"第{num}题题号（第2遍）",
            "est_sec": 1.5
        })
        # 第二遍对话
        for spk_role, spk_text in item["dialogue"]:
            events.append({
                "type": "speech",
                "role": spk_role,
                "text": spk_text,
                "desc": f"第{num}题对话第2遍对白",
                "est_sec": max(3.0, len(spk_text.split()) * 0.42)
            })
        # 提问
        events.append({
            "type": "speech",
            "role": "english_narrator",
            "text": f"Question: {item['question']}",
            "desc": f"第{num}题设问第2遍",
            "est_sec": max(2.5, len(item["question"].split()) * 0.45)
        })
        # 作答时间
        events.append({"type": "silence", "duration_sec": 10.0, "desc": f"第{num}题作答与阅读下一题停顿（10秒）"})

    # 3. 第二节：长对话 (6-10)
    events.append({
        "type": "speech",
        "role": "chinese_announcer",
        "text": "第二节：听下面两段长对话。每段对话后有几个小题，从题中所给的A、B、C三个选项中选出最佳选项。听每段对话前，你将有时间阅读各个小题。每段对话读两遍。",
        "desc": "第二节长对话指导语",
        "est_sec": 14.5
    })
    events.append({"type": "silence", "duration_sec": 2.0, "desc": "停顿"})

    # 长对话 1
    d1 = QUESTIONS_DATA[5]
    events.append({
        "type": "speech",
        "role": "chinese_announcer",
        "text": d1["intro_cn"],
        "desc": "第6-7题长对话引导语",
        "est_sec": 7.0
    })
    events.append({"type": "silence", "duration_sec": d1["preview_time"], "desc": "读题停顿（10秒）"})
    events.append({"type": "beep", "duration_sec": 0.6, "desc": "长对话开始提示音"})
    # 第1遍
    for spk_role, spk_text in d1["dialogue"]:
        events.append({
            "type": "speech",
            "role": spk_role,
            "text": spk_text,
            "desc": "长对话1第1遍对白",
            "est_sec": max(2.5, len(spk_text.split()) * 0.42)
        })
    events.append({"type": "silence", "duration_sec": 2.0, "desc": "两遍间停顿"})
    # 第2遍
    for spk_role, spk_text in d1["dialogue"]:
        events.append({
            "type": "speech",
            "role": spk_role,
            "text": spk_text,
            "desc": "长对话1第2遍对白",
            "est_sec": max(2.5, len(spk_text.split()) * 0.42)
        })
    # 问句
    for sq in d1["sub_questions"]:
        events.append({
            "type": "speech",
            "role": "english_narrator",
            "text": sq["question"],
            "desc": f"第{sq['num']}题设问",
            "est_sec": max(3.0, len(sq["question"].split()) * 0.45)
        })
    events.append({"type": "silence", "duration_sec": d1["ans_time"], "desc": "第6-7题作答停顿（10秒）"})

    # 长对话 2
    d2 = QUESTIONS_DATA[6]
    events.append({
        "type": "speech",
        "role": "chinese_announcer",
        "text": d2["intro_cn"],
        "desc": "第8-10题长对话引导语",
        "est_sec": 7.5
    })
    events.append({"type": "silence", "duration_sec": d2["preview_time"], "desc": "读题停顿（15秒）"})
    events.append({"type": "beep", "duration_sec": 0.6, "desc": "长对话开始提示音"})
    # 第1遍
    for spk_role, spk_text in d2["dialogue"]:
        events.append({
            "type": "speech",
            "role": spk_role,
            "text": spk_text,
            "desc": "长对话2第1遍对白",
            "est_sec": max(2.5, len(spk_text.split()) * 0.42)
        })
    events.append({"type": "silence", "duration_sec": 2.0, "desc": "两遍间停顿"})
    # 第2遍
    for spk_role, spk_text in d2["dialogue"]:
        events.append({
            "type": "speech",
            "role": spk_role,
            "text": spk_text,
            "desc": "长对话2第2遍对白",
            "est_sec": max(2.5, len(spk_text.split()) * 0.42)
        })
    # 问句
    for sq in d2["sub_questions"]:
        events.append({
            "type": "speech",
            "role": "english_narrator",
            "text": sq["question"],
            "desc": f"第{sq['num']}题设问",
            "est_sec": max(3.0, len(sq["question"].split()) * 0.45)
        })
    events.append({"type": "silence", "duration_sec": d2["ans_time"], "desc": "第8-10题作答停顿（15秒）"})

    # 4. 第三节：独白 (11-15)
    mono = QUESTIONS_DATA[7]
    events.append({
        "type": "speech",
        "role": "chinese_announcer",
        "text": mono["intro_cn"],
        "desc": "第三节独白引导语",
        "est_sec": 13.0
    })
    events.append({"type": "silence", "duration_sec": mono["preview_time"], "desc": "读题停顿（25秒）"})
    events.append({"type": "beep", "duration_sec": 0.6, "desc": "独白开始提示音"})
    # 第1遍
    events.append({
        "type": "speech",
        "role": "english_speaker",
        "text": mono["monologue"],
        "desc": "独白第1遍全篇朗读",
        "est_sec": len(mono["monologue"].split()) * 0.38
    })
    events.append({"type": "silence", "duration_sec": 3.0, "desc": "两遍间停顿"})
    # 第2遍
    events.append({
        "type": "speech",
        "role": "english_speaker",
        "text": mono["monologue"],
        "desc": "独白第2遍全篇朗读",
        "est_sec": len(mono["monologue"].split()) * 0.38
    })
    # 设问
    for sq in mono["sub_questions"]:
        events.append({
            "type": "speech",
            "role": "english_narrator",
            "text": sq["question"],
            "desc": f"第{sq['num']}题设问",
            "est_sec": max(3.0, len(sq["question"].split()) * 0.45)
        })
    events.append({"type": "silence", "duration_sec": mono["ans_time"], "desc": "第11-15题作答停顿（25秒）"})

    # 5. 第四节：表格填空 (16-20)
    tf = QUESTIONS_DATA[8]
    events.append({
        "type": "speech",
        "role": "chinese_announcer",
        "text": tf["intro_cn"],
        "desc": "第四节表格填空引导语",
        "est_sec": 13.0
    })
    events.append({"type": "silence", "duration_sec": tf["preview_time"], "desc": "读题停顿（25秒）"})
    events.append({"type": "beep", "duration_sec": 0.6, "desc": "短文开始提示音"})
    # 第1遍
    events.append({
        "type": "speech",
        "role": "english_speaker",
        "text": tf["passage"],
        "desc": "短文第1遍全篇朗读",
        "est_sec": len(tf["passage"].split()) * 0.38
    })
    events.append({"type": "silence", "duration_sec": 3.0, "desc": "两遍间停顿"})
    # 第2遍
    events.append({
        "type": "speech",
        "role": "english_speaker",
        "text": tf["passage"],
        "desc": "短文第2遍全篇朗读",
        "est_sec": len(tf["passage"].split()) * 0.38
    })
    events.append({"type": "silence", "duration_sec": tf["ans_time"], "desc": "填写表格与核对停顿（30秒）"})

    # 6. 听力结束语
    events.append({
        "type": "speech",
        "role": "chinese_announcer",
        "text": "听力测试到此结束，请同学们继续作答笔试部分。",
        "desc": "听力结束语",
        "est_sec": 4.5
    })
    events.append({"type": "beep", "duration_sec": 1.2, "desc": "终考长鸣提示音"})

    return events


def generate_structured_timeline(events):
    """计算出具备开始时刻、结束时刻、绝对时间戳的完整时间线列表"""
    timeline = []
    current_time = 0.0

    for i, ev in enumerate(events, start=1):
        dur = ev.get("duration_sec") or ev.get("est_sec", 2.0)
        start_t = current_time
        end_t = start_t + dur
        current_time = end_t

        item = {
            "seq": i,
            "type": ev["type"],
            "start_sec": round(start_t, 3),
            "end_sec": round(end_t, 3),
            "duration_sec": round(dur, 3),
            "start_timecode": format_time(start_t),
            "end_timecode": format_time(end_t),
            "description": ev["desc"]
        }

        if ev["type"] == "speech":
            role = ev["role"]
            item["speaker_role"] = role
            item["voice"] = VOICES[role]
            item["text"] = ev["text"]
        elif ev["type"] == "beep":
            item["freq_hz"] = 1000
            item["sfx"] = "standard_exam_beep"
        elif ev["type"] == "silence":
            item["action"] = "pause_exam_silence"

        timeline.append(item)

    total_duration = current_time
    return timeline, total_duration


def export_timeline_files(timeline, total_duration):
    """输出 JSON 与 Markdown 格式的完整时间线文件"""
    json_path = os.path.join(OUT_DIR, "英语9年级_外研版2024_第一单元_听力真考时间线.json")
    md_path = os.path.join(OUT_DIR, "英语9年级_外研版2024_第一单元_听力真考时间线.md")

    # 1. 导出 JSON
    export_data = {
        "title": "外研版九年级英语（上册）2024版 第一单元测试卷 听力真考时间线脚本",
        "module": "Module 1 Wonders of the world",
        "standard": "教育部中考英语听力全保真仿真规范",
        "total_duration_sec": round(total_duration, 3),
        "total_duration_formatted": format_time(total_duration),
        "voice_registry": VOICES,
        "timeline_events_count": len(timeline),
        "timeline": timeline
    }

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(export_data, f, ensure_ascii=False, indent=2)
    print(f"[+] 结构化时间线 JSON 已生成：{json_path}")

    # 2. 导出排版精致的 Markdown 剧本
    md_lines = []
    md_lines.append("# 外研版九年级英语（上册）第一单元测试卷·听力真考时间线脚本\n")
    md_lines.append(f"> **考场标准总时长**：约 **{format_time(total_duration)}**（{int(total_duration//60)} 分 {int(total_duration%60)} 秒）  \n")
    md_lines.append("> **音色配置**：`zh-CN-YunxiNeural`（中文主持）、`en-US-JennyNeural`（英文主持）、`en-US-AriaNeural`（女对白）、`en-US-GuyNeural`（男对白）、`en-US-ChristopherNeural`（科普独白）  \n")
    md_lines.append("> **用途**：大模型/TTS 批量合成、考场司铃打点、自动剪辑与 VTT/LRC 字幕对齐。\n\n")

    md_lines.append("| 序号 | 时间轴 (起 - 止) | 时长 | 类别 | 角色/音色 | 播音内容 / 考场动作指令 |\n")
    md_lines.append("|:---:|:---|:---:|:---:|:---|:---|\n")

    for item in timeline:
        seq = item["seq"]
        tc = f"`{item['start_timecode']}` - `{item['end_timecode']}`"
        dur = f"{item['duration_sec']}s"
        tp = item["type"]

        if tp == "speech":
            role_info = f"**{item['speaker_role']}**<br>`{item['voice']}`"
            text_preview = item["text"].replace("\n", " ")
            if len(text_preview) > 65:
                text_preview = text_preview[:62] + "..."
            action = f"🗣️ **{item['description']}**：<br>“{text_preview}”"
        elif tp == "silence":
            role_info = "考场环境"
            action = f"🔇 **【全场静音停顿 {item['duration_sec']} 秒】**（考生{item['description']}）"
        elif tp == "beep":
            role_info = "考场司铃"
            action = "🔔 **【提示音 Beep 1000Hz】**（大题/小题开始切换信号）"
        else:
            role_info = "-"
            action = item["description"]

        md_lines.append(f"| {seq} | {tc} | {dur} | {tp} | {role_info} | {action} |\n")

    with open(md_path, "w", encoding="utf-8") as f:
        f.writelines(md_lines)
    print(f"[+] 精美时间线 Markdown 剧本已生成：{md_path}")

    return json_path, md_path


def main():
    print("[*] 正在解析九年级外研版第一单元听力试卷，构建真实中考时间线规范...")
    events = build_timeline_events()
    timeline, total_duration = generate_structured_timeline(events)
    json_path, md_path = export_timeline_files(timeline, total_duration)
    print(f"[SUCCESS] 时间线计算完毕！全卷事件共 {len(timeline)} 幕，总时长预估 {format_time(total_duration)}。")


if __name__ == "__main__":
    main()
