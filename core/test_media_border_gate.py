# -*- coding: utf-8 -*-
"""test_media_border_gate.py
G4.6「媒体边缘黑线」闸门 + 修复器判据一致性回归（2026-10-09 M437 事故新增）。

为什么必须有这一套：
  M437 全卷 121/121 张公式图右/底带 1px 纯黑线入库，而 G1~G4.5 全部照常通过 ——
  G4 只查「文件存在/可渲染/非零字节」，G4.4 只查「显示高度」，**没有闸门看像素内容**。
  新增 G4.6 后，闸门（qc_gate.check_media_border）与修复器
  （trim_media_borders.trim_black_borders）**必须同源同参**：
  出现「修复器裁了而闸门不报」或反之，就是两侧漂移 —— 本套件专门锁死这一点。
"""
import os
import sys
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import qc_gate  # noqa: E402
import trim_media_borders as T  # noqa: E402

PASS = 0
FAIL = 0
TMP = []


def case(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [PASS] %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s %s" % (name, detail))


def _mk(sides, size=(60, 60), fill=(255, 255, 255)):
    im = Image.new("RGB", size, color=fill)
    w, h = im.size
    if "right" in sides:
        for y in range(h):
            im.putpixel((w - 1, y), (0, 0, 0))
    if "bottom" in sides:
        for x in range(w):
            im.putpixel((x, h - 1), (0, 0, 0))
    if "left" in sides:
        for y in range(h):
            im.putpixel((0, y), (0, 0, 0))
    if "top" in sides:
        for x in range(w):
            im.putpixel((x, 0), (0, 0, 0))
    p = os.path.join(TMPDIR, "t%d_%s.png" % (len(TMP), "_".join(sorted(sides)) or "clean"))
    im.save(p)
    TMP.append(p)
    return p


def run():
    print("── G4.6 媒体边缘黑线闸门 + 判据一致性 ──")

    global TMPDIR
    import tempfile
    TMPDIR = tempfile.mkdtemp(prefix="g46_")

    # 1. 带右/底黑线 → 闸门命中
    p1 = _mk({"right", "bottom"})
    bad1, d1 = qc_gate.check_media_border(p1)
    case("闸门对右/底黑线图命中", bad1 and "黑线" in d1, "got %r %r" % (bad1, d1))

    # 2. 干净图 → 不命中
    p2 = _mk(set())
    bad2, _ = qc_gate.check_media_border(p2)
    case("闸门对干净图不命中", bad2 is False, "got %r" % (bad2,))

    # 3. 四边黑框（图形自带边框）→ 护栏放过
    p3 = _mk({"right", "bottom", "left", "top"})
    bad3, _ = qc_gate.check_media_border(p3)
    case("闸门不误伤四边黑框图形", bad3 is False, "got %r" % (bad3,))

    # 4. 判据一致性：修复器要裁 ⇔ 闸门要报（正例）
    with Image.open(p1) as im:
        box = T.trim_black_borders(im.convert("RGB"))
        need_trim = box != (0, 0, im.size[0], im.size[1])
    case("修复器与闸门同向（黑线图：裁=报）", need_trim and bad1,
         "trim=%r gate=%r" % (need_trim, bad1))

    # 5. 判据一致性：护栏图双向都不动作
    with Image.open(p3) as im:
        box3 = T.trim_black_borders(im.convert("RGB"))
        need3 = box3 != (0, 0, im.size[0], im.size[1])
    case("修复器与闸门同向（护栏图：不裁=不报）", (not need3) and (not bad3),
         "trim=%r gate=%r" % (need3, bad3))

    # 6. G4.6 已进入阻断名单（否则等于没加）
    case("G4.6 在 BLOCKING 内", "G4.6" in qc_gate.GateReport.BLOCKING,
         "BLOCKING=%r" % (qc_gate.GateReport.BLOCKING,))

    # 7. G4.6 有文档说明（防止只加号不加解释）
    case("G4.6 在 GATE_DOCS 内且非空",
         "G4.6" in qc_gate.GATE_DOCS and len(qc_gate.GATE_DOCS["G4.6"]) > 10,
         "docs=%r" % (qc_gate.GATE_DOCS.get("G4.6"),))

    # 8. 缓存不串味：同一路径重复调用结果一致
    bad1b, d1b = qc_gate.check_media_border(p1)
    case("结果缓存一致", (bad1b, d1b) == (bad1, d1), "%r vs %r" % ((bad1b, d1b), (bad1, d1)))

    print("\n%s\n通过 %d / 失败 %d\n%s" % ("─" * 48, PASS, FAIL, "─" * 48))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    run()
