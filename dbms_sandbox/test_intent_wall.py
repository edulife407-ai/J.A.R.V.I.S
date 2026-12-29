# dbms_sandbox/test_intent_wall.py
import os
import json
import shutil
import tempfile
from intent_wall import IntentWall

_TMP = tempfile.mkdtemp(prefix="jarvis_wall_test_")
DB = os.path.join(_TMP, "_wall_test.sqlite3")


def _clean_db():
    for s in ("", "-wal", "-shm"):
        if os.path.exists(DB + s):
            os.remove(DB + s)


def test_1_mom_example_pause_resume_and_strict_order():
    _clean_db()

    def fake_cloud(_cmd):
        return json.dumps([
            {"step": 1, "task": "Open WhatsApp", "depends_on": None},
            {"step": 2, "task": "Open WhatsApp chat for Mom", "depends_on": 1},
            {"step": 3, "task": "Type message: 'Mom, I will be late for dinner tonight due to traffic, I will reach by 10pm, love you.'", "depends_on": 2},
        ])

    wall = IntentWall(db_path=DB, cloud_planner_fn=fake_cloud, use_cloud=True)
    job = wall.submit(
        "jarvis, open text mom on whatsapp, that i will be late for dinner tonight as there is traffic, "
        "i will reach by 9pm, no no wait, make it 10, i will make it home by 10pm."
    )
    assert job["planner_source"] == "cloud" and len(job["steps"]) == 3

    seen_steps = []

    def spark_exec(task, ctx):
        seen_steps.append((ctx["step_num"], task, len(ctx["previous_results"])))
        if ctx["step_num"] == 1:
            return "SUCCESS: WhatsApp focused"
        if ctx["step_num"] == 2 and "User clarified:" not in task:
            return "MULTIPLE_MATCHES: Found 'Mom (Home)' and 'Mom (Work)' — which one?"
        if ctx["step_num"] == 2:
            return "SUCCESS: Opened chat 'Mom (Home)'"
        return "SUCCESS: Typed message into Mom (Home)"

    res = wall.run_job(job["id"], spark_exec)
    assert res["status"] == "PAUSED" and res["step"] == 2
    # Step 3 MUST NOT have run while Step 2 is paused
    assert all(s[0] != 3 for s in seen_steps)

    res2 = wall.resume_paused(job["id"], "Mom (Home)", spark_exec)
    assert res2["status"] == "DONE"
    assert seen_steps[-1][0] == 3 and seen_steps[-1][2] == 2  # Received Step 1 & Step 2 outputs
    print("✅ Test 1 passed: Self-corrected queue, strict order, pause & resume")


def test_2_error_hidden_and_retried_on_attempt_2():
    _clean_db()
    wall = IntentWall(
        db_path=DB,
        cloud_planner_fn=lambda _: json.dumps([
            {"step": 1, "task": "Open Brave", "depends_on": None},
            {"step": 2, "task": "Switch to YouTube tab", "depends_on": 1},
        ]),
    )
    job = wall.submit("open brave and switch to youtube tab")
    notices = []
    call_log = []

    def flaky_spark(task, ctx):
        call_log.append((ctx["step_num"], ctx["attempt"], ctx["retry_error_hint"]))
        if ctx["step_num"] == 1 and ctx["attempt"] == 1:
            return "ERROR: Window handle busy"
        return f"SUCCESS: {task}"

    res = wall.run_job(job["id"], flaky_spark, on_status=notices.append)
    assert res["status"] == "DONE"
    assert len(notices) == 1 and "hit a snag" in notices[0].lower()
    assert "failed" not in notices[0].lower()
    # Step 1 ran twice (with error hint on attempt 2) BEFORE Step 2 ever ran
    assert call_log[0][:2] == (1, 1)
    assert call_log[1][:2] == (1, 2) and "Window handle busy" in call_log[1][2]
    assert call_log[2][:2] == (2, 1)
    print("✅ Test 2 passed: Attempt-1 error hidden ('taking more than expected') + clean 2nd-attempt retry")


def test_3_double_failure_blocks_downstream_failsafe():
    _clean_db()
    wall = IntentWall(
        db_path=DB,
        cloud_planner_fn=lambda _: json.dumps([
            {"step": 1, "task": "Open WhatsApp chat for Mom", "depends_on": None},
            {"step": 2, "task": "Type sensitive message", "depends_on": 1},
        ]),
    )
    job = wall.submit("open whatsapp chat for mom and type sensitive message")
    ran_steps = []

    def always_bad(task, ctx):
        ran_steps.append((ctx["step_num"], ctx["attempt"]))
        raise RuntimeError("UIAutomation timeout")

    notices = []
    res = wall.run_job(job["id"], always_bad, on_status=notices.append)
    assert res["status"] == "FAILED" and res["failed_step"] == 1
    assert ran_steps == [(1, 1), (1, 2)]  # Step 2 NEVER ran
    step2 = next(s for s in res["job"]["steps"] if s["step_num"] == 2)
    assert step2["status"] == "BLOCKED"
    print("✅ Test 3 passed: Fail-safe halts after 2nd failure and blocks downstream steps")


def test_4_crash_recovery_never_forgets():
    _clean_db()
    wall1 = IntentWall(
        db_path=DB,
        cloud_planner_fn=lambda _: json.dumps([
            {"step": 1, "task": "Open VS Code", "depends_on": None},
            {"step": 2, "task": "Open terminal", "depends_on": 1},
        ]),
    )
    job = wall1.submit("open vs code and then open terminal")

    # Simulate crash right in the middle of Step 2 (Step 1 DONE, Step 2 stuck RUNNING)
    with wall1._conn() as conn:
        conn.execute("UPDATE wall_steps SET status = 'DONE', last_output = 'OK' WHERE job_id = ? AND step_num = 1", (job["id"],))
        conn.execute("UPDATE wall_steps SET status = 'RUNNING', attempts = 1 WHERE job_id = ? AND step_num = 2", (job["id"],))
        conn.execute("UPDATE wall_jobs SET status = 'RUNNING' WHERE id = ?", (job["id"],))
    del wall1

    # Fresh instance after restart recovers unfinished job and runs ONLY Step 2
    wall2 = IntentWall(db_path=DB, use_cloud=False)
    pending = wall2.recover_pending()
    assert len(pending) == 1 and pending[0]["id"] == job["id"]

    ran = []
    res = wall2.run_job(pending[0]["id"], lambda t, c: (ran.append(c["step_num"]), f"OK: {t}")[1])
    assert res["status"] == "DONE" and ran == [2]
    print("✅ Test 4 passed: Crash/restart recovery remembers and resumes from exact interrupted step")


def test_5_planner_fallback_chain_and_fast_path():
    _clean_db()

    def dead_cloud(_):
        raise ConnectionError("Offline")

    def ok_cloud(_):
        return json.dumps([{"step": 1, "task": "Clean cloud plan", "route": "os", "depends_on": None}])

    def local_ok(_):
        return json.dumps([{"step": 1, "task": "Clean local plan", "route": "os", "depends_on": None}])

    wall_cloud = IntentWall(db_path=DB, cloud_planner_fn=ok_cloud, local_planner_fn=local_ok, use_cloud=True)
    j_cloud = wall_cloud.submit("open notepad")
    assert j_cloud["planner_source"] == "cloud"

    wall = IntentWall(db_path=DB, cloud_planner_fn=dead_cloud, local_planner_fn=local_ok, use_cloud=True)
    j_local = wall.submit("open notepad, wait no, open calculator instead")
    assert j_local["planner_source"] == "local_spark"

    wall_raw = IntentWall(db_path=DB, cloud_planner_fn=dead_cloud, local_planner_fn=dead_cloud, use_cloud=True)
    j_raw = wall_raw.submit("open notepad and calculator")
    assert j_raw["planner_source"] == "raw_fallback" and len(j_raw["steps"]) == 1
    print("✅ Test 5 passed: Cloud -> Local Spark -> Raw fallback chain")


if __name__ == "__main__":
    try:
        test_1_mom_example_pause_resume_and_strict_order()
        test_2_error_hidden_and_retried_on_attempt_2()
        test_3_double_failure_blocks_downstream_failsafe()
        test_4_crash_recovery_never_forgets()
        test_5_planner_fallback_chain_and_fast_path()
        print("\n🎉 ALL INTENT WALL TESTS PASSED (5/5)!")
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)