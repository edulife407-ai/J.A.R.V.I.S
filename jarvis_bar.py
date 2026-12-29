# jarvis_bar.py
"""
JARVIS UNIFIED FLOATING COMMAND BAR + STEALTH HUD (MERGED jarvis_bar.py + hud_overlay.py).
- Always-on-top slim bar with upward-expanding live caption/log drawer (▴/▾)
- Win32 WDA_EXCLUDEFROMCAPTURE (invisible to mss/OCR/Optic Nerve) + Win11 rounded corners
- Thread-safe stdout/stderr tee (supports Lane 1-4, Voice, Headroom, Memory & Wall tags)
- Drop-in compatible with sandbox_brain.py + push_command()/focus_entry()/on_stop hooks for jarvis.py
"""
import os
import re
import sys
import queue
import ctypes
import threading
import tkinter as tk
from ctypes import wintypes

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

try:
    from lane4_gui import ABORT_EVENT, start_panic_listener
except Exception:
    ABORT_EVENT = threading.Event()
    start_panic_listener = lambda: None

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi

# 64-bit safe Win32 signatures
if os.name == "nt":
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

GA_ROOT = 2
WDA_EXCLUDEFROMCAPTURE = 0x00000011
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2

STATUS_PREFIXES = (
    "⚡", "🧱", "🤖", "✅", "🗣️", "💬", "⏸️", "❌", "🛑", "⏰", "🔔", "📁",
    "🧠", "⚠️", "🖱️", "👁️", "🗜️", "📚", "🎙️", "🔊", "🔌", "💤", "🌐", "♻️",
)

BADGE_STYLES = {
    "READY":     ("#10b981", "#052e16", "#1e3a5f", "READY"),
    "STANDBY":   ("#94a3b8", "#1e293b", "#1e3a5f", "STANDBY"),
    "LISTENING": ("#38bdf8", "#172554", "#0284c7", "LISTEN"),
    "HEARD YOU": ("#38bdf8", "#0c4a6e", "#0284c7", "HEARD"),
    "BUSY":      ("#3b82f6", "#ffffff", "#2563eb", "RUN"),
    "LANE 4":    ("#c084fc", "#3b0764", "#9333ea", "LANE 4"),
    "SPEAKING":  ("#34d399", "#064e3b", "#10b981", "SPEAK"),
    "BARGE-IN":  ("#fbbf24", "#78350f", "#f59e0b", "CUT"),
    "PAUSED":    ("#f59e0b", "#111827", "#d97706", "PAUSED"),
    "ALERT":     ("#f87171", "#450a0a", "#ef4444", "ALERT"),
    "HOTKEY":    ("#fbbf24", "#451a03", "#d97706", "HOTKEY"),
}

_RE_YOU = re.compile(r"\[You\s*\(([^)]+)\)\]:\s*\"(.+)\"")
_RE_JARVIS_TTS = re.compile(r"🔊\s*\[JARVIS[^\]]*\]:\s*\"(.+)\"")
_RE_JARVIS_FAST = re.compile(r"💬\s*\[LANE 2:[^\]]*\]\s*JARVIS\s*>\s*(.+)")
_RE_JARVIS_AGENT = re.compile(r"🗣️\s*JARVIS\s*\([^)]*\)\s*>\s*(.+)")
_RE_EXEC_GOAL = re.compile(r"===\s*JARVIS EXECUTING:\s*'(.+)'\s*===")
_RE_ERROR = re.compile(r"(?:\bERROR\b|❌|⚠️|\[Security Gate\]|Safety Abort|Traceback)")


def _focus_hwnd(hwnd: int) -> None:
    if not hwnd or not user32.IsWindow(hwnd):
        return
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)
        fg = user32.GetForegroundWindow()
        if fg == hwnd:
            return
        fg_tid = user32.GetWindowThreadProcessId(fg, None)
        tgt_tid = user32.GetWindowThreadProcessId(hwnd, None)
        if fg_tid and tgt_tid and fg_tid != tgt_tid:
            user32.AttachThreadInput(fg_tid, tgt_tid, True)
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
            user32.AttachThreadInput(fg_tid, tgt_tid, False)
        else:
            user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def apply_win32_stealth_and_round(tk_root: tk.Tk) -> tuple[bool, bool]:
    """Applies WDA_EXCLUDEFROMCAPTURE (stealth from OCR/Optic Nerve) and Win11 rounded corners."""
    if os.name != "nt":
        return False, False
    stealth_ok = False
    rounded_ok = False
    try:
        wid = wintypes.HWND(tk_root.winfo_id())
        hwnd = user32.GetAncestor(wid, GA_ROOT) or user32.GetParent(wid) or wid
        pref = ctypes.c_int(DWMWCP_ROUND)
        hr = dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), ctypes.sizeof(pref)
        )
        rounded_ok = (hr == 0)
        stealth_ok = bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        pass
    return stealth_ok, rounded_ok


def parse_line_for_ui(line: str, is_transient: bool = False) -> dict | None:
    """Pure parser mapping terminal output lines from Lanes 1-4 & Voice to compact HUD events."""
    clean = (line or "").strip()
    if not clean:
        return None
    if "[Barge-In Meter]" in clean and "Active Frames: 0/" in clean:
        return None

    if is_transient or clean.startswith("[Jarvis]") or "[Neural Core" in clean or "[Barge-In Meter]" in clean:
        txt = re.sub(r"^\[Jarvis\]\s*[|/\\\-\s]*", "🧠 ", clean)
        return {"status": txt[:105]}

    m = _RE_YOU.search(clean)
    if m:
        meta, spoken = m.group(1), m.group(2)
        return {"badge": "HEARD YOU", "status": f"🎙️ Verified ({meta})", "stream": ("YOU", spoken)}

    m = _RE_JARVIS_TTS.search(clean)
    if m:
        spoken = m.group(1).replace("[LOADING] ", "").strip()
        return {"badge": "SPEAKING", "status": f"🔊 {spoken[:96]}", "stream": ("JARVIS", spoken)}

    m = _RE_JARVIS_FAST.search(clean)
    if m:
        spoken = m.group(1).strip()
        return {"badge": "READY", "status": f"💬 {spoken[:96]}", "stream": ("JARVIS", spoken)}

    m = _RE_JARVIS_AGENT.search(clean)
    if m:
        spoken = m.group(1).strip()
        return {"badge": "READY", "status": f"🗣️ {spoken[:96]}", "stream": ("JARVIS", spoken)}

    if "[BARGE-IN INTERRUPT]" in clean:
        return {
            "badge": "BARGE-IN",
            "status": "⚡ Interrupted — Listening...",
            "log": ("INTERRUPT", "Cut off Jarvis mid-sentence", "barge_msg"),
        }

    m = _RE_EXEC_GOAL.search(clean)
    if m:
        return {"badge": "BUSY", "status": f"⚙️ Goal: {m.group(1)[:86]}"}

    if "[WALL PAUSED" in clean:
        return {
            "badge": "PAUSED",
            "status": clean[:105],
            "log": ("PAUSED", clean.lstrip("⏸️ ").strip()[:130], "barge_msg"),
        }

    if "[LANE 4 |" in clean:
        return {"badge": "LANE 4", "status": clean[:105]}

    if clean.startswith("↳"):
        return {"status": f"🖱️ {clean.lstrip('↳ ').strip()[:100]}"}

    if "Result:" in clean and "✅" in clean:
        body = clean.split("Result:", 1)[1].strip()
        return {"status": f"✅ {body[:100]}", "log": ("ACTION", body[:130], "action_msg")}

    if clean.startswith(("👁️", "🗜️", "📚", "🖱️")):
        return {"status": clean[:105]}

    if "[Live Session Timeout]" in clean or "Going on standby" in clean:
        return {"badge": "STANDBY", "status": "💤 Standby — Say 'Jarvis' or press Ctrl+Alt+J"}

    if "[Voice Module DETACHED]" in clean:
        return {"badge": "HOTKEY", "status": "🔌 Voice detached (Ctrl+Alt+V to re-attach)"}

    if "[Voice Module RE-ATTACHED]" in clean:
        return {"badge": "LISTENING", "status": "🔌 Voice re-attached — Hands-free active"}

    if "Turn finished: COMPLETED" in clean:
        return {"badge": "READY"}

    if _RE_ERROR.search(clean):
        return {
            "badge": "ALERT",
            "status": f"⚠️ {clean[:100]}",
            "log": ("ALERT", clean[:130], "error_msg"),
        }

    if clean.startswith(STATUS_PREFIXES):
        return {"status": clean[:105]}
    return None


class _StdoutTee:
    """Thread-safe stdout/stderr interceptor forwarding complete lines to the HUD parser."""
    def __init__(self, orig, on_event):
        self._orig = orig
        self._on_event = on_event
        self._buf = ""
        self._lock = threading.Lock()

    @property
    def encoding(self):
        return getattr(self._orig, "encoding", "utf-8")

    def isatty(self) -> bool:
        try:
            return bool(self._orig.isatty())
        except Exception:
            return False

    def write(self, data: str) -> int:
        if not data:
            return 0
        try:
            n = self._orig.write(data)
        except Exception:
            n = len(data)
        with self._lock:
            self._buf += data
            while "\n" in self._buf or "\r" in self._buf:
                candidates = [i for i in (self._buf.find("\n"), self._buf.find("\r")) if i != -1]
                sep_idx = min(candidates)
                is_cr = (self._buf[sep_idx] == "\r")
                line = self._buf[:sep_idx]
                self._buf = self._buf[sep_idx + 1:]
                ev = parse_line_for_ui(line, is_transient=is_cr)
                if ev:
                    self._on_event(ev)
        return n if isinstance(n, int) else len(data)

    def flush(self) -> None:
        try:
            self._orig.flush()
        except Exception:
            pass


class JarvisFloatingBar:
    def __init__(self, on_stop=None):
        self._on_stop_cb = on_stop
        self._cmd_q: queue.Queue[tuple[str, dict]] = queue.Queue()
        self._ui_q: queue.Queue[tuple] = queue.Queue()
        self.last_external_hwnd = 0
        self._my_pid = os.getpid()
        self._closed = False
        self._closing = False
        self._last_cmd = ""
        self._drag = (0, 0)
        self.log_open = False

        # Word-by-word caption state (main Tk thread only)
        self._pending_words: list[str] = []
        self._active_tag = "jarvis_msg"
        self._typewriter_job = None

        self.bar_w = 470
        self.slim_h = 74
        self.full_h = 264

        self.root = tk.Tk()
        self.root.title("JARVIS HUD")
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.92)
        self.root.overrideredirect(True)
        self.root.configure(bg="#090d16")

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{self.bar_w}x{self.slim_h}+{max(12, sw - self.bar_w - 18)}+{max(12, sh - self.slim_h - 56)}")

        self._build_ui()
        self.root.update_idletasks()
        self.stealth_ok, self.rounded_ok = apply_win32_stealth_and_round(self.root)
        if not self.stealth_ok and os.name == "nt":
            self._ui_q.put(("EVENT", {"status": "⚠️ Stealth capture hide unavailable on this Windows build"}))

        self._orig_stdout = sys.stdout
        self._orig_stderr = sys.stderr
        sys.stdout = _StdoutTee(self._orig_stdout, lambda ev: self._ui_q.put(("EVENT", ev)))
        sys.stderr = _StdoutTee(self._orig_stderr, lambda ev: self._ui_q.put(("EVENT", ev)))

        self.root.after(40, self._pump_ui)
        self.root.after(300, self._track_fg)

    def _build_ui(self):
        self.border = tk.Frame(
            self.root, bg="#090d16", highlightbackground="#1e3a5f", highlightthickness=1
        )
        self.border.pack(fill="both", expand=True)

        # Upward-expanding caption & action drawer (hidden until ▴ is toggled)
        self.log_frame = tk.Frame(self.border, bg="#090d16")
        log_hdr = tk.Frame(self.log_frame, bg="#0f172a")
        log_hdr.pack(fill="x")
        tk.Label(
            log_hdr, text="LIVE CAPTIONS", bg="#0f172a", fg="#94a3b8",
            font=("Consolas", 8, "bold"), padx=6, pady=2,
        ).pack(side="left")
        btn_clr = tk.Label(
            log_hdr, text="CLR", bg="#0f172a", fg="#64748b",
            font=("Consolas", 8, "bold"), cursor="hand2", padx=6, pady=2,
        )
        btn_clr.pack(side="right")
        btn_clr.bind("<Button-1>", lambda _: self._clear_log())

        self.log_text = tk.Text(
            self.log_frame, bg="#090d16", fg="#e2e8f0", font=("Segoe UI", 9),
            bd=0, highlightthickness=0, wrap="word", cursor="arrow",
            state="disabled", spacing1=2, spacing3=4, padx=6, pady=4,
        )
        self.log_text.pack(fill="both", expand=True)
        self.log_text.tag_configure("user_tag", foreground="#38bdf8", font=("Consolas", 8, "bold"))
        self.log_text.tag_configure("user_msg", foreground="#e0f2fe", font=("Segoe UI", 9, "bold"))
        self.log_text.tag_configure("jarvis_tag", foreground="#34d399", font=("Consolas", 8, "bold"))
        self.log_text.tag_configure("jarvis_msg", foreground="#d1fae5", font=("Segoe UI", 9))
        self.log_text.tag_configure("action_msg", foreground="#94a3b8", font=("Consolas", 8))
        self.log_text.tag_configure("barge_msg", foreground="#fbbf24", font=("Consolas", 8, "bold"))
        self.log_text.tag_configure("error_msg", foreground="#f87171", font=("Consolas", 8, "bold"))

        # Slim input bar
        self.top = tk.Frame(self.border, bg="#111827", padx=8, pady=4)
        self.top.pack(fill="x")

        self.badge = tk.Label(
            self.top, text="READY", bg="#10b981", fg="#052e16",
            font=("Consolas", 8, "bold"), padx=6, pady=1,
        )
        self.badge.pack(side="left")

        self.entry = tk.Entry(
            self.top, bg="#1f2937", fg="#f9fafb", insertbackground="#f9fafb",
            relief="flat", font=("Segoe UI", 10),
        )
        self.entry.pack(side="left", fill="x", expand=True, padx=6, ipady=3)
        self.entry.bind("<Return>", self._on_submit)
        self.entry.bind("<Up>", lambda _: (self.entry.delete(0, "end"), self.entry.insert(0, self._last_cmd)))

        self.btn_log = tk.Button(
            self.top, text="▴", command=self._toggle_log, bg="#1f2937", fg="#cbd5e1",
            relief="flat", font=("Segoe UI", 8, "bold"), padx=6, cursor="hand2",
        )
        self.btn_log.pack(side="left", padx=(0, 4))

        tk.Button(
            self.top, text="STOP", command=self._on_stop, bg="#ef4444", fg="white",
            relief="flat", font=("Segoe UI", 8, "bold"), padx=7, cursor="hand2",
        ).pack(side="left", padx=(0, 4))

        tk.Button(
            self.top, text="×", command=self._on_quit, bg="#374151", fg="#d1d5db",
            relief="flat", font=("Segoe UI", 9, "bold"), padx=6, cursor="hand2",
        ).pack(side="left")

        self.status = tk.Label(
            self.border, text="Ready — type a command (Esc x2 or STOP halts Lane 4)",
            bg="#0b1220", fg="#93c5fd", anchor="w", padx=10, pady=3, font=("Segoe UI", 8),
        )
        self.status.pack(fill="x")

        for wgt in (self.top, self.badge, self.status, log_hdr):
            wgt.bind("<ButtonPress-1>", self._drag_start)
            wgt.bind("<B1-Motion>", self._drag_move)

    def _drag_start(self, e):
        self._drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _drag_move(self, e):
        self.root.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")

    def _toggle_log(self):
        x = self.root.winfo_x()
        curr_h = self.full_h if self.log_open else self.slim_h
        bottom = self.root.winfo_y() + curr_h
        self.log_open = not self.log_open
        new_h = self.full_h if self.log_open else self.slim_h
        if self.log_open:
            self.log_frame.pack(fill="both", expand=True, padx=6, pady=(6, 0), before=self.top)
            self.btn_log.config(text="▾")
        else:
            self.log_frame.pack_forget()
            self.btn_log.config(text="▴")
        self.root.geometry(f"{self.bar_w}x{new_h}+{x}+{max(10, bottom - new_h)}")

    def _clear_log(self):
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.config(state="disabled")
        self.status.config(text="Log cleared — Ready")

    def _trim_log(self):
        lines = int(self.log_text.index("end-1c").split(".")[0])
        if lines > 70:
            self.log_text.delete("1.0", f"{lines - 55}.0")

    def _append_log(self, prefix: str, text: str, tag: str):
        self.log_text.config(state="normal")
        if prefix:
            self.log_text.insert("end", f"[{prefix}] ", tag)
        self.log_text.insert("end", f"{text}\n", tag)
        self._trim_log()
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    def _start_stream(self, speaker: str, full_text: str):
        if self._pending_words:
            self.log_text.config(state="normal")
            self.log_text.insert("end", " ".join(self._pending_words) + "\n", self._active_tag)
            self.log_text.config(state="disabled")
            self._pending_words.clear()
        if self._typewriter_job:
            try:
                self.root.after_cancel(self._typewriter_job)
            except Exception:
                pass
            self._typewriter_job = None

        self.log_text.config(state="normal")
        if speaker == "YOU":
            self.log_text.insert("end", "🎙️ YOU: ", "user_tag")
            self._active_tag = "user_msg"
        else:
            self.log_text.insert("end", "🔊 JARVIS: ", "jarvis_tag")
            self._active_tag = "jarvis_msg"
        self.log_text.see("end")
        self.log_text.config(state="disabled")
        self._pending_words = full_text.strip().split()
        self._step_typewriter()

    def _step_typewriter(self):
        if not self._pending_words:
            self.log_text.config(state="normal")
            self.log_text.insert("end", "\n", self._active_tag)
            self._trim_log()
            self.log_text.see("end")
            self.log_text.config(state="disabled")
            self._typewriter_job = None
            return
        word = self._pending_words.pop(0)
        sep = " " if self._pending_words else ""
        self.log_text.config(state="normal")
        self.log_text.insert("end", word + sep, self._active_tag)
        self.log_text.see("end")
        self.log_text.config(state="disabled")
        self._typewriter_job = self.root.after(28, self._step_typewriter)

    def _apply_badge(self, mode: str):
        bg, fg, bdr, lbl = BADGE_STYLES.get(mode, BADGE_STYLES["READY"])
        self.badge.config(bg=bg, fg=fg, text=lbl)
        self.border.config(highlightbackground=bdr)

    def _pump_ui(self):
        if self._closed:
            return
        try:
            while True:
                item = self._ui_q.get_nowait()
                kind = item[0]
                if kind == "CLOSE":
                    self._destroy_now()
                    return
                if kind == "FOCUS_ENTRY":
                    self.root.deiconify()
                    self.root.lift()
                    self.entry.focus_force()
                elif kind == "STATE":
                    _, mode, text = item
                    self._apply_badge(mode)
                    if text:
                        self.status.config(text=text[:105])
                elif kind == "EVENT":
                    ev = item[1]
                    if ev.get("badge"):
                        self._apply_badge(ev["badge"])
                    if ev.get("status"):
                        self.status.config(text=ev["status"][:105])
                    if ev.get("log"):
                        self._append_log(*ev["log"])
                    if ev.get("stream"):
                        self._start_stream(*ev["stream"])
        except queue.Empty:
            pass
        if not self._closed:
            self.root.after(40, self._pump_ui)

    def _track_fg(self):
        if self._closed:
            return
        try:
            fg = int(user32.GetForegroundWindow() or 0)
            if fg:
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
                if int(pid.value) != self._my_pid:
                    self.last_external_hwnd = fg
        except Exception:
            pass
        self.root.after(300, self._track_fg)

    def _on_submit(self, _=None):
        cmd = self.entry.get().strip()
        if not cmd:
            return
        self._last_cmd = cmd
        self.entry.delete(0, "end")
        self._apply_badge("BUSY")
        self.status.config(text=f"⏳ {cmd[:80]}")
        self._start_stream("YOU", cmd)
        hwnd = self.last_external_hwnd
        _focus_hwnd(hwnd)
        # Brief delay lets Windows finish bringing target window forward before Lane 4 scans
        self.root.after(140, lambda: self._cmd_q.put((cmd, {"source": "bar", "hwnd": hwnd})))

    def _on_stop(self):
        ABORT_EVENT.set()
        if callable(self._on_stop_cb):
            try:
                self._on_stop_cb()
            except Exception:
                pass
        self._apply_badge("READY")
        self.status.config(text="🛑 Stopped active action.")

    def _on_quit(self):
        if self._closing:
            return
        self._closing = True
        self._cmd_q.put(("/quit", {"source": "ui"}))
        # Give worker thread enough time to run hub.shutdown() cleanly before destroying Tk
        self.root.after(4500, self._destroy_now)

    def _destroy_now(self):
        if self._closed:
            return
        self._closed = True
        for attr, orig in (("stdout", self._orig_stdout), ("stderr", self._orig_stderr)):
            cur = getattr(sys, attr, None)
            if isinstance(cur, _StdoutTee):
                setattr(sys, attr, orig)
            elif isinstance(getattr(cur, "_orig", None), _StdoutTee):
                cur._orig = orig
        try:
            self.root.destroy()
        except Exception:
            pass

    # --- Thread-safe public API for worker / voice threads ---
    def get_last_external_hwnd(self) -> int:
        return self.last_external_hwnd

    def set_on_stop(self, callback) -> None:
        self._on_stop_cb = callback

    def focus_entry(self) -> None:
        if not self._closed:
            self._ui_q.put(("FOCUS_ENTRY",))

    def set_status(self, text: str) -> None:
        if not self._closed:
            self._ui_q.put(("EVENT", {"status": text}))

    def set_state(self, mode: str, text: str | None = None) -> None:
        if not self._closed:
            self._ui_q.put(("STATE", mode, text))

    def push_command(self, cmd: str, meta: dict | None = None) -> None:
        clean = (cmd or "").strip()
        if clean and not self._closed:
            self._cmd_q.put((clean, dict(meta or {"source": "external"})))

    def next_command_event(self, is_paused: bool = False) -> tuple[str, dict] | None:
        self.set_state("PAUSED" if is_paused else "READY")
        try:
            return self._cmd_q.get(timeout=1.5)
        except queue.Empty:
            return None

    def next_command(self, is_paused: bool = False) -> str | None:
        item = self.next_command_event(is_paused=is_paused)
        return item[0] if item else None

    def close(self) -> None:
        if not self._closed:
            self._ui_q.put(("CLOSE",))

    def run_with(self, worker_fn) -> None:
        start_panic_listener()
        worker_t = threading.Thread(target=worker_fn, args=(self,), daemon=True)
        worker_t.start()
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            self._on_quit()
            worker_t.join(timeout=4.0)
            self._destroy_now()


if __name__ == "__main__":
    if "--check" in sys.argv:
        assert parse_line_for_ui("[Barge-In Meter] Mic RMS: 0.001 | Active Frames: 0/3") is None
        assert parse_line_for_ui('🎙️ [You (410ms | Neural-Match: 0.61)]: "open spotify"')["badge"] == "HEARD YOU"
        assert parse_line_for_ui('🔊 [JARVIS | Style=NORMAL | Speed=0%]: "Done."')["stream"] == ("JARVIS", "Done.")
        assert parse_line_for_ui("   🗜️  Headroom: 1800 -> 900 tokens (saved 900)")["status"].startswith("🗜️")
        assert parse_line_for_ui("   👁️ [Optic Nerve | gemini-3.8-flash] Locked 'Send'")["status"].startswith("👁️")
        assert parse_line_for_ui("   📚 [MEMORY: FTS5 | 2 item(s) | 80 tok | 3ms]")["status"].startswith("📚")
        assert parse_line_for_ui("🤖 [LANE 4 | Step 1 | uia | 3200ms] click: play")["badge"] == "LANE 4"
        assert parse_line_for_ui("ERROR: Ollama down")["badge"] == "ALERT"
        assert parse_line_for_ui("⏸️  [WALL PAUSED | Step 2] Pick account")["badge"] == "PAUSED"
        print("✅ Unified jarvis_bar.py self-check passed!")
    else:
        bar = JarvisFloatingBar()
        print(f"Stealth capture hide: {bar.stealth_ok} | Rounded corners: {bar.rounded_ok}")
        bar.root.mainloop()
