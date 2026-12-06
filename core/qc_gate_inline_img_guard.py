# -*- coding: utf-8 -*-
"""
qc_gate_inline_img_guard.py — G16：行内配图护栏与版面错乱阻断门禁

=================================================================================
★ 2026-11-09 新增（化学 Q_CHEM9_0F7507B449 版面错乱事故，报告人：多菲）
=================================================================================

【事故现象】
  后台「试题流转明细」里，化学九年级第 24 题（简易供氧器）版面彻底错乱：
    - 行内公式图 `a→b→c→d` 被顶到独立一行居中显示；
    - 原本是全角括号「（」「）」的两个 MathType 矢量碎片，被当成两张"独立大图"，
      在题干中间凭空竖出两个巨大的括号，文字被拦腰截断成三段；
    - 整段题干读起来像被撕碎的纸条。

【根因链（数据侧 → 渲染侧，两段必须同时成立才会错乱）】
  数据侧：题干/解析文本流里的 <img> 只写了 class="inline-img"，
          没有带 qb-inline-formula 护栏（dofee2 前端识别行内公式的必要类名）。

  渲染侧：dofee2 lib/mathtext-core.ts 的 isExplicitDiagram 判定中包含
          `(classAttr.includes('inline-img') && !classAttr.includes('qb-inline-formula'))`
          → 该标签被判成「题目主插图」，输出 class="qb-inline-img"；
          再被 app/globals.css 的
          `.math-rendered-content img.qb-inline-img { display:block; margin:0.5rem auto; }`
          强制断行居中 → 行内元素被强行掰成块级元素，版面错乱。

【门禁判据】
  G16.1 文本流行内图护栏缺失（阻断级）：
          题干 stem / 解析 explanation / 答案 answer 文本流中，
          凡 class 含 inline-img 但缺 qb-inline-formula 的 <img>，一律阻断。
          块级大图（声明 height/max-height ≥ 100px 或 display:block）不在此列，
          因为块级图本就该走独立配图区（svg_diagram）。

  G16.2 纯标点矢量碎片还原（阻断级）：
          MathType 常把「（」「）」等纯标点单独导出成矢量图（WMF/EMF），
          渲染出来是一张 36×68 的小碎片图，语义上其实是文字标点。
          判据：矢量碎片图被当作 <img> 直接进入文本流，且其物理宽度 < 60px、
          高度 < 100px、墨迹占比 < 15%（几乎全是空白 + 一笔）→ 判为标点碎片，
          要求还原为文字标点，不允许以图片形态入题。

【与既有门禁的关系】
  qc_gate_image_layout.py 里的 G14.4 其实已经写了「inline-img 必须含
  qb-inline-formula」的规则，但该文件从未被任何流水线入口调用（孤儿门禁），
  所以规则形同虚设。本模块把该规则以 G16 形式并入主门禁 qc_gate.check_record，
  确保每一条记录在落库前必被真实拦截。
"""

import os
import re

# <img> 标签
IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)

# 行内公式护栏类名（dofee2 mathtext-core 识别行内公式的必要条件）
GUARD_CLASS = "qb-inline-formula"

# 块级大图阈值：与 mathtext-core.isLargePxDiagram 对齐
LARGE_PX = 100

# 标点碎片图判据（物理尺寸 + 墨迹占比）
PUNCT_FRAG_MAX_W = 60
PUNCT_FRAG_MAX_H = 100
PUNCT_FRAG_MAX_INK = 0.15


def _attr(tag: str, name: str) -> str:
    m = re.search(name + r'\s*=\s*"([^"]*)"', tag, re.I)
    return m.group(1) if m else ""


def _declared_px(tag: str) -> float:
    """取标签声明的最大像素高度（height / max-height），与前端同口径。

    ★ 必须**只取 style 属性值**再匹配：前端 mathtext-core 的 curStyle 就是
      style 属性内容，其正则的 `(?:^|;)` 锚的是 style 串首。若在整段标签上匹配，
      `style="max-height:120px"` 的 max-height 前是引号而非 `;`/串首，会漏判，
      导致真·大图被误判成「缺护栏的行内小图」。
    """
    style = _attr(tag, "style")
    hs = []
    for pat in (r"(?:^|;)\s*height:\s*([0-9.]+)px", r"(?:^|;)\s*max-height:\s*([0-9.]+)px"):
        hs += [float(x) for x in re.findall(pat, style, re.I)]
    return max(hs) if hs else 0.0


def _is_block(tag: str) -> bool:
    """是否为块级大图（走独立配图区，不受行内护栏约束）。"""
    if _declared_px(tag) >= LARGE_PX:
        return True
    if re.search(r"display\s*:\s*block", tag, re.I):
        return True
    return False


def _has_guard(tag: str) -> bool:
    return GUARD_CLASS in tag


def _is_inline_class(tag: str) -> bool:
    """是否声明为行内图。

    ★ 必须限定 class 含 inline-img：class 为空、或属于 sol_fig / qfig / optfig /
      qb-block-figure 等「独立图」语义的标签，不该被判成「缺护栏的行内图」。
      （实测 smartedu 外部导入的无 class 图、physics 的 sol_fig 图都属此类）
    """
    cls = _attr(tag, "class")
    return "inline-img" in cls


def scan_inline_img_guard(text: str) -> list:
    """扫描一段文本里缺失行内护栏的 <img> 标签。

    返回 [{"tag":..., "src":..., "px":...}, ...]（只含真正该补护栏的行内小图）
    """
    out = []
    for m in IMG_TAG.finditer(text or ""):
        tag = m.group(0)
        if _has_guard(tag):
            continue
        if not _is_inline_class(tag):
            continue  # 非行内语义（sol_fig/qfig/无 class）→ 不是护栏缺失问题
        if _is_block(tag):
            continue  # 块级大图不该出现在文本流里，由 G16.1 之外的规则单独管
        out.append({
            "tag": tag,
            "src": _attr(tag, "src"),
            "px": _declared_px(tag),
        })
    return out


def _is_option_big_img(tag: str) -> bool:
    """判定选项内 <img> 是否明确声明为选项主体插图（非行内公式）。"""
    cls = _attr(tag, "class")
    if any(k in cls for k in ("qb-option-img", "qfig", "sol_fig", "qb-block-figure", "optfig", "qb-inline-figure")):
        return True
    if _declared_px(tag) >= 80:
        return True
    if re.search(r"display\s*:\s*block", _attr(tag, "style"), re.I):
        return True
    return False


def check_inline_img_guard(rec: dict, where: str, rep, media_dir: str = "") -> None:
    """G16：行内配图护栏缺失 + 纯标点碎片图（阻断级）。

    rep 只需实现 hit(gate, where, detail) 接口（GateReport 兼容）。
    """
    content = rec.get("content") or {}
    sol = rec.get("solution") or {}

    # 1) 题干文本流
    stem = str(content.get("stem") or "")
    gaps = scan_inline_img_guard(stem)
    if gaps:
        rep.hit("G16.1", where,
                f"题干文本流有 {len(gaps)} 个行内 <img> 缺少 {GUARD_CLASS} 护栏，"
                f"前端会误判为块级大图并强制断行 → 版面错乱（例：{gaps[0]['src'][-60:]}）")

    # 2) 选项文本流中的行内公式图：
    #    仅跳过明确声明为主体大图的选项图（qb-option-img / qfig / >=80px / display:block）；
    #    带 inline-img 且小尺寸（<80px）的行内化学式/数学公式必须带 qb-inline-formula，
    #    否则前端误判为选项主体插图并强行放大为白框卡片，导致公式拆散错乱。
    opt_gaps = []
    for opt in (content.get("options") or []):
        opt_s = str(opt or "")
        if "<img" not in opt_s:
            continue
        for g in scan_inline_img_guard(opt_s):
            if not _is_option_big_img(g["tag"]):
                opt_gaps.append(g)
    if opt_gaps:
        rep.hit("G16.1", where,
                f"选项文本流有 {len(opt_gaps)} 个行内公式 <img> 缺少 {GUARD_CLASS} 护栏，"
                f"前端会误判为选项主体插图并强行放大换行（例：{opt_gaps[0]['src'][-60:]}）")

    # 3) 解析与答案文本流
    for key in ("answer", "explanation"):
        txt = sol.get(key)
        if not isinstance(txt, str) or "<img" not in txt:
            continue
        gaps = scan_inline_img_guard(txt)
        if gaps:
            rep.hit("G16.1", where,
                    f"解析 {key} 有 {len(gaps)} 个行内 <img> 缺少 {GUARD_CLASS} 护栏，"
                    f"前端会误判为块级大图并强制断行 → 版面错乱")

    # 4) G16.2 纯标点矢量碎片图（物理尺寸极小 + 墨迹占比极低）
    _check_punct_fragments(rec, where, rep, media_dir)


def _check_punct_fragments(rec: dict, where: str, rep, media_dir: str) -> None:
    """G16.2：识别被当成图片渲染的纯标点碎片（MathType 导出的「（」「）」等）。

    ★ 必须复用 punct_fragment_classifier 的**三重闸门**（厂商 + 几何 + 形状），
      绝不能只用「尺寸小 + 墨迹低」粗判：
      C019/media/image26.png（56×76px，墨迹 7.2%）是老版 Equation Editor 导出的
      化学式图，形状完全不像标点，粗判会把它误报成 G16.2 阻断。
    """
    if not media_dir or not os.path.isdir(media_dir):
        return
    try:
        from punct_fragment_classifier import classify_fragment
    except Exception:
        return  # 分类器缺失时不做此检查（不误伤流水线）

    content = rec.get("content") or {}
    sol = rec.get("solution") or {}

    targets = []
    stem = str(content.get("stem") or "")
    targets += [("stem", stem)]
    for key in ("answer", "explanation"):
        v = sol.get(key)
        if isinstance(v, str):
            targets.append((f"solution.{key}", v))

    seen = set()
    for region, text in targets:
        for m in IMG_TAG.finditer(text):
            tag = m.group(0)
            src = _attr(tag, "src")
            if not src or src.startswith("http"):
                continue  # 云端 CDN URL 无本地文件可查
            p = os.path.join(media_dir, src.replace("/", os.sep))
            if not os.path.exists(p) or p in seen:
                continue
            seen.add(p)
            try:
                ch, score = classify_fragment(p)
            except Exception:
                continue
            if not ch:
                continue
            fname = os.path.basename(src)
            rep.hit("G16.2", where,
                    f"{region} 含纯标点碎片图 {fname}（识别为 {ch!r}，置信度 {score:.2f}），"
                    f"语义上其实是文字标点，必须还原为文字而不是渲染成图片")


# 便于直接命令行自测
if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) < 2:
        print("Usage: python qc_gate_inline_img_guard.py <jsonl_file>")
        sys.exit(1)

    import os
    total = passed = failed = 0
    details = []
    with open(sys.argv[1], "r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            total += 1
            d = json.loads(line)
            issues = []

            class _Rep:
                def hit(self, gate, where, detail):
                    issues.append(f"{gate}: {detail}")

            check_inline_img_guard(d, f"line_{line_no}", _Rep(),
                                   os.path.dirname(sys.argv[1]))
            if issues:
                failed += 1
                details.append((d.get("question_id") or f"line_{line_no}", issues))
            else:
                passed += 1

    print(f"=== G16 行内护栏门禁审核: {sys.argv[1]} ===")
    print(f"总题数: {total} | 合规: {passed} | 违规: {failed}")
    for qid, issues in details[:10]:
        print(f"  • {qid}")
        for i in issues:
            print(f"      {i}")
    sys.exit(1 if failed else 0)
