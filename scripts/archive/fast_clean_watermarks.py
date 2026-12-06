# -*- coding: utf-8 -*-
"""
scripts/fast_clean_watermarks.py
全科在线题图浅灰半透明水印高速并发清洗与 R2 同步工具。
"""

import os
import sys
import json
import re
import time
import argparse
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
    config=Config(signature_version="s3v4", max_pool_connections=40)
)
bucket = os.getenv("R2_BUCKET", "englishtest")


def resolve_local_from_url(url: str) -> str:
    m = re.search(r'/diagrams/([a-z]+)9_([a-zA-Z0-9]+)/([^/]+)$', url)
    if not m:
        return ""
    subj_slug, pid, fname = m.group(1), m.group(2).upper(), m.group(3)
    m_img = re.search(r'_(image\d+\.[a-zA-Z0-9]+|sol_image\d+\.[a-zA-Z0-9]+)$', fname)
    raw_img = m_img.group(1) if m_img else fname

    sub_dir = 'media_sol' if 'sol_image' in raw_img else 'media'
    subj_map = {
        'math': ('数学', 'work_math9_scan'),
        'phy': ('物理', 'work_phys9_scan'),
        'chem': ('化学', 'work_chem9_scan')
    }
    if subj_slug not in subj_map:
        return ""
    sname, swork = subj_map[subj_slug]

    p1 = os.path.join(r'D:\zy\project\testbatch', swork, 'papers', pid, sub_dir, raw_img)
    if os.path.exists(p1):
        return p1
    p2 = os.path.join(r'D:\zy\project\testbatch\hub\repository', sname, 'papers', pid, sub_dir, raw_img)
    if os.path.exists(p2):
        return p2
    return ""


def clean_and_upload(item: Tuple[str, str, str]) -> Tuple[bool, str, dict]:
    url, qid, subj = item
    lp = resolve_local_from_url(url)
    if not lp:
        return False, url, {"reason": "local_not_found"}

    try:
        if os.path.getsize(lp) > 10 * 1024 * 1024:
            return False, url, {"reason": "oversized"}

        with Image.open(lp) as im:
            cleaned_im, modified, report = remove_light_watermark(im)
            if not modified:
                return False, url, report

            # 保持原格式保存本地
            fmt = im.format or os.path.splitext(lp)[1].lstrip('.').upper()
            save_kwargs = {}
            if fmt in ('JPEG', 'JPG'):
                save_kwargs['quality'] = 95
                save_kwargs['subsampling'] = 0
            elif fmt == 'PNG':
                save_kwargs['optimize'] = True

            cleaned_im.save(lp, format=fmt, **save_kwargs)

            # 同步更新 repository 中的对应文件（如果存在）
            # 例如 D:\zy\project\testbatch\hub\repository\<学科>\papers\<PID>\<subdir>\<fn>
            try:
                m_slug = re.search(r'/diagrams/([a-z]+)9_([a-zA-Z0-9]+)/', url)
                if m_slug:
                    subj_code, pid = m_slug.group(1), m_slug.group(2).upper()
                    subj_name = {'math': '数学', 'phy': '物理', 'chem': '化学'}.get(subj_code, '')
                    if subj_name:
                        repo_p = os.path.join(r'D:\zy\project\testbatch\hub\repository', subj_name, 'papers', pid, os.path.basename(os.path.dirname(lp)), os.path.basename(lp))
                        if os.path.exists(repo_p) and repo_p != lp:
                            cleaned_im.save(repo_p, format=fmt, **save_kwargs)
            except Exception:
                pass

            # 上传到 Cloudflare R2
            key = url.split("test.zyddff.top/")[-1]
            ctype = "image/jpeg" if fmt in ('JPEG', 'JPG') else "image/png"
            with open(lp, "rb") as fh:
                data = fh.read()

            s3_client.put_object(
                Bucket=bucket,
                Key=key,
                Body=data,
                ContentType=ctype,
            )
            report["r2_uploaded"] = len(data)
            return True, url, report
    except Exception as e:
        return False, url, {"error": str(e)}


def main():
    parser = argparse.ArgumentParser(description="全科在线题图浅灰水印高速清洗")
    parser.add_argument("--subject", type=str, default="", help="指定学科: 数学/物理/化学，默认全科")
    args = parser.parse_args()

    print("=" * 70, flush=True)
    print(f" 全科在线题图浅灰半透明水印高速并发清洗流水线 (目标学科: {args.subject or '全科'})", flush=True)
    print("=" * 70, flush=True)

    where_clause = f"WHERE subject = '{args.subject}'" if args.subject else ""
    print(f"[TURSO] 正在查询题库数据 {where_clause}...", flush=True)
    rows = tw._exec(f"SELECT id, subject, content, solution FROM questions {where_clause}")
    print(f"[TURSO] 检索到 {len(rows)} 道题库题目...", flush=True)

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
    print(f"[TARGET] 共锁定 {len(items)} 张在线配图，启动 25 线程并发处理...", flush=True)

    t0 = time.time()
    cleaned_records = []
    skipped_count = 0
    errors = 0

    with ThreadPoolExecutor(max_workers=25) as executor:
        futures = {executor.submit(clean_and_upload, item): item for item in items}
        total = len(items)
        for i, future in enumerate(as_completed(futures), 1):
            if i % 1000 == 0 or i == total:
                elapsed = time.time() - t0
                speed = i / max(0.1, elapsed)
                print(f"  进度: [{i}/{total}] ({i/total*100:.1f}%) | 清洗上传: {len(cleaned_records)} | 耗时: {elapsed:.1f}s ({speed:.0f}张/s)")
            try:
                mod, url, rep = future.result()
                if mod:
                    cleaned_records.append((url, rep))
                else:
                    skipped_count += 1
            except Exception as e:
                errors += 1

    total_time = time.time() - t0
    print("\n" + "=" * 70)
    print(f" 处理完成！总耗时: {total_time:.1f}s")
    print(f" 扫描配图: {len(items)} 张 | 检出并清洗上传: {len(cleaned_records)} 张 | 原生干净跳过: {skipped_count} 张 | 异常: {errors}")
    print("=" * 70)

    if cleaned_records:
        print("\n部分清洗更新样本:")
        for u, rep in cleaned_records[:15]:
            fname = os.path.basename(u)
            print(f"  {fname}: 水印占比={rep['wm_ratio_before']:.1%}, 线条保留率={rep['stroke_retention']:.1%}, 上传={rep.get('r2_uploaded', 0)}B")

if __name__ == "__main__":
    main()
