"""
CloudflarePublisher - 媒体文件发布模块
========================================
负责将大模型生成的二进制媒体文件（听力音频 MP3、AI 文生图 PNG 等）
直接上传到 Cloudflare R2，并返回 CDN 直链。

本模块已剥离原有的试卷 HTML 渲染与发布逻辑，交由独立的前端架构完成。
"""

import os
import time
import boto3
from botocore.config import Config
from dotenv import load_dotenv

from core.auth_token import make_admin_token

load_dotenv()

# ── R2 上传默认参数 ──
R2_UPLOAD_MAX_RETRIES = 3        # boto3 层 + 应用层各重试次数
R2_UPLOAD_BACKOFF_BASE = 1.5     # 指数退避基数（秒）
R2_UPLOAD_CONCURRENT = 4         # 并发上传数（_stage3_upload_final.py 使用）


def _safe_print(msg):
    """Windows 默认 GBK 控制台下, 打印 emoji/特殊符号会抛 UnicodeEncodeError
    并让所有导入本模块的脚本直接崩溃(无任何回溯)。这里做编码兜底。"""
    try:
        print(msg)
    except Exception:
        try:
            import sys
            enc = getattr(sys.stdout, 'encoding', None) or 'ascii'
            print(msg.encode(enc, errors='replace').decode(enc, errors='replace'))
        except Exception:
            pass

# ──────────────────────────────────────────────────────────────────────
# 配置常量（统一从 .env 读取）
# ──────────────────────────────────────────────────────────────────────
R2_ACCOUNT_ID   = os.getenv("R2_ACCOUNT_ID")
R2_ACCESS_KEY   = os.getenv("R2_ACCESS_KEY_ID")
R2_SECRET_KEY   = os.getenv("R2_SECRET_ACCESS_KEY")
R2_BUCKET       = os.getenv("R2_BUCKET", "englishtest")
R2_DOMAIN       = os.getenv("R2_DOMAIN", "https://test.zyddff.top")

class CloudflarePublisher:

    def __init__(self):
        # 初始化 R2 S3 兼容客户端（含内置重试）
        if R2_ACCOUNT_ID and R2_ACCESS_KEY and R2_SECRET_KEY:
            self._r2 = boto3.client(
                "s3",
                endpoint_url=f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
                aws_access_key_id=R2_ACCESS_KEY,
                aws_secret_access_key=R2_SECRET_KEY,
                config=Config(
                    signature_version="s3v4",
                    retries={
                        "max_attempts": R2_UPLOAD_MAX_RETRIES,
                        "mode": "adaptive",
                    },
                ),
                region_name="auto",
            )
            _safe_print("[OK] CloudflarePublisher: R2 客户端初始化成功")
        else:
            self._r2 = None
            _safe_print("[WARN] CloudflarePublisher: 未配置 R2 凭证，将跳过 R2 上传步骤")

        # Token 由 core/auth_token.py 统一签发
        self._admin_token = make_admin_token("local_publisher", "本地发布脚本")

    # ──────────────────────────────────────────────────────────────────
    # 上传 MP3 到 R2（听力音频专用）
    # ──────────────────────────────────────────────────────────────────
    def upload_mp3_to_r2(self, local_mp3_path: str, r2_key: str = None) -> str | None:
        """将本地 MP3 上传到 R2，返回公开 URL"""
        if not self._r2:
            print("⚠️  R2 客户端未初始化，跳过 MP3 上传")
            return None
        filename = os.path.basename(local_mp3_path)
        r2_key = r2_key or f"audio/{filename}"
        try:
            with open(local_mp3_path, "rb") as f:
                self._r2.put_object(
                    Bucket=R2_BUCKET,
                    Key=r2_key,
                    Body=f.read(),
                    ContentType="audio/mpeg",
                )
            url = f"{R2_DOMAIN}/{r2_key}"
            print(f"🎧 R2 MP3 上传成功: {url}")
            return url
        except Exception as e:
            print(f"❌ R2 MP3 上传失败: {e}")
            return None

    # ──────────────────────────────────────────────────────────────────
    # 上传任意字节流到 R2（AI 生成插图专用）
    # ──────────────────────────────────────────────────────────────────
    # ── 通用 R2 上传重试包装 ──
    def _upload_with_retry(self, put_args: dict, label: str, kb: int = 0) -> str | None:
        """带指数退避重试的 put_object 包装。boto3 已处理传输层重试，
        这里兜底 botocore 级错误（ClientError/网络中断等）。"""
        last_err = None
        for attempt in range(1, R2_UPLOAD_MAX_RETRIES + 1):
            try:
                self._r2.put_object(**put_args)
                url = f"{R2_DOMAIN}/{put_args['Key']}"
                size_info = f" ({kb} KB)" if kb else ""
                print(f"🖼️  R2 {label}上传成功{size_info}: {url}")
                return url
            except Exception as e:
                last_err = e
                if attempt < R2_UPLOAD_MAX_RETRIES:
                    delay = R2_UPLOAD_BACKOFF_BASE ** attempt
                    print(f"⚠️  R2 {label}上传失败 (attempt {attempt}/{R2_UPLOAD_MAX_RETRIES}): {e}，{delay:.1f}s 后重试...")
                    time.sleep(delay)
        print(f"❌ R2 {label}上传最终失败 ({R2_UPLOAD_MAX_RETRIES} 次重试): {last_err}")
        return None

    def upload_bytes_to_r2(self, raw_bytes: bytes, r2_key: str,
                           content_type: str = "application/octet-stream") -> str | None:
        """
        将内存中的字节流（如 AI 文生图返回的 PNG 二进制）直接上传到 R2。

        :param raw_bytes: 文件二进制内容
        :param r2_key: R2 对象键，如 "diagrams/1730000000_ab12cd.png"
        :param content_type: MIME 类型
        :return: 公开访问 URL；失败返回 None
        """
        if not self._r2:
            print("⚠️  R2 客户端未初始化，跳过字节流上传")
            return None
        if not raw_bytes:
            print("⚠️  待上传内容为空，跳过")
            return None
        kb = len(raw_bytes) // 1024
        return self._upload_with_retry(
            dict(Bucket=R2_BUCKET, Key=r2_key, Body=raw_bytes,
                 ContentType=content_type,
                 CacheControl="public, max-age=31536000, immutable"),
            label="插图", kb=kb)

# 全局发布器单例
cloudflare_publisher = CloudflarePublisher()
