# -*- coding: utf-8 -*-
"""每日题库批次编排器（分段自闭环状态机）。

把原来「一个会话硬扛 30 套卷」拆成 6 个独立学科段。每个段一条命令，
从选卷到入库门禁全部在本段内跑完并闭环，无跨段依赖。
任一学科失败只冻结该学科，不阻断其余段。

用法：
  python scripts/daily_batch_orchestrator.py --run 物理
  python scripts/daily_batch_orchestrator.py --run 语文9
  python scripts/daily_batch_orchestrator.py --status
  python scripts/daily_batch_orchestrator.py --resume --only 数学

设计要点：
1. 批次锚点跨零点统一：20:00 之后启动的算次日批次，保证 23:05~02:50 写同一份 state。
2. 归集一律用显式 --papers，不再用 AUTO 扫目录带出历史残留。
3. 所有阶段显式 AI_QC_PROVIDER=local_runtime，绕开易误判的 socket 探测。
4. 每段自闭环：generate → qc(100% 真实 AI 全量质检) → collect → push(R2+Turso) → gate；
   语文档的质检报告由 scheduled_qc_guard.py 在本段内自动聚合。
5. 段级互斥锁保护共享资源（Hub incoming 归档 / _tmp_qc_guard/语文/latest.json），
   锁等待超时或锁异常均不阻断本段；未捕获异常一律落 FAILED/TIMEOUT 并释放锁，
   绝不留 RUNNING 残态卡住后续段。
6. 编排器只保留分段执行与只读状态查询，不存在任何批次级统一处理或报告入口。
7. 每段收尾（含 FAILED / BLOCKED_QC / TIMEOUT）强制产出本地预览 HTML，
   路径回写 state.stages.<段>.preview_html；渲染失败只告警，绝不改变段状态。
"""
import os
import re
import sys
import json
import time
import shutil
import argparse
import subprocess
from datetime import datetime, timedelta

__version__ = "2.0.5"   # 2026-12-12：state 读写新增 Windows 共享冲突重试（根治数学7 Prepare 被 PermissionError(13) 整段击穿）
#   修复记录（R40，现象/根因/修法/影响面）：
#   现象：批次 20261212 数学7 Prepare 直接 rc=9 status=FAILED，日志仅一行
#         `[数学7] !! unhandled exception: PermissionError(13, '拒绝访问。')`，无任何卷级日志，
#         该段当批 0 卷产出（数学9/数学8 均正常 AWAITING_AGENT_QC）。
#   根因：同一批次日多个学科（物理/语文/化学/数学）的编排器进程并发运行，共享同一份
#         `state/daily_batch_<batch>.json`。`load_state()` / `_save()` 虽然用 `os.mkdir` 做了
#         批内互斥，但锁只覆盖**本学科**进程；跨学科进程之间仍会同时读写同一 state 文件。
#         Windows 上 `os.replace(tmp, p)` 目标文件被另一进程正打开（读或替换）时，会抛
#         PermissionError(13)，旧实现对 OSError 零容忍 —— 一次共享冲突已足以把整段打成 FAILED。
#   修法：新增 `_read_json_retry()` / `_atomic_write_json()`，对「目标被占用」类瞬时
#         冲突做有界退避重试（最多 40 次 / 约 4s，命中即返回），重试耗尽后原样抛出，
#         绝不吞异常、不改任何状态语义；`load_state()` 与 `_save()` 改走这两个入口。
#   影响面：仅新增瞬时冲突重试；state 结构与写盘时机不变，失败仍如实抛错。
#   修复记录（R39，现象/根因/修法/影响面）：
#   现象：批次 20261209 语文9 选中 CH326/CH329，两卷 17 题题干与已归档 CH021/CH022/CH176/CH250/CH178 逐条同源
#         （9/9 与 6/8 重合），且答案全落「见详细解答 / 参考解答见第N题解析」占位；全量 AI 质检 17 题按
#         DUPLICATE_SOURCE_PAPER 淘汰后两卷整卷退场，白占候选名额、白跑一遍 100% 质检。
#   根因（三处叠加）：①auto_replenish_todo 关卡 A 按路径查重，已作为 CH021 `orig`/`solution_src` 消费掉的
#         「全解全析」「试题版A4」路径全部登记为已知，同组只剩未被消费的「试题版A3」→ 被建成新 PID；
#         ②该组已无 sol/orig，`single=试题版A3` 于是 orig==solution_src 自配对，答案取自无答案的试题版；
#         ③pick_pids 的 R36 版式去重只剥离「考试版A3/A4」，不认「试题版A3/A4」→ 与已归档 A4 版不互相遮挡。
#   修法：①`_LAYOUT_MARK_RE` 增补 `试题版/试卷版/学生版` 版式标记（仍不碰题答配对标记）；
#         ②pick_pids 新增纯读拦截：`orig == solution_src` 且**文件名本体**带 `试题版/试卷版/学生版`
#           → 该卷无真实答案来源，直接不进候选池（题答合一卷如「…（教师版）」「…（含答案解析）」
#          不带这些标签，零误伤；父目录名不参与判定，防「教师版+学生版」目录造成误挡）。
#   影响面：仅影响「同一份试卷的重复版式变体」与「试题版自配对」两类候选；其它候选集合不变。
#                         2.0.2  2026-12-06：run_step 注入 QB_WORK_DIR=cwd，根治解析器迁出 scripts/ 后物理段全卷 make_jsonl 读错 papers/ 的路径脱钩
#                         2.0.1  2026-12-04：has_pending_todo 增加「源卷实体不存在且全盘同名检索为空 -> 计入 SKIPPED_EMPTY」判别（防网盘删档后每日假红 FAILED）
#                         2.0.0  2026-12-03：全学科全学段(物理9/8/高一~三、化学9/高一~三、数学9/8/7/高一~三、语文9/8/7/高一~三)表驱动统一编排 + 空学段自动安全跳过(SKIPPED_EMPTY)
#                         1.9.3  2026-12-02：新增 化学高一 / 化学高二 两个高中化学段（复用 化学 subject 入库与聚合报告）
#                         1.9.2  2026-11-27：成功终态清除历史 error，杜绝 state DONE 仍挂「qc_guard apply failed」的假失败（含预览页/--status）
#                         1.9.0  2026-11-25：is_handout_paper 增补「单元复习方案 / 导学案」讲义分流 + 支持 --papers 显式卷号单段补跑闭环
#                         1.8.1  2026-11-25：pick_pids 对「已完成但未归档」卷加自证放行（C220/C221 实证：候选池恒为空）
#                         1.7.0  2026-11-24：答题卡/答题纸文档前置分流（台账漏标时按源文件名兜底），杜绝其占用候选名额
#                         1.6.0  2026-11-20：候选池不足5套自动按学科按需补充(--force)，杜绝死档/源文件缺失导致零候选报废

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
HUB = os.path.join(BASE, "hub")
STATE_DIR = os.path.join(BASE, "state")
PREVIEW_SCRIPT = os.path.join(BASE, "scripts", "render_batch_preview.py")
# 预览产物外置目录（§0.1 铁律；与 render_batch_preview.py 的 --out-root 默认值同口径）
PREVIEW_OUT_DIR = os.environ.get(
    "QUESTION_BANK_PREVIEW_ROOT",
    r"D:\zy\project\scheduled-outputs\question-bank",
)
PY = sys.executable

SCIENCE = {
    "物理":     ("work_phys9_scan",   "物理", "物理9年级", "九年级", "9"),
    "物理8":    ("work_phys8_scan",   "物理", "物理8年级", "八年级", "8"),
    "物理高一": ("work_phys_g1_scan", "物理", "物理高一",  "高一",   "高一"),
    "物理高二": ("work_phys_g2_scan", "物理", "物理高二",  "高二",   "高二"),
    "物理高三": ("work_phys_g3_scan", "物理", "物理高三",  "高三",   "高三"),
    "化学":     ("work_chem9_scan",   "化学", "化学9年级", "九年级", "9"),
    "化学高一": ("work_chem_g1_scan", "化学", "化学高一",  "高一",   "高一"),
    "化学高二": ("work_chem_g2_scan", "化学", "化学高二",  "高二",   "高二"),
    "化学高三": ("work_chem_g3_scan", "化学", "化学高三",  "高三",   "高三"),
    "数学":     ("work_math9_scan",   "数学", "数学9年级", "九年级", "9"),
    "数学8":    ("work_math8_scan",   "数学", "数学8年级", "八年级", "8"),
    "数学7":    ("work_math7_scan",   "数学", "数学7年级", "七年级", "7"),
    "数学高一": ("work_math_g1_scan", "数学", "数学高一",  "高一",   "高一"),
    "数学高二": ("work_math_g2_scan", "数学", "数学高二",  "高二",   "高二"),
    "数学高三": ("work_math_g3_scan", "数学", "数学高三",  "高三",   "高三"),
}
CHINESE = {
    "语文9":    ("work_chn9_scan",    "9",    "语文9年级", "语文9",    "九年级"),
    "语文8":    ("work_chn8_scan",    "8",    "语文8年级", "语文8",    "八年级"),
    "语文7":    ("work_chn7_scan",    "7",    "语文7年级", "语文7",    "七年级"),
    "语文高一": ("work_chn_g1_scan",  "高一", "语文高一",  "语文高一", "高一"),
    "语文高二": ("work_chn_g2_scan",  "高二", "语文高二",  "语文高二", "高二"),
    "语文高三": ("work_chn_g3_scan",  "高三", "语文高三",  "语文高三", "高三"),
}
STAGES = list(SCIENCE) + list(CHINESE)
STEP_TIMEOUT = 900          # 单步 15 分钟
SEGMENT_LOCK_WAIT = 900     # 段级互斥锁最长等待：超时不阻断，继续执行本段
SEGMENT_LOCK_STALE = 3600   # 陈旧段锁自动清理阈值（段异常退出时由 finally 释放，此为兜底）


def now():
    return datetime.now()


def batch_id(ts=None):
    """跨零点批次锚点：23:05 启动的批次与次日 00:35 属于同一批。"""
    t = ts or now()
    if t.hour >= 20:
        t = t + timedelta(days=1)
    return t.strftime("%Y%m%d")


def state_path(batch):
    return os.path.join(STATE_DIR, "daily_batch_%s.json" % batch)


def log_dir(batch):
    p = os.path.join(STATE_DIR, "logs", batch)
    os.makedirs(p, exist_ok=True)
    return p


def default_state(batch):
    return {
        "batch": batch,
        "created_at": now().isoformat(timespec="seconds"),
        "updated_at": now().isoformat(timespec="seconds"),
        "deadline": "%s-%s-%s 09:00" % (batch[:4], batch[4:6], batch[6:]),
        "stages": {},
    }


def _lock(batch):
    """跨进程互斥：用原子 mkdir 做锁，陈旧锁自动清理。"""
    os.makedirs(STATE_DIR, exist_ok=True)
    lp = os.path.join(STATE_DIR, ".daily_batch_%s.lock" % batch)
    for _ in range(60):
        try:
            os.mkdir(lp)
            return lp
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lp) > 900:
                    os.rmdir(lp)
                    continue
            except OSError:
                pass
            time.sleep(0.5)
    return None


def _segment_lock(batch):
    """段级互斥：保护 Hub incoming 归档与 _tmp_qc_guard/语文/latest.json 等共享资源。

    与 _lock（state 文件锁）用不同锁名，避免嵌套等待。等待超时返回 None，
    由调用方打印告警后继续执行本段——宁可降级也不阻断后续任务。
    """
    os.makedirs(STATE_DIR, exist_ok=True)
    lp = os.path.join(STATE_DIR, ".batch_segment_%s.lock" % batch)
    deadline = time.time() + SEGMENT_LOCK_WAIT
    while True:
        try:
            os.mkdir(lp)
            return lp
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lp) > SEGMENT_LOCK_STALE:
                    os.rmdir(lp)          # 陈旧锁（进程被杀）自动清理
                    continue
            except OSError:
                pass
            if time.time() >= deadline:
                return None
            time.sleep(2)


def _segment_unlock(lp):
    if not lp:
        return
    try:
        os.rmdir(lp)
    except OSError:
        pass


def _read_json_retry(path, retries=40, delay=0.1):
    """读取 JSON，对 Windows 瞬时共享冲突（PermissionError/OSError）做有界退避重试。

    2026-12-12 v2.0.5（R40）：多学科并发共用同一 state 文件；Windows 上目标文件被
    另一进程短暂打开时 `open(..., 'r')` 会抛 PermissionError(13)，旧实现零重试直接把
    整段打成 FAILED（批次 20261212 数学7 实证）。重试耗尽后原样抛出，绝不吞异常。
    """
    last = None
    for i in range(retries):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (PermissionError, OSError) as ex:
            last = ex
            time.sleep(delay)
    raise last if last else OSError("read failed: %s" % path)


def _atomic_write_json(path, obj, retries=40, delay=0.1):
    """原子写入 JSON（tmp + os.replace），对 Windows 瞬时共享冲突做有界退避重试。

    2026-12-12 v2.0.5（R40）：`os.replace(tmp, p)` 在目标被另一进程打开时抛
    PermissionError(13)。改为「写 tmp 重试 + replace 重试」，每次换独立 tmp 名避免
    残留半成品覆盖；重试耗尽后原样抛出。
    """
    last = None
    for i in range(retries):
        tmp = "%s.%d.tmp" % (path, os.getpid())
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
            return
        except (PermissionError, OSError) as ex:
            last = ex
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            time.sleep(delay)
    raise last if last else OSError("write failed: %s" % path)


def load_state(batch, write=False):
    os.makedirs(STATE_DIR, exist_ok=True)
    lp = _lock(batch)
    try:
        p = state_path(batch)
        if os.path.exists(p):
            st = _read_json_retry(p)
        else:
            st = default_state(batch)
        if write:
            st["updated_at"] = now().isoformat(timespec="seconds")
            _atomic_write_json(p, st)
        return st
    finally:
        if lp:
            try:
                os.rmdir(lp)
            except OSError:
                pass


def _save(batch, st):
    lp = _lock(batch)
    try:
        st["updated_at"] = now().isoformat(timespec="seconds")
        _atomic_write_json(state_path(batch), st)
    finally:
        if lp:
            try:
                os.rmdir(lp)
            except OSError:
                pass


def env_for(cwd=None):
    e = os.environ.copy()
    e["AI_QC_PROVIDER"] = os.environ.get("AI_QC_PROVIDER") or "agent_session"
    e["PYTHONIOENCODING"] = "utf-8"
    # 将 core/ 一并注入 PYTHONPATH，确保移除根目录重复副本后各类旧脚本直接 import 时仍命中 core/ 单一真源
    core_dir = os.path.join(BASE, "core")
    py_paths = [BASE, core_dir]
    if e.get("PYTHONPATH"):
        py_paths.append(e["PYTHONPATH"])
    e["PYTHONPATH"] = os.pathsep.join(py_paths)
    # ★ v2.0.2（2026-12-06 批次 20261207 物理段全卷误淘汰实证）：
    #   现象：物理段 10 套候选卷 build_papers/make_html 全部 rc=0（questions=18~37），
    #         但 make_jsonl 全挂 FileNotFoundError: 'D:\zy\project\testbatch\scripts\papers\PEX00X\orig_stream.json'，
    #         整段 0 卷 -> status=FAILED(rc=3)。
    #   根因：解析器已于本日迁至 <root>/scripts/，而 make_html/make_jsonl 的
    #         WORK = os.environ.get("QB_WORK_DIR") or <脚本自身目录>。
    #         旧口径下脚本就住在 work_phys9_scan/ 里，"自身目录" 恰好等于工作区；
    #         迁移后 scripts/ 被当成了工作区，papers/ 与实际工作区脱钩。
    #         即「脚本位置」与「工作区」耦合未完全解除（ws_proxy 只在代理路径设变量）。
    #   修法：run_step 按子进程 cwd（= 学段工作区）注入 QB_WORK_DIR，使两条入口
    #         （直跑 work_*_scan 全量脚本 / ws_proxy 薄壳）语义一致。
    #   影响面：只补一个「此前必然错」的路径变量；仅当 cwd 确实是学段工作区
    #         （含 papers/ 子目录）时注入，BASE 级工具调用（replenish 等）行为不变。
    if cwd and os.path.isdir(os.path.join(cwd, "papers")):
        e["QB_WORK_DIR"] = os.path.abspath(cwd)
    return e


def run_step(batch, stage, name, argv, cwd, timeout=STEP_TIMEOUT):
    """执行单个子进程，日志落盘，只把一行摘要回给会话（控制上下文膨胀）。"""
    t0 = time.time()
    logp = os.path.join(log_dir(batch), "%s__%s.log" % (stage, name))
    rec = {"name": name, "cmd": " ".join(argv), "cwd": cwd}
    try:
        r = subprocess.run(
            [PY] + argv, cwd=cwd, env=env_for(cwd),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
        out = r.stdout or ""
        rec["rc"] = r.returncode
        rec["ok"] = (r.returncode == 0)
        with open(logp, "w", encoding="utf-8") as f:
            f.write(out)
        tail = [x.strip() for x in out.strip().splitlines() if x.strip()][-3:]
        rec["tail"] = " | ".join(tail)[:400]
        rec["blocked"] = any(k in out for k in ("质检未通过", "已中止", "❌ 质检"))
    except subprocess.TimeoutExpired as ex:
        out = (ex.stdout or b"").decode("utf-8", "replace") if isinstance(ex.stdout, bytes) else (ex.stdout or "")
        with open(logp, "w", encoding="utf-8") as f:
            f.write(out + "\n[TIMEOUT %ss]" % timeout)
        rec.update(rc=124, ok=False, timeout=True, tail="TIMEOUT after %ss" % timeout)
    except Exception as ex:
        rec.update(rc=125, ok=False, error=repr(ex))
    rec["secs"] = round(time.time() - t0, 1)
    rec["log"] = logp
    print("[%s] %-12s rc=%-4s %5.1fs %s" % (
        stage, name, rec.get("rc"), rec["secs"], rec.get("tail", "")[:110]))
    return rec


def norm_root(root):
    return root.replace("////", "/").replace("\\\\", "\\")


def archived(subject):
    p = os.path.join(HUB, "repository", subject, "papers")
    return set(os.listdir(p)) if os.path.isdir(p) else set()


def used_pids(st):
    out = set()
    for v in st["stages"].values():
        out.update(v.get("pids") or [])
        out.update(v.get("rejected") or [])
    return out


def load_todo(workspace):
    with open(os.path.join(BASE, workspace, "todo_data.json"), "r", encoding="utf-8") as f:
        return json.load(f)


_ROOT_CACHE = {}

_BAD_STATUS = {"已完成", "本地已入库", "源缺陷(部分完成)", "已废弃"}

# 2026-11-25 新增（批次 20261125 化学段「候选池恒为空」实证）：
# 台账 status 有三个不同语义，但 pick_pids 只用 _BAD_STATUS 一刀切：
#   · 已完成      —— 表示「切题已完成」，**不等于已入库**；
#   · 本地已入库  —— 才表示已进 Turso；
#   · 源缺陷      —— 源卷确有问题。
# 8 卷 status=已完成 却从未出现在任何批次的 pids、也从未归档（C220/C221 实测
# 25/26 题、qc_gate failed=0），被永久挡在候选池外；配合 auto_replenish_todo 的
# 关卡 A（路径已在台账即跳过），源目录扫描也无法把它们救回 → 整段 0 卷。
# 判据必须自证：仅当「已归档」或「jsonl 产物缺失」时才真正排除。
def _paper_ready(stage, pid, it):
    """已完成卷是否仍可作为候选：产物 jsonl 必须存在且非空。"""
    try:
        rel = it.get("output_jsonl") or ""
        if not rel:
            fp = qb_file(stage, pid)
        else:
            workspace = SCIENCE[stage][0] if stage in SCIENCE else CHINESE[stage][0]
            fp = os.path.join(BASE, workspace, rel.replace("/", os.sep))
        return os.path.isfile(fp) and os.path.getsize(fp) > 0
    except Exception:
        return False


def candidate_roots(root):
    """物理/数学台账 root 可能比真实源目录深/浅一层，自动兼容上下级目录。"""
    if root in _ROOT_CACHE:
        return _ROOT_CACHE[root]
    out = [root, os.path.dirname(root), os.path.dirname(os.path.dirname(root))]
    for base_sub in ("物理", "化学", "数学", "语文"):
        bp = os.path.join(r"D:\BaiduSyncdisk", base_sub)
        if os.path.isdir(bp) and bp not in out:
            out.append(bp)
    try:
        for d in os.listdir(root):
            p = os.path.join(root, d)
            if os.path.isdir(p):
                out.append(p)
    except OSError:
        pass
    _ROOT_CACHE[root] = out
    return out


def resolve_path(root, rel):
    if not rel:
        return None
    rel = rel.replace("/", os.sep)
    if os.path.isabs(rel):
        return rel if os.path.exists(rel) else None
    for r in candidate_roots(root):
        p = os.path.join(r, rel)
        if os.path.exists(p):
            return p
    return None


def _exists(root, rel):
    return resolve_path(root, rel) is not None


def used_origs(st):
    """跨学段源卷去重：语文三档卷号会互相撞车，按 orig 路径再挡一层。"""
    used = used_pids(st)
    keys = set()
    for meta in CHINESE.values():
        try:
            data = load_todo(meta[0])
        except Exception:
            continue
        for it in data.get("todo", []):
            if it.get("id") in used and it.get("orig"):
                keys.add(os.path.normcase(os.path.normpath(it["orig"].replace("/", os.sep))))
    return keys


# ★ 2026-12-08 v2.0.3 R36：同源试卷「版式变体」去重（A3/A4 等）。
#   现象（批次 20261208 物理段补跑实证）：PEX001/PEX003/PEX005 被重新选为候选卷，
#     但三卷共 94 题中有 91 题与已归档上线卷 PEX002/PEX004/PEX006 的题干
#     **逐题归一化后完全相同**。根因见下。
#   根因：pick_pids 的去重键是 orig 的**完整路径**（第 555-558 行）：
#       `九年级物理第一次月考卷02（考试版A3）【考试范围…】.docx`
#       `九年级物理第一次月考卷02（考试版A4）【考试范围…】.docx`
#     二者仅差版式标记（A3/A4），路径不同 → 键不同 → 去重完全失效。
#     已入库的 A4 版进了 repository，但 A3 版仍在 todo 台账里 status=待入库，
#     于是被反复选中（批次 20261207 已因「DUPLICATE_LAYOUT_MERGE」整卷退场一次，
#     批次 20261208 补跑又选到同一批卷）。
#   修法（只加严、不放宽）：新增 `layout_variant_key()`，
#     在「同一目录下、文件名仅差版式标记」时生成同一个键；
#     pick_pids 用「完整路径键 ∪ 版式键」双重去重。
#     判据严格限定：
#       ① 只在**同一父目录**下比较（不同目录的同名卷是不同试卷，绝不误伤）；
#       ② 只剥离明确的版式/版本标记（考试版A3/A4、原卷版/解析版/答案版…），
#          不剥离任何其它内容；
#       ③ 剥离后必须仍留下非空主干，否则不产生键（不产生空键误伤）。
#   影响面：仅去除「同一份试卷的重复版式」候选；不同试卷的候选集合不变。
# 2026-12-09 v2.0.4 R39：版式标记扩至「试题版 / 试卷版 / 学生版」（与「考试版A3/A4」同性质）。
#   旧口径只认「考试版A3/A4」，于是《重难突破卷01》已归档 A4/全解全析 后，A3 版仍能进候选池
#   （批次 20261209 语文9 CH326/CH329 整卷重复入库风险实证）。
#   仍严禁剥离「原卷版/解析版/答案版」等**题答配对标记**（见下方 layout_variant_key 注释）。
#   ⚠ 反例警报：注释不得插入隐式字符串拼接中间，否则会把 (?:...|...)[）)]? 拆成非法模式
#   （曾误写为 `考试版" + 注释 + r"(?:试题版...)` → 匹配恒空，A/D 组同时 FAIL）。
_LAYOUT_MARK_RE = re.compile(
    r"[（(]?(?:"
    r"考试版\s*[AB]\d*|考试版"
    r"|(?:试题版|试卷版|学生版)\s*[AB]?\d*"
    r")[）)]?")
_LAYOUT_TAG_RE = re.compile(
    r"[【\[]\s*(?:考试范围|测试范围|满分|时间|考试时间)[^】\]]*[】\]]")


def layout_variant_key(orig):
    """同源试卷版式变体去重键：同目录 + 剥离版式标记后的文件名主干。

    返回 None 表示「无法判定为同源变体」，调用方应跳过该键。

    ★ 2026-12-08 v2.0.3 修正（回归 B/C 组实测）：
      初版把「原卷版/解析版/答案版/含答案」等**题答配对标记**也当版式变体剥离，
      导致「同目录下不同试卷但文件名主干相近」被误合并（物理段候选池 174 → 1）。
      现只剥离**真正的版式变体标记**：`（考试版A3）/（考试版A4）/（考试版B）` 等。
      「原卷版 / 解析版」是同一份试卷的题与答两个文件（不是同卷的两种排版），
      它们的文件名主干本就不同（【原卷版】/【解析版】），无需也不应合并。
    """
    if not orig:
        return None
    p = str(orig).replace("/", os.sep).replace("\\", os.sep)
    d, base = os.path.split(p)
    if not base:
        return None
    stem = os.path.splitext(base)[0]
    # 去掉【考试范围…】【测试范围…】等括注（同一试卷不同括注也不算同卷）
    stem = _LAYOUT_TAG_RE.sub("", stem)
    # 只剥离版式变体标记（可能多处）
    prev = None
    while prev != stem:
        prev = stem
        stem = _LAYOUT_MARK_RE.sub("", stem)
    stem = re.sub(r"[（()）\[\]_\-—\s]+$", "", stem).strip()
    if not stem:
        return None
    # 主干必须至少 6 个字符，避免把「A3」「B4」这类极短名误判为同源
    if len(stem) < 6:
        return None
    return os.path.normcase(os.path.join(d, stem))


_HANDOUT_CACHE = {}  # (workspace, pid) -> bool


# 2026-11-24 新增（批次 20261124 化学段 C253 实证）：
# 「答题卡 / 答题纸 / 答题卷」是只印答题格、不含题干的作答载体，不是试卷。
# C253 的 orig 指向《九年级化学期中模拟卷（答题卡）.docx》，全文仅 957 字符，
# 切题只切出 3 题、且题号从 Q1 直接跳到 Q11 再跳到 Q14（答题卡只有题号与格子，
# 题干与设问全缺）→ 命中 G8 断号阻断 → 逐题检疫后仅剩 1 题 < min_rows=5 → 整卷淘汰。
# 该卷白占一个候选名额、白跑一遍 AI 全量质检，属源头选卷缺陷。
# 全池扫描（1922 条）共有 17 条此类文档被标成 is_answer_card=false，故必须按文件名兜底识别。
_ANSWER_CARD_NAME_RE = re.compile(r"答题卡|答题纸|答题卷|answer\s*card", re.I)


def is_answer_card(it):
    """识别「答题卡 / 答题纸」类作答载体文档（只含答题格、无题干）。

    双判据，任一命中即分流：
      ① todo 显式标记 is_answer_card=true（台账已正确标注时走这里）；
      ② 源文件名命中 answer-card 特征（台账漏标时兜底，实测 17 条漏标）。
    保持纯函数、只读 it，不写任何文件。
    """
    if not isinstance(it, dict):
        return False
    if it.get("is_answer_card"):
        return True
    return bool(_ANSWER_CARD_NAME_RE.search(str(it.get("orig") or "")))


# 2026-11-24 新增（批次 20261124 语文9 CH316 实证）：
# 「知识记诵手册 / 速记清单 / 知识总结」属于纯知识点罗列/字词注音背诵资料，并非正规试卷。
# 2026-11-25 扩展（批次 20261125 物理段 PEX206/PEX188/PEX228 实证）：
# 物理《…》单元复习方案（含「一、单元考点归纳总结」+「二、单元重要例题及其解析」）同样属于
# 讲义/知识点汇总载体（非正规试卷，仅少数例题可出题），此前绕过 is_handout_paper() 进入选卷池，
# 占用候选名额并反复被淘汰。前置按「目录/文件名」与「正文标题」双特征分流，兼顾零误伤正规考试卷/专项卷。
_HANDOUT_NAME_RE = re.compile(
    r"知识总结[/\\]|知识记诵手册|速记清单|知识清单|考点梳理|知识梳理|复习提纲|单元复习方案|导学案", re.I
)
_HANDOUT_TITLE_RE = re.compile(
    r"知识记诵手册|速记清单|知识清单|考点精讲|知识要点梳理|单元复习方案|单元考点归纳总结"
)


def is_handout_paper(workspace, it, root):
    """识别「考点精讲+典例分析+随堂训练」讲义/导学案/知识记诵手册型教辅文档。

    这类文档包含大段知识总结、板书例题（【例1】）或纯背诵词条，其题号多重独立重启或非试题，
    缺乏全卷标准结构。将其前置识别并从日常正规出题池分流，防止切出伪题并在质检环节大面积淘汰。
    """
    pid = it.get("id")
    if not pid:
        return False
    orig_rel = str(it.get("orig") or "")
    # 0. 高置信路径/文件名特征直接拦截（优先于旧缓存，防止陈旧 false 缓存放行）
    name_hit = bool(_HANDOUT_NAME_RE.search(orig_rel))

    key = (workspace, pid)
    if not name_hit and key in _HANDOUT_CACHE:
        return _HANDOUT_CACHE[key]

    meta_dir = os.path.join(BASE, workspace, "meta")
    cache_file = os.path.join(meta_dir, "handout_cache.json")
    if not name_hit and not _HANDOUT_CACHE and os.path.exists(cache_file):
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                disk_c = json.load(f)
                for k, v in disk_c.items():
                    _HANDOUT_CACHE[(workspace, k)] = bool(v)
            if key in _HANDOUT_CACHE:
                return _HANDOUT_CACHE[key]
        except Exception:
            pass

    is_h = name_hit
    if not is_h:
        # 1. 优先查已有 token stream
        stream_fp = os.path.join(BASE, workspace, "papers", pid, "orig_stream.json")
        if os.path.exists(stream_fp):
            try:
                with open(stream_fp, "r", encoding="utf-8") as f:
                    toks = json.load(f)
                texts = [tk["v"].strip() for tk in toks if tk.get("t") == "p" and tk.get("v")]
                has_kp = any(re.match(r"^(?:考点精讲|典例分析|考点\s*1\s*[：:]|学习过程|知识点梳理|知识要点|[一二三四]、\s*单元考点归纳)", t) for t in texts)
                has_ex = any(re.search(r"(?:【\s*例\s*题?\s*1\s*】|例\s*1\s*[．.]|学习目标|知识要点|单元重要例题)", t) for t in texts)
                has_manual_title = any(_HANDOUT_TITLE_RE.search(t) for t in texts[:25])
                if (has_kp and has_ex) or has_manual_title:
                    is_h = True
            except Exception:
                pass
        else:
            # 2. 未解包文档：检测源 docx 文本特征词
            orig = it.get("orig")
            if orig:
                cand_paths = [
                    os.path.join(root, orig.replace("/", os.sep)),
                    os.path.join(BASE, workspace, orig.replace("/", os.sep)),
                ]
                if workspace == "work_phys9_scan":
                    cand_paths.append(os.path.join(r"D:\BaiduSyncdisk\物理\9年级全一册物理试题\【2025秋】9年级全一册物理新版试题试卷", orig.replace("/", os.sep)))
                docx_path = next((p for p in cand_paths if os.path.exists(p) and p.lower().endswith(".docx")), None)
                if docx_path:
                    try:
                        import zipfile
                        with zipfile.ZipFile(docx_path) as z:
                            xml = z.read("word/document.xml").decode("utf-8", errors="ignore")
                            txt = re.sub(r"<[^>]+>", "", xml)
                            has_kp = ("考点精讲" in txt or "典例分析" in txt or "知识梳理" in txt or "知识要点" in txt or "学习过程" in txt or "单元考点归纳" in txt)
                            has_ex = ("【例" in txt or "例1" in txt or "例 1" in txt or "学习目标" in txt or "知识要点" in txt or "单元重要例题" in txt)
                            has_manual_title = bool(_HANDOUT_TITLE_RE.search(txt[:1500]))
                            if (has_kp and has_ex) or has_manual_title:
                                is_h = True
                    except Exception:
                        pass

    _HANDOUT_CACHE[key] = is_h
    try:
        os.makedirs(meta_dir, exist_ok=True)
        cur_disk = {}
        if os.path.exists(cache_file):
            with open(cache_file, "r", encoding="utf-8") as f:
                cur_disk = json.load(f)
        cur_disk[pid] = is_h
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(cur_disk, f, ensure_ascii=False, indent=1)
    except Exception:
        pass

    return is_h


def pick_pids(stage, st, n=5, limit=40):
    """可选卷 = 未归档 + 本批未用 + 源文件存在 + 有答案 + 源卷路径互异。

    双源卷优先，但允许「全解全析」单文件卷（化学台账大量此类，硬砍会选不出 5 套）。
    """
    if stage in SCIENCE:
        workspace, subject = SCIENCE[stage][0], SCIENCE[stage][1]
    else:
        workspace = CHINESE[stage][0]
        subject = "语文"
    data = load_todo(workspace)
    root = norm_root(data.get("root", ""))
    skip = archived(subject) | used_pids(st)
    seen_orig = used_origs(st)
    # ★ 2026-12-08 v2.0.3 R36：已归档卷的「同源版式键」集合。
    #   归档的是 A4 版时，A3 版（A3/A4 仅差版式标记）必须被挡在候选池外。
    seen_layout = set()
    for it in data.get("todo", []):
        if it.get("id") in archived(subject) and it.get("orig"):
            _lk = layout_variant_key(it["orig"])
            if _lk:
                seen_layout.add(_lk)
    out = []
    for it in data.get("todo", []):
        pid = it.get("id")
        if not pid or pid in skip:
            continue
        if it.get("status") in _BAD_STATUS or is_answer_card(it):
            # 2026-11-25 例外（仅此一处，不改 _BAD_STATUS 全局语义）：
            # 「已完成」在台账里是「切题已完成」，并非「已入库」。实测 C220/C221
            # 两卷 status=已完成、jsonl 齐全、qc_gate failed=0，却既不在归档目录、
            # 也从未进过任何批次 → 被永久挡在候选池外，叠加 auto_replenish_todo
            # 关卡 A（路径已在台账即跳过）后整段选不出卷。
            # 仅当「已完成」且「未归档」且「产物存在」时才放行；其余照旧排除。
            if not (it.get("status") == "已完成"
                    and not is_answer_card(it)
                    and pid not in archived(subject)
                    and _paper_ready(stage, pid, it)):
                continue
        if it.get("read_error") or it.get("has_answer") is False:
            continue
        orig, sol = it.get("orig"), it.get("solution_src")
        if not orig:
            continue
        if not _exists(root, orig):
            continue
        if sol and not _exists(root, sol):
            continue
        # ★ 2026-12-09 v2.0.4 R39：试题版自配对编排（无真实答案来源）拦截。
        #   实测 CH326/CH329：同目录的「全解全析」与「试题版A4」已被 CH021/CH022/CH176/CH250 消费，
        #   关卡 A 只剩「试题版A3」未被登记 → 被建成新 PID，且 orig==solution_src 自配对，
        #   答案全部落成「见详细解答 / 参考解答见第N题解析」占位。
        #   判据纯读、零阈值：orig 与 solution_src 指向同一文件、且【文件名本体】带版式标签
        #   （试题版/试卷版/学生版），说明该卷没有任何带答案的解析源，必须不进候选池。
        #   ⚠ 必须只看 basename：曾用整串 rel 路径匹配，命中父目录名「同步练习 教师版+学生版」
        #   而把 C264/C266/C267（教师版题答合一卷，orig==solution_src 但内含答案与解析）误挡，
        #   化学候选池 210→207 —— 全学科回归 B 组当场揭发，已改为只判文件名本体。
        #   题答合一的合法卷（「… 分层作业（含答案解析）.docx」「…（教师版）.docx」）不受影响。
        if sol and sol == orig and re.search(
                r"试题版|试卷版|学生版", os.path.basename(str(orig).replace("/", os.sep))):
            continue
        if it.get("q_est", 0) < 15:
            continue
        # 讲义型教辅文档前置分流门禁：避免误入正规考试卷池
        if is_handout_paper(workspace, it, root):
            continue
        key = os.path.normcase(os.path.normpath(orig.replace("/", os.sep)))
        if key in seen_orig:            # 语文9 曾有 32 个 PID 指向同一份源卷
            continue
        # ★ 2026-12-08 v2.0.3 R36：同源试卷版式变体去重（A3/A4 等）。
        #   已归档卷的 A4 版与候选卷的 A3 版只差版式标记，必须互相挡掉，
        #   否则会重复入库（批次 20261207/20261208 连续两次实证）。
        lkey = layout_variant_key(orig)
        if lkey and lkey in seen_layout:
            continue
        seen_orig.add(key)
        if lkey:
            seen_layout.add(lkey)
        pair_penalty = 0 if (sol and sol != orig) else 1
        out.append((pair_penalty, it.get("n_wmf", 0), -it.get("q_est", 0), pid))
    out.sort()
    return [x[3] for x in out[:limit]]


def qb_file(stage, pid):
    prefix = SCIENCE[stage][2] if stage in SCIENCE else CHINESE[stage][2]
    workspace = SCIENCE[stage][0] if stage in SCIENCE else CHINESE[stage][0]
    return os.path.join(BASE, workspace, "papers", "question_bank", "%s_%s.jsonl" % (prefix, pid))


def clean_paper(stage, pid):
    """重跑前清掉陈旧产物，避免上一轮被阻断的 jsonl 蒙混过关。

    2026-11-16：整目录 rmtree 会一次删掉上千个 media 文件，触发平台
    safeDeleteBulkThreshold(1000) 保护而中断整批。改为同盘原子改名挪走
    （零删除、同一结果：papers/<pid> 变干净），陈旧目录由维护脚本分批清理。
    """
    fp = qb_file(stage, pid)
    if os.path.exists(fp):
        os.remove(fp)
        try:
            from core.master_sync import sync_master_jsonl
            sync_master_jsonl(os.path.dirname(fp))
        except Exception as ex:
            print("[%s] clean_paper: master sync warning (%r)" % (stage, ex))
    workspace = SCIENCE[stage][0] if stage in SCIENCE else CHINESE[stage][0]
    d = os.path.join(BASE, workspace, "papers", pid)
    if os.path.isdir(d):
        stale_root = os.path.join(BASE, workspace, "_stale_papers")
        try:
            os.makedirs(stale_root, exist_ok=True)
            stamp = now().strftime("%Y%m%d_%H%M%S")
            for i in range(100):
                dst = os.path.join(stale_root, "%s_%s_%02d" % (pid, stamp, i))
                if not os.path.exists(dst):
                    os.replace(d, dst)
                    break
            else:
                raise OSError("no free stale slot")
        except OSError as ex:
            print("[%s] clean_paper: move-aside failed (%r); keep dir" % (stage, ex))


def jsonl_ok(stage, pid, recs, rescued=False):
    """rescued=True 表示落库闸门失败后已做逐题隔离并复检全绿。

    2026-11-17：旧口径把 make_jsonl 的一条阻断等同于整卷报废；现在允许
    quarantine_gate.py 剔除坏题后保留好题，但隔离步骤本身必须 rc=0，
    且被剔除的题绝不入库（台账在 scheduled-outputs/question-bank/quarantine）。
    """
    fp = qb_file(stage, pid)
    if not os.path.exists(fp):
        return False, "no jsonl"
    try:
        with open(fp, "r", encoding="utf-8") as f:
            rows = [x for x in f if x.strip()]
    except Exception as ex:
        return False, repr(ex)
    if not rows:
        return False, "empty jsonl"
    if not rescued and any(r.get("blocked") or not r.get("ok") for r in recs):
        return False, "gate step failed"
    return True, "%d rows%s" % (len(rows), " (quarantined)" if rescued else "")


def _run_gen_meta_new(batch, missing, tag="gen_meta_new"):
    """把 meta/<PID>_meta.json 合并进 meta_new.py（改脚本前先备份）。"""
    fp = os.path.join(BASE, "work_phys9_scan", "gen_meta_new.py")
    if not os.path.exists(fp) or not missing:
        return None
    with open(fp, "r", encoding="utf-8") as f:
        src = f.read()
    marker = "PIDS = PIDS + %s  # auto: daily_batch\n" % json.dumps(missing)
    if marker not in src and "\nfor pid in PIDS:" in src:
        shutil.copy2(fp, fp + ".bak_daily_" + batch)
        src = src.replace("\nfor pid in PIDS:", "\n" + marker + "\nfor pid in PIDS:", 1)
        with open(fp, "w", encoding="utf-8") as f:
            f.write(src)
    return run_step(batch, "物理", tag, ["gen_meta_new.py"],
                    os.path.join(BASE, "work_phys9_scan"), timeout=300)


def ensure_phys_meta(batch, pids):
    """物理专有：新卷缺 meta 时复用已验证的 gen_meta_new 流水线（改前先备份）。"""
    missing = [p for p in pids if not os.path.exists(
        os.path.join(BASE, "work_phys9_scan", "meta", "%s_meta.json" % p))]
    return _run_gen_meta_new(batch, missing)


def ensure_phys_meta_one(batch, pid):
    """单卷兜底：build_papers 产出 orig.txt 之后才能算 meta（gen_meta_auto 依赖它）。

    缺 meta/<PID>_meta.json 时先 gen_meta_auto 生成，再合并进 meta_new.py；
    若已存在 json 但未合入 meta_new.py 也一并合并，否则 make_html 会 KeyError 直接淘汰。
    """
    ws = os.path.join(BASE, "work_phys9_scan")
    fj = os.path.join(ws, "meta", "%s_meta.json" % pid)
    rebuilt_meta = False
    need_auto = not os.path.exists(fj)
    if not need_auto:
        try:
            old_m = json.load(open(fj, "r", encoding="utf-8"))
            if not (old_m.get("META") or {}):
                need_auto = True
        except Exception:
            need_auto = True
    if need_auto:
        fa = os.path.join(ws, "gen_meta_auto.py")
        if not os.path.exists(fa):
            return None
        r = run_step(batch, "物理", "%s_gen_meta_auto" % pid,
                     ["gen_meta_auto.py", pid], ws, timeout=300)
        if not r.get("ok") or not os.path.exists(fj):
            return r
        rebuilt_meta = True
    # 检查 pid 是否已经合并进 meta_new.py，避免孤立 meta 漏合并
    fn = os.path.join(ws, "meta_new.py")
    need_merge = rebuilt_meta
    if not need_merge and os.path.exists(fn):
        try:
            with open(fn, "r", encoding="utf-8", errors="ignore") as f:
                src = f.read()
                if ("'%s'" % pid not in src) and ('"%s"' % pid not in src):
                    need_merge = True
        except Exception:
            need_merge = True
    elif not os.path.exists(fn):
        need_merge = True
    if need_merge:
        return _run_gen_meta_new(batch, [pid], tag="%s_gen_meta_new" % pid)
    return None


def ensure_math_meta(batch, pids):
    """数学新卷 META 为空 dict 时 G3.3 会全题阻断，生成前按源卷章号补章级默认映射。

    知识点取自权威教材目录（topics.JSON_PATH），A 树节取 TopicDualMapper 的章首小节。
    这是「章节内合理」的启发式默认值，精细度需人工复核；无法判定章号的卷直接跳过。
    """
    ws = os.path.join(BASE, "work_math9_scan")
    fp = os.path.join(ws, "mapping.py")
    if not os.path.exists(fp):
        return []
    sys.path.insert(0, ws)
    try:
        import topics as T
        with open(T.JSON_PATH, "r", encoding="utf-8") as f:
            nodes = json.load(f)
    except Exception as ex:
        print("[数学] meta preload failed: %r" % ex)
        return []
    chap_ids = {}
    sec_ids = {}
    for ch in ("21", "22", "23", "24", "25"):
        ids = [n["id"] for n in nodes if str(n.get("id", "")).startswith("math_2013_9a" + ch)]
        if ids:
            chap_ids[ch] = (ids[0], ids[1:3] or ids[:1])
        for sc_n in range(1, 10):
            s_pref = "math_2013_9a%s_%02d" % (ch, sc_n)
            s_cands = [n["id"] for n in nodes if str(n.get("id", "")).startswith(s_pref)]
            if s_cands:
                sec_ids[(ch, str(sc_n))] = (s_cands[0], s_cands[1:3] or s_cands[:1])
    chap_sec = {}
    sec_node_map = {}
    try:
        sys.path.insert(0, BASE)
        from core.topic_dual_mapper import TopicDualMapper
        tn = TopicDualMapper("数学").model.textbook_nodes
        for ch in chap_ids:
            cand = sorted((k, str(v.get("title", ""))) for k, v in tn.items()
                          if v.get("level") == "section"
                          and str(v.get("title", "")).startswith(ch + "."))
            if cand:
                chap_sec[ch] = cand[0]
            for k, t in cand:
                m_sn = re.match(r"^\d{1,2}\.(\d{1,2})\b", t.strip())
                if m_sn:
                    sec_node_map[(ch, str(int(m_sn.group(1))))] = (k, t)
    except Exception as ex:
        print("[数学] A-tree preload failed (skip ATREE_OVERRIDE): %r" % ex)

    data = load_todo("work_math9_scan")
    by_pid = {x.get("id"): x for x in data.get("todo", [])}
    cn = {"二十一": "21", "二十二": "22", "二十三": "23", "二十四": "24", "二十五": "25"}
    with open(fp, "r", encoding="utf-8") as f:
        src = f.read()
    rows, done = [], []
    for pid in pids:
        it = by_pid.get(pid) or {}
        name = os.path.basename(str(it.get("orig") or ""))
        m_sec = re.search(r"(?<!\d)(2[1-5])\.(\d{1,2})(?!\d)", name)
        m = (re.search(r"(?<!\d)(2[1-5])[.．]", name)
             or re.search(r"(?<!\d)(2[1-5])\s", name))
        ch = m_sec.group(1) if m_sec else (m.group(1) if m else None)
        sec_no = str(int(m_sec.group(2))) if m_sec else None
        if not ch:
            m2 = re.search(r"第([二三四五六七八九十]+)章", name)
            ch = cn.get(m2.group(1)) if m2 else None
        if not ch or ch not in chap_ids or ('"%s"' % pid) in src:
            continue
        main, rel = sec_ids.get((ch, sec_no), chap_ids[ch]) if sec_no else chap_ids[ch]
        sec = sec_node_map.get((ch, sec_no)) if sec_no else chap_sec.get(ch)
        rows.append((pid, main, rel, sec[0] if sec else None,
                     (sec[1] if sec else "").replace('"', "'")))
        done.append(pid)
    if not rows:
        return []
    shutil.copy2(fp, fp + ".bak_daily_" + batch)
    block = ["\n# ===== auto: daily_batch %s · 章级启发式默认映射（精细度待人工复核）=====" % batch]
    for pid, main, rel, sec, title in rows:
        block.append("# auto:math_meta %s" % pid)
        block.append("META.setdefault(%s, {})" % json.dumps(pid))
        block.append("META[%s][\"_default\"] = (%s, %s, 3)" % (
            json.dumps(pid), json.dumps(main), json.dumps(rel)))
        if sec:
            block.append("ATREE_OVERRIDE[%s] = (%s, %s)" % (
                json.dumps(pid), json.dumps(sec), json.dumps(title)))
    with open(fp, "a", encoding="utf-8") as f:
        f.write("\n".join(block) + "\n")
    print("[数学] preloaded chapter-level META for %d candidates" % len(done))
    return done


def _norm_fname(path_str):
    """归一化文件名（去除所有空白并转小写），用于跨目录同名检索。"""
    base = os.path.basename(str(path_str or "").replace("/", os.sep))
    return re.sub(r"\s+", "", base).lower()


def _collect_subject_disk_names(subject, root):
    """懒加载学科网盘根目录下全部文件的归一化文件名集合。"""
    scan_root = os.path.join(r"D:\BaiduSyncdisk", subject)
    if not os.path.isdir(scan_root):
        scan_root = root if (root and os.path.isdir(root)) else ""
    names = set()
    if not scan_root:
        return names
    for _, _, files in os.walk(scan_root):
        for fn in files:
            names.add(re.sub(r"\s+", "", fn).lower())
    return names


def has_pending_todo(stage):
    """判断本学段 todolist 中是否还存在可处理的待入库源卷。

    若待办项的源卷实体不存在且在学科网盘全盘同名检索为空，则视为源卷已移除，
    不阻断为 FAILED，返回 False 交由上层计入 SKIPPED_EMPTY。

    ★ 2026-12-08 记录（批次 20261208 语文8，**未改动判定语义**）：
      现象：语文8 Prepare 报 `=> FAILED pids=` rc=3，而 replenish 日志是
            「所有未处理文件内容指纹或题目已在历史题库中存在，无可用新试题」。
      实测：待办 213 条中，未归档且实体存在者仅 3 类——
            · CH062 的 orig 与已归档 CH109 路径完全相同；
            · CH055(A3) 与已归档 CH102(A4) 同源（仅差版式标记）；
            · CH197/CH193/CH018 已被本批 used_pids 消费；
            · 另有 CH223 q_est=8 低于 pick_pids 的 q_est>=15 门槛。
      结论：pick_pids 返回 [] 是**判据正确**的结果（确实没有可出的新卷）。
      但「本段本批 0 出题」究竟是「无源卷」还是「有卷但不合格」属互斥业务语义：
      前者应为 SKIPPED_EMPTY，后者应为 FAILED 并如实暴露。
      按 §0.3 闸门不放水 / 严禁假绿，在语义明确前**保持原判定（FAILED）**，
      由汇报如实说明原因，不以「改状态」换取绿灯。
    """
    if stage in SCIENCE:
        workspace, subject = SCIENCE[stage][0], SCIENCE[stage][1]
    else:
        workspace, subject = CHINESE[stage][0], "语文"
    try:
        data = load_todo(workspace)
    except Exception:
        return False
    root = norm_root(data.get("root", ""))
    disk_names = None
    missing_count = 0
    for it in data.get("todo", []):
        if it.get("status") in _BAD_STATUS or is_answer_card(it):
            continue
        if it.get("read_error") or it.get("has_answer") is False:
            continue
        orig = it.get("orig")
        if not orig:
            continue
        if _exists(root, orig):
            return True
        if disk_names is None:
            disk_names = _collect_subject_disk_names(subject, root)
        if _norm_fname(orig) in disk_names:
            print("[%s] 待办 %s 原路径断链但网盘全盘同名存在: %s"
                  % (stage, it.get("id") or "?", os.path.basename(str(orig))))
            return True
        missing_count += 1
    if missing_count > 0:
        print("[%s] 遗留 %d 条待办源卷实体不存在且全盘同名检索为空，计入 SKIPPED_EMPTY"
              % (stage, missing_count))
    return False


QUARANTINE_SCRIPT = os.path.join(BASE, "scripts", "quarantine_gate.py")
CN_GRADE = {"9": "九年级", "8": "八年级", "7": "七年级", "高一": "高一", "高二": "高二", "高三": "高三"}


def try_quarantine(batch, stage, pid, subject, grade, min_rows=5):
    """落库闸门整卷阻断后的逐题检疫：剔除坏题、保留好题、复检全绿才放行。"""
    fp = qb_file(stage, pid)
    if not os.path.exists(fp) or not os.path.isfile(QUARANTINE_SCRIPT):
        return None
    r = run_step(batch, stage, "%s_quarantine" % pid,
                 [QUARANTINE_SCRIPT, "--file", fp, "--subject", subject,
                  "--grade", grade, "--batch", batch, "--min-rows", str(min_rows)],
                 BASE, timeout=300)
    r["rescued"] = bool(r.get("ok")) and "QUARANTINE_OK" in (r.get("tail") or "")
    return r


def generate(stage, batch, st, explicit_papers=None):
    """生成 5 套（或 explicit_papers 显式卷号）；不合格的卷逐个淘汰并补位，绝不把被阻断的陈旧 jsonl 带下去。

    2026-11-17：新增逐题检疫兜底。make_jsonl / 语文 runner 的整卷阻断不再直接
    判死，先由 quarantine_gate.py 剔除命中闸门的题，剩余题复检全绿且够数即收下。
    """
    recs = []
    accepted, rejected = [], []
    exp_list = [p.strip().upper() for p in (explicit_papers or []) if p and p.strip()]
    target_n = len(exp_list) if exp_list else 5
    if stage in SCIENCE:
        workspace, subject, _, grade, _ = SCIENCE[stage]
        rep_subject = stage
        cwd = os.path.join(BASE, workspace)
        if exp_list:
            pool = list(dict.fromkeys(exp_list))
        else:
            pool = pick_pids(stage, st, limit=60)
            if len(pool) < 5:
                r_rep = run_step(batch, stage, "replenish_on_demand",
                                 ["scripts/auto_replenish_todo.py", "--subject", rep_subject, "--force"],
                                 BASE, timeout=300)
                recs.append(r_rep)
                pool = pick_pids(stage, st, limit=60)
        # 元数据必须在 make_jsonl 之前落地，否则物理/数学新卷会被 G3.3 全题阻断
        if stage == "物理":
            # 2026-11-18：物理对齐数学段，补齐全部候选卷，防止后半段新卷缺少 meta 导致 G3.3/KeyError 淘汰
            ensure_phys_meta(batch, pool)
        if stage == "数学":
            # 2026-11-17：原先只给 pool[:20] 补章级映射，候选池后半段卷会因
            # META 缺失被 G3.3 全题阻断（整卷报废）。补齐全部候选卷，成本仅
            # 往 mapping.py 追加若干 setdefault，且脚本自带按 pid 去重。
            ensure_math_meta(batch, pool)
        ws_data = load_todo(workspace)
        ws_root = norm_root(ws_data.get("root", ""))
        todo_by_pid = {x.get("id"): x for x in ws_data.get("todo", [])}
        for pid in pool:
            if len(accepted) >= target_n:
                break
            clean_paper(stage, pid)
            # 答题卡/答题纸优先分流：只含答题格、无题干，先于讲义型判定
            if is_answer_card(todo_by_pid.get(pid, {})):
                print("[%s] divert %s: 答题卡/答题纸文档已前置分流（无题干，不可切题）"
                      % (stage, pid))
                rejected.append(pid)
                continue
            # 门禁兜底：手动指定或补位传入讲义卷时直接分流拦截
            if is_handout_paper(workspace, todo_by_pid.get(pid, {}), ws_root):
                print("[%s] divert %s: 讲义型文档已前置分流（非标准考试卷）" % (stage, pid))
                rejected.append(pid)
                continue
            local = []
            rescued = False
            for script in ("build_papers.py", "make_html.py", "make_jsonl.py"):
                r = run_step(batch, stage, "%s_%s" % (pid, script.split(".")[0]),
                             [script, pid], cwd)
                local.append(r)
                recs.append(r)
                if not r.get("ok") or r.get("blocked"):
                    if script == "make_jsonl.py":
                        qr = try_quarantine(batch, stage, pid, rep_subject, grade)
                        if qr is not None:
                            local.append(qr)
                            recs.append(qr)
                            rescued = bool(qr.get("rescued"))
                    break
                # 物理：meta 必须在 build_papers（产出 orig.txt）之后、make_html 之前落地，
                # 否则 mapping.py 的 META 缺该卷，make_html 直接 KeyError 整卷淘汰。
                if stage == "物理" and script == "build_papers.py":
                    rm = ensure_phys_meta_one(batch, pid)
                    if rm is not None:
                        local.append(rm)
                        recs.append(rm)
                        if not rm.get("ok") or rm.get("blocked"):
                            break
                    # 固化主干保位：确保 solution_inline.txt 存在（防公式图缺失）
                    sinline = os.path.join(cwd, "papers", pid, "solution_inline.txt")
                    if not os.path.exists(sinline):
                        sb = run_step(batch, "物理", "%s_build_sol_inline" % pid,
                                      ["build_sol_inline.py", pid], cwd, timeout=120)
                        local.append(sb)
                        recs.append(sb)
            ok, why = jsonl_ok(stage, pid, local, rescued=rescued)
            if ok:
                accepted.append(pid)
            else:
                rejected.append(pid)
                clean_paper(stage, pid)
                print("[%s] reject %s: %s" % (stage, pid, why))
    else:
        grade_code = CHINESE[stage][1]
        grade = CHINESE[stage][4] if len(CHINESE[stage]) > 4 else CN_GRADE[grade_code]
        chn_ws = CHINESE[stage][0]
        chn_data = load_todo(chn_ws)
        chn_root = norm_root(chn_data.get("root", ""))
        chn_todo_map = {x.get("id"): x for x in chn_data.get("todo", [])}
        if exp_list:
            pool = list(dict.fromkeys(exp_list))
        else:
            pool = pick_pids(stage, st, limit=30)
            if len(pool) < 5:
                r_rep = run_step(batch, stage, "replenish_on_demand",
                                 ["scripts/auto_replenish_todo.py", "--subject", CHINESE[stage][3], "--force"],
                                 BASE, timeout=300)
                recs.append(r_rep)
                pool = pick_pids(stage, st, limit=30)
        # 语文也逐卷切，失败卷单独淘汰补位；不一次切十几套污染 question_bank
        for pid in pool:
            if len(accepted) >= target_n:
                break
            clean_paper(stage, pid)
            if is_answer_card(chn_todo_map.get(pid, {})):
                print("[%s] divert %s: 答题卡/答题纸文档已前置分流" % (stage, pid))
                rejected.append(pid)
                continue
            if is_handout_paper(chn_ws, chn_todo_map.get(pid, {}), chn_root):
                print("[%s] divert %s: 讲义型文档已前置分流" % (stage, pid))
                rejected.append(pid)
                continue
            r = run_step(batch, stage, "%s_generate" % pid,
                         ["scripts/chinese_pipeline_runner.py", "--grade", grade_code,
                          "--papers", pid], BASE, timeout=600)
            recs.append(r)
            local = [r]
            rescued = False
            if not r.get("ok") or r.get("blocked"):
                qr = try_quarantine(batch, stage, pid, CHINESE[stage][3], grade,
                                    min_rows=3)
                if qr is not None:
                    local.append(qr)
                    recs.append(qr)
                    rescued = bool(qr.get("rescued"))
            ok, why = jsonl_ok(stage, pid, local, rescued=rescued)
            if ok:
                accepted.append(pid)
            else:
                rejected.append(pid)
                clean_paper(stage, pid)
                print("[%s] reject %s: %s" % (stage, pid, why))
    return accepted, rejected, recs


def _mark_unhandled_failure(batch, stage, ex):
    """未捕获异常兜底：把 RUNNING 落为 FAILED，绝不留残态卡住后续段。

    2026-11-18：同时补渲染预览 HTML。铁律「所有题库生成任务都必须有最终 HTML 预览」，
    异常路径若跳过渲染，该段就永久缺失交付物（20261116 全 6 段、20261117 化学等
    正是因为只在 _finish 里渲染而漏掉）。
    """
    print("[%s] !! unhandled exception: %r" % (stage, ex), flush=True)
    try:
        st = load_state(batch)
        ent = st["stages"].get(stage) or {}
        if ent.get("status") == "RUNNING":
            ent["status"] = "FAILED"
            ent["error"] = "unhandled exception: %r" % (ex,)
            ent["finished_at"] = now().isoformat(timespec="seconds")
            st["stages"][stage] = ent          # 保留已落盘前的 steps，不清空
            _save(batch, st)
            # 预览必须产出：失败段同样要有 HTML（只读渲染，失败不阻断）
            try:
                ent["preview_html"] = _render_preview(batch, stage)
                st = load_state(batch)
                st["stages"][stage] = ent
                _save(batch, st)
            except Exception as ex3:
                print("[%s] preview render on failure also failed (non-blocking): %r"
                      % (stage, ex3), flush=True)
    except Exception as ex2:
        print("[%s] state cleanup failed (non-blocking): %r" % (stage, ex2), flush=True)


def run_stage(stage, batch, force=False, explicit_papers=None, phase="all"):
    """外层：段级互斥 + 异常兜底 + 锁释放 + 预览终检；单段失败不阻断后续段。

    2026-11-18：锁释放后统一做一次「预览存在性终检」。任何提前 return / 异常路径
    只要没产出 preview_html，就在此处补渲染，确保每个跑过的段都必有 HTML 交付物。
    """
    lp = _segment_lock(batch)
    if lp is None:
        print("[%s] WARN: segment lock wait timeout (%ss); continue without cross-stage mutex"
              % (stage, SEGMENT_LOCK_WAIT), flush=True)
    try:
        return _run_stage(stage, batch, force, explicit_papers=explicit_papers, phase=phase)
    except Exception as ex:
        _mark_unhandled_failure(batch, stage, ex)
        return 9
    finally:
        _segment_unlock(lp)
        _ensure_preview(batch, stage)


def _preview_path(batch, stage):
    """预览 HTML 的约定落盘路径（与 render_batch_preview.py 同口径，外置目录）。"""
    return os.path.join(PREVIEW_OUT_DIR, "%s_%s_preview.html" % (batch, stage))


def _preview_ok(path):
    return bool(path) and os.path.isfile(path) and os.path.getsize(path) > 0


def _ensure_preview(batch, stage):
    """段级预览存在性终检：本段预览缺失或 0 字节则补渲染。"""
    try:
        st = load_state(batch)
        ent = st["stages"].get(stage) or {}
        if not ent or ent.get("status") in ("AWAITING_AGENT_QC", "SKIPPED_EMPTY"):
            return
        if _preview_ok(ent.get("preview_html")) or _preview_ok(_preview_path(batch, stage)):
            return
        if not os.path.exists(PREVIEW_SCRIPT):
            return
        print("[%s] preview missing after run; rendering now..." % stage, flush=True)
        path = _render_preview(batch, stage)
        if path:
            print("[%s] preview backfilled -> %s" % (stage, path), flush=True)
    except Exception as ex:
        print("[%s] preview existence check failed (non-blocking): %r" % (stage, ex), flush=True)


def _run_stage(stage, batch, force=False, explicit_papers=None, phase="all"):
    """单段自闭环：选卷 → 闸门/抽检 → 归集 → R2+Turso 入库 → 本段门禁。"""
    st = load_state(batch)
    cur = st["stages"].get(stage, {})
    if cur.get("status") == "DONE" and not force:
        print("[%s] already DONE, skip (use --force to rerun)" % stage)
        return 0

    is_chinese = stage in CHINESE
    subject = "语文" if is_chinese else SCIENCE[stage][1]
    qc_subject = stage if stage in SCIENCE else CHINESE[stage][3]
    workspace = CHINESE[stage][0] if is_chinese else SCIENCE[stage][0]
    collect_grade = CHINESE[stage][1] if is_chinese else SCIENCE[stage][4]
    provider = (os.environ.get("AI_QC_PROVIDER") or "agent_session").strip().lower()

    if phase == "finalize":
        pids = explicit_papers or list(cur.get("pids") or [])
        if not pids:
            print("[%s] finalize 失败：state 中缺少待审卷号（请先运行 --phase prepare 或传入 --papers）" % stage)
            return 3
        ent = dict(cur)
        # 2026-11-27 修复：上一轮（如首轮 agent-apply 未覆盖全量）遗留的 error 会随
        # dict(cur) 一路带到本轮成功终态，导致 state.status=DONE 却仍挂着
        # 「qc_guard apply failed」，并原样渲染进预览页与 --status（假失败）。
        # 进入新一轮即清除历史错误，仅本轮真实失败时才重新写入。
        ent.pop("error", None)
        ent["status"] = "RUNNING"
        ent["pids"] = pids
        all_recs = list(cur.get("steps") or [])
        st["stages"][stage] = ent
        _save(batch, st)
        r = run_step(batch, stage, "qc_apply",
                     ["scripts/scheduled_qc_guard.py", "--subject", qc_subject,
                      "--papers", ",".join(pids), "--sample-rate", "1.0",
                      "--batch", batch, "--mode", "agent-apply"], BASE, timeout=3600)
        all_recs.append(r)
        if not r.get("ok"):
            ent["status"] = "TIMEOUT" if r.get("timeout") else "BLOCKED_QC"
            ent["error"] = "qc_guard apply failed; subject frozen, no collect/push"
            _finish(batch, stage, ent, all_recs)
            return 4
    else:
        ent = {"status": "RUNNING", "pids": [], "rejected": [], "steps": [],
               "started_at": now().isoformat(timespec="seconds")}
        if stage == "数学":
            ent["note"] = "章级启发式默认 META（按源卷章号），精细度待人工复核"
        st["stages"][stage] = ent
        _save(batch, st)

        all_recs = []
        if stage == "物理" and not explicit_papers:
            r = run_step(batch, stage, "replenish",
                         ["scripts/auto_replenish_todo.py", "--subject", "ALL", "--threshold", "0"],
                         BASE, timeout=600)
            all_recs.append(r)

        pids, rejected, gen_recs = generate(stage, batch, st, explicit_papers=explicit_papers)
        all_recs.extend(gen_recs)
        ent["pids"], ent["rejected"] = pids, rejected
        target_n = len(explicit_papers) if explicit_papers else 5
        ent["target_papers"] = target_n
        ent["partial"] = 0 < len(pids) < target_n
        if len(pids) < 1:
            if not explicit_papers and not rejected and not has_pending_todo(stage):
                ent["status"] = "SKIPPED_EMPTY"
                ent["note"] = "暂无该学段待处理源卷，自动跳过"
                ent["steps"] = [{k: v for k, v in rec.items() if k != "cmd"} for rec in all_recs]
                ent["finished_at"] = now().isoformat(timespec="seconds")
                st = load_state(batch)
                st["stages"][stage] = ent
                _save(batch, st)
                print("[%s] => SKIPPED_EMPTY (暂无该学段待处理源卷)" % stage)
                return 0
            ent["status"] = "TIMEOUT" if any(r.get("timeout") for r in gen_recs) else "FAILED"
            ent["error"] = "only %d/%d papers passed generation gate" % (len(pids), target_n)
            _finish(batch, stage, ent, all_recs)
            return 3

        if phase == "prepare" or provider in ("", "agent_session", "session", "workbuddy_session"):
            r = run_step(batch, stage, "qc_export",
                         ["scripts/scheduled_qc_guard.py", "--subject", qc_subject,
                          "--papers", ",".join(pids), "--sample-rate", "1.0",
                          "--batch", batch, "--mode", "agent-export"], BASE, timeout=600)
            all_recs.append(r)
            if r.get("rc") == 10:
                ent["status"] = "AWAITING_AGENT_QC"
                ent["steps"] = [{k: v for k, v in rec.items() if k != "cmd"} for rec in all_recs]
                ent["updated_at"] = now().isoformat(timespec="seconds")
                st = load_state(batch)
                st["stages"][stage] = ent
                _save(batch, st)
                print("[%s] => AWAITING_AGENT_QC  pids=%s  log=%s" % (stage, ",".join(pids), r.get("log", "")))
                return 10
            ent["status"] = "TIMEOUT" if r.get("timeout") else "BLOCKED_QC"
            ent["error"] = "qc_guard export failed (rc=%s)" % r.get("rc")
            _finish(batch, stage, ent, all_recs)
            return 4

        r = run_step(batch, stage, "qc",
                     ["scripts/scheduled_qc_guard.py", "--subject", qc_subject,
                      "--papers", ",".join(pids), "--sample-rate", "1.0",
                      "--batch", batch], BASE, timeout=3600)
        all_recs.append(r)
        if not r.get("ok"):
            ent["status"] = "TIMEOUT" if r.get("timeout") else "BLOCKED_QC"
            ent["error"] = "qc_guard failed; subject frozen, no collect/push"
            _finish(batch, stage, ent, all_recs)
            return 4

    # 若 qc 期间因 AI 淘汰导致单卷 0 留存退场，过滤掉 retired_papers，仅归集/上传剩余合格卷
    retired_pids = set()
    qc_latest = os.path.join(BASE, "_tmp_qc_guard", qc_subject, "latest.json")
    if os.path.isfile(qc_latest):
        try:
            qrep = json.load(open(qc_latest, encoding="utf-8"))
            retired_pids = {str(p).upper() for p in (qrep.get("retired_papers") or []) if p}
        except Exception:
            retired_pids = set()
    if retired_pids:
        pids = [p for p in pids if str(p).upper() not in retired_pids]
        ent["retired_pids"] = sorted(retired_pids)
        ent["pids"] = pids
        if not pids:
            ent["status"] = "BLOCKED_QC"
            ent["error"] = "all papers retired after 100% AI QC"
            _finish(batch, stage, ent, all_recs)
            return 4

    argv = [
        "scripts/collect_to_hub.py",
        "--subject", subject,
        "--papers", ",".join(pids),
        "--grade", collect_grade,
        "--source-dir", os.path.join(BASE, workspace),
    ]
    r = run_step(batch, stage, "collect", argv, BASE)
    all_recs.append(r)
    if not r.get("ok"):
        ent["status"] = "TIMEOUT" if r.get("timeout") else "FAILED"
        ent["error"] = "collect failed"
        _finish(batch, stage, ent, all_recs)
        return 5

    # 所有段（含语文三档）在本段内独立完成 R2+Turso 入库与本段门禁。
    # 语文档：scheduled_qc_guard.py 在本段 qc 时已自动聚合出
    # _tmp_qc_guard/语文/latest.json；段级互斥锁保证它不会被其它段覆盖。
    for name, av, to in (
        ("push", ["scripts/push_turso_hub.py", "--subject", subject, "--execute"], 1800),
        ("gate", ["scripts/verify_exam_pipeline_gate.py", "--subject", subject, "--qc-subject", qc_subject], 900),
    ):
        r = run_step(batch, stage, name, av, BASE, timeout=to)
        all_recs.append(r)
        if not r.get("ok"):
            ent["status"] = "TIMEOUT" if r.get("timeout") else "FAILED"
            ent["error"] = "%s failed%s" % (name, " (timeout)" if r.get("timeout") else "")
            _finish(batch, stage, ent, all_recs)
            return 6

    ent["status"] = "DONE"
    # 成功终态不得残留任何历史 error（否则预览页/--status 会把已入库的段报成未通过）
    ent.pop("error", None)
    ent["note"] = (str(ent.get("note") or "") +
                   " | self-contained: generate→qc→collect→push→gate（无跨段依赖）").strip(" |")
    _finish(batch, stage, ent, all_recs)
    return 0


def _render_preview(batch, stage):
    """段收尾硬交付物：本地预览 HTML。只读渲染，失败不阻断、不改变段状态。"""
    if not os.path.exists(PREVIEW_SCRIPT):
        print("[%s] WARN: preview script missing: %s" % (stage, PREVIEW_SCRIPT), flush=True)
        return ""
    try:
        r = subprocess.run(
            [PY, PREVIEW_SCRIPT, "--batch", batch, "--stage", stage,
             "--state-dir", STATE_DIR],
            cwd=BASE, env=env_for(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", timeout=180,
        )
        out = r.stdout or ""
        m = re.search(r"PREVIEW_HTML=(.+)", out)
        path = m.group(1).strip() if m else ""
        if r.returncode == 0 and path and os.path.exists(path):
            return path
        print("[%s] WARN: preview render rc=%s %s" % (
            stage, r.returncode, out.strip().splitlines()[-1][:180] if out.strip() else ""),
            flush=True)
    except Exception as ex:
        print("[%s] WARN: preview render skipped: %r" % (stage, ex), flush=True)
    return ""


def _finish(batch, stage, ent, recs):
    ent["steps"] = [{k: v for k, v in r.items() if k != "cmd"} for r in recs]
    ent["finished_at"] = now().isoformat(timespec="seconds")
    # 先落盘完整终态，预览脚本直接读 state（此时 status/pids/steps 已齐全）
    st = load_state(batch)
    st["stages"][stage] = ent
    _save(batch, st)
    ent["preview_html"] = _render_preview(batch, stage)
    # 重新读一次，避免覆盖并发段在这期间写入的状态
    st = load_state(batch)
    st["stages"][stage] = ent
    _save(batch, st)
    print("[%s] => %s  pids=%s  preview=%s" % (
        stage, ent["status"], ",".join(ent.get("pids") or []),
        ent["preview_html"] or "MISSING"))


def show_status(batch):
    p = state_path(batch)
    if not os.path.exists(p):
        print("no state for batch %s" % batch)
        return
    st = load_state(batch)
    print("batch=%s deadline=%s updated=%s" % (batch, st["deadline"], st["updated_at"]))
    for s in STAGES:
        e = st["stages"].get(s) or {}
        print("  %-6s %-12s pids=%s %s" % (
            s, e.get("status", "MISSING"), ",".join(e.get("pids") or []) or "-",
            (e.get("error") or "")[:70]))
        if e.get("preview_html"):
            print("           preview=%s" % e["preview_html"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", choices=STAGES, help="执行单个学科段（完整跑完 push + gate）")
    ap.add_argument("--resume", action="store_true",
                    help="逐段重跑非 DONE 段（每段仍完整跑完 push + gate）")
    ap.add_argument("--only", choices=STAGES, help="配合 --resume 只补一个段")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--date", default="", help="批次号 YYYYMMDD，默认自动推断")
    ap.add_argument("--papers", default="", help="可选：逗号分隔显式卷号列表，仅配合 --run 执行指定卷")
    ap.add_argument("--phase", choices=["all", "prepare", "finalize"], default="all",
                    help="执行阶段：prepare 选卷切题并导出会话待审包 / finalize 消费会话评审并入库")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    batch = a.date or batch_id()
    explicit_papers = [p.strip().upper() for p in a.papers.split(",") if p.strip()] if a.papers else None

    if a.status:
        show_status(batch)
        return 0
    if a.run:
        return run_stage(a.run, batch, a.force, explicit_papers=explicit_papers, phase=a.phase)
    if a.resume:
        st = load_state(batch)
        for s in STAGES:
            if a.only and s != a.only:
                continue
            if (st["stages"].get(s) or {}).get("status") == "DONE":
                continue
            run_stage(s, batch, force=True, phase=a.phase)
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())


# ============================================================================
# CHANGELOG
# ============================================================================
# 1.7.0  2026-11-24
#   - 新增 is_answer_card()：识别「答题卡/答题纸/答题卷」类作答载体文档。
#     批次 20261124 化学段 C253 实证——其 orig 指向《…（答题卡）.docx》，
#     台账 is_answer_card 却为 false（全池扫描 1922 条共 17 条同类漏标），
#     导致该卷只切出 3 题、题号 Q1→Q11→Q14 触发 G8 断号，检疫后剩 1 题
#     被整卷淘汰，白占候选名额并白跑一遍 AI 全量质检。
#     判据：台账字段 is_answer_card=true **或** 源文件名命中 answer-card 特征。
#   - 三条入口全部加拦截：pick_pids（选卷）/ 理科生成 / 语文生成，
#     防止手动 --papers 或补位绕过。纯判定，不写文件、不改任何题目。
# 1.3.0  2026-11-18
#   - 清理死变量：run_stage() 内 `rc = 9` 赋值后从未使用（异常路径已 return 9）。
#   - 预览存在性判据加固（铁律 §0.5「所有生成试题都要有预览 HTML」）：
#       * 新增 _preview_path() / _preview_ok()：统一「外置目录 + 批次_段_preview.html」
#         的存在性判据，不再只信 state.preview_html 字段（字段丢失会误判缺失）。
#       * _ensure_preview() 改为「state 路径 OR 约定路径」双认。
#       * 新增常量 PREVIEW_OUT_DIR（读 QUESTION_BANK_PREVIEW_ROOT，默认外置目录）。
#   - 已回退：v1.3.0 中途曾加过 _ensure_all_previews()（段收尾整批补齐 6 段 + 总览），
#     但 SOP §0.5 铁律明令「cron 层严禁整批渲染」——物理/化学/数学/语文是同批次
#     独立定时任务，整批渲染会跨任务覆盖他人交付物。故删除整批逻辑，只补本段。
#     数学段总览死链的处置归口在「跑该段的定时任务」或人工补渲染，不在本段。
#   - 仍然只渲染 HTML，绝不回写 state（避免并发学段 read-modify-write 互相覆盖）。
# ============================================================================

