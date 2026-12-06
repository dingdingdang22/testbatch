from lxml import etree

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

def qn_m(tag):
    return f"{{{M}}}{tag}"

class OMML2LaTeX:
    """将 Word 原生公式 (OMML) 转换为标准的 LaTeX 代码"""
    
    @classmethod
    def convert(cls, omath_elem) -> str:
        """解析 <m:oMath> 或 <m:oMathPara> 节点并返回包含 $...$ 的 LaTeX 字符串"""
        if omath_elem is None:
            return ""
        latex_str = cls._parse_node(omath_elem).strip()
        if not latex_str:
            return ""
        return f"${latex_str}$"

    @classmethod
    def _parse_node(cls, node) -> str:
        if node is None:
            return ""
            
        tag = etree.QName(node).localname
        
        # 跳过所有属性/控制节点 (以 Pr 结尾的节点，如 rPr, fPr, dPr, ctrlPr, mPr 等)
        if tag.endswith("Pr"):
            return ""
            
        # 1. 纯文本
        if tag == "t":
            return node.text or ""
            
        # 2. 数学 Run / 普通 Run
        elif tag == "r":
            res = ""
            for child in node:
                res += cls._parse_node(child)
            return res
            
        # 3. 分式 (Fraction) -> \frac{num}{den}
        elif tag == "f":
            num_elem = node.find(qn_m("num"))
            den_elem = node.find(qn_m("den"))
            num = cls._parse_node(num_elem) if num_elem is not None else ""
            den = cls._parse_node(den_elem) if den_elem is not None else ""
            return f"\\frac{{{num}}}{{{den}}}"
            
        # 4. 根式 (Radical) -> \sqrt[deg]{e} 或 \sqrt{e}
        elif tag == "rad":
            deg_node = node.find(qn_m("deg"))
            e_node = node.find(qn_m("e"))
            
            deg = cls._parse_node(deg_node).strip() if deg_node is not None else ""
            e = cls._parse_node(e_node) if e_node is not None else ""
            
            if deg:
                return f"\\sqrt[{deg}]{{{e}}}"
            else:
                return f"\\sqrt{{{e}}}"
                
        # 5. 上标 (Superscript)
        elif tag == "sSup":
            e = cls._parse_node(node.find(qn_m("e")))
            sup = cls._parse_node(node.find(qn_m("sup")))
            return f"{e}^{{{sup}}}"
            
        # 6. 下标 (Subscript)
        elif tag == "sSub":
            e = cls._parse_node(node.find(qn_m("e")))
            sub = cls._parse_node(node.find(qn_m("sub")))
            return f"{e}_{{{sub}}}"
            
        # 7. 同时上下标 (Sub-Superscript)
        elif tag == "sSubSup":
            e = cls._parse_node(node.find(qn_m("e")))
            sub = cls._parse_node(node.find(qn_m("sub")))
            sup = cls._parse_node(node.find(qn_m("sup")))
            return f"{e}_{{{sub}}}^{{{sup}}}"
            
        # 8. 括号 / 定界符 (Delimiter)
        elif tag == "d":
            dpr = node.find(qn_m("dPr"))
            beg_chr = "("
            end_chr = ")"
            sep_chr = ""
            if dpr is not None:
                beg_elem = dpr.find(qn_m("begChr"))
                if beg_elem is not None:
                    beg_chr = beg_elem.get(qn_m("val"), "(")
                end_elem = dpr.find(qn_m("endChr"))
                if end_elem is not None:
                    end_chr = end_elem.get(qn_m("val"), ")")
                sep_elem = dpr.find(qn_m("sepChr"))
                if sep_elem is not None:
                    sep_chr = sep_elem.get(qn_m("val"), "")
                    
            e_list = node.findall(qn_m("e"))
            parsed_e = [cls._parse_node(e) for e in e_list]
            content = (sep_chr + " ").join(parsed_e) if sep_chr else "".join(parsed_e)
            
            # 特殊情况：方程组 / 分段函数
            if beg_chr == "{" and not end_chr:
                if "\\\\" in content:
                    return f"\\begin{{cases}} {content} \\end{{cases}}"
                return f"\\left\\{{ {content} \\right."
            elif beg_chr == "{" and end_chr == "}":
                return f"\\left\\{{ {content} \\right\\}}"
            elif beg_chr == "[" and end_chr == "]":
                return f"\\left[ {content} \\right]"
            elif beg_chr == "(" and end_chr == ")":
                return f"\\left( {content} \\right)"
            elif beg_chr == "|" and end_chr == "|":
                return f"\\left| {content} \\right|"
            else:
                left_str = f"\\left\\{beg_chr}" if beg_chr in "{}" else (f"\\left{beg_chr}" if beg_chr in "()[]|" else beg_chr)
                right_str = f"\\right\\{end_chr}" if end_chr in "{}" else (f"\\right{end_chr}" if end_chr in "()[]|" else end_chr)
                if beg_chr and not end_chr:
                    return f"{left_str} {content} \\right." if beg_chr in "()[]{}|" else f"{beg_chr}{content}"
                if end_chr and not beg_chr:
                    return f"\\left. {content} {right_str}" if end_chr in "()[]{}|" else f"{content}{end_chr}"
                return f"{left_str}{content}{right_str}"
                
        # 9. 矩阵 / 表格 (Matrix)
        elif tag == "m":
            rows = []
            for mr in node.findall(qn_m("mr")):
                cells = [cls._parse_node(e) for e in mr.findall(qn_m("e"))]
                rows.append(" & ".join(cells))
            if not rows:
                return ""
            if len(rows) == 1 and " & " not in rows[0]:
                return rows[0]
            return "\\begin{matrix} " + " \\\\ ".join(rows) + " \\end{matrix}"
            
        # 9.5 重音符号 (Accent) -> \widehat / \vec / \overline / \widetilde
        # ★ 2026-11-14 新增：此前完全没有 m:acc 分支，落进默认递归后只返回基底文本，
        #   把重音符号整个吞掉。M134#Q17 实证：源卷用 <m:acc> 承载圆弧「⌒ 在 CD 上方」，
        #   转换后题干变成「P为CD上一动点」，AI 抽检直接判「关键『弧』条件遗漏」BLOCKER
        #   （线段 CD 与弧 CD 在几何上完全不同，后续圆周角推论均不成立）。
        elif tag == "acc":
            chr_val = ""
            acc_pr = node.find(qn_m("accPr"))
            if acc_pr is not None:
                chr_elem = acc_pr.find(qn_m("chr"))
                if chr_elem is not None:
                    chr_val = chr_elem.get(qn_m("val"), "") or ""
            e = cls._parse_node(node.find(qn_m("e")))
            _ACC_MAP = {
                "\u20d7": "\\vec",        # 组合右箭头：向量
                "\u20d6": "\\overleftarrow",
                "\u0302": "\\widehat",    # 组合抑扬符：圆弧 / 帽
                "\u0303": "\\widetilde",  # 组合波浪号
                "\u0304": "\\overline",   # 组合长音符：线段
                "\u00af": "\\overline",
                "\u203e": "\\overline",
                "\u02d9": "\\dot",
                "\u0308": "\\ddot",
            }
            cmd = _ACC_MAP.get(chr_val, "\\widehat")
            return f"{cmd}{{{e}}}"

        # 10. 上划线 / 下划线 (Bar)
        elif tag == "bar":
            bar_pr = node.find(qn_m("barPr"))
            pos = "top"
            if bar_pr is not None:
                pos_elem = bar_pr.find(qn_m("pos"))
                if pos_elem is not None:
                    pos = pos_elem.get(qn_m("val"), "top")
            e = cls._parse_node(node.find(qn_m("e")))
            if pos == "bot":
                return f"\\underline{{{e}}}"
            else:
                return f"\\overline{{{e}}}"
                
        # 11. 常用大型运算符 (N-ary)
        elif tag == "nary":
            nary_pr = node.find(qn_m("naryPr"))
            chr_val = "\\int"
            if nary_pr is not None:
                chr_elem = nary_pr.find(qn_m("chr"))
                if chr_elem is not None:
                    c = chr_elem.get(qn_m("val"), "")
                    if c == "∑":
                        chr_val = "\\sum"
                    elif c == "∏":
                        chr_val = "\\prod"
                    elif c == "∫":
                        chr_val = "\\int"
                    elif c:
                        chr_val = c
            sub_node = node.find(qn_m("sub"))
            sup_node = node.find(qn_m("sup"))
            e_node = node.find(qn_m("e"))
            sub = cls._parse_node(sub_node) if sub_node is not None else ""
            sup = cls._parse_node(sup_node) if sup_node is not None else ""
            e = cls._parse_node(e_node) if e_node is not None else ""
            limits = ""
            if sub:
                limits += f"_{{{sub}}}"
            if sup:
                limits += f"^{{{sup}}}"
            return f"{chr_val}{limits} {e}"

        # 11.5 等式阵列 / 化学反应计量对齐块 (Equation Array)
        elif tag == "eqArr":
            e_nodes = node.findall(qn_m("e"))
            rows = [cls._parse_node(e).strip() for e in e_nodes]
            non_empty = [r for r in rows if r]
            if not non_empty:
                return ""
            if len(non_empty) == 1:
                return non_empty[0]
            return "\\begin{aligned} " + " \\\\ ".join(non_empty) + " \\end{aligned}"

        # 11.6 上下限 (limLow / limUpp，常用于反应条件置于等号/箭头上下方)
        elif tag == "limLow":
            e = cls._parse_node(node.find(qn_m("e"))).strip()
            lim = cls._parse_node(node.find(qn_m("lim"))).strip()
            return f"\\underset{{{lim}}}{{{e}}}" if lim else e
        elif tag == "limUpp":
            e = cls._parse_node(node.find(qn_m("e"))).strip()
            lim = cls._parse_node(node.find(qn_m("lim"))).strip()
            return f"\\overset{{{lim}}}{{{e}}}" if lim else e

        # 12. 默认递归遍历子节点（处理多列并排 <m:eqArr> 化学计量对齐块）
        children = list(node)
        eqarr_indices = [i for i, ch in enumerate(children) if etree.QName(ch).localname == "eqArr"]
        if len(eqarr_indices) >= 2:
            # 将连续的多列 <m:eqArr> 按行转置对齐，防止 2H2O2 / 68 / x 与 +O2↑ / 32 / 3.2g 串成乱码
            res_parts = []
            i = 0
            while i < len(children):
                if etree.QName(children[i]).localname == "eqArr":
                    cols = []
                    while i < len(children) and etree.QName(children[i]).localname == "eqArr":
                        col_cells = [cls._parse_node(e).strip() for e in children[i].findall(qn_m("e"))]
                        cols.append(col_cells)
                        i += 1
                    nrows = max((len(c) for c in cols), default=0)
                    if nrows >= 2:
                        row_strs = []
                        for r in range(nrows):
                            cells = [c[r] for c in cols if r < len(c) and c[r]]
                            if cells:
                                sep = " " if r == 0 else r" \quad "
                                row_strs.append(sep.join(cells))
                        if len(row_strs) > 1:
                            res_parts.append("\\begin{aligned} " + " \\\\ ".join(row_strs) + " \\end{aligned}")
                        elif row_strs:
                            res_parts.append(row_strs[0])
                    else:
                        for c in cols:
                            res_parts.extend([x for x in c if x])
                else:
                    res_parts.append(cls._parse_node(children[i]))
                    i += 1
            return "".join(res_parts)

        res = ""
        for child in children:
            res += cls._parse_node(child)
        return res
