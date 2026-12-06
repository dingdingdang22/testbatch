# -*- coding: utf-8 -*-
"""外研版初三英语 2024 版第一单元听力 MP3 真实考场音频渲染引擎。
读取 `英语9年级_外研版2024_第一单元_听力真考时间线.json`，
调用 edge-tts 批量并发合成语音，pydub 合成提示音与精准空白，
最终输出：
1. `英语9年级_外研版2024_第一单元_真考听力.mp3`（单声道/双声道 128kbps/44.1kHz 真考听力音频）
2. `英语9年级_外研版2024_第一单元_真考听力.lrc`（带毫秒时间戳的同步歌词/播放字幕）
"""

import os
import sys
import json
import asyncio
import tempfile
import hashlib
from pydub import AudioSegment
from pydub.generators import Sine
import edge_tts

OUT_DIR = r"D:/zy/project/testbatch/output/eng9_wy_unit1"
CACHE_DIR = os.path.join(OUT_DIR, "_tts_cache")
os.makedirs(CACHE_DIR, exist_ok=True)

TIMELINE_JSON = os.path.join(OUT_DIR, "英语9年级_外研版2024_第一单元_听力真考时间线.json")
OUTPUT_MP3 = os.path.join(OUT_DIR, "英语9年级_外研版2024_第一单元_真考听力.mp3")
OUTPUT_LRC = os.path.join(OUT_DIR, "英语9年级_外研版2024_第一单元_真考听力.lrc")


def generate_beep(duration_ms=600, freq=1000):
    """生成真考标准 1000Hz 提示音，带平滑淡入淡出"""
    sine_wave = Sine(freq).to_audio_segment(duration=duration_ms)
    # 衰减音量避免刺耳，并加上50ms淡入淡出防爆音
    beep = (sine_wave - 12).fade_in(40).fade_out(40)
    return beep


async def fetch_tts_clip(text: str, voice: str, clip_path: str, rate: str = "+0%", max_retries: int = 3):
    """调用 edge-tts 获取语音片段，带重试机制"""
    if os.path.exists(clip_path) and os.path.getsize(clip_path) > 100:
        return clip_path

    for attempt in range(max_retries):
        try:
            communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
            await communicate.save(clip_path)
            if os.path.exists(clip_path) and os.path.getsize(clip_path) > 100:
                return clip_path
        except Exception as e:
            if attempt == max_retries - 1:
                raise e
            await asyncio.sleep(1.0 + attempt)
    return clip_path


def format_lrc_time(ms: int) -> str:
    """转换为 [mm:ss.xx] 歌词时间戳格式"""
    total_sec = ms // 1000
    m = total_sec // 60
    s = total_sec % 60
    centisec = (ms % 1000) // 10
    return f"[{m:02d}:{s:02d}.{centisec:02d}]"


async def main():
    if not os.path.exists(TIMELINE_JSON):
        print(f"[!] 未找到时间线 JSON 文件：{TIMELINE_JSON}")
        sys.exit(1)

    with open(TIMELINE_JSON, "r", encoding="utf-8") as f:
        meta = json.load(f)

    timeline = meta["timeline"]
    print(f"[*] 成功加载时间线数据，共 {len(timeline)} 个时间事件。")

    # 1. 批量预下载/缓存所有 speech 音频片段
    tasks = []
    speech_items = []
    for item in timeline:
        if item["type"] == "speech":
            voice = item["voice"]
            text = item["text"]
            # 用内容 MD5 作为缓存文件名
            h = hashlib.md5(f"{voice}_{text}".encode("utf-8")).hexdigest()[:12]
            clip_path = os.path.join(CACHE_DIR, f"clip_{item['seq']:03d}_{h}.mp3")
            item["clip_cache"] = clip_path
            speech_items.append((text, voice, clip_path))

    print(f"[*] 共有 {len(speech_items)} 处语音朗读，正在并发通过 edge-tts 合成...")

    # 并发限制，避免被微软限流
    sem = asyncio.Semaphore(5)

    async def worker(t, v, p):
        async with sem:
            await fetch_tts_clip(t, v, p)

    await asyncio.gather(*(worker(t, v, p) for t, v, p in speech_items))
    print("[+] 全部语音片段缓存完毕！")

    # 2. 按时间线无缝拼接完整真考音频与生成 LRC
    print("[*] 正在按真实考场时序缝合音频轨与打点时间轴...")
    combined_audio = AudioSegment.silent(duration=0)
    lrc_lines = []
    lrc_lines.append(f"[ti:{meta['title']}]\n")
    lrc_lines.append(f"[ar:外研版初三英语测试录音组]\n")
    lrc_lines.append(f"[al:{meta['module']}]\n\n")

    current_ms = 0
    actual_timeline_records = []

    for item in timeline:
        start_ms = current_ms
        tp = item["type"]

        if tp == "speech":
            clip_file = item["clip_cache"]
            seg = AudioSegment.from_file(clip_file)
            combined_audio += seg
            dur_ms = len(seg)
            current_ms += dur_ms

            # 写入 LRC
            clean_text = item["text"].replace("\n", " ")
            lrc_tag = format_lrc_time(start_ms)
            lrc_lines.append(f"{lrc_tag} {clean_text}\n")

        elif tp == "silence":
            dur_ms = int(item["duration_sec"] * 1000)
            seg = AudioSegment.silent(duration=dur_ms)
            combined_audio += seg
            current_ms += dur_ms

            lrc_tag = format_lrc_time(start_ms)
            lrc_lines.append(f"{lrc_tag} （考场静音停顿 {item['duration_sec']} 秒 · 考生作答）\n")

        elif tp == "beep":
            dur_ms = int(item["duration_sec"] * 1000)
            seg = generate_beep(duration_ms=dur_ms)
            combined_audio += seg
            current_ms += dur_ms

            lrc_tag = format_lrc_time(start_ms)
            lrc_lines.append(f"{lrc_tag} 【叮—— 考场提示音】\n")

        actual_timeline_records.append({
            "seq": item["seq"],
            "desc": item["description"],
            "start_ms": start_ms,
            "end_ms": current_ms,
            "duration_ms": current_ms - start_ms
        })

    # 3. 导出成品 MP3
    print(f"[*] 正在导出真考高品质 MP3：{OUTPUT_MP3} ...")
    combined_audio.export(OUTPUT_MP3, format="mp3", bitrate="128k")
    print(f"[+] 真考听力 MP3 音频生成完毕：{OUTPUT_MP3}")
    total_sec = len(combined_audio) / 1000
    m = int(total_sec // 60)
    s = int(total_sec % 60)
    print(f"    音频实际全长：{m}分{s}秒（{len(combined_audio)} ms）")

    # 4. 导出 LRC 字幕
    with open(OUTPUT_LRC, "w", encoding="utf-8") as f:
        f.writelines(lrc_lines)
    print(f"[+] 同步时间轴 LRC 文件已生成：{OUTPUT_LRC}")

    # 5. 更新写回 JSON 时间线的实际渲染毫秒
    meta["actual_total_duration_sec"] = round(total_sec, 2)
    meta["actual_total_duration_formatted"] = f"{m:02d}:{s:02d}"
    with open(TIMELINE_JSON, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    asyncio.run(main())
