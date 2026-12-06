# -*- coding: utf-8 -*-
"""诊断 C074 在 Turso 的孤儿记录：与源 jsonl 比对，取证是否为重生前的重复题。"""
import sys, os, json, re, difflib
sys.path.insert(0, r"D:\zy\project\testbatch")
import core.turso_writer as tw

SRC = r"D:\zy\project\testbatch\work_chem9_scan\papers\question_bank\化学9年级_C074.jsonl"
CDN_RE = re.compile(r'https://test\.zyddff\.top/diagrams/chem9_c074/([a-zA-Z0-9_./-]+\.(?:png|jpg|jpeg|gif|webp|svg))')
TAG_RE = re.compile(r'<[^>]+>')

def load_src():
    src = {}
    with open(SRC, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            qid = rec.get("question_id") or rec.get("id")
            c = rec.get("content", {})
            stem = TAG_RE.sub("", str(c.get("stem") or "")).strip()
            src[qid] = {"stem": stem, "rec": rec}
    return src

def turso_stem(r):
    raw = r.get("content") or "{}"
    try:
        c = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        c = {}
    if isinstance(c, str):
        try:
            c = json.loads(c)
        except Exception:
            c = {}
    return TAG_RE.sub("", str(c.get("stem") or "")).strip()

def main():
    src = load_src()
    print(f"[源] C074 当前 qid 数: {len(src)}")
    src_ids = set(src.keys())

    rows = tw._exec(
        "SELECT id, content, solution, updated_at FROM questions "
        "WHERE subject='化学' ORDER BY updated_at DESC LIMIT 150"
    )
    print(f"[Turso] 抽检最新 150 化学记录数: {len(rows)}")

    turso_c074 = {}
    for r in rows:
        qid = r["id"]
        blob = str(r.get("content") or "") + " " + str(r.get("solution") or "")
        if "chem9_c074/" in blob:
            turso_c074[qid] = {
                "imgs": CDN_RE.findall(blob),
                "updated_at": r.get("updated_at"),
            }
    print(f"[Turso] 引用 chem9_c074/ 的记录数: {len(turso_c074)}")

    matches = [q for q in turso_c074 if q in src_ids]
    orphans = [q for q in turso_c074 if q not in src_ids]
    print(f"[比对] 与源吻合(非孤儿): {len(matches)} -> {sorted(matches)}")
    print(f"[比对] 孤儿 qid: {len(orphans)} -> {sorted(orphans)}")

    print("\n================ 孤儿逐一比对取证 ================")
    turso_by_id = {r["id"]: r for r in rows}
    for q in sorted(orphans):
        r = turso_by_id[q]
        ostem = turso_stem(r)
        best, bestscore = None, -1.0
        for sq, sv in src.items():
            ratio = difflib.SequenceMatcher(None, ostem, sv["stem"]).ratio()
            if ratio > bestscore:
                bestscore, best = ratio, sq
        print(f"\n孤儿 {q}")
        print(f"  孤儿 stem : {ostem[:90]}")
        print(f"  最佳匹配源: {best} (相似度 {bestscore:.3f})")
        print(f"  源 stem   : {src[best]['stem'][:90] if best else 'N/A'}")
        print(f"  孤儿引用图: {turso_c074[q]['imgs']}")
        verdict = "✅ 高度重复(可安全删除)" if bestscore >= 0.6 else "⚠️ 相似度低(需人工复核)"
        print(f"  结论: {verdict}")

    # 输出孤儿清单到 stdout 末尾，便于下一步备份删除
    print("\n================ ORPHAN_QIDS_START ================")
    print(json.dumps(sorted(orphans), ensure_ascii=False))
    print("================ ORPHAN_QIDS_END ================")

if __name__ == "__main__":
    main()
