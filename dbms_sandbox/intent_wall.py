# dbms_sandbox/intent_wall.py
"""
JARVIS INTENT WALL — SINGLE ROUTER + PERSISTENT SEQUENTIAL QUEUE.
- Persists every command + step + target route in SQLite WAL before execution.
- Decides BOTH atomic step breakdown AND tool-group route per step:
    chat | os | file | web | tracker | memory | schedule | gui
- Cloud (Groq -> Cerebras -> Gemini) -> Local Spark (format=json) -> Raw fallback,
  with fast timeouts and immediate session-disable on HTTP 401/403 auth errors.
"""
import os
import re
import json
import uuid
import sqlite3
import requests
from contextlib import contextmanager
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(BASE_DIR)

LOCAL_DATA_ROOT = (
    r"D:\Jarvis_Files\dbms_sandbox"
    if os.path.isdir("D:\\")
    else os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Jarvis", "dbms_sandbox")
)
DEFAULT_WALL_DB = os.path.join(LOCAL_DATA_ROOT, "data", "wall_queue.sqlite3")

OLLAMA_BASE = "http://127.0.0.1:11434"
DEFAULT_LOCAL_MODEL = "SparkLLM/Spark-X2.6-4B:q4_k_m"
GROQ_WALL_MODELS = ["llama-3.3-70b-versatile", "openai/gpt-oss-20b"]
CEREBRAS_WALL_MODELS = ["qwen-3.8-27b", "gpt-oss-120b"]
CLOUD_WALL_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]


def _cloud_is_disabled(provider: str) -> bool:
    try:
        if SERVER_DIR not in sys.path:
            sys.path.insert(0, SERVER_DIR)
        from idle_coach import is_cloud_provider_disabled
        return is_cloud_provider_disabled(provider)
    except Exception:
        return False


def _cloud_mark_disabled(provider: str, reason: str = "") -> None:
    try:
        if SERVER_DIR not in sys.path:
            sys.path.insert(0, SERVER_DIR)
        from idle_coach import mark_cloud_provider_disabled
        mark_cloud_provider_disabled(provider, reason)
    except Exception:
        pass

VALID_ROUTES = {"chat", "os", "file", "web", "tracker", "memory", "schedule", "gui"}

WALL_PLANNER_PROMPT = """You are the Intent Wall (planner + router) for J.A.R.V.I.S. on Windows.
Turn the user's command into an ordered JSON list of atomic steps AND assign the exact "route" (tool group) for each step.

AVAILABLE ROUTES (pick exactly one per step):
- "chat": general conversation, explanations, math/JEE doubts, or questions about current time/battery/CPU/RAM/GPU/open apps/tabs/remembered facts (NO tools needed).
- "os": open/close/focus desktop apps or websites, browser tab operations (open a new tab, close tab, switch tab, back/forward), window layout, video fullscreen/theater/next/previous, volume/media, brightness/dark mode, bluetooth/wifi, run terminal commands, lock/sleep/shutdown, undo. NEVER route browser tabs to "gui".
- "file": search/find/list/read/write/create/copy/move/delete files or folders, check disk space.
- "web": live internet facts (AQI, weather, news, scores, current prices via silent web_search), YouTube/Google search, sending/drafting Gmail when an email address is given, scroll page, add to cart, read screen text.
- "tracker": JEE exams, syllabus chapters, coding/hardware project tasks, daily briefing, hardware status report.
- "memory": remember or forget personal facts/preferences.
- "schedule": set, list, or cancel timed reminders or schedules.
- "gui": on-screen UI clicks/typing INSIDE web pages or apps (clicking a specific video/link/result on screen, Spotify playlists/playing/queuing songs, typing into Gemini/web chat, Amazon/Flipkart filters, reading/replying in Gmail UI). NEVER use for opening/closing/switching browser tabs.

RULES:
1. Resolve self-corrections ("open notepad, wait no, open calculator" -> keep ONLY "Open calculator").
2. Keep a single atomic UI or email action in ONE step — NEVER split "type X and click Send" into 2 steps, and keep "send email to a@b.com subject X body Y" as ONE "web" step.
3. For multi-part GUI flows (e.g. play song A then search & queue song B on Spotify), split into clean sequential "gui" steps (1 clear sub-goal per step).
4. Keep explicit intent phrasing intact ("Remember that ...", "Forget ... from memory", "Remind me ...").
5. Use CONTEXT (ACTIVE_WINDOW, OPEN_TABS, RECENT_TURNS) to resolve pronouns and follow-ups ("play the part one", "that video", "it is not done yet", "close that tab") using the active app/site instead of inventing unrelated apps or vague questions. Keep AWAITING_REPLY_ROUTE only when answering or correcting the prior turn. Browser tab commands ("open a new tab", "close tab", "switch tab") ALWAYS route to "os".
6. Return ONLY valid JSON (no markdown, no explanation):
{"steps": [{"step": 1, "task": "Clean atomic task", "route": "os", "depends_on": null}]}

"""

PAUSE_MARKERS = ("MULTIPLE_MATCHES", "AMBIGUOUS", "CONFIRMATION_REQUIRED", "NEEDS_USER_CHOICE", "FILE_ALREADY_EXISTS")
ERROR_PREFIXES = ("ERROR", "FAILED", "TIMEOUT", "EXCEPTION", "PERMISSION_DENIED")
_TAB_OS_TASK_RE = re.compile(
    r"^(?:(?:please|just|say|to\s+say)\s+)*(?:(?:open\s+(?:a\s+)?)?new\s+tab|"
    r"(?:go\s+to|switch\s+to)\s+(?:the\s+)?(?:next|prev(?:ious)?|left|right)\s+tab|"
    r"close\s+(?:this|current|the\s+current|next|prev(?:ious)?)\s+tab)\s*$",
    flags=re.I,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_env_key(var_name: str) -> str:
    key = (os.getenv(var_name) or "").strip()
    if key:
        return key
    prefix = f"{var_name}="
    for env_path in (os.path.join(SERVER_DIR, ".env"), os.path.join(BASE_DIR, ".env")):
        if os.path.isfile(env_path):
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith(prefix):
                            return line.split("=", 1)[1].strip().strip("\"'")
            except OSError:
                pass
    return ""


def _parse_steps_json(raw_text: str, fallback_cmd: str, default_route: str = "chat") -> list[dict]:
    txt = re.sub(r"<think>.*?</think>", "", raw_text or "", flags=re.S).strip()
    if not txt:
        raise ValueError("Empty planner response")

    parsed = None
    # Accept either {"steps": [...]}, bare [...], or a single step {...}
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        s, e = txt.find(open_ch), txt.rfind(close_ch)
        if s != -1 and e > s:
            try:
                parsed = json.loads(txt[s:e + 1])
                break
            except Exception:
                continue

    if isinstance(parsed, dict):
        if isinstance(parsed.get("steps"), list):
            arr = parsed["steps"]
        elif parsed.get("task"):
            arr = [parsed]
        else:
            raise ValueError(f"JSON object missing 'steps': {txt[:100]}")
    elif isinstance(parsed, list):
        arr = parsed
    else:
        raise ValueError(f"No valid JSON plan in response: {txt[:100]}")

    if not arr:
        raise ValueError("Empty planner array")

    fallback_r = default_route if default_route in VALID_ROUTES else "chat"
    cleaned: list[dict] = []
    for idx, item in enumerate(arr[:8], start=1):
        if not isinstance(item, dict):
            continue
        task = str(item.get("task") or "").strip()
        if not task:
            continue
        route = str(item.get("route") or fallback_r).strip().lower()
        if route not in VALID_ROUTES:
            route = fallback_r
        if route == "gui" and _TAB_OS_TASK_RE.match(task):
            route = "os"
        dep = item.get("depends_on")
        if dep is None:
            dep_val = None
        elif isinstance(dep, int) and 1 <= dep < idx:
            dep_val = dep
        else:
            dep_val = (idx - 1) if idx > 1 else None
        cleaned.append({"step": idx, "task": task, "route": route, "depends_on": dep_val})

    if not cleaned:
        return [{"step": 1, "task": fallback_cmd, "route": fallback_r, "depends_on": None}]
    return cleaned


def _is_pause_output(out: str) -> bool:
    up = (out or "").upper()
    return any(m in up for m in PAUSE_MARKERS)


def _is_error_output(out: str) -> bool:
    s = (out or "").strip()
    if not s:
        return True
    for line in s.splitlines():
        up = line.strip().upper()
        if any(up.startswith(f"{p}:") or up.startswith(f"{p} (") or up == p for p in ERROR_PREFIXES):
            return True
    return False


class IntentWall:
    def __init__(
        self,
        db_path: str = DEFAULT_WALL_DB,
        cloud_planner_fn=None,
        local_planner_fn=None,
        use_cloud: bool = True,
        local_model: str = DEFAULT_LOCAL_MODEL,
        max_attempts: int = 2,
        local_num_ctx: int = 3584,
    ):
        self.db_path = db_path
        self.use_cloud = use_cloud
        self.local_model = local_model
        self.max_attempts = max(1, int(max_attempts))
        self.local_num_ctx = int(local_num_ctx)
        self.groq_api_key = _load_env_key("GROQ_API_KEY")
        self.cerebras_api_key = _load_env_key("CEREBRAS_API_KEY")
        self.gemini_api_key = _load_env_key("GEMINI_API_KEY")
        self._cloud_planner_fn = cloud_planner_fn
        self._local_planner_fn = local_planner_fn

        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS wall_jobs (
                    id TEXT PRIMARY KEY,
                    raw_command TEXT NOT NULL,
                    planner_source TEXT NOT NULL DEFAULT 'pending',
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS wall_steps (
                    id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL REFERENCES wall_jobs(id) ON DELETE CASCADE,
                    step_num INTEGER NOT NULL,
                    task TEXT NOT NULL,
                    route TEXT NOT NULL DEFAULT 'chat',
                    depends_on INTEGER,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 2,
                    last_output TEXT NOT NULL DEFAULT '',
                    last_error TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    UNIQUE(job_id, step_num)
                );
                CREATE INDEX IF NOT EXISTS idx_wall_jobs_status ON wall_jobs(status);
                CREATE INDEX IF NOT EXISTS idx_wall_steps_job ON wall_steps(job_id, step_num);
                """
            )
            # Safe in-place migration for existing wall_queue.sqlite3 databases
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(wall_steps)").fetchall()}
            if "route" not in cols:
                conn.execute("ALTER TABLE wall_steps ADD COLUMN route TEXT NOT NULL DEFAULT 'chat'")

    def _build_prompt(self, raw_command: str, context_hint: str = "") -> str:
        ctx_block = f"CONTEXT: {context_hint.strip()}\n" if (context_hint or "").strip() else ""
        return f"{WALL_PLANNER_PROMPT}{ctx_block}USER COMMAND:\n{raw_command}"

    # ------------------------------------------------------------------
    # PLANNING & ROUTING LAYER (Cloud Groq/Cerebras/Gemini -> Local Spark -> Raw)
    # ------------------------------------------------------------------
    def _call_openai_compat_plan(self, url: str, api_key: str, models: list[str], prompt: str, fallback_cmd: str, label: str) -> list[dict]:
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        errors: list[str] = []
        for model_name in models:
            payload = {
                "model": model_name,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.0,
                "max_tokens": 420,
                "response_format": {"type": "json_object"},
            }
            if "gpt-oss" in model_name.lower():
                payload["reasoning_effort"] = "low"
            elif "qwen" in model_name.lower():
                payload["reasoning_effort"] = "none"
            try:
                res = requests.post(url, headers=headers, json=payload, timeout=5)
                if res.status_code == 400:
                    payload.pop("reasoning_effort", None)
                    payload.pop("response_format", None)
                    res = requests.post(url, headers=headers, json=payload, timeout=5)
                if res.status_code in (401, 403):
                    raise PermissionError(f"{label}/{model_name} HTTP {res.status_code}: {res.text[:90]}")
                if res.status_code != 200:
                    errors.append(f"{label}/{model_name} HTTP {res.status_code}: {res.text[:90]}")
                    continue
                content = (res.json()["choices"][0]["message"].get("content") or "").strip()
                # Validate JSON before accepting so empty reasoning replies fall through cleanly
                return _parse_steps_json(content, fallback_cmd)
            except PermissionError:
                raise
            except Exception as e:
                errors.append(f"{label}/{model_name}: {e}")
        raise RuntimeError(" ; ".join(errors) or f"{label} failed")

    def _default_cloud_plan(self, raw_command: str, context_hint: str = "") -> list[dict]:
        prompt = self._build_prompt(raw_command, context_hint)
        errors: list[str] = []

        if self.groq_api_key and not _cloud_is_disabled("groq"):
            try:
                return self._call_openai_compat_plan(
                    "https://api.groq.com/openai/v1/chat/completions",
                    self.groq_api_key, GROQ_WALL_MODELS, prompt, raw_command, "groq",
                )
            except PermissionError as e:
                self.groq_api_key = ""
                _cloud_mark_disabled("groq", str(e))
                errors.append(f"{e} (disabled for session)")
            except Exception as e:
                errors.append(str(e))

        if self.cerebras_api_key and not _cloud_is_disabled("cerebras"):
            try:
                return self._call_openai_compat_plan(
                    "https://api.cerebras.ai/v1/chat/completions",
                    self.cerebras_api_key, CEREBRAS_WALL_MODELS, prompt, raw_command, "cerebras",
                )
            except PermissionError as e:
                self.cerebras_api_key = ""
                _cloud_mark_disabled("cerebras", str(e))
                errors.append(f"{e} (disabled for session)")
            except Exception as e:
                errors.append(str(e))

        if self.gemini_api_key and not _cloud_is_disabled("gemini"):
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
            }
            gem_errors: list[str] = []
            for model_name in CLOUD_WALL_MODELS:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={self.gemini_api_key}"
                try:
                    res = requests.post(url, json=payload, timeout=6)
                    if res.status_code in (401, 403):
                        self.gemini_api_key = ""
                        _cloud_mark_disabled("gemini", f"HTTP {res.status_code}")
                        gem_errors.append(f"gemini/{model_name} HTTP {res.status_code}: {res.text[:90]} (disabled for session)")
                        break
                    if res.status_code != 200:
                        gem_errors.append(f"gemini/{model_name} HTTP {res.status_code}: {res.text[:90]}")
                        continue
                    raw = res.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return _parse_steps_json(raw, raw_command)
                except Exception as e:
                    gem_errors.append(f"gemini/{model_name}: {e}")
            errors.append(" ; ".join(gem_errors) or "gemini failed")

        if not errors:
            raise RuntimeError("No cloud API key set (GROQ_API_KEY / CEREBRAS_API_KEY / GEMINI_API_KEY)")
        raise RuntimeError(" | ".join(errors))

    def _default_local_plan(self, raw_command: str, context_hint: str = "") -> str:
        prompt = self._build_prompt(raw_command, context_hint)
        payload = {
            "model": self.local_model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "format": "json",
            "think": False,
            "keep_alive": -1,
            "options": {"temperature": 0.0, "num_ctx": self.local_num_ctx, "num_predict": 240},
        }
        res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=45)
        if res.status_code == 400 and "think" in res.text.lower():
            payload["think"] = "none"
            res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=45)
            if res.status_code == 400:
                payload.pop("think", None)
                res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=45)
        res.raise_for_status()
        return (res.json().get("message") or {}).get("content") or ""

    def _plan_steps(self, raw_command: str, force_planner: bool = False, context_hint: str = "") -> tuple[list[dict], str]:
        clean = (raw_command or "").strip()
        if not force_planner and clean.lower().startswith("/gui "):
            return [{"step": 1, "task": clean[5:].strip(), "route": "gui", "depends_on": None}], "explicit_gui"

        if self.use_cloud:
            try:
                if self._cloud_planner_fn:
                    return _parse_steps_json(self._cloud_planner_fn(clean), clean), "cloud"
                return self._default_cloud_plan(clean, context_hint=context_hint), "cloud"
            except Exception as e:
                print(f"   ⚠️  [Wall Cloud failed -> trying Local Spark] {e}")

        try:
            raw = self._local_planner_fn(clean) if self._local_planner_fn else self._default_local_plan(clean, context_hint=context_hint)
            return _parse_steps_json(raw, clean), "local_spark"
        except Exception as e:
            print(f"   ⚠️  [Wall Local failed -> raw_fallback] {e}")
            return [{"step": 1, "task": clean, "route": "chat", "depends_on": None}], "raw_fallback"

    # ------------------------------------------------------------------
    # DURABLE QUEUE MANAGEMENT
    # ------------------------------------------------------------------
    def submit(self, raw_command: str, force_planner: bool = False, context_hint: str = "") -> dict:
        clean = (raw_command or "").strip()
        if not clean:
            raise ValueError("Command cannot be empty")

        job_id = f"job_{uuid.uuid4().hex[:10]}"
        now = _utc_now()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO wall_jobs (id, raw_command, planner_source, status, created_at, updated_at) VALUES (?, ?, 'pending', 'PENDING', ?, ?)",
                (job_id, clean, now, now),
            )

        steps, source = self._plan_steps(clean, force_planner=force_planner, context_hint=context_hint)
        self._save_steps(job_id, steps, source)
        return self.get_job(job_id)

    def _save_steps(self, job_id: str, steps: list[dict], source: str) -> None:
        now = _utc_now()
        with self._conn() as conn:
            conn.execute(
                "UPDATE wall_jobs SET planner_source = ?, updated_at = ? WHERE id = ?",
                (source, now, job_id),
            )
            for s in steps:
                route = str(s.get("route") or "chat").lower()
                if route not in VALID_ROUTES:
                    route = "chat"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO wall_steps
                        (id, job_id, step_num, task, route, depends_on, status, attempts, max_attempts, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'PENDING', 0, ?, ?)
                    """,
                    (f"stp_{uuid.uuid4().hex[:10]}", job_id, s["step"], s["task"], route, s["depends_on"], self.max_attempts, now),
                )

    def get_job(self, job_id: str) -> dict | None:
        with self._conn() as conn:
            j = conn.execute("SELECT * FROM wall_jobs WHERE id = ?", (job_id,)).fetchone()
            if not j:
                return None
            steps = conn.execute(
                "SELECT * FROM wall_steps WHERE job_id = ? ORDER BY step_num ASC", (job_id,)
            ).fetchall()
            out = dict(j)
            out["steps"] = [dict(r) for r in steps]
            return out

    def recover_pending(self) -> list[dict]:
        now = _utc_now()
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE wall_steps
                SET status = 'PENDING',
                    attempts = CASE WHEN attempts > 0 THEN attempts - 1 ELSE 0 END,
                    updated_at = ?
                WHERE status = 'RUNNING'
                """,
                (now,),
            )
            conn.execute(
                "UPDATE wall_jobs SET status = 'PENDING', updated_at = ? WHERE status = 'RUNNING'",
                (now,),
            )
            rows = conn.execute(
                "SELECT id FROM wall_jobs WHERE status IN ('PENDING', 'PAUSED') ORDER BY created_at ASC"
            ).fetchall()

        recovered = []
        for r in rows:
            job = self.get_job(r["id"])
            if job and not job["steps"]:
                steps, src = self._plan_steps(job["raw_command"])
                self._save_steps(job["id"], steps, src)
                job = self.get_job(job["id"])
            if job:
                recovered.append(job)
        return recovered

    def cancel_job(self, job_id: str) -> None:
        now = _utc_now()
        with self._conn() as conn:
            conn.execute("UPDATE wall_jobs SET status = 'CANCELLED', updated_at = ? WHERE id = ?", (now, job_id))
            conn.execute(
                "UPDATE wall_steps SET status = 'BLOCKED', last_error = 'Cancelled by user.', updated_at = ? "
                "WHERE job_id = ? AND status IN ('PENDING', 'PAUSED', 'RUNNING')",
                (now, job_id),
            )

    def clear_unfinished(self) -> int:
        now = _utc_now()
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE wall_jobs SET status = 'CANCELLED', updated_at = ? WHERE status IN ('PENDING', 'PAUSED', 'RUNNING')",
                (now,),
            )
            conn.execute(
                "UPDATE wall_steps SET status = 'BLOCKED', updated_at = ? WHERE status IN ('PENDING', 'PAUSED', 'RUNNING')",
                (now,),
            )
            return int(cur.rowcount or 0)

    # ------------------------------------------------------------------
    # SEQUENTIAL EXECUTION LOOP
    # ------------------------------------------------------------------
    def _block_remaining(self, job_id: str, failed_step_num: int) -> None:
        now = _utc_now()
        with self._conn() as conn:
            conn.execute(
                "UPDATE wall_steps SET status = 'BLOCKED', last_error = ?, updated_at = ? WHERE job_id = ? AND step_num > ? AND status = 'PENDING'",
                (f"Blocked because step {failed_step_num} did not complete.", now, job_id, failed_step_num),
            )
            conn.execute("UPDATE wall_jobs SET status = 'FAILED', updated_at = ? WHERE id = ?", (now, job_id))

    def run_job(self, job_id: str, executor_fn, on_status=None) -> dict:
        job = self.get_job(job_id)
        if not job:
            raise KeyError(f"Unknown job_id: {job_id}")
        if not job["steps"]:
            steps, src = self._plan_steps(job["raw_command"])
            self._save_steps(job_id, steps, src)
            job = self.get_job(job_id)

        with self._conn() as conn:
            conn.execute("UPDATE wall_jobs SET status = 'RUNNING', updated_at = ? WHERE id = ?", (_utc_now(), job_id))

        while True:
            job = self.get_job(job_id)
            steps = job["steps"]
            if any(s["status"] == "PAUSED" for s in steps):
                paused = next(s for s in steps if s["status"] == "PAUSED")
                return {"status": "PAUSED", "job_id": job_id, "step": paused["step_num"], "prompt": paused["last_output"], "job": job}

            next_step = next((s for s in steps if s["status"] == "PENDING"), None)
            if not next_step:
                final_status = "FAILED" if any(s["status"] == "FAILED" for s in steps) else (
                    "SKIPPED" if any(s["status"] == "SKIPPED" for s in steps) else "DONE"
                )
                with self._conn() as conn:
                    conn.execute("UPDATE wall_jobs SET status = ?, updated_at = ? WHERE id = ?", (final_status, _utc_now(), job_id))
                return {"status": final_status, "job_id": job_id, "job": self.get_job(job_id)}

            dep = next_step["depends_on"]
            if dep is not None:
                dep_row = next((s for s in steps if s["step_num"] == dep), None)
                if not dep_row or dep_row["status"] != "DONE":
                    self._block_remaining(job_id, dep)
                    return {"status": "FAILED", "job_id": job_id, "job": self.get_job(job_id)}

            completed_ctx = [
                {"step": s["step_num"], "task": s["task"], "route": s.get("route", "chat"), "output": s["last_output"]}
                for s in steps
                if s["status"] == "DONE"
            ]

            step_id = next_step["id"]
            step_num = next_step["step_num"]
            route = next_step.get("route") or "chat"
            attempts = int(next_step["attempts"])
            max_att = int(next_step["max_attempts"])
            prev_err = next_step["last_error"]

            if attempts >= max_att:
                err_msg = prev_err or "ERROR: Step exhausted max attempts."
                with self._conn() as conn:
                    conn.execute(
                        "UPDATE wall_steps SET status = 'FAILED', last_error = ?, updated_at = ? WHERE id = ?",
                        (err_msg, _utc_now(), step_id),
                    )
                self._block_remaining(job_id, step_num)
                return {"status": "FAILED", "job_id": job_id, "failed_step": step_num, "error": err_msg, "job": self.get_job(job_id)}

            while attempts < max_att:
                attempts += 1
                with self._conn() as conn:
                    conn.execute(
                        "UPDATE wall_steps SET status = 'RUNNING', attempts = ?, updated_at = ? WHERE id = ?",
                        (attempts, _utc_now(), step_id),
                    )

                ctx = {
                    "job_id": job_id,
                    "step_num": step_num,
                    "route": route,
                    "attempt": attempts,
                    "previous_results": completed_ctx,
                    "retry_error_hint": prev_err if attempts > 1 else "",
                }
                try:
                    out = str(executor_fn(next_step["task"], ctx) or "").strip()
                except Exception as e:
                    out = f"ERROR: {e}"

                if out.upper().startswith("STOPPED"):
                    self.cancel_job(job_id)
                    return {"status": "CANCELLED", "job_id": job_id, "step": step_num, "job": self.get_job(job_id)}

                if out.upper().startswith("SIMULATED_SKIPPED"):
                    with self._conn() as conn:
                        conn.execute(
                            "UPDATE wall_steps SET status = 'SKIPPED', last_output = ?, last_error = '', updated_at = ? WHERE id = ?",
                            (out, _utc_now(), step_id),
                        )
                    break

                if _is_pause_output(out):
                    with self._conn() as conn:
                        conn.execute(
                            "UPDATE wall_steps SET status = 'PAUSED', last_output = ?, updated_at = ? WHERE id = ?",
                            (out, _utc_now(), step_id),
                        )
                        conn.execute("UPDATE wall_jobs SET status = 'PAUSED', updated_at = ? WHERE id = ?", (_utc_now(), job_id))
                    return {"status": "PAUSED", "job_id": job_id, "step": step_num, "prompt": out, "job": self.get_job(job_id)}

                if _is_error_output(out):
                    prev_err = out
                    if attempts < max_att:
                        with self._conn() as conn:
                            conn.execute(
                                "UPDATE wall_steps SET status = 'PENDING', last_error = ?, updated_at = ? WHERE id = ?",
                                (prev_err, _utc_now(), step_id),
                            )
                        if callable(on_status):
                            on_status(f"Step {step_num} hit a snag — retrying now.")
                        continue

                    with self._conn() as conn:
                        conn.execute(
                            "UPDATE wall_steps SET status = 'FAILED', last_error = ?, updated_at = ? WHERE id = ?",
                            (prev_err, _utc_now(), step_id),
                        )
                    self._block_remaining(job_id, step_num)
                    if callable(on_status):
                        on_status(f"Step {step_num} couldn't complete after retry ({prev_err}); stopped remaining steps.")
                    return {"status": "FAILED", "job_id": job_id, "failed_step": step_num, "error": prev_err, "job": self.get_job(job_id)}

                with self._conn() as conn:
                    conn.execute(
                        "UPDATE wall_steps SET status = 'DONE', last_output = ?, last_error = '', updated_at = ? WHERE id = ?",
                        (out, _utc_now(), step_id),
                    )
                break

    def complete_paused_step(self, job_id: str, output: str, executor_fn, on_status=None) -> dict:
        job = self.get_job(job_id)
        if not job:
            raise KeyError(f"Unknown job_id: {job_id}")
        paused = next((s for s in job["steps"] if s["status"] == "PAUSED"), None)
        if paused:
            now = _utc_now()
            with self._conn() as conn:
                conn.execute(
                    "UPDATE wall_steps SET status = 'DONE', last_output = ?, last_error = '', updated_at = ? WHERE id = ?",
                    (str(output or "Confirmed."), now, paused["id"]),
                )
                conn.execute("UPDATE wall_jobs SET status = 'PENDING', updated_at = ? WHERE id = ?", (now, job_id))
        return self.run_job(job_id, executor_fn, on_status=on_status)

    def resume_paused(self, job_id: str, user_choice: str, executor_fn, on_status=None) -> dict:
        job = self.get_job(job_id)
        if not job:
            raise KeyError(f"Unknown job_id: {job_id}")
        paused = next((s for s in job["steps"] if s["status"] == "PAUSED"), None)
        if not paused:
            return self.run_job(job_id, executor_fn, on_status=on_status)

        prev_prompt = (paused.get("last_output") or "").strip()
        if prev_prompt:
            refined = f"{paused['task']}\n[Previous options shown: {prev_prompt[:500]}]\n[User clarified: {user_choice.strip()}]"
        else:
            refined = f"{paused['task']} [User clarified: {user_choice.strip()}]"

        now = _utc_now()
        with self._conn() as conn:
            conn.execute(
                "UPDATE wall_steps SET task = ?, status = 'PENDING', attempts = 0, last_error = '', updated_at = ? WHERE id = ?",
                (refined, now, paused["id"]),
            )
            conn.execute("UPDATE wall_jobs SET status = 'PENDING', updated_at = ? WHERE id = ?", (now, job_id))
        return self.run_job(job_id, executor_fn, on_status=on_status)


if __name__ == "__main__":
    import tempfile
    p1 = _parse_steps_json('{"steps":[{"step":1,"task":"Send email","route":"web","depends_on":null}]}', "x")
    assert p1[0]["route"] == "web"
    p2 = _parse_steps_json('[{"step":1,"task":"Play Boba Tunnel","route":"gui","depends_on":null}]', "x")
    assert p2[0]["route"] == "gui"
    # Verify legacy DB without 'route' column migrates cleanly + 401 short-circuits and disables key
    tmp = os.path.join(tempfile.gettempdir(), f"wall_mig_{uuid.uuid4().hex[:6]}.sqlite3")
    try:
        c = sqlite3.connect(tmp)
        c.execute("CREATE TABLE wall_jobs (id TEXT PRIMARY KEY, raw_command TEXT NOT NULL, planner_source TEXT NOT NULL DEFAULT 'pending', status TEXT NOT NULL DEFAULT 'PENDING', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
        c.execute("CREATE TABLE wall_steps (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, step_num INTEGER NOT NULL, task TEXT NOT NULL, depends_on INTEGER, status TEXT NOT NULL DEFAULT 'PENDING', attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 2, last_output TEXT NOT NULL DEFAULT '', last_error TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL)")
        c.commit()
        c.close()
        w = IntentWall(db_path=tmp, use_cloud=False, local_planner_fn=lambda _: '{"steps":[{"step":1,"task":"Check AQI","route":"web","depends_on":null}]}')
        job = w.submit("what is Kolkata AQI?")
        assert job["steps"][0]["route"] == "web"

        orig_post, calls = requests.post, []
        class _Resp401:
            status_code = 401
            text = "Wrong API Key"
        try:
            requests.post = lambda *a, **kw: (calls.append(a[0]), _Resp401())[1]
            w.groq_api_key, w.cerebras_api_key, w.gemini_api_key = "", "bad_key", ""
            try:
                w._default_cloud_plan("open notepad")
                assert False, "Expected RuntimeError on 401"
            except RuntimeError:
                pass
            assert len(calls) == 1 and w.cerebras_api_key == ""
        finally:
            requests.post = orig_post
            try:
                from idle_coach import DISABLED_CLOUD_PROVIDERS
                DISABLED_CLOUD_PROVIDERS.discard("cerebras")
            except Exception:
                pass

        print("✅ IntentWall router, migration & 401 short-circuit self-check passed!")
    finally:
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(tmp + ext):
                os.remove(tmp + ext)
