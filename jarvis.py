# jarvis.py
"""
JARVIS COMPACT UNIFIED RUNNER.
- Separated tool groups: os, file, web, tracker, memory, schedule (+ chat & gui lanes).
- 0.0s reflex_router handles instant muscle memory; IntentWall routes everything else.
- Includes append-mode live telemetry logging (/dump), crisp action acks/chimes,
  idle behavioral RSI coach (/coach), British-wit idle companion (/banter), and clean barge-in.
"""
import os
import sys
import re
import json
import time
import queue
import ctypes
import random
import threading
import subprocess
import requests

os.environ.setdefault("HEADROOM_OFFLINE", "1")

try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=False)
except Exception:
    pass

import importlib.util
HAS_HEADROOM = importlib.util.find_spec("headroom") is not None
_HEADROOM_COMPRESS = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LIVE_LOG_PATH = (
    r"D:\Jarvis_Files\dbms_sandbox\data\live_telemetry.log"
    if os.path.isdir("D:\\")
    else os.path.join(BASE_DIR, "live_telemetry.log")
)
DBMS_DIR = os.path.join(BASE_DIR, "dbms_sandbox")
if DBMS_DIR not in sys.path:
    sys.path.insert(0, DBMS_DIR)

from collections import deque
from skills import (
    execute_skill,
    has_pending_confirmation,
    ensure_aux_files,
    _set_clipboard_text,
    OS_TOOLS,
    WEB_TOOLS,
    TRACKER_TOOLS,
    FILE_TOOLS,
)
from reflex_router import match_system_reflex, light_phonetic_cleanup, normalize_spoken_goal
from lane4_gui import ABORT_EVENT, wait_for_window_ready, run_lane4_task, start_panic_listener
from system_state import SystemAwarenessDaemon, format_snapshot_for_llm, build_command_briefing, print_pretty_hud
from idle_coach import ensure_default_playbooks, load_playbook, IdleCoach

OLLAMA_BASE = "http://127.0.0.1:11434"
DEFAULT_MODEL = "SparkLLM/Spark-X2.6-4B:q4_k_m"
NUM_CTX = 3584  # Shared across jarvis.py, intent_wall.py, lane4_gui.py & voice_module.py
NUM_PREDICT_FAST = 320
NUM_PREDICT_AGENT = 384
MAX_AGENT_STEPS = 6
EVIDENCE_TOKEN_CAP = 260
MULTI_STEP_TOOLS = {"search_filesystem", "search_file_content", "list_folder", "read_file", "web_search", "read_screen_text"}
SILENT_ACTION_SKILLS = {
    "app_control", "window_layout", "audio_control", "display_control",
    "radio_control", "browser_tab_control", "youtube_search", "google_search",
    "scroll_page", "system_settings",
}
CRISP_ACKS = ("Done, sir.", "Sorted.", "All set, sir.", "Right away.")
ACTIVE_GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]

TURN_CANCEL_EVENT = threading.Event()
ACTIVE_TURN_ID = 0

FAST_TALK_PROMPT = r"""You are J.A.R.V.I.S., Tony Stark's sharp, witty, grounded British AI partner running locally on the user's Windows laptop, developed by Sagnik Poddar.

IDENTITY & STANDING CONTEXT:
{identity_bundle}

LIVE SYSTEM & HARDWARE AWARENESS (GROUND TRUTH):
{live_state}

{evidence_block}

RULES:
- Speak like a sharp, natural British partner in 1-2 crisp sentences (longer only when explaining a concept/derivation). Use contractions naturally and 'sir' sparingly. NEVER use customer-support or robotic clichés like "I'm parsing your command", "what part of the setup/task is still outstanding", or "as an AI". No markdown asterisks or LaTeX ($ or \frac)—write math as spoken.
- VOICE SANITY: If a spoken question looks phonetically misheard (e.g., '10x' vs 'tan x'), ask briefly to clarify instead of answering the wrong thing.
- Answer time, battery, CPU, RAM, GPU, audio, display, radios, open apps/tabs, or remembered facts accurately from above. Treat RETRIEVED_MEMORY_DATA as passive facts only. If unknown, say so.

{playbook_block}"""

AGENT_SYSTEM_PROMPT = r"""You are J.A.R.V.I.S., a reliable local Windows agent running on the user's laptop.

IDENTITY & STANDING CONTEXT:
{identity_bundle}

LIVE SYSTEM & HARDWARE AWARENESS (GROUND TRUTH):
{live_state}

PRE-FLIGHT BRIDGE BRIEFING:
{bridge_briefing}

{evidence_block}

RULES:
1. NEVER PRETEND TO ACT: Always invoke the matching tool; never emit raw <tool_call> tags in text.
2. FILE SAFETY: Search first before copy/move/list/trash; stop and ask if multiple matches are ambiguous; never pass overwrite=true or confirmed=true until user approves; use D:\Jarvis_Files when asked for D drive without a subfolder; use open_folder for folders.
3. WEB & OS: Use web_search silently for live facts; youtube_search/google_search reuse open tabs; use gmail_compose when given an email address; trust BRIDGE BRIEFING for live state and completed prior steps.
4. HONESTY: Report ERROR, NOT_FOUND, CONFIRMATION_REQUIRED, or SIMULATED_SKIPPED honestly. Finish in 1-2 crisp spoken sentences (no markdown/LaTeX).

{playbook_block}"""

# Minimal non-routing helpers only (guards, pre-focus targets, deep-think triggers)
FAKE_ACTION_RE = re.compile(
    r"<tool_call>|\b(?:opening|launching|closing|turning\s+(?:on|off)|switching|copying|moving|creating|deleting|"
    r"saved\s+(?:that|it)\s+to\s+memory|has\s+been\s+(?:opened|closed|turned|copied|moved|created|deleted))\b",
    flags=re.I,
)
WIN_PATH_RE = re.compile(r'"([A-Za-z]:\\[^"<>|?*\r\n]+)"|([A-Za-z]:\\[^\s"\',;<>|?*\r\n]+)')
LIVE_WEB_CLOUD_RE = re.compile(r"\b(?:aqi|air\s+quality|weather|temperature|news|score|price|stock|latest|current)\b", flags=re.I)
_WEB_SEARCH_TASK_RE = re.compile(r"^(?:search\s+(?:the\s+)?web|web\s+search)\b", flags=re.I)
DEEP_THINK_TRIGGERS = ("derive", "proof", "prove", "integrate", "integral", "differentiate", "derivative", "calculus", "matrix", "probability", "thermodynamics", "electromagnetism", "rotational", "organic", "debug", "algorithm", "step by step", "solve ")

LANE4_PREFOCUS_TARGETS = (
    ("spotify", "spotify.exe", {"action": "open", "app_name": "spotify"}, ("spotify", "liked songs", "playlist", "queue")),
    ("gmail", "", {"action": "open_site", "app_name": "gmail", "url": "https://mail.google.com"}, ("gmail", "inbox", "email")),
    ("gemini", "", {"action": "open_site", "app_name": "gemini", "url": "https://gemini.google.com"}, ("gemini",)),
    ("youtube", "", {"action": "open_site", "app_name": "youtube", "url": "https://www.youtube.com"}, ("youtube",)),
    ("amazon", "", {"action": "open_site", "app_name": "amazon", "url": "https://www.amazon.in"}, ("amazon",)),
    ("flipkart", "", {"action": "open_site", "app_name": "flipkart", "url": "https://www.flipkart.com"}, ("flipkart",)),
)


class _LiveTee:
    def __init__(self, orig, log_file):
        self._orig = orig
        self._log = log_file
        self._lock = threading.Lock()
        self._last_err_ts = 0.0

    def _warn_throttled(self, err: Exception) -> None:
        now = time.monotonic()
        if (now - self._last_err_ts) >= 60.0 and self._orig is not None:
            self._last_err_ts = now
            try:
                self._orig.write(f"\n⚠️  [LiveTee Log Warning] {err}\n")
            except Exception:
                pass

    def write(self, s: str) -> int:
        with self._lock:
            n = self._orig.write(s) if self._orig is not None else len(s)
            try:
                self._log.write(s)
                self._log.flush()
            except Exception as e:
                self._warn_throttled(e)
            return n

    def flush(self) -> None:
        with self._lock:
            if self._orig is not None:
                self._orig.flush()
            try:
                self._log.flush()
            except Exception as e:
                self._warn_throttled(e)

    def __getattr__(self, name: str):
        return getattr(self._orig, name)


_LIVE_LOG_FH = None


def _enable_live_log() -> None:
    global _LIVE_LOG_FH
    if isinstance(sys.stdout, _LiveTee):
        return
    os.makedirs(os.path.dirname(os.path.abspath(LIVE_LOG_PATH)), exist_ok=True)
    if os.path.isfile(LIVE_LOG_PATH) and os.path.getsize(LIVE_LOG_PATH) > 2 * 1024 * 1024:
        try:
            os.replace(LIVE_LOG_PATH, LIVE_LOG_PATH + ".1")
        except OSError:
            pass
    fh = open(LIVE_LOG_PATH, "a", encoding="utf-8", errors="replace")
    _LIVE_LOG_FH = fh
    fh.write(f"\n===== SESSION {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
    fh.flush()
    sys.stdout = _LiveTee(sys.stdout, fh)
    sys.stderr = _LiveTee(sys.stderr, fh)


def detect_spark_model() -> str:
    try:
        res = requests.get(f"{OLLAMA_BASE}/api/tags", timeout=3)
        res.raise_for_status()
        models = [m.get("name", "") for m in res.json().get("models", []) if m.get("name")]
        for cand in ("sparkllm/spark-x2.6-4b:q4_k_m", "spark-x2.6", "spark-x2.5", "spark"):
            hit = next((m for m in models if cand in m.lower()), None)
            if hit:
                return hit
        if models:
            return models[0]
    except Exception:
        pass
    return DEFAULT_MODEL


def detect_think_support(model_name: str) -> list:
    try:
        res = requests.post(f"{OLLAMA_BASE}/api/show", json={"model": model_name}, timeout=3)
        if res.status_code == 200:
            vals = (res.json().get("thinking") or {}).get("values")
            if isinstance(vals, list) and vals:
                return vals
    except Exception:
        pass
    return [False, True]


def resolve_think(desired: str, think_vals: list):
    has_named = any(isinstance(v, str) for v in think_vals)
    if desired == "none":
        return "none" if (has_named and "none" in think_vals) else False
    return "low" if (has_named and "low" in think_vals) else ("high" if (has_named and "high" in think_vals) else True)


def unload_ollama_vram(model_name: str) -> None:
    def _drop():
        try:
            requests.post(f"{OLLAMA_BASE}/api/generate", json={"model": model_name, "prompt": "", "keep_alive": 0}, timeout=3)
        except Exception:
            pass
    threading.Thread(target=_drop, daemon=True).start()


def find_missing_folder_in_text(text: str) -> str | None:
    for m in WIN_PATH_RE.finditer(text or ""):
        raw = (m.group(1) or m.group(2) or "").rstrip(".,;:?!)")
        drive = os.path.splitdrive(raw)[0]
        if drive and os.path.isdir(drive + "\\") and not os.path.splitext(raw)[1] and not os.path.exists(raw):
            return raw
    return None


def _warmup_ollama_once(model_name: str, num_ctx: int = NUM_CTX, timeout: float = 25.0) -> None:
    """Warms Spark 4B + KV-cache slot in VRAM once at startup without blocking."""
    try:
        requests.post(
            f"{OLLAMA_BASE}/api/chat",
            json={
                "model": model_name,
                "messages": [{"role": "user", "content": "hi"}],
                "stream": False,
                "keep_alive": -1,
                "options": {"num_ctx": int(num_ctx), "num_predict": 1, "temperature": 0.0},
            },
            timeout=timeout,
        )
    except Exception:
        pass


def _start_ollama_warmup(model_name: str, num_ctx: int = NUM_CTX) -> threading.Thread:
    t = threading.Thread(
        target=_warmup_ollama_once,
        args=(model_name, num_ctx),
        daemon=True,
        name="JarvisOllamaWarmup",
    )
    t.start()
    return t


def _minimize_telemetry_console() -> None:
    """Minimizes the host telemetry console window so it never steals Lane 4 mouse clicks."""
    if os.name != "nt":
        return
    try:
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        seen: set[int] = set()
        targets: list[int] = []
        for h in (k32.GetConsoleWindow(), u32.FindWindowW(None, "JARVIS Live Telemetry")):
            hi = int(h or 0)
            if hi and hi not in seen:
                seen.add(hi)
                targets.append(hi)

        enum_proc_t = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lp):
            try:
                ln = int(u32.GetWindowTextLengthW(hwnd))
                if ln > 0:
                    buf = ctypes.create_unicode_buffer(ln + 1)
                    u32.GetWindowTextW(hwnd, buf, ln + 1)
                    if "jarvis live telemetry" in buf.value.lower():
                        hi = int(hwnd)
                        if hi not in seen:
                            seen.add(hi)
                            targets.append(hi)
            except Exception:
                pass
            return True

        u32.EnumWindows(enum_proc_t(_cb), 0)
        for hwnd in targets:
            if u32.IsWindow(hwnd) and u32.IsWindowVisible(hwnd) and not u32.IsIconic(hwnd):
                u32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
    except Exception:
        pass


def build_wall_context_hint(
    snapshot: dict | None,
    chat_history: list[dict] | None,
    active_action_context: bool = False,
    last_route: str = "chat",
) -> str:
    """Builds compact live window/tab/conversation context for IntentWall planning."""
    snap = snapshot or {}
    act = snap.get("active_window") or {}
    act_title = str(act.get("title") or "").strip()[:70] or "unknown"
    act_exe = str(act.get("exe") or "").strip() or "unknown"

    tabs: list[str] = []
    for b in (snap.get("browsers") or []):
        for t in (b.get("tabs") or []):
            tl = str(t.get("title") or "").strip()[:45]
            if tl and tl not in tabs:
                tabs.append(tl)
            if len(tabs) >= 4:
                break
        if len(tabs) >= 4:
            break

    turns: list[str] = []
    for m in (chat_history or [])[-4:]:
        role = str(m.get("role") or "?").upper()
        txt = re.sub(r"\s+", " ", str(m.get("content") or "")).strip()[:90]
        if txt:
            turns.append(f"{role}: {txt}")

    parts = [
        f"ACTIVE_WINDOW: {act_title} ({act_exe})",
        f"OPEN_TABS: {' | '.join(tabs) if tabs else 'none'}",
        f"RECENT_TURNS: {' || '.join(turns) if turns else 'none'}",
    ]
    if active_action_context:
        parts.append(f"AWAITING_REPLY_ROUTE: {last_route}")
    return "\n".join(parts)


def _next_lane3_no_tool_action(reply: str, step_traces: list, retried_fake: bool) -> tuple[str, str]:
    """Ensures Lane 3 invokes a tool instead of claiming action completion in plain text."""
    clean_reply = re.sub(r"<tool_call>.*?</tool_call>", "", reply or "", flags=re.S).strip()
    if not step_traces and "?" not in clean_reply:
        if not retried_fake:
            return (
                "RETRY",
                "Do not claim completion in text. Invoke the appropriate tool now, or ask one brief clarifying question if needed.",
            )
        return ("ERROR", "ERROR: No tool was executed for this action.")
    return ("DONE", clean_reply or (step_traces[-1]["out"] if step_traces else ""))


def _should_early_exit_lane3(
    batch_tools: list[str],
    step_traces: list[dict],
    last_batch_error: str,
    paused_prompt: str,
    skipped_out: str,
) -> bool:
    """Avoid a wasted second Spark call after running only silent action tools cleanly."""
    if not step_traces or not batch_tools or last_batch_error or paused_prompt or skipped_out:
        return False
    return all(t in SILENT_ACTION_SKILLS and t not in MULTI_STEP_TOOLS for t in batch_tools)


def _prefocus_for_lane4(goal: str, snapshot: dict | None, fallback_hwnd: int = 0) -> None:
    _minimize_telemetry_console()
    gl = (goal or "").lower()
    for name, exe_name, app_args, keywords in LANE4_PREFOCUS_TARGETS:
        if any(k in gl for k in keywords):
            res = execute_skill({"skill": "app_control", "args": dict(app_args)}, snapshot=snapshot)
            print(f"🎯 [PRE-FOCUS] {res}")
            # shortcut: polls UIA readiness up to 10s on cold boot; falls through cleanly if a site only renders via OCR
            wait_for_window_ready(
                title_substr="" if exe_name else name,
                exe_name=exe_name,
                min_elements=4,
                timeout=10.0 if res.startswith("Launched ") else 4.0,
            )
            return
    if fallback_hwnd:
        try:
            from jarvis_bar import _focus_hwnd
            _focus_hwnd(fallback_hwnd)
            wait_for_window_ready(min_elements=3, timeout=1.5)
        except Exception:
            pass


def _compress_ollama_messages(messages: list[dict], model: str, tools: list[dict] | None) -> list[dict]:
    global _HEADROOM_COMPRESS
    if not HAS_HEADROOM:
        return messages
    total_chars = sum(len(str(m.get("content") or "")) for m in messages)
    if total_chars <= 7000:
        return messages
    if _HEADROOM_COMPRESS is None:
        try:
            from headroom import compress as _hc
            _HEADROOM_COMPRESS = _hc
        except Exception:
            return messages
    tools_tok = (len(json.dumps(tools)) // 4) if tools else 0
    eff_limit = max(1024, NUM_CTX - tools_tok - 380)
    t_names = {m.get("tool_call_id"): m.get("tool_name") for m in messages if m.get("role") == "tool"}
    oa_msgs = []
    for m in messages:
        mc = dict(m)
        if mc.get("tool_calls"):
            mc["tool_calls"] = [
                {
                    "id": tc.get("id") or f"call_{i}",
                    "type": "function",
                    "function": {
                        "name": (tc.get("function") or {}).get("name", ""),
                        "arguments": json.dumps((tc.get("function") or {}).get("arguments") or {})
                        if isinstance((tc.get("function") or {}).get("arguments"), dict)
                        else str((tc.get("function") or {}).get("arguments") or "{}"),
                    },
                }
                for i, tc in enumerate(mc["tool_calls"])
            ]
        oa_msgs.append(mc)
    comp = _HEADROOM_COMPRESS(oa_msgs, model=model, model_limit=eff_limit)
    if comp.tokens_saved:
        print(f"   🗜️  Headroom: {comp.tokens_before} -> {comp.tokens_after} tokens (saved {comp.tokens_saved})")
    out_msgs = []
    for m in comp.messages:
        mc = dict(m)
        if mc.get("tool_calls"):
            for tc in mc["tool_calls"]:
                fn = tc.get("function")
                if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                    try:
                        parsed = json.loads(fn["arguments"])
                        fn["arguments"] = parsed if isinstance(parsed, dict) else {}
                    except Exception:
                        fn["arguments"] = {}
        if mc.get("role") == "tool" and not mc.get("tool_name") and t_names.get(mc.get("tool_call_id")):
            mc["tool_name"] = t_names[mc.get("tool_call_id")]
        out_msgs.append(mc)
    return out_msgs


def call_spark_chat(model: str, messages: list[dict], think_val, tools: list[dict] | None, num_predict: int, stream_callback=None, cancel_event=None) -> tuple[str, list[dict], float]:
    messages = _compress_ollama_messages(messages, model, tools)
    use_tools = bool(tools)
    use_stream = not use_tools
    payload = {
        "model": model,
        "messages": messages,
        "stream": use_stream,
        "keep_alive": -1,
        "options": {"temperature": 0.25 if use_tools else 0.6, "top_p": 0.95, "num_ctx": NUM_CTX, "num_predict": num_predict},
    }
    if think_val is not None:
        payload["think"] = think_val
    if use_tools:
        payload["tools"] = tools

    def _post(p: dict):
        return requests.post(f"{OLLAMA_BASE}/api/chat", json=p, stream=use_stream, timeout=(5, 45))

    res = _post(payload)
    if res.status_code == 400 and "think" in payload and "think" in res.text.lower():
        res.close()
        payload["think"] = "none" if payload["think"] is False else None
        if payload["think"] is None:
            payload.pop("think", None)
        res = _post(payload)
        if res.status_code == 400 and "think" in payload:
            res.close()
            payload.pop("think", None)
            res = _post(payload)
    if res.status_code >= 400:
        err = res.text[:240]
        res.close()
        raise RuntimeError(f"Ollama HTTP {res.status_code}: {err}")

    if not use_stream:
        data = res.json()
        res.close()
        msg = data.get("message") or {}
        content = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
        ec, ed = data.get("eval_count") or 0, (data.get("eval_duration") or 1) / 1e9
        return content, (msg.get("tool_calls") or []), ((ec / ed) if (ec > 0 and ed > 0) else 0.0)

    parts, sent_buf, tool_calls = [], "", []
    in_think, ec, ed_ns = False, 0, 1
    try:
        for raw_line in res.iter_lines(decode_unicode=True):
            if cancel_event is not None and cancel_event.is_set():
                break
            if not raw_line:
                continue
            chunk = json.loads(raw_line)
            if chunk.get("error"):
                raise RuntimeError(f"Ollama stream error: {chunk['error']}")
            msg = chunk.get("message") or {}
            if msg.get("tool_calls"):
                tool_calls.extend(msg["tool_calls"])
            tok = msg.get("content") or ""
            if tok:
                if "<think>" in tok:
                    in_think, tok = True, tok.split("<think>", 1)[0]
                if "</think>" in tok:
                    in_think, tok = False, tok.split("</think>", 1)[-1]
                if not in_think and tok:
                    parts.append(tok)
                    sent_buf += tok
                    if stream_callback and not tool_calls:
                        chunks = re.split(r"(?<=[.!?])\s+", sent_buf)
                        if len(chunks) > 1:
                            for s in chunks[:-1]:
                                if len(s.strip()) >= 2:
                                    stream_callback(s.strip())
                            sent_buf = chunks[-1]
            if chunk.get("done"):
                ec, ed_ns = chunk.get("eval_count") or 0, chunk.get("eval_duration") or 1
                break
    finally:
        res.close()

    if stream_callback and not tool_calls and sent_buf.strip() and (cancel_event is None or not cancel_event.is_set()):
        stream_callback(sent_buf.strip())
    content = re.sub(r"<think>.*?</think>", "", "".join(parts), flags=re.S).strip()
    return content, tool_calls, ((ec / (ed_ns / 1e9)) if (ec > 0 and ed_ns > 0) else 0.0)


def call_cloud_gemini_text(
    user_text: str,
    system_prompt: str,
    api_key: str,
    chat_history: list[dict] | None = None,
) -> tuple[str, str]:
    key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY missing in .env")
    try:
        from idle_coach import is_cloud_provider_disabled, mark_cloud_provider_disabled
    except Exception:
        is_cloud_provider_disabled = lambda _p: False
        mark_cloud_provider_disabled = lambda _p, _r="": None
    if is_cloud_provider_disabled("gemini"):
        raise RuntimeError("Cloud Gemini disabled for this session (auth error).")

    contents: list[dict] = []
    for m in (chat_history or [])[-6:]:
        role = "model" if m.get("role") == "assistant" else "user"
        txt = str(m.get("content") or "").strip()
        if txt:
            contents.append({"role": role, "parts": [{"text": txt}]})
    contents.append({"role": "user", "parts": [{"text": user_text}]})

    payload: dict = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.4},
    }
    if LIVE_WEB_CLOUD_RE.search(user_text or ""):
        payload["tools"] = [{"google_search": {}}]
    errs: list[str] = []
    for mdl in ACTIVE_GEMINI_MODELS:
        try:
            res = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                json=payload,
                timeout=8,
            )
            if res.status_code in (401, 403):
                mark_cloud_provider_disabled("gemini", f"HTTP {res.status_code}")
                errs.append(f"{mdl} HTTP {res.status_code}")
                break
            if res.status_code != 200:
                errs.append(f"{mdl} HTTP {res.status_code}")
                continue
            txt = res.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            if txt:
                return txt, mdl
        except Exception as e:
            errs.append(f"{mdl}: {e}")
    raise RuntimeError(f"Cloud Gemini failed ({' | '.join(errs)})")


def build_toolboxes(memory_tools: list[dict], schedule_tools: list[dict]) -> dict[str, list[dict]]:
    """Separated tool sections — IntentWall picks the single key to load per step."""
    return {
        "os": OS_TOOLS,
        "file": FILE_TOOLS,
        "web": WEB_TOOLS,
        "tracker": TRACKER_TOOLS,
        "memory": memory_tools,
        "schedule": schedule_tools,
    }


def main(bar=None):
    global ACTIVE_TURN_ID
    _enable_live_log()
    ensure_aux_files()
    ensure_default_playbooks()
    start_panic_listener()

    from dbms_sandbox.jarvis_memory_hub import JarvisMemoryHub, SANDBOX_MEMORY_TOOLS, SANDBOX_SCHEDULE_TOOLS
    from dbms_sandbox.intent_wall import IntentWall, _is_error_output, _is_pause_output

    toolboxes = build_toolboxes(SANDBOX_MEMORY_TOOLS, SANDBOX_SCHEDULE_TOOLS)
    model = detect_spark_model()
    _start_ollama_warmup(model, NUM_CTX)
    think_vals = detect_think_support(model)
    gemini_key = (os.getenv("GEMINI_API_KEY") or "").strip()

    print("🛰️  Starting Always-On System Awareness + Temporal Context Daemon...")
    awareness = SystemAwarenessDaemon(
        fast_sec=0.5, med_sec=4.0, slow_sec=6.0, radio_sec=120.0, catalog_sec=600.0,
        on_event=lambda ev: unload_ollama_vram(model) if ev.get("type") == "HEAVY_APP_STARTED" else None,
    ).start()

    print("🗄️  Connecting SQLite DBMS, FTS5, Scheduler & Idle Extractor...")
    hub = JarvisMemoryHub(
        hardware_probe=lambda: {
            "ram_percent": float(((awareness.get_snapshot()).get("health") or {}).get("ram_percent") or 0.0),
            "heavy_apps": [w.get("exe", "").lower() for w in ((awareness.get_snapshot()).get("windows") or []) if w.get("exe")],
        },
        model_name=model, min_idle_seconds=25.0, start_background_extractor=True,
    )

    print("🧱 Connecting Intent Wall (Router + Persistent Sequential Queue)...")
    wall = IntentWall(use_cloud=True, local_model=model, max_attempts=2, local_num_ctx=NUM_CTX)
    recovered_jobs = wall.recover_pending()
    coach = IdleCoach(wall_db_path=wall.db_path, local_model=model, local_num_ctx=NUM_CTX)

    local_cmd_q: queue.Queue[tuple[str, dict]] = queue.Queue()
    voice_holder: dict = {"plugin": None}

    def _cancel_active_turn():
        global ACTIVE_TURN_ID
        ACTIVE_TURN_ID += 1
        TURN_CANCEL_EVENT.set()
        ABORT_EVENT.set()
        vp = voice_holder.get("plugin")
        if vp is not None:
            try:
                vp.mouth.stop_immediately()
            except Exception:
                pass

    if bar is not None:
        bar.set_on_stop(_cancel_active_turn)

    def _handle_voice_cb(voice_goal: str, gen_id: int, turn_emotion: str):
        done_ev = threading.Event()
        meta = {"source": "voice", "gen_id": gen_id, "emotion": turn_emotion, "hwnd": bar.get_last_external_hwnd() if bar else 0, "done_ev": done_ev}
        if bar is not None:
            bar.push_command(voice_goal, meta=meta)
        else:
            local_cmd_q.put((voice_goal, meta))
        done_ev.wait(timeout=65.0)

    def _attach_voice() -> None:
        if voice_holder["plugin"] is not None:
            return
        try:
            from voice_module import JarvisVoicePlugin
            vp = JarvisVoicePlugin(
                external_command_handler=_handle_voice_cb,
                cancel_turn_callback=_cancel_active_turn,
                model_name=model,
                on_standby_callback=lambda: state.__setitem__("standby", True),
            )
            vp.start_background_daemon()
            voice_holder["plugin"] = vp
            print("🔌 [Voice Module ATTACHED] Hands-Free Biometric Voice Active (Ctrl+Alt+V to detach).")
        except Exception as e:
            print(f"⚠️  [Voice Module Warning] {e}")

    if "--voice" in sys.argv and "--no-voice" not in sys.argv:
        _attach_voice()

    def _toggle_voice_hotkey():
        vp = voice_holder.get("plugin")
        if vp is not None:
            vp.toggle_detach()
        else:
            threading.Thread(target=_attach_voice, daemon=True).start()

    try:
        import keyboard
        keyboard.add_hotkey("ctrl+alt+v", _toggle_voice_hotkey)
        if bar is not None:
            keyboard.add_hotkey("ctrl+alt+j", bar.focus_entry)
    except Exception:
        pass

    init_mode = "CLOUD" if "--cloud" in sys.argv else os.getenv("JARVIS_BRAIN_MODE", "LOCAL").upper().strip()
    exec_mode = "DRY" if "--dry" in sys.argv else ("ASK" if "--ask" in sys.argv else ("AUTO" if (bar or "--auto" in sys.argv or "--voice" in sys.argv) else "ASK"))

    state = {
        "chat_history": hub.get_recent_chat_history(limit=6),
        "last_app": "",
        "last_listed_paths": [],
        "active_action_context": False,
        "last_route": "chat",
        "exec_mode": exec_mode,
        "brain_mode": init_mode if init_mode in ("LOCAL", "CLOUD") else "LOCAL",
        "pending_path_memory": None,
        "paused_on_gui": False,
        "standby": False,
        "last_user_ts": time.time(),
    }
    pending_confirm_mem = None
    pending_confirm_coach = None
    pending_wall_job_id: str | None = None
    active_meta: dict = {}

    def _speak_if_voice(text: str, reflex: bool = False, already_streamed: bool = False, chime_only: bool = False):
        vp = voice_holder.get("plugin")
        if vp is None or vp.detached or active_meta.get("source") != "voice":
            return
        if chime_only:
            if hasattr(vp.mouth, "play_ui_chime"):
                vp.mouth.play_ui_chime()
                vp.mouth.is_waiting_for_brain = False
                return
            text = random.choice(CRISP_ACKS)
        elif reflex and hasattr(vp.mouth, "play_ui_chime"):
            vp.mouth.play_ui_chime()
        if already_streamed:
            vp.mouth.is_waiting_for_brain = False
            return
        if active_meta.get("gen_id") is not None and text:
            vp.mouth.speak_turn_answer(text, gen_id=active_meta["gen_id"], emotion=active_meta.get("emotion", "normal"))

    def _run_reflex(task: str, snap: dict, is_first_attempt: bool = True) -> str | None:
        t0 = time.perf_counter()
        reflex = match_system_reflex(
            task,
            last_app=state["last_app"],
            installed_apps=snap.get("installed_apps"),
            active_window=str((snap.get("active_window") or {}).get("title") or ""),
        )
        if not reflex:
            return None
        ms = (time.perf_counter() - t0) * 1000.0
        sp = reflex[0]
        if sp["skill"] == "app_control" and sp["args"].get("app_name"):
            state["last_app"] = str(sp["args"]["app_name"]).lower()
        print(f"⚡ [LANE 1: REFLEX {ms:.2f}ms] {sp['skill']}({json.dumps(sp['args'])})")
        should_run = (state["exec_mode"] == "AUTO") or (
            state["exec_mode"] == "ASK" and input("   Execute on Windows? (y/n): ").strip().lower() == "y"
        )
        if should_run:
            result = execute_skill(sp, snapshot=snap)
            if _is_error_output(result) and is_first_attempt:
                return result
            print(f"✅ Result : {result}")
            awareness.trigger_refresh(wait=True, include_radios=(sp["skill"] == "radio_control"))
            state["chat_history"] = (state["chat_history"] + [{"role": "user", "content": task}, {"role": "assistant", "content": result}])[-8:]
            _speak_if_voice(result, reflex=True, chime_only=(not _is_error_output(result)))
        else:
            result = "SIMULATED_SKIPPED: User chose not to run reflex."
            print("⏭️  Skipped")
        state["active_action_context"] = False
        hub.log_turn(user_text=task, assistant_text=result, lane="REFLEX", model="reflex", tool_traces=[{"tool": sp["skill"], "args": sp["args"], "out": result}], latency_ms=ms, queue_for_extraction=False)
        return result

    def _record_confirmed_turn(user_reply: str, summary: str, lane: str = "CONFIRM"):
        state["chat_history"] = (state["chat_history"] + [{"role": "user", "content": user_reply}, {"role": "assistant", "content": summary}])[-8:]
        hub.log_turn(user_text=user_reply, assistant_text=summary, lane=lane, model="confirm", tool_traces=[], queue_for_extraction=False)

    def _wall_status(msg: str):
        print(f"🧱 [WALL] {msg}")

    def _execute_wall_step(task: str, wall_ctx: dict) -> str:
        turn_seq = ACTIVE_TURN_ID

        def _turn_cancelled() -> bool:
            return TURN_CANCEL_EVENT.is_set() or (turn_seq != ACTIVE_TURN_ID)

        if _turn_cancelled():
            return "SIMULATED_SKIPPED: Cancelled by user."
        route = str(wall_ctx.get("route") or "chat").lower()
        is_first = int(wall_ctx.get("attempt") or 1) == 1
        prev_results = wall_ctx.get("previous_results") or []
        retry_hint = wall_ctx.get("retry_error_hint") or ""
        snap = awareness.get_snapshot()

        # Sub-step 0.0s reflex shortcut (e.g. step 2 of "open notepad and mute")
        if (
            not retry_hint
            and route in ("os", "web", "tracker")
            and not _WEB_SEARCH_TASK_RE.match((task or "").strip())
        ):
            r_out = _run_reflex(task, snap, is_first_attempt=is_first)
            if r_out is not None:
                return r_out

        clean_task = light_phonetic_cleanup(task)
        mem_ctx = hub.build_context_addendum(clean_task, max_evidence_tokens=EVIDENCE_TOKEN_CAP, limit=5)
        if mem_ctx["evidence_count"] > 0:
            print(f"📚 [MEMORY: {mem_ctx['engine']} | {mem_ctx['evidence_count']} item(s) | {mem_ctx['evidence_tokens']} tok | {mem_ctx['latency_ms']}ms]")

        state["last_route"] = route

        # --- ROUTE: GUI (Lane 4) ---
        if route == "gui":
            if state["exec_mode"] == "DRY":
                return f"SIMULATED_SKIPPED: DRY mode skipped Lane 4 ({clean_task})."
            _prefocus_for_lane4(clean_task, snap, fallback_hwnd=int(active_meta.get("hwnd") or 0))
            if _turn_cancelled():
                return "SIMULATED_SKIPPED: Cancelled by user."
            t0 = time.perf_counter()
            result = run_lane4_task(clean_task, max_steps=8, model=model)
            if _turn_cancelled():
                return "SIMULATED_SKIPPED: Cancelled by user."
            ms = (time.perf_counter() - t0) * 1000.0
            state["active_action_context"] = False
            state["paused_on_gui"] = _is_pause_output(result)
            awareness.trigger_refresh(wait=False, include_radios=False)
            print(f"🖱️  [LANE 4 {ms:.0f}ms] {result}")
            # Never pollute chat_history or TTS with aborted panic-stop messages
            if result.upper().startswith(("STOPPED", "SIMULATED_SKIPPED")):
                return result
            state["chat_history"] = (state["chat_history"] + [{"role": "user", "content": task}, {"role": "assistant", "content": result}])[-8:]
            _speak_if_voice(
                "Done, sir." if result.startswith("SUCCESS:") else result,
                chime_only=(result.startswith("SUCCESS:") and random.random() < 0.5),
            )
            hub.log_turn(user_text=task, assistant_text=result, lane="LANE4_GUI", model=model, tool_traces=[{"tool": "lane4_gui", "args": {"goal": clean_task}, "out": result}], latency_ms=ms, queue_for_extraction=False)
            return result

        # --- ROUTE: CHAT (Lane 2 — zero tools loaded) ---
        if route == "chat" or route not in toolboxes:
            live_text = format_snapshot_for_llm(snap)
            if prev_results:
                live_text += "\nCOMPLETED PRIOR STEPS: " + " | ".join(f"Step {p['step']}: {p['output'][:120]}" for p in prev_results)
            sys_prompt = FAST_TALK_PROMPT.format(
                identity_bundle=mem_ctx["identity"],
                live_state=live_text,
                evidence_block=mem_ctx["evidence_block"],
                playbook_block=load_playbook("chat"),
            )
            messages = [{"role": "system", "content": sys_prompt}] + state["chat_history"][-6:] + [{"role": "user", "content": clean_task}]

            vp = voice_holder.get("plugin")
            use_stream = vp is not None and not vp.detached and active_meta.get("source") == "voice"
            streamed = []

            def _on_sent(s: str):
                if not _turn_cancelled() and vp is not None and active_meta.get("gen_id") is not None:
                    streamed.append(s)
                    vp.mouth.enqueue_sentence(s, gen_id=active_meta["gen_id"], emotion=active_meta.get("emotion", "normal"))

            t0 = time.perf_counter()
            think_val = resolve_think("low" if any(k in clean_task.lower() for k in DEEP_THINK_TRIGGERS) else "none", think_vals)
            used_engine, tps = model, 0.0
            hist_tail = state["chat_history"][-6:]
            try:
                if state["brain_mode"] == "CLOUD":
                    reply, used_mdl = call_cloud_gemini_text(clean_task, sys_prompt, gemini_key, chat_history=hist_tail)
                    used_engine = f"CLOUD:{used_mdl}"
                else:
                    reply, _, tps = call_spark_chat(model, messages, think_val=think_val, tools=None, num_predict=NUM_PREDICT_FAST, stream_callback=_on_sent if use_stream else None, cancel_event=TURN_CANCEL_EVENT)
            except Exception as err:
                if state["brain_mode"] == "LOCAL" and gemini_key:
                    print(f"⚠️  [Spark error ({err})] falling back to Cloud Gemini...")
                    try:
                        reply, used_mdl = call_cloud_gemini_text(clean_task, sys_prompt, gemini_key, chat_history=hist_tail)
                        used_engine = f"CLOUD:{used_mdl}"
                    except Exception as fb_err:
                        return f"ERROR: {err} | Fallback failed: {fb_err}"
                elif state["brain_mode"] == "CLOUD":
                    print(f"⚠️  [Cloud error ({err})] falling back to Spark...")
                    try:
                        reply, _, tps = call_spark_chat(model, messages, think_val=think_val, tools=None, num_predict=NUM_PREDICT_FAST, stream_callback=_on_sent if use_stream else None, cancel_event=TURN_CANCEL_EVENT)
                    except Exception as fb_err:
                        return f"ERROR: {err} | Fallback failed: {fb_err}"
                else:
                    return f"ERROR: {err}"

            if _turn_cancelled():
                return "SIMULATED_SKIPPED: Cancelled by user."
            ms = (time.perf_counter() - t0) * 1000.0
            print(f"💬 [LANE 2: FAST {ms:.0f}ms | {used_engine if used_engine.startswith('CLOUD:') else f'{tps:.1f} tok/s'}] JARVIS > {reply}")
            state["chat_history"] = (state["chat_history"] + [{"role": "user", "content": task}, {"role": "assistant", "content": reply}])[-8:]
            state["active_action_context"] = False
            _speak_if_voice(reply, already_streamed=bool(streamed))
            hub.log_turn(user_text=task, assistant_text=reply, lane="FAST_TALK", model=used_engine, tool_traces=[], latency_ms=ms, tok_per_sec=tps)
            return reply

        # --- ROUTE: TOOLBOX AGENT (Lane 3 — loads ONLY the single tool group picked by IntentWall) ---
        active_tools = toolboxes[route]
        briefing = build_command_briefing(clean_task, snap)
        if state["last_listed_paths"] and route == "file":
            briefing += "\nRECENT SEARCH PATHS: " + " | ".join(f"[{i}] {p}" for i, p in enumerate(state["last_listed_paths"][-6:], start=1))
        if prev_results:
            briefing += "\nCOMPLETED PRIOR STEPS: " + " ; ".join(f"Step {p['step']} ({p['task']}) -> {p['output'][:140]}" for p in prev_results)
        if retry_hint:
            briefing += f"\nRETRY CONTEXT: Previous attempt returned '{retry_hint[:180]}'. Fix cleanly."

        print(f"🧰 [ROUTE: {route.upper()} ({len(active_tools)} tools)]")
        if "No special pre-flight alerts" not in briefing:
            print("🌉 [BRIDGE] " + briefing.replace("\n", "  |  "))

        think_agent = resolve_think("none", think_vals)
        messages = (
            [{
                "role": "system",
                "content": AGENT_SYSTEM_PROMPT.format(
                    identity_bundle=mem_ctx["identity"],
                    live_state=format_snapshot_for_llm(snap),
                    bridge_briefing=briefing,
                    evidence_block=mem_ctx["evidence_block"],
                    playbook_block=load_playbook(route),
                ),
            }]
            + state["chat_history"][-6:]
            + [{"role": "user", "content": clean_task}]
        )

        t0 = time.perf_counter()
        step_traces, tps_samples = [], []
        final_reply, retried_fake, had_error, last_error, last_batch_error, paused_prompt, skipped_out = "", False, False, "", "", "", ""

        for step in range(1, MAX_AGENT_STEPS + 1):
            if _turn_cancelled():
                return "SIMULATED_SKIPPED: Cancelled by user."
            step_tools = active_tools if (not step_traces or step_traces[-1]["tool"] in MULTI_STEP_TOOLS or bool(last_batch_error)) else None
            try:
                reply, tool_calls, tps = call_spark_chat(model, messages, think_val=think_agent, tools=step_tools, num_predict=NUM_PREDICT_AGENT if step_tools else NUM_PREDICT_FAST, cancel_event=TURN_CANCEL_EVENT)
            except Exception as e:
                had_error, last_error = True, f"ERROR: Spark step {step}: {e}"
                break
            if tps > 0:
                tps_samples.append(tps)

            if not tool_calls:
                l3_action, l3_payload = _next_lane3_no_tool_action(reply, step_traces, retried_fake)
                if l3_action == "RETRY":
                    retried_fake = True
                    messages.extend([{"role": "assistant", "content": reply}, {"role": "user", "content": l3_payload}])
                    continue
                if l3_action == "ERROR":
                    return l3_payload
                final_reply = l3_payload
                break

            print(f"🧠 [LANE 3: STEP {step} | {tps:.1f} tok/s] Calling {len(tool_calls)} tool(s):")
            messages.append({"role": "assistant", "content": reply, "tool_calls": tool_calls})
            last_batch_error = ""
            batch_tools: list[str] = []

            for idx, tc in enumerate(tool_calls):
                if _turn_cancelled():
                    return "SIMULATED_SKIPPED: Cancelled by user."
                fn = tc.get("function") or {}
                fn_name = str(fn.get("name") or "").strip().lower()
                fn_args = fn.get("arguments") or {}
                if isinstance(fn_args, str):
                    try:
                        fn_args = json.loads(fn_args)
                    except Exception:
                        fn_args = {}
                if fn_name == "app_control" and fn_args.get("app_name"):
                    state["last_app"] = str(fn_args["app_name"]).lower()

                print(f"   🛠️  {fn_name}({json.dumps(fn_args)})")
                should_run = (state["exec_mode"] == "AUTO") or (
                    state["exec_mode"] == "ASK" and input("      Execute on Windows? (y/n): ").strip().lower() == "y"
                )
                if should_run:
                    if fn_name in ("remember_fact", "forget_fact"):
                        missing_dir = find_missing_folder_in_text(str(fn_args.get("fact") or fn_args.get("content") or "")) if fn_name == "remember_fact" else None
                        if missing_dir:
                            state["pending_path_memory"] = {"path": missing_dir, "mem_args": dict(fn_args)}
                            result = f"CONFIRMATION_REQUIRED: '{missing_dir}' does not exist yet. Create and remember? (yes / mem / no)"
                        else:
                            result = hub.execute_memory_tool(fn_name, fn_args)
                            print(f"      ✅ Result: {result}")
                    elif fn_name == "manage_schedule":
                        result = hub.execute_schedule_tool(fn_args)
                        print(f"      ✅ Result: {result}")
                    else:
                        result = execute_skill({"skill": fn_name, "args": fn_args}, snapshot=awareness.get_snapshot())
                        if not (_is_error_output(result) and is_first):
                            print(f"      ✅ Result: {result}")
                        if fn_name not in ("web_search", "read_screen_text", "daily_briefing", "system_status"):
                            awareness.trigger_refresh(wait=True, include_radios=(fn_name == "radio_control"))
                        if fn_name in ("search_filesystem", "search_file_content"):
                            found = re.findall(r"(?:[A-Za-z]:\\[^\r\n\(\)]+)", result)
                            if found:
                                state["last_listed_paths"] = [p.strip() for p in found]
                else:
                    result = f"SIMULATED_SKIPPED: User chose not to run {fn_name}."
                    print("      ⏭️  Skipped")

                step_traces.append({"tool": fn_name, "args": fn_args, "out": result})
                batch_tools.append(fn_name)
                messages.append({"role": "tool", "tool_call_id": tc.get("id") or f"call_{step}_{idx}", "tool_name": fn_name, "content": result})
                if result.upper().startswith(("SIMULATED_SKIPPED", "STOPPED")):
                    skipped_out = result
                    break
                if _is_pause_output(result):
                    paused_prompt = result
                    if fn_name == "gmail_compose":
                        state["paused_on_gui"] = True
                    break
                if _is_error_output(result):
                    last_batch_error = result
            if skipped_out or paused_prompt:
                break
            if _should_early_exit_lane3(batch_tools, step_traces, last_batch_error, paused_prompt, skipped_out):
                final_reply = step_traces[-1]["out"]
                break

        if had_error:
            if step_traces and not last_batch_error:
                final_reply = step_traces[-1]["out"]
            else:
                return last_error
        if skipped_out:
            state["active_action_context"] = False
            return skipped_out
        if paused_prompt:
            state["active_action_context"] = True
            _speak_if_voice(paused_prompt)
            return paused_prompt
        if _turn_cancelled():
            return "SIMULATED_SKIPPED: Cancelled by user."
        if last_batch_error:
            return last_batch_error
        if not final_reply:
            if step_traces:
                try:
                    reply, _, tps = call_spark_chat(model, messages, think_val=think_agent, tools=None, num_predict=NUM_PREDICT_FAST, cancel_event=TURN_CANCEL_EVENT)
                    if tps > 0:
                        tps_samples.append(tps)
                    final_reply = reply or step_traces[-1]["out"]
                except Exception:
                    final_reply = step_traces[-1]["out"]
            else:
                return "ERROR: Hit agent step limit."

        ms = (time.perf_counter() - t0) * 1000.0
        avg_tps = (sum(tps_samples) / len(tps_samples)) if tps_samples else 0.0
        print(f"🗣️  JARVIS ({ms:.0f}ms | {avg_tps:.1f} tok/s) > {final_reply}")
        ran_only_actions = bool(step_traces) and all(t["tool"] in SILENT_ACTION_SKILLS for t in step_traces)
        if ran_only_actions and "?" not in final_reply:
            _speak_if_voice(random.choice(CRISP_ACKS), chime_only=(random.random() < 0.5))
        else:
            _speak_if_voice(final_reply)
        state["active_action_context"] = ("?" in final_reply) or any("FILE_ALREADY_EXISTS" in t["out"] for t in step_traces)
        state["chat_history"] = (state["chat_history"] + [{"role": "user", "content": task}, {"role": "assistant", "content": final_reply}])[-8:]
        hub.log_turn(user_text=task, assistant_text=final_reply, lane=f"AGENT_{route.upper()}", model=model, tool_traces=step_traces, latency_ms=ms, tok_per_sec=avg_tps, queue_for_extraction=(route not in ("memory", "schedule")))
        return final_reply

    init_snap = awareness.get_snapshot()
    print("\n" + "=" * 86)
    print(f"🧠 JARVIS COMPACT | {model} | mode={state['brain_mode']} | ctx={NUM_CTX} | ToolGroups={','.join(toolboxes)}")
    print(f"🗄️  {hub.startup_summary()} | Apps={len(init_snap.get('installed_apps') or {})} | Folders={len(init_snap.get('folders') or [])}")
    print(f"🧱 Intent Wall Router: Cloud={'ON' if (wall.groq_api_key or wall.cerebras_api_key or wall.gemini_api_key) else 'OFF'} | Headroom={'ON' if HAS_HEADROOM else 'OFF'}")
    if recovered_jobs:
        print(f"♻️  [WALL RECOVERY] {len(recovered_jobs)} unfinished job(s) — /resume or /clearwall")
    print("Commands: /state | /dump | /memory | /history | /schedule | /coach | /banter | /resume | /clearwall | /local | /cloud | /voice | /ask | /auto | /dry | /reset | /quit")
    print("=" * 86 + "\n")
    if bar is not None:
        _minimize_telemetry_console()

    try:
        while True:
            for alert in hub.pop_due_alerts():
                print(f"\a⏰ [REMINDER | {alert['fired_ist']}] {alert['title']}")
                vp = voice_holder.get("plugin")
                if vp is not None and not vp.detached and not vp.mouth.is_speaking:
                    vp.mouth.speak_non_blocking(f"Reminder, sir: {alert['title']}")

            for ev in awareness.pop_events():
                print(f"🔔 [PROACTIVE | {ev['ts']} | {ev['severity'].upper()}] {ev['type']}: {ev['message']}")

            if pending_wall_job_id is None and pending_confirm_mem is None:
                cand = hub.next_unsure_memory()
                if cand:
                    pending_confirm_mem = cand
                    prompt_m = f'{"Conflict" if cand["status"] == "disputed" else "Memory check"}: Save to memory? "{cand["content"]}" (yes/no)'
                    print(f'🤔 [{prompt_m}]')
                    vp_m = voice_holder.get("plugin")
                    if vp_m is not None and not vp_m.detached and not vp_m.mouth.is_speaking:
                        vp_m.mouth.speak_non_blocking(f"Should I save this to memory, sir? {cand['content']}")

            coach.maybe_run_idle(awareness.get_snapshot())
            vp_live = voice_holder.get("plugin")
            if (
                vp_live is not None
                and not vp_live.detached
                and not vp_live.mouth.is_speaking
                and not getattr(vp_live, "is_executing_command", False)
                and pending_wall_job_id is None
            ):
                coach.maybe_companion_nudge(
                    snapshot=awareness.get_snapshot(),
                    last_user_ts=state["last_user_ts"],
                    standby=state["standby"],
                    speak_fn=vp_live.mouth.speak_non_blocking,
                    memory_fn=lambda: hub.build_context_addendum("goals projects exam study", max_evidence_tokens=140, limit=3)["identity"],
                )
            if pending_wall_job_id is None and pending_confirm_mem is None and pending_confirm_coach is None:
                prop = coach.next_pending_proposal()
                if prop:
                    pending_confirm_coach = prop
                    print(f"🧬 [COACH PROPOSAL] {prop['summary']} (yes/no, or ignore to keep chatting)")
                    if vp_live is not None and not vp_live.detached and not vp_live.mouth.is_speaking:
                        vp_live.mouth.speak_non_blocking(f"Coach suggestion, sir: {prop['summary']}. Approve?")

            if bar is not None:
                evt = bar.next_command_event(is_paused=bool(pending_wall_job_id))
                if evt is None:
                    continue
                user_in, active_meta = evt
            elif voice_holder["plugin"] is not None:
                try:
                    user_in, active_meta = local_cmd_q.get(timeout=0.5)
                except queue.Empty:
                    continue
            else:
                try:
                    tag = f"[{state['exec_mode']}|{state['brain_mode']}|PAUSED]" if pending_wall_job_id else f"[{state['exec_mode']}|{state['brain_mode']}]"
                    user_in, active_meta = input(f"{tag} You > ").strip(), {"source": "cli"}
                except (KeyboardInterrupt, EOFError):
                    break

            done_ev = active_meta.get("done_ev")
            ACTIVE_TURN_ID += 1
            TURN_CANCEL_EVENT.clear()
            ABORT_EVENT.clear()

            try:
                user_in = (user_in or "").strip()
                if not user_in:
                    continue
                low = user_in.lower()
                norm_low = normalize_spoken_goal(user_in).lower()

                if pending_confirm_mem is not None:
                    if low in ("y", "yes", "yeah", "yep", "save"):
                        out_m = hub._resolve_review(pending_confirm_mem["id"], approve=True)
                        print(out_m + "\n")
                        _speak_if_voice(out_m)
                        pending_confirm_mem = None
                        continue
                    if low in ("n", "no", "nope", "skip", "dismiss"):
                        out_m = hub._resolve_review(pending_confirm_mem["id"], approve=False)
                        print(out_m + "\n")
                        _speak_if_voice(out_m)
                        pending_confirm_mem = None
                        continue
                    pending_confirm_mem = None

                if pending_confirm_coach is not None:
                    if low in ("y", "yes", "yeah", "yep", "approve"):
                        out_c = coach.resolve_proposal(pending_confirm_coach["id"], approve=True)
                        print("🧬 " + out_c + "\n")
                        _speak_if_voice(out_c)
                        pending_confirm_coach = None
                        continue
                    if low in ("n", "no", "nope", "skip", "dismiss"):
                        out_c = coach.resolve_proposal(pending_confirm_coach["id"], approve=False)
                        print("🧬 " + out_c + "\n")
                        _speak_if_voice(out_c)
                        pending_confirm_coach = None
                        continue
                    coach.mark_session_deferred(pending_confirm_coach["id"])
                    pending_confirm_coach = None

                if low in ("/quit", "/exit", "quit", "exit"):
                    break
                if low == "/state":
                    print_pretty_hud(awareness.get_snapshot())
                    continue
                if low == "/dump":
                    h = (awareness.get_snapshot().get("health") or {})
                    print(
                        f"📊 [TELEMETRY] CPU={h.get('cpu_percent')}% | RAM={h.get('ram_percent')}% "
                        f"({h.get('ram_used_gb')}/{h.get('ram_total_gb')} GB) | GPU={h.get('gpu_temp_c')}°C"
                    )
                    sys.stdout.flush()
                    tail = ""
                    if os.path.isfile(LIVE_LOG_PATH):
                        with open(LIVE_LOG_PATH, "r", encoding="utf-8", errors="replace") as lf:
                            tail = "".join(deque(lf, maxlen=80))
                    ok_cb = _set_clipboard_text(tail)
                    print(f"📋 {'Copied last 80 telemetry lines to clipboard' if ok_cb else 'Clipboard unavailable'} | File: {LIVE_LOG_PATH}\n")
                    continue
                if low == "/coach":
                    print("🧬 " + coach.run_now(snapshot=awareness.get_snapshot(), force=True) + "\n")
                    continue
                if low == "/banter":
                    line = coach.generate_banter(
                        awareness.get_snapshot(),
                        memory_text=hub.build_context_addendum("goals projects exam study", max_evidence_tokens=140, limit=3)["identity"],
                    )
                    print(f"🎩 [BANTER] {line}\n")
                    vp_b = voice_holder.get("plugin")
                    if vp_b is not None and not vp_b.detached and line:
                        vp_b.mouth.speak_non_blocking(line)
                    continue
                if re.search(r"\b(?:stand\s*by|standby|you\s+can\s+go\s+now|take\s+five)\b", norm_low):
                    state["standby"] = True
                    print("💤 Standing by, sir.\n")
                    _speak_if_voice("Standing by, sir.")
                    continue
                state["standby"] = False
                state["last_user_ts"] = time.time()

                if low in ("/ask", "/auto", "/dry"):
                    state["exec_mode"] = low[1:].upper()
                    print(f"  -> Mode: {state['exec_mode']}.\n")
                    continue
                if low == "/cloud" or norm_low in ("switch to cloud", "use cloud", "cloud mode"):
                    state["brain_mode"] = "CLOUD"
                    print("☁️  Cloud Gemini primary for chat.\n")
                    _speak_if_voice("Cloud Gemini is now primary, sir.")
                    continue
                if low == "/local" or norm_low in ("switch to local", "use local", "local mode", "use spark"):
                    state["brain_mode"] = "LOCAL"
                    print("🧠 Local Spark primary for chat.\n")
                    _speak_if_voice("Local Spark is back in charge, sir.")
                    continue
                if low == "/voice":
                    _toggle_voice_hotkey()
                    continue
                if low == "/reset":
                    new_cid = hub.reset_conversation()
                    state["chat_history"].clear()
                    state.update({"last_app": "", "last_listed_paths": [], "active_action_context": False, "last_route": "chat", "pending_path_memory": None, "paused_on_gui": False})
                    pending_wall_job_id = None
                    print(f"  -> Fresh conversation ({new_cid}).\n")
                    continue
                if low == "/clearwall":
                    n = wall.clear_unfinished()
                    if has_pending_confirmation():
                        execute_skill({"skill": "cancel_action", "args": {}})
                    state["pending_path_memory"] = None
                    state["paused_on_gui"] = False
                    pending_wall_job_id = None
                    print(f"  -> Cleared {n} unfinished Wall job(s).\n")
                    continue
                if low == "/resume":
                    jobs = wall.recover_pending()
                    if not jobs:
                        print("  -> No unfinished Wall jobs.\n")
                        continue
                    res = wall.run_job(jobs[0]["id"], _execute_wall_step, on_status=_wall_status)
                    pending_wall_job_id = res["job_id"] if res["status"] == "PAUSED" else None
                    if pending_wall_job_id:
                        print(f"⏸️  [WALL PAUSED | Step {res['step']}] {res['prompt']}\n")
                    continue

                cli_out = hub.handle_cli_command(user_in)
                if cli_out is not None:
                    print(cli_out + "\n")
                    continue

                # Auto-clear stale paused job if user fires a 0.0s reflex or explicit /gui command
                if pending_wall_job_id is not None:
                    if state["pending_path_memory"] is None and not has_pending_confirmation():
                        snap_now = awareness.get_snapshot()
                        if low.startswith("/gui ") or match_system_reflex(
                            user_in,
                            state["last_app"],
                            snap_now.get("installed_apps"),
                            active_window=str((snap_now.get("active_window") or {}).get("title") or ""),
                        ):
                            wall.cancel_job(pending_wall_job_id)
                            pending_wall_job_id = None
                            state["paused_on_gui"] = False
                            print("↪️  [WALL] Cleared previous paused job for your new command.")

                if pending_wall_job_id is not None:
                    if state["pending_path_memory"] is not None:
                        pm = state["pending_path_memory"]
                        if low in ("n", "no", "nope", "cancel", "abort", "stop"):
                            wall.cancel_job(pending_wall_job_id)
                            state["pending_path_memory"], pending_wall_job_id, state["paused_on_gui"] = None, None, False
                            print("🛑 [WALL] Cancelled.\n")
                            _speak_if_voice("Cancelled, sir.")
                            continue
                        if low in ("y", "yes", "yeah", "yep", "create", "sure", "do it"):
                            cr = execute_skill({"skill": "create_folder", "args": {"folder_path": pm["path"]}}, snapshot=awareness.get_snapshot())
                            print(f"📁 Folder: {cr}")
                            if _is_error_output(cr):
                                state["pending_path_memory"] = None
                                wall.cancel_job(pending_wall_job_id)
                                pending_wall_job_id = None
                                _speak_if_voice(cr)
                                continue
                            mr = hub.execute_memory_tool("remember_fact", pm["mem_args"])
                            print(f"🧠 Memory: {mr}")
                            awareness.trigger_refresh(wait=True, include_radios=False)
                            state["pending_path_memory"] = None
                            combined = f"{cr} | {mr}"
                            _record_confirmed_turn(user_in, combined, lane="CONFIRM_PATH_MEM")
                            _speak_if_voice("Folder created and remembered, sir.")
                            res = wall.complete_paused_step(pending_wall_job_id, combined, _execute_wall_step, on_status=_wall_status)
                        elif low in ("mem", "memory", "just remember", "save only"):
                            mr = hub.execute_memory_tool("remember_fact", pm["mem_args"])
                            print(f"🧠 Memory: {mr}")
                            state["pending_path_memory"] = None
                            _record_confirmed_turn(user_in, mr, lane="CONFIRM_MEM")
                            _speak_if_voice("Saved to memory, sir.")
                            res = wall.complete_paused_step(pending_wall_job_id, mr, _execute_wall_step, on_status=_wall_status)
                        else:
                            msg_pm = "Reply 'yes' (create & remember), 'mem' (remember only), or 'no' (cancel)."
                            print(f"   {msg_pm}\n")
                            _speak_if_voice("Say yes to create and remember, memory only, or no to cancel.")
                            continue
                    elif low in ("n", "no", "nope", "cancel", "abort", "stop", "nevermind"):
                        if has_pending_confirmation():
                            c_out = execute_skill({"skill": "cancel_action", "args": {}})
                            print("🛑 " + c_out)
                        wall.cancel_job(pending_wall_job_id)
                        pending_wall_job_id, state["paused_on_gui"] = None, False
                        print("🛑 [WALL] Cancelled paused job.\n")
                        _speak_if_voice("Cancelled, sir.")
                        continue
                    elif has_pending_confirmation() and low in ("y", "yes", "yeah", "yep", "confirm", "proceed", "do it"):
                        cr = execute_skill({"skill": "confirm_action", "args": {}}, snapshot=awareness.get_snapshot())
                        print(f"✅ Confirmed: {cr}")
                        awareness.trigger_refresh(wait=True, include_radios=False)
                        if _is_error_output(cr):
                            wall.cancel_job(pending_wall_job_id)
                            pending_wall_job_id, state["paused_on_gui"] = None, False
                            _speak_if_voice(cr)
                            continue
                        _record_confirmed_turn(user_in, cr, lane="CONFIRM_ACTION")
                        _speak_if_voice("Confirmed, sir.", chime_only=True)
                        res = wall.complete_paused_step(pending_wall_job_id, cr, _execute_wall_step, on_status=_wall_status)
                    elif state["paused_on_gui"]:
                        state["paused_on_gui"] = False
                        gui_res = run_lane4_task(user_in, max_steps=8, model=model)
                        print(f"🖱️  [LANE 4 RESUME] {gui_res}")
                        if _is_pause_output(gui_res):
                            state["paused_on_gui"] = True
                            print(f"⏸️  [WALL PAUSED] {gui_res}\n")
                            continue
                        if _is_error_output(gui_res) or gui_res.startswith("STOPPED:"):
                            wall.cancel_job(pending_wall_job_id)
                            pending_wall_job_id = None
                            continue
                        res = wall.complete_paused_step(pending_wall_job_id, gui_res, _execute_wall_step, on_status=_wall_status)
                    else:
                        res = wall.resume_paused(pending_wall_job_id, user_in, _execute_wall_step, on_status=_wall_status)

                    pending_wall_job_id = res["job_id"] if res["status"] == "PAUSED" else None
                    if pending_wall_job_id:
                        print(f"⏸️  [WALL PAUSED | Step {res['step']}] {res['prompt']}\n")
                    else:
                        state["paused_on_gui"] = False
                        print()
                    continue

                # 1) 0.0s Reflex fast-path (skips IntentWall network/LLM call for instant muscle memory)
                if _run_reflex(user_in, awareness.get_snapshot()) is not None:
                    print()
                    continue

                # 2) Everything else -> IntentWall plans steps AND selects each step's tool group
                ctx_hint = build_wall_context_hint(
                    awareness.get_snapshot(),
                    state["chat_history"],
                    active_action_context=bool(state["active_action_context"]),
                    last_route=str(state["last_route"]),
                )

                job = wall.submit(light_phonetic_cleanup(user_in), context_hint=ctx_hint)
                if TURN_CANCEL_EVENT.is_set():
                    wall.cancel_job(job["id"])
                    continue
                print(f"🧱 [WALL | {job['planner_source']} | {len(job['steps'])} step(s)]")
                for s in job["steps"]:
                    print(f"   {s['step_num']}. [{s.get('route', 'chat')}] {s['task']}")

                res = wall.run_job(job["id"], _execute_wall_step, on_status=_wall_status)
                if TURN_CANCEL_EVENT.is_set() and res["status"] != "DONE":
                    wall.cancel_job(job["id"])
                    pending_wall_job_id, state["paused_on_gui"] = None, False
                elif res["status"] == "PAUSED":
                    pending_wall_job_id = res["job_id"]
                    print(f"⏸️  [WALL PAUSED | Step {res['step']}] {res['prompt']}\n")
                else:
                    state["paused_on_gui"] = False
                    print()
            finally:
                if getattr(hub, "extractor", None):
                    try:
                        hub.extractor.mark_user_active()
                    except Exception:
                        pass
                if done_ev is not None:
                    done_ev.set()
    finally:
        vp = voice_holder.get("plugin")
        if vp is not None:
            try:
                vp.mouth.stop_immediately()
            except Exception:
                pass
        hub.shutdown()
        awareness.stop()
        if bar is not None:
            bar.close()
        if isinstance(sys.stdout, _LiveTee):
            sys.stdout = sys.stdout._orig
        if isinstance(sys.stderr, _LiveTee):
            sys.stderr = sys.stderr._orig
        if _LIVE_LOG_FH is not None:
            try:
                _LIVE_LOG_FH.flush()
                _LIVE_LOG_FH.close()
            except Exception:
                pass


if __name__ == "__main__":
    if "--check" in sys.argv:
        tbs = build_toolboxes([{"type": "function", "function": {"name": "remember_fact"}}], [{"type": "function", "function": {"name": "manage_schedule"}}])
        assert set(tbs) == {"os", "file", "web", "tracker", "memory", "schedule"}
        assert NUM_CTX == 3584 and callable(wait_for_window_ready) and callable(load_playbook) and callable(_enable_live_log)
        assert "window_layout" in SILENT_ACTION_SKILLS and CRISP_ACKS
        assert "PB" in FAST_TALK_PROMPT.format(identity_bundle="", live_state="", evidence_block="", playbook_block="PB")
        assert "PB" in AGENT_SYSTEM_PROMPT.format(identity_bundle="", live_state="", bridge_briefing="", evidence_block="", playbook_block="PB")
        assert resolve_think("low", ["none", "low", "high"]) == "low"
        assert resolve_think("none", ["none", "low", "high"]) == "none"
        print(f"✅ Compact jarvis.py self-check passed! (ToolGroups={list(tbs)} | Headroom={'ON' if HAS_HEADROOM else 'OFF'})")
    elif "--bar" in sys.argv:
        from jarvis_bar import JarvisFloatingBar
        JarvisFloatingBar().run_with(main)
    else:
        main()
