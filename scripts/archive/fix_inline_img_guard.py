# -*- coding: utf-8 -*-
"""
fix_inline_img_guard.py — 全库行内图护栏补齐 + 纯标点碎片还原（一次性治理脚本）

=================================================================================
【事故背景】2026-11-09 多菲报障：化学 Q_CHEM9_0F7507B449 版面错乱
=================================================================================
  后台试题详情页，化学九年级第 24 题题干被切成三段：
    "②若各装置的连接顺序是：〔a→b→c→d 图〕，那么F装置内导管〔（〕"b"或"c"〔）〕应该…"
  中间凭空竖出两个巨大的括号，行内公式图也独占一行居中。

【根因链】
  数据侧：题干/解析文本流里的 <img> 只写 class="inline-img"，
          缺 dofee2 前端识别行内公式所需的 qb-inline-formula 护栏。
  渲染侧：dofee2 lib/mathtext-core.ts 的 isExplicitDiagram 判定含
          `(classAttr.includes('inline-img') && !classAttr.includes('qb-inline-formula'))`
          → 判成「题目主插图」→ 输出 class="qb-inline-img"
          → app/globals.css 的 `.math-rendered-content img.qb-inline-img{display:block;margin:.5rem auto}`
          → 行内元素被强制断行居中 → 版面错乱。

  叠加第二层：MathType 把「（」「）」单独导出成矢量图，转 PNG 后成 36×68 碎片，
  语义上是文字标点却以图片入题，前端又按 28rem 放大 → 巨大括号凭空而立。

【本脚本两项治理】
  A. 护栏补齐：文本流中「语义为行内、但缺 qb-inline-formula」的标签，
     补上类名并把 px 压制式尺寸换成相对行高（em），使前端走行内公式分支。
     ★ 只处理 stem / solution.answer / solution.explanation 三个文本流；
       选项区由前端 isOption 通道接管（display:inline-block, max-height:11rem），
       补护栏反而会把选项大图压成 2em，故不动。
     ★ 已带 display:block 的标签是「有意为之的独立大图」，不动。
     ★ 声明高度 ≥ 100px 的是真·大图，前端按大图渲染是合理的，不动。

  B. 标点还原：被判定为「纯标点碎片」的图片（窄条形 + 低墨迹 + 形状模板匹配命中），
     从 <img> 标签替换为对应的文字标点。

用法：
  python scripts/fix_inline_img_guard.py --dry-run
  python scripts/fix_inline_img_guard.py --apply
"""
import os
import re
import sys
import json
import glob
import argparse

sys.path.insert(0, r"D:\zy\project\testbatch")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)

GUARD_CLASS = "qb-inline-formula"
# 前端识别行内公式所需的最小样式保护：全部用相对单位，避免 px 压制
GUARD_STYLE = ("display:inline-block !important;vertical-align:middle !important;"
               "margin:0 0.15em !important;max-height:3.2em !important;"
               "max-width:100% !important;width:auto !important;height:auto !important;")

LARGE_PX = 100  # 前端 isLargePxDiagram 阈值

# CDN 目录 slug 前缀 → 本地试卷根目录
# slug 形如 chem9_c019 / math9_m003 / phy9_p183（= 前缀 + 试卷号小写）
SLUG_2_DIR = {
    "chem9_": r"D:\zy\project\testbatch\work_chem9_scan\papers",
    "math9_": r"D:\zy\project\testbatch\work_math9_scan\papers",
    "phy9_":  r"D:\zy\project\testbatch\work_phys9_scan\papers",
    "chi9_":  r"D:\zy\project\testbatch\work_chn9_scan\papers",
    "eng9_":  r"D:\zy\project\testbatch\work_eng9_scan\papers",
}


def _attr(tag: str, name: str) -> str:
    m = re.search(name + r'\s*=\s*"([^"]*)"', tag, re.I)
    return m.group(1) if m else ""


def _declared_px(tag: str):
    style = _attr(tag, "style")
    h = re.search(r"(?:^|;)\s*height:\s*([0-9.]+)px", style, re.I)
    mx = re.search(r"(?:^|;)\s*max-height:\s*([0-9.]+)px", style, re.I)
    return (float(h.group(1)) if h else 0.0), (float(mx.group(1)) if mx else 0.0)


def needs_guard(tag: str) -> bool:
    """判定该标签是否需要补行内公式护栏（严格按前端语义）。"""
    cls = _attr(tag, "class")
    style = _attr(tag, "style")
    if "qb-inline-formula" in cls:
        return False
    if "inline-img" not in cls:
        return False                      # 不是行内图，不动
    if re.search(r"display\s*:\s*block", style, re.I):
        return False                      # 有意为之的独立大图
    hp, mxp = _declared_px(tag)
    if hp >= LARGE_PX or mxp >= LARGE_PX:
        return False                      # 真·大图（前端按大图渲染合理）
    return True


def add_guard(tag: str) -> str:
    """补护栏类名 + 把 px 压制换成相对行高。"""
    cls = _attr(tag, "class")
    new_tag = tag
    if cls:
        new_tag = new_tag.replace(f'class="{cls}"', f'class="{cls} {GUARD_CLASS}"', 1)
    else:
        new_tag = new_tag[:-1] + f' class="{GUARD_CLASS}">'

    style = _attr(tag, "style")
    # 去掉会造成误判的 px 尺寸压制
    new_style = re.sub(r"(?:max-height|min-height|height|max-width|min-width|width)\s*:\s*[0-9.]+px", "", style)
    new_style = re.sub(r"\s*;\s*;", ";", new_style).strip().strip(";").strip()
    new_style = (new_style + ";" if new_style else "") + GUARD_STYLE
    new_tag = re.sub(r'style="[^"]*"', lambda mm: f'style="{new_style}"', new_tag, count=1)
    return new_tag


# ── 标点碎片本地索引 ───────────────────────────────────────────────────────
def build_local_index():
    """建立索引，用于把 CDN 图片 URL 映射回本地文件。

    CDN 命名约定（push_turso_hub 上传时加 QID 前缀）：
      题干图  Q_CHEM9_XXXX_image34.png      → 本地 media/image34.png
      解析图  Q_CHEM9_XXXX_sol_image53.png  → 本地 media_sol/image53.png
    同一 media/ 与 media_sol/ 下可能存在同名裸文件（内容不同），
    故索引必须按「解析图 / 题干图」两个命名空间分别登记。
    """
    index = {}
    for prefix, root in SLUG_2_DIR.items():
        if not os.path.isdir(root):
            continue
        for paper_dir in sorted(glob.glob(os.path.join(root, "*"))):
            if not os.path.isdir(paper_dir):
                continue
            pid = os.path.basename(paper_dir)
            slug = f"{prefix}{pid.lower()}"
            # 题干图命名空间：media/ 下的裸名
            d = os.path.join(paper_dir, "media")
            if os.path.isdir(d):
                for fn in os.listdir(d):
                    if fn.lower().endswith(".png"):
                        index[(slug, fn)] = os.path.join(d, fn)
            # 解析图命名空间：media_sol/ 下的裸名 → CDN 侧带 sol_ 前缀
            d = os.path.join(paper_dir, "media_sol")
            if os.path.isdir(d):
                for fn in os.listdir(d):
                    if fn.lower().endswith(".png"):
                        index[(slug, "sol_" + fn)] = os.path.join(d, fn)
    return index


def cdn_to_local_name(filename: str) -> str:
    """CDN 文件名 → 本地索引键名。

    Q_CHEM9_0F7507B449_image34.png   → image34.png
    Q_CHEM9_0F7507B449_sol_image53.png → sol_image53.png
    """
    m = re.match(r"^Q_[A-Z]+\d+_[A-F0-9]{10}_(.+)$", filename)
    if m:
        return m.group(1)
    # 已经是裸名：解析图裸名在本地登记为 sol_<name>
    if filename.startswith("sol_"):
        return filename
    return filename


def classify_punct(local_index, tag):
    """若该标签指向纯标点碎片图，返回标点字符；否则 None。"""
    from punct_fragment_classifier import classify_fragment

    src = _attr(tag, "src")
    if not src:
        return None
    m = re.search(r"/diagrams/([a-z0-9_]+)/([^/?#]+)", src)
    if not m:
        return None
    slug, fname = m.group(1), m.group(2)
    local_name = cdn_to_local_name(fname)
    path = local_index.get((slug, local_name))
    if not path or not os.path.exists(path):
        return None
    ch, score = classify_fragment(path)
    if not ch:
        return None
    return ch, score, path


# ── 主流程 ────────────────────────────────────────────────────────────────
def _load_json(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return {}
    return v if isinstance(v, dict) else {}


def process_record(rec, local_index, do_punct=True):
    """返回 (新content, 新solution, guard_count, punct_count, punct_detail)"""
    content = _load_json(rec.get("content"))
    solution = _load_json(rec.get("solution"))
    guard_n = 0
    punct_n = 0
    punct_detail = []

    def _fix_text(text):
        """返回 (新文本, 本次修补数, 本次标点数)。计数只认本次增量。"""
        if not isinstance(text, str) or "<img" not in text:
            return text, 0, 0
        local_guard = 0
        local_punct = 0

        def _rep(m):
            nonlocal local_guard, local_punct
            tag = m.group(0)
            # A. 标点碎片还原（优先，避免把标点当图修）
            if do_punct:
                res = classify_punct(local_index, tag)
                if res:
                    ch, score, path = res
                    local_punct += 1
                    punct_detail.append({"char": ch, "score": round(score, 3), "path": path})
                    return ch
            # B. 护栏补齐
            if needs_guard(tag):
                local_guard += 1
                return add_guard(tag)
            return tag

        return IMG_TAG.sub(_rep, text), local_guard, local_punct

    # 1) 题干与解析文本流：补齐行内护栏 + 还原纯标点碎片
    stem = str(content.get("stem") or "")
    content["stem"], g, p = _fix_text(stem)
    guard_n += g
    punct_n += p

    # 2) 选项文本流（2026-11-29 升级）：
    #    - 历史行内公式图（缺 qb-inline-formula 且非大图）补齐护栏并剥离 px 压制；
    #    - 被误标为 qb-inline-formula 的真实选项大图（物理尺寸 h>=110 且非宽幅方程式 w/h<=3.0）
    #      剥除公式类并规范为 qb-option-img + data-option-image="true"。
    opts = content.get("options")
    if isinstance(opts, list) and opts:
        new_opts = []
        for o in opts:
            os_ = str(o)
            if "<img" not in os_:
                new_opts.append(o)
                continue

            def _fix_opt_tag(m):
                nonlocal guard_n
                tag = m.group(0)
                cls = _attr(tag, "class")
                style = _attr(tag, "style")
                hp, mxp = _declared_px(tag)
                src = _attr(tag, "src")

                # 查询本地物理图片前景尺寸（剔除 WMF 条件等号底部大白洞的影响）
                fg_sz = None
                has_wmf_src = False
                m_src = re.search(r"/diagrams/([a-z0-9_]+)/([^/?#\"']+)", src)
                if m_src:
                    clean_f = re.sub(r"_v[0-9a-f]{6}(\.[a-z0-9]+)$", r"\1", m_src.group(2), flags=re.I)
                    lp = local_index.get((m_src.group(1), cdn_to_local_name(clean_f)))
                    if lp and os.path.exists(lp):
                        try:
                            from PIL import Image, ImageChops
                            with Image.open(lp) as im:
                                rgb = im.convert("RGB")
                                r_b, g_b, b_b = rgb.point(lambda p: 255 if p < 245 else 0).split()
                                fg = ImageChops.lighter(ImageChops.lighter(r_b, g_b), b_b)
                                bb = fg.getbbox()
                                fg_sz = (bb[2] - bb[0], bb[3] - bb[1]) if bb else im.size
                        except Exception:
                            pass
                        # 同步检查 work_*_scan 里是否存在同名 .wmf
                        stem_lp = os.path.splitext(lp)[0]
                        stem_wmf = (
                            stem_lp
                            .replace(r"\hub\repository\化学\papers", r"\work_chem9_scan\papers")
                            .replace(r"\hub\repository\数学\papers", r"\work_math9_scan\papers")
                            .replace(r"\hub\repository\物理\papers", r"\work_phys9_scan\papers")
                        )
                        if os.path.exists(stem_lp + ".wmf") or os.path.exists(stem_wmf + ".wmf"):
                            has_wmf_src = True

                # 判定当前选项去除标签后是否为纯图选项（仅字母序号 + 图片）
                no_tag = re.sub(r"<[^>]+>", "", os_).strip()
                is_pure_opt = bool(re.fullmatch(r"(?:[A-Da-d][．.\s、]*)?", no_tag))

                # 选项主体插图判定（与化学/数学/物理双轨分流一致）：
                # 1) 非 WMF 位图：fg_w >= 58 且 fg_h >= 95 且 w/h <= 2.5（实验操作/装置/标志/函数图）
                # 2) 纯图选项 WMF：仅 A．<img> 且 fg_w >= 80 且 fg_h >= 100 且 w/h <= 2.2（抛物线/坐标/微观图，放过窄竖分式）
                is_phys_diagram = bool(
                    fg_sz and (
                        (not has_wmf_src and fg_sz[0] >= 58 and fg_sz[1] >= 95 and (fg_sz[0] / max(1, fg_sz[1])) <= 2.5)
                        or (is_pure_opt and has_wmf_src and fg_sz[0] >= 80 and fg_sz[1] >= 100 and (fg_sz[0] / max(1, fg_sz[1])) <= 2.2)
                    )
                )

                # Case A: 真大图却误标了 qb-inline-formula → 纠偏为 qb-option-img
                if "qb-inline-formula" in cls and is_phys_diagram:
                    guard_n += 1
                    new_tokens = [c for c in cls.split() if c not in ("qb-inline-formula", "inline-formula", "qfml", "sol_formula", "inline-img")]
                    if "qb-option-img" not in new_tokens:
                        new_tokens.insert(0, "qb-option-img")
                    nt = re.sub(r'class="[^"]*"', f'class="{" ".join(new_tokens)}"', tag, count=1)
                    if "data-option-image" not in nt:
                        nt = nt[:-1] + ' data-option-image="true">'
                    ns = re.sub(r"(?:display|margin|max-height|min-height|height|max-width|min-width|width)\s*:\s*[^;]+;?", "", style).strip().strip(";")
                    ns = (ns + ";" if ns else "") + "vertical-align:middle;max-width:100%;"
                    if 'style="' in nt:
                        nt = re.sub(r'style="[^"]*"', f'style="{ns}"', nt, count=1)
                    return nt

                # Case B: 历史选项行内公式图（带 inline-img、无大图标记、px < 80）→ 补齐 qb-inline-formula
                if ("qb-inline-formula" not in cls
                        and "inline-img" in cls
                        and not any(k in cls for k in ("qb-option-img", "qfig", "sol_fig", "qb-block-figure", "optfig"))
                        and not re.search(r"display\s*:\s*block", style, re.I)
                        and hp < 80 and mxp < 80
                        and not is_phys_diagram):
                    guard_n += 1
                    return add_guard(tag)

                return tag

            new_opts.append(IMG_TAG.sub(_fix_opt_tag, os_))
        content["options"] = new_opts

    for key in ("answer", "explanation"):
        v = solution.get(key)
        if isinstance(v, str) and "<img" in v:
            solution[key], g, p = _fix_text(v)
            guard_n += g
            punct_n += p

    return content, solution, guard_n, punct_n, punct_detail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", default=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--subject", default="")
    args = ap.parse_args()

    import core.turso_writer as tw

    print("正在建立本地图片索引（用于标点碎片识别）…")
    local_index = build_local_index()
    print(f"  索引条目：{len(local_index)}")

    sql = ("SELECT id, subject, grade, content, solution FROM questions "
           "WHERE content LIKE '%<img%' OR solution LIKE '%<img%'")
    params = []
    if args.subject:
        sql += " AND subject = ?"
        params.append(args.subject)
    rows = tw._exec(sql, params)
    print(f"扫描含图片标签的题目：{len(rows)} 道\n")

    changed = []
    tot_guard = 0
    tot_punct = 0
    punct_detail_all = []
    for r in rows:
        content, solution, g, p, pd = process_record(r, local_index)
        if g == 0 and p == 0:
            continue
        changed.append({
            "id": r["id"], "subject": r["subject"], "grade": r.get("grade"),
            "content": content, "solution": solution,
            "guard": g, "punct": p, "punct_detail": pd,
        })
        tot_guard += g
        tot_punct += p
        punct_detail_all += [{"id": r["id"], **d} for d in pd]

    print(f"=== 治理统计 ===")
    print(f"  需修复题目：{len(changed)} 道")
    print(f"  护栏补齐：{tot_guard} 个标签")
    print(f"  标点还原：{tot_punct} 个标签")
    if punct_detail_all:
        print("\n  标点还原明细：")
        for d in punct_detail_all:
            print(f"    {d['id']:<24} {d['char']!r}  score={d['score']}  {os.path.basename(d['path'])}")

    if not args.apply:
        print("\n🔍 [演练模式] 未落库。加 --apply 执行正式修复。")
        out_preview = r"D:\zy\project\scheduled-outputs\question-bank\backups\inline_fix_preview.json"
        os.makedirs(os.path.dirname(out_preview), exist_ok=True)
        with open(out_preview, "w", encoding="utf-8") as f:
            json.dump(changed, f, ensure_ascii=False, indent=1)
        print(f"   预览已写入 {out_preview}")
        return 0

    stmts = [
        {
            "q": "UPDATE questions SET content = ?, solution = ? WHERE id = ?",
            "params": [
                json.dumps(c["content"], ensure_ascii=False),
                json.dumps(c["solution"], ensure_ascii=False),
                c["id"],
            ],
        }
        for c in changed
    ]
    if stmts:
        tw.exec_many(stmts, batch=50)
    print(f"\n✅ 落库完成：{len(stmts)} 道题")
    return 0


if __name__ == "__main__":
    sys.exit(main())
