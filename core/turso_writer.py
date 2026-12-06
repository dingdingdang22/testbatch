"""
core/turso_writer.py — 题目库唯一读写入口（直连 Turso exam-db-dofee）

=============================================================================
根治「双入口重复」：所有写题/读题操作统一收敛到本模块（单一底层连接）。
废弃的 D1Client（走 Pages Function / 已废弃库 A）不再被任何活跃代码使用。

连接方式：libSQL HTTP API v2 pipeline（D1 兼容的 requests 格式，已验证可用）。
    POST {TURSO_DATABASE_URL->https}//v2/pipeline
    body = {"requests": [{"type": "execute", "stmt": {"sql": ..., "params": [...]}}]}
    Authorization: Bearer TURSO_AUTH_TOKEN

接口设计：与 D1Client 同名同参，便于 bank_manager 等直接替换底层 client。
题目 id 的确定性由调用方负责（docx 用 basename+题号，命题用 content md5）。
"""
import os
import json
import hashlib
import time
import urllib.request
import urllib.error

try:
    from core.subject_norm import CANONICAL_SUBJECTS, is_canonical_subject
except ImportError:
    from subject_norm import CANONICAL_SUBJECTS, is_canonical_subject

# 安全加载 .env（从当前工程根目录读取 .env）
_CANDIDATE_ENVS = [
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
]
for _env in _CANDIDATE_ENVS:
    if os.path.exists(_env):
        try:
            import dotenv
            dotenv.load_dotenv(_env)
        except ImportError:
            with open(_env, "r", encoding="utf-8") as _f:
                for _line in _f:
                    _line = _line.strip()
                    if not _line or _line.startswith("#") or "=" not in _line:
                        continue
                    _k, _v = _line.split("=", 1)
                    os.environ.setdefault(_k.strip(), _v.strip().strip("\"'"))

TURSO_URL = os.getenv("TURSO_DATABASE_URL", "")
TURSO_TOKEN = os.getenv("TURSO_AUTH_TOKEN", "")


def _host():
    u = TURSO_URL
    if u.startswith("libsql://"):
        u = "https://" + u[len("libsql://"):]
    return u.rstrip("/")


def _exec(sql, params=None, fetch=True):
    """执行单条 SQL（根路径 + statements 格式，带重试）。
    fetch=True 返回 rows(list[dict])；否则返回 changes(int)。"""
    if not TURSO_URL or not TURSO_TOKEN:
        raise RuntimeError("缺少 Turso 配置 (TURSO_DATABASE_URL / TURSO_AUTH_TOKEN)")
    body = {"statements": [{"q": sql, "params": params or []}]}
    
    data = None
    last_err = None
    for attempt in range(5):
        try:
            req = urllib.request.Request(
                _host(),
                data=json.dumps(body).encode(),
                headers={
                    "Authorization": f"Bearer {TURSO_TOKEN}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.load(r)
            break
        except Exception as e:
            last_err = e
            if attempt < 4:
                time.sleep(1.5 * (attempt + 1))
            else:
                raise RuntimeError(f"Turso 请求失败 (5次重试): {last_err}")
                
    item = data[0]
    if item.get("error"):
        raise RuntimeError("Turso 执行失败: " + str(item["error"]))
    if not fetch:
        return (item.get("meta") or {}).get("changes", (item.get("results") or {}).get("rows_written", 0))
    result = item.get("results", {})
    cols = result.get("columns", [])
    rows = [dict(zip(cols, raw)) for raw in result.get("rows", [])]
    return rows


# ──────────────────────────────────────────────────────
# 写操作
# ──────────────────────────────────────────────────────
# 2026-10-14 字段契约修复（详见《双树映射字段补全验证报告_20261014.md》）：
# 原实现为 10 列 INSERT OR REPLACE，未列出的 13 列会被重置为 DDL 默认值，
# 导致 topic_names / textbook_node_id / chapter_path / mapping_source /
# mapping_score / version / usage_count 在重推时被静默打回原始态。
# 现改为 18 列 INSERT ... ON CONFLICT(id) DO UPDATE：
#   · 主数据列（subject/grade/domain/q_type/difficulty/content/solution/
#     topic_ids/quality_score/status）：excluded 覆盖，与旧行为一致；
#   · topic_names / topic_ids：空值（NULL/''/'[]'）不覆盖线上非空值（防呆）；
#   · textbook_node_id / chapter_path / mapping_source / mapping_score /
#     version / created_by：q 未提供（None）时保留线上值，回传脚本写入的
#     映射结果不会被后续重推抹掉；
#   · created_at / usage_count / audited_by / audited_at：任何推送都不触碰
#     （created_at 仅新行取 datetime('now')，usage_count 由 record_usage
#     单独累加，audited_* 由人工审计流程填写）；
#   · updated_at：冲突时刷新为 datetime('now')。
# 参数用 ?NNN 显式编号，同一参数可在 INSERT 与 DO UPDATE 中重复引用，
# 保证「未提供」信号（None）不在 INSERT 侧被 COALESCE 吃掉。
_COLS_18 = (
    "id, subject, grade, domain, q_type, difficulty, content, solution, "
    "topic_ids, quality_score, topic_names, status, version, created_by, "
    "textbook_node_id, chapter_path, mapping_source, mapping_score, created_at, updated_at"
)

_SQL_UPSERT = (
    "INSERT INTO questions (" + _COLS_18 + ") "
    "VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, "
    "COALESCE(?11, '[]'), COALESCE(?12, 'published'), COALESCE(?13, 1), "
    "COALESCE(?14, 'plugin'), ?15, ?16, COALESCE(?17, 'plugin_raw'), "
    "COALESCE(?18, 0.0), COALESCE(?19, CURRENT_TIMESTAMP), CURRENT_TIMESTAMP) "
    "ON CONFLICT(id) DO UPDATE SET "
    "subject = excluded.subject, "
    "grade = excluded.grade, "
    "domain = excluded.domain, "
    "q_type = excluded.q_type, "
    "difficulty = excluded.difficulty, "
    # 路径防倒退防呆：若传入为未替换的本地相对路径(media/、media_sol/、media_sol_hd/)，而线上已存在CDN绝对路径(https://)，坚决不覆盖
    "content = CASE WHEN (excluded.content LIKE '%media/%' OR excluded.content LIKE '%media_sol/%' OR excluded.content LIKE '%media_sol_hd/%') "
    "AND (questions.content LIKE '%https://%') THEN questions.content ELSE excluded.content END, "
    "solution = CASE WHEN (excluded.solution LIKE '%media/%' OR excluded.solution LIKE '%media_sol/%' OR excluded.solution LIKE '%media_sol_hd/%') "
    "AND (questions.solution LIKE '%https://%') THEN questions.solution ELSE excluded.solution END, "
    "quality_score = excluded.quality_score, "
    "status = COALESCE(?12, questions.status), "
    # 空 topic_ids / topic_names 不清空线上已有挂载（防呆）
    "topic_ids = CASE WHEN (?9 IS NULL OR ?9 = '' OR ?9 = '[]') "
    "AND (questions.topic_ids IS NOT NULL AND questions.topic_ids <> '' "
    "AND questions.topic_ids <> '[]') THEN questions.topic_ids "
    "ELSE COALESCE(?9, '[]') END, "
    "topic_names = CASE WHEN (?11 IS NULL OR ?11 = '' OR ?11 = '[]') "
    "AND (questions.topic_names IS NOT NULL AND questions.topic_names <> '' "
    "AND questions.topic_names <> '[]') THEN questions.topic_names "
    "ELSE COALESCE(?11, '[]') END, "
    # 映射四字段 + version/created_by：未提供则保留线上值（防重置）
    "version = COALESCE(?13, questions.version), "
    "created_by = COALESCE(?14, questions.created_by), "
    "textbook_node_id = COALESCE(?15, questions.textbook_node_id), "
    "chapter_path = COALESCE(?16, questions.chapter_path), "
    "mapping_source = COALESCE(?17, questions.mapping_source), "
    "mapping_score = COALESCE(?18, questions.mapping_score), "
    # created_at / usage_count / audited_by / audited_at 不在 SET 列表，原样保留
    # 遵循 SQLite 标准规范存储 UTC 时间 (CURRENT_TIMESTAMP)，由展示层统一格式化为北京时间
    "updated_at = CURRENT_TIMESTAMP"
)


def _to_row(q):
    """构造 upsert 参数（18 个，与 _SQL_UPSERT 的 ?1..?18 一一对应）。

    可选字段未提供时返回 None，由 SQL 侧 COALESCE 保留线上原值；
    topic_names / topic_ids 为空 list 时序列化为 '[]'，触发防呆分支。
    """
    content = q.get("content", {})
    solution = q.get("solution", {})
    topic_ids = q.get("topic_ids") or []
    topic_names = q.get("topic_names") or []
    mapping_score = q.get("mapping_score")
    subj = str(q.get("subject", "") or "").strip()
    if not is_canonical_subject(subj):
        raise ValueError(
            f"禁止写入非标准基础学科到 Turso questions 表: id={q.get('id') or q.get('question_id')!r}, "
            f"subject={subj!r}（仅允许 {CANONICAL_SUBJECTS}）"
        )
    return [
        q.get("id") or q.get("question_id", ""),                        # ?1  id
        subj,                                                            # ?2  subject
        q.get("grade", ""),                                              # ?3  grade
        q.get("domain", ""),                                             # ?4  domain
        q.get("q_type", ""),                                             # ?5  q_type
        q.get("difficulty", ""),                                         # ?6  difficulty
        json.dumps(content, ensure_ascii=False) if isinstance(content, dict) else str(content),   # ?7  content
        json.dumps(solution, ensure_ascii=False) if isinstance(solution, dict) else str(solution),  # ?8  solution
        json.dumps(topic_ids, ensure_ascii=False),                      # ?9  topic_ids
        float(q.get("ai_quality_score", 0)),                            # ?10 quality_score
        json.dumps(topic_names, ensure_ascii=False),                    # ?11 topic_names
        q.get("status"),                                                # ?12 status（None → published/保留）
        q.get("version"),                                               # ?13 version（None → 1/保留）
        q.get("created_by"),                                            # ?14 created_by（None → plugin/保留）
        q.get("textbook_node_id"),                                      # ?15 textbook_node_id
        q.get("chapter_path"),                                          # ?16 chapter_path
        q.get("mapping_source"),                                        # ?17 mapping_source
        float(mapping_score) if mapping_score is not None else None,    # ?18 mapping_score
        q.get("created_at"),                                            # ?19 created_at (None -> datetime('now', '+8 hours'))
    ]


def push_question(q_data):
    """写入或覆盖单道题（按 id 幂等）。"""
    _exec(_SQL_UPSERT, _to_row(q_data), fetch=False)
    return True


def exec_many(stmts, batch=50):
    """批量执行多条 statements（同库、参数绑定生效，带重试）。stmts: list[{"q":..,"params":[..]}]"""
    if not TURSO_URL or not TURSO_TOKEN:
        raise RuntimeError("缺少 Turso 配置")
    for i in range(0, len(stmts), batch):
        body = {"statements": stmts[i:i + batch]}
        data = None
        last_err = None
        for attempt in range(5):
            try:
                req = urllib.request.Request(
                    _host(), data=json.dumps(body).encode(),
                    headers={"Authorization": f"Bearer {TURSO_TOKEN}",
                             "Content-Type": "application/json", "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = json.load(r)
                break
            except Exception as e:
                last_err = e
                if attempt < 4:
                    time.sleep(1.5 * (attempt + 1))
                else:
                    raise RuntimeError(f"Turso 批量执行网络失败 (5次重试): {last_err}")
        for item in data:
            if item.get("error"):
                raise RuntimeError("Turso 批量执行失败: " + str(item["error"]))
    return True


def push_questions_batch(questions):
    for q in questions:
        push_question(q)
    return True


# ──────────────────────────────────────────────────────
# 读操作（与 D1Client 同名同参，便于直接替换）
# ──────────────────────────────────────────────────────
def _build_where(subject=None, grade=None, domain=None, q_type=None,
                 difficulty=None, topic_id=None, min_score=None):
    where, params = [], []
    if subject:
        where.append("subject=?");
        params.append(subject)
    if grade:
        where.append("grade=?");
        params.append(grade)
    if domain:
        where.append("domain=?");
        params.append(domain)
    if q_type:
        where.append("q_type=?");
        params.append(q_type)
    if difficulty:
        where.append("difficulty=?");
        params.append(difficulty)
    if topic_id:
        where.append("topic_ids LIKE ?");
        params.append(f'%"{topic_id}"%')
    if min_score is not None and min_score != "":
        where.append("quality_score >= ?");
        params.append(float(min_score))
    return where, params


def fetch_questions(subject=None, grade=None, domain=None, q_type=None,
                    difficulty=None, topic_id=None, min_score=None,
                    limit=50, offset=0):
    """从 Turso 拉取题目（服务端 SQL 过滤）。返回原始行 list[dict]。"""
    where, params = _build_where(subject, grade, domain, q_type, difficulty, topic_id, min_score)
    sql = "SELECT * FROM questions"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY quality_score DESC LIMIT {int(limit)} OFFSET {int(offset)}"
    return _exec(sql, params)


def count_questions(subject=None, grade=None, domain=None, q_type=None,
                    difficulty=None, topic_id=None, min_score=None):
    where, params = _build_where(subject, grade, domain, q_type, difficulty, topic_id, min_score)
    sql = "SELECT COUNT(*) AS c FROM questions"
    if where:
        sql += " WHERE " + " AND ".join(where)
    rows = _exec(sql, params)
    return int((rows[0].get("c") if rows else 0) or 0)


def record_usage(question_ids):
    """累加使用次数（单次上限 200，由调用方分批）。"""
    ids = [i for i in (question_ids or []) if i]
    if not ids:
        return False
    placeholders = ",".join("?" for _ in ids)
    _exec(
        f"UPDATE questions SET usage_count = COALESCE(usage_count,0)+1, "
        f"updated_at = datetime('now') WHERE id IN ({placeholders})",
        ids, fetch=False,
    )
    return True


def delete_question(question_id):
    _exec("DELETE FROM questions WHERE id=?", [question_id], fetch=False)
    return True


def update_question_content(question_id, content: dict, solution: dict):
    """原地更新单道题的 content / solution（保留 id、topic_ids、domain、
    difficulty、usage_count、created_at 等其余列）。用于补图/修答案而不重生 id。"""
    sql = "UPDATE questions SET content=?, solution=? WHERE id=?"
    _exec(sql, [
        json.dumps(content, ensure_ascii=False) if isinstance(content, dict) else str(content),
        json.dumps(solution, ensure_ascii=False) if isinstance(solution, dict) else str(solution),
        question_id,
    ], fetch=False)
    return True


def make_content_qid(content, prefix="Q_"):
    """由题目内容生成确定性 id（命题入口使用），替代随机 uuid。"""
    blob = (json.dumps(content, sort_keys=True, ensure_ascii=False)
            if isinstance(content, dict) else str(content))
    return prefix + hashlib.md5(blob.encode("utf-8")).hexdigest()[:8].upper()


# ──────────────────────────────────────────────────────
# 兼容 bank_manager 的 self.client 用法
# ──────────────────────────────────────────────────────
class TursoWriter:
    def push_question(self, q):
        return push_question(q)

    def push_questions_batch(self, qs):
        return push_questions_batch(qs)

    def fetch_questions(self, *a, **k):
        return fetch_questions(*a, **k)

    def count_questions(self, *a, **k):
        return count_questions(*a, **k)

    def record_usage(self, ids):
        return record_usage(ids)

    def delete_question(self, qid):
        return delete_question(qid)


turso_writer = TursoWriter()
