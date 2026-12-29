# dbms_sandbox/db_engine.py
"""
JARVIS DBMS PHASE 0 + PHASE 1 ENGINE (ISOLATED SANDBOX).
- Authoritative SQLite store (WAL mode, foreign keys, busy_timeout=5000, UTC timestamps)
- Numbered SQL migration runner with SHA-256 checksum validation
- Phase 1 Repositories: conversations, messages, tool_events (with idempotency guard)
- Safe live WAL backup via SQLite's online Connection.backup() API + integrity checks
- Automatic fallback to thread-safe RAM-only ledger when ENABLE_DB_PERSISTENCE is OFF
"""
import os
import json
import uuid
import hashlib
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from db_flags import SafetySwitchboard

SANDBOX_DIR = os.path.dirname(os.path.abspath(__file__))


def _resolve_local_data_root() -> str:
    """Keep active SQLite WAL files outside OneDrive to avoid sync locks and corruption."""
    if os.path.isdir(r"D:\Jarvis_Files"):
        return r"D:\Jarvis_Files\dbms_sandbox"
    local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(local_app, "Jarvis", "dbms_sandbox")


LOCAL_DATA_ROOT = _resolve_local_data_root()
DEFAULT_DB_PATH = os.path.join(LOCAL_DATA_ROOT, "data", "jarvis_sandbox.sqlite3")
DEFAULT_MIGRATIONS_DIR = os.path.join(SANDBOX_DIR, "migrations")
DEFAULT_BACKUP_DIR = os.path.join(LOCAL_DATA_ROOT, "backups")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class JarvisDB:
    def __init__(
        self,
        db_path: str = DEFAULT_DB_PATH,
        migrations_dir: str = DEFAULT_MIGRATIONS_DIR,
        backup_dir: str = DEFAULT_BACKUP_DIR,
        switchboard: SafetySwitchboard | None = None,
    ):
        self.db_path = os.path.abspath(db_path)
        self.migrations_dir = os.path.abspath(migrations_dir)
        self.backup_dir = os.path.abspath(backup_dir)
        self.switchboard = switchboard or SafetySwitchboard()

        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        os.makedirs(self.backup_dir, exist_ok=True)

        # Thread-safe RAM fallback (activates automatically if DB flag is OFF or trips)
        self._ram_lock = threading.Lock()
        self._ram_conversations: dict[str, dict] = {}
        self._ram_messages: list[dict] = []
        self._ram_events: dict[str, dict] = {}
        self._ram_idempotency: dict[str, str] = {}

        if self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE"):
            self._configure_wal()
            self.apply_migrations()

    # -----------------------------------------------------------------
    # CONNECTION & MIGRATIONS (PHASE 0)
    # -----------------------------------------------------------------
    def _configure_wal(self) -> None:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            conn.commit()
        finally:
            conn.close()

    @contextmanager
    def connect(self):
        """Yields a short-lived, thread-safe SQLite connection with strict PRAGMAs."""
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def apply_migrations(self) -> list[str]:
        """Applies numbered .sql files in migrations/ once and verifies SHA-256 checksums."""
        applied_now: list[str] = []
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    checksum TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                );
                """
            )
            existing = {
                row["version"]: row["checksum"]
                for row in conn.execute("SELECT version, checksum FROM schema_migrations").fetchall()
            }

            if not os.path.isdir(self.migrations_dir):
                return applied_now

            sql_files = sorted(f for f in os.listdir(self.migrations_dir) if f.endswith(".sql"))
            for fname in sql_files:
                fpath = os.path.join(self.migrations_dir, fname)
                with open(fpath, "r", encoding="utf-8") as f:
                    sql_text = f.read()
                checksum = hashlib.sha256(sql_text.encode("utf-8")).hexdigest()

                if fname in existing:
                    if existing[fname] != checksum:
                        raise RuntimeError(
                            f"Migration checksum mismatch for '{fname}'! Never edit an already-applied migration."
                        )
                    continue

                conn.executescript(sql_text)
                conn.execute(
                    "INSERT INTO schema_migrations (version, checksum, applied_at) VALUES (?, ?, ?)",
                    (fname, checksum, utc_now()),
                )
                applied_now.append(fname)

        return applied_now

    def verify_integrity(self, target_db_path: str | None = None) -> dict:
        path = target_db_path or self.db_path
        if not os.path.isfile(path):
            return {
                "ok": False,
                "integrity_check": ["missing_file"],
                "foreign_key_violations": 0,
                "journal_mode": "unknown",
            }
        conn = sqlite3.connect(path, timeout=10.0)
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            ic = [r[0] for r in conn.execute("PRAGMA integrity_check;").fetchall()]
            fk = conn.execute("PRAGMA foreign_key_check;").fetchall()
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            return {
                "ok": (ic == ["ok"] and len(fk) == 0),
                "integrity_check": ic,
                "foreign_key_violations": len(fk),
                "journal_mode": mode,
            }
        finally:
            conn.close()

    def create_backup(self, tag: str = "manual") -> dict:
        """
        Safe online backup using SQLite's Connection.backup() API.
        Captures active WAL writes cleanly without corrupting the snapshot.
        """
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
        safe_tag = "".join(c for c in tag if c.isalnum() or c in ("_", "-")) or "backup"
        dest_path = os.path.join(self.backup_dir, f"jarvis_{safe_tag}_{stamp}.sqlite3")

        src = None
        dst = None
        try:
            src = sqlite3.connect(self.db_path, timeout=10.0)
            dst = sqlite3.connect(dest_path)
            src.backup(dst)
        except Exception:
            if dst is not None:
                try:
                    dst.close()
                except Exception:
                    pass
                dst = None
            if os.path.exists(dest_path):
                try:
                    os.remove(dest_path)
                except OSError:
                    pass
            raise
        finally:
            if dst is not None:
                dst.close()
            if src is not None:
                src.close()

        check = self.verify_integrity(dest_path)
        return {
            "backup_path": dest_path,
            "sha256": file_sha256(dest_path),
            "size_bytes": os.path.getsize(dest_path),
            "integrity": check,
        }

    # -----------------------------------------------------------------
    # PHASE 1: CONVERSATIONS, MESSAGES & TOOL EVENTS (WITH RAM FALLBACK)
    # -----------------------------------------------------------------
    def _use_db(self) -> bool:
        return self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE")

    def create_conversation(self, title: str = "Sandbox Session", conv_id: str | None = None) -> dict:
        cid = conv_id or new_id("conv")
        now = utc_now()
        record = {"id": cid, "title": title, "created_at": now, "updated_at": now, "status": "active"}

        if self._use_db():
            try:
                with self.connect() as conn:
                    conn.execute(
                        "INSERT INTO conversations (id, title, created_at, updated_at, status) VALUES (?, ?, ?, ?, ?)",
                        (cid, title, now, now, "active"),
                    )
                self.switchboard.record_success("ENABLE_DB_PERSISTENCE")
                return {"storage": "sqlite", **record}
            except sqlite3.Error as e:
                self.switchboard.record_failure("ENABLE_DB_PERSISTENCE", str(e))

        with self._ram_lock:
            self._ram_conversations[cid] = record
        return {"storage": "ram_fallback", **record}

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        model: str | None = None,
        token_count: int | None = None,
        metadata: dict | None = None,
    ) -> dict:
        mid = new_id("msg")
        now = utc_now()
        meta_str = json.dumps(metadata or {})
        record = {
            "id": mid,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "created_at": now,
            "model": model,
            "token_count": token_count,
            "metadata_json": meta_str,
        }

        if self._use_db():
            try:
                with self.connect() as conn:
                    conn.execute(
                        """
                        INSERT INTO messages
                            (id, conversation_id, role, content, created_at, model, token_count, metadata_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (mid, conversation_id, role, content, now, model, token_count, meta_str),
                    )
                    conn.execute(
                        "UPDATE conversations SET updated_at = ? WHERE id = ?",
                        (now, conversation_id),
                    )
                self.switchboard.record_success("ENABLE_DB_PERSISTENCE")
                return {"storage": "sqlite", **record}
            except sqlite3.Error as e:
                self.switchboard.record_failure("ENABLE_DB_PERSISTENCE", str(e))

        with self._ram_lock:
            self._ram_messages.append(record)
        return {"storage": "ram_fallback", **record}

    def get_messages(self, conversation_id: str, limit: int = 20) -> list[dict]:
        if self._use_db():
            try:
                with self.connect() as conn:
                    rows = conn.execute(
                        """
                        SELECT id, conversation_id, role, content, created_at, model, token_count, metadata_json
                        FROM messages
                        WHERE conversation_id = ?
                        ORDER BY created_at DESC, rowid DESC
                        LIMIT ?
                        """,
                        (conversation_id, int(limit)),
                    ).fetchall()
                self.switchboard.record_success("ENABLE_DB_PERSISTENCE")
                return [dict(r) for r in reversed(rows)]
            except sqlite3.Error as e:
                self.switchboard.record_failure("ENABLE_DB_PERSISTENCE", str(e))

        with self._ram_lock:
            msgs = [m for m in self._ram_messages if m["conversation_id"] == conversation_id]
            return msgs[-limit:]

    def record_tool_event(
        self,
        tool_name: str,
        input_args: dict,
        status: str = "started",
        conversation_id: str | None = None,
        task_id: str | None = None,
        output_data: dict | str | None = None,
        error_text: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict:
        """
        Records a tool call atomically. If `idempotency_key` already exists,
        refuses to duplicate and returns the previously recorded event instead.
        """
        eid = new_id("evt")
        now = utc_now()
        in_str = json.dumps(input_args or {})
        out_str = json.dumps(output_data) if output_data is not None else None
        finished = now if status in ("succeeded", "failed", "skipped", "denied") else None

        if self._use_db():
            try:
                with self.connect() as conn:
                    if idempotency_key:
                        prev = conn.execute(
                            "SELECT * FROM tool_events WHERE idempotency_key = ?",
                            (idempotency_key,),
                        ).fetchone()
                        if prev:
                            return {"storage": "sqlite", "duplicate": True, "event": dict(prev)}

                    conn.execute(
                        """
                        INSERT INTO tool_events
                            (id, conversation_id, task_id, tool_name, input_json, output_json,
                             status, started_at, finished_at, error_text, idempotency_key)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            eid, conversation_id, task_id, tool_name, in_str, out_str,
                            status, now, finished, error_text, idempotency_key,
                        ),
                    )
                self.switchboard.record_success("ENABLE_DB_PERSISTENCE")
                return {
                    "storage": "sqlite",
                    "duplicate": False,
                    "event": {
                        "id": eid,
                        "tool_name": tool_name,
                        "status": status,
                        "idempotency_key": idempotency_key,
                    },
                }
            except sqlite3.IntegrityError:
                if idempotency_key:
                    with self.connect() as conn:
                        prev = conn.execute(
                            "SELECT * FROM tool_events WHERE idempotency_key = ?",
                            (idempotency_key,),
                        ).fetchone()
                        if prev:
                            return {"storage": "sqlite", "duplicate": True, "event": dict(prev)}
                raise
            except sqlite3.Error as e:
                self.switchboard.record_failure("ENABLE_DB_PERSISTENCE", str(e))

        with self._ram_lock:
            if idempotency_key and idempotency_key in self._ram_idempotency:
                prev_id = self._ram_idempotency[idempotency_key]
                return {"storage": "ram_fallback", "duplicate": True, "event": self._ram_events[prev_id]}
            ev = {
                "id": eid,
                "conversation_id": conversation_id,
                "tool_name": tool_name,
                "input_json": in_str,
                "output_json": out_str,
                "status": status,
                "started_at": now,
                "finished_at": finished,
                "error_text": error_text,
                "idempotency_key": idempotency_key,
            }
            self._ram_events[eid] = ev
            if idempotency_key:
                self._ram_idempotency[idempotency_key] = eid
            return {"storage": "ram_fallback", "duplicate": False, "event": ev}

    def finish_tool_event(
        self,
        event_id: str,
        status: str,
        output_data: dict | str | None = None,
        error_text: str | None = None,
    ) -> bool:
        now = utc_now()
        out_str = json.dumps(output_data) if output_data is not None else None

        if self._use_db():
            try:
                with self.connect() as conn:
                    cur = conn.execute(
                        """
                        UPDATE tool_events
                        SET status = ?, output_json = ?, error_text = ?, finished_at = ?
                        WHERE id = ?
                        """,
                        (status, out_str, error_text, now, event_id),
                    )
                self.switchboard.record_success("ENABLE_DB_PERSISTENCE")
                return cur.rowcount > 0
            except sqlite3.Error as e:
                self.switchboard.record_failure("ENABLE_DB_PERSISTENCE", str(e))

        with self._ram_lock:
            if event_id in self._ram_events:
                self._ram_events[event_id].update(
                    {"status": status, "output_json": out_str, "error_text": error_text, "finished_at": now}
                )
                return True
        return False

    def quick_check(self) -> tuple[bool, str]:
        if not self._use_db():
            return True, "skipped_db_off"
        try:
            with self.connect() as conn:
                rows = conn.execute("PRAGMA quick_check").fetchall()
            msgs = [str(r[0]) for r in rows] if rows else ["empty"]
            ok = (len(msgs) == 1 and msgs[0].lower() == "ok")
            if not ok:
                self.switchboard.record_failure("ENABLE_DB_PERSISTENCE", "; ".join(msgs)[:200])
            return ok, "; ".join(msgs)[:120]
        except sqlite3.Error as e:
            self.switchboard.record_failure("ENABLE_DB_PERSISTENCE", str(e))
            return False, str(e)[:120]

    def checkpoint_wal(self) -> dict:
        if not self._use_db():
            return {"ok": False, "reason": "db_off"}
        try:
            with self.connect() as conn:
                row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            busy, log_p, ckpt_p = (int(row[0]), int(row[1]), int(row[2])) if row else (1, 0, 0)
            return {"ok": (busy == 0), "busy": busy, "log_pages": log_p, "checkpointed": ckpt_p}
        except sqlite3.Error as e:
            return {"ok": False, "reason": str(e)}

    def get_active_conversation_id(self) -> str | None:
        if self._use_db():
            try:
                with self.connect() as conn:
                    row = conn.execute(
                        "SELECT id FROM conversations WHERE status = 'active' ORDER BY updated_at DESC LIMIT 1"
                    ).fetchone()
                if row:
                    return row["id"]
            except sqlite3.Error as e:
                self.switchboard.record_failure("ENABLE_DB_PERSISTENCE", str(e))
        with self._ram_lock:
            active = [c for c in self._ram_conversations.values() if c.get("status") == "active"]
            active.sort(key=lambda c: c.get("updated_at", ""), reverse=True)
            return active[0]["id"] if active else None

    def archive_conversation(self, conversation_id: str) -> None:
        now = utc_now()
        if self._use_db():
            try:
                with self.connect() as conn:
                    conn.execute(
                        "UPDATE conversations SET status = 'archived', updated_at = ? WHERE id = ?",
                        (now, conversation_id),
                    )
                return
            except sqlite3.Error as e:
                self.switchboard.record_failure("ENABLE_DB_PERSISTENCE", str(e))
        with self._ram_lock:
            if conversation_id in self._ram_conversations:
                self._ram_conversations[conversation_id]["status"] = "archived"
                self._ram_conversations[conversation_id]["updated_at"] = now

    def get_counts(self) -> dict:
        if self._use_db():
            try:
                with self.connect() as conn:
                    return {
                        "conversations": conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0],
                        "messages": conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0],
                        "tool_events": conn.execute("SELECT COUNT(*) FROM tool_events").fetchone()[0],
                        "memories": conn.execute(
                            "SELECT COUNT(*) FROM memories WHERE status IN ('active', 'provisional', 'disputed')"
                        ).fetchone()[0],
                    }
            except sqlite3.Error as e:
                self.switchboard.record_failure("ENABLE_DB_PERSISTENCE", str(e))
        with self._ram_lock:
            return {
                "conversations": len(self._ram_conversations),
                "messages": len(self._ram_messages),
                "tool_events": len(self._ram_events),
                "memories": 0,
            }
