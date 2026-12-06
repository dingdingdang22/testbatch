# core/registry.py
from typing import Type, Dict, Any

# 全局解析器注册表
PARSER_REGISTRY: Dict[str, Type] = {}
# 全局迁移转换器注册表
TRANSFORMER_REGISTRY: Dict[str, Type] = {}

def register_parser(subject: str):
    """类装饰器：用于自动注册各学科的 Parser"""
    def wrapper(cls: Type):
        PARSER_REGISTRY[subject] = cls
        return cls
    return wrapper

def register_transformer(subject: str):
    """类装饰器：用于自动注册各学科的数据转换器"""
    def wrapper(cls: Type):
        TRANSFORMER_REGISTRY[subject] = cls
        return cls
    return wrapper
