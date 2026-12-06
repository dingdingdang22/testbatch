# -*- coding: utf-8 -*-
"""
test_trim_borders.py
单元测试：验证 trim_media_borders 的黑线检测与安全裁切功能。

2026-10-09 更新（M437 事故）：
  旧 case 3「大于200px的大图豁免安全跳过」断言的是**缺陷行为**（大图同样带黑线却被跳过），
  已改为「大图黑线同样裁切」，并新增「图形自带边框不误伤」护栏用例。
"""
import sys
import os
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from trim_media_borders import trim_black_borders, DARK_RATIO  # noqa

PASS = 0
FAIL = 0


def case(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [PASS] %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s %s" % (name, detail))


def _border(img, sides):
    """给指定边填 1px 黑线。sides 取值集合含 'right','bottom','left','top'。"""
    w, h = img.size
    if "right" in sides:
        for y in range(h):
            img.putpixel((w - 1, y), (0, 0, 0))
    if "bottom" in sides:
        for x in range(w):
            img.putpixel((x, h - 1), (0, 0, 0))
    if "left" in sides:
        for y in range(h):
            img.putpixel((0, y), (0, 0, 0))
    if "top" in sides:
        for x in range(w):
            img.putpixel((x, 0), (0, 0, 0))


def run_tests():
    print("── trim_media_borders 单元测试 ──")

    # 1. 小图：右边 + 底边 1px 黑线 → 裁掉
    im1 = Image.new("RGB", (20, 20), color=(255, 255, 255))
    _border(im1, {"right", "bottom"})
    box1 = trim_black_borders(im1)
    case("小图右/底 1px 黑线被裁切", box1 == (0, 0, 19, 19), f"got {box1}")

    # 2. 纯白无黑线 → 不动
    im2 = Image.new("RGB", (20, 20), color=(255, 255, 255))
    box2 = trim_black_borders(im2)
    case("纯白无黑线保持原样", box2 == (0, 0, 20, 20), f"got {box2}")

    # 3. ★ 大图（>200px）右/底 1px 黑线同样必须裁切（旧版此处是缺陷豁免）
    im3 = Image.new("RGB", (250, 250), color=(255, 255, 255))
    _border(im3, {"right", "bottom"})
    box3 = trim_black_borders(im3)
    case("大图(250x250)右/底黑线同样裁切", box3 == (0, 0, 249, 249), f"got {box3}")

    # 4. 护栏：四边都有黑线（图形自带矩形边框）→ 整张不动
    im4 = Image.new("RGB", (60, 60), color=(255, 255, 255))
    _border(im4, {"right", "bottom", "left", "top"})
    box4 = trim_black_borders(im4)
    case("四边黑框(图形边框)不误伤", box4 == (0, 0, 60, 60), f"got {box4}")

    # 5. 幂等：裁过一次后再次调用不再变动
    im5 = Image.new("RGB", (40, 40), color=(255, 255, 255))
    _border(im5, {"right", "bottom"})
    b1 = trim_black_borders(im5)
    im5c = im5.crop(b1)
    b2 = trim_black_borders(im5c)
    case("裁切幂等（二次调用不再裁）", b2 == (0, 0, im5c.size[0], im5c.size[1]), f"got {b2}")

    # 6. 左/顶为黑线、右/底干净 → 不动（只处理 Word crop 语义的右下）
    im6 = Image.new("RGB", (50, 50), color=(255, 255, 255))
    _border(im6, {"left", "top"})
    box6 = trim_black_borders(im6)
    case("左/顶黑线(非 crop 语义)不动", box6 == (0, 0, 50, 50), f"got {box6}")

    # 7. 极窄图保护：裁到 MIN_KEEP 为止，不裁成空图
    im7 = Image.new("RGB", (10, 9), color=(255, 255, 255))
    _border(im7, {"right", "bottom"})
    box7 = trim_black_borders(im7)
    ok7 = (box7[0], box7[1]) == (0, 0) and (box7[2] - box7[0]) >= 8 and (box7[3] - box7[1]) >= 8
    case("极窄图不裁成空图", ok7, f"got {box7}")

    # 8. 阈值常量在位（防配置被清空导致永不裁切）
    case("DARK_RATIO 配置有效", 0.9 <= DARK_RATIO <= 1.0, f"got {DARK_RATIO}")

    print("\n%s\n通过 %d / 失败 %d\n%s" % ("─" * 48, PASS, FAIL, "─" * 48))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    run_tests()
