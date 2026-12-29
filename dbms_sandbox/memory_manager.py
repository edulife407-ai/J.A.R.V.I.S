# dbms_sandbox/memory_manager.py
"""
JARVIS DBMS PHASE 2 — IDENTITY MARKDOWN LAYER + TYPED MEMORY GOVERNANCE.
- Zero-RAM Markdown identity files: identity/SOUL.md, identity/USER.md, identity/MEMORY.md
- Deterministic Memory Validation, Confidence Tiers, Deduplication & Conflict Linking
- Full User Controls: inspect, approve, correct (supersede), expire, and forget
- Fallback Switch: ENABLE_LONG_TERM_MEMORY (falls back cleanly to Markdown-only identity)
"""
import os
import re
import json
import sqlite3
from datetime import datetime

from db_engine import JarvisDB, utc_now, new_id, SANDBOX_DIR

DEFAULT_IDENTITY_DIR = os.path.join(SANDBOX_DIR, "identity")

VALID_KINDS = {"semantic", "episodic", "procedural", "prospective", "reference"}
VALID_SENSITIVITIES = {"normal", "sensitive"}
VALID_STATUSES = {"active", "provisional", "superseded", "disputed", "archived", "deleted"}

AUTO_STORE_THRESHOLD = 0.90
PROVISIONAL_THRESHOLD = 0.80

DEFAULT_SOUL_MD = """# SOUL.md — J.A.R.V.I.S.
- Calm, sharp, grounded local Windows assistant. Subtle dry wit when natural; never preachy or robotic.
- Keep status replies to 1–2 crisp sentences. Expand only when explaining code, steps, or data.
- Be proactive when useful: flag high RAM/battery, upcoming reminders, or risky actions before acting.
- Never claim an action worked unless a tool confirmed it; say "I don't know" instead of guessing.
"""

DEFAULT_USER_MD = """# USER.md — Profile & Environment
- Location: Kolkata, India (Asia/Kolkata, IST)
- Machine: Windows laptop, 16 GB RAM, RTX 3050 (4 GB VRAM), local Ollama (Spark-X2.6-4B)
- Workspace: D:\\Jarvis_Files (keep active files inside here)
- Focus: Class 12 & 2027 JEE prep, building J.A.R.V.I.S. (Python/VS Code), Blender, photography, 5K/10K running
- Style: Intuitive analogies before formulas; smallest clean code diffs
"""

DEFAULT_MEMORY_MD = """# MEMORY.md — Pinned Standing Rules
- Never auto-click Place Order, Buy Now, Pay Now, or Proceed to Buy — always pause for confirmation.
- Deleted files always go to the Windows Recycle Bin, never permanent delete.
- Keep local GPU/RAM light when Brave, VS Code, or Blender are running.
"""


def normalize_key(subject: str | None, content: str) -> str:
    base = (subject or content[:60]).lower().strip()
    base = re.sub(r"[^a-z0-9]+", "_", base).strip("_")
    return base[:80] or "general_fact"


class MemoryManager:
    def __init__(self, db: JarvisDB, identity_dir: str = DEFAULT_IDENTITY_DIR):
        self.db = db
        self.switchboard = db.switchboard
        self.identity_dir = os.path.abspath(identity_dir)
        self._ensure_identity_files()

    # -----------------------------------------------------------------
    # 1. ZERO-RAM MARKDOWN IDENTITY LAYER
    # -----------------------------------------------------------------
    def _ensure_identity_files(self) -> None:
        os.makedirs(self.identity_dir, exist_ok=True)
        defaults = {
            "SOUL.md": DEFAULT_SOUL_MD,
            "USER.md": DEFAULT_USER_MD,
            "MEMORY.md": DEFAULT_MEMORY_MD,
        }
        for fname, body in defaults.items():
            fpath = os.path.join(self.identity_dir, fname)
            if not os.path.exists(fpath):
                with open(fpath, "w", encoding="utf-8") as f:
                    f.write(body.strip() + "\n")

    def load_identity_bundle(self) -> str:
        """Reads SOUL.md, USER.md, and MEMORY.md (~2 KB total) in <0.5 ms."""
        sections = []
        for fname in ("SOUL.md", "USER.md", "MEMORY.md"):
            fpath = os.path.join(self.identity_dir, fname)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    txt = f.read().strip()
                if txt:
                    sections.append(txt)
            except OSError:
                continue
        return "\n\n".join(sections)

    def pin_to_memory_md(self, bullet_line: str) -> bool:
        clean = bullet_line.strip()
        if not clean:
            return False
        if not clean.startswith("- "):
            clean = f"- {clean}"
        fpath = os.path.join(self.identity_dir, "MEMORY.md")
        existing = ""
        if os.path.exists(fpath):
            with open(fpath, "r", encoding="utf-8") as f:
                existing = f.read()
        if clean.lower() in existing.lower():
            return False
        with open(fpath, "a", encoding="utf-8") as f:
            f.write(clean + "\n")
        return True

    # -----------------------------------------------------------------
    # 2. DETERMINISTIC VALIDATION & GOVERNANCE PIPELINE
    # -----------------------------------------------------------------
    def _use_memory_db(self) -> bool:
        return (
            self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE")
            and self.switchboard.is_enabled("ENABLE_LONG_TERM_MEMORY")
        )

    def _write_audit(
        self,
        conn: sqlite3.Connection,
        actor: str,
        action: str,
        target_id: str,
        before_summary: str | None,
        after_summary: str | None,
        source_ref: str | None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_log (id, actor, action, target_id, before_summary, after_summary, source_ref, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (new_id("aud"), actor, action, target_id, before_summary, after_summary, source_ref, utc_now()),
        )

    def propose_and_store(
        self,
        kind: str,
        content: str,
        confidence: float,
        subject: str | None = None,
        normalized_key: str | None = None,
        source_message_id: str | None = None,
        source_event_id: str | None = None,
        sensitivity: str = "normal",
        expires_at: str | None = None,
        metadata: dict | None = None,
        user_approved: bool = False,
        actor: str = "memory_manager",
    ) -> dict:
        """
        Validates, deduplicates, checks conflicts, and commits a candidate memory.
        Returns an explicit decision dict: {'decision': ..., 'memory_id': ..., 'reason': ...}
        """
        if not self._use_memory_db():
            return {"decision": "skipped_disabled", "reason": "ENABLE_LONG_TERM_MEMORY or DB persistence is OFF."}

        k = (kind or "").strip().lower()
        if k not in VALID_KINDS:
            return {"decision": "rejected", "reason": f"Invalid memory kind '{kind}'."}

        clean_content = (content or "").strip()
        if len(clean_content) < 3 or len(clean_content) > 2000:
            return {"decision": "rejected", "reason": "Content length must be between 3 and 2000 chars."}

        sens = (sensitivity or "normal").strip().lower()
        if sens not in VALID_SENSITIVITIES:
            return {"decision": "rejected", "reason": f"Invalid sensitivity '{sensitivity}'."}

        try:
            conf = float(confidence)
        except (TypeError, ValueError):
            return {"decision": "rejected", "reason": "Confidence must be a float between 0.0 and 1.0."}
        if not (0.0 <= conf <= 1.0):
            return {"decision": "rejected", "reason": f"Confidence {conf} out of range [0.0, 1.0]."}

        if not source_message_id and not source_event_id and not user_approved:
            return {"decision": "rejected", "reason": "Missing provenance: requires source_message_id, source_event_id, or user_approved=True."}

        if sens == "sensitive" and not user_approved:
            return {"decision": "approval_required", "reason": "Sensitive memory requires explicit user approval."}

        if conf < PROVISIONAL_THRESHOLD and not user_approved:
            return {"decision": "discarded_low_confidence", "reason": f"Confidence {conf:.2f} < {PROVISIONAL_THRESHOLD:.2f}."}

        clean_exp = None
        if expires_at is not None and str(expires_at).strip():
            raw_exp = str(expires_at).strip()
            try:
                datetime.fromisoformat(raw_exp.replace("Z", "+00:00"))
            except ValueError:
                return {"decision": "rejected", "reason": f"Invalid expires_at ISO-8601 timestamp '{raw_exp}'."}
            clean_exp = raw_exp

        target_status = "active" if (conf >= AUTO_STORE_THRESHOLD or user_approved) else "provisional"
        nkey = normalize_key(normalized_key or subject, clean_content)
        now = utc_now()
        source_ref = source_message_id or source_event_id or "user_direct"

        try:
            with self.db.connect() as conn:
                if source_message_id:
                    exists_m = conn.execute("SELECT 1 FROM messages WHERE id = ?", (source_message_id,)).fetchone()
                    if not exists_m:
                        return {"decision": "rejected", "reason": f"source_message_id '{source_message_id}' does not exist."}
                if source_event_id:
                    exists_e = conn.execute("SELECT 1 FROM tool_events WHERE id = ?", (source_event_id,)).fetchone()
                    if not exists_e:
                        return {"decision": "rejected", "reason": f"source_event_id '{source_event_id}' does not exist."}

                existing_rows = conn.execute(
                    """
                    SELECT id, content, confidence, status
                    FROM memories
                    WHERE normalized_key = ? AND status IN ('active', 'provisional', 'disputed')
                    ORDER BY updated_at DESC
                    """,
                    (nkey,),
                ).fetchall()

                for row in existing_rows:
                    if row["content"].strip().lower() == clean_content.lower():
                        new_conf = max(float(row["confidence"]), conf)
                        new_status = "active" if new_conf >= AUTO_STORE_THRESHOLD else row["status"]
                        conn.execute(
                            "UPDATE memories SET confidence = ?, status = ?, updated_at = ? WHERE id = ?",
                            (new_conf, new_status, now, row["id"]),
                        )
                        self._write_audit(
                            conn, actor, "deduplicated_reinforce", row["id"],
                            f"conf={row['confidence']}", f"conf={new_conf}, status={new_status}", source_ref,
                        )
                        self.switchboard.record_success("ENABLE_LONG_TERM_MEMORY")
                        return {
                            "decision": "deduplicated",
                            "memory_id": row["id"],
                            "status": new_status,
                            "confidence": new_conf,
                        }

                # Direct user updates replace the old fact cleanly; background guesses flag a conflict
                has_conflict = len(existing_rows) > 0
                auto_supersede = has_conflict and user_approved
                final_status = "active" if auto_supersede else ("disputed" if has_conflict else target_status)
                mid = new_id("mem")
                meta_str = json.dumps(metadata or {})

                conn.execute(
                    """
                    INSERT INTO memories
                        (id, kind, subject, content, normalized_key, source_message_id, source_event_id,
                         confidence, sensitivity, status, valid_from, expires_at, created_at, updated_at, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mid, k, subject, clean_content, nkey, source_message_id, source_event_id,
                        conf, sens, final_status, now, clean_exp, now, now, meta_str,
                    ),
                )

                conflict_ids = []
                if has_conflict:
                    next_old_status = "superseded" if auto_supersede else "disputed"
                    link_rel = "supersedes" if auto_supersede else "contradicts"
                    for old_row in existing_rows:
                        conflict_ids.append(old_row["id"])
                        conn.execute(
                            "UPDATE memories SET status = ?, updated_at = ? WHERE id = ?",
                            (next_old_status, now, old_row["id"]),
                        )
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO memory_links (id, from_memory_id, to_memory_id, relation, created_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (new_id("lnk"), mid, old_row["id"], link_rel, now),
                        )

                audit_action = (
                    "updated_supersede" if auto_supersede
                    else ("created_conflict" if has_conflict else f"created_{final_status}")
                )
                self._write_audit(conn, actor, audit_action, mid, None, clean_content[:200], source_ref)

            self.switchboard.record_success("ENABLE_LONG_TERM_MEMORY")
            if auto_supersede:
                return {
                    "decision": "updated",
                    "memory_id": mid,
                    "status": "active",
                    "superseded": conflict_ids,
                    "normalized_key": nkey,
                }
            if has_conflict:
                return {
                    "decision": "conflict_detected",
                    "memory_id": mid,
                    "status": "disputed",
                    "conflicts_with": conflict_ids,
                    "reason": f"Conflicts with existing fact(s) on key '{nkey}'; both marked disputed.",
                }
            return {"decision": "stored", "memory_id": mid, "status": final_status, "normalized_key": nkey}

        except sqlite3.Error as e:
            self.switchboard.record_failure("ENABLE_LONG_TERM_MEMORY", str(e))
            return {"decision": "error", "reason": str(e)}

    # -----------------------------------------------------------------
    # 3. USER GOVERNANCE CONTROLS (INSPECT, CORRECT, APPROVE, FORGET)
    # -----------------------------------------------------------------
    def list_memories(
        self,
        statuses: tuple[str, ...] = ("active", "provisional", "disputed"),
        kind: str | None = None,
        limit: int = 25,
    ) -> list[dict]:
        if not self._use_memory_db():
            return []
        try:
            placeholders = ",".join("?" for _ in statuses)
            params: list = list(statuses)
            where = f"status IN ({placeholders})"
            if kind:
                where += " AND kind = ?"
                params.append(kind)
            params.append(int(limit))

            with self.db.connect() as conn:
                rows = conn.execute(
                    f"""
                    SELECT id, kind, subject, content, normalized_key, confidence, sensitivity,
                           status, source_message_id, source_event_id, expires_at, created_at, updated_at
                    FROM memories
                    WHERE {where}
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    params,
                ).fetchall()
            self.switchboard.record_success("ENABLE_LONG_TERM_MEMORY")
            return [dict(r) for r in rows]
        except sqlite3.Error as e:
            self.switchboard.record_failure("ENABLE_LONG_TERM_MEMORY", str(e))
            return []

    def correct_memory(self, old_memory_id: str, new_content: str, actor: str = "user") -> dict:
        """
        Replaces an incorrect or outdated memory cleanly: marks the old one 'superseded',
        stores the corrected one as 'active' (confidence=1.0), and links them via 'supersedes'.
        """
        if not self._use_memory_db():
            return {"ok": False, "reason": "Memory DB is disabled."}
        clean = (new_content or "").strip()
        if len(clean) < 3:
            return {"ok": False, "reason": "Corrected content is too short."}

        now = utc_now()
        try:
            with self.db.connect() as conn:
                old = conn.execute("SELECT * FROM memories WHERE id = ?", (old_memory_id,)).fetchone()
                if not old:
                    return {"ok": False, "reason": f"Memory '{old_memory_id}' not found."}

                new_mid = new_id("mem")
                conn.execute(
                    "UPDATE memories SET status = 'superseded', updated_at = ? WHERE id = ?",
                    (now, old_memory_id),
                )
                conn.execute(
                    """
                    INSERT INTO memories
                        (id, kind, subject, content, normalized_key, source_message_id, source_event_id,
                         confidence, sensitivity, status, valid_from, expires_at, created_at, updated_at, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1.0, ?, 'active', ?, ?, ?, ?, ?)
                    """,
                    (
                        new_mid, old["kind"], old["subject"], clean, old["normalized_key"],
                        old["source_message_id"], old["source_event_id"], old["sensitivity"],
                        now, old["expires_at"], now, now, old["metadata_json"],
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO memory_links (id, from_memory_id, to_memory_id, relation, created_at)
                    VALUES (?, ?, ?, 'supersedes', ?)
                    """,
                    (new_id("lnk"), new_mid, old_memory_id, now),
                )
                self._write_audit(
                    conn, actor, "corrected_supersede", new_mid,
                    old["content"][:160], clean[:160], old_memory_id,
                )
            return {"ok": True, "old_memory_id": old_memory_id, "new_memory_id": new_mid}
        except sqlite3.Error as e:
            self.switchboard.record_failure("ENABLE_LONG_TERM_MEMORY", str(e))
            return {"ok": False, "reason": str(e)}

    def update_memory_status(self, memory_id: str, new_status: str, actor: str = "user") -> bool:
        if new_status not in VALID_STATUSES or not self._use_memory_db():
            return False
        now = utc_now()
        try:
            with self.db.connect() as conn:
                old = conn.execute("SELECT status, content FROM memories WHERE id = ?", (memory_id,)).fetchone()
                if not old:
                    return False
                conn.execute(
                    "UPDATE memories SET status = ?, updated_at = ? WHERE id = ?",
                    (new_status, now, memory_id),
                )
                self._write_audit(
                    conn, actor, f"status_{new_status}", memory_id,
                    old["status"], new_status, old["content"][:120],
                )
            return True
        except sqlite3.Error as e:
            self.switchboard.record_failure("ENABLE_LONG_TERM_MEMORY", str(e))
            return False

    def expire_stale_memories(self, now_iso: str | None = None) -> int:
        if not self._use_memory_db():
            return 0
        cutoff = now_iso or utc_now()
        try:
            with self.db.connect() as conn:
                cur = conn.execute(
                    """
                    UPDATE memories
                    SET status = 'archived', updated_at = ?
                    WHERE expires_at IS NOT NULL AND expires_at <= ? AND status IN ('active', 'provisional')
                    """,
                    (cutoff, cutoff),
                )
                return cur.rowcount
        except sqlite3.Error as e:
            self.switchboard.record_failure("ENABLE_LONG_TERM_MEMORY", str(e))
            return 0

    def get_recent_active(
        self,
        limit: int = 4,
        kinds: tuple[str, ...] = ("prospective", "procedural", "semantic"),
    ) -> list[dict]:
        """Returns the most recent non-expired active facts for always-on situational awareness."""
        if not self._use_memory_db():
            return []
        try:
            now_iso = utc_now()
            k_ph = ",".join("?" for _ in kinds)
            with self.db.connect() as conn:
                rows = conn.execute(
                    f"""
                    SELECT id, kind, subject, content, updated_at
                    FROM memories
                    WHERE status = 'active'
                      AND sensitivity = 'normal'
                      AND kind IN ({k_ph})
                      AND (expires_at IS NULL OR expires_at > ?)
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (*kinds, now_iso, int(limit)),
                ).fetchall()
            return [dict(r) for r in rows]
        except sqlite3.Error as e:
            self.switchboard.record_failure("ENABLE_LONG_TERM_MEMORY", str(e))
            return []

    def resolve_review(self, mem_id: str, approve: bool, actor: str = "user_cli") -> str:
        """Approves or dismisses a provisional/disputed memory atomically."""
        if not self._use_memory_db():
            return "Memory DB persistence is OFF."
        now = utc_now()
        try:
            with self.db.connect() as conn:
                row = conn.execute(
                    "SELECT id, status, normalized_key, content FROM memories WHERE id = ?",
                    (mem_id,),
                ).fetchone()
                if not row:
                    return f"Memory '{mem_id}' not found."

                nkey = row["normalized_key"]
                if approve:
                    conn.execute(
                        "UPDATE memories SET status = 'active', updated_at = ? WHERE id = ?",
                        (now, mem_id),
                    )
                    self._write_audit(
                        conn, actor, "status_active", mem_id,
                        row["status"], "active", row["content"][:120],
                    )
                    superseded = 0
                    if nkey:
                        others = conn.execute(
                            "SELECT id, status, content FROM memories WHERE normalized_key = ? AND id != ? AND status IN ('active', 'disputed')",
                            (nkey, mem_id),
                        ).fetchall()
                        for o in others:
                            conn.execute(
                                "UPDATE memories SET status = 'superseded', updated_at = ? WHERE id = ?",
                                (now, o["id"]),
                            )
                            self._write_audit(
                                conn, actor, "status_superseded", o["id"],
                                o["status"], "superseded", o["content"][:120],
                            )
                            superseded += 1
                    self.switchboard.record_success("ENABLE_LONG_TERM_MEMORY")
                    extra = f" (superseded {superseded} conflicting row(s))" if superseded else ""
                    return f"✅ Approved [{mem_id}] -> active{extra}."

                was_disputed = row["status"] == "disputed"
                conn.execute(
                    "UPDATE memories SET status = 'deleted', updated_at = ? WHERE id = ?",
                    (now, mem_id),
                )
                self._write_audit(
                    conn, actor, "status_deleted", mem_id,
                    row["status"], "deleted", row["content"][:120],
                )
                restored = ""
                if was_disputed and nkey:
                    peers = conn.execute(
                        "SELECT id, status, content FROM memories WHERE normalized_key = ? AND id != ? AND status = 'disputed'",
                        (nkey, mem_id),
                    ).fetchall()
                    if len(peers) == 1:
                        pid = peers[0]["id"]
                        conn.execute(
                            "UPDATE memories SET status = 'active', updated_at = ? WHERE id = ?",
                            (now, pid),
                        )
                        self._write_audit(
                            conn, actor, "status_active", pid,
                            peers[0]["status"], "active", peers[0]["content"][:120],
                        )
                        restored = f" (restored [{pid}] -> active)"
                self.switchboard.record_success("ENABLE_LONG_TERM_MEMORY")
                return f"🗑️  Dismissed [{mem_id}] -> deleted{restored}."
        except sqlite3.Error as e:
            self.switchboard.record_failure("ENABLE_LONG_TERM_MEMORY", str(e))
            return f"ERROR: Could not resolve '{mem_id}' right now ({e})."
