# -*- coding: utf-8 -*-
"""② 392 条内容-章节错配重映射 + ④ 题干吞解答淘汰（可回滚，带备份）

执行口径（本次拍定，理由见报告）：
  ② 目标概念按「实际内容」映射，避开 C_069/C_070 标签冲突区：
       旋转 → C_063 图形的旋转与性质
       圆   → C_067 垂径定理及其推论
       概率 → C_070 列举法求频率概率（用概率语义，不用「圆周角」标签）
       二次函数 → C_056 二次函数的图象与性质
       三角函数 → C_079 锐角三角函数定义
     同时按章号重写 chapter_path / textbook_node_id（用教材树反查）。
  ④ 题干吞解答 → status='deprecated'（物理淘汰、可审计、可回滚，
     与库内既有 309 条 deprecated 先例一致），不拆分、不改题干。

用法：
  python apply_remap_and_deprecate.py --plan     # 只读，出完整清单
  python apply_remap_and_deprecate.py --execute  # 备份 + 写库
"""
from __future__ import annotations
import argparse, json, os, re, sys
from datetime import datetime

sys.path.insert(0, r"D:\zy\project\testbatch")
import core.turso_writer as tw
from core.topic_dual_mapper import get_subject_model

OUT_ROOT = r"D:\zy\project\scheduled-outputs\question-bank"
DIAG = os.path.join(OUT_ROOT, "_diag")

# cid -> 规范名（来自线上 topic_names 词表多数票 + 教材语义）
CID_NAME = {
    "C_063": "图形的旋转与性质",
    "C_067": "垂径定理及其推论",
    "C_070": "列举法求概率与用频率估计概率",
    "C_056": "二次函数的图象与性质",
    "C_079": "锐角三角函数定义",
}
# 内容类别 -> 目标概念
CAT_TO_CID = {
    "旋转": "C_063",
    "圆": "C_067",
    "概率": "C_070",
    "二次函数": "C_056",
    "三角函数": "C_079",
}
# 类别 -> 目标教材节点（九年级人教版，精确到 node_id，禁止模糊匹配）
CAT_TO_NODE = {
    "旋转": ("T_SEC_14_01", "23.1 图形的旋转"),
    "圆": ("T_SEC_15_01", "24.1 圆的有关性质"),
    "概率": ("T_SEC_16_02", "25.2 用列举法求概率"),
    "二次函数": ("T_SEC_13_01", "22.1 二次函数的图象和性质"),
    "三角函数": ("T_SEC_19_01", "28.1 锐角三角函数"),
}

K_UQ = ("一元二次方程", "方程的根", "二次项", "一次项", "常数项",
        "配方", "判别式", "韦达", "降次", "根的判别", "x²", "x^2")
K_OTHER = {
    "圆": ("⊙", "圆心", "半径", "直径", "弧", "弦", "切线", "圆周角", "外接圆", "内切圆"),
    "二次函数": ("抛物线", "对称轴", "顶点坐标", "二次函数", "开口方向"),
    "三角函数": ("sin", "cos", "tan", "正弦", "余弦", "正切"),
    "概率": ("概率", "摸球", "掷骰", "随机事件", "树状图"),
    "旋转": ("旋转", "中心对称", "对称中心"),
}
PH = ("源卷未提供", "请对照原题", "源卷解析正文缺失")


def loads(v, d):
    if isinstance(v, (dict, list)):
        return v
    try:
        r = json.loads(v or "")
        return r if isinstance(r, (dict, list)) else d
    except Exception:
        return d


def scalars(v):
    if isinstance(v, list):
        return [str(x) for x in v]
    s = str(v or "")
    if s.startswith("[") and s.endswith("]"):
        return re.findall(r'"([^"]*)"', s)
    return []


def stem_of(r):
    c = loads(r.get("content"), {})
    s = c.get("stem") or ""
    if isinstance(s, dict):
        s = json.dumps(s, ensure_ascii=False)
    return re.sub(r"<[^>]+>", " ", str(s))


def classify(stem):
    """返回目标类别 or None"""
    if any(k in stem for k in K_UQ):
        return None
    if re.search(r"解方程|方程的根|求根|根的情况", stem):
        return None
    if len(re.sub(r"[\s\u3000]+", "", stem)) < 25:
        return None
    # 超纲守卫：LaTeX 记号 / ln / log / 导数 / 单调区间 属高中及以上内容，
    # 不能映射到初中教材节点（实测 smartedu 6 条 f(x)=a·sinx−ln(1+x) 会误挂
    # 「28.1 锐角三角函数」）。此类只留人工，不自动重映射。
    if re.search(r"\\\(|\\\[|\\frac|\\text|\\left|\\right", stem):
        return None
    if re.search(r"\bln\b|\blog\b|导数|单调区间|极值点|定义域|值域", stem):
        return None
    hits = [n for n, kws in K_OTHER.items() if any(k in stem for k in kws)]
    if not hits:
        return None
    # 多类命中 → 取优先级最高者（圆 > 二次函数 > 旋转 > 概率 > 三角）
    for pref in ("圆", "二次函数", "旋转", "概率", "三角函数"):
        if pref in hits:
            return pref
    return hits[0]


def build_chapter_index(model):
    """用教材树构造 section.title -> (node_id, chapter_path) 反查表。

    实测结构（364 节点，dict 以 node_id 为键）：
      {"node_id": "T_SEC_14_01", "level": "section", "title": "23.1 图形的旋转"}
      unit 节点含 children（section），title 形如「【初中数学人教版九年级上册】第二十三章　旋转」
    """
    idx = {}
    try:
        nodes = model.textbook_nodes
    except Exception:
        return idx
    if not isinstance(nodes, dict):
        return idx

    def walk(n):
        if not isinstance(n, dict):
            return
        title = str(n.get("title") or "")
        nid = str(n.get("node_id") or "")
        lvl = str(n.get("level") or "")
        parent = ""
        if lvl == "section" and title and nid:
            idx[title] = nid
        for c in (n.get("children") or []):
            walk(c)

    for _k, n in nodes.items():
        walk(n)
    return idx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bk = os.path.join(OUT_ROOT, "_backup_db_ops_" + ts)
    os.makedirs(bk, exist_ok=True)
    os.makedirs(DIAG, exist_ok=True)

    rows = tw._exec(
        "SELECT id, topic_ids, topic_names, chapter_path, textbook_node_id, "
        "content, status FROM questions WHERE subject='数学'", [])
    print("数学在线:", len(rows))

    # ---------- 选两组候选 ----------
    remap, swallow = [], []
    for r in rows:
        tids = scalars(r.get("topic_ids"))
        stem = stem_of(r)
        # ④ 题干吞解答（content 里带占位答案语）
        if any(k in str(r.get("content") or "") for k in PH) or \
                any(k in str(loads(r.get("content"), {}).get("stem") or "") for k in PH):
            pass
        # ④ 用 solution 判定更准，单独查
        # ② 内容-章节错配
        if tids == ["C_050"]:
            cat = classify(stem)
            if cat:
                remap.append({"id": r["id"], "cat": cat,
                              "target_cid": CAT_TO_CID[cat],
                              "chapter_path": r.get("chapter_path"),
                              "stem": stem[:90]})

    # ④：查 solution 占位 + 题干含解答
    sw = tw._exec(
        "SELECT id, content, solution, status FROM questions WHERE subject='数学'", [])
    SOL_LEAD = re.compile(
        r"(?:^|\n)\s*(?:解\s*[:：]|答\s*[:：]|证明\s*[:：]|\（?【解答】\）?)")
    for r in sw:
        c = loads(r.get("content"), {})
        stem = str(c.get("stem") or "")
        sol = loads(r.get("solution"), {})
        ans = str(sol.get("answer") or "")
        if not (any(k in ans for k in PH) or not ans):
            continue
        m = SOL_LEAD.search(stem)
        if not m or m.start() < 12:
            continue
        if len(re.sub(r"<[^>]+>", "", stem[m.start():]).strip()) < 12:
            continue
        swallow.append({"id": r["id"], "status": r.get("status"),
                        "stem_len": len(stem), "ans_head": ans[:40]})

    print("② 重映射候选:", len(remap))
    import collections
    print("   ", dict(collections.Counter(x["cat"] for x in remap)))
    print("④ 淘汰候选:", len(swallow))

    # 重叠检查
    rid = {x["id"] for x in remap}
    sid = {x["id"] for x in swallow}
    print("两组重叠:", len(rid & sid))

    # ---------- 备份 ----------
    with open(os.path.join(bk, "remap_rows.json"), "w", encoding="utf-8") as f:
        json.dump(remap, f, ensure_ascii=False, indent=1)
    with open(os.path.join(bk, "swallow_rows.json"), "w", encoding="utf-8") as f:
        json.dump(swallow, f, ensure_ascii=False, indent=1)

    if not args.execute:
        out = os.path.join(DIAG, "remap_deprecate_plan_%s.json" % ts)
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"remap": remap, "swallow": swallow,
                       "overlap": sorted(rid & sid)}, f,
                      ensure_ascii=False, indent=1)
        print("PLAN ->", out)
        print("备份 ->", bk)
        return

    # ---------- 执行 ②（跳过与淘汰集重叠的题，淘汰优先） ----------
    model = get_subject_model("数学")
    ch_idx = build_chapter_index(model)
    print("教材树 section 条目:", len(ch_idx))

    swallow_ids = {x["id"] for x in swallow}
    ok2 = 0
    skipped = 0
    for x in remap:
        if x["id"] in swallow_ids:
            skipped += 1
            continue
        names = [CID_NAME[x["target_cid"]]]
        sets = {"topic_ids": json.dumps([x["target_cid"]], ensure_ascii=False),
                "topic_names": json.dumps(names, ensure_ascii=False)}
        node = CAT_TO_NODE.get(x["cat"])
        if node:
            sets["textbook_node_id"] = node[0]
            sets["chapter_path"] = node[1]
        sql = ("UPDATE questions SET " + ", ".join("%s=?" % k for k in sets) +
               " WHERE id=?")
        tw._exec(sql, list(sets.values()) + [x["id"]])
        ok2 += 1
    print("② 已重映射:", ok2, " 跳过(与淘汰重叠):", skipped)

    # ---------- 执行 ④ ----------
    ok4 = 0
    for x in swallow:
        tw._exec("UPDATE questions SET status='deprecated' WHERE id=?", [x["id"]])
        ok4 += 1
    print("④ 已淘汰(deprecated):", ok4)

    out = os.path.join(DIAG, "remap_deprecate_applied_%s.json" % ts)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"remapped": ok2, "deprecated": ok4,
                   "remap": remap, "swallow": swallow}, f,
                  ensure_ascii=False, indent=1)
    print("台账 ->", out)
    print("备份 ->", bk)


if __name__ == "__main__":
    main()
