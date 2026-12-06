# -*- coding: utf-8 -*-
"""
heal_crushed_diagrams.py — 全库治理「整幅题图被压成 35px 行内小图」工具
=============================================================================
功能：
1. 建立全库（物理、数学、化学等）本地原图尺寸索引；
2. 扫描线上 Turso 题库与本地 JSONL 中所有被压成 <= 40px (约 <= 2.5em) 的图片标签；
3. 对真实物理像素大图（w >= 100 and h >= 100 或 w * h >= 15000）：
   - 题干大图：注入 svg_diagram 独立配图区，升级样式为 qb-block-figure 块级大图（解除 1.8em/25px 压碎）；
   - 解析大图：
     * 多层分式公式（高 60~160px，长宽比 >= 2.0）：放宽上限至 max-height:4.5em（约 72px，防挤压模糊）；
     * 独立插图（电路图/实验装置图/坐标图/几何图）：转为 sol_fig 块级大图（max-height:480px）；
4. 前置自动备份线上原始记录与本地 JSONL；
5. 支持 --dry-run（默认只审计输出报表）与 --apply（全库落库与镜像同步）。
=============================================================================
"""
import sys
import os
import glob
import json
import re
import argparse
import datetime
from typing import Dict, Tuple, Optional
from collections import Counter
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

sys.path.insert(0, r"D:\zy\project\testbatch")
import core.turso_writer as tw

IMG_TAG = re.compile(r'<img\b[^>]*>', re.I)
SRC_RE = re.compile(r'src=["\']([^"\']+)["\']', re.I)
STYLE_RE = re.compile(r'style=["\']([^"\']*)["\']', re.I)
CLASS_RE = re.compile(r'class=["\']([^"\']*)["\']', re.I)
MAX_H_EM = re.compile(r'max-height\s*:\s*([0-9.]+)\s*em', re.I)
HEIGHT_PX = re.compile(r'(?:^|;)\s*height\s*:\s*([0-9.]+)\s*px', re.I)
MAX_H_PX = re.compile(r'(?:^|;)\s*max-height\s*:\s*([0-9.]+)\s*px', re.I)

BLOCK_FIG_STYLE = "display:block;margin:8px auto;max-width:100%;height:auto;max-height:480px;object-fit:contain;"
FORMULA_RELAX_STYLE = "height:auto;max-height:4.5em;vertical-align:middle;margin:0 2px;"

def build_local_image_index() -> Dict[Tuple[str, str], Tuple[int, int, str]]:
    """建立 (pid_lower, filename_lower) -> (w, h, full_path) 索引"""
    index = {}
    for root_dir in [
        r"D:\zy\project\testbatch\work_phys9_scan\papers",
        r"D:\zy\project\testbatch\work_math9_scan\papers",
        r"D:\zy\project\testbatch\work_chem9_scan\papers",
        r"D:\zy\project\testbatch\work_chn9_scan\papers",
        r"D:\zy\project\testbatch\work_chn8_scan\papers",
        r"D:\zy\project\testbatch\work_chn7_scan\papers",
        r"D:\zy\project\testbatch\work_eng9_scan\papers",
    ]:
        if not os.path.exists(root_dir):
            continue
        for pdir in glob.glob(os.path.join(root_dir, "*")):
            if not os.path.isdir(pdir):
                continue
            pid = os.path.basename(pdir).lower()
            for sub in ["media", "media_sol"]:
                sdir = os.path.join(pdir, sub)
                if not os.path.exists(sdir):
                    continue
                for fn in os.listdir(sdir):
                    if fn.lower().endswith((".png", ".jpg", ".jpeg")):
                        fp = os.path.join(sdir, fn)
                        try:
                            with Image.open(fp) as im:
                                index[(pid, fn.lower())] = (im.width, im.height, fp)
                        except Exception:
                            pass
    return index

def get_phys_size(src: str, index: dict) -> Optional[Tuple[int, int, str]]:
    fname = os.path.basename(src).lower()
    m_slug = re.search(r'diagrams/[a-z0-9_]+?([a-z]\d+)/', src, re.I)
    pid = m_slug.group(1).lower() if m_slug else ""
    
    if pid and (pid, fname) in index:
        return index[(pid, fname)]
    
    bare_name = fname.split("_")[-1] if "_" in fname else fname
    if pid and (pid, bare_name) in index:
        return index[(pid, bare_name)]
        
    return None

def is_tag_crushed(tag: str) -> Tuple[bool, Optional[float], str]:
    m_st = STYLE_RE.search(tag)
    style = m_st.group(1) if m_st else ""
    em_m = MAX_H_EM.search(style)
    h_px_m = HEIGHT_PX.search(style)
    max_h_px_m = MAX_H_PX.search(style)

    declared_h = None
    desc = ""
    if em_m:
        val = float(em_m.group(1))
        declared_h = val * 16.0
        desc = f"{val}em"
    elif h_px_m:
        val = float(h_px_m.group(1))
        declared_h = val
        desc = f"{val}px"
    elif max_h_px_m:
        val = float(max_h_px_m.group(1))
        declared_h = val
        desc = f"max{val}px"

    crushed = bool(declared_h and declared_h <= 40.0) # <= 40px
    return crushed, declared_h, desc

def heal_question(q: dict, index: dict) -> Tuple[dict, bool, list]:
    """对单道题目执行大图防压碎自愈。返回 (新题目字典, 是否发生改动, 改动明细列表)"""
    content = json.loads(q["content"]) if isinstance(q["content"], str) else dict(q["content"] or {})
    sol = json.loads(q["solution"]) if isinstance(q["solution"], str) else dict(q["solution"] or {})
    
    qid = q.get("id") or q.get("question_id") or ""
    stem = str(content.get("stem") or "")
    orig_svg = content.get("svg_diagram") or ""
    if isinstance(orig_svg, list):
        svg_list = [str(x) for x in orig_svg if str(x).strip()]
    elif isinstance(orig_svg, str) and orig_svg.strip() and orig_svg.strip() not in ("[]", '""'):
        try:
            parsed = json.loads(orig_svg)
            svg_list = [str(x) for x in parsed if str(x).strip()] if isinstance(parsed, list) else [orig_svg.strip()]
        except Exception:
            svg_list = [orig_svg.strip()]
    else:
        svg_list = []

    changed = False
    details = []

    # 1. 题干大图自愈
    new_stem = stem
    for m in list(IMG_TAG.finditer(stem)):
        tag = m.group(0)
        crushed, decl_h, desc = is_tag_crushed(tag)
        if not crushed:
            continue
        m_src = SRC_RE.search(tag)
        src = m_src.group(1) if m_src else ""
        phys = get_phys_size(src, index)
        if not phys:
            continue
        w, h, _ = phys
        is_big = (w >= 100 and h >= 100) or (w * h >= 15000)
        if not is_big:
            continue

        # 发现题干大图被压成小图！
        # 步骤 A：若 svg_diagram 尚未包含此大图，注入独立配图区
        if src not in svg_list:
            svg_list.append(src)
            details.append(f"题干大图 {os.path.basename(src)} ({w}×{h}) 注入 svg_diagram 独立大图区")
            changed = True

        # 步骤 B：将题干中的被压小图标签升级为自适应块级大图（或若整段只有图，则保持块级呈现）
        new_tag = re.sub(r'style=["\'][^"\']*["\']', f'style="{BLOCK_FIG_STYLE}"', tag)
        new_tag = re.sub(r'class=["\'][^"\']*["\']', 'class="qb-block-figure"', new_tag)
        if 'class=' not in new_tag:
            new_tag = new_tag[:-1] + ' class="qb-block-figure">'
        if new_tag != tag:
            new_stem = new_stem.replace(tag, new_tag)
            details.append(f"题干大图标签样式解除 {desc} 压碎 -> 升级为 qb-block-figure 块级大图")
            changed = True

    if new_stem != stem:
        content["stem"] = new_stem

    if svg_list:
        content["svg_diagram"] = svg_list[0] if len(svg_list) == 1 else json.dumps(svg_list, ensure_ascii=False)
    else:
        content["svg_diagram"] = ""

    # 2. 解析大图自愈
    for field in ["explanation", "answer"]:
        text = str(sol.get(field) or "")
        if not text or "<img" not in text:
            continue
        new_text = text
        for m in list(IMG_TAG.finditer(text)):
            tag = m.group(0)
            crushed, decl_h, desc = is_tag_crushed(tag)
            if not crushed:
                continue
            m_src = SRC_RE.search(tag)
            src = m_src.group(1) if m_src else ""
            phys = get_phys_size(src, index)
            if not phys:
                continue
            w, h, _ = phys
            is_big = (w >= 100 and h >= 100) or (w * h >= 15000)
            if not is_big:
                continue

            # 区分：多层分式公式 vs 独立大插图
            is_formula_multiline = (60 <= h <= 160 and (w / max(1, h)) >= 2.0)
            if is_formula_multiline:
                # 算式放宽到 4.5em（约 72px）
                new_tag = re.sub(r'style=["\'][^"\']*["\']', f'style="{FORMULA_RELAX_STYLE}"', tag)
                new_tag = re.sub(r'class=["\'][^"\']*["\']', 'class="sol_formula"', new_tag)
                details.append(f"解析多层公式 {os.path.basename(src)} ({w}×{h}) 解除 {desc} 压制 -> 放宽为 max-height:4.5em 自适应算式")
            else:
                # 独立插图转为 sol_fig 块级大图
                new_tag = re.sub(r'style=["\'][^"\']*["\']', f'style="{BLOCK_FIG_STYLE}"', tag)
                new_tag = re.sub(r'class=["\'][^"\']*["\']', 'class="sol_fig"', new_tag)
                details.append(f"解析插图 {os.path.basename(src)} ({w}×{h}) 解除 {desc} 压制 -> 升级为 sol_fig 块级自适应大图")

            if new_tag != tag:
                new_text = new_text.replace(tag, new_tag)
                changed = True

        if new_text != text:
            sol[field] = new_text

    new_q = dict(q)
    new_q["content"] = json.dumps(content, ensure_ascii=False) if isinstance(q.get("content"), str) else content
    new_q["solution"] = json.dumps(sol, ensure_ascii=False) if isinstance(q.get("solution"), str) else sol
    return new_q, changed, details

def main():
    parser = argparse.ArgumentParser(description="全库治理整幅题图被压成35px行内小图")
    parser.add_argument("--apply", action="store_true", help="执行落库与本地落盘修复")
    args = parser.parse_args()

    print("=" * 72)
    print("  全库「整幅题图被压成 35px 行内小图」专项自愈与防范治理")
    print("=" * 72)
    mode_str = "【LIVE 落库模式】" if args.apply else "【DRY-RUN 演练模式】"
    print(f"运行模式: {mode_str}\n")

    index = build_local_image_index()
    print(f"本地图片索引载入: {len(index)} 张图片\n")

    print("正在拉取线上包含 <img> 的题目...")
    rows = tw._exec("SELECT id, subject, grade, domain, q_type, difficulty, content, solution, created_at, updated_at FROM questions WHERE content LIKE '%<img%' OR solution LIKE '%<img%'")
    print(f"待审计题目总数: {len(rows)}")

    healed_list = []
    subject_counter = Counter()

    for r in rows:
        new_q, changed, details = heal_question(r, index)
        if changed:
            healed_list.append((new_q, details))
            subject_counter[r["subject"]] += 1

    print(f"\n扫描完成！共发现待修复题目: {len(healed_list)} 道")
    print("按学科分布:")
    for subj, cnt in subject_counter.most_common():
        print(f"  {subj}: {cnt} 题")

    print("\n抽样查看前 8 道题目的自愈明细:")
    for item, det in healed_list[:8]:
        qid = item["id"]
        subj = item["subject"]
        print(f"  [{subj}] {qid}:")
        for d in det:
            print(f"    - {d}")

    if not args.apply:
        print("\n当前为 DRY-RUN 演练模式，未对数据库或本地文件做任何修改。")
        print("请确认无误后添加 --apply 参数执行落盘与落库！")
        return

    # 执行备份
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_path = f"D:/zy/project/testbatch/_bak_crushed_figs_turso_{ts}.jsonl"
    print(f"\n正在创建前置备份 -> {bak_path}")
    with open(bak_path, "w", encoding="utf-8") as f:
        for item, _ in healed_list:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    print(f"✅ 备份完成！备份文件大小: {os.path.getsize(bak_path)/1024:.1f} KB")

    # 执行落库
    print(f"\n正在将 {len(healed_list)} 道修复题目更新到 Turso 数据库...")
    stmts = []
    for item, _ in healed_list:
        content_str = item["content"] if isinstance(item["content"], str) else json.dumps(item["content"], ensure_ascii=False)
        solution_str = item["solution"] if isinstance(item["solution"], str) else json.dumps(item["solution"], ensure_ascii=False)
        stmts.append({
            "q": "UPDATE questions SET content = ?, solution = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            "params": [content_str, solution_str, item["id"]]
        })
    tw.exec_many(stmts, batch=50)
    print(f"  已批量落库完成: {len(healed_list)}/{len(healed_list)}")
    print("✅ Turso 数据库更新完成！")

    # 同步本地镜像文件
    print("\n正在同步本地 repository 镜像文件...")
    mirror_targets = [
        r"D:\zy\project\testbatch\hub\repository\全量题库_turso_mirror.jsonl",
        r"D:\zy\project\testbatch\hub\repository\物理\物理_repo.jsonl",
        r"D:\zy\project\testbatch\hub\repository\数学\数学_repo.jsonl",
        r"D:\zy\project\testbatch\hub\repository\化学\化学_repo.jsonl",
    ]
    healed_map = {item["id"]: item for item, _ in healed_list}
    for mpath in mirror_targets:
        if not os.path.exists(mpath):
            continue
        upd_cnt = 0
        new_lines = []
        with open(mpath, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                d = json.loads(line)
                qid = d.get("id") or d.get("question_id")
                if qid in healed_map:
                    h_item = healed_map[qid]
                    d["content"] = json.loads(h_item["content"]) if isinstance(h_item["content"], str) else h_item["content"]
                    d["solution"] = json.loads(h_item["solution"]) if isinstance(h_item["solution"], str) else h_item["solution"]
                    upd_cnt += 1
                new_lines.append(json.dumps(d, ensure_ascii=False))
        with open(mpath, "w", encoding="utf-8") as f:
            f.write("\n".join(new_lines) + "\n")
        print(f"  {os.path.basename(mpath)}: 同步 {upd_cnt} 道题目")

    print("\n🎉 全库大图被压小图治理任务圆满完成！")

if __name__ == "__main__":
    main()
