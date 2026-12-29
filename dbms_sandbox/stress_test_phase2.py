# dbms_sandbox/stress_test_phase2.py
"""
STANDALONE STRESS TEST FOR PHASE 2 (IDENTITY MARKDOWN + MEMORY GOVERNANCE).
"""
import os
import shutil
import tempfile

from db_flags import SafetySwitchboard
from db_engine import JarvisDB
from memory_manager import MemoryManager

_TMP_ROOT = tempfile.mkdtemp(prefix="jarvis_phase2_")
TEST_DB = os.path.join(_TMP_ROOT, "_phase2_stress_test.sqlite3")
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
    total = 6

    print("=" * 76)
    print("🧪 JARVIS DBMS — PHASE 2 (IDENTITY & MEMORY GOVERNANCE) STRESS TEST")
    print("=" * 76)

    sb = SafetySwitchboard(failure_threshold=3)
    db = JarvisDB(db_path=TEST_DB, backup_dir=TEST_BACKUP_DIR, switchboard=sb)
    mm = MemoryManager(db=db, identity_dir=TEST_ID_DIR)

    # Seed a valid conversation + message + tool event as provenance evidence
    conv = db.create_conversation("Phase 2 Governance Test")
    m1 = db.add_message(conv["id"], "user", "Save all my JARVIS notes inside D:\\Jarvis_Files.")
    e1 = db.record_tool_event("create_folder", {"folder_path": r"D:\Jarvis_Files"}, status="succeeded", conversation_id=conv["id"])

    # -----------------------------------------------------------------
    # TEST 1: Zero-RAM Markdown Identity Layer
    # -----------------------------------------------------------------
    bundle = mm.load_identity_bundle()
    pinned1 = mm.pin_to_memory_md("Default writable folder on D drive is D:\\Jarvis_Files.")
    pinned_dup = mm.pin_to_memory_md("Default writable folder on D drive is D:\\Jarvis_Files.")
    t1_ok = ("SOUL.md" in bundle and "USER.md" in bundle and pinned1 is True and pinned_dup is False)
    print(f"[1/6] Zero-RAM Markdown Identity Layer : {'PASS' if t1_ok else 'FAIL'} | bytes={len(bundle)}, dup_blocked={not pinned_dup}")
    passed += int(t1_ok)

    # -----------------------------------------------------------------
    # TEST 2: Reject Hallucinations (No Provenance) & Low-Confidence Noise
    # -----------------------------------------------------------------
    r_no_src = mm.propose_and_store("semantic", "User owns a MacBook Pro.", confidence=0.99)
    r_bad_src = mm.propose_and_store("semantic", "Fake source test.", confidence=0.95, source_message_id="msg_does_not_exist")
    r_low_conf = mm.propose_and_store("semantic", "User might like green tea.", confidence=0.45, source_message_id=m1["id"])
    t2_ok = (
        r_no_src["decision"] == "rejected"
        and r_bad_src["decision"] == "rejected"
        and r_low_conf["decision"] == "discarded_low_confidence"
    )
    print(f"[2/6] Hallucination & Noise Rejection  : {'PASS' if t2_ok else 'FAIL'} | decisions={[r_no_src['decision'], r_bad_src['decision'], r_low_conf['decision']]}")
    passed += int(t2_ok)

    # -----------------------------------------------------------------
    # TEST 3: Confidence Tiers + Sensitive Data Gate
    # -----------------------------------------------------------------
    r_active = mm.propose_and_store(
        kind="semantic",
        subject="jarvis_workspace",
        content="Default writable workspace on D drive is D:\\Jarvis_Files.",
        confidence=0.95,
        source_message_id=m1["id"],
        source_event_id=e1["event"]["id"],
    )
    r_prov = mm.propose_and_store(
        kind="semantic",
        subject="study_time",
        content="User often studies Physics late at night.",
        confidence=0.85,
        source_message_id=m1["id"],
    )
    r_sens_blocked = mm.propose_and_store(
        kind="semantic",
        subject="medical_note",
        content="Sensitive personal health detail.",
        confidence=0.99,
        sensitivity="sensitive",
        source_message_id=m1["id"],
        user_approved=False,
    )
    t3_ok = (
        r_active["decision"] == "stored" and r_active["status"] == "active"
        and r_prov["decision"] == "stored" and r_prov["status"] == "provisional"
        and r_sens_blocked["decision"] == "approval_required"
    )
    print(f"[3/6] Confidence Tiers & Sensitive Gate: {'PASS' if t3_ok else 'FAIL'} | active={r_active['status']}, prov={r_prov['status']}, sens={r_sens_blocked['decision']}")
    passed += int(t3_ok)

    # -----------------------------------------------------------------
    # TEST 4: Duplicate Spam Reinforcement (10 repeats -> 1 DB row)
    # -----------------------------------------------------------------
    for _ in range(10):
        dup_res = mm.propose_and_store(
            kind="semantic",
            subject="jarvis_workspace",
            content="Default writable workspace on D drive is D:\\Jarvis_Files.",
            confidence=0.98,
            source_message_id=m1["id"],
        )
    same_key_rows = [m for m in mm.list_memories() if m["normalized_key"] == "jarvis_workspace"]
    t4_ok = (len(same_key_rows) == 1 and dup_res["decision"] == "deduplicated" and same_key_rows[0]["confidence"] == 0.98)
    print(f"[4/6] Duplicate Spam Deduplication     : {'PASS' if t4_ok else 'FAIL'} | rows={len(same_key_rows)}, boosted_conf={same_key_rows[0]['confidence']}")
    passed += int(t4_ok)

    # -----------------------------------------------------------------
    # TEST 5: Contradiction Detection & User Supersede Correction
    # -----------------------------------------------------------------
    r_conflict = mm.propose_and_store(
        kind="semantic",
        subject="jarvis_workspace",
        content="Default writable workspace on D drive is D:\\random.",
        confidence=0.94,
        source_message_id=m1["id"],
    )
    disputed = mm.list_memories(statuses=("disputed",))
    corr = mm.correct_memory(r_conflict["memory_id"], "Default writable workspace on D drive is D:\\Jarvis_Files.")
    # Also mark the original disputed row superseded so only 1 active truth remains
    mm.update_memory_status(r_active["memory_id"], "superseded")
    active_ws = [m for m in mm.list_memories(statuses=("active",)) if m["normalized_key"] == "jarvis_workspace"]

    t5_ok = (
        r_conflict["decision"] == "conflict_detected"
        and len(disputed) == 2
        and corr["ok"] is True
        and len(active_ws) == 1
        and "D:\\Jarvis_Files" in active_ws[0]["content"]
    )
    print(f"[5/6] Conflict Link & User Correction  : {'PASS' if t5_ok else 'FAIL'} | conflict={r_conflict['decision']}, disputed_pair={len(disputed)}, active_after={len(active_ws)}")
    passed += int(t5_ok)

    # -----------------------------------------------------------------
    # TEST 6: Stale Expiry Sweep + Safety Switch OFF Fallback
    # -----------------------------------------------------------------
    mm.propose_and_store(
        kind="prospective",
        subject="temp_reminder",
        content="Temporary reminder that already expired.",
        confidence=0.95,
        source_message_id=m1["id"],
        expires_at="2020-01-01T00:00:00Z",
    )
    expired_count = mm.expire_stale_memories()

    # Flip ENABLE_LONG_TERM_MEMORY OFF -> DB queries return empty, Markdown identity still works
    sb.set_flag("ENABLE_LONG_TERM_MEMORY", False, reason="blender_mode_test")
    paused_list = mm.list_memories()
    paused_store = mm.propose_and_store("semantic", "Blocked while paused.", 0.99, source_message_id=m1["id"])
    id_still_alive = len(mm.load_identity_bundle()) > 100

    t6_ok = (expired_count == 1 and paused_list == [] and paused_store["decision"] == "skipped_disabled" and id_still_alive)
    print(f"[6/6] Stale Expiry & Switch-OFF Guard  : {'PASS' if t6_ok else 'FAIL'} | expired={expired_count}, paused_store={paused_store['decision']}, identity_ok={id_still_alive}")
    passed += int(t6_ok)

    print("=" * 76)
    print(f"FINAL SCORE: {passed}/{total} PASSED")
    print("=" * 76)
    assert passed == total, f"Phase 2 stress test failures: {passed}/{total}"


if __name__ == "__main__":
    run_stress_tests()