# dbms_sandbox/test_upgrade_5.py
import os, time, shutil
from db_engine import LOCAL_DATA_ROOT
from jarvis_memory_hub import JarvisMemoryHub

DB = os.path.join(LOCAL_DATA_ROOT, "data", "_upg5_test.sqlite3")
BK = os.path.join(LOCAL_DATA_ROOT, "backups", "_upg5_bk")
ID = os.path.join(LOCAL_DATA_ROOT, "_upg5_id")

for s in ("", "-wal", "-shm"):
    if os.path.exists(DB + s):
        os.remove(DB + s)
for d in (BK, ID):
    shutil.rmtree(d, ignore_errors=True)
os.makedirs(BK, exist_ok=True)

# Seed 8 old daily backups + 1 manual backup (manual must survive pruning)
now = time.time()
for i in range(1, 9):
    p = os.path.join(BK, f"jarvis_daily_2026110{i}.sqlite3")
    with open(p, "wb") as f:
        f.write(b"old")
    os.utime(p, (now - i * 3600, now - i * 3600))
manual_p = os.path.join(BK, "jarvis_manual_keep.sqlite3")
with open(manual_p, "wb") as f:
    f.write(b"keep")

# 1. Boot runs quick_check, creates today's daily backup, and prunes to 7 daily files
hub = JarvisMemoryHub(
    db_path=DB, backup_dir=BK, identity_dir=ID,
    hardware_probe=lambda: {"ram_percent": 50.0, "heavy_apps": []},
    llm_extractor_fn=lambda _: '{"candidates": []}',
    start_background_extractor=False,
)
assert hub.hygiene_status["quick_check"] == "OK"
assert hub.hygiene_status["backup"] == "created"
assert hub.hygiene_status["pruned"] == 2
assert os.path.exists(manual_p)
assert len([f for f in os.listdir(BK) if "daily_" in f and f.endswith(".sqlite3")]) == 7

# 2. Second run on the same day skips duplicate daily backup
bk2 = hub.ensure_daily_backup(keep_daily=7)
assert bk2["action"] == "exists" and bk2["pruned"] == 0

# 3. Write data, then verify clean WAL truncate checkpoint on shutdown
hub.log_turn("Testing WAL truncate hygiene.", "Logged.", "FAST_TALK", "spark", queue_for_extraction=False)
ckpt = hub.checkpoint_wal()
assert ckpt["ok"] is True and ckpt["busy"] == 0
hub.shutdown()
wal_path = DB + "-wal"
assert (not os.path.exists(wal_path)) or os.path.getsize(wal_path) == 0

print("✅ UPGRADE #5 (UNATTENDED DB HYGIENE) SELF-CHECK PASSED (3/3)")