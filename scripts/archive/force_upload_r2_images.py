# -*- coding: utf-8 -*-
"""
scripts/force_upload_r2_images.py
强制直接向 Cloudflare R2 上传指定的媒体图片并覆盖旧资产（绕开本地缓存）。
"""
import os
import sys
import json
_DEF_VENV_PKGS = r"D:\zy\project\testbatch\.venv\Lib\site-packages"
if os.path.exists(_DEF_VENV_PKGS) and _DEF_VENV_PKGS not in sys.path:
    sys.path.insert(0, _DEF_VENV_PKGS)

import boto3
from botocore.config import Config

PROJECT_ROOT = r"D:\zy\project\testbatch"
HERE = r"D:\zy\project\testbatch"

for env_p in [os.path.join(PROJECT_ROOT, ".env"), os.path.join(HERE, ".env")]:
    if os.path.exists(env_p):
        with open(env_p, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip("\"'"))

s3 = boto3.client(
    "s3",
    endpoint_url=f"https://{os.getenv('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com",
    aws_access_key_id=os.getenv("R2_ACCESS_KEY_ID"),
    aws_secret_access_key=os.getenv("R2_SECRET_ACCESS_KEY"),
    config=Config(signature_version="s3v4")
)
bucket = os.getenv("R2_BUCKET", "englishtest")

def upload_file(local_path: str, r2_key: str):
    if not os.path.exists(local_path):
        print(f"❌ 本地文件不存在: {local_path}")
        return False
    with open(local_path, "rb") as f:
        data = f.read()
    s3.put_object(
        Bucket=bucket,
        Key=r2_key,
        Body=data,
        ContentType="image/png"
    )
    print(f"✅ 成功覆盖上传至 R2: {r2_key} ({len(data)} bytes)")
    return True

def main():
    print("=" * 65)
    print("🚀 开始强制覆盖上传 M160 Q3 修复后的根号选项图片至 Cloudflare R2...")
    print("=" * 65)

    targets = [
        ("work_math9_scan/papers/M160/media/image7.png", "diagrams/math9_m160/Q_MATH9_B96C038022_image7.png"),
        ("work_math9_scan/papers/M160/media/image8.png", "diagrams/math9_m160/Q_MATH9_B96C038022_image8.png"),
        # 解析里的 sol_image13/14/15 也是根号相关公式
        ("work_math9_scan/papers/M160/media/sol_image13.png", "diagrams/math9_m160/Q_MATH9_B96C038022_sol_image13.png"),
        ("work_math9_scan/papers/M160/media/sol_image14.png", "diagrams/math9_m160/Q_MATH9_B96C038022_sol_image14.png"),
        ("work_math9_scan/papers/M160/media/sol_image15.png", "diagrams/math9_m160/Q_MATH9_B96C038022_sol_image15.png"),
    ]

    for local_p, r2_k in targets:
        full_local = os.path.join(HERE, local_p)
        upload_file(full_local, r2_k)

    # 验证网络可达性与 Content-Length
    print("\n🔍 正在通过 S3 head_object 验证云端资产最新状态...")
    for _, r2_k in targets:
        h = s3.head_object(Bucket=bucket, Key=r2_k)
        print(f"  R2 {r2_k}: 大小={h['ContentLength']} 字节, 修改时间={h['LastModified']}")

if __name__ == "__main__":
    main()
