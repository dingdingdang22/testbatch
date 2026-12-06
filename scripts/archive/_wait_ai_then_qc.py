# -*- coding: utf-8 -*-
"""等待 WorkBuddy 运行时模型通道恢复后，自动补跑指定学科的 AI 抽检。

背景：2026-11-14 11:0x 起 http://127.0.0.1:8321 的 generateContent 端点持续返回
HTTP 503，`scheduled_qc_guard.py` 因此把 6 道抽检全部降级为静态评审
（mode=degraded / 统一 75 分 WARN），第 8 项闸门（要求 24h 内 live 真实模式）判定 FAIL。
本脚本只做一件事：轮询探测端点，一旦恢复立即补跑抽检，避免人工反复试。

用法：python scripts/_wait_ai_then_qc.py --subject 语文8 [--max-minutes 20]
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

RUNTIME_URL = (
    "http://127.0.0.1:8321/v1/models/"
    "byok-deepseek-v4-1-flash-9310eefc-medium:generateContent"
)
PAYLOAD = {
    "contents": [{"role": "user", "parts": [{"text": "回复：ok"}]}],
    "generationConfig": {
        "temperature": 0,
        "maxOutputTokens": 1000,
        "thinkingConfig": {"thinkingBudget": 0, "includeThoughts": False},
    },
}


def probe(timeout: int = 45) -> bool:
    try:
        req = urllib.request.Request(
            RUNTIME_URL,
            data=json.dumps(PAYLOAD).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject", required=True)
    ap.add_argument("--max-minutes", type=int, default=20)
    ap.add_argument("--interval", type=int, default=60)
    args = ap.parse_args()

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rounds = max(1, int(args.max_minutes * 60 / args.interval))

    for i in range(rounds):
        if probe():
            print("[wait_ai] 模型通道已恢复，启动 %s 抽检" % args.subject, flush=True)
            rc = subprocess.run(
                [sys.executable, os.path.join("scripts", "scheduled_qc_guard.py"),
                 "--subject", args.subject],
                cwd=root,
            ).returncode
            print("[wait_ai] 抽检退出码 %s" % rc, flush=True)
            return rc
        print("[wait_ai] 第 %d/%d 次探测失败（503/超时），%ds 后重试"
              % (i + 1, rounds, args.interval), flush=True)
        time.sleep(args.interval)

    print("[wait_ai] %d 分钟内模型通道仍未恢复，放弃自动补跑" % args.max_minutes, flush=True)
    return 2


if __name__ == "__main__":
    sys.exit(main())
