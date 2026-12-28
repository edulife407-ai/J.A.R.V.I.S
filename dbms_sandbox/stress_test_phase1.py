# dbms_sandbox/stress_test_phase1.py
"""
STANDALONE STRESS TEST FOR PHASE 0 + PHASE 1 (SQLITE ENGINE, WAL, BACKUPS & SAFETY SWITCHES).
"""
import os
import time
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

from db_flags import SafetySwitchboard
from db_engine import JarvisDB, SANDBOX_DIR

TEST_DB = os.path.join(SANDBOX_DIR, "data", "_phase1_stress_test.sqlite3")
TEST_BACKUP_DIR = os.path.join(SANDBOX_DIR, "backups", "_phase1_stress_backups")


def _cleanup_test_files():
    for suffix in ("", "-wal", "-shm"):
        p = TEST_DB + suffix
        if os.path.exists(p):
            os.remove(p)
    if os.path.isdir(TEST_BACKUP_DIR):
        for f in os.listdir(TEST_BACKUP_DIR):
            try:
                os.remove(os.path.join(TEST_BACKUP_DIR, f))
            except OSError:
                pass


def run_stress_tests():
    _cleanup_test_files()
    passed = 0
    total = 5

    print("=" * 76)
    print("🧪 JARVIS DBMS — PHASE 0 + PHASE 1 STRESS TEST SUITE")
    print("=" * 76)

    # -----------------------------------------------------------------
    # TEST 1: Initialization, WAL Mode & Idempotent Migrations
    # -----------------------------------------------------------------
    sb = SafetySwitchboard(failure_threshold=3)
    db = JarvisDB(db_path=TEST_DB, backup_dir=TEST_BACKUP_DIR, switchboard=sb)
    second_run = db.apply_migrations()
    integrity = db.verify_integrity()

    t1_ok = (integrity["ok"] and integrity["journal_mode"].lower() == "wal" and second_run == [])
    print(f"[1/5] WAL Init & Migration Idempotency : {'PASS' if t1_ok else 'FAIL'} | mode={integrity['journal_mode']}, re-applied={second_run}")
    passed += int(t1_ok)

    # -----------------------------------------------------------------
    # TEST 2: 10-Thread Concurrent Write Hammer (350 atomic writes)
    # -----------------------------------------------------------------
    conv = db.create_conversation("10-Thread Hammer Test")
    conv_id = conv["id"]
    errors = []

    def _worker(tid: int):
        try:
            for i in range(25):
                db.add_message(conv_id, "user", f"Thread {tid} message #{i}", model="spark-x2.6")
            for j in range(10):
                ev = db.record_tool_event(
                    tool_name="app_control",
                    input_args={"action": "open", "app_name": f"app_{tid}_{j}"},
                    status="started",
                    conversation_id=conv_id,
                    idempotency_key=f"idem_t{tid}_j{j}",
                )
                db.finish_tool_event(ev["event"]["id"], "succeeded", {"ok": True})
        except Exception as e:
            errors.append(f"T{tid}: {e}")

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(_worker, range(10)))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    counts = db.get_counts()
    t2_ok = (len(errors) == 0 and counts["messages"] == 250 and counts["tool_events"] == 100)
    print(
        f"[2/5] 10-Thread Concurrent Hammer      : {'PASS' if t2_ok else 'FAIL'} | "
        f"msgs={counts['messages']}/250, events={counts['tool_events']}/100, errors={len(errors)} ({elapsed_ms:.0f}ms)"
    )
    if errors:
        print("      Errors:", errors[:3])
    passed += int(t2_ok)

    # -----------------------------------------------------------------
    # TEST 3: Duplicate Idempotency Key Guard (Including Concurrent Race)
    # -----------------------------------------------------------------
    race_results = []
    race_lock = threading.Lock()

    def _race_worker(_):
        res = db.record_tool_event(
            tool_name="trash_item",
            input_args={"target_path": r"D:\Jarvis_Files\test.txt"},
            status="succeeded",
            conversation_id=conv_id,
            idempotency_key="unique_delete_key_001",
        )
        with race_lock:
            race_results.append(res)

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(_race_worker, range(5)))

    non_dupes = [r for r in race_results if not r["duplicate"]]
    dupes = [r for r in race_results if r["duplicate"]]
    t3_ok = (len(non_dupes) == 1 and len(dupes) == 4)
    print(f"[3/5] Idempotency Key Race Guard       : {'PASS' if t3_ok else 'FAIL'} | inserted={len(non_dupes)} (expected 1), blocked_dupes={len(dupes)}/4")
    passed += int(t3_ok)

    # -----------------------------------------------------------------
    # TEST 4: Live WAL Online Backup & Independent Restore Check
    # -----------------------------------------------------------------
    db.add_message(conv_id, "assistant", "Final pre-backup WAL sentinel message.")
    binfo = db.create_backup(tag="stress")
    bpath = binfo["backup_path"]

    # Open restored backup directly and verify every single committed WAL row survived
    bconn = sqlite3.connect(bpath)
    try:
        b_msgs = bconn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        b_evts = bconn.execute("SELECT COUNT(*) FROM tool_events").fetchone()[0]
        has_sentinel = bconn.execute(
            "SELECT COUNT(*) FROM messages WHERE content = 'Final pre-backup WAL sentinel message.'"
        ).fetchone()[0]
    finally:
        bconn.close()

    t4_ok = (binfo["integrity"]["ok"] and b_msgs == 251 and b_evts == 101 and has_sentinel == 1)
    print(
        f"[4/5] Live WAL Backup & Restore Check  : {'PASS' if t4_ok else 'FAIL'} | "
        f"backup_msgs={b_msgs}/251, backup_events={b_evts}/101, sha256={binfo['sha256'][:12]}..."
    )
    passed += int(t4_ok)

    # -----------------------------------------------------------------
    # TEST 5: Safety Switch (Manual OFF) + Auto Circuit-Breaker Failover
    # -----------------------------------------------------------------
    # 5A) Manual switch OFF -> must silently use RAM fallback
    sb.set_flag("ENABLE_DB_PERSISTENCE", False, reason="manual_test")
    ram_msg = db.add_message(conv_id, "user", "Saved while DB switch is OFF")
    ram_read = db.get_messages(conv_id, limit=5)
    manual_ok = (ram_msg["storage"] == "ram_fallback" and any("Saved while DB switch is OFF" in m["content"] for m in ram_read))

    # 5B) Re-enable switch, then simulate 3 DB failures -> circuit breaker must auto-trip OFF
    sb.set_flag("ENABLE_DB_PERSISTENCE", True, reason="re-enabled")
    tripped = False
    for attempt in range(3):
        tripped = sb.record_failure("ENABLE_DB_PERSISTENCE", f"Simulated lock error #{attempt + 1}")
    auto_ok = (tripped is True and not sb.is_enabled("ENABLE_DB_PERSISTENCE"))

    # Confirm writes still succeed via RAM fallback after breaker trips
    post_trip_msg = db.add_message(conv_id, "assistant", "Survived circuit breaker trip!")
    t5_ok = (manual_ok and auto_ok and post_trip_msg["storage"] == "ram_fallback")
    print(
        f"[5/5] Safety Switch & Circuit Breaker  : {'PASS' if t5_ok else 'FAIL'} | "
        f"manual_fallback={manual_ok}, breaker_tripped={auto_ok}, post_trip={post_trip_msg['storage']}"
    )
    passed += int(t5_ok)

    print("=" * 76)
    print(f"FINAL SCORE: {passed}/{total} PASSED")
    print("=" * 76)


if __name__ == "__main__":
    run_stress_tests()