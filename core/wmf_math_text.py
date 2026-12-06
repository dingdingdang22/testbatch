# -*- coding: utf-8 -*-
"""MathType WMF 公式文字提取器 v3（确定性还原，不依赖 OCR）。

链路：
  WMF -> wmf_gdi_render.build_ops -> ('text', x0, y, chars, dx, face, h, ...)
  -> 逐字符按 dx 累加求绝对横坐标
  -> Symbol 字体 PUA 码经 AT&T Symbol 编码表还原真实数学符号
  -> 上下标按**字号**内联（不按 baseline 分行，否则指数被甩到行尾）
  -> 分式按「上下两段同字号 + 横线 + 上下 x 区间重叠」识别为 (分子)/(分母)

输出用 LaTeX 风格标记：x^{2}、x_{1}、(分子)/(分母)，便于机器比对与人工阅读。

用法：
  python core/wmf_math_text.py <file.wmf | file.docx> [--json]
"""
import io
import json
import os
import re
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.wmf_gdi_render import build_ops
from core.ttf_symbol_map import build_map as _build_symbol_map

_SYMBOL = None


def symbolic_map():
    global _SYMBOL
    if _SYMBOL is None:
        try:
            _SYMBOL = _build_symbol_map()
        except Exception:
            _SYMBOL = {}
    return _SYMBOL


def _char_text(ch):
    sym = symbolic_map()
    code = ch if isinstance(ch, int) else (ord(ch) if len(str(ch)) == 1 else None)
    if code is None:
        return str(ch)
    if code in sym:
        return sym[code]
    if 0xF000 <= code <= 0xF0FF:
        b = code - 0xF000
        return chr(b) if 0x20 <= b <= 0x7E else ''
    if code < 0x20:
        return ''
    return chr(code)


def _collect(raw):
    """-> (glyphs[(x,y,h,text)], lines[(x0,x1,y)], win)"""
    ops, win = build_ops(raw)
    glyphs, lines = [], []
    for op in ops:
        if op[0] == 'line':
            _, x0, y0, x1, y1, color = op[:6]
            lines.append((min(x0, x1), max(x0, x1), (y0 + y1) / 2.0))
            continue
        if op[0] != 'text':
            continue
        _, x0, y, chars, dx, face, h, italic, bold, color, align = op
        xs = list(dx or [])
        n = len(chars)
        if n == 0:
            continue
        if len(xs) != n:
            if not xs:
                xs = [max(1, int(h * 0.5))] * n
            elif len(xs) > n:
                xs = xs[:n]
            else:
                xs = xs + [xs[-1]] * (n - len(xs))
        x = float(x0)
        for ch, d in zip(chars, xs):
            t = _char_text(ch)
            if t:
                glyphs.append((x, float(y), int(h), t))
            x += float(d)
    return glyphs, lines, win


def _is_frac_bar(x0, x1, y, glyphs, hmax):
    """判定横线是否为分数线：宽高比大，且上下都有字形。"""
    w = x1 - x0
    if w < hmax * 0.6:
        return False
    above = any(g[1] < y - hmax * 0.25 and x0 - 5 <= g[0] <= x1 + 5 for g in glyphs)
    below = any(g[1] > y + hmax * 0.25 and x0 - 5 <= g[0] <= x1 + 5 for g in glyphs)
    return above and below


def _seg(glyphs):
    """把字形按 x 排序拼接，上下标（小字号）内联。"""
    if not glyphs:
        return ''
    hmax = max(g[2] for g in glyphs)
    thr = hmax * 0.75
    ys = [g[1] for g in glyphs if g[2] >= thr] or [g[1] for g in glyphs]
    y_ref = sorted(ys)[len(ys) // 2]
    items = []
    for x, y, h, t in glyphs:
        kind = 'body' if h >= thr else ('sup' if y < y_ref - max(6.0, hmax * 0.18) else 'sub')
        items.append((x, kind, t))
    items.sort(key=lambda it: (it[0], 0 if it[1] == 'body' else 1))
    out, mode = [], None
    for x, kind, t in items:
        if kind == 'body':
            if mode is not None:
                out.append('}')
                mode = None
            out.append(t)
        else:
            if mode != kind:
                if mode is not None:
                    out.append('}')
                out.append('^{' if kind == 'sup' else '_{')
                mode = kind
            out.append(t)
    if mode is not None:
        out.append('}')
    return ''.join(out)


def _compose(glyphs, bars, hmax):
    """把分式区从整体中剥离，递归合成。"""
    used_bars = []
    for x0, x1, y in bars:
        if not _is_frac_bar(x0, x1, y, glyphs, hmax):
            continue
        num = [g for g in glyphs if x0 - 6 <= g[0] <= x1 + 6 and g[1] < y - hmax * 0.22]
        den = [g for g in glyphs if x0 - 6 <= g[0] <= x1 + 6 and g[1] > y + hmax * 0.22]
        if not num or not den:
            continue
        used_bars.append((x0, x1, y, num, den))
    if not used_bars:
        return None
    # 取最宽的一条作主分式
    x0, x1, y, num, den = max(used_bars, key=lambda b: b[1] - b[0])
    inner = set()
    for g in num + den:
        inner.add(id(g))
    left = [g for g in glyphs if id(g) not in inner and not (x0 - 6 <= g[0] <= x1 + 6)]
    n_txt = _seg(num)
    d_txt = _seg(den)
    frac = '(%s)/(%s)' % (n_txt, d_txt)
    l_txt = _seg(left)
    return (l_txt + frac).strip() if l_txt else frac


def extract_wmf_text(raw):
    glyphs, bars, win = _collect(raw)
    if not glyphs:
        return {'text': '', 'chars': 0, 'win': win, 'has_frac': False}
    hmax = max(g[2] for g in glyphs)
    frac = _compose(glyphs, bars, hmax)
    text = frac if frac else _seg(glyphs)
    text = re.sub(r'\s+', ' ', text).strip()
    return {'text': text, 'chars': len(glyphs), 'win': win, 'has_frac': bool(frac)}


def extract_docx(docx_path):
    z = zipfile.ZipFile(docx_path)
    out = {}
    for name in sorted(z.namelist()):
        if not name.startswith('word/media/'):
            continue
        if not name.lower().endswith(('.wmf', '.emf')):
            continue
        try:
            out[os.path.basename(name)] = extract_wmf_text(z.read(name))['text']
        except Exception as e:
            out[os.path.basename(name)] = '<ERR %s>' % e
    return out


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    path = sys.argv[1]
    as_json = '--json' in sys.argv
    if path.lower().endswith('.docx'):
        res = extract_docx(path)
        if as_json:
            print(json.dumps(res, ensure_ascii=False, indent=1))
        else:
            for k, v in res.items():
                print('%-16s %s' % (k, v))
    else:
        res = extract_wmf_text(open(path, 'rb').read())
        print(json.dumps(res, ensure_ascii=False) if as_json else res['text'])
