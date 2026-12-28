# dbms_sandbox/test_upgrades_1_2.py
import os, json, shutil
from db_engine import LOCAL_DATA_ROOT
from jarvis_memory_hub import JarvisMemoryHub

DB = os.path.join(LOCAL_DATA_ROOT, "data", "_upg12_test.sqlite3")
BK = os.path.join(LOCAL_DATA_ROOT, "backups", "_upg12_bk")
ID = os.path.join(LOCAL_DATA_ROOT, "_upg12_id")

for s in ("", "-wal", "-shm"):
    if os.path.exists(DB + s):
        os.remove(DB + s)
for d in (BK, ID):
    shutil.rmtree(d, ignore_errors=True)

seen_snippets = []
def _mock_ext(snippet: str) -> str:
    seen_snippets.append(snippet)
    if "7 PM" in snippet and "Physics" in snippet:
        return json.dumps([{"kind": "semantic", "subject": "study_time", "content": "JEE Physics study starts at 7 PM.", "confidence": 0.95, "sensitivity": "normal"}])
    return "[]"

hub = JarvisMemoryHub(db_path=DB, backup_dir=BK, identity_dir=ID, hardware_probe=lambda: {"ram_percent": 50.0, "heavy_apps": []}, llm_extractor_fn=_mock_ext, start_background_extractor=False)

# 1. remember_fact + secret block + conflict + /memory approve
assert "SUCCESS" in hub.execute_memory_tool("remember_fact", {"fact": "User watch is Casio F-91W.", "subject": "user_watch"})
assert "ERROR" in hub.execute_memory_tool("remember_fact", {"fact": "My key is sk-secretKey998877665544.", "subject": "api_key"})
c_out = hub.execute_memory_tool("remember_fact", {"fact": "User watch is G-Shock DW5600.", "subject": "user_watch"})
assert "CONFLICT_FLAGGED" in c_out
rev = hub.handle_cli_command("/memory review") or ""
assert "G-Shock" in rev and "Casio" in rev
new_id = [m["id"] for m in hub.mm.list_memories(statuses=("disputed",)) if "G-Shock" in m["content"]][0]
assert "superseded 1" in (hub.handle_cli_command(f"/memory approve {new_id}") or "")
assert "G-Shock" in (hub.handle_cli_command("/memory search watch") or "")

# 2. forget_fact
assert "SUCCESS" in hub.execute_memory_tool("forget_fact", {"query": "G-Shock"})
assert "NOT_FOUND" in hub.execute_memory_tool("forget_fact", {"query": "G-Shock"})

# 3. Extractor receives [assistant] + short [user] reply ("7 PM")
hub.db.add_message(hub.conversation_id, "assistant", "What time do you study JEE Physics?")
u = hub.db.add_message(hub.conversation_id, "user", "7 PM")
hub.extractor.enqueue_turn(hub.conversation_id, u["id"])
res = hub.extractor.process_pending_once(force_idle=True)
assert res["stored"] == 1 and "[assistant] What time do you study JEE Physics?" in seen_snippets[-1]

hub.shutdown()
print("✅ UPGRADES #1 + #2 SELF-CHECK PASSED (4/4)")