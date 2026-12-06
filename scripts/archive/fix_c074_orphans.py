# -*- coding: utf-8 -*-
"""备份并删除 C074 在 Turso 的 4 条孤儿重复记录（重生前的旧版，已被新 qid 完整替代）。
备份目录：D:\zy\project\testbatch\hub\backups\c074_orphans_<ts>.json
删除前已取证：每条孤儿 stem 与源当前 qid 相似度 1.000（完全重复）。
"""
import sys, os, json, datetime
sys.path.insert(0, r"D:\zy\project\testbatch")
import core.turso_writer as tw

ORPHANS = [
    "Q_CHEM9_2FB9DCC57E",
    "Q_CHEM9_9D17419AB1",
    "Q_CHEM9_CC8E661DA7",
    "Q_CHEM9_D5AAB4A3BE",
]
BACKUP_DIR = r"D:\zy\project\testbatch\hub\backups"
os.makedirs(BACKUP_DIR, exist_ok=True)
ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
backup_path = os.path.join(BACKUP_DIR, f"c074_orphans_{ts}.json")

def main():
    # 1) 备份：拉取完整行
    backup_rows = []
    for qid in ORPHANS:
        rows = tw._exec("SELECT * FROM questions WHERE id=?", [qid])
        if rows:
            backup_rows.append(rows[0])
            print(f"  备份 {qid}: 列数={len(rows[0])}")
        else:
            print(f"  ⚠️ {qid} 线上已不存在（无需删除）")
    with open(backup_path, "w", encoding="utf-8") as f:
        json.dump({"orphans": ORPHANS, "rows": backup_rows,
                   "deleted_at": ts}, f, ensure_ascii=False, indent=2)
    print(f"✅ 备份已写入: {backup_path} (共 {len(backup_rows)} 条)")

    # 2) 删除孤儿
    deleted = 0
    for qid in ORPHANS:
        try:
            tw.delete_question(qid)
            deleted += 1
            print(f"  已删除 {qid}")
        except Exception as e:
            print(f"  ❌ 删除 {qid} 失败: {e}")
    print(f"✅ 删除完成: {deleted}/{len(ORPHANS)} 条孤儿记录")

    # 3) 复查：确认线上已无这些 qid
    remain = []
    for qid in ORPHANS:
        rows = tw._exec("SELECT id FROM questions WHERE id=?", [qid])
        if rows:
            remain.append(qid)
    if remain:
        print(f"⚠️ 仍有残留: {remain}")
    else:
        print("✅ 复查确认：4 条孤儿均已从 Turso 移除")

if __name__ == "__main__":
    main()
