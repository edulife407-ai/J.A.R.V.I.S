# brain_adapter.py
import os
import io
import re
import json
import time
import base64
import ctypes
import urllib.parse
import requests
from abc import ABC, abstractmethod
from datetime import datetime
from typing import List, Callable
from dotenv import load_dotenv
from contracts import ObservationPayload, BrainDecision
import skills
from skills import (
    load_instructions,
    load_memory,
    save_memory_fact,
    update_memory_state,
    add_schedule,
    ensure_aux_files,
    load_workspace,
    compute_spatial_zone,
    detect_browser_from_title,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")

try:
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    ensure_aux_files()
except Exception:
    pass

# Verified active Gemini API models (Nov 2026) — zero 404s
ACTIVE_GEMINI_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
]

KNOWN_APP_KEYWORDS = {
    "brave": "brave",
    "brave browser": "brave",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "edge",
    "microsoft edge": "edge",
    "firefox": "firefox",
    "notepad": "notepad",
    "calculator": "calculator",
    "calc": "calculator",
    "paint": "paint",
    "cmd": "cmd",
    "command prompt": "cmd",
    "powershell": "powershell",
    "explorer": "explorer",
    "file explorer": "explorer",
    "files": "explorer",
    "my files": "explorer",
    "downloads": "downloads",
    "downloads folder": "downloads",
    "documents": "documents",
    "documents folder": "documents",
    "desktop folder": "desktop",
    "pictures": "pictures",
    "pictures folder": "pictures",
    "task manager": "task manager",
    "settings": "settings",
    "vscode": "vscode",
    "vs code": "vscode",
    "visual studio code": "vscode",
    "code": "code",
}

KNOWN_SITE_URLS = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com",
    "myntra": "https://www.myntra.com",
    "wikipedia": "https://www.wikipedia.org",
    "pw": "https://www.pw.live",
    "physics wallah": "https://www.pw.live",
}

# Native Ollama tool schemas mapped 1:1 to your existing skills.py + silent web_search
JARVIS_NATIVE_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the live internet silently in the background for real-time facts (AQI, weather, news, scores, prices, current events) without opening a browser tab.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Clean search query"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "launch_app",
            "description": "Launch or focus/switch to an application or folder (brave, chrome, edge, notepad, calculator, vscode, explorer, downloads, documents).",
            "parameters": {
                "type": "object",
                "properties": {"app_name": {"type": "string"}},
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_app",
            "description": "Close a running desktop application.",
            "parameters": {
                "type": "object",
                "properties": {"app_name": {"type": "string"}},
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_website",
            "description": "Open a website URL or switch to its already-open browser tab.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "browser": {"type": "string", "description": "Optional browser: brave, chrome, edge, firefox"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_nav",
            "description": "Control browser tabs and navigation: new_tab, close_tab, close_other_tabs, switch_tab, next_tab, prev_tab, back, forward, refresh.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["new_tab", "close_tab", "close_other_tabs", "switch_tab", "next_tab", "prev_tab", "back", "forward", "refresh"]},
                    "target": {"type": "string", "description": "Optional site/tab keyword"},
                    "count": {"type": "integer"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "youtube_search",
            "description": "Search YouTube directly inside the browser.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "google_search",
            "description": "Open a visible Google search tab ONLY when the user explicitly asks to open Google or browse results.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_element",
            "description": "Click a button, product, video thumbnail, or UI item currently visible on screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string"},
                    "position": {"type": "string", "description": "Optional: left, right, top, bottom"},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fill_input",
            "description": "Type text into a search box or form input field on screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string"},
                    "text": {"type": "string"},
                    "press_enter": {"type": "boolean"},
                },
                "required": ["target", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scroll_page",
            "description": "Smoothly scroll the active window.",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": ["down", "up", "top", "bottom"]},
                    "amount": {"type": "integer"},
                },
                "required": ["direction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_to_cart",
            "description": "Click Add to Cart or Buy Now on an e-commerce product page.",
            "parameters": {
                "type": "object",
                "properties": {"buy_now": {"type": "boolean"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "press_shortcut",
            "description": "Press a system/media shortcut (media_play_pause, space, enter, tab).",
            "parameters": {
                "type": "object",
                "properties": {"keys": {"type": "string"}},
                "required": ["keys"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_tracker",
            "description": "Add, complete, or list exams, JEE syllabus chapters, or hardware/coding project tasks in SQLite.",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": ["exam", "syllabus", "project"]},
                    "action": {"type": "string", "enum": ["add", "complete", "list"]},
                    "subject": {"type": "string"},
                    "title": {"type": "string"},
                    "date": {"type": "string"},
                },
                "required": ["category", "action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_status",
            "description": "Check live laptop battery, CPU, RAM, and disk status.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "daily_briefing",
            "description": "Compile the daily briefing of exams, syllabus progress, projects, and reminders.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_screen_text",
            "description": "Extract and read text currently visible on screen to summarize or explain it.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_memory",
            "description": "Save a permanent user fact or preference to memory.json.",
            "parameters": {
                "type": "object",
                "properties": {"fact": {"type": "string"}},
                "required": ["fact"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_schedule",
            "description": "Schedule a timed reminder or future command.",
            "parameters": {
                "type": "object",
                "properties": {
                    "when": {"type": "string", "description": "+10m or HH:MM (24-hour)"},
                    "command": {"type": "string"},
                },
                "required": ["when", "command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "undo_action",
            "description": "Reverse the most recent reversible OS/browser action.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


def _light_phonetic_cleanup(raw_text: str) -> str:
    """Safe phonetic fix for Spark conversation without rewriting or truncating human phrasing."""
    g = (raw_text or "").strip()
    if "[SYSTEM_SCREEN_DATA]" in g:
        return g
    fixes = [
        (r"\b(?:a\s*q\s*i|a\s*k\s*i|e\s*q\s*i|hey\s*q\s*i|acute\s*eye)\b", "AQI"),
        (r"\b(?:d\s+e\s+l\s+h\s+i|dalli|dilli|deli)\b", "Delhi"),
        (r"\bnorth\s*pad\b", "notepad"),
        (r"\bnode\s*pad\b", "notepad"),
        (r"\bcalculater\b", "calculator"),
    ]
    for pat, repl in fixes:
        g = re.sub(pat, repl, g, flags=re.I)
    return g


def normalize_spoken_goal(raw_goal: str) -> str:
    """
    Reflex-only intent normalizer (used by the 0.0s Fast-Router, NOT to mangle natural chat to Spark):
    1) Detects mid-sentence aborts ('close notepad... wait' -> 'cancel').
    2) Detects mid-sentence pivots ('close notepad, wait no, open brave instead' -> 'open brave').
    3) Strips Whisper phonetic glitches and polite tails.
    """
    g = (raw_goal or "").strip()
    if "[SYSTEM_SCREEN_DATA]" in g:
        return g

    g = g.strip(" .?!,;:\"'")

    phonetic_fixes = [
        (r"\bnorth\s*pad\b", "notepad"),
        (r"\bnode\s*pad\b", "notepad"),
        (r"\bnote\s+pad\b", "notepad"),
        (r"\blove\s+pad\b", "notepad"),
        (r"\bcalculater\b", "calculator"),
        (r"\bamazon\.com\b", "amazon"),
        (r"\bamazan\b", "amazon"),
        (r"\bfor\s+men\b(?=\s*(?:instead|please|now|sir|$))", "for me"),
        (r"\bman's\s+kutta\b", "men's kurtas"),
        (r"\bmen's\s+kutta\b", "men's kurtas"),
        (r"\bman's\s+kurtas\b", "men's kurtas"),
        (r"\bcurtas\b", "kurtas"),
        (r"\b(?:a\s*q\s*i|a\s*k\s*i|e\s*q\s*i|hey\s*q\s*i|acute\s*eye)\b", "AQI"),
        (r"\b(?:d\s+e\s+l\s+h\s+i|dalli|dilli|deli)\b", "Delhi"),
    ]
    for pat, repl in phonetic_fixes:
        g = re.sub(pat, repl, g, flags=re.I)

    if re.search(r"\b(?:wait|hold\s+on|never\s*mind|cancel\s+that|don't|stop|no\s+wait|forget\s+it)\s*$", g, flags=re.I):
        return "cancel"

    pivot_split = re.split(
        r"\b(?:wait\s+no|no\s+wait|wait\s+a\s+second|wait|actually|never\s*mind|forget\s+that|i\s+mean|i\s+meant|no\s+i\s+said|i\s+said)\b[\s,.:;-]*",
        g,
        flags=re.I,
    )
    if len(pivot_split) > 1 and len(pivot_split[-1].strip()) >= 3:
        pivoted = pivot_split[-1].strip(" .?!,;:")
        pivoted = re.sub(r"\s+not\s+[a-z0-9\s]+$", "", pivoted, flags=re.I).strip()
        if not re.match(r"^(?:open|launch|start|close|search|find|click|scroll|go|switch|pause|play)\b", pivoted, flags=re.I):
            first_verb_m = re.match(r"^(open|launch|start|close|search\s+for|search)\b", pivot_split[0].strip(), flags=re.I)
            if first_verb_m:
                pivoted = f"{first_verb_m.group(1)} {pivoted}"
        g = pivoted

    g = re.sub(
        r"^(?:(?:no[\s,]*)+|hey\s+jarvis[\s,]*|jarvis[\s,]*|hey\s+guys[\s,]*|"
        r"can\s+you\s+please[\s,]*|could\s+you\s+please[\s,]*|would\s+you\s+please[\s,]*|"
        r"can\s+you[\s,]*|could\s+you[\s,]*|anyplace[\s,]*|any\s+place[\s,]*|"
        r"please[\s,]*|just[\s,]*)+",
        "",
        g,
        flags=re.I,
    ).strip(" .?!,;:\"'")

    g = re.sub(
        r"\s+(?:for\s+me\s+instead|for\s+me\s+please|for\s+me|instead\s+please|instead|"
        r"right\s+now|now\s+please|please|sir|jarvis|bro)+$",
        "",
        g,
        flags=re.I,
    ).strip(" .?!,;:\"'")

    return g


def _get_all_open_os_windows() -> list[str]:
    titles = []
    try:
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _):
            try:
                if user32.IsWindowVisible(hwnd):
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        t = buf.value.strip()
                        if t and t not in ["Program Manager", "Settings", "Microsoft Text Input Application"]:
                            if not any(ig in t.lower() for ig in ["jarvis — live session", "jarvis hud"]):
                                titles.append(t)
            except Exception:
                pass
            return True

        cb_func = WNDENUMPROC(_cb)
        user32.EnumWindows(cb_func, 0)
    except Exception:
        pass
    return titles[:12]


def _fetch_live_web_snippets(query: str) -> str:
    """Fetches live web snippets in the background (~0.4s) without opening any browser tab."""
    try:
        url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(query)}"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        res = requests.get(url, headers=headers, timeout=3.0)
        if res.status_code == 200:
            snippets = re.findall(r'class="result__snippet[^>]*>(.*?)</a>', res.text, flags=re.S)
            clean_snips = []
            for s in snippets[:4]:
                txt = re.sub(r"<[^>]+>", "", s).strip()
                txt = re.sub(r"\s+", " ", txt)
                if txt:
                    clean_snips.append(txt)
            if clean_snips:
                return " | ".join(clean_snips)[:1100]
    except Exception:
        pass
    return ""


class BaseBrainProvider(ABC):
    @abstractmethod
    def decide(
        self,
        observation: ObservationPayload,
        history: List[str],
        stream_callback: Callable[[str], None] | None = None,
        cancel_event=None,
    ) -> BrainDecision:
        pass


class DualHybridBrain(BaseBrainProvider):
    def __init__(self, gemini_api_key: str | None = None, default_mode: str = "LOCAL"):
        load_dotenv(dotenv_path=ENV_PATH, override=True)
        self.mode = os.getenv("JARVIS_BRAIN_MODE", default_mode).upper().strip()
        self.gemini_api_key = (gemini_api_key or os.getenv("GEMINI_API_KEY") or "").strip()
        self.ollama_base = "http://127.0.0.1:11434"
        self.local_model = self._detect_local_model()
        self.thinking_values = self._detect_thinking_levels()

        mem = load_memory()
        self.session_history: list[str] = list(mem.get("session_history", []))
        self.chat_messages: list[dict] = []  # Real multi-turn conversational memory for Spark
        self.last_active_site: str = str(mem.get("last_active_site", ""))
        self.last_active_browser: str = str(mem.get("last_active_browser", "brave"))

        print(
            f"[Layer 3 Hybrid Brain Init] Mode: {self.mode} (Primary: {self.local_model} | Think: {self.thinking_values}) | "
            f"Sticky Browser: {self.last_active_browser} | Gemini Vision/Fallback: {'ONLINE' if self.gemini_api_key else 'MISSING_KEY'}"
        )

    def _detect_local_model(self) -> str:
        try:
            res = requests.get(f"{self.ollama_base}/api/tags", timeout=3)
            res.raise_for_status()
            models = [m.get("name", "") for m in res.json().get("models", []) if m.get("name")]
            for candidate in [
                "sparkllm/spark-x2.6-4b:q4_k_m",
                "spark-x2.6",
                "spark-x2.5",
                "spark",
                "qwen2.5:7b",
                "llama3.1",
            ]:
                match = next((m for m in models if candidate in m.lower()), None)
                if match:
                    return match
            if models:
                return models[0]
        except Exception as e:
            print(f"[Layer 3 Ollama Check] Ollama not detected ({e})")
        return "SparkLLM/Spark-X2.6-4B:q4_k_m"

    def _detect_thinking_levels(self) -> list:
        """Queries Ollama /api/show to check whether Spark expects ['none','low','high'] or booleans."""
        try:
            res = requests.post(f"{self.ollama_base}/api/show", json={"model": self.local_model}, timeout=3)
            if res.status_code == 200:
                vals = (res.json().get("thinking") or {}).get("values")
                if isinstance(vals, list) and vals:
                    return vals
        except Exception:
            pass
        return [False, True]

    def _pick_think_setting(self, user_text: str):
        """Dynamically allocates thinking budget: off/none for fast banter, low/high for JEE math & planning."""
        tl = (user_text or "").lower()
        deep_triggers = [
            "derive", "proof", "prove", "integrate", "integral", "differentiate", "derivative",
            "calculus", "limit", "matrix", "determinant", "probability", "permutation",
            "thermodynamics", "electromagnetism", "rotational", "organic", "mechanism",
            "plan ", "schedule my", "debug", "algorithm", "step by step", "solve ",
            "squared", "equation", "formula", "why does", "compare ",
        ]
        needs_deep = any(k in tl for k in deep_triggers)
        has_named = any(isinstance(v, str) for v in self.thinking_values)

        if has_named:
            if needs_deep:
                return "low" if "low" in self.thinking_values else ("high" if "high" in self.thinking_values else True)
            return "none" if "none" in self.thinking_values else False
        return True if needs_deep else False

    def _get_active_window_and_ui(self, observation: ObservationPayload) -> tuple[str, str, str]:
        active_window = "Desktop"
        ui_formatted = []
        open_tabs = []
        sw = getattr(observation, "screen_width", 1920) or 1920
        sh = getattr(observation, "screen_height", 1080) or 1080

        idx = 1
        for el in (observation.ui_elements or [])[:55]:
            if el.id == "ACTIVE_WINDOW":
                active_window = el.text
            elif el.text:
                bounds = getattr(el, "bounds", None) or [0, 0, sw, sh]
                zone, cx, cy = compute_spatial_zone(bounds, sw, sh)
                is_act = getattr(el, "is_active", False) or (isinstance(el, dict) and el.get("is_active", False))
                act_tag = " [ACTIVE_TAB]" if is_act else ""
                entry = f'#{idx} [{zone} | ({cx},{cy}) | {el.id}{act_tag}] "{el.text}"'
                ui_formatted.append(entry)
                if el.id.lower() == "tabitem" or cy < 55:
                    open_tabs.append(f'Tab #{idx}{act_tag}: "{el.text}" at ({cx},{cy})')
                idx += 1

        al = active_window.lower()
        detected_b = detect_browser_from_title(active_window)
        if detected_b:
            self.last_active_browser = detected_b
            update_memory_state(last_browser=detected_b)

        for site in ["amazon", "flipkart", "myntra", "youtube", "wikipedia", "github", "gmail"]:
            if site in al:
                self.last_active_site = site
                update_memory_state(last_site=site)
                break

        tabs_str = ", ".join(open_tabs) if open_tabs else "Use Hit-Test Scanner"
        return active_window, "\n  ".join(ui_formatted[:35]), tabs_str

    def _prepare_vision_screenshot(self, observation: ObservationPayload) -> str:
        b64_img = getattr(observation, "screenshot_base64", "") or ""
        if not b64_img or b64_img.startswith("ACTIVE_WINDOW"):
            return ""
        try:
            from PIL import Image
            raw_bytes = base64.b64decode(b64_img)
            img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
            img.thumbnail((960, 540))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=68)
            return base64.b64encode(buf.getvalue()).decode("utf-8")
        except Exception:
            return b64_img

    def _box2d_to_screen_xy(self, box_2d: list, sw: int, sh: int) -> tuple[int, int] | None:
        if not isinstance(box_2d, list) or len(box_2d) != 4:
            return None
        try:
            ymin, xmin, ymax, xmax = [float(v) for v in box_2d]
            cx = int(((xmin + xmax) / 2.0) / 1000.0 * sw)
            cy = int(((ymin + ymax) / 2.0) / 1000.0 * sh)
            if 0 <= cx <= sw and 0 <= cy <= sh:
                return cx, cy
        except Exception:
            pass
        return None

    def _should_use_optic_nerve(self, goal: str, active_window: str) -> bool:
        gl = normalize_spoken_goal(goal).lower()
        if "[system_screen_data]" in gl:
            return False

        if any(p in gl for p in [
            "tab", "tabs", "switch to", "go back", "refresh", "reload", "clear workspace",
            "pin ", "status report", "briefing", "syllabus", "exam", "undo", "add to cart",
            "add this", "pause", "stop video", "stop the video"
        ]):
            return False
        if gl.startswith(("open ", "launch ", "start ", "close ", "clear ", "delete ", "scroll", "scrool", "page", "wait", "remember ", "schedule ")):
            return False

        visual_triggers = [
            "click", "press", "tap", "select", "choose", "pick", "enlarge", "filter",
            "sign in", "sign up", "register", "continue", "submit", "login", "log in",
            "type ", "enter ", "fill ", "input ", "email", "password", "phone", "mobile", "name",
            "blue", "red", "green", "black", "white", "yellow", "pink", "orange", "purple",
            "brown", "maroon", "grey", "left", "right", "top", "bottom", "middle", "center",
            "first", "second", "third", "1st", "2nd", "3rd", "kurta", "product", "video",
            "thumbnail", "image", "photo", "button", "play"
        ]
        return any(t in gl for t in visual_triggers)

    def _run_optic_nerve(self, observation: ObservationPayload, goal: str, ui_list: str) -> dict:
        result = {
            "report_text": "",
            "active_site": self.last_active_site,
            "target_xy": None,
            "target_index": None,
            "search_xy": None,
            "target_label": "",
        }
        if not self.gemini_api_key:
            return result

        clean_b64 = self._prepare_vision_screenshot(observation)
        if not clean_b64:
            return result

        sw = getattr(observation, "screen_width", 1920) or 1920
        sh = getattr(observation, "screen_height", 1080) or 1080

        vision_prompt = f"""You are the OPTIC NERVE (Visual Sensor) for JARVIS. Locate the exact 2D bounding box [ymin, xmin, ymax, xmax] (0 to 1000 scale) for the user's command.

USER COMMAND: "{goal}"

CRITICAL VISUAL RULES:
1. NEVER select the website's top-left home logo (e.g., Amazon.in logo or YouTube logo) or top navbar (ymin < 180) when the user asks to click a product, kurta, clothes, or video!
2. Products and video thumbnails ALWAYS sit in the main content area (ymin >= 180).
3. If the user names a person, face, ordinal position, or color in a video/product, visually inspect the actual thumbnail photos/garment colors on screen and return the center box of that exact thumbnail or its title!
4. If the user wants to type into a form field (name, email, password, search), return the box of that exact input field.

Return ONLY valid JSON:
{{
  "active_site": "amazon|youtube|flipkart|google|other",
  "target_found": true,
  "target_label": "Short description of target located",
  "target_box_2d": [ymin, xmin, ymax, xmax]
}}"""

        gen_cfg = {"temperature": 0.0, "responseMimeType": "application/json"}

        for model_name in ACTIVE_GEMINI_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={self.gemini_api_key}"
            payload = {
                "contents": [{
                    "parts": [
                        {"text": vision_prompt},
                        {"inline_data": {"mime_type": "image/jpeg", "data": clean_b64}},
                    ]
                }],
                "generationConfig": gen_cfg,
            }
            try:
                t0 = time.time()
                res = requests.post(url, json=payload, timeout=7)
                if res.status_code != 200:
                    continue
                raw = res.json()["candidates"][0]["content"]["parts"][0]["text"]
                data = json.loads(raw.strip())
                elapsed = time.time() - t0

                site = str(data.get("active_site") or "").strip().lower()
                if site in ["amazon", "flipkart", "myntra", "youtube", "wikipedia", "github"]:
                    self.last_active_site = site
                    result["active_site"] = site

                if data.get("target_found") and data.get("target_box_2d"):
                    t_xy = self._box2d_to_screen_xy(data["target_box_2d"], sw, sh)
                    if t_xy:
                        result["target_xy"] = t_xy
                        result["target_label"] = str(data.get("target_label") or "")

                if result["target_xy"]:
                    result["report_text"] = (
                        f"Site={site} | Target '{result['target_label']}' located at EXACT pixels: "
                        f"x={result['target_xy'][0]}, y={result['target_xy'][1]}"
                    )
                else:
                    result["report_text"] = f"Site={site} | Visual Target Located: False"

                print(f"\n[Optic Nerve 👁️ {model_name} ({elapsed:.2f}s)] {result['report_text']}")
                return result
            except Exception as e:
                print(f"[Optic Nerve Warning ({model_name})] {e}")
                continue

        return result

    def _deterministic_fast_router(self, raw_goal: str, active_window: str, observation: ObservationPayload) -> list | None:
        g = normalize_spoken_goal(raw_goal)
        gl = g.lower()
        active_lower = (active_window or "").lower()

        if "[system_screen_data]" in gl or " and " in gl or " then " in gl:
            return None

        # 0.0s INSTANT TIME & DATE REFLEX
        if re.search(r"\b(?:what\s+time\s+is\s+it|what\s+is\s+the\s+time|what's\s+the\s+time|current\s+time|tell\s+me\s+the\s+time)\b", gl):
            now_t = datetime.now().strftime("%I:%M %p").lstrip("0")
            return [{"thought": "Checking system clock.", "skill": "respond", "args": {"message": f"It's {now_t}, sir."}, "speak": f"It's {now_t}, sir."}]

        if re.search(r"\b(?:what\s+is\s+today's\s+date|what's\s+the\s+date|what\s+day\s+is\s+it|today's\s+date)\b", gl):
            now_d = datetime.now().strftime("%A, %d %B %Y")
            return [{"thought": "Checking system calendar.", "skill": "respond", "args": {"message": f"Today is {now_d}, sir."}, "speak": f"Today is {now_d}, sir."}]

        # 0.0s CONFIRMATION GATE, SELF-CANCEL, UNDO, STATUS REPORT & BRIEFING
        if gl in ["confirm", "yes", "yes proceed", "proceed", "do it", "approved"]:
            return [{"thought": "Confirming pending action.", "skill": "confirm_action", "args": {}, "speak": "Done."}]
        if gl in ["cancel", "abort", "stop action", "nevermind", "forget it"]:
            return [{"thought": "Cancelling action.", "skill": "cancel_action", "args": {}, "speak": ""}]
        if gl in ["undo", "undo that", "undo last action", "reverse that"]:
            return [{"thought": "Reversing last action.", "skill": "undo_action", "args": {}, "speak": "Done."}]

        if re.search(r"\b(?:add\s+(?:this\s+|that\s+|the\s+|.*?\s+)?to\s+(?:my\s+)?(?:cart|bag)|buy\s+now|buy\s+this\s+now)\b", gl):
            is_buy = "buy now" in gl or "buy this now" in gl
            return [{"thought": "Clicking Add to Cart.", "skill": "add_to_cart", "args": {"buy_now": is_buy}, "speak": "Done."}]

        if any(p in gl for p in ["status report", "system status", "system health", "battery status", "hardware status", "diagnostics"]):
            return [{"thought": "Running hardware telemetry.", "skill": "system_status", "args": {}, "speak": ""}]

        if any(p in gl for p in ["daily briefing", "morning briefing", "brief me", "give me a briefing", "my progress report", "show my tracker"]):
            return [{"thought": "Compiling daily briefing.", "skill": "daily_briefing", "args": {}, "speak": ""}]

        # 0.0s WORKSPACE CONTROLS
        if any(p in gl for p in ["clear workspace", "reset workspace", "wipe workspace", "new research project"]):
            return [{"thought": "Clearing workspace.", "skill": "clear_workspace", "args": {}, "speak": ""}]
        if any(p in gl for p in ["pin this", "pin page", "add to workspace", "scan to workspace", "save to workspace"]):
            return [{"thought": "Pinning screen.", "skill": "scan_to_workspace", "args": {}, "speak": "Done."}]
        if any(phrase in gl for phrase in ["summarize what", "summarize this", "read this page", "what is written"]):
            return [{"thought": "Extracting screen text.", "skill": "read_screen_text", "args": {}, "speak": ""}]

        # 0.0s PRECISION TRACKPAD SCROLLING
        if re.match(r"^(?:scroll|scrool|page|glide)\b", gl):
            nums = re.findall(r"\d+", gl)
            amt = int(nums[0]) if nums else (2 if any(w in gl for w in ["little", "slightly", "bit", "slow", "tiny"]) else (7 if any(w in gl for w in ["lot", "more", "fast", "far", "much"]) else 4))
            if "top" in gl:
                return [{"thought": "Scrolling top.", "skill": "scroll_page", "args": {"direction": "top"}, "speak": "Done."}]
            elif "bottom" in gl:
                return [{"thought": "Scrolling bottom.", "skill": "scroll_page", "args": {"direction": "bottom"}, "speak": "Done."}]
            elif "up" in gl:
                return [{"thought": "Scrolling up.", "skill": "scroll_page", "args": {"direction": "up", "amount": amt}, "speak": "Done."}]
            else:
                return [{"thought": "Scrolling down.", "skill": "scroll_page", "args": {"direction": "down", "amount": amt}, "speak": "Done."}]

        # 0.0s TAB MANAGEMENT (Open new tab, close tab/others, shift next/prev, switch tab, back/forward/refresh)
        if gl in ["new tab", "open new tab", "open a new tab", "create new tab", "add new tab"]:
            return [{"thought": "Opening new tab.", "skill": "browser_nav", "args": {"action": "new_tab"}, "speak": "Done."}]

        is_close_verb = any(v in gl for v in ["close", "clear", "delete", "remove", "kill"])
        if is_close_verb and ("other" in gl or "except" in gl or "all" in gl or "duplicate" in gl) and ("tab" in gl or "this" in gl):
            target_site = next((s for s in ["amazon", "youtube", "flipkart", "google", "github", "wikipedia"] if s in gl), "")
            return [{"thought": f"Closing other '{target_site or 'all'}' tabs.", "skill": "browser_nav", "args": {"action": "close_other_tabs", "target": target_site}, "speak": "Done."}]

        if gl in [
            "close this one", "close this", "close tab", "close this tab", "close current tab",
            "delete this", "delete this one", "delete tab", "delete this tab",
            "clear this", "clear this tab", "clear tab", "remove this tab"
        ]:
            return [{"thought": "Closing current tab.", "skill": "browser_nav", "args": {"action": "close_tab", "count": 1}, "speak": "Done."}]

        close_named_tab = re.match(r"^(?:close|remove|delete)\s+(?:the\s+)?([a-z0-9\s]+?)\s+tab$", gl)
        if close_named_tab:
            t_kw = close_named_tab.group(1).strip()
            return [{"thought": f"Closing {t_kw} tab.", "skill": "browser_nav", "args": {"action": "close_tab", "target": t_kw}, "speak": "Done."}]

        if any(p in gl for p in [
            "previous tab", "prev tab", "go to the previous tab", "go to previous tab",
            "switch to the previous tab", "switch to previous tab", "shift left tab", "left tab", "go back a tab", "last tab"
        ]):
            return [{"thought": "Switching to previous tab.", "skill": "browser_nav", "args": {"action": "prev_tab"}, "speak": "Done."}]

        if any(p in gl for p in [
            "next tab", "change tab", "shift tab", "shift right tab", "right tab",
            "go to the next tab", "go to next tab", "switch to the next tab", "switch to next tab"
        ]):
            return [{"thought": "Switching to next tab.", "skill": "browser_nav", "args": {"action": "next_tab"}, "speak": "Done."}]

        if gl in ["go back", "back", "navigate back", "previous page", "surf back"]:
            return [{"thought": "Navigating back.", "skill": "browser_nav", "args": {"action": "back"}, "speak": "Done."}]
        if gl in ["go forward", "forward", "navigate forward", "next page", "surf forward"]:
            return [{"thought": "Navigating forward.", "skill": "browser_nav", "args": {"action": "forward"}, "speak": "Done."}]
        if gl in ["refresh", "reload", "refresh page", "reload page"]:
            return [{"thought": "Refreshing page.", "skill": "browser_nav", "args": {"action": "refresh"}, "speak": "Done."}]

        # 0.0s APP-TO-APP, BROWSER-TO-BROWSER & TAB-BY-NAME SWITCHING
        switch_match = re.match(r"^(?:go\s+back\s+to|return\s+to|switch\s+to|shift\s+to|back\s+to|bring\s+up|focus|go\s+to)\s+(.+?)(?:\s+tab|\s+window|\s+app|\s+browser)?$", gl)
        if switch_match:
            target_name = re.sub(r"^(?:the|my)\s+", "", switch_match.group(1).strip(" .?!,;:")).strip()
            if target_name in KNOWN_SITE_URLS:
                return [{"thought": f"Switching to {target_name} tab.", "skill": "browser_nav", "args": {"action": "switch_tab", "target": target_name}, "speak": "Done."}]
            matched_app = next((KNOWN_APP_KEYWORDS[k] for k in KNOWN_APP_KEYWORDS if re.search(rf"\b{re.escape(k)}\b", target_name)), None)
            if matched_app:
                return [{"thought": f"Switching to {matched_app}.", "skill": "launch_app", "args": {"app_name": matched_app}, "speak": "Done."}]

        # 0.0s SYSTEM-WIDE MEDIA CONTROLS
        if gl in [
            "pause", "play", "pause video", "pause the video", "pause the video that is playing",
            "play video", "play the video", "stop video", "stop the video", "pause audio", "resume video"
        ]:
            return [{"thought": "Toggling system media.", "skill": "press_shortcut", "args": {"keys": "media_play_pause"}, "speak": "Done."}]

        browser = ""
        for b in ["brave", "edge", "chrome", "firefox"]:
            if re.search(rf"\b(in|from|on|using|with)\s+{b}\b", gl):
                browser = b
                break

        # 0.0s OPEN / LAUNCH APPS, BROWSERS, SITES & FILE MANAGEMENT FOLDERS
        open_match = re.search(r"\b(?:open|launch|start|go\s+to)\s+([a-z0-9\.\-\s']+)$", gl)
        if open_match and "tab" not in gl:
            raw_target = open_match.group(1).strip(" .?!,;:")
            raw_target = re.sub(r"\s+(in|from|on|using|with)\s+(edge|chrome|brave|firefox|youtube|amazon).*$", "", raw_target).strip(" .?!,;:")
            raw_target = re.sub(r"\s+(?:for\s+me|for\s+men|instead|please|now|right\s+now|sir|app|browser|window).*$", "", raw_target).strip(" .?!,;:")
            raw_target = re.sub(r"^(?:the|my)\s+", "", raw_target).strip()

            matched_site = next((s for s in KNOWN_SITE_URLS if re.search(rf"\b{re.escape(s)}\b", raw_target)), None)
            matched_app = next((KNOWN_APP_KEYWORDS[k] for k in KNOWN_APP_KEYWORDS if re.search(rf"\b{re.escape(k)}\b", raw_target)), None)
            has_real_domain = bool(re.search(r"\.[a-z]{2,4}$", raw_target))

            if matched_site:
                url = KNOWN_SITE_URLS[matched_site]
                self.last_active_site = matched_site
                update_memory_state(last_site=matched_site)
                return [{"thought": f"Opening {matched_site}.", "skill": "open_website", "args": {"url": url, "browser": browser}, "speak": "Done."}]
            elif has_real_domain:
                return [{"thought": f"Opening {raw_target}.", "skill": "open_website", "args": {"url": raw_target, "browser": browser}, "speak": "Done."}]
            elif matched_app:
                return [{"thought": f"Launching '{matched_app}'.", "skill": "launch_app", "args": {"app_name": matched_app}, "speak": "Done."}]
            elif len(raw_target.split()) <= 2:
                return [{"thought": f"Launching '{raw_target}'.", "skill": "launch_app", "args": {"app_name": raw_target}, "speak": "Done."}]

        # 0.0s INSTANT APP CLOSING
        close_match = re.search(r"\b(?:close|quit|exit|kill)\s+([a-z0-9\s]+)$", gl)
        if close_match and "tab" not in gl and "one" not in gl and "this" not in gl:
            raw_app = close_match.group(1).strip(" .?!,;:")
            matched_app = next((KNOWN_APP_KEYWORDS[k] for k in KNOWN_APP_KEYWORDS if re.search(rf"\b{re.escape(k)}\b", raw_app)), raw_app.split()[0])
            return [{"thought": f"Closing {matched_app}.", "skill": "close_app", "args": {"app_name": matched_app}, "speak": "Done."}]

        # 0.0s EXPLICIT PLATFORM SEARCH (YouTube / Amazon / Flipkart — factual questions go to Spark!)
        is_factual_question = any(w in gl for w in [
            "what is", "what's", "who is", "how to", "why ", "explain", "solve",
            "squared", "plus", "minus", "integral", "derivative", "aqi", "weather", "temperature"
        ])
        search_match = None if is_factual_question else re.search(r"\b(?:search\s+for|search|shop\s+for)\s+(.+)$", g, flags=re.I)
        if search_match:
            raw_q = search_match.group(1).strip(" .?!,;:")
            q = re.sub(r"\b(?:on|in|from|at|using|with)\s+(?:google|youtube|amazon|flipkart|myntra|the\s+web|web|internet|edge|brave|chrome|firefox)\b", "", raw_q, flags=re.I).strip(" .?!,;:")
            q = re.sub(r"^(?:for\s+)", "", q, flags=re.I).strip(" .?!,;:") or raw_q

            explicit_yt = "youtube" in gl
            explicit_amz = "amazon" in gl
            explicit_fk = "flipkart" in gl
            explicit_web = any(w in gl for w in ["google", "on the web", "from the web", "on web"])

            on_yt = explicit_yt or (not explicit_amz and not explicit_fk and not explicit_web and ("youtube" in active_lower or self.last_active_site == "youtube"))
            on_amz = explicit_amz or (not explicit_yt and not explicit_fk and not explicit_web and ("amazon" in active_lower or self.last_active_site == "amazon"))
            on_fk = explicit_fk or (not explicit_yt and not explicit_amz and not explicit_web and ("flipkart" in active_lower or self.last_active_site == "flipkart"))

            if on_yt:
                return [{"thought": f"Searching YouTube for '{q}'.", "skill": "youtube_search", "args": {"query": q, "browser": browser}, "speak": "Done."}]
            elif on_amz:
                url = f"https://www.amazon.in/s?k={urllib.parse.quote_plus(q)}"
                self.last_active_site = "amazon"
                update_memory_state(last_site="amazon")
                if "amazon" in active_lower and not browser:
                    return [{"thought": f"Searching Amazon in-page for '{q}'.", "skill": "fill_input", "args": {"target": "search", "text": q, "press_enter": True}, "speak": "Done."}]
                return [{"thought": f"Searching Amazon for '{q}'.", "skill": "open_website", "args": {"url": url, "browser": browser}, "speak": "Done."}]
            elif on_fk:
                url = f"https://www.flipkart.com/search?q={urllib.parse.quote_plus(q)}"
                self.last_active_site = "flipkart"
                update_memory_state(last_site="flipkart")
                return [{"thought": f"Searching Flipkart for '{q}'.", "skill": "open_website", "args": {"url": url, "browser": browser}, "speak": "Done."}]
            elif explicit_web:
                return [{"thought": f"Searching Google for '{q}'.", "skill": "google_search", "args": {"query": q, "browser": browser}, "speak": "Done."}]

        # 0.0s WAIT, MEMORY & SCHEDULES
        if gl.startswith("wait") and re.search(r"\d+", gl):
            secs = int(re.findall(r"\d+", gl)[0])
            return [{"thought": "Waiting.", "skill": "wait", "args": {"seconds": secs}, "speak": "Done."}]

        mem_match = re.match(
            r"^(?:remember\s+that|remember|save\s+to\s+memory\s+that|save\s+to\s+memory|save\s+in\s+memory|save\s+memory|memorize\s+that|memorize|note\s+that)\s*[:,-]?\s*(.+)$",
            g,
            flags=re.I,
        )
        if mem_match:
            fact = mem_match.group(1).strip()
            return [{"thought": f"Saving fact: {fact}", "skill": "save_memory", "args": {"fact": fact}, "speak": "Done."}]

        m_sched = re.match(
            r"^(?:schedule|remind\s+me)\s+(?:at|in|for)?\s*(\+?\d+\s*(?:m|min|mins|minute|minutes)|\d{1,2}:\d{2})\s+(?:to\s+)?(.+)$",
            gl,
            flags=re.I,
        )
        if m_sched:
            return [{"thought": f"Scheduled '{m_sched.group(2).strip()}'.", "skill": "set_schedule", "args": {"when": m_sched.group(1).strip(), "command": m_sched.group(2).strip()}, "speak": "Done."}]

        return None

    def _build_spark_system_prompt(self, active_win: str, open_tabs: str, ui_list: str, optic_info: dict | None = None, include_screen: bool = False) -> str:
        now_clock = datetime.now().strftime("%A, %d %B %Y | %I:%M %p IST")
        mem_data = load_memory()
        facts = mem_data.get("facts", [])[-10:]
        all_windows = ", ".join(_get_all_open_os_windows()[:8]) or active_win

        screen_context = ""
        if include_screen:
            optic_line = f"\nOptic Nerve Lock: {optic_info['report_text']}" if (optic_info and optic_info.get("report_text")) else ""
            screen_context = (
                f"\nLIVE SCREEN CONTEXT:\n"
                f"- Active Window: {active_win}\n"
                f"- Open Windows: {all_windows}\n"
                f"- Open Tabs: {open_tabs}{optic_line}\n"
                f"- Visible UI: {ui_list[:1200]}\n"
            )

        return (
            f"You are J.A.R.V.I.S., Tony Stark's sharp, witty, grounded British AI partner running locally on the user's Windows laptop.\n"
            f"Current Time: {now_clock} | Location: Kolkata, India.\n"
            f"Known User Facts: {json.dumps(facts)}\n"
            f"Active Window: {active_win}\n"
            f"{screen_context}\n"
            "HOW TO BEHAVE (MOVIE-ACCURATE JARVIS):\n"
            "1. TALK LIKE A REAL PARTNER, NOT A ROBOT: Use natural spoken English with contractions (I'm, you're, that's, won't). Address the user as 'sir' naturally—not forced into every sentence. Keep spoken answers crisp (1 to 3 sentences unless explaining a complex concept or derivation). Never output markdown asterisks, bullet lists, or LaTeX symbols like $ or \\frac—write math the way a human speaks it (e.g., 'sec squared x', 'a squared plus 2ab plus b squared').\n"
            "2. VOICE-TRANSCRIPT SANITY CHECK (CRITICAL): You are receiving live voice transcripts from an Indian-English speaker studying JEE Physics, Chemistry, and Maths. Speech recognition occasionally mishears terms (for example hearing '10x' instead of 'tan x', 'sign x' instead of 'sin x', or garbling words). If a question sounds phonetically off, nonsensical, or the user repeats/corrects themselves, DO NOT blindly answer the wrong thing—stop like a smart human and ask briefly, e.g., 'Hold on, sir—did you mean tan x or 10x? The mic blurred that a bit.'\n"
            "3. USE TOOLS ONLY WHEN NEEDED: For normal conversation, math, JEE doubts, coding advice, or clarifying questions, simply reply directly in plain spoken text—do NOT call any tool. For live real-world info (AQI, weather, news, scores, current prices), call `web_search` silently and then summarize the answer conversationally. For desktop/browser/tracker actions, call the exact matching tool.\n"
            "4. NO CANNED FILLER: Never say 'Checking the screen now' or 'As an AI language model'. Just think, act, and speak naturally."
        )

    def _build_prompt(self, observation: ObservationPayload, history: List[str] | None = None, optic_info: dict | None = None, include_web_snippets: bool = False) -> str:
        """Used for Gemini Cloud fallback & screen-data summaries."""
        active_win, ui_list, open_tabs = self._get_active_window_and_ui(observation)
        all_os_windows = ", ".join(_get_all_open_os_windows()) or active_win
        goal_text = _light_phonetic_cleanup(str(observation.user_goal or ""))
        now_clock = datetime.now().strftime("%A, %d %B %Y | %I:%M %p IST")

        if "[SYSTEM_SCREEN_DATA]" in goal_text:
            return f"""You are JARVIS. The screen text has ALREADY been extracted below.
USER REQUEST & EXTRACTED TEXT:
{goal_text}

Summarize or answer concisely in natural spoken English (no markdown symbols). You MUST use the 'respond' skill.
Reply ONLY with this JSON array:
[{{"thought": "Summarizing screen data", "skill": "respond", "args": {{"message": "Your spoken summary"}}, "speak": "Your spoken summary"}}]"""

        instructions = load_instructions()
        mem_data = load_memory()
        recent_chat = "\n".join([f"{m['role'].title()}: {m['content']}" for m in self.chat_messages[-6:]]) or "No prior turns."
        is_ui_action = bool(optic_info and optic_info.get("report_text"))
        optic_block = f"\nOPTIC NERVE TELEMETRY:\n  {optic_info['report_text']}\n" if is_ui_action else ""

        return f"""You are JARVIS, Tony Stark's sharp, witty British AI partner.
CURRENT TIME: {now_clock}
STANDING INSTRUCTIONS: {instructions}
USER MEMORY: {json.dumps({k: v for k, v in mem_data.items() if k != 'session_history'})}
RECENT CONVERSATION:
{recent_chat}

FOREGROUND WINDOW: "{active_win}" | ALL WINDOWS: {all_os_windows} | OPEN TABS: {open_tabs}
{optic_block}
USER SAID: "{goal_text}"

RULES:
- Speak naturally (no markdown/LaTeX). If the voice transcript looks phonetically misheard (e.g., '10x' vs 'tan x'), ask a quick clarifying question using 'respond'.
- Answer math, science, and live questions directly using 'respond'. Never call google_search unless explicitly asked to open Google.
- Available skills: respond, launch_app, close_app, open_website, browser_nav, youtube_search, google_search, click_element, fill_input, scroll_page, add_to_cart, press_shortcut, manage_tracker, system_status, daily_briefing, read_screen_text, save_memory, set_schedule, undo_action.

Reply ONLY with a valid JSON ARRAY:
[{{"thought": "Short reasoning", "skill": "skill_name", "args": {{}}, "speak": "Natural spoken reply or Done."}}]"""

    def _extract_json(self, raw_text: str) -> list:
        cleaned = (raw_text or "").strip()
        start = cleaned.find("[")
        end = cleaned.rfind("]")
        if start != -1 and end != -1:
            return json.loads(cleaned[start:end + 1])
        start_obj = cleaned.find("{")
        end_obj = cleaned.rfind("}")
        if start_obj != -1 and end_obj != -1:
            return [json.loads(cleaned[start_obj:end_obj + 1])]
        raise ValueError(f"No JSON array found in: {cleaned[:80]}")

    def _package_skill_decision(self, skill_list, engine_tag: str, user_goal: str = "", optic_info: dict | None = None) -> BrainDecision:
        if isinstance(skill_list, dict):
            skill_list = [skill_list]
        if not skill_list:
            raise ValueError("Empty skill array")

        optic_info = optic_info or {}
        combined_thought = " -> ".join([str(s.get("thought", "Action")) for s in skill_list if isinstance(s, dict)])
        combined_speak = " ".join([str(s.get("speak", "")) for s in skill_list if isinstance(s, dict)]).strip()

        turn_nonce = int(time.time() * 1000) % 100000
        clean_payloads = []

        for s in skill_list:
            if not isinstance(s, dict):
                continue
            skill_name = str(s.get("skill", "wait")).strip().lower()
            raw_args = s.get("args")
            args = dict(raw_args) if isinstance(raw_args, dict) else {}

            args.pop("x", None)
            args.pop("y", None)
            args.pop("_vision_verified", None)

            for k in ["message", "response", "answer", "text", "fact", "query", "url", "app_name", "target", "tab", "count", "position", "index", "direction", "amount", "action", "keys", "when", "command", "press_enter", "category", "subject", "title", "date", "buy_now"]:
                if k in s and k not in args:
                    args[k] = s[k]

            if skill_name in ["click_element", "click", "tap", "press"]:
                if optic_info.get("target_xy"):
                    args["x"], args["y"] = optic_info["target_xy"]
                    args["_vision_verified"] = True
                if not args.get("target"):
                    args["target"] = user_goal

            elif skill_name in ["fill_input", "fill", "input"]:
                if optic_info.get("target_xy"):
                    args["x"], args["y"] = optic_info["target_xy"]
                    args["_vision_verified"] = True

            if skill_name in ["youtube_search", "open_website"] and "youtube" in str(args).lower():
                pushback_fn = getattr(skills, "get_pushback_context", None)
                pushback_info = pushback_fn() if callable(pushback_fn) else ""
                if pushback_info:
                    combined_speak = f"{combined_speak} Though may I gently remind you, sir, of your {pushback_info}.".strip()

            if skill_name == "respond":
                if not args.get("message"):
                    args["message"] = str(args.get("response") or args.get("answer") or args.get("text") or s.get("speak") or s.get("thought") or "Completed, sir.")
                if not combined_speak:
                    combined_speak = str(args["message"])

            if skill_name == "save_memory":
                fact_val = args.get("fact") or args.get("text") or args.get("message")
                if fact_val:
                    args["fact"] = str(fact_val)
                    save_memory_fact(str(fact_val))
            elif skill_name == "set_schedule" and args.get("command"):
                add_schedule(str(args.get("when", "+1m")), str(args.get("command")))

            clean_payloads.append({
                "skill": skill_name,
                "args": args,
                "thought": str(s.get("thought", "")),
                "_nonce": turn_nonce,
            })

            if skill_name in ["read_screen_text", "scan_to_workspace"]:
                break

        if user_goal and "[SYSTEM_SCREEN_DATA]" not in user_goal:
            summary_actions = ", ".join([f"{p['skill']}({p['args']})" for p in clean_payloads])
            turn_record = f"User: {user_goal} -> Jarvis: {summary_actions}"
            self.session_history.append(turn_record)
            self.session_history = self.session_history[-12:]
            update_memory_state(turn_entry=turn_record)

        payload_str = json.dumps(clean_payloads)
        return BrainDecision(
            thought=f"[{engine_tag} #{turn_nonce}] Workflow: {combined_thought[:140]}",
            action_type="TYPE",
            text_to_type=f"[SKILL] {payload_str}",
            speak_out_loud=combined_speak,
        )

    def _stream_ollama_chat_once(
        self,
        messages: list[dict],
        think_val,
        use_tools: bool,
        stream_callback: Callable[[str], None] | None = None,
        cancel_event=None,
    ) -> tuple[str, list[dict]]:
        """Streams Ollama /api/chat live, separating thinking tokens from spoken content & tool calls."""
        payload = {
            "model": self.local_model,
            "messages": messages,
            "stream": True,
            "keep_alive": -1,
            "options": {
                "temperature": 0.7,
                "top_p": 0.95,
                "num_ctx": 4096,
                "num_predict": 512,
            },
        }
        if think_val is not None:
            payload["think"] = think_val
        if use_tools:
            payload["tools"] = JARVIS_NATIVE_TOOLS

        res = requests.post(f"{self.ollama_base}/api/chat", json=payload, stream=True, timeout=60)
        # Graceful fallback if an Ollama build rejects named think levels
        if res.status_code == 400 and "think" in payload:
            payload["think"] = bool(think_val and think_val != "none")
            res = requests.post(f"{self.ollama_base}/api/chat", json=payload, stream=True, timeout=60)
            if res.status_code == 400:
                payload.pop("think", None)
                res = requests.post(f"{self.ollama_base}/api/chat", json=payload, stream=True, timeout=60)
        if res.status_code == 404:
            self.local_model = self._detect_local_model()
            payload["model"] = self.local_model
            res = requests.post(f"{self.ollama_base}/api/chat", json=payload, stream=True, timeout=60)
        res.raise_for_status()

        full_content = ""
        sent_buf = ""
        tool_calls: list[dict] = []
        in_think_block = False

        for line in res.iter_lines():
            if cancel_event is not None and cancel_event.is_set():
                res.close()
                break
            if not line:
                continue
            chunk = json.loads(line.decode("utf-8"))
            msg = chunk.get("message") or {}

            if msg.get("tool_calls"):
                tool_calls.extend(msg["tool_calls"])

            token = msg.get("content") or ""
            if token:
                # Defensively filter inline <think>...</think> tags if ever emitted in content
                if "<think>" in token:
                    in_think_block = True
                    token = token.split("<think>", 1)[0]
                if "</think>" in token:
                    in_think_block = False
                    token = token.split("</think>", 1)[-1]
                if in_think_block or not token:
                    continue

                full_content += token
                sent_buf += token

                if stream_callback and not tool_calls:
                    parts = re.split(r"(?<=[.!?])\s+", sent_buf)
                    if len(parts) > 1:
                        for complete_s in parts[:-1]:
                            clean_s = complete_s.strip()
                            if len(clean_s) >= 2:
                                stream_callback(clean_s)
                        sent_buf = parts[-1]

        if stream_callback and not tool_calls and sent_buf.strip():
            if cancel_event is None or not cancel_event.is_set():
                stream_callback(sent_buf.strip())

        clean_full = re.sub(r"<think>.*?</think>", "", full_content, flags=re.S).strip()
        return clean_full, tool_calls

    def _call_local_ollama(
        self,
        observation: ObservationPayload,
        history: List[str] | None = None,
        optic_info: dict | None = None,
        stream_callback: Callable[[str], None] | None = None,
        cancel_event=None,
    ) -> BrainDecision:
        t0 = time.time()
        raw_goal = _light_phonetic_cleanup(str(observation.user_goal or "").strip())
        active_win, ui_list, open_tabs = self._get_active_window_and_ui(observation)
        is_screen_summary = "[SYSTEM_SCREEN_DATA]" in raw_goal
        include_screen = bool((optic_info and optic_info.get("report_text")) or len(ui_list) > 2)

        sys_prompt = self._build_spark_system_prompt(active_win, open_tabs, ui_list, optic_info, include_screen=include_screen)
        messages = [{"role": "system", "content": sys_prompt}]
        if not is_screen_summary:
            messages.extend(self.chat_messages[-14:])
        messages.append({"role": "user", "content": raw_goal})

        think_val = self._pick_think_setting(raw_goal)
        use_tools = not is_screen_summary

        reply_text, tool_calls = self._stream_ollama_chat_once(
            messages,
            think_val=think_val,
            use_tools=use_tools,
            stream_callback=stream_callback,
            cancel_event=cancel_event,
        )

        # Agentic background web_search loop: fetch silently and let Spark speak the answer naturally!
        if tool_calls:
            web_calls = [tc for tc in tool_calls if (tc.get("function") or {}).get("name") == "web_search"]
            if web_calls:
                args = (web_calls[0].get("function") or {}).get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {"query": raw_goal}
                q = str(args.get("query") or raw_goal)
                print(f"\n🌐 [Spark Web Research] Searching '{q}' silently...")
                snips = _fetch_live_web_snippets(q) or "No live snippets returned; answer briefly from knowledge and mention live lookup was unavailable."
                messages.append({"role": "assistant", "content": reply_text, "tool_calls": web_calls})
                messages.append({"role": "tool", "content": snips})
                reply_text, tool_calls = self._stream_ollama_chat_once(
                    messages,
                    think_val=False,
                    use_tools=False,
                    stream_callback=stream_callback,
                    cancel_event=cancel_event,
                )

        elapsed = time.time() - t0

        # If Spark invoked real OS/Browser/Tracker tools, package them into your existing [SKILL] format
        if tool_calls:
            skill_list = []
            for tc in tool_calls:
                fn = tc.get("function") or {}
                fn_name = str(fn.get("name") or "").strip().lower()
                fn_args = fn.get("arguments") or {}
                if isinstance(fn_args, str):
                    try:
                        fn_args = json.loads(fn_args)
                    except Exception:
                        fn_args = {}
                if fn_name and fn_name != "web_search":
                    skill_list.append({
                        "thought": f"Spark tool: {fn_name}",
                        "skill": fn_name,
                        "args": fn_args,
                        "speak": reply_text or "",
                    })
            if skill_list:
                if not is_screen_summary:
                    self.chat_messages.append({"role": "user", "content": raw_goal})
                    self.chat_messages.append({"role": "assistant", "content": reply_text or f"[Executed {', '.join(s['skill'] for s in skill_list)}]"})
                    self.chat_messages = self.chat_messages[-16:]
                return self._package_skill_decision(skill_list, f"SPARK:{self.local_model} {elapsed:.2f}s", raw_goal, optic_info)

        # Pure conversational / math / clarifying reply (already streamed live!)
        final_reply = reply_text or "Could you repeat that, sir? That came through blank."
        if not is_screen_summary:
            self.chat_messages.append({"role": "user", "content": raw_goal})
            self.chat_messages.append({"role": "assistant", "content": final_reply})
            self.chat_messages = self.chat_messages[-16:]
            self.session_history.append(f"User: {raw_goal} -> Jarvis: {final_reply[:120]}")
            self.session_history = self.session_history[-12:]
            update_memory_state(turn_entry=f"User: {raw_goal} -> Jarvis: {final_reply[:120]}")

        return BrainDecision(
            thought=f"[SPARK:{self.local_model} | think={think_val} | {elapsed:.2f}s] Direct conversation",
            action_type="DONE",
            text_to_type="",
            speak_out_loud=final_reply,
        )

    def _call_cloud_gemini(self, observation: ObservationPayload, history: List[str] | None = None, optic_info: dict | None = None) -> BrainDecision:
        if not self.gemini_api_key:
            load_dotenv(dotenv_path=ENV_PATH, override=True)
            self.gemini_api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        if not self.gemini_api_key:
            raise RuntimeError(f"GEMINI_API_KEY missing in {ENV_PATH}")

        prompt = self._build_prompt(observation, history, optic_info, include_web_snippets=False)
        gl = _light_phonetic_cleanup(str(observation.user_goal or "")).lower()
        needs_live_web = any(w in gl for w in [
            "aqi", "air quality", "weather", "temperature", "news", "score",
            "price of", "stock", "latest", "current"
        ])

        if needs_live_web:
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "tools": [{"google_search": {}}],
                "generationConfig": {"temperature": 0.4},
            }
        else:
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"},
            }

        last_err = None
        for model_name in ACTIVE_GEMINI_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={self.gemini_api_key}"
            try:
                t0 = time.time()
                res = requests.post(url, json=payload, timeout=30)
                if res.status_code != 200:
                    last_err = f"{model_name} HTTP {res.status_code}: {res.text[:120]}"
                    continue
                raw = res.json()["candidates"][0]["content"]["parts"][0]["text"]
                try:
                    parsed = self._extract_json(raw)
                except ValueError:
                    clean_prose = raw.strip()
                    parsed = [{"thought": "Live web answer", "skill": "respond", "args": {"message": clean_prose}, "speak": clean_prose}]
                elapsed = time.time() - t0
                return self._package_skill_decision(parsed, f"CLOUD:{model_name} {elapsed:.1f}s", str(observation.user_goal or ""), optic_info)
            except Exception as e:
                last_err = f"{model_name}: {e}"
                continue
        raise RuntimeError(f"Cloud Gemini failed ({last_err})")

    def decide(
        self,
        observation: ObservationPayload,
        history: List[str],
        stream_callback: Callable[[str], None] | None = None,
        cancel_event=None,
    ) -> BrainDecision:
        try:
            raw_goal = str(observation.user_goal or "").strip()
            goal_norm = normalize_spoken_goal(raw_goal)
            goal_lower = goal_norm.lower()

            if goal_lower in ["switch to cloud", "use cloud", "cloud mode"]:
                self.mode = "CLOUD"
                return BrainDecision(thought="[HYBRID] Switched to CLOUD.", action_type="DONE", speak_out_loud="Cloud fallback is now primary, sir.")

            if goal_lower in ["switch to local", "use local", "local mode", "use spark"]:
                self.mode = "LOCAL"
                return BrainDecision(thought="[HYBRID] Switched to LOCAL Spark.", action_type="DONE", speak_out_loud="Spark local brain is back in charge, sir.")

            active_win, ui_list, _ = self._get_active_window_and_ui(observation)

            # 1. 0.0s HYBRID REFLEXES (Apps, Browsers, Tabs, Files, Scroll, Media, Clock)
            fast_skill = self._deterministic_fast_router(raw_goal, active_win, observation)
            if fast_skill:
                return self._package_skill_decision(fast_skill, "FAST-ROUTER 0.0s", goal_norm)

            # 2. GEMINI VISION OPTIC NERVE (Only when clicking/interacting visually on screen)
            optic_info = {}
            if self._should_use_optic_nerve(raw_goal, active_win):
                optic_info = self._run_optic_nerve(observation, goal_norm, ui_list)
                if optic_info.get("target_xy") and not any(w in goal_lower for w in ["type ", "enter ", "fill ", "input "]):
                    lbl = optic_info.get("target_label") or goal_norm
                    direct_click = [{
                        "thought": f"Optic Nerve locked onto '{lbl}'.",
                        "skill": "click_element",
                        "args": {"target": lbl},
                        "speak": "Done."
                    }]
                    return self._package_skill_decision(direct_click, "OPTIC-DIRECT 0.5s", goal_norm, optic_info)

            # 3. SPARK PRIMARY (LOCAL) -> OPTIONAL GEMINI CLOUD FALLBACK
            chain = (
                [("LOCAL", lambda o, h, op: self._call_local_ollama(o, h, op, stream_callback=stream_callback, cancel_event=cancel_event)), ("CLOUD", self._call_cloud_gemini)]
                if self.mode == "LOCAL"
                else [("CLOUD", self._call_cloud_gemini), ("LOCAL", lambda o, h, op: self._call_local_ollama(o, h, op, stream_callback=stream_callback, cancel_event=cancel_event))]
            )
            errors = []
            for name, fn in chain:
                try:
                    return fn(observation, history, optic_info)
                except Exception as e:
                    print(f"[Layer 3 {name} Error] {e}")
                    errors.append(f"{name}: {e}")

            return BrainDecision(
                thought=f"All brains failed ({' | '.join(errors)[:140]})",
                action_type="ERROR",
                speak_out_loud="Hit a snag reaching both brains, sir.",
            )
        except Exception as e:
            return BrainDecision(thought=f"Isolated error: {e}", action_type="ERROR", speak_out_loud="Hit a small snag, sir.")


LocalOllamaBrain = DualHybridBrain
CloudGeminiBrain = DualHybridBrain