import os
import re
import zipfile
from lxml import etree
from .omml2latex import OMML2LaTeX
from .ai_math_corrector import AIMathCorrector

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
V = "urn:schemas-microsoft-com:vml"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"

def qn(ns, tag): return "{%s}%s" % (ns, tag)
def qn_m(tag): return "{%s}%s" % (M, tag)

class DocxExtractor:
    """底层的 Word 解包引擎：从 docx 中提取格式化文本、表格、以及所有媒体资产"""
    
    def __init__(self, paper_id: str, out_root: str):
        self.paper_id = paper_id
        self.out_root = out_root
        self.media_dir = os.path.join(out_root, "media")
        os.makedirs(self.media_dir, exist_ok=True)
        self.saved_media = set()
        self.ai_corrector = AIMathCorrector()

    def load_rels(self, z: zipfile.ZipFile) -> dict:
        rels = {}
        p = "word/_rels/document.xml.rels"
        if p not in z.namelist():
            return rels
        root = etree.fromstring(z.read(p))
        for rel in root:
            rels[rel.get("Id")] = rel.get("Target")
        return rels

    def extract_paragraph(self, p_elem, rels, z: zipfile.ZipFile) -> dict:
        """提取单个段落的文本、内联图片及 OMML 原生公式"""
        parts = []
        images = []
        
        for node in p_elem.iter():
            # 路线 A: 拦截并提取 OMML 公式 (oMath)
            if node.tag == qn_m("oMath"):
                latex = OMML2LaTeX.convert(node)
                parts.append(latex)
                continue # 命中原生公式，跳过内部的 w:t 纯文本重复提取
                
            # 提取纯文本与基础样式
            if node.tag == qn(W, "r"):
                # 如果这个 r 标签是包含在 oMath 里的（但上层没有被拦截），我们会提取到
                # 但由于上面已经 continue 掉了整块 oMath，这里只会处理普通文本
                
                # 必须检查祖先是不是 oMath，防止在 iter 中被重复提取
                is_in_math = False
                ancestor = node.getparent()
                while ancestor is not None:
                    if ancestor.tag == qn_m("oMath"):
                        is_in_math = True
                        break
                    ancestor = ancestor.getparent()
                    
                if is_in_math:
                    continue
                
                rpr = node.find(qn(W, "rPr"))
                style = ""
                if rpr is not None:
                    if rpr.find(qn(W, "em")) is not None:
                        style = "dot"
                    elif rpr.find(qn(W, "u")) is not None:
                        style = "u"
                        
                for child in node:
                    if child.tag == qn(W, "t"):
                        t = child.text or ""
                        if style == "dot":
                            t = f"<dot>{t}</dot>"
                        elif style == "u":
                            t = f"<u>{t}</u>"
                        parts.append(t)
                        
            # 提取图片
            elif node.tag == qn(A, "blip") or node.tag == qn(V, "imagedata"):
                rid = node.get(qn(R, "embed")) or node.get(qn(R, "id"))
                if rid and rid in rels:
                    target_path = rels[rid]
                    if not target_path.startswith("word/"):
                        target_path = "word/" + target_path
                        
                    fname = os.path.basename(target_path)
                    if fname not in self.saved_media:
                        try:
                            data = z.read(target_path)
                            with open(os.path.join(self.media_dir, fname), "wb") as f:
                                f.write(data)
                            self.saved_media.add(fname)
                        except KeyError:
                            pass
                    images.append(fname)
                    parts.append(f"\x01image:{fname}\x01")
                    
        raw_text = "".join(parts).strip()
        
        # 路线 B: 当没有原生 OMML 时，触发文本流的异常符号检测兜底
        final_text = self.ai_corrector.correct_text(raw_text)
                    
        return {
            "type": "p",
            "text": final_text,
            "images": images
        }

    def extract_table(self, tbl_elem, rels, z: zipfile.ZipFile) -> dict:
        """提取表格数据（支持 gridSpan 跨列）"""
        rows_data = []
        for tr in tbl_elem.findall(qn(W, "tr")):
            row = []
            for tc in tr.findall(qn(W, "tc")):
                tcPr = tc.find(qn(W, "tcPr"))
                grid_span = 1
                if tcPr is not None:
                    gs = tcPr.find(qn(W, "gridSpan"))
                    if gs is not None:
                        try:
                            grid_span = int(gs.get(qn(W, "val"), "1"))
                        except Exception:
                            grid_span = 1
                cell_texts = []
                for p in tc.findall(qn(W, "p")):
                    para_data = self.extract_paragraph(p, rels, z)
                    if para_data["text"]:
                        cell_texts.append(para_data["text"])
                row.append("\n".join(cell_texts))
                for _ in range(grid_span - 1):
                    row.append("")
            rows_data.append(row)
        return {"type": "table", "data": rows_data}

    def process_docx(self, docx_path: str) -> list:
        """主入口：解析指定的 docx 并返回按顺序的 token stream"""
        tokens = []
        with zipfile.ZipFile(docx_path) as z:
            rels = self.load_rels(z)
            root = etree.fromstring(z.read("word/document.xml"))
            body = root.find(qn(W, "body"))
            
            for child in body:
                tag = etree.QName(child).localname
                if tag == "p":
                    p_data = self.extract_paragraph(child, rels, z)
                    if p_data["text"] or p_data["images"]:
                        tokens.append(p_data)
                elif tag == "tbl":
                    tbl_data = self.extract_table(child, rels, z)
                    if tbl_data["data"]:
                        tokens.append(tbl_data)
                        
        return tokens