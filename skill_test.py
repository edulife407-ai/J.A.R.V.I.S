# skill_test.py
"""
ISOLATED SANDBOX HANDS — PIECE 2 (DYNAMIC INSTALLED APPS + TERMINAL RUNNER + ATOMIC TOOLS).
Uses system_state.py's live installed-app catalog so JARVIS can open/close any app on your PC.
"""
import os
import re
import json
import time
import base64
import shutil
import ctypes
import difflib
import winreg
import subprocess
from pynput.mouse import Controller as MouseController, Button

try:
    from system_state import find_installed_app
except Exception:
    find_installed_app = None

from file_ops_test import (
    open_folder,
    search_filesystem,
    search_file_content,
    read_file,
    write_file,
    list_folder,
    create_folder,
    copy_item,
    move_item,
    trash_item,
    check_disk_space,
)

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

try:
    import uiautomation as auto
    HAS_UIA = True
except Exception:
    HAS_UIA = False

mouse = MouseController()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_CONFIRM_FILE = os.path.join(BASE_DIR, "pending_confirmation_test.json")
CDP_PORT = 9222

# Win32 Virtual Keycodes & Flags
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

VK_TAB = 0x09
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_ESCAPE = 0x1B
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_SNAPSHOT = 0x2C
VK_LWIN = 0x5B
VK_F4 = 0x73
VK_F5 = 0x74

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3

EXTENDED_VKS = {VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_SNAPSHOT, VK_LWIN}

APP_LAUNCH_MAP = {
    "brave": f"brave --remote-debugging-port={CDP_PORT} --force-renderer-accessibility",
    "chrome": f"chrome --remote-debugging-port={CDP_PORT} --force-renderer-accessibility",
    "edge": f"msedge --remote-debugging-port={CDP_PORT} --force-renderer-accessibility",
    "firefox": "firefox",
    "terminal": "wt" if shutil.which("wt") else "powershell",
    "windows terminal": "wt" if shutil.which("wt") else "powershell",
    "notepad": "notepad",
    "calculator": "calc",
    "paint": "mspaint",
    "cmd": "cmd",
    "powershell": "powershell",
    "explorer": "explorer",
    "task manager": "taskmgr",
    "settings": "ms-settings:",
    "vscode": "code",
    "spotify": "spotify",
    "discord": "discord",
    "whatsapp": "whatsapp:",
    "vlc": "vlc",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
}

APP_CLOSE_MAP = {
    "brave": ["brave.exe"],
    "chrome": ["chrome.exe"],
    "edge": ["msedge.exe"],
    "firefox": ["firefox.exe"],
    "terminal": ["WindowsTerminal.exe", "powershell.exe", "cmd.exe"],
    "windows terminal": ["WindowsTerminal.exe"],
    "notepad": ["notepad.exe"],
    "calculator": ["CalculatorApp.exe", "calc.exe"],
    "paint": ["mspaint.exe"],
    "cmd": ["cmd.exe"],
    "powershell": ["powershell.exe", "WindowsTerminal.exe"],
    "vscode": ["Code.exe"],
    "spotify": ["Spotify.exe"],
    "discord": ["Discord.exe"],
    "whatsapp": ["WhatsApp.exe"],
    "vlc": ["vlc.exe"],
    "word": ["WINWORD.EXE"],
    "excel": ["EXCEL.EXE"],
    "powerpoint": ["POWERPNT.EXE"],
}

APP_WINDOW_KEYWORDS = {
    "brave": ["brave"],
    "chrome": ["google chrome", "chrome"],
    "edge": ["microsoft edge", "edge"],
    "firefox": ["mozilla firefox", "firefox"],
    "terminal": ["windows terminal", "powershell", "command prompt"],
    "windows terminal": ["windows terminal", "powershell"],
    "notepad": ["notepad"],
    "calculator": ["calculator"],
    "paint": ["paint"],
    "cmd": ["command prompt"],
    "powershell": ["powershell", "windows terminal"],
    "explorer": ["file explorer"],
    "task manager": ["task manager"],
    "settings": ["settings"],
    "vscode": ["visual studio code"],
    "spotify": ["spotify"],
    "discord": ["discord"],
    "whatsapp": ["whatsapp"],
    "vlc": ["vlc media player"],
    "word": ["word"],
    "excel": ["excel"],
    "powerpoint": ["powerpoint"],
}

TAB_ALIAS_EXPANSIONS = {
    "pw": ["pw", "physics wallah", "physicswallah", "pw.live", "lakshya", "arjuna", "yakeen", "batch"],
    "physics wallah": ["pw", "physics wallah", "physicswallah", "pw.live", "lakshya", "arjuna", "yakeen"],
    "yt": ["youtube", "youtu.be", "youtube.com"],
    "youtube": ["youtube", "youtu.be", "youtube.com"],
    "gpt": ["chatgpt", "openai", "new chat"],
    "chatgpt": ["chatgpt", "openai", "new chat"],
    "gemini": ["gemini", "google ai"],
    "claude": ["claude", "anthropic"],
    "insta": ["instagram"],
    "instagram": ["instagram"],
    "wa": ["whatsapp"],
    "whatsapp": ["whatsapp"],
    "gmail": ["gmail", "inbox", "mail.google"],
    "mail": ["gmail", "inbox", "mail.google", "outlook"],
    "gh": ["github"],
    "github": ["github"],
    "gfg": ["geeksforgeeks", "gfg"],
    "leetcode": ["leetcode"],
    "amz": ["amazon", "amazon.in"],
    "amazon": ["amazon", "amazon.in"],
    "fk": ["flipkart"],
    "flipkart": ["flipkart"],
    "spotify": ["spotify"],
    "docs": ["google docs", "docs.google"],
    "drive": ["google drive", "drive.google"],
}

SYSTEM_URI_MAP = {
    "settings": ("uri", "ms-settings:"),
    "wifi": ("uri", "ms-settings:network-wifi"),
    "network": ("uri", "ms-settings:network-status"),
    "bluetooth": ("uri", "ms-settings:bluetooth"),
    "display": ("uri", "ms-settings:display"),
    "sound": ("uri", "ms-settings:sound"),
    "battery": ("uri", "ms-settings:powersleep"),
    "power": ("uri", "ms-settings:powersleep"),
    "storage": ("uri", "ms-settings:storagesense"),
    "update": ("uri", "ms-settings:windowsupdate"),
    "apps": ("uri", "ms-settings:appsfeatures"),
    "startup": ("uri", "ms-settings:startupapps"),
    "microphone": ("uri", "ms-settings:privacy-microphone"),
    "privacy": ("uri", "ms-settings:privacy"),
    "personalization": ("uri", "ms-settings:personalization"),
    "notifications": ("uri", "ms-settings:notifications"),
    "about": ("uri", "ms-settings:about"),
    "explorer": ("cmd", "explorer"),
    "downloads": ("cmd", "explorer shell:Downloads"),
    "documents": ("cmd", "explorer shell:Personal"),
    "desktop": ("cmd", "explorer shell:Desktop"),
    "pictures": ("cmd", "explorer shell:My Pictures"),
    "videos": ("cmd", "explorer shell:My Video"),
    "music": ("cmd", "explorer shell:My Music"),
    "recycle_bin": ("cmd", "explorer shell:RecycleBinFolder"),
    "apps_folder": ("cmd", "explorer shell:AppsFolder"),
    "task_manager": ("cmd", "taskmgr"),
    "device_manager": ("cmd", "devmgmt.msc"),
    "disk_management": ("cmd", "diskmgmt.msc"),
    "services": ("cmd", "services.msc"),
    "control_panel": ("cmd", "control"),
    "snip": ("uri", "ms-screenclip:"),
}

# =====================================================================
# ATOMIC SINGLE-PURPOSE TOOL SCHEMAS FOR SPARK-X2.6-4B
# =====================================================================
SANDBOX_SPARK_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "app_control",
            "description": "Open, focus, or close ANY installed Windows app (e.g., Android Studio, Terminal, Brave, VS Code, Notepad) or open a website URL not already open.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["open", "close", "open_site"]},
                    "app_name": {"type": "string", "description": "App name like 'Android Studio', 'terminal', 'brave', 'notepad'."},
                    "url": {"type": "string", "description": "Website URL when action is 'open_site'."},
                    "browser": {"type": "string", "description": "Optional browser name like 'brave' or 'chrome'."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_terminal_command",
            "description": "Open a visible Windows Terminal window and run a shell command inside it (e.g., 'ollama ps', 'ipconfig', 'git status').",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Exact command to run in Windows Terminal."},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_tab_control",
            "description": "Switch, open, refresh, go back/forward, or close tabs inside an open browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "switch_tab", "new_tab", "next_tab", "prev_tab",
                            "close_tab", "close_prev_tab", "close_next_tab",
                            "close_other_tabs", "close_named_tab",
                            "go_back", "go_forward", "refresh",
                        ],
                    },
                    "target": {"type": "string", "description": "Tab keyword to switch to, close, or keep (for close_other_tabs)."},
                    "browser": {"type": "string", "description": "Optional browser name like 'brave' or 'chrome'."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "window_layout",
            "description": "Arrange windows or virtual desktops (minimize, maximize, restore, snap left/right, show desktop, switch/close window).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "minimize", "maximize", "restore", "snap_left", "snap_right",
                            "show_desktop", "close_window", "switch_window", "task_view",
                            "next_desktop", "prev_desktop", "new_desktop", "close_desktop",
                        ],
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "audio_control",
            "description": "Set exact speaker volume (0-100), nudge volume up/down, mute/unmute, or control media playback.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["set_volume", "volume_up", "volume_down", "mute", "unmute", "play_pause", "next_track", "prev_track"],
                    },
                    "value": {"type": "integer", "description": "Percentage (0-100) for set_volume, or step size."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "display_control",
            "description": "Change screen brightness percentage (0-100) or switch Windows between Dark Mode and Light Mode.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["set_brightness", "brightness_up", "brightness_down", "dark_mode", "light_mode"],
                    },
                    "value": {"type": "integer", "description": "Brightness percentage (0-100)."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "radio_control",
            "description": "Silently turn the laptop's Bluetooth or Wi-Fi radio directly on or off (without opening Settings).",
            "parameters": {
                "type": "object",
                "properties": {
                    "radio": {"type": "string", "enum": ["bluetooth", "wifi"]},
                    "state": {"type": "string", "enum": ["on", "off"]},
                },
                "required": ["radio", "state"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_settings",
            "description": "Visually open a Windows Settings page, user folder (downloads/documents), or admin console on screen.",
            "parameters": {
                "type": "object",
                "properties": {"target": {"type": "string", "enum": list(SYSTEM_URI_MAP.keys())}},
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "power_and_utility",
            "description": "Lock PC, turn screen off, sleep/restart/shutdown, take screenshots, open clipboard/quick settings, or run copy/paste/save shortcuts.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "lock", "screen_off", "sleep", "restart", "shutdown",
                            "screenshot", "save_screenshot", "clipboard_history", "quick_settings",
                            "copy", "paste", "cut", "select_all", "save", "find", "undo_typing", "redo_typing",
                        ],
                    },
                },
                "required": ["action"],
            },
        },
    },
]

SANDBOX_FILE_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_filesystem",
            "description": "Search C:, D:, and user folders for files or folders by keyword. ALWAYS call this first before copying, moving, listing, or trashing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filename or folder keyword to search for."},
                    "item_type": {"type": "string", "enum": ["file", "folder", "any"]},
                    "folder_hint": {"type": "string", "description": "Optional exact folder path to narrow search."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_folder",
            "description": "List the files and subfolders inside an exact folder path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "folder_path": {"type": "string", "description": "Exact Windows folder path."},
                },
                "required": ["folder_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_folder",
            "description": "Create a new folder at an exact Windows path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "folder_path": {"type": "string", "description": "Exact path of the new folder to create."},
                },
                "required": ["folder_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "copy_item",
            "description": "Copy an exact file or folder into an exact destination folder. Keep overwrite=false unless the user explicitly confirmed overwriting.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {"type": "string"},
                    "dest_folder": {"type": "string"},
                    "overwrite": {"type": "boolean"},
                },
                "required": ["source_path", "dest_folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move_item",
            "description": "Move an exact file or folder into an exact destination folder. Keep overwrite=false unless the user explicitly confirmed overwriting.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {"type": "string"},
                    "dest_folder": {"type": "string"},
                    "overwrite": {"type": "boolean"},
                },
                "required": ["source_path", "dest_folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "trash_item",
            "description": "Send a file or folder to the Windows Recycle Bin (recoverable). ONLY set confirmed=true AFTER the user explicitly confirms your warning.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {"type": "string"},
                    "confirmed": {"type": "boolean"},
                },
                "required": ["target_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_disk_space",
            "description": "Check live free and total disk space across C:, D:, and connected drives.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_file_content",
            "description": "Search INSIDE readable files (.txt, .md, .py, .json, .csv, .pdf) across drives when the user describes what a file is about instead of knowing its filename.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keyword or phrase likely written inside the file."},
                    "folder_hint": {"type": "string", "description": "Optional exact folder path to narrow the search."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the contents of a text, code, or PDF file in safe chunks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Exact Windows file path."},
                    "start_char": {"type": "integer", "description": "Optional character offset to continue reading a long file."},
                },
                "required": ["file_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create a new text/note/code file or append to an existing one. Keep overwrite=false unless the user explicitly confirmed overwriting.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Exact Windows file path to write."},
                    "content": {"type": "string", "description": "Text content to write."},
                    "mode": {"type": "string", "enum": ["create", "append"]},
                    "overwrite": {"type": "boolean"},
                },
                "required": ["file_path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_folder",
            "description": "Open an existing folder path in Windows File Explorer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "folder_path": {"type": "string", "description": "Exact existing folder path to open."},
                },
                "required": ["folder_path"],
            },
        },
    },
]


# =====================================================================
# WIN32 HARDWARE INPUT, WINDOW FOCUS & CONFIRMATION GATE
# =====================================================================
def _tap_vk(vk: int, extended: bool | None = None):
    user32 = ctypes.windll.user32
    is_ext = (vk in EXTENDED_VKS) if extended is None else extended
    down_flag = KEYEVENTF_EXTENDEDKEY if is_ext else 0
    user32.keybd_event(vk, 0, down_flag, 0)
    time.sleep(0.025)
    user32.keybd_event(vk, 0, down_flag | KEYEVENTF_KEYUP, 0)


def _send_key_combo(
    vk_main: int,
    ctrl: bool = False,
    shift: bool = False,
    alt: bool = False,
    win: bool = False,
    extended: bool | None = None,
):
    user32 = ctypes.windll.user32
    mods = []
    if ctrl:
        mods.append((VK_CONTROL, 0))
    if alt:
        mods.append((VK_MENU, 0))
    if shift:
        mods.append((VK_SHIFT, 0))
    if win:
        mods.append((VK_LWIN, KEYEVENTF_EXTENDEDKEY))

    is_ext = (vk_main in EXTENDED_VKS) if extended is None else extended
    main_flag = KEYEVENTF_EXTENDEDKEY if is_ext else 0

    for m_vk, m_flag in mods:
        user32.keybd_event(m_vk, 0, m_flag, 0)
    time.sleep(0.025)

    user32.keybd_event(vk_main, 0, main_flag, 0)
    time.sleep(0.03)
    user32.keybd_event(vk_main, 0, main_flag | KEYEVENTF_KEYUP, 0)

    time.sleep(0.02)
    for m_vk, m_flag in reversed(mods):
        user32.keybd_event(m_vk, 0, m_flag | KEYEVENTF_KEYUP, 0)


def _click_point(x: int, y: int, button=Button.left, settle: float = 0.16):
    mouse.position = (int(x), int(y))
    time.sleep(0.03)
    mouse.click(button, 1)
    if settle > 0:
        time.sleep(settle)


def _enum_visible_windows() -> list[tuple[int, str]]:
    results = []
    user32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd, _):
        try:
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value.strip()
                    if title and title not in ["Program Manager", "Microsoft Text Input Application"]:
                        results.append((hwnd, title))
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass
    return results


def _focus_hwnd(hwnd: int) -> bool:
    if not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)
        curr_fg = user32.GetForegroundWindow()
        if curr_fg == hwnd:
            return True
        fg_tid = user32.GetWindowThreadProcessId(curr_fg, None)
        tgt_tid = user32.GetWindowThreadProcessId(hwnd, None)
        if fg_tid and tgt_tid and fg_tid != tgt_tid:
            user32.AttachThreadInput(fg_tid, tgt_tid, True)
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
            user32.AttachThreadInput(fg_tid, tgt_tid, False)
        else:
            user32.SetForegroundWindow(hwnd)
        time.sleep(0.16)
        return True
    except Exception:
        return False


def _find_app_windows_from_snapshot(app: str, snapshot: dict | None, app_info: dict | None = None) -> list[dict]:
    if not snapshot:
        return []
    norm_app = re.sub(r"[\s_\-]+", " ", (app or "").lower()).strip()
    key = norm_app.replace(" ", "_")
    open_apps = snapshot.get("open_apps") or {}
    windows = snapshot.get("windows") or []

    if key in open_apps:
        hwnd_set = set(open_apps[key].get("hwnds") or [])
        return [w for w in windows if w["hwnd"] in hwnd_set]

    # Match using discovered app_info (exe or exact display name)
    if app_info:
        exe = (app_info.get("exe") or "").lower()
        disp = (app_info.get("name") or "").lower()
        hits = [
            w for w in windows
            if ((exe and w["exe"] == exe) or (disp and disp in w["title"].lower()))
            and "sandbox_brain" not in w["title"].lower()
        ]
        if hits:
            return hits

    kws = APP_WINDOW_KEYWORDS.get(norm_app, [norm_app])
    return [
        w for w in windows
        if any(kw and (kw in w["title"].lower() or kw in w["exe"].lower()) for kw in kws)
        and "sandbox_brain" not in w["title"].lower()
    ]


def _ensure_browser_foreground(snapshot: dict | None = None, preferred_browser: str = "") -> tuple[int, str, dict | None]:
    browsers = (snapshot or {}).get("browsers") or []
    if browsers:
        chosen = None
        if preferred_browser:
            pb = preferred_browser.lower()
            chosen = next((b for b in browsers if pb in b["browser"].lower()), None)
        if not chosen:
            chosen = next((b for b in browsers if b["state"] == "ACTIVE"), None)
        if not chosen:
            chosen = next((b for b in browsers if b["state"] == "OPEN"), None)
        if not chosen:
            chosen = browsers[0]

        _focus_hwnd(chosen["hwnd"])
        return chosen["hwnd"], chosen["window_title"], chosen

    browser_markers = ("brave", "google chrome", "chrome", "microsoft edge", "mozilla firefox", "firefox")
    for hwnd, title in _enum_visible_windows():
        if any(b in title.lower() for b in browser_markers):
            _focus_hwnd(hwnd)
            return hwnd, title, None
    return 0, "", None


def _save_test_confirmation(skill_payload: dict, prompt_msg: str) -> str:
    try:
        with open(TEST_CONFIRM_FILE, "w", encoding="utf-8") as f:
            json.dump({"payload": skill_payload, "timestamp": time.time(), "prompt": prompt_msg}, f, indent=2)
    except Exception:
        pass
    return f"CONFIRMATION_REQUIRED: {prompt_msg}"


def _pop_test_confirmation() -> dict | None:
    if not os.path.exists(TEST_CONFIRM_FILE):
        return None
    try:
        with open(TEST_CONFIRM_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        os.remove(TEST_CONFIRM_FILE)
        if time.time() - float(data.get("timestamp", 0)) < 180:
            return data.get("payload")
    except Exception:
        pass
    return None

def has_pending_confirmation() -> bool:
    if not os.path.exists(TEST_CONFIRM_FILE):
        return False
    try:
        with open(TEST_CONFIRM_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return (time.time() - float(data.get("timestamp", 0))) < 180
    except Exception:
        return False


# =====================================================================
# BROWSER TAB SCANNER & 4-STAGE FUZZY TAB MATCHER
# =====================================================================
def _scan_browser_tabs_uia(window_title: str) -> list[dict]:
    if not HAS_UIA:
        return []

    sw = max(800, int(ctypes.windll.user32.GetSystemMetrics(0)))
    clean_win = re.sub(
        r"\s*-\s*(?:google\s+chrome|brave|microsoft\s+edge|mozilla\s+firefox).*$",
        "",
        (window_title or "").lower(),
        flags=re.I,
    ).strip()

    tabs = []
    seen = set()

    try:
        with auto.UIAutomationInitializerInThread():
            tab_strip = None
            for px in [80, 180, 300, 440, 580]:
                if px >= sw - 180:
                    break
                ctrl = auto.ControlFromPoint(px, 18)
                curr = ctrl
                for _ in range(5):
                    if not curr:
                        break
                    if curr.ControlTypeName == "TabControl":
                        tab_strip = curr
                        break
                    if curr.ControlTypeName == "TabItemControl":
                        parent = curr.GetParentControl()
                        if parent:
                            tab_strip = parent
                            break
                    curr = curr.GetParentControl()
                if tab_strip:
                    break

            raw_items = []
            if tab_strip:
                for child in tab_strip.GetChildren():
                    if child.ControlTypeName == "TabItemControl":
                        raw_items.append(child)
                    else:
                        for sub in child.GetChildren():
                            if sub.ControlTypeName == "TabItemControl":
                                raw_items.append(sub)
            else:
                for px in range(60, sw - 180, 32):
                    c = auto.ControlFromPoint(px, 16)
                    while c and c.ControlTypeName != "TabItemControl":
                        c = c.GetParentControl()
                    if c and c.ControlTypeName == "TabItemControl":
                        raw_items.append(c)

            for tc in raw_items:
                try:
                    r = tc.BoundingRectangle
                    if r.width() < 18 or r.top > 65:
                        continue
                    key = (int(r.left) // 10, int(r.right) // 10)
                    if key in seen:
                        continue
                    seen.add(key)

                    t_name = (tc.Name or "").strip()
                    if not t_name:
                        continue
                    cx = int((r.left + r.right) / 2)
                    cy = int((r.top + r.bottom) / 2)

                    is_act = False
                    try:
                        sel = tc.GetSelectionItemPattern()
                        if sel and sel.IsSelected:
                            is_act = True
                    except Exception:
                        pass
                    if not is_act:
                        try:
                            leg = tc.GetLegacyIAccessiblePattern()
                            if leg and (int(leg.State) & 0x2):
                                is_act = True
                        except Exception:
                            pass
                    if not is_act and clean_win:
                        t_low = t_name.lower()
                        if clean_win[:16] in t_low or t_low[:16] in clean_win:
                            is_act = True

                    tabs.append({
                        "title": t_name,
                        "url": "",
                        "cx": cx,
                        "cy": cy,
                        "is_active": is_act,
                    })
                except Exception:
                    continue
    except Exception:
        pass

    tabs.sort(key=lambda t: t["cx"])
    for idx, t in enumerate(tabs):
        t["index"] = idx
    return tabs


def _score_tab_match(query: str, tab: dict) -> float:
    q = re.sub(r"\b(?:tab|the|my|page|website|open)\b", "", (query or "").lower()).strip(" .?!,;:'\"")
    if not q:
        return 0.0

    raw_title = re.sub(r"^\(\d+\)\s*", "", (tab.get("title") or "").lower()).strip()
    raw_url = (tab.get("url") or "").lower()
    haystack = f"{raw_title} {raw_url}".strip()
    if not haystack:
        return 0.0

    if q in raw_title or (raw_url and q in raw_url):
        return 0.96

    for term in TAB_ALIAS_EXPANSIONS.get(q, []):
        if term in haystack:
            return 0.93

    q_tokens = [tok for tok in re.split(r"\W+", q) if len(tok) >= 2]
    h_tokens = [tok for tok in re.split(r"\W+", haystack) if len(tok) >= 2]
    if q_tokens and h_tokens:
        hits = sum(1 for qt in q_tokens if any(qt in ht or ht in qt for ht in h_tokens))
        if hits == len(q_tokens):
            return 0.90
        if hits > 0:
            return 0.65 * (hits / len(q_tokens))

    best_ratio = difflib.SequenceMatcher(None, q, raw_title).ratio()
    words = raw_title.split()
    n_q = max(1, len(q.split()))
    for win_size in {n_q, n_q + 1}:
        for i in range(max(1, len(words) - win_size + 1)):
            chunk = " ".join(words[i : i + win_size])
            r = difflib.SequenceMatcher(None, q, chunk).ratio()
            if r > best_ratio:
                best_ratio = r

    return best_ratio


# =====================================================================
# TOOL 1: APP CONTROL (ANY INSTALLED APP VIA LIVE SYSTEM CATALOG!)
# =====================================================================
def _exec_app_control(args: dict, snapshot: dict | None = None) -> str:
    action = str(args.get("action", "open")).strip().lower()
    raw_app = str(args.get("app_name", "")).strip()
    app = re.sub(r"[\s_\-]+", " ", raw_app.lower()).strip()

    installed = (snapshot or {}).get("installed_apps") or {}
    app_info = find_installed_app(app, installed) if (find_installed_app and app) else None

    if action == "open_site":
        raw_url = str(args.get("url", "")).strip()
        if not raw_url:
         return "ERROR: open_site requires a valid website URL."
        if ("\\" in raw_url or "/" in raw_url) and not raw_url.startswith("http"):
         return f"ERROR: '{raw_url}' looks like a file/folder path, not a website URL. Use open_folder or file tools instead."
        url = raw_url if raw_url.startswith(("http://", "https://")) else "https://" + raw_url
        if "." not in url.split("://", 1)[-1].split("/", 1)[0]:
         return f"ERROR: '{raw_url}' is not a valid domain name."
        preferred_browser = str(args.get("browser", "")).strip().lower()
        site_key = app or re.sub(r"^https?://(?:www\.)?", "", url).split(".")[0].split("/")[0].lower()

        hwnd, win_title, browser_entry = _ensure_browser_foreground(snapshot, preferred_browser=preferred_browser)
        if preferred_browser and browser_entry and preferred_browser not in browser_entry["browser"].lower():
            hwnd = 0

        if hwnd and site_key:
            cached_tabs = [t for t in ((browser_entry or {}).get("tabs") or []) if t.get("cx") and t.get("cy")]
            for get_tabs in (lambda: cached_tabs, lambda: _scan_browser_tabs_uia(win_title)):
                tab_source = get_tabs()
                if not tab_source:
                    continue
                scored = [(_score_tab_match(site_key, t), t) for t in tab_source]
                scored.sort(key=lambda x: -x[0])
                if scored and scored[0][0] >= 0.55:
                    best = scored[0][1]
                    _click_point(best["cx"], best["cy"], Button.left, settle=0.2)
                    return f"Switched to existing '{best['title']}' tab."

        launch_cmd = APP_LAUNCH_MAP.get(preferred_browser, APP_LAUNCH_MAP["brave"])
        subprocess.Popen(f'start "" {launch_cmd} "{url}"', shell=True)
        return f"Opened {url}."

    if action == "open":
        matched_wins = _find_app_windows_from_snapshot(app, snapshot, app_info=app_info)
        if matched_wins:
            target_w = matched_wins[0]
            _focus_hwnd(target_w["hwnd"])
            verb = "Restored and focused" if target_w.get("is_minimized") else "Switched to"
            return f"{verb} '{target_w['title']}' ({target_w['exe']})."

        # 1) Fast path for built-in shortcuts (browsers with CDP flags, wt.exe, ms-settings)
        cmd = APP_LAUNCH_MAP.get(app)
        if cmd:
            if cmd.startswith("ms-") or cmd.endswith(":"):
                os.startfile(cmd)
            else:
                subprocess.Popen(f'start "" {cmd}', shell=True)
            return f"Launched '{app}'."

        # 2) Dynamic Windows Start Apps / Registry launch (Android Studio, Blender, RapidRAW, etc.)
        if app_info:
            if app_info.get("app_id"):
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_info['app_id']}"])
                return f"Launched '{app_info['name']}' from installed Windows apps."
            if app_info.get("launch"):
                subprocess.Popen(f'start "" {app_info["launch"]}', shell=True)
                return f"Launched '{app_info['name']}'."

        return f"ERROR: App '{raw_app or app}' was not found among installed Windows apps."

    if action == "close":
        matched_wins = _find_app_windows_from_snapshot(app, snapshot, app_info=app_info)
        if snapshot is not None and not matched_wins:
            display_name = app_info["name"] if app_info else (raw_app or app)
            return f"'{display_name}' is already closed."

        if matched_wins:
            for w in matched_wins:
                ctypes.windll.user32.PostMessageW(w["hwnd"], 0x0010, 0, 0)
            time.sleep(0.25)

            still_alive = [
                w for w in matched_wins
                if ctypes.windll.user32.IsWindow(w["hwnd"])
                and w["exe"] not in {"brave.exe", "chrome.exe", "msedge.exe", "firefox.exe", "explorer.exe", "applicationframehost.exe"}
            ]
            for w in still_alive:
                subprocess.run(f'taskkill /PID {w["pid"]} /F >nul 2>&1', shell=True)
            return f"Closed '{app_info['name'] if app_info else app}' ({len(matched_wins)} window(s))."

        for exe in APP_CLOSE_MAP.get(app, []):
            subprocess.run(f'taskkill /IM "{exe}" /F >nul 2>&1', shell=True)
        return f"Closed '{app}'."

    return f"Unknown app_control action '{action}'."


# =====================================================================
# TOOL 2: RUN COMMAND IN WINDOWS TERMINAL
# =====================================================================
DANGEROUS_CMD_PATTERN = re.compile(
    r"\b(?:rm|del|erase|rmdir|rd|remove-item|format|diskpart|shutdown|restart-computer|reg\s+delete|taskkill)\b",
    flags=re.I,
)


def _exec_run_terminal_command(args: dict, full_payload: dict) -> str:
    cmd = str(args.get("command", "")).strip()
    confirmed = bool(args.get("_confirmed", False))
    if not cmd:
        return "ERROR: No terminal command provided."

    if DANGEROUS_CMD_PATTERN.search(cmd) and not confirmed:
        return _save_test_confirmation(
            full_payload,
            f"Terminal command '{cmd}' looks destructive and requires confirmation.",
        )

    try:
        if shutil.which("wt"):
            subprocess.Popen(["wt.exe", "powershell.exe", "-NoExit", "-Command", cmd])
            return f"Opened Windows Terminal and ran: {cmd}"
        subprocess.Popen(
            ["powershell.exe", "-NoExit", "-Command", cmd],
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )
        return f"Opened PowerShell and ran: {cmd}"
    except Exception as e:
        return f"ERROR: Failed to launch terminal command '{cmd}': {e}"


# =====================================================================
# TOOL 3: WINDOW LAYOUT & VIRTUAL DESKTOPS
# =====================================================================
WINDOW_LAYOUT_ACTIONS = {
    "minimize", "maximize", "restore", "snap_left", "snap_right",
    "show_desktop", "close_window", "switch_window", "task_view",
    "next_desktop", "prev_desktop", "new_desktop", "close_desktop",
}


def _exec_window_layout(args: dict) -> str:
    action = str(args.get("action", "")).strip().lower()
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()

    if action == "minimize":
        if hwnd:
            user32.ShowWindow(hwnd, 6)
            return "Minimized active window."
        return "No active window."
    if action == "maximize":
        if hwnd:
            user32.ShowWindow(hwnd, 3)
            return "Maximized active window."
        return "No active window."
    if action == "restore":
        if hwnd:
            user32.ShowWindow(hwnd, 9)
            return "Restored active window."
        return "No active window."
    if action == "snap_left":
        _send_key_combo(VK_LEFT, win=True, extended=True)
        return "Snapped window left."
    if action == "snap_right":
        _send_key_combo(VK_RIGHT, win=True, extended=True)
        return "Snapped window right."
    if action == "show_desktop":
        _send_key_combo(ord("D"), win=True)
        return "Toggled Show Desktop."
    if action == "close_window":
        _send_key_combo(VK_F4, alt=True)
        return "Closed active window."
    if action == "switch_window":
        _send_key_combo(VK_TAB, alt=True)
        return "Switched window."
    if action == "task_view":
        _send_key_combo(VK_TAB, win=True)
        return "Opened Task View."
    if action == "next_desktop":
        _send_key_combo(VK_RIGHT, ctrl=True, win=True, extended=True)
        return "Next virtual desktop."
    if action == "prev_desktop":
        _send_key_combo(VK_LEFT, ctrl=True, win=True, extended=True)
        return "Previous virtual desktop."
    if action == "new_desktop":
        _send_key_combo(ord("D"), ctrl=True, win=True)
        return "Created new virtual desktop."
    if action == "close_desktop":
        _send_key_combo(VK_F4, ctrl=True, win=True)
        return "Closed virtual desktop."

    return f"Unknown window_layout action '{action}'."


# =====================================================================
# TOOL 4: BROWSER TAB CONTROL
# =====================================================================
def _exec_browser_tab_control(args: dict, snapshot: dict | None = None) -> str:
    action = str(args.get("action", "")).strip().lower()
    target = str(args.get("target", "")).strip()
    preferred_browser = str(args.get("browser", "")).strip().lower()

    b_hwnd, b_title, browser_entry = _ensure_browser_foreground(snapshot, preferred_browser=preferred_browser)
    if not b_hwnd:
        return "No open browser window detected."
    if preferred_browser and browser_entry and preferred_browser not in browser_entry["browser"].lower():
        return f"Browser '{preferred_browser}' is not currently open."

    if action == "next_tab":
        _send_key_combo(VK_TAB, ctrl=True)
        return "Switched to next tab."
    if action == "prev_tab":
        _send_key_combo(VK_TAB, ctrl=True, shift=True)
        return "Switched to previous tab."
    if action == "new_tab":
        _send_key_combo(ord("T"), ctrl=True)
        return "Opened new tab."
    if action == "go_back":
        _send_key_combo(VK_LEFT, alt=True, extended=True)
        return "Navigated back."
    if action == "go_forward":
        _send_key_combo(VK_RIGHT, alt=True, extended=True)
        return "Navigated forward."
    if action == "refresh":
        _tap_vk(VK_F5, extended=False)
        return "Refreshed page."
    if action == "close_tab":
        _tap_vk(VK_ESCAPE, extended=False)
        _send_key_combo(ord("W"), ctrl=True)
        return "Closed current tab."

    tabs = _scan_browser_tabs_uia(b_title)
    if not tabs and browser_entry:
        tabs = [t for t in (browser_entry.get("tabs") or []) if t.get("cx") and t.get("cy")]
    active_idx = next((t["index"] for t in tabs if t.get("is_active")), None)

    if action == "close_prev_tab":
        if tabs and active_idx is not None:
            if active_idx == 0:
                return "There is no previous tab to the left of the active tab."
            prev_t = tabs[active_idx - 1]
            _click_point(prev_t["cx"], prev_t["cy"], button=Button.middle, settle=0.18)
            return f"Closed previous tab '{prev_t['title']}'."
        _send_key_combo(VK_TAB, ctrl=True, shift=True)
        time.sleep(0.10)
        _send_key_combo(ord("W"), ctrl=True)
        return "Closed previous tab."

    if action == "close_next_tab":
        if tabs and active_idx is not None:
            if active_idx >= len(tabs) - 1:
                return "There is no next tab to the right of the active tab."
            next_t = tabs[active_idx + 1]
            _click_point(next_t["cx"], next_t["cy"], button=Button.middle, settle=0.18)
            return f"Closed next tab '{next_t['title']}'."
        _send_key_combo(VK_TAB, ctrl=True)
        time.sleep(0.10)
        _send_key_combo(ord("W"), ctrl=True)
        time.sleep(0.10)
        _send_key_combo(VK_TAB, ctrl=True, shift=True)
        return "Closed next tab."

    if action == "close_other_tabs":
        if not tabs:
            return "Could not read open tabs from browser tab bar."

        if target:
            scored = [(_score_tab_match(target, t), t) for t in tabs]
            best_score = max((s for s, _ in scored), default=0.0)
            if best_score < 0.55:
                avail = ", ".join(t["title"][:28] for t in tabs[:6])
                return f"Safety Abort: No open tab matched '{target}' (Open: {avail}). No tabs closed."

            keep_indices = {t["index"] for s, t in scored if s >= max(0.75, best_score - 0.08)}
            keep_names = [t["title"] for t in tabs if t["index"] in keep_indices]
            to_close = [t for t in tabs if t["index"] not in keep_indices]
            to_close.sort(key=lambda t: -t["cx"])
            for t in to_close:
                _click_point(t["cx"], t["cy"], button=Button.middle, settle=0.18)

            kept_tab = next(t for t in tabs if t["index"] in keep_indices)
            _click_point(kept_tab["cx"], kept_tab["cy"], button=Button.left, settle=0.15)
            return f"Closed {len(to_close)} tab(s); kept '{', '.join(keep_names)}'."

        if active_idx is None:
            return "Safety Abort: Could not verify which tab is currently active."
        keep_t = tabs[active_idx]
        to_close = [t for t in tabs if t["index"] != active_idx]
        to_close.sort(key=lambda t: -t["cx"])
        for t in to_close:
            _click_point(t["cx"], t["cy"], button=Button.middle, settle=0.18)
        return f"Closed {len(to_close)} other tab(s); kept active tab '{keep_t['title']}'."

    if action in ["close_named_tab", "switch_tab"]:
        if not tabs or not target:
            return f"Could not locate tab '{target}'."
        scored = [(_score_tab_match(target, t), t) for t in tabs]
        scored.sort(key=lambda x: -x[0])
        best_score, best_t = scored[0]
        if best_score < 0.55:
            return f"No open tab matched '{target}'."
        if action == "close_named_tab":
            _click_point(best_t["cx"], best_t["cy"], button=Button.middle, settle=0.18)
            return f"Closed tab '{best_t['title']}'."
        _click_point(best_t["cx"], best_t["cy"], button=Button.left, settle=0.18)
        return f"Switched to tab '{best_t['title']}'."

    return f"Unknown browser_tab_control action '{action}'."


# =====================================================================
# TOOL 5: AUDIO & MEDIA CONTROL
# =====================================================================
def _pycaw_set_volume(percent: int) -> str | None:
    com_inited = False
    try:
        try:
            import comtypes
            comtypes.CoInitialize()
            com_inited = True
        except Exception:
            pass
        from pycaw.pycaw import AudioUtilities
        device = AudioUtilities.GetSpeakers()
        level = max(0, min(100, int(percent)))
        if hasattr(device, "volume_percent"):
            device.volume_percent = level
            return f"Set volume to {level}%."
        device.EndpointVolume.SetMasterVolumeLevelScalar(level / 100.0, None)
        return f"Set volume to {level}%."
    except ImportError:
        return None
    except Exception as e:
        return f"pycaw error: {e}"
    finally:
        if com_inited:
            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass


def _pycaw_set_mute(mute_state: bool) -> str | None:
    com_inited = False
    try:
        try:
            import comtypes
            comtypes.CoInitialize()
            com_inited = True
        except Exception:
            pass
        from pycaw.pycaw import AudioUtilities
        AudioUtilities.GetSpeakers().EndpointVolume.SetMute(1 if mute_state else 0, None)
        return f"Master audio {'muted' if mute_state else 'unmuted'}."
    except Exception:
        return None
    finally:
        if com_inited:
            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass


def _exec_audio_control(args: dict) -> str:
    action = str(args.get("action", "")).strip().lower()
    value = args.get("value")

    if action == "volume_up":
        steps = max(1, min(20, int(value) // 2)) if isinstance(value, (int, float)) else 4
        for _ in range(steps):
            _tap_vk(VK_VOLUME_UP)
        return f"Increased volume by ~{steps * 2}%."
    if action == "volume_down":
        steps = max(1, min(20, int(value) // 2)) if isinstance(value, (int, float)) else 4
        for _ in range(steps):
            _tap_vk(VK_VOLUME_DOWN)
        return f"Decreased volume by ~{steps * 2}%."
    if action == "set_volume":
        if value is None:
            return "set_volume requires a percentage (0-100)."
        res = _pycaw_set_volume(int(value))
        return res if res is not None else "Exact volume requires pycaw (pip install pycaw)."
    if action == "mute":
        res = _pycaw_set_mute(True)
        if res is not None:
            return res
        _tap_vk(VK_VOLUME_MUTE)
        return "Toggled mute."
    if action == "unmute":
        res = _pycaw_set_mute(False)
        if res is not None:
            return res
        _tap_vk(VK_VOLUME_MUTE)
        return "Toggled unmute."
    if action == "next_track":
        _tap_vk(VK_MEDIA_NEXT_TRACK)
        return "Next media track."
    if action == "prev_track":
        _tap_vk(VK_MEDIA_PREV_TRACK)
        return "Previous media track."
    if action == "play_pause":
        _tap_vk(VK_MEDIA_PLAY_PAUSE)
        return "Toggled media playback."

    return f"Unknown audio_control action '{action}'."


# =====================================================================
# TOOL 6: DISPLAY & WINDOWS THEME CONTROL
# =====================================================================
def _set_windows_theme(dark: bool) -> str:
    val = 0 if dark else 1
    reg_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, val)
        winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, val)
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 1000, None)
    return f"Switched Windows theme to {'Dark' if dark else 'Light'} Mode."


def _exec_display_control(args: dict) -> str:
    action = str(args.get("action", "")).strip().lower()
    value = args.get("value")

    if action == "dark_mode":
        return _set_windows_theme(dark=True)
    if action == "light_mode":
        return _set_windows_theme(dark=False)

    if action in ["brightness_up", "brightness_down", "set_brightness"]:
        try:
            import screen_brightness_control as sbc
            if action == "set_brightness" and value is not None:
                lvl = max(0, min(100, int(value)))
                sbc.set_brightness(lvl)
                return f"Set screen brightness to {lvl}%."
            curr_list = sbc.get_brightness()
            curr = curr_list[0] if isinstance(curr_list, list) and curr_list else 50
            delta = int(value) if isinstance(value, (int, float)) else 15
            new_lvl = max(5, min(100, curr + delta if action == "brightness_up" else curr - delta))
            sbc.set_brightness(new_lvl)
            return f"Adjusted brightness from {curr}% to {new_lvl}%."
        except ImportError:
            return "Brightness requires screen-brightness-control (pip install screen-brightness-control)."
        except Exception as e:
            return f"Brightness error: {e}"

    return f"Unknown display_control action '{action}'."


# =====================================================================
# TOOL 7: RADIO CONTROL (BLUETOOTH & WI-FI — VERIFIED STATE)
# =====================================================================
def _set_windows_radio(radio_kind: str, desired_state: str) -> str:
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]
Function Await($WinRtTask, $ResultType) {{
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioState,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
$access = Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus])
if ($access -ne 'Allowed') {{ Write-Output "ACCESS_DENIED:$access"; exit 1 }}
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$target = $radios | Where-Object {{ $_.Kind -eq '{radio_kind}' }} | Select-Object -First 1
if (-not $target) {{ Write-Output "NO_RADIO_FOUND:{radio_kind}"; exit 1 }}
$res = Await ($target.SetStateAsync('{desired_state}')) ([Windows.Devices.Radios.RadioAccessStatus])
if ($res -ne 'Allowed') {{ Write-Output "SET_DENIED:$res"; exit 1 }}
Start-Sleep -Milliseconds 300
Write-Output "OK:{radio_kind}:$($target.State.ToString())"
"""
    encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if out.startswith("OK:"):
            actual_state = out.split(":")[-1]
            return f"{radio_kind} radio is now {actual_state}."
        if "NO_RADIO_FOUND" in out:
            return f"ERROR: No {radio_kind} radio found on this PC."
        if "DENIED" in out:
            return f"ERROR: Windows blocked radio control ({out}). Check Privacy & Security -> Radios in Windows Settings."
        return f"ERROR: Failed to set {radio_kind} to {desired_state}: {err or out}"
    except Exception as e:
        return f"ERROR: Radio toggle failed: {e}"


def _exec_radio_control(args: dict, snapshot: dict | None = None) -> str:
    radio = str(args.get("radio", "")).strip().lower()
    state = str(args.get("state", "")).strip().lower()
    kind_map = {"bluetooth": "Bluetooth", "wifi": "WiFi", "wi-fi": "WiFi"}
    state_map = {"on": "On", "off": "Off"}
    rk = kind_map.get(radio)
    rs = state_map.get(state)
    if not rk or not rs:
        return f"ERROR: Invalid radio_control arguments: radio='{radio}', state='{state}'."

    # Check live radio state first so we don't toggle pointlessly
    live_key = "bluetooth" if rk == "Bluetooth" else "wifi"
    curr = ((snapshot or {}).get("radios") or {}).get(live_key, "Unknown")
    if curr.lower() == rs.lower():
        return f"{rk} is already {curr}."

    return _set_windows_radio(rk, rs)


# =====================================================================
# TOOL 8: SYSTEM SETTINGS, FOLDERS & CONSOLES
# =====================================================================
def _exec_system_settings(args: dict) -> str:
    target = str(args.get("target", "settings")).strip().lower().replace(" ", "_")
    entry = SYSTEM_URI_MAP.get(target)
    if not entry:
        return f"Unknown system_settings target '{target}'."
    kind, value = entry
    if kind == "uri":
        os.startfile(value)
    else:
        subprocess.Popen(f'start "" {value}', shell=True)
    return f"Opened '{target}' ({value})."


# =====================================================================
# TOOL 9: POWER, SCREENSHOTS & UNIVERSAL SHORTCUTS
# =====================================================================
def _exec_power_and_utility(args: dict, full_payload: dict) -> str:
    action = str(args.get("action", "")).strip().lower()
    confirmed = bool(args.get("_confirmed", False))

    if action == "lock":
        ctypes.windll.user32.LockWorkStation()
        return "Workstation locked."
    if action == "screen_off":
        ctypes.windll.user32.SendMessageW(0xFFFF, 0x0112, 0xF170, 2)
        return "Display powered off."
    if action == "screenshot":
        os.startfile("ms-screenclip:")
        return "Opened Windows Snipping Tool."
    if action == "save_screenshot":
        _send_key_combo(VK_SNAPSHOT, win=True, extended=True)
        return "Saved full screenshot."
    if action == "clipboard_history":
        _send_key_combo(ord("V"), win=True)
        return "Opened Clipboard History."
    if action == "quick_settings":
        _send_key_combo(ord("A"), win=True)
        return "Opened Quick Settings."

    if action in ["sleep", "restart", "shutdown"]:
        if not confirmed:
            return _save_test_confirmation(
                full_payload,
                f"Destructive action '{action}' requires confirmation.",
            )
        if action == "sleep":
            ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
            return "Putting laptop to sleep."
        if action == "restart":
            subprocess.Popen("shutdown /r /t 2", shell=True)
            return "Restarting laptop in 2 seconds."
        if action == "shutdown":
            subprocess.Popen("shutdown /s /t 2", shell=True)
            return "Shutting down laptop in 2 seconds."

    ctrl_shortcuts = {
        "copy": ("C", "Copied (Ctrl+C)."),
        "paste": ("V", "Pasted (Ctrl+V)."),
        "cut": ("X", "Cut (Ctrl+X)."),
        "select_all": ("A", "Selected all (Ctrl+A)."),
        "save": ("S", "Saved (Ctrl+S)."),
        "find": ("F", "Opened Find (Ctrl+F)."),
        "undo_typing": ("Z", "Undo (Ctrl+Z)."),
        "redo_typing": ("Y", "Redo (Ctrl+Y)."),
    }
    if action in ctrl_shortcuts:
        key_char, msg = ctrl_shortcuts[action]
        _send_key_combo(ord(key_char), ctrl=True)
        return msg

    return f"Unknown power_and_utility action '{action}'."


# =====================================================================
# ISOLATED DISPATCHER
# =====================================================================
def execute_test_skill(skill_payload: dict, snapshot: dict | None = None) -> str:
    try:
        skill = str(skill_payload.get("skill", "")).strip().lower()
        args = skill_payload.get("args") or {}
        if not isinstance(args, dict):
            args = {}

        if skill == "confirm_action":
            pending = _pop_test_confirmation()
            if not pending:
                return "No pending action to confirm."
            pending.setdefault("args", {})["_confirmed"] = True
            return execute_test_skill(pending, snapshot=snapshot)

        if skill == "cancel_action":
            _pop_test_confirmation()
            return "Pending action cancelled."

        if skill == "search_filesystem":
            return search_filesystem(
                str(args.get("query", "")),
                item_type=str(args.get("item_type", "any")),
                folder_hint=str(args.get("folder_hint", "")),
            )
        if skill == "search_file_content":
            return search_file_content(
                str(args.get("query", "")),
                folder_hint=str(args.get("folder_hint", "")),
            )
        if skill == "read_file":
            return read_file(
                str(args.get("file_path", "")),
                start_char=int(args.get("start_char", 0) or 0),
            )
        if skill == "write_file":
            return write_file(
                str(args.get("file_path", "")),
                str(args.get("content", "")),
                mode=str(args.get("mode", "create")),
                overwrite=bool(args.get("overwrite", False)),
            )
        if skill == "list_folder":
            return list_folder(str(args.get("folder_path", "")))
        if skill == "create_folder":
            return create_folder(str(args.get("folder_path", "")))
        if skill == "copy_item":
            return copy_item(
                str(args.get("source_path", "")),
                str(args.get("dest_folder", "")),
                overwrite=bool(args.get("overwrite", False)),
            )
        if skill == "move_item":
            return move_item(
                str(args.get("source_path", "")),
                str(args.get("dest_folder", "")),
                overwrite=bool(args.get("overwrite", False)),
            )
        if skill == "trash_item":
            tgt = str(args.get("target_path", ""))
            if not bool(args.get("confirmed", False)):
                return _save_test_confirmation(
                    {"skill": "trash_item", "args": {"target_path": tgt, "confirmed": True}},
                    f"Moving '{tgt}' to the Windows Recycle Bin requires confirmation.",
                )
            return trash_item(tgt)
        
        if skill == "check_disk_space":
            return check_disk_space()

        if skill == "app_control":
            return _exec_app_control(args, snapshot=snapshot)
        if skill == "run_terminal_command":
            return _exec_run_terminal_command(args, skill_payload)
        if skill == "browser_tab_control":
            return _exec_browser_tab_control(args, snapshot=snapshot)
        if skill == "window_layout":
            return _exec_window_layout(args)
        if skill == "audio_control":
            return _exec_audio_control(args)
        if skill == "display_control":
            return _exec_display_control(args)
        if skill == "radio_control":
            return _exec_radio_control(args, snapshot=snapshot)
        if skill == "system_settings":
            return _exec_system_settings(args)
        if skill == "power_and_utility":
            return _exec_power_and_utility(args, skill_payload)

        # Backward compatibility for reflex_router.py rules
        if skill == "window_control":
            act = str(args.get("action", "")).strip().lower()
            if act in WINDOW_LAYOUT_ACTIONS:
                return _exec_window_layout(args)
            return _exec_browser_tab_control(args, snapshot=snapshot)

        if skill == "hardware_control":
            act = str(args.get("action", "")).strip().lower()
            if act in ("bluetooth_on", "bluetooth_off", "wifi_on", "wifi_off"):
                r, s = act.split("_", 1)
                return _exec_radio_control({"radio": r, "state": s}, snapshot=snapshot)
            if act in ("dark_mode", "light_mode", "set_brightness", "brightness_up", "brightness_down"):
                return _exec_display_control(args)
            return _exec_audio_control(args)
        if skill == "open_folder":
            return open_folder(str(args.get("folder_path", "")))

        return f"Unknown sandbox skill '{skill}'."
    except Exception as e:
        return f"skill_test.py error: {e}"