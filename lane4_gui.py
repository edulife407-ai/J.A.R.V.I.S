# lane4_gui.py
"""
LANE 4 — LOCAL GUI EYES (UIA + CPU OCR) + OPTIC NERVE VISION FALLBACK + DIRECT SHORTCUTS.
Uses local UIA (prioritizing popups, bottom chat composers, and center content) + 32-item
goal filtering first; polls UIA readiness/changes, logs [PAGE CHANGED] so Spark stops cleanly
after navigation, yields to active touchpad movement, restores cursor, and loads playbooks/gui.md.
"""
import os
import io
import re
import json
import time
import base64
import ctypes
import threading
import webbrowser
from ctypes import wintypes
from urllib.parse import urlencode

import requests
from pynput import keyboard as kb
from pynput.mouse import Button, Controller as MouseController

try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=False)
except Exception:
    pass

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

try:
    import uiautomation as auto
    auto.SetGlobalSearchTimeout(0.15)
    HAS_UIA = True
except Exception:
    HAS_UIA = False

OLLAMA_BASE = "http://127.0.0.1:11434"
DEFAULT_MODEL = "SparkLLM/Spark-X2.6-4B:q4_k_m"
NUM_CTX = 3584  # Match jarvis.py & intent_wall.py so Ollama keeps KV cache hot

OPTIC_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
]

user32 = ctypes.windll.user32
mouse = MouseController()
kbd = kb.Controller()

# =====================================================================
# 1. GLOBAL PANIC KILL SWITCH (DOUBLE-TAP ESC)
# =====================================================================
ABORT_EVENT = threading.Event()
_PANIC_LISTENER = None
_LAST_ESC_TS = 0.0

DANGEROUS_LABEL_RE = re.compile(
    r"\b(?:place\s+(?:your\s+)?order|buy\s+now|pay\s+now|proceed\s+to\s+(?:buy|checkout|pay)|"
    r"complete\s+(?:order|payment)|delete\s+address|remove\s+account|confirm\s+payment)\b",
    flags=re.I,
)
ERROR_DIALOG_RE = re.compile(
    r"\b(?:please\s+specify|at\s+least\s+one\s+recipient|enter\s+a\s+valid|is\s+required|"
    r"couldn'?t\s+send|failed\s+to\s+send|message\s+not\s+sent)\b",
    flags=re.I,
)
EMAIL_ONLY_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
OPENER_BTN_RE = re.compile(r"^(?:compose|new\s+message|new\s+email|new\s+chat)$", flags=re.I)
BROWSER_TITLE_RE = re.compile(r"\b(?:brave|google chrome|microsoft edge|mozilla firefox)\b", flags=re.I)


class AbortedByUser(RuntimeError):
    """Raised immediately when the user double-taps Esc."""


def start_panic_listener() -> None:
    global _PANIC_LISTENER
    if _PANIC_LISTENER is not None and _PANIC_LISTENER.is_alive():
        return

    def _on_press(key):
        global _LAST_ESC_TS
        if key == kb.Key.esc:
            now = time.monotonic()
            if (now - _LAST_ESC_TS) <= 0.6 and not ABORT_EVENT.is_set():
                ABORT_EVENT.set()
                print("\n🛑 [LANE 4] PANIC STOP (Esc x2) — all GUI actions halted!")
            _LAST_ESC_TS = now

    _PANIC_LISTENER = kb.Listener(on_press=_on_press, daemon=True)
    _PANIC_LISTENER.start()


def reset_abort() -> None:
    ABORT_EVENT.clear()


def check_abort() -> None:
    if ABORT_EVENT.is_set():
        raise AbortedByUser("Stopped by Esc x2 panic switch.")


def is_dangerous_target(label: str) -> bool:
    return bool(DANGEROUS_LABEL_RE.search(label or ""))


# =====================================================================
# 2. LOCAL EYES — POPUP + COMPOSER + CENTER CONTENT + UIA + OCR
# =====================================================================
INTERACTIVE_TYPES = {
    "ButtonControl": "btn",
    "HyperlinkControl": "link",
    "EditControl": "input",
    "ComboBoxControl": "select",
    "CheckBoxControl": "check",
    "RadioButtonControl": "radio",
    "MenuItemControl": "menu",
    "TabItemControl": "tab",
    "ListItemControl": "item",
    "TreeItemControl": "item",
    "DataItemControl": "item",
}

EDITABLE_COMBO_RE = re.compile(
    r"\b(?:to|recipient|recipients|cc|bcc|email|search|address|people)\b",
    flags=re.I,
)

FILTER_STOP = {
    "the", "and", "for", "with", "into", "from", "then", "that", "this", "click",
    "open", "type", "press", "button", "song", "card", "box", "page", "its", "or",
    "if", "not", "in", "on", "to", "it", "is", "of", "at", "by", "as", "an", "my", "me",
}
CORE_ACTION_RE = re.compile(
    r"\b(?:send|compose|search|filter|play|pause|queue|more\s+options|ok|close|sign\s+in|next|continue|account|submit)\b",
    flags=re.I,
)

_OCR_ENGINE = None


def _get_ocr():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr import RapidOCR
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _clamp_rect(r, bounds: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    wl, wt, wr, wb = bounds
    l = max(wl, int(r.left))
    t = max(wt, int(r.top))
    ri = min(wr, int(r.right))
    b = min(wb, int(r.bottom))
    return l, t, max(l + 10, ri), max(t + 10, b)


def _zone_for_point(cx: int, cy: int, bounds: tuple[int, int, int, int]) -> str:
    wl, wt, wr, wb = bounds
    rx = (cx - wl) / max(1, wr - wl)
    ry = (cy - wt) / max(1, wb - wt)
    if ry > 0.84:
        return "B"
    if rx < 0.22:
        return "L"
    if rx > 0.76:
        return "R"
    return "C"


def get_window_title(hwnd: int) -> str:
    if not hwnd:
        return ""
    try:
        n = int(user32.GetWindowTextLengthW(hwnd))
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value.strip()
    except Exception:
        return ""


def get_active_window_rect() -> tuple[int, tuple[int, int, int, int]]:
    hwnd = int(user32.GetForegroundWindow() or 0)
    sw = int(user32.GetSystemMetrics(0))
    sh = int(user32.GetSystemMetrics(1))
    if not hwnd:
        return 0, (0, 0, sw, sh)
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return hwnd, (0, 0, sw, sh)
    l = max(0, int(rect.left))
    t = max(0, int(rect.top))
    r = min(sw, int(rect.right))
    b = min(sh, int(rect.bottom))
    return hwnd, (l, t, max(l + 10, r), max(t + 10, b))


def _collect_uia(
    start_ctrl,
    bounds: tuple[int, int, int, int],
    max_items: int,
    max_depth: int,
    timeout_sec: float,
    header_cap: int = 0,
    max_visited: int = 5000,
) -> list[dict]:
    wl, wt, wr, wb = bounds
    deadline = time.perf_counter() + timeout_sec
    found: list[dict] = []
    seen: set[tuple[str, int, int]] = set()
    visited = 0
    header_count = 0
    queue = [(start_ctrl, 0)]

    while queue and len(found) < max_items and visited < max_visited and time.perf_counter() < deadline:
        ctrl, depth = queue.pop(0)
        visited += 1
        if depth > max_depth:
            continue
        try:
            role = INTERACTIVE_TYPES.get(ctrl.ControlTypeName)
            if role:
                r = ctrl.BoundingRectangle
                if r and r.width() >= 6 and r.height() >= 6:
                    cx = int((r.left + r.right) / 2)
                    cy = int((r.top + r.bottom) / 2)
                    if wl <= cx <= wr and wt <= cy <= wb:
                        in_header = bool(header_cap) and (cy < wt + 150)
                        if not (in_header and role != "input" and header_count >= header_cap):
                            label = re.sub(r"\s+", " ", (ctrl.Name or "").strip())
                            if not label and role in ("input", "select"):
                                try:
                                    leg = ctrl.GetLegacyIAccessiblePattern()
                                    label = re.sub(r"\s+", " ", (leg.Name or leg.Description or "").strip())
                                except Exception:
                                    pass
                            if role == "select" and (not label or EDITABLE_COMBO_RE.search(label)):
                                role = "input"
                            if not label and role == "input":
                                label = "text input"
                            if role == "input":
                                try:
                                    vp = ctrl.GetValuePattern()
                                    val = re.sub(r"\s+", " ", (vp.Value or "").strip()) if vp else ""
                                    if val and val.lower() not in label.lower():
                                        label = f"{label[:40]} [val={val[:24]}]"
                                except Exception:
                                    pass
                            if len(label) >= 2 or role == "input":
                                key = (label.lower()[:32], cx // 16, cy // 16)
                                if key not in seen:
                                    seen.add(key)
                                    if in_header:
                                        header_count += 1
                                    found.append({"src": "uia", "role": role, "label": label[:70], "cx": cx, "cy": cy})
            if depth < max_depth:
                for ch in ctrl.GetChildren()[:60]:
                    queue.append((ch, depth + 1))
        except Exception:
            continue
    return found


def _scan_focused_popup(bounds: tuple[int, int, int, int]) -> list[dict]:
    """Scans active context menus, dropdowns, or modals (Gmail Compose, Spotify menu) before the main page."""
    wl, wt, wr, wb = bounds
    win_w = max(1, wr - wl)
    try:
        foc = auto.GetFocusedControl()
        if not foc:
            return []
        target = foc
        c = foc
        is_menu = False
        for _ in range(7):
            parent = c.GetParentControl()
            if not parent or parent.ControlTypeName == "DocumentControl":
                break
            ctype = parent.ControlTypeName
            r = parent.BoundingRectangle
            if ctype == "WindowControl" and r and r.width() >= int(win_w * 0.85):
                break
            if ctype in ("MenuControl", "WindowControl", "PaneControl", "GroupControl", "ListControl"):
                if r and r.width() >= 80 and r.height() >= 40:
                    target = parent
                    if ctype == "MenuControl":
                        is_menu = True
                        break
            c = parent
        tr = target.BoundingRectangle
        tbounds = _clamp_rect(tr, bounds) if (tr and tr.width() >= 40 and tr.height() >= 20) else bounds
        cap = 30 if is_menu else 22
        return _collect_uia(target, tbounds, max_items=cap, max_depth=12, timeout_sec=0.22, max_visited=1000)
    except Exception:
        return []


def _scan_bottom_composer(bounds: tuple[int, int, int, int]) -> list[dict]:
    """Grabs bottom chat input bars (Gemini, ChatGPT, WhatsApp) before long chat history fills the UIA cap."""
    wl, wt, wr, wb = bounds
    mx = (wl + wr) // 2
    for offset in (85, 140):
        py = wb - offset
        if py <= wt + 180:
            continue
        try:
            c = auto.ControlFromPoint(mx, py)
            target = None
            for _ in range(8):
                if not c or c.ControlTypeName == "DocumentControl":
                    break
                r = c.BoundingRectangle
                if r and r.width() >= 240 and 30 <= r.height() <= 300:
                    target = c
                c = c.GetParentControl()
            if target is not None:
                tr = target.BoundingRectangle
                tbounds = _clamp_rect(tr, bounds) if (tr and tr.width() >= 40 and tr.height() >= 20) else bounds
                items = _collect_uia(target, tbounds, max_items=12, max_depth=10, timeout_sec=0.18, max_visited=600)
                if any(it["role"] == "input" for it in items):
                    return items
        except Exception:
            continue
    return []


def _merge_unique(groups: list[list[dict]], max_items: int) -> list[dict]:
    out: list[dict] = []
    seen: set[tuple[str, int, int]] = set()
    for items in groups:
        for it in items:
            key = (it["label"].lower()[:32], it["cx"] // 16, it["cy"] // 16)
            if key not in seen:
                seen.add(key)
                out.append(it)
                if len(out) >= max_items:
                    return out
    return out


def _find_doc_and_center(bounds: tuple[int, int, int, int]):
    """Probes window center to grab both the main content pane (tracklists/results) and DocumentControl."""
    wl, wt, wr, wb = bounds
    mx, my = (wl + wr) // 2, (wt + wb) // 2
    doc, doc_bounds = None, bounds
    center, center_bounds = None, bounds

    for py in (my, min(wb - 80, wt + 280)):
        try:
            c = auto.ControlFromPoint(mx, py)
            for _ in range(22):
                if not c:
                    break
                ctype = c.ControlTypeName
                r = c.BoundingRectangle
                if center is None and ctype in ("PaneControl", "GroupControl", "ListControl", "TableControl", "DataGridControl", "CustomControl"):
                    if r and r.width() >= 380 and r.height() >= 220:
                        center, center_bounds = c, _clamp_rect(r, bounds)
                if ctype == "DocumentControl":
                    if r and r.width() >= 250 and r.height() >= 200:
                        doc, doc_bounds = c, _clamp_rect(r, bounds)
                        break
                c = c.GetParentControl()
            if doc is not None:
                break
        except Exception:
            continue
    return doc, doc_bounds, center, center_bounds


def scan_uia_elements(hwnd: int, bounds: tuple[int, int, int, int], max_items: int = 95) -> tuple[list[dict], tuple[int, int, int, int], bool]:
    """Returns (elements, content_bounds, is_browser). Prioritizes popups, bottom composers, and center content."""
    if not HAS_UIA or not hwnd:
        return [], bounds, False
    wl, wt, wr, wb = bounds
    try:
        with auto.UIAutomationInitializerInThread():
            root = auto.ControlFromHandle(hwnd)
            if not root:
                return [], bounds, False
            is_browser = bool(BROWSER_TITLE_RE.search(root.Name or ""))

            popup_items = _scan_focused_popup(bounds)
            bottom_items = _scan_bottom_composer(bounds)
            doc, doc_bounds, center, center_bounds = _find_doc_and_center(bounds)
            center_items = (
                _collect_uia(center, center_bounds, max_items=50, max_depth=22, timeout_sec=0.65, max_visited=2500)
                if center is not None
                else []
            )

            if doc is not None:
                page_items = _collect_uia(doc, doc_bounds, max_items=max_items, max_depth=28, timeout_sec=0.85, header_cap=15)
                return _merge_unique([popup_items, bottom_items, center_items, page_items], max_items), doc_bounds, True

            if is_browser:
                fallback_vp = (wl + 50, min(wb - 50, wt + 150), max(wl + 100, wr - 50), wb)
                return _merge_unique([popup_items, bottom_items, center_items], max_items), fallback_vp, True

            app_items = _collect_uia(root, bounds, max_items=max_items, max_depth=22, timeout_sec=0.9, header_cap=0)
            return _merge_unique([popup_items, bottom_items, center_items, app_items], max_items), bounds, False
    except Exception:
        return [], bounds, False


def scan_ocr_elements(bounds: tuple[int, int, int, int], max_items: int = 95, min_score: float = 0.55) -> list[dict]:
    import mss
    import numpy as np
    try:
        import cv2
        has_cv2 = True
    except Exception:
        cv2 = None
        has_cv2 = False

    wl, wt, wr, wb = bounds
    with mss.MSS() as sct:
        shot = sct.grab({"left": wl, "top": wt, "width": wr - wl, "height": wb - wt})
        img_bgr = np.asarray(shot)[:, :, :3].copy()

    scale = 1.0
    h, w = img_bgr.shape[:2]
    if has_cv2 and w > 1280:
        scale = 1280.0 / w
        img_bgr = cv2.resize(img_bgr, (1280, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)

    res = _get_ocr()(img_bgr, use_cls=False)
    if res is None or res.boxes is None or not res.txts:
        return []

    found: list[dict] = []
    scores = res.scores if res.scores is not None else [1.0] * len(res.txts)
    for box, txt, sc in zip(res.boxes, res.txts, scores):
        if float(sc) < min_score:
            continue
        label = re.sub(r"\s+", " ", str(txt or "").strip())
        if len(label) < 2:
            continue
        cx = wl + int((sum(p[0] for p in box) / 4) / scale)
        cy = wt + int((sum(p[1] for p in box) / 4) / scale)
        found.append({"src": "ocr", "role": "text", "label": label[:70], "cx": cx, "cy": cy})
        if len(found) >= max_items:
            break
    return found


def read_screen_elements(use_ocr: str = "auto", max_items: int = 95) -> tuple[list[dict], str, str]:
    """Returns (elements, mode, window_title) from the active webpage/app."""
    check_abort()
    hwnd, win_bounds = get_active_window_rect()
    win_title = get_window_title(hwnd)
    items, content_bounds, _ = scan_uia_elements(hwnd, win_bounds, max_items=max_items)
    needs_ocr = (use_ocr == "always") or (use_ocr == "auto" and len(items) < 8)

    if needs_ocr:
        ocr_items = scan_ocr_elements(content_bounds, max_items=max_items)
        existing = {(it["cx"] // 24, it["cy"] // 24) for it in items}
        for o in ocr_items:
            if (o["cx"] // 24, o["cy"] // 24) not in existing:
                items.append(o)
                if len(items) >= max_items:
                    break
        mode = "uia+ocr" if any(i["src"] == "uia" for i in items) else "ocr"
    else:
        mode = "uia"

    items.sort(key=lambda e: (e["cy"] // 20, e["cx"]))
    for idx, it in enumerate(items, start=1):
        it["id"] = idx
        it["zone"] = _zone_for_point(it["cx"], it["cy"], win_bounds)
    return items, mode, win_title


def _filter_for_spark(elements: list[dict], goal: str, max_send: int = 32) -> list[dict]:
    """Trims noisy 95-item UIA dumps down to the 32 most relevant elements for Spark 4B."""
    gl = (goal or "").lower()
    # Hide Spotify's bottom-bar "Queue" panel toggle when the goal is adding a song to queue
    if "queue" in gl and not re.search(r"\b(?:open|view|show|clear)\s+(?:the\s+)?queue\b", gl):
        elements = [e for e in elements if not (e.get("zone") == "B" and (e.get("label") or "").strip().lower() == "queue")]
    if len(elements) <= max_send:
        return elements
    tokens = [t for t in re.findall(r"[a-z0-9]{2,}", gl) if t not in FILTER_STOP]

    def _score(e: dict) -> int:
        lbl = (e.get("label") or "").lower()
        role, zone = e.get("role", ""), e.get("zone", "C")
        sc = 100 if (ERROR_DIALOG_RE.search(lbl) or role == "menu") else 0
        hits = sum(1 for t in tokens if t in lbl)
        if hits:
            sc += 75 + min(hits, 3) * 15
        if role == "input":
            sc += 60
        if CORE_ACTION_RE.search(lbl):
            sc += 40
        return sc + {"C": 15, "L": 8, "B": 4, "R": -25}.get(zone, 0)

    top = sorted(elements, key=_score, reverse=True)[:max_send]
    return sorted(top, key=lambda e: e["id"])


def _get_hwnd_exe(hwnd: int) -> str:
    if not hwnd:
        return ""
    try:
        from system_state import _get_exe_for_pid
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return _get_exe_for_pid(int(pid.value))
    except Exception:
        return ""


def wait_for_window_ready(
    title_substr: str = "",
    exe_name: str = "",
    label_hint: str = "",
    min_elements: int = 4,
    timeout: float = 10.0,
) -> bool:
    """Polls UIA until the target app/tab paints controls (replaces blind fixed sleeps)."""
    want_title = (title_substr or "").strip().lower()
    want_exe = (exe_name or "").strip().lower()
    want_label = (label_hint or "").strip().lower()
    deadline = time.perf_counter() + max(0.5, float(timeout))
    while time.perf_counter() < deadline:
        check_abort()
        hwnd, bounds = get_active_window_rect()
        if want_exe and _get_hwnd_exe(hwnd) != want_exe:
            time.sleep(0.20)
            continue
        title = get_window_title(hwnd)
        if want_title and want_title not in title.lower():
            time.sleep(0.20)
            continue
        els, _, _ = scan_uia_elements(hwnd, bounds, max_items=40)
        if want_label:
            if any(want_label in (e.get("label") or "").lower() for e in els):
                return True
        elif len(els) >= min_elements:
            return True
        time.sleep(0.22)
    return False


def _wait_for_ui_change(
    prev_title: str,
    prev_labels: set[str],
    max_wait: float = 2.2,
    include_shift: bool = False,
):
    """Returns the current window title (and optionally major UIA shift flag) after an action."""
    time.sleep(0.12)
    hwnd, _ = get_active_window_rect()
    title = get_window_title(hwnd)
    if not prev_labels:
        time.sleep(min(0.45, max(0.0, max_wait - 0.12)))
        out_title = get_window_title(get_active_window_rect()[0])
        return (out_title, False) if include_shift else out_title
    deadline = time.perf_counter() + max(0.12, max_wait - 0.12)
    ui_shifted = False
    while time.perf_counter() < deadline:
        check_abort()
        hwnd, bounds = get_active_window_rect()
        title = get_window_title(hwnd)
        if title != prev_title:
            time.sleep(0.12)
            return (title, ui_shifted) if include_shift else title
        els, _, _ = scan_uia_elements(hwnd, bounds, max_items=25)
        curr_labels = {e["label"][:24] for e in els}
        new_count = len(curr_labels - prev_labels)
        if new_count >= 3:
            ui_shifted = True
        if curr_labels and (new_count >= 3 or not curr_labels.issubset(prev_labels)):
            return (title, ui_shifted) if include_shift else title
        time.sleep(0.12)
    return (title, ui_shifted) if include_shift else title


# =====================================================================
# 3. OPTIC NERVE CLOUD VISION FALLBACK (REUSES .env GEMINI_API_KEY)
# =====================================================================
def _box2d_in_bounds(box_2d: list, bounds: tuple[int, int, int, int]) -> tuple[int, int] | None:
    if not isinstance(box_2d, list) or len(box_2d) != 4:
        return None
    wl, wt, wr, wb = bounds
    try:
        ymin, xmin, ymax, xmax = [float(v) for v in box_2d]
        cx = wl + int(((xmin + xmax) / 2.0) / 1000.0 * (wr - wl))
        cy = wt + int(((ymin + ymax) / 2.0) / 1000.0 * (wb - wt))
        if wl <= cx <= wr and wt <= cy <= wb:
            return cx, cy
    except Exception:
        pass
    return None


def optic_nerve_locate(target_desc: str, bounds: tuple[int, int, int, int]) -> tuple[int, int, str] | None:
    """Calls Gemini Vision on the active window screenshot to locate a UI target when UIA misses."""
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key or not target_desc:
        return None
    try:
        from idle_coach import is_cloud_provider_disabled, mark_cloud_provider_disabled
    except Exception:
        is_cloud_provider_disabled = lambda _p: False
        mark_cloud_provider_disabled = lambda _p, _r="": None
    if is_cloud_provider_disabled("gemini"):
        return None

    check_abort()
    wl, wt, wr, wb = bounds
    try:
        import mss
        from PIL import Image
        with mss.MSS() as sct:
            shot = sct.grab({"left": wl, "top": wt, "width": wr - wl, "height": wb - wt})
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        img.thumbnail((960, 540))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=68)
        b64_img = base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception as e:
        print(f"   ⚠️ [Optic Nerve] Screenshot failed: {e}")
        return None

    prompt = (
        f'Locate the exact UI element for: "{target_desc}".\n'
        "Prefer the main center content area; ignore right-hand recommended/Up Next sidebars unless explicitly requested.\n"
        "Return ONLY valid JSON with a 0-1000 [ymin, xmin, ymax, xmax] bounding box:\n"
        '{"found": true, "label": "short element name", "box_2d": [ymin, xmin, ymax, xmax]}\n'
        'If the target is NOT visible on screen, return {"found": false, "label": "", "box_2d": []}.'
    )
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": "image/jpeg", "data": b64_img}},
            ]
        }],
        "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
    }

    for model_name in OPTIC_GEMINI_MODELS:
        check_abort()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        try:
            t0 = time.perf_counter()
            res = requests.post(url, json=payload, timeout=8)
            check_abort()
            if res.status_code in (401, 403):
                mark_cloud_provider_disabled("gemini", f"HTTP {res.status_code}")
                break
            if res.status_code != 200:
                continue
            raw = res.json()["candidates"][0]["content"]["parts"][0]["text"]
            data = json.loads(raw.strip())
            ms = (time.perf_counter() - t0) * 1000.0
            if not data.get("found"):
                print(f"   👁️ [Optic Nerve | {model_name} | {ms:.0f}ms] Not visible: '{target_desc}'")
                return None
            xy = _box2d_in_bounds(data.get("box_2d"), bounds)
            if xy:
                lbl = str(data.get("label") or target_desc)[:60]
                zone = _zone_for_point(xy[0], xy[1], bounds)
                tlow = target_desc.lower()
                if zone == "R" and not re.search(r"\b(?:sidebar|right|up\s*next|recommended|panel)\b", tlow):
                    print(f"   👁️ [Optic Nerve | {model_name}] Ignored right-sidebar zone 'R' hit '{lbl}' @ {xy}")
                    return None
                if "queue" in tlow and zone == "B" and not re.search(r"\b(?:open|view|show|clear)\s+(?:the\s+)?queue\b", tlow):
                    print(f"   👁️ [Optic Nerve | {model_name}] Ignored bottom-bar Queue decoy hit '{lbl}' @ {xy}")
                    return None
                print(f"   👁️ [Optic Nerve | {model_name} | {ms:.0f}ms] Locked '{lbl}' @ {xy}")
                return xy[0], xy[1], lbl
        except AbortedByUser:
            raise
        except Exception:
            continue
    return None


# =====================================================================
# 4. SAFE HANDS PRIMITIVES (PANIC CHECK + TOUCHPAD YIELD + CURSOR RESTORE)
# =====================================================================
SPECIAL_KEYS = {
    "enter": kb.Key.enter,
    "return": kb.Key.enter,
    "tab": kb.Key.tab,
    "esc": kb.Key.esc,
    "escape": kb.Key.esc,
    "backspace": kb.Key.backspace,
    "delete": kb.Key.delete,
    "space": kb.Key.space,
    "up": kb.Key.up,
    "down": kb.Key.down,
    "left": kb.Key.left,
    "right": kb.Key.right,
    "ctrl": kb.Key.ctrl_l,
    "alt": kb.Key.alt_l,
    "shift": kb.Key.shift,
    "win": kb.Key.cmd,
}


def _wait_if_user_moving_mouse(max_wait: float = 2.5) -> None:
    """Pauses briefly if the user is actively moving the touchpad instead of fighting their hand."""
    deadline = time.perf_counter() + max_wait
    prev = mouse.position
    still_since = time.perf_counter()
    while time.perf_counter() < deadline:
        check_abort()
        time.sleep(0.08)
        curr = mouse.position
        if abs(curr[0] - prev[0]) > 4 or abs(curr[1] - prev[1]) > 4:
            prev = curr
            still_since = time.perf_counter()
        elif (time.perf_counter() - still_since) >= 0.25:
            return


def click_point(
    x: int,
    y: int,
    double: bool = False,
    button: str = "left",
    label: str = "",
    restore_cursor: bool = True,
) -> str:
    check_abort()
    if is_dangerous_target(label):
        return f"CONFIRMATION_REQUIRED: Refused to auto-click sensitive button '{label}'."
    _wait_if_user_moving_mouse()
    orig_pos = mouse.position
    btn = Button.right if str(button).lower() == "right" else Button.left
    mouse.position = (int(x), int(y))
    time.sleep(0.04)
    check_abort()
    mouse.click(btn, 2 if (double and btn == Button.left) else 1)
    time.sleep(0.12)
    if restore_cursor:
        try:
            mouse.position = orig_pos
        except Exception:
            pass
    verb = "Right-clicked" if btn == Button.right else ("Double-clicked" if double else "Clicked")
    return f"{verb} '{label or f'({x},{y})'}' at ({x}, {y})."


def type_text(text: str, clear_first: bool = False, submit: bool = False, submit_delay: float = 0.08) -> str:
    check_abort()
    if clear_first:
        press_hotkey("ctrl", "a")
        press_hotkey("backspace")
    parts = str(text).split("\n")
    for idx, part in enumerate(parts):
        if part:
            kbd.type(part)
        if idx < len(parts) - 1:
            press_hotkey("shift", "enter")
    if submit:
        time.sleep(submit_delay)
        press_hotkey("enter")
    preview = str(text).replace("\n", " ")[:40]
    return f"Typed '{preview}'{' + Enter' if submit else ''}."


def press_hotkey(*keys: str) -> str:
    check_abort()
    resolved = [SPECIAL_KEYS.get(k.lower(), k.lower()) for k in keys if k]
    if not resolved:
        return "ERROR: No keys provided."
    for k in resolved[:-1]:
        kbd.press(k)
    time.sleep(0.02)
    kbd.press(resolved[-1])
    kbd.release(resolved[-1])
    time.sleep(0.02)
    for k in reversed(resolved[:-1]):
        kbd.release(k)
    return f"Pressed {'+'.join(keys)}."


def scroll_screen(amount: int = -5) -> str:
    check_abort()
    mouse.scroll(0, int(amount))
    time.sleep(0.20)
    return f"Scrolled {'down' if amount < 0 else 'up'} ({abs(int(amount))})."


# =====================================================================
# 5. LOCAL SPARK 4B GUI ACTION LOOP (+ OPTIC NERVE FALLBACK)
# =====================================================================
LANE4_PROMPT = """You are J.A.R.V.I.S. Lane 4 (local Windows GUI controller).
Pick the SINGLE next action to achieve the user's goal using ONLY the numbered elements on screen.
Each element shows (role|zone): L=left sidebar, C=center main view, R=right panel, B=bottom bar.

Return ONLY valid JSON using one of these shapes:
{"action":"click","id":12,"double":false,"reason":"why"}
{"action":"right_click","id":12,"reason":"why"}
{"action":"type","id":12,"text":"query","submit":true,"reason":"why"}
{"action":"vision","target":"exact visual item to find","op":"click","text":"","submit":false,"reason":"why"}
{"action":"scroll","direction":"down","amount":5,"reason":"why"}
{"action":"hotkey","keys":["ctrl","f"],"reason":"why"}
{"action":"wait","seconds":1.5,"reason":"why"}
{"action":"done","message":"short summary of completed goal"}
{"action":"ask","message":"what needs user input or confirmation"}

RULES:
- Complete EVERY part of the requested goal in order, and NEVER take unrequested bonus actions.
- If PREVIOUS ACTIONS shows [PAGE CHANGED -> ...] after clicking a requested video/link/button and no further part of the goal remains, return "done" IMMEDIATELY — NEVER click a second video or search again.
- Prefer C (center main view) for songs, search results, emails, and buttons; use L for navigation; use B for player Play/Pause or chat prompt boxes; IGNORE R (right sidebar) unless explicitly asked.
- If the exact target button, icon, song row, or context-menu item is NOT clearly listed in VISIBLE ELEMENTS, use "vision" (op: "click", "right_click", or "type") so Optic Nerve finds it visually — NEVER click an unrelated song or button.
- Before returning "done", check VISIBLE ELEMENTS for any error/warning dialog (e.g., "Error", "Please specify", "at least one recipient", "required"). If an error dialog is open, click OK/Close and fix the missing field — NEVER return "done" on an error.
- Use "type" ONLY on (input) boxes — NEVER on (select) dropdowns, (item) rows, or buttons. Use "submit": false for email Subject/Body or live playlist filters; use "submit": true for search bars, recipient fields, or chat prompts (e.g. Gemini).
- To send an email or submit a form, use "click" on the Send/Submit button (NEVER return action "submit").
- In Spotify: click "Liked Songs" in L ONCE — once clicked in PREVIOUS ACTIONS, never click it again. First filter inside the playlist using "Search in playlist" in C or hotkey ["ctrl","f"]; if the song isn't found in the playlist, search it globally in "What do you want to play?" (submit: true).
- Spotify play & queue: to play/pause, single-click the song's "Play ..." / "Pause" button or song card in C. To add a song to queue, ALWAYS search/find that song FIRST, then click "More options for ..." (or right_click the song row in C) and click "Add to queue" — NEVER click the bottom-bar "Queue" button in B to add a song.
- Login & safety: if a sign-in page shows multiple accounts ("Choose an account"), return "ask" listing the visible accounts so the user can pick; if a password/OTP/2FA is required, return "ask". NEVER click Place Order, Buy Now, Pay Now, or Proceed to Buy — return "ask".
- Stay inside the current website/app; never click the exact same element repeatedly, and never return "wait" twice in a row."""


def _safe_int(val, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _detect_model() -> str:
    try:
        r = requests.get(f"{OLLAMA_BASE}/api/tags", timeout=3)
        models = [m.get("name", "") for m in r.json().get("models", []) if m.get("name")]
        for cand in ("sparkllm/spark-x2.6-4b:q4_k_m", "spark-x2.6", "spark-x2.5", "spark"):
            hit = next((m for m in models if cand in m.lower()), None)
            if hit:
                return hit
        if models:
            return models[0]
    except Exception:
        pass
    return DEFAULT_MODEL


GROQ_GUI_MODEL = "llama-3.3-70b-versatile"
_LANE4_GROQ_COOLDOWN_UNTIL = 0.0


def _ask_spark_gui(goal: str, win_title: str, elements: list[dict], history: list[str], model: str) -> dict:
    global _LANE4_GROQ_COOLDOWN_UNTIL
    try:
        from idle_coach import load_playbook, is_cloud_provider_disabled, mark_cloud_provider_disabled
        pb = load_playbook("gui")
    except Exception:
        pb = ""
        is_cloud_provider_disabled = lambda _p: False
        mark_cloud_provider_disabled = lambda _p, _r="": None

    sys_prompt = f"{LANE4_PROMPT}\n\n{pb}" if pb else LANE4_PROMPT
    shown = _filter_for_spark(elements, goal, max_send=32)
    screen_lines = "\n".join(f"[{e['id']}] ({e['role']}|{e.get('zone', 'C')}) {e['label']}" for e in shown)
    hist_txt = "\n".join(history[-12:]) if history else "(none yet)"
    user_msg = (
        f"GOAL: {goal}\n"
        f"WINDOW: {win_title or '(unknown)'}\n\n"
        f"PREVIOUS ACTIONS:\n{hist_txt}\n\n"
        f"VISIBLE ELEMENTS:\n{screen_lines}"
    )

    groq_key = (os.getenv("GROQ_API_KEY") or "").strip()
    if groq_key and not is_cloud_provider_disabled("groq") and time.monotonic() >= _LANE4_GROQ_COOLDOWN_UNTIL:
        try:
            g_res = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                json={
                    "model": GROQ_GUI_MODEL,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_msg},
                    ],
                    "temperature": 0.0,
                    "max_tokens": 180,
                    "response_format": {"type": "json_object"},
                },
                timeout=4.5,
            )
            if g_res.status_code in (401, 403):
                mark_cloud_provider_disabled("groq", f"HTTP {g_res.status_code}")
                print(f"   ⚠️  [LANE 4] Groq auth error (HTTP {g_res.status_code}) — falling back to local Spark.")
            elif g_res.status_code == 429:
                _LANE4_GROQ_COOLDOWN_UNTIL = time.monotonic() + 900.0
                print("   ⚠️  [LANE 4] Groq rate-limited (HTTP 429) — cooling down 15m, falling back to local Spark.")
            elif g_res.status_code == 200:
                g_raw = ((g_res.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                gs, ge = g_raw.find("{"), g_raw.rfind("}")
                if gs != -1 and ge > gs:
                    parsed = json.loads(g_raw[gs:ge + 1])
                    if isinstance(parsed, dict) and parsed.get("action"):
                        parsed["_engine"] = "groq"
                        return parsed
        except Exception as e:
            print(f"   ⚠️  [LANE 4] Groq fallback to Spark ({e}).")

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_msg},
        ],
        "stream": False,
        "format": "json",
        "think": False,
        "keep_alive": -1,
        "options": {"temperature": 0.1, "num_ctx": NUM_CTX, "num_predict": 160},
    }
    res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=(5, 45))
    if res.status_code == 400 and "think" in res.text.lower():
        payload["think"] = "none"
        res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=(5, 45))
        if res.status_code == 400:
            payload.pop("think", None)
            res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=(5, 45))
    res.raise_for_status()
    raw = re.sub(r"<think>.*?</think>", "", (res.json().get("message") or {}).get("content") or "", flags=re.S).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"Non-JSON response: {raw[:120]}")
    out_obj = json.loads(raw[start:end + 1])
    if isinstance(out_obj, dict):
        out_obj["_engine"] = "spark"
    return out_obj


def run_lane4_task(goal: str, max_steps: int = 8, model: str | None = None, use_ocr: str = "auto") -> str:
    """Runs the local GUI perceive -> Groq/Spark decide -> act loop with Optic Nerve vision fallback."""
    start_panic_listener()
    reset_abort()
    mdl = model or _detect_model()
    is_oneshot_goal = not bool(re.search(r"\b(?:and|then|replay|beginning|queue|send)\b", goal or "", flags=re.I))
    nav_done = False
    history: list[str] = []
    opened_modals: set[str] = set()
    typed_already: set[tuple[str, str]] = set()
    click_counts: dict[tuple[str, int, int], int] = {}
    consecutive_waits = 0
    last_click_key: tuple[str, int, int] | None = None
    consecutive_blocks = 0
    vision_calls = 0

    def _record(step_num: int, msg: str) -> None:
        line = f"Step {step_num}: {msg}"
        print(f"   ↳ {msg}")
        history.append(line)

    try:
        for step in range(1, max_steps + 1):
            check_abort()
            t0 = time.perf_counter()
            elements, mode, win_title = read_screen_elements(use_ocr=use_ocr, max_items=95)
            if not elements:
                return "ERROR: Could not read any elements from the active window."

            by_id = {e["id"]: e for e in elements}
            prev_uia_labels = {e["label"][:24] for e in elements if e.get("src") == "uia"}
            decision = _ask_spark_gui(goal, win_title, elements, history, mdl)
            check_abort()
            engine_tag = str(decision.pop("_engine", "spark") or "spark")
            act = str(decision.get("action") or "").strip().lower()
            if act in ("submit", "press", "tap") and decision.get("id") is not None:
                act = "click"
            elif act in ("double", "double_click", "dblclick") and decision.get("id") is not None:
                act = "click"
                decision["double"] = True
            elif act in ("context_click", "rclick") and decision.get("id") is not None:
                act = "right_click"

            reason = str(decision.get("reason") or "").strip()
            ms = (time.perf_counter() - t0) * 1000.0
            print(f"🤖 [LANE 4 | Step {step} | {mode} | {engine_tag} | {ms:.0f}ms] {act}: {reason or decision.get('message', '')}")

            if act == "done":
                err_el = next((e for e in elements if ERROR_DIALOG_RE.search(e["label"])), None)
                if err_el:
                    _record(step, f"REFUSED 'done' — error visible on screen: '{err_el['label']}'. Click OK/Close and fix the missing field.")
                    continue
                return f"SUCCESS: {decision.get('message') or 'Task completed.'}"
            if act == "ask":
                return f"CONFIRMATION_REQUIRED: {decision.get('message') or 'Need your input to proceed.'}"

            if act == "wait":
                consecutive_waits += 1
                if consecutive_waits >= 2:
                    _record(step, f"page is already loaded (WINDOW='{win_title[:60]}'); do NOT wait again — act or return done.")
                    continue
                sec = min(2.5, max(0.5, float(decision.get("seconds") or 1.0)))
                time.sleep(sec)
                _record(step, f"waited {sec}s")
                continue

            consecutive_waits = 0

            if act == "vision":
                if is_oneshot_goal and nav_done:
                    _record(step, "Single-target navigation already succeeded ([PAGE CHANGED]) — do NOT call Vision; return 'done' NOW unless an error dialog is open.")
                    continue
                target_desc = str(decision.get("target") or "").strip()
                if not target_desc:
                    _record(step, "vision action missing 'target' description.")
                    continue
                if is_dangerous_target(target_desc):
                    return f"CONFIRMATION_REQUIRED: Refused vision click on sensitive target '{target_desc}'."
                if vision_calls >= 4:
                    _record(step, "Vision fallback cap (4) reached — use UIA elements, scroll, hotkey, or return ask.")
                    continue
                vision_calls += 1
                _, win_bounds = get_active_window_rect()
                hit = optic_nerve_locate(target_desc, win_bounds)
                if not hit:
                    _record(step, f"Optic Nerve could not see '{target_desc}' on screen — scroll, search/filter first, or return ask.")
                    continue
                vx, vy, vlabel = hit
                op = str(decision.get("op") or "click").strip().lower()
                last_click_key = None
                consecutive_blocks = 0
                if op == "type":
                    out_c = click_point(vx, vy, label=vlabel)
                    if out_c.startswith("CONFIRMATION_REQUIRED"):
                        return out_c
                    text_val = str(decision.get("text") or "")
                    is_email = bool(EMAIL_ONLY_RE.match(text_val.strip()))
                    submit = bool(decision.get("submit", True)) or is_email
                    clear_first = bool(decision.get("clear", not is_email))
                    out_t = type_text(text_val, clear_first=clear_first, submit=submit, submit_delay=0.25 if is_email else 0.08)
                    _record(step, f"[Vision] {out_t} into '{vlabel}'")
                    _wait_for_ui_change(win_title, prev_uia_labels, max_wait=1.6 if submit else 0.7)
                else:
                    btn = "right" if op in ("right_click", "rclick", "right") else "left"
                    dbl = op in ("double", "double_click") and btn == "left"
                    out = click_point(vx, vy, double=dbl, button=btn, label=vlabel)
                    if out.startswith("CONFIRMATION_REQUIRED"):
                        return out
                    new_title, ui_shifted = _wait_for_ui_change(win_title, prev_uia_labels, max_wait=2.2, include_shift=True)
                    if new_title and new_title != win_title:
                        nav = f" [PAGE CHANGED -> '{new_title[:65]}']"
                        if is_oneshot_goal:
                            nav_done = True
                            nav += " — single-target goal navigated; return 'done' immediately unless an error dialog is visible."
                    elif ui_shifted:
                        nav = f" [UI CHANGED -> '{(new_title or win_title)[:65]}']"
                    else:
                        nav = ""
                    _record(step, f"[Vision] {out}{nav}")
            elif act in ("click", "right_click"):
                el = by_id.get(_safe_int(decision.get("id")))
                if not el:
                    _record(step, f"invalid id {decision.get('id')}")
                    continue
                lbl_low = el["label"].split(" [val=")[0].strip().lower()
                if lbl_low in opened_modals:
                    _record(step, f"ALREADY opened '{el['label']}' — do NOT open a second draft; fill the open window or click Send.")
                    continue
                btn = "right" if (act == "right_click" or str(decision.get("button") or "").lower() == "right") else "left"
                dbl = bool(decision.get("double")) and btn == "left"
                ckey = (f"{btn}:{dbl}:{lbl_low[:30]}", el["cx"] // 24, el["cy"] // 24)
                if ckey == last_click_key or click_counts.get(ckey, 0) >= 2:
                    consecutive_blocks += 1
                    if consecutive_blocks >= 2:
                        return f"CONFIRMATION_REQUIRED: Stuck repeating clicks (last: '{el['label']}') — stopped to avoid looping."
                    _record(step, f"ALREADY clicked '{el['label']}' — do NOT click it again. Use 'vision' to locate the real target, Ctrl+F/scroll, or return ask/done.")
                    continue
                last_click_key = ckey
                click_counts[ckey] = click_counts.get(ckey, 0) + 1
                consecutive_blocks = 0
                out = click_point(el["cx"], el["cy"], double=dbl, button=btn, label=el["label"])
                if out.startswith("CONFIRMATION_REQUIRED"):
                    return out
                if OPENER_BTN_RE.match(lbl_low):
                    opened_modals.add(lbl_low)
                new_title, ui_shifted = _wait_for_ui_change(win_title, prev_uia_labels, max_wait=2.2, include_shift=True)
                if new_title and new_title != win_title:
                    nav = f" [PAGE CHANGED -> '{new_title[:65]}']"
                    if is_oneshot_goal:
                        nav_done = True
                        nav += " — single-target goal navigated; return 'done' immediately unless an error dialog is visible."
                elif ui_shifted:
                    nav = f" [UI CHANGED -> '{(new_title or win_title)[:65]}']"
                else:
                    nav = ""
                _record(step, f"{out}{nav}")
            elif act == "type":
                el = by_id.get(_safe_int(decision.get("id")))
                if not el or el["role"] not in ("input", "text"):
                    consecutive_blocks += 1
                    text_val = str(decision.get("text") or "")
                    if consecutive_blocks >= 2:
                        if text_val and vision_calls < 4:
                            vision_calls += 1
                            _, win_bounds = get_active_window_rect()
                            hit = optic_nerve_locate(f"text input box to type '{text_val[:30]}'", win_bounds)
                            if hit:
                                vx, vy, vlabel = hit
                                out_c = click_point(vx, vy, label=vlabel)
                                if out_c.startswith("CONFIRMATION_REQUIRED"):
                                    return out_c
                                is_email = bool(EMAIL_ONLY_RE.match(text_val.strip()))
                                submit = bool(decision.get("submit", True)) or is_email
                                out_t = type_text(text_val, clear_first=not is_email, submit=submit, submit_delay=0.25 if is_email else 0.08)
                                consecutive_blocks = 0
                                _record(step, f"[Auto-Vision] {out_t} into '{vlabel}'")
                                _wait_for_ui_change(win_title, prev_uia_labels, max_wait=1.6 if submit else 0.7)
                                continue
                        return f"CONFIRMATION_REQUIRED: Could not find an editable input box for '{text_val[:40]}'."
                    kind = el["role"] if el else "missing"
                    _record(
                        step,
                        f"REFUSED 'type' on ({kind}) '{el['label'] if el else decision.get('id')}' — only use 'type' on (input) boxes; use 'click' on dropdowns/buttons or 'vision' if the input isn't listed.",
                    )
                    continue
                text_val = str(decision.get("text") or "")
                tkey = (el["label"].split(" [val=")[0].strip().lower()[:30], text_val.strip().lower())
                if tkey in typed_already:
                    _record(step, f"ALREADY typed '{text_val[:30]}' into '{el['label']}' — move to the next field or click Send.")
                    continue
                last_click_key = None
                consecutive_blocks = 0
                out_c = click_point(el["cx"], el["cy"], label=el["label"])
                if out_c.startswith("CONFIRMATION_REQUIRED"):
                    return out_c
                is_email = bool(EMAIL_ONLY_RE.match(text_val.strip()))
                # Standalone email addresses need Enter to commit as a chip without Ctrl+A wiping prior chips
                submit = bool(decision.get("submit", True)) or is_email
                clear_first = bool(decision.get("clear", not is_email))
                out_t = type_text(text_val, clear_first=clear_first, submit=submit, submit_delay=0.25 if is_email else 0.08)
                typed_already.add(tkey)
                _record(step, f"{out_t} into '{el['label']}'")
                _wait_for_ui_change(win_title, prev_uia_labels, max_wait=1.6 if submit else 0.7)
            elif act == "scroll":
                last_click_key = None
                consecutive_blocks = 0
                amt = _safe_int(decision.get("amount"), 5) or 5
                amt = -abs(amt) if str(decision.get("direction") or "down").lower() == "down" else abs(amt)
                _record(step, scroll_screen(amt))
                _wait_for_ui_change(win_title, prev_uia_labels, max_wait=0.8)
            elif act == "hotkey":
                last_click_key = None
                consecutive_blocks = 0
                keys = decision.get("keys") or []
                _record(step, press_hotkey(*[str(k) for k in keys]))
                _wait_for_ui_change(win_title, prev_uia_labels, max_wait=0.8)
            else:
                _record(
                    step,
                    f"INVALID action '{act}' — use ONLY: click (with id), right_click (with id), type (with id), vision (with target), scroll, hotkey, wait, done, ask.",
                )

        return f"ERROR: Reached {max_steps} Lane 4 steps without finishing '{goal}'."
    except AbortedByUser:
        return "STOPPED: Halted by Esc x2 panic switch."
    except Exception as e:
        return f"ERROR: Lane 4 failed: {e}"


# =====================================================================
# 6. DIRECT SHORTCUTS (0-CLICK YOUTUBE, 1-CLICK PRE-FILLED GMAIL)
# =====================================================================
def open_youtube_search(query: str) -> str:
    q = (query or "").strip()
    if not q:
        return "ERROR: Empty YouTube query."
    webbrowser.open("https://www.youtube.com/results?" + urlencode({"search_query": q}))
    return f"SUCCESS: Opened YouTube search for '{q}'."


def open_gmail_compose(to: str, subject: str = "", body: str = "", auto_send: bool = True) -> str:
    url = "https://mail.google.com/mail/?" + urlencode(
        {"view": "cm", "fs": "1", "to": to.strip(), "su": subject, "body": body}
    )
    webbrowser.open(url)
    if not auto_send:
        return f"SUCCESS: Opened pre-filled Gmail draft to {to}."
    wait_for_window_ready(title_substr="gmail", label_hint="send", timeout=12.0)
    return run_lane4_task(f"Click the Send button to send the open email draft to {to}", max_steps=4)


# =====================================================================
# STANDALONE SELF-TEST
# =====================================================================
if __name__ == "__main__":
    import sys
    assert is_dangerous_target("Place your order") and not is_dangerous_target("Send")
    assert _zone_for_point(54, 262, (0, 0, 1920, 1080)) == "L"
    assert _zone_for_point(1645, 119, (0, 0, 1920, 1080)) == "R"
    assert _box2d_in_bounds([500, 500, 500, 500], (100, 100, 1100, 700)) == (600, 400)
    assert callable(_scan_bottom_composer) and callable(wait_for_window_ready) and callable(_wait_if_user_moving_mouse)
    assert "[PAGE CHANGED -> ...]" in LANE4_PROMPT
    _sample = [{"id": i, "role": "btn", "zone": "R", "label": f"Noise {i}"} for i in range(1, 50)]
    _sample.append({"id": 50, "role": "btn", "zone": "C", "label": "Play Boba Tunnel"})
    assert any(e["id"] == 50 for e in _filter_for_spark(_sample, "play Boba Tunnel", max_send=10))
    _q_els = [{"id": 1, "role": "btn", "zone": "B", "label": "Queue"}, {"id": 2, "role": "input", "zone": "C", "label": "Search"}]
    assert [e["id"] for e in _filter_for_spark(_q_els, "add Baundule Ghuri to queue")] == [2]

    if "--check" in sys.argv:
        print("✅ Updated lane4_gui.py self-check passed!")
        sys.exit(0)

    start_panic_listener()
    try:
        if "--run" in sys.argv:
            idx = sys.argv.index("--run")
            goal_txt = " ".join(sys.argv[idx + 1:]).strip() or "Search for casio f91w on Amazon"
            print(f"Switch to target window in 3s for goal: '{goal_txt}' (Esc x2 to stop)")
            for s in (3, 2, 1):
                check_abort()
                print(f"  {s}...")
                time.sleep(1)
            print("➡️ ", run_lane4_task(goal_txt))
        else:
            ocr_mode = "always" if "--ocr" in sys.argv else "auto"
            print("Switch to target window within 3 seconds... (double-tap Esc to test Panic Stop)")
            for s in (3, 2, 1):
                check_abort()
                print(f"  {s}...")
                time.sleep(1)
            t0 = time.perf_counter()
            elements, mode, title = read_screen_elements(use_ocr=ocr_mode, max_items=95)
            ms = (time.perf_counter() - t0) * 1000.0
            print(f"\n🪟 Window: {title}")
            print(f"👁️  Read {len(elements)} elements via [{mode}] in {ms:.0f} ms:")
            for e in elements[:35]:
                print(f"  [{e['id']:>2}] ({e['src']}:{e['role']}|{e['zone']:<1}) {e['label']}  @ ({e['cx']},{e['cy']})")
            if len(elements) > 35:
                print(f"  ... and {len(elements) - 35} more.")
    except AbortedByUser:
        print("✅ Panic Stop caught cleanly.")
