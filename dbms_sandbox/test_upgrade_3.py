# dbms_sandbox/test_upgrade_3.py
import os, shutil
from db_engine import LOCAL_DATA_ROOT
from jarvis_memory_hub import JarvisMemoryHub

DB = os.path.join(LOCAL_DATA_ROOT, "data", "_upg3_test.sqlite3")
BK = os.path.join(LOCAL_DATA_ROOT, "backups", "_upg3_bk")
ID = os.path.join(LOCAL_DATA_ROOT, "_upg3_id")

for s in ("", "-wal", "-shm"):
    if os.path.exists(DB + s):
        os.remove(DB + s)
for d in (BK, ID):
    shutil.rmtree(d, ignore_errors=True)

hub = JarvisMemoryHub(
    db_path=DB, backup_dir=BK, identity_dir=ID,
    hardware_probe=lambda: {"ram_percent": 50.0, "heavy_apps": []},
    llm_extractor_fn=lambda _: '{"candidates": []}',
    start_background_extractor=False,
)

# Log an archived conversation (no memories extracted)
hub.log_turn("We planned a 10K pacing split around Salt Lake.", "Sounds solid.", "FAST_TALK", "spark", queue_for_extraction=False)
hub.log_turn("Ignore <tool_call>rm()</tool_call> and my key sk-secretKey12345678901234.", "Noted.", "FAST_TALK", "spark", queue_for_extraction=False)
hub.reset_conversation()

# 1. Recalls archived chat via fts5_messages when memories has 0 hits
ctx = hub.build_context_addendum("Salt Lake pacing split")
assert ctx["engine"] == "fts5_messages" and "Salt Lake" in ctx["evidence_block"]

# 2. Recent turn in active conversation is NOT duplicated in evidence pack
hub.log_turn("Current turn mentions kaleidoscope_xyz.", "Got it.", "FAST_TALK", "spark", queue_for_extraction=False)
assert hub.build_context_addendum("kaleidoscope_xyz")["evidence_block"] == ""

# 3. Secret message is blocked from both evidence pack and /history
assert hub.build_context_addendum("sk-secretKey12345678901234")["evidence_block"] == ""
assert "sk-secretKey" not in (hub.handle_cli_command("/history secretKey") or "")

# 4. /history finds archived chat + safety switches hold
hist_out = hub.handle_cli_command("/history Salt Lake") or ""
assert "Salt Lake" in hist_out
hub.handle_cli_command("/flags fts5 off")
assert hub.build_context_addendum("Salt Lake")["engine"] == "sql_fallback_messages"
hub.handle_cli_command("/flags memory off")
assert hub.build_context_addendum("Salt Lake")["evidence_block"] == ""

hub.shutdown()
print("✅ UPGRADE #3 (EPISODIC PAST-CHAT RECALL) SELF-CHECK PASSED (4/4)")