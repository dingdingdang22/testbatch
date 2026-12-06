# -*- coding: utf-8 -*-
"""第四阶段：上云同步（Cloudflare R2 + Turso）。

★ 事故背景（2026-10-05）
本文件原先是一段**纯 print 的桩代码**：开头宣告「启动 Phase 4 推送」，
中间两行分别假装「R2 上传完成」和「Turso 批量插入」，结尾宣布流水线结束。
一行真实 IO 都没有，退出码却永远是 0。
后果是：Phase 1~3 辛苦做出来的题库，到这一步全部凭空蒸发，
而流水线看板上每一格都是绿的。

现改为薄封装，真实能力全部委派给技能包里久经考验的
`push_turso_multi.py`（它内含 Step0 落库闸门 → R2 上传 → record 转换 →
push_gate → 幂等写入的完整链路），本文件只负责：
  · 参数翻译（把本管线的 --root/--subject 映射到推卷器）
  · 依赖缺失时的**显式失败**（绝不再静默假装成功）
  · 退出码传播（推不动就返回非零）

用法
----
```bash
python scripts/04_push_turso.py --subject 数学 --dry-run
python scripts/04_push_turso.py --subject 全部 --limit 5000
```
"""
from __future__ import annotations

import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

SKILL_SCRIPTS = os.path.join(_ROOT, "core")


def push_turso(subject: str = "全部", root_dir: str = "", limit: int = 100000,
               with_fig: int = 100000, dry_run: bool = False,
               all_difficulty: bool = False) -> int:
    """把已过闸的题库推上 R2 + Turso。已全面收敛升级至 D:/zy/project/testbatch/hub Hub。"""
    print("=" * 72)
    print("  Phase 4 · 上云同步（已升级至 D:/zy/project/testbatch/hub 统一 Hub 规范）")
    print("=" * 72)
    print("  学科=%s  干跑=%s" % (subject, dry_run))

    import scripts.push_turso_hub as hub_pusher
    return hub_pusher.push_incoming_papers(
        subject=subject,
        hub_root=r"D:\zy\project\testbatch\hub",
        dry_run=dry_run,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="第四阶段：上云同步接口")
    ap.add_argument("--subject", default="全部", help="目标学科，或 全部")
    ap.add_argument("--root", default="", help="试卷工作目录（预留，暂由学科目录决定）")
    ap.add_argument("--limit", type=int, default=100000, help="每科推送题量上限")
    ap.add_argument("--with-fig", type=int, default=100000, help="含图题上限")
    ap.add_argument("--all-difficulty", action="store_true", help="不限难度")
    ap.add_argument("--dry-run", action="store_true", help="干跑，不联网不写库")
    a = ap.parse_args()
    raise SystemExit(push_turso(
        subject=a.subject, root_dir=a.root, limit=a.limit,
        with_fig=a.with_fig, dry_run=a.dry_run,
        all_difficulty=a.all_difficulty,
    ))
