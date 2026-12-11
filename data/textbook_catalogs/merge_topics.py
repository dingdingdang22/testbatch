#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按「科目 + 教材版本」合并「人教版K12教材目录」下的教材知识点 JSON。

规则：
1. 只扫描顶层 *.json，跳过 _ 开头的元数据/备份文件、子目录，以及本脚本产出的合并文件
   （文件名含「知识点.json」的一律跳过，因此可反复重跑）；
2. 分组键 = (subject, version)；version 优先从源文件名解析「<4位年份>版」，
   解析不到时回退条目 id 前缀（如 chi_2019_9b01_01 -> 2019），再不行记为 unknown；
3. 保持条目原 schema 不变，仅追加 source 字段（源教材文件名，去 .json）用于溯源；
4. 全局 id 唯一性校验，冲突即中止；
5. 排序：source（册）-> 文件内原顺序（sort 稳定）；
6. 输出：<中文学科名>人教<版本>版知识点.json
"""
import json
import glob
import os
import re
import sys
import collections

BASE = os.path.dirname(os.path.abspath(__file__))
VER_IN_NAME = re.compile(r"(\d{4})\s*版")
VER_IN_ID = re.compile(r"^[a-z]+_(\d{4})_", re.I)

SUBJECT_CN = {
    "Chinese": "语文",
    "Mathematics": "数学",
    "English": "英语",
    "Physics": "物理",
    "Chemistry": "化学",
    "Biology": "生物",
    "History": "历史",
    "Geography": "地理",
    "Politics": "思想政治",
    "Science": "小学科学",
    "MoralityAndRuleOfLaw": "道德与法治",
}

def out_name(subject, version):
    cn = SUBJECT_CN.get(subject, subject)
    return "%s人教%s版知识点.json" % (cn, version)

def main():
    files = sorted(
        f for f in glob.glob(os.path.join(BASE, "*.json"))
        if not os.path.basename(f).startswith("_")
        and "知识点.json" not in os.path.basename(f)
    )
    if not files:
        print("no source json found", file=sys.stderr)
        return 1

    groups = collections.defaultdict(list)
    stat = []
    for f in files:
        name = os.path.basename(f)
        with open(f, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, list):
            print("SKIP (not a list):", name, file=sys.stderr)
            continue
        src = name[:-5] if name.endswith(".json") else name
        m = VER_IN_NAME.search(src)
        ver_from_name = m.group(1) if m else None
        for it in data:
            it = dict(it)
            it["source"] = src
            ver = ver_from_name
            if not ver:
                mid = VER_IN_ID.match(str(it.get("id", "")))
                ver = mid.group(1) if mid else "unknown"
            groups[(it.get("subject"), ver)].append(it)
        stat.append((src, len(data), ver_from_name))

    all_items = [it for g in groups.values() for it in g]
    counter = collections.Counter(it.get("id") for it in all_items)
    dups = [k for k, c in counter.items() if c > 1]
    if dups:
        print("DUPLICATE IDS (%d): %s" % (len(dups), dups[:10]), file=sys.stderr)
        return 2

    print("=== 源文件（解析到的版本）===")
    for src, n, v in stat:
        print("  %-40s %4d  version=%s" % (src, n, v))

    print("=== 合并输出（科目 x 版本）===")
    total = 0
    keys = sorted(groups, key=lambda k: (
        list(SUBJECT_CN).index(k[0]) if k[0] in SUBJECT_CN else 99,
        str(k[0]), str(k[1]),
    ))
    for subject, ver in keys:
        items = groups[(subject, ver)]
        items.sort(key=lambda it: str(it.get("source")))
        fn = out_name(subject, ver)
        with open(os.path.join(BASE, fn), "w", encoding="utf-8") as fh:
            json.dump(items, fh, ensure_ascii=False, indent=2)
        total += len(items)
        print("  %-32s %4d 条" % (fn, len(items)))
    print("  合计: %d 条 / %d 个文件，id 唯一 %d 个" % (total, len(groups), len(counter)))
    return 0

if __name__ == "__main__":
    sys.exit(main())
