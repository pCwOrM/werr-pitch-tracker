"""
WERR Pitch Tracker Pro Membership & Video Quota Store (SQLite)
==============================================================
- Public applicants start in `pending` status (NO API key issued).
- Only an admin decision (`approve=True`) via single-use decision token
  generates a `wpt_...` API key (stored as SHA-256 hash + prefix).
- Each approved Pro member can store up to 5 personal videos (max 50 MB each)
  on dedicated HDD storage, completely isolated by `user_id`.
- Shared demos (`sample_broadcast.mp4`, `high_press_derby.mp4`) are read-only
  and undeletable.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

SHARED_VIDEOS = ["sample_broadcast.mp4", "high_press_derby.mp4"]
MAX_USER_VIDEOS = 5
MAX_VIDEO_BYTES = 50 * 1024 * 1024  # 50 MB per video
DECISION_TTL_SEC = 7 * 24 * 3600

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,24}$")
_SAFE_VIDEO_RE = re.compile(r"^[A-Za-z0-9._-]+\.(mp4|mkv|mov|avi)$", re.IGNORECASE)
_LOCK = threading.Lock()


def valid_email(addr: str) -> bool:
    s = (addr or "").strip()
    return bool(s) and len(s) <= 254 and bool(_EMAIL_RE.match(s)) and ".." not in s


def _sha256_hex(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def default_db_path() -> Path:
    env_p = os.getenv("WERR_MEMBERSHIP_DB", "").strip()
    if env_p:
        return Path(env_p)
    return Path(__file__).resolve().parent.parent / "data" / "membership.db"


class MembershipStore:
    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        if os.name == "posix":
            try:
                os.chmod(self.db_path, 0o600)
            except OSError:
                pass

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with _LOCK, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    use_case TEXT NOT NULL,
                    lang TEXT NOT NULL DEFAULT 'tr',
                    status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','revoked')),
                    key_hash TEXT,
                    key_prefix TEXT,
                    created_at REAL NOT NULL,
                    decided_at REAL,
                    last_used_at REAL
                );

                CREATE TABLE IF NOT EXISTS decision_tokens (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires_at REAL NOT NULL,
                    used_at REAL
                );

                CREATE TABLE IF NOT EXISTS user_videos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    filename TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    created_at REAL NOT NULL,
                    UNIQUE(user_id, filename)
                );

                INSERT OR IGNORE INTO users (id, email, name, use_case, lang, status, created_at)
                VALUES ('admin', 'admin@internal.local', 'Administrator', 'System Admin', 'tr', 'approved', 0);
                """
            )

    def register_applicant(
        self, name: str, email: str, use_case: str, lang: str = "tr"
    ) -> Tuple[bool, Dict[str, Any], Optional[str]]:
        clean_email = (email or "").strip().lower()
        clean_name = re.sub(r"[\r\n\t<>]+", " ", (name or "")).strip()[:80]
        clean_use = re.sub(r"[\r\n\t<>]+", " ", (use_case or "")).strip()[:500]
        clean_lang = "tr" if lang == "tr" else "en"

        if not clean_name or len(clean_name) < 2:
            return False, {"error": "Name is required (min 2 chars)"}, None
        if not valid_email(clean_email):
            return False, {"error": "Valid email is required"}, None
        if not clean_use or len(clean_use) < 5:
            return False, {"error": "Use case is required (min 5 chars)"}, None

        now = time.time()
        raw_dec_token = secrets.token_urlsafe(32)
        dec_hash = _sha256_hex(raw_dec_token)

        with _LOCK, self._connect() as conn:
            existing = conn.execute("SELECT * FROM users WHERE email = ?", (clean_email,)).fetchone()
            if existing:
                if existing["status"] == "approved":
                    return False, {"error": "This email is already approved"}, None
                user_id = existing["id"]
                conn.execute(
                    """
                    UPDATE users
                    SET name = ?, use_case = ?, lang = ?, status = 'pending', decided_at = NULL
                    WHERE id = ?
                    """,
                    (clean_name, clean_use, clean_lang, user_id),
                )
            else:
                user_id = f"usr_{secrets.token_hex(8)}"
                conn.execute(
                    """
                    INSERT INTO users (id, email, name, use_case, lang, status, created_at)
                    VALUES (?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (user_id, clean_email, clean_name, clean_use, clean_lang, now),
                )

            conn.execute(
                "INSERT INTO decision_tokens (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                (dec_hash, user_id, now + DECISION_TTL_SEC),
            )
            user = dict(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())

        return True, user, raw_dec_token

    def apply_decision(self, raw_token: str, approve: bool) -> Tuple[bool, Dict[str, Any], Optional[str]]:
        tok_hash = _sha256_hex((raw_token or "").strip())
        now = time.time()

        with _LOCK, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM decision_tokens WHERE token_hash = ?", (tok_hash,)
            ).fetchone()
            if not row:
                return False, {"error": "Invalid decision token"}, None
            if row["used_at"] is not None:
                return False, {"error": "Decision token already used"}, None
            if float(row["expires_at"]) < now:
                return False, {"error": "Decision token expired"}, None

            user = conn.execute("SELECT * FROM users WHERE id = ?", (row["user_id"],)).fetchone()
            if not user:
                return False, {"error": "User not found"}, None

            conn.execute("UPDATE decision_tokens SET used_at = ? WHERE token_hash = ?", (now, tok_hash))

            raw_api_key: Optional[str] = None
            if approve:
                raw_api_key = f"wpt_{secrets.token_urlsafe(32)}"
                key_hash = _sha256_hex(raw_api_key)
                key_prefix = raw_api_key[:12] + "..."
                conn.execute(
                    """
                    UPDATE users
                    SET status = 'approved', key_hash = ?, key_prefix = ?, decided_at = ?
                    WHERE id = ?
                    """,
                    (key_hash, key_prefix, now, user["id"]),
                )
            else:
                conn.execute(
                    """
                    UPDATE users
                    SET status = 'rejected', key_hash = NULL, key_prefix = NULL, decided_at = ?
                    WHERE id = ?
                    """,
                    (now, user["id"]),
                )

            updated = dict(conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone())

        return True, updated, raw_api_key

    def verify_api_key(self, raw_key: Optional[str], admin_token: Optional[str] = None) -> Optional[Dict[str, Any]]:
        key = (raw_key or "").strip()
        if not key:
            return None

        adm = (admin_token if admin_token is not None else os.getenv("CV_INGEST_TOKEN", "")).strip()
        if adm and hmac.compare_digest(key, adm):
            return {
                "user_id": "admin",
                "name": "Administrator",
                "email": os.getenv("MAIL_ADMIN_TO", "pcworm@pcworm.net"),
                "role": "admin",
                "key_prefix": "admin_***",
            }

        k_hash = _sha256_hex(key)
        now = time.time()
        with _LOCK, self._connect() as conn:
            row = conn.execute(
                "SELECT id, email, name, lang, key_prefix FROM users WHERE key_hash = ? AND status = 'approved'",
                (k_hash,),
            ).fetchone()
            if not row:
                return None
            conn.execute("UPDATE users SET last_used_at = ? WHERE id = ?", (now, row["id"]))
            return {
                "user_id": row["id"],
                "name": row["name"],
                "email": row["email"],
                "lang": row["lang"],
                "role": "pro",
                "key_prefix": row["key_prefix"] or "wpt_***",
            }

    def list_user_videos(self, user_id: str) -> List[Dict[str, Any]]:
        with _LOCK, self._connect() as conn:
            rows = conn.execute(
                "SELECT filename, size_bytes, created_at FROM user_videos WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def count_user_videos(self, user_id: str) -> int:
        with _LOCK, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM user_videos WHERE user_id = ?", (user_id,)
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def has_user_video(self, user_id: str, filename: str) -> bool:
        with _LOCK, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM user_videos WHERE user_id = ? AND filename = ?", (user_id, filename)
            ).fetchone()
            return row is not None

    def add_user_video(self, user_id: str, filename: str, size_bytes: int) -> Tuple[bool, str]:
        if not _SAFE_VIDEO_RE.match(filename) or ".." in filename:
            return False, "Invalid filename"
        if filename in SHARED_VIDEOS:
            return False, "Cannot overwrite shared demo video"
        if size_bytes <= 0 or size_bytes > MAX_VIDEO_BYTES:
            return False, f"File size must be between 1 byte and {MAX_VIDEO_BYTES // (1024 * 1024)} MB"

        now = time.time()
        with _LOCK, self._connect() as conn:
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM user_videos WHERE user_id = ?", (user_id,)
            ).fetchone()
            existing = conn.execute(
                "SELECT id FROM user_videos WHERE user_id = ? AND filename = ?", (user_id, filename)
            ).fetchone()
            if existing is None and int(cnt_row["cnt"]) >= MAX_USER_VIDEOS:
                return False, f"Video limit reached ({MAX_USER_VIDEOS}/{MAX_USER_VIDEOS}). Delete a video first."

            if existing is not None:
                conn.execute(
                    "UPDATE user_videos SET size_bytes = ?, created_at = ? WHERE id = ?",
                    (int(size_bytes), now, existing["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO user_videos (user_id, filename, size_bytes, created_at) VALUES (?, ?, ?, ?)",
                    (user_id, filename, int(size_bytes), now),
                )
        return True, "ok"

    def delete_user_video(self, user_id: str, filename: str) -> Tuple[bool, str]:
        if filename in SHARED_VIDEOS:
            return False, "Shared demo videos cannot be deleted"
        with _LOCK, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM user_videos WHERE user_id = ? AND filename = ?", (user_id, filename)
            )
            if cur.rowcount == 0:
                return False, "Video not found in your library"
        return True, "deleted"
