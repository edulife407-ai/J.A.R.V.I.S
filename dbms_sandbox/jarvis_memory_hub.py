# dbms_sandbox/jarvis_memory_hub.py
"""
JARVIS DBMS PHASE 5 — UNIFIED MEMORY HUB & CLI COMMAND FACADE.
Connects SafetySwitchboard, JarvisDB, MemoryManager, RetrievalEngine,
EvidencePackBuilder, IdleMemoryExtractor, and ScheduleManager with zero raw SQL here.
"""
import os
import sys
import json
from datetime import datetime
from typing import Callable

SANDBOX_DIR = os.path.dirname(os.path.abspath(__file__))
if SANDBOX_DIR not in sys.path:
    sys.path.insert(0, SANDBOX_DIR)

from db_flags import SafetySwitchboard
from db_engine import JarvisDB, DEFAULT_DB_PATH, DEFAULT_BACKUP_DIR
from memory_manager import MemoryManager, DEFAULT_IDENTITY_DIR
from retrieval_engine import RetrievalEngine
from evidence_and_extractor import (
    EvidencePackBuilder,
    IdleMemoryExtractor,
    DEFAULT_EXTRACTOR_MODEL,
    contains_secret,
    redact_secrets,
    sanitize_retrieved_text,
)
from scheduler_engine import ScheduleManager, IST

FLAG_ALIASES = {
    "db": "ENABLE_DB_PERSISTENCE",
    "persistence": "ENABLE_DB_PERSISTENCE",
    "enable_db_persistence": "ENABLE_DB_PERSISTENCE",
    "memory": "ENABLE_LONG_TERM_MEMORY",
    "mem": "ENABLE_LONG_TERM_MEMORY",
    "enable_long_term_memory": "ENABLE_LONG_TERM_MEMORY",
    "fts5": "ENABLE_FTS5_SEARCH",
    "search": "ENABLE_FTS5_SEARCH",
    "enable_fts5_search": "ENABLE_FTS5_SEARCH",
    "extractor": "ENABLE_AUTO_EXTRACTOR",
    "auto": "ENABLE_AUTO_EXTRACTOR",
    "enable_auto_extractor": "ENABLE_AUTO_EXTRACTOR",
}

SANDBOX_MEMORY_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Store or update a durable personal fact, preference, or rule in long-term memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "description": "Concise factual statement to remember."},
                    "subject": {"type": "string", "description": "Short reusable snake_case topic key, e.g. user_watch or jee_target."},
                    "kind": {
                        "type": "string",
                        "enum": ["semantic", "episodic", "procedural", "prospective", "reference"],
                    },
                },
                "required": ["fact"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "forget_fact",
            "description": "Delete a stored long-term memory matching a keyword query or exact mem_ ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keywords or exact mem_... ID to forget."},
                },
                "required": ["query"],
            },
        },
    },
]

SANDBOX_SCHEDULE_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "manage_schedule",
            "description": "Add, list, or cancel reminders and daily recurring routines (Asia/Kolkata time).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["add", "list", "cancel"]},
                    "title": {"type": "string", "description": "What to remind or schedule."},
                    "schedule_type": {"type": "string", "enum": ["once", "daily"]},
                    "in_minutes": {"type": "number", "description": "Minutes from now for relative one-time reminders."},
                    "time_ist": {"type": "string", "description": "IST time like '19:00', '7:30 pm', or '2026-11-30 06:00'."},
                    "query": {"type": "string", "description": "Schedule ID or keyword when cancelling."},
                },
                "required": ["action"],
            },
        },
    }
]


class JarvisMemoryHub:
    def __init__(
        self,
        db_path: str = DEFAULT_DB_PATH,
        backup_dir: str = DEFAULT_BACKUP_DIR,
        identity_dir: str = DEFAULT_IDENTITY_DIR,
        hardware_probe: Callable[[], dict] | None = None,
        llm_extractor_fn: Callable[[str], str] | None = None,
        model_name: str = DEFAULT_EXTRACTOR_MODEL,
        num_ctx: int = 3584,
        min_idle_seconds: float = 20.0,
        start_background_extractor: bool = True,
    ):
        self.switchboard = SafetySwitchboard(failure_threshold=3)
        self.db = JarvisDB(
            db_path=db_path,
            backup_dir=backup_dir,
            switchboard=self.switchboard,
        )
        self.backup_dir = backup_dir
        self._asked_review_ids: set[str] = set()
        self.hygiene_status = self.run_startup_hygiene(keep_daily=7)
        self.mm = MemoryManager(db=self.db, identity_dir=identity_dir)
        self.retrieval = RetrievalEngine(db=self.db)
        self.pack_builder = EvidencePackBuilder(retrieval=self.retrieval)
        self.scheduler = ScheduleManager(db=self.db)
        self.extractor = IdleMemoryExtractor(
            db=self.db,
            memory_manager=self.mm,
            llm_extractor_fn=llm_extractor_fn,
            hardware_probe=hardware_probe,
            min_idle_seconds=min_idle_seconds,
            model_name=model_name,
            num_ctx=num_ctx,
        )

        self.mm.expire_stale_memories()
        self.conversation_id = self._resume_or_create_conversation()

        if start_background_extractor:
            self.extractor.start(poll_sec=6.0)
            self.scheduler.start(poll_sec=10.0)

    def next_unsure_memory(self) -> dict | None:
        """Returns one unasked provisional/disputed memory so JARVIS asks once and never nags."""
        items = self.mm.list_memories(statuses=("provisional", "disputed"), limit=10)
        for m in items:
            if m["id"] not in self._asked_review_ids:
                self._asked_review_ids.add(m["id"])
                return m
        return None

    def quick_check(self) -> tuple[bool, str]:
        return self.db.quick_check()

    def ensure_daily_backup(self, keep_daily: int = 7) -> dict:
        if not self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE"):
            return {"action": "skipped", "pruned": 0}

        today_tag = f"daily_{datetime.now(IST).strftime('%Y%m%d')}"
        existing = []
        if os.path.isdir(self.backup_dir):
            existing = [
                f for f in os.listdir(self.backup_dir)
                if f.endswith(".sqlite3") and "daily_" in f
            ]

        action = "exists"
        if not any(today_tag in f for f in existing):
            try:
                info = self.db.create_backup(tag=today_tag)
                if not info["integrity"]["ok"]:
                    try:
                        os.remove(info["backup_path"])
                    except OSError:
                        pass
                    return {"action": "failed_integrity", "tag": today_tag, "pruned": 0}
                action = "created"
            except Exception as e:
                return {"action": "error", "error": str(e)[:120], "pruned": 0}

        pruned = 0
        if os.path.isdir(self.backup_dir):
            daily_paths = [
                os.path.join(self.backup_dir, f)
                for f in os.listdir(self.backup_dir)
                if f.endswith(".sqlite3") and "daily_" in f
            ]
            daily_paths.sort(key=os.path.getmtime, reverse=True)
            for old_path in daily_paths[max(1, int(keep_daily)):]:
                try:
                    os.remove(old_path)
                    pruned += 1
                except OSError:
                    pass

        return {"action": action, "tag": today_tag, "pruned": pruned}

    def run_startup_hygiene(self, keep_daily: int = 7) -> dict:
        ok, detail = self.quick_check()
        if not ok:
            return {"quick_check": "CORRUPT", "detail": detail, "backup": "skipped_corrupt", "pruned": 0}
        bk = self.ensure_daily_backup(keep_daily=keep_daily)
        return {
            "quick_check": "OK",
            "detail": detail,
            "backup": bk.get("action", "unknown"),
            "pruned": bk.get("pruned", 0),
        }

    def checkpoint_wal(self) -> dict:
        return self.db.checkpoint_wal()

    def shutdown(self) -> None:
        self.scheduler.stop()
        self.extractor.stop()
        self.checkpoint_wal()

    # -----------------------------------------------------------------
    # 1. SESSION & RESTART SURVIVAL
    # -----------------------------------------------------------------
    def _resume_or_create_conversation(self) -> str:
        existing_id = self.db.get_active_conversation_id()
        if existing_id:
            return existing_id
        conv = self.db.create_conversation("JARVIS Desktop Session")
        return conv["id"]

    def pop_due_alerts(self) -> list[dict]:
        self.scheduler.check_due_once()
        return self.scheduler.pop_due_alerts()

    def execute_schedule_tool(self, args: dict) -> str:
        action = str(args.get("action") or "list").strip().lower()
        if action == "list":
            items = self.scheduler.list_schedules()
            if not items:
                return "SUCCESS: No active schedules or reminders."
            return "SUCCESS:\n" + "\n".join(
                f"- [{s['id']}] ({s['type']}) {s['next_run_ist']} -> {s['title']}" for s in items
            )
        if action == "add":
            res = self.scheduler.add_schedule(
                title=str(args.get("title") or ""),
                schedule_type=str(args.get("schedule_type") or "once"),
                in_minutes=args.get("in_minutes"),
                time_ist=args.get("time_ist"),
            )
            if not res.get("ok"):
                return f"ERROR: {res.get('error')}"
            return f"SUCCESS: Scheduled [{res['id']}] ({res['type']}) for {res['next_run_ist']} -> {res['title']}"
        if action == "cancel":
            res = self.scheduler.cancel_schedule(str(args.get("query") or args.get("title") or ""))
            if res.get("multiple"):
                choices = "\n".join(f"- [{s['id']}] {s['next_run_ist']} -> {s['title']}" for s in res["multiple"])
                return f"MULTIPLE_MATCHES: Ask which schedule to cancel:\n{choices}"
            if not res.get("ok"):
                return f"NOT_FOUND: {res.get('error')}"
            return f"SUCCESS: Cancelled [{res['id']}] -> {res['title']}"
        return f"ERROR: Unknown schedule action '{action}'."

    def _cmd_schedule(self, args: list[str]) -> str:
        if not args:
            items = self.scheduler.list_schedules()
            lines = [
                "=" * 74,
                f"⏰ JARVIS SCHEDULES (Asia/Kolkata) | Active={len(items)}",
                "   Usage: /schedule in 15m <task> | /schedule at 19:30 <task> | /schedule daily 06:00 <task> | /schedule cancel <id>",
                "=" * 74,
            ]
            if not items:
                lines.append("  (No active reminders or routines)")
            for s in items:
                lines.append(f"  [{s['id']}] ({s['type']:<5} | {s['next_run_ist']}) {s['title']}")
            lines.append("=" * 74)
            return "\n".join(lines)

        sub = args[0].lower()
        if sub == "cancel" and len(args) >= 2:
            res = self.scheduler.cancel_schedule(" ".join(args[1:]))
            if res.get("ok"):
                return f"Cancelled [{res['id']}]: {res['title']}"
            if res.get("multiple"):
                opts = "\n".join(f"  [{s['id']}] {s['next_run_ist']} -> {s['title']}" for s in res["multiple"])
                return f"Multiple schedules matched — cancel by ID:\n{opts}"
            return f"Could not cancel: {res.get('error')}"
        if sub == "in" and len(args) >= 3:
            dur = args[1].lower()
            mult = 60.0 if dur.endswith("h") else 1.0
            try:
                mins = float(dur.rstrip("mh")) * mult
            except ValueError:
                return "Usage: /schedule in 15m <task> (or 2h)"
            res = self.scheduler.add_schedule(" ".join(args[2:]), schedule_type="once", in_minutes=mins)
            return f"⏰ Scheduled [{res['id']}] for {res['next_run_ist']} -> {res['title']}" if res.get("ok") else f"ERROR: {res['error']}"
        if sub in ("at", "daily") and len(args) >= 3:
            res = self.scheduler.add_schedule(" ".join(args[2:]), schedule_type=("daily" if sub == "daily" else "once"), time_ist=args[1])
            return f"⏰ Scheduled [{res['id']}] ({res['type']}) for {res['next_run_ist']} -> {res['title']}" if res.get("ok") else f"ERROR: {res['error']}"
        return "Usage: /schedule | /schedule in 15m <task> | /schedule at 19:30 <task> | /schedule daily 06:00 <task> | /schedule cancel <id>"

    def reset_conversation(self) -> str:
        """Archives the current active conversation and starts a fresh session."""
        self.db.archive_conversation(self.conversation_id)
        conv = self.db.create_conversation("JARVIS Desktop Session")
        self.conversation_id = conv["id"]
        return self.conversation_id

    def get_recent_chat_history(self, limit: int = 8) -> list[dict]:
        """Hydrates Spark's short-term chat window from SQLite (or RAM fallback)."""
        rows = self.db.get_messages(self.conversation_id, limit=limit)
        history = []
        for r in rows:
            role = r.get("role")
            if role in ("user", "assistant"):
                history.append({"role": role, "content": r.get("content", "")})
        return history[-limit:]

    # -----------------------------------------------------------------
    # 2. CONTEXT ASSEMBLY (IDENTITY + LIVE BRIEF + CAPPED EVIDENCE PACK)
    # -----------------------------------------------------------------
    def _build_live_brief(self, exclude_ids: set[str], max_chars: int = 480) -> str:
        """Always-on mini-brief (~120 tok max): upcoming reminders + latest active facts."""
        try:
            lines: list[str] = []
            schedules = self.scheduler.list_schedules()[:3]
            if schedules:
                lines.append("Upcoming schedules:")
                for s in schedules:
                    title = sanitize_retrieved_text(s.get("title", ""), max_chars=70)
                    lines.append(f"- ({s['type']} | {s['next_run_ist']}) {title}")

            recents = [m for m in self.mm.get_recent_active(limit=6) if m["id"] not in exclude_ids][:4]
            if recents:
                lines.append("Recent active memory:")
                for m in recents:
                    fact = sanitize_retrieved_text(m.get("content", ""), max_chars=90)
                    lines.append(f"- [{m['kind']}] {fact}")

            if not lines:
                return ""

            body = "# LIVE_BRIEF (Current Reminders & Active Focus)\n" + "\n".join(lines)
            return body[:max_chars].rstrip()
        except Exception:
            return ""

    def build_context_addendum(self, query: str, max_evidence_tokens: int = 280, limit: int = 5) -> dict:
        """
        Returns zero-RAM Markdown identity + live brief (~120 tok cap) + token-capped FTS5 Evidence Pack.
        Degrades cleanly to Markdown-only identity if DB/FTS5 is disabled.
        """
        self.extractor.mark_user_active()
        identity_text = self.mm.load_identity_bundle()
        recent_ids = {r["id"] for r in self.db.get_messages(self.conversation_id, limit=6) if r.get("id")}
        pack = self.pack_builder.build(
            query=query,
            max_tokens=max_evidence_tokens,
            limit=limit,
            exclude_message_ids=recent_ids,
        )
        ev_ids = {it["memory_id"] for it in pack["items"] if it.get("memory_id")}
        live_brief = self._build_live_brief(exclude_ids=ev_ids)
        combined_identity = f"{identity_text}\n\n{live_brief}".strip() if live_brief else identity_text

        return {
            "identity": combined_identity,
            "live_brief": live_brief,
            "evidence_block": pack["prompt_block"],
            "engine": pack["engine"],
            "evidence_count": len(pack["items"]),
            "evidence_tokens": pack["estimated_tokens"],
            "latency_ms": pack["latency_ms"],
        }

    # -----------------------------------------------------------------
    # 3. UNIFIED TURN & TOOL LEDGER (SCRUBS SECRETS BEFORE STORAGE)
    # -----------------------------------------------------------------
    def log_turn(
        self,
        user_text: str,
        assistant_text: str,
        lane: str,
        model: str,
        tool_traces: list[dict] | None = None,
        latency_ms: float = 0.0,
        tok_per_sec: float = 0.0,
        queue_for_extraction: bool = True,
    ) -> dict:
        had_secret = contains_secret(user_text)
        safe_user = redact_secrets(user_text)
        safe_asst = redact_secrets(assistant_text)

        u_msg = self.db.add_message(
            self.conversation_id,
            role="user",
            content=safe_user,
            model=None,
            metadata={"lane": lane},
        )

        event_ids = []
        for idx, t in enumerate(tool_traces or []):
            out_str = str(t.get("out") or "")
            up = out_str.strip().upper()
            status = "succeeded"
            if up.startswith(("ERROR:", "FAILED:")):
                status = "failed"
            elif up.startswith(("SIMULATED_SKIPPED", "SKIPPED:", "CONFIRMATION_REQUIRED", "STOPPED:")):
                status = "skipped"
            ev = self.db.record_tool_event(
                tool_name=str(t.get("tool") or "unknown"),
                input_args=t.get("args") if isinstance(t.get("args"), dict) else {},
                status=status,
                conversation_id=self.conversation_id,
                output_data={"result": redact_secrets(out_str)[:500]},
                error_text=redact_secrets(out_str)[:300] if status == "failed" else None,
                idempotency_key=t.get("idempotency_key") or f"{u_msg['id']}_t{idx}",
            )
            event_ids.append(ev["event"]["id"])

        a_msg = self.db.add_message(
            self.conversation_id,
            role="assistant",
            content=safe_asst,
            model=model,
            metadata={
                "lane": lane,
                "latency_ms": round(latency_ms, 1),
                "tok_per_sec": round(tok_per_sec, 1),
                "tools": [t.get("tool") for t in (tool_traces or [])],
            },
        )

        queued = False
        if queue_for_extraction and not had_secret and u_msg.get("storage") == "sqlite":
            q_res = self.extractor.enqueue_turn(self.conversation_id, u_msg["id"])
            queued = bool(q_res.get("queued"))

        return {
            "storage": u_msg.get("storage", "unknown"),
            "user_message_id": u_msg["id"],
            "assistant_message_id": a_msg["id"],
            "tool_event_ids": event_ids,
            "queued_for_extraction": queued,
        }

    # -----------------------------------------------------------------
    # 4. LIVE CLI COMMANDS & MEMORY TOOLS
    # -----------------------------------------------------------------
    def handle_cli_command(self, raw_cmd: str) -> str | None:
        text = (raw_cmd or "").strip()
        if not text.startswith("/"):
            return None

        parts = text.split()
        cmd = parts[0].lower()

        if cmd == "/flags":
            return self._cmd_flags(parts[1:])
        if cmd == "/memory":
            return self._cmd_memory(parts[1:])
        if cmd == "/backup":
            tag = parts[1] if len(parts) > 1 else "cli"
            return self._cmd_backup(tag)
        if cmd == "/log":
            limit = int(parts[1]) if (len(parts) > 1 and parts[1].isdigit()) else 6
            return self._cmd_log(limit=limit)
        if cmd == "/history":
            return self._cmd_history(parts[1:])
        if cmd == "/schedule":
            return self._cmd_schedule(parts[1:])
        return None

    def _cmd_flags(self, args: list[str]) -> str:
        if len(args) >= 2:
            target = FLAG_ALIASES.get(args[0].lower())
            val_str = args[1].lower()
            if not target:
                return f"Unknown flag '{args[0]}'. Use: db | memory | fts5 | extractor"
            if val_str not in ("on", "off", "true", "false", "1", "0"):
                return "Usage: /flags <db|memory|fts5|extractor> <on|off>"
            enabled = val_str in ("on", "true", "1")
            self.switchboard.set_flag(target, enabled, reason="cli_toggle")
            return f"Updated {target} -> {'ON' if enabled else 'OFF'}"

        report = self.switchboard.status_report()
        lines = ["=" * 74, "🎛️  JARVIS DBMS SAFETY SWITCHBOARD (/flags <name> on|off)", "=" * 74]
        for fname, info in report.items():
            badge = "🟢 ON " if info["enabled"] else "🔴 OFF"
            reason = f" | reason={info['reason']}" if info["reason"] else ""
            lines.append(f"  {badge}  {fname:<25} (errors={info['failures']}){reason}")
        lines.append("=" * 74)
        return "\n".join(lines)

    def execute_memory_tool(self, tool_name: str, args: dict) -> str:
        if tool_name == "remember_fact":
            fact = str(args.get("fact") or args.get("content") or "").strip()
            if len(fact) < 3:
                return "ERROR: Nothing to remember."
            if contains_secret(fact):
                return "ERROR: Refused to store credentials/API keys in long-term memory."
            subject = str(args.get("subject") or fact[:40]).strip()
            kind = str(args.get("kind") or "semantic").strip().lower()
            out = self.mm.propose_and_store(
                kind=kind,
                subject=subject,
                content=fact,
                confidence=1.0,
                user_approved=True,
                actor="user_tool",
            )
            dec = out.get("decision")
            if dec == "updated":
                return f"SUCCESS: Updated [{out.get('memory_id')}] (replaced old fact): {fact}"
            if dec in ("stored", "deduplicated"):
                return f"SUCCESS: Saved [{out.get('memory_id')}] ({out.get('status')}): {fact}"
            if dec in ("disputed", "conflict_detected") or out.get("status") == "disputed":
                return (
                    f"CONFLICT_FLAGGED: Saved [{out.get('memory_id')}] as disputed because it conflicts "
                    f"with an existing memory on '{subject}'. Run /memory review."
                )
            return f"ERROR: Could not store memory ({out.get('reason') or out})."

        if tool_name == "forget_fact":
            q = str(args.get("query") or "").strip()
            if not q:
                return "ERROR: Specify what to forget."
            if q.startswith("mem_"):
                ok = self.mm.update_memory_status(q, "deleted", actor="user_tool")
                return f"SUCCESS: Forgot memory {q}." if ok else f"NOT_FOUND: No memory found with id {q}."

            res = self.retrieval.search_memories(
                q, limit=5, statuses=("active", "provisional", "disputed"), include_sensitive=True
            )
            hits = res.get("results") or []
            if not hits:
                return f"NOT_FOUND: No stored memory matched '{q}'."
            if len(hits) == 1 or (hits[0]["score"] - hits[1]["score"] >= 0.25):
                target = hits[0]
                ok = self.mm.update_memory_status(target["id"], "deleted", actor="user_tool")
                return f"SUCCESS: Forgot [{target['id']}]: {target['content']}" if ok else f"ERROR: Failed to forget {target['id']}."
            choices = "\n".join(f"- [{h['id']}] {h['content']}" for h in hits[:4])
            return f"MULTIPLE_MATCHES: Ask the user which memory to forget:\n{choices}"

        return f"ERROR: Unknown memory tool '{tool_name}'."

    def resolve_review(self, mem_id: str, approve: bool) -> str:
        return self.mm.resolve_review(mem_id, approve=approve, actor="user_cli")

    # Backwards-compatible alias for existing callers in sandbox_brain.py
    _resolve_review = resolve_review

    def _cmd_memory(self, args: list[str]) -> str:
        if not args:
            mems = self.mm.list_memories(statuses=("active", "provisional", "disputed"), limit=15)
            pending = self.extractor.pending_count()
            lines = [
                "=" * 74,
                f"🧠 JARVIS MEMORY INSPECTOR | Stored={len(mems)} | Pending Extraction={pending}",
                "   Subcommands: /memory search <q> | /memory add <fact> | /memory pin <rule> | /memory forget <id> | /memory review | /memory extract",
                "=" * 74,
            ]
            if not mems:
                state_note = "(Memory DB paused via /flags)" if not self.switchboard.is_enabled("ENABLE_LONG_TERM_MEMORY") else "(No memories stored yet)"
                lines.append(f"  {state_note}")
            for m in mems:
                lines.append(f"  [{m['id']}] ({m['status']:<11} | {m['kind']:<10} | conf={m['confidence']:.2f}) {m['content'][:110]}")
            lines.append("=" * 74)
            return "\n".join(lines)

        sub = args[0].lower()
        rest = " ".join(args[1:]).strip()

        if sub == "search":
            if not rest:
                return "Usage: /memory search <keywords>"
            res = self.retrieval.search_memories(rest, limit=6)
            lines = [f"🔎 Memory Search [{res['engine']} | {res['latency_ms']}ms] for '{rest}':"]
            if not res["results"]:
                lines.append("  (No matching active memories)")
            for r in res["results"]:
                lines.append(f"  • [{r['id']} | score={r['score']:.2f}] {r['content']}")
            return "\n".join(lines)

        if sub == "add":
            if len(rest) < 3:
                return "Usage: /memory add <fact to remember>"
            return self.execute_memory_tool("remember_fact", {"fact": rest})

        if sub == "pin":
            if len(rest) < 3:
                return "Usage: /memory pin <permanent standing rule>"
            if contains_secret(rest):
                return "ERROR: Refused to pin credentials/API keys into MEMORY.md."
            ok = self.mm.pin_to_memory_md(rest)
            return f"📌 Pinned to MEMORY.md: {rest}" if ok else "Already pinned in MEMORY.md."

        if sub == "forget":
            if not rest:
                return "Usage: /memory forget <memory_id>"
            ok = self.mm.update_memory_status(rest, "deleted", actor="user_cli")
            return f"Marked '{rest}' as deleted." if ok else f"Could not delete '{rest}' (check ID or DB flags)."

        if sub == "extract":
            out = self.extractor.process_pending_once(force_idle=True, max_items=5)
            return f"Idle extractor run: {out}"

        if sub == "review":
            if len(args) >= 3 and args[1].lower() in ("approve", "dismiss"):
                return self.resolve_review(args[2].strip(), approve=(args[1].lower() == "approve"))
            items = self.mm.list_memories(statuses=("provisional", "disputed"), limit=20)
            if not items:
                return "✅ No provisional or disputed memories waiting for review."
            lines = [
                "=" * 74,
                f"⚖️  MEMORY REVIEW QUEUE ({len(items)} item(s))",
                "   Commands: /memory approve <id>  |  /memory dismiss <id>",
                "=" * 74,
            ]
            for m in items:
                lines.append(f"  [{m['id']}] ({m['status']:<11} | key={m.get('normalized_key') or '-'}) {m['content'][:100]}")
            lines.append("=" * 74)
            return "\n".join(lines)

        if sub in ("approve", "dismiss"):
            if not rest:
                return f"Usage: /memory {sub} <memory_id>"
            return self.resolve_review(rest.split()[0], approve=(sub == "approve"))

        return "Unknown /memory subcommand. Use: /memory | /memory search <q> | /memory add <fact> | /memory pin <rule> | /memory forget <id> | /memory review | /memory extract"

    def _cmd_backup(self, tag: str) -> str:
        if not self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE"):
            return "Backup skipped: ENABLE_DB_PERSISTENCE is OFF."
        try:
            info = self.db.create_backup(tag=tag)
            ok_str = "OK" if info["integrity"]["ok"] else "FAILED"
            return (
                f"💾 Online WAL Backup Complete ({ok_str})\n"
                f"   File   : {info['backup_path']}\n"
                f"   Size   : {info['size_bytes']:,} bytes | SHA-256: {info['sha256'][:16]}..."
            )
        except Exception as e:
            return f"❌ Backup failed: {e}"

    def _cmd_log(self, limit: int = 6) -> str:
        lines = ["=" * 74, f"📒 RECENT SESSION LEDGER (conv={self.conversation_id}, last {limit} turns)", "=" * 74]
        msgs = self.db.get_messages(self.conversation_id, limit=limit * 2)
        if not msgs:
            lines.append("  (No turns recorded yet)")
        for m in msgs:
            ts = (m.get("created_at") or "")[11:19]
            role = m.get("role", "?").upper()
            meta = {}
            try:
                meta = json.loads(m.get("metadata_json") or "{}")
            except Exception:
                pass
            lane = meta.get("lane", "")
            tools = meta.get("tools") or []
            t_tag = f" | tools={'->'.join(tools)}" if tools else ""
            lines.append(f"  [{ts}] {role:<9} ({lane:<10}){t_tag}: {m.get('content', '')[:95]}")
        lines.append("=" * 74)
        return "\n".join(lines)

    def _cmd_history(self, args: list[str]) -> str:
        q = " ".join(args).strip()
        if not q:
            return "Usage: /history <keywords>"
        res = self.retrieval.search_messages(q, limit=8)
        lines = [f"🕰️  Past Chat Search [{res['engine']} | {res['latency_ms']}ms] for '{q}':"]
        hits = [r for r in (res.get("results") or []) if not contains_secret(r.get("content", ""))]
        if not hits:
            lines.append("  (No matching past messages)")
        for r in hits:
            ts = (r.get("created_at") or "")[:16].replace("T", " ")
            role = str(r.get("role") or "?").upper()
            lines.append(f"  • [{ts} | {role}] {r.get('content', '')[:110]}")
        return "\n".join(lines)

    def startup_summary(self) -> str:
        counts = self.db.get_counts()
        h = self.hygiene_status or {}
        return (
            f"DB={self.db.db_path} | conv={self.conversation_id} | "
            f"msgs={counts['messages']} | memories={counts.get('memories', 0)} | "
            f"pending_ext={self.extractor.pending_count()} | "
            f"health={h.get('quick_check', '?')} | daily_bk={h.get('backup', '?')}"
        )
