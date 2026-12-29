# file_ops_test.py
"""
ISOLATED REAL FILE & FOLDER ENGINE FOR JARVIS SANDBOX (v2 — LIVE DETECTIVE + READ/WRITE).
  - search_filesystem   : Instant Everything CLI or Smart Python Scan (matches names + folder paths)
  - search_file_content : Detective search INSIDE .txt/.md/.py/.json/.csv/.pdf files across drives
  - read_file           : Chunked, memory-safe reader for text, code, and PDF files
  - write_file          : Create or append to notes/files safely (blocks silent overwrite)
  - list_folder         : Peek inside a folder
  - open_folder         : Open a folder in Windows Explorer
  - create_folder       : Create a new folder
  - copy_item / move_item / trash_item / check_disk_space
"""
import os
import re
import time
import string
import shutil
import winreg
import subprocess

try:
    from send2trash import send2trash
    HAS_SEND2TRASH = True
except ImportError:
    HAS_SEND2TRASH = False

try:
    from pypdf import PdfReader
    HAS_PYPDF = True
except ImportError:
    HAS_PYPDF = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

PROTECTED_PREFIXES = (
    r"c:\windows",
    r"c:\program files",
    r"c:\program files (x86)",
    r"c:\programdata",
    r"c:\$recycle.bin",
    r"c:\system volume information",
)

SKIP_DIR_NAMES = {
    "$recycle.bin",
    "system volume information",
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "appdata",
    "node_modules",
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".gradle",
    ".idea",
    "androidsdk",
    "site-packages",
    "windowsapps",
    "wpsystem",
    "xboxgames",
}

TEXT_EXTENSIONS = {".txt", ".md", ".py", ".json", ".csv", ".log", ".ini", ".cfg", ".html", ".css", ".js", ".c", ".cpp", ".java"}
READABLE_EXTENSIONS = TEXT_EXTENSIONS | {".pdf"}


# =====================================================================
# SAFETY GUARDRAILS
# =====================================================================
def _norm_path(p: str) -> str:
    return os.path.normpath(os.path.expandvars((p or "").strip().strip('"')))


def _get_protected_roots() -> set[str]:
    roots = {f"{d.lower()}:\\" for d in string.ascii_uppercase}
    home = os.path.normpath(os.path.expanduser("~")).lower()
    roots.add(home)
    for sub in ("desktop", "downloads", "documents", "pictures", "videos", "music", "onedrive"):
        roots.add(os.path.join(home, sub))
        roots.add(os.path.join(home, "onedrive", sub))
    return roots


PROTECTED_EXACT_ROOTS = _get_protected_roots()


_PROTECTED_SERVER_DIR = os.path.abspath(BASE_DIR).lower().rstrip("\\")
_PROTECTED_SENSITIVE_EXTS = {".env", ".py", ".bat", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm", ".db"}


def _check_safe_path(path: str, allow_protected_read: bool = False) -> str | None:
    if not path:
        return "ERROR: Empty path."
    abs_p = os.path.abspath(_norm_path(path))
    low = abs_p.lower().rstrip("\\")

    if not allow_protected_read:
        if (low + "\\") in PROTECTED_EXACT_ROOTS or low in PROTECTED_EXACT_ROOTS:
            return f"ERROR: SAFETY_BLOCK — Refused to modify core system/user root folder '{abs_p}'."
        for pref in PROTECTED_PREFIXES:
            if low == pref or low.startswith(pref + "\\"):
                return f"ERROR: SAFETY_BLOCK — Refused to modify protected Windows directory '{abs_p}'."
        if low == _PROTECTED_SERVER_DIR or low.startswith(_PROTECTED_SERVER_DIR + "\\"):
            return f"ERROR: SAFETY_BLOCK — Refused to modify protected JARVIS code folder '{abs_p}'."
        base = os.path.basename(low)
        _, ext = os.path.splitext(base)
        if base == ".env" or base.startswith(".env.") or ext in _PROTECTED_SENSITIVE_EXTS or base.endswith((".sqlite3-wal", ".sqlite3-shm")):
            return f"ERROR: SAFETY_BLOCK — Refused to modify sensitive code, database, or environment file '{abs_p}'."
    return None


def _human_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 ** 2:
        return f"{num_bytes / 1024:.1f} KB"
    if num_bytes < 1024 ** 3:
        return f"{num_bytes / (1024 ** 2):.1f} MB"
    return f"{num_bytes / (1024 ** 3):.2f} GB"


def _item_size_bytes(path: str, max_files: int = 2000) -> int:
    if os.path.isfile(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    total = 0
    seen = 0
    for root, _, files in os.walk(path):
        for fn in files:
            seen += 1
            if seen > max_files:
                return total
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total


# =====================================================================
# 1. TWO-SPEED SEARCH ENGINE (NAMES + FOLDER PATH CLUES)
# =====================================================================
def _find_es_exe() -> str | None:
    found = shutil.which("es")
    if found:
        return found
    for cand in (
        r"C:\Program Files\Everything\es.exe",
        r"C:\Program Files (x86)\Everything\es.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\es.exe"),
    ):
        if os.path.isfile(cand):
            return cand
    return None


def _search_via_everything(query: str, item_type: str, folder_hint: str, max_results: int) -> list[str] | None:
    es_path = _find_es_exe()
    if not es_path:
        return None

    cmd = [es_path, "-n", str(max_results), "-timeout", "1500"]
    if item_type == "folder":
        cmd.append("/ad")
    elif item_type == "file":
        cmd.append("/a-d")

    if folder_hint:
        hint_norm = _norm_path(folder_hint)
        if os.path.isdir(hint_norm):
            cmd.extend(["-path", hint_norm])

    tokens = [t for t in re.split(r"[\s]+", query.strip()) if t]
    cmd.extend(tokens)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=3.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            return None
        lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        cleaned = [
            p for p in lines
            if not any(p.lower().startswith(pref) for pref in PROTECTED_PREFIXES)
            and "\\appdata\\" not in p.lower()
            and "\\$recycle.bin\\" not in p.lower()
        ]
        return cleaned[:max_results]
    except Exception:
        return None


def _get_default_search_roots() -> list[str]:
    roots = []
    seen = set()

    def _add(p: str):
        if not p:
            return
        norm = os.path.normpath(os.path.expandvars(p))
        k = norm.lower()
        if k not in seen and os.path.isdir(norm):
            seen.add(k)
            roots.append(norm)

    shell_keys = (
        "Desktop",
        "{374DE290-123F-4565-9164-39C4925E467B}",
        "Personal",
        "My Pictures",
        "My Video",
        "My Music",
    )
    try:
        reg_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path) as key:
            for val_name in shell_keys:
                try:
                    raw_p, _ = winreg.QueryValueEx(key, val_name)
                    _add(str(raw_p))
                except Exception:
                    pass
    except Exception:
        pass

    home = os.path.expanduser("~")
    for sub in ("Desktop", "Downloads", "Documents", "Pictures", "Videos", "Music"):
        _add(os.path.join(home, sub))

    for drv in ("D:\\", "E:\\", "F:\\"):
        if os.path.isdir(drv):
            _add(drv)

    return roots


def _search_via_python(query: str, item_type: str, folder_hint: str, max_results: int, max_sec: float = 2.5) -> list[str]:
    q_low = query.lower().strip()
    tokens = [t for t in re.split(r"[\s_\-]+", q_low) if len(t) >= 2]
    if not tokens and q_low:
        tokens = [q_low]

    if folder_hint and os.path.isdir(_norm_path(folder_hint)):
        roots = [_norm_path(folder_hint)]
    else:
        roots = _get_default_search_roots()

    deadline = time.perf_counter() + max_sec
    hits: list[str] = []
    seen_paths = set()

    queue = [(r, 0) for r in roots]
    while queue and len(hits) < max_results and time.perf_counter() < deadline:
        curr_dir, depth = queue.pop(0)
        if depth > 5:
            continue
        try:
            with os.scandir(curr_dir) as it:
                for entry in it:
                    if time.perf_counter() >= deadline or len(hits) >= max_results:
                        break
                    name_low = entry.name.lower()
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue

                    if is_dir and (name_low in SKIP_DIR_NAMES or name_low.startswith(".")):
                        continue

                    path_norm = os.path.normpath(entry.path)
                    path_key = path_norm.lower()
                    if path_key not in seen_paths:
                        matches_type = (
                            item_type == "any"
                            or (item_type == "folder" and is_dir)
                            or (item_type == "file" and not is_dir)
                        )
                        # Match against BOTH filename AND full path (catches parent folder clues!)
                        if matches_type and (
                            q_low in name_low
                            or all(tok in name_low for tok in tokens)
                            or (len(tokens) >= 2 and all(tok in path_key for tok in tokens))
                        ):
                            seen_paths.add(path_key)
                            hits.append(path_norm)

                    if is_dir and depth < 5:
                        queue.append((path_norm, depth + 1))
        except (PermissionError, OSError):
            continue

    return hits


def search_filesystem(query: str, item_type: str = "any", folder_hint: str = "", max_results: int = 12) -> str:
    q = (query or "").strip()
    kind = (item_type or "any").strip().lower()
    if kind not in ("file", "folder", "any"):
        kind = "any"
    if not q:
        return "ERROR: Please provide a filename or folder keyword to search."

    t0 = time.perf_counter()
    engine = "Everything CLI"
    hits = _search_via_everything(q, kind, folder_hint, max_results)
    if hits is None:
        engine = "Smart Python Scan"
        hits = _search_via_python(q, kind, folder_hint, max_results)
    ms = (time.perf_counter() - t0) * 1000.0

    if not hits:
        return f"NOT_FOUND ({engine}, {ms:.0f}ms): No {kind} matching '{q}' found."

    lines = [f"FOUND {len(hits)} match(es) via {engine} ({ms:.0f}ms):"]
    for p in hits:
        if os.path.isdir(p):
            lines.append(f"  [FOLDER] {p}")
        else:
            sz = _human_size(_item_size_bytes(p))
            lines.append(f"  [FILE]   {p} ({sz})")
    return "\n".join(lines)


# =====================================================================
# 2. DETECTIVE CONTENT SEARCH (SEARCH INSIDE FILES ACROSS DRIVES)
# =====================================================================
def _extract_snippet(text: str, query_low: str, tokens: list[str]) -> str | None:
    low = text.lower()
    pos = low.find(query_low)
    if pos == -1:
        if not tokens or not all(t in low for t in tokens):
            return None
        pos = low.find(tokens[0])
    start = max(0, pos - 45)
    end = min(len(text), pos + 95)
    snippet = re.sub(r"\s+", " ", text[start:end]).strip()
    return f"...{snippet}..."


def _peek_file_text(path: str, max_bytes: int = 200_000) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        if not HAS_PYPDF:
            return ""
        try:
            reader = PdfReader(path)
            chunks = []
            for page in reader.pages[:6]:
                chunks.append(page.extract_text() or "")
                if sum(len(c) for c in chunks) > 30_000:
                    break
            return "\n".join(chunks)
        except Exception:
            return ""

    if ext in TEXT_EXTENSIONS:
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read(max_bytes)
        except Exception:
            return ""
    return ""


def search_file_content(query: str, folder_hint: str = "", max_results: int = 8, max_sec: float = 4.0) -> str:
    """
    Hunts INSIDE readable files (.txt, .md, .py, .json, .csv, .pdf) across user folders & D: drive
    when the user doesn't remember the filename or drive — only what is written inside.
    """
    q = (query or "").strip()
    if not q:
        return "ERROR: Please provide a keyword or phrase to search inside files."

    q_low = q.lower()
    tokens = [t for t in re.split(r"[\s_\-]+", q_low) if len(t) >= 2]
    if not tokens:
        tokens = [q_low]

    if folder_hint and os.path.isdir(_norm_path(folder_hint)):
        roots = [_norm_path(folder_hint)]
    else:
        roots = _get_default_search_roots()

    t0 = time.perf_counter()
    deadline = t0 + max_sec
    matches: list[tuple[str, str]] = []
    seen = set()
    scanned = 0

    queue = [(r, 0) for r in roots]
    while queue and len(matches) < max_results and time.perf_counter() < deadline:
        curr_dir, depth = queue.pop(0)
        if depth > 4:
            continue
        try:
            with os.scandir(curr_dir) as it:
                for entry in it:
                    if time.perf_counter() >= deadline or len(matches) >= max_results:
                        break
                    name_low = entry.name.lower()
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue

                    if is_dir:
                        if name_low not in SKIP_DIR_NAMES and not name_low.startswith(".") and depth < 4:
                            queue.append((os.path.normpath(entry.path), depth + 1))
                        continue

                    ext = os.path.splitext(name_low)[1]
                    if ext not in READABLE_EXTENSIONS:
                        continue

                    path_norm = os.path.normpath(entry.path)
                    pkey = path_norm.lower()
                    if pkey in seen:
                        continue
                    seen.add(pkey)

                    try:
                        # Skip huge files (>5 MB for PDFs, >1 MB for text) to stay fast
                        sz = entry.stat(follow_symlinks=False).st_size
                        if (ext == ".pdf" and sz > 5 * 1024 * 1024) or (ext != ".pdf" and sz > 1 * 1024 * 1024):
                            continue
                    except OSError:
                        continue

                    scanned += 1
                    text = _peek_file_text(path_norm)
                    if not text:
                        continue
                    snippet = _extract_snippet(text, q_low, tokens)
                    if snippet:
                        matches.append((path_norm, snippet))
        except (PermissionError, OSError):
            continue

    ms = (time.perf_counter() - t0) * 1000.0
    if not matches:
        pdf_note = "" if HAS_PYPDF else " (Note: install pypdf to search inside PDFs)"
        return f"NOT_FOUND (scanned {scanned} readable files in {ms:.0f}ms): No file text matched '{q}'.{pdf_note}"

    lines = [f"CONTENT MATCHES ({len(matches)} found across {scanned} files in {ms:.0f}ms):"]
    for p, snip in matches:
        lines.append(f"  [FILE] {p}\n         Preview: {snip}")
    return "\n".join(lines)


# =====================================================================
# 3. CHUNKED FILE READER & SAFE FILE WRITER
# =====================================================================
def read_file(file_path: str, start_char: int = 0, max_chars: int = 2400) -> str:
    """Safely reads a text, code, or PDF file in memory-friendly chunks."""
    p = _norm_path(file_path)
    if not p or not os.path.isfile(p):
        return f"ERROR: FILE_NOT_FOUND '{file_path}'."

    ext = os.path.splitext(p)[1].lower()
    start = max(0, int(start_char or 0))
    limit = max(200, min(3200, int(max_chars or 2400)))

    if ext == ".pdf":
        if not HAS_PYPDF:
            return "ERROR: Reading PDFs requires pypdf. Run `pip install pypdf`."
        try:
            reader = PdfReader(p)
            pages_text = []
            for idx, page in enumerate(reader.pages, start=1):
                pages_text.append(f"--- Page {idx} ---\n" + (page.extract_text() or "").strip())
            full_text = "\n\n".join(pages_text)
        except Exception as e:
            return f"ERROR: Could not read PDF '{p}': {e}"
    else:
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                full_text = f.read()
        except PermissionError:
            return f"ERROR: Permission denied reading '{p}'."
        except Exception as e:
            return f"ERROR: Could not read '{p}': {e}"

    total = len(full_text)
    if total == 0:
        return f"FILE '{p}' is empty."

    chunk = full_text[start : start + limit]
    end = start + len(chunk)
    more = f" | MORE AVAILABLE: call read_file(start_char={end}) to continue." if end < total else " | END OF FILE."
    return f"CONTENT of '{p}' (chars {start}-{end} of {total}{more}):\n{chunk}"


def write_file(file_path: str, content: str, mode: str = "create", overwrite: bool = False) -> str:
    """
    Creates a new text/note/code file or appends to an existing file safely.
    - mode='create': creates a new file (refuses silent overwrite unless overwrite=True).
    - mode='append': adds content to the end of an existing file (or creates it if missing).
    """
    p = _norm_path(file_path)
    err = _check_safe_path(p)
    if err:
        return err

    parent = os.path.dirname(p)
    if parent and not os.path.isdir(parent):
        return f"ERROR: PARENT_FOLDER_NOT_FOUND '{parent}'. Create the folder first or pick an existing folder."

    m = (mode or "create").strip().lower()
    if m == "append":
        try:
            prefix = "\n" if (os.path.isfile(p) and os.path.getsize(p) > 0) else ""
            with open(p, "a", encoding="utf-8") as f:
                f.write(prefix + (content or ""))
            return f"SUCCESS: Appended {len(content or '')} characters to '{p}'."
        except PermissionError:
            return f"ERROR: Permission denied writing to '{p}'."
        except Exception as e:
            return f"ERROR: Write failed: {e}"

    if os.path.exists(p) and not overwrite:
        return f"ERROR: FILE_ALREADY_EXISTS — '{p}' already exists. Ask the user before overwriting, or use mode='append'."

    try:
        with open(p, "w", encoding="utf-8") as f:
            f.write(content or "")
        return f"SUCCESS: Wrote {len(content or '')} characters to '{p}'."
    except PermissionError:
        return f"ERROR: Permission denied creating '{p}'."
    except Exception as e:
        return f"ERROR: Write failed: {e}"


# =====================================================================
# 4. FOLDER INSPECTION, CREATION, COPY, MOVE, SAFE TRASH & DISK SPACE
# =====================================================================
def list_folder(folder_path: str, limit: int = 25) -> str:
    p = _norm_path(folder_path)
    if not p or not os.path.isdir(p):
        return f"ERROR: Folder does not exist: '{folder_path}'"

    folders, files = [], []
    try:
        with os.scandir(p) as it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        folders.append(f"  [FOLDER] {entry.name}")
                    else:
                        sz = _human_size(entry.stat(follow_symlinks=False).st_size)
                        files.append(f"  [FILE]   {entry.name} ({sz})")
                except OSError:
                    continue
    except PermissionError:
        return f"ERROR: Permission denied reading '{p}'."

    folders.sort()
    files.sort()
    combined = folders + files
    total = len(combined)
    shown = combined[:limit]
    header = f"CONTENTS of '{p}' ({len(folders)} folder(s), {len(files)} file(s)):"
    footer = f"\n  ... and {total - limit} more item(s)." if total > limit else ""
    return header + ("\n" + "\n".join(shown) if shown else "\n  (Empty folder)") + footer

def open_folder(folder_path: str) -> str:
    """Opens an existing folder in Windows File Explorer."""
    p = _norm_path(folder_path)
    if not p or not os.path.isdir(p):
        return f"ERROR: FOLDER_NOT_FOUND — '{folder_path}' does not exist."
    try:
        subprocess.Popen(["explorer.exe", p])
        return f"SUCCESS: Opened folder '{p}' in File Explorer."
    except Exception as e:
        return f"ERROR: Could not open folder '{p}': {e}"


def create_folder(folder_path: str) -> str:
    p = _norm_path(folder_path)
    err = _check_safe_path(p)
    if err:
        return err
    if os.path.isdir(p):
        return f"ALREADY_EXISTS: Folder '{p}' already exists."
    try:
        os.makedirs(p, exist_ok=False)
        return f"SUCCESS: Created folder '{p}'."
    except PermissionError:
        return f"ERROR: Permission denied creating '{p}'."
    except Exception as e:
        return f"ERROR: Could not create folder '{p}': {e}"


def copy_item(source_path: str, dest_folder: str, overwrite: bool = False) -> str:
    src = _norm_path(source_path)
    dst_dir = _norm_path(dest_folder)

    if not os.path.exists(src):
        return f"ERROR: SOURCE_NOT_FOUND '{src}'."
    if not os.path.isdir(dst_dir):
        return f"ERROR: DEST_FOLDER_NOT_FOUND '{dst_dir}'."

    err = _check_safe_path(dst_dir)
    if err:
        return err

    target_path = os.path.join(dst_dir, os.path.basename(src))

    if os.path.isdir(src):
        if os.path.abspath(dst_dir).lower().startswith(os.path.abspath(src).lower() + "\\") or os.path.abspath(dst_dir).lower() == os.path.abspath(src).lower():
            return f"ERROR: Cannot copy folder '{src}' inside itself."

    if os.path.exists(target_path) and not overwrite:
        return f"ERROR: FILE_ALREADY_EXISTS — '{target_path}' already exists. Ask the user before overwriting."

    needed = _item_size_bytes(src)
    try:
        _, _, free = shutil.disk_usage(dst_dir)
        if needed > free:
            return f"ERROR: DISK_FULL — Needs {_human_size(needed)}, but destination drive only has {_human_size(free)} free."
    except OSError:
        pass

    try:
        if os.path.isdir(src):
            shutil.copytree(src, target_path, dirs_exist_ok=overwrite)
        else:
            shutil.copy2(src, target_path)
        return f"SUCCESS: COPIED '{src}' -> '{target_path}'."
    except PermissionError:
        return f"ERROR: PERMISSION_DENIED or FILE_LOCKED while copying '{src}'."
    except Exception as e:
        return f"ERROR: Copy failed: {e}"


def move_item(source_path: str, dest_folder: str, overwrite: bool = False) -> str:
    src = _norm_path(source_path)
    dst_dir = _norm_path(dest_folder)

    if not os.path.exists(src):
        return f"ERROR: SOURCE_NOT_FOUND '{src}'."
    if not os.path.isdir(dst_dir):
        return f"ERROR: DEST_FOLDER_NOT_FOUND '{dst_dir}'."

    for check_p in (src, dst_dir):
        err = _check_safe_path(check_p)
        if err:
            return err

    target_path = os.path.join(dst_dir, os.path.basename(src))
    if os.path.abspath(src).lower() == os.path.abspath(target_path).lower():
        return f"ALREADY_THERE: '{src}' is already inside '{dst_dir}'."

    if os.path.exists(target_path):
        if not overwrite:
            return f"ERROR: FILE_ALREADY_EXISTS — '{target_path}' already exists. Ask the user before overwriting."
        if HAS_SEND2TRASH:
            send2trash(target_path)
        else:
            return "ERROR: Install send2trash (`pip install send2trash`) to safely replace existing items."

    if os.path.splitdrive(src)[0].lower() != os.path.splitdrive(dst_dir)[0].lower():
        needed = _item_size_bytes(src)
        try:
            _, _, free = shutil.disk_usage(dst_dir)
            if needed > free:
                return f"ERROR: DISK_FULL — Needs {_human_size(needed)}, but destination drive only has {_human_size(free)} free."
        except OSError:
            pass

    try:
        shutil.move(src, target_path)
        return f"SUCCESS: MOVED '{src}' -> '{target_path}'."
    except PermissionError:
        return f"ERROR: FILE_LOCKED or PERMISSION_DENIED — '{src}' may be open in another app."
    except Exception as e:
        return f"ERROR: Move failed: {e}"


def trash_item(target_path: str) -> str:
    p = _norm_path(target_path)
    if not os.path.exists(p):
        return f"ERROR: NOT_FOUND '{p}'."
    err = _check_safe_path(p)
    if err:
        return err
    if not HAS_SEND2TRASH:
        return "ERROR: send2trash is not installed. Run `pip install send2trash` for safe Recycle Bin deletion."

    try:
        send2trash(p)
        return f"SUCCESS: Moved '{p}' to Windows Recycle Bin (recoverable)."
    except PermissionError:
        return f"ERROR: FILE_LOCKED or PERMISSION_DENIED — could not move '{p}' to Recycle Bin."
    except Exception as e:
        return f"ERROR: Recycle Bin move failed: {e}"


def check_disk_space() -> str:
    lines = ["LIVE DISK SPACE:"]
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if os.path.isdir(root):
            try:
                total, used, free = shutil.disk_usage(root)
                pct = round((used / total) * 100.0, 1) if total else 0.0
                lines.append(
                    f"  {letter}:  {_human_size(free)} free  /  {_human_size(total)} total  ({pct}% used)"
                )
            except OSError:
                continue
    return "\n".join(lines)


if __name__ == "__main__":
    print("=" * 74)
    print("🧪 JARVIS LIVE DETECTIVE & READ/WRITE SELF-TEST")
    print("=" * 74)
    print(f"PDF Support   : {'READY (pypdf installed)' if HAS_PYPDF else 'OPTIONAL (run: pip install pypdf)'}")
    print("\n🔎 Content Detective Test ('SystemAwarenessDaemon'):")
    print(search_file_content("SystemAwarenessDaemon", folder_hint=BASE_DIR))

    test_note = os.path.join(BASE_DIR, "_detective_temp_note.txt")
    print("\n📝 Write / Read / Cleanup Test:")
    print(" 1.", write_file(test_note, "JEE Physics Plan: Revise Ray Optics and Electrostatics."))
    print(" 2.", write_file(test_note, "Also solve 20 PYQs tonight.", mode="append"))
    print(" 3.", read_file(test_note))
    if HAS_SEND2TRASH:
        print(" 4.", trash_item(test_note))
    else:
        os.remove(test_note)
    print("=" * 74)