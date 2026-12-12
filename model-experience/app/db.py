"""SQLite 数据库：用户、会话、课程、训练任务、竞赛。"""
import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from .config import settings

DB_PATH = Path(os.getenv("APP_DB", settings.data_dir / "app.db"))


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000)
    return secrets.compare_digest(calc.hex(), digest)


def password_version(stored: str) -> str:
    return hashlib.sha256(stored.encode()).hexdigest()[:16]


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'student',
    display_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    last_login_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '新会话',
    model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    owner_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS enrollments (
    course_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (course_id, user_id)
);

CREATE TABLE IF NOT EXISTS lesson_progress (
    lesson_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    completed_at TEXT NOT NULL,
    PRIMARY KEY (lesson_id, user_id)
);

CREATE TABLE IF NOT EXISTS training_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    model TEXT NOT NULL,
    dataset TEXT NOT NULL,
    params TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'queued',
    progress INTEGER NOT NULL DEFAULT 0,
    logs TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS competitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL,
    starts_at TEXT NOT NULL DEFAULT '',
    ends_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS competition_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    competition_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    score REAL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_quotas (
    user_id INTEGER PRIMARY KEY,
    token_quota INTEGER NOT NULL DEFAULT 100000,
    gpu_hours REAL NOT NULL DEFAULT 10,
    storage_gb REAL NOT NULL DEFAULT 5,
    note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def _migrate(conn: sqlite3.Connection) -> None:
    """给旧库补列（CREATE TABLE IF NOT EXISTS 不会改老表）。"""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    if "status" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
    if "last_login_at" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN last_login_at TEXT NOT NULL DEFAULT ''")


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
        _seed(conn)


def _seed(conn: sqlite3.Connection) -> None:
    """首次启动建管理员 + 演示课程 + 演示竞赛。"""
    count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if count == 0:
        admin_pwd = settings.app_password or "admin123"
        conn.execute(
            "INSERT INTO users (username, password_hash, role, display_name, created_at)"
            " VALUES (?, ?, 'admin', '管理员', ?)",
            ("admin", hash_password(admin_pwd), now()),
        )

    if conn.execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 0:
        admin_id = conn.execute("SELECT id FROM users WHERE role='admin' LIMIT 1").fetchone()[0]
        cur = conn.execute(
            "INSERT INTO courses (title, description, owner_id, created_at) VALUES (?, ?, ?, ?)",
            ("大模型入门", "从提示词、参数到 MCP 的入门课，配合模型体验页动手。", admin_id, now()),
        )
        course_id = cur.lastrowid
        lessons = [
            ("第 1 课：文本模型与参数", "temperature 控制随机性，top_p 控制采样范围。到「文本」页用同一个问题分别试 0.1 和 1.2。"),
            ("第 2 课：视觉模型", "上传一张图，让 qwen3-vl-plus 描述内容；观察提示词对结果的影响。"),
            ("第 3 课：语音模型", "用讯飞 ASR 录一段话转文字，再用 TTS 合成一段语音。"),
        ]
        for pos, (title, content) in enumerate(lessons):
            conn.execute(
                "INSERT INTO lessons (course_id, title, content, position, created_at) VALUES (?, ?, ?, ?, ?)",
                (course_id, title, content, pos, now()),
            )

    if conn.execute("SELECT COUNT(*) FROM competitions").fetchone()[0] == 0:
        admin_id = conn.execute("SELECT id FROM users WHERE role='admin' LIMIT 1").fetchone()[0]
        conn.execute(
            "INSERT INTO competitions (title, description, created_by, starts_at, ends_at, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                "提示词工程挑战",
                "用一段提示词让模型准确完成「把表格转 Markdown」。把提示词和模型输出帖到提交里，教师评分。",
                admin_id,
                now(),
                "",
                now(),
            ),
        )


# --------------------------------------------------------------------------- #
# 用户
# --------------------------------------------------------------------------- #
def get_user_by_name(username: str) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()


def get_user(user_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def list_users() -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT id, username, role, display_name, created_at FROM users ORDER BY id"
        ).fetchall()


def create_user(username: str, password: str, role: str, display_name: str = "") -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, role, display_name, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (username.strip(), hash_password(password), role, display_name or username, now()),
        )
        return cur.lastrowid


def update_user(user_id: int, role: str | None = None, password: str | None = None) -> None:
    with connect() as conn:
        if role:
            conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
        if password:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(password), user_id),
            )


# --------------------------------------------------------------------------- #
# 会话
# --------------------------------------------------------------------------- #
def list_conversations(user_id: int) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count"
            " FROM conversations c WHERE c.user_id = ? ORDER BY c.updated_at DESC",
            (user_id,),
        ).fetchall()


def create_conversation(user_id: int, title: str, model: str) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO conversations (user_id, title, model, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, title or "新会话", model, now(), now()),
        )
        return cur.lastrowid


def get_conversation(conv_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM conversations WHERE id = ?", (conv_id,)
        ).fetchone()


def conversation_messages(conv_id: int) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT id, role, content, created_at FROM messages WHERE conversation_id = ? ORDER BY id",
            (conv_id,),
        ).fetchall()


def add_message(conv_id: int, role: str, content: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (conv_id, role, content, now()),
        )
        conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?", (now(), conv_id)
        )


def rename_conversation(conv_id: int, title: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE conversations SET title = ? WHERE id = ?", (title[:60], conv_id)
        )


def delete_conversation(conv_id: int, user_id: int) -> None:
    with connect() as conn:
        conn.execute(
            "DELETE FROM messages WHERE conversation_id = ?", (conv_id,)
        )
        conn.execute(
            "DELETE FROM conversations WHERE id = ? AND user_id = ?", (conv_id, user_id)
        )


# --------------------------------------------------------------------------- #
# 课程
# --------------------------------------------------------------------------- #
def list_courses(user_id: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT c.*, u.display_name AS owner_name,
                      (SELECT COUNT(*) FROM lessons l WHERE l.course_id = c.id) AS lesson_count,
                      (SELECT COUNT(*) FROM enrollments e WHERE e.course_id = c.id) AS student_count,
                      EXISTS(SELECT 1 FROM enrollments e WHERE e.course_id = c.id AND e.user_id = ?) AS enrolled
               FROM courses c JOIN users u ON u.id = c.owner_id
               ORDER BY c.id DESC""",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def create_course(title: str, description: str, owner_id: int) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO courses (title, description, owner_id, created_at) VALUES (?, ?, ?, ?)",
            (title, description, owner_id, now()),
        )
        return cur.lastrowid


def get_course(course_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()


def course_lessons(course_id: int) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM lessons WHERE course_id = ? ORDER BY position, id",
            (course_id,),
        ).fetchall()


def add_lesson(course_id: int, title: str, content: str) -> int:
    with connect() as conn:
        pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM lessons WHERE course_id = ?",
            (course_id,),
        ).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO lessons (course_id, title, content, position, created_at) VALUES (?, ?, ?, ?, ?)",
            (course_id, title, content, pos, now()),
        )
        return cur.lastrowid


def enroll(course_id: int, user_id: int) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO enrollments (course_id, user_id, created_at) VALUES (?, ?, ?)",
            (course_id, user_id, now()),
        )


def completed_lessons(user_id: int, course_id: int) -> set[int]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT lp.lesson_id FROM lesson_progress lp
               JOIN lessons l ON l.id = lp.lesson_id
               WHERE l.course_id = ? AND lp.user_id = ?""",
            (course_id, user_id),
        ).fetchall()
        return {r[0] for r in rows}


def complete_lesson(lesson_id: int, user_id: int) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO lesson_progress (lesson_id, user_id, completed_at) VALUES (?, ?, ?)",
            (lesson_id, user_id, now()),
        )


# --------------------------------------------------------------------------- #
# 训练任务
# --------------------------------------------------------------------------- #
def create_job(user_id: int, model: str, dataset: str, params: dict) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO training_jobs (user_id, model, dataset, params, status, progress, logs, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'queued', 0, ?, ?, ?)",
            (user_id, model, dataset, json.dumps(params, ensure_ascii=False), "", now(), now()),
        )
        return cur.lastrowid


def list_jobs(user_id: int, is_admin: bool) -> list[sqlite3.Row]:
    with connect() as conn:
        if is_admin:
            return conn.execute(
                "SELECT j.*, u.display_name AS owner_name FROM training_jobs j JOIN users u ON u.id = j.user_id ORDER BY j.id DESC"
            ).fetchall()
        return conn.execute(
            "SELECT j.*, u.display_name AS owner_name FROM training_jobs j JOIN users u ON u.id = j.user_id WHERE j.user_id = ? ORDER BY j.id DESC",
            (user_id,),
        ).fetchall()


def get_job(job_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM training_jobs WHERE id = ?", (job_id,)).fetchone()


def update_job(job_id: int, **fields) -> None:
    keys = ", ".join(f"{k} = ?" for k in fields)
    with connect() as conn:
        conn.execute(
            f"UPDATE training_jobs SET {keys}, updated_at = ? WHERE id = ?",
            (*fields.values(), now(), job_id),
        )


def next_queued_job() -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM training_jobs WHERE status = 'queued' ORDER BY id LIMIT 1"
        ).fetchone()


def running_jobs() -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM training_jobs WHERE status = 'running'"
        ).fetchall()


# --------------------------------------------------------------------------- #
# 竞赛
# --------------------------------------------------------------------------- #
def list_competitions(user_id: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT c.*,
                      (SELECT COUNT(*) FROM competition_entries e WHERE e.competition_id = c.id) AS entry_count,
                      EXISTS(SELECT 1 FROM competition_entries e WHERE e.competition_id = c.id AND e.user_id = ?) AS submitted
               FROM competitions c ORDER BY c.id DESC""",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def create_competition(title: str, description: str, user_id: int) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO competitions (title, description, created_by, starts_at, ends_at, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (title, description, user_id, now(), "", now()),
        )
        return cur.lastrowid


def get_competition(comp_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM competitions WHERE id = ?", (comp_id,)).fetchone()


def list_entries(comp_id: int, user_id: int, is_admin: bool) -> list[dict]:
    with connect() as conn:
        if is_admin:
            rows = conn.execute(
                """SELECT e.*, u.display_name AS owner_name FROM competition_entries e
                   JOIN users u ON u.id = e.user_id WHERE e.competition_id = ? ORDER BY e.id""",
                (comp_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT e.*, u.display_name AS owner_name FROM competition_entries e
                   JOIN users u ON u.id = e.user_id WHERE e.competition_id = ? AND e.user_id = ? ORDER BY e.id""",
                (comp_id, user_id),
            ).fetchall()
        return [dict(r) for r in rows]


def add_entry(comp_id: int, user_id: int, title: str, content: str) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO competition_entries (competition_id, user_id, title, content, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (comp_id, user_id, title, content, now()),
        )
        return cur.lastrowid


def score_entry(entry_id: int, score: float) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE competition_entries SET score = ? WHERE id = ?", (score, entry_id)
        )


# --------------------------------------------------------------------------- #
# 管理：在线、配额、审计
# --------------------------------------------------------------------------- #
def touch_login(user_id: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE users SET last_login_at = ? WHERE id = ?", (now(), user_id)
        )


def online_counts(minutes: int = 15) -> dict:
    cutoff = (datetime.now() - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    with connect() as conn:
        rows = conn.execute(
            "SELECT role, COUNT(*) AS n FROM users WHERE last_login_at >= ? GROUP BY role",
            (cutoff,),
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    data = {"total": total, "student": 0, "teacher": 0, "admin": 0}
    for row in rows:
        data[row["role"]] = row["n"]
    return data


def admin_user_rows() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT u.id, u.username, u.display_name, u.role, u.status, u.last_login_at, u.created_at,
                      COALESCE(q.token_quota, 100000) AS token_quota,
                      COALESCE(q.gpu_hours, 10) AS gpu_hours,
                      COALESCE(q.storage_gb, 5) AS storage_gb,
                      COALESCE(q.note, '') AS note,
                      q.updated_at AS quota_updated_at,
                      (SELECT COUNT(*) FROM conversations c WHERE c.user_id = u.id) AS conv_count,
                      (SELECT COALESCE(SUM(LENGTH(m.content)), 0) FROM messages m
                        JOIN conversations c2 ON c2.id = m.conversation_id
                        WHERE c2.user_id = u.id) AS used_chars,
                      (SELECT COUNT(*) FROM training_jobs j WHERE j.user_id = u.id) AS job_count,
                      (SELECT COUNT(*) FROM enrollments e WHERE e.user_id = u.id) AS course_count
               FROM users u LEFT JOIN resource_quotas q ON q.user_id = u.id
               ORDER BY u.id"""
        ).fetchall()
        return [dict(r) for r in rows]


def set_quota(user_id: int, token_quota: int, gpu_hours: float, storage_gb: float, note: str) -> None:
    with connect() as conn:
        conn.execute(
            """INSERT INTO resource_quotas (user_id, token_quota, gpu_hours, storage_gb, note, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
                 token_quota = excluded.token_quota,
                 gpu_hours = excluded.gpu_hours,
                 storage_gb = excluded.storage_gb,
                 note = excluded.note,
                 updated_at = excluded.updated_at""",
            (user_id, token_quota, gpu_hours, storage_gb, note, now()),
        )


def add_audit(actor_id: int, action: str, target: str = "", detail: str = "") -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_logs (actor_id, action, target, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (actor_id, action, target, detail, now()),
        )


def recent_audit(limit: int = 30) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT a.*, u.display_name AS actor_name FROM audit_logs a
               LEFT JOIN users u ON u.id = a.actor_id ORDER BY a.id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
