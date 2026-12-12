"""SQLite 数据库：用户、会话、课程、训练任务、竞赛。"""
import hashlib
import json
import os
import secrets
import shutil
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
    level TEXT NOT NULL DEFAULT '本科',
    category TEXT NOT NULL DEFAULT '大模型开发',
    hours INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    video_url TEXT NOT NULL DEFAULT '',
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

CREATE TABLE IF NOT EXISTS resources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'compute',
    total REAL NOT NULL DEFAULT 0,
    unit TEXT NOT NULL DEFAULT '',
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

    ccols = {row[1] for row in conn.execute("PRAGMA table_info(courses)")}
    for name, ddl in (
        ("level", "TEXT NOT NULL DEFAULT '本科'"),
        ("category", "TEXT NOT NULL DEFAULT '大模型开发'"),
        ("hours", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if name not in ccols:
            conn.execute(f"ALTER TABLE courses ADD COLUMN {name} {ddl}")

    lcols = {row[1] for row in conn.execute("PRAGMA table_info(lessons)")}
    if "video_url" not in lcols:
        conn.execute("ALTER TABLE lessons ADD COLUMN video_url TEXT NOT NULL DEFAULT ''")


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

    _seed_courses(conn)
    _seed_resources(conn)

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


def _seed_courses(conn: sqlite3.Connection) -> None:
    """演示课程（按标题去重，已有库也能补齐）。"""
    admin_id = conn.execute(
        "SELECT id FROM users WHERE role='admin' LIMIT 1"
    ).fetchone()[0]
    samples = [
        ("Python基础", "从零开始学习 Python 编程语言，掌握基础语法、数据类型、函数、类等核心概念。", "本科", "Python", 40,
         [("第1章 初识Python", "Python 的安装、运行环境与第一个程序。"),
          ("第2章 Python 语法元素", "变量、数据类型、运算符与表达式。"),
          ("第3章 程序控制语句", "条件分支、循环与异常处理入门。")]),
        ("机器学习", "学习机器学习的基本概念、算法原理和实践应用，包括线性回归、逻辑回归、随机森林等。", "本科", "机器学习", 30,
         [("第1章 机器学习概述", "监督学习、无监督学习与模型评估。"),
          ("第2章 线性回归", "最小二乘、梯度下降与过拟合。"),
          ("第3章 决策树与随机森林", "特征选择、剪枝与集成思想。")]),
        ("深度学习", "学习神经网络、卷积神经网络、循环神经网络等深度学习核心概念。", "本科", "深度学习", 35,
         [("第1章 神经网络基础", "感知机、激活函数与反向传播。"),
          ("第2章 卷积神经网络", "卷积、池化与经典 CNN 结构。"),
          ("第3章 循环神经网络", "序列建模、LSTM 与注意力机制。")]),
        ("具身智能", "学习机器人控制、机械臂操作、视觉感知等具身智能核心技术。", "本科", "具身智能", 45,
         [("第1章 具身智能概述", "感知—决策—执行闭环。"),
          ("第2章 机器人控制", "运动学、动力学与控制接口。"),
          ("第3章 视觉感知", "目标检测、位姿估计与抓取。")]),
        ("大模型开发", "学习大模型 API 调用、Prompt 工程、LangChain 应用开发等。", "本科", "大模型开发", 30,
         [("第1章 认识大模型 API", "模型、Token、上下文与计费。"),
          ("第2章 Prompt 工程", "系统提示词、少样本与结构化输出。"),
          ("第3章 LangChain 与 Agent", "链式调用、工具与记忆。")]),
        ("Python程序设计（高职）", "面向高职的 Python 入门与实训课程，强调动手完成小项目。", "高职", "Python", 48,
         [("第1章 环境与工具", "安装 Python、配置 PyCharm 与 VS Code。"),
          ("第2章 基础语法", "变量、输入输出、条件与循环。"),
          ("第3章 综合练习", "用 Python 完成一个成绩统计小工具。")]),
    ]
    for title, desc, level, category, hours, lessons in samples:
        exists = conn.execute("SELECT 1 FROM courses WHERE title = ?", (title,)).fetchone()
        if exists:
            conn.execute(
                "UPDATE courses SET level = ?, category = ?, hours = ? WHERE title = ? AND (hours = 0 OR hours IS NULL)",
                (level, category, hours, title),
            )
            continue
        cur = conn.execute(
            "INSERT INTO courses (title, description, owner_id, level, category, hours, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (title, desc, admin_id, level, category, hours, now()),
        )
        course_id = cur.lastrowid
        for pos, (l_title, l_content) in enumerate(lessons):
            conn.execute(
                "INSERT INTO lessons (course_id, title, content, video_url, position, created_at)"
                " VALUES (?, ?, ?, '', ?, ?)",
                (course_id, l_title, l_content, pos, now()),
            )


def _seed_resources(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT COUNT(*) FROM resources").fetchone()[0]:
        return
    cpu = os.cpu_count() or 0
    disk = shutil.disk_usage(DB_PATH.parent)
    rows = [
        ("CPU Cores", "compute", float(cpu), "cores"),
        ("GPU Memory", "compute", 0.0, "GB"),
        ("Storage", "storage", round(disk.total / 1024 ** 3, 2), "GB"),
    ]
    for name, typ, total, unit in rows:
        conn.execute(
            "INSERT INTO resources (name, type, total, unit, created_at) VALUES (?, ?, ?, ?, ?)",
            (name, typ, total, unit, now()),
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
def list_courses(
    user_id: int,
    level: str | None = None,
    category: str | None = None,
    keyword: str | None = None,
) -> list[dict]:
    where = []
    params: list = [user_id]
    if level:
        where.append("c.level = ?")
        params.append(level)
    if category:
        where.append("c.category = ?")
        params.append(category)
    if keyword:
        where.append("(c.title LIKE ? OR c.description LIKE ?)")
        params.extend([f"%{keyword}%", f"%{keyword}%"])
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    with connect() as conn:
        rows = conn.execute(
            f"""SELECT c.*, u.display_name AS owner_name,
                      (SELECT COUNT(*) FROM lessons l WHERE l.course_id = c.id) AS lesson_count,
                      (SELECT COUNT(*) FROM enrollments e WHERE e.course_id = c.id) AS student_count,
                      EXISTS(SELECT 1 FROM enrollments e WHERE e.course_id = c.id AND e.user_id = ?) AS enrolled
               FROM courses c JOIN users u ON u.id = c.owner_id
               {clause}
               ORDER BY c.id""",
            params,
        ).fetchall()
        return [dict(r) for r in rows]


def create_course(
    title: str,
    description: str,
    owner_id: int,
    level: str = "本科",
    category: str = "大模型开发",
    hours: int = 0,
) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO courses (title, description, owner_id, level, category, hours, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (title, description, owner_id, level, category, hours, now()),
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


def add_lesson(course_id: int, title: str, content: str, video_url: str = "") -> int:
    with connect() as conn:
        pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM lessons WHERE course_id = ?",
            (course_id,),
        ).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO lessons (course_id, title, content, video_url, position, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (course_id, title, content, video_url, pos, now()),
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


def resources_list() -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM resources ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def role_counts() -> dict:
    with connect() as conn:
        rows = conn.execute("SELECT role, COUNT(*) AS n FROM users GROUP BY role").fetchall()
    data = {"student": 0, "teacher": 0, "admin": 0}
    for row in rows:
        data[row["role"]] = row["n"]
    return data
