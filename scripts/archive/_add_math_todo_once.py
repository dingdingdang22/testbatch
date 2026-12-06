# -*- coding: utf-8 -*-
"""一次性：为数学9年级追加「人教版专题·原卷版+解析版」成对试卷到 todo_data.json。"""
import json
import os
import re
import shutil
import datetime

ROOT = r"D:\BaiduSyncdisk\数学\M13-1初中数学人教版试卷\9上初中数学试卷"
TODO = r"D:\zy\project\testbatch\work_math9_scan\todo_data.json"

WANT = [
    "专题21.1 一元二次方程的定义及解【八大题型】（人教版）（原卷版）.docx",
    "专题21.2 一元二次方程的解法【八大题型】（人教版）（原卷版）.docx",
    "专题21.5 一元二次方程的实际应用【九大题型】（人教版）（原卷版）.docx",
]


def main():
    data = json.load(open(TODO, encoding="utf-8"))
    idx = {}
    for dp, _, fs in os.walk(ROOT):
        for f in fs:
            idx.setdefault(f, os.path.join(dp, f))

    max_id = 0
    for x in data["todo"]:
        m = re.match(r"^M(\d+)$", x.get("id") or "")
        if m:
            max_id = max(max_id, int(m.group(1)))

    added = []
    for o_name in WANT:
        s_name = o_name.replace("（原卷版）", "（解析版）")
        po, ps = idx.get(o_name), idx.get(s_name)
        if not (po and ps):
            print("MISS", o_name, bool(po), bool(ps))
            continue
        if any(x.get("orig") == os.path.relpath(po, ROOT).replace(os.sep, "/")
               for x in data["todo"]):
            print("DUP", o_name)
            continue
        max_id += 1
        added.append({
            "category": "专题训练",
            "is_answer_card": False,
            "orig": os.path.relpath(po, ROOT).replace(os.sep, "/"),
            "solution_src": os.path.relpath(ps, ROOT).replace(os.sep, "/"),
            "has_answer": True,
            "q_est": 25,
            "n_media": 0,
            "n_wmf": 0,
            "n_ole": 0,
            "char_len": os.path.getsize(po) // 3,
            "read_error": None,
            "status": "待入库",
            "id": "M%03d" % max_id,
        })

    if not added:
        print("无新增")
        return
    data["todo"].extend(added)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(TODO, TODO + ".bak_madd_" + stamp)
    with open(TODO, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for it in added:
        print("+", it["id"], os.path.basename(it["orig"])[:60])


if __name__ == "__main__":
    main()
