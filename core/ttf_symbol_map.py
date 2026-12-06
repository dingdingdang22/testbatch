# -*- coding: utf-8 -*-
"""Symbol 字体码位 -> 真实 Unicode 映射（AT&T/Adobe Symbol 编码 + 字形存在性校验）。

Symbol 字体没有 (3,1) Unicode cmap，无法自反查，故用官方 Symbol 编码表作权威对照，
并用 cmap(3,0) 字形存在性校验，避免把字体缺字的码位误标成真实符号。
"""
import struct

SYMBOL_CODEPOINTS = {
    0x20: ' ', 0x21: '!', 0x22: '∀', 0x23: '#', 0x24: '∃', 0x25: '%', 0x26: '&',
    0x27: '∋', 0x28: '(', 0x29: ')', 0x2A: '∗', 0x2B: '+', 0x2C: ',', 0x2D: '−',
    0x2E: '.', 0x2F: '/', 0x30: '0', 0x31: '1', 0x32: '2', 0x33: '3', 0x34: '4',
    0x35: '5', 0x36: '6', 0x37: '7', 0x38: '8', 0x39: '9', 0x3A: ':', 0x3B: ';',
    0x3C: '<', 0x3D: '=', 0x3E: '>', 0x3F: '?',
    0x40: '≅', 0x41: 'Α', 0x42: 'Β', 0x43: 'Χ', 0x44: 'Δ', 0x45: 'Ε', 0x46: 'Φ',
    0x47: 'Γ', 0x48: 'Η', 0x49: 'Ι', 0x4A: 'ϑ', 0x4B: 'Κ', 0x4C: 'Λ', 0x4D: 'Μ',
    0x4E: 'Ν', 0x4F: 'Ο', 0x50: 'Π', 0x51: 'Θ', 0x52: 'Ρ', 0x53: 'Σ', 0x54: 'Τ',
    0x55: 'Υ', 0x56: 'ς', 0x57: 'Ω', 0x58: 'Ξ', 0x59: 'Ψ', 0x5A: 'Ζ',
    0x5B: '[', 0x5C: '∴', 0x5D: ']', 0x5E: '⊥', 0x5F: '_',
    0x60: '‾', 0x61: 'α', 0x62: 'β', 0x63: 'χ', 0x64: 'δ', 0x65: 'ε', 0x66: 'φ',
    0x67: 'γ', 0x68: 'η', 0x69: 'ι', 0x6A: 'ϕ', 0x6B: 'κ', 0x6C: 'λ', 0x6D: 'μ',
    0x6E: 'ν', 0x6F: 'ο', 0x70: 'π', 0x71: 'θ', 0x72: 'ρ', 0x73: 'σ', 0x74: 'τ',
    0x75: 'υ', 0x76: 'ϖ', 0x77: 'ω', 0x78: 'ξ', 0x79: 'ψ', 0x7A: 'ζ',
    0x7B: '{', 0x7C: '|', 0x7D: '}', 0x7E: '∼',
    0xA0: '€', 0xA1: 'ϒ', 0xA2: '′', 0xA3: '≤', 0xA4: '⁄', 0xA5: '∞', 0xA6: 'ƒ',
    0xA7: '♣', 0xA8: '♦', 0xA9: '♥', 0xAA: '♠', 0xAB: '↔', 0xAC: '←', 0xAD: '↑',
    0xAE: '→', 0xAF: '↓',
    0xB0: '°', 0xB1: '±', 0xB2: '″', 0xB3: '≥', 0xB4: '×', 0xB5: '∝', 0xB6: '∂',
    0xB7: '•', 0xB8: '÷', 0xB9: '≠', 0xBA: '≡', 0xBB: '≈', 0xBC: '…', 0xBD: '⏐',
    0xBE: '⎯', 0xBF: '↵',
    0xC0: 'ℵ', 0xC1: 'ℑ', 0xC2: 'ℜ', 0xC3: '℘', 0xC4: '⊗', 0xC5: '⊕', 0xC6: '∅',
    0xC7: '∩', 0xC8: '∪', 0xC9: '⊃', 0xCA: '⊇', 0xCB: '⊄', 0xCC: '⊂', 0xCD: '⊆',
    0xCE: '∈', 0xCF: '∉',
    0xD0: '∠', 0xD1: '∇', 0xD2: '®', 0xD3: '©', 0xD4: '™', 0xD5: '∏', 0xD6: '√',
    0xD7: '⋅', 0xD8: '¬', 0xD9: '∧', 0xDA: '∨', 0xDB: '⇔', 0xDC: '⇐', 0xDD: '⇑',
    0xDE: '⇒', 0xDF: '⇓',
    0xE0: '◊', 0xE1: '〈', 0xE2: '®', 0xE3: '©', 0xE4: '™', 0xE5: '∑', 0xE6: '⎛',
    0xE7: '⎜', 0xE8: '⎝', 0xE9: '⎡', 0xEA: '⎢', 0xEB: '⎣', 0xEC: '⎧', 0xED: '⎨',
    0xEE: '⎩', 0xEF: '⎪',
    0xF1: '〉', 0xF2: '∫', 0xF3: '⌠', 0xF4: '⎮', 0xF5: '⌡', 0xF6: '⎞', 0xF7: '⎟',
    0xF8: '⎠', 0xF9: '⎤', 0xFA: '⎥', 0xFB: '⎦', 0xFC: '⎫', 0xFD: '⎬', 0xFE: '⎭',
}


def _cmap_symbol_gid(path, code):
    """用 cmap(3,0) 查 glyph id；返回 0 表示字体缺该字形。"""
    d = open(path, 'rb').read()
    num = struct.unpack_from('>H', d, 4)[0]
    tabs = {}
    for i in range(num):
        off = 12 + i * 16
        tag = d[off:off + 4].decode('latin-1')
        toff, _tlen = struct.unpack_from('>II', d, off + 8)
        tabs[tag] = toff
    if 'cmap' not in tabs:
        return 0
    base = tabs['cmap']
    n = struct.unpack_from('>H', d, base + 2)[0]
    for i in range(n):
        off = base + 4 + i * 8
        pid, eid, soff = struct.unpack_from('>HHI', d, off)
        if (pid, eid) != (3, 0):
            continue
        sub = base + soff
        segx2 = struct.unpack_from('>H', d, sub + 6)[0]
        seg = segx2 // 2
        end_o = sub + 14
        start_o = end_o + segx2 + 2
        delta_o = start_o + segx2
        range_o = delta_o + segx2
        for j in range(seg):
            end = struct.unpack_from('>H', d, end_o + j * 2)[0]
            start = struct.unpack_from('>H', d, start_o + j * 2)[0]
            if start <= code <= end:
                delta = struct.unpack_from('>h', d, delta_o + j * 2)[0]
                roff = struct.unpack_from('>H', d, range_o + j * 2)[0]
                if roff == 0:
                    return (code + delta) & 0xFFFF
                gi = range_o + j * 2 + roff + (code - start) * 2
                if gi + 2 > len(d):
                    return 0
                g = struct.unpack_from('>H', d, gi)[0]
                return (g + delta) & 0xFFFF if g else 0
    return 0


def build_map(path=r'C:\Windows\Fonts\symbol.ttf'):
    """返回 {0xF000+code: unicode_str}，已剔除字体缺字的码位。

    ★ 必须用 PUA 码位 0xF000+code 查 cmap：
      Symbol 字体 cmap(3,0) 的覆盖区间实测为 0xF020–0xF0FF（不是 0x20–0xFF）。
      按裸 ASCII 查会全部命中不到 -> 映射表为空 -> 符号全变 ?。
    """
    out = {}
    for code, ch in SYMBOL_CODEPOINTS.items():
        if _cmap_symbol_gid(path, 0xF000 + code):
            out[0xF000 + code] = ch
    return out


if __name__ == '__main__':
    m = build_map()
    print('mapped=%d / %d' % (len(m), len(SYMBOL_CODEPOINTS)))
    for c in (0x2D, 0x2B, 0x3D, 0xB1, 0xB3, 0xD6, 0xE5, 0x5C, 0xD7, 0x3C):
        print('  F0%02X -> %r' % (c, m.get(0xF000 + c)))
