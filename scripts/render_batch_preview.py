# -*- coding: utf-8 -*-
"""每日题库批次 · 本地预览 HTML 渲染器（定时任务硬交付物）。

纯本地、只读、不联网、不写库、不改门禁；失败段同样必须产出 HTML。

用法：
  python scripts/render_batch_preview.py --batch 20261116 --stage 语文9
  python scripts/render_batch_preview.py --batch 20261116            # 全部段 + 总览索引
  python scripts/render_batch_preview.py                             # 自动推断批次，全部段

产物根目录（可用环境变量 QUESTION_BANK_PREVIEW_ROOT 覆盖）：
  D:/zy/project/scheduled-outputs/question-bank/
    <batch>_<stage>_preview.html     每段预览
    <batch>_all_preview.html         全批次总览（链接各段）
    media_<pid>/ media_sol_<pid>/    本批次引用到的本地配图副本

stdout 会打印 PREVIEW_HTML=<绝对路径>（单段）/ PREVIEW_INDEX=<绝对路径>（全段），
供编排器与定时任务会话抓取。
"""
import os
import re
import sys
import json
import html
import shutil
import argparse
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.path.join(BASE, "state")
DEFAULT_OUT = r"D:\zy\project\scheduled-outputs\question-bank"

# 2026-11-18：共享表格渲染层（Markdown 竖线表格 -> HTML <table> 兜底）
sys.path.insert(0, BASE)
try:
    from core.table_render import md_tables_to_html as _md_tables_to_html, TABLE_CSS
except Exception:      # 共享层缺失不应让预览整体失败
    def _md_tables_to_html(s):
        return s
    TABLE_CSS = ""

# 与 daily_batch_orchestrator.py 的 STAGES / qb_file 命名保持一致
WORKSPACE = {
    "物理":    ("work_phys9_scan",   "物理9年级"),
    "物理8":   ("work_phys8_scan",   "物理8年级"),
    "物理高一": ("work_phys_g1_scan", "物理高一"),
    "物理高二": ("work_phys_g2_scan", "物理高二"),
    "物理高三": ("work_phys_g3_scan", "物理高三"),
    "化学":    ("work_chem9_scan",   "化学9年级"),
    "化学高一": ("work_chem_g1_scan", "化学高一"),
    "化学高二": ("work_chem_g2_scan", "化学高二"),
    "化学高三": ("work_chem_g3_scan", "化学高三"),
    "数学":    ("work_math9_scan",   "数学9年级"),
    "数学8":   ("work_math8_scan",   "数学8年级"),
    "数学7":   ("work_math7_scan",   "数学7年级"),
    "数学高一": ("work_math_g1_scan", "数学高一"),
    "数学高二": ("work_math_g2_scan", "数学高二"),
    "数学高三": ("work_math_g3_scan", "数学高三"),
    "语文9":   ("work_chn9_scan",    "语文9年级"),
    "语文8":   ("work_chn8_scan",    "语文8年级"),
    "语文7":   ("work_chn7_scan",    "语文7年级"),
    "语文高一": ("work_chn_g1_scan",  "语文高一"),
    "语文高二": ("work_chn_g2_scan",  "语文高二"),
    "语文高三": ("work_chn_g3_scan",  "语文高三"),
}
STAGES = list(WORKSPACE)
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp")
SKIP_FILES = ("全量汇总", "turso_ready", "汇总", "remote_sync", "mirror")

_SCRIPT_RE = re.compile(r"<\s*script[^>]*>.*?<\s*/\s*script\s*>", re.I | re.S)
_REL_IMG_RE = re.compile(
    r"""(src\s*=\s*)(["'])(media_sol/|media/)([^"']+)\2""", re.I)
_ABS_IMG_RE = re.compile(
    r"""(src\s*=\s*)(["'])file:/{2,3}[^"']*?/(media_sol|media)/([^"']+)\2""", re.I)


def now():
    return datetime.now()


def batch_id(ts=None):
    """跨零点锚点，与编排器一致：20:00 之后启动算次日批次。"""
    t = ts or now()
    if t.hour >= 20:
        t = t + timedelta(days=1)
    return t.strftime("%Y%m%d")


def state_path(batch):
    return os.path.join(STATE_DIR, "daily_batch_%s.json" % batch)  # STATE_DIR 可被 --state-dir 覆盖


def load_state(batch):
    p = state_path(batch)
    if not os.path.exists(p):
        return None
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def esc(v):
    return html.escape(str(v if v is not None else ""), quote=True)


def safe_html(v):
    """题干/解析本身是 HTML 片段（含 <img>/<table>），仅剥离脚本标签。

    2026-11-18：追加 Markdown 竖线表格 -> HTML <table> 转换。
    历史批次（化学 309 题 / 语文 107 题 / 数学 2 题）落库的是 Markdown 表格，
    预处理层已改为 HTML，但存量数据仍在线上，故渲染侧做幂等兜底，保证
    「预览永远看得见表格」，不依赖数据何时被回刷。
    """
    s = _SCRIPT_RE.sub("", str(v if v is not None else ""))
    try:
        return _md_tables_to_html(s)
    except Exception:
        return s


def nl2br(v):
    return str(v if v is not None else "").replace("\n", "<br>\n")


def text_of(v):
    """material / shared_passage 可能是 str 或 {'text': ...}。"""
    if isinstance(v, dict):
        v = v.get("text") or v.get("content") or ""
    return "" if v is None else str(v)


def find_jsonl(stage, pid):
    """优先精确文件名；找不到时按 _provenance.paper 扫单卷 JSONL（排除汇总类）。"""
    ws, prefix = WORKSPACE[stage]
    qb = os.path.join(BASE, ws, "papers", "question_bank")
    exact = os.path.join(qb, "%s_%s.jsonl" % (prefix, pid))
    if os.path.exists(exact):
        return [exact]
    hits = []
    if not os.path.isdir(qb):
        return hits
    for fn in sorted(os.listdir(qb)):
        if not fn.endswith(".jsonl") or any(k in fn for k in SKIP_FILES):
            continue
        fp = os.path.join(qb, fn)
        try:
            with open(fp, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    if (json.loads(line).get("_provenance") or {}).get("paper") == pid:
                        hits.append(fp)
                        break
        except Exception:
            continue
    return hits


def read_questions(stage, pid):
    """只收本卷题；扫目录模式下按 question_id 去重，避免汇总文件造成题数虚高。"""
    rows, seen = [], set()
    for fp in find_jsonl(stage, pid):
        with open(fp, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    q = json.loads(line)
                except Exception:
                    continue
                if (q.get("_provenance") or {}).get("paper") != pid:
                    continue
                qid = q.get("question_id") or id(q)
                if qid in seen:
                    continue
                seen.add(qid)
                rows.append(q)
    rows.sort(key=lambda q: (q.get("_provenance") or {}).get("number")
              if isinstance((q.get("_provenance") or {}).get("number"), int) else 9999)
    return rows


def fix_media(text, pid, refs):
    """把 media/ media_sol/ 与 file:/// 绝对引用改写为同目录相对路径，并登记引用文件。"""
    if not text:
        return text

    def rel_sub(m):
        kind = "media_sol" if m.group(3).lower().startswith("media_sol") else "media"
        fname = m.group(4)
        fname = re.sub(r"\.wmf$", ".png", fname, flags=re.I)
        refs.setdefault(pid, set()).add((kind, fname))
        return '%s"%s_%s/%s"' % (m.group(1), kind, pid, fname)

    def abs_sub(m):
        kind = m.group(3).lower()
        fname = re.sub(r"\.wmf$", ".png", m.group(4), flags=re.I)
        refs.setdefault(pid, set()).add((kind, fname))
        return '%s"%s_%s/%s"' % (m.group(1), kind, pid, fname)

    text = _ABS_IMG_RE.sub(abs_sub, text)
    text = _REL_IMG_RE.sub(rel_sub, text)
    text = re.sub(r"\.wmf(?=[\"'\s>])", ".png", text, flags=re.I)
    return text


def media_source(stage, pid, kind):
    ws = WORKSPACE[stage][0]
    cands = [os.path.join(BASE, ws, "papers", pid, kind)]
    # 兜底：同一个 pid 偶尔会在其它工作区留有配图
    for other in WORKSPACE.values():
        cands.append(os.path.join(BASE, other[0], "papers", pid, kind))
    for d in cands:
        if os.path.isdir(d):
            return d
    return None


def copy_refs(stage, refs, out_dir):
    """只复制本批次 HTML 真正引用到的图片，避免整目录搬运上千文件。"""
    copied, missing = 0, 0
    for pid, items in refs.items():
        for kind, fname in sorted(items):
            if not fname.lower().endswith(IMAGE_EXT):
                missing += 1
                continue
            src_dir = media_source(stage, pid, kind)
            dst_dir = os.path.join(out_dir, "%s_%s" % (kind, pid))
            src = os.path.join(src_dir, fname) if src_dir else ""
            dst = os.path.join(dst_dir, fname)
            if os.path.exists(dst):
                continue
            if not src or not os.path.isfile(src):
                # 引用已由 .wmf 改写为 .png 时，若源文件未做过 WMF→PNG 转换，
                # 宁可如实记缺失，也绝不把 .wmf 复制成 .png 制造「假绿」裂图。
                missing += 1
                continue
            os.makedirs(dst_dir, exist_ok=True)
            try:
                shutil.copy2(src, dst)
                copied += 1
            except OSError:
                missing += 1
    return copied, missing


def render_question(q, pid, refs):
    c = q.get("content") or {}
    s = q.get("solution") or {}
    num = (q.get("_provenance") or {}).get("number", "?")
    qtype = q.get("q_type") or q.get("category") or "-"
    meta = " · ".join(x for x in (
        "第 %s 题" % num,
        "题型 %s" % esc(qtype),
        "难度 %s" % esc(q.get("difficulty", "-")),
        ("知识点 %s" % esc(", ".join(str(x) for x in (q.get("topic_names") or []))[:90]))
        if q.get("topic_names") else "",
        "ID %s" % esc(q.get("question_id") or "-"),
    ) if x)
    out = ['<article class="q">', '<div class="qmeta">%s</div>' % meta]

    # 复合题（语文阅读材料）：material + sub_questions，保留嵌套结构
    material = text_of(c.get("material") or c.get("shared_material") or c.get("shared_passage"))
    subs = c.get("sub_questions") or []
    if material or subs:
        out.append('<div class="material"><div class="label">阅读材料 / 共用材料</div>')
        out.append('<div class="body">%s</div></div>' % fix_media(nl2br(safe_html(material)), pid, refs))
        for i, sq in enumerate(subs, 1):
            if not isinstance(sq, dict):
                continue
            out.append('<div class="subq"><div class="label">小题 %d · %s</div>' % (
                i, esc(sq.get("sub_id") or sq.get("q_type") or "")))
            out.append('<p><b>题干：</b>%s</p>' % fix_media(nl2br(safe_html(sq.get("stem"))), pid, refs))
            opts = sq.get("options") or []
            if opts:
                out.append('<div class="opts">%s</div>' % "".join(
                    "<div>%s</div>" % fix_media(safe_html(o), pid, refs) for o in opts))
            sq_sol = sq.get("solution")
            sq_ans = sq.get("answer")
            if isinstance(sq_sol, dict):
                sq_ans = sq_ans or sq_sol.get("answer")
                sq_sol = sq_sol.get("explanation") or sq_sol.get("rubric")
            out.append('<div class="ans"><b>答案：</b>%s</div>' % fix_media(nl2br(safe_html(sq_ans)), pid, refs))
            if sq_sol:
                out.append('<div class="expl"><b>解析：</b>%s</div>' % fix_media(nl2br(safe_html(sq_sol)), pid, refs))
            out.append('</div>')

    stem = c.get("stem") or ""
    if stem:
        out.append('<p class="stem"><b>题干：</b>%s</p>' % fix_media(nl2br(safe_html(stem)), pid, refs))
    opts = c.get("options") or []
    if opts:
        out.append('<div class="opts">%s</div>' % "".join(
            "<div>%s</div>" % fix_media(safe_html(o), pid, refs) for o in opts))
    for key, label in (("svg_diagram", "题干配图(SVG)"), ("image_url", "图片URL"), ("images", "图片列表")):
        if c.get(key):
            v = c[key]
            if isinstance(v, (list, dict)):
                v = json.dumps(v, ensure_ascii=False)[:400]
            out.append('<p class="aux"><b>%s：</b>%s</p>' % (label, fix_media(safe_html(v), pid, refs)))
    out.append('<div class="ans"><b>答案：</b>%s</div>' % fix_media(nl2br(safe_html(s.get("answer"))), pid, refs))
    if s.get("explanation"):
        out.append('<div class="expl"><b>解析：</b>%s</div>' % fix_media(nl2br(safe_html(s.get("explanation"))), pid, refs))
    out.append('</article>')
    return "\n".join(out)


CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1f2937;--muted:#6b7280;--line:#e5e7eb;--accent:#2563eb}
*{box-sizing:border-box}
body{margin:0;padding:28px 18px 60px;background:var(--bg);color:var(--ink);
 font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;line-height:1.75}
.wrap{max-width:960px;margin:0 auto}
h1{font-size:24px;margin:0 0 6px}h2{font-size:19px;margin:26px 0 10px}
.sub{color:var(--muted);font-size:13px;margin-bottom:18px}
.badge{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:700;color:#fff}
.st-DONE{background:#16a34a}.st-BLOCKED_QC{background:#d97706}.st-FAILED{background:#dc2626}
.st-TIMEOUT{background:#6b7280}.st-RUNNING{background:#2563eb}.st-MISSING{background:#9ca3af}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:16px;
 box-shadow:0 1px 3px rgba(0,0,0,.04)}
table{border-collapse:collapse;width:100%;font-size:13px;background:#fff}
th,td{border:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top}
th{background:#f3f4f6;white-space:nowrap}
details.paper{background:var(--card);border:1px solid var(--line);border-radius:12px;margin:14px 0;overflow:hidden}
details.paper>summary{cursor:pointer;padding:12px 18px;font-weight:700;background:#eef2ff;list-style:none}
details.paper>summary::-webkit-details-marker{display:none}
details.paper>summary::before{content:"▸ ";color:var(--accent)}
details.paper[open]>summary::before{content:"▾ "}
.paper-body{padding:6px 18px 18px}
.q{border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:14px 0;background:#fff}
.qmeta{font-size:12px;color:var(--muted);border-bottom:1px dashed var(--line);padding-bottom:8px;margin-bottom:10px}
.label{font-size:12px;font-weight:700;color:var(--accent);margin-bottom:6px}
.material{background:#f8fafc;border-left:4px solid var(--accent);padding:12px 14px;margin:10px 0;border-radius:6px}
.material .body{max-height:420px;overflow:auto;font-size:14px}
.subq{border:1px dashed var(--line);border-radius:8px;padding:10px 14px;margin:10px 0;background:#fcfcfd}
.stem{margin:10px 0}.opts{margin:8px 0 8px 22px}
.ans{background:#f0fdf4;border-left:4px solid #16a34a;padding:8px 12px;margin:8px 0;border-radius:5px}
.expl{background:#f8fafc;border-left:4px solid #94a3b8;padding:8px 12px;margin:8px 0;border-radius:5px;color:#374151}
.aux{font-size:12px;color:var(--muted);word-break:break-all}
img{max-width:100%;height:auto;object-fit:contain;border-radius:4px;vertical-align:middle}
img[src*="media"]{max-height:420px}
.empty{padding:18px;color:var(--muted);background:#fffbeb;border:1px solid #fde68a;border-radius:8px}
a{color:var(--accent)}code{background:#f3f4f6;padding:1px 5px;border-radius:4px;font-size:12px}
.foot{color:var(--muted);font-size:12px;margin-top:26px;text-align:center}
"""


def page(title, body):
    return ("<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head><meta charset=\"utf-8\">"
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            "<title>%s</title><style>%s%s</style></head><body><div class=\"wrap\">%s"
            '<div class="foot">本地离线预览 · 图片为同目录相对路径副本 · 由 render_batch_preview.py 生成</div>'
            "</div></body></html>\n" % (esc(title), CSS, TABLE_CSS, body))


def render_stage(batch, stage, ent, out_dir):
    status = (ent or {}).get("status") or "MISSING"
    pids = (ent or {}).get("pids") or []
    rejected = (ent or {}).get("rejected") or []
    err = (ent or {}).get("error") or ""
    steps = (ent or {}).get("steps") or []
    refs = {}
    total_q = 0
    paper_html = []

    for pid in pids:
        rows = read_questions(stage, pid)
        total_q += len(rows)
        if rows:
            body = "\n".join(render_question(q, pid, refs) for q in rows)
        else:
            body = '<div class="empty">未找到该卷的本地 JSONL 数据（可能已归集或生成阶段被淘汰）。</div>'
        paper_html.append(
            '<details class="paper" open><summary>卷 %s · %d 题</summary>'
            '<div class="paper-body">%s</div></details>' % (esc(pid), len(rows), body))

    h = ['<h1>题库批次 %s · %s 本地预览</h1>' % (esc(batch), esc(stage))]
    h.append('<div class="sub">生成时间 %s · 状态 <span class="badge st-%s">%s</span> · '
             '卷 %d（淘汰 %d） · 本地题数 %d · 源 state <code>%s</code></div>' % (
                 now().strftime("%Y-%m-%d %H:%M:%S"), esc(status), esc(status),
                 len(pids), len(rejected), total_q, esc(state_path(batch))))
    # 2026-11-27 防御：仅非 DONE 段展示失败原因。历史 state 若把上一轮 error
    # 带到已 DONE 的终态，页面会自相矛盾（状态 DONE 却写「本段未通过」）。
    if err and status != "DONE":
        h.append('<div class="empty"><b>本段未通过：</b>%s</div>' % esc(err))
    if rejected:
        h.append('<div class="panel"><b>淘汰卷：</b>%s</div>' % esc(", ".join(rejected)))

    h.append('<div class="panel"><h2>步骤摘要</h2>')
    if steps:
        h.append('<table><tr><th>步骤</th><th>rc</th><th>耗时</th><th>摘要</th></tr>')
        for s in steps[-25:]:
            h.append('<tr><td>%s</td><td>%s</td><td>%s s</td><td>%s</td></tr>' % (
                esc(s.get("name")), esc(s.get("rc")), esc(s.get("secs")),
                esc(str(s.get("tail") or "")[:160])))
        if len(steps) > 25:
            h.append('<tr><td colspan="4">… 共 %d 步，仅展示最近 25 步</td></tr>' % len(steps))
        h.append('</table>')
    else:
        h.append('<div class="empty">本段尚无步骤记录。</div>')
    h.append('</div>')

    h.append('<h2>试卷题目</h2>')
    h.extend(paper_html if paper_html else
             ['<div class="empty">本段没有可预览的试卷（生成阶段未通过 / 卷号为空）。'
              '本页仍为定时任务的有效预览交付物，含上方失败原因与步骤摘要。</div>'])

    copied, missing = copy_refs(stage, refs, out_dir)
    h.append('<div class="panel"><b>配图：</b>本页引用 %d 张，已复制 %d 张，'
             '源缺失 %d 张（缺失图会在页面中显示为裂图或空白）。</div>' % (
                 sum(len(v) for v in refs.values()), copied, missing))

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "%s_%s_preview.html" % (batch, stage))
    with open(path, "w", encoding="utf-8") as f:
        f.write(page("题库批次 %s · %s 预览" % (batch, stage), "\n".join(h)))
    print("[%s] %s · %d 卷 / %d 题 / %d 张图 -> %s" % (
        stage, status, len(pids), total_q, sum(len(v) for v in refs.values()), path))
    return path, len(pids), total_q, status


def render_index(batch, results, out_dir):
    h = ['<h1>题库批次 %s · 全段总览</h1>' % esc(batch)]
    h.append('<div class="sub">生成时间 %s · 共 %d 段 · 点击下方链接打开各段本地预览</div>' % (
        now().strftime("%Y-%m-%d %H:%M:%S"), len(results)))
    h.append('<div class="panel"><table><tr><th>段</th><th>状态</th><th>卷数</th><th>题数</th><th>预览</th></tr>')
    for stage, path, n_papers, n_q, status in results:
        h.append('<tr><td>%s</td><td><span class="badge st-%s">%s</span></td><td>%d</td><td>%d</td>'
                 '<td><a href="%s">%s</a></td></tr>' % (
                     esc(stage), esc(status), esc(status), n_papers, n_q,
                     esc(os.path.basename(path)), esc(os.path.basename(path))))
    h.append('</table></div>')
    path = os.path.join(out_dir, "%s_all_preview.html" % batch)
    with open(path, "w", encoding="utf-8") as f:
        f.write(page("题库批次 %s 全段总览" % batch, "\n".join(h)))
    return path


def main():
    global STATE_DIR
    ap = argparse.ArgumentParser(description="题库批次本地预览 HTML 生成器")
    ap.add_argument("--batch", default="", help="批次号 YYYYMMDD，默认自动推断")
    ap.add_argument("--stage", choices=STAGES, default="", help="只渲染单个学科段")
    ap.add_argument("--out-root", default=os.environ.get("QUESTION_BANK_PREVIEW_ROOT", DEFAULT_OUT),
                    help="预览产物根目录（默认 D:/zy/project/scheduled-outputs/question-bank）")
    ap.add_argument("--state-dir", default=STATE_DIR, help="批次 state 目录（默认 D:/zy/project/testbatch/state）")
    a = ap.parse_args()
    STATE_DIR = os.path.abspath(a.state_dir)
    batch = a.batch or batch_id()
    out_dir = os.path.abspath(a.out_root)
    os.makedirs(out_dir, exist_ok=True)
    st = load_state(batch)
    if st is None:
        # 无 state 也要出 HTML：定时任务「必须输出预览」不能有例外
        st = {"batch": batch, "stages": {}}
        print("WARN: state %s not found; render empty preview" % state_path(batch))
    stages = [a.stage] if a.stage else STAGES
    results = []
    for s in stages:
        path, n_papers, n_q, status = render_stage(batch, s, st["stages"].get(s) or {}, out_dir)
        results.append((s, path, n_papers, n_q, status))
        print("PREVIEW_HTML=%s" % path)
    if not a.stage:
        idx = render_index(batch, results, out_dir)
        print("PREVIEW_INDEX=%s" % idx)
    return 0


if __name__ == "__main__":
    sys.exit(main())
