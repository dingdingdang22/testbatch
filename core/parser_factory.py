from core.registry import PARSER_REGISTRY
from core.base_parser import BasePaperParser

# 预加载所有学科，触发装饰器注册
import subjects.math
import subjects.physics
import subjects.chemistry
import subjects.english
import subjects.chinese

def get_parser(subject: str, paper_id: str, root_dir: str) -> BasePaperParser:
    """
    根据学科名称动态获取对应的解析器策略类。
    消除所有 hardcode，通过 Registry 模式自动发现注入。
    """
    parser_class = PARSER_REGISTRY.get(subject, BasePaperParser)
    return parser_class(paper_id, root_dir)
