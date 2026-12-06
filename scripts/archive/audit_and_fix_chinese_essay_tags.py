# -*- coding: utf-8 -*-
"""Turso 语文题库 essay/writing 误标审计与清洗工具（支持 --dry-run 与 --apply）。

功能：
1. 审计 subject='语文' 且 (status='published' OR status IS NULL) 中：
   - q_type IN ('essay', 'writing') 的所有题目：
     * 含选择题特征（4 选项或题干选择问句）-> 修正为 single_choice + domain='基础积累与运用'
     * 含阅读选文问答且无大作文要求 -> 修正为 reading_comprehension（保留原阅读类 domain，若原为写作则改为现代文阅读）
     * 含微写作（100~200字小练笔）、古诗意象/默写、多小问综合性学习且无大作文要求 -> 修正为 short_answer + domain='基础积累与运用'
     * 确认为真实大作文（400~800字作文/命题/半命题/材料/话题作文）但 domain != '写作' -> 保留 essay，统一 domain='写作'
   - q_type='short_answer' AND domain='写作' 的所有题目：
     * 实质为大作文 -> 修正为 q_type='essay', domain='写作'
     * 实质为古诗文默写/综合性学习/普通阅读问答 -> 修正 domain='基础积累与运用'
2. 仅修改 q_type、domain、updated_at 字段，绝不触碰双树映射字段。
3. --apply 前强制将待修改原行完整备份至 D:\\zy\\project\\testbatch\\backups\\。
"""
import os
import re
import sys
import json
import argparse
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import turso_writer

BACKUP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backups")

BIG_WRITING_RE = re.compile(
    r"(?:按要求作文|完成作文|根据要求作文|根据要求写作|写一篇.{0,12}(?:作文|文章|记叙文|议论文|说明文|散文|演讲稿|读后感|书信|日记|小传)|"
    r"作文题目|材料作文|命题作文|半命题作文|话题作文|以[“《\"']?.{1,30}[”》\"']?为(?:题|题目|话题)[\s\S]{0,30}写一篇|"
    r"自拟题目[\s\S]{0,20}写一篇|文体不限[\s\S]{0,40}(?:不少于|字数)|"
    r"(?:字数不少于|不少于)\s*(?:400|450|500|550|600|650|700|800)\s*字|600\s*[~～\-—]\s*800\s*字|"
    r"从(?:下面|以下)两(?:个|道)(?:写作任务|题目|作文)中任选)"
)

MICRO_WRITING_RE = re.compile(
    r"(?:微写作|小练笔|(?:字数不少于|不少于)\s*(?:50|80|100|120|150|200)\s*字|(?:50|80|100|120|150|200)\s*字左右)"
)

CHOICE_STEM_RE = re.compile(
    r"(?:下列.*?的一项是|\bA[.．、\s][\s\S]*\bB[.．、\s][\s\S]*\bC[.．、\s][\s\S]*\bD[.．、\s])"
)

READING_QA_RE = re.compile(
    r"阅读(?:课文|选文|下面|以下|《)[^。！？\n]{0,40}回答(?:相关|下列)?问题"
)

DICTATION_RE = re.compile(
    r"(?:补写出下列句子|古诗文名句默写|名句默写)"
)

MULTI_SUB_ACTIVITY_RE = re.compile(
    r"(?:[（(]\s*1\s*[)）][\s\S]*[（(]\s*2\s*[)）]|任务一[\s\S]*任务二|综合性学习|专题学习活动)"
)


def strip_html(s: str) -> str:
    if not s:
        return ""
    text = re.sub(r"<[^>]+>", " ", str(s))
    return re.sub(r"\s+", " ", text).strip()


def classify_row(row: dict) -> tuple[str, str, str]:
    """返回 (target_q_type, target_domain, reason)。"""
    cur_qt = str(row.get("q_type") or "").strip()
    cur_dom = str(row.get("domain") or "").strip()
    raw_content = row.get("content") or "{}"
    try:
        co = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
    except Exception:
        co = {}
    if not isinstance(co, dict):
        co = {}

    stem_raw = str(co.get("stem") or "")
    stem = strip_html(stem_raw)
    opts = co.get("options") or []

    # 1. 大作文强特征优先于选项判断（防止名著读后感作文附带4本备选书目列表被误判为单选）
    if BIG_WRITING_RE.search(stem) and not re.search(r"下列.{0,30}(?:正确|错误|不恰当|有误|相同|不同|恰当)的一项是", stem):
        return "essay", "写作", "确认大作文"

    # 2. 严格选择题特征：必须有 >= 4 个顶层选项，或单问且题干自带带标点 A./B./C./D. 选项
    has_punct_abcd = bool(
        re.search(r"\bA[.．、]\s*\S+[\s\S]*\bB[.．、]\s*\S+[\s\S]*\bC[.．、]\s*\S+[\s\S]*\bD[.．、]\s*\S+", stem)
    )
    if (isinstance(opts, list) and len(opts) >= 4) or (
        CHOICE_STEM_RE.search(stem) and not MULTI_SUB_ACTIVITY_RE.search(stem) and has_punct_abcd
    ):
        return "single_choice", "基础积累与运用", "选择题特征"

    # 2b. 若题干为单选问句但无顶层 options 且无标准标点 A./B./C./D.（如 A滕子京 无标点粘贴），归 short_answer 避免前端无法拆出选项
    if CHOICE_STEM_RE.search(stem) and not MULTI_SUB_ACTIVITY_RE.search(stem) and not has_punct_abcd:
        return "short_answer", "基础积累与运用", "选择问句缺可拆选项安全归简答"

    # 3. 明确微写作 / 多小问综合性学习 / 默写
    if MICRO_WRITING_RE.search(stem):
        return "short_answer", "基础积累与运用", "微写作/片段练笔归简答"
    if DICTATION_RE.search(stem):
        return "short_answer" if MULTI_SUB_ACTIVITY_RE.search(stem) else "fill_blank", "基础积累与运用", "古诗文默写"
    if MULTI_SUB_ACTIVITY_RE.search(stem):
        return "short_answer", "基础积累与运用", "多小问综合性学习"

    # 4. 阅读课文/选文问答
    if READING_QA_RE.search(stem):
        if "阅读" in cur_dom or "课文" in cur_dom or "单元" in cur_dom:
            return "reading_comprehension", cur_dom, "阅读问答保留原阅读域"
        return "reading_comprehension", "现代文阅读", "阅读问答归reading_comprehension"

    # 5. 其余含“作文/写一篇文章”隐含大作文意图的短提示，以及所有非写作域误标为 essay 的普通简答
    if cur_qt in ("essay", "writing"):
        # 检查是否是明显诗歌/文本问答（如“说说...”“有哪些...”“赏析...”）
        if re.search(r"(?:说说|概括|赏析|品析|分析|简析|有哪些|请至少写出)", stem) and not re.search(r"作文|写一篇", stem):
            return "short_answer", "基础积累与运用", "非作文文本简答"
        # 检查是否带明显“写一篇/题目：”
        if re.search(r"(?:写一篇|题目[：:]|写作要求|请以.{1,30}为题)", stem):
            return "essay", "写作", "确认作文"
        return "short_answer", "基础积累与运用", "无明确大作文特征归简答"

    # 6. short_answer + domain='写作'：已未命中大作文，统一移出写作域
    if cur_qt == "short_answer" and cur_dom == "写作":
        return "short_answer", "基础积累与运用", "普通简答移出写作域"

    return cur_qt, cur_dom, "保持不变"


def main():
    parser = argparse.ArgumentParser(description="Turso 语文 essay/writing 标签审计与清洗")
    parser.add_argument("--apply", action="store_true", help="真正写入 Turso（默认只读 --dry-run）")
    args = parser.parse_args()

    essay_rows = turso_writer._exec(
        """SELECT id, subject, grade, domain, q_type, content
             FROM questions
            WHERE subject = '语文'
              AND (status = 'published' OR status IS NULL)
              AND (q_type IN ('essay', 'writing') OR (q_type = 'short_answer' AND domain = '写作'))"""
    )

    print(f"扫描目标总数: {len(essay_rows)}")
    changes = []
    for row in essay_rows:
        cur_qt = str(row.get("q_type") or "").strip()
        cur_dom = str(row.get("domain") or "").strip()
        new_qt, new_dom, reason = classify_row(row)
        if new_qt != cur_qt or new_dom != cur_dom:
            co = {}
            try:
                co = json.loads(row.get("content") or "{}")
            except Exception:
                pass
            stem_preview = strip_html(str(co.get("stem") or ""))[:90]
            changes.append({
                "id": row["id"],
                "grade": row.get("grade"),
                "old_q_type": cur_qt,
                "new_q_type": new_qt,
                "old_domain": cur_dom,
                "new_domain": new_dom,
                "reason": reason,
                "stem_preview": stem_preview,
            })

    print(f"待修正记录数: {len(changes)}")
    for c in changes:
        print(
            f"  [{c['id']}] ({c['old_q_type']} / {c['old_domain']}) -> "
            f"({c['new_q_type']} / {c['new_domain']}) [{c['reason']}] | {c['stem_preview']}"
        )

    if not args.apply:
        print("\n当前为 --dry-run 模式，未对 Turso 做任何写入。确认无误后请加 --apply 执行。")
        return

    if not changes:
        print("\n无需修正，Turso 数据已洁净。")
        return

    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = os.path.join(BACKUP_DIR, f"chinese_essay_fix_{ts}.json")
    change_ids = {c["id"] for c in changes}
    backup_rows = [r for r in essay_rows if r["id"] in change_ids]
    with open(backup_path, "w", encoding="utf-8") as fp:
        json.dump({"timestamp": ts, "changes": changes, "original_rows": backup_rows}, fp, ensure_ascii=False, indent=2)
    print(f"\n已备份 {len(backup_rows)} 条原记录至: {backup_path}")

    updated = 0
    for c in changes:
        n_chg = turso_writer._exec(
            "UPDATE questions SET q_type = ?, domain = ?, updated_at = datetime('now') WHERE id = ?",
            [c["new_q_type"], c["new_domain"], c["id"]],
            fetch=False,
        )
        updated += int(n_chg or 0)
    print(f"Turso 更新完成，受影响行数: {updated}")

    remain_essay = turso_writer._exec(
        """SELECT id, domain, q_type FROM questions
            WHERE subject = '语文'
              AND (status = 'published' OR status IS NULL)
              AND q_type IN ('essay', 'writing')"""
    )
    bad_dom = [r for r in remain_essay if r.get("domain") != "写作"]
    print(f"清洗后复核：语文 essay/writing 剩余 {len(remain_essay)} 题，其中 domain!='写作' 数量: {len(bad_dom)}")


if __name__ == "__main__":
    main()
