# -*- coding: utf-8 -*-
"""公式回译缓存层：把 media/imageN.png 映射到源 WMF 回译出的公式文本。

设计要点（遵守最小读取铁律）：
  * 按卷级缓存：同一套卷的 100+ 张图只解析一次，进程内 dict 命中即返回；
  * 懒加载：只有调用方需要（构建质检 payload / 抽检）时才解析；
  * 缺源不报错：找不到源 docx 或该图本就是插图（.png 源）时返回 None，
    由调用方按「非公式图」处理，绝不因此让质检链路失败。

对外接口：
  get_paper_formulas(paper) -> dict {imageN: text} | None
  get_formula_text(q)       -> dict {imageN.png: 回译文本}（只含有文字的公式图）
"""
import json
import os
import re
import threading
import zipfile

_PAPERS = r'D:\zy\project\testbatch\work_math9_scan\papers'
_SRC_ROOT = r'D:\BaiduSyncdisk\数学\M13-1初中数学人教版试卷\9上初中数学试卷'

_CACHE = {}
_LOCK = threading.Lock()


def _engine():
    try:
        import core.wmf_math_text as W
        return W
    except ImportError:
        import sys
        sys.path.insert(0, r'D:\zy\project\testbatch')
        import core.wmf_math_text as W
        return W


def get_paper_formulas(paper):
    """返回 {imageN: 公式文本}；无法定位源卷时返回 None。"""
    if not paper:
        return None
    with _LOCK:
        if paper in _CACHE:
            return _CACHE[paper]
    out = None
    try:
        meta_fp = os.path.join(_PAPERS, paper, 'paper_meta.json')
        if os.path.isfile(meta_fp):
            meta = json.load(open(meta_fp, encoding='utf-8'))
            todo = (meta.get('todo_orig') or '').replace('/', '\\')
            src = os.path.join(_SRC_ROOT, todo)
            if os.path.isfile(src):
                W = _engine()
                z = zipfile.ZipFile(src)
                out = {}
                for name in z.namelist():
                    if not name.startswith('word/media/'):
                        continue
                    if not name.lower().endswith('.wmf'):
                        continue
                    m = re.search(r'image(\d+)\.wmf$', name)
                    if not m:
                        continue
                    try:
                        out[m.group(1)] = W.extract_wmf_text(z.read(name))['text']
                    except Exception:
                        out[m.group(1)] = ''
    except Exception:
        out = None
    with _LOCK:
        _CACHE[paper] = out
    return out


def get_formula_text(q):
    """按题目返回 {imageN.png: 公式文本}，供质检 payload 展示公式内容。"""
    prov = q.get('_provenance') or {}
    formulas = get_paper_formulas(prov.get('paper'))
    if not formulas:
        return {}
    c = q.get('content') or {}
    s = q.get('solution') or {}
    blobs = [str(c.get('stem') or '')]
    blobs.extend(str(o) for o in (c.get('options') or []))
    blobs.append(str(s.get('answer') or ''))
    blobs.append(str(s.get('explanation') or ''))
    for sq in (c.get('sub_questions') or []):
        blobs.append(str(sq.get('stem') or ''))
        blobs.append(str(sq.get('answer') or ''))
    names = set()
    for b in blobs:
        names.update(re.findall(r'media/(?:image)?(\d+)\.png', b))
    out = {}
    for n in sorted(names, key=lambda x: int(x) if x.isdigit() else 0):
        t = formulas.get(n)
        if t and t.strip():
            out['image%s.png' % n] = t
    return out
