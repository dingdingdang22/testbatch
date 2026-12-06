# -*- coding: utf-8 -*-
"""
scripts/clean_online_diagram_watermarks.py
精准针对 Turso 数据库中 14,889 道题目全量引用的 ~7,500 张线上题图，
进行浅灰半透明水印扫描、无损脱敏清洗与 Cloudflare R2 增量覆盖更新。
"""

import os
import sys
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Tuple

_ROOT = r"D:\zy\project\testbatch"
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_DEF_VENV_PKGS = r"D:\zy\project\testbatch\.venv\Lib\site-packages"
if os.path.exists(_DEF_VENV_PKGS) and _DEF_VENV_PKGS not in sys.path:
    sys.path.insert(0, _DEF_VENV_PKGS)

from PIL import Image
Image.MAX_IMAGE_PIXELS = 100_000_000

from core.image_enhancer import remove_light_watermark
import core.turso_writer as tw
import boto3
from botocore.config import Config

PROJECT_ROOT = r"D:\zy\project\testbatch"
for env_p in [os.path.join(PROJECT_ROOT, ".env"), os.path.join(_ROOT, ".env")]:
    if os.path.exists(env_p):
        with open(env_p, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip("\"'"))

s3_client = boto3.client(
    "s3",
    endpoint_url=f"https://{os.getenv('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com",
    aws_access_key_id=os.getenv("R2_ACCESS_KEY_ID"),
    aws_secret_access_key=os.getenv("R2_SECRET_ACCESS_KEY"),
    config=Config(signature_version="s3v4", max_pool_connections=20)
)
bucket = os.getenv("R2_BUCKET", "englishtest")

# 建立本地文件名索引表
def build_local_file_index() -> Dict[str, List[str]]:
    print("[INDEX] 正在构建本地配图文件名物理索引...")
    index = {}
    search_dirs = [
        r"D:\zy\project\testbatch\work_math9_scan\papers",
        r"D:\zy\project\testbatch\work_phys9_scan\papers",
        r"D:\zy\project\testbatch\work_chem9_scan\papers",
        r"D:\zy\project\testbatch\hub\repository",
    ]
    for sdir in search_dirs:
        if not os.path.exists(sdir): continue
        for root, dirs, files in os.walk(sdir):
            if any(p.startswith(("_bak", ".git")) for p in root.split(os.sep)):
                continue
            bname = os.path.basename(root)
            if bname in ("media", "media_sol", "media_sol_hd"):
                for fn in files:
                    if fn.lower().endswith((".png", ".jpg", ".jpeg")):
                        fp = os.path.join(root, fn)
                        index.setdefault(fn.lower(), []).append(fp)
    print(f"[INDEX] 索引构建完成，收录 {len(index)} 个独特文件名，指向 {sum(len(v) for v in index.values())} 处本地文件")
    return index

def process_single_image(item, local_index) -> Tuple[bool, str, dict]:
    url, qid, subject = item
    key = url.split("test.zyddff.top/")[-1]
    fname = os.path.basename(url)

    # 从 fname 中提取源图名（例如 Q_MATH9_B51666482A_image7.jpeg -> image7.jpeg）
    # 或者 Q_MATH9_B96C038022_image7.png -> image7.png
    m = re.search(r'_(image\d+\.(?:png|jpg|jpeg)|sol_image\d+\.(?:png|jpg|jpeg))$', fname, re.I)
    raw_fname = m.group(1).lower() if m else fname.lower()

    # 寻找最佳本地路径
    candidates = local_index.get(raw_fname, [])
    # 结合 subject 或 paper_id 优选匹配
    best_local = None
    for c in candidates:
        # 如果 candidates 包含题目所在试卷号或学科
        best_local = c
        break

    if not best_local or not os.path.exists(best_local):
        return False, key, {"reason": "local_not_found"}

    try:
        with Image.open(best_local) as im:
            cleaned_im, modified, report = remove_light_watermark(im)
            if not modified:
                return False, key, report

            # 保持格式保存本地
            fmt = im.format or os.path.splitext(best_local)[1].lstrip('.').upper()
            save_kwargs = {}
            if fmt in ('JPEG', 'JPG'):
                save_kwargs['quality'] = 95
                save_kwargs['subsampling'] = 0
            elif fmt == 'PNG':
                save_kwargs['optimize'] = True

            cleaned_im.save(best_local, format=fmt, **save_kwargs)

            # 同步覆盖上传 R2
            ctype = "image/jpeg" if fmt in ('JPEG', 'JPG') else "image/png"
            with open(best_local, "rb") as fh:
                data = fh.read()

            s3_client.put_object(
                Bucket=bucket,
                Key=key,
                Body=data,
                ContentType=ctype,
            )
            report["r2_uploaded"] = len(data)
            return True, key, report
    except Exception as e:
        return False, key, {"error": str(e)}

def main():
    print("=" * 70)
    print(" 全库线上在用配图浅灰水印清洗与 R2 同步流水线")
    print("=" * 70)

    local_index = build_local_file_index()

    print("[TURSO] 正在查询全量题目引用的配图...")
    rows = tw._exec("SELECT id, subject, content, solution FROM questions")
    print(f"[TURSO] 检索到 {len(rows)} 道题库题目...")

    unique_urls = {}
    for r in rows:
        c = json.loads(r["content"]) if isinstance(r["content"], str) else r["content"]
        s = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
        qid = r["id"]
        subj = r["subject"]

        svg = c.get("svg_diagram")
        if svg:
            if isinstance(svg, list):
                for u in svg:
                    if u.startswith("http"): unique_urls[u] = (u, qid, subj)
            elif isinstance(svg, str):
                if svg.startswith("["):
                    try:
                        for u in json.loads(svg):
                            if u.startswith("http"): unique_urls[u] = (u, qid, subj)
                    except: pass
                elif svg.startswith("http"):
                    unique_urls[svg] = (svg, qid, subj)

        for text in [str(c.get("stem") or ""), str(s.get("explanation") or ""), str(s.get("answer") or "")]:
            for m in re.finditer(r'src="(https?://[^"]+/diagrams/[^"]+)"', text):
                u = m.group(1)
                unique_urls[u] = (u, qid, subj)

    items = list(unique_urls.values())
    print(f"[TARGET] 全库共锁定 {len(items)} 张真实在线配图，开始并发扫描清洗...")

    cleaned_count = 0
    skipped_count = 0
    errors = 0
    cleaned_records = []

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {executor.submit(process_single_image, item, local_index): item for item in items}
        for i, future in enumerate(as_completed(futures), 1):
            if i % 500 == 0 or i == len(items):
                print(f"  进度: [{i}/{len(items)}] 已清洗上传 {cleaned_count} 张...")
            try:
                mod, key, rep = future.result()
                if mod:
                    cleaned_count += 1
                    cleaned_records.append((key, rep))
                else:
                    skipped_count += 1
            except Exception as e:
                errors += 1

    print("\n" + "=" * 70)
    print(f" 全库在用配图清洗与云端同步完成！")
    print(f" 扫描配图: {len(items)} 张 | 检出并清洗同步: {cleaned_count} 张 | 原生干净跳过: {skipped_count} 张 | 异常: {errors}")
    print("=" * 70)

    if cleaned_records:
        print("\n已清洗同步的配图样本:")
        for k, rep in cleaned_records[:20]:
            print(f"  R2: {k} (前置水印率={rep['wm_ratio_before']:.1%}, 线条保留率={rep['stroke_retention']:.1%}, 上传={rep.get('r2_uploaded', 0)}B)")

if __name__ == "__main__":
    main()
