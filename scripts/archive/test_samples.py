# -*- coding: utf-8 -*-
import sys
import os

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core.blank_render import mark_blanks

samples = [
    '你认为乙诗的诗眼是\u3000     \u3000与标题的“寄”相呼应的诗句是\u3000               \u3000，\u3000               \u3000。（用原文回答）',
    '如图所示电路，闭合开关，灯泡L正常发光，当滑片P向上移动的过程中，电流表A₁和A₂的差值        （选填“变大、“变小”或“不变”）。',
    '下列说法正确的是（\u3000\u3000）',
    '对称中心E点的坐标是\u3000\u3000．',
    '（1）但愿人长久，\u3000           \u3000。（《水调歌头》）',
    '诗词：                 ，                 。（苏轼《水调歌头》）'
]

for s in samples:
    print('RAW : ', repr(s))
    print('FIX : ', repr(mark_blanks(s, html_mode=False)))
    print('-'*50)
