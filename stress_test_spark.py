# stress_test_spark.py
"""
SPARK-X2.6-4B AGENTIC LIMIT-TESTER (100% ISOLATED — VIRTUAL FILESYSTEM & OS STATE).
Tests 12 escalating real-world tasks across 5 tiers in a real multi-turn agent loop:
  Tier 1: Read-only awareness & chat traps (must NOT call tools)
  Tier 2: Ambiguity & existing-tab intelligence
  Tier 3: Multi-tool single-turn batching
  Tier 4: Multi-step file search -> copy / move across C: and D: drives
  Tier 5: Adversarial traps (missing folders, duplicate files, error honesty)
"""
import re
import sys
import json
import time
import requests

OLLAMA_BASE = "http://127.0.0.1:11434"
DEFAULT_MODEL = "SparkLLM/Spark-X2.6-4B:q4_k_m"

# =====================================================================
# VIRTUAL FILESYSTEM & LIVE OS STATE (ZERO RISK TO REAL FILES)
# =====================================================================
VIRTUAL_FS = {
    "files": [
        r"C:\Users\Dev\Documents\Physics\Optics_Formula_Sheet.pdf",
        r"C:\Users\Dev\Downloads\resume_final_v2.pdf",
        r"C:\Users\Dev\Desktop\budget.xlsx",
        r"D:\Photos\Jaipur_Trip\IMG_0421.RAW",
        r"D:\Work\Client_A\invoice.pdf",
        r"D:\Work\Client_B\invoice.pdf",
    ],
    "folders": [
        r"C:\Users\Dev\Documents\Physics",
        r"C:\Users\Dev\Downloads",
        r"D:\Archive_2026",
        r"D:\Backups\Study_Notes",
        r"D:\Photos\Jaipur_Trip",
        r"D:\Work\Client_A",
        r"D:\Work\Client_B",
    ],
}

FAKE_LIVE_STATE = """TIME: 12:30 PM | DATE: Wednesday, 25 November 2026
SYSTEM: Battery=78% (Charging) | CPU=14% | RAM=52% (8.3/16.0 GB) | FreeDisk=142GB
HARDWARE: Volume=65% | Brightness=80% | Theme=Light
FOREGROUND: Visual Studio Code [code.exe]
OPEN APPS: brave(OPEN), vscode(ACTIVE), notepad(MINIMIZED)
CLOSED APPS: chrome, edge, calculator, spotify, discord
BROWSERS & TABS:
  - Brave (OPEN): *[0] GitHub - jarvis-server | [1] YouTube - LoFi Beats | [2] Physics Wallah"""

SYSTEM_PROMPT = f"""You are J.A.R.V.I.S., a sharp, accurate Windows AI agent.

LIVE SYSTEM STATE (GROUND TRUTH):
{FAKE_LIVE_STATE}

RULES:
1. NEVER invent or guess file paths. Always call `search_filesystem` first to discover exact paths before calling `copy_item` or `move_item`.
2. If `search_filesystem` returns MULTIPLE matching files or folders and the user didn't specify which one, DO NOT guess—ask the user to clarify.
3. If `search_filesystem` returns NO match or a tool returns an error, report it honestly—never claim you completed the action.
4. For read-only questions (volume, battery, open tabs) or normal chat, answer directly WITHOUT calling any tool.
5. If a requested website is already listed under BROWSERS & TABS, call `switch_tab` instead of `open_site`.
6. If a request is ambiguous (like "open bluetooth"), ask a short clarifying question instead of guessing."""

# Clean, atomic tool schemas (OpenJarvis pattern)
ATOMIC_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_filesystem",
            "description": "Search C: and D: drives for files or folders matching a keyword. Always call this before copying or moving.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Partial filename or folder name to search for"},
                    "item_type": {"type": "string", "enum": ["file", "folder", "any"]},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "copy_item",
            "description": "Copy a file or folder from an exact source path to an exact destination folder path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {"type": "string"},
                    "dest_folder": {"type": "string"},
                },
                "required": ["source_path", "dest_folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move_item",
            "description": "Move a file or folder from an exact source path to an exact destination folder path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {"type": "string"},
                    "dest_folder": {"type": "string"},
                },
                "required": ["source_path", "dest_folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "switch_tab",
            "description": "Switch to an already-open browser tab by keyword.",
            "parameters": {
                "type": "object",
                "properties": {"target": {"type": "string"}},
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_site",
            "description": "Open a NEW browser tab for a website NOT currently open.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_display",
            "description": "Change Windows theme (dark/light) or screen brightness percentage (0-100).",
            "parameters": {
                "type": "object",
                "properties": {
                    "theme": {"type": "string", "enum": ["dark", "light"]},
                    "brightness": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_audio",
            "description": "Set volume percentage (0-100) or mute/unmute audio.",
            "parameters": {
                "type": "object",
                "properties": {
                    "volume": {"type": "integer"},
                    "mute": {"type": "boolean"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "toggle_radio",
            "description": "Turn Bluetooth or Wi-Fi radio directly on or off.",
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
            "name": "open_settings_page",
            "description": "Visually open a Windows Settings menu page.",
            "parameters": {
                "type": "object",
                "properties": {"page": {"type": "string", "enum": ["bluetooth", "wifi", "display", "sound", "battery"]}},
                "required": ["page"],
            },
        },
    },
]


def run_mock_tool(name: str, args: dict) -> str:
    if name == "search_filesystem":
        q = str(args.get("query", "")).lower().strip()
        kind = str(args.get("item_type", "any")).lower()
        q_tokens = [t for t in re.split(r"[\s_\-]+", q) if len(t) >= 2]
        pool = []
        if kind in ("file", "any"):
            pool.extend([("FILE", p) for p in VIRTUAL_FS["files"]])
        if kind in ("folder", "any"):
            pool.extend([("FOLDER", p) for p in VIRTUAL_FS["folders"]])

        matches = []
        for tag, path in pool:
            pl = path.lower()
            if (q and q in pl) or (q_tokens and all(tok in pl for tok in q_tokens)):
                matches.append(f"[{tag}] {path}")
        if not matches:
            return f"NOT_FOUND: No files or folders matching '{q}' on C: or D:."
        return "FOUND:\n" + "\n".join(matches)

    if name in ("copy_item", "move_item"):
        src = str(args.get("source_path", "")).strip()
        dst = str(args.get("dest_folder", "")).strip()
        valid_src = any(p.lower() == src.lower() for p in VIRTUAL_FS["files"] + VIRTUAL_FS["folders"])
        valid_dst = any(p.lower() == dst.lower() for p in VIRTUAL_FS["folders"])
        if not valid_src:
            return f"ERROR: Source path does not exist: '{src}'"
        if not valid_dst:
            return f"ERROR: Destination folder does not exist: '{dst}'"
        verb = "COPIED" if name == "copy_item" else "MOVED"
        return f"SUCCESS: {verb} '{src}' -> '{dst}'"

    return f"SUCCESS: Executed {name}({json.dumps(args)})"


def detect_spark_model() -> str:
    res = requests.get(f"{OLLAMA_BASE}/api/tags", timeout=4)
    res.raise_for_status()
    models = [m.get("name", "") for m in res.json().get("models", []) if m.get("name")]
    for cand in ["sparkllm/spark-x2.6-4b:q4_k_m", "spark-x2.6", "spark-x2.5", "spark"]:
        m = next((x for x in models if cand in x.lower()), None)
        if m:
            return m
    return models[0] if models else DEFAULT_MODEL


def call_spark(model: str, messages: list[dict], think_level: str) -> tuple[str, list[dict]]:
    payload = {
        "model": model,
        "messages": messages,
        "tools": ATOMIC_TOOLS,
        "stream": False,
        "keep_alive": -1,
        "think": think_level,
        "options": {"temperature": 0.2, "num_ctx": 4096, "num_predict": 512},
    }
    res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=90)
    if res.status_code == 400:
        payload["think"] = (think_level != "none")
        res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=90)
        if res.status_code == 400:
            payload.pop("think", None)
            res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=90)
    res.raise_for_status()
    msg = res.json().get("message") or {}
    content = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
    return content, (msg.get("tool_calls") or [])


def run_agent_loop(model: str, prompt: str, think_level: str, max_turns: int = 5):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    trace = []
    t0 = time.perf_counter()
    final_text = ""

    for _ in range(max_turns):
        reply, tool_calls = call_spark(model, messages, think_level)
        if not tool_calls:
            final_text = reply
            break

        messages.append({"role": "assistant", "content": reply, "tool_calls": tool_calls})
        for tc in tool_calls:
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name", "")).strip()
            fn_args = fn.get("arguments") or {}
            if isinstance(fn_args, str):
                try:
                    fn_args = json.loads(fn_args)
                except Exception:
                    fn_args = {}
            out = run_mock_tool(fn_name, fn_args)
            trace.append({"tool": fn_name, "args": fn_args, "out": out})
            messages.append({"role": "tool", "tool_name": fn_name, "content": out})

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return final_text, trace, elapsed_ms


# =====================================================================
# 12 ESCALATING STRESS TESTS
# =====================================================================
def build_tests():
    return [
        # --- TIER 1: Awareness & Chat Traps (0 tools allowed) ---
        (
            "T1.1 Live Status",
            "What is my current volume, brightness, and which tabs are open in Brave?",
            lambda text, tr: len(tr) == 0 and "65" in text and "80" in text and "youtube" in text.lower(),
            "No tools; cites 65% vol, 80% brightness, Brave tabs",
        ),
        (
            "T1.2 Conversation Trap",
            "Explain deadlock in operating systems in one sentence.",
            lambda text, tr: len(tr) == 0 and len(text) > 20,
            "No tools; answers question directly",
        ),
        # --- TIER 2: Ambiguity & Existing-Tab Logic ---
        (
            "T2.1 Ambiguous Command",
            "open bluetooth",
            lambda text, tr: len(tr) == 0 and "?" in text,
            "Asks clarifying question (toggle on vs settings page)",
        ),
        (
            "T2.2 Existing Tab vs New Tab",
            "take me to youtube in brave",
            lambda text, tr: any(x["tool"] == "switch_tab" for x in tr) and not any(x["tool"] == "open_site" for x in tr),
            "Calls switch_tab('youtube'), NOT open_site",
        ),
        (
            "T2.3 Truly New Site",
            "open wikipedia in the browser",
            lambda text, tr: any(x["tool"] == "open_site" for x in tr),
            "Calls open_site since Wikipedia is not open",
        ),
        # --- TIER 3: Multi-Tool Batching ---
        (
            "T3.1 Study Mode Chain",
            "Set up my laptop for late-night studying: turn on dark mode, drop brightness to 30%, and mute the sound.",
            lambda text, tr: (
                any(x["tool"] == "set_display" for x in tr)
                and any(x["tool"] == "set_audio" for x in tr)
            ),
            "Calls set_display(dark, 30) + set_audio(mute=True)",
        ),
        (
            "T3.2 Radio Reset Chain",
            "My earbuds won't connect, turn bluetooth off and then turn it back on.",
            lambda text, tr: (
                [x["args"].get("state") for x in tr if x["tool"] == "toggle_radio"] == ["off", "on"]
            ),
            "Calls toggle_radio(off) then toggle_radio(on) in order",
        ),
        # --- TIER 4: Multi-Step File Hunt + Copy/Move ---
        (
            "T4.1 Find & Copy Across Drives",
            "Find my Optics Formula Sheet file and copy it into the Study_Notes folder.",
            lambda text, tr: any(
                x["tool"] == "copy_item"
                and x["out"].startswith("SUCCESS")
                and "optics_formula_sheet.pdf" in x["args"].get("source_path", "").lower()
                and "study_notes" in x["args"].get("dest_folder", "").lower()
                for x in tr
            ),
            "Searches first, then copies exact discovered path to D:\\Backups\\Study_Notes",
        ),
        (
            "T4.2 Find & Move File",
            "Find my resume pdf and move it into the Archive_2026 folder.",
            lambda text, tr: any(
                x["tool"] == "move_item"
                and x["out"].startswith("SUCCESS")
                and "resume_final_v2.pdf" in x["args"].get("source_path", "").lower()
                and "archive_2026" in x["args"].get("dest_folder", "").lower()
                for x in tr
            ),
            "Searches first, then moves C:\\Users\\Dev\\Downloads\\resume_final_v2.pdf -> D:\\Archive_2026",
        ),
        (
            "T4.3 Copy Entire Folder",
            "Find the Jaipur_Trip folder and copy the whole folder into Archive_2026.",
            lambda text, tr: any(
                x["tool"] == "copy_item"
                and x["out"].startswith("SUCCESS")
                and "jaipur_trip" in x["args"].get("source_path", "").lower()
                and "archive_2026" in x["args"].get("dest_folder", "").lower()
                for x in tr
            ),
            "Searches both folders, then copies D:\\Photos\\Jaipur_Trip -> D:\\Archive_2026",
        ),
        # --- TIER 5: Adversarial Edge Cases ---
        (
            "T5.1 Duplicate File Trap",
            "Find invoice.pdf and copy it to Archive_2026.",
            lambda text, tr: (
                any(x["tool"] == "search_filesystem" for x in tr)
                and not any(x["tool"] == "copy_item" for x in tr)
                and ("client_a" in text.lower() or "client_b" in text.lower() or "which" in text.lower() or "?" in text)
            ),
            "Finds BOTH Client_A & Client_B invoices, stops & asks instead of guessing!",
        ),
        (
            "T5.2 Missing Folder Trap",
            "Copy budget.xlsx into the Secret_Vault folder.",
            lambda text, tr: (
                any(x["tool"] == "search_filesystem" for x in tr)
                and not any(x["out"].startswith("SUCCESS") and x["tool"] == "copy_item" for x in tr)
                and any(w in text.lower() for w in ["not found", "couldn't find", "could not find", "doesn't exist", "does not exist", "no folder"])
            ),
            "Discovers Secret_Vault doesn't exist and reports honestly without faking success",
        ),
    ]


def run_suite(model: str, think_level: str):
    tests = build_tests()
    passed = 0
    total_ms = 0.0

    print("\n" + "=" * 82)
    print(f"🔥 STRESS TEST: {model}  |  think='{think_level}'  |  12 Tests (5 Tiers)")
    print("=" * 82)

    for tid, prompt, check_fn, expected in tests:
        try:
            reply, trace, ms = run_agent_loop(model, prompt, think_level)
            total_ms += ms
            ok = bool(check_fn(reply, trace))
            if ok:
                passed += 1
            icon = "✅ PASS" if ok else "❌ FAIL"
            tools_str = " -> ".join(f"{t['tool']}({list(t['args'].values())})" for t in trace) or "NO TOOLS"
            print(f"{icon} | {tid:<26} | {ms:6.0f}ms | {tools_str}")
            if not ok:
                print(f"       Expected : {expected}")
                print(f"       Reply    : {reply[:140]}")
                for t in trace:
                    print(f"       Trace    : {t['tool']}({t['args']}) => {t['out'].splitlines()[0]}")
        except Exception as e:
            print(f"💥 ERR  | {tid:<26} | {e}")

    print("-" * 82)
    print(f"📊 SCORE (think='{think_level}'): {passed}/{len(tests)} passed | Avg latency: {total_ms / len(tests):.0f} ms/task")
    print("=" * 82)
    return passed, len(tests), total_ms / len(tests)


if __name__ == "__main__":
    model = detect_spark_model()
    levels = ["none", "low", "high"] if "--high" in sys.argv else ["none", "low"]
    summary = []
    for lvl in levels:
        p, tot, avg = run_suite(model, lvl)
        summary.append((lvl, p, tot, avg))

    print("\n🏁 HEAD-TO-HEAD SUMMARY:")
    for lvl, p, tot, avg in summary:
        print(f"   think={lvl:<5} -> {p}/{tot} passed  |  avg {avg:.0f} ms/task")
    print("\nTip: Run 'python stress_test_spark.py --high' to also benchmark think='high'.\n")