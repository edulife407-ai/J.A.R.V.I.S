# test_system_state.py
"""
Rigorous test suite for system_state.py:
  Part A (Deterministic, 0s sleep): Every state transition, cooldown, study exemption, sleep clamp.
  Part B (Live Windows Hardware): Real Win32 idle, GPU telemetry, daemon lifecycle, radio throttle, LLM token budget.
"""
import time
import system_state as ss


def _make_snap(
    exe="code.exe",
    title="sandbox_brain.py - Visual Studio Code",
    idle=0.0,
    bat=80,
    charging=True,
    ram=55,
    gpu_avail=True,
    vram_used=1200,
    vram_total=4096,
    gpu_temp=55,
    extra_exes=(),
    bt="On",
    wifi="On",
):
    windows = [{"exe": exe, "title": title, "state": "ACTIVE", "hwnd": 1, "pid": 1, "is_minimized": False, "is_active": True}]
    for ex in extra_exes:
        windows.append({"exe": ex, "title": ex, "state": "OPEN", "hwnd": 2, "pid": 2, "is_minimized": False, "is_active": False})
    return {
        "active_window": windows[0] if exe else None,
        "windows": windows,
        "idle_seconds": idle,
        "health": {"battery_percent": bat, "charging": charging, "ram_percent": ram, "ram_used_gb": 8.0, "ram_total_gb": 15.7},
        "gpu": {
            "available": gpu_avail,
            "name": "RTX 3050",
            "util_percent": 20,
            "vram_used_mb": vram_used,
            "vram_total_mb": vram_total,
            "vram_percent": round((vram_used / vram_total) * 100.0, 1),
            "temp_c": gpu_temp,
        },
        "radios": {"bluetooth": bt, "wifi": wifi},
    }


def test_part_a_deterministic_state_machine():
    tr = ss.ContextEventTracker(idle_threshold_sec=300.0, drift_threshold_sec=900.0)
    t = 1000.0

    # 1. Boot tick seeds baseline without false startup alerts
    ctx, evs = tr.update(_make_snap(extra_exes=("blender.exe",)), now_mono=t)
    assert evs == [] and ctx["mode"] == "CODING" and "blender.exe" in ctx["active_heavy_apps"]

    # 2. Heavy app stop -> start transition (edge-triggered, no duplicates)
    t += 5.0
    ctx, evs = tr.update(_make_snap(), now_mono=t)
    assert [e["type"] for e in evs] == ["HEAVY_APP_STOPPED"]
    t += 5.0
    _, evs = tr.update(_make_snap(extra_exes=("blender.exe",)), now_mono=t)
    assert [e["type"] for e in evs] == ["HEAVY_APP_STARTED"]
    t += 5.0
    _, evs = tr.update(_make_snap(extra_exes=("blender.exe",)), now_mono=t)
    assert evs == []  # No repeat spam while still running

    # 3. Power unplug + Battery warn + anti-spam cooldown + critical escalation
    t += 5.0
    _, evs = tr.update(_make_snap(bat=19, charging=False), now_mono=t)
    types = [e["type"] for e in evs]
    assert "POWER_CHANGED" in types and "BATTERY_LOW" in types
    assert next(e for e in evs if e["type"] == "BATTERY_LOW")["severity"] == "warn"

    t += 30.0
    _, evs = tr.update(_make_snap(bat=18, charging=False), now_mono=t)
    assert evs == []  # Suppressed by 600s BATTERY_WARN cooldown

    t += 30.0
    _, evs = tr.update(_make_snap(bat=9, charging=False), now_mono=t)
    assert [e["type"] for e in evs] == ["BATTERY_LOW"] and evs[0]["severity"] == "critical"

    # 4. RAM, VRAM & GPU thermal alerts + cooldown enforcement
    t += 10.0
    _, evs = tr.update(_make_snap(bat=80, charging=True, ram=91, vram_used=3700, gpu_temp=85), now_mono=t)
    ev_types = {e["type"] for e in evs}
    assert {"POWER_CHANGED", "RAM_PRESSURE", "VRAM_PRESSURE", "GPU_THERMAL"} <= ev_types
    t += 10.0
    _, evs = tr.update(_make_snap(bat=80, charging=True, ram=92, vram_used=3800, gpu_temp=86), now_mono=t)
    assert evs == []  # All three throttled by 300s cooldown

    # 5. Idle -> Return with exact away_seconds + laptop sleep dt clamp
    t += 5.0
    ctx, evs = tr.update(_make_snap(idle=320.0), now_mono=t)
    assert [e["type"] for e in evs] == ["USER_IDLE"] and ctx["mode"] == "IDLE"
    t += 600.0  # Simulate 10-minute sleep gap
    ctx, evs = tr.update(_make_snap(idle=1.0), now_mono=t)
    assert [e["type"] for e in evs] == ["USER_RETURNED"]
    assert evs[0]["data"]["away_seconds"] >= 320.0
    assert ctx["focus_seconds"] <= 100.0  # Clamped dt (<=10s), never added 600s

    # 6. FOCUS_DRIFT: study YouTube is EXEMPT; non-study YouTube fires at 900s
    study_tr = ss.ContextEventTracker(drift_threshold_sec=20.0)
    st = 100.0
    study_tr.update(_make_snap(exe="brave.exe", title="JEE Electrostatics Lecture - YouTube"), now_mono=st)
    for _ in range(5):
        st += 10.0
        ctx, evs = study_tr.update(_make_snap(exe="brave.exe", title="JEE Electrostatics Lecture - YouTube"), now_mono=st)
        assert evs == [] and ctx["mode"] == "BROWSING"

    for _ in range(3):
        st += 10.0
        ctx, evs = study_tr.update(_make_snap(exe="brave.exe", title="Funny Cat Fails Compilation - YouTube"), now_mono=st)
    assert any(e["type"] == "FOCUS_DRIFT" for e in study_tr.get_recent_events())
    assert ctx["mode"] == "MEDIA_DISTRACTION"

    # 7. Radio transition + switch timeline ring buffer cap (<=12)
    sw_tr = ss.ContextEventTracker()
    wt = 10.0
    sw_tr.update(_make_snap(exe="code.exe", bt="On"), now_mono=wt)
    for i in range(15):
        wt += 4.0
        sw_tr.update(_make_snap(exe=f"app{i}.exe", title=f"Win {i}", bt="Off" if i == 0 else "On"), now_mono=wt)
    assert len(sw_tr._recent_switches) <= 12
    assert any(e["type"] == "RADIO_CHANGED" for e in sw_tr.get_recent_events())

    print("✅ Part A: Deterministic Context & Event Engine passed (7/7 suites)")


def test_part_b_live_windows_hardware():
    # 1. Live sensors
    idle = ss.get_idle_seconds()
    assert isinstance(idle, float) and 0.0 <= idle < 86400.0

    gpu = ss.get_gpu_state()
    assert isinstance(gpu, dict) and "available" in gpu

    # 2. Snapshot backward compatibility + LLM token budget check
    snap = ss.get_system_snapshot(include_tabs=True)
    for req_key in ("clock", "health", "gpu", "audio", "display", "radios", "installed_apps", "folders", "windows", "session"):
        assert req_key in snap, f"Missing key: {req_key}"

    llm_txt = ss.format_snapshot_for_llm(snap)
    est_tokens = (len(llm_txt) + 3) // 4
    assert "SESSION:" in llm_txt and est_tokens < 450, f"LLM snapshot bloated: {est_tokens} tok"

    # 3. Live daemon lifecycle + radio PowerShell throttle verification
    orig_radio = ss.get_radio_states
    radio_calls = {"n": 0}

    def _counted_radio():
        radio_calls["n"] += 1
        return {"bluetooth": "On", "wifi": "On"}

    ss.get_radio_states = _counted_radio
    try:
        daemon = ss.SystemAwarenessDaemon(fast_sec=0.2, med_sec=0.8, slow_sec=1.0, radio_sec=30.0).start()
        time.sleep(1.3)
        live_snap = daemon.get_snapshot()
        assert "session" in live_snap and live_snap["scan_ms"] >= 0
        assert radio_calls["n"] == 1, f"Radio polled too often: {radio_calls['n']}x in 1.3s"
        daemon.trigger_refresh(wait=True)
        assert radio_calls["n"] == 2, "trigger_refresh should force immediate radio poll"
        _ = daemon.pop_events()
        assert daemon.pop_events() == []  # Drained cleanly
        daemon.stop()
    finally:
        ss.get_radio_states = orig_radio

    gpu_summary = f"{gpu['name']} ({gpu['vram_used_mb']}/{gpu['vram_total_mb']}MB, {gpu['temp_c']}°C)" if gpu["available"] else "No NVIDIA GPU"
    print(f"✅ Part B: Live Windows Hardware passed | Idle={idle}s | GPU={gpu_summary} | LLM={est_tokens} tok")


if __name__ == "__main__":
    test_part_a_deterministic_state_machine()
    test_part_b_live_windows_hardware()
    print("\n🎉 ALL SYSTEM_STATE TESTS PASSED!")