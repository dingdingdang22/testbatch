# -*- coding: utf-8 -*-
"""
core/wmf_gdi_render.py
----------------------
MathType WMF 的自绘渲染器 (绕开 PIL/GDI 的 SetWinMetaFileBits)。

背景 / 为什么需要它
    MathType 导出的 WMF 用 SETTEXTALIGN(TA_UPDATECP) 语义:
    每条 EXTTEXTOUT 自带坐标恒为 (0,0), 真实位置由紧邻其前的 MOVETO 提供。
    Pillow 在 Windows 上通过 SetWinMetaFileBits 把 WMF 转 EMF 再 PlayEnhMetaFile,
    该转换未把"当前位置 CP"烘焙进 EMF 的绝对坐标, 导致所有文本段堆叠到原点附近
    -> 表现为"公式字符全部重叠"。提高 DPI 无效(位置错误被等比放大)。

    本模块直接解析 WMF 记录, 自行维护 CP / GDI 对象表 / 字体, 用 PIL 逐字符按
    dx 数组定位绘制, 位置完全正确。

支持的记录 (覆盖实测 155 张 flagged WMF 的全部绘图指令)
    SETWINDOWORG / SETWINDOWEXT / SETTEXTALIGN / SETTEXTCOLOR / SETBKMODE
    CREATEFONTINDIRECT / CREATEPENINDIRECT / CREATEBRUSHINDIRECT
    SELECTOBJECT / DELETEOBJECT
    MOVETO / LINETO / POLYGON / EXTTEXTOUT / TEXTOUT
"""
from __future__ import annotations

import struct
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- 记录码
R_EOF        = 0x0000
R_SETBKMODE  = 0x0102
R_SETTEXTCOL = 0x0209
R_SETWINORG  = 0x020B
R_SETWINEXT  = 0x020C
R_MOVETO     = 0x0214
R_LINETO     = 0x0213
R_POLYGON    = 0x0324
R_POLYLINE   = 0x0325
R_TEXTALIGN  = 0x012E
R_SELOBJ     = 0x012D
R_DELOBJ     = 0x01F0
R_CRFONT     = 0x02FB
R_CRPEN      = 0x02FA
R_CRBRUSH    = 0x02FC
R_TEXTOUT    = 0x0521
R_EXTTEXTOUT = 0x0A32

# 其余会占用 GDI 对象表槽位的创建型记录 —— 必须一起建模, 否则句柄索引错位
R_CRPALETTE      = 0x00F7
R_CRBRUSH_OLD    = 0x00F8
R_CRPATTERNBRUSH = 0x01F9
R_DIBCRPATBRUSH  = 0x0142
R_CRREGION       = 0x06FF
_OBJ_CREATORS = {
    R_CRFONT, R_CRPEN, R_CRBRUSH, R_CRPALETTE, R_CRBRUSH_OLD,
    R_CRPATTERNBRUSH, R_DIBCRPATBRUSH, R_CRREGION,
}

TA_UPDATECP = 0x0001
TA_RIGHT    = 0x0002
TA_CENTER   = 0x0006
TA_BOTTOM   = 0x0008
TA_BASELINE = 0x0018

WIN = Path('C:/Windows/Fonts')

# ★ 2026-11-08 全库清点治理：Windows 自带的 MTEXTRA.TTF 只有 9024B / 44 个字形，
#   是精简版；MT Extra 的 0x3A(∼)/0x56(△)/0x67(●)/0x6E/0xBB(⌒)/0x80/0xBC
#   等码位全部落 .notdef。WPS Office 随附 27092B / 144 字形的完整版 mtextra.ttf，
#   实测覆盖全部 9 个待治理码位。这里做「可选增强」：探测到完整版就用它，
#   探测不到则保持精简版 + G4.10W 告警，绝不硬绑定某台机器的绝对路径。
#   Euclid 系列不使用完整版（它们不是 MT Extra 字体，用 MT Extra 字形冒充会画错符号）。
_FULL_MT_EXTRA = None  # None=未探测 / Path=命中 / False=无


def full_mt_extra():
    global _FULL_MT_EXTRA
    if _FULL_MT_EXTRA is not None:
        return _FULL_MT_EXTRA or None
    cand = [
        Path(__file__).resolve().parent.parent / 'assets' / 'fonts' / 'MTEXTRA_FULL.TTF',
        WIN / 'MTEXTRA_FULL.TTF',
        WIN / 'MTEXTRA.TTF',
    ]
    for base in (Path('D:/Users'), Path('C:/Users')):
        try:
            if base.exists():
                cand += sorted(base.glob(
                    '*/AppData/Local/Kingsoft/WPS Office/*/office6/mui/'
                    'default/resource/ksee/Fonts/TrueType/mtextra.ttf'))
        except Exception:
            pass
    for p in cand:
        try:
            if p.exists() and p.stat().st_size > 12000:  # 精简版 9024B
                _FULL_MT_EXTRA = p
                return p
        except Exception:
            continue
    _FULL_MT_EXTRA = False
    return None

# face(lower) -> (regular, italic, bold, bolditalic)
_FACE_MAP = {
    'times new roman': ('times.ttf', 'timesi.ttf', 'timesbd.ttf', 'timesbi.ttf'),
    'symbol':          ('symbol.ttf',) * 4,
    'mt extra':        ('MTEXTRA.TTF',) * 4,
    'arial':           ('arial.ttf', 'ariali.ttf', 'arialbd.ttf', 'arialbi.ttf'),
    'courier new':     ('cour.ttf', 'couri.ttf', 'courbd.ttf', 'courbi.ttf'),
    'cambria math':    ('cambria.ttc',) * 4,
    '宋体':            ('simsun.ttc',) * 4,
    'simsun':          ('simsun.ttc',) * 4,
    '黑体':            ('simhei.ttf',) * 4,
    '楷体':            ('simkai.ttf',) * 4,
    # ★ 2026-11-08 M168 事故延伸：Euclid 系列 face 原先未登记，_font_path 会
    #   fallback 到 times.ttf，但 load_font 仍按 _SYMB_ENC_FACE 用 encoding='symb'
    #   加载 -> 所有 PUA 码位静默变成 .notdef 豆腐块。实测 C168 的化学方程式
    #   「CuO + H₂SO₄ = CuSO₄ + H₂O」两个加号都被画成空心方框。
    #   Euclid Symbol 的码位与 symbol.ttf 兼容（0x2B 实测确为 '+'），
    #   Euclid Extra 用到的 0x6F/0x72/0x75 在 MTEXTRA.TTF 中均有字形。
    'euclid symbol':      ('symbol.ttf',) * 4,
    'euclid math one':    ('symbol.ttf',) * 4,
    'euclid extra':       ('MTEXTRA.TTF',) * 4,
    'euclid math two':    ('MTEXTRA.TTF',) * 4,
    'symbol tiger':       ('symbol.ttf',) * 4,
    'symbol tiger expert': ('symbol.ttf',) * 4,
}
# 这些 face 只用于 metafile 尾部的占位记录, 不承载公式内容
_SKIP_FACE = {'system', 'ms sans serif', 'fixedsys', 'terminal'}

# ★这些字体只有 MS Symbol cmap (platformID=3/platEncID=0), 没有 Unicode BMP 子表。
#   Pillow 必须用 encoding='symb' 加载, 否则所有字符静默回落 .notdef 豆腐块。
#   与 decode_bytes_ex 里映射到 PUA 0xF000+code 的那批 face 保持一致。
_SYMB_ENC_FACE = {
    'symbol', 'mt extra', 'mt symbol', 'euclid symbol', 'euclid extra',
    'euclid math one', 'euclid math two', 'wingdings', 'webdings',
}

_font_cache: dict = {}

# ---------------------------------------------------------------- MathType 缺字形治理
# ★ 2026-11-08 M168 事故：Windows 自带 MTEXTRA.TTF 只有 9024 字节 / 44 个字形，
#   MathType 公式里 0x65(⊙) 与 0xB6(弧号) 取不到字形，FreeType 静默回落
#   .notdef 空心方框并被渲染进 PNG。取证见 .workbuddy/memory/2026-11-08.md。
#
# 处理原则（不猜语义）：
#   · 有原件上下文可确认的码位 -> 明确的 Unicode 替代 / 矢量自绘；
#   · 语义未确认的码位 -> 不硬编，交给 glyph_audit() 留痕 + 质检闸门告警。
MT_EXTRA_UNICODE = {
    0x56: '\u25b3',   # △ 三角形/判别式Delta
    0x59: '\u25b1',   # ▱ 平行四边形（历史已有特例，统一收口到这里）
    0x65: '\u2299',   # ⊙ 圆加中心点；M167 image3.wmf 整图只此一个符号
}
# 需要用矢量自绘的码位：0xB6 是覆盖后续字母的「上弧号」，任何单个字体字符
# 都无法贴合 WMF 给出的 dx 宽度，故用哨兵字符 + ImageDraw.arc 绘制。
GLYPH_SENTINEL_BASE = 0xE000
MT_EXTRA_DRAW = {0xB6: 'arc'}
DRAW_SENTINELS = {chr(GLYPH_SENTINEL_BASE + b): kind
                  for b, kind in MT_EXTRA_DRAW.items()}

# 全库审计中已发现、但缺少原件上下文无法确认语义的码位。
# 质检闸门对它们只出告警清单，不阻断；出现表外新码位才阻断。
# 2026-11-08 全库清点治理：mt extra 的 7 个码位（0x3A/0x56/0x67/0x6E/
# 0xBB/0x80/0xBC）已由完整版 MT Extra 字体解决，从待治理表移除。
# 若某台机器没有完整版字体，这些码位会重新出现在 glyph_audit 里，
# 因不在本表而触发 G4.10 硬阻断 —— 这正是期望行为（提示字体缺失，而非静默出方框）。
# Euclid Math Two 是另一套字体，本机无原版；用 MT Extra 字形冒充会画错符号，
# 因此 0x84/0x85 保留 G4.10W 告警，等拿到原版字体或可靠码位表再治理。
KNOWN_GLYPH_GAPS = {
    ('euclid math two', 0x84), ('euclid math two', 0x85),
}

_GLYPH_SET_CACHE: dict = {}


def glyph_set(face: str, px: int = 60):
    """返回 (font, 有字形码位集合, .notdef mask)。

    Symbol 类字体没有 Unicode cmap，逐码位画一遍、把出现次数最多的 mask
    认作 .notdef，剩下的就是真正有字形的码位。结果按 face 缓存。
    """
    import hashlib
    from collections import defaultdict
    key = face.strip().lower()
    if key in _GLYPH_SET_CACHE:
        return _GLYPH_SET_CACHE[key]
    f = load_font(face, px, False, False)
    if f is None:
        _GLYPH_SET_CACHE[key] = (None, set(), None)
        return _GLYPH_SET_CACHE[key]
    masks = defaultdict(list)
    side = int(px * 2.4)
    for b in range(0x20, 0xFF):
        im = Image.new('L', (side, side), 0)
        ImageDraw.Draw(im).text((px * 0.2, px * 0.2),
                                chr(0xF000 + b), font=f, fill=255)
        masks[hashlib.md5(im.tobytes()).hexdigest()].append(b)
    tofu_mask = max(masks.items(), key=lambda kv: len(kv[1]))[0]
    good = {b for h, bs in masks.items() if h != tofu_mask for b in bs}
    _GLYPH_SET_CACHE[key] = (f, good, tofu_mask)
    return _GLYPH_SET_CACHE[key]


def glyph_audit(raw: bytes):
    """审计一份 WMF 里所有「会画成 .notdef 方框」的 (face, 码位)。

    供质检闸门与全库审计复用；返回去重后的有序列表。已由
    MT_EXTRA_UNICODE / MT_EXTRA_DRAW / _FACE_MAP 解决的码位不会出现。
    """
    try:
        ops, _ = build_ops(raw)
    except Exception:
        return []
    bad, seen = [], set()
    for op in ops:
        if not op or op[0] != 'text':
            continue
        face = str(op[5]).strip().lower()
        if face not in _SYMB_ENC_FACE:
            continue
        _, good, _ = glyph_set(face)
        for ch in op[3]:
            if 0xF000 <= ord(ch) <= 0xF0FF:
                b = ord(ch) - 0xF000
                if b not in good and (face, b) not in seen:
                    seen.add((face, b))
                    bad.append((face, b))
    return sorted(bad)


def _font_path(face: str, italic: bool, bold: bool):
    key = face.strip().lower()
    # MT Extra 是同一字体的完整版替换，不改变任何码位语义（无需猜符号）。
    if key == 'mt extra':
        full = full_mt_extra()
        if full:
            return full
    files = _FACE_MAP.get(key)
    if not files:
        files = _FACE_MAP['times new roman']
    idx = (2 if bold else 0) + (1 if italic else 0)
    p = WIN / files[idx if idx < len(files) else 0]
    if not p.exists():
        p = WIN / files[0]
    return p if p.exists() else None


def load_font(face: str, px: int, italic: bool, bold: bool):
    """按 face/像素字高 取 PIL 字体 (带缓存)。

    ★★★ 踩过的大坑, 不要删这段注释:

    Microsoft Symbol 类字体 (symbol.ttf / MTEXTRA.TTF / Wingdings 等) 的
    cmap 只有两张子表:
        platformID=1 platEncID=0  (Mac Roman)   0x00..0xFE
        platformID=3 platEncID=0  (MS Symbol)   0xF020..0xF0FE
    **没有** platformID=3 platEncID=1 (MS Unicode BMP) 子表。

    Pillow/FreeType 默认选 unicode charmap, 对这类字体选不中 ->
    **所有字符全部回落到 .notdef 豆腐块**, 而且是"静默"失败:
      - 不抛异常
      - getlength() 返回 .notdef 的 advance (symbol.ttf 是 1229/2048 em)
      - getbbox() 也返回一个看似正常的框
    所以只看数值指标完全发现不了, 出图才是一排一模一样的方块。
    实测: 8 个不同 PUA 码位渲染出的 mask 字节 md5 **完全相同**。

    正确做法: 显式传 encoding='symb', 让 FreeType 选 MS Symbol charmap,
    此时用 0xF000+code 取字形即可 (与 decode_bytes_ex 的 PUA 映射对齐)。
    验证: encoding='symb' 后 8 个字符 -> 8 种不同 hash,
          advance 与 hmtx 精确吻合 (f028: 682/2048*64 = 21.3 -> 21.0px)。

    注意 encoding='unic' 对 symbol.ttf 会直接抛
    "invalid charmap handle", 不能用它做兜底。
    """
    px = max(1, int(round(px)))
    key = (face.strip().lower(), px, italic, bold)
    f = _font_cache.get(key)
    if f is not None:
        return f
    p = _font_path(face, italic, bold)
    if p is None:
        return None
    fl = face.strip().lower()
    enc = 'symb' if fl in _SYMB_ENC_FACE else ''
    try:
        f = ImageFont.truetype(str(p), px, encoding=enc)
    except Exception:
        if not enc:
            return None
        try:                                  # symb 不被支持时退回默认
            f = ImageFont.truetype(str(p), px)
        except Exception:
            return None
    _font_cache[key] = f
    return f


def decode_bytes_ex(face: str, raw: bytes, charset: int = -1):
    """
    WMF 文本字节 -> (chars, widths)

    chars  : [unicode 字符]
    widths : 与 chars 等长, 每个字符消耗的**字节数** (GBK 汉字=2, 其余=1)

    ★为什么必须返回 widths:
      EXTTEXTOUT 的 dx 数组是**按字节**给出的(cch 个元素), 而 GBK 双字节汉字
      解码后只占 1 个字符。若用 len(dx)//len(chars) 均分折叠, 在中英文混排的
      记录里会把位移错配到相邻字符上(例: b'\\xbc\\xd7b' -> ['甲','b'], dx 有 3 个,
      均分后 '甲' 只拿到 dx[0], 且 dx[2] 被丢弃) -> 字符位置整体漂移/重叠。
      正确做法是按 widths 精确聚合: 每个字符吃掉自己那几个字节对应的 dx 之和。

    charset 来自 LOGFONT.lfCharSet (body[13]), 优先于 face 名判断:
        0   ANSI_CHARSET      -> cp1252
        2   SYMBOL_CHARSET    -> PUA 0xF000+code
        134 GB2312_CHARSET    -> GBK 双字节
        136 CHINESEBIG5       -> big5
        161 GREEK_CHARSET     -> cp1253  ★MathType 用它输出 Ω/希腊字母
    MathType 对 Symbol 字体常写 charset=1(DEFAULT), 所以 face 名判断仍需保留。

    ★charset=161 (GREEK) 是踩过的坑, 不要删:
      MathType 输出欧姆符号时并不换字体, 而是保持 face='Times New Roman'
      只把 lfCharSet 改成 161, 再写单字节 0xD9。按 cp1252 解会得到 'Ù',
      按 cp1253 解才是正确的 'Ω'。本批 563 张里 charset=161 出现 127 次,
      全部挂在 Times New Roman 上 —— 漏掉这一类会让所有电阻单位显示为 Ù。
    """
    fl = face.strip().lower()
    if fl in ('symbol', 'mt extra', 'mt symbol', 'euclid symbol',
              'euclid extra', 'euclid math one', 'euclid math two') \
            or charset == 2:
        # symbol-charset 字体: 字形挂在 PUA 区 0xF000+code
        # ★ MathType 特殊符号转写增强（2026-11-08）：
        #   本机 MTEXTRA.TTF 仅 44 字形，0x59(▱)/0x65(⊙)/0xB6(弧号) 等码位
        #   会静默画成 .notdef 方框。注意只对 MT Extra 生效 —— symbol.ttf 的
        #   0x65 是 ε、0xB6 是 ∂，替换到 Symbol face 上会画出**错误的符号**。
        #   0x59: ▱ U+25B1（历史特例，收口到 MT_EXTRA_UNICODE）
        #   0x65: ⊙ U+2299，改用 Cambria Math 绘制
        #   0xB6: 上弧号，改用矢量自绘（宽度跟随 WMF 的 dx）
        chars = []
        for b in raw:
            if fl in ('mt extra', 'mt symbol', 'euclid extra') and b in MT_EXTRA_UNICODE:
                chars.append(MT_EXTRA_UNICODE[b])
            elif fl in ('mt extra', 'mt symbol', 'euclid extra') and b in MT_EXTRA_DRAW:
                chars.append(chr(GLYPH_SENTINEL_BASE + b))
            else:
                chars.append(chr(0xF000 + b))
        return chars, [1] * len(raw)
    if charset == 161:
        # GREEK_CHARSET: 单字节 cp1253。0xD9 -> 'Ω'(U+03A9)
        return ([bytes([b]).decode('cp1253', 'replace') for b in raw],
                [1] * len(raw))
    if charset in (134, 136) or fl in ('宋体', 'simsun', '黑体', 'simhei',
                                       '楷体', 'simkai', '仿宋', '微软雅黑'):
        enc = 'big5' if charset == 136 else 'gbk'
        out, wid, i = [], [], 0
        n = len(raw)
        while i < n:
            b = raw[i]
            # GBK 首字节 0x81-0xFE, 次字节 0x40-0xFE (排除 0x7F)
            if 0x81 <= b <= 0xFE and i + 1 < n and 0x40 <= raw[i + 1] <= 0xFE \
                    and raw[i + 1] != 0x7F:
                try:
                    out.append(raw[i:i + 2].decode(enc))
                except Exception:
                    out.append('?')
                wid.append(2)
                i += 2
            else:
                out.append(chr(b))
                wid.append(1)
                i += 1
        return out, wid
    return ([bytes([b]).decode('cp1252', 'replace') for b in raw],
            [1] * len(raw))


def decode_bytes(face: str, raw: bytes, charset: int = -1) -> list:
    """decode_bytes_ex 的兼容包装, 只返回字符列表。"""
    return decode_bytes_ex(face, raw, charset)[0]


# ---------------------------------------------------------------- 解析
def parse_records(raw: bytes):
    """yield (func, body); 自动跳过 placeable + WMF header。"""
    off = 22 if raw[:4] == b'\xd7\xcd\xc6\x9a' else 0
    off += 18
    n = len(raw)
    while off + 6 <= n:
        size, func = struct.unpack('<IH', raw[off:off + 6])
        if size < 3:
            break
        end = off + size * 2
        if end > n:
            end = n
        yield func, raw[off + 6:end]
        off = end


def wmf_bbox(raw: bytes):
    """placeable header -> (w_units, h_units, inch)。"""
    if raw[:4] == b'\xd7\xcd\xc6\x9a':
        l, t, r, b, inch = struct.unpack('<hhhhH', raw[6:16])
        return abs(r - l), abs(b - t), inch
    return None


def _pt(body, i=0):
    """WMF 标量参数指令(MOVETO/LINETO)由Pascal约定入栈, 栈顶在先为 (y, x) 顺序。"""
    y, x = struct.unpack('<hh', body[i:i + 4])
    return x, y


def _points_pt(body, i=0):
    """MS-WMF PointS (section 2.2.2.18) 顶点结构体为 (x, y) 顺序，前2字节为x，后2字节为y。"""
    x, y = struct.unpack('<hh', body[i:i + 4])
    return x, y


def build_ops(raw: bytes):
    """
    解析成绘制算子列表。
    返回 (ops, win) ; win = (org_x, org_y, ext_x, ext_y)
    ops 元素:
      ('text', x, y, [chars], [dx], face, height, italic, bold, color, align)
      ('line', x0, y0, x1, y1, color)
      ('poly', [(x,y)..], color)

    ★GDI 对象表语义 (踩过的坑, 不要退回 append):
      MathType 导出的 WMF 是 create -> select -> use -> delete -> create 循环,
      DELETEOBJECT 释放的槽位必须被下一个 CREATE* 记录**回填**(取第一个空槽),
      而不是把新对象 append 到表尾。同时 PEN/BRUSH/PALETTE/REGION 等所有创建型
      记录都占槽位, 只建模 FONT 会让句柄索引整体错位, 导致 SELECTOBJECT 永远
      选中 slot0 -> 字体不切换 -> 汉字按 latin-1 解码(=变￡)、Symbol 乘号变撇号、
      字号错导致字符重叠。
    """
    objs: list = []          # GDI 对象表, 索引即 handle slot; None = 空槽
    cur_font = ('Times New Roman', 240, False, False, 0)
    color = (0, 0, 0)
    align = 0
    cp = (0, 0)
    org = (0, 0)
    ext = None
    ops = []

    def put(obj):
        """把新建对象放进对象表: 优先回填第一个空槽, 否则追加。"""
        for i, o in enumerate(objs):
            if o is None:
                objs[i] = obj
                return i
        objs.append(obj)
        return len(objs) - 1

    for func, body in parse_records(raw):
        if func == R_SETWINORG and len(body) >= 4:
            y, x = struct.unpack('<hh', body[:4])
            org = (x, y)
        elif func == R_SETWINEXT and len(body) >= 4:
            y, x = struct.unpack('<hh', body[:4])
            ext = (x, y)
        elif func == R_TEXTALIGN and len(body) >= 2:
            align = struct.unpack('<H', body[:2])[0]
        elif func == R_SETTEXTCOL and len(body) >= 4:
            r, g, b = body[0], body[1], body[2]
            color = (r, g, b)
        elif func == R_CRFONT and len(body) >= 20:
            h = struct.unpack('<h', body[0:2])[0]
            weight = struct.unpack('<h', body[8:10])[0]
            italic = bool(body[10])
            charset = body[13]
            face = body[18:].split(b'\x00')[0].decode('gbk', 'ignore')
            put(('FONT', face, abs(h), italic, weight >= 600, charset))
        elif func == R_CRPEN:
            c = (0, 0, 0)
            if len(body) >= 10:
                c = (body[6], body[7], body[8])
            put(('PEN', c))
        elif func == R_CRBRUSH:
            c = (0, 0, 0)
            if len(body) >= 6:
                c = (body[2], body[3], body[4])
            put(('BRUSH', c))
        elif func in _OBJ_CREATORS:
            # 其余创建型记录不参与绘制, 但必须占一个槽位以保持句柄索引正确
            put(('OTHER',))
        elif func == R_SELOBJ and len(body) >= 2:
            i = struct.unpack('<H', body[:2])[0]
            if i < len(objs) and objs[i] and objs[i][0] == 'FONT':
                cur_font = objs[i][1:]
            elif i < len(objs) and objs[i] and objs[i][0] == 'PEN':
                color = objs[i][1]
        elif func == R_DELOBJ and len(body) >= 2:
            i = struct.unpack('<H', body[:2])[0]
            if i < len(objs):
                objs[i] = None
        elif func == R_MOVETO and len(body) >= 4:
            cp = _pt(body)
        elif func == R_LINETO and len(body) >= 4:
            x1, y1 = _pt(body)
            ops.append(('line', cp[0], cp[1], x1, y1, color))
            cp = (x1, y1)
        elif func == R_POLYGON and len(body) >= 2:
            cnt = struct.unpack('<H', body[:2])[0]
            pts = []
            for i in range(cnt):
                s = 2 + i * 4
                if s + 4 <= len(body):
                    pts.append(_points_pt(body, s))
            if len(pts) >= 2:
                ops.append(('poly', pts, color))
        elif func == R_POLYLINE and len(body) >= 2:
            cnt = struct.unpack('<H', body[:2])[0]
            pts = []
            for i in range(cnt):
                s = 2 + i * 4
                if s + 4 <= len(body):
                    pts.append(_points_pt(body, s))
            if len(pts) >= 2:
                ops.append(('polyline', pts, color))
        elif func == R_EXTTEXTOUT and len(body) >= 8:
            y, x, cch = struct.unpack('<hhH', body[0:6])
            fu = struct.unpack('<H', body[6:8])[0]
            p = 8
            if fu & 0x06:          # ETO_OPAQUE / ETO_CLIPPED -> 含 RECT
                p += 8
            tb = body[p:p + cch]
            dxo = p + cch + (cch % 2)
            dx = []
            for i in range(cch):
                s = dxo + i * 2
                if s + 2 <= len(body):
                    dx.append(struct.unpack('<h', body[s:s + 2])[0])
            face, hh, italic, bold, charset = cur_font
            if face.strip().lower() in _SKIP_FACE:
                continue
            chars, widths = decode_bytes_ex(face, tb, charset)
            # ★dx 是**按字节**给出的(cch 个), 而 GBK 汉字解码后只占 1 个字符。
            #   必须按每个字符实际消耗的字节数精确聚合, 不能用 len(dx)//len(chars)
            #   均分 —— 中英文混排时均分会把位移错配到相邻字符并丢弃尾部 dx,
            #   造成字符整体漂移/重叠。
            if dx:
                agg, p2 = [], 0
                for w in widths:
                    agg.append(sum(dx[p2:p2 + w]))
                    p2 += w
                if p2 < len(dx):
                    # 理论上不该发生(widths 之和 == len(tb) == cch); 兜底并入末位
                    if agg:
                        agg[-1] += sum(dx[p2:])
                dx = agg
            # TA_UPDATECP: 坐标恒为(0,0), 真实位置在 CP
            if (align & TA_UPDATECP) or (x == 0 and y == 0):
                tx, ty = cp
            else:
                tx, ty = x, y
            if chars:
                ops.append(('text', tx, ty, chars, dx, face, hh, italic, bold,
                            color, align))
                cp = (tx + sum(dx), ty)
        elif func == R_TEXTOUT and len(body) >= 2:
            cch = struct.unpack('<h', body[:2])[0]
            tb = body[2:2 + cch]
            s = 2 + cch + (cch % 2)
            if s + 4 <= len(body):
                y, x = struct.unpack('<hh', body[s:s + 4])
            else:
                x, y = cp
            face, hh, italic, bold, charset = cur_font
            if face.strip().lower() in _SKIP_FACE:
                continue
            chars = decode_bytes(face, tb, charset)
            if chars:
                ops.append(('text', x, y, chars, [], face, hh, italic, bold,
                            color, align))
        elif func == R_EOF:
            break

    if ext is None:
        bb = wmf_bbox(raw)
        ext = (bb[0], bb[1]) if bb else (1000, 1000)
    return ops, (org[0], org[1], ext[0], ext[1])


# ---------------------------------------------------------------- 渲染
def _arc_lookahead(chars, dx, i, k, px):
    """弧号宽度前瞻：累加紧随其后的连续 ASCII 字母的 dx；dx 突增即停。

    i >= 0 表示从同一 text op 的第 i+1 个字符开始；i < 0 表示从下一个
    text op 的第 0 个字符开始。返回 [(字符, 像素步进), ...]。
    """
    out, acc = [], 0.0
    for j in range(i + 1 if i >= 0 else 0, len(chars)):
        c2 = chars[j]
        if not (c2.isalpha() and ord(c2) < 128):
            break
        step = dx[j] * k if j < len(dx) else px * 0.5
        if out and step > (acc / len(out)) * 1.8:
            break                       # 中间插了等号 / 大间距，不属于弧号覆盖范围
        out.append((c2, step))
        acc += step
    return out


def trim_excess_white_margin(im: Image.Image, max_pad: int = 10, trigger_pad: int = 18) -> Image.Image:
    """收紧 WMF/公式图单边过大的纯白空洞（如 MathType 条件等号底部预留 83px 空位）。

    只有当某条边的纯白边距（像素亮度 < 245 为前景）严格大于 trigger_pad 时，
    才将该边收紧至 max_pad；正常边距（<= trigger_pad）1 像素不动，保证行内基线对齐。
    纯白图或过小图（<16px）直接原样返回。
    """
    w, h = im.size
    if w < 16 or h < 16:
        return im
    try:
        rgb = im.convert("RGB")
        # 转二值掩码：非白像素（R/G/B 任一通道 < 245）→ 255，纯白 → 0
        mask = rgb.point(lambda p: 255 if p < 245 else 0)
        # 任一通道非零即前景：按最大通道合并得到单通道 bbox
        r_b, g_b, b_b = mask.split()
        from PIL import ImageChops
        fg = ImageChops.lighter(ImageChops.lighter(r_b, g_b), b_b)
        bb = fg.getbbox()
        if not bb:
            return im
        x0, y0, x1, y1 = bb
        left_b, top_b, right_b, bot_b = x0, y0, w - x1, h - y1
        new_l = max(0, x0 - max_pad) if left_b > trigger_pad else 0
        new_t = max(0, y0 - max_pad) if top_b > trigger_pad else 0
        new_r = min(w, x1 + max_pad) if right_b > trigger_pad else w
        new_b = min(h, y1 + max_pad) if bot_b > trigger_pad else h
        if (new_l, new_t, new_r, new_b) == (0, 0, w, h):
            return im
        if new_r - new_l < 8 or new_b - new_t < 8:
            return im
        return im.crop((new_l, new_t, new_r, new_b))
    except Exception:
        return im


def render(raw: bytes, dpi: int = 288, pad: int = 2, ss: int = 2):
    """
    自绘渲染 MathType WMF -> PIL.Image (RGB)。

    dpi : 目标解析度 (96 = 原始尺寸)
    pad : 四周留白 px
    ss  : 超采样倍率, 先放大 ss 倍绘制再 LANCZOS 缩回, 抗锯齿更好
    """
    ops, (ox, oy, ex, ey) = build_ops(raw)
    bb = wmf_bbox(raw)
    inch = bb[2] if bb else 1440
    if not inch:
        inch = 1440

    # 逻辑单位 -> 像素
    k = (dpi / inch) * ss
    W = max(1, int(round(ex * k))) + pad * 2 * ss
    H = max(1, int(round(ey * k))) + pad * 2 * ss

    im = Image.new('RGB', (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)

    def X(v):
        return (v - ox) * k + pad * ss

    def Y(v):
        return (v - oy) * k + pad * ss

    for oi, op in enumerate(ops):
        kind = op[0]
        if kind == 'line':
            _, x0, y0, x1, y1, col = op
            lw = max(1, int(round(1.2 * k * inch / 1440)))
            d.line([X(x0), Y(y0), X(x1), Y(y1)], fill=col, width=lw)
        elif kind == 'poly':
            _, pts, col = op
            d.polygon([(X(x), Y(y)) for x, y in pts], fill=col)
        elif kind == 'polyline':
            _, pts, col = op
            lw = max(1, int(round(1.2 * k * inch / 1440)))
            d.line([(X(x), Y(y)) for x, y in pts], fill=col, width=lw)
        elif kind == 'text':
            _, tx, ty, chars, dx, face, hh, italic, bold, col, align = op
            px = hh * k
            f = load_font(face, px, italic, bold)
            if f is None:
                continue
            # WMF 里 lfHeight 是 em 高; PIL truetype size 也是 em -> 直接用
            cx = X(tx)
            base = Y(ty)
            for i, ch in enumerate(chars):
                cur_f = f
                # Unicode 替代字形统一用 Cambria Math（实测 U+2299 / U+25B1 均有字形，
                # 且数学外观与 Times 正文协调），不要留在 MTEXTRA 的 PUA 区。
                if ch in MT_EXTRA_UNICODE.values():
                    cur_f = load_font('cambria math', px, italic, bold) or f
                draw_kind = DRAW_SENTINELS.get(ch)
                adv = dx[i] * k if i < len(dx) else None
                if draw_kind == 'arc':
                    # MathType 把弧号写成**独立 text op 且 dx=[0]**，紧跟其后的
                    # 才是字母 op（实测 M168 image6.wmf：弧号 op x=82/dx=[0]，
                    # 字母 op x=88/chars=ABCD/dx=[234,618,258,768]）。
                    # 所以既要 op 内前瞻、也要跨 op 前瞻，否则弧线只有 0.45em，
                    # 只盖住首字母。dx 突增说明中间插入了等号/大间距，立即停。
                    w = adv if adv is not None else px * 0.7
                    for c2, step in _arc_lookahead(chars, dx, i, k, px):
                        w += step
                    if w <= px * 0.5:
                        # 跳过纯符号 op（另一个弧号 / 等号），一直找到字母 op 为止；
                        # 否则 M168 image6.wmf 的 op0 会撞上 op1(弧号) 而放弃前瞻。
                        for nxt in ops[oi + 1:]:
                            if nxt[0] != 'text':
                                continue
                            la = _arc_lookahead(nxt[3], nxt[4], -1, k, px)
                            if not la:
                                continue
                            for c2, step in la:
                                w += step
                            if nxt[4]:
                                w += nxt[4][0] * k      # 补第二个字母的字身宽
                            break
                    w = max(px * 0.45, min(w * 0.88, px * 1.8))
                    lw = max(1, int(round(px * 0.045)))
                    # PIL arc 的 180°→360° 走「左中点 → 顶部 → 右中点」，正是弧号形状；
                    # 两端压到字母顶部附近，避免弧线浮在图片上沿被裁切。
                    d.arc([cx, base - px * 0.82, cx + w, base - px * 0.46],
                          180, 360, fill=col, width=lw)
                    adv = w
                else:
                    try:
                        d.text((cx, base), ch, font=cur_f, fill=col, anchor='ls')
                    except Exception:
                        try:
                            d.text((cx, base), ch, font=cur_f, fill=col)
                        except Exception:
                            pass
                if adv is None:
                    try:
                        adv = cur_f.getlength(ch)
                    except Exception:
                        adv = px * 0.5
                cx += adv

    if ss > 1:
        im = im.resize((max(1, W // ss), max(1, H // ss)), Image.LANCZOS)
    return trim_excess_white_margin(im)


def render_to_png_bytes(raw: bytes, dpi: int = 288, **kw) -> bytes:
    import io
    im = render(raw, dpi=dpi, **kw)
    buf = io.BytesIO()
    im.save(buf, 'PNG', optimize=True)
    return buf.getvalue()


def is_mathtype_wmf(raw: bytes) -> bool:
    return b'MathType' in raw[:4096] or b'MathType' in raw
