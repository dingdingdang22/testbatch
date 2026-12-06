# -*- coding: utf-8 -*-
"""
scripts/batch_clean_all_watermarks.py
全库地毯式扫描并清除所有题图中的浅灰半透明水印，并同步更新 Cloudflare R2。
"""

import os
import sys
import json
import time
from typing import List, Dict, Tuple

_ROOT = r"D:\zy\project\testbatch"
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_DEF_VENV_PKGS = r"D:\zy\project\testbatch\.venv\Lib\site-packages"
if os.path.exists(_DEF_VENV_PKGS) and _DEF_VENV_PKGS not in sys.path:
    sys.path.insert(0, _DEF_VENV_PKGS)

from PIL import Image
Image.MAX_IMAGE_PIXELS = 200_000_000

from core.image_enhancer import clean_image_file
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

def get_s3_client():
    return boto3.client(
        "s3",
        endpoint_url=f"https://{os.getenv('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com",
        aws_access_key_id=os.getenv("R2_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("R2_SECRET_ACCESS_KEY"),
        config=Config(signature_version="s3v4")
    )

def main():
    print("=" * 70)
    print(" 全库题图浅灰半透明水印扫描与无损清洗流水线")
    print("=" * 70)

    # 1. 扫描本地 media 目录
    scan_roots = [
        r"D:\zy\project\testbatch\work_math9_scan\papers",
        r"D:\zy\project\testbatch\work_phys9_scan\papers",
        r"D:\zy\project\testbatch\work_chem9_scan\papers",
        r"D:\zy\project\testbatch\hub\incoming",
        r"D:\zy\project\testbatch\hub\repository",
    ]

    image_paths = []
    for sroot in scan_roots:
        if not os.path.exists(sroot):
            continue
        for root, dirs, files in os.walk(sroot):
            # 排除备份目录
            if any(part.startswith(("_bak", ".git")) for part in root.split(os.sep)):
                continue
            for fn in files:
                ext = os.path.splitext(fn)[1].lower()
                if ext in (".png", ".jpg", ".jpeg"):
                    fp = os.path.join(root, fn)
                    image_paths.append(fp)

    print(f"[SCAN] 共发现 {len(image_paths)} 张题图待检测...")

    cleaned_files = []
    skipped_count = 0
    error_count = 0

    for i, img_path in enumerate(image_paths, 1):
        if i % 1000 == 0 or i == len(image_paths):
            print(f"  进度: [{i}/{len(image_paths)}] 已清洗 {len(cleaned_files)} 张...")
        try:
            # 过滤超大文件（> 15MB）
            if os.path.getsize(img_path) > 15 * 1024 * 1024:
                skipped_count += 1
                continue

            modified, rep = clean_image_file(img_path)
            if modified:
                cleaned_files.append((img_path, rep))
            else:
                skipped_count += 1
        except Exception as e:
            error_count += 1

    print("\n" + "=" * 70)
    print(f" 本地清洗完成: 扫描 {len(image_paths)} 张 | 清洗更新 {len(cleaned_files)} 张 | 跳过 {skipped_count} 张 | 异常 {error_count} 张")
    print("=" * 70)

    if cleaned_files:
        print("\n样本清单 (前 15 张):")
        for p, rep in cleaned_files[:15]:
            rel = os.path.relpath(p, _ROOT) if p.startswith(_ROOT) else p
            print(f"  {rel}: wm_ratio_before={rep['wm_ratio_before']:.1%}, stroke_retention={rep['stroke_retention']:.1%}")

    # 2. 查询 Turso 中对应题目的云端 CDN URL 并同步更新 R2
    print("\n[TURSO/R2] 开始建立本地清洗文件与云端 R2 Key 的映射...")
    rows = tw._exec("SELECT id, subject, content, solution FROM questions")
    print(f"[TURSO] 检索到 {len(rows)} 道题库题目...")

    # 建立 CDN URL -> QID 的映射
    url_to_q = {}
    for r in rows:
        c = json.loads(r["content"]) if isinstance(r["content"], str) else r["content"]
        s = json.loads(r["solution"]) if isinstance(r["solution"], str) else r["solution"]
        qid = r["id"]

        # 检查 svg_diagram
        svg = c.get("svg_diagram")
        if svg:
            if isinstance(svg, list):
                for u in svg: url_to_q[u] = qid
            elif isinstance(svg, str):
                if svg.startswith("["):
                    try:
                        for u in json.loads(svg): url_to_q[u] = qid
                    except: pass
                elif svg.startswith("http"):
                    url_to_q[svg] = qid

        # 检查 stem 和 explanation 内联
        for text in [str(c.get("stem") or ""), str(s.get("explanation") or ""), str(s.get("answer") or "")]:
            import re
            for m in re.finditer(r'src="(https?://[^"]+/diagrams/[^"]+)"', text):
                url_to_q[m.group(1)] = qid

    print(f"[MAP] 构建完成，全库共索引 {len(url_to_q)} 个云端 CDN 配图...")

    # 检查被清洗的本地文件有哪些属于云端 CDN 资产
    cleaned_fnames = {os.path.basename(p): p for p, rep in cleaned_files}
    matched_uploads = []

    for url, qid in url_to_q.items():
        fname = os.path.basename(url)
        # 如果 URL 中的文件名包含原图名（如 Q_MATH9_xxx_image7.jpeg）
        for c_fn, c_path in cleaned_fnames.items():
            if fname.endswith(c_fn) or fname == c_fn or (c_fn in fname and qid in fname):
                # 提取 R2 Key
                key = url.split("test.zyddff.top/")[-1]
                matched_uploads.append((c_path, key))
                break

    print(f"[R2 SYNC] 共有 {len(matched_uploads)} 张线上引用的配图需要同步覆盖至 Cloudflare R2...")

    if matched_uploads:
        s3 = get_s3_client()
        bucket = os.getenv("R2_BUCKET", "englishtest")
        success_up = 0
        for local_p, r2_k in matched_uploads:
            try:
                ctype = "image/jpeg" if local_p.lower().endswith((".jpg", ".jpeg")) else "image/png"
                with open(local_p, "rb") as fh:
                    data = fh.read()
                s3.put_object(
                    Bucket=bucket,
                    Key=r2_k,
                    Body=data,
                    ContentType=ctype,
                )
                success_up += 1
                print(f"  [OK] R2 覆盖上传: {r2_k} ({len(data)} bytes)")
            except Exception as e:
                print(f"  [FAIL] 上传失败 {r2_k}: {e}")
        print(f"[R2 SYNC] 覆盖上传完成: {success_up}/{len(matched_uploads)} 成功！")

if __name__ == "__main__":
    main()
