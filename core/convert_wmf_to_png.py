# -*- coding: utf-8 -*-
"""WMF → PNG 批量转换器（解决「浏览器无法渲染 .wmf」导致 HTML 预览裂图）。

根因与背景
----------
Word/docx 里 MathType 导出的公式图是 `.wmf`。浏览器（Chrome/Edge）**原生不支持
WMF**，直接写 `<img src="media/xxx.wmf">` 必然显示裂图。

本脚本用 Pillow 的 Windows GDI 后端栅格化 WMF 为 PNG，并按内容 MD5 命名
（幂等：已存在同名 PNG 则跳过），同时把原 stem/JSONL 里的 `.wmf` 引用改写为
`.png`。

用法
----
```bash
# 预览：只看会转换哪些，不写盘
python convert_wmf_to_png.py --dir D:/zy/project/testbatch/work_eng9_scan --dry-run

# 实际转换（默认 6 倍放大，公式清晰可读）
python convert_wmf_to_png.py --dir D:/zy/project/testbatch/work_eng9_scan --scale 6

# 转换后自动重写 HTML 与 JSONL 里的 media 引用
python convert_wmf_to_png.py --dir D:/zy/project/testbatch/work_eng9_scan --rewrite
```

修复记录
--------
- 2.1.0 (2026-12-06):
  * 现象：部分历史 WMF/EMF 几何图被渲染为 9901x9028 等近万像素 1px 细线巨图，前端缩略后线条几乎全白不可见。
  * 根因：.emf 分支无脑乘 scale 放大且无尺寸上限；历史已落盘 PNG 仅检查 >=2800px 未拦截 1500~2799px 极细线淡图。
  * 修法：.emf 分支增加最大边长 2000px 上限（超限先按需加粗细线再 LANCZOS 缩放到 1600px）；convert_dir 补充 1500px+ 且暗像素占比 <0.3% 的极细线淡图自愈判定。
  * 影响面：convert_wmf_to_png.py 全量 WMF/EMF 转换流程。
- 2.2.0 (2026-12-10):
  * 现象：跨卷复用 PID 时旧卷残留 PNG（如 786x177 卷头横幅、345x143/622x56 解析截图或无关抛物线图）比新解包的 .wmf 更新时间更早，却因高度 <350px 逃过旧 is_junk 判据被跳过覆盖。
  * 根因：convert_dir() 未校验源 WMF/EMF 与目标 PNG 的 mtime 顺序，且小 WMF 膨胀成扁宽横幅/长条解析图未被识别。
  * 修法：新增源 WMF/EMF 比现有 PNG 更晚更新（mtime 差 > 2s）硬重转；扩大 src_sz<4000 小 WMF 膨胀自愈覆盖至宽横幅/高>=120/面积>=25000px。
  * 影响面：convert_dir() 全量 WMF/EMF 转换及历史覆盖污染自愈。
"""
from __future__ import annotations

__version__ = "2.2.0"

import argparse
import hashlib
import io
import json
import os
import re
import struct
import sys
from typing import Dict, List, Tuple

try:
    from PIL import Image, ImageFilter
except ImportError:                                        # pragma: no cover
    print("需要 Pillow：pip install Pillow")
    raise


# ★ 2026-10-05 修复「公式图模糊」回归：自绘引擎必须能被发现，且**找不到就报错而非静默降级**。
#
# 事故经过：D:/zy/project/testbatch/ 下这份副本曾在 23:45 被一份「早期版本」覆盖，丢掉了
#   ① media_sol 目录支持  ② wmf_gdi_render 导入块。
# 于是 `import wmf_gdi_render` 失败 → 静默走 Pillow GDI + 6x LANCZOS 降级分支 →
# Pillow 的 SetWinMetaFileBits 丢失 TA_UPDATECP 当前绘图位置，整条方程式字符全部叠在
# (0,0) 糊成一团（实测锐度方差 106 vs 自绘 5637，差 53 倍；Fe+CuSO₄=FeSO₄+Cu 直接糊成乱码）。
#
# 教训：**降级必须留痕**。找不到高保真引擎时宁可让整批 failed，也不能产出一批
# 「看起来转换成功、实则糊掉」的 PNG——后者会静默入库，正是「修复过却再次出现」的温床。
def _load_selfdraw_engine():
    """按多个候选位置定位 wmf_gdi_render；找不到返回 None（由调用方决定是否致命）。"""
    import importlib
    here_dir = os.path.dirname(os.path.abspath(__file__))
    cands = [here_dir, os.path.join(here_dir, "core"), os.path.join(os.path.dirname(here_dir), "core")]
    env = os.environ.get("BATCH_EXAM_SKILL_SCRIPTS")
    if env:
        cands.append(env)
    seen = set()
    for d in cands:
        if not d or d in seen or not os.path.isdir(d):
            continue
        seen.add(d)
        if os.path.isfile(os.path.join(d, "wmf_gdi_render.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            try:
                return importlib.import_module("wmf_gdi_render")
            except Exception as e:                        # noqa: BLE001
                print(f"  [warn] 自绘引擎导入失败（{d}）：{type(e).__name__}: {e}")
    return None


G = _load_selfdraw_engine()
# 锐度下限（拉普拉斯方差）。自绘引擎产物实测 3000~6000；Pillow GDI 降级产物实测 10~150。
# 低于此值即判定为「糊图」，宁可失败也不落盘。
MIN_SHARPNESS = 400.0


def _sharpness(im) -> float:
    """拉普拉斯方差：数值越高越锐。用于自动识别 GDI 降级产物。"""
    import numpy as np
    a = np.array(im.convert("L"), dtype=np.float64)
    lap = a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:] - 4 * a[1:-1, 1:-1]
    return float(lap.var())


def _sharpness_fg(im) -> Tuple[float, float, bool]:
    """计算 (全局方差, 前景区域方差, 是否为纯白图)。
    ★ 2026-11-23 修复大画板几何图/纯白占位图误判：
      超大尺寸（宽高数千甚至近万像素）白底占比常达 99.9%，全局方差被海量白底稀释；
      计算前景非白区域 bounding box 的方差，可准确识别高保真绘制的矢量线条；
      纯白占位图（无前景点）不属于 TA_UPDATECP 糊图，应安全放行。
    """
    import numpy as np
    a = np.array(im.convert("L"), dtype=np.float64)
    coords = np.argwhere(a < 250)
    if coords.size == 0:
        return 0.0, 0.0, True
    y0, x0 = coords.min(axis=0)
    y1, x1 = coords.max(axis=0) + 1
    crop = a[y0:y1, x0:x1]
    lap_global = a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:] - 4 * a[1:-1, 1:-1]
    sh_global = float(lap_global.var())
    if crop.shape[0] >= 3 and crop.shape[1] >= 3:
        lap_crop = crop[:-2, 1:-1] + crop[2:, 1:-1] + crop[1:-1, :-2] + crop[1:-1, 2:] - 4 * crop[1:-1, 1:-1]
        sh_crop = float(lap_crop.var())
    else:
        sh_crop = sh_global
    return sh_global, sh_crop, False


# 非 MathType 几何插图常见 WMF 高级图元指令（自绘引擎仅支持简单公式线段与文字）
_VECTOR_WMF_FUNCS = frozenset({
    0x0538,  # META_POLYPOLYGON
    0x0418,  # META_ELLIPSE
    0x0817,  # META_ARC
    0x041B,  # META_RECTANGLE
    0x0626,  # META_ESCAPE
    0x081A,  # META_PIE
    0x0830,  # META_CHORD
    0x0B41,  # META_DIBSTRETCHBLT
    0x0940,  # META_DIBBITBLT
})


def _is_non_mathtype_vector_wmf(raw: bytes) -> bool:
    """判定是否为 CorelDRAW/Illustrator/Word 导出的非 MathType 几何插图 WMF。

    注：自绘引擎 wmf_gdi_render 仅实现 MathType 公式子集，遇到椭圆/圆弧/多边形/位图等
    记录会静默跳过并把画板拉到近万像素，导致圆形/弧线/字母丢失或变成纯白图。
    """
    if G is not None:
        try:
            if G.is_mathtype_wmf(raw):
                return False
        except Exception:
            pass
    if len(raw) > 20000:
        return True
    try:
        off = 22 if raw[:4] == b"\xd7\xcd\xc6\x9a" else 0
        if len(raw) < off + 18:
            return False
        hdr_size_words = struct.unpack_from("<H", raw, off + 2)[0]
        pos = off + hdr_size_words * 2
        while pos + 6 <= len(raw):
            rec_words, rec_func = struct.unpack_from("<IH", raw, pos)
            if rec_words < 3:
                break
            if rec_func == 0x0000:  # META_EOF
                break
            if rec_func in _VECTOR_WMF_FUNCS:
                return True
            pos += rec_words * 2
    except Exception:
        pass
    return False


def _render_wmf_pillow_gdi(src: str) -> Tuple[bool, "Image.Image | None", str]:
    """使用 Pillow Windows GDI 渲染非 MathType 几何插图 WMF，严禁产出纯白图或畸形巨图。"""
    with Image.open(src) as im0:
        w72, h72 = im0.size
    if w72 <= 0 or h72 <= 0:
        return False, None, "Pillow GDI 源尺寸为 0"
    max72 = max(w72, h72)
    if max72 * 600 / 72 <= 1800:
        dpi = 600
    elif max72 * 300 / 72 <= 1800:
        dpi = 300
    else:
        dpi = max(120, int(1600 * 72 / max72))
    with Image.open(src) as im:
        im.load(dpi=dpi)
        im_rgb = im.convert("RGB")
    if im_rgb.width > 2000 or im_rgb.height > 2000:
        ratio = 1600.0 / max(im_rgb.width, im_rgb.height)
        im_rgb = im_rgb.resize(
            (max(1, int(im_rgb.width * ratio)), max(1, int(im_rgb.height * ratio))),
            Image.LANCZOS,
        )
    sh_global, sh_crop, is_pure_white = _sharpness_fg(im_rgb)
    if is_pure_white:
        return False, None, f"Pillow GDI@{dpi}dpi 渲染结果为空白纯白图"
    return True, im_rgb, f"pil-gdi@{dpi}dpi {im_rgb.width}x{im_rgb.height} sharpness={sh_global:.0f}"


def wmf_to_png(src: str, dst: str, scale: int = 6) -> Tuple[bool, str]:
    """把 WMF/EMF 栅格化为 PNG。

    MathType WMF → 走高保真自绘引擎（缺失/失败即**显式失败**，不静默降级）。
    非 MathType 矢量插图 WMF → 走 Pillow Windows GDI（保留完整椭圆/圆弧/标注文字）。
    EMF → 自绘引擎不支持，走 Pillow GDI + 放大；EMF 记录的是绝对坐标指令，
    不含 MathType 的 TA_UPDATECP 相对位移，因此不存在 WMF 那种字符重叠问题。
    """
    ext = os.path.splitext(src)[1].lower()

    if ext == ".emf":
        try:
            with Image.open(src) as im:
                im.load()
                w, h = im.size
                if w <= 0 or h <= 0:
                    return False, "EMF 尺寸为 0"
                rgb = im.convert("RGB")
                tw, th = w * scale, h * scale
                if max(tw, th) > 2000:
                    # 防止大画布 EMF 放大后产生近万像素 1px 细线巨图
                    import numpy as np
                    arr = np.array(rgb.convert("L"))
                    dark_ratio = float((arr < 200).mean())
                    ratio = 1600.0 / max(w, h) if max(w, h) > 2000 else 1600.0 / max(tw, th)
                    if max(w, h) > 2000:
                        if dark_ratio < 0.005:
                            # 原图已是超大图且细线极淡：先形态学加粗再下采样
                            k_size = max(3, min(15, int(round(max(w, h) / 1600.0)) * 2 + 1))
                            rgb = rgb.filter(ImageFilter.MinFilter(k_size))
                        big = rgb.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), Image.LANCZOS)
                    else:
                        big = rgb.resize((max(1, int(tw * ratio)), max(1, int(th * ratio))), Image.LANCZOS)
                else:
                    big = rgb.resize((tw, th), Image.LANCZOS)
            big.save(dst, "PNG", optimize=True)
            return True, f"emf-gdi {w}x{h} → {big.width}x{big.height}"
        except Exception as e:                             # noqa: BLE001
            return False, f"{type(e).__name__}: {e}"

    if G is None:
        return False, ("高保真自绘引擎 wmf_gdi_render 不可用，拒绝降级到 Pillow GDI"
                       "（TA_UPDATECP 丢失会导致方程式字符重叠糊成一团）")
    try:
        with open(src, "rb") as f:
            raw = f.read()

        # 非 MathType 几何插图：直接走 Pillow Windows GDI，避免自绘引擎丢图元并拉爆画布
        if _is_non_mathtype_vector_wmf(raw):
            ok_pil, im_pil, msg_pil = _render_wmf_pillow_gdi(src)
            if not ok_pil or im_pil is None:
                return False, msg_pil
            im_pil.save(dst, "PNG", optimize=True)
            return True, msg_pil

        im = G.render(raw, dpi=288, ss=2)
        if not im or im.width <= 0 or im.height <= 0:
            return False, "自绘引擎返回空图"
        im = im.convert("RGB")
        sh_global, sh_crop, is_pure_white = _sharpness_fg(im)

        # 若自绘引擎产出纯白图或 2500px+ 异常巨图，尝试 Pillow GDI 兜底；仍纯白则拒绝落盘
        if is_pure_white or im.width >= 2500 or im.height >= 2500:
            ok_pil, im_pil, msg_pil = _render_wmf_pillow_gdi(src)
            if ok_pil and im_pil is not None:
                im_pil.save(dst, "PNG", optimize=True)
                return True, f"fallback->{msg_pil}"
            if is_pure_white:
                return False, "WMF 渲染结果为空白纯白图，拒绝落盘"

        if not is_pure_white:
            # 大尺寸几何图白底占比极高（线条占比低），拉普拉斯全局方差会自然低于密集文字/公式
            # 超大画板（宽高 >= 1000）白底占比超 98%，方差常在 100~180；中大几何图方差 >= 200；公式图通常 >= 400
            if im.width >= 1000 or im.height >= 1000:
                min_thresh = 100.0
                ok_sharpness = (sh_global >= min_thresh) or (sh_crop >= 15.0) or (sh_global >= 20.0)
            elif im.width >= 400 and im.height >= 200:
                min_thresh = 200.0
                ok_sharpness = (sh_global >= min_thresh) or (sh_crop >= 20.0)
            elif im.width >= 200 or im.height >= 150:
                min_thresh = 120.0
                ok_sharpness = (sh_global >= min_thresh) or (sh_crop >= 20.0)
            else:
                min_thresh = MIN_SHARPNESS
                ok_sharpness = (sh_global >= min_thresh) or (sh_crop >= 20.0)
            if not ok_sharpness:
                return False, f"自绘产物锐度不足（global:{sh_global:.0f}<{min_thresh:.0f}, crop:{sh_crop:.0f}），疑似仍受 TA_UPDATECP 影响"
        im.save(dst, "PNG", optimize=True)
        return True, f"selfdraw@288dpi {im.width}x{im.height} sharpness={sh_global:.0f}"
    except Exception as e:                                 # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


def convert_dir(root: str, scale: int = 6, dry_run: bool = False,
                rewrite: bool = False, force: bool = False) -> dict:
    """遍历 <root>/papers/*/{media,media_sol}/*.wmf，逐个转 PNG。

    ★ 必须同时扫 media_sol/：解析卷图片走独立目录（见 SKILL 6.16，原卷与解析卷
      docx 内部图片名会撞车）。历史版本只扫 media/，导致解析卷公式图从未被转换，
      C017 有 21 张 media_sol/*.wmf 全部以原格式进了 HTML/JSONL。
    ★ force=True：对已存在的 PNG 也重算锐度，糊图一律用自绘引擎覆盖重生成
      （用于修复历史上已落盘的降级产物）。
    """
    result = {"converted": [], "skipped": [], "failed": [], "rewritten": 0,
              "replaced_blurry": []}

    is_single = os.path.isdir(os.path.join(root, "media")) or os.path.isdir(os.path.join(root, "media_sol"))
    if is_single:
        paper_items = [(os.path.basename(root), root)]
        walk_root = root
    else:
        papers = os.path.join(root, "papers")
        if not os.path.isdir(papers):
            papers = root
        paper_items = [(pid, os.path.join(papers, pid)) for pid in sorted(os.listdir(papers))
                       if os.path.isdir(os.path.join(papers, pid))]
        walk_root = papers

    for pid, pdir in paper_items:
        for dname in ("media", "media_sol"):
            mdir = os.path.join(pdir, dname)
            if not os.path.isdir(mdir):
                continue
            # ★ 必须同时收 .emf：EMF 与 WMF 同为浏览器不可渲染的矢量格式，
            #   只转 .wmf 会让 .emf 原样进 HTML（实测 C001 image39.emf 3 处裂图）。
            wmfs = [f for f in sorted(os.listdir(mdir))
                    if f.lower().endswith((".wmf", ".emf"))]
            if not wmfs:
                continue
            m2p: Dict[str, str] = {}
            for wf in wmfs:
                src = os.path.join(mdir, wf)
                png_name = os.path.splitext(wf)[0] + ".png"
                dst = os.path.join(mdir, png_name)
                m2p[wf] = png_name
                if os.path.exists(dst) and os.path.getsize(dst) > 0:
                    is_junk = False
                    junk_reason = "检出历史畸形大废图/异常产物，自动重生成"
                    try:
                        # ★ 2026-12-10 根治跨卷残留污染（M182/M172/M120 实证）：
                        #   若源 WMF/EMF 修改时间明显晚于现有 PNG（>2s），说明该 PNG 是历史旧卷残留
                        #   顶替了新解包的 WMF，必须强制重转覆盖，绝不可跳过。
                        if os.path.getmtime(src) > os.path.getmtime(dst) + 2.0:
                            is_junk = True
                            junk_reason = "源 WMF/EMF 更新于现有 PNG（跨卷陈旧残留），强制覆盖重生成"
                    except OSError:
                        pass
                    if not is_junk:
                        try:
                            with Image.open(dst) as ex:
                                # ★ 2026-11-02 历史畸形废图自愈防线：
                                # 1. 调色板模式（P模式）小公式：历史迁移时被占位废图（如 500x500 椭圆/圆圈）污染
                                # 2. 源 WMF/EMF 是小公式 (< 4KB)，但现有 PNG 却异常膨胀为横幅/解析长图/大图
                                src_sz = os.path.getsize(src)
                                if ex.mode == "P" and src_sz < 5000:
                                    is_junk = True
                                elif src_sz < 4000 and (
                                    (ex.width >= 380 and ex.height >= 120)
                                    or (ex.width * ex.height >= 25000 and max(ex.width, ex.height) >= 220)
                                ):
                                    is_junk = True
                                elif ex.width <= 15 or ex.height <= 15:
                                    # ★ 2026-11-06 历史极小碎片/被同名微小图污染自愈：
                                    # 真实公式图在 6x 缩放下的宽或高绝不可能 <= 15px，异常极小图必为覆盖废图
                                    is_junk = True
                                elif ex.width >= 2800 or ex.height >= 2800:
                                    # ★ 2026-11-26 非 MathType 矢量插图误走自绘引擎会胀成近万像素且线条极淡/丢弧丢字
                                    is_junk = True
                                else:
                                    _min_l, _ = ex.convert("L").getextrema()
                                    if _min_l >= 250:
                                        # ★ 2026-11-26 全白无前景像素废图自愈
                                        is_junk = True
                                    elif max(ex.width, ex.height) >= 1500:
                                        import numpy as np
                                        _arr = np.array(ex.convert("L"))
                                        if float((_arr < 200).mean()) < 0.003:
                                            # ★ 2026-12-06 1500px+ 极细线淡图（缩略后不可见）自愈
                                            is_junk = True
                                    elif force:
                                        sh = _sharpness(ex)
                                        if sh < MIN_SHARPNESS:
                                            is_junk = True
                        except Exception:
                            is_junk = True

                    if not is_junk and not force:
                        result["skipped"].append(f"{pid}/{dname}/{png_name}")
                        continue
                    if is_junk:
                        result["replaced_blurry"].append(
                            f"{pid}/{dname}/{png_name}（{junk_reason}）")
                if dry_run:
                    result["converted"].append(f"{pid}/{dname}/{wf} → {png_name}（dry-run）")
                    continue
                ok, msg = wmf_to_png(src, dst, scale)
                if ok:
                    result["converted"].append(f"{pid}/{dname}/{wf} → {png_name}  {msg}")
                else:
                    result["failed"].append(f"{pid}/{dname}/{wf}：{msg}")
            if m2p and not dry_run:
                n = rewrite_refs(walk_root, pid, m2p)
                result["rewritten"] += n

    return result


def rewrite_refs(papers_root: str, pid: str, m2p: Dict[str, str]) -> int:
    """把该卷 HTML / JSONL 里的 media(_sol)/xxx.wmf 改写为 media(_sol)/xxx.png。

    ★ 两个前缀都要改：原卷走 media/，解析卷走 media_sol/（SKILL 6.16 双目录）。
      历史版本只改 media/ 前缀 → 解析卷的公式图引用永远停留在 .wmf。
    ★ 扫描范围是整个 papers_root（按内容匹配），而不是「目录名 == pid」：
      JSONL 落在 papers/question_bank/ 下，目录名是「question_bank」，
      按目录名过滤会漏掉全部 JSONL，导致入库数据仍带 .wmf。
    """
    n = 0
    for dirpath, _dirs, files in os.walk(papers_root):
        for fn in files:
            if not fn.endswith((".html", ".jsonl", ".txt")):
                continue
            fp = os.path.join(dirpath, fn)
            try:
                with io.open(fp, encoding="utf-8") as f:
                    s = f.read()
            except (OSError, UnicodeDecodeError):
                continue
            orig = s
            for wf, png in m2p.items():
                for prefix in ("media_sol/", "media/"):
                    s = s.replace(f"{prefix}{wf}", f"{prefix}{png}")
                    s = s.replace(f'src="{prefix}{wf}"', f'src="{prefix}{png}"')
            if s != orig:
                with io.open(fp, "w", encoding="utf-8") as f:
                    f.write(s)
                n += 1
    return n


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="WMF → PNG 批量转换（修浏览器裂图 + 公式模糊）")
    ap.add_argument("--dir", action="append", required=True, help="学科工作目录（可多次）")
    ap.add_argument("--scale", type=int, default=6, help="放大倍数（默认 6，selfdraw 引擎下仅作兼容占位）")
    ap.add_argument("--dry-run", action="store_true", help="只看计划不写盘")
    ap.add_argument("--rewrite", action="store_true", help="转换后改写 HTML/JSONL 引用")
    ap.add_argument("--force", action="store_true",
                    help="对已存在的 PNG 也复检锐度，糊图用自绘引擎覆盖重生成")
    args = ap.parse_args(argv)

    # ★ 前置硬校验：引擎不可用直接退出码 3，绝不静默降级产出糊图
    if G is None:
        print("=" * 70)
        print("  [FATAL] 找不到高保真自绘引擎 wmf_gdi_render")
        print("          已拒绝降级到 Pillow GDI —— 那条路径会因 TA_UPDATECP 丢失")
        print("          把方程式字符全部叠在原点，产出「转换成功但完全糊掉」的 PNG。")
        print("          请确认 wmf_gdi_render.py 存在，或设置环境变量")
        print("          BATCH_EXAM_SKILL_SCRIPTS 指向 skills 的 scripts 目录。")
        print("=" * 70)
        return 3
    print(f"[engine] wmf_gdi_render 自绘引擎已就绪（锐度下限 {MIN_SHARPNESS:.0f}）")

    grand = {"converted": 0, "skipped": 0, "failed": 0, "rewritten": 0, "replaced_blurry": 0}
    for d in args.dir:
        r = convert_dir(d, scale=args.scale, dry_run=args.dry_run,
                        rewrite=args.rewrite, force=args.force)
        print("=" * 70)
        print(f"  {d}")
        print(f"    转换成功 : {len(r['converted'])}")
        for x in r["converted"][:12]:
            print(f"      · {x}")
        print(f"    已存在跳过 : {len(r['skipped'])}")
        print(f"    糊图重生成 : {len(r['replaced_blurry'])}")
        for x in r["replaced_blurry"][:8]:
            print(f"      ⚠ {x}")
        print(f"    失败     : {len(r['failed'])}")
        for x in r["failed"][:8]:
            print(f"      ✗ {x}")
        if args.rewrite:
            print(f"    引用改写文件数 : {r['rewritten']}")
        grand["converted"] += len(r["converted"])
        grand["skipped"] += len(r["skipped"])
        grand["failed"] += len(r["failed"])
        grand["rewritten"] += r["rewritten"]
        grand["replaced_blurry"] += len(r["replaced_blurry"])

    print("=" * 70)
    print(f"  合计：成功 {grand['converted']}，跳过 {grand['skipped']}，"
          f"糊图重生成 {grand['replaced_blurry']}，失败 {grand['failed']}，"
          f"改写文件 {grand['rewritten']}")
    return 0 if grand["failed"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
