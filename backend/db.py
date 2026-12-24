"""SQLite 数据访问层。"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterable, Iterator

from .config import DB_PATH

SCHEMA_PATH = __import__("pathlib").Path(__file__).with_name("schema.sql")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        _migrate(conn)


# 老库升级：CREATE TABLE IF NOT EXISTS 不会补列，这里按需 ALTER。
_MIGRATIONS: dict[str, dict[str, str]] = {
    "matches": {
        "transferable_skills": "TEXT NOT NULL DEFAULT '[]'",
        "updated_at": "TEXT NOT NULL DEFAULT ''",
    },
    "resumes": {
        "current_title": "TEXT NOT NULL DEFAULT ''",
        "source_file": "TEXT NOT NULL DEFAULT ''",
    },
    "jobs": {
        "salary_text": "TEXT NOT NULL DEFAULT ''",
        "status": "TEXT NOT NULL DEFAULT '在招'",
    },
    "interviews": {
        "note": "TEXT NOT NULL DEFAULT ''",
    },
}


def _migrate(conn: sqlite3.Connection) -> None:
    for table, cols in _MIGRATIONS.items():
        try:
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        except sqlite3.Error:
            continue
        if not existing:
            continue
        for col, decl in cols.items():
            if col not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


# ---------------------------------------------------------------- 序列化工具
def _loads(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return default


def job_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["skills"] = _loads(d.get("skills"), [])
    return d


def resume_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["skills"] = _loads(d.get("skills"), [])
    d["projects"] = _loads(d.get("projects"), [])
    return d


def match_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    for k in ("hit_skills", "missing_skills", "evidence", "transferable_skills"):
        d[k] = _loads(d.get(k), [])
    for k in ("tech_score", "project_score", "total_score"):
        if d.get(k) is not None:
            d[k] = round(float(d[k]), 1)
    return d


# ------------------------------------------------------------------- 职位 CRUD
def list_jobs(status: str | None = None) -> list[dict]:
    sql = "SELECT * FROM jobs"
    args: list[Any] = []
    if status:
        sql += " WHERE status = ?"
        args.append(status)
    sql += " ORDER BY CASE status WHEN '在招' THEN 0 ELSE 1 END, id"
    with get_conn() as conn:
        return [job_to_dict(r) for r in conn.execute(sql, args)]


def get_job(job_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return job_to_dict(row) if row else None


def find_job_by_name(name: str) -> dict | None:
    """按职位名模糊查找（用于自然语言中的职位识别）。"""
    name = (name or "").strip()
    if not name:
        return None
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE job_name = ?", (name,)).fetchone()
        if row:
            return job_to_dict(row)
        row = conn.execute(
            "SELECT * FROM jobs WHERE job_name LIKE ? ORDER BY LENGTH(job_name) LIMIT 1",
            (f"%{name}%",),
        ).fetchone()
        if row:
            return job_to_dict(row)
        # 反向：用户说的名字更长，例如「后端开发」匹配「后端开发工程师」
        for r in conn.execute("SELECT * FROM jobs"):
            j = job_to_dict(r)
            if name in j["job_name"] or j["job_name"] in name:
                return j
    return None


def insert_job(job: dict) -> int:
    """新增职位；同名职位按 job_name 唯一键覆盖更新。返回职位 id。"""
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO jobs(job_name, requirements, skills, salary_min, salary_max, salary_text, status)
               VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(job_name) DO UPDATE SET
                 requirements=excluded.requirements, skills=excluded.skills,
                 salary_min=excluded.salary_min, salary_max=excluded.salary_max,
                 salary_text=excluded.salary_text, status=excluded.status""",
            (
                job["job_name"],
                job.get("requirements", ""),
                json.dumps(job.get("skills", []), ensure_ascii=False),
                job.get("salary_min", 0),
                job.get("salary_max", 0),
                job.get("salary_text", ""),
                job.get("status", "在招"),
            ),
        )
        # UPDATE 分支下 lastrowid 不可靠，统一按唯一键回查
        row = conn.execute(
            "SELECT id FROM jobs WHERE job_name = ?", (job["job_name"],)
        ).fetchone()
        return int(row["id"]) if row else 0


def delete_job(job_id: int) -> bool:
    """删除职位（matches / interviews 由外键级联清理）。"""
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        return cur.rowcount > 0


def set_job_status(job_id: int, status: str) -> bool:
    if status not in ("在招", "暂停"):
        return False
    with get_conn() as conn:
        cur = conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))
        return cur.rowcount > 0


# ----------------------------------------------------------------- 简历 CRUD
def list_resumes() -> list[dict]:
    with get_conn() as conn:
        return [resume_to_dict(r) for r in conn.execute("SELECT * FROM resumes ORDER BY id")]


def get_resume(resume_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()
    return resume_to_dict(row) if row else None


def find_resume_by_name(name: str) -> dict | None:
    name = (name or "").strip()
    if not name:
        return None
    with get_conn() as conn:
        rows = [resume_to_dict(r) for r in conn.execute("SELECT * FROM resumes ORDER BY id")]
    for r in rows:
        if r["name"] == name:
            return r
    for r in rows:
        if name in r["name"] or r["name"] in name:
            return r
    # 支持「张*」这种脱敏写法
    head = name.replace("*", "").strip()
    if head:
        for r in rows:
            if r["name"].startswith(head):
                return r
    return None


def insert_resume(resume: dict) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO resumes(name, skills, projects, years, expect_salary, education,
                                   current_title, full_text, source_file)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                resume["name"],
                json.dumps(resume.get("skills", []), ensure_ascii=False),
                json.dumps(resume.get("projects", []), ensure_ascii=False),
                resume.get("years", 0),
                resume.get("expect_salary", ""),
                resume.get("education", ""),
                resume.get("current_title", ""),
                resume.get("full_text", ""),
                resume.get("source_file", ""),
            ),
        )
        return int(cur.lastrowid)


# ----------------------------------------------------------------- 匹配 CRUD
def upsert_match(m: dict) -> None:
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO matches(job_id, resume_id, tech_score, project_score, total_score,
                                   reason, hit_skills, transferable_skills, missing_skills,
                                   evidence, updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))
               ON CONFLICT(job_id, resume_id) DO UPDATE SET
                 tech_score=excluded.tech_score, project_score=excluded.project_score,
                 total_score=excluded.total_score, reason=excluded.reason,
                 hit_skills=excluded.hit_skills, transferable_skills=excluded.transferable_skills,
                 missing_skills=excluded.missing_skills,
                 evidence=excluded.evidence, updated_at=excluded.updated_at""",
            (
                m["job_id"],
                m["resume_id"],
                m["tech_score"],
                m["project_score"],
                m["total_score"],
                m.get("reason", ""),
                json.dumps(m.get("hit_skills", []), ensure_ascii=False),
                json.dumps(m.get("transferable_skills", []), ensure_ascii=False),
                json.dumps(m.get("missing_skills", []), ensure_ascii=False),
                json.dumps(m.get("evidence", []), ensure_ascii=False),
            ),
        )


def list_matches(job_id: int, limit: int | None = None) -> list[dict]:
    """返回该职位下的候选人匹配结果，按总分降序，附带简历基本信息。"""
    sql = """
        SELECT m.*, r.name AS resume_name, r.years, r.expect_salary, r.education,
               r.current_title, r.skills AS resume_skills
        FROM matches m JOIN resumes r ON r.id = m.resume_id
        WHERE m.job_id = ?
        ORDER BY m.total_score DESC, m.tech_score DESC
    """
    args: list[Any] = [job_id]
    if limit:
        sql += " LIMIT ?"
        args.append(limit)
    with get_conn() as conn:
        rows = conn.execute(sql, args).fetchall()
    out = []
    for r in rows:
        d = match_to_dict(r)
        d["resume_skills"] = _loads(d.get("resume_skills"), [])
        out.append(d)
    return out


def get_match(job_id: int, resume_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM matches WHERE job_id = ? AND resume_id = ?", (job_id, resume_id)
        ).fetchone()
    return match_to_dict(row) if row else None


# ----------------------------------------------------------------- 面试 CRUD
def insert_interview(job_id: int, resume_id: int, interview_time: str, note: str = "") -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO interviews(job_id, resume_id, interview_time, status, note)
               VALUES(?,?,?,?,?)""",
            (job_id, resume_id, interview_time, "待面试", note),
        )
        return int(cur.lastrowid)


def list_interviews(job_id: int | None = None) -> list[dict]:
    sql = """
        SELECT i.*, j.job_name, r.name AS resume_name
        FROM interviews i
        JOIN jobs j ON j.id = i.job_id
        JOIN resumes r ON r.id = i.resume_id
    """
    args: list[Any] = []
    if job_id:
        sql += " WHERE i.job_id = ?"
        args.append(job_id)
    sql += " ORDER BY i.created_at DESC, i.id DESC"
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def list_all_interviews_for_resume(resume_id: int) -> list[dict]:
    sql = """
        SELECT i.*, j.job_name, r.name AS resume_name
        FROM interviews i
        JOIN jobs j ON j.id = i.job_id
        JOIN resumes r ON r.id = i.resume_id
        WHERE i.resume_id = ? ORDER BY i.id DESC
    """
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, (resume_id,))]


# ------------------------------------------------------------- 对话历史持久化
def append_message(session_id: str, role: str, content: str, payload: Iterable | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO chat_messages(session_id, role, content, payload) VALUES(?,?,?,?)",
            (session_id, role, content, json.dumps(payload, ensure_ascii=False) if payload else ""),
        )


def load_messages(session_id: str, limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
    out = []
    for r in reversed(rows):
        d = dict(r)
        d["payload"] = _loads(d.get("payload"), None)
        out.append(d)
    return out


def clear_messages(session_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))


def stats() -> dict:
    with get_conn() as conn:
        return {
            "jobs": conn.execute("SELECT COUNT(*) c FROM jobs").fetchone()["c"],
            "resumes": conn.execute("SELECT COUNT(*) c FROM resumes").fetchone()["c"],
            "matches": conn.execute("SELECT COUNT(*) c FROM matches").fetchone()["c"],
            "interviews": conn.execute("SELECT COUNT(*) c FROM interviews").fetchone()["c"],
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
