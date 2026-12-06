import re
import json
from typing import List, Dict, Any, Optional
import xml.etree.ElementTree as ET
from core.score_cleaner import strip_score_annotations

class BasePaperParser:
    """试卷解构基类，统一定义骨架流程 (Template Method)"""
    
    def __init__(self, paper_id: str, root_dir: str):
        self.paper_id = paper_id
        self.root_dir = root_dir
        self.questions = []
        self.current_section = ""
        self.shared_materials = []  # 存储语篇等共享材料
        
        # 预设通用正则（可在子类重写）
        self.SECTHEAD = re.compile(r"^[一二三四五六七八九十]{1,2}\s*[、．.]\s*(?=.*?(选择|填空|简答|实验|计算|解答|阅读|完形))")
        self.OPT_SPLIT = re.compile(r"(?=(?:^|[\s　])([ABCD])\s*[．.\t]\s*\S)")
        self.Q_DOT_FIXED = re.compile(r"^\s*(\d{1,2})\s*(?:[．、]|\.(?!\d))(.*)$")

    def parse(self, xml_elements: List[Any]):
        """主执行链路，不可轻易重写"""
        is_solution_part = False
        sol_elements = []
        
        for elem in xml_elements:
            text = self.extract_text(elem)
            if not text.strip():
                continue
                
            # 单文件题答合一分界线智能识别
            # 强化正则：只要是一行较短的文本，包含“参考答案”或“试题解析”等关键字，即认为是分界线
            if not is_solution_part and len(text.strip()) < 30 and re.search(r"(?:参考答案|答案与解析|试题解析|【参考答案】|【答案】|测试卷答案)", text.strip()):
                is_solution_part = True
                continue
                
            if is_solution_part:
                sol_elements.append(text)
                continue
            
            if self.is_section_head(text):
                self.handle_section_head(text)
            elif self.is_material(text):
                self.handle_shared_material(elem)
            elif self.is_question_start(text):
                self.extract_question(text)
            else:
                self.append_to_current(text)
                
        # 自动调用解构位于试卷尾部的参考答案
        if sol_elements:
            self.parse_solutions(sol_elements)
                
        return self.post_process_questions(self.questions)

    def extract_text(self, elem: Any) -> str:
        """从XML元素提取文本的基础方法"""
        if isinstance(elem, str):
            return elem
        if hasattr(elem, 'itertext'):
            return "".join(elem.itertext()).strip()
        return ""

    def is_section_head(self, text: str) -> bool:
        return bool(self.SECTHEAD.match(text))

    def handle_section_head(self, text: str):
        self.current_section = text.strip()

    def is_material(self, text: str) -> bool:
        """识别是否为共享材料片段"""
        return False

    def handle_shared_material(self, elem: Any):
        self.shared_materials.append(elem)

    def is_question_start(self, text: str) -> bool:
        return bool(self.Q_DOT_FIXED.match(text))

    def inline_html(self, text: str) -> str:
        """将提取引擎留下的锚点还原为 img 标签"""
        return re.sub(r'\x01image:(.*?)\x01', r'<img src="media/\1">', text)

    def extract_question(self, text: str):
        """处理新的题目开始"""
        # 将文本组装为一个初步的结构化字典
        m = self.Q_DOT_FIXED.match(text)
        if m:
            q_num = int(m.group(1))
            stem = strip_score_annotations(self.inline_html(m.group(2).strip())).strip()
            
            # 单试卷场景下：如果这句文本是以 "1. B" 或者 "1. 【解答】" 开头的，说明进入了答案解析区
            # 不能把它当做新题目，而是追加到已有的题目解析中！
            if stem.startswith("【解答】") or stem.startswith("【解析】") or re.match(r'^[A-D](?!\w)', stem):
                q = next((q for q in self.questions if q["_provenance"]["number"] == q_num), None)
                if q:
                    if re.match(r'^[A-D](?!\w)', stem):
                        q["solution"]["answer"] += stem + " "
                    else:
                        q["solution"]["explanation"] += stem + "\n"
                return

            self.questions.append({
                "q_type": "未知题型",  
                "content": {"stem": stem, "options": []},
                "solution": {"answer": "", "explanation": ""},
                "_provenance": {"paper": self.paper_id, "number": q_num, "section_title": self.current_section}
            })

    def append_to_current(self, text: str):
        """追加到当前题目的处理逻辑 (选项、解析分离)"""
        if not self.questions:
            return
            
        current_q = self.questions[-1]
        text = strip_score_annotations(self.inline_html(text))
        
        # 处理横排连写的选项 (兼容半角点和全角点，如 A. xxx B. xxx 或 A． xxx)
        if re.search(r'A\s*[．.]', text) and re.search(r'B\s*[．.]', text):
            # 切割选项
            opts = re.split(r'(?=[A-D]\s*[．.、])', text)
            for opt in opts:
                if opt.strip():
                    if re.match(r"^[A-D]\s*[．.、]", opt.strip()):
                        current_q["content"]["options"].append(opt.strip())
                    else:
                        current_q["content"]["stem"] += "\n" + opt.strip()
            return
            
        # 简单识别单列选项
        opt_match = self.OPT_SPLIT.match(text)
        if opt_match or re.match(r"^[A-D]\s*[．.、]", text.strip()):
            current_q["content"]["options"].append(text.strip())
        # 简单识别解析与答案
        elif text.strip().startswith("【解答】") or text.strip().startswith("【解析】"):
            current_q["solution"]["explanation"] += text + "\n"
        elif text.strip().startswith("故选") or text.strip().startswith("答案") or text.strip().startswith("【答案】"):
            current_q["solution"]["answer"] += text + "\n"
        else:
            # 默认追加到题干
            current_q["content"]["stem"] += "\n" + text

    # ── 同行多题号拆分正则 ──────────────────────────────────
    # 匹配答案区中 "N．" / "N." / "N、" 格式的题号边界（含全角/半角点、顿号）
    # 注意：必须防止小数误伤，如 "12.4 g" 中的 ".4" 不应被当作题号
    _SOL_MULTI_Q_RE = re.compile(
        r'(?:^|(?<=[\s　]))'           # 行首或空白后
        r'(\d{1,2})\s*(?:[．、]|\.(?!\d))'  # 题号 + 全角点/顿号/半角点(后面不跟数字)
    )
    _SOL_SPLIT_RE = re.compile(
        r'(?=(?:^|[\s　])\d{1,2}\s*(?:[．、]|\.(?!\d)))'  # 在题号前切分（向前看）
    )

    def _split_inline_answers(self, text: str) -> List[tuple]:
        """拆分同一行中包含多个题号的答案，如 '1．B　2.D　3.B　4.A'

        Returns: [(题号int, 内容str), ...]
        """
        # 先用全角点/顿号尝试切分（安全，不会误伤小数）
        parts = self._SOL_SPLIT_RE.split(text)
        results = []
        for part in parts:
            part = part.strip()
            if not part:
                continue
            m = re.match(r'(\d{1,2})\s*(?:[．、]|\.(?!\d))\s*(.*)', part, re.DOTALL)
            if m:
                results.append((int(m.group(1)), m.group(2).strip()))
            else:
                # 不是题号开头的残片，追加到上一个题号
                if results:
                    # 不是题号开头的残片，追加到上一个题号
                    qn, prev = results[-1]
                    results[-1] = (qn, (prev + " " + part).strip())
        return results

    def _is_answer_content(self, text: str, q_type: str) -> bool:
        """判断文本是答案还是解析

        核心逻辑：
        - 选择题：单个 A-D 字母 → 答案
        - 填空/实验/简答：含小问编号 (1)(2) 或直接给出结论 → 答案
        - 以「解：」「证明」「分析」开头 → 解析
        - 以「故选」「答案」开头 → 答案
        """
        t = text.strip()
        if not t:
            return False

        # 明确的解析标志
        if re.match(r'^(?:【解答】|【解析】|【详解】|解[:：]|证明[:：]|分析[:：])', t):
            return False

        # 明确的答案标志
        if t.startswith("故选") or t.startswith("答案"):
            return True

        # 选择题：单个字母或少量字母组合 (如 "CD", "ABD")
        if re.match(r'^[A-D]{1,4}$', t):
            return True

        # 非选择题答案的典型特征：含小问编号 (1)xxx (2)xxx
        # 或者格式为 ①xxx ②xxx
        if re.search(r'[\(（]\d[\)）]', t) or re.search(r'[①②③④⑤⑥⑦⑧]', t):
            return True

        # 短内容（<10字符且无解析标志）→ 答案
        if len(t) < 10:
            return True

        return False

    def parse_solutions(self, sol_elements: List[str]):
        """处理独立答案卷/集中答案区的情况，通过题号回填

        改进点（v2，修复 C070 第16/17题答案错误）：
        1. 同行多题号拆分：如 '1．B　2.D　3.B　4.A' 拆成多题
        2. 多小问续行正确归属：如 '(2)转动或上下移动试管刷' 归属当前题
        3. 答案 vs 解析启发式改进：非选择题的多小问答案不再因太长被误归解析
        """
        current_q_num = None
        for text in sol_elements:
            # 还原解析卷专属的图片标签
            text = re.sub(r'\x01image_sol:(.*?)\x01', r'<img src="media_sol/\1">', text)
            # 处理普通的图像占位符如果未被转换
            text = self.inline_html(text)

            stripped = text.strip()
            if not stripped:
                continue

            # ── 尝试同行多题号拆分 ──
            inline_pairs = self._split_inline_answers(stripped)

            if len(inline_pairs) > 1:
                # 一行内有多个题号（如选择题答案 "1．B　2.D　3.B ..."）
                for q_num, content in inline_pairs:
                    q = next((q for q in self.questions
                              if q["_provenance"]["number"] == q_num), None)
                    if q:
                        q_type = q.get("q_type", "")
                        if self._is_answer_content(content, q_type):
                            q["solution"]["answer"] = (
                                q["solution"]["answer"] + content + " "
                            ).strip() + " "
                        else:
                            q["solution"]["explanation"] += content + "\n"
                    current_q_num = q_num
                continue

            if len(inline_pairs) == 1:
                # 一行内只有一个题号（如 "16．(1)液化气燃烧生成了新物质..."）
                q_num, content = inline_pairs[0]
                current_q_num = q_num
                q = next((q for q in self.questions
                          if q["_provenance"]["number"] == q_num), None)
                if q:
                    q_type = q.get("q_type", "")
                    if self._is_answer_content(content, q_type):
                        q["solution"]["answer"] = (
                            q["solution"]["answer"] + content + " "
                        ).strip() + " "
                    else:
                        q["solution"]["explanation"] += content + "\n"
                continue

            # ── 无题号的续行，归属 current_q_num ──
            if current_q_num is not None:
                q = next((q for q in self.questions
                          if q["_provenance"]["number"] == current_q_num), None)
                if q:
                    q_type = q.get("q_type", "")
                    if stripped.startswith("【解答】") or stripped.startswith("【解析】") or stripped.startswith("【详解】"):
                        q["solution"]["explanation"] += text + "\n"
                    elif self._is_answer_content(stripped, q_type):
                        q["solution"]["answer"] = (
                            q["solution"]["answer"] + stripped + " "
                        ).strip() + " "
                    else:
                        q["solution"]["explanation"] += text + "\n"

    def post_process_questions(self, questions: list):
        """后处理挂载，如化学修复表格答案、英语分拆题组"""
        # 兜底填充未知题型
        for q in questions:
            if q["q_type"] == "未知题型" and hasattr(self, 'qtype_of'):
                title = q["_provenance"].get("section_title", "")
                n = q["_provenance"]["number"]
                
                # 如果子类 qtype_of 接收3个参数（如语文带 options），做下兼容
                import inspect
                sig = inspect.signature(self.qtype_of)
                if len(sig.parameters) == 3:
                    q["q_type"] = self.qtype_of(title, n)  # 如果需要 opts 应该传进去，这里简化
                else:
                    q["q_type"] = self.qtype_of(title, n)
        return questions
