import re
import requests
import json
import logging
import os

class AIMathCorrector:
    """路线 B：基于大模型 (SiliconFlow) 的纯文本“散装公式”重构器"""
    
    def __init__(self):
        # 从操作系统的环境变量中安全读取 SiliconFlow 密钥，如果没有则使用硬编码的密钥
        self.api_key = os.getenv("SILICONFLOW_API_KEY", "sk-gfvcoiqksjghxxucdzibxbvpccbrhjfbyaeezerqchsvelom") 
        self.endpoint = "https://api.siliconflow.cn/v1/chat/completions"
        
        # 默认使用推理和逻辑纠错极强的 DeepSeek-V3 作为文本残缺公式的重构模型
        self.model = "deepseek-ai/DeepSeek-V3" 
        
        # 预留了其他多模态视觉模型的配置位置，供后续跨学科拓展使用
        self.vision_model_ocr = "PaddlePaddle/PaddleOCR-VL-1.5"
        self.vision_model_vlm = "Qwen/Qwen3.5-27B"
        
        self.logger = logging.getLogger("AIMathCorrector")

    def needs_correction(self, text: str) -> bool:
        """快速探针：检测文本中是否包含易错的游离数学符号"""
        # 如果包含纯文本根号、单独的平方、立方等，很可能是散装公式
        dirty_patterns = [r"√", r"[²³]", r"\(-\d+\)\s*\d+"] 
        for pat in dirty_patterns:
            if re.search(pat, text):
                return True
        return False

    def correct_text(self, text: str) -> str:
        """调用大模型，将散装公式改写为标准 LaTeX，不改变中文语义"""
        if not self.needs_correction(text):
            return text
            
        self.logger.info(f"[*] 触发路线 B (AI兜底)：检测到残缺散装公式，正在重构 -> {text[:20]}...")
        
        prompt = f"""你是一个数学排版清洗引擎。
请将下面文本中由纯字符拼凑的“散装残缺公式”（例如 √（-3）2）还原为标准的 LaTeX 代码（例如 $\\sqrt{{(-3)^2}}$）。
注意：
1. 绝对不要改变原句的中文内容和语意。
2. 仅对数学公式部分使用 $ 包裹的 LaTeX。
3. 只返回修复后的完整文本，不要任何解释！

原文本：
{text}
"""
        # =========================================================
        # 真实生产调用：已激活云端大模型接口！
        return self._call_llm(prompt)
        # =========================================================

    def _call_llm(self, prompt: str) -> str:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        data = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1
        }
        try:
            response = requests.post(self.endpoint, headers=headers, json=data, timeout=10)
            return response.json()['choices'][0]['message']['content'].strip()
        except Exception as e:
            self.logger.warning(f"AI 重构失败，降级返回原文本: {e}")
            return prompt # 失败时降级返回原文本
