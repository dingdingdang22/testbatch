# -*- coding: utf-8 -*-
"""
audit_inline_img_guard.py — 行内配图护栏缺失专项审计（与 dofee2 前端判定完全同口径）

=================================================================================
【事故背景】2026-11-09 多菲报障：化学 Q_CHEM9_0F7507B449 版面错乱
=================================================================================
  后台试题详情页里，题干被切成三段，中间凭空竖出两个巨大括号，
  行内公式图 a→b→c→d 也被顶到独立一行居中。

【根因链（数据侧 → 渲染侧）】
  数据侧：题干/解析文本流里的 <img> 只写 class="inline-img"，
          缺少 dofee2 前端识别行内公式所需的 qb-inline-formula 护栏。

  渲染侧：dofee2 lib/mathtext-core.ts 的 isExplicitDiagram 判定：
          (!hasFormulaClass && (... (classAttr.includes('inline-img')
                                    && !classAttr.includes('qb-inline-formula')) ...))
          → 该标签被判成「题目主插图」，输出 class="qb-inline-img"；
          再被 app/globals.css 的
          `.math-rendered-content img.qb-inline-img { display:block; margin:0.5rem auto; }`
          强制断行居中 → 行内公式被强行掰成块级元素，版面错乱。

【本脚本的判定与前端严格同口径】
  复刻 mathtext-core.ts 的 isExplicitDiagram / isFormula 判定，
  只有「前端会误判为块级大图」的标签才需要补护栏。

用法：
  python scripts/audit_inline_img_guard.py --scan-only
  python scripts/audit_inline_img_guard.py --fix --out plan.json
  python scripts/audit_inline_img_guard.py --apply plan.json
"""
import os
import re
import sys
import json
import argparse

sys.path.insert(0, r"D:\zy\project\testbatch")

IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)

GUARD_CLASS = "qb-inline-formula"
# 前端识别行内公式所需的最小样式保护（display:inline-block + 相对行高）
GUARD_STYLE = "display:inline-block !important;vertical-align:middle !important;margin:0 0.15em !important;max-height:2.4em !important;width:auto !important;height:auto !important;max-width:100% !important;"

# 前端 isLargePxDiagram 阈值
LARGE_PX = 100
# 前端 isDisplayOrFraction 阈值（>=28px 视为双层/分数类，走公式块样式）
DISPLAY_PX = 28


def _attr(tag: str, name: str) -> str:
    m = re.search(name + r'\s*=\s*"([^"]*)"', tag, re.I)
    return m.group(1) if m else ""


def _orig_px(tag: str):
    """复刻前端第 0 步：取原始 style 里的 height / max-height 像素值。"""
    style = _attr(tag, "style")
    h = re.search(r"(?:^|;)\s*height:\s*([0-9.]+)px", style, re.I)
    mx = re.search(r"(?:^|;)\s*max-height:\s*([0-9.]+)px", style, re.I)
    hp = float(h.group(1)) if h else 0.0
    mxp = float(mx.group(1)) if mx else 0.0
    return hp, mxp


def frontend_verdict(tag: str):
    """完全复刻 dofee2 mathtext-core.ts 的 img 判定。

    返回 (verdict, reason)：
      verdict ∈ {'formula', 'formula_block', 'diagram', 'option'}
    """
    cls = _attr(tag, "class")
    src = _attr(tag, "src")
    style = _attr(tag, "style")
    hp, mxp = _orig_px(tag)

    # 选项图（前端 isOption 通道，与本审计无关，单独标记）
    if "qb-option-img" in cls or "data-option-image" in tag or "option_img" in src:
        return "option", "选项内联图（走前端 isOption 通道）"

    is_large = hp >= LARGE_PX or mxp >= LARGE_PX

    has_formula_class = ("qb-inline-formula" in cls) or ("inline-formula" in cls) or ("qfml" in cls)

    is_explicit_diagram = is_large or (
        (not has_formula_class)
        and (
            ("qfig" in cls)
            or ("sol_fig" in cls)
            or ("qb-inline-img" in cls)
            or (("inline-img" in cls) and ("qb-inline-formula" not in cls))
            or ("_fig" in src)
            or ("figure" in src)
            or ("circuit" in src)
            or (
                ("diagrams/" in src)
                and ("formula" not in src)
                and ("wmf" not in src)
                and ("sol_image" not in src)
                and ("_fml" not in src)
                and ("sol_formula" not in cls)
            )
        )
    )

    is_formula = (not is_explicit_diagram) and (
        has_formula_class
        or ("sol_formula" in cls)
        or ("sol_image" in src)
        or ("_fml" in src)
        or ("/wmf/" in src)
    )

    if is_formula:
        is_display = (
            hp >= DISPLAY_PX
            or mxp >= DISPLAY_PX
            or ("formula_block" in cls)
            or ("sol_formula_block" in cls)
            or ("qb-formula-block" in cls)
            or ("fraction" in cls)
            or ("display-formula" in cls)
            or ("block-formula" in cls)
            or re.search(r"max-height:\s*(?:2\.[2-9]|[3-9]|\d{2,})em", style, re.I)
            or re.search(r"height:\s*(?:2\.[5-9]|[3-9]|\d{2,})em", style, re.I)
            or ("_frac" in src)
            or ("_disp" in src)
            or ("_block" in src)
            or ("sol_image" in src)
            or re.search(r"image(?:2[1-9]|[3-9]\d|\d{3,})", src, re.I)
        )
        return ("formula_block" if is_display else "formula"), "已识别为行内公式"

    return "diagram", "前端判定为题目主插图（display:block 强制断行）"


def _load_json(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return {}
    return v if isinstance(v, dict) else {}


def iter_regions(record: dict):
    content = _load_json(record.get("content"))
    solution = _load_json(record.get("solution"))
    yield "stem", str(content.get("stem") or "")
    for i, opt in enumerate(content.get("options") or []):
        if isinstance(opt, str):
            yield f"option[{i}]", opt
    for key in ("answer", "explanation", "rubric"):
        v = solution.get(key)
        if isinstance(v, str):
            yield f"solution.{key}", v


def is_option_region(region: str) -> bool:
    return region.startswith("option[")


def collect_findings(record: dict):
    """返回该题中「前端会误判为块级大图、导致版面错乱」的标签清单。"""
    out = []
    for region, text in iter_regions(record):
        if "<img" not in text:
            continue
        for m in IMG_TAG.finditer(text):
            tag = m.group(0)
            verdict, reason = frontend_verdict(tag)
            if verdict == "option":
                continue
            if verdict == "diagram":
                hp, mxp = _orig_px(tag)
                out.append({
                    "region": region,
                    "verdict": verdict,
                    "reason": reason,
                    "src": _attr(tag, "src"),
                    "h": hp,
                    "max_h": mxp,
                    "tag": tag,
                })
    return out


def apply_guard(text: str):
    """给文本流里被误判为块级大图、但本质是行内小图的标签补护栏。

    返回 (新文本, 修补数)
    """
    changed = 0

    def _rep(m):
        nonlocal changed
        tag = m.group(0)
        verdict, _ = frontend_verdict(tag)
        if verdict != "diagram":
            return tag
        hp, mxp = _orig_px(tag)
        # 真正的大图（声明高度 ≥ 100px）不该塞进文本流，走独立配图区，不在此处处理
        if hp >= LARGE_PX or mxp >= LARGE_PX:
            return tag
        new_tag = tag
        cls = _attr(tag, "class")
        if cls:
            new_tag = new_tag.replace(f'class="{cls}"', f'class="{cls} {GUARD_CLASS}"', 1)
        else:
            new_tag = new_tag[:-1] + f' class="{GUARD_CLASS}">'
        style = _attr(tag, "style")
        # 把会造成误判的 max-height:120px / height:Npx 等压制式尺寸换成相对行高
        new_style = re.sub(r"(?:max-height|height)\s*:\s*[0-9.]+px", "", style)
        new_style = re.sub(r"\s*;\s*;", ";", new_style).strip().strip(";").strip()
        new_style = (new_style + ";" if new_style else "") + GUARD_STYLE
        new_tag = re.sub(r'style="[^"]*"', lambda mm: f'style="{new_style}"', new_tag, count=1)
        changed += 1
        return new_tag

    return IMG_TAG.sub(_rep, text), changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan-only", action="store_true")
    ap.add_argument("--fix", action="store_true", help="生成修复计划 json")
    ap.add_argument("--apply", metavar="PLAN", help="执行修复计划并落库")
    ap.add_argument("--out", default=r"D:\zy\project\testbatch\_tmp_inline_guard_plan.json")
    args = ap.parse_args()

    import core.turso_writer as tw

    if args.apply:
        with open(args.apply, "r", encoding="utf-8") as f:
            plan = json.load(f)
        n_q = n_tag = 0
        for item in plan:
            rows = tw._exec("SELECT id, content, solution FROM questions WHERE id = ?", [item["id"]])
            if not rows:
                print(f"  ⚠️ 线上不存在，跳过：{item['id']}")
                continue
            row = rows[0]
            content = _load_json(row["content"])
            solution = _load_json(row["solution"])

            total = 0
            stem = str(content.get("stem") or "")
            content["stem"], c = apply_guard(stem)
            total += c
            for key in ("answer", "explanation", "rubric"):
                v = solution.get(key)
                if isinstance(v, str) and "<img" in v:
                    solution[key], c = apply_guard(v)
                    total += c

            if total == 0:
                continue
            tw._exec(
                "UPDATE questions SET content = ?, solution = ? WHERE id = ?",
                [json.dumps(content, ensure_ascii=False),
                 json.dumps(solution, ensure_ascii=False),
                 item["id"]],
                fetch=False,
            )
            n_q += 1
            n_tag += total
        print(f"✅ 修复落库完成：{n_q} 道题，共修补 {n_tag} 个行内图标签护栏")
        return 0

    rows = tw._exec(
        "SELECT id, subject, grade, content, solution FROM questions "
        "WHERE content LIKE '%<img%' OR solution LIKE '%<img%'"
    )
    print(f"扫描含图片标签的题目：{len(rows)} 道")

    stat = {}
    verdict_stat = {}
    qids = set()
    examples = {}
    for r in rows:
        for f in collect_findings(r):
            key = f["region"].split("[")[0].split(".")[0]
            stat[key] = stat.get(key, 0) + 1
            qids.add(r["id"])
            examples.setdefault(key, (r["subject"], r["id"], f["tag"]))

    print(f"★ 前端会误判为块级大图（display:block 强制断行 → 版面错乱）的标签：{sum(stat.values())} 个，涉及 {len(qids)} 道题")
    print("  按区域分布：", stat)
    for k, v in examples.items():
        print(f"\n  [{k}] 例：{v[0]} {v[1]}")
        print(f"      {v[2][:200]}")

    if args.fix:
        plan = []
        for r in rows:
            hits = collect_findings(r)
            if hits:
                plan.append({
                    "id": r["id"],
                    "subject": r["subject"],
                    "grade": r.get("grade"),
                    "hits": hits,
                })
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False, indent=1)
        n_tags = sum(len(p["hits"]) for p in plan)
        print(f"\n✅ 修复计划已生成：{args.out}")
        print(f"   计划修复 {len(plan)} 道题 / {n_tags} 个标签")
    return 0


if __name__ == "__main__":
    sys.exit(main())
