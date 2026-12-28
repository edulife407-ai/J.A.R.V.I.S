# J.A.R.V.I.S. Production-Readiness Audit Report

**Audit Date:** 2026-12-28  
**Target Codebase:** `C:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\`  
**Runtime Data Root:** `D:\Jarvis_Files\dbms_sandbox\data\`  
**Target Machine Observed:** Windows 11 laptop, Python `3.14.4` (`.venv`), `15.7 GB` RAM (`82%` baseline used without JARVIS running), NVIDIA GeForce RTX 3050 A Laptop GPU (`4094 MB` VRAM), Ollama `SparkLLM/Spark-X2.6-4B:q4_k_m` (`NUM_CTX = 3584`, `16.6–19.4 tok/s`), `C:` free `14.65 GB`, `D:` free `116.74 GB`.

> **Audit Scope & Guardrails Followed:** Strictly read-only inspection across every `.py`, `.bat`, `.md`, `.sql`, `.json`, `.jsonl`, `.txt`, and read-only SQLite DB (`mode=ro`). Zero project files were modified, and zero secrets or private user records are printed below.

---

## 1. Executive Scorecard

Overall verdict: **Good core architecture, not yet "smooth as butter" daily-driver ready.** The 4-lane split, `IntentWall` SQLite queue, separated toolboxes, `SafetySwitchboard`, and capped `playbooks/` design fit a 4B local model well. However, four concrete bugs currently cause the exact stalls, false voice interruptions, wrong clicks, and missing self-improvement seen in live logs:

1. **Automatic self-improvement (`idle_coach.py`) is silently disabled** because it reads `"temporal"` instead of `"session"` from `system_state.py`.
2. **Voice barge-in triggers on brief noise/echo (`0.28–0.35`) and splits sentences after `350 ms`**, causing JARVIS to interrupt himself and run half-commands (`"on YouTube."`).
3. **Cloud planner & fallback stalls (`39.6s` observed)** come from Groq's reasoning model returning empty text, Cerebras returning `401` across modules that don't share key disabling, and `IntentWall` running/retrying even on simple chat or `NOT_FOUND` results.
4. **Lane 4 clicks right-sidebar (`R`) Up-Next videos** when YouTube's title takes `>1.4s` to update and Optic Nerve lacks a right-sidebar coordinate guard, while Chromium 159 ignores `--remote-debugging-port=9222` on default profiles so CDP stays offline.

| # | Audit Area | Rating | Biggest Bottleneck / Risk | Daily-Use Impact | Fix Effort |
|---|---|---|---|---|---|
| 1 | Code Integrity & Layout | **Needs Tuning** | 11 dead/legacy Python files + test DBs inside OneDrive (`ReparsePoint`); `jarvis.py` is legitimately 1,167 lines (no file corruption) | Clutter, OneDrive sync locks on `jarvis_core.db`, wasted `C:` space (`14.65 GB` free) | **S** |
| 2 | Cross-File Contracts & Sync | **Broken** | `idle_coach.py` reads `temporal`/`ac_plugged` (dead RSI/banter); `WINDOW_LAYOUT_ACTIONS` missing video controls; `jarvis.py:L1028` drops `active_window` | Idle Coach & banter never auto-run; Spark can't see `fullscreen`/`theater_mode`/`next_video` | **S** |
| 3 | Hardware Fit (RAM / 4 GB VRAM / CPU) | **Needs Tuning** | `voice_module` + `cv2` + `headroom` (`+45 MB`, `939 ms` for `0` saved tokens) + 30s `powershell.exe` radio polling push RAM past `85%` | Slow GC/swapping at 82–93% RAM; `C:` pagefile pressure | **M** |
| 4 | Latency & Routing Efficiency | **Broken** | `IntentWall` adds an extra LLM hop to simple chat; `openai/gpt-oss-20b` returns empty `content`; `NOT_FOUND:` triggers full LLM retries | `39.6s` stalls when cloud fails; `7–15s` on simple queries | **M** |
| 5 | Voice, STT & Barge-In Quality | **Broken** | `150 ms` barge-in stays armed while silent; `350 ms` silence cuts sentences; barge-in skips `verify_speaker` & Whisper VAD; `12s` Edge TTS stall offline | Self-interruptions (`0.28–0.35`), `"Searching YouTube"` echo loops, split commands | **M** |
| 6 | Lane 4 GUI & Browser/CDP | **Broken** | Chromium 159 ignores CDP `:9222` on default profile; `_wait_for_ui_change` (`1.4s`) misses `[PAGE CHANGED]`; Optic Nerve clicks zone `R` | Falls back to clipboard/mouse navigation; double-clicks Part-2 in YouTube sidebar | **M** |
| 7 | Everyday Task Reliability | **Needs Tuning** | DuckDuckGo `web_search` silently fails (`NOT_FOUND` on HTTP 202/403); `STOPPED:` leaks via `gmail_compose`; `window_layout` sends `F`/`T` blindly | Live web answers fail; `Esc x2` spoken aloud on Gmail cancel | **S** |
| 8 | Thread Safety, SQLite & Errors | **Risky** | Dual `stdout` Tee unhooks `_LiveTee` on bar close; Tk `1.5s` destroy cuts off `hub.shutdown()`; `IdleMemoryExtractor` lacks concurrency lock | Unclosed log handle, possible skipped WAL checkpoint on quit, duplicate extraction | **M** |
| 9 | Security, Privacy & RSI Safety | **Risky** | `skills.py` uses `shell=True` with raw URLs/commands; `DANGEROUS_CMD_PATTERN` misses PowerShell aliases; `file_ops_test` doesn't protect `jarvis-server` or `.env` | Prompt-injected URL/filename or tool edit could overwrite `.py`/`.env`/SQLite | **S** |
| 10 | Logging, Companion UX & Observability | **Needs Tuning** | `live_telemetry.log` never rotates; `/dump` spawns blocking PowerShell; reminders & `/banter` call `stop_immediately()` mid-speech | Growing log file; brief speech cut-offs when reminders fire | **S** |

---

## 2. Device Fit Verdict

**Verdict: The architecture fits this laptop well, provided background RAM/subprocess overhead is trimmed.**

- **What works for `15.7 GB` RAM + `4 GB` RTX 3050 A + `Spark-X2.6-4B:q4_k_m`:**
  - Keeping `NUM_CTX = 3584` and `keep_alive = -1` across `jarvis.py`, `intent_wall.py`, `lane4_gui.py`, `voice_module.py`, `idle_coach.py`, and `evidence_and_extractor.py` keeps Spark's KV cache (short-term attention memory in GPU VRAM) warm in ~`2.1–2.3 GB` VRAM (`56%` of `4094 MB`) with `16.6–19.4 tok/s` generation speed.
  - Separating `OS_TOOLS` (10 tools), `FILE_TOOLS` (11), `WEB_TOOLS` (7), `TRACKER_TOOLS` (3), `MEMORY` (2), and `SCHEDULE` (1) keeps tool-schema tokens small enough for a 4B model inside `3584` context.
  - SQLite FTS5 (`jarvis_sandbox.sqlite3`) and Markdown playbooks (`<=900` chars) use near-zero RAM (`2.6–5.1 ms` per lookup).
- **What actually eats RAM, VRAM, and time on this laptop (measured with `python -B` on this machine):**
  - **Baseline RAM is already tight (`82%` / `12.9 GB` of `15.7 GB` without JARVIS running)**, and `C:` only has **`14.65 GB` free** (where Windows swap/pagefile and OneDrive live).
  - **Measured import RSS (memory footprint) before models even load:**
    - `import jarvis` (eagerly pulls `lane4_gui` -> `cv2` + `numpy` + `uiautomation` + `pynput`, plus `headroom` and `skills`): **`78.0 MB` (`671.7 ms`)**.
    - Adding `jarvis_memory_hub` + `intent_wall` + `jarvis_bar`: **`81.6 MB` (`+37.2 ms`)**.
    - Adding `voice_module` (`onnxruntime` `+34.8 MB`, `faster_whisper` `+36.4 MB`, `edge_tts` `+30.1 MB`, `scipy` `+15.2 MB`, `pygame` `+8.6 MB`): jumps to **`190.3 MB` (`+2.23 s`)** *before* loading `WhisperModel("base.en", int8)` (~150–250 MB) and `WeSpeaker ResNet-34` (`26.5 MB` ONNX).
    - Calling `headroom.compress()` on a 60-line tool output (`737` tokens): **`938.7 ms` CPU and `+45.1 MB` RAM** (`73.1 MB` total in isolated run) while saving **`0` tokens**.
    - Instantiating `RapidOCR()` on first Lane 4 OCR fallback loads ONNX OCR models (~100–200 MB extra) permanently into `_OCR_ENGINE` (`lane4_gui.py:L157`).
    - Brave tabs observed in telemetry take **`336–452 MB` per heavy tab**, and `system_state.py` spawns `powershell.exe` every `30s` (radios) and `10m` (apps).
- **What must stay lightweight:** Keep `faster-whisper` on CPU `int8` (do **not** move Whisper or RapidOCR onto the `4 GB` GPU, or Ollama will evict Spark from VRAM), defer `cv2`/`RapidOCR`/`headroom` until actually needed, stop spawning `powershell.exe` every 30s, and keep active SQLite DBs + `.venv` off `C:`/OneDrive where feasible.

---

## 2B. Everyday Workflow Smoothness Check (Target Design Alignment)

All intentional architecture choices—local-first `Spark-X2.6-4B` (`NUM_CTX = 3584`), separated toolboxes + capped `<=900`-char Markdown playbooks, chime/crisp-ack silence on routine OS/media ops, standalone `run_jarvis.bat` (VS Code closed), and hard Python safety gates—are sound and preserved. Here is how each everyday workflow performs on disk today:

| Everyday Workflow | Current Status | What Works Well | What Makes It Clunky / Broken Today |
|---|---|---|---|
| **1. YouTube & Media** | **Needs Tuning -> Broken** | `open YouTube from Brave` (`8.65 ms`), `"Oscillation and Wave"` reflex, `"maximize the window"` vs `"maximize the video playing"` distinction. | `_handle_yt_search` rejects explicit `"on youtube"` queries starting with `how/what/solve` (`reflex_router.py:L287`); `_NON_YT_SEARCH_RE` blocks `"pdf"/"py"/"file"` inside YouTube searches (`L142`); Lane 4 misses `[PAGE CHANGED]` at `1.4s` & Optic Nerve clicks zone `R` Up-Next videos (`P0-3`); `fullscreen`/`theater_mode`/`next_video` missing from `OS_TOOLS` (`P0-6`). |
| **2. Spotify, Gmail & Web Apps** | **Needs Tuning** | `_prefocus_for_lane4` pre-focuses Spotify; `_filter_for_spark` blocks Spotify bottom-bar `"Queue"` decoy from UIA; `_send_gmail_smtp` checks env first. | `type_text()` hits `Enter` on `\n`, submitting multi-line Gemini/chat prompts mid-message (`P1-9`); `max_steps=6` gives zero margin for 5–6 step Spotify queue flows; `optic_nerve_locate` can still click bottom-bar `"Queue"` in zone `B`; `.env` has no `GMAIL_USER`/`GMAIL_APP_PASSWORD` so Gmail always hits browser/Lane 4 (`P0-4` leaks `STOPPED:`). |
| **3. Study & JEE Companion** | **Needs Tuning** | `FAST_TALK_PROMPT` + `playbooks/chat.md` forbid Markdown/LaTeX; SQLite FTS5 (`2.6–5.1 ms`) & `jarvis_core.db` tracker work. | `normalize_spoken_goal()` & `wall.submit()` skip `learned_overrides["phonetic_fixes"]` (`P0-8`); `INDIAN_ACCENT_PROMPT` + `voice_vocab.txt` (`39 B`) lack JEE Physics/Chem/Maths terms; `humanize_text_for_speech()` reads raw `\frac`/`$` if Spark emits LaTeX; `manage_sqlite_tracker` matches `LIKE '%title%'` blindly (`P2-1`). |
| **4. Desktop & Files (`D:\Jarvis_Files`)** | **Mostly Healthy** | `reflex_router` OS/tab/audio/display/radio controls + `es.exe` (`Everything 1.1.1.39`) + Recycle Bin `send2trash` confirmation gate. | Confirmation outcomes (`"yes"`/`"no"` on trash/memory/coach) only `print()` without speaking aloud (`P0-9`); `file_ops_test._check_safe_path()` does not block writes to `jarvis-server`/`.env`/SQLite DBs (`P0-5`); `jarvis_core.db` still sits in OneDrive (`P0-7`). |
| **5. Human-Like Feel & Companion UX** | **Broken** | `SILENT_ACTION_SKILLS` + `play_ui_chime()` + `CRISP_ACKS` keep routine actions quiet; `STOPPED:` blocked on `gui` route. | Voice `"stand by"` (`voice_module.py:L1175`) never sets `jarvis.py` `state["standby"] = True`, so idle banter stays active (`P0-9`); `maybe_companion_nudge()` never auto-runs (`P0-1`) & checks DND only on `active_window` (`idle_coach.py:L420`); `7` false barge-ins/session split commands (`P0-2`); `play_ui_chime()` ignores whisper volume. |
| **6. No-Code Behavioral RSI (`idle_coach.py`)** | **Broken (Idle Auto)** | `validate_coach_patch()` strictly whitelists `SAFE_SHORTCUT_SKILLS`, caps bullets (`<=10`) & chars (`<=900`), and backs up to `coach_backups/`. | `maybe_run_idle()` & `_build_digest()` read `"temporal"` / `"ac_plugged"` instead of `"session"` / `"charging"`, so auto-RSI never triggers (`P0-1`); `_call_analyst()` retries invalid Cerebras `401` (`P1-1`); `_queue_proposals()` doesn't dedupe & ignored proposals re-prompt every turn (`P2-1`). |

---

## 3. Telemetry Reality Check

Measured read-only (`mode=ro`) from `D:\Jarvis_Files\dbms_sandbox\data\wall_queue.sqlite3`, `jarvis_sandbox.sqlite3`, `live_telemetry.log`, `jarvis_core.db`, and `logs\telemetry_failures.jsonl`:

### A. `wall_queue.sqlite3` (`51` jobs, `80` steps)
- **Job outcomes:** `DONE` **32** (`62.7%`), `CANCELLED` **13** (`25.5%`), `FAILED` **4** (`7.8%`), `PAUSED` **1** (`2.0%`), `SKIPPED` **1** (`2.0%`).
- **Planner source breakdown:** `cloud` **21** (`10` DONE, `8` CANCELLED, `3` FAILED), `fast_path` (pre-decoupling legacy jobs) **18** (`16` DONE, `2` CANCELLED), `python_rules` **6** (`4` DONE, `1` PAUSED, `1` CANCELLED), `local_spark` **5** (`2` DONE, `2` CANCELLED, `1` SKIPPED), `raw_fallback` **1** (`1` FAILED).
- **Step route distribution (`80` steps):** `chat` **67** (`46` DONE, `15` BLOCKED, `4` FAILED, `1` PAUSED, `1` SKIPPED), `web` **5** (`2` DONE, `2` SKIPPED, `1` BLOCKED), `gui` **4** (`1` DONE, `3` BLOCKED), `os` **4** (`3` DONE, `1` BLOCKED).
- **Retries & Errors:** **`5` steps required retry (`attempts > 1`)**. All `4` `FAILED` steps were local Ollama timeouts/400 errors (`Read timed out` at 45s/90s, `Max retries exceeded` on `127.0.0.1:11434`, and `400 Bad Request`). `1` job stuck `PAUSED` on Lane 4 (`"CONFIRMATION_REQUIRED: Stuck repeating clicks (last: 'Queue')"`).
- **Slowest non-abandoned jobs (`updated_at - created_at`):** `1382s` (stale cancelled job), `118s` (PAUSED), `111s` (SKIPPED), `45s` (3-step), `44s` (3-step), `41s` (1-step cloud), `37s` (2-step).

### B. `live_telemetry.log` (Latest Session: `2026-12-28`, `140` lines)
- **Lane 1 Reflex:** `8.65 ms` (`open YouTube from Brave`, Neural-Match `0.57`).
- **Lane 3 `web_search` failure + wasted retry:** `web_search` returned `NOT_FOUND: No live web snippets returned.` -> IntentWall retried the exact same `web_search` query a second time (`18.4` and `18.6 tok/s`, GPU `2061 -> 2305 MB` VRAM, `54°C -> 64°C`), then got interrupted by barge-in.
- **Voice false barge-ins & split commands:** **7 `BARGE-IN INTERRUPT` events** in one short session at `NeuralSim = 0.28, 0.32, 0.32, 0.33, 0.34, 0.35, 0.39`. Observed echo/hallucinated capture `"Searching YouTube, Searching YouTube"` (`Neural-Match: 0.34`, `498 ms`), and a split command `"Play the previous video."` (`0.32`) immediately cancelled by `"on YouTube."` (`0.33`).
- **Lane 4 sidebar overshoot:** `"Tap on the first video"` took `19,903 ms` (3 steps: Step 1 clicked `Part-1` at `(1265, 336)` via UIA in `3,486 ms`, didn't detect page change, Step 2 ran `Optic Nerve | gemini-3.5-flash-lite` in `1,922 ms` and clicked `(1589, 378)` in the right sidebar, loading **`Part-2`**!).
- **Cloud stall (`39,641 ms`):** `groq/openai/gpt-oss-20b: Empty planner response | cerebras/gpt-oss-120b HTTP 401 ("Wrong API Key") | gemini/gemini-4-hydrogen: Read timed out (12s)` -> fell back to Local Spark (`16.6 tok/s`).
- **Aborted message leak:** `STOPPED: Halted by Esc x2 panic switch.` appeared inside `JARVIS (6234ms) >` and was spoken aloud via Edge TTS (prompted the uncommitted `jarvis.py:L627` guard, though `jarvis_sandbox.sqlite3` still holds `6` stored `STOPPED:/ERROR:` messages).

### C. `jarvis_sandbox.sqlite3` & `jarvis_core.db` & `telemetry_failures.jsonl`
- `jarvis_sandbox.sqlite3`: `4` conversations (`216` messages: `108` user / `108` assistant), `56` `tool_events` (`51` succeeded, `5` skipped, `0` failed), `11` memories (`8` active, `1` provisional, `2` deleted), `3` schedules (`1` active), `55` `extraction_queue` items (`51` done, `2` pending, **`2` failed** — `'Expecting value: line 1 column 15 (char 14)'` and `'Extractor response must be a JSON array.'`).
- `jarvis_core.db`: `1` syllabus row, `3` project rows, `17` `action_log` undo rows (`0` exams).
- `logs/telemetry_failures.jsonl`: Legacy (`2026-10-30` to `2026-11-08`), `19` entries (`BRAIN_EXCEPTION` 6, `INFINITE_LOOP_DETECTED` 6, `USER_KILL_SWITCH` 3, `LAYER2_MASTER_CATCH` 2, `LAYER2_FATAL` 1, `MAX_STEPS_EXCEEDED` 1) from the obsolete HTTP architecture.

---

## 4. Prioritized Findings

### P0 — Critical (Breaks daily use / crashes / wrong actions / security risk)

---

#### P0-1: `idle_coach.py` reads wrong snapshot keys (`"temporal"` / `"ac_plugged"`), silently disabling automatic RSI and idle banter
- **Where:** `idle_coach.py` (`IdleCoach._build_digest` L362, `maybe_companion_nudge` L413, `maybe_run_idle` L580, L585) vs `system_state.py` (`get_system_health` L309, `SystemAwarenessDaemon._loop` L1604).
- **What it currently does:** Looks up `snapshot.get("temporal")` for `idle_seconds` and `top_apps`, and `health.get("ac_plugged")` for charger status. Because `system_state.py` stores those under `snapshot["session"]` and `health["charging"]`, `idle_s` is always `0.0`, `top_apps` is always `[]`, and `ac_plugged` is always `None`.
- **What it should do:** Read `snapshot.get("session")` (with `"temporal"` fallback) for `idle_seconds` and `top_apps`, and `health.get("charging")` for charger status so idle RSI and British-wit desk-pause nudges actually trigger automatically.
- **Why it's lagging / broken:** Key rename during `system_state.py` refactor (`session` / `charging`) was never synced to `idle_coach.py`. Checked directly: `maybe_companion_nudge` requires `15.0 <= idle_s <= 180.0` (never met when `idle_s == 0.0`), and `maybe_run_idle` requires `idle_s >= 300.0` (never met when `idle_s == 0.0`).
- **Exact fix:**
```diff
--- a/idle_coach.py
+++ b/idle_coach.py
@@ -359,7 +359,7 @@ class IdleCoach:
                 msg = (r["last_error"] or r["last_output"] or "")[:90]
                 lines.append(f"  - [{r['route']}|{r['status']}|att={r['attempts']}] {r['task'][:70]} -> {msg}")
 
-        top_apps = ((snapshot or {}).get("temporal") or {}).get("top_apps") or []
+        top_apps = (((snapshot or {}).get("session") or (snapshot or {}).get("temporal")) or {}).get("top_apps") or []
         if top_apps:
             lines.append("TOP_APPS: " + ", ".join(f"{a.get('exe','')}({int(a.get('seconds',0))//60}m)" for a in top_apps[:5]))
 
@@ -410,7 +410,7 @@ class IdleCoach:
         now = time.time()
         if (now - max(last_user_ts, self._last_banter_ts)) < self._next_banter_gap:
             return
-        idle_s = float(((snapshot.get("temporal") or {}).get("idle_seconds")) or 0.0)
+        sess = snapshot.get("session") or snapshot.get("temporal") or {}
+        idle_s = float(sess.get("idle_seconds") or snapshot.get("idle_seconds") or 0.0)
         # Only speak during a brief desk pause (15s-3m), never mid-typing or to an empty room
         if not (15.0 <= idle_s <= 180.0):
             return
@@ -577,12 +577,13 @@ class IdleCoach:
         state = _read_json(self.state_file, {"last_run_ts": 0})
         if (time.time() - float(state.get("last_run_ts") or 0)) < COOLDOWN_SEC:
             return
-        idle_s = float(((snapshot.get("temporal") or {}).get("idle_seconds")) or 0.0)
+        sess = snapshot.get("session") or snapshot.get("temporal") or {}
+        idle_s = float(sess.get("idle_seconds") or snapshot.get("idle_seconds") or 0.0)
         if idle_s < MIN_IDLE_SEC:
             return
         health = snapshot.get("health") or {}
         bat = health.get("battery_percent")
-        if bat is not None and not health.get("ac_plugged") and float(bat) < 30:
+        is_charging = health.get("charging") if "charging" in health else health.get("ac_plugged")
+        if bat is not None and not is_charging and float(bat) < 30:
             return
```
- **Impact & Risk:** Restores automatic 12h idle behavioral RSI + companion banter + `TOP_APPS` digest data. Very low risk (pure dict-key alignment).
- **How to verify:** Run `python -B -c "import idle_coach, system_state; s=system_state.get_system_snapshot(False); s['session']['idle_seconds']=20; assert (s.get('session') or {}).get('idle_seconds')==20; print('OK')"` and confirm `coach.maybe_run_idle` logs after 5 minutes idle when >=5 new jobs exist.

---

#### P0-2: False/premature barge-ins (`NeuralSim=0.28–0.35`), split commands (`"on YouTube."`), and bypassed speaker/VAD checks in `voice_module.py`
- **Where:** `voice_module.py` (`IndustrialNeuralVoiceGuard.extract_embedding` L300, `check_barge_in_fast` L430–436, `JarvisVoiceMouth.play_ui_chime` L507–512, `JarvisVoicePlugin.calibrate_speaker_echo` L966–998, `run_forever` L1046–1160, `_transcribe_clip` L835–855).
- **What it currently does:**
  1. Keeps the barge-in path armed while `self.is_executing_command` is `True` even when `self.mouth.is_speaking` is `False` (L1046), testing just `150 ms` (`3` blocks) of energy + `250 ms` of audio (`5` blocks, tiled 3x at L300) at a low `0.27` cosine threshold (L432).
  2. Ends any utterance after `7` silent blocks (`350 ms` at L1129), splitting natural mid-command pauses (`"Play the previous video."` -> 400ms pause -> `"on YouTube."`), after which the second half triggers a self-barge-in on the first half.
  3. On barge-in, skips full-clip `verify_speaker()` (`L1133–1134`) and disables Whisper's VAD filter (`vad_filter=not is_barge_in` at L849), allowing speaker echo/noise to transcribe as `"Searching YouTube, Searching YouTube"`.
  4. `play_ui_chime()` (L507) plays audio without setting `last_speech_end_time`, and `calibrate_speaker_echo` (L980–992) computes `tts_echo_embedding` across the entire 2.5s capture including silence.
- **What it should do:** Only run aggressive echo-aware barge-in when JARVIS is actually speaking (`mouth.is_speaking`), wait ~`600 ms` (`12` blocks) of silence before ending a command (or merge a continuation arriving within `<0.8s`), verify the full utterance speaker + keep Whisper `vad_filter=True`, and isolate voiced TTS frames during echo calibration.
- **Why it's lagging / broken:** Verified in `live_telemetry.log`: `Echo Baseline: 0.0133`, `Mic Floor: 0.0020`, `7` barge-in interrupts fired between `NeuralSim=0.28` and `0.39` (`"Searching YouTube, Searching YouTube"` at L76; split `"Play the previous video."` / `"on YouTube."` at L121–126; barge-in firing even during Lane 4 `Esc x2` stops at L102).
- **Exact fix:**
```diff
--- a/voice_module.py
+++ b/voice_module.py
@@ -430,8 +430,8 @@ class IndustrialNeuralVoiceGuard:
     def check_barge_in_fast(self, audio_clip: np.ndarray) -> tuple[bool, float, float]:
         user_sim, echo_sim, _ = self.score_voice(audio_clip)
-        if user_sim < 0.27:
+        if user_sim < 0.34:
             return False, user_sim, echo_sim
-        if user_sim >= (echo_sim + 0.03):
+        if user_sim >= (echo_sim + 0.06):
             return True, user_sim, echo_sim
         return False, user_sim, echo_sim
@@ -507,6 +507,7 @@ class JarvisVoiceMouth:
     def play_ui_chime(self):
         try:
             if getattr(self, "chime_sound", None) is not None:
                 self.chime_sound.play()
+                self.last_speech_end_time = time.time()
         except Exception:
             pass
@@ -846,7 +847,7 @@ class JarvisVoicePlugin:
             boosted_audio,
             language="en",
             initial_prompt=prompt,
             beam_size=1,
-            vad_filter=not is_barge_in,
+            vad_filter=True,
             vad_parameters=dict(min_silence_duration_ms=220, speech_pad_ms=120),
@@ -989,7 +990,9 @@ class JarvisVoicePlugin:
             else:
                 self.mouth.echo_rms_baseline = self.ambient_rms * 1.3
                 self.mouth.echo_rms_max = self.ambient_rms * 1.8
-            echo_emb = self.bio_guard.extract_embedding(echo_audio)
+            voiced_echo = [f for f in cal_frames if float(np.sqrt(np.mean(f ** 2))) > self.ambient_rms * 1.6]
+            echo_src = np.concatenate(voiced_echo) if voiced_echo else echo_audio
+            echo_emb = self.bio_guard.extract_embedding(echo_src)
             if echo_emb is not None:
                 self.bio_guard.tts_echo_embedding = echo_emb
@@ -1044,14 +1047,14 @@ class JarvisVoicePlugin:
-                if self.mouth.is_speaking or self.is_executing_command:
-                    if self.mouth.is_speaking:
-                        was_jarvis_speaking = True
+                if self.mouth.is_speaking:
+                    was_jarvis_speaking = True
                     in_barge_in_capture = False
-                    if self.mouth.is_speaking and (time.time() - self.mouth.speech_start_time) < 0.22:
+                    if (time.time() - self.mouth.speech_start_time) < 0.30:
                         continue
-                    barge_trigger = max(0.011, self.mouth.echo_rms_baseline * 1.32, self.ambient_rms * 2.5)
+                    barge_trigger = max(0.016, self.mouth.echo_rms_max * 1.25, self.ambient_rms * 3.0)
                     if rms > barge_trigger:
                         barge_active_blocks += 1
                         barge_hangover = 5
                     elif barge_hangover > 0:
                         barge_hangover -= 1
                     else:
                         barge_active_blocks = 0
-                    if barge_active_blocks >= 3:
-                        test_clip = np.concatenate(list(pre_roll)[-5:])
+                    if barge_active_blocks >= 5:
+                        test_clip = np.concatenate(list(pre_roll)[-8:])
                         should_stop, u_sim, _ = self.bio_guard.check_barge_in_fast(test_clip)
@@ -1127,16 +1130,15 @@ class JarvisVoicePlugin:
                 elif speaking_blocks > 0:
                     speech_buffer.append(block)
                     silence_blocks += 1
-                    if silence_blocks >= 7:
+                    if silence_blocks >= 12:
                         if 4 <= speaking_blocks <= 180:
                             full_audio = np.concatenate(speech_buffer)
                             t0 = time.perf_counter()
-                            if in_barge_in_capture:
-                                is_authorized, sim_score = True, barge_in_sim_score
-                            else:
-                                is_authorized, sim_score, _ = self.bio_guard.verify_speaker(
-                                    full_audio,
-                                    has_wake_word=False,
-                                    in_live_session=self.live_session_active,
-                                    is_post_barge_in=False,
-                                )
+                            is_authorized, sim_score, _ = self.bio_guard.verify_speaker(
+                                full_audio,
+                                has_wake_word=False,
+                                in_live_session=self.live_session_active,
+                                is_post_barge_in=in_barge_in_capture,
+                            )
```
  *(Note: Also gate `self.is_executing_command` separately if you still want "Stop!" to cancel slow Lane 3/4 turns—keep a higher `0.40` threshold or require `250–400 ms` sustained speech instead of `150 ms`, and clear `in_barge_in_capture` only after full verification.)*
- **Impact & Risk:** Eliminates most false `0.28–0.35` self-interruptions and mid-sentence splits (`+250 ms` end-of-utterance wait, total end-of-speech latency ~`600 ms`, which feels natural).
- **How to verify:** Run `python -B voice_module.py --check`, then speak `"Play the previous video... on YouTube"` aloud while JARVIS is idle and verify one combined transcript; play a YouTube video and verify JARVIS doesn't interrupt himself on TTS playback.

---

#### P0-3: Lane 4 fails to detect slow `[PAGE CHANGED]` transitions and Optic Nerve clicks right-sidebar (`R`) Up-Next videos
- **Where:** `lane4_gui.py` (`_wait_for_ui_change` L557–579, `optic_nerve_locate` L599–658, `_filter_for_spark` L486–512, `run_lane4_task` L946–1003).
- **What it currently does:**
  1. `_wait_for_ui_change(..., max_wait=1.4)` checks for a window title change or UIA label change for up to `1.4s`. If a browser tab takes `>1.4s` to update its `<title>` (common on YouTube SPAs), `new_title == win_title` and `[PAGE CHANGED -> ...]` is **not** logged.
  2. `_filter_for_spark()` ranks elements by keyword overlap with the goal (`"first"`, `"video"`), which doesn't preserve the top video card in zone `C` when card titles don't contain `"first"` or `"video"`, while leaving zone `R` items eligible if fewer than 32 match.
  3. Spark calls `optic_nerve_locate("first video", win_bounds)`. Although the prompt says *"ignore right-hand recommended/Up Next sidebars"* (L622), nothing crops or rejects coordinates in zone `R` (`cx > wl + 0.76 * (wr - wl)`), so Optic Nerve clicked `(1589, 378)` (`82.7%` across a `1920px` window — the right sidebar!), navigating away from `Part-1` to `Part-2` (`live_telemetry.log` L102–119).
- **What it should do:** Wait slightly longer (`2.2s`) on navigation clicks / check URL or UIA label shift as `[UI CHANGED]`, and enforce a hard coordinate reject (or screenshot crop) on zone `R` inside `optic_nerve_locate` unless `"sidebar"`/`"right"`/`"up next"` is explicitly requested.
- **Why it's lagging / broken:** Directly proved in `live_telemetry.log` lines 102–119 (`Step 1` clicked `Part-1` at `(1265, 336)` with no `[PAGE CHANGED]`; `Step 2` called `Optic Nerve` which locked `(1589, 378)`, switching the tab to `Part-2`).
- **Exact fix:**
```diff
--- a/lane4_gui.py
+++ b/lane4_gui.py
@@ -596,7 +596,7 @@ def _box2d_in_bounds(box_2d: list, bounds: tuple[int, int, int, int]) -> tuple[i
     return None
 
 
-def optic_nerve_locate(target_desc: str, bounds: tuple[int, int, int, int]) -> tuple[int, int, str] | None:
+def optic_nerve_locate(target_desc: str, bounds: tuple[int, int, int, int], allow_right_sidebar: bool = False) -> tuple[int, int, str] | None:
     """Calls Gemini Vision on the active window screenshot to locate a UI target when UIA misses."""
     api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
     if not api_key or not target_desc:
@@ -649,6 +649,9 @@ def optic_nerve_locate(target_desc: str, bounds: tuple[int, int, int, int]) -> t
                 return None
             xy = _box2d_in_bounds(data.get("box_2d"), bounds)
             if xy:
+                if not allow_right_sidebar and _zone_for_point(xy[0], xy[1], bounds) == "R":
+                    print(f"   👁️ [Optic Nerve] Rejected right-sidebar hit @ {xy} for '{target_desc}'")
+                    return None
                 lbl = str(data.get("label") or target_desc)[:60]
                 print(f"   👁️ [Optic Nerve | {model_name} | {ms:.0f}ms] Locked '{lbl}' @ {xy}")
                 return xy[0], xy[1], lbl
@@ -943,7 +946,8 @@ def run_lane4_task(goal: str, max_steps: int = 8, model: str | None = None, use_
                 vision_calls += 1
                 _, win_bounds = get_active_window_rect()
-                hit = optic_nerve_locate(target_desc, win_bounds)
+                allow_r = bool(re.search(r"\b(?:right\s+sidebar|sidebar|up\s+next|recommended|panel)\b", goal, re.I))
+                hit = optic_nerve_locate(target_desc, win_bounds, allow_right_sidebar=allow_r)
```
  And bump `_wait_for_ui_change(..., max_wait=2.2)` on `click` / `vision` click (L971, L1000) and emit `[UI CHANGED]` when `prev_uia_labels` shifts significantly even before `<title>` finishes updating!
- **Impact & Risk:** Prevents stray right-sidebar clicks on YouTube/Amazon/Spotify while adding <=0.8s max only when a page is slow to paint.
- **How to verify:** Run `python -B lane4_gui.py --check`, plus test `_zone_for_point(1589, 378, (0, 0, 1920, 1080)) == "R"` in Python and repeat `"Tap on the first video"` on a YouTube search results page.

---

#### P0-4: `STOPPED:` panic outputs leak into Spark/TTS via `gmail_compose`, and a single global `TURN_CANCEL_EVENT`/`ABORT_EVENT` races across concurrent turns
- **Where:** `skills.py` (`_exec_gmail_compose` L1979) and `jarvis.py` (`TURN_CANCEL_EVENT` L75, `_cancel_active_turn` L457–466, `_execute_wall_step` L764–845, `main` L906–907).
- **What it currently does:**
  1. `jarvis.py` added a guard at `L627` for `route == "gui"` so `STOPPED:` doesn't reach `chat_history` or TTS. However, `_exec_gmail_compose()` in `skills.py:L1979` runs `run_lane4_task(...)` inside `route == "web"`. If the user hits `Esc x2` during Gmail send, `result == "STOPPED: Halted by Esc x2 panic switch."`, which `_is_error_output` and `_is_pause_output` ignore — so Spark reads `STOPPED:`, speaks `"Halted by Esc x2 panic switch."` via TTS, and logs it to `jarvis_sandbox.sqlite3` (where `6` `STOPPED:/ERROR:` messages already exist).
  2. There is only one global `TURN_CANCEL_EVENT` and `ABORT_EVENT`, cleared blindly before each command (`jarvis.py:L906–907`). If Turn A is blocked on an Ollama `45s` HTTP request when Turn B arrives from voice barge-in, Turn B clears `TURN_CANCEL_EVENT` while Turn A is still unwinding.
- **What it should do:** Short-circuit any tool output starting with `STOPPED:` inside Lane 3 (`jarvis.py:L796`) just like Lane 4, and pass a per-turn `turn_id` snapshot (`my_turn_id = ACTIVE_TURN_ID`) into `_execute_wall_step` so stale Turn A exits immediately even after Turn B clears `TURN_CANCEL_EVENT`.
- **Why it's lagging / broken:** Observed directly in `live_telemetry.log` (`🗣️ JARVIS > STOPPED: Halted by Esc x2 panic switch.`) and confirmed in `skills.py:L1979` + `jarvis.py:L796–845` + `jarvis_sandbox.sqlite3` (`6` stored rows).
- **Exact fix:**
```diff
--- a/jarvis.py
+++ b/jarvis.py
@@ -793,6 +793,8 @@ def main(bar=None):
                 step_traces.append({"tool": fn_name, "args": fn_args, "out": result})
                 messages.append({"role": "tool", "tool_call_id": tc.get("id") or f"call_{step}_{idx}", "tool_name": fn_name, "content": result})
                 if result.startswith("SIMULATED_SKIPPED"):
                     skipped_out = result
                     break
+                if result.upper().startswith("STOPPED"):
+                    return result
                 if _is_pause_output(result):
```
  And capture `turn_seq = ACTIVE_TURN_ID` before submitting to `wall` so `_execute_wall_step` checks `if TURN_CANCEL_EVENT.is_set() or turn_seq != ACTIVE_TURN_ID: return "SIMULATED_SKIPPED: Cancelled by user."`.
- **Impact & Risk:** Guarantees `Esc x2` / barge-in text never leaks into chat history, SQLite memory, or TTS, and prevents cross-turn cancel races. Zero risk.
- **How to verify:** Check `jarvis.py` lines 793–800 and test triggering `Esc x2` during `gmail_compose` (draft mode or stopped before Send).

---

#### P0-5: `file_ops_test.py` and `skills.py` leave `.env`/code/DBs unprotected and pass unsanitized URLs/commands into `cmd.exe` (`shell=True`)
- **Where:** `file_ops_test.py` (`_check_safe_path` L90–102); `skills.py` (`DANGEROUS_CMD_PATTERN` L260–263, `_exec_app_control` L1638, L1649, L1656, L1678, `_exec_run_terminal_command` L1690–1703, `_exec_youtube_search` L1901, `_exec_google_search` L1923, `_exec_gmail_compose` L1964, `undo_last_action` L1173).
- **What it currently does:**
  1. `_check_safe_path()` blocks `C:\Windows` and user root folders, **but does not block writes, moves, or trashes inside `jarvis-server` (`.env`, `.py` files, `playbooks/`) or `D:\Jarvis_Files\dbms_sandbox\data\` (`jarvis_sandbox.sqlite3`, `wall_queue.sqlite3`)**.
  2. `DANGEROUS_CMD_PATTERN` only checks 11 keywords (`rm|del|...`), easily bypassed by PowerShell aliases/commands (`ri`, `Stop-Process`, `Set-Content`, `iex`, `sc delete`, `&`, `|`, `;`).
  3. `_exec_app_control("open_site")` and `_exec_gmail_compose` interpolate URLs directly into `subprocess.Popen(f'start "" {launch_cmd} "{url}"', shell=True)`. A prompt-injected URL containing `"` and `& ...` executes arbitrary `cmd.exe` commands.
- **What it should do:** Block `write_file`/`move_item`/`trash_item` inside the server codebase (`.env`, `.py`, `.bat`, `.db`, `.sqlite3`) and active `dbms_sandbox\data\`; expand `DANGEROUS_CMD_PATTERN` (or gate `run_terminal_command` / `shell=True` commands); and launch browsers with `subprocess.Popen([exe, ...flags, url], shell=False)` (no `cmd.exe` interpolation).
- **Why it's lagging / broken:** Static security review of `file_ops_test.py:L90–102` and `skills.py:L260,1638,1694`.
- **Exact fix:**
```diff
--- a/file_ops_test.py
+++ b/file_ops_test.py
@@ -94,6 +94,10 @@ def _check_safe_path(path: str, allow_protected_read: bool = False) -> str | None:
     if not allow_protected_read:
         if (low + "\\") in PROTECTED_EXACT_ROOTS or low in PROTECTED_EXACT_ROOTS:
             return f"ERROR: SAFETY_BLOCK — Refused to modify core system/user root folder '{abs_p}'."
+        if low.startswith(BASE_DIR.lower() + "\\") or low.endswith((".sqlite3", ".db", ".env")):
+            if not low.startswith(os.path.join(BASE_DIR, "_test").lower()):
+                return f"ERROR: SAFETY_BLOCK — Refused to modify JARVIS code, secrets, or live database '{abs_p}'."
         for pref in PROTECTED_PREFIXES:
```
  And in `skills.py`, replace `shell=True` URL launches with an argument list (`shlex.split` or explicit browser exe + `[f"--remote-debugging-port={CDP_PORT}", url]`) and reject shell metacharacters (`[&|;`><\r\n]`) in URLs.
- **Impact & Risk:** Closes prompt-injection-to-RCE and accidental self-corruption of `.env`/SQLite DBs. Minimal trade-off: `write_file` can still write normal user files in `D:\Jarvis_Files\` (excluding `.sqlite3`/`.db`).
- **How to verify:** In `python -B`, verify `file_ops_test._check_safe_path(r"c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\.env")` returns `ERROR: SAFETY_BLOCK`.

---

#### P0-6: Cross-file contract mismatches for video controls (`WINDOW_LAYOUT_ACTIONS`), paused-job recovery (`active_window`), and window exclusion (`"sandbox_brain"`)
- **Where:** `skills.py` (`WINDOW_LAYOUT_ACTIONS` L265–269, `OS_TOOLS` L335, `_exec_window_layout` L1706–1732, `_find_app_windows_from_snapshot` L1438, L1446, `execute_skill` L2466) and `jarvis.py` (`main` paused-job auto-clear L1028).
- **What it currently does:**
  1. `reflex_router.py` (`L423,425,484`) emits `window_layout` with `"fullscreen"`, `"theater_mode"`, `"next_video"`, and `skills.py:_exec_window_layout` implements them (`L1720–1731`), **but `WINDOW_LAYOUT_ACTIONS` (`L265–269`) and `OS_TOOLS` (`L335`) omit all three**. Thus Spark in Lane 3 cannot call them, and legacy `window_control` (`L2466`) misroutes them to `_exec_browser_tab_control`.
  2. `jarvis.py:L1028` calls `match_system_reflex(user_in, state["last_app"], snap_now.get("installed_apps"))` **without passing `active_window`**, so YouTube-aware reflexes like `"play the previous video"` or `"search thermodynamics"` fail to auto-clear a stale paused job.
  3. `skills.py:L1438,1446` filters `"sandbox_brain"` out of matched app windows instead of `"jarvis"` / `"jarvis live telemetry"` (the live console title from `run_jarvis.bat:L15`).
- **What it should do:** Include `"fullscreen"`, `"theater_mode"`, `"next_video"` in `WINDOW_LAYOUT_ACTIONS` (and `OS_TOOLS`), pass `active_window` at `jarvis.py:L1028`, and exclude `"jarvis live telemetry"` / `"jarvis hud"` in `_find_app_windows_from_snapshot`.
- **Why it's lagging / broken:** Verified by AST contract script (`missing from WINDOW_LAYOUT_ACTIONS: ['fullscreen', 'next_video', 'theater_mode']`) and direct inspection of `jarvis.py:L1028`.
- **Exact fix:**
```diff
--- a/skills.py
+++ b/skills.py
@@ -264,7 +264,8 @@ DANGEROUS_CMD_PATTERN = re.compile(
 WINDOW_LAYOUT_ACTIONS = {
     "minimize", "maximize", "restore", "snap_left", "snap_right",
     "show_desktop", "close_window", "switch_window", "task_view",
     "next_desktop", "prev_desktop", "new_desktop", "close_desktop",
+    "fullscreen", "theater_mode", "next_video",
 }
--- a/jarvis.py
+++ b/jarvis.py
@@ -1025,7 +1025,11 @@ def main(bar=None):
                 if pending_wall_job_id is not None:
                     if state["pending_path_memory"] is None and not has_pending_confirmation():
                         snap_now = awareness.get_snapshot()
-                        if low.startswith("/gui ") or match_system_reflex(user_in, state["last_app"], snap_now.get("installed_apps")):
+                        active_win_t = str((snap_now.get("active_window") or {}).get("title") or "")
+                        if low.startswith("/gui ") or match_system_reflex(
+                            user_in, state["last_app"], snap_now.get("installed_apps"), active_window=active_win_t
+                        ):
                             wall.cancel_job(pending_wall_job_id)
```
- **Impact & Risk:** Aligns Lane 1, Lane 3, and `jarvis.py` pause-clearing with zero downside.
- **How to verify:** Re-run the contract check in PowerShell: `skills.WINDOW_LAYOUT_ACTIONS` contains `fullscreen`, `theater_mode`, `next_video`, and `jarvis.py --check` exits `0`.

---

#### P0-7: Active SQLite DB (`jarvis_core.db`) and runtime files sit inside OneDrive (`ReparsePoint`) on a nearly full `C:` drive (`14.65 GB` free)
- **Where:** `skills.py` (`BASE_DIR` / `DB_FILE` / `MEMORY_FILE` / `SCHEDULES_FILE` / `WORKSPACE_FILE` / `CONFIRM_FILE` L64–70), `dbms_sandbox/memory_manager.py` (`DEFAULT_IDENTITY_DIR` L16), `idle_coach.py` (`PLAYBOOKS_DIR` L18).
- **What it currently does:** While `db_engine.py` (`L24–33`) and `intent_wall.py` (`L22–27`) moved `jarvis_sandbox.sqlite3` and `wall_queue.sqlite3` to `D:\Jarvis_Files\dbms_sandbox`, `skills.py` still stores `jarvis_core.db` (tracker + undo log), `memory.json`, `workspace.md`, `pending_confirmation.json`, and `loading_voice_cache/` inside `C:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\`. Disk inspection confirmed `ReparsePoint` attributes on `.env`, `jarvis_core.db`, `skills.py`, `voice_module.py`, `loading_voice_cache`, and `logs`.
- **What it should do:** Store mutable runtime state (`jarvis_core.db`, `memory.json`, `schedules.json`, `workspace.md`, `pending_confirmation.json`, `loading_voice_cache`) under `D:\Jarvis_Files\...` when `D:\Jarvis_Files` exists (matching `db_engine.py` — note `db_engine.py` checks `os.path.isdir(r"D:\Jarvis_Files")` while `jarvis.py`/`intent_wall.py`/`idle_coach.py` check `os.path.isdir("D:\\")`; unify on `D:\Jarvis_Files`).
- **Why it's lagging / broken:** OneDrive file-sync locks active SQLite files on write and wakes up `OneDrive.exe` CPU/RAM on every TTS cache write or `update_memory_state()` call, while `C:` is down to `14.65 GB` free vs `116.74 GB` on `D:`.
- **Exact fix:** Add a `RUNTIME_DATA_DIR` helper in `skills.py` (`r"D:\Jarvis_Files\runtime"` if `os.path.isdir(r"D:\Jarvis_Files")` else `BASE_DIR`) for `DB_FILE`, `MEMORY_FILE`, `SCHEDULES_FILE`, `WORKSPACE_FILE`, `CONFIRM_FILE` (copying existing files once on first boot), and move `LOADING_CACHE_DIR` (`voice_module.py:L37`) off OneDrive too.
- **Impact & Risk:** Eliminates OneDrive SQLite lock/corruption risk and saves `C:` disk space. Reversible by copying `jarvis_core.db` once.
- **How to verify:** Start `jarvis.py --check` / `skills.py` and confirm `DB_FILE` resolves to `D:\Jarvis_Files\...` without OneDrive `ReparsePoint`.

---

#### P0-8: Learned phonetic fixes (`learned_overrides.json`) are skipped by `reflex_router` and `IntentWall`, YouTube study searches get rejected, and TTS reads raw LaTeX
- **Where:** `reflex_router.py` (`_NON_YT_SEARCH_RE` L142–145, `_FACTUAL_Q_PREFIX_RE` L147, `light_phonetic_cleanup` L150–159, `normalize_spoken_goal` L162–207, `_handle_yt_search` L282–292), `jarvis.py` (`main` L1118), and `voice_module.py` (`INDIAN_ACCENT_PROMPT` L51–57, `humanize_text_for_speech` L110–126).
- **What it currently does:**
  1. `normalize_spoken_goal()` (used by `match_system_reflex()`) applies `_REFLEX_PHONETIC_FIXES` (`L169`) **but never applies `load_learned_overrides()["phonetic_fixes"]`** — only `light_phonetic_cleanup()` does, and `jarvis.py:L1118` submits raw `user_in` to `wall.submit()` *before* `light_phonetic_cleanup()` runs (`L605`). So auto-learned fixes (like `"lenses law": "Lenz's law"` or `"force video": "first video"`) never fire in Lane 1 or the IntentWall planner!
  2. `_handle_yt_search()` (`reflex_router.py:L287`) rejects explicit `"on youtube"` searches starting with `what/who/why/how/when/where/explain/solve` (e.g., `"search how to solve rotational motion on YouTube"`), and `_NON_YT_SEARCH_RE` (`L142`) kicks out in-tab YouTube queries containing `"file"`, `"drive"`, `"pdf"`, or `"py"` (e.g., `"search ray optics pdf"`), plus `normalize_spoken_goal()` (`L192`) doesn't strip stray leading `"and "` / `"also "` from Whisper fragment splits.
  3. `humanize_text_for_speech()` (`voice_module.py:L110`) strips `[*_#\`~>]+` but does not clean `$...$`, `\frac{a}{b}`, `\sqrt{}`, `^2`, or raw URLs/file paths if Spark slips.
- **What it should do:** Apply `learned_overrides["phonetic_fixes"]` inside `normalize_spoken_goal()` and pass `light_phonetic_cleanup(user_in)` to `wall.submit()`; allow explicit `"on youtube"` queries starting with study verbs (`how/what/solve`) in `_handle_yt_search()`; expand `INDIAN_ACCENT_PROMPT` + default `voice_vocab.txt` with core JEE terms; and convert basic LaTeX/URLs in `humanize_text_for_speech()`.
- **Why it's lagging / broken:** Verified in `reflex_router.py:L162–172`, `L287`, `jarvis.py:L1118`, and real `wall_queue.sqlite3` output (`"The lens law says..."`).
- **Exact fix:**
```diff
--- a/reflex_router.py
+++ b/reflex_router.py
@@ -169,6 +169,8 @@ def normalize_spoken_goal(raw_goal: str) -> str:
     g = g.strip(" .?!,;:\"'")
     for pat, repl in _REFLEX_PHONETIC_FIXES:
         g = re.sub(pat, repl, g, flags=re.I)
+    for bad, good in load_learned_overrides().get("phonetic_fixes", {}).items():
+        g = re.sub(rf"\b{re.escape(bad)}\b", good, g, flags=re.I)
@@ -284,7 +286,7 @@ def _build_rules() -> list[tuple[re.Pattern, callable]]:
         browser = APP_ALIASES.get((m.group(2) or "").strip(), (m.group(2) or "").strip()) if m.lastindex and m.lastindex >= 2 else ""
         q, extra_b = _clean_search_query(raw_q)
         browser = browser or extra_b
-        if not q or q in ("youtube", "yt", "search youtube", "searching youtube") or _FACTUAL_Q_PREFIX_RE.match(q):
+        if not q or q in ("youtube", "yt", "search youtube", "searching youtube"):
             return None
--- a/jarvis.py
+++ b/jarvis.py
@@ -1115,7 +1115,7 @@ def main(bar=None):
                     last_msg = state["chat_history"][-1].get("content", "")[:160]
                     ctx_hint = f"Previous assistant turn used route='{state['last_route']}' and asked: {last_msg}"
 
-                job = wall.submit(user_in, context_hint=ctx_hint)
+                job = wall.submit(light_phonetic_cleanup(user_in), context_hint=ctx_hint)
```
  Also sanitize `\frac`, `\sqrt`, `$`, `^2`/`^3`, and `https?://\S+` inside `voice_module.py:humanize_text_for_speech()`.
- **Impact & Risk:** Makes learned RSI phonetic fixes work immediately in `0.0s` reflexes and `IntentWall`, stops YouTube study searches from stalling in cloud routing, and keeps spoken math clean. Zero downside.
- **How to verify:** Add `"force video": "first video"` temporarily to a test dict or check `normalize_spoken_goal("lenses law")` returns `"Lenz's law"`, and test `match_system_reflex("search how to integrate by parts on youtube")` returns `youtube_search`.

---

#### P0-9: Voice `"stand by"` fails to pause `jarvis.py` idle banter, DND misses background media/calls, and voice confirmations are silent
- **Where:** `voice_module.py` (`_handle_verified_speech` L1175–1178, `play_ui_chime` L503–512), `jarvis.py` (`main` L866–936, L967, L1066–1082), `idle_coach.py` (`maybe_companion_nudge` L420–423).
- **What it currently does:**
  1. When the user says **"Stand by"** by voice, `voice_module.py:L1175` handles it locally (`live_session_active = False`) and returns **without forwarding `"standby"` to `jarvis.py`**, leaving `state["standby"] = False` (`jarvis.py:L524`). Once `P0-1` enables `maybe_companion_nudge()`, banter will keep firing even after the user said `"stand by"`.
  2. `idle_coach.py:L420` only checks `DND_TITLE_KEYWORDS` on `active_window` (`act`), ignoring YouTube/Spotify/Zoom/Meet windows or browser tabs running in the background while the user glances at a PDF or Desktop.
  3. When a user says `"yes"` or `"no"` to `pending_confirm_mem`, `pending_confirm_coach`, or `pending_wall_job_id` (`trash_item` / `confirm_action` / `cancel_action`), `jarvis.py` (`L918–934`, `L1066–1082`) only `print()`s the result and **never calls `_speak_if_voice()`** (and `Memory check` / `COACH PROPOSAL` prompts at `L869`, `L886` are never spoken either).
  4. `play_ui_chime()` (`voice_module.py:L503`) plays at fixed `0.38` volume even in `whisper` mode.
- **What it should do:** Notify `jarvis.py` (or forward `"standby"` / add an `on_standby_callback`) when voice standby triggers; scan all open `windows` & `browsers` tabs for `DND_TITLE_KEYWORDS`; speak yes/no confirmation prompts & outcomes via `_speak_if_voice()`; and lower chime volume (`0.12`) in whisper mode.
- **Why it's lagging / broken:** Verified by tracing `voice_module.py:L1175` vs `jarvis.py:L967`, `idle_coach.py:L420`, and `jarvis.py:L918–1082`.
- **Exact fix:**
```diff
--- a/idle_coach.py
+++ b/idle_coach.py
@@ -418,7 +418,12 @@ class IdleCoach:
             return
         act = snapshot.get("active_window") or {}
         if (act.get("exe") or "").lower() in HEAVY_EXES or any(k in (act.get("title") or "").lower() for k in DND_TITLE_KEYWORDS):
             return
+        for w in (snapshot.get("windows") or []):
+            if any(k in (w.get("title") or "").lower() for k in ("zoom", "google meet", "teams", "netflix", "prime video", "vlc", "spotify")):
+                return
+        for b in (snapshot.get("browsers") or []):
+            if any(any(k in (t.get("title") or "").lower() for k in ("youtube", "netflix", "meet", "zoom", "spotify")) for t in (b.get("tabs") or [])):
+                return
```
  And in `voice_module.py:L1175`, push `"standby"` (or invoke an optional `on_standby_callback`) so `jarvis.py` sets `state["standby"] = True`; in `jarvis.py:L1074`, call `_speak_if_voice("Done, sir." if cr.startswith("SUCCESS:") else cr)` after `confirm_action` (and `"Cancelled, sir."` at `L1070`).
- **Impact & Risk:** Makes `"stand by"` truly quiet JARVIS, stops banter from interrupting background videos/calls, and makes hands-free delete/overwrite confirmations audible.
- **How to verify:** Trace `"standby"` via voice -> confirm `state["standby"] == True`; confirm `trash_item` with `"yes"` -> confirm TTS speaks confirmation.

---

### P1 — Performance, Stability & Daily UX (Lag, stalls, RAM pressure, clunky UX)

---

#### P1-1: Cloud planner & Gemini stalls (`39.6s` observed) from Groq reasoning empty replies, unshared 401 disabling, and long fallback timeouts
- **Where:** `dbms_sandbox/intent_wall.py` (L31–33, L244–340), `jarvis.py` (`ACTIVE_GEMINI_MODELS` L73, `call_cloud_gemini_text` L385–409, L663–677), `idle_coach.py` (L36–38, `_call_analyst` L443–490), `lane4_gui.py` (`OPTIC_GEMINI_MODELS` L57–61, `optic_nerve_locate` L637–658).
- **What it currently does:**
  1. In `intent_wall.py:L256`, `reasoning_effort = "none"` is only sent for `"qwen"` models, **not** `openai/gpt-oss-20b`. With `max_tokens=420`, `gpt-oss-20b` spends tokens on internal reasoning and returns `content=""` (`Empty planner response` in `live_telemetry.log:L129`), while `last_err` overwrites why `llama-3.3-70b-versatile` failed first.
  2. `CEREBRAS_API_KEY` returns `HTTP 401 ("Wrong API Key")`. Only `intent_wall.py` disables bad keys for the session; `idle_coach.py`, `jarvis.py` (`call_cloud_gemini_text`), and `lane4_gui.py` keep retrying failed/slow models with `timeout=15` (`idle_coach`), `timeout=25` (`jarvis.py` x3 = `75s`), or `timeout=8` (`lane4_gui` x3 = `24s`).
  3. In `jarvis.py:L664`, `call_cloud_gemini_text` ignores `state["chat_history"]`, and at `L671` (`LOCAL` error -> fallback to `CLOUD`) it is **not wrapped in `try/except`**, so a cloud failure triggers a second `IntentWall` retry (`2 x 75s` worst case).
- **What it should do:** Pass `reasoning_effort: "low"` (or remove `gpt-oss-20b` / preserve per-model error text) on Groq, drop broken/slow models (`gemini-4-hydrogen` timed out in telemetry) or put `gemini-3.5-flash-lite` first everywhere, share a tiny module/process-wide `401/403` disabled-provider set (plus check `401/403` in `call_cloud_gemini_text`, `optic_nerve_locate`, and `idle_coach`), cap timeouts to `4–8s`, pass `chat_history` to `call_cloud_gemini_text`, and guard the `L671` fallback.
- **Why it's lagging / broken:** Directly observed in `live_telemetry.log` (`39641ms` on `"on YouTube."` due to Groq empty + Cerebras 401 + Gemini 12s timeout before Spark even ran).
- **Exact fix:**
```diff
--- a/dbms_sandbox/intent_wall.py
+++ b/dbms_sandbox/intent_wall.py
@@ -253,8 +253,9 @@ class IntentWall:
                 "max_tokens": 420,
                 "response_format": {"type": "json_object"},
             }
-            if "qwen" in model_name.lower():
-                payload["reasoning_effort"] = "none"
+            if "qwen" in model_name.lower():
+                payload["reasoning_effort"] = "none"
+            elif "gpt-oss" in model_name.lower():
+                payload["reasoning_effort"] = "low"
```
  Also aggregate errors per model (`errs.append(...)` instead of overwriting `last_err`), cap `CLOUD_WALL_MODELS` timeout to `4s`, put `gemini-3.5-flash-lite` first in `ACTIVE_GEMINI_MODELS` and `OPTIC_GEMINI_MODELS` (drop `gemini-4-hydrogen` from hot-path lists), and pass `state["chat_history"][-6:]` into `call_cloud_gemini_text` with a `try/except` around `jarvis.py:L671`.
- **Impact & Risk:** Cuts worst-case cloud stall from `33–75s` down to `~6–10s`, prevents Cerebras `401` retries in `idle_coach`, and keeps cloud chat coherent across turns.
- **How to verify:** Temporarily test `_call_openai_compat_plan` / `call_cloud_gemini_text` with an invalid key and verify HTTP 401 fails fast once and disables the provider.

---

#### P1-2: `IntentWall` adds an extra planner LLM round-trip on simple chat and retries non-retryable `NOT_FOUND:` tool outputs
- **Where:** `jarvis.py` (`main` L1110–1135, `_execute_wall_step` L590–805) and `dbms_sandbox/intent_wall.py` (`ERROR_PREFIXES` L62, `run_job` L572–589).
- **What it currently does:**
  1. Every non-reflex turn — even conversational chat (`"what is Lenz's law?"`) or obvious single-step commands — calls `wall.submit()` (cloud/local planner LLM) and then calls Spark a second time in Lane 2/3.
  2. `ERROR_PREFIXES` in `intent_wall.py:L62` includes `"NOT_FOUND"`. When `web_search` or `search_filesystem` cleanly finds nothing (`"NOT_FOUND: No live web snippets returned."`), `IntentWall` marks the step as errored and re-runs the entire step (re-querying FTS5, rebuilding prompts, and running Spark again for the exact same query).
- **What it should do:**
  1. Keep `IntentWall` as the single planner/persistence router, but let `IntentWall._plan_steps()` bypass the cloud/local LLM call for obvious single-turn `chat` questions (or `/chat` / `wall.submit_direct(...)` for simple FTS5/conversational inputs with no tool/multi-step verbs) while still recording the job in `wall_queue.sqlite3`.
  2. Remove `"NOT_FOUND"` from retryable `ERROR_PREFIXES` (or return `RETRY_DONE` / handle `NOT_FOUND:` without retrying identical arguments).
- **Why it's lagging / broken:** Verified in `live_telemetry.log` lines 47–63: Step 1 called `web_search` twice with identical arguments after `NOT_FOUND:`, doubling Spark + DuckDuckGo latency (`~6–8s` wasted).
- **Exact fix:**
```diff
--- a/dbms_sandbox/intent_wall.py
+++ b/dbms_sandbox/intent_wall.py
@@ -59,7 +59,7 @@ RULES:
 """
 
 PAUSE_MARKERS = ("MULTIPLE_MATCHES", "AMBIGUOUS", "CONFIRMATION_REQUIRED", "NEEDS_USER_CHOICE", "FILE_ALREADY_EXISTS")
-ERROR_PREFIXES = ("ERROR", "FAILED", "TIMEOUT", "EXCEPTION", "NOT_FOUND", "PERMISSION_DENIED")
+ERROR_PREFIXES = ("ERROR", "FAILED", "TIMEOUT", "EXCEPTION", "PERMISSION_DENIED")
```
  Plus in `jarvis.py:L796`, if a tool returns `NOT_FOUND:` in Lane 3, let Spark see the `NOT_FOUND:` tool result once so Spark can tell the user honestly (or reformulate once inside the same loop) instead of triggering a full `IntentWall` job retry!
- **Impact & Risk:** Eliminates wasted duplicate tool retries (~`3–6s` saved per `NOT_FOUND`) and shaves `0.5–5s` off simple conversational turns while preserving full `wall_queue.sqlite3` persistence.
- **How to verify:** Run `python -B dbms_sandbox\intent_wall.py` and test a query returning `NOT_FOUND:` — verify `attempts == 1`.

---

#### P1-3: Silent `web_search` (DuckDuckGo HTML) returns `NOT_FOUND` on bot-challenge status codes (202/403/429) and rigid HTML regex
- **Where:** `skills.py` (`fetch_live_web_snippets` L1985–2001).
- **What it currently does:** Sends a truncated `User-Agent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"` without `Accept`/`Accept-Language`, only parses `<a class="result__snippet">...</a>` when `status_code == 200`, and returns `"NOT_FOUND: No live web snippets returned."` for any non-200 response or layout mismatch.
- **What it should do:** Send realistic browser headers, check/report HTTP status codes (`202`/`403`/`429`), match both `<a>` and `<div>`/`<span>` `.result__snippet` tags, fall back to `lite.duckduckgo.com/lite/` or DDG Instant Answer JSON (`api.duckduckgo.com/?format=json`), and if `GEMINI_API_KEY` is present and DDG is blocked, optionally fall back to Gemini `google_search` grounding (`jarvis.py:L390`).
- **Why it's lagging / broken:** Directly seen in `live_telemetry.log:L52,61` (`NOT_FOUND: No live web snippets returned.`).
- **Exact fix:**
```diff
--- a/skills.py
+++ b/skills.py
@@ -1988,12 +1988,19 @@ def fetch_live_web_snippets(query: str) -> str:
     try:
         url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(q)}"
-        res = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}, timeout=3.5)
+        hdrs = {
+            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
+            "Accept-Language": "en-IN,en;q=0.9",
+        }
+        res = requests.get(url, headers=hdrs, timeout=4.0)
         if res.status_code == 200:
-            snips = re.findall(r'class="result__snippet[^>]*>(.*?)</a>', res.text, flags=re.S)
+            snips = re.findall(r'class=["\'][^"\']*result__snippet[^"\']*["\'][^>]*>(.*?)</(?:a|div|span)>', res.text, flags=re.S)
             clean = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip() for s in snips[:4]]
             clean = [c for c in clean if c]
             if clean:
                 return " | ".join(clean)[:1100]
+        ia = requests.get(f"https://api.duckduckgo.com/?q={urllib.parse.quote_plus(q)}&format=json&no_html=1", headers=hdrs, timeout=3.0)
+        if ia.status_code == 200:
+            abs_txt = (ia.json().get("AbstractText") or "").strip()
+            if abs_txt:
+                return abs_txt[:1100]
+        return f"NOT_FOUND: Web search blocked or empty (DDG HTTP {res.status_code})."
     except Exception as e:
         return f"ERROR: Silent web_search failed: {e}"
```
- **Impact & Risk:** Gives clear diagnostic status instead of silent failures and adds instant-answer fallback. Low risk.
- **How to verify:** Run `python -B -c "import skills; print(skills.fetch_live_web_snippets('Newton second law')[:120])"`.

---

#### P1-4: Chromium 136+ (Brave/Chrome/Edge v159 installed) ignores `--remote-debugging-port=9222` on default profiles, keeping CDP offline
- **Where:** `skills.py` (`APP_LAUNCH_MAP` L121–125, `_cdp_get_tabs` L1363–1370) and `system_state.py` (`_cdp_tabs_if_available` L680–691).
- **What it currently does:** Launches `brave --remote-debugging-port=9222 --force-renderer-accessibility` without a dedicated `--user-data-dir`. Because Brave `v159.1.101.68`, Chrome `v159.0.8154.113`, and Edge `v159.0.4402.78` are all Chromium 136+, `--remote-debugging-port` is silently ignored on default profiles (and ignored whenever a browser window is already open without that flag).
- **What it should do:** Either point a dedicated JARVIS-automation profile (`--user-data-dir="%LOCALAPPDATA%\Jarvis\BraveCDP"`) when CDP is explicitly desired, OR accept UIA-first operation on the user's normal logged-in Brave profile without spawning redundant `9222` HTTP probes when CDP is offline (backoff `_cdp_get_tabs()` to check once every `10s` after a refusal instead of multiple `200–250 ms` localhost connection timeouts per turn).
- **Why it's lagging / broken:** Verified `CDP: STANDBY (UIA)` in live `skills.py` output and browser versions `v159.*` on disk; `_cdp_get_tabs()` is called repeatedly in `get_system_status_report`, `_switch_to_site_tab`, `_cdp_navigate_site`, `_exec_browser_tab_control`, `_exec_add_to_cart`, and every `2.0s` in `system_state.py:L774`.
- **Exact fix:** Cache negative CDP probe results for `10.0s` in `_cdp_get_tabs()` (`skills.py:L1363`) and `_cdp_tabs_if_available()` (`system_state.py:L680`) so UIA-mode turns never burn `200–500 ms` probing a closed port 9222, and document an optional `--user-data-dir` profile flag if the owner wants CDP enabled on a separate Brave profile.
- **Impact & Risk:** Saves `200–600 ms` per browser/tab/status command when CDP is inactive; zero breakage to logged-in default Brave sessions.
- **How to verify:** Time two back-to-back calls to `skills._cdp_get_tabs()` in `python -B`; the second returns `[]` in `<1 ms`.

---

#### P1-5: Startup & runtime RAM pressure (`190.3 MB` on imports alone; `82%` baseline RAM) from eager imports, wasteful `headroom.compress()`, and 30s PowerShell spawns
- **Where:** `jarvis.py` (L26–30, L55, `_compress_ollama_messages` L253–297), `lane4_gui.py` (`cv2`, `numpy`, `uiautomation`, `mss` L21–43), `system_state.py` (`get_radio_states` L429–462, `_scan_tabs_for_browser_hwnd` L742, `SystemAwarenessDaemon._loop` L1558–1580).
- **What it currently does:**
  1. `jarvis.py:L55` eagerly imports `lane4_gui.py`, which eagerly imports `cv2` (`+16.2 MB`), `numpy` (`+12.2 MB`), `uiautomation` (`+12.7 MB`), `mss`, and `pynput`.
  2. `_compress_ollama_messages()` (`jarvis.py:L255`) invokes `headroom.compress()` whenever tool text exceeds just `600` chars (~150 tokens). Empirical measurement shows `headroom.compress()` adds **`+45.1 MB` RAM and `938.7 ms` CPU** on a `737`-token list while saving **`0` tokens**.
  3. `SystemAwarenessDaemon._loop` spawns `powershell.exe` every `30s` (`get_radio_states` L1571) and every `10m` (`discover_installed_apps` L1576), and runs UIA tab walking inside `with auto.UIAutomationInitializerInThread():` every `2.0s` (L742, L1558) even though the daemon thread already initialized COM at L1515.
- **What it should do:**
  1. Raise `headroom` trigger in `jarvis.py:L255` from `600` chars (`~150` tokens) to `5000` chars (`~1250` tokens) or total message chars `> (NUM_CTX * 3)`, and lazy-import `headroom` only when actually triggered.
  2. Lazy-import `cv2`, `numpy`, and `mss` inside `lane4_gui.py`'s scan functions instead of at top-level module import.
  3. Increase `radio_sec` from `30s` to `120s` (since `radio_control` already calls `trigger_refresh(..., include_radios=True)`) and raise `med_sec` from `2.0s` to `4.0s` (skipping `_scan_tabs_for_browser_hwnd` when the active window hasn't changed).
- **Why it's lagging / broken:** Directly measured on this machine (`82%` RAM baseline, `import jarvis + voice_module = 190.3 MB`, `headroom.compress() = +45.1 MB / 939 ms`).
- **Exact fix:**
```diff
--- a/jarvis.py
+++ b/jarvis.py
@@ -252,7 +252,8 @@ def _prefocus_for_lane4(goal: str, snapshot: dict | None, fallback_hwnd: int = 0
 def _compress_ollama_messages(messages: list[dict], model: str, tools: list[dict] | None) -> list[dict]:
     if not HAS_HEADROOM or compress is None:
         return messages
-    if sum(len(str(m.get("content") or "")) for m in messages if m.get("role") == "tool") <= 600:
+    total_chars = sum(len(str(m.get("content") or "")) for m in messages)
+    if total_chars <= 7000:
         return messages
```
  And in `jarvis.py:L438`, pass `radio_sec=120.0, med_sec=4.0` to `SystemAwarenessDaemon(...)`.
- **Impact & Risk:** Saves `~45 MB` RAM and `~940 ms` per normal Lane 3 file/web turn; eliminates ~90 `powershell.exe` spawns/hour. Zero functional loss (`radio_control` triggers immediate refresh).
- **How to verify:** Run a single `read_file` or `search_filesystem` turn in Lane 3 and confirm `Headroom` only engages when total conversation chars exceed `7000`.

---

#### P1-6: `IdleMemoryExtractor` JSON failures on 4B Ollama, foreground Ollama contention, and missing lock
- **Where:** `dbms_sandbox/evidence_and_extractor.py` (`_parse_candidate_json` L255–270, `is_safe_to_extract` L350–373, `_ollama_extract` L375–396, `process_pending_once` L398–515) and `jarvis.py` (`hardware_probe` L441–446, `log_turn` L580, L842).
- **What it currently does:**
  1. `_ollama_extract()` sends `"format": "json"` (unconstrained JSON, not a JSON schema) and `"think": "none"`. On HTTP 400 it deletes `"think"` instead of trying `False` (re-enabling thinking!). `_parse_candidate_json()` crashes if Spark outputs JSON scalars (`null`/`bool`) or truncated `{"candidates":` (`'Expecting value: line 1 column 15 (char 14)'` & `'Extractor response must be a JSON array.'` seen in `jarvis_sandbox.sqlite3`).
  2. `process_pending_once()` has no `threading.Lock` and never updates `extraction_queue.status = 'processing'`, so manual `/memory extract` can race the background daemon.
  3. `heavy_app_blocklist` only checks `("blender.exe",)` (ignoring `obs64.exe`/`studio64.exe`), and `jarvis.py` queues routine `FAST_TALK` / `AGENT_OS` / `AGENT_WEB` turns (`"Open YouTube website"`) for extraction while `mark_user_active()` isn't refreshed during long turns (`>25s`).
- **What it should do:** Pass a structured JSON schema in Ollama's `"format"` (or fall back safely on scalar/empty replies), try `"think": False` before popping `"think"`, guard `process_pending_once()` with a `threading.Lock`, expand `heavy_app_blocklist` to match `DEFAULT_HEAVY_APPS`, and refresh `mark_user_active()` at the end of every turn.
- **Why it's lagging / broken:** Confirmed directly in `D:\Jarvis_Files\dbms_sandbox\data\jarvis_sandbox.sqlite3` (`2 failed` items with those exact tracebacks + `2 pending` command turns).
- **Exact fix:**
```diff
--- a/dbms_sandbox/evidence_and_extractor.py
+++ b/dbms_sandbox/evidence_and_extractor.py
@@ -264,7 +264,7 @@ def _parse_candidate_json(raw_text: str) -> list[dict]:
     if isinstance(parsed, dict):
         parsed = parsed["candidates"] if isinstance(parsed.get("candidates"), list) else [parsed]
     if not isinstance(parsed, list):
-        raise ValueError("Extractor response must be a JSON array.")
+        return []
     return [c for c in parsed if isinstance(c, dict)]
@@ -387,6 +387,8 @@ class IdleMemoryExtractor:
         res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=45)
         if res.status_code == 400 and "think" in payload:
+            payload["think"] = False
+            res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=45)
+        if res.status_code == 400 and "think" in payload:
             payload.pop("think", None)
             res = requests.post(f"{OLLAMA_BASE}/api/chat", json=payload, timeout=45)
```
  Plus add `self._extract_lock = threading.Lock()` around `process_pending_once()` and check `self.extractor.mark_user_active()` inside `jarvis.py` `finally:` after each turn completes.
- **Impact & Risk:** Eliminates extractor crash retries, prevents background Ollama contention during active turns, and stops duplicate `/memory extract` races.
- **How to verify:** Run `python -B dbms_sandbox\test_upgrades_1_2.py` and test `_parse_candidate_json("null")` returning `[]`.

---

#### P1-7: Edge TTS hangs up to `12s` per sentence offline/on slow Wi-Fi, and reminders/banter cut off active speech
- **Where:** `voice_module.py` (`_synthesize_with_retry` L564–573, `_synthesis_worker_loop` L663–697, `speak_non_blocking` L657–661), `jarvis.py` (`L857–880`, `L960–966`).
- **What it currently does:**
  1. `_synthesize_with_retry` retries `edge_tts` twice with `timeout=6.0` (`12s` per sentence) when offline or on flaky Wi-Fi, with **zero offline Windows TTS fallback**. On failure, `L692–693` only resets `self.is_speaking` if both queues are empty and does not reset `self.is_waiting_for_brain`.
  2. When a due reminder (`jarvis.py:L860`), idle nudge (`L872–880`), or `/banter` (`L966`) fires, it calls `vp.mouth.speak_non_blocking(...)`, which unconditionally runs `start_new_turn()` -> `stop_immediately()`, cutting off anything JARVIS is currently saying.
- **What it should do:** Use a shorter `3.5s` timeout + single retry on `edge_tts`, clear `is_waiting_for_brain = False` on synthesis error, optionally fall back to Windows `System.Speech` SAPI when offline, and skip/defer nudges & enqueue reminders only when `not vp.mouth.is_speaking and not vp.is_executing_command`.
- **Why it's lagging / broken:** Verified in `voice_module.py:L564–697` and `jarvis.py:L857–880`.
- **Exact fix:**
```diff
--- a/jarvis.py
+++ b/jarvis.py
@@ -857,7 +857,7 @@ def main(bar=None):
             for alert in hub.pop_due_alerts():
                 print(f"\a⏰ [REMINDER | {alert['fired_ist']}] {alert['title']}")
                 vp = voice_holder.get("plugin")
-                if vp is not None and not vp.detached:
+                if vp is not None and not vp.detached and not vp.mouth.is_speaking:
                     vp.mouth.speak_non_blocking(f"Reminder, sir: {alert['title']}")
@@ -871,7 +871,7 @@ def main(bar=None):
             coach.maybe_run_idle(awareness.get_snapshot())
             vp_live = voice_holder.get("plugin")
-            if vp_live is not None and not vp_live.detached and pending_wall_job_id is None:
+            if vp_live is not None and not vp_live.detached and pending_wall_job_id is None and not vp_live.mouth.is_speaking and not vp_live.is_executing_command:
                 coach.maybe_companion_nudge(
```
  And in `voice_module.py:L691`, add `self.is_waiting_for_brain = False` when `ok` is False.
- **Impact & Risk:** Prevents reminders/banter from cutting off active replies and prevents `12s` waiting hangs when Edge TTS fails.
- **How to verify:** Run `python -B voice_module.py --check` and trigger `/banter` while a long answer is speaking (or verify `is_waiting_for_brain` resets when `edge_tts` raises).

---

#### P1-8: Dual `stdout` Tee unhooks `_LiveTee` on bar close, `1500 ms` Tk destroy races `hub.shutdown()`, and `Ctrl+C` skips cleanup
- **Where:** `jarvis.py` (`_enable_live_log` L165–176, `main` L1139–1149, `__main__` L1165) and `jarvis_bar.py` (`__init__` L292–293, `_on_quit` L537–542, `_destroy_now` L544–555, `run_with` L594–597).
- **What it currently does:**
  1. `JarvisFloatingBar.__init__()` wraps `sys.stdout` in `_StdoutTee`, then `main(bar)` wraps `_StdoutTee` in `_LiveTee` (`_LiveTee` opens `live_telemetry.log` and never closes the file handle). When closing the bar (`_destroy_now`), `jarvis_bar.py:L549` restores `sys.stdout = self._orig_stdout`, un-hooking `_LiveTee` while leaving `fh` leaked.
  2. `_on_quit()` schedules `self._destroy_now` after `1500 ms` (`L542`), whereas `hub.shutdown()` + `awareness.stop()` can take `>4s` (and `KeyboardInterrupt` in `self.root.mainloop()` at `L597`, seen in `live_telemetry.log:L135–140`, exits immediately without calling `hub.shutdown()` / WAL checkpoint!).
- **What it should do:** Allow `jarvis_bar._destroy_now` to cleanly unwrap without dropping an outer `_LiveTee` (or pass `bar` cleanup to close `fh` cleanly), wait for a `shutdown_done` event or `4.5s` before destroying Tk, and wrap `self.root.mainloop()` in `try/except KeyboardInterrupt` so `bar` signals `/quit` and joins the worker briefly before exiting.
- **Why it's lagging / broken:** Directly observed at the end of `live_telemetry.log` (lines 135–140: `KeyboardInterrupt` traceback inside `jarvis_bar.py:L597` bypassed `jarvis.py`'s `finally:` block!).
- **Exact fix:**
```diff
--- a/jarvis_bar.py
+++ b/jarvis_bar.py
@@ -539,7 +539,7 @@ class JarvisFloatingBar:
         self._closing = True
         self._cmd_q.put(("/quit", {"source": "ui"}))
         # Give worker thread a moment to run hub.shutdown() before destroying Tk
-        self.root.after(1500, self._destroy_now)
+        self.root.after(4500, self._destroy_now)
@@ -593,5 +593,9 @@ class JarvisFloatingBar:
     def run_with(self, worker_fn) -> None:
         start_panic_listener()
-        threading.Thread(target=worker_fn, args=(self,), daemon=True).start()
-        self.root.mainloop()
+        t = threading.Thread(target=worker_fn, args=(self,), daemon=True)
+        t.start()
+        try:
+            self.root.mainloop()
+        except KeyboardInterrupt:
+            self._cmd_q.put(("/quit", {"source": "sigint"}))
+            t.join(timeout=4.5)
```
  And in `jarvis.py:L165`, store `_LIVE_LOG_FH` so `main` closes/flushes it in `finally:`.
- **Impact & Risk:** Ensures SQLite WAL checkpoint and log flush run reliably on both UI close and `Ctrl+C`.
- **How to verify:** Start `jarvis.py --bar --no-voice`, press `Ctrl+C` in console, and confirm clean exit with WAL truncated (`wall_queue.sqlite3-wal` / `jarvis_sandbox.sqlite3-wal` empty) and no traceback.

---

#### P1-9: `lane4_gui.type_text()` submits Gemini/web prompts on `\n`, `max_steps=6` is tight for Spotify queue flows, and `.env` lacks Gmail SMTP keys
- **Where:** `lane4_gui.py` (`type_text` L731–745, `optic_nerve_locate` L599–658), `jarvis.py` (`max_steps=6` L620, L1085), `skills.py` (`_send_gmail_smtp` L1929–1961).
- **What it currently does:**
  1. `type_text()` (`lane4_gui.py:L739–741`) splits on `"\n"` and sends `press_hotkey("enter")` after every newline. On Gemini, ChatGPT, and WhatsApp web chat boxes, `Enter` **submits the message immediately**, chopping multi-line prompts into incomplete fragments! Also `kbd.type()` types char-by-char instead of pasting long prompts.
  2. `jarvis.py:L620` sets `max_steps=6` for `run_lane4_task()`, giving zero margin for Spotify flows (`Liked Songs` -> `Search` -> `Type` -> `More options` -> `Add to queue` -> `done` = 6 steps minimum). Hitting step 6 triggers an `IntentWall` retry from step 1.
  3. While `_filter_for_spark()` hides Spotify's bottom-bar `"Queue"` decoy button in UIA (`L489`), `optic_nerve_locate()` has no zone `B` guard if Spark falls back to `vision` for `"add to queue"`.
  4. `_send_gmail_smtp()` (`skills.py:L1929`) requires `GMAIL_USER` and `GMAIL_APP_PASSWORD` in `.env`. Neither variable is currently set in `.env` (only `GEMINI_API_KEY`, `GROQ_API_KEY`, `CEREBRAS_API_KEY` exist), so Gmail always falls back to opening Brave + Lane 4.
- **What it should do:** Use `Shift+Enter` for embedded `\n` (or clipboard paste via `Ctrl+V` when text > 40 chars or multi-line), raise `max_steps` in `jarvis.py:L620` from `6` to `8`, reject `zone == "B"` hits in `optic_nerve_locate()` when targeting `"queue"` unless `"open/view queue"` is requested, and document `GMAIL_USER` + `GMAIL_APP_PASSWORD` setup for silent SMTP.
- **Why it's lagging / broken:** Verified directly in `lane4_gui.py:L731–745`, `jarvis.py:L620`, and safe `.env` key check.
- **Exact fix:**
```diff
--- a/lane4_gui.py
+++ b/lane4_gui.py
@@ -736,9 +736,9 @@ def type_text(text: str, clear_first: bool = False, submit: bool = False, submit
     parts = str(text).split("\n")
     for idx, part in enumerate(parts):
         if part:
             kbd.type(part)
         if idx < len(parts) - 1:
-            press_hotkey("enter")
+            press_hotkey("shift", "enter")
     if submit:
```
  And set `max_steps=8` in `jarvis.py:L620` (still short and loop-capped by `consecutive_blocks >= 2` and `click_counts`), and block `zone == "B"` for `"queue"` inside `optic_nerve_locate`.
- **Impact & Risk:** Prevents premature Gemini/WhatsApp sends, makes Spotify `Add to queue` reliable in 1 pass, and enables background Gmail once `.env` is populated.
- **How to verify:** Call `lane4_gui.type_text("line1\nline2", submit=False)` in a Notepad test or inspect `lane4_gui.py:L741`.

---

### P2 — Hygiene, Edge Cases, Observability & Polish

---

#### P2-1: `memory_manager.py` `auto_supersede` makes `CONFLICT_FLAGGED` unreachable, ignores `'disputed'` keys, and skips `expires_at` validation
- **Where:** `dbms_sandbox/memory_manager.py` (`propose_and_store` L144, L204–235, `correct_memory` L354–396, `resolve_review` L458–503) and `dbms_sandbox/jarvis_memory_hub.py` (`execute_memory_tool` L499–525) + `jarvis.py` (L767).
- **What it currently does:** `jarvis.py:L767` checks `args.get("fact") or args.get("content")` while `execute_memory_tool` (`L500`) only reads `args.get("fact")`; `auto_supersede = has_conflict and user_approved` (`memory_manager.py:L232`) prevents `CONFLICT_FLAGGED` (`jarvis_memory_hub.py:L523`) from ever firing; L204 ignores already-`disputed` rows; `expires_at` accepts invalid strings; `resolve_review` runs 3+ separate `db.connect()` transactions without writing a `supersedes` link; `manage_sqlite_tracker()` (`skills.py:L1239–1255`) updates all rows matching `LIKE '%title%'` without checking multi-row ambiguity; and `idle_coach._queue_proposals()` (`idle_coach.py:L530`) doesn't deduplicate `coach_pending.json`, while `jarvis.py:L882–888, L936` re-prompts the same unapproved proposal on every turn if ignored!
- **What it should do:** Validate ISO-8601 `expires_at`, include `'disputed'` in conflict checks, align `remember_fact` `fact`/`content` fallback, and wrap `resolve_review` in a single `with self.db.connect()` transaction.
- **Why it's lagging / broken:** Verified in `memory_manager.py`, `jarvis_memory_hub.py`, and `test_upgrades_1_2.py:L28–29` (which fails on `assert "CONFLICT_FLAGGED" in c_out`).
- **Exact fix:** Accept `args.get("fact") or args.get("content")` in `jarvis_memory_hub.py:L500`, validate `expires_at` with `datetime.fromisoformat(...)` in `memory_manager.py:L166`, and check `row["status"] in ("provisional", "disputed")` inside `resolve_review()`.
- **Impact & Risk:** Prevents stale failure counters and split conflict states; low risk.
- **How to verify:** Verify `execute_memory_tool("remember_fact", {"content": "test"})` succeeds and invalid `expires_at` returns `"rejected"`.

---

#### P2-2: `retrieval_engine.py` drops Porter-stemmed FTS5 matches in Python post-filtering and crashes on empty `IN ()` tuples
- **Where:** `dbms_sandbox/retrieval_engine.py` (`_build_memory_hard_filters` L191–229, `_rank_candidates` L277–300, `search_messages` L328–398, `rebuild_indexes` L410).
- **What it currently does:** `003_fts5_search.sql` uses `tokenize='porter unicode61'`, so FTS5 correctly matches `"memories"` to `"memory"`, `"files"` to `"file"`, etc. Then `_rank_candidates()` (`L288–293`) checks literal `t in haystack` and drops multi-word rows if `<34%` of raw tokens match literally — discarding stemmed FTS5 hits! Also `statuses=()` / `kinds=()` produces invalid SQL `IN ()`.
- **What it should do:** Guard empty `statuses`/`kinds` before building SQL `IN (...)` and skip dropping rows that already came back from `memories_fts` (`bm25_score != 0.0`) on literal substring mismatch.
- **Why it's lagging / broken:** Directly visible in `retrieval_engine.py:L287–293` vs `003_fts5_search.sql:L10`.
- **Exact fix:** In `_rank_candidates()`, treat stemmed prefix (`t[:max(3, len(t)-2)] in haystack`) or `rel > 0` as a keyword match instead of hard-dropping FTS5 results, and return `[]` early if `not statuses`.
- **Impact & Risk:** Restores recall on plural/verb-inflected queries (`"files"`, `"exams"`, `"studying"`).
- **How to verify:** Search `"memories files"` against a memory containing `"memory file"` via `RetrievalEngine.search_memories()`.

---

#### P2-3: `scheduler_engine.py` `LIMIT 30` cancel blind spot, `nan`/`inf` crash, and lost due alerts on shutdown/CLI block
- **Where:** `dbms_sandbox/scheduler_engine.py` (`compute_next_run` L54–97, `list_schedules` L153, `cancel_schedule` L183, `check_due_once` L212–270).
- **What it currently does:** `cancel_schedule()` calls `list_schedules()` which hardcodes `LIMIT 30`; `in_minutes=float("inf")` raises `OverflowError` (uncaught by `except ValueError`); unknown `schedule_type` falls through to `"once"`; `check_due_once()` disables `once` reminders in SQLite before putting them in RAM `_due_alerts`, losing them if JARVIS closes before `pop_due_alerts()` runs.
- **What it should do:** Validate `math.isfinite(mins)`, raise `ValueError` on unknown `schedule_type`, query without `LIMIT 30` in `cancel_schedule()`, and wire `sqlite3.Error` to `self.switchboard`.
- **Why it's lagging / broken:** Verified directly in `scheduler_engine.py:L62, L117, L153, L183`.
- **Exact fix:** Add `if not math.isfinite(mins) or mins <= 0: raise ValueError(...)` in `compute_next_run`, validate `stype in ("once", "daily")`, and pass `limit=200` inside `cancel_schedule`.
- **Impact & Risk:** Prevents reminder edge-case crashes and un-cancellable schedules.
- **How to verify:** Run `python -B dbms_sandbox\test_upgrade_4.py` + test `compute_next_run("once", in_minutes=float("inf"))` raises `ValueError`.

---

#### P2-4: `jarvis.py` `/dump` spawns blocking PowerShell instead of native Win32 clipboard, and `live_telemetry.log` has no size rotation
- **Where:** `jarvis.py` (`_enable_live_log` L165–176, `/dump` L949–956).
- **What it currently does:** `/dump` runs `subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False)` with no timeout (spawning a ~100 MB PowerShell process — and note on restricted PowerShell profiles/paths this is slow or brittle), while `skills._set_clipboard_text()` (`skills.py:L859`) already sets clipboard text natively in `<1 ms`. Also `_enable_live_log()` appends forever without rotating `live_telemetry.log`.
- **What it should do:** Read the last 80 lines of `LIVE_LOG_PATH` in Python and call `_set_clipboard_text()`, and rotate `live_telemetry.log` to `live_telemetry.log.1` on startup if `> 2 MB`.
- **Why it's lagging / broken:** Directly observed at `jarvis.py:L170` (`# shortcut: append-only without auto-rotation`) and `L951`.
- **Exact fix:**
```diff
--- a/jarvis.py
+++ b/jarvis.py
@@ -167,6 +167,11 @@ def _enable_live_log() -> None:
     if isinstance(sys.stdout, _LiveTee):
         return
     os.makedirs(os.path.dirname(os.path.abspath(LIVE_LOG_PATH)), exist_ok=True)
+    try:
+        if os.path.isfile(LIVE_LOG_PATH) and os.path.getsize(LIVE_LOG_PATH) > 2 * 1024 * 1024:
+            os.replace(LIVE_LOG_PATH, LIVE_LOG_PATH + ".1")
+    except OSError:
+        pass
     fh = open(LIVE_LOG_PATH, "a", encoding="utf-8", errors="replace")
```
  And in `/dump` (`L950`), read `open(LIVE_LOG_PATH, ...).readlines()[-80:]` and pass to `skills._set_clipboard_text(...)`.
- **Impact & Risk:** Instant `/dump` with zero PowerShell spawn; keeps `live_telemetry.log` bounded to `<= 4 MB`.
- **How to verify:** Type `/dump` in CLI/bar and paste clipboard (`Ctrl+V`).

---

#### P2-5: `db_engine.py` `create_backup()` FD leak / partial backup file and `apply_migrations()` implicit `executescript` commit
- **Where:** `dbms_sandbox/db_engine.py` (`connect` L96–110, `apply_migrations` L112–154, `verify_integrity` L156–171, `create_backup` L173–195, `record_tool_event` L295–345).
- **What it currently does:** `create_backup` opens `src` and `dst` before `try:` (`L183–184`), leaking `src` if opening `dst` fails and leaving a partial corrupt `.sqlite3` if `backup()` fails; `apply_migrations` uses `conn.executescript()` (`L146`), which issues an implicit commit outside Python's transaction; `record_tool_event` (`L345`) re-raises FK `IntegrityError` if `prev` is `None`.
- **What it should do:** Open `src`/`dst` inside `try:` with `busy_timeout=5000`, delete `dest_path` on exception inside `create_backup`, check `os.path.isfile(path)` inside `verify_integrity`, and guard `rollback()` in `connect()`.
- **Why it's lagging / broken:** Code inspection of `dbms_sandbox/db_engine.py`.
- **Exact fix:** Wrap `src`/`dst` creation inside `try:` in `create_backup()`, remove `dest_path` on failure, and return `{"ok": False, ...}` if `verify_integrity` is given a missing path.
- **Impact & Risk:** Prevents corrupt backup artifacts and connection leaks on transient disk errors.
- **How to verify:** Run `python -B dbms_sandbox\test_upgrade_5.py`.

---

#### P2-6: Duplicate global keyboard hooks, blind `F`/`T`/`Shift+N` hotkeys, and `_stream_standalone_qwen` naming
- **Where:** `jarvis.py` (L498–507 `keyboard.add_hotkey`), `lane4_gui.py` (L93 `pynput.keyboard.Listener`), `skills.py` (`_exec_window_layout` L1719–1731), `voice_module.py` (`_stream_standalone_qwen` L874).
- **What it currently does:** Runs two separate Windows `WH_KEYBOARD_LL` keyboard hooks (`pynput` in `lane4_gui.py` + `keyboard` in `jarvis.py`), which adds hook overhead to every keystroke; `_exec_window_layout` sends raw `'F'`, `'T'`, `'Shift+N'` keys to the browser without checking if focus is inside the URL bar/search box (where it would type letters instead of toggling fullscreen); and `voice_module.py:L874` still calls the local Spark fallback `_stream_standalone_qwen`.
- **What it should do:** Unify `Esc x2` panic detection into `keyboard` (or vice-versa) so only one Windows low-level keyboard hook is registered, press `Esc` or click player center before `F`/`T` (or use YouTube JS via CDP when available), and rename `_stream_standalone_qwen` -> `_stream_standalone_local`.
- **Why it's lagging / broken:** Static inspection of `jarvis.py:L498`, `lane4_gui.py:L93`, `skills.py:L1719`.
- **Exact fix:** Minimal surgical cleanup in Batch 3 (optional Esc tap or CDP JS `document.querySelector('.ytp-fullscreen-button')?.click()` before tapping `F`).
- **Impact & Risk:** Cleaner keyboard hook behavior and fewer accidental `'f'`/`'t'` keystrokes in search inputs.
- **How to verify:** Focus Brave's address bar on YouTube and trigger `"fullscreen"` — verify video toggles fullscreen instead of typing `"f"` into the address bar.

---

#### P2-7: `97` silent `except Exception: pass` blocks, 4 out-of-date test files, and leftover test DBs inside OneDrive
- **Where:** Active modules (`skills.py`: 23 silent `except` blocks; `system_state.py`: 24; `jarvis.py`: 10; `jarvis_bar.py`: 9; `voice_module.py`: 8; `lane4_gui.py`: 7; `file_ops_test.py`: 5; `idle_coach.py`: 3; `jarvis_memory_hub.py`: 3; `intent_wall.py`: 2; `evidence_and_extractor.py`: 2; `scheduler_engine.py`: 1 — **97 total**, verified via AST), plus broken tests (`dbms_sandbox/stress_test_phase2.py:L81–95`, `stress_test_phase5.py:L151,161`, `test_upgrades_1_2.py:L28–29`, `test_intent_wall.py:L151`) and leftover test DBs in `jarvis-server\dbms_sandbox\data\_phase*` and `D:\Jarvis_Files\dbms_sandbox\data\_*test.sqlite3`.
- **What it currently does:** Swallows real runtime errors silently (e.g., COM failures, Win32 focus failures, clipboard timeouts) and leaves 4 Phase tests asserting outdated strings (`"fast_path"`, `"CONFLICT_FLAGGED"`, `"stored"`, `0.78 -> provisional`) plus leftover test `.sqlite3` files in OneDrive.
- **What it should do:** Log exceptions in critical loops (`_LiveTee`, `awareness`, `scheduler`, `extractor`, `playback`) with concise single-line warnings instead of bare `pass`, update the 4 stale tests to use `tempfile.mkdtemp()` + current contracts, and clean up leftover `_phase*` test files.
- **Why it's lagging / broken:** Verified via AST scan and reading `test_intent_wall.py`, `test_upgrades_1_2.py`, `stress_test_phase2.py`, `stress_test_phase5.py`.
- **Exact fix:** Replace `except Exception: pass` in daemon loops (`evidence_and_extractor.py:L554`, `scheduler_engine.py:L295`, `jarvis_bar.py:L508`) with throttled error logging, and update the 4 outdated test assertions.
- **Impact & Risk:** Faster bug diagnosis and cleaner OneDrive sync.
- **How to verify:** Re-run AST `silent_pass_count` check and the updated unit tests.

---

### P3 — Leave As-Is / Optional Later

---

#### P3-1: Core `dbms_sandbox` Phase 0–5 engine, WAL mode, FTS5 indexes, `SafetySwitchboard`, and `idle_coach.py` RSI guardrails
- **Where:** `dbms_sandbox/` (`db_flags.py`, `migrations/001–004`, `jarvis_memory_hub.py`, `intent_wall.py`) and `idle_coach.py` (`SAFE_SHORTCUT_SKILLS`, bullet/char caps, `coach_backups/`).
- **What it currently does:** Provides durable SQLite WAL queues, FTS5 BM25 retrieval with SQL fallbacks, secret redaction before DB storage, prompt-injection delimiters (`UNTRUSTED DATA`), circuit-breaker flags, and strict non-destructive shortcut whitelists + backups for `IdleCoach`.
- **What it should do:** Keep this architecture untouched aside from the surgical fixes in P0–P2.
- **Why it's lagging / broken:** Healthy core design (already verified across `jarvis.py --check`, `reflex_router.py`, `intent_wall.py`, `idle_coach.py`, `lane4_gui.py --check`, `voice_module.py --check`, `jarvis_bar.py --check`, `skills.py`, and `test_system_state.py` — all 9 passed with exit code `0`).
- **Exact fix:** No change needed.
- **Impact & Risk:** Preserves proven architecture and avoids unnecessary rewrites.
- **How to verify:** Run the 8 `--check` commands listed in Section 7.

---

#### P3-2: Legacy / duplicate files & `.venv-1` clutter (do NOT delete during this audit — archive later)
- **Where:** `brain_adapter.py`, `hud_overlay.py`, `laptop_client.py`, `main.py`, `contracts.py`, `sandbox_brain.py`, `skill_test.py`, `voice_sandbox.py`, `test_phase1.py`, `test_reflex.py`, `master_voiceprint.npz`, `master_voiceprint_v2.npz`, `sandbox_traces.db`, `logs/telemetry_failures.jsonl`, `..\.venv-1\`, and `dbms_sandbox\_phase*_identity_test` / `data\_phase*`.
- **What it currently does:** Sits unused on `C:` inside OneDrive alongside the active unified modules.
- **What it should do:** Move dead/legacy `.py` files and stale artifacts into an out-of-repo backup folder (or `archive\` excluded from OneDrive) once verified, freeing space on `C:`.
- **Why it's lagging / broken:** Not loaded at runtime by `jarvis.py`, so zero runtime impact today — only disk/OneDrive/developer confusion.
- **Exact fix:** Archive manually when ready (keep `file_ops_test.py` unless updating `skills.py:L33` import).
- **Impact & Risk:** Frees ~`20–30 MB` in `jarvis-server` (+ `11.47 MB` in `.venv-1`) and stops accidental imports of `skill_test.py`.
- **How to verify:** Confirm `python -B jarvis.py --check` still passes after archiving.

---

## 5. Cross-File Contract Matrix

| Contract / Interface | Producer / Callee | Consumer / Caller | Current Status | Exact Mismatch / Evidence |
|---|---|---|---|---|
| **Snapshot temporal & power keys** | `system_state.py` (`L309`, `L1604`) | `idle_coach.py` (`L362, L413, L580, L585`) | **MISMATCH** | Produces `snap["session"]` & `health["charging"]`; `idle_coach` reads `snap["temporal"]` & `health["ac_plugged"]`. |
| **`window_layout` actions** | `reflex_router.py` (`L423, L425, L484`) | `skills.py` (`L265, L335, L1706, L2466`) | **MISMATCH** | `fullscreen`, `theater_mode`, `next_video` implemented at `L1720`, missing from `WINDOW_LAYOUT_ACTIONS` & `OS_TOOLS` enum. |
| **`match_system_reflex(..., active_window=)`** | `reflex_router.py` (`L447`) | `jarvis.py` (`L552`, `L1028`) | **PARTIAL MISMATCH** | `L552` passes `active_window`; `L1028` (paused-job auto-clear) omits `active_window`. |
| **Learned `phonetic_fixes` usage** | `idle_coach.py` (`L220, L510`) | `reflex_router.py` (`L150, L162`), `jarvis.py` (`L1118`) | **MISMATCH** | `light_phonetic_cleanup()` reads `learned_overrides`, but `normalize_spoken_goal()` (Lane 1) skips it and `wall.submit()` runs before cleanup. |
| **Voice `"stand by"` state sync** | `voice_module.py` (`L1175`) | `jarvis.py` (`L524, L874, L967`) | **MISMATCH** | `voice_module` handles `"standby"` locally without setting `jarvis.py`'s `state["standby"] = True`, leaving idle banter armed. |
| **`STOPPED:` panic marker** | `lane4_gui.py` (`L1072`) | `jarvis.py` (`L627`, `L796`) & `skills.py` (`L1979`) | **PARTIAL MISMATCH** | `jarvis.py:L627` checks `STOPPED` on `gui` route, but `gmail_compose` (`web` route) invokes `run_lane4_task` (`L1979`) and leaks `STOPPED:` to Spark/TTS/DB. |
| **`NOT_FOUND:` marker** | `skills.py` (`L2001`), `file_ops_test.py` (`L283`) | `intent_wall.py` (`L62`) | **MISMATCH** | `IntentWall` treats `NOT_FOUND:` as retryable error, retrying identical search queries. |
| **`remember_fact` argument key** | `jarvis_memory_hub.py` (`L52, L500`) | `jarvis.py` (`L767`) | **MINOR MISMATCH** | `jarvis.py` checks `fact` or `content`; `execute_memory_tool` only reads `fact`. |
| **`CONFLICT_FLAGGED` memory decision** | `memory_manager.py` (`L232`) | `jarvis_memory_hub.py` (`L523`) | **MISMATCH** | `user_approved=True` triggers `auto_supersede`, making `CONFLICT_FLAGGED` unreachable. |
| **App window exclusion title** | `run_jarvis.bat` (`L15`), `jarvis_bar.py` (`L278`) | `skills.py` (`L1438, L1446`) | **STALE STRING** | `skills.py` excludes `"sandbox_brain"`, not `"jarvis live telemetry"` / `"jarvis hud"`. |
| **Active SQLite & runtime root** | `db_engine.py` (`L26`), `intent_wall.py` (`L22`), `idle_coach.py` (`L22`) | `skills.py` (`L69`), `memory_manager.py` (`L16`) | **SPLIT** | `jarvis_sandbox` & `wall_queue` live on `D:\Jarvis_Files`; `jarvis_core.db`, `memory.json`, `identity/` live in OneDrive. |
| **Shared `NUM_CTX = 3584` & Ollama URL** | `jarvis.py`, `intent_wall.py`, `lane4_gui.py`, `voice_module.py`, `idle_coach.py`, `evidence_and_extractor.py` | Ollama `127.0.0.1:11434` | **MATCH** | All 6 modules consistently set `NUM_CTX = 3584` and `SparkLLM/Spark-X2.6-4B:q4_k_m`. |
| **Cloud models & 401 session-disable** | `intent_wall.py` (`L31–33, L264`) | `jarvis.py` (`L73, L385`), `idle_coach.py` (`L36–38, L443`), `lane4_gui.py` (`L57, L637`) | **MISMATCH** | Only `intent_wall.py` disables keys on `401/403`; Gemini lists diverge on model order & timeouts (`4–25s`). |
| **`voice_module` API (`vp.mouth.*`, `vp.detached`)** | `voice_module.py` (`L463–720, L786`) | `jarvis.py` (`L465, L534, L657, L860, L874, L966`) | **MATCH** | `play_ui_chime`, `is_waiting_for_brain`, `speak_turn_answer`, `enqueue_sentence`, `speak_non_blocking`, `stop_immediately`, `detached` all exist with compatible signatures. |
| **All 8 `IntentWall` routes vs toolboxes & playbooks** | `intent_wall.py` (`L35`) | `jarvis.py` (`L412`), `idle_coach.py` (`L47`) | **MATCH** | All 8 routes (`chat, os, file, web, tracker, memory, schedule, gui`) map cleanly to toolboxes/playbooks. |

---

## 6. Dead / Duplicate / Unclear Files Inventory

*(Inventory only — nothing was deleted or moved.)*

| File / Folder | Lines | Category | Referenced by Active Code? | Safe to archive later? |
|---|---:|---|---|---|
| `brain_adapter.py` | 1,410 | Legacy Layer 3 brain | No (only `main.py`, `laptop_client.py`) | **Yes** |
| `hud_overlay.py` | 500 | Legacy Tk UDP HUD (merged into `jarvis_bar.py`) | No (only `laptop_client.py`) | **Yes** |
| `laptop_client.py` | 552 | Legacy desktop HTTP-style client | No | **Yes** |
| `main.py` | 293 | Legacy FastAPI `:8000` server (Android/Laptop) | No | **Yes** |
| `contracts.py` | 54 | Legacy Pydantic schemas for `:8000` server | No (only `main.py`, `brain_adapter.py`, `laptop_client.py`) | **Yes** |
| `sandbox_brain.py` | 1,130 | Legacy 3-lane runner (replaced by `jarvis.py`) | No (only stale comments & title string) | **Yes** |
| `skill_test.py` | 1,610 | Legacy hands module (merged into `skills.py`) | No (only `sandbox_brain.py`, `test_reflex.py`) | **Yes** |
| `voice_sandbox.py` | 1,147 | Legacy Voice V5 (`qwen2.5:7b`) | No | **Yes** |
| `test_phase1.py` | 51 | Legacy Android `:8000` test | No | **Yes** |
| `test_reflex.py` | 26 | Broken interactive test importing `skill_test.py` | No | **Yes** |
| `master_voiceprint.npz` / `_v2.npz` | — | Old voiceprints (`voice_module` uses `v4_neural`) | No | **Yes** |
| `sandbox_traces.db` | — | Old 81-row trace SQLite DB (Nov 2026) | No | **Yes** |
| `logs\telemetry_failures.jsonl` | 19 | Old `:8000` failure log (Oct–Nov 2026) | No | **Yes** |
| `instructions.md` / `schedules.json` | 4 / 1 | Legacy aux files (`ensure_aux_files()` creates if absent) | Created only; unread at runtime | **Keep empty or archive after removing from `ensure_aux_files()`** |
| `memory.json` / `workspace.md` | 27 / 390 | Hybrid active (`last_active_site` / `read_screen_text`) | Yes (`skills.py`) | **No (move to `D:\Jarvis_Files\` later)** |
| `file_ops_test.py` | 732 | **ACTIVE production file module** (misleading `"test"` name!) | **Yes** (`skills.py:L33–45`) | **NO — DO NOT ARCHIVE** |
| `brutal_stress_test.py` / `stress_test_spark.py` / `test_system_state.py` | 603 / 456 / 175 | Standalone benchmarks / unit tests | No | **Keep for testing** |
| `dbms_sandbox\stress_test_phase1..5.py`, `test_*.py` | — | Phase/upgrade tests (4 have stale assertions; leave `_test` DBs) | No | **Keep & fix assertions / temp dirs** |
| `dbms_sandbox\_phase*_identity_test` & `data\_phase*.sqlite3` | — | Leftover test outputs inside OneDrive | No | **Yes (safe to delete test outputs)** |
| `..\.venv-1\` | — | Unused duplicate Python 3.14 venv (`11.47 MB`) | No (`run_jarvis.bat` uses `.venv`) | **Yes** |
| `..\.vscode\settings.json` | 3 | Only `{"Codegeex.RepoIndex": true}` | IDE only | **Optional cleanup** |

*(Note: Out-of-scope Android client artifacts are limited to legacy `contracts.py`, `main.py`, and `test_phase1.py`; no separate `spell4` or `NOVA` project folder exists in this workspace.)*

---

## 7. Step-by-Step Fix Roadmap

### Batch 1 — Quick Wins (Biggest Daily Smoothness & Bug-Fix Jump)
1. **Fix `idle_coach.py` keys (`P0-1`)**: Change `"temporal"` -> `"session"` (L362, L413, L580) and `"ac_plugged"` -> `"charging"` (L585). Re-enables idle RSI & companion banter.
2. **Fix contracts & panic leaks (`P0-4`, `P0-6`)**: Add `"fullscreen"`, `"theater_mode"`, `"next_video"` to `WINDOW_LAYOUT_ACTIONS` (`skills.py:L265`), pass `active_window` in `jarvis.py:L1028`, and return early on `STOPPED` in Lane 3 (`jarvis.py:L796`).
3. **Fix learned phonetic routing & YouTube study searches (`P0-8`)**: Apply `learned_overrides["phonetic_fixes"]` in `normalize_spoken_goal()`, pass `light_phonetic_cleanup(user_in)` to `wall.submit()`, allow `how/what/solve` in explicit `_handle_yt_search()`, and strip LaTeX/URLs in `humanize_text_for_speech()`.
4. **Stop cloud & retry stalls (`P1-1`, `P1-2`)**: Set `reasoning_effort: "low"` for `gpt-oss` in `intent_wall.py`, drop `NOT_FOUND` from `ERROR_PREFIXES`, reorder Gemini models (`gemini-3.5-flash-lite` first, drop slow `gemini-4-hydrogen`), share `401/403` disable across `jarvis.py`/`idle_coach.py`/`lane4_gui.py`, and pass `chat_history` + wrap `LOCAL->CLOUD` fallback in `jarvis.py:L671`.
5. **Fix Lane 4 Optic Nerve right-sidebar trap & multi-line typing (`P0-3`, `P1-9`)**: Reject `zone == "R"` hits in `optic_nerve_locate()` (and `zone == "B"` decoy `"Queue"`), wait up to `2.2s` / check UIA label shift in `_wait_for_ui_change()`, change `\n` in `type_text()` to `Shift+Enter`, and set `max_steps=8` for Spotify queue flows.

### Batch 2 — Voice Quality, Standby Sync, Web Search, RAM & Security
6. **Fix voice barge-in, split commands & standby sync (`P0-2`, `P0-9`, `P1-7`)**: Disarm fast barge-in when `mouth.is_speaking` is False (or raise to `0.34+` / `250 ms`), raise `silence_blocks` from `7` (`350 ms`) to `12` (`600 ms`), always run `verify_speaker()` + `vad_filter=True` on barge-in, filter silence out of `calibrate_speaker_echo()`, stamp `last_speech_end_time` on `play_ui_chime()`, sync voice `"standby"` to `jarvis.py`, check background media/calls in `maybe_companion_nudge()`, speak yes/no confirmations, and guard reminders/banter with `not vp.mouth.is_speaking`.
7. **Trim RAM & background spawns (`P1-5`, `P1-4`)**: Raise `headroom` threshold in `jarvis.py:L255` to `total_chars > 7000`, lazy-import `cv2`/`numpy`/`mss` in `lane4_gui.py`, set `radio_sec=120.0` & `med_sec=4.0` in `jarvis.py:L438`, and add negative caching on `_cdp_get_tabs()`.
8. **Harden `skills.py` & `file_ops_test.py` (`P0-5`, `P1-3`)**: Protect `jarvis-server`, `.env`, and `.sqlite3` in `_check_safe_path()`; remove `shell=True` from URL browser launches; improve `fetch_live_web_snippets()` headers + DDG Instant Answer fallback + clear HTTP status reporting; optionally add `GMAIL_USER` + `GMAIL_APP_PASSWORD` to `.env` for silent SMTP.
9. **Fix `IdleMemoryExtractor` & shutdown (`P1-6`, `P1-8`)**: Handle scalar JSON safely (`return []`), fall back `"think": False` before popping, add `_extract_lock`, wait `4500 ms` + handle `Ctrl+C` in `jarvis_bar.py:run_with()`, and close `_LiveTee` log handle on exit.

### Batch 3 — Storage Hygiene, Polish & Test Cleanup
10. **Move `jarvis_core.db`, `memory.json`, `workspace.md`, and `loading_voice_cache/` out of OneDrive to `D:\Jarvis_Files\` (`P0-7`)** and rotate `live_telemetry.log` > `2 MB` + replace PowerShell `/dump` with `_set_clipboard_text()` (`P2-4`).
11. **Fix remaining DB & UX edge cases (`P2-1`..`P2-3`, `P2-5`)**: Dedupe `coach_pending.json`, track session-dismissed coach proposals, check multi-row `LIKE` ambiguity in `manage_sqlite_tracker()`, unify keyboard hooks & video hotkey focus (`P2-6`), clean up silent `except: pass` in daemon loops + update the 4 stale tests (`P2-7`), and archive dead files (`P3-2`).

---

## 8. Honest Limits & Not Checked (Open Questions)

- **CodeRabbit CLI not installed on `PATH`:** `Get-Command coderabbit` returned empty, so CodeRabbit CLI remote diff analysis did not run (also `.env` and uncommitted local files sit in the repo). The full codebase was audited directly using static inspection, AST contract analysis, read-only SQLite/log analysis, and safe module self-checks.
- **No live hardware/GUI/network/mic run performed (per read-only guardrails):** Did not run live voice mic capture, `Edge TTS` audio playback, live `DuckDuckGo` / `Groq` / `Gemini` / `Ollama` API inference, live `Brave` CDP launch with `--user-data-dir`, or live `Lane 4` clicks/typing on Spotify/YouTube/Gmail/Amazon.
- **Safe standalone checks executed and verified (`python -B`, exit `0` on all 9):**
  - `jarvis.py --check` (`Headroom=ON`)
  - `reflex_router.py`
  - `dbms_sandbox/intent_wall.py`
  - `idle_coach.py`
  - `lane4_gui.py --check`
  - `voice_module.py --check`
  - `jarvis_bar.py --check`
  - `skills.py`
  - `test_system_state.py`
  - Plus `py_compile` across all `40` `.py` files (`0` failures).
- **Not executed (side effects on files/Ollama/DBs):** `file_ops_test.py` `__main__` (creates/trashes `_detective_temp_note.txt`), `brutal_stress_test.py`, `stress_test_spark.py`, `test_reflex.py`, `test_phase1.py`, and `dbms_sandbox/stress_test_phase1..5.py` / `test_upgrades_*.py` (leave persistent `_test` DBs or call live Ollama).
- **Open Questions for Owner:**
  1. Do you want `CEREBRAS_API_KEY` replaced/removed in `.env` (currently invalid `HTTP 401`), and can you confirm whether `GROQ_API_KEY` has hit rate limits or why `llama-3.3-70b-versatile` fell through to `gpt-oss-20b`?
  2. Are you okay using a dedicated `--user-data-dir` (e.g., `D:\Jarvis_Files\BraveCDP`) when launching Brave for CDP automation, or do you prefer staying strictly on your main logged-in Brave profile with UIA + faster negative CDP caching?
  3. Should `jarvis_core.db` (`exams`/`syllabus`/`projects`/`action_log`) be moved to `D:\Jarvis_Files\dbms_sandbox\data\` alongside `jarvis_sandbox.sqlite3` to stop all OneDrive DB sync locks?
