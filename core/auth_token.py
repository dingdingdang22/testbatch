"""
统一 Token 签发模块 — Python 侧唯一实现
=============================================================================

与 Cloudflare Pages Function `functions/api/_auth_util.js` 完全对齐，
供 core/d1_client.py 与 core/cloudflare_publisher.py 共同引用，
消除此前两处各自实现 `_make_admin_token()` 的重复代码。

── Token 格式 ──
    新格式（带签名）: base64url(JSON(payload)) + "." + base64url(HMAC_SHA256(body))
    旧格式（无签名）: base64(JSON(payload))

    其中 body 即 base64url 编码后的 payload 字符串，签名对 body 的
    ASCII 字节做 HMAC-SHA256，与 JS 侧 `hmacSign(body, secret)` 逐字节等价。

── 环境变量 ──
    AUTH_SECRET   HMAC 密钥。必须与 Cloudflare Pages 上配置的同名 secret 一致。
                  未配置时自动回退到旧格式无签名 token，并打印一次告警
                  （此时线上须保持 AUTH_LEGACY_ACCEPT=true 才能通过校验）。

── 用法 ──
    from core.auth_token import make_admin_token

    token = make_admin_token("d1_client", "D1 题库同步客户端")
    headers = {"Authorization": f"Bearer {token}"}
"""

import os
import json
import time
import hmac
import base64
import hashlib

from dotenv import load_dotenv

load_dotenv()

# 默认有效期：30 天（毫秒）
DEFAULT_TTL_MS = 86400000 * 30

# 告警只打印一次，避免批量推送时刷屏
_warned = False


# ──────────────────────────────────────────────────────────────────────
# 内部工具
# ──────────────────────────────────────────────────────────────────────

def get_secret() -> str | None:
    """读取 AUTH_SECRET，未配置或为空白返回 None"""
    s = os.getenv("AUTH_SECRET", "") or ""
    s = s.strip()
    return s if s else None


def _b64url(raw: bytes) -> str:
    """bytes → base64url（去除 padding），与 JS toBase64Url 等价"""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _warn_once():
    global _warned
    if not _warned:
        _warned = True
        print(
            "⚠️  未检测到环境变量 AUTH_SECRET，本地生成的 Token 将不带签名。\n"
            "    线上须保持 AUTH_LEGACY_ACCEPT=true 才能通过校验；\n"
            "    请尽快在 .env 与 Cloudflare Pages 中配置同一个 AUTH_SECRET。"
        )


# ──────────────────────────────────────────────────────────────────────
# 对外 API
# ──────────────────────────────────────────────────────────────────────

def sign_token(payload: dict, secret: str | None = None) -> str:
    """
    对给定 payload 签发 Token。

    :param payload: 载荷字典，建议含 username / role / exp
    :param secret:  HMAC 密钥；传 None 时自动从环境变量 AUTH_SECRET 读取
    :return:        有密钥时返回带签名新格式，否则回退旧格式 base64
    """
    if secret is None:
        secret = get_secret()

    json_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    # 无密钥：回退旧格式（标准 base64，与旧版行为完全一致）
    if not secret:
        _warn_once()
        return base64.b64encode(json_bytes).decode("ascii")

    body = _b64url(json_bytes)
    sig = hmac.new(
        secret.encode("utf-8"),
        body.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{body}.{_b64url(sig)}"


def make_admin_token(username: str,
                     name: str = "",
                     ttl_ms: int = DEFAULT_TTL_MS,
                     secret: str | None = None) -> str:
    """
    生成管理员 Token（本地脚本调用 Cloudflare Function 写接口时使用）。

    :param username: 调用方标识，如 "d1_client" / "local_publisher"
    :param name:     人类可读名称，便于线上日志排查
    :param ttl_ms:   有效期（毫秒），默认 30 天
    :param secret:   HMAC 密钥；传 None 时自动从环境变量读取
    """
    payload = {
        "username": username,
        "role":     "admin",
        "name":     name or username,
        "iat":      int(time.time() * 1000),
        "exp":      int(time.time() * 1000) + ttl_ms,
    }
    return sign_token(payload, secret)


def auth_headers(username: str, name: str = "", extra: dict | None = None) -> dict:
    """便捷方法：直接返回可用于 urllib/requests 的请求头"""
    headers = {
        "User-Agent":    "Mozilla/5.0",
        "Content-Type":  "application/json",
        "Authorization": f"Bearer {make_admin_token(username, name)}",
    }
    if extra:
        headers.update(extra)
    return headers


# ──────────────────────────────────────────────────────────────────────
# 校验（与 functions/api/_auth_util.js 的 verifyToken 逐字节等价）
# ──────────────────────────────────────────────────────────────────────

def verify_token(token: str | None, legacy_accept: bool = True, secret: str | None = None) -> dict | None:
    """
    校验 Token，成功返回 payload dict（含 __signed 标记），失败返回 None。

    与 Cloudflare Pages Function `functions/api/_auth_util.js` 的 verifyToken
    严格对齐：
      - 旧格式（无 '.'）：legacy_accept=True 时按 base64 解码放行，__signed=False
      - 新格式（body.sig）：HMAC-SHA256(body) base64url 比对 + exp 校验
    """
    if not token:
        return None
    if secret is None:
        secret = get_secret()

    # 旧格式：base64(payload)，无签名
    if "." not in token:
        if not legacy_accept:
            return None
        try:
            payload = json.loads(base64.b64decode(token).decode("utf-8"))
        except Exception:
            return None
        payload["__signed"] = False
        return payload

    # 新格式：base64url(payload).base64url(HMAC_SHA256(body))
    body, sig = token.split(".", 1)
    if not secret:
        return None
    expected = hmac.new(
        secret.encode("utf-8"),
        body.encode("ascii"),
        hashlib.sha256,
    ).digest()
    expected = _b64url(expected)
    if not hmac.compare_digest(expected, sig):
        return None
    padded = body + "=" * (-len(body) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except Exception:
        return None
    if payload.get("exp") and int(time.time() * 1000) > int(payload["exp"]):
        return None
    payload["__signed"] = True
    return payload


def is_admin(payload: dict | None) -> bool:
    """payload 是否具备 admin 角色"""
    return bool(payload) and payload.get("role") == "admin"
