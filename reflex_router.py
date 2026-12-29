# reflex_router.py
"""
LANE 1 — 0.0s DETERMINISTIC REFLEX ROUTER (MERGED WITH brain_adapter.py SPEECH CLEANUP).
- Whisper phonetic fixes + mid-sentence abort/pivot handling (reflex-only; never mangles normal chat)
- Canonical Drop 1 skills.py tool calls: apps, installed-app lookup, tabs, window/video controls,
  audio/display/radio, in-tab YouTube/Google search, scroll, cart, clock, undo, status & briefing
- Leaves ambiguous commands ('open bluetooth'), song playback ('play Boba Tunnel'), and true
  multi-step goals ('open X and play Y' / 'then') to Spark / Lane 4 / Intent Wall.
"""
import re
from datetime import datetime

try:
    from idle_coach import load_learned_overrides
except Exception:
    load_learned_overrides = lambda: {"phonetic_fixes": {}, "shortcuts": {}}

try:
    from system_state import find_installed_app
except Exception:
    find_installed_app = None

AMBIGUOUS_HARDWARE_WORDS = {
    "bluetooth", "wifi", "wi-fi", "hotspot", "airplane mode", "dark mode", "light mode",
}

APP_ALIASES = {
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
    "ms paint": "paint",
    "cmd": "cmd",
    "command prompt": "cmd",
    "powershell": "powershell",
    "terminal": "terminal",
    "windows terminal": "terminal",
    "explorer": "explorer",
    "file explorer": "explorer",
    "file manager": "explorer",
    "files": "explorer",
    "task manager": "task manager",
    "settings": "settings",
    "windows settings": "settings",
    "vscode": "vscode",
    "vs code": "vscode",
    "visual studio code": "vscode",
    "code": "vscode",
    "spotify": "spotify",
    "discord": "discord",
    "whatsapp": "whatsapp",
    "vlc": "vlc",
    "word": "word",
    "ms word": "word",
    "excel": "excel",
    "ms excel": "excel",
    "powerpoint": "powerpoint",
}

SITE_URLS = {
    "youtube": "https://www.youtube.com",
    "yt": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com",
    "myntra": "https://www.myntra.com",
    "wikipedia": "https://www.wikipedia.org",
    "pw": "https://www.pw.live",
    "physics wallah": "https://www.pw.live",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "gemini": "https://gemini.google.com",
    "instagram": "https://www.instagram.com",
    "leetcode": "https://leetcode.com",
}

SYSTEM_FOLDER_OR_URI_ALIASES = {
    "downloads": "downloads",
    "downloads folder": "downloads",
    "documents": "documents",
    "documents folder": "documents",
    "desktop folder": "desktop",
    "pictures": "pictures",
    "pictures folder": "pictures",
    "videos": "videos",
    "music": "music",
    "recycle bin": "recycle_bin",
    "trash": "recycle_bin",
    "control panel": "control_panel",
    "device manager": "device_manager",
    "disk management": "disk_management",
    "services": "services",
    "snipping tool": "snip",
    "wifi settings": "wifi",
    "wi-fi settings": "wifi",
    "bluetooth settings": "bluetooth",
    "sound settings": "sound",
    "display settings": "display",
    "battery settings": "battery",
    "update settings": "update",
    "windows update": "update",
}

_LIGHT_PHONETIC_FIXES = (
    (r"\b(?:a\s*q\s*i|a\s*k\s*i|e\s*q\s*i|hey\s*q\s*i|acute\s*eye)\b", "AQI"),
    (r"\b(?:d\s+e\s+l\s+h\s+i|dalli|dilli|deli)\b", "Delhi"),
    (r"\b(?:north\s*pad|node\s*pad)\b", "notepad"),
    (r"\bcalculater\b", "calculator"),
)

_REFLEX_PHONETIC_FIXES = _LIGHT_PHONETIC_FIXES + (
    (r"\b(?:note\s+pad|love\s+pad)\b", "notepad"),
    (r"\bamazon\.com\b", "amazon"),
    (r"\bamazan\b", "amazon"),
    (r"\bfor\s+men\b(?=\s*(?:instead|please|now|sir|$))", "for me"),
    (r"\b(?:man's\s+kutta|men's\s+kutta|man's\s+kurtas)\b", "men's kurtas"),
    (r"\bcurtas\b", "kurtas"),
)

_TRAILING_ABORT_RE = re.compile(
    r"^(?:wait|hold\s+on|never\s*mind|cancel\s+that|no\s+wait|forget\s+it)$"
    r"|(?:,\s*|\.{2,}\s*|\s+)(?:wait|wait\s+no|never\s*mind|cancel\s+that|forget\s+it)\s*$",
    flags=re.I,
)

# Require an explicit correction phrase (or comma before 'actually') so questions like "is water actually polar" stay intact
_PIVOT_SPLIT_RE = re.compile(
    r"(?:\b(?:wait\s+no|no\s+wait|wait\s+a\s+second|never\s*mind|forget\s+that|"
    r"i\s+mean|i\s+meant|no\s+i\s+said|i\s+said)\b|,\s*\bactually\b)[\s,.:;-]*",
    flags=re.I,
)

_NON_YT_SEARCH_RE = re.compile(
    r"\b(?:file|files|folder|folders|drive|amazon|flipkart|myntra|"
    r"google|spotify|liked\s+songs|playlist|gmail|email|online|internet)\b|"
    r"\b(?:the\s+web|web\s+for|web\s+search|and\s+retrieve)\b|\.(?:pdf|txt|md|py)\b|[cde]:\\",
    flags=re.I,
)
_FACTUAL_Q_PREFIX_RE = re.compile(r"^(?:what|who|why|how|when|where|explain|solve)\b", flags=re.I)
_STUDY_QUESTION_RE = re.compile(
    r"^(?:what|why|how|who|when|where|explain|define|derive|solve|calculate|tell\s+me)\b",
    flags=re.I,
)
_BROWSER_WIN_RE = re.compile(r"\b(?:brave|chrome|edge|firefox|youtube)\b", flags=re.I)
_ORDINAL_IDX_MAP = {
    "first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
    "fourth": 4, "4th": 4, "fifth": 5, "5th": 5,
}


def light_phonetic_cleanup(raw_text: str) -> str:
    """Safe phonetic fix for Spark conversation without truncating or rewriting phrasing."""
    g = (raw_text or "").strip()
    if "[SYSTEM_SCREEN_DATA]" in g:
        return g
    for pat, repl in _LIGHT_PHONETIC_FIXES:
        g = re.sub(pat, repl, g, flags=re.I)
    for bad, good in load_learned_overrides().get("phonetic_fixes", {}).items():
        g = re.sub(rf"\b{re.escape(bad)}\b", good, g, flags=re.I)
    return g


def normalize_spoken_goal(raw_goal: str) -> str:
    """
    Reflex-only intent normalizer (do NOT run this on open-ended chat sent to Spark):
    1) Fixes common Whisper phonetic slips.
    2) Detects mid-sentence aborts ('close notepad... wait' -> 'cancel').
    3) Resolves explicit pivots ('close notepad, wait no, open brave instead' -> 'open brave').
    4) Strips conversational fillers, wake prefixes, and polite tails.
    """
    g = (raw_goal or "").strip()
    if "[SYSTEM_SCREEN_DATA]" in g:
        return g

    g = g.strip(" .?!,;:\"'")
    for pat, repl in _REFLEX_PHONETIC_FIXES:
        g = re.sub(pat, repl, g, flags=re.I)
    for bad, good in load_learned_overrides().get("phonetic_fixes", {}).items():
        g = re.sub(rf"\b{re.escape(bad)}\b", good, g, flags=re.I)

    if _TRAILING_ABORT_RE.search(g):
        return "cancel"

    pivot_parts = _PIVOT_SPLIT_RE.split(g)
    if len(pivot_parts) > 1 and len(pivot_parts[-1].strip()) >= 3:
        pivoted = pivot_parts[-1].strip(" .?!,;:")
        pivoted = re.sub(r"\s+not\s+[a-z0-9\s]+$", "", pivoted, flags=re.I).strip()
        if not re.match(r"^(?:open|launch|start|close|search|find|click|scroll|go|switch|pause|play)\b", pivoted, flags=re.I):
            lead_verb = re.match(r"^(open|launch|start|close|search\s+for|search)\b", pivot_parts[0].strip(), flags=re.I)
            if lead_verb:
                pivoted = f"{lead_verb.group(1)} {pivoted}"
        g = pivoted

    g = re.sub(
        r"^(?:(?:no|okay|ok|okay\s+so|ok\s+so|hello|hi|hey|well|so|"
        r"(?:that(?:'s|\s+is)\s+)?(?:all\s*right|alright)|let'?s|lest|now)[\s,.:;-]+|"
        r"(?:hey|okay|ok|yo)\s+jarvis[\s,.:;-]*|jarvis[\s,.:;-]*|"
        r"can\s+you\s+please[\s,]*|could\s+you\s+please[\s,]*|would\s+you\s+please[\s,]*|"
        r"can\s+you[\s,]*|could\s+you[\s,]*|please[\s,]*|just[\s,]*)+",
        "",
        g,
        flags=re.I,
    ).strip(" .?!,;:\"'")
    # Collapse immediate comma-repeated spoken stutters ("other tab, other tab")
    g = re.sub(r"\b([a-z0-9]+(?:\s+[a-z0-9]+)?)\s*,\s*\1\b", r"\1", g, flags=re.I)
    g = re.sub(
        r"^(?:(?:and|also)|(?:to\s+)?say)\s+(?=(?:open|launch|start|close|quit|exit|kill|switch|go|search|find|"
        r"play|pause|resume|stop|mute|unmute|set|turn|toggle|maximize|minimize|snap|scroll|"
        r"lock|undo|refresh|reload|next|prev|previous|full\s*screen|theat(?:er|re)\s+mode|"
        r"dark\s+mode|light\s+mode|brightness|volume|bluetooth|wifi|wi-fi|reopen|restore|zoom)\b)",
        "",
        g,
        flags=re.I,
    ).strip(" .?!,;:\"'")

    g = re.sub(
        r"[\s,.:;-]+(?:for\s+me\s+instead|for\s+me\s+please|for\s+me|instead\s+please|"
        r"instead|right\s+now|now\s+please|please|sir|jarvis|bro)+$",
        "",
        g,
        flags=re.I,
    ).strip(" .?!,;:\"'")
    return g


def normalize_reflex_text(raw: str) -> str:
    t = normalize_spoken_goal(raw).lower()
    return re.sub(r"\s+", " ", t).strip(" .?!,;:\"'")


def _pack(skill: str, args: dict, thought: str) -> list[dict]:
    return [{"thought": thought, "skill": skill, "args": args}]


def _clean_search_query(raw_q: str) -> tuple[str, str]:
    q = raw_q.strip(" .?!,;:\"'")
    browser = ""
    bm = re.search(r"\s+(?:in|on|using|with)\s+(brave|chrome|google\s+chrome|edge|microsoft\s+edge|firefox)(?:\s+browser)?$", q)
    if bm:
        browser = APP_ALIASES.get(bm.group(1).strip(), bm.group(1).strip())
        q = q[:bm.start()].strip()
    return q.strip(" .?!,;:\"'"), browser


def _handle_scroll(m: re.Match) -> list[dict]:
    text = m.group(0)
    if "top" in text:
        return _pack("scroll_page", {"direction": "top"}, "Scroll to top")
    if "bottom" in text:
        return _pack("scroll_page", {"direction": "bottom"}, "Scroll to bottom")
    nums = re.findall(r"\d+", text)
    if nums:
        amt = max(1, min(12, int(nums[0])))
    elif any(w in text for w in ("little", "slightly", "bit", "slow", "tiny")):
        amt = 2
    elif any(w in text for w in ("lot", "more", "fast", "far", "much")):
        amt = 7
    else:
        amt = 4
    direction = "up" if "up" in text else "down"
    return _pack("scroll_page", {"direction": direction, "amount": amt}, f"Scroll {direction} ({amt})")


def _build_rules() -> list[tuple[re.Pattern, callable]]:
    def _handle_open(m: re.Match):
        raw_t = re.sub(r"^(?:the|my)\s+", "", m.group(1).strip()).strip(" .?!,;:'\"")
        browser = ""
        bm = re.search(r"\s+(?:from|in|on|using|with)\s+(brave|chrome|google\s+chrome|edge|microsoft\s+edge|firefox)(?:\s+browser)?$", raw_t)
        if bm:
            browser = APP_ALIASES.get(bm.group(1).strip(), bm.group(1).strip())
            raw_t = raw_t[:bm.start()].strip()
        raw_t_no_app = re.sub(r"\s+(?:app|application|browser|window|tab)$", "", raw_t).strip()

        if raw_t_no_app in APP_ALIASES:
            canon = APP_ALIASES[raw_t_no_app]
            return _pack("app_control", {"action": "open", "app_name": canon}, f"Open app '{canon}'")
        if raw_t in SYSTEM_FOLDER_OR_URI_ALIASES:
            tgt = SYSTEM_FOLDER_OR_URI_ALIASES[raw_t]
            return _pack("system_settings", {"target": tgt}, f"Open system target '{tgt}'")
        if raw_t_no_app in SYSTEM_FOLDER_OR_URI_ALIASES:
            tgt = SYSTEM_FOLDER_OR_URI_ALIASES[raw_t_no_app]
            return _pack("system_settings", {"target": tgt}, f"Open system target '{tgt}'")
        if raw_t_no_app in SITE_URLS:
            site_args = {"action": "open_site", "app_name": raw_t_no_app, "url": SITE_URLS[raw_t_no_app]}
            if browser:
                site_args["browser"] = browser
            return _pack("app_control", site_args, f"Open site '{raw_t_no_app}'")
        return None

    def _handle_close_app(m: re.Match):
        raw_t = re.sub(r"^(?:the|my)\s+", "", m.group(1).strip()).strip(" .?!,;:'\"")
        raw_t = re.sub(r"\s+(?:app|application|browser|window)$", "", raw_t).strip()
        if raw_t in APP_ALIASES:
            canon = APP_ALIASES[raw_t]
            return _pack("app_control", {"action": "close", "app_name": canon}, f"Close app '{canon}'")
        return None

    def _handle_yt_search(m: re.Match):
        raw_q = m.group(1)
        browser = APP_ALIASES.get((m.group(2) or "").strip(), (m.group(2) or "").strip()) if m.lastindex and m.lastindex >= 2 else ""
        q, extra_b = _clean_search_query(raw_q)
        browser = browser or extra_b
        if not q or q in ("youtube", "yt", "search youtube", "searching youtube"):
            return None
        args = {"query": q}
        if browser:
            args["browser"] = browser
        return _pack("youtube_search", args, f"YouTube search '{q}'")

    def _handle_google_search(m: re.Match):
        q, extra_b = _clean_search_query(m.group(1))
        browser = APP_ALIASES.get((m.group(2) or "").strip(), (m.group(2) or "").strip()) if m.lastindex and m.lastindex >= 2 else ""
        browser = browser or extra_b
        if not q:
            return None
        args = {"query": q}
        if browser:
            args["browser"] = browser
        return _pack("google_search", args, f"Google search '{q}'")

    return [
        # --- 0. CONFIRMATION GATE, UNDO, CLOCK, STATUS & BRIEFING ---
        (re.compile(r"^(?:confirm|yes\s+proceed)$"),
         lambda m: _pack("confirm_action", {}, "Confirm pending action")),
        (re.compile(r"^(?:cancel|abort)$"),
         lambda m: _pack("cancel_action", {}, "Cancel pending action")),
        (re.compile(r"^(?:undo|undo\s+that|undo\s+last\s+action|reverse\s+that)$"),
         lambda m: _pack("undo_action", {}, "Undo last reversible action")),
        (re.compile(r"^(?:what\s+time\s+is\s+it|what\s+is\s+the\s+time|what's\s+the\s+time|current\s+time|tell\s+me\s+the\s+time)$"),
         lambda m: _pack("respond", {"message": f"It's {datetime.now().strftime('%I:%M %p').lstrip('0')}, sir."}, "System clock")),
        (re.compile(r"^(?:what\s+is\s+today's\s+date|what's\s+the\s+date|what\s+day\s+is\s+it|today's\s+date)$"),
         lambda m: _pack("respond", {"message": f"Today is {datetime.now().strftime('%A, %d %B %Y')}, sir."}, "System date")),
        (re.compile(r"\b(?:status\s+report|system\s+status|system\s+health|battery\s+status|hardware\s+status|diagnostics)\b"),
         lambda m: _pack("system_status", {}, "Hardware telemetry")),
        (re.compile(r"\b(?:daily\s+briefing|morning\s+briefing|brief\s+me|give\s+me\s+a\s+briefing|show\s+my\s+tracker)\b"),
         lambda m: _pack("daily_briefing", {}, "Daily briefing")),

        # --- 1. SPECIFIC TAB CLOSING & BULK TAB CLEANUP (Must precede generic close!) ---
        (re.compile(r"^close\s+(?:the\s+)?(?:previous|prev|left)\s+tab$|^close\s+(?:the\s+)?tab\s+before\s+this$"),
         lambda m: _pack("browser_tab_control", {"action": "close_prev_tab"}, "Close previous tab")),
        (re.compile(r"^close\s+(?:the\s+)?(?:next|right)\s+tab$|^close\s+(?:the\s+)?tab\s+after\s+this$"),
         lambda m: _pack("browser_tab_control", {"action": "close_next_tab"}, "Close next tab")),
        (re.compile(
            r"^(?:close|clear|delete|remove)\s+(?:all\s+(?:the\s+)?|the\s+|every\s+)?(?:other\s+)?tabs?[\s,]+"
            r"(?:except|other\s+than|apart\s+from|excluding)\s+(?:this(?:\s+one|\s+tab)?|current(?:\s+one|\s+tab)?|the\s+current\s+tab)$|"
            r"^(?:close|clear|delete|remove)\s+(?:all\s+|the\s+)?other\s+tabs?$|"
            r"^keep\s+only\s+(?:this(?:\s+tab|\s+one)?|the\s+current\s+tab)$"
        ), lambda m: _pack("browser_tab_control", {"action": "close_other_tabs"}, "Close all tabs except active")),
        (re.compile(
            r"^(?:close|clear|delete|remove)\s+(?:all\s+(?:the\s+)?|the\s+|every\s+)?(?:other\s+)?tabs?[\s,]+"
            r"(?:except|other\s+than|apart\s+from|excluding)\s+(.+?)(?:\s+tab)?$|"
            r"^keep\s+only\s+(?:the\s+)?(.+?)(?:\s+tab)?$"
        ), lambda m: _pack(
            "browser_tab_control",
            {"action": "close_other_tabs", "target": (m.group(1) or m.group(2)).strip(" \"'")},
            f"Close all tabs except '{(m.group(1) or m.group(2)).strip()}'",
        )),
        (re.compile(r"^close\s+(?:this\s+tab|this\s+one|current\s+tab|the\s+current\s+tab|tab)$"),
         lambda m: _pack("browser_tab_control", {"action": "close_tab"}, "Close current tab")),
        (re.compile(r"^close\s+(?:the\s+)?(.+?)\s+tab$"),
         lambda m: _pack("browser_tab_control", {"action": "close_named_tab", "target": m.group(1).strip(" \"'")}, f"Close '{m.group(1).strip()}' tab")),

        # --- 2. TAB NAVIGATION & SURFING ---
        (re.compile(r"^(?:(?:go\s+to|switch\s+to)\s+(?:the\s+)?)?(?:next|right)\s+tab$|^shift\s+tab$"),
         lambda m: _pack("browser_tab_control", {"action": "next_tab"}, "Next tab")),
        (re.compile(r"^(?:(?:go\s+to|switch\s+to)\s+(?:the\s+)?)?(?:previous|prev|left|last)\s+tab$"),
         lambda m: _pack("browser_tab_control", {"action": "prev_tab"}, "Previous tab")),
        (re.compile(r"^(?:open\s+(?:a\s+)?)?new\s+tab$"),
         lambda m: _pack("browser_tab_control", {"action": "new_tab"}, "New tab")),
        (re.compile(r"^(?:switch\s+to|go\s+to)\s+(?:the\s+)?(.+?)\s+tab$"),
         lambda m: _pack("browser_tab_control", {"action": "switch_tab", "target": m.group(1).strip(" \"'")}, f"Switch to '{m.group(1).strip()}' tab")),
        (re.compile(r"^(?:go\s+back|back|surf\s+back|previous\s+page)$"),
         lambda m: _pack("browser_tab_control", {"action": "go_back"}, "Go back")),
        (re.compile(r"^(?:go\s+forward|forward|surf\s+forward|next\s+page)$"),
         lambda m: _pack("browser_tab_control", {"action": "go_forward"}, "Go forward")),
        (re.compile(r"^(?:refresh|reload)(?:\s+(?:the\s+)?page)?$"),
         lambda m: _pack("browser_tab_control", {"action": "refresh"}, "Refresh page")),

        # --- 3. IN-TAB YOUTUBE / GOOGLE SEARCH, SCROLL & CART ---
        (re.compile(r"^(?:search\s+(?:for\s+)?|find\s+)(.+?)\s+(?:on|in)\s+(?:youtube|yt)(?:\s+(?:in|on|using|with)\s+(brave|chrome|google\s+chrome|edge|microsoft\s+edge|firefox))?$"),
         _handle_yt_search),
        (re.compile(r"^(?:youtube|yt)\s+search(?:\s+for)?\s+(.+)$"),
         _handle_yt_search),
        (re.compile(r"^(?:search|searching|find)\s+(?:on\s+|in\s+)?(?:youtube|yt)\s+(?:for\s+)?(.+)$"),
         _handle_yt_search),
        (re.compile(r"^searching\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+(?:youtube|yt)(?:\s+(?:in|on|using|with)\s+(brave|chrome|google\s+chrome|edge|microsoft\s+edge|firefox))?$"),
         _handle_yt_search),
        (re.compile(r"^(?:search\s+(?:for\s+)?|google\s+)(.+?)\s+(?:on|in)\s+google(?:\s+(?:in|on|using|with)\s+(brave|chrome|google\s+chrome|edge|microsoft\s+edge|firefox))?$"),
         _handle_google_search),
        (re.compile(r"^(?:scroll|scrool|glide)(?:\s+(?:a\s+)?(?:little|bit|lot|slightly|slow|fast|far|much|more))?(?:\s+(?:to\s+(?:the\s+)?)?(?:top|bottom|up|down))?(?:\s+\d+)?$"),
         _handle_scroll),
        (re.compile(r"^(?:add\s+(?:this|that|it)\s+to\s+(?:my\s+)?(?:cart|bag)|add\s+to\s+(?:my\s+)?(?:cart|bag))$"),
         lambda m: _pack("add_to_cart", {"buy_now": False}, "Add to cart")),
        (re.compile(r"^(?:buy\s+now|buy\s+this\s+now)$"),
         lambda m: _pack("add_to_cart", {"buy_now": True}, "Buy now (confirmation gated)")),

        # --- 4. UNAMBIGUOUS RADIOS, THEME, BRIGHTNESS, AUDIO & MEDIA ---
        (re.compile(r"^(?:turn\s+on|enable)\s+bluetooth$|^bluetooth\s+on$"),
         lambda m: _pack("radio_control", {"radio": "bluetooth", "state": "on"}, "Bluetooth on")),
        (re.compile(r"^(?:turn\s+off|disable)\s+bluetooth$|^bluetooth\s+off$"),
         lambda m: _pack("radio_control", {"radio": "bluetooth", "state": "off"}, "Bluetooth off")),
        (re.compile(r"^(?:turn\s+on|enable)\s+(?:wifi|wi-fi)$|^(?:wifi|wi-fi)\s+on$"),
         lambda m: _pack("radio_control", {"radio": "wifi", "state": "on"}, "Wi-Fi on")),
        (re.compile(r"^(?:turn\s+off|disable)\s+(?:wifi|wi-fi)$|^(?:wifi|wi-fi)\s+off$"),
         lambda m: _pack("radio_control", {"radio": "wifi", "state": "off"}, "Wi-Fi off")),
        (re.compile(r"^(?:(?:turn\s+on|enable|switch\s+to)\s+)?dark\s+mode$"),
         lambda m: _pack("display_control", {"action": "dark_mode"}, "Dark mode")),
        (re.compile(r"^(?:(?:turn\s+on|enable|switch\s+to)\s+)?light\s+mode$"),
         lambda m: _pack("display_control", {"action": "light_mode"}, "Light mode")),
        (re.compile(r"^(?:set\s+)?brightness\s+(?:to\s+)?(\d{1,3})\s*%?$"),
         lambda m: _pack("display_control", {"action": "set_brightness", "value": max(0, min(100, int(m.group(1))))}, "Set brightness")),
        (re.compile(r"^brightness\s+up$"),
         lambda m: _pack("display_control", {"action": "brightness_up"}, "Brightness up")),
        (re.compile(r"^brightness\s+down$"),
         lambda m: _pack("display_control", {"action": "brightness_down"}, "Brightness down")),
        (re.compile(r"^(?:set\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*%?$"),
         lambda m: _pack("audio_control", {"action": "set_volume", "value": max(0, min(100, int(m.group(1))))}, "Set volume")),
        (re.compile(r"^volume\s+up$"),
         lambda m: _pack("audio_control", {"action": "volume_up"}, "Volume up")),
        (re.compile(r"^volume\s+down$"),
         lambda m: _pack("audio_control", {"action": "volume_down"}, "Volume down")),
        (re.compile(r"^mute$"),
         lambda m: _pack("audio_control", {"action": "mute"}, "Mute")),
        (re.compile(r"^unmute$"),
         lambda m: _pack("audio_control", {"action": "unmute"}, "Unmute")),
        # Anchored so song commands like "play Boba Tunnel" fall through to Lane 4
        (re.compile(r"^(?:pause|play|resume)(?:\s+(?:the\s+)?(?:video|audio|music|song|track))?$|^stop\s+(?:the\s+)?(?:video|audio|music)$"),
         lambda m: _pack("audio_control", {"action": "play_pause"}, "Play/Pause")),
        (re.compile(r"^next\s+(?:track|song)$"),
         lambda m: _pack("audio_control", {"action": "next_track"}, "Next track")),
        (re.compile(r"^(?:previous|prev)\s+(?:track|song)$"),
         lambda m: _pack("audio_control", {"action": "prev_track"}, "Previous track")),

        # --- 5. VIDEO PLAYER, WINDOW & LOCK MUSCLE MEMORY (Fullscreen MUST precede generic maximize) ---
        (re.compile(
            r"^(?:(?:enter|exit|leave|toggle|turn\s+on|switch\s+to)\s+)?full\s*screen"
            r"(?:\s+(?:(?:this|the)\s+)?(?:(?:currently\s+)?playing\s+)?(?:youtube\s+)?video.*)?$|"
            r"^make\s+(?:it|this|the\s+(?:youtube\s+)?video)\s+full\s*screen$|"
            r"^maximize\s+(?:this|the)\s+(?:(?:currently\s+)?playing\s+)?(?:youtube\s+)?video(?:\b.*)?$"
        ),
         lambda m: _pack("window_layout", {"action": "fullscreen"}, "Toggle video fullscreen")),
        (re.compile(r"^(?:toggle\s+)?theat(?:er|re)\s+mode$"),
         lambda m: _pack("window_layout", {"action": "theater_mode"}, "Toggle theater mode")),
        (re.compile(r"^minimize(?:\s+(?:it|this|the))?(?:\s+(?:browser|active|current))?(?:\s+window)?$"),
         lambda m: _pack("window_layout", {"action": "minimize"}, "Minimize window")),
        (re.compile(r"^maximize(?:\s+(?:it|this|the))?(?:\s+(?:browser|active|current))?(?:\s+window)?$"),
         lambda m: _pack("window_layout", {"action": "maximize"}, "Maximize window")),
        (re.compile(r"^snap(?:\s+(?:this|the))?(?:\s+window)?\s+(?:to\s+)?(?:the\s+)?(left|right)$"),
         lambda m: _pack("window_layout", {"action": f"snap_{m.group(1)}"}, f"Snap window {m.group(1)}")),
        (re.compile(r"^show\s+(?:the\s+)?desktop$"),
         lambda m: _pack("window_layout", {"action": "show_desktop"}, "Show desktop")),
        (re.compile(r"^switch\s+window$"),
         lambda m: _pack("window_layout", {"action": "switch_window"}, "Switch window")),
        (re.compile(r"^lock\s+(?:the\s+)?(?:pc|laptop|screen|computer)$"),
         lambda m: _pack("power_and_utility", {"action": "lock"}, "Lock workstation")),

        # --- 6. APP OPENING, SWITCHING & CLOSING (Must follow theme/tab rules!) ---
        (re.compile(r"^(?:open|launch|start|switch\s+to)\s+(.+)$"), _handle_open),
        (re.compile(r"^(?:close|quit|exit|kill)\s+(.+)$"), _handle_close_app),
    ]


COMPILED_RULES = _build_rules()


def _match_browser_bucket(cleaned: str) -> list[dict] | None:
    if re.match(r"^(?:reopen|restore|undo\s+close)\s+(?:the\s+)?(?:last\s+|closed\s+)?tab$|^reopen\s+closed\s+tab$", cleaned):
        return _pack("browser_tab_control", {"action": "reopen_tab"}, "Reopen last closed tab")
    if re.match(r"^zoom\s+in(?:\s+browser|\s+page)?$", cleaned):
        return _pack("browser_tab_control", {"action": "zoom_in"}, "Zoom browser in")
    if re.match(r"^zoom\s+out(?:\s+browser|\s+page)?$", cleaned):
        return _pack("browser_tab_control", {"action": "zoom_out"}, "Zoom browser out")
    if re.match(r"^(?:reset\s+zoom|zoom\s+reset|default\s+zoom|actual\s+size)$", cleaned):
        return _pack("browser_tab_control", {"action": "zoom_reset"}, "Reset browser zoom")
    return None


def _match_youtube_bucket(cleaned: str) -> list[dict] | None:
    # 1. Pick Nth video slot (also captures optional "...and start it from the beginning")
    m_nth = re.match(
        r"^(?:tap|click|select|play|open)(?:\s+on)?\s+(?:the\s+)?(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)"
        r"\s+(?:youtube\s+)?video(?:\s+(?:and\s+)?(?:start(?:\s+it)?\s+from\s+(?:the\s+)?(?:beginning|start)|from\s+(?:the\s+)?start|restart(?:\s+it)?))?$",
        cleaned,
    )
    if m_nth:
        idx = _ORDINAL_IDX_MAP[m_nth.group(1)]
        restart = bool(re.search(r"beginning|from\s+(?:the\s+)?start|restart", cleaned))
        return _pack(
            "window_layout",
            {"action": "play_nth_video", "value": idx, "restart": restart},
            f"Play YouTube video #{idx}" + (" from beginning" if restart else ""),
        )

    # 2. Captions / subtitles toggle
    if re.match(r"^(?:(?:turn\s+(?:on|off)|enable|disable|toggle|show|hide)\s+)?(?:the\s+)?(?:closed\s+)?(?:captions|subtitles)$", cleaned):
        return _pack("window_layout", {"action": "captions"}, "Toggle YouTube captions")

    # 3. Restart / seek slot
    if re.match(
        r"^(?:start(?:\s+(?:it|this|the\s+video))?\s+from\s+(?:the\s+)?(?:beginning|start)|"
        r"started\s+from\s+(?:the\s+)?(?:beginning|start)|restart(?:\s+(?:this|the))?(?:\s+video)?|"
        r"start\s+over|from\s+the\s+(?:beginning|start))$",
        cleaned,
    ):
        return _pack("window_layout", {"action": "restart"}, "Restart YouTube video")

    m_seek = re.match(
        r"^(?:(skip(?:\s+forward|\s+ahead)?|forward|fast\s*forward|jump\s+ahead|seek\s+forward)|"
        r"(rewind|skip\s+back|seek\s+back|go\s+back(?:ward)?|backward))"
        r"(?:\s+(?:by\s+)?(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes))?(?:\s+video)?$",
        cleaned,
    )
    if m_seek:
        is_fwd = bool(m_seek.group(1))
        num_str, unit = m_seek.group(3), (m_seek.group(4) or "")
        # Let bare "go back" stay browser back navigation when no duration is given
        if m_seek.group(2) == "go back" and not num_str:
            return None
        delta = int(num_str) * (60 if unit.startswith("m") else 1) if num_str else 10
        delta = max(1, min(3600, delta)) * (1 if is_fwd else -1)
        return _pack("window_layout", {"action": "seek", "value": delta}, f"Seek YouTube {delta:+d}s")

    # 4. Playback speed slot (single compact parser)
    if not re.search(r"\b(?:and|then)\b", cleaned) and (
        re.search(r"\b(?:speed|playback|double\s+speed|half\s+speed|normal\s+speed)\b", cleaned)
        or re.match(r"^(?:speed\s+up|slow\s+down|faster|slower|make\s+it\s+\d+(?:\.\d+)?\s*x)$", cleaned)
    ):
        nums = re.findall(r"(\d+(?:\.\d+)?)\s*x?\b", cleaned)
        if "double" in cleaned:
            return _pack("window_layout", {"action": "set_speed", "value": 2.0}, "YouTube speed 2.0x")
        if "half" in cleaned:
            return _pack("window_layout", {"action": "set_speed", "value": 0.5}, "YouTube speed 0.5x")
        if nums:
            rate = max(0.25, min(3.0, float(nums[-1])))
            return _pack("window_layout", {"action": "set_speed", "value": rate}, f"YouTube speed {rate}x")
        if any(w in cleaned for w in ("normal", "default", "reset", "regular")):
            return _pack("window_layout", {"action": "set_speed", "value": 1.0}, "YouTube speed 1.0x")
        if any(w in cleaned for w in ("faster", "speed up", "increase")):
            return _pack("window_layout", {"action": "speed_up"}, "YouTube speed up")
        if any(w in cleaned for w in ("slower", "slow down", "decrease")):
            return _pack("window_layout", {"action": "speed_down"}, "YouTube speed down")
    return None


def match_system_reflex(
    raw_text: str,
    last_app: str = "",
    installed_apps: dict | None = None,
    active_window: str = "",
) -> list[dict] | None:
    cleaned = normalize_reflex_text(raw_text)
    if not cleaned:
        return None

    learned_sc = load_learned_overrides().get("shortcuts", {}).get(cleaned)
    if learned_sc and learned_sc.get("skill"):
        return _pack(learned_sc["skill"], dict(learned_sc.get("args") or {}), f"Learned shortcut '{cleaned}'")

    # Resolve short follow-ups ('open it', 'close it') in 0.0s
    if last_app:
        if re.match(r"^(?:open|launch|start)\s+(?:it|that)$", cleaned):
            return _pack("app_control", {"action": "open", "app_name": last_app}, f"Open last app '{last_app}'")
        if re.match(r"^(?:close+|quit|exit|kill)\s+(?:it|that)$", cleaned):
            return _pack("app_control", {"action": "close", "app_name": last_app}, f"Close last app '{last_app}'")

    win_low = (active_window or "").lower()
    is_study_question = bool(_STUDY_QUESTION_RE.match(cleaned))

    # YouTube context bucket runs before multi-step 'and' guard so combined play+restart matches 1 slot
    if "youtube" in win_low and not is_study_question:
        yt_hit = _match_youtube_bucket(cleaned)
        if yt_hit:
            return yt_hit

    # Only defer to Intent Wall when 'and' joins a second action verb (not "oscillation and wave")
    if re.search(
        r"\bthen\b|\band\s+(?:also\s+)?(?:open|launch|start|close|quit|exit|kill|switch|go|search|find|"
        r"play|pause|mute|unmute|set|turn|toggle|maximize|minimize|snap|scroll|remind|remember|forget|send|type|click|tap)\b",
        cleaned,
    ):
        return None

    if not is_study_question and (_BROWSER_WIN_RE.search(win_low) or any(k in cleaned for k in ("tab", "zoom", "brave", "chrome", "edge", "firefox"))):
        br_hit = _match_browser_bucket(cleaned)
        if br_hit:
            return br_hit
    win_low = (active_window or "").lower()
    if re.match(r"^(?:play\s+(?:the\s+)?)?(?:previous|prev|last)\s+video$", cleaned):
        if any(b in win_low for b in ("youtube", "brave", "chrome", "edge", "firefox")):
            return _pack("browser_tab_control", {"action": "go_back"}, "Previous YouTube video (Back)")
        return _pack("audio_control", {"action": "prev_track"}, "Previous video")
    if re.match(r"^(?:play\s+(?:the\s+)?)?next\s+video$", cleaned):
        if "youtube" in win_low:
            return _pack("window_layout", {"action": "next_video"}, "Next YouTube video (Shift+N)")
        return _pack("audio_control", {"action": "next_track"}, "Next video")

    for pattern, handler in COMPILED_RULES:
        m = pattern.match(cleaned)
        if m:
            res = handler(m)
            if res:
                return res

    # Context-aware YouTube search when the active tab is already YouTube
    if "youtube" in win_low and not _NON_YT_SEARCH_RE.search(cleaned):
        m_yt = re.match(r"^(?:search\s+for|search)\s+(.+)$", cleaned)
        if m_yt:
            q, browser = _clean_search_query(m_yt.group(1))
            if q and not _FACTUAL_Q_PREFIX_RE.match(q):
                args = {"query": q}
                if browser:
                    args["browser"] = browser
                return _pack("youtube_search", args, f"In-tab YouTube search '{q}'")

    # Dynamic installed-app lookup (covers Android Studio & all indexed Windows apps in 0.0s)
    if installed_apps and find_installed_app and not re.search(r"\b(?:run|execute)\b", cleaned):
        m_open = re.match(r"^(?:open|launch|start|switch\s+to)\s+(?:the\s+|my\s+)?(.+?)(?:\s+app|\s+application)?$", cleaned)
        if m_open:
            cand = m_open.group(1).strip(" \"'")
            if cand not in AMBIGUOUS_HARDWARE_WORDS:
                found = find_installed_app(cand, installed_apps)
                if found:
                    return _pack("app_control", {"action": "open", "app_name": found["name"]}, f"Open installed app '{found['name']}'")

        m_close = re.match(r"^(?:close|quit|exit|kill)\s+(?:the\s+|my\s+)?(.+?)(?:\s+app|\s+application)?$", cleaned)
        if m_close:
            cand = m_close.group(1).strip(" \"'")
            if cand not in AMBIGUOUS_HARDWARE_WORDS:
                found = find_installed_app(cand, installed_apps)
                if found:
                    return _pack("app_control", {"action": "close", "app_name": found["name"]}, f"Close installed app '{found['name']}'")

    return None


if __name__ == "__main__":
    assert match_system_reflex("open north pad")[0]["args"] == {"action": "open", "app_name": "notepad"}
    assert match_system_reflex("close notepad, wait no, open brave instead")[0]["args"] == {"action": "open", "app_name": "brave"}
    assert match_system_reflex("close notepad... wait")[0]["skill"] == "cancel_action"
    assert match_system_reflex("close all tabs except youtube")[0]["args"] == {"action": "close_other_tabs", "target": "youtube"}
    assert match_system_reflex("search Anupam Roy songs on YouTube")[0]["args"] == {"query": "anupam roy songs"}
    assert match_system_reflex("Searching YouTube for Oscillation and Wave")[0]["args"] == {"query": "oscillation and wave"}
    assert match_system_reflex("search for Boba Tunnel", active_window="YouTube - Brave")[0]["skill"] == "youtube_search"
    assert match_system_reflex("search for files called physics", active_window="YouTube - Brave") is None
    assert match_system_reflex("Okay, okay, can you please maximize it?")[0]["args"] == {"action": "maximize"}
    assert match_system_reflex("maximize the video playing")[0]["args"] == {"action": "fullscreen"}
    assert match_system_reflex("Hello, please play the previous video.", active_window="String Waves - YouTube - Brave")[0]["args"] == {"action": "go_back"}
    assert match_system_reflex("play Boba Tunnel on Spotify") is None
    assert match_system_reflex("turn on bluetooth")[0]["skill"] == "radio_control"
    assert match_system_reflex("open bluetooth") is None
    assert match_system_reflex("switch to dark mode")[0]["args"] == {"action": "dark_mode"}
    assert match_system_reflex("set volume to 40%")[0]["args"] == {"action": "set_volume", "value": 40}
    assert match_system_reflex("undo that")[0]["skill"] == "undo_action"
    assert match_system_reflex("open spotify and play boba tunnel") is None
    assert match_system_reflex("close it", last_app="notepad")[0]["args"] == {"action": "close", "app_name": "notepad"}
    assert normalize_spoken_goal("is water actually polar") == "is water actually polar"
    print("✅ Unified reflex_router.py self-check passed!")
