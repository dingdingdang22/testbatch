# -*- coding: utf-8 -*-
"""punct_fragment_classifier.py — 纯标点碎片图识别器（三重闸门）

背景（2026-11-09 化学 Q_CHEM9_0F7507B449 版面错乱事故）：
  MathType 把「（」「）」等纯标点单独导出成矢量图（WMF），转码成 PNG 后
  只剩一张 36×68 的窄条碎片。语义上它是**文字标点**，却以图片形态入题。
  前端把这类图当成"独立大图"后，会按 max-height:28rem 放大到近 450px 高，
  在题干中间凭空竖出两个巨大括号，把文字拦腰截断。

═════════════════════════════════════════════════════════════════════════════
★ 三重闸门（任一不过即判为「非标点碎片」，绝不误还原）
═════════════════════════════════════════════════════════════════════════════
  闸门 1｜厂商闸门（决定性）：只看源 WMF 的编辑器厂商标记。
      MathType 导出的公式对象，段内含 "Apps-QBMA"；
      老版 Design Science Equation Editor 导出的含 "Design Science, Inc."。
      ★ 真·纯标点括号必然是 MathType 手工插入的单字符公式；
        而外形酷似括号的抛物线曲线碎片全部来自 DesignScience。
        （实测 C019 真括号 = MathType；M095 抛物线 = DesignScience）
  闸门 2｜几何闸门：填充率 < 0.40（细笔画）且高宽比 > 2.0（细长）。
      实心小圆块（fill ≥ 0.40）在几何上无法与「间隔号 ·」「小数点 .」区分，
      一律不自动还原（只做护栏补齐修版面，不动语义）。
  闸门 3｜形状匹配：多字体多字号的灰度互相关 + IoU 双指标，
      且最佳与次佳拉开差距，避免「（」与「）」互相误判（另有开口方向几何验证）。

用法：
  from punct_fragment_classifier import classify_fragment
  print(classify_fragment('D:/.../image35.png'))   # → ('（', 0.94)
"""
import os
from typing import Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# 候选标点：中文全角优先（试卷排版常态），其次半角
CANDIDATES = (
    "（", "）", "，", "。", "、", "：", "；", "？", "！", "《", "》", "“", "”", "‘", "’",
    "(", ")", ",", ".", ":", ";", "?", "!",
)

# 候选字体（Windows 自带，覆盖试卷常见字形）
FONTS = (
    r"C:\Windows\Fonts\times.ttf",
    r"C:\Windows\Fonts\timesbd.ttf",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\arial.ttf",
)

NORM = 48           # 归一化画布边长
FRAG_MAX_W = 60     # 碎片图物理宽度上限
FRAG_MAX_H = 100    # 碎片图物理高度上限
FRAG_MAX_INK = 0.15 # 墨迹占比上限
NCC_OK = 0.72       # 归一化互相关下限
IOU_OK = 0.55       # 二值 IoU 下限
MARGIN_OK = 0.05    # 最佳与次佳差距下限
AR_TOL = 0.55       # 高宽比一致性容差（ln 尺度，≈1.7 倍）
FILL_TOL = 0.30     # 填充率一致性容差

# ★ 自动还原的形状白名单闸门：
#   只还原「细笔画」型括号（（）()）——填充率 < 0.40 且高宽比 > 2.0。
#   实心小圆块（fill ≥ 0.40）在几何上无法与「间隔号 ·」「小数点 .」「顿号 、」
#   区分（同一形状、不同语义），误还原会破坏语义，故一律不自动处理。
#   这类实心碎片只做护栏补齐（修版面），不做字符还原（保语义）。
AUTO_RESTORE_MAX_FILL = 0.40
AUTO_RESTORE_MIN_AR = 2.0
# 仅这些字符允许自动还原（括号族）
AUTO_RESTORE_CHARS = ("(", ")", "（", "）")

# ★ 厂商闸门：只有 MathType 导出的公式对象才可能是「手工插入的纯标点」，
#   Design Science Equation Editor 导出的都是数学图形/曲线，绝不还原。
VENDOR_MATHTYPE = "MathType"
VENDOR_DESIGNSCIENCE = "DesignScience"

# 括号类候选（需要额外做左右开口几何交叉验证）
BRACKETS = {"(", ")", "（", "）", "[", "]", "【", "】"}


def _bbox_mask(gray: np.ndarray) -> Optional[np.ndarray]:
    """灰度数组 → 裁到墨迹 bbox 的二值掩膜"""
    ink = gray < 140
    ys, xs = np.where(ink)
    if len(xs) == 0:
        return None
    return ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def _norm_gray(mask: np.ndarray) -> np.ndarray:
    """把二值掩膜缩放到 NORM×NORM（保持长宽比、居中、留 6px 边）并转灰度"""
    h, w = mask.shape
    canvas = np.full((NORM, NORM), 255, dtype=np.uint8)
    scale = min((NORM - 6) / w, (NORM - 6) / h)
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    img = Image.fromarray((mask * 255).astype(np.uint8)).resize((nw, nh), Image.LANCZOS)
    arr = np.array(img)
    x0, y0 = (NORM - nw) // 2, (NORM - nh) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = 255 - arr  # 墨迹为暗
    return canvas


def _ncc(a: np.ndarray, b: np.ndarray) -> float:
    """零均值归一化互相关"""
    av = a.astype(np.float64).ravel()
    bv = b.astype(np.float64).ravel()
    av -= av.mean()
    bv -= bv.mean()
    denom = np.sqrt((av * av).sum()) * np.sqrt((bv * bv).sum())
    return float((av * bv).sum() / denom) if denom else 0.0


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    inter = np.logical_and(a, b).sum()
    union = np.logical_or(a, b).sum()
    return float(inter) / float(union) if union else 0.0


def _shape_features(mask: np.ndarray):
    """从二值掩膜提取形状特征：(高宽比, 填充率)。

    ★ 这两个特征是区分「真标点」与「误判的实心小图块」的关键：
      真括号：  高宽比 ≈ 3.3（细长弧线），填充率 ≈ 0.26（笔画细）
      实心圆点/短杠：高宽比 ≈ 0.8~1.2，填充率 ≈ 0.7~0.87（实心块）
    """
    h, w = mask.shape
    ink = mask
    fill = float(ink.sum()) / float(max(w * h, 1))
    return h / float(max(w, 1)), fill


def _render_candidates():
    """预渲染候选标点，归一化掩膜 + 形状特征。"""
    cache = getattr(_render_candidates, "_cache", None)
    if cache is not None:
        return cache
    cache = {}
    for ch in CANDIDATES:
        for fp in FONTS:
            if not os.path.exists(fp):
                continue
            try:
                font = ImageFont.truetype(fp, 44)
            except Exception:
                continue
            img = Image.new("L", (88, 88), 255)
            ImageDraw.Draw(img).text((44, 44), ch, font=font, fill=0, anchor="mm")
            m = _bbox_mask(np.array(img))
            if m is None:
                continue
            ar, fill = _shape_features(m)
            cache.setdefault(ch, []).append((_norm_gray(m), ar, fill))
    _render_candidates._cache = cache
    return cache


def _opening_direction(mask: np.ndarray) -> float:
    """括号开口方向：返回 [-1, 1]。
    左括号「(」的中段墨迹偏左 → 负值；右括号「)」中段墨迹偏右 → 正值。"""
    h, w = mask.shape
    mid = mask[h // 3: 2 * h // 3 + 1, :]
    ys, xs = np.where(mid)
    if len(xs) == 0:
        return 0.0
    # 用整幅 bbox 中心为基准，比较中段墨迹重心偏移
    centroid = xs.mean() - (w - 1) / 2.0
    scale = max(w, 1) / 2.0
    return float(np.clip(centroid / scale, -1.0, 1.0))


def detect_vendor(png_path: str) -> Optional[str]:
    """从 PNG 同名 WMF/EMF 源文件判定公式编辑器厂商。

    ★ 决定性闸门：MathType 手工插入的「纯标点公式」段内含 "Apps-QBMA"；
      老版 Design Science Equation Editor 导出的（数学图形/曲线）含
      "Design Science, Inc."。两者在字节层面完全可分（实测 C019 真括号 vs
      M095 抛物线碎片即以此区分）。
    返回 'MathType' / 'DesignScience' / None（无源矢量文件或无法判定）。
    """
    base = os.path.splitext(png_path)[0]
    for ext in (".wmf", ".emf"):
        raw = base + ext
        if not os.path.exists(raw):
            continue
        try:
            with open(raw, "rb") as f:
                blob = f.read()
        except OSError:
            continue
        if b"Apps-QBMA" in blob:
            return VENDOR_MATHTYPE
        # ★ 顺序至关重要：Design Science 判据必须优先于 "MathType" 字样。
        #   老版 Equation Editor 的 WMF 里也会出现 "MathType" 字符串（字体/类名残留），
        #   但真正的厂商标识是 "Design Science, Inc."。
        #   （实测 M095 抛物线碎片：MathType@100 但 Design Science@278）
        if b"Design Science" in blob:
            return VENDOR_DESIGNSCIENCE
        if b"MathType" in blob:
            return VENDOR_MATHTYPE
        return None
    return None


def classify_fragment(fp: str, allow_solid: bool = False) -> Tuple[Optional[str], float]:
    """判断图片是否为纯标点碎片。

    返回 (标点字符, 综合置信度)；非标点碎片返回 (None, 最高分)。

    allow_solid=False（默认，安全模式）：只认「细笔画」型括号（fill<0.40、高宽比>2.0），
      且源矢量文件必须出自 MathType。实心小圆块（fill ≥ 0.40）一律不认——
      它们可能是间隔号/小数点/项目符号，误还原会破坏语义。
    """
    # 闸门 1：厂商闸门（决定性）
    vendor = detect_vendor(fp)
    if not allow_solid and vendor != VENDOR_MATHTYPE:
        return None, 0.0

    try:
        with Image.open(fp) as im:
            w, h = im.size
            if w > FRAG_MAX_W or h > FRAG_MAX_H:
                return None, 0.0
            gray = np.array(im.convert("L"))
    except Exception:
        return None, 0.0

    if float((gray < 140).mean()) >= FRAG_MAX_INK:
        return None, 0.0

    mask = _bbox_mask(gray)
    if mask is None:
        return None, 0.0
    target_gray = _norm_gray(mask)
    target_bin = target_gray < 140
    tgt_ar, tgt_fill = _shape_features(mask)

    # 安全模式：实心块不自动还原
    if not allow_solid and tgt_fill >= AUTO_RESTORE_MAX_FILL:
        return None, 0.0
    # 安全模式：只认细长括号型（高宽比 > 2.0）
    if not allow_solid and tgt_ar < AUTO_RESTORE_MIN_AR:
        return None, 0.0

    scores = []
    for ch, entries in _render_candidates().items():
        best = 0.0
        for tm, tm_ar, tm_fill in entries:
            # 几何一致性闸门：候选字形的形状特征必须与碎片图同族，
            # 否则「实心小圆块」会被误判成「句点」之类的标点。
            if abs(np.log(tgt_ar / max(tm_ar, 1e-6))) > AR_TOL:
                continue
            if abs(tgt_fill - tm_fill) > FILL_TOL:
                continue
            s = 0.5 * _ncc(target_gray, tm) + 0.5 * _iou(target_bin, tm < 140)
            if s > best:
                best = s
        if best > 0:
            scores.append((best, ch))
    if not scores:
        return None, 0.0

    scores.sort(reverse=True)
    best_score, best_ch = scores[0]
    second = scores[1][0] if len(scores) > 1 else 0.0

    if best_score < NCC_OK or (best_score - second) < MARGIN_OK:
        return None, best_score

    # 自动还原白名单：仅括号族（实心点类留给人工复核）
    if not allow_solid and best_ch not in AUTO_RESTORE_CHARS:
        return None, best_score

    # 括号类：额外做左右开口方向几何交叉验证，避免「（」与「）」互相误判
    if best_ch in BRACKETS:
        want = -1.0 if best_ch in "([【（" else 1.0
        got = _opening_direction(mask)
        if want * got < -0.05:
            return None, best_score

    return best_ch, best_score


if __name__ == "__main__":
    import sys
    for path in sys.argv[1:]:
        ch, score = classify_fragment(path)
        print(f"{os.path.basename(path):<20} → {ch!r}  score={score:.3f}")
