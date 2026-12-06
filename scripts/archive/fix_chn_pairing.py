# -*- coding: utf-8 -*-
"""语文 9/8/7 三档 todo_data.json 的 orig / solution_src 配对修复。

背景（2026-11-13）：
    make_todo.py 的 stem_key() 只剥离「（答案版）（解析版）（原卷版）」等标签，
    但月考体例的文件名是「（试题版A3）【测试范围：…】（答案版）（全解全析）」混排，
    「试题版A3」「【测试范围…】」不在 VER_LABELS 里，导致：
        · 试题版A3 自成一组 → orig=None, sol=None → 被当作「答案版」回填成 orig==solution_src
        · 答案版/全解全析自成一组 → 只有 sol 没有 orig → 又把答案版当成 orig
    结果 CH020/CH021/CH023 的 orig 指向纯答案文档（0 道题干）、
    CH022/CH024 的 orig==solution_src 且无任何答案 → 全卷答案退化成占位语。

判据（保守，只修明确坏掉的）：
    坏配对定义：orig 与 solution_src 相同 / orig 文件名含（答案版|全解全析|解析版|答题卡）/
              orig 或 solution_src 文件不存在 / solution_src 含「答题卡」
    修复方式：在同一目录里重新挑选
        orig 优先序：试题版A4 > 试题版A3 > 原卷版 > 学生版 > 不含版本标签的普通 docx
        sol  优先序：全解全析 > 解析版 > 答案版 > 含答案 > 参考答案
    已正确的配对一律不动（避免 ID 漂移与重复入库）。
"""
import os
import re
import json
import shutil
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

GRADE_ROOTS = {
    "9": r"D:\BaiduSyncdisk\语文\05.语文9上-试题",
    "8": r"D:\BaiduSyncdisk\语文",   # 8/7 年级共用语文根目录，按 0x.语文N上/下-试题 路径识别
    "7": r"D:\BaiduSyncdisk\语文",
}
WORK = {"9": "work_chn9_scan", "8": "work_chn8_scan", "7": "work_chn7_scan"}


def resolve_root(g, data):
    """优先采用 todo_data.json 里记录的 root（清洗多斜杠），失败再退 GRADE_ROOTS。"""
    raw = str(data.get("root") or "")
    if raw:
        p = re.sub(r"/+", lambda _m: os.sep, raw)
        if os.path.isdir(p):
            return p
    return GRADE_ROOTS[g]

ORIG_BAD = ("答案版", "全解全析", "解析版", "答题卡", "参考答案", "含答案", "含解析")
SOL_BAD = ("答题卡",)

ORIG_PRIORITY = ["试题版A4", "试题版A3", "原卷版", "学生版", "考试版A4", "考试版A3"]


def _norm(s):
    return s.replace(" ", "")


def pick_orig(files, cur_base):
    """从同目录 docx 里挑最像「纯题源」的一本。"""
    cands = []
    for f in files:
        b = os.path.basename(f)
        low = _norm(b)
        if any(k in low for k in ORIG_BAD):
            continue
        score = 100
        for i, kw in enumerate(ORIG_PRIORITY):
            if kw in low:
                score = i
                break
        cands.append((score, b, f))
    if not cands:
        return None
    cands.sort(key=lambda x: (x[0], len(x[1])))
    return cands[0][2]


def pick_sol(files, orig_base):
    """从同目录 docx 里挑最像「解析/答案」的一本，且不能是题源本身。"""
    best = None
    for f in files:
        b = os.path.basename(f)
        low = _norm(b)
        if any(k in low for k in SOL_BAD):
            continue
        if f == orig_base:
            continue
        score = None
        if "全解全析" in low:
            score = 0
        elif "解析版" in low:
            score = 1
        elif "答案版" in low:
            score = 2
        elif "含答案" in low or "参考答案" in low or "答案及评分标准" in low:
            score = 3
        if score is None:
            continue
        if best is None or score < best[0]:
            best = (score, b, f)
    return best[2] if best else None


def is_bad(item, root):
    orig = item.get("orig") or ""
    sol = item.get("solution_src") or ""
    if not orig or not sol:
        return True, "orig/solution_src 为空"
    ob = os.path.basename(orig)
    sb = os.path.basename(sol)
    low_o = _norm(ob)
    if orig == sol:
        return True, "orig == solution_src（题源无答案）"
    if any(k in low_o for k in ORIG_BAD):
        return True, f"orig 指向答案文档（{ob[:34]}）"
    if any(k in _norm(sb) for k in SOL_BAD):
        return True, f"solution_src 指向答题卡（{sb[:34]}）"
    full_o = os.path.join(root, orig)
    full_s = os.path.join(root, sol)
    if not os.path.exists(full_o):
        return True, "orig 文件不存在"
    if not os.path.exists(full_s):
        return True, "solution_src 文件不存在"
    return False, ""


def main():
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    total_fix = 0
    for g, root in GRADE_ROOTS.items():
        todo_path = os.path.join(ROOT, WORK[g], "todo_data.json")
        if not os.path.exists(todo_path):
            print(f"[{g}年级] 缺少 {todo_path}，跳过")
            continue
        with open(todo_path, encoding="utf-8") as f:
            data = json.load(f)
        root = resolve_root(g, data)
        shutil.copy2(todo_path, todo_path + f".bak_pairfix_{stamp}")

        fixed, unresolvable = [], []
        for item in data.get("todo", []):
            bad, why = is_bad(item, root)
            if not bad:
                continue
            # 目录：优先用 orig 所在目录，找不到再退到 solution_src 目录
            d = None
            for cand in (item.get("orig"), item.get("solution_src")):
                if cand:
                    dd = os.path.dirname(os.path.join(root, cand))
                    if os.path.isdir(dd):
                        d = dd
                        break
            if not d:
                unresolvable.append((item["id"], "目录不存在"))
                continue
            files = [os.path.join(d, x) for x in os.listdir(d) if x.lower().endswith(".docx")]
            new_orig = pick_orig(files, item.get("orig"))
            if not new_orig:
                unresolvable.append((item["id"], "同目录无可用纯题源 docx"))
                continue
            new_sol = pick_sol(files, new_orig)
            if not new_sol:
                unresolvable.append((item["id"], "同目录无解析/答案 docx"))
                continue
            old_o, old_s = item.get("orig"), item.get("solution_src")
            item["orig"] = os.path.relpath(new_orig, root).replace("\\", "/")
            item["solution_src"] = os.path.relpath(new_sol, root).replace("\\", "/")
            fixed.append((item["id"], why, os.path.basename(old_o or ""), os.path.basename(old_s or ""),
                          os.path.basename(new_orig), os.path.basename(new_sol)))

        with open(todo_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)

        total_fix += len(fixed)
        print(f"\n===== 语文{g}年级：修复 {len(fixed)} 条，无法修复 {len(unresolvable)} 条 =====")
        for fid, why, oo, os_, no, ns in fixed:
            print(f"  [{fid}] {why}")
            print(f"        orig: {oo[:52]}\n         →   {no[:52]}")
            print(f"        sol : {os_[:52]}\n         →   {ns[:52]}")
        for fid, why in unresolvable:
            print(f"  [{fid}] ✗ {why}")

    print(f"\n合计修复 {total_fix} 条。备份后缀 .bak_pairfix_{stamp}")


if __name__ == "__main__":
    main()
