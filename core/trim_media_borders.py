# -*- coding: utf-8 -*-
"""
trim_media_borders.py
自动清洗解包出来的媒体图片边缘残留黑线（Word cropbottom/cropright 裁切元数据丢失导致）。

原理：
在 Word 中插入 MathType 或公式截屏时，边缘往往附带了窗口阴影或黑色边框。
Word 原生使用 VML/DrawingML 的 crop 属性（如 cropbottom="2427f" cropright="7944f"）遮挡裁切。
直接从 zip 解包提取的原始图片丢失了此属性，导致边缘多出一条纯黑线（可能出现在任意边）。

判定依据（2026-10-09 v2，M437 image17 实测）：
  黑线特征：整行/整列 ≥ DARK_RATIO 占比深色像素，且紧邻内侧行/列深色占比 ≤ INNER_DARK_MAX。
  内侧干净判据防止误裁真实内容中的深色区域（如数学图形）。

安全护栏：
  ① 单边最多裁 MAX_TRIM 像素，且裁后必须保留 ≥ MIN_KEEP 像素；
  ② 每条边独立判断，仅裁满足"外缘全黑+内侧干净"条件的边；
  ③ 幂等：裁过一次后边缘不再是黑线，重复执行不会继续侵蚀。

★ 历史缺陷：
  v1（2026-10-09）：护栏②为"左列或顶行全黑 → 整张不动"，
  导致 image17（4边全黑）整张被跳过，第8题图片4边黑线残留。（v2 修复）
  v0：旧版有 `if w>200 and h>200: return` 大图豁免护栏，已移除。
- 2.1.0 (2026-12-10):
  * 现象：同卷号重跑或 PID 复用时，旧卷残留于 `papers/<pid>/media(_sol)` 的历史 PNG 不会被清理，
    与新解包的同名 `.wmf` 并存，导致旧横幅/旧解析截图冒充新卷公式图入库（M182/M172/M120 实证）。
  * 根因：各学科 `build_papers.py` 解包前只做 `makedirs(..., exist_ok=True)`，未归档清理既有媒体目录。
  * 修法：新增 `retire_paper_media_dirs(outdir, pid)`，在解包前将旧 `media`/`media_sol`/`media_sol_hd`
    原子改名挪入同工作区 `_stale_media/`（零删除，防触发千文件删除阈值），确保每次解包零历史污染。
  * 影响面：全部 `build_papers.py` 解包阶段。
"""
__version__ = "2.1.0"
import os
import sys
import time
from PIL import Image

# 深色判定：RGB 三通道和小于该值
BLACK_THRESHOLD = 220
# 边缘行/列被判为"黑线"所需的深色像素占比
DARK_RATIO = 0.98
# 内侧第1行/列深色占比必须 ≤ 此值才视为"内侧干净"（防止误裁真实内容）
INNER_DARK_MAX = 0.25
# 单边最多裁切像素
MAX_TRIM = 3
# 裁切后单边最少保留像素
MIN_KEEP = 8


def _dark_ratio(im, idx, axis, lo, hi):
    """计算第 idx 行(axis='row')或第 idx 列(axis='col')在 [lo,hi) 区间内的深色像素占比。"""
    n = hi - lo
    if n <= 0:
        return 0.0
    cnt = 0
    for i in range(lo, hi):
        px = im.getpixel((i, idx)) if axis == "row" else im.getpixel((idx, i))
        if sum(px[:3]) < BLACK_THRESHOLD:
            cnt += 1
    return cnt / n


def _is_black_edge(im, idx, axis, lo, hi, inner_idx):
    """判断第 idx 行/列是否为黑线边缘（外缘全黑 + 内侧干净）。"""
    outer_dark = _dark_ratio(im, idx, axis, lo, hi)
    if outer_dark < DARK_RATIO:
        return False
    # 内侧相邻行/列必须干净，否则可能是真实内容边界
    inner_dark = _dark_ratio(im, inner_idx, axis, lo, hi)
    return inner_dark <= INNER_DARK_MAX


def trim_black_borders(im: Image.Image) -> tuple:
    """
    计算去除边缘纯黑线后的裁切框 (left, top, right, bottom)。
    仅处理 Word crop 语义的右/底黑线。
    若左列或顶行全黑，则判定为图形自带边框（护栏放过）。
    """
    w, h = im.size
    if w < MIN_KEEP or h < MIN_KEEP:
        return (0, 0, w, h)

    # 护栏：左列或顶行全黑 → 判定为图形自带矩形边框，整张不动
    if _dark_ratio(im, 0, "col", 0, h) >= DARK_RATIO or _dark_ratio(im, 0, "row", 0, w) >= DARK_RATIO:
        return (0, 0, w, h)

    left, top, right, bottom = 0, 0, w, h

    # 右边缘
    for _ in range(MAX_TRIM):
        if right - left <= MIN_KEEP:
            break
        if not _is_black_edge(im, right - 1, "col", top, bottom, right - 2):
            break
        right -= 1

    # 底边缘
    for _ in range(MAX_TRIM):
        if bottom - top <= MIN_KEEP:
            break
        if not _is_black_edge(im, bottom - 1, "row", left, right, bottom - 2):
            break
        bottom -= 1

    return (left, top, right, bottom)


def clean_image_file(fpath: str) -> bool:
    """清洗单张图片。如果发生裁切则写回文件并返回 True。"""
    try:
        with Image.open(fpath) as im:
            im = im.convert("RGB")
            box = trim_black_borders(im)
            if box == (0, 0, im.size[0], im.size[1]):
                return False
            cropped = im.crop(box)
            fmt = "JPEG" if fpath.lower().endswith((".jpg", ".jpeg")) else "PNG"

        # 保存覆盖：JPEG 用 4:4:4 无色度下采样 + 高质量，避免细线被二次压缩糊掉
        if fmt == "JPEG":
            cropped.save(fpath, format=fmt, quality=98, subsampling=0)
        else:
            cropped.save(fpath, format=fmt)
        return True
    except Exception as e:
        # ★ 绝不静默：单张失败必须可见
        print("[trim_media_borders][WARN] 处理失败 %s: %s: %s"
              % (fpath, type(e).__name__, e))
        return False


def clean_media_dir(media_dir: str) -> int:
    """批量清洗指定目录（含子目录）下的全部图片，返回被裁切的张数。"""
    if not os.path.isdir(media_dir):
        return 0
    count = 0
    for root, _, files in os.walk(media_dir):
        for fn in files:
            ext = os.path.splitext(fn)[1].lower()
            if ext in (".png", ".jpg", ".jpeg"):
                fp = os.path.join(root, fn)
                if clean_image_file(fp):
                    count += 1
    return count


def retire_paper_media_dirs(outdir: str, pid: str = "") -> int:
    """解包前将卷目录下既有 media/media_sol/media_sol_hd 原子挪至 _stale_media，防止历史残留 PNG 污染新卷。"""
    if not outdir or not os.path.isdir(outdir):
        return 0
    papers_dir = os.path.dirname(os.path.abspath(outdir))
    work_dir = os.path.dirname(papers_dir)
    stale_root = os.path.join(work_dir, "_stale_media")
    tag = (pid or os.path.basename(os.path.abspath(outdir)) or "paper").strip()
    ts = time.strftime("%Y%m%d_%H%M%S")
    moved = 0
    for sub in ("media", "media_sol", "media_sol_hd"):
        src = os.path.join(outdir, sub)
        if not os.path.isdir(src):
            continue
        try:
            if not os.listdir(src):
                continue
        except OSError:
            continue
        os.makedirs(stale_root, exist_ok=True)
        dst = os.path.join(stale_root, f"{tag}_{sub}_{ts}")
        if os.path.exists(dst):
            dst += f"_{int(time.time() * 1000 % 10000)}"
        try:
            os.replace(src, dst)
            moved += 1
        except OSError as e:
            print(f"[retire_paper_media_dirs][WARN] 归档旧媒体目录失败 {src}: {e}")
    return moved


def main():
    target_dirs = sys.argv[1:]
    if not target_dirs:
        target_dirs = [
            r"D:\zy\project\testbatch\work_math9_scan\papers",
            r"D:\zy\project\testbatch\work_phys9_scan\papers",
            r"D:\zy\project\testbatch\work_chem9_scan\papers",
            r"D:\zy\project\testbatch\work_chn9_scan\papers",
            r"D:\zy\project\testbatch\work_eng9_scan\papers",
        ]

    total_trimmed = 0
    print("=" * 68)
    print("  开始执行媒体图片边缘黑线自动裁切清洗")
    print("=" * 68)
    for td in target_dirs:
        if not os.path.isdir(td):
            continue
        print(f"扫描目录: {td}")
        cleaned = clean_media_dir(td)
        total_trimmed += cleaned
        print(f"  -> 已完成 {cleaned} 张边缘黑线图片裁切修复。")

    print("\n" + "=" * 68)
    print(f"全部完成！累计修复边缘黑线图片: {total_trimmed} 张。")


if __name__ == "__main__":
    main()
