# -*- coding: utf-8 -*-
"""质检闸门「带痕放行」工具（旧管线五科共用，单一真源）。

★ 为什么需要这个模块
质检闸门是**后置**的：make_jsonl 先 build_paper 写出 jsonl，再拿 qc_gate
校验刚写的文件。因此 exit(2) 时**题已经出来了**，被拦的是「入库放行」
（sync_todo 标记完成那一步），不是出量能力。

当阻断项来自**源卷固有缺陷**（如 M002 选项文本全空、解析整卷缺失）
而非管线错误时，运营侧需要「先把这批题放进去，事后再清洗」的通道。

★ 硬纪律：放行必须留痕
绝不允许静默放行。每条被放行的记录都要写入 `_qc_override` 标记，
使「质检通过」与「压根没检 / 带缺陷放行」事后可被区分。
不留痕的放行 = 脏数据静默入库，这是本模块存在的唯一反面理由。

用法
────
命令行：    python make_jsonl.py M002 --allow-blocked
环境变量：  ALLOW_BLOCKED=1 python make_jsonl.py M002
"""

import json
import os
import re
import sys
from datetime import datetime

FLAG = "--allow-blocked"
ENV = "ALLOW_BLOCKED"

# where 形如  M002/6A8820#L1  →  (pid, qid6, number)
_WHERE = re.compile(r"^(?P<pid>[A-Za-z0-9_]+)/(?P<qid6>[0-9A-Fa-f]{6})#L(?P<num>\d+)")


def allow_requested(argv=None) -> bool:
    """是否显式请求了带痕放行。

    只认显式开关：命令行 --allow-blocked 或环境变量 ALLOW_BLOCKED=1。
    默认（无开关）行为保持原样——有阻断就中止。
    """
    if os.environ.get(ENV, "").strip() in ("1", "true", "True", "yes"):
        return True
    return FLAG in (argv if argv is not None else sys.argv)


def strip_flag(argv):
    """从 argv 里摘掉放行开关，避免它被当成试卷号（target_pids）。"""
    return [a for a in argv if a != FLAG]


def _parse_where(detail: str):
    """从 qc_gate 的 fatal detail 里解出 (pid, qid6, number)。"""
    head = detail.split("→", 1)[0].strip()
    m = _WHERE.match(head)
    if not m:
        return None
    return m.group("pid"), m.group("qid6"), int(m.group("num"))


def _find_rows(rows, qid6, num):
    """定位闸门命中行，返回 (行列表, 是否歧义)。

    ★ 踩坑：不能把题号当主键。
    M002 实测同一份 jsonl 内 `number` 重复（行19/25 同为 20，行20/26 同为 21，
    行22/29 同为 24）——同一卷被抽出了两套。若用 number 兜底会误命中多行，
    表现为「多标 + 漏标」。question_id 才是唯一键。

    策略：qid6 尾缀优先（唯一）；只有 qid 完全匹配不到时才退到题号，
    此时若命中多行即判为歧义，宁可全标也绝不漏标（漏标=静默放行）。
    """
    if qid6:
        by_qid = [r for r in rows
                  if str(r.get("question_id") or "").upper().endswith(qid6.upper())]
        if by_qid:
            return by_qid, False
    by_num = [r for r in rows
              if num is not None and (r.get("_provenance") or {}).get("number") == num]
    return by_num, len(by_num) > 1


def apply_override(fp: str, rep, note: str = "") -> int:
    """给 rep.fatal 命中的题写入 _qc_override 标记，返回被标记题数。

    rep 为 qc_gate.GateReport；fp 为该 rep 对应的 jsonl 路径。
    只追加字段，不动其余内容；写坏时抛异常由调用方决定。
    """
    hits = {}
    for _file, gate, detail in getattr(rep, "fatal", []):
        parsed = _parse_where(detail)
        if not parsed:
            continue
        _pid, qid6, num = parsed
        hits.setdefault((qid6, num), {"gates": [], "details": []})
        if gate not in hits[(qid6, num)]["gates"]:
            hits[(qid6, num)]["gates"].append(gate)
        txt = detail.split("→", 1)[-1].strip()
        if txt not in hits[(qid6, num)]["details"]:
            hits[(qid6, num)]["details"].append(txt)

    if not hits:
        return 0

    rows = []
    with open(fp, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))

    stamp = datetime.now().isoformat(timespec="seconds")
    seen = set()          # 已标记行的 id，避免重复计数
    for (qid6, num), info in hits.items():
        targets, ambiguous = _find_rows(rows, qid6, num)
        for row in targets:
            prev = row.get("_qc_override")
            if prev:
                # 同一行被多条闸门命中：合并，绝不能覆盖（覆盖=留痕丢失）
                for g in info["gates"]:
                    if g not in prev["gates"]:
                        prev["gates"].append(g)
                for t in info["details"]:
                    if t not in prev["details"] and len(prev["details"]) < 6:
                        prev["details"].append(t)
            else:
                row["_qc_override"] = {
                    "allowed_at": stamp,
                    "mode": "operator-override",
                    "gates": sorted(info["gates"]),
                    "details": info["details"][:6],
                    "operator_note": note or FLAG,
                }
            if ambiguous:
                row["_qc_override"]["ambiguous"] = True
            seen.add(id(row))
    marked = len(seen)

    if marked:
        tmp = fp + ".tmp_override"
        with open(tmp, "w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        os.replace(tmp, fp)
    return marked


def banner(marked: int, failed: int) -> None:
    """放行后的醒目提示——必须让人一眼看出这不是「质检通过」。"""
    print("\n" + "!" * 68)
    print("  ⚠️  带痕放行已生效（%s）" % FLAG)
    print("     阻断项 %d 项，**未修复**，已原样放行入库。" % failed)
    print("     被放行记录 %d 条，均带 _qc_override 标记，可事后筛选清洗。" % marked)
    print("     筛选示例：jq 'select(._qc_override)' xxx.jsonl")
    print("!" * 68)


if __name__ == "__main__":
    # 自检：不带开关必须 False，带开关必须 True
    assert allow_requested(["M002"]) is False, "默认不得放行"
    assert allow_requested(["M002", FLAG]) is True, "显式开关应放行"
    assert strip_flag(["M002", FLAG]) == ["M002"], "开关须从 pid 列表摘除"
    assert _parse_where("M002/6A8820#L1 → 单选题答案非法：xx") == ("M002", "6A8820", 1)
    assert _parse_where("无效格式") is None

    # M002 实景：题号 20 重复出现在两行，qid 唯一
    rows = [
        {"question_id": "Q_MATH9_9935ED6FAA", "_provenance": {"number": 20}},
        {"question_id": "Q_MATH9_F5CB48CD4B", "_provenance": {"number": 20}},
    ]
    hit, amb = _find_rows(rows, "ED6FAA", 20)
    assert len(hit) == 1 and hit[0]["question_id"].endswith("ED6FAA"), "qid 必须唯一命中"
    assert amb is False, "qid 命中不得判歧义"
    hit2, amb2 = _find_rows(rows, "ZZZZZZ", 20)      # qid 不存在 → 退到题号
    assert len(hit2) == 2 and amb2 is True, "题号歧义必须全标并标记 ambiguous"
    print("✅ qc_override 自检通过（含题号歧义用例）")
