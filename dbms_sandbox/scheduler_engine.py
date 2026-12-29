# dbms_sandbox/scheduler_engine.py
"""
JARVIS DBMS UPGRADE #4 — ZERO-DEPENDENCY PERSISTENT SCHEDULER (ASIA/KOLKATA).
Uses the existing `schedules` table (001_initial.sql) for one-time & daily reminders.
"""
import re
import json
import math
import time
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from db_engine import JarvisDB, utc_now, new_id

try:
    IST = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    # IST has no DST; fixed +05:30 avoids requiring the optional `tzdata` package on Windows
    IST = timezone(timedelta(hours=5, minutes=30))


def _to_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_ist(utc_iso: str | None) -> str:
    if not utc_iso:
        return "-"
    try:
        dt = datetime.fromisoformat(utc_iso.replace("Z", "+00:00")).astimezone(IST)
        return dt.strftime("%Y-%m-%d %H:%M IST")
    except Exception:
        return utc_iso


def parse_time_ist(raw: str) -> tuple[int, int] | None:
    """Parses '19:30', '7:30 pm', '7pm', or '06:00' into 24h (hour, minute)."""
    s = (raw or "").strip().lower()
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", s)
    if not m:
        return None
    hh, mm, mer = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if mm > 59:
        return None
    if mer:
        if not (1 <= hh <= 12):
            return None
        hh = (hh % 12) + (12 if mer == "pm" else 0)
    elif hh > 23:
        return None
    return hh, mm


def compute_next_run(
    schedule_type: str,
    in_minutes: float | None = None,
    time_ist: str | None = None,
    now_ist: datetime | None = None,
) -> tuple[datetime, dict]:
    now = (now_ist or datetime.now(IST)).astimezone(IST)
    stype = (schedule_type or "once").strip().lower()
    if stype not in ("once", "daily"):
        raise ValueError(f"Unsupported schedule_type '{schedule_type}'; use 'once' or 'daily'.")

    if stype == "once" and in_minutes is not None:
        mins = float(in_minutes)
        if not math.isfinite(mins) or mins <= 0:
            raise ValueError("in_minutes must be a finite number > 0.")
        nxt = now + timedelta(minutes=mins)
        return nxt, {"type": "once", "in_minutes": mins}

    raw_t = (time_ist or "").strip()
    if stype == "daily":
        hm = parse_time_ist(raw_t)
        if not hm:
            raise ValueError("Daily schedules need time_ist like '06:00' or '7:30 pm'.")
        hh, mm = hm
        nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return nxt, {"type": "daily", "time": f"{hh:02d}:{mm:02d}"}

    # One-time absolute date/time ('YYYY-MM-DD HH:MM') or clock time ('20:30' / '8:30 pm')
    m_dt = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[T\s]+(.+)", raw_t)
    if m_dt:
        hm = parse_time_ist(m_dt.group(2))
        if not hm:
            raise ValueError(f"Invalid time in '{raw_t}'.")
        y, mo, d = map(int, m_dt.group(1).split("-"))
        nxt = datetime(y, mo, d, hm[0], hm[1], tzinfo=IST)
        return nxt, {"type": "once", "at": nxt.isoformat()}

    hm = parse_time_ist(raw_t)
    if hm:
        nxt = now.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return nxt, {"type": "once", "at": nxt.isoformat()}

    raise ValueError("Provide in_minutes (e.g. 15) or time_ist (e.g. '19:30' or '2026-11-30 06:00').")


class ScheduleManager:
    def __init__(self, db: JarvisDB):
        self.db = db
        self.switchboard = db.switchboard
        self._lock = threading.Lock()
        self._due_alerts: list[dict] = []
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def add_schedule(
        self,
        title: str,
        schedule_type: str = "once",
        in_minutes: float | None = None,
        time_ist: str | None = None,
    ) -> dict:
        if not self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE"):
            return {"ok": False, "error": "ENABLE_DB_PERSISTENCE is OFF."}
        clean_title = (title or "").strip()
        if len(clean_title) < 2:
            return {"ok": False, "error": "Reminder title is too short."}

        try:
            nxt_ist, trigger = compute_next_run(schedule_type, in_minutes=in_minutes, time_ist=time_ist)
        except ValueError as e:
            return {"ok": False, "error": str(e)}

        sid = new_id("sch")
        now_u = utc_now()
        next_u = _to_utc_iso(nxt_ist)
        try:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO schedules
                        (id, task_template_json, trigger_json, enabled, timezone,
                         next_run_at, last_run_at, created_at, updated_at)
                    VALUES (?, ?, ?, 1, 'Asia/Kolkata', ?, NULL, ?, ?)
                    """,
                    (sid, json.dumps({"title": clean_title}), json.dumps(trigger), next_u, now_u, now_u),
                )
            return {
                "ok": True,
                "id": sid,
                "title": clean_title,
                "type": trigger["type"],
                "next_run_at": next_u,
                "next_run_ist": _fmt_ist(next_u),
            }
        except sqlite3.Error as e:
            return {"ok": False, "error": str(e)}

    def list_schedules(self, include_disabled: bool = False, limit: int = 30) -> list[dict]:
        if not self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE"):
            return []
        where = "" if include_disabled else "WHERE enabled = 1"
        try:
            with self.db.connect() as conn:
                rows = conn.execute(
                    f"SELECT * FROM schedules {where} ORDER BY next_run_at ASC LIMIT ?",
                    (max(1, int(limit)),),
                ).fetchall()
        except sqlite3.Error:
            return []

        out = []
        for r in rows:
            try:
                tpl = json.loads(r["task_template_json"] or "{}")
                trig = json.loads(r["trigger_json"] or "{}")
            except (ValueError, TypeError):
                tpl, trig = {}, {}
            out.append({
                "id": r["id"],
                "title": tpl.get("title", "(untitled)"),
                "type": trig.get("type", "once"),
                "enabled": bool(r["enabled"]),
                "next_run_at": r["next_run_at"],
                "next_run_ist": _fmt_ist(r["next_run_at"]),
                "last_run_at": r["last_run_at"],
            })
        return out

    def cancel_schedule(self, query_or_id: str) -> dict:
        if not self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE"):
            return {"ok": False, "error": "ENABLE_DB_PERSISTENCE is OFF."}
        q = (query_or_id or "").strip()
        if not q:
            return {"ok": False, "error": "Specify a schedule ID or keyword."}

        active = self.list_schedules(include_disabled=False, limit=500)
        matches = (
            [s for s in active if s["id"] == q]
            if q.startswith("sch_")
            else [s for s in active if q.lower() in s["title"].lower()]
        )
        if not matches:
            return {"ok": False, "error": f"No active schedule matched '{q}'."}
        if len(matches) > 1:
            return {"ok": False, "multiple": matches}

        target = matches[0]
        try:
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE schedules SET enabled = 0, updated_at = ? WHERE id = ?",
                    (utc_now(), target["id"]),
                )
            return {"ok": True, "id": target["id"], "title": target["title"]}
        except sqlite3.Error as e:
            return {"ok": False, "error": str(e)}

    def check_due_once(self, now_ist: datetime | None = None) -> list[dict]:
        """Fires due schedules under one lock so background and foreground threads never double-fire."""
        if not self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE"):
            return []
        now_local = (now_ist or datetime.now(IST)).astimezone(IST)
        now_u = _to_utc_iso(now_local)

        with self._lock:
            fired = []
            try:
                with self.db.connect() as conn:
                    due_rows = conn.execute(
                        """
                        SELECT id, task_template_json, trigger_json, next_run_at
                        FROM schedules
                        WHERE enabled = 1 AND next_run_at IS NOT NULL AND next_run_at <= ?
                        ORDER BY next_run_at ASC
                        """,
                        (now_u,),
                    ).fetchall()

                    for r in due_rows:
                        try:
                            tpl = json.loads(r["task_template_json"] or "{}")
                            trig = json.loads(r["trigger_json"] or "{}")
                        except (ValueError, TypeError):
                            conn.execute(
                                "UPDATE schedules SET enabled = 0, updated_at = ? WHERE id = ?",
                                (now_u, r["id"]),
                            )
                            continue
                        title = tpl.get("title", "(untitled)")

                        if trig.get("type") == "daily" and trig.get("time"):
                            try:
                                hh, mm = map(int, str(trig["time"]).split(":"))
                                nxt = now_local.replace(hour=hh, minute=mm, second=0, microsecond=0)
                                if nxt <= now_local:
                                    nxt += timedelta(days=1)
                                conn.execute(
                                    "UPDATE schedules SET last_run_at = ?, next_run_at = ?, updated_at = ? WHERE id = ?",
                                    (now_u, _to_utc_iso(nxt), now_u, r["id"]),
                                )
                            except ValueError:
                                conn.execute(
                                    "UPDATE schedules SET enabled = 0, updated_at = ? WHERE id = ?",
                                    (now_u, r["id"]),
                                )
                                continue
                        else:
                            conn.execute(
                                "UPDATE schedules SET enabled = 0, last_run_at = ?, updated_at = ? WHERE id = ?",
                                (now_u, now_u, r["id"]),
                            )

                        fired.append({
                            "id": r["id"],
                            "title": title,
                            "type": trig.get("type", "once"),
                            "fired_ist": now_local.strftime("%H:%M IST"),
                        })
            except sqlite3.Error:
                return []

            if fired:
                self._due_alerts.extend(fired)
            return fired

    def pop_due_alerts(self) -> list[dict]:
        with self._lock:
            out = list(self._due_alerts)
            self._due_alerts.clear()
        return out

    def start(self, poll_sec: float = 10.0):
        if self._thread and self._thread.is_alive():
            return self
        self._stop_event.clear()

        def _loop():
            last_warn_ts = 0.0
            while not self._stop_event.is_set():
                try:
                    self.check_due_once()
                except Exception as e:
                    now = time.monotonic()
                    if (now - last_warn_ts) >= 60.0:
                        last_warn_ts = now
                        print(f"⚠️  [Scheduler Warning] {e}")
                self._stop_event.wait(timeout=poll_sec)

        self._thread = threading.Thread(target=_loop, daemon=True, name="JarvisScheduler")
        self._thread.start()
        return self

    def stop(self):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
