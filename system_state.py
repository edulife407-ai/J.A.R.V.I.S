# system_state.py
"""
JARVIS HARDWARE, APP DIRECTORY & OS AWARENESS SENSOR (CONTEXT & EVENT STREAM).
Reads live Windows state without stealing focus or moving the mouse:
  - Clock, Battery, CPU, RAM, Disk, NVIDIA GPU/VRAM/Temp, OS User Idle
  - Master Volume %, Mute, Screen Brightness %, Windows Theme
  - Live Bluetooth & Wi-Fi Radio ON/OFF status (throttled to avoid PS jitter)
  - Automatic Installed Windows Apps Catalog + Key User & Drive Folders Catalog
  - Active Window, Open/Minimized/Closed Apps, Per-Browser Tabs
  - Temporal Session Tracker (focus dwell, mode, top apps, switch timeline)
  - Cooldown-gated Proactive Event Stream (pop_events / on_event callback)
"""
import os
import re
import time
import json
import base64
import shutil
import ctypes
import winreg
import difflib
import subprocess
import threading
from collections import deque
from ctypes import wintypes
from datetime import datetime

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CDP_PORT = 9222

_NVIDIA_SMI = shutil.which("nvidia-smi") or (
    r"C:\Windows\System32\nvidia-smi.exe" if os.path.exists(r"C:\Windows\System32\nvidia-smi.exe") else ""
)

# Core tracked apps for quick Open vs. Closed status summary
TRACKED_APPS = {
    "brave": ("brave.exe",),
    "chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
    "vscode": ("code.exe",),
    "android_studio": ("studio64.exe", "studio.exe"),
    "terminal": ("windowsterminal.exe", "powershell.exe", "cmd.exe"),
    "notepad": ("notepad.exe",),
    "calculator": ("calculatorapp.exe", "calc.exe", "applicationframehost.exe:calculator"),
    "explorer": ("explorer.exe",),
    "spotify": ("spotify.exe",),
    "discord": ("discord.exe",),
    "whatsapp": ("whatsapp.exe", "applicationframehost.exe:whatsapp"),
    "task_manager": ("taskmgr.exe",),
    "settings": ("systemsettings.exe", "applicationframehost.exe:settings"),
    "paint": ("mspaint.exe",),
    "vlc": ("vlc.exe",),
}

KNOWN_APP_EXES = {
    "android studio": ("studio64.exe", "studio.exe"),
    "windows terminal": ("windowsterminal.exe",),
    "terminal": ("windowsterminal.exe", "powershell.exe", "cmd.exe"),
    "visual studio code": ("code.exe",),
    "brave": ("brave.exe",),
    "google chrome": ("chrome.exe",),
    "microsoft edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
    "spotify": ("spotify.exe",),
    "discord": ("discord.exe",),
    "whatsapp": ("whatsapp.exe", "applicationframehost.exe"),
    "notepad": ("notepad.exe",),
    "calculator": ("calculatorapp.exe", "calc.exe"),
    "file explorer": ("explorer.exe",),
    "task manager": ("taskmgr.exe",),
    "settings": ("systemsettings.exe",),
    "vlc media player": ("vlc.exe",),
    "blender": ("blender.exe",),
    "obs studio": ("obs64.exe",),
}

BROWSER_EXES = {
    "brave.exe": "Brave",
    "chrome.exe": "Chrome",
    "msedge.exe": "Edge",
    "firefox.exe": "Firefox",
}

CODING_EXES = {"code.exe", "studio64.exe", "studio.exe", "windowsterminal.exe", "powershell.exe", "cmd.exe", "pycharm64.exe"}
CREATIVE_3D_EXES = {"blender.exe", "obs64.exe"}
DEFAULT_HEAVY_APPS = ("blender.exe", "obs64.exe", "studio64.exe")

DISTRACTION_HINTS = ("youtube", "instagram", "reddit", "netflix", "twitch", "shorts", "reels", "hotstar")
STUDY_EXEMPT_HINTS = (
    "jee", "physics", "chemistry", "maths", "math", "calculus", "electro", "organic",
    "ncert", "lecture", "tutorial", "python", "sqlite", "blender", "coding", "course", "docs", "pw",
)

IGNORED_WINDOW_TITLES = {
    "program manager",
    "microsoft text input application",
    "windows input experience",
    "default ime",
    "msctfime ui",
}

# =====================================================================
# 64-BIT SAFE WIN32 API SIGNATURES
# =====================================================================
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DWMWA_CLOAKED = 14


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.GetTickCount.argtypes = []
kernel32.GetTickCount.restype = wintypes.DWORD

user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
user32.GetLastInputInfo.restype = wintypes.BOOL

dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long


# =====================================================================
# 1. CLOCK, HEALTH, GPU, IDLE, AUDIO, DISPLAY & LIVE RADIO SENSORS
# =====================================================================
def get_clock_info() -> dict:
    now = datetime.now()
    return {
        "time": now.strftime("%I:%M %p").lstrip("0"),
        "time_24h": now.strftime("%H:%M:%S"),
        "date": now.strftime("%A, %d %B %Y"),
    }


def get_idle_seconds() -> float:
    """OS-level keyboard/mouse idle seconds (wrap-safe unsigned 32-bit tick math)."""
    try:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if user32.GetLastInputInfo(ctypes.byref(lii)):
            diff_ms = (int(kernel32.GetTickCount()) - int(lii.dwTime)) & 0xFFFFFFFF
            # Guard rare Win32 thread timing gap where dwTime slightly leads GetTickCount
            if diff_ms > 0x7FFFFFFF:
                return 0.0
            return round(diff_ms / 1000.0, 1)
    except Exception:
        pass
    return 0.0


def get_gpu_state() -> dict:
    """Reads NVIDIA GPU util %, VRAM MB, and temp C via nvidia-smi (zero pip deps)."""
    empty = {
        "available": False,
        "name": "",
        "util_percent": None,
        "vram_used_mb": None,
        "vram_total_mb": None,
        "vram_percent": None,
        "temp_c": None,
    }
    if not _NVIDIA_SMI:
        return empty
    try:
        proc = subprocess.run(
            [
                _NVIDIA_SMI,
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2.5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        line = next((ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()), "")
        parts = [p.strip() for p in line.split(",")]
        if proc.returncode != 0 or len(parts) < 5:
            return empty

        def _num(val: str) -> float | None:
            try:
                return float(val)
            except (ValueError, TypeError):
                return None

        util = _num(parts[1])
        used = _num(parts[2])
        total = _num(parts[3])
        temp = _num(parts[4])
        vram_pct = round((used / total) * 100.0, 1) if (used is not None and total and total > 0) else None
        return {
            "available": True,
            "name": parts[0],
            "util_percent": int(round(util)) if util is not None else None,
            "vram_used_mb": int(round(used)) if used is not None else None,
            "vram_total_mb": int(round(total)) if total is not None else None,
            "vram_percent": vram_pct,
            "temp_c": int(round(temp)) if temp is not None else None,
        }
    except Exception:
        return empty


def get_system_health(cpu_interval: float | None = 0.1) -> dict:
    battery_pct = None
    plugged_in = None
    try:
        class SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte),
                ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte),
                ("SystemStatusFlag", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong),
            ]
        pwr = SYSTEM_POWER_STATUS()
        if kernel32.GetSystemPowerStatus(ctypes.byref(pwr)):
            if 0 <= pwr.BatteryLifePercent <= 100:
                battery_pct = int(pwr.BatteryLifePercent)
            plugged_in = (pwr.ACLineStatus == 1)
    except Exception:
        pass

    ram_pct = None
    ram_used_gb = None
    ram_total_gb = None
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        ms = MEMORYSTATUSEX()
        ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            ram_pct = int(ms.dwMemoryLoad)
            ram_total_gb = round(ms.ullTotalPhys / (1024 ** 3), 1)
            ram_used_gb = round((ms.ullTotalPhys - ms.ullAvailPhys) / (1024 ** 3), 1)
    except Exception:
        pass

    cpu_pct = None
    try:
        import psutil
        cpu_pct = round(float(psutil.cpu_percent(interval=cpu_interval)), 1)
    except Exception:
        pass

    disk_free_gb = None
    try:
        _, _, free = shutil.disk_usage(BASE_DIR)
        disk_free_gb = int(free // (1024 ** 3))
    except Exception:
        pass

    return {
        "battery_percent": battery_pct,
        "charging": plugged_in,
        "cpu_percent": cpu_pct,
        "ram_percent": ram_pct,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "disk_free_gb": disk_free_gb,
    }


def get_audio_state(manage_com: bool = True) -> dict:
    """Reads live master volume % and mute state via pycaw."""
    com_inited = False
    try:
        if manage_com:
            import comtypes
            try:
                comtypes.CoInitialize()
                com_inited = True
            except Exception:
                pass

        from pycaw.pycaw import AudioUtilities
        device = AudioUtilities.GetSpeakers()
        vol_pct = None
        muted = None

        if hasattr(device, "volume_percent"):
            vol_pct = int(round(float(device.volume_percent)))
        ep = getattr(device, "EndpointVolume", None)
        if ep is not None:
            if vol_pct is None:
                vol_pct = int(round(float(ep.GetMasterVolumeLevelScalar()) * 100.0))
            muted = bool(ep.GetMute())

        return {"volume_percent": vol_pct, "muted": muted, "available": True}
    except ImportError:
        return {"volume_percent": None, "muted": None, "available": False, "note": "pip install pycaw"}
    except Exception as e:
        return {"volume_percent": None, "muted": None, "available": False, "note": str(e)}
    finally:
        if com_inited:
            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass


def get_display_state() -> dict:
    """Reads live screen brightness % and Windows Dark/Light mode."""
    brightness_pct = None
    bright_note = None
    try:
        import screen_brightness_control as sbc
        vals = sbc.get_brightness()
        if isinstance(vals, list) and vals:
            brightness_pct = int(vals[0])
        elif isinstance(vals, (int, float)):
            brightness_pct = int(vals)
    except ImportError:
        bright_note = "pip install screen-brightness-control"
    except Exception as e:
        bright_note = str(e)

    theme = "Unknown"
    try:
        reg_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            theme = "Light" if val == 1 else "Dark"
    except Exception:
        pass

    return {
        "brightness_percent": brightness_pct,
        "theme": theme,
        "note": bright_note,
    }


def get_radio_states() -> dict:
    """Reads live Bluetooth and Wi-Fi ON/OFF states via WinRT."""
    ps_script = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
Function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioState,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$out = @{}
foreach ($r in $radios) {
    $out[$r.Kind.ToString()] = $r.State.ToString()
}
$out | ConvertTo-Json -Compress
"""
    encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
    result = {"bluetooth": "Unknown", "wifi": "Unknown"}
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = (proc.stdout or "").strip()
        if raw.startswith("{"):
            data = json.loads(raw)
            if "Bluetooth" in data:
                result["bluetooth"] = str(data["Bluetooth"])
            if "WiFi" in data:
                result["wifi"] = str(data["WiFi"])
        elif proc.stderr:
            result["note"] = proc.stderr.strip().splitlines()[0][:100]
    except Exception as e:
        result["note"] = str(e)
    return result


# =====================================================================
# 2. AUTOMATIC INSTALLED APPS & KEY FOLDERS CATALOG
# =====================================================================
def discover_installed_apps() -> dict[str, dict]:
    catalog: dict[str, dict] = {}
    ps_cmd = "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = (proc.stdout or "").strip()
        if raw:
            items = json.loads(raw)
            if isinstance(items, dict):
                items = [items]
            for it in items:
                name = str(it.get("Name") or "").strip()
                app_id = str(it.get("AppID") or "").strip()
                if not name or not app_id:
                    continue
                low = name.lower()
                if any(bad in low for bad in ["uninstall", "readme", "release notes", "documentation", "manual"]):
                    continue
                exe_guess = ""
                if app_id.lower().endswith(".exe"):
                    exe_guess = os.path.basename(app_id).lower()
                else:
                    for k, exes in KNOWN_APP_EXES.items():
                        if k in low:
                            exe_guess = exes[0]
                            break
                catalog[low] = {
                    "name": name,
                    "app_id": app_id,
                    "exe": exe_guess,
                    "launch": f"explorer.exe shell:AppsFolder\\{app_id}",
                }
    except Exception:
        pass

    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as base_key:
                idx = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(base_key, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(base_key, sub_name) as sub_key:
                            exe_path, _ = winreg.QueryValueEx(sub_key, "")
                            exe_path = str(exe_path).strip().strip('"')
                            if exe_path and os.path.exists(exe_path):
                                stem = os.path.splitext(sub_name)[0].lower()
                                exe_base = os.path.basename(exe_path).lower()
                                if stem not in catalog:
                                    catalog[stem] = {
                                        "name": stem.title(),
                                        "app_id": "",
                                        "exe": exe_base,
                                        "launch": f'"{exe_path}"',
                                    }
                                elif not catalog[stem].get("exe"):
                                    catalog[stem]["exe"] = exe_base
                    except Exception:
                        continue
        except Exception:
            continue

    alias_pairs = [
        ("terminal", ["windows terminal", "terminal"]),
        ("wt", ["windows terminal", "terminal"]),
        ("vscode", ["visual studio code"]),
        ("vs code", ["visual studio code"]),
        ("chrome", ["google chrome"]),
        ("edge", ["microsoft edge"]),
        ("calc", ["calculator"]),
        ("file explorer", ["file explorer"]),
    ]
    for alias, candidates in alias_pairs:
        if alias not in catalog:
            for c in candidates:
                if c in catalog:
                    catalog[alias] = dict(catalog[c])
                    break
    return catalog


def discover_key_folders() -> list[dict]:
    folders: list[dict] = []
    seen = set()

    def _add(label: str, path: str):
        if not path:
            return
        norm = os.path.normpath(os.path.expandvars(path))
        key = norm.lower()
        if key not in seen and os.path.isdir(norm):
            seen.add(key)
            folders.append({"name": label, "path": norm})

    shell_keys = {
        "Desktop": "Desktop",
        "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
        "Documents": "Personal",
        "Pictures": "My Pictures",
        "Videos": "My Video",
        "Music": "My Music",
    }
    try:
        reg_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path) as key:
            for label, val_name in shell_keys.items():
                try:
                    raw_p, _ = winreg.QueryValueEx(key, val_name)
                    _add(label, str(raw_p))
                except Exception:
                    pass
    except Exception:
        pass

    home = os.path.expanduser("~")
    for sub in ("Desktop", "Downloads", "Documents", "Pictures", "Videos", "Music", "OneDrive"):
        _add(sub, os.path.join(home, sub))

    for base_entry in list(folders):
        try:
            with os.scandir(base_entry["path"]) as it:
                for entry in it:
                    if entry.is_dir(follow_symlinks=False) and not entry.name.startswith("."):
                        _add(f"{base_entry['name']}/{entry.name}", entry.path)
        except Exception:
            pass

    for drive_letter in ("D:", "E:"):
        drv_root = drive_letter + "\\"
        if os.path.isdir(drv_root):
            _add(f"{drive_letter} Drive", drv_root)
            try:
                with os.scandir(drv_root) as it:
                    for entry in it:
                        if entry.is_dir(follow_symlinks=False) and not entry.name.startswith(("$", ".")):
                            _add(f"{drive_letter}/{entry.name}", entry.path)
            except Exception:
                pass
    return folders


# =====================================================================
# 3. ACCURATE RUNNING / MINIMIZED / CLOSED APP INVENTORY
# =====================================================================
def _is_window_cloaked(hwnd: int) -> bool:
    try:
        cloaked = ctypes.c_int(0)
        hr = dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(DWMWA_CLOAKED),
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def _get_exe_for_pid(pid: int) -> str:
    if not pid:
        return ""
    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h_proc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(h_proc)
    return ""


def get_open_windows_and_apps() -> dict:
    fg_hwnd = int(user32.GetForegroundWindow() or 0)
    windows: list[dict] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd) or _is_window_cloaked(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title or title.lower() in IGNORED_WINDOW_TITLES:
                return True

            pid_dw = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_dw))
            pid = int(pid_dw.value)
            exe = _get_exe_for_pid(pid)
            if not exe:
                return True
            if exe == "explorer.exe" and title.lower() in {"start", "search", "task switching"}:
                return True

            hwnd_int = int(hwnd)
            is_min = bool(user32.IsIconic(hwnd))
            is_fg = (hwnd_int == fg_hwnd)
            state = "ACTIVE" if is_fg else ("MINIMIZED" if is_min else "OPEN")

            windows.append({
                "hwnd": hwnd_int,
                "pid": pid,
                "exe": exe,
                "title": title,
                "state": state,
                "is_minimized": is_min,
                "is_active": is_fg,
            })
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass

    active_win = next((w for w in windows if w["is_active"]), None)
    open_tracked = {}
    closed_tracked = []
    for app_name, matchers in TRACKED_APPS.items():
        matched_wins = []
        for w in windows:
            w_exe = w["exe"]
            w_title_low = w["title"].lower()
            for m in matchers:
                if ":" in m:
                    m_exe, m_title = m.split(":", 1)
                    if w_exe == m_exe and m_title in w_title_low:
                        matched_wins.append(w)
                        break
                elif w_exe == m:
                    matched_wins.append(w)
                    break

        if matched_wins:
            states = sorted({w["state"] for w in matched_wins})
            open_tracked[app_name] = {
                "count": len(matched_wins),
                "states": states,
                "hwnds": [w["hwnd"] for w in matched_wins],
                "exes": sorted({w["exe"] for w in matched_wins}),
            }
        else:
            closed_tracked.append(app_name)

    return {
        "active_window": active_win,
        "windows": windows,
        "open_apps": open_tracked,
        "closed_apps": closed_tracked,
    }


# =====================================================================
# 4. PER-BROWSER TAB AWARENESS (WITHOUT STEALING FOCUS)
# =====================================================================
_CDP_CACHE_DOWN_UNTIL = 0.0


def _cdp_tabs_if_available() -> list[dict]:
    global _CDP_CACHE_DOWN_UNTIL
    if time.monotonic() < _CDP_CACHE_DOWN_UNTIL:
        return []
    try:
        import requests
        res = requests.get(f"http://127.0.0.1:{CDP_PORT}/json/list", timeout=0.20)
        if res.status_code == 200:
            _CDP_CACHE_DOWN_UNTIL = 0.0
            return [
                {"title": (t.get("title") or "").strip(), "url": t.get("url") or "", "cdp_id": t.get("id")}
                for t in res.json()
                if t.get("type") == "page" and (t.get("title") or "").strip()
            ]
    except Exception:
        _CDP_CACHE_DOWN_UNTIL = time.monotonic() + 10.0
    return []


def _scan_tabs_for_browser_hwnd(hwnd: int, window_title: str) -> list[dict]:
    if not HAS_UIA:
        return []
    clean_win = re.sub(
        r"\s*-\s*(?:google\s+chrome|brave|microsoft\s+edge|mozilla\s+firefox).*$",
        "",
        (window_title or "").lower(),
        flags=re.I,
    ).strip()

    tabs = []
    seen = set()
    t_deadline = time.perf_counter() + 0.35
    try:
        with auto.UIAutomationInitializerInThread():
            win_ctrl = auto.ControlFromHandle(hwnd)
            if not win_ctrl:
                return []
            queue = [(win_ctrl, 0)]
            raw_tab_ctrls = []
            while queue and time.perf_counter() < t_deadline:
                ctrl, depth = queue.pop(0)
                if depth > 8:
                    continue
                try:
                    ct = ctrl.ControlTypeName
                    if ct == "TabItemControl":
                        raw_tab_ctrls.append(ctrl)
                        continue
                    if ct == "TabControl":
                        for ch in ctrl.GetChildren():
                            if ch.ControlTypeName == "TabItemControl":
                                raw_tab_ctrls.append(ch)
                            else:
                                for sub in ch.GetChildren():
                                    if sub.ControlTypeName == "TabItemControl":
                                        raw_tab_ctrls.append(sub)
                        if raw_tab_ctrls:
                            break
                    if ct in {"DocumentControl", "CustomControl", "ScrollBarControl"} and depth > 2:
                        continue
                    if depth < 8:
                        for ch in ctrl.GetChildren()[:25]:
                            queue.append((ch, depth + 1))
                except Exception:
                    continue

            for tc in raw_tab_ctrls:
                try:
                    name = (tc.Name or "").strip()
                    if not name:
                        continue
                    r = tc.BoundingRectangle
                    cx = int((r.left + r.right) / 2)
                    cy = int((r.top + r.bottom) / 2)
                    dedup = (name.lower()[:40], int(r.left) // 10)
                    if dedup in seen:
                        continue
                    seen.add(dedup)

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
                        nl = name.lower()
                        if clean_win[:16] in nl or nl[:16] in clean_win:
                            is_act = True
                    tabs.append({"title": name, "is_active": is_act, "cx": cx, "cy": cy})
                except Exception:
                    continue
    except Exception:
        pass

    tabs.sort(key=lambda t: t["cx"])
    for idx, t in enumerate(tabs):
        t["index"] = idx
    return tabs


def get_browser_tabs_inventory(windows: list[dict]) -> list[dict]:
    browsers_out = []
    cdp_tabs = _cdp_tabs_if_available()
    for w in windows:
        browser_name = BROWSER_EXES.get(w["exe"])
        if not browser_name:
            continue
        entry = {
            "browser": browser_name,
            "exe": w["exe"],
            "hwnd": w["hwnd"],
            "state": w["state"],
            "window_title": w["title"],
            "tabs": [],
            "note": "",
        }
        if w["is_minimized"]:
            if cdp_tabs:
                entry["tabs"] = [
                    {"index": i, "title": t["title"], "url": t["url"], "is_active": (i == 0)}
                    for i, t in enumerate(cdp_tabs)
                ]
                entry["note"] = "Read via CDP while minimized"
            else:
                entry["note"] = "Minimized (restore window or launch with CDP to read background tabs)"
        else:
            tabs = _scan_tabs_for_browser_hwnd(w["hwnd"], w["title"])
            if tabs:
                entry["tabs"] = tabs
            elif cdp_tabs:
                entry["tabs"] = [
                    {"index": i, "title": t["title"], "url": t["url"], "is_active": (i == 0)}
                    for i, t in enumerate(cdp_tabs)
                ]
                entry["note"] = "Read via CDP"
            else:
                entry["note"] = "Tab strip not exposed"
        browsers_out.append(entry)
    return browsers_out


# =====================================================================
# 5. TEMPORAL CONTEXT & PROACTIVE EVENT STREAM ENGINE (PURE STATE MACHINE)
# =====================================================================
def _fmt_dur(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    if s < 60:
        return f"{s}s"
    m, rem = divmod(s, 60)
    if m < 60:
        return f"{m}m" if rem == 0 else f"{m}m{rem:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m"


def _is_distraction_title(title: str) -> bool:
    tl = (title or "").lower()
    if not any(k in tl for k in DISTRACTION_HINTS):
        return False
    return not any(s in tl for s in STUDY_EXEMPT_HINTS)


def _infer_activity_mode(exe: str, title: str, is_idle: bool) -> str:
    if is_idle:
        return "IDLE"
    ex = (exe or "").lower()
    if not ex:
        return "DESKTOP"
    if ex in CREATIVE_3D_EXES:
        return "3D_WORK"
    if ex in CODING_EXES:
        return "CODING"
    if _is_distraction_title(title):
        return "MEDIA_DISTRACTION"
    if ex in BROWSER_EXES:
        return "BROWSING"
    return "ACTIVE_WORK"


class ContextEventTracker:
    """
    Turns raw snapshots into temporal session context + cooldown-gated proactive events.
    Pure Python (no OS calls) so every transition can be stress-tested deterministically.
    """
    def __init__(
        self,
        idle_threshold_sec: float = 300.0,
        drift_threshold_sec: float = 900.0,
        ram_warn_pct: float = 88.0,
        vram_warn_pct: float = 85.0,
        gpu_temp_warn_c: float = 82.0,
        heavy_apps: tuple[str, ...] = DEFAULT_HEAVY_APPS,
    ):
        self.idle_threshold_sec = float(idle_threshold_sec)
        self.drift_threshold_sec = float(drift_threshold_sec)
        self.ram_warn_pct = float(ram_warn_pct)
        self.vram_warn_pct = float(vram_warn_pct)
        self.gpu_temp_warn_c = float(gpu_temp_warn_c)
        self.heavy_apps = {a.lower() for a in heavy_apps}

        self._initialized = False
        self._last_tick: float | None = None
        self._event_seq = 0
        self._cooldowns: dict[str, float] = {}
        self._recent_events: deque[dict] = deque(maxlen=25)
        self._recent_switches: deque[dict] = deque(maxlen=12)

        self._app_seconds: dict[str, float] = {}
        self._focus_exe = ""
        self._focus_title = ""
        self._focus_seconds = 0.0
        self._drift_seconds = 0.0
        self._is_idle = False
        self._idle_peak_sec = 0.0
        self._prev_charging: bool | None = None
        self._prev_radios: dict[str, str] = {}
        self._active_heavy: set[str] = set()

    def _emit(
        self,
        ev_list: list[dict],
        now_mono: float,
        ev_type: str,
        severity: str,
        message: str,
        data: dict | None = None,
        cooldown_key: str | None = None,
        cooldown_sec: float = 0.0,
    ) -> None:
        if cooldown_key and cooldown_sec > 0:
            last = self._cooldowns.get(cooldown_key)
            if last is not None and (now_mono - last) < cooldown_sec:
                return
            self._cooldowns[cooldown_key] = now_mono

        self._event_seq += 1
        ev = {
            "id": f"ev_{self._event_seq}",
            "type": ev_type,
            "severity": severity,
            "message": message,
            "data": data or {},
            "ts": datetime.now().strftime("%H:%M:%S"),
        }
        ev_list.append(ev)
        self._recent_events.append(ev)

    def get_recent_events(self, limit: int = 10) -> list[dict]:
        return list(self._recent_events)[-max(1, int(limit)):]

    def update(self, snap: dict, now_mono: float | None = None) -> tuple[dict, list[dict]]:
        now = time.monotonic() if now_mono is None else float(now_mono)
        # Clamp dt <= 10s so laptop sleep/hibernate never inflates session timers
        dt = 0.0 if self._last_tick is None else min(max(0.0, now - self._last_tick), 10.0)
        self._last_tick = now
        events: list[dict] = []

        aw = snap.get("active_window") or {}
        exe = str(aw.get("exe") or "").lower()
        title = str(aw.get("title") or "").strip()
        idle_sec = float(snap.get("idle_seconds") or 0.0)

        # 1. Idle / Return detection
        now_idle = idle_sec >= self.idle_threshold_sec
        if now_idle:
            self._idle_peak_sec = max(self._idle_peak_sec, idle_sec)
            if not self._is_idle and self._initialized:
                self._emit(
                    events, now, "USER_IDLE", "info",
                    f"User idle for {_fmt_dur(idle_sec)}.",
                    {"idle_seconds": round(idle_sec, 1)},
                )
        elif self._is_idle and self._initialized:
            away = max(self._idle_peak_sec, self.idle_threshold_sec)
            self._emit(
                events, now, "USER_RETURNED", "info",
                f"User returned after {_fmt_dur(away)} away.",
                {"away_seconds": round(away, 1)},
            )
            self._idle_peak_sec = 0.0
        self._is_idle = now_idle

        # 2. Foreground dwell, app usage & context switch timeline
        if not now_idle and exe:
            self._app_seconds[exe] = self._app_seconds.get(exe, 0.0) + dt
            if exe != self._focus_exe:
                if self._focus_exe and self._focus_seconds >= 2.0:
                    self._recent_switches.append({
                        "exe": self._focus_exe,
                        "title": self._focus_title[:50],
                        "dwell_sec": round(self._focus_seconds, 1),
                        "at": datetime.now().strftime("%H:%M:%S"),
                    })
                self._focus_exe = exe
                self._focus_title = title
                self._focus_seconds = dt
            else:
                self._focus_title = title
                self._focus_seconds += dt
        elif now_idle:
            self._drift_seconds = 0.0

        # 3. Focus drift check (study-exempt)
        if not now_idle and _is_distraction_title(title):
            self._drift_seconds += dt
            if self._drift_seconds >= self.drift_threshold_sec:
                self._emit(
                    events, now, "FOCUS_DRIFT", "info",
                    f"Spent {_fmt_dur(self._drift_seconds)} on '{title[:45]}'.",
                    {"exe": exe, "title": title[:80], "seconds": round(self._drift_seconds, 1)},
                    cooldown_key="FOCUS_DRIFT",
                    cooldown_sec=self.drift_threshold_sec,
                )
        else:
            self._drift_seconds = 0.0

        # 4. Battery & Power state
        h = snap.get("health") or {}
        bat = h.get("battery_percent")
        charging = h.get("charging")
        if self._initialized and self._prev_charging is not None and charging is not None and charging != self._prev_charging:
            self._emit(
                events, now, "POWER_CHANGED", "info",
                f"Power {'connected (Charging)' if charging else 'disconnected (On Battery)'} at {bat}%.",
                {"charging": charging, "battery_percent": bat},
            )
        if charging is not None:
            self._prev_charging = charging

        if charging is False and bat is not None:
            if bat <= 10:
                self._emit(
                    events, now, "BATTERY_LOW", "critical",
                    f"Battery critical at {bat}% — plug in immediately.",
                    {"battery_percent": bat},
                    cooldown_key="BATTERY_CRITICAL",
                    cooldown_sec=300.0,
                )
            elif bat <= 20:
                self._emit(
                    events, now, "BATTERY_LOW", "warn",
                    f"Battery low at {bat}% (discharging).",
                    {"battery_percent": bat},
                    cooldown_key="BATTERY_WARN",
                    cooldown_sec=600.0,
                )

        # 5. RAM pressure
        ram_pct = h.get("ram_percent")
        if ram_pct is not None and ram_pct >= self.ram_warn_pct:
            self._emit(
                events, now, "RAM_PRESSURE", "warn",
                f"RAM pressure high at {ram_pct}% ({h.get('ram_used_gb')}/{h.get('ram_total_gb')} GB).",
                {"ram_percent": ram_pct},
                cooldown_key="RAM_PRESSURE",
                cooldown_sec=300.0,
            )

        # 6. GPU VRAM & thermal pressure
        gpu = snap.get("gpu") or {}
        if gpu.get("available"):
            vram_pct = gpu.get("vram_percent")
            temp_c = gpu.get("temp_c")
            if vram_pct is not None and vram_pct >= self.vram_warn_pct:
                self._emit(
                    events, now, "VRAM_PRESSURE", "warn",
                    f"GPU VRAM high at {vram_pct}% ({gpu.get('vram_used_mb')}/{gpu.get('vram_total_mb')} MB).",
                    {"vram_percent": vram_pct, "vram_used_mb": gpu.get("vram_used_mb")},
                    cooldown_key="VRAM_PRESSURE",
                    cooldown_sec=300.0,
                )
            if temp_c is not None and temp_c >= self.gpu_temp_warn_c:
                self._emit(
                    events, now, "GPU_THERMAL", "warn",
                    f"GPU temperature elevated at {temp_c}°C.",
                    {"temp_c": temp_c},
                    cooldown_key="GPU_THERMAL",
                    cooldown_sec=300.0,
                )

        # 7. Heavy GPU/RAM app lifecycle (e.g. blender.exe -> unload local LLM VRAM)
        windows = snap.get("windows") or []
        curr_heavy = {str(w.get("exe") or "").lower() for w in windows if str(w.get("exe") or "").lower() in self.heavy_apps}
        if self._initialized:
            for app in sorted(curr_heavy - self._active_heavy):
                self._emit(
                    events, now, "HEAVY_APP_STARTED", "warn",
                    f"Heavy workload detected: {app} started (free VRAM / pause background tasks).",
                    {"exe": app},
                )
            for app in sorted(self._active_heavy - curr_heavy):
                self._emit(
                    events, now, "HEAVY_APP_STOPPED", "info",
                    f"Heavy workload finished: {app} closed.",
                    {"exe": app},
                )
        self._active_heavy = curr_heavy

        # 8. Radio transitions (Bluetooth / Wi-Fi)
        radios = snap.get("radios") or {}
        for rk in ("bluetooth", "wifi"):
            val = str(radios.get(rk) or "Unknown")
            prev = self._prev_radios.get(rk)
            if self._initialized and prev in ("On", "Off") and val in ("On", "Off") and val != prev:
                self._emit(
                    events, now, "RADIO_CHANGED", "info",
                    f"{rk.upper()} switched {val}.",
                    {"radio": rk, "state": val},
                )
            if val in ("On", "Off"):
                self._prev_radios[rk] = val

        self._initialized = True

        top_apps = sorted(self._app_seconds.items(), key=lambda kv: kv[1], reverse=True)[:5]
        session_ctx = {
            "mode": _infer_activity_mode(exe, title, now_idle),
            "idle_seconds": round(idle_sec, 1),
            "is_idle": now_idle,
            "focus_exe": self._focus_exe or "desktop",
            "focus_title": self._focus_title[:60],
            "focus_seconds": round(self._focus_seconds, 1),
            "drift_seconds": round(self._drift_seconds, 1),
            "active_heavy_apps": sorted(self._active_heavy),
            "top_apps": [{"exe": k, "seconds": round(v, 1)} for k, v in top_apps],
            "recent_switches": list(self._recent_switches)[-6:],
        }
        return session_ctx, events


# =====================================================================
# 6. THE COMMAND BRIDGE (SUMMARIZES RELEVANT STATE BEFORE SPARK RUNS)
# =====================================================================
def find_installed_app(query: str, installed_apps: dict[str, dict]) -> dict | None:
    q = re.sub(r"[\s_\-]+", " ", (query or "").lower()).strip()
    if not q or not installed_apps:
        return None
    if q in installed_apps:
        return installed_apps[q]

    pat = re.compile(rf"\b{re.escape(q)}\b")
    word_hits = [info for key, info in installed_apps.items() if pat.search(key)]
    if word_hits:
        word_hits.sort(key=lambda x: len(x["name"]))
        return word_hits[0]

    if len(q) >= 4:
        best_score = 0.0
        best_app = None
        for key, info in installed_apps.items():
            score = difflib.SequenceMatcher(None, q, key).ratio()
            if score > best_score:
                best_score = score
                best_app = info
        if best_score >= 0.78:
            return best_app
    return None


def build_command_briefing(user_text: str, snap: dict) -> str:
    tl = re.sub(r"[\s_\-]+", " ", (user_text or "").lower()).strip()
    if not tl:
        return ""

    notes = []
    installed = snap.get("installed_apps") or {}
    windows = snap.get("windows") or []
    radios = snap.get("radios") or {}

    if any(k in tl for k in ("bluetooth", "earbud", "headphone", "airpod", "speaker")):
        notes.append(f"BLUETOOTH STATUS: Currently {radios.get('bluetooth', 'Unknown').upper()}")
    if any(k in tl for k in ("wifi", "wi-fi", "internet", "network", "hotspot")):
        notes.append(f"WIFI STATUS: Currently {radios.get('wifi', 'Unknown').upper()}")
    if any(k in tl for k in ("dark", "light", "theme", "bright", "dim", "screen")):
        d = snap.get("display") or {}
        notes.append(f"DISPLAY STATUS: Theme={d.get('theme')} Mode, Brightness={d.get('brightness_percent')}%")
    if any(k in tl for k in ("volume", "sound", "mute", "unmute", "loud", "quiet", "audio")):
        a = snap.get("audio") or {}
        notes.append(f"AUDIO STATUS: Volume={a.get('volume_percent')}%, Muted={a.get('muted')}")
    if any(k in tl for k in ("gpu", "vram", "blender", "temp", "heat", "hot")):
        g = snap.get("gpu") or {}
        if g.get("available"):
            notes.append(f"GPU STATUS: {g['name']} | Util={g['util_percent']}% | VRAM={g['vram_used_mb']}/{g['vram_total_mb']}MB | Temp={g['temp_c']}°C")

    words = [w for w in re.findall(r"[a-z0-9]+", tl) if len(w) >= 2]
    stop = {
        "open", "close", "launch", "start", "quit", "exit", "kill", "run", "switch", "toggle",
        "turn", "set", "change", "get", "keep", "only", "all", "except", "for", "with", "into",
        "the", "my", "this", "that", "it", "app", "please", "jarvis", "and", "to", "in", "on",
        "off", "up", "down", "from", "bluetooth", "wifi", "volume", "brightness", "dark", "light",
        "mode", "theme", "tab", "tabs", "browser", "window", "screen", "yes", "no", "still", "is",
        "not", "are", "what", "how", "can", "you", "now", "currently",
        "file", "files", "folder", "folders", "new", "test", "find", "copy", "move",
        "delete", "remove", "create", "make", "called", "named", "drive", "space", "free", "backup", "restore",
    }
    content_words = [w for w in words if w not in stop]

    matched_apps = []
    seen_names = set()
    used_words = set()

    for i in range(len(content_words) - 1):
        ph = f"{content_words[i]} {content_words[i + 1]}"
        app_info = find_installed_app(ph, installed)
        if app_info and app_info["name"] not in seen_names:
            seen_names.add(app_info["name"])
            used_words.update((content_words[i], content_words[i + 1]))
            exe = app_info.get("exe", "")
            running = [w for w in windows if (exe and w["exe"] == exe) or app_info["name"].lower() in w["title"].lower()]
            status = f"OPEN ({running[0]['state']}, hwnd={running[0]['hwnd']})" if running else "CLOSED (Installed)"
            matched_apps.append(f"'{app_info['name']}' [exe={exe or 'UWP'}] -> {status}")

    for w in content_words:
        if w in used_words:
            continue
        app_info = find_installed_app(w, installed)
        if app_info and app_info["name"] not in seen_names:
            seen_names.add(app_info["name"])
            exe = app_info.get("exe", "")
            running = [win for win in windows if (exe and win["exe"] == exe) or app_info["name"].lower() in win["title"].lower()]
            status = f"OPEN ({running[0]['state']}, hwnd={running[0]['hwnd']})" if running else "CLOSED (Installed)"
            matched_apps.append(f"'{app_info['name']}' [exe={exe or 'UWP'}] -> {status}")

    if matched_apps:
        notes.append("MATCHED INSTALLED APPS: " + "; ".join(matched_apps[:3]))

    folders = snap.get("folders") or []
    matched_folders = []
    for f in folders:
        fl = f["name"].lower()
        if any(re.search(rf"\b{re.escape(cw)}\b", fl) for cw in content_words if len(cw) >= 3 and cw not in used_words):
            matched_folders.append(f["path"])
    if matched_folders:
        notes.append("MATCHED FOLDERS: " + ", ".join(matched_folders[:4]))

    return "\n".join(notes) if notes else "No special pre-flight alerts; normal system state applies."


# =====================================================================
# 7. UNIFIED LIVE SNAPSHOT + COMPACT LLM CONTEXT FORMATTER
# =====================================================================
def get_system_snapshot(include_tabs: bool = True) -> dict:
    t0 = time.perf_counter()
    clock = get_clock_info()
    health = get_system_health()
    gpu = get_gpu_state()
    idle_seconds = get_idle_seconds()
    audio = get_audio_state()
    display = get_display_state()
    radios = get_radio_states()
    installed_apps = discover_installed_apps()
    folders = discover_key_folders()
    apps_info = get_open_windows_and_apps()
    browsers = get_browser_tabs_inventory(apps_info["windows"]) if include_tabs else []
    scan_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    aw = apps_info["active_window"] or {}
    session_ctx = {
        "mode": _infer_activity_mode(aw.get("exe", ""), aw.get("title", ""), idle_seconds >= 300.0),
        "idle_seconds": idle_seconds,
        "is_idle": idle_seconds >= 300.0,
        "focus_exe": aw.get("exe", "desktop") or "desktop",
        "focus_title": (aw.get("title") or "")[:60],
        "focus_seconds": 0.0,
        "drift_seconds": 0.0,
        "active_heavy_apps": sorted(
            {w["exe"] for w in apps_info["windows"] if w["exe"] in DEFAULT_HEAVY_APPS}
        ),
        "top_apps": [],
        "recent_switches": [],
    }

    return {
        "scan_ms": scan_ms,
        "clock": clock,
        "health": health,
        "gpu": gpu,
        "idle_seconds": idle_seconds,
        "audio": audio,
        "display": display,
        "radios": radios,
        "installed_apps": installed_apps,
        "folders": folders,
        "active_window": apps_info["active_window"],
        "open_apps": apps_info["open_apps"],
        "closed_apps": apps_info["closed_apps"],
        "windows": apps_info["windows"],
        "browsers": browsers,
        "session": session_ctx,
        "recent_events": [],
    }


def format_snapshot_for_llm(snap: dict) -> str:
    c = snap["clock"]
    h = snap["health"]
    a = snap["audio"]
    d = snap["display"]
    r = snap.get("radios") or {}
    g = snap.get("gpu") or {}
    s = snap.get("session") or {}
    aw = snap["active_window"]

    bat = f"{h['battery_percent']}% ({'Charging' if h['charging'] else 'On Battery'})" if h["battery_percent"] is not None else "AC Power"
    cpu = f"{h['cpu_percent']}%" if h["cpu_percent"] is not None else "N/A"
    ram = f"{h['ram_percent']}% ({h['ram_used_gb']}/{h['ram_total_gb']} GB)" if h["ram_percent"] is not None else "N/A"
    vol = f"{a['volume_percent']}%{' (MUTED)' if a['muted'] else ''}" if a["volume_percent"] is not None else "Unavailable"
    bri = f"{d['brightness_percent']}%" if d["brightness_percent"] is not None else "Unavailable"
    act_str = f"{aw['title']} [{aw['exe']}]" if aw else "Desktop"

    open_list = [f"{k}({','.join(v['states'])})" for k, v in snap["open_apps"].items()]
    closed_list = snap["closed_apps"]

    lines = [
        f"TIME: {c['time']} | DATE: {c['date']}",
        f"SYSTEM: Battery={bat} | CPU={cpu} | RAM={ram} | FreeDisk={h['disk_free_gb']}GB",
    ]
    if g.get("available"):
        lines.append(
            f"GPU: {g['name']} | Util={g['util_percent']}% | "
            f"VRAM={g['vram_used_mb']}/{g['vram_total_mb']}MB ({g['vram_percent']}%) | Temp={g['temp_c']}°C"
        )
    lines.extend([
        f"HARDWARE: Volume={vol} | Brightness={bri} | Theme={d['theme']} | Bluetooth={r.get('bluetooth', 'Unknown')} | WiFi={r.get('wifi', 'Unknown')}",
        f"FOREGROUND: {act_str}",
    ])

    if s:
        top_str = ", ".join(f"{t['exe']}({_fmt_dur(t['seconds'])})" for t in (s.get("top_apps") or [])[:3])
        sess_line = (
            f"SESSION: Mode={s.get('mode', '?')} | Idle={_fmt_dur(s.get('idle_seconds', 0))} | "
            f"Focus={s.get('focus_exe', 'desktop')} ({_fmt_dur(s.get('focus_seconds', 0))})"
        )
        if top_str:
            sess_line += f" | Top={top_str}"
        lines.append(sess_line)

    lines.append(f"OPEN APPS: {', '.join(open_list) if open_list else 'None'}")
    lines.append(f"CLOSED TRACKED APPS: {', '.join(closed_list) if closed_list else 'None'}")

    if snap["browsers"]:
        lines.append("BROWSERS & TABS:")
        for b in snap["browsers"]:
            if b["tabs"]:
                t_strs = [f"{'*' if t.get('is_active') else ''}[{t['index']}] {t['title'][:42]}" for t in b["tabs"]]
                lines.append(f"  - {b['browser']} ({b['state']}): " + " | ".join(t_strs))
            else:
                lines.append(f"  - {b['browser']} ({b['state']}): {b['note']}")
    else:
        lines.append("BROWSERS & TABS: No browsers currently open.")

    recent_ev = snap.get("recent_events") or []
    if recent_ev:
        ev_str = " ; ".join(f"[{e['ts']}] {e['message']}" for e in recent_ev[-3:])
        lines.append(f"RECENT ALERTS: {ev_str}")

    return "\n".join(lines)


def print_pretty_hud(snap: dict):
    c = snap["clock"]
    h = snap["health"]
    g = snap.get("gpu") or {}
    a = snap["audio"]
    d = snap["display"]
    r = snap.get("radios") or {}
    s = snap.get("session") or {}
    aw = snap["active_window"]

    print("\n" + "=" * 80)
    print(f"🛰️  JARVIS LIVE SYSTEM, CONTEXT & EVENT REPORT  (Scan: {snap['scan_ms']} ms)")
    print("=" * 80)
    print(f"🕒 Clock     : {c['time']}  |  {c['date']}")
    bat_str = f"{h['battery_percent']}% ({'Charging' if h['charging'] else 'Discharging'})" if h["battery_percent"] is not None else "AC / Desktop"
    print(f"🔋 System    : Battery {bat_str} | CPU {h['cpu_percent']}% | RAM {h['ram_percent']}% ({h['ram_used_gb']}/{h['ram_total_gb']} GB) | Disk {h['disk_free_gb']} GB free")
    if g.get("available"):
        print(f"🎮 GPU       : {g['name']} | Util {g['util_percent']}% | VRAM {g['vram_used_mb']}/{g['vram_total_mb']} MB ({g['vram_percent']}%) | Temp {g['temp_c']}°C")
    vol_str = f"{a['volume_percent']}% {'[MUTED]' if a['muted'] else ''}" if a["volume_percent"] is not None else f"N/A ({a.get('note')})"
    bri_str = f"{d['brightness_percent']}%" if d["brightness_percent"] is not None else f"N/A ({d.get('note')})"
    print(f"🎛️  Hardware  : Volume {vol_str} | Brightness {bri_str} | Theme: {d['theme']} Mode")
    print(f"📡 Radios    : Bluetooth = {r.get('bluetooth', 'Unknown')}  |  Wi-Fi = {r.get('wifi', 'Unknown')}")
    print(f"🪟 Active    : {aw['title']}  (exe={aw['exe']}, pid={aw['pid']}, hwnd={aw['hwnd']})" if aw else "🪟 Active    : Desktop")

    if s:
        top_str = ", ".join(f"{t['exe']} ({_fmt_dur(t['seconds'])})" for t in (s.get("top_apps") or [])[:4]) or "warming up"
        print(f"🧭 Context   : Mode={s.get('mode')} | Idle={_fmt_dur(s.get('idle_seconds', 0))} | Focus={s.get('focus_exe')} ({_fmt_dur(s.get('focus_seconds', 0))})")
        print(f"⏱️  Session   : Top Apps -> {top_str}")

    installed = snap.get("installed_apps") or {}
    folders = snap.get("folders") or []
    print(f"📦 Catalog   : {len(installed)} installed Windows apps indexed | {len(folders)} key folders indexed")

    print("\n📂 TRACKED APPS:")
    if snap["open_apps"]:
        for name, info in snap["open_apps"].items():
            print(f"   🟢 OPEN   : {name:<16} | states={info['states']} | count={info['count']} | exe={info['exes']}")
    else:
        print("   (No tracked apps open)")
    print(f"   ⚪ CLOSED : {', '.join(snap['closed_apps'])}")

    print("\n🌐 BROWSER TABS (PER BROWSER):")
    if not snap["browsers"]:
        print("   (No browsers open)")
    for b in snap["browsers"]:
        print(f"   [{b['browser']} | {b['state']} | hwnd={b['hwnd']}]")
        if b["tabs"]:
            for t in b["tabs"]:
                mark = "👉 [ACTIVE]" if t.get("is_active") else "   [BG]    "
                print(f"      {mark} #{t['index']} {t['title']}")
        else:
            print(f"      ⚠️  {b['note']}")

    recent_ev = snap.get("recent_events") or []
    if recent_ev:
        print("\n🔔 RECENT PROACTIVE EVENTS:")
        for e in recent_ev[-6:]:
            print(f"   [{e['ts']} | {e['severity'].upper():<8}] {e['type']}: {e['message']}")

    print("=" * 80 + "\n")


# =====================================================================
# 8. ALWAYS-ON BACKGROUND DAEMON (<1% CPU, 0% GPU) + EVENT STREAM
# =====================================================================
class SystemAwarenessDaemon:
    def __init__(
        self,
        fast_sec: float = 0.5,
        med_sec: float = 2.0,
        slow_sec: float = 6.0,
        radio_sec: float = 30.0,
        catalog_sec: float = 600.0,
        on_event=None,
    ):
        self.fast_sec = fast_sec
        self.med_sec = med_sec
        self.slow_sec = slow_sec
        self.radio_sec = radio_sec
        self.catalog_sec = catalog_sec
        self.on_event = on_event

        self.tracker = ContextEventTracker()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._ready_event = threading.Event()
        self._refresh_done = threading.Event()
        self._force_all = False
        self._force_radios = False
        self._thread: threading.Thread | None = None

        self._snapshot: dict = {}
        self._unread_events: deque[dict] = deque(maxlen=100)

    def start(self):
        if self._thread and self._thread.is_alive():
            return self
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="JarvisAwarenessDaemon")
        self._thread.start()
        self._ready_event.wait(timeout=5.0)
        return self

    def stop(self):
        self._stop_event.set()
        self._wake_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def trigger_refresh(self, wait: bool = False, timeout: float = 4.0, include_radios: bool = True):
        with self._lock:
            self._force_all = True
            if include_radios:
                self._force_radios = True
            self._refresh_done.clear()
        self._wake_event.set()
        if wait and self._thread and self._thread.is_alive():
            self._refresh_done.wait(timeout=timeout)

    def get_snapshot(self) -> dict:
        with self._lock:
            return dict(self._snapshot) if self._snapshot else get_system_snapshot(include_tabs=True)

    def pop_events(self) -> list[dict]:
        """Drains and returns unread proactive events since the last call."""
        with self._lock:
            out = list(self._unread_events)
            self._unread_events.clear()
            return out

    def get_recent_events(self, limit: int = 10) -> list[dict]:
        with self._lock:
            return self.tracker.get_recent_events(limit=limit)

    def _loop(self):
        com_ok = False
        try:
            import comtypes
            comtypes.CoInitialize()
            com_ok = True
        except Exception:
            pass

        try:
            import psutil
            psutil.cpu_percent(interval=None)
        except Exception:
            pass

        cached_installed_apps = discover_installed_apps()
        cached_folders = discover_key_folders()
        last_catalog = time.monotonic()

        last_med = 0.0
        last_slow = 0.0
        last_radio = time.monotonic()
        last_browser_key = None
        last_tabs_scan = 0.0
        last_ev_warn = 0.0
        cached_health = get_system_health(cpu_interval=None)
        cached_gpu = get_gpu_state()
        cached_audio = get_audio_state(manage_com=False)
        cached_display = get_display_state()
        cached_radios = get_radio_states()
        cached_browsers: list[dict] = []

        try:
            while not self._stop_event.is_set():
                now = time.monotonic()
                with self._lock:
                    force = self._force_all
                    force_radios = self._force_radios
                    self._force_all = False
                    self._force_radios = False

                t0 = time.perf_counter()

                # FAST TIER (0.5s): Clock, Active/Open Windows, OS Idle
                clock = get_clock_info()
                apps_info = get_open_windows_and_apps()
                idle_sec = get_idle_seconds()

                # MEDIUM TIER: Browser Tabs (skip UIA rescan if unchanged) + Live Audio Volume
                if force or (now - last_med) >= self.med_sec:
                    cached_audio = get_audio_state(manage_com=False)
                    b_key = tuple(
                        (w["hwnd"], w["title"], bool(w.get("is_minimized")))
                        for w in apps_info["windows"]
                        if w.get("exe") in BROWSER_EXES
                    )
                    if force or b_key != last_browser_key or (now - last_tabs_scan) >= 12.0:
                        cached_browsers = get_browser_tabs_inventory(apps_info["windows"])
                        last_browser_key = b_key
                        last_tabs_scan = now
                    last_med = now

                # SLOW TIER (6.0s): Battery, CPU, RAM, GPU/VRAM/Temp, Brightness, Theme
                if force or (now - last_slow) >= self.slow_sec:
                    cached_health = get_system_health(cpu_interval=None)
                    cached_gpu = get_gpu_state()
                    cached_display = get_display_state()
                    last_slow = now

               # RADIO TIER (30.0s or explicit radio refresh): Avoid spawning PowerShell on every tool
                if force_radios or (now - last_radio) >= self.radio_sec:
                    cached_radios = get_radio_states()
                    last_radio = now

                # CATALOG TIER (10 min): Refresh newly installed apps or created folders
                if (now - last_catalog) >= self.catalog_sec:
                    cached_installed_apps = discover_installed_apps()
                    cached_folders = discover_key_folders()
                    last_catalog = now

                scan_ms = round((time.perf_counter() - t0) * 1000.0, 2)

                new_snap = {
                    "scan_ms": scan_ms,
                    "updated_at": time.time(),
                    "clock": clock,
                    "health": cached_health,
                    "gpu": cached_gpu,
                    "idle_seconds": idle_sec,
                    "audio": cached_audio,
                    "display": cached_display,
                    "radios": cached_radios,
                    "installed_apps": cached_installed_apps,
                    "folders": cached_folders,
                    "active_window": apps_info["active_window"],
                    "open_apps": apps_info["open_apps"],
                    "closed_apps": apps_info["closed_apps"],
                    "windows": apps_info["windows"],
                    "browsers": cached_browsers,
                }

                with self._lock:
                    session_ctx, new_events = self.tracker.update(new_snap, now_mono=now)
                    new_snap["session"] = session_ctx
                    new_snap["recent_events"] = self.tracker.get_recent_events(limit=6)
                    self._snapshot = new_snap
                    if new_events:
                        self._unread_events.extend(new_events)
                    if force and not self._force_all:
                        self._refresh_done.set()
                self._ready_event.set()

                if new_events and callable(self.on_event):
                    for ev in new_events:
                        try:
                            self.on_event(ev)
                        except Exception as e:
                            if (now - last_ev_warn) >= 60.0:
                                last_ev_warn = now
                                print(f"⚠️  [Awareness Event Warning] {e}")

                self._wake_event.wait(timeout=self.fast_sec)
                self._wake_event.clear()
        finally:
            self._refresh_done.set()
            if com_ok:
                try:
                    import comtypes
                    comtypes.CoUninitialize()
                except Exception:
                    pass


if __name__ == "__main__":
    snap = get_system_snapshot(include_tabs=True)
    print_pretty_hud(snap)
    print("🧪 BRIDGE TEST ('open android studio and check gpu temp'):")
    print(build_command_briefing("open android studio and check gpu temp", snap))