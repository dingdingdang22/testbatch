# -*- coding: utf-8 -*-
"""
题库图文处理与广告过滤模块 (Ad Filter & Text-Image Associator)
--------------------------------------------------------------
入口函数规范：
1. process_html_content(html_content, base_media_dir)
   - 作用：清洗生成的 HTML 预览页，剥除广告图片的 <figure> 外壳及相关引流文本。
   - 输入：原 HTML 字符串, 图片资源的基准目录。
   - 返回：(cleaned_html_string, removed_ads_count)

2. process_jsonl_content(raw_html_text, base_media_dir)
   - 作用：清洗 JSONL 题干/解析文本，提取有效图片并在 JSON 结构中建立 "assets" 关联。
   - 输入：原富文本（含 img 标签）, 图片资源的基准目录。
   - 返回：(cleaned_text, assets_list, removed_ads_count)

健壮性设计：
- 异常捕获：使用 try-except 包装 Pillow 图像读取，防止文件损坏导致奔溃。
- 支持相对/绝对路径解析机制。

════════════════════════════════════════════════════════════════════════
图片判据的重大修订（2026-10-06，全量 72 卷回归后推翻旧结论）
════════════════════════════════════════════════════════════════════════
【旧判据】近正方形 + 宽>100 + 体积>4KB → 判广告（本意是拦二维码/机构印章）。
           实测 M002 时曾把 image57.png(145×139) 当成「圆形水印印章」并放宽比例到
           ratio∈[0.90,1.10] 来「覆盖」它。

【真相】逐张开图核对后确认，那条判据的命中项**全是题图**：
        · M002 image57.png(145×139) —— Q21 的**扇形统计图**（篮球25%/排球10%/…），不是印章；
        · M002 image16.jpeg(134×132) —— Q5「中心对称图形」的选项 C（风车状图形）；
        · M002 image59.png(1152×1074)、image98.png(2304×2310) —— Q22 方格纸作图题的题图；
        · M082 image4.png(945×945)、M076 image1.png(1103×1070) —— 标准几何题图。

【误杀规模】全量扫描 72 卷，该判据命中 **454 张**，抽样开图后无一为广告。
            近正方形的统计图/几何图/方格纸在数学卷里极常见，而
            「风车形题图」与二维码在长宽比、墨迹占比、彩色占比上**完全无法区分**
            （实测两者 ink 均为 43.7%）。
            误杀题图的代价（题目直接不可作答）远大于漏掉一个水印（水印无害）。
        ⇒ 该判据**整体废除**。

【保留判据】彩色极扁长条 Banner —— 学科网「ZXXK.COM 版权所有」条。
            实测全体命中项里，彩色占比呈现两簇：彩色 ~93~100%（11 张，全是该 banner）
            与彩色 0~15%（79 张，全是黑白公式/细图）。用 0.35 切分，分离干净。
            ⇒ 判据 = ratio > 6.0 且 h < 50 且 彩色像素占比 ≥ 0.35。
"""

import re
import os
import logging
from PIL import Image

# 初始化日志
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)


class AdFilterConfig:
    # 强制清理的文本黑名单（正则）
    AD_TEXT_PATTERNS = [
        r"老师，您好！感谢您下载使用.*?",
        r"关注微信公众号.*?",
        r"扫码获取.*?",
        r"更多资料请加群.*?",
        r"未经授权.*?不得转载.*?",
        r"学科网\(www\.zxxk\.com\).*?",
        r"\[?\s*来源\s*:[^\]\r\n]{1,60}\]?",
        r"\[来源:[^\]\r\n]*",
        r"Z[·•\.\-_&§#\+,\*\s]*xx[·•\.\-_&§#\+,\*\s]*k(?:\.[a-zA-Z]+)?",
        r"学[·•\.\-_&§#\+,\*\s|]*科[·•\.\-_&§#\+,\*\s|]*网(?:[·•\.\-_&§#\+,\*\s|]*[A-Za-z]+)?",
        r"学科网(?:\([^\)]*\))?",
        r"21世纪教育网(?:版权所有)?",
        r"(?:淘卷网|第一试卷网|金太阳教育|万唯中考|天星教育|百度文库|菁优网)(?:版权所有)?",
    ]

    # ★ 唯一的图片判据：彩色极扁长条 Banner 水印
    BANNER_RATIO_MIN = 6.0        # 宽高比下限
    BANNER_MAX_HEIGHT = 50        # 高度上限（像素）
    BANNER_MIN_COLORFUL = 0.35    # 彩色像素占比下限（黑白细条不判）


def get_image_dimensions(image_path):
    """安全读取图片尺寸，捕获 IOError 等损坏异常"""
    try:
        with Image.open(image_path) as img:
            return img.size
    except Exception as e:
        logger.warning(f"无法读取图片 {image_path}: {str(e)}")
        return None, None


def get_colorful_ratio(image_path, max_px=200000):
    """彩色像素占比：max(R,G,B) - min(R,G,B) > 28 即视作彩色。

    降采样到 max_px 以内以控制开销（本判据只在「极扁长条」上触发，调用量极小）。
    读取失败返回 None（调用方应据此放行，宁可漏拦也不误杀）。
    """
    try:
        with Image.open(image_path) as img:
            im = img.convert("RGB")
            w, h = im.size
            if w * h > max_px:
                r = (max_px / float(w * h)) ** 0.5
                im = im.resize((max(1, int(w * r)), max(1, int(h * r))), Image.LANCZOS)
            data = im.tobytes()
    except Exception as e:
        logger.warning(f"无法分析图片色彩 {image_path}: {str(e)}")
        return None

    n = len(data) // 3
    if not n:
        return None
    colored = 0
    for i in range(0, len(data), 3):
        a, b, c = data[i], data[i + 1], data[i + 2]
        if max(a, b, c) - min(a, b, c) > 28:
            colored += 1
    return colored / float(n)


def is_ad_image(image_path):
    """拦截各类第三方广告水印图片（彩色极扁长条 Banner、学科网猫头鹰LOGO等）。

    ⚠️ 已废弃「近正方形二维码/印章」判据 —— 它在 72 卷里误杀 454 张题图，
       详见本模块顶部修订说明。不要仅用长宽比近 1 来判广告。
    """
    if not os.path.exists(image_path):
        return False

    try:
        try:
            from .strip_watermark_images import is_watermark_image
        except ImportError:
            from strip_watermark_images import is_watermark_image
        if is_watermark_image(image_path):
            return True
    except Exception:
        pass

    w, h = get_image_dimensions(image_path)
    if not (w and h):
        return False

    ratio = w / float(h)
    if ratio > AdFilterConfig.BANNER_RATIO_MIN and h < AdFilterConfig.BANNER_MAX_HEIGHT:
        cr = get_colorful_ratio(image_path)
        if cr is not None and cr >= AdFilterConfig.BANNER_MIN_COLORFUL:
            return True
    return False


def clean_ad_text(text):
    """清理字符串中的流氓广告语"""
    if not text:
        return text
    for pattern in AdFilterConfig.AD_TEXT_PATTERNS:
        text = re.sub(pattern, "", text, flags=re.IGNORECASE)
    return text.strip()


def process_html_content(html_content, base_media_dir):
    """
    前置依赖：HTML 已经生成并准备写盘
    后置操作：直接将清理后的内容写入 .html 文件
    """
    if not html_content:
        return html_content, 0

    img_pattern = re.compile(r'<img[^>]+src=["\']([^"\']+)["\'][^>]*>')
    ads_removed = 0

    def img_replacer(match):
        nonlocal ads_removed
        src = match.group(1)
        abs_path = os.path.join(base_media_dir, src) if not os.path.isabs(src) else src
        if is_ad_image(abs_path):
            ads_removed += 1
            logger.info(f"HTML Cleaner: Intercepted Ad image -> {src}")
            return "<!-- AD_REMOVED -->"
        return match.group(0)

    cleaned = img_pattern.sub(img_replacer, html_content)

    # 彻底抹除包装外壳 <figure>
    figure_pattern = re.compile(r'<figure>\s*<!-- AD_REMOVED -->\s*(<figcaption>.*?</figcaption>)?\s*</figure>', re.IGNORECASE)
    cleaned = figure_pattern.sub("", cleaned)
    cleaned = cleaned.replace("<!-- AD_REMOVED -->", "")

    # 文本层清理
    cleaned = clean_ad_text(cleaned)
    return cleaned, ads_removed


def process_jsonl_content(raw_html_text, base_media_dir):
    """
    前置依赖：题干与解析已被抽取，富文本中的 <img src="..."> 完好
    后置操作：将返回的 assets 附加到 JSONL 的 item['content']['assets'] 中
    """
    if not raw_html_text:
        return raw_html_text, [], 0

    img_pattern = re.compile(r'<img[^>]+src=["\']([^"\']+)["\'][^>]*>')

    valid_images = []
    removed_ads = 0

    for match in img_pattern.finditer(raw_html_text):
        src = match.group(1)
        abs_path = os.path.join(base_media_dir, src) if not os.path.isabs(src) else src
        if is_ad_image(abs_path):
            removed_ads += 1
            logger.info(f"JSONL Cleaner: Intercepted Ad image -> {src}")
        else:
            valid_images.append(src)

    # 清理全部原生标签与广告词
    pure_text = img_pattern.sub("", raw_html_text)
    pure_text = clean_ad_text(pure_text)

    # 图文自动关联 (锚点解析)
    ref_pattern = re.compile(r'((?:如|见)\s*[上下左右]?\s*图\s*[(（]?\s*[0-9a-zA-Z-]*\s*[)）]?\s*(?:所示)?)')

    html_parts = []
    assets = []
    last_end = 0
    img_idx = 0

    for match in ref_pattern.finditer(pure_text):
        anchor_text = match.group(1)
        start, end = match.start(), match.end()

        html_parts.append(pure_text[last_end:end])

        # 将文本引用与图片精准映射
        if img_idx < len(valid_images):
            src = valid_images[img_idx]
            html_parts.append(f'<img src="{src}" alt="{anchor_text}" class="q-figure inline-mapped" />')
            assets.append({
                "anchor": anchor_text,
                "url": src,
                "position": "inline"
            })
            img_idx += 1

        last_end = end

    html_parts.append(pure_text[last_end:])

    # 异常边界处理：对于没有明确“如图”引用的图片，作为补充配图追加于末尾
    while img_idx < len(valid_images):
        src = valid_images[img_idx]
        html_parts.append(f'<div class="trailing-figures"><img src="{src}" class="q-figure trailing" /></div>')
        assets.append({
            "anchor": "EOF",
            "url": src,
            "position": "trailing"
        })
        img_idx += 1

    return "".join(html_parts), assets, removed_ads
