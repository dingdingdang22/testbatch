# -*- coding: utf-8 -*-
"""跨学段共享工作区代理（消除多学段目录重复拷贝上千行解析器脚本）。

__version__ = "1.2.1"

每个非基准学段目录只需维护轻量的 `grade_spec.json`、`topics.py`、`mapping.py`
以及 3 个调用本代理的薄入口（`build_papers.py` / `make_html.py` / `make_jsonl.py`）。

2026-12-07 v1.2.1（R34 根治数学7/8学科名污染）：
  现象：R30 把 QB_SUBJECT 设为 spec.get("stage_key") or spec.get("subject")，
        导致数学7/数学8工作区写入 JSONL 并入库 Turso 时 subject 变为「数学7」「数学8」。
  修法：QB_SUBJECT 一律强制归一化为标准基础学科名（如「数学」），不再读取 stage_key；
        stage_key 仅可选透传至 QB_STAGE_KEY 供非落库辅助使用。

2026-12-06 v1.2.0（解析器迁出扫描工作区）：
  背景：物理全学段的基准解析器（make_html.py / make_jsonl.py）长住在
        `work_phys9_scan/`，而该目录被 `.gitignore` 的 `work_*_scan/` 整体忽略，
        导致全学段共用的生产代码长期游离在版本控制之外。
  修法：基准解析器迁至 `scripts/`，本代理新增 `_SHARED_SCRIPTS` 白名单——
        对 make_html.py / make_jsonl.py，优先加载 `<root>/scripts/<name>`，
        文件不存在时回退旧的 `<root>/<base_ws>/<name>`。
        旧布局（数学/化学/语文仍以 work_*_scan 为基准）行为完全不变。
  不影响：base_ws 仍参与 grade_spec 与 sys.path 装配，工作区路径零变化。
"""
import importlib.util
import json
import os
import runpy
import sys

__version__ = "1.2.1"

from core.subject_norm import canonical_subject

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 已迁到项目 scripts/ 的跨学段共享解析器白名单（迁出扫描工作区）。
_SHARED_SCRIPTS = ("make_html.py", "make_jsonl.py")


def _resolve_script(base_ws_dir: str, script_name: str) -> str:
    """定位基准脚本：优先共享 scripts/，否则回退旧 base_ws 目录。"""
    if script_name in _SHARED_SCRIPTS:
        shared = os.path.join(_BASE_DIR, "scripts", script_name)
        if os.path.isfile(shared):
            return shared
    return os.path.join(base_ws_dir, script_name)


def _preload_module(mod_name: str, file_path: str) -> None:
    spec = importlib.util.spec_from_file_location(mod_name, file_path)
    if spec and spec.loader:
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)


def run_proxied_script(work_dir: str, base_ws: str, script_name: str) -> None:
    """加载 work_dir/grade_spec.json 并设置 QB_* 环境后运行 base_ws/script_name。"""
    work_dir = os.path.abspath(work_dir)
    base_ws_dir = os.path.join(_BASE_DIR, base_ws)
    spec_fp = os.path.join(work_dir, "grade_spec.json")
    if os.path.isfile(spec_fp):
        with open(spec_fp, "r", encoding="utf-8") as f:
            spec = json.load(f)
    else:
        spec = {}

    os.environ["QB_WORK_DIR"] = work_dir
    # ★ 2026-12-06 v1.2.0：把基准工作区也告知下游脚本。
    #   原因：`sync_todo` 等模块是「基准工作区级」共享资产（例如
    #   work_phys9_scan/sync_todo.py 供物理8/高一/高二/高三共用），
    #   各学段自己的 work_dir 里本就没有这些模块。旧布局下因为基准脚本
    #   恰好住在 base_ws 目录，`__file__` 自然指向它；迁到 scripts/ 后会失配。
    os.environ["QB_BASE_WS_DIR"] = base_ws_dir
    if spec.get("root"):
        os.environ["QB_ROOT"] = str(spec["root"])
    if spec.get("grade"):
        os.environ["QB_GRADE"] = str(spec["grade"])
    if spec.get("out_prefix"):
        os.environ["QB_OUT_PREFIX"] = str(spec["out_prefix"])
    if spec.get("qid_prefix"):
        os.environ["QB_QID_PREFIX"] = str(spec["qid_prefix"])
    if spec.get("meta_desc"):
        os.environ["QB_META_DESC"] = str(spec["meta_desc"])
    # ★ 2026-12-07 R30：把学科名透传给下游共享脚本。
    #   背景：scripts/make_jsonl.py 里 `TopicDualMapper("物理")` 与
    #   `enrich_paper_rows(subject="物理")` 硬编码，导致数学8/7 复用后
    #   章节被映射到物理知识点树（G3.3 27 项实证）。
    if spec.get("subject"):
        # ★ 2026-12-07 R34：QB_SUBJECT 必须永远是标准基础学科名（如「数学」「物理」），
        #   禁止取 stage_key（如「数学7」「数学8」），否则会直接污染 JSONL 与 Turso。
        os.environ["QB_SUBJECT"] = canonical_subject(str(spec["subject"]))
    if spec.get("stage_key"):
        os.environ["QB_STAGE_KEY"] = str(spec["stage_key"])

    for p in (work_dir, _BASE_DIR, os.path.join(_BASE_DIR, "core"), os.path.join(_BASE_DIR, "scripts")):
        while p in sys.path:
            sys.path.remove(p)
    sys.path.insert(0, work_dir)
    sys.path.insert(1, _BASE_DIR)
    sys.path.insert(2, os.path.join(_BASE_DIR, "core"))
    sys.path.insert(3, os.path.join(_BASE_DIR, "scripts"))

    for mod in ("topics", "mapping", "meta_new", "make_html"):
        sys.modules.pop(mod, None)

    # make_jsonl.py 会 `import make_html as m`；必须预加载真实 make_html.py，
    # 否则会误导进代理目录下只有 __main__ 的薄 shim。
    if script_name == "make_jsonl.py":
        _preload_module("make_html", _resolve_script(base_ws_dir, "make_html.py"))

    target_script = _resolve_script(base_ws_dir, script_name)
    runpy.run_path(target_script, run_name="__main__")
