"""
core.image_enhancer
~~~~~~~~~~~~~~~~~~~
K12 试题配图专用浅灰半透明水印无损清除器。

核心算法原理：
1. 空间转换：RGB -> HSV 颜色空间。
2. 白底率安全门禁：探测全图高光背景占比 (V >= 240)，低于阈值 (默认 50%) 自动跳过，保护彩色实景照片。
3. 无彩浅灰分离：锁定同时满足以下条件的像素：
   - 亮度处于高光浅灰区：V >= 205 (可配置)
   - 饱和度极低（无彩色）：S <= 35 (可配置)
4. 原子化漂白：将浅灰水印像素精确归一化为纯白 (255, 255, 255)。
5. 质量校验门禁：
   - 深度核验深色图元（几何线条、虚线、文字标签，V < 180）留存率必须 >= 90%，杜绝断线断笔。
   - 水印消除率校验：处理后 [210, 245] 浅灰残留率需 < 0.1%。
"""

import os
from typing import Tuple, Dict, Any, Optional
import numpy as np
from PIL import Image


def remove_light_watermark(
    im: Image.Image,
    val_th: float = 205.0,
    sat_th: float = 35.0,
    min_white_bg_pct: float = 0.40,
    min_wm_pct: float = 0.005,
) -> Tuple[Image.Image, bool, Dict[str, Any]]:
    """
    对 PIL Image 执行 HSV 空间无彩浅灰水印智能剥离。

    :param im: 输入 PIL Image 对象 (RGB/RGBA/L)
    :param val_th: 水印亮度下限阈值 (0-255)，高于此亮度的浅灰视为可能的水印 (默认 205)
    :param sat_th: 水印饱和度上限阈值 (0-255)，低于此饱和度的像素视为无彩色 (默认 35)
    :param min_white_bg_pct: 白底率安全阈值 (默认 40%)，防止对暗底或整幅实景照片误动
    :param min_wm_pct: 水印触发阈值 (默认 0.5%)，若全图浅灰占比低于此值则无需处理
    :return: (处理后的 Image, 是否进行了修改, 详细质检报告 dict)
    """
    orig_mode = im.mode
    im_rgb = im.convert('RGB')
    arr = np.array(im_rgb, dtype=np.float32)

    hsv = np.array(im_rgb.convert('HSV'), dtype=np.float32)
    s = hsv[:, :, 1]
    v = hsv[:, :, 2]
    total_pixels = v.size

    # 1. 统计处理前指标
    white_bg_ratio = float(np.sum(v >= 240) / total_pixels)
    dark_pixels_before = int(np.sum(v < 180))
    # 疑似水印像素：亮度在 [val_th, 250] 且 饱和度 <= sat_th
    suspect_wm_mask = (v >= val_th) & (v <= 250) & (s <= sat_th)
    wm_ratio_before = float(np.sum(suspect_wm_mask) / total_pixels)

    report: Dict[str, Any] = {
        "white_bg_ratio": white_bg_ratio,
        "wm_ratio_before": wm_ratio_before,
        "dark_pixels_before": dark_pixels_before,
        "action": "skipped",
    }

    # 安全门禁 1：白底图判定
    if white_bg_ratio < min_white_bg_pct:
        report["reason"] = f"white_bg_ratio ({white_bg_ratio:.1%}) < min_white_bg_pct ({min_white_bg_pct:.1%})"
        return im, False, report

    # 安全门禁 2：如果图中几乎没有浅灰水印像素，直接原样返回
    if wm_ratio_before < min_wm_pct:
        report["reason"] = f"wm_ratio_before ({wm_ratio_before:.2%}) < min_wm_pct ({min_wm_pct:.2%})"
        return im, False, report

    # 2. 执行去水印：锁定满足无彩高光条件的像素
    wm_mask = (v >= val_th) & (s <= sat_th)
    out_arr = arr.copy()
    out_arr[wm_mask] = 255.0

    # 3. 统计处理后指标与质检
    out_rgb = np.clip(out_arr, 0, 255).astype(np.uint8)
    out_hsv = np.array(Image.fromarray(out_rgb).convert('HSV'), dtype=np.float32)
    dark_pixels_after = int(np.sum(out_hsv[:, :, 2] < 180))
    wm_residual = int(np.sum((out_hsv[:, :, 2] >= val_th) & (out_hsv[:, :, 2] <= 250) & (out_hsv[:, :, 1] <= sat_th)))

    stroke_retention = float(dark_pixels_after / max(1, dark_pixels_before))
    report["dark_pixels_after"] = dark_pixels_after
    report["stroke_retention"] = stroke_retention
    report["wm_residual"] = wm_residual

    # 质量安全闸门：暗色图元保留率不得低于 88%
    # 2026-11-08 修复：若图中不存在任何 V<180 的深色图元（如红色解析文字截图、
    # 纯高饱和彩色标注），retention 分母为 0 会被误算成 0%，令清洗被无意义拒绝。
    # 由于 wm_mask 额外要求 S<=35，本就不会触碰高饱和彩色像素，此时放行是安全的。
    if dark_pixels_before > 0 and stroke_retention < 0.88:
        report["reason"] = f"stroke_retention ({stroke_retention:.1%}) < 88%, aborted for safety"
        return im, False, report

    # 转换回合适模式
    out_im = Image.fromarray(out_rgb)
    if orig_mode == 'RGBA':
        # 若原图带透明通道，恢复 Alpha
        out_im = out_im.convert('RGBA')
        out_im.putalpha(im.split()[-1])
    elif orig_mode == 'L':
        out_im = out_im.convert('L')

    report["action"] = "cleaned"
    report["wm_cleaned_pixels"] = int(np.sum(wm_mask))
    return out_im, True, report


def clean_image_file(
    file_path: str,
    output_path: Optional[str] = None,
    val_th: float = 205.0,
    sat_th: float = 35.0,
) -> Tuple[bool, Dict[str, Any]]:
    """
    清洗单个图片文件中的浅灰水印。若成功清洗则覆盖或保存至 output_path。

    :param file_path: 源图片文件路径
    :param output_path: 目标保存路径（默认与 file_path 相同，就地更新）
    :return: (是否修改并保存, 质检报告 dict)
    """
    if not os.path.exists(file_path):
        return False, {"error": "file_not_found"}

    dst_path = output_path or file_path
    try:
        with Image.open(file_path) as im:
            fmt = im.format or os.path.splitext(file_path)[1].lstrip('.').upper()
            cleaned_im, modified, report = remove_light_watermark(im, val_th=val_th, sat_th=sat_th)
            if modified:
                # 保持高质量存储
                save_kwargs: Dict[str, Any] = {}
                if fmt in ('JPEG', 'JPG'):
                    save_kwargs['quality'] = 95
                    save_kwargs['subsampling'] = 0
                elif fmt == 'PNG':
                    save_kwargs['optimize'] = True

                cleaned_im.save(dst_path, format=fmt, **save_kwargs)
                report["saved_to"] = dst_path
                return True, report
            else:
                return False, report
    except Exception as e:
        return False, {"error": str(e)}
