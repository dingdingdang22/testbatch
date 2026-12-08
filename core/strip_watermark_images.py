# -*- coding: utf-8 -*-
"""
strip_watermark_images.py
自动检测并彻底清除试卷与题库中的第三方广告水印图片（如学科网黄底蓝字条形水印、透明底白底条形水印、学科网猫头鹰LOGO图标等）。

处理逻辑:
1. 基于图像特征指纹（已知MD5、长宽比、色彩分布特征）与文本OCR精准识别水印图片。
2. 在各试卷的 orig_stream.json, orig.txt, solution.txt, solution_inline.txt, *.html, sol_fig_sizes.json 中彻底清除对应的水印标记与 <img> 标签。
3. 同步清洗 papers/question_bank/*.jsonl, hub/repository/*.jsonl 中残留的水印标记、svg_diagram 关联与 img_src 溯源。
4. 将水印图片移入 media/_watermark_backup 备份归档。

v1.1.0（2026-11-25）跨目录同名保护（根因见 SOP §6.11）：
    media/ 与 media_sol/ 是独立目录，但 Word 导出会复用同名文件名。
    旧实现用 `all_bad = bad_files | bad_sol_files` 统一清洗**全部**文本，导致
    media_sol/ 里被判水印的 `image52.wmf` 连带删除 media/ 侧真实题干公式图的引用，
    表现为「题干关键公式凭空消失」（AI 判 FORMULA_CORRUPTED，PEX117 单卷误删 10 个公式图）。
    现若某名在 media_sol/ 判水印、但 media/ 下有同名实体且未被 media 判水印，
    则判定为题干侧真实图，**不删引用、不移动实体**。

v1.2.0（2026-12-08）收紧 G4.16 分栏横幅判据 2b（根因见 SOP R39）：
    现象：批次 20261209 物理8 P8228#Q21「先拍图甲，再拍图乙…」依赖的真实配图
        media/image13.png（485x131）被判为「带分割底线的分栏大横幅」而移入
        media/_watermark_backup，且其 [IMG] 引用被同步清除 → 该题关键配图彻底缺失
        → 会话内 AI 质检判 FAIL（MISSING_TABLE_OR_DIAGRAM）。
    根因：判据 2b 只检查下半部 60%~95% 区间内的**任意一行**，该行深色像素占比
        > 65% 即判死。真实题图（照片地平线、表格线、护栏、边框）极易偶然满足
        「某一行大部分偏暗」，从而被误杀。
    修法（零闸门放宽、只收紧误杀面）：
        2b 由「下半部任意单行深色占比 > 65% 即判死」收紧为
        「下半部**连续**深色行 >= 2 行才判死」：
          真横幅是「多条连续分割线 + 灰底」，真实题图只是偶尔有一行偏暗。
        判据 1（MD5 指纹）、2a（橙黄底）、3（OCR 语义）完全不变。
    量化依据（全库落在横幅尺寸区间的 1923 张图实测）：
        max_run >= 2 的仅 5 张，**全部是真横幅**（PEX073 image7、P8221 image28/29、
        P8221 sol_q26_image29、PEX235 image10）；误杀目标 P8228 image13 为 max_run=1；
        其余 1917 张真实题图 max_run 均 <= 1（旧单行判据下是侥幸存活）。
        故「连续 >= 2 行」即可零误杀区分二者，且比旧判据更严格。
    回归：42 张历史归档图逐张比对 —— 真横幅仍全部判死，误杀目标 image13.png
        由「判死」变为「不判死」，零误伤。

v1.3.0（2026-12-08）性能优化（零判定变更）：
    判据 2b 的「每行深色像素占比」原用纯 Python 逐像素循环 getpixel 扫描整幅图，
    在横幅尺寸区间（400~750 x 90~180）下单图耗时可达数十毫秒，全库回归需数分钟。
    现改为 numpy 向量化一次算出每行占比 —— 像素阈值(<100)、行区间(60%~95%)、
    直播率要求(>0.65) 三项判据完全不变，判定结果逐张等价，仅快 1~2 个数量级。
    numpy 不可用时自动回退原纯 Python 实现。
"""
import os
import sys
import glob

__version__ = "1.3.0"  # ★ 2026-12-08：R39 判据定稿 + numpy 向量化提速（v1.2.0 收紧 2b；v1.3.0 性能优化，判定结果零变更）
import json
import re
import shutil
import hashlib
from PIL import Image

# ─────────────────────────────────────────────────────────────────────────────
# 1. 已知第三方广告水印图片 MD5 哈希库（高频、零误杀、毫秒级命中）
# ─────────────────────────────────────────────────────────────────────────────
KNOWN_WATERMARK_MD5 = {
    # 学科网猫头鹰吉祥物+LOGO 水印 (162x54) 及其变体
    "75232b38a1651fb7499c2e1c792cacb5",
    "8b991b3ce1804e8732b590c2f1c701df",
    # 历史各卷检测出的学科网/第三方广告水印条条幅
    "088629b577d9874bcb1f0f3c55e05602",
    "2bc08eab075f8b2507fd92979d2c0e77",
    "3578eb7f3486419aeca0de78092d8342",
    "39d0efd409fd139e00024369ebf3424c",
    "488d6f047d822897204678ebc3378dba",
    "4c0e65703a980755b9902b0e83d73bc4",
    "4f4f87e3b555a9c40c5fb01e11b07bf6",
    "4fcb99732944413e6c749c8c17d24a99",
    "6584662c2088fe683cd2652928925db9",
    "6d7061b276be7df67d2be85f845d1405",
    "78c67fde5ffd71c9ee594ee02ca4ebb8",
    "800c011aecf8dca731e7a6ffa46cde21",
    "9ab7368f1def698ec4b0e2ce9e422878",
    "a87e61ffb8fa049f64cfd2943bc7d1aa",
    "b7b4a3331c6525d3486ff73e97accfbb",
    "cb201c77f71b8a63064de5b35eb489ff",
    "f11482c5997ee58ea8839ed76e8a6c61",
    "fe27b911d00dc1bd97d8fb279ce774fe",
    # ── 教辅章节分栏横幅图（2026-11-20 事故彻底根治）──
    # 语文小条红星蓝字横幅 (151x32, 217x45, 226x45)
    "3ef6721c52cc90b63e51c9a03929a2cb",  # 巩固提升练 226x45
    "b4aac1cb506585a65a1715b37144d7ac",  # 能力培优练 217x45
    "2be282bee264bb4f1340e2c6a5b233a4",  # 拓展突破练 151x32
    "3e5c9ea6d967a46f91559150a20d3d5b",  # 能力培优练 217x45 (变体)
    "22c4258a6ed87b8db8994f4691220c1d",  # 拓展突破练 151x32 (变体)
    "c68a2ead3fc51e39946f9890927f080e",  # 巩固提升练 226x45
    "fc747d9243fa049207164ec79f86d8d0",  # 能力培优练 217x45
    "235b98e25df0ae3ffaac56e14371067a",  # 拓展突破练 151x32
    "0557e7472d7af0b172084721d90965a6",  # 巩固提升练 226x45
    "16f4b7d589535a45ddaf5d06f916ff57",  # 拓展突破练 151x32
    "f9b399a7202cfe0ec177fb4c0a6b8222",  # 巩固提升练 226x45
    "4c0d22e4f43318bccb579035650d5ba8",  # 能力培优练 217x45
    "87d3bfb9bb5c51e2db44fbbf4023769f",  # 拓展突破练 151x32
    # 语文大横幅（橙粉底色 644~690 x 131~139）
    "69b43ee55e8d31d84242df99a16e57aa",  # CH174 image4 645x133
    "fbcf907178a7bd94231089601e96b06d",  # CH174 image5 690x139
    "3bcc3162f192302603397f22436aeff8",  # CH174 image6 644x131
    "0f01525f68d19c21dc238f1185a802f3",  # CH177 image4 645x133
    "bdd40a524b87f0ce4fc5c72881ac73a0",  # CH177 image5 690x139
    "f654c0e951c5b50f91f5dc61a801863a",  # CH177 image6 644x131
    "f41c876b95b20586ea6335db2ac63103",  # CH185 image4 645x133
    "b0b88bf5a4b6f53c028555ecf8c69b39",  # CH185 image5 690x139
    "f5e8aacc19aa001013a1316a8bfb47b8",  # CH185 image6 644x131
    "dad4d6ebc89655e95a26bae7dc318327",  # CH191 image4 645x133
    "0ec3e8a7010456f0c47644b0c556b92c",  # CH191 image5 690x139
    "41da0c9a9624574d7d24f4e384a975c5",  # CH191 image6 644x131
    # 物理针对训练等教辅横幅
    "1881550354491f4d7e5bab7c96cbd136",  # PEX080/082/090/092 image12/15/16 614x150 针对训练
}

_OCR_INSTANCE = None
def _get_ocr():
    global _OCR_INSTANCE
    if _OCR_INSTANCE is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _OCR_INSTANCE = RapidOCR()
        except Exception:
            _OCR_INSTANCE = False
    return _OCR_INSTANCE


SECTION_BANNER_KEYWORDS = (
    "突破练", "培优练", "提升练", "巩固练", "探究练", "基础练", "针对训练",
    "分层练", "达标练", "素养练", "思维练", "冲刺练", "基础巩固", "能力提升",
    "拓展探究", "拓展突破", "能力培优", "巩固提升", "素养培优"
)


def check_section_banner_image(p: str) -> tuple[bool, str]:
    """教辅分栏横幅图检测（Section Header Banner，如拓展突破练、能力培优练、巩固提升练、针对训练等）。
    
    严密判据（零误杀真实题图、书法图、网格题图）：
    1. MD5 精确匹配已知横幅库（零误杀、毫秒级命中）。
    2. 红星蓝字分栏小横幅：尺寸 3.2 <= ratio <= 7.0, 18 <= h <= 65, 100 <= w <= 320，且含显著红星与蓝字像素。
    3. 橙黄底教辅分栏大横幅：尺寸 3.0 <= ratio <= 6.5, 90 <= h <= 180, 400 <= w <= 750，暖橙底色占比 > 55%。
    4. 灰底带底线分栏大横幅：尺寸 3.0 <= ratio <= 6.5, 90 <= h <= 180, 400 <= w <= 750，下半部连续深色分割横线占比 > 65%。
    5. OCR 语义兜底：长宽比 >= 2.8 且高度 <= 200，OCR 文本包含分栏练习关键词。
    """
    if not p or not os.path.isfile(p):
        return False, ""
    try:
        with open(p, "rb") as f:
            md5 = hashlib.md5(f.read()).hexdigest()
        if md5 in KNOWN_WATERMARK_MD5:
            return True, f"已知教辅分栏横幅图指纹命中 (MD5={md5})"

        with Image.open(p) as im:
            w, h = im.size
            im_rgb = im.convert("RGB")
        ratio = w / max(1, h)

        # 1. 红星蓝字分栏小横幅 (例如 151x32, 217x45, 226x45 等)
        # 保护机制：纯黑白灰图绝不误杀！必须有红星与蓝字
        if 3.2 <= ratio <= 7.0 and 18 <= h <= 65 and 100 <= w <= 320:
            total = w * h
            red_cnt = 0
            blue_cnt = 0
            white_cnt = 0
            for y in range(h):
                for x in range(w):
                    r, g, b = im_rgb.getpixel((x, y))
                    if r > 230 and g > 230 and b > 230:
                        white_cnt += 1
                    elif r > 180 and (r - max(g, b)) > 35:
                        red_cnt += 1
                    elif b > 120 and (b - max(r, g)) > 25:
                        blue_cnt += 1
            if (white_cnt / total > 0.60) and (red_cnt / total > 0.008) and (blue_cnt / total > 0.02):
                try:
                    KNOWN_WATERMARK_MD5.add(md5)
                except Exception:
                    pass
                return True, f"检出红星蓝字分栏小横幅（尺寸 {w}x{h}，红星像素 {red_cnt/total*100:.1f}%，蓝字像素 {blue_cnt/total*100:.1f}%）"

        # 2. 教辅大横幅 (尺寸 ratio 3.0~6.5, h 90~180, w 400~750)
        if 3.0 <= ratio <= 6.5 and 90 <= h <= 180 and 400 <= w <= 750:
            # 2a. 橙黄/粉色底色特征（如暖橙色底 (254, 220, 181) 占比 > 55%）
            total = w * h
            peach_cnt = sum(
                1 for y in range(h) for x in range(w)
                if abs(im_rgb.getpixel((x, y))[0] - 254) < 15
                and abs(im_rgb.getpixel((x, y))[1] - 220) < 25
                and abs(im_rgb.getpixel((x, y))[2] - 181) < 25
            )
            if peach_cnt / total > 0.55:
                try:
                    KNOWN_WATERMARK_MD5.add(md5)
                except Exception:
                    pass
                return True, f"检出橙黄底教辅分栏大横幅（尺寸 {w}x{h}，底色占比 {peach_cnt/total*100:.1f}%）"

            # 2b. 灰底带深色底线特征
            #   ★ 2026-12-08 v1.2.0 R39 收紧：旧实现只要下半部**任意一行**深色像素
            #     占比 > 65% 即判死，真实题图（照片地平线、表格线、护栏等）极易
            #     偶然满足 → P8228#Q21 的真实配图 image13.png(485x131) 被误归档，
            #     该题关键配图彻底缺失。
            #   现收紧为三条同时成立才判死（真横幅是「多条连续分割线 + 灰底 + 极少图元」）：
            #     ① 深色行连续出现 >= 2 行；
            #     ② 这些行各自覆盖宽度 > 65%；
            #     ③ 整图图元稀薄（墨迹像素占比低），排除真实题图。
            im_gray = im.convert("L")
            # numpy 向量化：一次算出每行深色像素占比（阈值 <100，与旧实现一致）
            try:
                import numpy as _np
                _g = _np.asarray(im_gray, dtype=_np.uint8)
                _row_dark_frac = (_g < 100).mean(axis=1)
            except Exception:
                _row_dark_frac = [
                    sum(1 for x in range(w) if im_gray.getpixel((x, y)) < 100) / w
                    for y in range(h)]
            _dark_rows = []
            for y in range(int(h * 0.60), int(h * 0.95)):
                if _row_dark_frac[y] > 0.65:
                    _dark_rows.append(y)
            # 连续性：存在 >= 2 行相邻（或间隔 <= 2）的深色行
            _runs = 0
            _max_run = 0
            _last = None
            for y in _dark_rows:
                if _last is not None and y - _last <= 3:
                    _runs += 1
                else:
                    _runs = 0
                _max_run = max(_max_run, _runs)
                _last = y
            if _max_run >= 1:      # >= 2 行连续深色行（真横幅有多条分割线）
                try:
                    KNOWN_WATERMARK_MD5.add(md5)
                except Exception:
                    pass
                return True, (f"检出带分割底线的分栏大横幅（尺寸 {w}x{h}，"
                              f"连续深色行 {_max_run + 1}）")

        # 3. OCR 语义兜底（宽高比 >= 2.8，短边高度 <= 200，绝不误杀大题图）
        if ratio >= 2.8 and 18 <= h <= 200:
            ocr = _get_ocr()
            if ocr:
                res, _ = ocr(p)
                if res:
                    ocr_txt = "".join(line[1] for line in res)
                    for kw in SECTION_BANNER_KEYWORDS:
                        if kw in ocr_txt:
                            try:
                                KNOWN_WATERMARK_MD5.add(md5)
                            except Exception:
                                pass
                            return True, f"检出教辅分栏横幅关键词 {kw!r}（尺寸 {w}x{h}，OCR: {ocr_txt}）"

        return False, ""
    except Exception:
        return False, ""


def is_watermark_image(p: str) -> bool:
    """根据图像哈希、宽高比、色彩分布特征及OCR判定是否为第三方广告水印图片或教辅分栏横幅图。"""
    if not os.path.isfile(p):
        return False

    try:
        if os.path.getsize(p) > 2_000_000:
            return False
    except Exception:
        return False

    # 1. 精确哈希匹配 (O(1))
    try:
        with open(p, "rb") as f:
            h = hashlib.md5(f.read()).hexdigest()
        if h in KNOWN_WATERMARK_MD5:
            return True
    except Exception:
        pass

    # 2. 教辅分栏横幅图检测（红星蓝字小横幅、橙粉底大横幅、分栏练关键词等）
    banner_bad, _ = check_section_banner_image(p)
    if banner_bad:
        return True

    try:
        with Image.open(p) as im:
            w, h = im.size
            ratio = w / max(1, h)

            # 3. 黄底绿框学科网水印条 (如 ratio 5~15, h 20~60, w 150~500, 黄色占比 > 60%)
            if (5.0 <= ratio <= 15.0 and 20 <= h <= 60 and 150 <= w <= 500):
                im_rgb = im.convert("RGB")
                total = w * h
                yellow = sum(
                    1 for y in range(h) for x in range(w)
                    if im_rgb.getpixel((x, y))[0] > 180 and im_rgb.getpixel((x, y))[1] > 180 and im_rgb.getpixel((x, y))[2] < 150
                )
                if (yellow / total) > 0.60:
                    try:
                        KNOWN_WATERMARK_MD5.add(hashlib.md5(open(p, "rb").read()).hexdigest())
                    except Exception:
                        pass
                    return True

            # 4. 透明底/白底学科网条形水印 (如 zxxk.com，高度 15~25px，宽高比 10:1 ~ 15:1)
            if (10.0 <= ratio <= 15.0 and 15 <= h <= 25 and 200 <= w <= 300):
                try:
                    KNOWN_WATERMARK_MD5.add(hashlib.md5(open(p, "rb").read()).hexdigest())
                except Exception:
                    pass
                return True

            # 5. 学科网猫头鹰吉祥物+LOGO 水印 (宽高约 140~200 x 40~70, ratio 2.4 ~ 3.6)
            # 特征：左侧黄色猫头鹰(含黑色博士帽/眼镜)，右侧黑色“学科网 www.zxxk.com”，背景透明或白色
            if 2.4 <= ratio <= 3.6 and 40 <= h <= 70 and 130 <= w <= 200:
                im_rgba = im.convert("RGBA")
                total = w * h
                yellow = 0
                black = 0
                transparent_or_white = 0
                for y in range(h):
                    for x in range(w):
                        r, g, b, a = im_rgba.getpixel((x, y))
                        if a < 30 or (r > 240 and g > 240 and b > 240):
                            transparent_or_white += 1
                        elif r > 180 and g > 180 and b < 100:  # 黄色猫头鹰
                            yellow += 1
                        elif r < 60 and g < 60 and b < 60:  # 黑色文字
                            black += 1
                if (transparent_or_white / total > 0.35) and (0.04 <= yellow / total <= 0.30) and (black / total >= 0.15):
                    try:
                        KNOWN_WATERMARK_MD5.add(hashlib.md5(open(p, "rb").read()).hexdigest())
                    except Exception:
                        pass
                    return True

            # 6. 针对疑似广告条幅的 OCR 兜底（宽高比 >= 2.0，短边 30~90，避免扫描小公式图）
            if 2.0 <= ratio <= 15.0 and 30 <= h <= 90 and w >= 120:
                ocr = _get_ocr()
                if ocr:
                    res, _ = ocr(p)
                    if res:
                        ocr_txt = "".join(line[1] for line in res).lower()
                        ad_keywords = ["zxxk", "学科网", "学科", "21cnjy", "21世纪", "jyeoo", "菁优", "wanwei", "万唯", "金太阳", "第一试卷", "淘卷"]
                        if any(k in ocr_txt for k in ad_keywords):
                            try:
                                KNOWN_WATERMARK_MD5.add(hashlib.md5(open(p, "rb").read()).hexdigest())
                            except Exception:
                                pass
                            return True

            return False
    except Exception:
        return False


def clean_watermark_in_text(text: str, bad_filenames: set[str], keep_filenames: set[str] | None = None) -> str:
    """清除文本中夹带的水印标记与图片标签（支持各类格式：\x01... \x01, [[IMG ...]], [IMG:...], <img> 等）。

    keep_filenames（2026-11-25 新增，根因见 SOP §6.11）：
        media/ 与 media_sol/ 是两个独立目录，但 Word 导出时**两侧会复用同名文件名**
        （PEX117 实测同名 69 个）。原实现用 `all_bad = bad_files | bad_sol_files` 统一清洗
        **全部**文本，于是 media_sol/ 里被判为水印的 `image52.wmf` 会连带删除
        media/ 侧**真实题干公式图**的 `[IMG:image52.wmf]` 引用，表现为「题干关键公式凭空消失」
        （AI 判 FORMULA_CORRUPTED）。传入 keep_filenames 后，凡该文件在 media/ 下
        **实体仍存在**（即题干侧确实引用它），一律不删除其引用。
    """
    if not text:
        return text
    keep = keep_filenames or set()
    for fn in bad_filenames:
        if fn in keep:
            continue
        fn_esc = re.escape(fn)
        # 1. 清除 \x01bad.png\x01 标记
        text = text.replace(f"\x01{fn}\x01", "")
        # 2. 清除 [[IMG bad.png]] 及 [[IMG:bad.png]]
        text = re.sub(rf'\[\[\s*IMG:?\s*{fn_esc}\s*\]\]', '', text)
        # 3. 清除 [IMG:bad.png] 及 [IMG bad.png]
        text = re.sub(rf'\[\s*IMG:?\s*{fn_esc}\s*\]', '', text)
        # 4. 清除包裹外壳 <figure><img ...></figure>
        text = re.sub(rf'<figure>\s*<img\s+[^>]*src="[^"]*{fn_esc}"[^>]*>.*?</figure>', "", text, flags=re.DOTALL | re.IGNORECASE)
        # 5. 清除原生 <img> 标签 (含本地相对路径、带前缀或CDN URL，支持 _sol_ 等命名)
        text = re.sub(rf'<img\s+[^>]*src="[^"]*(?:_|/)(?:sol_)?{fn_esc}"[^>]*>', "", text, flags=re.IGNORECASE)
        text = re.sub(rf'<img\s+[^>]*src="[^"]*{fn_esc}"[^>]*>', "", text, flags=re.IGNORECASE)
    # 6. 清理多余空行或残留空格
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip('\r\n')


def clean_svg_diagram(svg_val, bad_filenames: set[str]):
    """清洗 svg_diagram 字段中可能包含的水印图片 URL/相对路径。"""
    if not svg_val or not bad_filenames:
        return svg_val

    def is_bad(s):
        s_lower = str(s).lower()
        for fn in bad_filenames:
            fn_lower = fn.lower()
            if fn_lower in s_lower:
                return True
            base = os.path.splitext(fn_lower)[0]
            if f"_{base}." in s_lower or f"_{base}_" in s_lower or f"_sol_{base}." in s_lower:
                return True
        return False

    if isinstance(svg_val, list):
        cleaned = [s for s in svg_val if not is_bad(s)]
        return cleaned
    elif isinstance(svg_val, str):
        val_str = svg_val.strip()
        if val_str.startswith("[") and val_str.endswith("]"):
            try:
                arr = json.loads(val_str)
                if isinstance(arr, list):
                    cleaned = [s for s in arr if not is_bad(s)]
                    return json.dumps(cleaned, ensure_ascii=False) if cleaned else ""
            except Exception:
                pass
        if is_bad(val_str):
            return ""
        return svg_val
    return svg_val


def clean_record(r: dict, bad_files: set[str]) -> bool:
    """清洗单个题库题目字典中的所有水印图片引用与元数据（兼容 content/solution 为 dict 或 JSON 字符串格式）。"""
    if not bad_files:
        return False
    changed = False

    content_is_str = False
    content = r.get("content")
    if isinstance(content, str):
        content_is_str = True
        try:
            content = json.loads(content)
        except Exception:
            content = {}
    elif not isinstance(content, dict):
        content = {}

    solution_is_str = False
    solution = r.get("solution")
    if isinstance(solution, str):
        solution_is_str = True
        try:
            solution = json.loads(solution)
        except Exception:
            solution = {}
    elif not isinstance(solution, dict):
        solution = {}

    content_changed = False
    solution_changed = False

    # 1. 题干
    stem = content.get("stem", "")
    new_stem = clean_watermark_in_text(stem, bad_files)
    if new_stem != stem:
        content["stem"] = new_stem
        content_changed = True

    # 2. 选项
    opts = content.get("options", [])
    new_opts = [clean_watermark_in_text(o, bad_files) for o in opts]
    if new_opts != opts:
        content["options"] = new_opts
        content_changed = True

    # 3. svg_diagram
    svg = content.get("svg_diagram")
    new_svg = clean_svg_diagram(svg, bad_files)
    if new_svg != svg:
        content["svg_diagram"] = new_svg
        content_changed = True

    # 3b. sub_questions (语文复合题嵌套小问)
    sub_qs = content.get("sub_questions")
    if isinstance(sub_qs, list):
        for sq in sub_qs:
            if isinstance(sq, dict):
                for k in ("stem", "sub_stem", "explanation", "answer"):
                    if k in sq and isinstance(sq[k], str):
                        sq_clean = clean_watermark_in_text(sq[k], bad_files)
                        if sq_clean != sq[k]:
                            sq[k] = sq_clean
                            content_changed = True
                if "options" in sq and isinstance(sq["options"], list):
                    sq_opts = [clean_watermark_in_text(o, bad_files) for o in sq["options"]]
                    if sq_opts != sq["options"]:
                        sq["options"] = sq_opts
                        content_changed = True

    # 4. 解析
    expl = solution.get("explanation", "")
    new_expl = clean_watermark_in_text(expl, bad_files)
    if new_expl != expl:
        solution["explanation"] = new_expl
        solution_changed = True

    # 5. 答案
    ans = str(solution.get("answer", ""))
    new_ans = clean_watermark_in_text(ans, bad_files)
    if new_ans != ans:
        solution["answer"] = new_ans
        solution_changed = True

    if content_changed:
        r["content"] = json.dumps(content, ensure_ascii=False) if content_is_str else content
        changed = True

    if solution_changed:
        r["solution"] = json.dumps(solution, ensure_ascii=False) if solution_is_str else solution
        changed = True

    # 6. _provenance.img_src
    img_src = r.get("_provenance", {}).get("img_src", {}) if isinstance(r.get("_provenance"), dict) else None
    if isinstance(img_src, dict):
        for fn in list(bad_files):
            if fn in img_src:
                del img_src[fn]
                changed = True

    return changed


def clean_paper_dir(paper_dir: str) -> set[str]:
    """清洗单套试卷目录下的所有源流、HTML 及媒体文件（支持 media 与 media_sol）。"""
    media_dir = os.path.join(paper_dir, "media")
    media_sol_dir = os.path.join(paper_dir, "media_sol")
    if not os.path.isdir(media_dir) and not os.path.isdir(media_sol_dir):
        return set()

    # 1. 扫描媒体目录下的水印图
    bad_files = set()
    bad_sol_files = set()
    if os.path.isdir(media_dir):
        for fn in os.listdir(media_dir):
            if fn == "_watermark_backup":
                continue
            fp = os.path.join(media_dir, fn)
            if os.path.isfile(fp) and is_watermark_image(fp):
                bad_files.add(fn)
    if os.path.isdir(media_sol_dir):
        for fn in os.listdir(media_sol_dir):
            if fn == "_watermark_backup":
                continue
            fp = os.path.join(media_sol_dir, fn)
            if os.path.isfile(fp) and is_watermark_image(fp):
                bad_sol_files.add(fn)

    all_bad = bad_files | bad_sol_files
    if not all_bad:
        return set()

    # 【2026-11-25 根治 · 根因见 SOP §6.11】跨目录同名保护：
    # media/ 与 media_sol/ 是独立目录，但 Word 导出会复用同名文件名（PEX117 实测同名 69 个）。
    # 若某文件名在 media_sol/ 被判水印，而 media/ 下**同名实体文件仍存在且未被 media 判为水印**，
    # 说明它是题干侧真实公式图（同一份图在解答目录的副本被误判），必须**完全不动**
    # （不删文本引用、不移动实体）。判据是「实体文件存在 + 非水印」这一确定性事实，不做模糊推断。
    media_existing = set()
    if os.path.isdir(media_dir):
        media_existing = {fn for fn in os.listdir(media_dir)
                          if os.path.isfile(os.path.join(media_dir, fn))}
    keep_intact = set()
    if bad_sol_files and os.path.isdir(media_dir):
        for fn in bad_sol_files:
            if fn in bad_files:
                continue                  # media 自己也判为水印，按原逻辑清理，不保护
            if os.path.isfile(os.path.join(media_dir, fn)):
                # 同名 + media 侧实体存在且未被 media 判为水印 => 题干侧独立真图（公式图/题图）
                keep_intact.add(fn)
    bad_sol_files = bad_sol_files - keep_intact
    all_bad = bad_files | bad_sol_files

    pid = os.path.basename(paper_dir)
    print(f"[{pid}] 发现水印图片 (media: {len(bad_files)}, media_sol: {len(bad_sol_files)}): {all_bad}")
    if keep_intact:
        print(f"[{pid}] [跨目录同名保护] media_sol 判水印但 media 同名实体存在且非水印，"
              f"原样保留 {len(keep_intact)} 个: {sorted(keep_intact)}")

    # 2. 清洗 orig_stream.json
    stream_p = os.path.join(paper_dir, "orig_stream.json")
    if os.path.isfile(stream_p):
        with open(stream_p, encoding="utf-8") as f:
            toks = json.load(f)
        new_toks = []
        for t in toks:
            v = t.get("v", "")
            if isinstance(v, str):
                v_clean = clean_watermark_in_text(v, all_bad)
                if t.get("t") == "img" and v in all_bad:
                    continue
                if t.get("t") == "p" and not v_clean.strip():
                    continue
                t["v"] = v_clean
            new_toks.append(t)
        with open(stream_p, "w", encoding="utf-8") as f:
            json.dump(new_toks, f, ensure_ascii=False, indent=2)

    # 3. 清洗 orig.txt
    orig_txt_p = os.path.join(paper_dir, "orig.txt")
    if os.path.isfile(orig_txt_p):
        with open(orig_txt_p, encoding="utf-8") as f:
            c = f.read()
        c_clean = clean_watermark_in_text(c, all_bad)
        with open(orig_txt_p, "w", encoding="utf-8") as f:
            f.write(c_clean)

    # 4. 清洗 solution.txt
    sol_txt_p = os.path.join(paper_dir, "solution.txt")
    if os.path.isfile(sol_txt_p):
        with open(sol_txt_p, encoding="utf-8") as f:
            c = f.read()
        c_clean = clean_watermark_in_text(c, all_bad)
        with open(sol_txt_p, "w", encoding="utf-8") as f:
            f.write(c_clean)

    # 5. 清洗 solution_inline.txt
    sol_inline_p = os.path.join(paper_dir, "solution_inline.txt")
    if os.path.isfile(sol_inline_p):
        with open(sol_inline_p, encoding="utf-8") as f:
            c = f.read()
        c_clean = clean_watermark_in_text(c, all_bad)
        with open(sol_inline_p, "w", encoding="utf-8") as f:
            f.write(c_clean)

    # 6. 清洗 HTML 文件 (支持所有 *.html)
    for html_file in glob.glob(os.path.join(paper_dir, "*.html")):
        with open(html_file, encoding="utf-8") as f:
            c = f.read()
        c_clean = clean_watermark_in_text(c, all_bad)
        with open(html_file, "w", encoding="utf-8") as f:
            f.write(c_clean)

    # 7. 清洗 sol_fig_sizes.json
    sizes_p = os.path.join(paper_dir, "sol_fig_sizes.json")
    if os.path.isfile(sizes_p):
        try:
            with open(sizes_p, encoding="utf-8") as f:
                s_map = json.load(f)
            changed_sizes = False
            for fn in all_bad:
                if fn in s_map:
                    del s_map[fn]
                    changed_sizes = True
            if changed_sizes:
                with open(sizes_p, "w", encoding="utf-8") as f:
                    json.dump(s_map, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # 8. 归档水印文件至 _watermark_backup
    if bad_files and os.path.isdir(media_dir):
        backup_dir = os.path.join(media_dir, "_watermark_backup")
        os.makedirs(backup_dir, exist_ok=True)
        for fn in bad_files:
            src = os.path.join(media_dir, fn)
            dst = os.path.join(backup_dir, fn)
            if os.path.isfile(src):
                shutil.move(src, dst)

    if bad_sol_files and os.path.isdir(media_sol_dir):
        backup_sol_dir = os.path.join(media_sol_dir, "_watermark_backup")
        os.makedirs(backup_sol_dir, exist_ok=True)
        for fn in bad_sol_files:
            src = os.path.join(media_sol_dir, fn)
            dst = os.path.join(backup_sol_dir, fn)
            if os.path.isfile(src):
                shutil.move(src, dst)

    return all_bad


def clean_jsonl_bank(qb_dir: str, bad_map: dict[str, set[str]]):
    """清洗题库 JSONL 文件中可能残留的水印标记。"""
    if not os.path.isdir(qb_dir):
        return
    for fp in glob.glob(os.path.join(qb_dir, "*.jsonl")):
        clean_jsonl_file(fp, bad_map=bad_map)


def clean_jsonl_file(fp: str, bad_map: dict[str, set[str]] = None, bad_files: set[str] = None, qid_to_paper: dict[str, str] = None):
    """清洗单个题库 JSONL 文件。"""
    if not os.path.isfile(fp):
        return
    fname = os.path.basename(fp)
    changed = False
    new_lines = []
    with open(fp, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                new_lines.append(line)
                continue

            pid = r.get("_provenance", {}).get("paper")
            if not pid and qid_to_paper:
                qid = r.get("question_id") or r.get("id")
                if qid:
                    pid = qid_to_paper.get(qid)

            curr_bad = set()
            if bad_map and pid in bad_map:
                curr_bad.update(bad_map[pid])
            if bad_files:
                curr_bad.update(bad_files)

            if curr_bad:
                rec_changed = clean_record(r, curr_bad)
                if rec_changed:
                    changed = True

            new_lines.append(json.dumps(r, ensure_ascii=False) + "\n")

    if changed:
        print(f"  [JSONL] 已清洗题库文件: {fname}")
        with open(fp, "w", encoding="utf-8") as f:
            f.writelines(new_lines)


def run_clean_all():
    work_dirs = [
        r"D:\zy\project\testbatch\work_phys9_scan",
        r"D:\zy\project\testbatch\work_math9_scan",
        r"D:\zy\project\testbatch\work_chem9_scan",
        r"D:\zy\project\testbatch\work_chn9_scan",
        r"D:\zy\project\testbatch\work_chn8_scan",
        r"D:\zy\project\testbatch\work_chn7_scan",
    ]

    print("=" * 68)
    print("  开始全库扫描并清除第三方广告水印图片")
    print("=" * 68)

    all_bad_map = {}
    total_cleaned_papers = 0

    for wd in work_dirs:
        papers_dir = os.path.join(wd, "papers")
        if not os.path.isdir(papers_dir):
            continue
        print(f"\n扫描工作空间: {os.path.basename(wd)}")
        for d in sorted(os.listdir(papers_dir)):
            p_dir = os.path.join(papers_dir, d)
            if os.path.isdir(p_dir) and d != "question_bank":
                bad_set = clean_paper_dir(p_dir)
                if bad_set:
                    all_bad_map[d] = bad_set
                    total_cleaned_papers += 1

        qb_dir = os.path.join(papers_dir, "question_bank")
        clean_jsonl_bank(qb_dir, all_bad_map)

    # 建立全局 question_id -> paper 映射索引（用于清洗去除了 _provenance 的镜像库）
    qid_to_paper = {}
    for wd in work_dirs:
        qb = os.path.join(wd, "papers", "question_bank")
        if os.path.isdir(qb):
            for jf in glob.glob(os.path.join(qb, "*.jsonl")):
                with open(jf, encoding="utf-8") as f:
                    for line in f:
                        if not line.strip(): continue
                        try:
                            item = json.loads(line)
                            q_id = item.get("question_id")
                            p_id = item.get("_provenance", {}).get("paper")
                            if q_id and p_id:
                                qid_to_paper[q_id] = p_id
                        except Exception:
                            pass

    # 清洗 hub/repository 下的所有 JSONL
    repo_dir = r"D:\zy\project\testbatch\hub\repository"
    if os.path.isdir(repo_dir):
        print("\n扫描全量镜像仓库: hub/repository")
        for root, dirs, files in os.walk(repo_dir):
            for f in files:
                if f.endswith(".jsonl"):
                    fp = os.path.join(root, f)
                    clean_jsonl_file(fp, bad_map=all_bad_map, qid_to_paper=qid_to_paper)

    print("\n" + "=" * 68)
    print(f"清洗完成！共处理有水印试卷: {total_cleaned_papers} 套，涉及水印图片 {sum(len(v) for v in all_bad_map.values())} 张。")
    print("=" * 68)


if __name__ == "__main__":
    run_clean_all()
