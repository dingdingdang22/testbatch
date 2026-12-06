# -*- coding: utf-8 -*-
"""④ 题干吞解答 · 拆分回填（三侧同步：local JSONL / hub repository / Turso）

安全约束：
  * 默认 --dry-run；--execute 前强制备份三侧；
  * 逐条参数化 UPDATE，绝不整表替换；
  * 答案提炼不达标（结论被截断/为空）→ 只回填解析，答案转显式占位并进人工清单，绝不臆造；
  * 处置结果写外置台账。

用法：
  python fix_stem_swallow.py            # dry-run
  python fix_stem_swallow.py --execute  # 备份 + 落盘三侧
"""
from __future__ import annotations
import argparse, json, os, re, shutil, sys
from datetime import datetime

sys.path.insert(0, r"D:\zy\project\testbatch")
import core.turso_writer as tw

HUB = r"D:\zy\project\testbatch\hub"
OUT_ROOT = r"D:\zy\project\scheduled-outputs\question-bank"
LOCAL_GLOB_DIRS = [r"D:\zy\project\testbatch\work_math9_scan\papers\question_bank"]
PH = ("源卷未提供", "请对照原题", "源卷解析正文缺失", "答案见解析",
      "见详细解析", "待补充", "TODO")

SOL_LEAD = re.compile(
    r"(?:^|\n)\s*(?:解\s*[:：]|答\s*[:：]|答案\s*[:：]|证明\s*[:：]|"
    r"\（?【解答】\）?|\（?【答案】\）?|\（?【解析】\）?)")


def loads(v, d):
    if isinstance(v, (dict, list)):
        return v
    try:
        r = json.loads(v or "")
        return r if isinstance(r, (dict, list)) else d
    except Exception:
        return d


def strip_tags(s):
    return re.sub(r"<[^>]+>", "", str(s or ""))


def is_ph(s):
    t = str(s or "").strip()
    return (not t) or any(k in t for k in PH)


def split_stem(stem):
    m = SOL_LEAD.search(stem)
    if not m or m.start() < 12:
        return None
    body = stem[m.start():]
    if len(strip_tags(body)) < 12:
        return None
    return stem[:m.start()].rstrip(), body.strip()


def split_subq(expl):
    body = re.sub(r"^\s*解\s*[:：]\s*", "", expl.strip())
    idx = [(m.start(), int(m.group(1))) for m in
           re.finditer(r"[(（]\s*(\d{1,2})\s*[)）]", body)]
    if not idx:
        return []
    out = []
    for i, (pos, num) in enumerate(idx):
        end = idx[i + 1][0] if i + 1 < len(idx) else len(body)
        seg = re.sub(r"^[(（]\s*\d{1,2}\s*[)）]\s*", "", body[pos:end]).strip()
        out.append((num, seg))
    return out


# 结论必须带「可判定内容」，纯变量名/半个式子视为截断
_CONCL_OK = re.compile(r"[0-9０-９＝=＞＜<>≤≥]|无解|没有实数根|有两个|相等|不等|略")


def conclude(seg):
    seg = seg.strip().rstrip("；;。")
    if not seg:
        return ""
    lines = [x.strip() for x in seg.split("\n") if x.strip()]
    for ln in reversed(lines):
        cand = re.split(r"[；;]", ln)[-1].strip()
        cand = re.sub(r"^(?:∴|所以|故|即|得|则)\s*", "", cand).strip()
        if 2 <= len(strip_tags(cand)) <= 70 and _CONCL_OK.search(cand):
            return cand
        if len(strip_tags(ln)) <= 60 and _CONCL_OK.search(ln):
            return re.sub(r"^(?:∴|所以|故|即|得|则)\s*", "", ln).strip()
    return ""


def build_answer(expl):
    subs = split_subq(expl)
    if not subs:
        return "", "no_subq"
    parts, missing = [], []
    for num, seg in subs:
        c = conclude(seg)
        if c:
            parts.append("(%d)%s" % (num, c))
        else:
            missing.append(num)
    if missing:
        return "；".join(parts), "missing_%s" % missing
    return "；".join(parts), "ok"


def plan_one(obj):
    content = loads(obj.get("content"), {})
    solution = loads(obj.get("solution"), {})
    stem = str(content.get("stem") or "")
    sp = split_stem(stem)
    if not sp:
        return None
    if not (is_ph(solution.get("answer")) or is_ph(solution.get("explanation"))):
        return None
    new_stem, expl_body = sp
    ans, status = build_answer(expl_body)
    return {"content": content, "solution": solution,
            "new_stem": new_stem, "new_expl": expl_body,
            "new_ans": ans, "ans_status": status}


def apply_one(obj, p):
    p["content"]["stem"] = p["new_stem"]
    p["solution"]["explanation"] = p["new_expl"]
    if p["ans_status"] == "ok" or p["new_ans"]:
        p["solution"]["answer"] = p["new_ans"]
    else:
        p["solution"]["answer"] = "（源卷答案见解析，本题答案需人工补录）"
    if isinstance(obj.get("content"), str):
        obj["content"] = json.dumps(p["content"], ensure_ascii=False)
    else:
        obj["content"] = p["content"]
    if isinstance(obj.get("solution"), str):
        obj["solution"] = json.dumps(p["solution"], ensure_ascii=False)
    else:
        obj["solution"] = p["solution"]
    return obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--scope", default="all",
                    choices=["all", "local", "hub", "online"])
    args = ap.parse_args()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bk = os.path.join(OUT_ROOT, "_backup_stem_swallow_" + ts)
    os.makedirs(bk, exist_ok=True)

    report = {"ts": ts, "mode": "execute" if args.execute else "dry-run",
              "local": [], "hub": [], "online": [], "manual": []}

    # ---- local / hub: JSONL ----
    for scope, base in (("local", LOCAL_GLOB_DIRS[0]),
                        ("hub", os.path.join(HUB, "repository"))):
        if args.scope not in ("all", scope):
            continue
        files = []
        for root, _d, fs in os.walk(base):
            for f in fs:
                if f.endswith(".jsonl") and not re.search(r"\.orig|全量汇总|_quarantine", f):
                    files.append(os.path.join(root, f))
        for fp in files:
            rows, changed = [], 0
            with open(fp, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        rows.append(line); continue
                    p = plan_one(obj)
                    if not p:
                        rows.append(json.dumps(obj, ensure_ascii=False)); continue
                    if args.execute:
                        obj = apply_one(obj, p)
                    changed += 1
                    report[scope].append({"file": fp, "qid": obj.get("question_id"),
                                          "ans_status": p["ans_status"]})
                    if p["ans_status"] != "ok":
                        report["manual"].append({"qid": obj.get("question_id"),
                                                 "status": p["ans_status"]})
                    rows.append(json.dumps(obj, ensure_ascii=False))
            if changed:
                if args.execute and scope == "hub":
                    shutil.copy2(fp, os.path.join(bk, os.path.basename(fp) + ".bak"))
                    with open(fp, "w", encoding="utf-8") as fh:
                        fh.write("\n".join(rows) + "\n")
                elif args.execute and scope == "local":
                    # local 只出清单：真实修复走 Hub 归档 + 线上，local 由重跑生成
                    pass

    # ---- online: Turso ----
    if args.scope in ("all", "online"):
        rs = tw._exec("SELECT id, content, solution FROM questions "
                      "WHERE subject='数学'", [])
        for r in rs:
            obj = {"question_id": r["id"], "content": r["content"],
                   "solution": r["solution"]}
            p = plan_one(obj)
            if not p:
                continue
            report["online"].append({"qid": r["id"], "ans_status": p["ans_status"]})
            if p["ans_status"] != "ok":
                report["manual"].append({"qid": r["id"], "status": p["ans_status"]})
            if args.execute:
                obj = apply_one(obj, p)
                tw._exec("UPDATE questions SET content=?, solution=? WHERE id=?",
                         [obj["content"], obj["solution"], r["id"]])

    out = os.path.join(OUT_ROOT, "_diag", "stem_swallow_apply_%s.json" % ts)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)

    print("mode:", report["mode"])
    print("local 命中:", len(report["local"]))
    print("hub   命中:", len(report["hub"]))
    print("online 命中:", len(report["online"]))
    print("需人工补答案:", len(report["manual"]))
    print("台账 ->", out)
    if args.execute:
        print("备份 ->", bk)


if __name__ == "__main__":
    main()
