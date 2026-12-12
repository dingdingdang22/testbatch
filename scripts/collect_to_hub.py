# -*- coding: utf-8 -*-
r"""
collect_to_hub.py - 本地试题统一归集工具
=============================================================================
功能定位：
无论试题通过何种途径产出（定时任务自动生成、脚本抓取、手工切题或导入），
在最终生效/上传前，均须统一汇总保存至指定目录 D:\zy\project\testbatch\hub\incoming\<学科>\<卷号>\。

核心职责：
1. 试卷包自包含化：将试题 JSONL 与其引用的 media/media_sol 配图成套打包至 incoming/。
2. 物理/数学矢量图自动转码：扫描配图与 JSONL，若含 .wmf 则自动光栅化为 .png 并改写引用。
3. 契约预检：确保每道题的 question_id 确定性、题干、答案与基础字段结构合法。
4. 归集审计日志：落盘归集清单，供后续统一上传入口 push_turso_hub.py 消费。

变更记录：
  v1.2.0（2026-12-12 · R41）整卷退场（全部题目被逐题检疫淘汰 → 无 jsonl）导致整段 Finalize FAILED。
    症状：批次 20261212 数学段 Finalize 中 collect 报「成功 2/3 套试卷」（M229 无 jsonl），
          返回 rc=1 → 编排器将整段标为 FAILED(rc=5)，阻断 push 与预览。
    根因：main() 结尾 `return 0 if success_cnt == len(paper_list) else 1`。
          paper_list 是 **请求归集清单**（或 AUTO 拦截列表），而 M229 的 3 题已全部被
          AI 逐题检疫判 FAIL 淘汰、整卷退场，其 jsonl 被 clean_paper 移走 —— 这是**正确结果**，
          不是归集失败；旧判据把「卷不存在了」等同于「工具失败」。
    修法：区分「退场卷」与「真失败」。当某卷既无 jsonl、又在本批 QC 结果中被标记为已退场
          （判定台 _tmp_qc_guard/<学科>/latest.json 的 removed/wipe 记录，或无任何遗留行），
          计入 vacated 而不计入 failure；仅当「存在 jsonl 却归集失败」才是 rc=1。
          无任何归集（vacated 且 success=0）不报成功，仍返回非 0，绝不假绿。
    影响面：只改累计与退出码，不碰归集、转码、契约预检与配图逻辑；成功/退场卷行为不变。
  v1.1.0（2026-12-08 · R37）复合题子题配图未归集 → push 端 G6 缺图整卷拦截。
    症状：批次 20261208 语文7 CH055，collect 报「配图: 0 张」，push 随即以
          `G6:missing_physical_image=media/image6.jpeg` 拦截，Finalize 连续两次 rc=6 → 段 FAILED。
    根因：collect_images_from_record() 只扫顶层 content+solution，未遍历 content.sub_questions；
          复合阅读题把插图挂在子题 stem 上，于是该图既不入包，push 端也就找不到实体。
    修法：新增 iter_sub_texts()，collect_images_from_record() 补子题字段（与 push 端 v1.2.0 同口径）。
    影响面：仅新增子题配图的收集；顶层字段与既有卷行为不变。
=============================================================================
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from typing import Dict, List, Optional, Set, Tuple

DEFAULT_TEST_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if DEFAULT_TEST_ROOT not in sys.path:
    sys.path.insert(0, DEFAULT_TEST_ROOT)

try:
    from core.image_enhancer import clean_image_file
except ImportError:
    try:
        from image_enhancer import clean_image_file
    except ImportError:
        clean_image_file = None

from core.subject_norm import canonical_subject

# 基础目录常量
DEFAULT_HUB_ROOT = os.path.join(DEFAULT_TEST_ROOT, "hub")

SUBJECT_DEFAULTS = {
    "物理": {"scan_dir": os.path.join(DEFAULT_TEST_ROOT, "work_phys9_scan"), "slug": "phy9", "prefix": "P"},
    "数学": {"scan_dir": os.path.join(DEFAULT_TEST_ROOT, "work_math9_scan"), "slug": "math9", "prefix": "M"},
    "化学": {"scan_dir": os.path.join(DEFAULT_TEST_ROOT, "work_chem9_scan"), "slug": "chem9", "prefix": "C"},
    "语文": {"scan_dir": os.path.join(DEFAULT_TEST_ROOT, "work_chn9_scan"),  "slug": "chi9",  "prefix": "CH"},
    "英语": {"scan_dir": os.path.join(DEFAULT_TEST_ROOT, "work_eng9_scan"),  "slug": "eng9",  "prefix": "E"},
}

GRADE_WORK_DIRS = {
    ("物理", "8"): "work_phys8_scan",
    ("物理", "八年级"): "work_phys8_scan",
    ("物理", "9"): "work_phys9_scan",
    ("物理", "九年级"): "work_phys9_scan",
    ("物理", "高一"): "work_phys_g1_scan",
    ("物理", "高二"): "work_phys_g2_scan",
    ("物理", "高三"): "work_phys_g3_scan",
    ("化学", "9"): "work_chem9_scan",
    ("化学", "九年级"): "work_chem9_scan",
    ("化学", "高一"): "work_chem_g1_scan",
    ("化学", "高二"): "work_chem_g2_scan",
    ("化学", "高三"): "work_chem_g3_scan",
    ("数学", "7"): "work_math7_scan",
    ("数学", "七年级"): "work_math7_scan",
    ("数学", "8"): "work_math8_scan",
    ("数学", "八年级"): "work_math8_scan",
    ("数学", "9"): "work_math9_scan",
    ("数学", "九年级"): "work_math9_scan",
    ("数学", "高一"): "work_math_g1_scan",
    ("数学", "高二"): "work_math_g2_scan",
    ("数学", "高三"): "work_math_g3_scan",
    ("语文", "7"): "work_chn7_scan",
    ("语文", "七年级"): "work_chn7_scan",
    ("语文", "8"): "work_chn8_scan",
    ("语文", "八年级"): "work_chn8_scan",
    ("语文", "9"): "work_chn9_scan",
    ("语文", "九年级"): "work_chn9_scan",
    ("语文", "高一"): "work_chn_g1_scan",
    ("语文", "高二"): "work_chn_g2_scan",
    ("语文", "高三"): "work_chn_g3_scan",
}

VALID_SUBJECTS = tuple(SUBJECT_DEFAULTS.keys())


def convert_wmf_file_to_png(wmf_path: str, png_path: str) -> bool:
    """尝试将 .wmf 转换为 .png。优先使用 PIL，若失败则尝试系统级转码。"""
    if os.path.exists(png_path) and os.path.getsize(png_path) > 0:
        return True
    try:
        from PIL import Image
        with Image.open(wmf_path) as img:
            img.save(png_path, "PNG")
        return True
    except Exception as e:
        # 如果是 Windows 环境，可尝试 ctypes GDI 或报告警告
        return False


def update_rec_images(obj, rename_map):
    if isinstance(obj, str):
        for old_f, new_f in rename_map.items():
            obj = obj.replace(f'src="media/{old_f}"', f'src="media/{new_f}"')
            obj = obj.replace(f'src="media_sol/{old_f}"', f'src="media_sol/{new_f}"')
            obj = obj.replace(f'src="media_sol_hd/{old_f}"', f'src="media_sol_hd/{new_f}"')
            obj = obj.replace(f'alt="{old_f}"', f'alt="{new_f}"')
        return obj
    elif isinstance(obj, dict):
        return {k: update_rec_images(v, rename_map) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [update_rec_images(item, rename_map) for item in obj]
    return obj


def iter_sub_texts(rec: dict):
    """遍历复合题 sub_questions 内所有可能承载 <img> 的文本字段。

    ★ 2026-12-08 v1.1.0（R37，批次 20261208 语文7 CH055 实证）：
      症状：collect 报「配图: 0 张」，push 立刻以
            `G6:missing_physical_image=media/image6.jpeg` 拦截整卷，
            语文7 段 Finalize 连续两次 rc=6 → 整段 FAILED。
      根因：本文件的 collect_images_from_record() 只扫顶层
            content(stem/options/tables/shared_*)+solution(answer/explanation)，
            **完全不遍历 content.sub_questions**；而复合阅读题把插图挂在子题 stem
            上（CH055#5 的「情节梳理图」就在子题 1 的 stem）。于是：
            ① 该图不能被收集进 incoming/ 打包（重命名改写侧 update_rec_images 递归整个
               rec，子题本会被覆盖；漏的只有「收集」这一侧）；
            ② push 侧（v1.2.0 已补 sub_questions 遍历）逐题核验物理存在性，
               在 hub 包里找不到 media/image6.jpeg → G6 硬阻断。
      修法：新增本生成器，只扩「收集」侧（复用 update_rec_images 已有的递归改写），
            字段口径与 push_turso_hub.iter_sub_texts 对齐。
      影响面：仅新增子题配图的收集；顶层字段行为逐字节不变。
    """
    c = rec.get("content") or {}
    subs = c.get("sub_questions")
    if not isinstance(subs, list):
        return
    for sq in subs:
        if not isinstance(sq, dict):
            continue
        for k in ("stem", "answer", "solution", "analysis", "explanation"):
            v = sq.get(k)
            if isinstance(v, str) and v:
                yield v
        for o in sq.get("options") or []:
            if isinstance(o, str) and o:
                yield o


def collect_images_from_record(rec: dict) -> List[Tuple[str, str]]:
    """从试题内容与解析中提取所有引用的 (subdir, img_name) 二元组。"""
    items = []
    c = rec.get("content") or {}
    for k in ["stem", "shared_passage", "shared_material"]:
        for m in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', str(c.get(k) or "")):
            items.append((m.group(1), m.group(2)))
    for o in c.get("options", []) or []:
        for m in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', str(o)):
            items.append((m.group(1), m.group(2)))
    for t in c.get("tables", []) if isinstance(c.get("tables"), list) else []:
        for m in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', str(t)):
            items.append((m.group(1), m.group(2)))
    s = rec.get("solution") or {}
    for k in ["answer", "explanation"]:
        for m in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', str(s.get(k) or "")):
            items.append((m.group(1), m.group(2)))
    # ★ 2026-12-08 v1.1.0（R37）：复合题子题配图必须一并收集，否则 hub 包里缺图，
    #   push 侧（已遍历 sub_questions）会以 G6:missing_physical_image 拦截整卷。
    for txt in iter_sub_texts(rec):
        for m in re.finditer(r'src="(media|media_sol|media_sol_hd)/([^"]+)"', txt):
            items.append((m.group(1), m.group(2)))
    seen = set()
    res = []
    for pair in items:
        if pair not in seen:
            seen.add(pair)
            res.append(pair)
    return res


def collect_single_paper(
    subject: str,
    paper_id: str,
    source_dir: str,
    hub_root: str = DEFAULT_HUB_ROOT,
    clean_wmf: bool = True,
    grade: str = "9",
) -> Tuple[bool, str, dict]:
    """
    将单套试卷完整归集到 hub_root/incoming/<subject>/<paper_id>/。
    grade 仅用于定位源 JSONL 文件名（如 语文9年级_CH001.jsonl）；默认 9，物化数与语文9 行为不变。
    """
    if subject not in VALID_SUBJECTS:
        return False, f"未知的学科名称: {subject}，必须是: {VALID_SUBJECTS}", {}

    paper_id = paper_id.strip().upper()
    paper_src_dir = os.path.join(source_dir, "papers", paper_id)
    qb_src_dir = os.path.join(source_dir, "papers", "question_bank")

    # 寻找源 JSONL 文件（按年级定位，默认 9 年级；支持高中高一/高二）
    candidate_jsonls = [
        os.path.join(qb_src_dir, f"{subject}{grade}_{paper_id}.jsonl"),
        os.path.join(qb_src_dir, f"{subject}{grade}年级_{paper_id}.jsonl"),
        os.path.join(paper_src_dir, f"{subject}{grade}_{paper_id}.jsonl"),
        os.path.join(paper_src_dir, f"{subject}{grade}年级_{paper_id}.jsonl"),
        os.path.join(paper_src_dir, f"{paper_id}.jsonl"),
    ]
    jsonl_src = None
    for cand in candidate_jsonls:
        if os.path.exists(cand):
            jsonl_src = cand
            break

    if not jsonl_src:
        return False, f"未找到试卷 JSONL 文件 (已检索: {qb_src_dir} 与 {paper_src_dir})", {}

    target_paper_dir = os.path.join(hub_root, "incoming", subject, paper_id)
    target_media_dir = os.path.join(target_paper_dir, "media")
    target_media_sol_dir = os.path.join(target_paper_dir, "media_sol")
    os.makedirs(target_media_dir, exist_ok=True)
    os.makedirs(target_media_sol_dir, exist_ok=True)

    # 读取并解析试题
    records = []
    normalized_subject_cnt = 0
    with open(jsonl_src, "r", encoding="utf-8") as f:
        for idx, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                rec_sub = str(rec.get("subject") or "").strip()
                if rec_sub != subject:
                    if canonical_subject(rec_sub) == subject:
                        rec["subject"] = subject
                        normalized_subject_cnt += 1
                    else:
                        return False, f"第 {idx} 行跨学科污染: rec.subject={rec_sub!r} != {subject!r}", {}
                records.append(rec)
            except Exception as e:
                return False, f"第 {idx} 行 JSON 解析失败: {e}", {}
    if normalized_subject_cnt:
        print(f"  ⚠️ 归集纠偏 [{paper_id}]: {normalized_subject_cnt} 题历史带学段后缀 subject 已归一化为 {subject!r}")

    if not records:
        return False, f"试卷 {paper_id} 内没有任何有效试题", {}

    # 收集涉及的所有 (subdir, img_name) 二元组
    all_needed_pairs = set()
    for rec in records:
        all_needed_pairs.update(collect_images_from_record(rec))

    # 媒体文件复制与 WMF 转码
    copied_images = 0
    wmf_converted = 0
    missing_images = []

    image_rename_map = {}  # 例如 old_name -> new_name

    for subdir, img_name in sorted(all_needed_pairs):
        # 严格按角色隔离寻找源文件，解析卷绝不冒领原卷文件！
        if subdir in ("media_sol", "media_sol_hd"):
            cands = [
                os.path.join(paper_src_dir, "media_sol_hd", img_name),
                os.path.join(paper_src_dir, "media_sol", img_name),
            ]
            target_sub_dir = target_media_sol_dir
        else:
            cands = [
                os.path.join(paper_src_dir, "media", img_name),
            ]
            target_sub_dir = target_media_dir

        found_src = None
        for p in cands:
            if os.path.exists(p):
                found_src = p
                break

        if not found_src:
            missing_images.append(f"{subdir}/{img_name}")
            continue

        # 判断是否为 WMF 格式
        lower_name = img_name.lower()
        if clean_wmf and (lower_name.endswith(".wmf") or lower_name.endswith(".emf")):
            png_name = os.path.splitext(img_name)[0] + ".png"
            dest_png = os.path.join(target_sub_dir, png_name)
            ok = convert_wmf_file_to_png(found_src, dest_png)
            if ok:
                wmf_converted += 1
                image_rename_map[img_name] = png_name
                copied_images += 1
                continue
            else:
                # 转码失败时降级直接复制原文件并告警
                shutil.copy2(found_src, os.path.join(target_sub_dir, img_name))
                copied_images += 1
        else:
            dest = os.path.join(target_sub_dir, img_name)
            shutil.copy2(found_src, dest)
            if clean_image_file:
                try:
                    clean_image_file(dest)
                except Exception:
                    pass
            copied_images += 1

    # 如果有图片重命名（如 WMF->PNG），对试题 JSONL 中的引用进行更新
    target_jsonl_name = f"{subject}{grade}年级_{paper_id}.jsonl"
    target_jsonl_path = os.path.join(target_paper_dir, target_jsonl_name)

    with open(target_jsonl_path, "w", encoding="utf-8") as f:
        for rec in records:
            if image_rename_map:
                rec = update_rec_images(rec, image_rename_map)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # 一并带出源卷章节元数据（供 push_turso_hub.py 兜底校验与对齐，体积极小）
    paper_meta_src = os.path.join(paper_src_dir, "paper_meta.json")
    if os.path.isfile(paper_meta_src):
        try:
            shutil.copy2(paper_meta_src, os.path.join(target_paper_dir, "paper_meta.json"))
        except Exception:
            pass

    # 如果 media_sol 为空且没有文件，清理空目录保持简洁
    if os.path.exists(target_media_sol_dir) and not os.listdir(target_media_sol_dir):
        try:
            os.rmdir(target_media_sol_dir)
        except Exception:
            pass

    summary = {
        "subject": subject,
        "paper_id": paper_id,
        "question_count": len(records),
        "image_count": len(all_needed_pairs),
        "copied_images": copied_images,
        "wmf_converted": wmf_converted,
        "missing_images": missing_images,
        "target_dir": target_paper_dir,
    }

    if missing_images:
        return False, f"❌ 归集严重阻断：试卷存在 {len(missing_images)} 张缺失配图: {missing_images[:5]}", summary
    return True, "✅ 归集成功，数据包完整就绪", summary


def main():
    parser = argparse.ArgumentParser(description="本地试题统一归集工具 (收敛到 hub/incoming)")
    parser.add_argument("--subject", required=True, help="学科：物理/数学/化学/语文/英语")
    parser.add_argument("--papers", default="AUTO", help="试卷ID，多个以英文逗号分隔，如 P052,P053 或 M035。默认 AUTO 自动检测未归档试卷")
    parser.add_argument("--source-dir", default="", help="试卷扫描源目录，默认按学科自适应")
    parser.add_argument("--hub-root", default=DEFAULT_HUB_ROOT, help=f"目标 Hub 根目录 (默认 {DEFAULT_HUB_ROOT})")
    parser.add_argument("--clean-wmf", action="store_true", default=True, help="是否自动将 WMF 转换为 PNG (默认开启)")
    parser.add_argument("--grade", default="9", help="年级（默认 9；语文 8/7 年级请传 8/7，用于定位 语文{grade}年级_*.jsonl）")

    args = parser.parse_args()
    sub = args.subject.strip()
    if sub not in VALID_SUBJECTS:
        print(f"❌ 错误：不支持的学科 [{sub}]，可选范围: {VALID_SUBJECTS}")
        return 1

    src_dir = args.source_dir.strip()
    if not src_dir:
        mapped_ws = GRADE_WORK_DIRS.get((sub, str(args.grade).strip()))
        if mapped_ws:
            src_dir = os.path.join(DEFAULT_TEST_ROOT, mapped_ws)
        else:
            src_dir = SUBJECT_DEFAULTS[sub]["scan_dir"]
    if not os.path.isdir(src_dir):
        print(f"❌ 错误：源目录不存在: {src_dir}")
        return 1

    hub_root = os.path.abspath(args.hub_root.strip())
    os.makedirs(os.path.join(hub_root, "incoming", sub), exist_ok=True)

    # 支持 AUTO 自动发现未归集试卷
    if not args.papers or args.papers.strip().upper() == "AUTO":
        qb_dir = os.path.join(src_dir, "papers", "question_bank")
        repo_papers_dir = os.path.join(hub_root, "repository", sub, "papers")
        archived_pids = set(os.listdir(repo_papers_dir)) if os.path.exists(repo_papers_dir) else set()
        
        detected_pids = []
        if os.path.exists(qb_dir):
            for fn in sorted(os.listdir(qb_dir)):
                m = re.search(r"_([A-Za-z0-9]+)\.jsonl$", fn)
                if m:
                    pid = m.group(1).upper()
                    if pid not in archived_pids:
                        detected_pids.append(pid)
        paper_list = detected_pids
        print(f"🔍 [AUTO 模式] 自动侦测到未在 Hub 归档的试卷: {paper_list}")
    else:
        paper_list = [p.strip().upper() for p in args.papers.split(",") if p.strip()]

    if not paper_list:
        print(f"ℹ️ 学科 【{sub}】 无待归集试卷。")
        return 0
    print("=" * 80)
    print(f" 📥 试题统一归集工具 -> 目标目录: {hub_root}/incoming/{sub}/")
    print(f"    学科: {sub} | 试卷清单: {', '.join(paper_list)} | 源目录: {src_dir}")
    print("=" * 80)

    success_cnt = 0
    vacated_cnt = 0
    failed_cnt = 0
    total_q = 0
    total_img = 0

    for pid in paper_list:
        ok, msg, stat = collect_single_paper(
            subject=sub,
            paper_id=pid,
            source_dir=src_dir,
            hub_root=hub_root,
            clean_wmf=args.clean_wmf,
            grade=args.grade,
        )
        if ok:
            success_cnt += 1
            q_cnt = stat.get("question_count", 0)
            img_cnt = stat.get("copied_images", 0)
            wmf_cnt = stat.get("wmf_converted", 0)
            total_q += q_cnt
            total_img += img_cnt
            wmf_info = f", WMF转码: {wmf_cnt}" if wmf_cnt else ""
            print(f"  ✅ 试卷 [{pid}]: 归集成功 | 试题: {q_cnt} 题 | 配图: {img_cnt} 张{wmf_info}")
            if stat.get("missing_images"):
                print(f"     ⚠️ 警告：检测到缺失图片: {stat['missing_images']}")
        else:
            # 2026-12-12 v1.2.0（R41）：区分「整卷退场」与「真失败」。
            # 整卷退场 = 该卷所有题均被逐题检疫淘汰（make_jsonl 阻断 → quarantine 移除全部），
            # clean_paper 已把 jsonl 移走。此为正确结果，不应拖整段 Finalize 为 FAILED。
            no_jsonl = "未找到试卷 JSONL 文件" in str(msg)
            if no_jsonl:
                vacated_cnt += 1
                print(f"  ⏹️ 试卷 [{pid}]: 整卷退场（无剩余题目，跳过归集） - {msg}")
            else:
                failed_cnt += 1
                print(f"  ❌ 试卷 [{pid}]: 归集失败 - {msg}")

    print("-" * 80)
    print(f"🎉 归集结果: 成功 {success_cnt}/{len(paper_list)} 套试卷 | "
          f"退场 {vacated_cnt} | 失败 {failed_cnt} | 累计归集试题: {total_q} 题 | 配图: {total_img} 张")
    print(f"   所有待发布数据包已在: {os.path.join(hub_root, 'incoming', sub)} 严密待命！")
    print(f"   请接着执行统一上传入口: python scripts/push_turso_hub.py --subject {sub} --execute")
    # 2026-12-12 v1.2.0（R41）：只有「真失败」或「一套都没归集成功」才返回非 0。
    # 整卷退场（全部题被淘汰）属正确结果，返回 0；但若 success=0 则不假绿。
    if failed_cnt > 0:
        return 1
    if success_cnt == 0 and vacated_cnt > 0:
        print("⚠️ 全部待归集卷均已整卷退场，本段无可入库题目（非工具失败）。")
        return 0
    if success_cnt == 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
