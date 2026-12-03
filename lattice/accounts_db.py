"""Shared SQLite store for web accounts, resource requests, and consents."""
from __future__ import annotations

import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from werkzeug.security import check_password_hash, generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "lattice_web.db"


def db_path(explicit: Optional[str | Path] = None) -> Path:
    if explicit:
        return Path(explicit)
    env = __import__("os").environ.get("LATTICE_WEB_DB")
    if env:
        return Path(env)
    return DEFAULT_DB


class AccountsDB:
    def __init__(self, path: Optional[str | Path] = None):
        self.path = db_path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                  id TEXT PRIMARY KEY,
                  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                  password_hash TEXT NOT NULL,
                  role TEXT NOT NULL DEFAULT 'both',
                  created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS resource_requests (
                  id TEXT PRIMARY KEY,
                  requester_id TEXT NOT NULL REFERENCES users(id),
                  title TEXT NOT NULL,
                  description TEXT NOT NULL,
                  kernel TEXT NOT NULL DEFAULT 'heat2d',
                  chunks INTEGER NOT NULL DEFAULT 8,
                  policy TEXT NOT NULL DEFAULT 'campus_only',
                  status TEXT NOT NULL DEFAULT 'open',
                  job_id TEXT,
                  created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS consents (
                  id TEXT PRIMARY KEY,
                  request_id TEXT NOT NULL REFERENCES resource_requests(id),
                  donor_user_id TEXT NOT NULL REFERENCES users(id),
                  worker_id TEXT,
                  cores INTEGER NOT NULL DEFAULT 1,
                  memory_mb INTEGER NOT NULL DEFAULT 1024,
                  gpus INTEGER NOT NULL DEFAULT 0,
                  status TEXT NOT NULL DEFAULT 'accepted',
                  created_at REAL NOT NULL,
                  UNIQUE(request_id, donor_user_id)
                );
                """
            )

    def create_user(self, username: str, password: str, role: str = "both") -> Dict[str, Any]:
        username = username.strip()
        if not username or len(username) < 2:
            raise ValueError("username too short")
        if not password or len(password) < 4:
            raise ValueError("password too short")
        if role not in ("requester", "donor", "both"):
            role = "both"
        uid = uuid.uuid4().hex[:12]
        now = time.time()
        with self._connect() as conn:
            try:
                conn.execute(
                    "INSERT INTO users (id, username, password_hash, role, created_at) VALUES (?,?,?,?,?)",
                    (uid, username, generate_password_hash(password), role, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("username already taken") from exc
        return {"id": uid, "username": username, "role": role}

    def authenticate(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, password_hash, role FROM users WHERE username = ? COLLATE NOCASE",
                (username.strip(),),
            ).fetchone()
        if not row:
            return None
        if not check_password_hash(row["password_hash"], password):
            return None
        return {"id": row["id"], "username": row["username"], "role": row["role"]}

    def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, role, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, role, created_at FROM users WHERE username = ? COLLATE NOCASE",
                (username.strip(),),
            ).fetchone()
        return dict(row) if row else None

    def create_request(
        self,
        requester_id: str,
        title: str,
        description: str,
        kernel: str = "heat2d",
        chunks: int = 8,
        policy: str = "campus_only",
    ) -> Dict[str, Any]:
        rid = uuid.uuid4().hex[:12]
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO resource_requests
                   (id, requester_id, title, description, kernel, chunks, policy, status, created_at)
                   VALUES (?,?,?,?,?,?,?,'open',?)""",
                (rid, requester_id, title.strip(), description.strip(), kernel, int(chunks), policy, now),
            )
        return self.get_request(rid)  # type: ignore[return-value]

    def get_request(self, request_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """SELECT r.*, u.username AS requester_name,
                          (SELECT COUNT(*) FROM consents c WHERE c.request_id = r.id AND c.status = 'accepted') AS consent_count
                   FROM resource_requests r
                   JOIN users u ON u.id = r.requester_id
                   WHERE r.id = ?""",
                (request_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_requests(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        q = """SELECT r.*, u.username AS requester_name,
                      (SELECT COUNT(*) FROM consents c WHERE c.request_id = r.id AND c.status = 'accepted') AS consent_count
               FROM resource_requests r
               JOIN users u ON u.id = r.requester_id"""
        args: tuple = ()
        if status:
            q += " WHERE r.status = ?"
            args = (status,)
        q += " ORDER BY r.created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(q, args).fetchall()
        return [dict(r) for r in rows]

    def add_consent(
        self,
        request_id: str,
        donor_user_id: str,
        cores: int = 1,
        memory_mb: int = 1024,
        gpus: int = 0,
    ) -> Dict[str, Any]:
        req = self.get_request(request_id)
        if not req:
            raise ValueError("request not found")
        if req["status"] != "open":
            raise ValueError("request is not open")
        if req["requester_id"] == donor_user_id:
            raise ValueError("cannot consent to your own request")
        cid = uuid.uuid4().hex[:12]
        now = time.time()
        with self._connect() as conn:
            try:
                conn.execute(
                    """INSERT INTO consents
                       (id, request_id, donor_user_id, cores, memory_mb, gpus, status, created_at)
                       VALUES (?,?,?,?,?,?,'accepted',?)""",
                    (cid, request_id, donor_user_id, int(cores), int(memory_mb), int(gpus), now),
                )
            except sqlite3.IntegrityError:
                conn.execute(
                    """UPDATE consents SET cores=?, memory_mb=?, gpus=?, status='accepted', created_at=?
                       WHERE request_id=? AND donor_user_id=?""",
                    (int(cores), int(memory_mb), int(gpus), now, request_id, donor_user_id),
                )
                row = conn.execute(
                    "SELECT * FROM consents WHERE request_id=? AND donor_user_id=?",
                    (request_id, donor_user_id),
                ).fetchone()
                return dict(row)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM consents WHERE id=?", (cid,)).fetchone()
        return dict(row)

    def list_consents(self, request_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT c.*, u.username AS donor_name
                   FROM consents c JOIN users u ON u.id = c.donor_user_id
                   WHERE c.request_id = ? ORDER BY c.created_at""",
                (request_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def accepted_donor_usernames(self, request_id: str) -> List[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT u.username FROM consents c
                   JOIN users u ON u.id = c.donor_user_id
                   WHERE c.request_id = ? AND c.status = 'accepted'""",
                (request_id,),
            ).fetchall()
        return [r["username"] for r in rows]

    def accepted_donor_ids(self, request_id: str) -> List[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT donor_user_id FROM consents WHERE request_id=? AND status='accepted'",
                (request_id,),
            ).fetchall()
        return [r["donor_user_id"] for r in rows]

    def bind_worker(self, username: str, worker_id: str) -> Optional[str]:
        """Link a registered worker to a donor account. Returns user_id."""
        user = self.get_user_by_username(username)
        if not user:
            return None
        with self._connect() as conn:
            conn.execute(
                """UPDATE consents SET worker_id = ?
                   WHERE donor_user_id = ? AND status = 'accepted'""",
                (worker_id, user["id"]),
            )
        return user["id"]

    def mark_fulfilled(self, request_id: str, job_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE resource_requests SET status='fulfilled', job_id=? WHERE id=?",
                (job_id, request_id),
            )

    def analytics(self) -> Dict[str, Any]:
        with self._connect() as conn:
            users = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
            open_n = conn.execute(
                "SELECT COUNT(*) AS n FROM resource_requests WHERE status='open'"
            ).fetchone()["n"]
            fulfilled = conn.execute(
                "SELECT COUNT(*) AS n FROM resource_requests WHERE status='fulfilled'"
            ).fetchone()["n"]
            consents = conn.execute(
                "SELECT COUNT(*) AS n FROM consents WHERE status='accepted'"
            ).fetchone()["n"]
            donors = conn.execute(
                "SELECT COUNT(DISTINCT donor_user_id) AS n FROM consents WHERE status='accepted'"
            ).fetchone()["n"]
            offered = conn.execute(
                """SELECT COALESCE(SUM(cores),0) AS cores,
                          COALESCE(SUM(memory_mb),0) AS memory_mb,
                          COALESCE(SUM(gpus),0) AS gpus
                   FROM consents WHERE status='accepted'"""
            ).fetchone()
            recent = conn.execute(
                """SELECT r.id, r.title, r.status, r.kernel, r.chunks, r.job_id, r.created_at,
                          u.username AS requester_name,
                          (SELECT COUNT(*) FROM consents c WHERE c.request_id=r.id AND c.status='accepted') AS consent_count
                   FROM resource_requests r
                   JOIN users u ON u.id = r.requester_id
                   ORDER BY r.created_at DESC LIMIT 20"""
            ).fetchall()
        return {
            "users": users,
            "requests_open": open_n,
            "requests_fulfilled": fulfilled,
            "consents_accepted": consents,
            "unique_donors": donors,
            "offered_cores": int(offered["cores"]),
            "offered_memory_mb": int(offered["memory_mb"]),
            "offered_gpus": int(offered["gpus"]),
            "recent_requests": [dict(r) for r in recent],
        }
