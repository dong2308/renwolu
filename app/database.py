"""SQLite 数据访问：主播列表与录制历史。"""

import sqlite3
import threading
from pathlib import Path
from typing import Any

from .utils import DB_FILE, ensure_dirs, now_str


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    user_id TEXT DEFAULT '',
    web_rid TEXT DEFAULT '',
    sec_uid TEXT DEFAULT '',
    unique_id TEXT DEFAULT '',
    nickname TEXT DEFAULT '',
    avatar_url TEXT DEFAULT '',
    room_title TEXT DEFAULT '',
    enabled INTEGER DEFAULT 1,
    created_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT DEFAULT '',
    uid INTEGER DEFAULT 0,
    nickname TEXT DEFAULT '',
    userid TEXT DEFAULT '',
    path TEXT DEFAULT '',
    filename TEXT DEFAULT '',
    filesize INTEGER DEFAULT 0,
    status INTEGER DEFAULT 0,
    begin_time TEXT DEFAULT '',
    end_time TEXT DEFAULT '',
    duration INTEGER DEFAULT 0
);
"""


class Database:
    def __init__(self, path: str | Path = DB_FILE) -> None:
        ensure_dirs()
        self.path = str(path)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA)
            # 上次异常退出会残留「录制中」记录，启动时统一标记为失败
            conn.execute("UPDATE logs SET status = 2 WHERE status = 0")

    # ---------------- 主播 ----------------
    def list_users(self) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
            return [dict(r) for r in rows]

    def get_user(self, uid: int) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            return dict(row) if row else None

    def find_user(self, platform: str, user_id: str = "", web_rid: str = "",
                  sec_uid: str = "") -> dict | None:
        clauses = []
        params: list[Any] = [platform]
        if user_id:
            clauses.append("user_id=?")
            params.append(user_id)
        if web_rid:
            clauses.append("web_rid=?")
            params.append(web_rid)
        if sec_uid:
            clauses.append("sec_uid=?")
            params.append(sec_uid)
        if not clauses:
            return None
        sql = "SELECT * FROM users WHERE platform=? AND (" + " OR ".join(clauses) + ") LIMIT 1"
        with self._lock, self._connect() as conn:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def add_user(self, platform: str, user_id: str = "", web_rid: str = "",
                 sec_uid: str = "", unique_id: str = "", nickname: str = "",
                 avatar_url: str = "", room_title: str = "") -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO users
                   (platform, user_id, web_rid, sec_uid, unique_id, nickname,
                    avatar_url, room_title, enabled, created_at)
                   VALUES (?,?,?,?,?,?,?,?,1,?)""",
                (platform, user_id, web_rid, sec_uid, unique_id, nickname,
                 avatar_url, room_title, now_str()),
            )
            return int(cur.lastrowid)

    def update_user(self, uid: int, **kwargs) -> None:
        allowed = {"user_id", "web_rid", "sec_uid", "unique_id", "nickname",
                   "avatar_url", "room_title", "enabled"}
        data = {k: v for k, v in kwargs.items() if k in allowed and v is not None}
        if not data:
            return
        assignments = ", ".join(f"{k}=?" for k in data)
        values = list(data.values()) + [uid]
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE users SET {assignments} WHERE id=?", values)

    def delete_user(self, uid: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM users WHERE id=?", (uid,))

    # ---------------- 历史记录 ----------------
    def create_log(self, platform: str, uid: int, nickname: str = "",
                   userid: str = "") -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO logs (platform, uid, nickname, userid, status, begin_time)
                   VALUES (?,?,?,?,0,?)""",
                (platform, uid, nickname, userid, now_str()),
            )
            return int(cur.lastrowid)

    def update_log(self, log_id: int, **kwargs) -> None:
        allowed = {"path", "filename", "filesize", "status", "end_time", "duration"}
        data = {k: v for k, v in kwargs.items() if k in allowed}
        if not data:
            return
        assignments = ", ".join(f"{k}=?" for k in data)
        values = list(data.values()) + [log_id]
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE logs SET {assignments} WHERE id=?", values)

    def get_log(self, log_id: int) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM logs WHERE id=?", (log_id,)).fetchone()
            return dict(row) if row else None

    def delete_log(self, log_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM logs WHERE id=?", (log_id,))

    def list_logs(self, limit: int = 300) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def close(self) -> None:
        return
