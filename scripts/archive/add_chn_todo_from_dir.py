# -*- coding: utf-8 -*-
"""按目录把「试题版/试卷版/原卷版 + 解析版/答案及评分标准/全解全析」成对试卷
追加进指定年级的 todo_data.json，并分配新 ID。

背景（2026-11-13）：
    work_chn*_scan/make_todo.py 的 stem_key() 只剥离有限的版本标签，
    「试题版A3」「试卷版A4」「【测试范围…】」等不在白名单里，
    导致语文9上「单元测试」整个目录被拆成互不相干的单文件分组、多数落成
    orig==solution_src 的坏配对，todo 里只剩 1 套单元卷可用。
    本脚本不走 stem_key，直接按下述规则成对：
        题源：试题版A4 > 试题版A3 > 试卷版A4 > 原卷版 > 学生版 > 考试版A4/A3
        解析：解析版 > 全解全析 > 答案及评分标准 > 答案版 > 参考答案
    同一「基础名」下取最优一对，且与 todo 内已有 orig 去重。

用法：
    python scripts/add_chn_todo_from_dir.py --grade 9 --dir "单元测试" --limit 2
"""
import os
import re
import json
import argparse
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

WORK = {"9": "work_chn9_scan", "8": "work_chn8_scan", "7": "work_chn7_scan"}
DEFAULT_ROOT = {
    "9": r"D:\BaiduSyncdisk\语文\05.语文9上-试题",
    "8": r"D:\BaiduSyncdisk\语文",
    "7": r"D:\BaiduSyncdisk\语文",
}

ORIG_PAT = ["试题版A4", "试题版A3", "试卷版A4", "原卷版", "学生版", "考试版A4", "考试版A3", "（A4）", "（A3）"]
SOL_PAT = ["解析版", "全解全析", "答案及评分标准", "答案版", "含答案", "参考答案"]
BAD_ANY = ("答题卡", "答题纸", "资料预览图", "教师工作包")


def base_key(name):
    """去掉版本标签后的基础名，用来把同一套卷的不同版本归到一组。"""
    b = os.path.splitext(name)[0]
    b = re.sub(r'[（(【\[]\s*(?:试题版A3|试题版A4|试卷版A4|考试版A3|考试版A4|原卷版|解析版|'
               r'全解全析|答案版|答案及评分标准|参考答案|含答案|含解析|学生版|教师版)\s*[)）】\]]',
               '', b)
    b = re.sub(r'【[^】]*】', '', b)
    b = re.sub(r'[\s\-_—－–]+$', '', b)
    return re.sub(r'\s+', ' ', b).strip()


def pick(files, pats):
    for kw in pats:
        hit = [f for f in files if kw in os.path.basename(f)]
        if hit:
            hit.sort(key=lambda x: len(os.path.basename(x)))
            return hit[0]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--grade", required=True, choices=["9", "8", "7"])
    ap.add_argument("--dir", required=True, help="相对年级根目录的子目录，如 单元测试")
    ap.add_argument("--limit", type=int, default=2, help="本次追加的最大套数")
    ap.add_argument("--category", default=None, help="写入 todo 的 category，默认取目录名")
    ap.add_argument("--root", default=None)
    args = ap.parse_args()

    work = os.path.join(ROOT, WORK[args.grade])
    todo_path = os.path.join(work, "todo_data.json")
    with open(todo_path, encoding="utf-8") as f:
        data = json.load(f)

    root = args.root
    if not root:
        raw = str(data.get("root") or "")
        cand = re.sub(r"/+", lambda _m: os.sep, raw) if raw else ""
        root = cand if cand and os.path.isdir(cand) else DEFAULT_ROOT[args.grade]
    # 9 年级 todo 的 root 指到「05.语文9上-试题」，8/7 指到「语文」根
    target = os.path.join(root, args.dir)
    if not os.path.isdir(target):
        target = os.path.join(DEFAULT_ROOT[args.grade], args.dir)
    if not os.path.isdir(target):
        raise SystemExit(f"目录不存在：{args.dir}")

    files = [os.path.join(target, x) for x in os.listdir(target) if x.lower().endswith(".docx")]
    files = [f for f in files if not any(b in os.path.basename(f) for b in BAD_ANY)]

    groups = {}
    for f in files:
        groups.setdefault(base_key(os.path.basename(f)), []).append(f)

    existing = {os.path.normcase(os.path.join(root, (x.get("orig") or "").replace("/", os.sep)))
                for x in data.get("todo", [])}
    max_id = 0
    for x in data.get("todo", []):
        m = re.match(r'^CH(\d+)$', x.get("id") or "")
        if m:
            max_id = max(max_id, int(m.group(1)))

    added, skipped = [], []
    for bk, grp in sorted(groups.items()):
        if len(added) >= args.limit:
            break
        o = pick(grp, ORIG_PAT)
        s = pick(grp, SOL_PAT)
        if not o or not s or o == s:
            skipped.append((bk, "无法成对"))
            continue
        if os.path.normcase(o) in existing:
            skipped.append((bk, "已在 todo 中"))
            continue
        max_id += 1
        item = {
            "category": args.category or args.dir,
            "is_answer_card": False,
            "orig": os.path.relpath(o, root).replace("\\", "/"),
            "solution_src": os.path.relpath(s, root).replace("\\", "/"),
            "has_answer": True,
            "q_est": 20,
            "n_media": 0,
            "n_wmf": 0,
            "n_ole": 0,
            "char_len": os.path.getsize(o) // 3,
            "read_error": None,
            "status": "待入库",
            "id": f"CH{max_id:03d}",
        }
        data["todo"].append(item)
        existing.add(os.path.normcase(o))
        added.append(item)

    if added:
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        import shutil
        shutil.copy2(todo_path, todo_path + f".bak_addtodo_{stamp}")
        with open(todo_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)

    print(f"目录 {args.dir}：分组 {len(groups)}，新增 {len(added)} 套，跳过 {len(skipped)}")
    for it in added:
        print(f"  + {it['id']}  {os.path.basename(it['orig'])[:56]}")
        print(f"          解析 {os.path.basename(it['solution_src'])[:56]}")
    for bk, why in skipped[:8]:
        print(f"  - 跳过 {bk[:40]}：{why}")


if __name__ == "__main__":
    main()
