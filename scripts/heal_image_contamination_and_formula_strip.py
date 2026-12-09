# -*- coding: utf-8 -*-
"""全库图片污染、跨卷陈旧PNG覆盖、行内公式误剥及伪题/跨题URL统一治理脚本。

修复记录：
- 1.0.0 (2026-12-10):
  * 针对于 M182 / Q_MATH9_11B0CB0269 等暴露的 5 类系统性问题实施全库一次性治理与线上同步：
    1) 本地 24 套 stale_png (255 张 PNG < WMF mtime) 重转覆盖 + 3 个 0 字节图片从 hub 恢复；
    2) 线上 8 套 / 35 题 stale_png_hits 版本化重传 R2 穿透 CDN + M182 Q1 考点/rubric/结构彻底修正；
    3) 对照 orig.txt 无损恢复句中公式误剥进 svg_diagram 的题目；
    4) 清除 163 题 OCR 坏图（广告水印/分栏横幅/卷头横幅/整页二维码/解析截图），缺图残题与 10 题纯章节标题伪题置 deprecated；
    5) 修复 543 题跨题 QID 图片 URL 命名污染（R2 copy_object / 本地回源归属到当前 QID）；
    6) 修复 33 题题干括号泄答及 235 题选择题误挂解答题 rubric。
"""
__version__ = "1.0.0"

import argparse
import datetime
import hashlib
import json
import mimetypes
import os
import pathlib
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(HERE / "core") not in sys.path:
    sys.path.insert(0, str(HERE / "core"))

# 加载 .env
_env_file = HERE / ".env"
if _env_file.is_file():
    for _ln in _env_file.read_text(encoding="utf-8").splitlines():
        _ln = _ln.strip()
        if not _ln or _ln.startswith("#") or "=" not in _ln:
            continue
        _k, _v = _ln.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip().strip("\"'"))

import boto3
import core.turso_writer as tw
import convert_wmf_to_png as wmf_conv
import strip_watermark_images as swi

SCRATCH = pathlib.Path(r"C:\Users\zy\.gemini\antigravity\brain\f12079a4-0895-4be9-9a33-809f57987613\scratch")
BACKUP_ROOT = pathlib.Path(r"D:\zy\project\scheduled-outputs\question-bank\backups\fix_img_contamination_20261210")
CDN_BASE = os.getenv("R2_PUBLIC_URL", "https://test.zyddff.top").rstrip("/")

WORK_DIRS = {
    "数学": [HERE / "work_math9_scan" / "papers", HERE / "work_math8_scan" / "papers", HERE / "work_math7_scan" / "papers"],
    "物理": [HERE / "work_phys9_scan" / "papers", HERE / "work_phys8_scan" / "papers"],
    "化学": [HERE / "work_chem9_scan" / "papers", HERE / "work_chem_g1_scan" / "papers", HERE / "work_chem_g2_scan" / "papers"],
    "语文": [HERE / "work_chn9_scan" / "papers", HERE / "work_chn8_scan" / "papers", HERE / "work_chn7_scan" / "papers"],
    "英语": [HERE / "work_eng9_scan" / "papers"],
}

ALL_WORK_BASES = [
    HERE / "work_math9_scan" / "papers",
    HERE / "work_math8_scan" / "papers",
    HERE / "work_math7_scan" / "papers",
    HERE / "work_phys9_scan" / "papers",
    HERE / "work_phys8_scan" / "papers",
    HERE / "work_chem9_scan" / "papers",
    HERE / "work_chem_g1_scan" / "papers",
    HERE / "work_chem_g2_scan" / "papers",
    HERE / "work_chn9_scan" / "papers",
    HERE / "work_chn8_scan" / "papers",
    HERE / "work_eng9_scan" / "papers",
]

INLINE_IMG_STYLE = "display:inline-block;max-height:2.8em;vertical-align:-0.2em;margin:0 0.15em;width:auto;"
INLINE_IMG_CLASS = "inline-img qb-inline-formula"


def find_paper_dirs(subject: str, domain_slug: str):
    m = re.search(r"_([a-z]{1,4}\d+)$", (domain_slug or "").lower())
    pid = m.group(1).upper() if m else ""
    wdir = None
    if pid:
        for base in WORK_DIRS.get(subject, ALL_WORK_BASES):
            cand = base / pid
            if cand.is_dir():
                wdir = cand
                break
        hdir = HERE / "hub" / "repository" / subject / "papers" / pid
        if not hdir.is_dir():
            hdir = None
    else:
        hdir = None
    return pid, wdir, hdir


def slug_to_sub_pid(slug: str) -> tuple[str, str]:
    s = (slug or "").lower()
    m = re.search(r"_([a-z]{1,4}\d+)$", s)
    pid = m.group(1).upper() if m else ""
    if s.startswith("math"):
        return "数学", pid
    if s.startswith("phy"):
        return "物理", pid
    if s.startswith("chem"):
        return "化学", pid
    if s.startswith(("chi", "chn")):
        return "语文", pid
    if s.startswith("eng"):
        return "英语", pid
    return "", pid


def _clean_anchor_txt(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\s+", "", s)
    return s.replace("（", "(").replace("）", ")").replace("，", ",").replace("。", ".").replace("\uff1a", ":").replace("；", ";")


def _map_orig_to_stem_positions(stem: str):
    """建立归一化字符串到 stem 原位置的区间映射（避开 HTML 标签和 $...$ 内部）。"""
    norm_chars = []
    idx_map = []
    i = 0
    n = len(stem)
    in_math = False
    while i < n:
        if stem[i] == "<":
            j = stem.find(">", i)
            if j != -1:
                i = j + 1
                continue
        if stem[i] == "$" and (i == 0 or stem[i - 1] != "\\"):
            in_math = not in_math
        ch = stem[i]
        if ch.isspace() or ch == "\xa0":
            i += 1
            continue
        nc = {"（": "(", "）": ")", "，": ",", "。": ".", "\uff1a": ":", "；": ";"}.get(ch, ch)
        norm_chars.append((nc, in_math))
        idx_map.append((i, i + 1))
        i += 1
    return "".join(x[0] for x in norm_chars), idx_map, [x[1] for x in norm_chars]


def _locate_orig_block(orig_text: str, stem_clean: str, fn: str) -> str:
    lines = orig_text.splitlines()
    cand_idxs = [i for i, ln in enumerate(lines) if f"[IMG:{fn}]" in ln]
    if not cand_idxs:
        return ""
    if len(cand_idxs) == 1:
        idx = cand_idxs[0]
        start = idx
        while start > 0 and not re.match(r"^\s*(?:\d+[．.、]|[A-D][．.、]|[（(]?\d+[)）]?)", lines[start]):
            start -= 1
            if idx - start > 6:
                break
        return "\n".join(lines[start:idx + 2])
    norm_stem, _, _ = _map_orig_to_stem_positions(stem_clean)
    best_blk = ""
    best_score = -1
    for idx in cand_idxs:
        start = idx
        while start > 0 and not re.match(r"^\s*(?:\d+[．.、])", lines[start]):
            start -= 1
            if idx - start > 6:
                break
        blk = "\n".join(lines[start:idx + 2])
        nb = _clean_anchor_txt(re.sub(r"\[IMG:[^\]]+\]", "", blk))
        grams = {nb[k:k + 4] for k in range(max(0, len(nb) - 3))}
        score = sum(1 for g in grams if g in norm_stem)
        if score > best_score:
            best_score = score
            best_blk = blk
    return best_blk


def is_true_inline_in_orig(orig_text: str, stem: str, fn: str) -> tuple[bool, str, str]:
    """判断 [IMG:fn] 在 orig.txt 中是否确实是夹在题干句中的行内公式（非末尾/表格/选项图）。"""
    blk = _locate_orig_block(orig_text, stem, fn)
    if not blk:
        return False, "", ""
    # 排除表格单元格
    for ln in blk.splitlines():
        if f"[IMG:{fn}]" in ln and ("TABLE:" in ln or ln.lstrip().startswith(("[", "A．", "A.", "B．", "B.", "C．", "C.", "D．", "D."))):
            return False, "", ""
    tag = f"[IMG:{fn}]"
    pos = blk.find(tag)
    left_raw = re.sub(r"^\s*\d{1,2}\s*[．.、]\s*", "", blk[:pos])
    left_seg = _clean_anchor_txt(left_raw.split("[IMG:")[-1].split("]")[-1] if "[IMG:" in left_raw else left_raw)
    right_raw = blk[pos + len(tag):]
    # 截断到第一个其他图片标记或选项开头或换行后的题号
    right_cut = re.split(r"\[IMG:|(?:^|\n)\s*[A-D]\s*[．.、]|(?:^|\n)\s*\d{1,2}\s*[．.、]", right_raw)[0]
    right_seg = _clean_anchor_txt(right_cut)

    # 护栏：若右端为空（说明图在题干末尾，属于独立插图/流程图）则不能当句中公式
    if not right_seg:
        return False, left_seg, right_seg
    # 护栏：若左端为空且右端非紧接句中谓词/助词，多为题首独立配图
    if not left_seg and not re.match(r"^(?:,|是|的|与|和|为|等于|满足|在|中|溶液|图像|图象|如图)", right_seg):
        return False, left_seg, right_seg
    # 若左右以句号结束并紧接“①/如图/(1)”开头，也属段间独立流程/配图，保留 svg
    if left_seg.endswith(".") and re.match(r"^(?:[①②③(（]|结合|请|按)", right_seg):
        return False, left_seg, right_seg
    return True, left_seg, right_seg


def try_insert_inline_img_into_stem(stem: str, url: str, left_seg: str, right_seg: str) -> tuple[bool, str]:
    """安全地在 stem 唯一定位点插回行内公式 <img>，不破坏 HTML 与 LaTeX。"""
    img_tag = f'<img src="{url}" style="{INLINE_IMG_STYLE}" class="{INLINE_IMG_CLASS}" alt="公式">'
    norm_stem, idx_map, in_math_flags = _map_orig_to_stem_positions(stem)
    if not idx_map:
        return False, stem

    for l_len in (min(10, len(left_seg)), 6, 4, 2, 0):
        if len(left_seg) > 0 and l_len == 0:
            continue
        la = left_seg[-l_len:] if l_len > 0 else ""
        for r_len in (min(10, len(right_seg)), 6, 4, 2, 0):
            if len(right_seg) > 0 and r_len == 0:
                continue
            ra = right_seg[:r_len] if r_len > 0 else ""
            if not la and not ra:
                continue
            if not la:
                pat = r"^(.{0,2}?)" + re.escape(ra)
            else:
                pat = re.escape(la) + r"(.{0,3}?)" + re.escape(ra)
            matches = list(re.finditer(pat, norm_stem))
            if len(matches) == 1:
                m = matches[0]
                gap_start = m.start(1)
                gap_end = m.end(1)
                # 如果 gap 中本身已有占位字符（如多余标点），在 gap_start 处插；绝不插进 $...$ 里面
                pos_norm = gap_start
                if pos_norm < len(in_math_flags) and in_math_flags[pos_norm]:
                    continue
                if pos_norm == 0:
                    raw_pos = idx_map[0][0]
                elif pos_norm >= len(idx_map):
                    raw_pos = idx_map[-1][1]
                else:
                    # 尽量贴近左锚点末尾之后、或右锚点起始之前
                    raw_pos = idx_map[pos_norm][0]
                new_stem = stem[:raw_pos] + img_tag + stem[raw_pos:]
                return True, new_stem
    return False, stem


def _fn_matches_text(fn_or_url: str, target_text: str) -> bool:
    """匹配文件名（含 _v<6hex> 版本化变体）或完整 URL。"""
    if not fn_or_url or not target_text:
        return False
    if fn_or_url in target_text:
        return True
    if "/" not in fn_or_url and "." in fn_or_url:
        st, ext = os.path.splitext(fn_or_url)
        return bool(re.search(rf"(?:_|/){re.escape(st)}(?:_v[0-9a-f]{{6}})?{re.escape(ext)}(?:[?\"'\s<>]|$)", target_text, re.I))
    return False


def demote_block_img_to_inline(html_txt: str, fn_or_url: str) -> tuple[bool, str]:
    """把错误标成 qb-block-figure / display:block 的公式图改回 qb-inline-formula。"""
    changed = False

    def _repl(m):
        nonlocal changed
        tag = m.group(0)
        if not _fn_matches_text(fn_or_url, tag):
            return tag
        if "qb-block-figure" in tag or "display:block" in tag or "max-height:480px" in tag:
            src_m = re.search(r'src="([^"]+)"', tag)
            if src_m:
                changed = True
                return f'<img src="{src_m.group(1)}" style="{INLINE_IMG_STYLE}" class="{INLINE_IMG_CLASS}" alt="公式">'
        return tag

    out = re.sub(r"<img\b[^>]*>", _repl, html_txt)
    return changed, out


def remove_url_from_svg(svg_val, target_fn_or_url: str):
    """从 content.svg_diagram（str 或 JSON 数组串或 list）安全删除指定 URL/文件名。"""
    if not svg_val:
        return svg_val
    is_bad = lambda s: isinstance(s, str) and _fn_matches_text(target_fn_or_url, s)
    if isinstance(svg_val, list):
        kept = [s for s in svg_val if not is_bad(s)]
        return kept
    if isinstance(svg_val, str):
        sv = svg_val.strip()
        if sv.startswith("[") and sv.endswith("]"):
            try:
                arr = json.loads(sv)
                if isinstance(arr, list):
                    kept = [s for s in arr if not is_bad(s)]
                    if not kept:
                        return ""
                    return kept[0] if len(kept) == 1 else json.dumps(kept, ensure_ascii=False)
            except Exception:
                pass
        if is_bad(sv):
            return ""
    return svg_val


def get_svg_urls(svg_val) -> list[str]:
    if not svg_val:
        return []
    if isinstance(svg_val, list):
        return [str(x) for x in svg_val if x]
    sv = str(svg_val).strip()
    if sv.startswith("[") and sv.endswith("]"):
        try:
            arr = json.loads(sv)
            if isinstance(arr, list):
                return [str(x) for x in arr if x]
        except Exception:
            pass
    return [sv] if sv else []


def make_s3():
    return boto3.client(
        "s3",
        endpoint_url=f"https://{os.getenv('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com",
        aws_access_key_id=os.getenv("R2_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("R2_SECRET_ACCESS_KEY"),
    )


def upload_versioned_local_image(s3_client, bucket: str, domain_slug: str, qid: str, local_path: pathlib.Path, dry_run: bool) -> str:
    """将修复后的本地图片以 _v<md5[:6]> 版本化 Key 上传到 R2 穿透 CDN 缓存。"""
    data = local_path.read_bytes()
    md5_hex = hashlib.md5(data).hexdigest()[:6]
    ext = local_path.suffix.lower() or ".png"
    stem = local_path.stem
    # 剥离可能已带的版本后缀
    stem = re.sub(r"_v[0-9a-f]{6}$", "", stem)
    key = f"diagrams/{domain_slug}/{qid}_{stem}_v{md5_hex}{ext}"
    if not dry_run:
        ctype = mimetypes.guess_type(str(local_path))[0] or "image/png"
        s3_client.put_object(
            Bucket=bucket,
            Key=key,
            Body=data,
            ContentType=ctype,
            CacheControl="public, max-age=31536000, immutable",
        )
    return f"{CDN_BASE}/{key}"


def ensure_r2_key_for_cross_qid(
    s3_client,
    bucket: str,
    old_url: str,
    current_qid: str,
    dry_run: bool,
    head_cache: dict,
) -> tuple[bool, str]:
    """将 /diagrams/<dom>/<OTHER_QID>_<rest> 复制或回源上传为 <CURRENT_QID>_<rest>。"""
    m = re.match(r"^(https?://[^/]+)/(diagrams/([^/]+)/([^?\"'\\\s<>]+))(?:\?.*)?$", old_url)
    if not m:
        return False, old_url
    host, old_key, dom_slug, _full_fn = m.group(1), m.group(2), m.group(3), m.group(4)
    # 注意 Q_MATH9_199F105A03_image6.png 中 split 需按 Q_[A-Z0-9]+_[A-Z0-9]+ 拆
    m_qid = re.match(r"^(Q_[A-Z0-9]+_[0-9A-F]+)_(.*)$", m.group(4))
    if not m_qid:
        return False, old_url
    owner_qid, rest = m_qid.group(1), m_qid.group(2)
    if owner_qid == current_qid:
        return False, old_url

    new_key = f"diagrams/{dom_slug}/{current_qid}_{rest}"
    new_url = f"{CDN_BASE}/{new_key}"
    if dry_run:
        return True, new_url

    # 1. 若目标 new_key 已存在直接复用
    if new_key not in head_cache:
        try:
            s3_client.head_object(Bucket=bucket, Key=new_key)
            head_cache[new_key] = True
        except Exception:
            head_cache[new_key] = False
    if head_cache[new_key]:
        return True, new_url

    # 2. 尝试 R2 服务端 CopySource 直接复制到 current_qid 名下
    try:
        s3_client.head_object(Bucket=bucket, Key=old_key)
        s3_client.copy_object(
            Bucket=bucket,
            Key=new_key,
            CopySource={"Bucket": bucket, "Key": old_key},
            MetadataDirective="COPY",
        )
        head_cache[new_key] = True
        return True, new_url
    except Exception:
        pass

    # 3. 回退到本地工作区或 hub 查找基准文件名
    sub, pid = slug_to_sub_pid(dom_slug)
    base_fn = re.sub(r"_v[0-9a-f]{6}(?=\.[a-zA-Z]+$)", "", rest)
    is_sol = False
    if base_fn.startswith("sol_"):
        is_sol = True
        base_fn = base_fn[4:]
    _, wdir, hdir = find_paper_dirs(sub, dom_slug)
    subdirs = ("media_sol", "media_sol_hd", "media") if is_sol else ("media", "media_sol")
    for root in (wdir, hdir):
        if not root:
            continue
        for sd in subdirs:
            cand = root / sd / base_fn
            if cand.is_file() and cand.stat().st_size > 0:
                ctype = mimetypes.guess_type(str(cand))[0] or "image/png"
                s3_client.put_object(
                    Bucket=bucket,
                    Key=new_key,
                    Body=cand.read_bytes(),
                    ContentType=ctype,
                    CacheControl="public, max-age=31536000, immutable",
                )
                head_cache[new_key] = True
                return True, new_url
    return False, old_url


def step1_fix_local_media(dry_run: bool) -> dict:
    print("\n=== [阶段 1] 本地 0 字节图修复 & 24 套 stale_png 物理重转 ===")
    restored_zero = []
    for pid, fn in [("P031", "image13.png"), ("P147", "image63.png"), ("P164", "image16.png")]:
        w_fp = HERE / "work_phys9_scan" / "papers" / pid / "media" / fn
        h_fp = HERE / "hub" / "repository" / "物理" / "papers" / pid / "media" / fn
        if w_fp.is_file() and w_fp.stat().st_size == 0 and h_fp.is_file() and h_fp.stat().st_size > 0:
            if not dry_run:
                shutil.copy2(h_fp, w_fp)
            restored_zero.append(f"{pid}/{fn} ({h_fp.stat().st_size}B)")
    print(f"  0 字节损坏图从 hub 恢复: {len(restored_zero)} 个 -> {restored_zero}")

    stale_dirs = []
    sub_map = {
        "work_math9_scan": "数学", "work_math8_scan": "数学", "work_math7_scan": "数学",
        "work_phys9_scan": "物理", "work_phys8_scan": "物理",
        "work_chem9_scan": "化学", "work_chem_g1_scan": "化学", "work_chem_g2_scan": "化学",
        "work_chn9_scan": "语文", "work_chn8_scan": "语文", "work_eng9_scan": "英语",
    }
    for base in ALL_WORK_BASES:
        if not base.is_dir():
            continue
        sub = sub_map.get(base.parent.name, "")
        for pdir in sorted(base.iterdir()):
            mdir = pdir / "media"
            if not mdir.is_dir():
                continue
            stale_files = [
                mdir / (vf.stem + ".png")
                for vf in list(mdir.glob("*.wmf")) + list(mdir.glob("*.emf"))
                if (mdir / (vf.stem + ".png")).is_file()
                and (mdir / (vf.stem + ".png")).stat().st_mtime < vf.stat().st_mtime - 3600
            ]
            if stale_files:
                stale_dirs.append((pdir, sub, pdir.name, stale_files))

    converted_cnt = 0
    synced_hub_cnt = 0
    for pdir, sub, pid, stale_files in stale_dirs:
        res = wmf_conv.convert_dir(str(pdir), scale=6, dry_run=dry_run, rewrite=False, force=False)
        conv_n = len(res.get("converted", [])) + len(res.get("replaced_blurry", []))
        converted_cnt += conv_n
        # 把重转后的 png 同步回 hub/repository/<sub >/papers/<pid>/media/
        h_mdir = HERE / "hub" / "repository" / sub / "papers" / pid / "media"
        if h_mdir.is_dir():
            for pf in stale_files:
                if pf.is_file() and pf.stat().st_size > 0:
                    if not dry_run:
                        shutil.copy2(pf, h_mdir / pf.name)
                    synced_hub_cnt += 1
    # 全量校验并对齐 stale_png 涉及学科的 work -> hub media（防止此前重转过 work 后 hub 仍留旧 PNG）
    for base in ALL_WORK_BASES:
        if not base.is_dir():
            continue
        sub = sub_map.get(base.parent.name, "")
        for pdir in sorted(base.iterdir()):
            w_mdir = pdir / "media"
            h_mdir = HERE / "hub" / "repository" / sub / "papers" / pdir.name / "media"
            if not (w_mdir.is_dir() and h_mdir.is_dir()):
                continue
            for wf in list(w_mdir.glob("*.wmf")) + list(w_mdir.glob("*.emf")):
                wp = w_mdir / (wf.stem + ".png")
                hp = h_mdir / (wf.stem + ".png")
                if wp.is_file() and wp.stat().st_size > 0 and hp.is_file():
                    if hp.stat().st_mtime < wf.stat().st_mtime - 3600 or (wp.stat().st_size != hp.stat().st_size and wp.stat().st_mtime > hp.stat().st_mtime + 2.0):
                        if not dry_run:
                            shutil.copy2(wp, hp)
                        synced_hub_cnt += 1
    print(f"  24 套 stale_png 目录重转: 目录={len(stale_dirs)}, 重转触发={converted_cnt}, 同步hub={synced_hub_cnt}")
    return {"restored_zero": len(restored_zero), "stale_dirs": len(stale_dirs), "converted": converted_cnt}


def collect_target_candidates():
    """基于本地离线快照整理全部待修复 QID 及归类，零全表扫描 Turso。"""
    rows = {}
    with (SCRATCH / "turso_published_snapshot.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            rows[r["id"]] = r

    cand = json.load((SCRATCH / "turso_local_audit_candidates.json").open(encoding="utf-8"))
    ocr_rep = json.load((SCRATCH / "ocr_bad_images_report.json").open(encoding="utf-8"))

    # A. stale_png_hits: qid -> list of (sub, dom, pos, fn)
    stale_map = {}
    for qid, sub, dom, pos, fn in cand.get("stale_png_hits", []):
        stale_map.setdefault(qid, []).append((sub, dom, pos, fn))

    # B. inline_in_svg_hits: qid -> list of (sub, dom, fn)
    inline_map = {}
    for qid, sub, dom, fn in cand.get("inline_in_svg_hits", []):
        inline_map.setdefault(qid, []).append((sub, dom, fn))

    # C. ocr_bad_images: qid -> list of (sub, dom, pos, fn, cats) (白名单豁免 P033/image7, PEX043/image7)
    ocr_map = {}
    for h in ocr_rep.get("hits", []):
        p = h["path"]
        if ("P033" in p or "PEX043" in p) and "image7.png" in p:
            continue
        cats = tuple(h.get("cats", []))
        for qid, sub, dom, pos, fn in h.get("refs", []):
            ocr_map.setdefault(qid, []).append((sub, dom, pos, fn, cats))

    # D. 纯章节标题伪题 & 严重残缺无解废题 & 选择题括号泄答 & choice_wrong_rubric & cross_qid_img
    pseudo_qids = set()
    corrupted_unrecoverable_qids = set()
    choice_leak_qids = {}
    wrong_rubric_qids = set()
    cross_qid_set = set()

    # 精确极坏残缺模式（必须同时缺乏可恢复图且导致根本无法求解）
    pat_broken_unrecoverable = [
        re.compile(r"(?:^|[，,。；\s])则\s*的值(?:为|是)"),
        re.compile(r"x₁x₂[－-]x₁[－-]x₂＝[，,]"),
        re.compile(r"示数为\s*[，,。；]\s*(?:电流表|电压表|当开关|保持)"),
        re.compile(r"(?<![“”\"」』）\s])、的(?!确)"),
        re.compile(r"可得出与的关系式"),
        re.compile(r"二元一次方程的解是"),
    ]

    for qid, r in rows.items():
        c_str = r.get("content") or "{}"
        s_str = r.get("solution") or "{}"
        c = json.loads(c_str)
        sol = json.loads(s_str)
        stem = str(c.get("stem", ""))
        opts = c.get("options") or []
        qt = r.get("q_type", "")
        stem_plain = re.sub(r"<[^>]+>", "", stem).strip()

        # 伪题 (纯章节标题，包括带 (A卷)/(B卷) 的章节题头，排除带正常填空括号的题)
        if (not opts and len(stem_plain) <= 32
            and not re.search(r"[？?。！!_=＝]", stem_plain)
            and not re.search(r"[（(]\s*[)）]", stem_plain)
            and re.match(r"^(?:\d{1,2}(?:\.\d{1,2})*\s+[\u4e00-\u9fa5A-Za-z\-（）()\s]{2,26}|第[一二三四五六七八九十\d]+[章节单元]\s*\S{0,20})$", stem_plain)):
            pseudo_qids.add(qid)

        # 题干漏图/漏分式废题 (注：如果在 inline_map 里可从 orig 恢复则不判废)
        if qid not in inline_map and qid not in stale_map:
            t_no_img = re.sub(r"<img\b[^>]*>", "□", stem)
            t_no_img = re.sub(r"<[^>]+>", "", t_no_img)
            if any(p.search(t_no_img) for p in pat_broken_unrecoverable) and "□" not in t_no_img:
                corrupted_unrecoverable_qids.add(qid)
        # 特例：题干下划线内明确泄答（排除纯标点、下划线、英语题号46..55、甲乙丙丁、单一短横残迹）
        m_u = re.search(r"_{2,}<u>([^<]+)</u>_{2,}", stem)
        if m_u:
            u_inner = m_u.group(1).strip()
            ans_str = str(sol.get("answer", ""))
            if (u_inner
                and ("源卷未提供" in ans_str or not ans_str.strip())
                and not re.match(r"^(?:[．。.,、，；：?？△_\-﹣\s]+|\d{1,3}|[甲乙丙丁])$", u_inner)):
                corrupted_unrecoverable_qids.add(qid)

        # 选择题末尾括号直接带字母答案：(A) / ( B )
        if qt in ("single_choice", "multiple_choice"):
            m_leak = re.search(r"([（(]\s*([A-D])\s*[）)])\s*$", stem)
            if m_leak and re.search(r"(?:正确的?|是的?|为|经过|有|是)\s*" + re.escape(m_leak.group(1)) + r"\s*$", stem):
                choice_leak_qids[qid] = m_leak.group(2)

            rb = sol.get("rubric", "")
            if isinstance(rb, str) and "解答题" in rb:
                wrong_rubric_qids.add(qid)

        # 跨题 QID 图片污染 (注意只查归属 QID != 当前 qid)
        for blob in (c_str, s_str):
            for m_u in re.finditer(r"/diagrams/[^/]+/(Q_[A-Z0-9]+_[0-9A-F]+)_", blob):
                if m_u.group(1) != qid:
                    cross_qid_set.add(qid)
                    break

    all_qids = sorted(
        set(stale_map) | set(inline_map) | set(ocr_map)
        | pseudo_qids | corrupted_unrecoverable_qids | set(choice_leak_qids)
        | wrong_rubric_qids | cross_qid_set
    )
    return {
        "rows": rows,
        "stale_map": stale_map,
        "inline_map": inline_map,
        "ocr_map": ocr_map,
        "pseudo_qids": pseudo_qids,
        "corrupted_unrecoverable_qids": corrupted_unrecoverable_qids,
        "choice_leak_qids": choice_leak_qids,
        "wrong_rubric_qids": wrong_rubric_qids,
        "cross_qid_set": cross_qid_set,
        "all_qids": all_qids,
    }


def fetch_live_turso_records(qids: list[str]) -> dict[str, dict]:
    """分片 IN 点查 Turso 现行记录（零全表扫描）。"""
    out = {}
    cols = "id, subject, grade, domain, chapter_path, textbook_node_id, topic_ids, topic_names, q_type, difficulty, quality_score, content, solution, status, created_by"
    for i in range(0, len(qids), 80):
        chunk = qids[i:i + 80]
        ph = ",".join(["?"] * len(chunk))
        res = tw._exec(f"SELECT {cols} FROM questions WHERE id IN ({ph})", chunk, fetch=True)
        for row in res:
            out[row["id"]] = row
    return out


def main():
    parser = argparse.ArgumentParser(description="全库图片污染与公式断句统一治理脚本")
    parser.add_argument("--dry-run", action="store_true", help="仅预演统计，不修改本地文件、R2与Turso")
    parser.add_argument("--execute", action="store_true", help="正式执行写磁盘、上传R2与更新Turso")
    args = parser.parse_args()
    execute = bool(args.execute) and not bool(args.dry_run)
    dry_run = not execute

    print(f"=== 全库治理启动 ({'EXECUTE 正式执行' if execute else 'DRY-RUN 预演'}) ===")
    step1_fix_local_media(dry_run=dry_run)

    plan = collect_target_candidates()
    all_qids = plan["all_qids"]
    print(f"\n=== [阶段 2] 待治理目标 QID 汇总: {len(all_qids)} 题 ===")
    print(f"  - stale_png_hits: {len(plan['stale_map'])}")
    print(f"  - inline_in_svg 候选: {len(plan['inline_map'])}")
    print(f"  - ocr_bad_images 候选: {len(plan['ocr_map'])}")
    print(f"  - 纯章节标题伪题: {len(plan['pseudo_qids'])}")
    print(f"  - 源卷缺图/下划线泄答无解废题: {len(plan['corrupted_unrecoverable_qids'])}")
    print(f"  - 选择题括号泄答: {len(plan['choice_leak_qids'])}")
    print(f"  - 选择题错挂解答题rubric: {len(plan['wrong_rubric_qids'])}")
    print(f"  - 跨题QID图片引用: {len(plan['cross_qid_set'])}")

    live_rows = fetch_live_turso_records(all_qids)
    print(f"  从 Turso 点查取回现行记录: {len(live_rows)}/{len(all_qids)} (跳过已下架或不存在={len(all_qids) - len(live_rows)})")

    if execute:
        BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        bak_file = BACKUP_ROOT / f"turso_records_before_heal_{ts}.jsonl"
        with bak_file.open("w", encoding="utf-8") as bf:
            for qid in sorted(live_rows):
                bf.write(json.dumps(live_rows[qid], ensure_ascii=False) + "\n")
        print(f"  ✅ 线上修改前快照已备份至: {bak_file}")

    s3_client = make_s3()
    bucket = os.getenv("R2_BUCKET", "englishtest")
    head_cache = {}
    orig_cache = {}

    def load_orig(sub: str, dom_slug: str) -> str:
        key = (sub, dom_slug)
        if key not in orig_cache:
            _, wdir, hdir = find_paper_dirs(sub, dom_slug)
            txt = ""
            for d in (wdir, hdir):
                if d and (d / "orig.txt").is_file():
                    txt = (d / "orig.txt").read_text(encoding="utf-8", errors="ignore")
                    break
            orig_cache[key] = txt
        return orig_cache[key]

    updates = []  # list of (qid, update_dict, reasons)
    stats = {
        "deprecated_pseudo": 0,
        "deprecated_corrupted": 0,
        "deprecated_ocr_incomplete": 0,
        "stale_re_uploaded": 0,
        "inline_demoted_in_stem": 0,
        "inline_restored_anchor": 0,
        "inline_kept_as_fig": 0,
        "ocr_stripped_ok": 0,
        "choice_leak_cleaned": 0,
        "rubric_fixed": 0,
        "cross_qid_fixed": 0,
        "cross_qid_r2_missing": 0,
    }

    for qid in sorted(live_rows):
        row = live_rows[qid]
        if row.get("status") == "deprecated":
            continue
        sub = row.get("subject", "")
        qt = row.get("q_type", "")
        c = json.loads(row.get("content") or "{}")
        sol = json.loads(row.get("solution") or "{}")
        topic_ids = row.get("topic_ids")
        topic_names = row.get("topic_names")
        new_status = row.get("status", "published")
        changed = False
        reasons = []

        # ── A. 纯章节标题伪题 / 已知不可修复缺式废题 ──
        if qid in plan["pseudo_qids"]:
            new_status = "deprecated"
            changed = True
            stats["deprecated_pseudo"] += 1
            reasons.append("deprecated:pure_section_title")
            updates.append((qid, {"status": new_status}, reasons))
            continue

        if qid in plan["corrupted_unrecoverable_qids"]:
            new_status = "deprecated"
            changed = True
            stats["deprecated_corrupted"] += 1
            reasons.append("deprecated:unrecoverable_corrupted")
            updates.append((qid, {"status": new_status}, reasons))
            continue

        # ── B. stale_png_hits 重转版本化上传与结构修复（含 M182 Q1）──
        if qid in plan["stale_map"]:
            for _sub, dom_slug, pos, fn in plan["stale_map"][qid]:
                _, wdir, hdir = find_paper_dirs(_sub or sub, dom_slug)
                local_img = None
                for d in (wdir, hdir):
                    if d and (d / "media" / fn).is_file() and (d / "media" / fn).stat().st_size > 0:
                        local_img = d / "media" / fn
                        break
                if not local_img:
                    continue
                # 检查重转后的新图是否依然是水印/横幅/解析截图（排除 M182 等已变成干净公式的）
                if not dry_run:
                    if swi.is_watermark_image(str(local_img)) or swi.check_solution_screenshot_image(str(local_img))[0]:
                        reasons.append(f"stale_still_bad_after_conv:{fn}")
                        continue
                new_url = upload_versioned_local_image(s3_client, bucket, dom_slug, qid, local_img, dry_run=dry_run)
                stats["stale_re_uploaded"] += 1
                changed = True
                reasons.append(f"stale_reuploaded:{fn}")
                # 替换 content/solution 中对应旧 URL
                pat_old = re.compile(r'https?://[^"\s\]]+/' + re.escape(dom_slug) + r'/[^"\s\]]*' + re.escape(pathlib.Path(fn).stem) + r'(?:_v[0-9a-f]{6})?\.' + re.escape(pathlib.Path(fn).suffix.lstrip(".")))
                c_dump = pat_old.sub(new_url, json.dumps(c, ensure_ascii=False))
                c = json.loads(c_dump)
                sol_dump = pat_old.sub(new_url, json.dumps(sol, ensure_ascii=False))
                sol = json.loads(sol_dump)
                # 如果是选项误被打成了 qb-block-figure（例如 M182 Q1 选项 A/B），如果高度/文本属公式且不是独立装置图则转行内
                if pos.startswith("opt"):
                    opts = c.get("options") or []
                    o_idx = int(pos[3:]) if pos[3:].isdigit() else -1
                    if 0 <= o_idx < len(opts):
                        d_chg, new_o = demote_block_img_to_inline(str(opts[o_idx]), new_url)
                        if d_chg:
                            opts[o_idx] = new_o
                            c["options"] = opts

            # 特化修正 M182 Q1 (Q_MATH9_11B0CB0269) 的考点错挂与 rubric
            if qid == "Q_MATH9_11B0CB0269":
                topic_ids = json.dumps(["C_052"], ensure_ascii=False)
                topic_names = json.dumps(["因式分解法解方程"], ensure_ascii=False)
                sol["rubric"] = "单项选择题：选对得满分，选错或不选得0分。"
                reasons.append("m182_q1_topic_and_rubric_fixed")

        # ── C. 句中公式误剥入 svg_diagram 还原 ──
        if qid in plan["inline_map"]:
            for _sub, dom_slug, fn in plan["inline_map"][qid]:
                orig_txt = load_orig(_sub or sub, dom_slug)
                stem_str = str(c.get("stem", ""))
                # 先看 stem 中是否其实已经有该图（仅需去掉 qb-block-figure 样式 & 移出 svg）
                in_orig, l_seg, r_seg = is_true_inline_in_orig(orig_txt, stem_str, fn)
                if not in_orig:
                    stats["inline_kept_as_fig"] += 1
                    continue
                svg_urls = get_svg_urls(c.get("svg_diagram"))
                matched_url = next((u for u in svg_urls if fn in u or pathlib.Path(fn).stem in u), "")
                if _fn_matches_text(fn, stem_str) or (matched_url and matched_url in stem_str):
                    d_chg, new_stem = demote_block_img_to_inline(stem_str, fn)
                    if d_chg:
                        c["stem"] = new_stem
                    c["svg_diagram"] = remove_url_from_svg(c.get("svg_diagram"), matched_url or fn)
                    changed = True
                    stats["inline_demoted_in_stem"] += 1
                    reasons.append(f"inline_demoted_and_unsvg:{fn}")
                elif matched_url:
                    ok_ins, new_stem = try_insert_inline_img_into_stem(stem_str, matched_url, l_seg, r_seg)
                    if ok_ins:
                        c["stem"] = new_stem
                        c["svg_diagram"] = remove_url_from_svg(c.get("svg_diagram"), matched_url)
                        changed = True
                        stats["inline_restored_anchor"] += 1
                        reasons.append(f"inline_restored:{fn}")

        # ── D. OCR 坏图清除（跳过已被 stale 重转修复的同一 fn）──
        if qid in plan["ocr_map"]:
            repaired_stale_fns = {x[3] for x in plan["stale_map"].get(qid, [])}
            bad_fns = set()
            for _sub, dom_slug, pos, fn, cats in plan["ocr_map"][qid]:
                if fn in repaired_stale_fns:
                    continue
                bad_fns.add(fn)
            if bad_fns:
                stem_str = str(c.get("stem", ""))
                opts = list(c.get("options") or [])
                svg_val = c.get("svg_diagram")
                for bfn in bad_fns:
                    pat_img = re.compile(r'<img\b[^>]*\bsrc="[^"]*' + re.escape(pathlib.Path(bfn).stem) + r'(?:_v[0-9a-f]{6})?\.' + re.escape(pathlib.Path(bfn).suffix.lstrip(".")) + r'"[^>]*>', re.IGNORECASE)
                    new_stem = pat_img.sub("", stem_str)
                    if new_stem != stem_str:
                        stem_str = new_stem
                        changed = True
                    for idx_o, ov in enumerate(opts):
                        new_ov = pat_img.sub("", str(ov))
                        if new_ov != ov:
                            opts[idx_o] = new_ov
                            changed = True
                    new_svg = remove_url_from_svg(svg_val, bfn)
                    if new_svg != svg_val:
                        svg_val = new_svg
                        changed = True
                c["stem"] = stem_str
                c["options"] = opts
                c["svg_diagram"] = svg_val
                # 校验剔除后是否因缺失关键配图或选项为空而沦为残题
                opt_empty = any(
                    not re.sub(r"^[A-D]\s*[．.、]?\s*", "", re.sub(r"<[^>]+>", "", str(ov))).strip()
                    and "<img" not in str(ov).lower()
                    for ov in opts
                ) if qt in ("single_choice", "multiple_choice") else False
                other_svg = get_svg_urls(svg_val)
                other_stem_img = "<img" in stem_str.lower()
                needs_fig = any(k in stem_str for k in ("如图", "下图", "如图所示", "图所示", "右图", "左图")) and not other_svg and not other_stem_img
                if opt_empty or needs_fig:
                    new_status = "deprecated"
                    changed = True
                    stats["deprecated_ocr_incomplete"] += 1
                    reasons.append(f"deprecated:after_ocr_strip_incomplete({'opt_empty' if opt_empty else 'needs_fig'})")
                elif changed:
                    stats["ocr_stripped_ok"] += 1
                    reasons.append(f"ocr_stripped:{sorted(bad_fns)}")

        # ── E. 选择题括号泄答清洗 & 误挂解答题 rubric 修复 ──
        if qid in plan["choice_leak_qids"] and new_status == "published":
            ans_ch = plan["choice_leak_qids"][qid]
            stem_str = str(c.get("stem", ""))
            new_stem = re.sub(r"([（(]\s*" + re.escape(ans_ch) + r"\s*[）)])(\s*)$", r"（   ）\2", stem_str)
            if new_stem != stem_str:
                c["stem"] = new_stem
                changed = True
                stats["choice_leak_cleaned"] += 1
                reasons.append("choice_leak_cleaned")
                # 若原答案是占位词，补回真答案
                if "源卷未提供" in str(sol.get("answer", "")) or not str(sol.get("answer", "")).strip():
                    sol["answer"] = ans_ch

        if qid in plan["wrong_rubric_qids"] and new_status == "published":
            sol["rubric"] = "单项选择题：选对得满分，选错或不选得0分。" if qt == "single_choice" else "多项选择题：选对得满分，漏选或错选不得分。"
            changed = True
            stats["rubric_fixed"] += 1
            reasons.append("rubric_fixed")

        # ── F. 跨题 QID 图片 URL 隔离（归属到当前 qid）──
        if new_status == "published":
            c_json = json.dumps(c, ensure_ascii=False)
            s_json = json.dumps(sol, ensure_ascii=False)
            cross_urls = set()
            for blob in (c_json, s_json):
                for m_u in re.finditer(r"https?://[^\"'\\\s\]<>]+/diagrams/[^/]+/(Q_[A-Z0-9]+_[0-9A-F]+)_[^\"'\\\s\]<>]+", blob):
                    if m_u.group(1) != qid:
                        cross_urls.add(m_u.group(0))
            if cross_urls:
                fixed_any = False
                for old_u in sorted(cross_urls):
                    ok_cp, new_u = ensure_r2_key_for_cross_qid(s3_client, bucket, old_u, qid, dry_run=dry_run, head_cache=head_cache)
                    if ok_cp and new_u != old_u:
                        c_json = c_json.replace(old_u, new_u)
                        s_json = s_json.replace(old_u, new_u)
                        fixed_any = True
                    elif not ok_cp:
                        stats["cross_qid_r2_missing"] += 1
                if fixed_any:
                    c = json.loads(c_json)
                    sol = json.loads(s_json)
                    changed = True
                    stats["cross_qid_fixed"] += 1
                    reasons.append(f"cross_qid_fixed:{len(cross_urls)}")

        if changed:
            upd = {
                "content": json.dumps(c, ensure_ascii=False),
                "solution": json.dumps(sol, ensure_ascii=False),
                "status": new_status,
            }
            if topic_ids is not None:
                upd["topic_ids"] = topic_ids if isinstance(topic_ids, str) else json.dumps(topic_ids, ensure_ascii=False)
            if topic_names is not None:
                upd["topic_names"] = topic_names if isinstance(topic_names, str) else json.dumps(topic_names, ensure_ascii=False)
            updates.append((qid, upd, reasons))

    print("\n=== [阶段 3] 全库治理计划统计 ===")
    print(f"  待写入 Turso 更新总题数: {len(updates)}")
    for k, v in stats.items():
        print(f"    - {k}: {v}")

    # 打印抽样预览（包括 Q_MATH9_11B0CB0269 及各类样例）
    m182_item = [x for x in updates if x[0] == "Q_MATH9_11B0CB0269"]
    if m182_item:
        print("\n  [样本核验 Q_MATH9_11B0CB0269]:", m182_item[0][2])
        print("    content:", m182_item[0][1].get("content", ""))
        print("    topic_ids:", m182_item[0][1].get("topic_ids"), m182_item[0][1].get("topic_names"))

    for tag in ("inline_restored:", "inline_demoted_and_unsvg:", "deprecated:after_ocr_strip_incomplete", "cross_qid_fixed:", "choice_leak_cleaned"):
        samps = [x for x in updates if any(tag in r for r in x[2])][:3]
        print(f"\n  [样本 {tag}] count={sum(1 for x in updates if any(tag in r for r in x[2]))}")
        for q, u, rs in samps:
            c_preview = json.loads(u.get("content", "{}"))
            print(f"    {q} {rs}: stem={str(c_preview.get('stem',''))[:110]!r} | svg={str(c_preview.get('svg_diagram',''))[:70]!r}")

    print(f"\n  [全部 pseudo_qids ({len(plan['pseudo_qids'])})]:", sorted(plan["pseudo_qids"]))
    print(f"  [全部 corrupted_unrecoverable_qids ({len(plan['corrupted_unrecoverable_qids'])})]:")
    for q in sorted(plan["corrupted_unrecoverable_qids"]):
        r0 = live_rows.get(q) or {}
        st0 = json.loads(r0.get("content") or "{}").get("stem", "")
        print(f"    {q}: {st0[:75]!r}")

    if dry_run:
        print("\n⚠️ 当前为 DRY-RUN 模式，未修改 Turso 与本地 archive。确认无误后请加 --execute 执行。")
        return 0

    # ── 正式执行 Turso 批量写回 ──
    print("\n=== [阶段 4] 写入 Turso 线上数据库 ===")
    stmts = []
    for qid, upd, _ in updates:
        if list(upd.keys()) == ["status"]:
            stmts.append({"q": "UPDATE questions SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", "params": [upd["status"], qid]})
        elif "topic_ids" in upd:
            stmts.append({
                "q": "UPDATE questions SET content = ?, solution = ?, status = ?, topic_ids = ?, topic_names = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                "params": [upd["content"], upd["solution"], upd["status"], upd["topic_ids"], upd["topic_names"], qid],
            })
        else:
            stmts.append({
                "q": "UPDATE questions SET content = ?, solution = ?, status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                "params": [upd["content"], upd["solution"], upd["status"], qid],
            })
    tw.exec_many(stmts, batch=40)
    print(f"  ✅ Turso 已写入 {len(stmts)} 条更新")

    # ── 同步更新本地 hub/repository 与全量 mirror ──
    upd_map = {qid: upd for qid, upd, _ in updates}
    hub_updated_files = 0
    for jf in list((HERE / "hub" / "repository").glob("*/papers/*/*.jsonl")) + list((HERE / "hub" / "repository").glob("*/*_repo.jsonl")) + [HERE / "hub" / "repository" / "全量题库_turso_mirror.jsonl"]:
        if not jf.is_file():
            continue
        lines = jf.read_text(encoding="utf-8").splitlines()
        file_changed = False
        new_lines = []
        for ln in lines:
            if not ln.strip():
                continue
            try:
                rec = json.loads(ln)
            except Exception:
                new_lines.append(ln)
                continue
            rid = rec.get("question_id") or rec.get("id")
            if rid in upd_map:
                u = upd_map[rid]
                if "status" in u:
                    rec["status"] = u["status"]
                if "content" in u:
                    rec["content"] = json.loads(u["content"]) if isinstance(rec.get("content"), dict) else u["content"]
                if "solution" in u:
                    rec["solution"] = json.loads(u["solution"]) if isinstance(rec.get("solution"), dict) else u["solution"]
                if "topic_ids" in u:
                    rec["topic_ids"] = json.loads(u["topic_ids"]) if isinstance(rec.get("topic_ids"), list) else u["topic_ids"]
                if "topic_names" in u:
                    rec["topic_names"] = json.loads(u["topic_names"]) if isinstance(rec.get("topic_names"), list) else u["topic_names"]
                file_changed = True
                new_lines.append(json.dumps(rec, ensure_ascii=False))
            else:
                new_lines.append(ln)
        if file_changed:
            jf.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
            hub_updated_files += 1
    print(f"  ✅ 已同步更新本地 hub 归档 JSONL 文件数: {hub_updated_files}")

    # ── 写后线上精确回读验收 ──
    print("\n=== [阶段 5] 写后 Turso 线上精准回读校验 ===")
    updated_qids = [qid for qid, _, _ in updates]
    verified = fetch_live_turso_records(updated_qids)
    # 重新检查关键不变量
    v_cross = 0
    v_stale_m182 = True
    v_pseudo_pub = 0
    for qid, vr in verified.items():
        if vr.get("status") == "published":
            for blob in (vr.get("content") or "", vr.get("solution") or ""):
                for m_u in re.finditer(r"/diagrams/[^/]+/(Q_[A-Z0-9]+_[0-9A-F]+)_", blob):
                    if m_u.group(1) != qid:
                        v_cross += 1
        if qid in plan["pseudo_qids"] and vr.get("status") != "deprecated":
            v_pseudo_pub += 1
        if qid == "Q_MATH9_11B0CB0269":
            vc = json.loads(vr.get("content") or "{}")
            vs = json.loads(vr.get("solution") or "{}")
            print("  M182 Q1 线上回读:")
            print("    status:", vr.get("status"))
            print("    topic_ids:", vr.get("topic_ids"), vr.get("topic_names"))
            print("    svg_diagram:", repr(vc.get("svg_diagram")))
            print("    stem:", repr(vc.get("stem")))
            print("    options:", vc.get("options"))
            print("    rubric:", vs.get("rubric"))
            v_stale_m182 = (vc.get("svg_diagram") == "" and "qb-inline-formula" in vc.get("stem", "") and "_v" in vc.get("stem", ""))
    print(f"  线上回读校验: 已核对={len(verified)}/{len(updated_qids)}, 伪题未下架={v_pseudo_pub}, 跨题URL残留={v_cross}, M182_Q1达标={v_stale_m182}")
    return 0 if (v_pseudo_pub == 0 and v_cross == 0 and v_stale_m182) else 2


if __name__ == "__main__":
    sys.exit(main())
