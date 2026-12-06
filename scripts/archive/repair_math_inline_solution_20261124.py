# -*- coding: utf-8 -*-
"""数学段「题答混排」批次原位修复（2026-11-24，批次 20261124）。

背景（SOP §0.4 / §5.1 / §6.4）：
  `work_math9_scan/build_papers.py` 对「【解析】紧跟题干、题号不重启、无参考答案
  分界标题」的同步练习卷（M316~M354 一批）无法分流答案区，`solution.txt` 落空，
  【解析】整块被当正文拼进题干：
    · 4 题题干混入【解析】正文（AI 质检 BOUNDARY_MIXING）；
    · 21 题 solution.explanation 落占位文本（「本题源卷解析正文缺失」）。

修复铁律：
  · `make_qid = sha256(pid#n#stem)`——改题干会改 qid，**禁止重切重推**
    （会造出全新 id，旧题残留 → 重复入库、题量虚增）。
  · 只允许 `UPDATE questions SET content=?, solution=? WHERE id=?` 原位修正，
    同步更新仓库镜像 JSONL 与外置预览。
  · 答案只在**能从原卷解析确定性提取**时回填；提取不到就保留显式占位并计入
    `ANSWER_MISSING` 台账，绝不猜（SOP §6.1）。

用法：
  python scripts/repair_math_inline_solution_20261124.py --plan
  python scripts/repair_math_inline_solution_20261124.py --execute
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "core"))
sys.path.insert(0, os.path.join(BASE, "work_math9_scan"))

OUT_ROOT = r"D:\zy\project\scheduled-outputs\question-bank"
LEDGER = os.path.join(OUT_ROOT, "quarantine", "20261124",
                      "insitu_repair_ledger.jsonl")

# 与 build_papers.py 同口径的解析标签
EXPL_HEAD = re.compile(
    r"^\s*(?:【\s*(?:解析|分析|解答|详解|点评|考点|解答过程|思路点拨)\s*】)")
EXPL_SPLIT = re.compile(
    r"(?m)^\s*(?:【\s*(?:解析|分析|解答|详解|点评|考点)\s*】)")
STEM_EXPL_CUT = re.compile(
    r"\n?\s*【\s*(?:解析|分析|解答|详解|点评|考点)\s*】")

PLACEHOLDER_ANS = "（源卷未提供可提取的答案，请对照原题求解；解析见下方）"
PLACEHOLDER_EXP = "（本题源卷解析正文缺失，请对照原题与思路自行推导；答案见下方「答案」栏）"


def _clean_expl(txt):
    """去掉解析标签本身与首尾空白，供 solution.explanation 使用。"""
    s = (txt or "").strip()
    # 内联解析块的来源行形如 `13．【解析】 …`：题号前缀必须剥掉，
    # 否则解析区会显示「13．【解析】…」（批次 20261124 预览实测 18 处）。
    s = re.sub(r"^\s*\d{1,2}\s*[．.、]\s*", "", s)
    s = re.sub(r"^\s*【\s*(?:解析|分析|解答|详解|点评|考点|解答过程|思路点拨)\s*】\s*",
               "", s).strip()
    return s


def _extract_answer(expl, qtype):
    """从原卷解析确定性提取答案；拿不到就返回空串（绝不猜）。

    形态守卫（SOP §6.1「自动改写答案必须可证」）：答案栏只允许**短答案**。
    解法正文（含「解：」「（2）」分步、超长）一律不当作答案，宁可留显式占位
    待人工补录，也绝不把推导过程写进 solution.answer。
    """
    if not expl:
        return ""
    cand = _answer_candidate(expl, qtype)
    if not cand:
        return ""
    cand = cand.strip()
    # 形态守卫（SOP §6.1「自动改写答案必须可证」）：
    # 只拒绝**过程标记开头**（解：/证明：/分析：）与超长串。
    # 多小问的「（1）…；（2）…」是合法答案形态，不能按编号个数拒绝
    # （实测 M324#9 是正确答案却被旧判据清空）。
    if re.search(r"^\s*(?:解|证明|分析)\s*[：:]", cand):
        return ""
    if len(cand) > 60:
        return ""
    return cand


def _answer_candidate(expl, qtype):
    # ① 解析里显式【答案】块
    m = re.search(r"【\s*答案\s*】\s*([^\n【]{1,80})", expl)
    if m:
        cand = m.group(1).strip(" 。．.；;")
        if cand:
            return cand
    # ② 单选题：故选X / 选X
    if qtype in ("single_choice", "multiple_choice"):
        m = re.search(r"(?:故选|应选|答案选)\s*[：:]?\s*([A-F]{1,4})", expl)
        if m:
            return m.group(1)
    # ③ 填空/解答：故答案为X / 答：X
    m = re.search(r"故答案为\s*[：:]?\s*([^\n]{1,80})", expl)
    if m:
        cand = m.group(1).strip(" 。．.")
        if cand:
            return cand
    m = re.search(r"(?m)^\s*(?:答|解)\s*[：:]\s*([^\n]{1,120})", expl)
    if m:
        cand = m.group(1).strip(" 。．.")
        if cand:
            return cand
    return ""


def _leak_answer_from_stem(stem):
    """从「答案被印在横线上」的教师版题干中提取确定性答案。

    仅在题干含 `__<u>...</u>__` 形态（Excel 下划线域）时生效，
    与 strip_embedded_blank_answers 的放行判据完全同口径：
    以中文标点开头的 inner 是相邻填空位之间的连接文字，不计入答案。
    """
    if "__" not in (stem or ""):
        return ""
    _LEAD_PUNCT = re.compile(r"^[，。、；：！？…—·「」『』《》（）〈〉【】‘’“”]")
    out = []
    for m in re.finditer(r"__+([^_\n]{1,40}?)__+", stem):
        inner = re.sub(r"</?u[^>]*>", "", m.group(1)).strip()
        if not inner:
            continue
        if _LEAD_PUNCT.match(inner):
            continue
        if re.fullmatch(r"[（(]\d{1,2}[)）]", inner):
            continue
        # ★ 未闭合下划线的保护：源卷末尾常写 `____`（无闭合），`__+(...?)__+`
        #   会把「横线之后的整段正文」当成 inner 吞进来（实测 M324#6 的答案
        #   尾巴粘出「时，y随x的增大而增大，当」）。答案本身不会含句读分隔符，
        #   命中即判定为跨正文误吞，直接丢弃该段而不是污染答案栏。
        if re.search(r"[。；;，,．]", inner):
            continue
        out.append(inner)
    if not out:
        return ""
    merged = "；".join(out)
    return merged if len(merged) <= 40 else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args()
    if not (args.plan or args.execute):
        ap.error("必须指定 --plan 或 --execute")

    import make_html as M           # 只读：取修复后的 parse_solution
    import core.turso_writer as tw
    from core.score_cleaner import strip_embedded_blank_answers

    qb_dir = os.path.join(BASE, "work_math9_scan", "papers", "question_bank")
    backup_dir = os.path.join(OUT_ROOT, "backups", "math_insitu_20261124")
    pids = ["M351", "M322", "M324", "M342", "M326"]

    sols = {}
    for pid in pids:
        try:
            sols[pid] = M.parse_solution(pid)
        except Exception as ex:
            print("[WARN] parse_solution(%s) 失败: %r" % (pid, ex))
            sols[pid] = {}

    # 基线：外置备份的「检疫后、修复前」原卷题干（幂等重算的唯一真源）
    base_rows = {}
    for pid in pids:
        fp = os.path.join(backup_dir, "数学9年级_%s.jsonl" % pid)
        if not os.path.isfile(fp):
            continue
        with open(fp, encoding="utf-8") as f:
            for l in f:
                if not l.strip():
                    continue
                o = json.loads(l)
                base_rows[o["question_id"]] = {
                    "stem": (o.get("content") or {}).get("stem") or ""
                }

    plan, stats = [], {"stem_cleaned": 0, "expl_filled": 0,
                       "ans_filled": 0, "ans_missing": 0, "skipped": 0}

    for pid in pids:
        fp = os.path.join(backup_dir, "数学9年级_%s.jsonl" % pid)
        if not os.path.isfile(fp):
            fp = os.path.join(qb_dir, "数学9年级_%s.jsonl" % pid)
        with open(fp, encoding="utf-8") as f:
            rows = [json.loads(l) for l in f if l.strip()]

        for r in rows:
            qid = r["question_id"]
            prov = r.get("_provenance") or {}
            n = prov.get("number")
            content = r.get("content") or {}
            solution = r.get("solution") or {}
            stem = content.get("stem") or ""
            expl_old = solution.get("explanation") or ""
            ans_old = solution.get("answer") or ""

            new_stem = STEM_EXPL_CUT.split(stem)[0].strip() if STEM_EXPL_CUT.search(stem) else stem
            # ★ 基线修正（2026-11-24 v2）：修复脚本可能被重复执行，而每一轮都会
            #   基于上一轮（已被部分清洗）的题干再次处理。为防止「清洗判据升级后
            #   无法还原先前误删的正常文字」，一律以**外置备份原卷**为基线重算
            #   目标题干，而不是在库内值上原地叠加。
            base_stem = (base_rows.get(qid) or {}).get("stem", stem)
            new_stem = (STEM_EXPL_CUT.split(base_stem)[0].strip()
                        if STEM_EXPL_CUT.search(base_stem) else base_stem)
            stem_cleaned = new_stem != stem
            # ★ 第二类缺陷：题干下划线内嵌答案剧透（11/62 题）。
            #   `__<u>y</u><u>＝</u>(x－2)²＋1__` 的 inner 全是汉字/公式，被 1.9.8 的
            #   「含汉字即放行」判据放过，题干直接把答案印给学生（与 solution.answer
            #   一字不差）。此处走**已修复**的 strip_embedded_blank_answers 收敛为
            #   标准 `______`，并把原文提取出来作为答案佐证（不改题干语义）。
            stem_after_leak = strip_embedded_blank_answers(new_stem)
            leak_cleaned = stem_after_leak != new_stem
            if leak_cleaned:
                new_stem = stem_after_leak
            stem_cleaned = stem_cleaned or leak_cleaned
            # 题干里被截掉的【解析】段本身就是最权威的解析来源（同段内联版式），
            # 优先于 parse_solution —— 后者只有【解析】独占一段时才切得到。
            inline_expl = ""
            # 内联解析来源必须从**基线与库内值两侧**都尝试：
            #   · 首轮：库内 stem 里含【解析】→ 从库内切出；
            #   · 后续轮：库内已被剥离（stem_cleaned 相对基线才成立），
            #     此时【解析】只剩在**备份基线**里，必须从基线切，
            #     否则 expl_new 为空 → 上一轮带题号前缀的解析永远覆盖不掉。
            for _src in (stem, base_stem):
                _cut = STEM_EXPL_CUT.split(_src, 1)
                if len(_cut) > 1:
                    _cand = _clean_expl(_cut[1])
                    if len(_cand) > len(inline_expl):
                        inline_expl = _cand

            block = sols.get(pid, {}).get(n) or {}
            full = " ".join(block.get("full") or [])
            expl_from_sol = _clean_expl(full) if full else ""
            expl_new = inline_expl or expl_from_sol
            # 解析块必须确有内容且不是【答案】壳
            if expl_new and len(re.sub(r"【\s*答案\s*】", "", expl_new).strip()) < 6:
                expl_new = ""
            # ★ 最终出口再剥一次题号与标签前缀（幂等）：四种来源
            #   （inline/sol_block/库内旧值/备份基线）形态不一，统一在此收口，
            #   避免「解析区显示 5．【解析】…」（批次 20261124 预览实测 6 处）。
            if expl_new:
                # 顺序必须「先剥标签、再剥题号」：`5．【解析】 …` 若先剥题号会得到
                # `【解析】 …`，再用标签正则（`^…` 锚定）就匹配不上了——这正是
                # 批次 20261124 反复出现「5．【解析】…」残留的原因。
                for _ in range(3):
                    _before = expl_new
                    # 先剥题号（`5．【解析】` → `【解析】`），再剥标签
                    expl_new = re.sub(r"^\s*\d{1,2}\s*[．.、]\s*", "", expl_new)
                    expl_new = re.sub(
                        r"^\s*【\s*(?:解析|分析|解答|详解|点评|考点|解答过程|思路点拨)\s*】\s*",
                        "", expl_new)
                    expl_new = expl_new.strip()
                    if expl_new == _before:
                        break

            ans_new = _extract_answer(expl_new, r.get("q_type") or "") if expl_new else ""
            # ⚠️ 明确不做：从「横线内嵌内容」反推答案栏。
            #   教师版题干 `沿__<u>y</u>__轴向__<u>下</u>__平移…` 的 `__` 连续出现时，
            #   `__+(...?)__+` 的成对关系会错位（实测 M324#6 得到「轴向；平移；上」，
            #   顺序与填空位不符）。按 SOP §6.1「自动改写答案必须可证」——拿不出逐个
            #   填空位的确定对应，就绝不写答案栏，保留显式占位并计入 ANSWER_MISSING。
            # ★ 答案与解析重复 → 说明抓到的是解法正文而不是答案（实测
            #   M324#11「解：(1)…(2)…」被当答案）。答案必须是解析里没有的短串。
            if ans_new and expl_new and ans_new.strip() and ans_new.strip() in expl_new:
                ans_new = ""
            # 已入库的长答案（如 M324#11 把「解：(1)…(2)…」的解法正文写进了答案栏）
            # 属于形态违规，收敛为显式占位待人工补录。
            # 判据只认**过程标记开头**（解：/证明：/分析：），绝不认「编号个数」——
            # 多小问题的合法答案本来就是「（1）…；（2）…」，按编号数判会误伤
            # （实测 M324#9「（1）开口向上…；（2）当x<1时…」是正确答案，不能清空）。
            force_placeholder = bool(
                ans_old.strip()
                and re.match(r"^\s*(?:解|证明|分析)\s*[：:]", ans_old.strip())
            )
            # 已入库解析带「NN．【解析】」形态（题号 + 标签前缀）也是缺陷：
            # 前端解析区会显示「5．【解析】…」。判据取「解析开头含题号或标签」。
            expl_head_bad = bool(re.match(
                r"^\s*(?:\d{1,2}\s*[．.、]\s*)?【\s*(?:解析|分析|解答|详解|点评|考点)\s*】",
                expl_old.strip()))
            has_prefix = expl_head_bad
            need_fix = (stem_cleaned
                        or (expl_new and expl_old.strip() in ("", PLACEHOLDER_EXP))
                        or force_placeholder
                        or has_prefix)
            if not need_fix:
                stats["skipped"] += 1
                continue

            new_solution = dict(solution)
            if expl_new:
                new_solution["explanation"] = expl_new
                stats["expl_filled"] += 1
            elif has_prefix:
                # 无新解析可算 → 只对库内值做「剥标签 + 剥题号」幂等收敛
                _s = expl_old.strip()
                for _ in range(3):
                    _b = _s
                    _s = re.sub(r"^\s*\d{1,2}\s*[．.、]\s*", "", _s)
                    _s = re.sub(
                        r"^\s*【\s*(?:解析|分析|解答|详解|点评|考点|解答过程|思路点拨)\s*】\s*",
                        "", _s).strip()
                    if _s == _b:
                        break
                new_solution["explanation"] = _s
                stats["expl_filled"] += 1
            # 单选题答案必须是单字母，否则一律不写回（SOP §6.1 形态守卫）
            if ans_new and r.get("q_type") == "single_choice" and not re.fullmatch(r"[A-F]{1,4}", ans_new.strip()):
                ans_new = ""
            if force_placeholder:
                new_solution["answer"] = PLACEHOLDER_ANS
                stats["ans_missing"] += 1
            elif ans_new and ans_old.strip() in ("", PLACEHOLDER_ANS):
                new_solution["answer"] = ans_new
                stats["ans_filled"] += 1
            elif ans_old.strip() in ("", PLACEHOLDER_ANS):
                new_solution["answer"] = PLACEHOLDER_ANS
                stats["ans_missing"] += 1

            new_content = dict(content)
            new_content["stem"] = new_stem
            if stem_cleaned:
                stats["stem_cleaned"] += 1

            plan.append({
                "qid": qid, "pid": pid, "number": n,
                "stem_cleaned": stem_cleaned,
                "expl_old": expl_old[:80], "expl_new": (expl_new or expl_old)[:80],
                "ans_old": ans_old[:60], "ans_new": new_solution.get("answer", "")[:60],
                "content": new_content, "solution": new_solution,
            })

    print("=" * 78)
    print(" 数学段题答混排·原位修复  |  模式: %s" % ("EXECUTE" if args.execute else "PLAN"))
    print("=" * 78)
    print(" 待修题数: %d   题干剥离【解析】: %d   解析回填: %d   答案回填: %d   答案仍缺: %d   无需修: %d"
          % (len(plan), stats["stem_cleaned"], stats["expl_filled"],
             stats["ans_filled"], stats["ans_missing"], stats["skipped"]))
    for p in plan[:12]:
        print("  - %s %s#%s stem_cleaned=%s ans=%r"
              % (p["qid"], p["pid"], p["number"], p["stem_cleaned"], p["ans_new"]))

    if not args.execute:
        print("\n[PLAN] 未写库。确认无误后加 --execute。")
        return 0

    if not plan:
        print("\n无需修复。")
        return 0

    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    done = 0
    with open(LEDGER, "a", encoding="utf-8") as lf:
        for p in plan:
            tw._exec("UPDATE questions SET content=?, solution=? WHERE id=?",
                     [json.dumps(p["content"], ensure_ascii=False),
                      json.dumps(p["solution"], ensure_ascii=False),
                      p["qid"]])
            # 回读校验
            rows = tw._exec("SELECT content,solution FROM questions WHERE id=?", [p["qid"]])
            rows = rows if isinstance(rows, list) else (rows.rows if hasattr(rows, "rows") else rows)
            ok = bool(rows) and json.loads(rows[0]["content"]).get("stem") == p["content"]["stem"]
            lf.write(json.dumps({
                "ts": ts, "qid": p["qid"], "pid": p["pid"], "number": p["number"],
                "stem_cleaned": p["stem_cleaned"],
                "ans_old": p["ans_old"], "ans_new": p["ans_new"],
                "verified": ok,
            }, ensure_ascii=False) + "\n")
            if ok:
                done += 1
            # 同步仓库镜像 JSONL
            for mirror in (os.path.join(qb_dir, "数学9年级_%s.jsonl" % p["pid"]),):
                if not os.path.isfile(mirror):
                    continue
                lines = []
                with open(mirror, encoding="utf-8") as f:
                    for l in f:
                        if not l.strip():
                            continue
                        o = json.loads(l)
                        if o.get("question_id") == p["qid"]:
                            o["content"] = p["content"]
                            o["solution"] = p["solution"]
                        lines.append(json.dumps(o, ensure_ascii=False))
                with open(mirror, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n")

    print("\n✅ 原位修复完成：%d/%d 题回读校验通过。台账 -> %s" % (done, len(plan), LEDGER))
    return 0 if done == len(plan) else 1


if __name__ == "__main__":
    sys.exit(main())
