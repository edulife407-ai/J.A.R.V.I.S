# dbms_sandbox/stress_test_phase5.py
"""
STANDALONE STRESS TEST FOR PHASE 5 (CONNECT THE DOTS — HUB, RESTART SURVIVAL & LIVE SWITCHES).
Tests:
  [1/5] Cold Restart Survival (Session messages, memories & FTS5 survive full Hub restart)
  [2/5] Context Assembly (Identity Markdown + Capped Evidence Pack + Prompt-Injection Safety)
  [3/5] Unified Turn & Tool-Event Ledger + /log Inspection
  [4/5] CLI /backup Online WAL Snapshot + /memory Add/Search/Forget Workflow
  [5/5] Live Switchboard Degradation Drill (Flip all 4 flags OFF one by one — zero crashes)
"""
import os
import json
import shutil
import tempfile

from jarvis_memory_hub import JarvisMemoryHub

_TMP_ROOT = tempfile.mkdtemp(prefix="jarvis_phase5_")
TEST_DB = os.path.join(_TMP_ROOT, "_phase5_stress_test.sqlite3")
TEST_BACKUP_DIR = os.path.join(_TMP_ROOT, "backups")
TEST_ID_DIR = os.path.join(_TMP_ROOT, "identity")


def _cleanup():
    shutil.rmtree(_TMP_ROOT, ignore_errors=True)


def run_stress_tests():
    try:
        _run_stress_tests_inner()
    finally:
        _cleanup()


def _run_stress_tests_inner():
    _cleanup()
    os.makedirs(os.path.dirname(TEST_DB), exist_ok=True)
    passed = 0
    total = 5

    print("=" * 78)
    print("🧪 JARVIS DBMS — PHASE 5 (INTEGRATION & LIVE SWITCHBOARD) STRESS TEST")
    print("=" * 78)

    def _mock_extractor(snippet: str) -> str:
        if "RapidRAW" in snippet:
            return json.dumps([
                {
                    "kind": "semantic",
                    "subject": "raw_editor",
                    "content": "User edits RAW photos daily with RapidRAW on Windows.",
                    "confidence": 0.96,
                    "sensitivity": "normal",
                }
            ])
        return "[]"

    hw_ok = lambda: {"ram_percent": 55.0, "heavy_apps": []}

    # -----------------------------------------------------------------
    # TEST 1: Cold Restart Survival (Hub 1 writes -> Hub 2 resumes)
    # -----------------------------------------------------------------
    hub1 = JarvisMemoryHub(
        db_path=TEST_DB,
        backup_dir=TEST_BACKUP_DIR,
        identity_dir=TEST_ID_DIR,
        hardware_probe=hw_ok,
        llm_extractor_fn=_mock_extractor,
        start_background_extractor=False,
    )
    conv1_id = hub1.conversation_id
    hub1.log_turn(
        user_text="Remember I edit RAW photos daily with RapidRAW.",
        assistant_text="Got it, noted your RapidRAW workflow.",
        lane="FAST_TALK",
        model="spark-x2.6",
        latency_ms=420.0,
        tok_per_sec=28.5,
    )
    ext_res = hub1.extractor.process_pending_once(force_idle=True, max_items=5)
    hub1.shutdown()

    # Spin up brand-new Hub instance pointing at the same SQLite DB
    hub2 = JarvisMemoryHub(
        db_path=TEST_DB,
        backup_dir=TEST_BACKUP_DIR,
        identity_dir=TEST_ID_DIR,
        hardware_probe=hw_ok,
        llm_extractor_fn=_mock_extractor,
        start_background_extractor=False,
    )
    resumed_hist = hub2.get_recent_chat_history(limit=8)
    ctx_after_restart = hub2.build_context_addendum("which app do I use for RAW photos?", max_evidence_tokens=280)

    t1_ok = (
        ext_res["stored"] == 1
        and hub2.conversation_id == conv1_id
        and len(resumed_hist) == 2
        and "RapidRAW" in ctx_after_restart["evidence_block"]
    )
    print(
        f"[1/5] Cold Restart Survival            : {'PASS' if t1_ok else 'FAIL'} | "
        f"same_conv={hub2.conversation_id == conv1_id}, hist={len(resumed_hist)}, mem_recalled={'RapidRAW' in ctx_after_restart['evidence_block']}"
    )
    passed += int(t1_ok)

    # -----------------------------------------------------------------
    # TEST 2: Context Assembly (Identity + Budget Cap + Untrusted Framing)
    # -----------------------------------------------------------------
    t2_ok = (
        "SOUL.md" in ctx_after_restart["identity"]
        and "USER.md" in ctx_after_restart["identity"]
        and "UNTRUSTED DATA" in ctx_after_restart["evidence_block"]
        and ctx_after_restart["evidence_tokens"] <= 280
        and ctx_after_restart["engine"] == "fts5"
    )
    print(
        f"[2/5] Identity + Evidence Context Pack : {'PASS' if t2_ok else 'FAIL'} | "
        f"engine={ctx_after_restart['engine']}, tokens={ctx_after_restart['evidence_tokens']}/280, ms={ctx_after_restart['latency_ms']}"
    )
    passed += int(t2_ok)

    # -----------------------------------------------------------------
    # TEST 3: Unified Turn + Tool-Event Ledger & /log CLI
    # -----------------------------------------------------------------
    hub2.log_turn(
        user_text="open D:\\Jarvis_Files",
        assistant_text="Opened D:\\Jarvis_Files in File Explorer.",
        lane="AGENT_FILE",
        model="spark-x2.6",
        tool_traces=[{"tool": "open_folder", "args": {"folder_path": r"D:\Jarvis_Files"}, "out": "SUCCESS: Opened folder."}],
        latency_ms=610.0,
        tok_per_sec=24.0,
    )
    log_out = hub2.handle_cli_command("/log 5") or ""
    counts = hub2.db.get_counts()
    t3_ok = (counts["messages"] == 4 and counts["tool_events"] == 1 and "open_folder" in log_out)
    print(
        f"[3/5] Turn & Tool Ledger (/log)        : {'PASS' if t3_ok else 'FAIL'} | "
        f"msgs={counts['messages']}, tool_events={counts['tool_events']}, cli_ok={'open_folder' in log_out}"
    )
    passed += int(t3_ok)

    # -----------------------------------------------------------------
    # TEST 4: CLI /backup + /memory Add, Search & Forget
    # -----------------------------------------------------------------
    add_out = hub2.handle_cli_command("/memory add Default workspace is D:\\Jarvis_Files.") or ""
    search_out = hub2.handle_cli_command("/memory search Jarvis_Files") or ""
    backup_out = hub2.handle_cli_command("/backup phase5") or ""
    # Forget the added memory by pulling its ID
    ws_mems = [m for m in hub2.mm.list_memories() if "Jarvis_Files" in m["content"]]
    forget_ok = False
    if ws_mems:
        f_out = hub2.handle_cli_command(f"/memory forget {ws_mems[0]['id']}") or ""
        post_search = hub2.handle_cli_command("/memory search Jarvis_Files") or ""
        forget_ok = ("deleted" in f_out) and ("(No matching active memories)" in post_search)

    t4_ok = (
        ("SUCCESS" in add_out or "stored" in add_out)
        and "• [" in search_out
        and "Jarvis_Files" in search_out
        and "Online WAL Backup Complete (OK)" in backup_out
        and forget_ok
    )
    print(
        f"[4/5] CLI /backup & /memory Controls   : {'PASS' if t4_ok else 'FAIL'} | "
        f"backup_ok={'OK' in backup_out}, add_search_forget={forget_ok}"
    )
    passed += int(t4_ok)

    # -----------------------------------------------------------------
    # TEST 5: Live Safety-Switch Degradation Drill (All 4 Flags OFF)
    # -----------------------------------------------------------------
    # 5A) Extractor OFF -> pauses cleanly
    hub2.handle_cli_command("/flags extractor off")
    p_ext = hub2.extractor.process_pending_once(force_idle=True)
    ok_ext = (p_ext["status"] == "paused" and p_ext["reason"] == "extractor_disabled")

    # 5B) FTS5 OFF -> retrieval drops to sql_fallback and still finds RapidRAW
    hub2.handle_cli_command("/flags fts5 off")
    c_fts = hub2.build_context_addendum("RapidRAW")
    ok_fts = (c_fts["engine"] == "sql_fallback" and "RapidRAW" in c_fts["evidence_block"])

    # 5C) Long-Term Memory OFF -> skips DB memories, keeps Markdown identity alive
    hub2.handle_cli_command("/flags memory off")
    c_mem = hub2.build_context_addendum("RapidRAW")
    ok_mem = (c_mem["engine"] == "disabled" and c_mem["evidence_block"] == "" and "SOUL.md" in c_mem["identity"])

    # 5D) DB Persistence OFF -> logs turn to RAM fallback without crashing
    hub2.handle_cli_command("/flags db off")
    ram_turn = hub2.log_turn("RAM test message", "Handled cleanly in RAM.", "FAST_TALK", "spark-x2.6")
    ram_hist = hub2.get_recent_chat_history(limit=4)
    ok_db = (ram_turn["storage"] == "ram_fallback" and any("RAM test message" in m["content"] for m in ram_hist))

    hub2.shutdown()
    t5_ok = (ok_ext and ok_fts and ok_mem and ok_db)
    print(
        f"[5/5] Live 4-Switch Degradation Drill  : {'PASS' if t5_ok else 'FAIL'} | "
        f"ext={ok_ext}, fts5_fb={ok_fts}, mem_md_only={ok_mem}, ram_fb={ok_db}"
    )
    passed += int(t5_ok)

    print("=" * 78)
    print(f"FINAL SCORE: {passed}/{total} PASSED")
    print("=" * 78)
    assert passed == total, f"Phase 5 stress test failures: {passed}/{total}"


if __name__ == "__main__":
    run_stress_tests()