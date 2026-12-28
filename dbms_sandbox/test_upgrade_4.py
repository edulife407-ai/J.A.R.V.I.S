# dbms_sandbox/test_upgrade_4.py
import os, shutil
from datetime import datetime, timedelta
from db_engine import LOCAL_DATA_ROOT
from jarvis_memory_hub import JarvisMemoryHub
from scheduler_engine import IST

DB = os.path.join(LOCAL_DATA_ROOT, "data", "_upg4_test.sqlite3")
BK = os.path.join(LOCAL_DATA_ROOT, "backups", "_upg4_bk")
ID = os.path.join(LOCAL_DATA_ROOT, "_upg4_id")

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

# 1. One-time reminder fires once and auto-disables
r1 = hub.scheduler.add_schedule("Drink water", schedule_type="once", in_minutes=1)
assert r1["ok"]
fired = hub.scheduler.check_due_once(now_ist=datetime.now(IST) + timedelta(minutes=2))
assert len(fired) == 1 and fired[0]["title"] == "Drink water"
assert len(hub.scheduler.list_schedules()) == 0

# 2. Daily routine fires and advances to next future day (no catch-up spam)
r2 = hub.scheduler.add_schedule("JEE Optics PYQs", schedule_type="daily", time_ist="19:00")
assert r2["ok"]
future = datetime.now(IST) + timedelta(days=3, hours=1)
fired2 = hub.scheduler.check_due_once(now_ist=future)
assert len(fired2) == 1
still_active = hub.scheduler.list_schedules()
assert len(still_active) == 1 and still_active[0]["id"] == r2["id"]

# 3. Tool + CLI cancel work cleanly
assert "JEE Optics PYQs" in hub.execute_schedule_tool({"action": "list"})
assert "SUCCESS" in hub.execute_schedule_tool({"action": "cancel", "query": "Optics"})
assert len(hub.scheduler.list_schedules()) == 0
assert "Scheduled" in (hub.handle_cli_command("/schedule in 5m Check test") or "")

hub.shutdown()
print("✅ UPGRADE #4 (SCHEDULED MEMORY) SELF-CHECK PASSED (3/3)")