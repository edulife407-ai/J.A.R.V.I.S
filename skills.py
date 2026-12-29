# skills.py
"""
JARVIS UNIFIED HANDS ENGINE (MERGED skills.py + skill_test.py + silent web_search).
  - Dynamic installed apps + CDP (9222) & 4-stage fuzzy browser tab control
  - In-tab YouTube/Google search, pre-filled Gmail compose (Lane 4 handoff), silent web_search
  - Hardware control: pycaw audio, brightness/theme, WinRT Bluetooth/Wi-Fi, Win32 layouts
  - E-commerce 3-layer Add-to-Cart hunter, smooth trackpad scrolling, screen reader & workspace
  - SQLite JEE/project tracker + reversible undo trail (jarvis_core.db) + file_ops_test bridge
"""
import os
import re
import math
import json
import time
import base64
import shutil
import ctypes
import difflib
import sqlite3
import winreg
import urllib.parse
import subprocess
from datetime import datetime, timedelta
import requests
from pynput.keyboard import Controller as KeyboardController, Key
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

kb = KeyboardController()
mouse = MouseController()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RUNTIME_DIR = (
    r"D:\Jarvis_Files\runtime"
    if os.path.isdir(r"D:\Jarvis_Files")
    else os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Jarvis", "runtime")
)
INSTRUCTIONS_FILE = os.path.join(BASE_DIR, "instructions.md")


def _runtime_path(filename: str) -> str:
    os.makedirs(RUNTIME_DIR, exist_ok=True)
    dst = os.path.join(RUNTIME_DIR, filename)
    src = os.path.join(BASE_DIR, filename)
    if not os.path.exists(dst) and os.path.exists(src):
        try:
            shutil.copy2(src, dst)
        except Exception:
            pass
    return dst


MEMORY_FILE = _runtime_path("memory.json")
SCHEDULES_FILE = _runtime_path("schedules.json")
WORKSPACE_FILE = _runtime_path("workspace.md")
DB_FILE = _runtime_path("jarvis_core.db")
CONFIRM_FILE = _runtime_path("pending_confirmation.json")

CDP_PORT = 9222
CDP_BASE_URL = f"http://127.0.0.1:{CDP_PORT}"

# Win32 Constants
MOUSEEVENTF_WHEEL = 0x0800
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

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

try:
    ctypes.windll.user32.mouse_event.argtypes = [
        ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_ulong,
    ]
except Exception:
    pass

BROWSER_EXE_MAP = {
    "brave": "brave",
    "brave browser": "brave",
    "edge": "msedge",
    "msedge": "msedge",
    "microsoft edge": "msedge",
    "chrome": "chrome",
    "google chrome": "chrome",
    "firefox": "firefox",
}

APP_LAUNCH_MAP = {
    "brave": f"brave --remote-debugging-port={CDP_PORT} --force-renderer-accessibility",
    "chrome": f"chrome --remote-debugging-port={CDP_PORT} --force-renderer-accessibility",
    "edge": f"msedge --remote-debugging-port={CDP_PORT} --force-renderer-accessibility",
    "msedge": f"msedge --remote-debugging-port={CDP_PORT} --force-renderer-accessibility",
    "firefox": "firefox",
    "terminal": "wt" if shutil.which("wt") else "powershell",
    "windows terminal": "wt" if shutil.which("wt") else "powershell",
    "notepad": "notepad",
    "calculator": "calc",
    "paint": "mspaint",
    "cmd": "cmd",
    "powershell": "powershell",
    "explorer": "explorer",
    "downloads": "explorer shell:Downloads",
    "documents": "explorer shell:Personal",
    "desktop": "explorer shell:Desktop",
    "pictures": "explorer shell:My Pictures",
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

# Never include powershell.exe/cmd.exe under "terminal" fallback so closing it can't kill JARVIS's host shell
APP_CLOSE_MAP = {
    "brave": ["brave.exe"],
    "chrome": ["chrome.exe"],
    "edge": ["msedge.exe"],
    "firefox": ["firefox.exe"],
    "terminal": ["WindowsTerminal.exe"],
    "windows terminal": ["WindowsTerminal.exe"],
    "notepad": ["notepad.exe"],
    "calculator": ["CalculatorApp.exe", "calc.exe"],
    "paint": ["mspaint.exe"],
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
    "gemini": ["gemini", "google ai", "gemini.google"],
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

DANGEROUS_CMD_PATTERN = re.compile(
    r"\b(?:rm|ri|del|erase|rmdir|rd|remove-item|stop-process|kill|set-content|clear-content|"
    r"iex|invoke-expression|format|diskpart|shutdown|restart-computer|bcdedit|cipher|"
    r"reg\s+(?:delete|add)|sc\s+delete|net\s+user|taskkill|wmic\b.*\bdelete)\b",
    flags=re.I,
)

WINDOW_LAYOUT_ACTIONS = {
    "minimize", "maximize", "restore", "snap_left", "snap_right",
    "show_desktop", "close_window", "switch_window", "task_view",
    "next_desktop", "prev_desktop", "new_desktop", "close_desktop",
    "fullscreen", "theater_mode", "next_video",
    "captions", "restart", "seek", "set_speed", "speed_up", "speed_down", "play_nth_video",
}

# =====================================================================
# FOCUSED ATOMIC TOOLBOXES (KEEPS SPARK 4B WITHIN NUM_CTX = 3584)
# =====================================================================
OS_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "app_control",
            "description": "Open, focus (bring an already-open app window like Brave or Spotify to the foreground), or close ANY installed Windows app, or open/switch to a website URL. ALWAYS use app_control(action='open') to focus an app/browser window.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["open", "close", "open_site"]},
                    "app_name": {"type": "string", "description": "App name like 'Spotify', 'Android Studio', 'terminal', 'brave'."},
                    "url": {"type": "string", "description": "Website URL when action is 'open_site'."},
                    "browser": {"type": "string", "description": "Optional browser: 'brave', 'chrome', 'edge'."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_terminal_command",
            "description": "Open a visible Windows Terminal window and run a shell command inside it (e.g., 'ollama ps', 'git status').",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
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
                            "switch_tab", "new_tab", "reopen_tab", "next_tab", "prev_tab",
                            "close_tab", "close_prev_tab", "close_next_tab",
                            "close_other_tabs", "close_named_tab",
                            "go_back", "go_forward", "refresh",
                            "zoom_in", "zoom_out", "zoom_reset",
                        ],
                    },
                    "target": {"type": "string", "description": "Tab keyword to switch to, close, or keep."},
                    "browser": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "window_layout",
            "description": "Arrange windows, YouTube player controls (fullscreen, theater_mode, next_video, captions, restart, seek, set_speed, speed_up, speed_down, play_nth_video), or virtual desktops. Use 'task_view' ONLY when the user explicitly asks to open Windows Task View — NEVER to focus Brave or another app.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": sorted(WINDOW_LAYOUT_ACTIONS)},
                    "value": {"type": "number", "description": "Optional rate for set_speed (0.25-3.0), seconds for seek, or 1-based index for play_nth_video."},
                    "restart": {"type": "boolean", "description": "Optional: restart video from 0s after play_nth_video."},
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
                    "action": {"type": "string", "enum": ["set_volume", "volume_up", "volume_down", "mute", "unmute", "play_pause", "next_track", "prev_track"]},
                    "value": {"type": "integer"},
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
                    "action": {"type": "string", "enum": ["set_brightness", "brightness_up", "brightness_down", "dark_mode", "light_mode"]},
                    "value": {"type": "integer"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "radio_control",
            "description": "Silently turn the laptop's Bluetooth or Wi-Fi radio directly on or off.",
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
            "description": "Open a Windows Settings page, user folder (downloads/documents), or admin console.",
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
            "description": "Lock PC, turn screen off, sleep/restart/shutdown, screenshots, clipboard/quick settings, or copy/paste/save shortcuts.",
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
    {
        "type": "function",
        "function": {
            "name": "undo_action",
            "description": "Reverse the most recent reversible browser tab close, navigation, or app close.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

WEB_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the live internet silently in the background for real-time facts (AQI, weather, news, scores, prices) without opening a browser tab.",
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
            "name": "youtube_search",
            "description": "Search YouTube inside an already-open YouTube tab if one exists, otherwise open YouTube search.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "browser": {"type": "string"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "google_search",
            "description": "Open a visible Google search page (reusing an open Google tab if present) ONLY when the user explicitly asks to browse Google.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "browser": {"type": "string"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "gmail_compose",
            "description": "Open a pre-filled Gmail compose draft (to, subject, body) and optionally click Send via Lane 4.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "Recipient email address"},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                    "auto_send": {"type": "boolean", "description": "True to click Send after verifying recipient, False to leave as draft"},
                },
                "required": ["to"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scroll_page",
            "description": "Smoothly scroll the active window (up, down, top, bottom).",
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
            "description": "Click Add to Cart (or Buy Now) on an Amazon/Flipkart product page.",
            "parameters": {
                "type": "object",
                "properties": {"buy_now": {"type": "boolean"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_screen_text",
            "description": "Extract visible text from the active webpage/window to summarize or pin to the research workspace.",
            "parameters": {
                "type": "object",
                "properties": {"pin_only": {"type": "boolean"}},
            },
        },
    },
]

TRACKER_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "manage_tracker",
            "description": "Add, complete, or list JEE exams, syllabus chapters, or coding/hardware project tasks in SQLite.",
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
            "name": "daily_briefing",
            "description": "Compile the daily briefing of upcoming exams, syllabus progress, project tasks, and timers.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_status",
            "description": "Report live battery, CPU, RAM, disk, and browser CDP bridge status.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

FILE_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_filesystem",
            "description": "Search C:, D:, and user folders for files or folders by keyword. ALWAYS call before copy/move/list/trash.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "item_type": {"type": "string", "enum": ["file", "folder", "any"]},
                    "folder_hint": {"type": "string"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_file_content",
            "description": "Search INSIDE readable files (.txt, .md, .py, .json, .csv, .pdf) when the user describes content rather than filename.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}, "folder_hint": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text, code, or PDF file in safe chunks.",
            "parameters": {
                "type": "object",
                "properties": {"file_path": {"type": "string"}, "start_char": {"type": "integer"}},
                "required": ["file_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or append to a text/note/code file. Keep overwrite=false unless user explicitly confirmed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "content": {"type": "string"},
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
            "name": "list_folder",
            "description": "List files and subfolders inside an exact folder path.",
            "parameters": {"type": "object", "properties": {"folder_path": {"type": "string"}}, "required": ["folder_path"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_folder",
            "description": "Open an existing folder path in Windows File Explorer.",
            "parameters": {"type": "object", "properties": {"folder_path": {"type": "string"}}, "required": ["folder_path"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_folder",
            "description": "Create a new folder at an exact Windows path.",
            "parameters": {"type": "object", "properties": {"folder_path": {"type": "string"}}, "required": ["folder_path"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "copy_item",
            "description": "Copy an exact file/folder into an exact destination folder. Keep overwrite=false unless confirmed.",
            "parameters": {
                "type": "object",
                "properties": {"source_path": {"type": "string"}, "dest_folder": {"type": "string"}, "overwrite": {"type": "boolean"}},
                "required": ["source_path", "dest_folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move_item",
            "description": "Move an exact file/folder into an exact destination folder. Keep overwrite=false unless confirmed.",
            "parameters": {
                "type": "object",
                "properties": {"source_path": {"type": "string"}, "dest_folder": {"type": "string"}, "overwrite": {"type": "boolean"}},
                "required": ["source_path", "dest_folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "trash_item",
            "description": "Move a file/folder to the Windows Recycle Bin. Keep confirmed=false until user explicitly approves.",
            "parameters": {
                "type": "object",
                "properties": {"target_path": {"type": "string"}, "confirmed": {"type": "boolean"}},
                "required": ["target_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_disk_space",
            "description": "Check live free and total disk space across connected drives.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

# Backward-compatible exports for existing callers
SANDBOX_SPARK_TOOLS = OS_TOOLS
SANDBOX_FILE_TOOLS = FILE_TOOLS


# =====================================================================
# 1. WIN32 INPUT, CLIPBOARD, FOCUS & CONFIRMATION GATE
# =====================================================================
def get_screen_metrics() -> tuple[int, int]:
    try:
        sw = int(ctypes.windll.user32.GetSystemMetrics(0))
        sh = int(ctypes.windll.user32.GetSystemMetrics(1))
        return max(200, sw), max(200, sh)
    except Exception:
        return 1920, 1080


def detect_browser_from_title(window_title: str) -> str:
    wl = (window_title or "").lower()
    if "brave" in wl:
        return "brave"
    if "edge" in wl:
        return "msedge"
    if "chrome" in wl:
        return "chrome"
    if "firefox" in wl or "mozilla" in wl:
        return "firefox"
    return ""


def compute_spatial_zone(bounds: list[int], screen_w: int = 1920, screen_h: int = 1080) -> tuple[str, int, int]:
    if not bounds or len(bounds) < 4:
        return "CENTER-MID", screen_w // 2, screen_h // 2
    x1, y1, x2, y2 = bounds[:4]
    cx, cy = int((x1 + x2) / 2), int((y1 + y2) / 2)
    h_tag = "LEFT" if cx < screen_w * 0.36 else ("RIGHT" if cx > screen_w * 0.64 else "CENTER")
    v_tag = "TOP" if cy < screen_h * 0.28 else ("BOTTOM" if cy > screen_h * 0.72 else "MID")
    return f"{h_tag}-{v_tag}", cx, cy


def _tap_vk(vk: int, extended: bool | None = None):
    user32 = ctypes.windll.user32
    is_ext = (vk in EXTENDED_VKS) if extended is None else extended
    flag = KEYEVENTF_EXTENDEDKEY if is_ext else 0
    user32.keybd_event(vk, 0, flag, 0)
    time.sleep(0.025)
    user32.keybd_event(vk, 0, flag | KEYEVENTF_KEYUP, 0)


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


def _send_ctrl_shortcut(char_key: str, shift: bool = False):
    vk = VK_TAB if char_key.lower() == "tab" else ord(char_key.upper()[0])
    if char_key.lower() == "w":
        _tap_vk(VK_ESCAPE, extended=False)
        time.sleep(0.02)
    _send_key_combo(vk, ctrl=True, shift=shift, extended=False)


def _smooth_move(target_x: int, target_y: int, duration: float = 0.12):
    try:
        sx, sy = mouse.position
        if math.hypot(target_x - sx, target_y - sy) < 8:
            mouse.position = (int(target_x), int(target_y))
            return
        steps = max(5, min(12, int(duration / 0.012)))
        dt = duration / steps
        for i in range(1, steps + 1):
            t = i / steps
            ease = 1.0 - ((1.0 - t) ** 3)
            mouse.position = (int(sx + (target_x - sx) * ease), int(sy + (target_y - sy) * ease))
            time.sleep(dt)
    except Exception:
        pass
    mouse.position = (int(target_x), int(target_y))


def _click_point(x: int, y: int, button=Button.left, settle: float = 0.16, smooth: bool = False):
    if smooth:
        _smooth_move(x, y, duration=0.12)
        time.sleep(0.03)
    else:
        mouse.position = (int(x), int(y))
        time.sleep(0.03)
    mouse.click(button, 1)
    if settle > 0:
        time.sleep(settle)


def _precision_trackpad_scroll(direction: str, amount: int, sw: int, sh: int):
    _smooth_move(int(sw * 0.52), int(sh * 0.55), duration=0.07)
    time.sleep(0.02)
    sign = 1 if direction == "up" else -1
    total_units = max(80, min(1200, int(amount * 90)))
    frames = 22
    acc = 0.0
    for i in range(1, frames + 1):
        acc += (total_units / 14.0) * math.sin(math.pi * (i / frames))
        delta = int(round(acc))
        if delta:
            acc -= delta
            try:
                ctypes.windll.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, sign * delta, 0)
            except Exception:
                pass
        time.sleep(0.013)


def _get_clipboard_text() -> str:
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_bool
    text = ""
    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if handle:
                    ptr = kernel32.GlobalLock(handle)
                    if ptr:
                        try:
                            text = ctypes.wstring_at(ptr)
                        finally:
                            kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
            break
        time.sleep(0.03)
    return (text or "").strip()


def _set_clipboard_text(text: str) -> bool:
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_bool

    data = (text or "").encode("utf-16-le") + b"\x00\x00"
    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                user32.EmptyClipboard()
                h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                if h_mem:
                    ptr = kernel32.GlobalLock(h_mem)
                    if ptr:
                        ctypes.memmove(ptr, data, len(data))
                        kernel32.GlobalUnlock(h_mem)
                        user32.SetClipboardData(CF_UNICODETEXT, h_mem)
                        return True
            finally:
                user32.CloseClipboard()
            break
        time.sleep(0.03)
    return False


def _paste_text(text: str, press_enter: bool = True, clear_first: bool = True):
    time.sleep(0.06)
    if clear_first:
        _send_ctrl_shortcut("a")
        time.sleep(0.03)
        kb.press(Key.backspace)
        kb.release(Key.backspace)
        time.sleep(0.03)
    if _set_clipboard_text(text):
        _send_ctrl_shortcut("v")
    else:
        kb.type(text)
    if press_enter:
        time.sleep(0.12)
        kb.press(Key.enter)
        kb.release(Key.enter)
        time.sleep(0.45)


def _enum_visible_windows() -> list[tuple[int, str]]:
    results = []
    user32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd, _):
        try:
            if user32.IsWindowVisible(hwnd):
                n = user32.GetWindowTextLengthW(hwnd)
                if n > 0:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, buf, n + 1)
                    title = buf.value.strip()
                    if title and title not in ("Program Manager", "Microsoft Text Input Application"):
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


def _save_confirmation(skill_payload: dict, prompt_msg: str) -> str:
    try:
        with open(CONFIRM_FILE, "w", encoding="utf-8") as f:
            json.dump({"payload": skill_payload, "timestamp": time.time(), "prompt": prompt_msg}, f, indent=2)
    except Exception:
        pass
    return f"CONFIRMATION_REQUIRED: {prompt_msg}"


def _pop_confirmation() -> dict | None:
    if not os.path.exists(CONFIRM_FILE):
        return None
    try:
        with open(CONFIRM_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        os.remove(CONFIRM_FILE)
        if time.time() - float(data.get("timestamp", 0)) < 180:
            return data.get("payload")
    except Exception:
        pass
    return None


def has_pending_confirmation() -> bool:
    if not os.path.exists(CONFIRM_FILE):
        return False
    try:
        with open(CONFIRM_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return (time.time() - float(data.get("timestamp", 0))) < 180
    except Exception:
        return False


save_pending_confirmation = _save_confirmation
pop_pending_confirmation = _pop_confirmation


# =====================================================================
# 2. SQLITE TRACKER, REVERSIBLE UNDO TRAIL & AUX COMPATIBILITY FILES
# =====================================================================
def init_sqlite_db():
    try:
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS exams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_name TEXT NOT NULL,
                exam_date TEXT NOT NULL,
                notes TEXT DEFAULT '',
                status TEXT DEFAULT 'UPCOMING'
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS syllabus (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject TEXT NOT NULL,
                chapter TEXT NOT NULL,
                status TEXT DEFAULT 'PENDING',
                updated_at TEXT DEFAULT ''
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_name TEXT NOT NULL,
                task TEXT NOT NULL,
                status TEXT DEFAULT 'TODO',
                updated_at TEXT DEFAULT ''
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS action_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                skill TEXT NOT NULL,
                description TEXT NOT NULL,
                undo_type TEXT DEFAULT '',
                undo_payload TEXT DEFAULT ''
            )
        """)
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[SQLite Init Warning] {e}")


def ensure_aux_files():
    try:
        if not os.path.exists(INSTRUCTIONS_FILE):
            with open(INSTRUCTIONS_FILE, "w", encoding="utf-8") as f:
                f.write("# JARVIS STANDING INSTRUCTIONS\n- Stay inside the user's current browser and reuse open tabs.\n")
        if not os.path.exists(MEMORY_FILE):
            with open(MEMORY_FILE, "w", encoding="utf-8") as f:
                json.dump({"preferred_browser": "brave", "last_active_browser": "brave", "last_active_site": "", "facts": [], "session_history": []}, f, indent=2)
        if not os.path.exists(SCHEDULES_FILE):
            with open(SCHEDULES_FILE, "w", encoding="utf-8") as f:
                json.dump([], f, indent=2)
        if not os.path.exists(WORKSPACE_FILE):
            with open(WORKSPACE_FILE, "w", encoding="utf-8") as f:
                f.write("")
        init_sqlite_db()
    except Exception:
        pass


def log_reversible_action(skill: str, description: str, undo_type: str = "", undo_payload: str = ""):
    try:
        init_sqlite_db()
        conn = sqlite3.connect(DB_FILE)
        conn.execute(
            "INSERT INTO action_log (timestamp, skill, description, undo_type, undo_payload) VALUES (?, ?, ?, ?, ?)",
            (datetime.now().strftime("%H:%M:%S"), skill, description, undo_type, undo_payload),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass


def undo_last_action() -> str:
    try:
        init_sqlite_db()
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()
        cur.execute("SELECT id, skill, description, undo_type, undo_payload FROM action_log ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
        if not row:
            conn.close()
            return "No recent reversible actions in the undo trail."
        log_id, _, desc, u_type, u_payload = row
        cur.execute("DELETE FROM action_log WHERE id = ?", (log_id,))
        conn.commit()
        conn.close()

        if u_type == "reopen_tab":
            count = int(u_payload) if str(u_payload).isdigit() else 1
            for _ in range(count):
                _send_ctrl_shortcut("t", shift=True)
                time.sleep(0.18)
            return f"Reversed '{desc}' by restoring {count} closed tab(s)."
        if u_type == "browser_back":
            _send_key_combo(VK_LEFT, alt=True, extended=True)
            return f"Reversed '{desc}' by navigating back."
        if u_type == "relaunch_app" and u_payload:
            subprocess.Popen(f'start "" {u_payload}', shell=True)
            return f"Reversed '{desc}' by relaunching '{u_payload}'."
        return f"Removed '{desc}' from undo trail."
    except Exception as e:
        return f"ERROR: Undo failed: {e}"


def get_pushback_context() -> str:
    try:
        if not os.path.exists(DB_FILE):
            return ""
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()
        cur.execute("SELECT exam_name, exam_date FROM exams WHERE status = 'UPCOMING' ORDER BY exam_date ASC LIMIT 1")
        exam_row = cur.fetchone()
        cur.execute("SELECT subject, chapter FROM syllabus WHERE status != 'COMPLETED' LIMIT 2")
        syl_rows = cur.fetchall()
        conn.close()
        parts = []
        if exam_row:
            parts.append(f"upcoming exam '{exam_row[0]}' on {exam_row[1]}")
        if syl_rows:
            parts.append("pending syllabus: " + ", ".join(f"{r[0]} ({r[1]})" for r in syl_rows))
        return "; ".join(parts)
    except Exception:
        return ""


def get_system_status_report() -> str:
    cpu_str, ram_str, bat_str, disk_str = "Nominal", "Unknown", "AC Power", "Unknown"
    try:
        import psutil
        cpu_str = f"{psutil.cpu_percent(interval=0.15):.0f}% load"
    except Exception:
        pass
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        ram_str = f"{m.dwMemoryLoad}% ({(m.ullTotalPhys - m.ullAvailPhys)/(1024**3):.1f}/{m.ullTotalPhys/(1024**3):.1f} GB)"
    except Exception:
        pass
    try:
        class SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte), ("SystemStatusFlag", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong),
            ]
        p = SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p)) and 0 <= p.BatteryLifePercent <= 100:
            bat_str = f"{p.BatteryLifePercent}% ({'Charging' if p.ACLineStatus == 1 else 'Discharging'})"
    except Exception:
        pass
    try:
        _, _, free = shutil.disk_usage(BASE_DIR)
        disk_str = f"{free // (1024 ** 3)} GB free"
    except Exception:
        pass
    cdp = "ONLINE (9222)" if _cdp_get_tabs() else "STANDBY (UIA)"
    return f"Battery: {bat_str} | CPU: {cpu_str} | RAM: {ram_str} | Disk: {disk_str} | CDP: {cdp}."


def get_daily_briefing() -> str:
    init_sqlite_db()
    now_str = datetime.now().strftime("%A, %d %B %Y (%I:%M %p)")
    try:
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()
        cur.execute("SELECT exam_name, exam_date, notes FROM exams WHERE status = 'UPCOMING' ORDER BY exam_date ASC LIMIT 3")
        exams = cur.fetchall()
        cur.execute("SELECT subject, COUNT(*) FROM syllabus WHERE status = 'COMPLETED' GROUP BY subject")
        done_syl = dict(cur.fetchall())
        cur.execute("SELECT subject, chapter FROM syllabus WHERE status != 'COMPLETED' LIMIT 4")
        pending_syl = cur.fetchall()
        cur.execute("SELECT project_name, task, status FROM projects WHERE status != 'DONE' LIMIT 4")
        proj_tasks = cur.fetchall()
        conn.close()
    except Exception:
        exams, done_syl, pending_syl, proj_tasks = [], {}, [], []

    parts = [f"Briefing for {now_str}:"]
    parts.append("Exams: " + ("; ".join(f"{e[0]} on {e[1]}" for e in exams) if exams else "None logged."))
    if pending_syl:
        parts.append("Pending Syllabus: " + ", ".join(f"{s[0]}: {s[1]}" for s in pending_syl) + f" (Done: {done_syl or 0}).")
    if proj_tasks:
        parts.append("Projects: " + "; ".join(f"[{p[0]}] {p[1]} ({p[2]})" for p in proj_tasks) + ".")
    return " | ".join(parts)


def manage_sqlite_tracker(args: dict) -> str:
    init_sqlite_db()
    category = str(args.get("category", "project")).strip().lower()
    action = str(args.get("action", "add")).strip().lower()
    title = str(args.get("title") or args.get("chapter") or args.get("task") or args.get("exam_name") or "").strip()
    subject_or_proj = str(args.get("subject") or args.get("project") or "General").strip()
    date_or_status = str(args.get("date") or args.get("status") or "").strip()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    if action in ("list", "query", "status", "show"):
        return get_daily_briefing()
    try:
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()
        if "exam" in category:
            if action in ("complete", "done", "delete", "remove"):
                cur.execute("SELECT id, exam_name, exam_date FROM exams WHERE LOWER(exam_name) LIKE ? AND status != 'DONE'", (f"%{title.lower()}%",))
                rows = cur.fetchall()
                if not rows:
                    conn.close()
                    return f"NOT_FOUND: No active exam matched '{title}'."
                if len(rows) > 1:
                    exact = [r for r in rows if r[1].strip().lower() == title.lower()]
                    if len(exact) == 1:
                        rows = exact
                    else:
                        conn.close()
                        opts = "; ".join(f"[{r[0]}] {r[1]} ({r[2]})" for r in rows[:4])
                        return f"MULTIPLE_MATCHES: Found multiple exams matching '{title}' ({opts}). Specify which one."
                cur.execute("UPDATE exams SET status = 'DONE' WHERE id = ?", (rows[0][0],))
                conn.commit()
                conn.close()
                return f"Marked exam '{rows[0][1]}' as done."
            cur.execute("INSERT INTO exams (exam_name, exam_date, notes, status) VALUES (?, ?, ?, 'UPCOMING')", (title or subject_or_proj, date_or_status or "TBD", str(args.get("notes", ""))))
            conn.commit()
            conn.close()
            return f"Logged exam '{title or subject_or_proj}' ({date_or_status or 'TBD'})."
        if any(k in category for k in ("syllabus", "study", "chapter")):
            st = "COMPLETED" if (action in ("complete", "done", "finish") or "complete" in date_or_status.lower()) else "PENDING"
            cur.execute("SELECT id, subject, chapter FROM syllabus WHERE LOWER(chapter) LIKE ?", (f"%{title.lower()}%",))
            rows = cur.fetchall()
            if len(rows) > 1:
                narrowed = [r for r in rows if subject_or_proj.lower() in r[1].lower()] if subject_or_proj and subject_or_proj.lower() != "general" else rows
                if len(narrowed) == 1:
                    rows = narrowed
                else:
                    exact = [r for r in narrowed if r[2].strip().lower() == title.lower()]
                    if len(exact) == 1:
                        rows = exact
                    else:
                        conn.close()
                        opts = "; ".join(f"[{r[1]}] {r[2]}" for r in rows[:4])
                        return f"MULTIPLE_MATCHES: Multiple syllabus chapters matched '{title}' ({opts}). Specify subject or exact name."
            if rows:
                cur.execute("UPDATE syllabus SET status = ?, updated_at = ? WHERE id = ?", (st, now_str, rows[0][0]))
            else:
                cur.execute("INSERT INTO syllabus (subject, chapter, status, updated_at) VALUES (?, ?, ?, ?)", (subject_or_proj, title, st, now_str))
            conn.commit()
            conn.close()
            return f"Syllabus updated — {subject_or_proj}: '{title}' -> {st}."
        st = "DONE" if (action in ("complete", "done", "finish") or "done" in date_or_status.lower()) else "TODO"
        cur.execute("SELECT id, project_name, task FROM projects WHERE LOWER(task) LIKE ?", (f"%{title.lower()}%",))
        rows = cur.fetchall()
        if len(rows) > 1:
            narrowed = [r for r in rows if subject_or_proj.lower() in r[1].lower()] if subject_or_proj and subject_or_proj.lower() != "general" else rows
            if len(narrowed) == 1:
                rows = narrowed
            else:
                exact = [r for r in narrowed if r[2].strip().lower() == title.lower()]
                if len(exact) == 1:
                    rows = exact
                else:
                    conn.close()
                    opts = "; ".join(f"[{r[1]}] {r[2]}" for r in rows[:4])
                    return f"MULTIPLE_MATCHES: Multiple project tasks matched '{title}' ({opts}). Specify project or exact task."
        if rows:
            cur.execute("UPDATE projects SET status = ?, updated_at = ? WHERE id = ?", (st, now_str, rows[0][0]))
        else:
            cur.execute("INSERT INTO projects (project_name, task, status, updated_at) VALUES (?, ?, ?, ?)", (subject_or_proj, title, st, now_str))
        conn.commit()
        conn.close()
        return f"Project updated — [{subject_or_proj}] '{title}' -> {st}."
    except Exception as e:
        return f"ERROR: Tracker DB error: {e}"


# Legacy JSON/workspace helpers kept for backward compatibility
def load_instructions() -> str:
    ensure_aux_files()
    try:
        return open(INSTRUCTIONS_FILE, "r", encoding="utf-8").read().strip()
    except Exception:
        return ""


def load_memory() -> dict:
    ensure_aux_files()
    try:
        return json.load(open(MEMORY_FILE, "r", encoding="utf-8"))
    except Exception:
        return {"preferred_browser": "brave", "last_active_browser": "brave", "last_active_site": "", "facts": [], "session_history": []}


def update_memory_state(last_browser: str = "", last_site: str = "", turn_entry: str = "") -> None:
    try:
        mem = load_memory()
        if last_browser and last_browser in BROWSER_EXE_MAP:
            mem["last_active_browser"] = BROWSER_EXE_MAP[last_browser]
        if last_site:
            mem["last_active_site"] = last_site
        if turn_entry:
            mem["session_history"] = (mem.get("session_history", []) + [turn_entry])[-12:]
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump(mem, f, indent=2)
    except Exception:
        pass


def save_memory_fact(fact: str, key: str = "") -> str:
    clean = str(fact or "").strip()
    if not clean:
        return "Empty memory fact ignored."
    mem = load_memory()
    if key:
        mem[key] = clean
    else:
        facts = mem.get("facts", [])
        if clean not in facts:
            facts.append(clean)
        mem["facts"] = facts[-50:]
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(mem, f, indent=2)
    return f"Saved to memory: {clean}"


def load_workspace() -> str:
    ensure_aux_files()
    try:
        return open(WORKSPACE_FILE, "r", encoding="utf-8").read().strip() or "EMPTY"
    except Exception:
        return "EMPTY"


def append_workspace(source_title: str, text: str) -> None:
    ensure_aux_files()
    clean = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
    if not clean:
        return
    with open(WORKSPACE_FILE, "a", encoding="utf-8") as f:
        f.write(f"\n\n=== [WORKSPACE SOURCE: {source_title} | {datetime.now().strftime('%H:%M:%S')}] ===\n" + clean[:6000])


def clear_workspace_file() -> None:
    with open(WORKSPACE_FILE, "w", encoding="utf-8") as f:
        f.write("")


def add_schedule(when: str, command: str) -> str:
    ensure_aux_files()
    try:
        wc = re.sub(r"\s+", "", when.strip().lower()).replace("minutes", "m").replace("minute", "m").replace("mins", "m").replace("min", "m")
        target_time = (datetime.now() + timedelta(minutes=max(1, int(wc.lstrip("+")[:-1])))).strftime("%H:%M") if wc.endswith("m") else wc
        schedules = json.load(open(SCHEDULES_FILE, "r", encoding="utf-8"))
        schedules.append({"time": target_time, "command": command.strip(), "done": False})
        with open(SCHEDULES_FILE, "w", encoding="utf-8") as f:
            json.dump(schedules, f, indent=2)
        return f"Scheduled '{command}' for {target_time}."
    except Exception as e:
        return f"ERROR: Schedule error: {e}"


def pop_due_schedules() -> list[str]:
    ensure_aux_files()
    due = []
    try:
        now_hhmm = datetime.now().strftime("%H:%M")
        schedules = json.load(open(SCHEDULES_FILE, "r", encoding="utf-8"))
        changed = False
        for item in schedules:
            if not item.get("done") and item.get("time", "99:99") <= now_hhmm:
                item["done"] = True
                due.append(item.get("command", ""))
                changed = True
        if changed:
            with open(SCHEDULES_FILE, "w", encoding="utf-8") as f:
                json.dump(schedules, f, indent=2)
    except Exception:
        pass
    return [c for c in due if c]


# =====================================================================
# 3. CDP ENGINE + 4-STAGE FUZZY TAB MATCHER + BROWSER HELPERS
# =====================================================================
_CDP_DOWN_UNTIL = 0.0


def _cdp_get_tabs() -> list[dict]:
    global _CDP_DOWN_UNTIL
    if time.monotonic() < _CDP_DOWN_UNTIL:
        return []
    try:
        res = requests.get(f"{CDP_BASE_URL}/json/list", timeout=0.25)
        if res.status_code == 200:
            _CDP_DOWN_UNTIL = 0.0
            return [t for t in res.json() if t.get("type") == "page"]
    except requests.RequestException:
        _CDP_DOWN_UNTIL = time.monotonic() + 10.0
    except Exception:
        pass
    return []


def _cdp_activate_tab(tab_id: str) -> bool:
    try:
        return requests.get(f"{CDP_BASE_URL}/json/activate/{tab_id}", timeout=0.30).status_code == 200
    except Exception:
        return False


def _cdp_close_tab(tab_id: str) -> bool:
    try:
        return requests.get(f"{CDP_BASE_URL}/json/close/{tab_id}", timeout=0.30).status_code == 200
    except Exception:
        return False




def _cdp_eval_js(js_expression: str, active_window: str = "", tab_id: str = "", user_gesture: bool = False) -> str | None:
    tabs = _cdp_get_tabs()
    if not tabs:
        return None
    target_tab = next((t for t in tabs if tab_id and t.get("id") == tab_id), None)
    if target_tab is None:
        al = (active_window or "").lower()
        target_tab = next((t for t in tabs if (t.get("title") or "") and (t.get("title") or "").lower()[:15] in al), tabs[0])
    ws_url = target_tab.get("webSocketDebuggerUrl")
    if not ws_url:
        return None
    try:
        import websocket
        ws = websocket.create_connection(ws_url, timeout=1.5)
        params = {"expression": js_expression, "returnByValue": True}
        if user_gesture:
            params["userGesture"] = True
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": params}))
        raw = ws.recv()
        ws.close()
        return str(json.loads(raw).get("result", {}).get("result", {}).get("value", ""))
    except Exception:
        return None


def _cdp_navigate_site(site_key: str, url: str) -> str | None:
    """Navigates an open tab via CDP without touching the mouse, focus, or clipboard."""
    for ct in _cdp_get_tabs():
        if _score_tab_match(site_key, {"title": ct.get("title", ""), "url": ct.get("url", "")}) >= 0.70:
            if _cdp_eval_js(f"window.location.href = {json.dumps(url)}; 'OK';", tab_id=ct["id"]) == "OK":
                _cdp_activate_tab(ct["id"])
                return ct.get("title") or site_key
    return None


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
    if app_info:
        exe = (app_info.get("exe") or "").lower()
        disp = (app_info.get("name") or "").lower()
        _IGNORED_WIN_TITLES = ("sandbox_brain", "jarvis live telemetry", "jarvis hud")
        hits = [
            w for w in windows
            if ((exe and w["exe"] == exe) or (disp and disp in w["title"].lower()))
            and not any(ig in w["title"].lower() for ig in _IGNORED_WIN_TITLES)
        ]
        if hits:
            return hits
    kws = APP_WINDOW_KEYWORDS.get(norm_app, [norm_app])
    return [
        w for w in windows
        if any(kw and (kw in w["title"].lower() or kw in w["exe"].lower()) for kw in kws)
        and not any(ig in w["title"].lower() for ig in ("sandbox_brain", "jarvis live telemetry", "jarvis hud"))
    ]


def _ensure_browser_foreground(snapshot: dict | None = None, preferred_browser: str = "") -> tuple[int, str, dict | None]:
    browsers = (snapshot or {}).get("browsers") or []
    if browsers:
        chosen = None
        if preferred_browser:
            pb = preferred_browser.lower()
            chosen = next((b for b in browsers if pb in b["browser"].lower()), None)
        if not chosen:
            chosen = next((b for b in browsers if b["state"] == "ACTIVE"), None) or next((b for b in browsers if b["state"] == "OPEN"), None) or browsers[0]
        _focus_hwnd(chosen["hwnd"])
        return chosen["hwnd"], chosen["window_title"], chosen

    markers = ("brave", "google chrome", "chrome", "microsoft edge", "mozilla firefox", "firefox")
    for hwnd, title in _enum_visible_windows():
        if any(b in title.lower() for b in markers):
            _focus_hwnd(hwnd)
            return hwnd, title, None
    return 0, "", None


def _scan_browser_tabs_uia(window_title: str) -> list[dict]:
    if not HAS_UIA:
        return []
    sw = max(800, get_screen_metrics()[0])
    clean_win = re.sub(r"\s*-\s*(?:google\s+chrome|brave|microsoft\s+edge|mozilla\s+firefox).*$", "", (window_title or "").lower(), flags=re.I).strip()
    tabs, seen = [], set()
    try:
        with auto.UIAutomationInitializerInThread():
            tab_strip = None
            for px in (80, 180, 300, 440, 580):
                if px >= sw - 180:
                    break
                curr = auto.ControlFromPoint(px, 18)
                for _ in range(5):
                    if not curr:
                        break
                    if curr.ControlTypeName == "TabControl":
                        tab_strip = curr
                        break
                    if curr.ControlTypeName == "TabItemControl":
                        tab_strip = curr.GetParentControl()
                        break
                    curr = curr.GetParentControl()
                if tab_strip:
                    break
            raw_items = []
            if tab_strip:
                for ch in tab_strip.GetChildren():
                    if ch.ControlTypeName == "TabItemControl":
                        raw_items.append(ch)
                    else:
                        raw_items.extend(s for s in ch.GetChildren() if s.ControlTypeName == "TabItemControl")
            else:
                for px in range(60, sw - 180, 36):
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
                    is_act = False
                    try:
                        sel = tc.GetSelectionItemPattern()
                        is_act = bool(sel and sel.IsSelected)
                    except Exception:
                        pass
                    if not is_act:
                        try:
                            leg = tc.GetLegacyIAccessiblePattern()
                            is_act = bool(leg and (int(leg.State) & 0x2))
                        except Exception:
                            pass
                    if not is_act and clean_win:
                        tl = t_name.lower()
                        is_act = (clean_win[:16] in tl) or (tl[:16] in clean_win)
                    tabs.append({"title": t_name, "url": "", "cx": int((r.left + r.right) / 2), "cy": int((r.top + r.bottom) / 2), "is_active": is_act})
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
    q_toks = [tok for tok in re.split(r"\W+", q) if len(tok) >= 2]
    h_toks = [tok for tok in re.split(r"\W+", haystack) if len(tok) >= 2]
    if q_toks and h_toks:
        hits = sum(1 for qt in q_toks if any(qt in ht or ht in qt for ht in h_toks))
        if hits == len(q_toks):
            return 0.90
        if hits > 0:
            return 0.65 * (hits / len(q_toks))
    best = difflib.SequenceMatcher(None, q, raw_title).ratio()
    words = raw_title.split()
    nq = max(1, len(q.split()))
    for ws in (nq, nq + 1):
        for i in range(max(1, len(words) - ws + 1)):
            best = max(best, difflib.SequenceMatcher(None, q, " ".join(words[i:i + ws])).ratio())
    return best


def _switch_to_site_tab(site_key: str, snapshot: dict | None = None, preferred_browser: str = "") -> str | None:
    """Switches to an already-open tab matching site_key (CDP first, then UIA). Returns tab title or None."""
    if not preferred_browser:
        for ct in _cdp_get_tabs():
            if _score_tab_match(site_key, {"title": ct.get("title", ""), "url": ct.get("url", "")}) >= 0.70:
                if _cdp_activate_tab(ct["id"]):
                    _ensure_browser_foreground(snapshot, preferred_browser=preferred_browser)
                    return ct.get("title") or site_key

    hwnd, win_title, browser_entry = _ensure_browser_foreground(snapshot, preferred_browser=preferred_browser)
    if not hwnd or (preferred_browser and browser_entry and preferred_browser not in browser_entry["browser"].lower()):
        return None
    cached = [t for t in ((browser_entry or {}).get("tabs") or []) if t.get("cx") and t.get("cy")]
    for tab_src in (cached, _scan_browser_tabs_uia(win_title)):
        if not tab_src:
            continue
        scored = sorted(((_score_tab_match(site_key, t), t) for t in tab_src), key=lambda x: -x[0])
        if scored and scored[0][0] >= 0.55:
            best = scored[0][1]
            _click_point(best["cx"], best["cy"], Button.left, settle=0.20)
            return best["title"]
    return None


def _navigate_in_current_tab(url: str) -> None:
    _send_ctrl_shortcut("l")
    time.sleep(0.14)
    _paste_text(url, press_enter=True, clear_first=True)


_UNSAFE_URL_RE = re.compile(r'[&|;`><\r\n"]')


def _validate_http_url(url: str) -> str:
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")) or _UNSAFE_URL_RE.search(u):
        raise ValueError(f"Blocked invalid or unsafe URL: {u!r}")
    return u


def _resolve_browser_exe(browser_key: str = "") -> tuple[str | None, list[str]]:
    b = BROWSER_EXE_MAP.get((browser_key or "").strip().lower(), (browser_key or "").strip().lower() or "brave")
    exe_table = {
        "brave": ("brave.exe", [
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"BraveSoftware\Brave-Browser\Application\brave.exe"),
            os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"BraveSoftware\Brave-Browser\Application\brave.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), r"BraveSoftware\Brave-Browser\Application\brave.exe"),
        ]),
        "chrome": ("chrome.exe", [
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"Google\Chrome\Application\chrome.exe"),
            os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"Google\Chrome\Application\chrome.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
        ]),
        "msedge": ("msedge.exe", [
            os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"Microsoft\Edge\Application\msedge.exe"),
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"Microsoft\Edge\Application\msedge.exe"),
        ]),
        "firefox": ("firefox.exe", [
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"Mozilla Firefox\firefox.exe"),
            os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"Mozilla Firefox\firefox.exe"),
        ]),
    }
    exe_name, candidates = exe_table.get(b, exe_table["brave"])
    flags = [] if exe_name == "firefox.exe" else [f"--remote-debugging-port={CDP_PORT}", "--force-renderer-accessibility"]
    hit = shutil.which(exe_name) or shutil.which(os.path.splitext(exe_name)[0])
    if hit and os.path.isfile(hit):
        return hit, flags
    for reg_root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(reg_root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}") as k:
                val, _ = winreg.QueryValueEx(k, "")
                cand = str(val or "").strip().strip('"')
                if cand and os.path.isfile(cand):
                    return cand, flags
        except Exception:
            continue
    for cand in candidates:
        if cand and os.path.isfile(cand):
            return cand, flags
    return None, flags


def _launch_browser_url(url: str, browser_key: str = "") -> None:
    global _CDP_DOWN_UNTIL
    safe_url = _validate_http_url(url)
    _CDP_DOWN_UNTIL = 0.0
    exe, flags = _resolve_browser_exe(browser_key)
    if exe:
        subprocess.Popen([exe, *flags, safe_url], shell=False)
    else:
        os.startfile(safe_url)


# =====================================================================
# 4. CORE TOOL IMPLEMENTATIONS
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
            return f"ERROR: '{raw_url}' looks like a file/folder path — use open_folder instead."
        url = raw_url if raw_url.startswith(("http://", "https://")) else "https://" + raw_url
        url = re.sub(r"https?://(?:www\.)?amazon\.com\b", "https://www.amazon.in", url, flags=re.I)
        if "." not in url.split("://", 1)[-1].split("/", 1)[0]:
            return f"ERROR: '{raw_url}' is not a valid domain name."
        preferred_browser = str(args.get("browser", "")).strip().lower()
        site_key = app or re.sub(r"^https?://(?:www\.)?", "", url).split(".")[0].split("/")[0].lower()

        if site_key:
            switched = _switch_to_site_tab(site_key, snapshot=snapshot, preferred_browser=preferred_browser)
            if switched:
                update_memory_state(last_site=site_key)
                return f"Switched to existing '{switched}' tab."

        try:
            _launch_browser_url(url, preferred_browser)
        except ValueError as e:
            return f"ERROR: {e}"
        update_memory_state(last_site=site_key)
        return f"Opened {url}."

    if action == "open":
        matched_wins = _find_app_windows_from_snapshot(app, snapshot, app_info=app_info)
        if matched_wins:
            w = matched_wins[0]
            _focus_hwnd(w["hwnd"])
            return f"{'Restored and focused' if w.get('is_minimized') else 'Switched to'} '{w['title']}' ({w['exe']})."
        if app in BROWSER_EXE_MAP:
            exe, flags = _resolve_browser_exe(app)
            if exe:
                subprocess.Popen([exe, *flags], shell=False)
                return f"Launched '{app}'."
        cmd = APP_LAUNCH_MAP.get(app)
        if cmd:
            if cmd.startswith("ms-") or cmd.endswith(":"):
                os.startfile(cmd)
            else:
                subprocess.Popen(f'start "" {cmd}', shell=True)
            return f"Launched '{app}'."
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
            return f"'{app_info['name'] if app_info else (raw_app or app)}' is already closed."
        relaunch_cmd = APP_LAUNCH_MAP.get(app) or (app_info.get("launch", "") if app_info else "")
        if matched_wins:
            for w in matched_wins:
                ctypes.windll.user32.PostMessageW(w["hwnd"], 0x0010, 0, 0)
            time.sleep(0.25)
            protected_exes = {"brave.exe", "chrome.exe", "msedge.exe", "firefox.exe", "explorer.exe", "applicationframehost.exe", "powershell.exe", "cmd.exe"}
            for w in matched_wins:
                if ctypes.windll.user32.IsWindow(w["hwnd"]) and w["exe"] not in protected_exes:
                    subprocess.run(f'taskkill /PID {w["pid"]} /F >nul 2>&1', shell=True)
            if relaunch_cmd:
                log_reversible_action("close_app", f"Closed {app}", "relaunch_app", relaunch_cmd)
            return f"Closed '{app_info['name'] if app_info else app}' ({len(matched_wins)} window(s))."
        for exe in APP_CLOSE_MAP.get(app, []):
            subprocess.run(f'taskkill /IM "{exe}" /F >nul 2>&1', shell=True)
        if relaunch_cmd:
            log_reversible_action("close_app", f"Closed {app}", "relaunch_app", relaunch_cmd)
        return f"Closed '{app}'."

    return f"ERROR: Unknown app_control action '{action}'."


def _exec_run_terminal_command(args: dict, full_payload: dict) -> str:
    cmd = str(args.get("command", "")).strip()
    if not cmd:
        return "ERROR: No terminal command provided."
    if DANGEROUS_CMD_PATTERN.search(cmd) and not bool(args.get("_confirmed", False)):
        return _save_confirmation(full_payload, f"Terminal command '{cmd}' looks destructive and requires confirmation.")
    try:
        if shutil.which("wt"):
            subprocess.Popen(["wt.exe", "powershell.exe", "-NoExit", "-Command", cmd])
            return f"Opened Windows Terminal and ran: {cmd}"
        subprocess.Popen(["powershell.exe", "-NoExit", "-Command", cmd], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        return f"Opened PowerShell and ran: {cmd}"
    except Exception as e:
        return f"ERROR: Failed to run '{cmd}': {e}"


def _exec_window_layout(args: dict, snapshot: dict | None = None) -> str:
    action = str(args.get("action", "")).strip().lower()
    show_map = {
        "minimize": (6, "Minimized"),
        "maximize": (3, "Maximized"),
        "restore": (9, "Restored"),
    }
    hwnd = int(((snapshot or {}).get("active_window") or {}).get("hwnd") or 0)
    if not hwnd:
        try:
            hwnd = int(ctypes.windll.user32.GetForegroundWindow() or 0)
        except Exception:
            hwnd = 0
    yt_player_actions = ("fullscreen", "theater_mode", "next_video", "captions", "restart", "seek", "set_speed", "speed_up", "speed_down", "play_nth_video")
    if action in yt_player_actions:
        def _focus_media_for_keys() -> bool:
            fg_title = str(((snapshot or {}).get("active_window") or {}).get("title") or "").lower()
            if any(k in fg_title for k in ("brave", "chrome", "edge", "firefox", "youtube", "vlc")):
                return True
            b_hwnd, _, _ = _ensure_browser_foreground(snapshot)
            if not b_hwnd:
                return False
            time.sleep(0.10)
            return True

        cdp_tabs = _cdp_get_tabs()
        yt_watch_tab = next((t for t in cdp_tabs if "youtube.com/watch" in (t.get("url") or "").lower()), None)
        yt_any_tab = yt_watch_tab or next((t for t in cdp_tabs if "youtube.com" in (t.get("url") or "").lower()), None)

        if action == "play_nth_video":
            idx = max(1, min(5, int(args.get("value") or 1)))
            restart = bool(args.get("restart", False))
            if yt_any_tab:
                js = (
                    "(function(){const all=Array.from(document.querySelectorAll("
                    "'ytd-search ytd-video-renderer a#video-title, ytd-rich-grid-renderer ytd-rich-item-renderer a#video-title, ytd-video-renderer a#video-title'));"
                    "const main=all.filter(a=>!a.closest('ytd-watch-next-secondary-results-renderer, #secondary')&&a.offsetParent!==null);"
                    f"const t=main[{idx - 1}];if(t){{t.scrollIntoView({{block:'center'}});t.click();return 'OK';}}return '';}})();"
                )
                if _cdp_eval_js(js, tab_id=yt_any_tab["id"], user_gesture=True) == "OK":
                    if restart:
                        time.sleep(0.6)
                        _cdp_eval_js(
                            "(function(){const v=document.querySelector('video');if(v){v.currentTime=0;v.play();return 'OK';}return '';})();",
                            tab_id=yt_any_tab["id"],
                            user_gesture=True,
                        )
                    return f"Opened YouTube video #{idx} via CDP" + (" (restarted)." if restart else ".")
            from lane4_gui import run_lane4_task
            goal_str = f"Click video result #{idx} in the center main content"
            if restart:
                goal_str += " and restart it from the beginning"
            return run_lane4_task(goal_str, max_steps=6)

        if action in ("fullscreen", "theater_mode", "next_video", "captions"):
            selector_map = {
                "fullscreen": ".ytp-fullscreen-button",
                "theater_mode": ".ytp-size-button",
                "next_video": ".ytp-next-button",
                "captions": ".ytp-subtitles-button",
            }
            if yt_watch_tab:
                js = f"(function(){{const b=document.querySelector('{selector_map[action]}');if(b){{b.click();return 'OK';}}return '';}})();"
                if _cdp_eval_js(js, tab_id=yt_watch_tab["id"], user_gesture=(action == "fullscreen")) == "OK":
                    return {
                        "fullscreen": "Toggled video fullscreen (CDP).",
                        "theater_mode": "Toggled theater mode (CDP).",
                        "next_video": "Skipped to next video (CDP).",
                        "captions": "Toggled captions (CDP).",
                    }[action]
            if not _focus_media_for_keys():
                return "ERROR: No active browser or media window to control video playback."
            if action == "fullscreen":
                _tap_vk(ord("F"), extended=False)
                return "Toggled video fullscreen."
            if action == "theater_mode":
                _tap_vk(ord("T"), extended=False)
                return "Toggled theater mode."
            if action == "captions":
                _tap_vk(ord("C"), extended=False)
                return "Toggled video captions."
            _send_key_combo(ord("N"), shift=True, extended=False)
            return "Skipped to next video."

        if action == "restart":
            if yt_watch_tab and _cdp_eval_js(
                "(function(){const v=document.querySelector('video');if(v){v.currentTime=0;v.play();return 'OK';}return '';})();",
                tab_id=yt_watch_tab["id"],
                user_gesture=True,
            ) == "OK":
                return "Restarted video from beginning (CDP)."
            if not _focus_media_for_keys():
                return "ERROR: No active browser or media window to restart video."
            _tap_vk(ord("0"), extended=False)
            return "Restarted video from beginning."

        if action == "seek":
            delta = float(args.get("value") if args.get("value") is not None else 10.0)
            if yt_watch_tab and _cdp_eval_js(
                f"(function(){{const v=document.querySelector('video');if(v){{v.currentTime=Math.max(0,v.currentTime+({delta}));return 'OK';}}return '';}})();",
                tab_id=yt_watch_tab["id"],
                user_gesture=True,
            ) == "OK":
                return f"Seeked video {delta:+.0f}s (CDP)."
            if not _focus_media_for_keys():
                return "ERROR: No active browser or media window to seek video."
            steps = max(1, min(6, round(abs(delta) / 10.0)))
            vk_seek = ord("L") if delta >= 0 else ord("J")
            for _ in range(steps):
                _tap_vk(vk_seek, extended=False)
                time.sleep(0.03)
            return f"Seeked video {delta:+.0f}s."

        if action in ("set_speed", "speed_up", "speed_down"):
            if action == "set_speed":
                rate = max(0.25, min(3.0, float(args.get("value") or 1.0)))
                js_sp = f"(function(){{const v=document.querySelector('video');if(v){{v.playbackRate={rate};return String(v.playbackRate);}}return '';}})();"
            elif action == "speed_up":
                js_sp = "(function(){const v=document.querySelector('video');if(v){v.playbackRate=Math.min(3.0,Math.round((v.playbackRate+0.25)*100)/100);return String(v.playbackRate);}return '';})();"
            else:
                js_sp = "(function(){const v=document.querySelector('video');if(v){v.playbackRate=Math.max(0.25,Math.round((v.playbackRate-0.25)*100)/100);return String(v.playbackRate);}return '';})();"
            if yt_watch_tab:
                res_rate = _cdp_eval_js(js_sp, tab_id=yt_watch_tab["id"], user_gesture=True)
                if res_rate:
                    return f"Set video speed to {res_rate}x (CDP)."
            if not _focus_media_for_keys():
                return "ERROR: No active browser or media window to change speed."
            if action == "speed_up":
                _send_key_combo(0xBE, shift=True, extended=False)  # Shift + >
                return "Increased playback speed."
            if action == "speed_down":
                _send_key_combo(0xBC, shift=True, extended=False)  # Shift + <
                return "Decreased playback speed."
            return "ERROR: Exact playback rate requires Brave/Chrome CDP (try speed up / slow down)."
    if action in show_map:
        if not hwnd:
            return "No active window."
        code, verb = show_map[action]
        ctypes.windll.user32.ShowWindow(hwnd, code)
        return f"{verb} active window."
    combos = {
        "snap_left": (VK_LEFT, dict(win=True, extended=True), "Snapped window left."),
        "snap_right": (VK_RIGHT, dict(win=True, extended=True), "Snapped window right."),
        "show_desktop": (ord("D"), dict(win=True), "Toggled Show Desktop."),
        "close_window": (VK_F4, dict(alt=True), "Closed active window."),
        "switch_window": (VK_TAB, dict(alt=True), "Switched window."),
        "task_view": (VK_TAB, dict(win=True), "Opened Task View."),
        "next_desktop": (VK_RIGHT, dict(ctrl=True, win=True, extended=True), "Next virtual desktop."),
        "prev_desktop": (VK_LEFT, dict(ctrl=True, win=True, extended=True), "Previous virtual desktop."),
        "new_desktop": (ord("D"), dict(ctrl=True, win=True), "Created new virtual desktop."),
        "close_desktop": (VK_F4, dict(ctrl=True, win=True), "Closed virtual desktop."),
    }
    if action in combos:
        vk, kw, msg = combos[action]
        _send_key_combo(vk, **kw)
        return msg
    return f"ERROR: Unknown window_layout action '{action}'."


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
        _send_ctrl_shortcut("tab", shift=False)
        return "Switched to next tab."
    if action == "prev_tab":
        _send_ctrl_shortcut("tab", shift=True)
        return "Switched to previous tab."
    if action == "new_tab":
        _send_ctrl_shortcut("t")
        return "Opened new tab."
    if action == "reopen_tab":
        _send_ctrl_shortcut("t", shift=True)
        return "Reopened last closed tab."
    if action == "zoom_in":
        _send_key_combo(0xBB, ctrl=True, extended=False)
        return "Zoomed browser in."
    if action == "zoom_out":
        _send_key_combo(0xBD, ctrl=True, extended=False)
        return "Zoomed browser out."
    if action == "zoom_reset":
        _send_key_combo(ord("0"), ctrl=True, extended=False)
        return "Reset browser zoom."
    if action in ("go_back", "back"):
        _send_key_combo(VK_LEFT, alt=True, extended=True)
        return "Navigated back."
    if action in ("go_forward", "forward"):
        _send_key_combo(VK_RIGHT, alt=True, extended=True)
        return "Navigated forward."
    if action in ("refresh", "reload"):
        _tap_vk(VK_F5, extended=False)
        return "Refreshed page."
    if action == "close_tab":
        _send_ctrl_shortcut("w")
        log_reversible_action("close_tab", "Closed current tab", "reopen_tab", "1")
        return "Closed current tab."

    # CDP fast-path for named switch/close when no specific non-CDP browser was requested
    if action in ("switch_tab", "close_named_tab") and target and not preferred_browser:
        cdp_tabs = _cdp_get_tabs()
        if cdp_tabs:
            scored = sorted(((_score_tab_match(target, {"title": t.get("title", ""), "url": t.get("url", "")}), t) for t in cdp_tabs), key=lambda x: -x[0])
            if scored and scored[0][0] >= 0.60:
                best = scored[0][1]
                if action == "switch_tab" and _cdp_activate_tab(best["id"]):
                    return f"CDP switched to tab '{best.get('title')}'."
                if action == "close_named_tab" and _cdp_close_tab(best["id"]):
                    log_reversible_action("close_named_tab", f"Closed '{best.get('title')}'", "reopen_tab", "1")
                    return f"CDP closed tab '{best.get('title')}'."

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
            log_reversible_action("close_prev_tab", f"Closed '{prev_t['title']}'", "reopen_tab", "1")
            return f"Closed previous tab '{prev_t['title']}'."
        _send_ctrl_shortcut("tab", shift=True)
        time.sleep(0.10)
        _send_ctrl_shortcut("w")
        log_reversible_action("close_prev_tab", "Closed previous tab", "reopen_tab", "1")
        return "Closed previous tab."

    if action == "close_next_tab":
        if tabs and active_idx is not None:
            if active_idx >= len(tabs) - 1:
                return "There is no next tab to the right of the active tab."
            next_t = tabs[active_idx + 1]
            _click_point(next_t["cx"], next_t["cy"], button=Button.middle, settle=0.18)
            log_reversible_action("close_next_tab", f"Closed '{next_t['title']}'", "reopen_tab", "1")
            return f"Closed next tab '{next_t['title']}'."
        _send_ctrl_shortcut("tab", shift=False)
        time.sleep(0.10)
        _send_ctrl_shortcut("w")
        time.sleep(0.10)
        _send_ctrl_shortcut("tab", shift=True)
        log_reversible_action("close_next_tab", "Closed next tab", "reopen_tab", "1")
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
            keep_ids = {t["index"] for s, t in scored if s >= max(0.75, best_score - 0.08)}
            keep_names = [t["title"] for t in tabs if t["index"] in keep_ids]
            to_close = sorted((t for t in tabs if t["index"] not in keep_ids), key=lambda t: -t["cx"])
            for t in to_close:
                _click_point(t["cx"], t["cy"], button=Button.middle, settle=0.18)
            kept = next(t for t in tabs if t["index"] in keep_ids)
            _click_point(kept["cx"], kept["cy"], button=Button.left, settle=0.15)
            if to_close:
                log_reversible_action("close_other_tabs", f"Closed {len(to_close)} tabs", "reopen_tab", str(len(to_close)))
            return f"Closed {len(to_close)} tab(s); kept '{', '.join(keep_names)}'."
        if active_idx is None:
            return "Safety Abort: Could not verify which tab is currently active."
        keep_t = tabs[active_idx]
        to_close = sorted((t for t in tabs if t["index"] != active_idx), key=lambda t: -t["cx"])
        for t in to_close:
            _click_point(t["cx"], t["cy"], button=Button.middle, settle=0.18)
        if to_close:
            log_reversible_action("close_other_tabs", f"Closed {len(to_close)} other tabs", "reopen_tab", str(len(to_close)))
        return f"Closed {len(to_close)} other tab(s); kept active tab '{keep_t['title']}'."

    if action in ("close_named_tab", "switch_tab"):
        if not tabs or not target:
            return f"Could not locate tab '{target}'."
        scored = sorted(((_score_tab_match(target, t), t) for t in tabs), key=lambda x: -x[0])
        if scored[0][0] < 0.55:
            return f"No open tab matched '{target}'."
        best_t = scored[0][1]
        if action == "close_named_tab":
            _click_point(best_t["cx"], best_t["cy"], button=Button.middle, settle=0.18)
            log_reversible_action("close_named_tab", f"Closed '{best_t['title']}'", "reopen_tab", "1")
            return f"Closed tab '{best_t['title']}'."
        _click_point(best_t["cx"], best_t["cy"], button=Button.left, settle=0.18)
        return f"Switched to tab '{best_t['title']}'."

    return f"ERROR: Unknown browser_tab_control action '{action}'."


def _exec_youtube_search(args: dict, snapshot: dict | None = None) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        return "ERROR: Empty YouTube search query."
    browser = str(args.get("browser") or "").strip().lower()
    url = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query})

    cdp_hit = None if browser else _cdp_navigate_site("youtube", url)
    if cdp_hit:
        msg = f"CDP searched YouTube in existing '{cdp_hit}' tab for '{query}'."
    else:
        switched = _switch_to_site_tab("youtube", snapshot=snapshot, preferred_browser=browser)
        if switched:
            _navigate_in_current_tab(url)
            msg = f"Searched YouTube in existing '{switched}' tab for '{query}'."
        else:
            _launch_browser_url(url, browser)
            msg = f"Opened YouTube search for '{query}'."

    update_memory_state(last_site="youtube")
    pb = get_pushback_context()
    return f"{msg} (Reminder: {pb})" if pb else msg


def _exec_google_search(args: dict, snapshot: dict | None = None) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        return "ERROR: Empty Google search query."
    browser = str(args.get("browser") or "").strip().lower()
    url = "https://www.google.com/search?" + urllib.parse.urlencode({"q": query})
    cdp_hit = None if browser else _cdp_navigate_site("google", url)
    if cdp_hit:
        return f"CDP searched Google in existing '{cdp_hit}' tab for '{query}'."
    switched = _switch_to_site_tab("google", snapshot=snapshot, preferred_browser=browser)
    if switched:
        _navigate_in_current_tab(url)
        return f"Searched Google in existing tab for '{query}'."
    _launch_browser_url(url, browser)
    return f"Opened Google search for '{query}'."


def _send_gmail_smtp(to: str, subject: str, body: str) -> str | None:
    """Zero-browser background Gmail send when GMAIL_USER + GMAIL_APP_PASSWORD are in .env."""
    user = (os.getenv("GMAIL_USER") or "").strip()
    app_pw = (os.getenv("GMAIL_APP_PASSWORD") or "").replace(" ", "").strip()
    if not user or not app_pw:
        return None
    import smtplib
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=12) as srv:
        srv.login(user, app_pw)
        srv.send_message(msg)
    return f"Sent email to {to} via Gmail SMTP (background)."


def _exec_gmail_compose(args: dict) -> str:
    to = str(args.get("to") or "").strip()
    if not to:
        return "ERROR: gmail_compose requires a recipient email ('to')."
    subject = str(args.get("subject") or "")
    body = str(args.get("body") or "")
    auto_send = bool(args.get("auto_send", True))

    if auto_send:
        try:
            smtp_res = _send_gmail_smtp(to, subject, body)
            if smtp_res:
                return smtp_res
        except Exception as e:
            return f"ERROR: Gmail SMTP failed ({e}). Check GMAIL_USER/GMAIL_APP_PASSWORD in .env."

    url = "https://mail.google.com/mail/?" + urllib.parse.urlencode({"view": "cm", "fs": "1", "to": to, "su": subject, "body": body})
    _launch_browser_url(url, "brave")
    if not auto_send:
        return f"Opened pre-filled Gmail draft to {to}."

    from lane4_gui import wait_for_window_ready, run_lane4_task
    wait_for_window_ready(title_substr="gmail", label_hint="send", timeout=12.0)

    gmail_tab = next((t for t in _cdp_get_tabs() if "mail.google.com" in (t.get("url") or "").lower()), None)
    if gmail_tab:
        js = (
            "(function(){const b=document.querySelector('[aria-label^=\"Send\"][role=\"button\"],[data-tooltip^=\"Send\"]');"
            "if(b){b.click();return 'SENT';}return '';})();"
        )
        if _cdp_eval_js(js, tab_id=gmail_tab["id"]) == "SENT":
            return f"Sent email to {to} via Gmail CDP (cursor-free)."

    return run_lane4_task(f"Click the Send button to send the open email draft to {to}", max_steps=4)




def fetch_live_web_snippets(query: str) -> str:
    """Fetches live DuckDuckGo snippets silently (~0.4s) without opening a browser tab."""
    q = (query or "").strip()
    if not q:
        return "ERROR: Empty web_search query."
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    html_status = None
    try:
        url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(q)}"
        res = requests.get(url, headers=headers, timeout=4.0)
        html_status = res.status_code
        if res.status_code == 200:
            snips = re.findall(r'class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|div|span)>', res.text, flags=re.S)
            clean = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip() for s in snips[:4]]
            clean = [c for c in clean if c]
            if clean:
                return " | ".join(clean)[:1100]
    except Exception as e:
        html_status = f"ERR:{e}"

    try:
        api_url = f"https://api.duckduckgo.com/?q={urllib.parse.quote_plus(q)}&format=json&no_html=1&skip_disambig=1"
        jr = requests.get(api_url, headers=headers, timeout=3.5)
        if jr.status_code == 200:
            data = jr.json()
            parts = []
            for k in ("Answer", "AbstractText", "Definition"):
                val = str(data.get(k) or "").strip()
                if val:
                    parts.append(val)
            for rt in (data.get("RelatedTopics") or [])[:3]:
                if isinstance(rt, dict) and rt.get("Text"):
                    parts.append(str(rt["Text"]).strip())
            if parts:
                return " | ".join(parts)[:1100]
    except Exception as e:
        if isinstance(html_status, str) and html_status.startswith("ERR:"):
            return f"ERROR: Silent web_search failed: {e}"

    if html_status not in (None, 200):
        return f"NOT_FOUND: No live web snippets returned (HTTP {html_status})."
    return "NOT_FOUND: No live web snippets returned."


def _find_ecommerce_button_by_pixel_color(sw: int, sh: int, prefer_buy_now: bool = False) -> tuple[int, int, str] | None:
    try:
        import mss
        from PIL import Image
        lx, ty, cw, ch = int(sw * 0.48), int(sh * 0.17), int(sw * 0.49), int(sh * 0.78)
        with mss.MSS() as sct:
            shot = sct.grab({"left": lx, "top": ty, "width": cw, "height": ch})
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        scale = 4
        small = img.resize((max(1, img.width // scale), max(1, img.height // scale)))
        px = small.load()
        y_rows, o_rows = {}, {}
        for y in range(small.height):
            yxs, oxs = [], []
            for x in range(small.width):
                r, g, b = px[x, y]
                if r > 225 and 185 <= g <= 232 and b < 65 and (r - b) > 170:
                    yxs.append(x)
                elif r > 230 and 100 <= g <= 180 and b < 55 and (r - g) > 55:
                    oxs.append(x)
            if len(yxs) >= 7 and (max(yxs) - min(yxs)) < 95:
                y_rows[y] = (min(yxs), max(yxs))
            if len(oxs) >= 7 and (max(oxs) - min(oxs)) < 95:
                o_rows[y] = (min(oxs), max(oxs))
        rows = o_rows if (prefer_buy_now and o_rows) else (y_rows or o_rows)
        label = "Buy Now (Orange Button)" if rows is o_rows else "Add to Cart (Yellow Button)"
        if not rows:
            return None
        ys = sorted(rows)
        best, curr = [], [ys[0]]
        for y in ys[1:]:
            if y - curr[-1] <= 2:
                curr.append(y)
            else:
                best = curr if len(curr) > len(best) else best
                curr = [y]
        best = curr if len(curr) > len(best) else best
        if len(best) < 2:
            return None
        my = best[len(best) // 2]
        x1, x2 = rows[my]
        return lx + int(((x1 + x2) // 2) * scale), ty + int(my * scale), label
    except Exception:
        return None


def _exec_add_to_cart(args: dict, active_window: str = "") -> str:
    prefer_buy = bool(args.get("buy_now", False))
    if prefer_buy and not bool(args.get("_confirmed", False)):
        return _save_confirmation({"skill": "add_to_cart", "args": {"buy_now": True, "_confirmed": True}}, "Clicking Buy Now can trigger checkout. Proceed?")

    if _cdp_get_tabs():
        sel = "'#buy-now-button'" if prefer_buy else "'#add-to-cart-button','input[name=\"submit.add-to-cart\"]','button[name=\"submit.add-to-cart\"]','button._2KpZ6l._2U9uOA._3v1-ww'"
        js = f"(function(){{for(const s of [{sel}]){{const e=document.querySelector(s);if(e){{e.scrollIntoView({{block:'center'}});e.click();return 'CDP:'+(e.value||e.innerText||s);}}}}return '';}})();"
        res = _cdp_eval_js(js, active_window)
        if res and res.startswith("CDP:"):
            log_reversible_action("add_to_cart", f"Clicked {res[4:]}", "browser_back", "")
            return f"CDP clicked '{res[4:]}'."

    sw, sh = get_screen_metrics()
    for _ in range(4):
        hit = _find_ecommerce_button_by_pixel_color(sw, sh, prefer_buy_now=prefer_buy)
        if hit:
            bx, by, lbl = hit
            _click_point(bx, by, settle=0.5, smooth=True)
            log_reversible_action("add_to_cart", f"Clicked {lbl}", "browser_back", "")
            return f"Clicked '{lbl}' at ({bx}, {by})."
        _precision_trackpad_scroll("down", 4, sw, sh)
        time.sleep(0.35)
    return "ERROR: Could not locate the Add to Cart button on screen."


def _exec_read_screen_text(args: dict, active_window: str = "") -> str:
    sw, sh = get_screen_metrics()
    _click_point(int(sw * 0.35), int(sh * 0.45), settle=0.18, smooth=True)
    _send_ctrl_shortcut("a")
    time.sleep(0.20)
    _send_ctrl_shortcut("c")
    time.sleep(0.30)
    mouse.click(Button.left, 1)
    copied = _get_clipboard_text()
    if not copied and HAS_UIA:
        collected = []
        deadline = time.perf_counter() + 1.1
        try:
            with auto.UIAutomationInitializerInThread():
                fg = auto.GetForegroundControl()
                q = [(fg, 0)] if fg else []
                while q and len(" ".join(collected)) < 3500 and time.perf_counter() < deadline:
                    ctrl, d = q.pop(0)
                    if d > 12:
                        continue
                    try:
                        if ctrl.ControlTypeName in ("TextControl", "DocumentControl", "EditControl"):
                            txt = (ctrl.Name or "").strip()
                            if len(txt) > 20 and txt not in collected:
                                collected.append(txt)
                        for ch in ctrl.GetChildren()[:25]:
                            q.append((ch, d + 1))
                    except Exception:
                        continue
        except Exception:
            pass
        copied = " ".join(" ".join(collected).split())

    lines = [" ".join(ln.split()) for ln in copied.splitlines() if ln.strip()]
    clean = "\n".join(lines)
    if not clean:
        return "ERROR: Screen text extraction failed or page is empty."
    append_workspace(active_window or "Active Window", clean)
    if bool(args.get("pin_only", False)):
        return f"Pinned {len(clean)} characters from '{active_window or 'screen'}' to workspace."
    return f"[SYSTEM_SCREEN_DATA] {clean[:3500]}"


def _pycaw_volume(percent: int | None = None, mute_state: bool | None = None) -> str | None:
    com_inited = False
    try:
        try:
            import comtypes
            comtypes.CoInitialize()
            com_inited = True
        except Exception:
            pass
        from pycaw.pycaw import AudioUtilities
        dev = AudioUtilities.GetSpeakers()
        if percent is not None:
            lvl = max(0, min(100, int(percent)))
            if hasattr(dev, "volume_percent"):
                dev.volume_percent = lvl
            else:
                dev.EndpointVolume.SetMasterVolumeLevelScalar(lvl / 100.0, None)
            return f"Set volume to {lvl}%."
        if mute_state is not None:
            dev.EndpointVolume.SetMute(1 if mute_state else 0, None)
            return f"Master audio {'muted' if mute_state else 'unmuted'}."
    except ImportError:
        return None
    except Exception as e:
        return f"ERROR: pycaw error: {e}"
    finally:
        if com_inited:
            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass
    return None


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
            return "ERROR: set_volume requires a percentage (0-100)."
        res = _pycaw_volume(percent=int(value))
        return res if res is not None else "ERROR: Exact volume requires pycaw."
    if action == "mute":
        return _pycaw_volume(mute_state=True) or (_tap_vk(VK_VOLUME_MUTE) or "Toggled mute.")
    if action == "unmute":
        return _pycaw_volume(mute_state=False) or (_tap_vk(VK_VOLUME_MUTE) or "Toggled unmute.")
    if action == "next_track":
        _tap_vk(VK_MEDIA_NEXT_TRACK)
        return "Next media track."
    if action == "prev_track":
        _tap_vk(VK_MEDIA_PREV_TRACK)
        return "Previous media track."
    if action == "play_pause":
        _tap_vk(VK_MEDIA_PLAY_PAUSE)
        return "Toggled media playback."
    return f"ERROR: Unknown audio_control action '{action}'."


def _exec_display_control(args: dict) -> str:
    action = str(args.get("action", "")).strip().lower()
    value = args.get("value")
    if action in ("dark_mode", "light_mode"):
        val = 0 if action == "dark_mode" else 1
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, val)
            winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, val)
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 1000, None)
        return f"Switched Windows theme to {'Dark' if val == 0 else 'Light'} Mode."
    if action in ("brightness_up", "brightness_down", "set_brightness"):
        try:
            import screen_brightness_control as sbc
            if action == "set_brightness" and value is not None:
                lvl = max(0, min(100, int(value)))
                sbc.set_brightness(lvl)
                return f"Set screen brightness to {lvl}%."
            curr_l = sbc.get_brightness()
            curr = curr_l[0] if isinstance(curr_l, list) and curr_l else 50
            delta = int(value) if isinstance(value, (int, float)) else 15
            new_lvl = max(5, min(100, curr + delta if action == "brightness_up" else curr - delta))
            sbc.set_brightness(new_lvl)
            return f"Adjusted brightness from {curr}% to {new_lvl}%."
        except Exception as e:
            return f"ERROR: Brightness control failed: {e}"
    return f"ERROR: Unknown display_control action '{action}'."


def _exec_radio_control(args: dict, snapshot: dict | None = None) -> str:
    rk = {"bluetooth": "Bluetooth", "wifi": "WiFi", "wi-fi": "WiFi"}.get(str(args.get("radio", "")).strip().lower())
    rs = {"on": "On", "off": "Off"}.get(str(args.get("state", "")).strip().lower())
    if not rk or not rs:
        return f"ERROR: Invalid radio_control args: {args}"
    curr = ((snapshot or {}).get("radios") or {}).get("bluetooth" if rk == "Bluetooth" else "wifi", "Unknown")
    if curr.lower() == rs.lower():
        return f"{rk} is already {curr}."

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
$target = $radios | Where-Object {{ $_.Kind -eq '{rk}' }} | Select-Object -First 1
if (-not $target) {{ Write-Output "NO_RADIO_FOUND:{rk}"; exit 1 }}
$res = Await ($target.SetStateAsync('{rs}')) ([Windows.Devices.Radios.RadioAccessStatus])
if ($res -ne 'Allowed') {{ Write-Output "SET_DENIED:$res"; exit 1 }}
Start-Sleep -Milliseconds 300
Write-Output "OK:{rk}:$($target.State.ToString())"
"""
    encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (proc.stdout or "").strip()
        if out.startswith("OK:"):
            return f"{rk} radio is now {out.split(':')[-1]}."
        return f"ERROR: Radio toggle failed ({out or (proc.stderr or '').strip()[:120]})."
    except Exception as e:
        return f"ERROR: Radio toggle failed: {e}"


def _exec_system_settings(args: dict) -> str:
    target = str(args.get("target", "settings")).strip().lower().replace(" ", "_")
    entry = SYSTEM_URI_MAP.get(target)
    if not entry:
        return f"ERROR: Unknown system_settings target '{target}'."
    kind, val = entry
    if kind == "uri":
        os.startfile(val)
    else:
        subprocess.Popen(f'start "" {val}', shell=True)
    return f"Opened '{target}' ({val})."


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

    if action in ("sleep", "restart", "shutdown"):
        if not confirmed:
            return _save_confirmation(full_payload, f"Destructive action '{action}' requires confirmation.")
        if action == "sleep":
            ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
            return "Putting laptop to sleep."
        subprocess.Popen("shutdown /r /t 2" if action == "restart" else "shutdown /s /t 2", shell=True)
        return f"{'Restarting' if action == 'restart' else 'Shutting down'} laptop in 2 seconds."

    ctrl_map = {
        "copy": ("C", "Copied (Ctrl+C)."), "paste": ("V", "Pasted (Ctrl+V)."),
        "cut": ("X", "Cut (Ctrl+X)."), "select_all": ("A", "Selected all (Ctrl+A)."),
        "save": ("S", "Saved (Ctrl+S)."), "find": ("F", "Opened Find (Ctrl+F)."),
        "undo_typing": ("Z", "Undo (Ctrl+Z)."), "redo_typing": ("Y", "Redo (Ctrl+Y)."),
    }
    if action in ctrl_map:
        ch, msg = ctrl_map[action]
        _send_ctrl_shortcut(ch)
        return msg
    return f"ERROR: Unknown power_and_utility action '{action}'."


# =====================================================================
# 5. UNIFIED DISPATCHER (COMPATIBLE WITH OLD & NEW CALLERS)
# =====================================================================
def execute_skill(skill_payload: dict, snapshot: dict | str | None = None, ui_elements: list[dict] | None = None) -> str:
    """Executes any JARVIS skill. Accepts either snapshot dict or legacy (active_window, ui_elements)."""
    active_window = ""
    if isinstance(snapshot, str):
        active_window = snapshot
        snapshot = None
    elif isinstance(snapshot, dict):
        active_window = str((snapshot.get("active_window") or {}).get("title") or "")

    try:
        skill = str(skill_payload.get("skill", "")).strip().lower().replace("-", "_").replace(" ", "_")
        args = skill_payload.get("args") or {}
        if not isinstance(args, dict):
            args = {}

        # Confirmation gate
        if skill == "confirm_action":
            pending = _pop_confirmation()
            if not pending:
                return "No pending action to confirm."
            pending.setdefault("args", {})["_confirmed"] = True
            return execute_skill(pending, snapshot=snapshot)
        if skill == "cancel_action":
            _pop_confirmation()
            return "Pending action cancelled."

        # File tools (file_ops_test.py)
        if skill == "search_filesystem":
            return search_filesystem(str(args.get("query", "")), item_type=str(args.get("item_type", "any")), folder_hint=str(args.get("folder_hint", "")))
        if skill == "search_file_content":
            return search_file_content(str(args.get("query", "")), folder_hint=str(args.get("folder_hint", "")))
        if skill == "read_file":
            return read_file(str(args.get("file_path", "")), start_char=int(args.get("start_char", 0) or 0))
        if skill == "write_file":
            return write_file(str(args.get("file_path", "")), str(args.get("content", "")), mode=str(args.get("mode", "create")), overwrite=bool(args.get("overwrite", False)))
        if skill == "list_folder":
            return list_folder(str(args.get("folder_path", "")))
        if skill == "open_folder":
            return open_folder(str(args.get("folder_path", "")))
        if skill == "create_folder":
            return create_folder(str(args.get("folder_path", "")))
        if skill == "copy_item":
            return copy_item(str(args.get("source_path", "")), str(args.get("dest_folder", "")), overwrite=bool(args.get("overwrite", False)))
        if skill == "move_item":
            return move_item(str(args.get("source_path", "")), str(args.get("dest_folder", "")), overwrite=bool(args.get("overwrite", False)))
        if skill == "trash_item":
            tgt = str(args.get("target_path", ""))
            if not bool(args.get("confirmed", False)):
                return _save_confirmation({"skill": "trash_item", "args": {"target_path": tgt, "confirmed": True}}, f"Moving '{tgt}' to the Windows Recycle Bin requires confirmation.")
            return trash_item(tgt)
        if skill == "check_disk_space":
            return check_disk_space()

        # Core OS & Browser tools
        if skill in ("app_control", "launch_app", "close_app", "open_website"):
            mapped = dict(args)
            if skill == "launch_app":
                mapped["action"] = "open"
            elif skill == "close_app":
                mapped["action"] = "close"
            elif skill == "open_website":
                mapped["action"] = "open_site"
            return _exec_app_control(mapped, snapshot=snapshot)
        if skill == "run_terminal_command":
            return _exec_run_terminal_command(args, skill_payload)
        if skill in ("browser_tab_control", "browser_nav"):
            return _exec_browser_tab_control(args, snapshot=snapshot)
        if skill == "window_layout":
            return _exec_window_layout(args, snapshot=snapshot)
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
        if skill in ("undo_action", "undo"):
            return undo_last_action()

        # Web, E-commerce, Screen & Tracker tools
        if skill == "web_search":
            return fetch_live_web_snippets(str(args.get("query", "")))
        if skill == "youtube_search":
            return _exec_youtube_search(args, snapshot=snapshot)
        if skill == "google_search":
            return _exec_google_search(args, snapshot=snapshot)
        if skill == "gmail_compose":
            return _exec_gmail_compose(args)
        if skill == "scroll_page":
            direction = str(args.get("direction", "down")).strip().lower()
            if direction in ("top", "home"):
                kb.press(Key.home)
                kb.release(Key.home)
                return "Scrolled to top."
            if direction in ("bottom", "end"):
                kb.press(Key.end)
                kb.release(Key.end)
                return "Scrolled to bottom."
            sw, sh = get_screen_metrics()
            amt = max(1, min(12, int(args.get("amount", 4) or 4)))
            _precision_trackpad_scroll(direction, amt, sw, sh)
            return f"Scrolled {direction} (amount={amt})."
        if skill in ("add_to_cart", "buy_now"):
            mapped = dict(args)
            if skill == "buy_now":
                mapped["buy_now"] = True
            return _exec_add_to_cart(mapped, active_window=active_window)
        if skill in ("read_screen_text", "scan_to_workspace"):
            mapped = dict(args)
            if skill == "scan_to_workspace":
                mapped["pin_only"] = True
            return _exec_read_screen_text(mapped, active_window=active_window)
        if skill == "clear_workspace":
            if not bool(args.get("_confirmed", False)):
                return _save_confirmation({"skill": "clear_workspace", "args": {"_confirmed": True}}, "Wiping the research workspace is permanent. Proceed?")
            clear_workspace_file()
            return "Research workspace wiped clean."
        if skill == "manage_tracker":
            return manage_sqlite_tracker(args)
        if skill == "daily_briefing":
            return get_daily_briefing()
        if skill == "system_status":
            return get_system_status_report()
        if skill == "save_memory":
            return save_memory_fact(str(args.get("fact") or args.get("text") or ""), str(args.get("key") or ""))
        if skill == "set_schedule":
            return add_schedule(str(args.get("when", "+1m")), str(args.get("command", "")))
        if skill == "wait":
            secs = min(10, max(1, int(args.get("seconds", 2) or 2)))
            time.sleep(secs)
            return f"Waited {secs}s."
        if skill == "respond":
            return str(args.get("message") or args.get("response") or args.get("text") or "Done.")

        # Backward compatibility for reflex_router.py rules
        if skill == "window_control":
            act = str(args.get("action", "")).strip().lower()
            return _exec_window_layout(args, snapshot=snapshot) if act in WINDOW_LAYOUT_ACTIONS else _exec_browser_tab_control(args, snapshot=snapshot)
        if skill == "hardware_control":
            act = str(args.get("action", "")).strip().lower()
            if act in ("bluetooth_on", "bluetooth_off", "wifi_on", "wifi_off"):
                r, s = act.split("_", 1)
                return _exec_radio_control({"radio": r, "state": s}, snapshot=snapshot)
            if act in ("dark_mode", "light_mode", "set_brightness", "brightness_up", "brightness_down"):
                return _exec_display_control(args)
            return _exec_audio_control(args)
        if skill == "press_shortcut":
            combo = str(args.get("keys", "")).strip().lower()
            if combo in ("play_pause", "media_play_pause", "pause", "play"):
                return _exec_audio_control({"action": "play_pause"})
            return _exec_power_and_utility({"action": combo}, skill_payload)

        return f"ERROR: Unknown skill '{skill}'."
    except Exception as e:
        return f"ERROR: skills.py isolated error: {e}"


execute_test_skill = execute_skill


if __name__ == "__main__":
    assert "powershell.exe" not in APP_CLOSE_MAP["terminal"]
    assert _score_tab_match("yt", {"title": "Anupam Roy - YouTube", "url": "https://www.youtube.com"}) >= 0.90
    assert _score_tab_match("gmail", {"title": "Inbox - edulife407@gmail.com", "url": ""}) >= 0.90
    assert len(OS_TOOLS) == 10 and len(WEB_TOOLS) == 7 and len(TRACKER_TOOLS) == 3 and len(FILE_TOOLS) == 11
    print("✅ Unified skills.py self-check passed | Status:", get_system_status_report())
