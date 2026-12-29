# J.A.R.V.I.S. Fixes — Plain-English Before & After Report

## 1. Quick Summary

All audit fixes from [AUDIT_REPORT.md](file:///c:/Users/eduli/OneDrive/Desktop/jarvis/jarvis-server/AUDIT_REPORT.md) were applied in **3 ordered batches** while keeping the existing architecture completely intact (local-first Ollama + `Spark-X2.6-4B`, `NUM_CTX = 3584`, 4-lane routing, Intent Wall SQLite queue, separated toolboxes, capped playbooks, biometric voice module, tkinter HUD bar, and `run_jarvis.bat`).

- **Pre-edit code backup:** `D:\Jarvis_Files\code_backups\pre_audit_fix_20261228_141727\` (`40` `.py` files verified before any edits)
- **Files modified:** `16` active code files + `4` updated standalone DBMS test files (`20` files total; zero legacy files deleted, `.env` untouched, zero `__pycache__` clutter)
- **Batches completed:** Batch 1 (Core routing & daily workflows) -> Batch 2 (Voice, RAM, security, search, shutdown) -> Batch 3 (OneDrive storage move, database edge cases, logging & stale test updates)

### Final Verification Results

| Check / Suite | Result | Scope & Observed Output |
| :--- | :--- | :--- |
| `python -B -m py_compile` (all `.py`) | **PASS (40/40)** | Compiled all 22 root and 18 `dbms_sandbox` Python files cleanly |
| `jarvis.py --check` | **PASS** | Tool groups `['os', 'file', 'web', 'tracker', 'memory', 'schedule']`, `Headroom=ON` |
| `reflex_router.py` | **PASS** | Built-in Lane 1 reflex self-checks passed |
| `dbms_sandbox\intent_wall.py` | **PASS** | Router, schema migration, and HTTP 401 short-circuit check passed |
| `idle_coach.py` | **PASS** | Coach self-check passed (+1 vocab, +1 phonetic fix, 2 queued proposals) |
| `lane4_gui.py --check` | **PASS** | GUI filter, danger guard, and prompt checks passed |
| `voice_module.py --check` | **PASS** | Speech cleanup and emotion/style checks passed |
| `jarvis_bar.py --check` | **PASS** | HUD telemetry parser self-checks passed |
| `skills.py` | **PASS** | Unified skills check passed (Battery `79% Charging`, RAM `86%`) |
| `test_system_state.py` | **PASS** | Part A (7/7 suites) + Part B live Windows hardware check passed |
| `verify_batch1.py` (scratch assertions) | **PASS** | Verified P0-1, P0-3, P0-6, P0-8, P1-1, P1-2, P1-9 with mocks/temp DB |
| `verify_batch2.py` (scratch assertions) | **PASS** | Verified P0-2, P0-5, P0-9, P1-3, P1-4, P1-5, P1-6, P1-7 using lazy imports & mocks |
| `verify_batch3.py` (scratch assertions) | **PASS** | Verified P0-7, P2-1..P2-6 in temp dirs & mocked CDP/Win32 calls |
| `stress_test_phase2.py` | **PASS (6/6)** | Temp-dir isolated identity & memory governance tests passed |
| `stress_test_phase5.py` | **PASS (5/5)** | Temp-dir isolated restart survival, `/backup`, and switchboard drill passed |
| `test_upgrades_1_2.py` | **PASS (4/4)** | Temp-dir isolated memory tool & idle extractor tests passed |
| `test_intent_wall.py` | **PASS (5/5)** | Temp-dir isolated pause/resume, retry, crash recovery, and fallback tests passed |

---

## 2. Before & After (Easy Language)

### Voice & Barge-In

- **P0-2: Stop False Barge-Ins & Mid-Sentence Cutoffs**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\voice_module.py`
  - **Before (what went wrong):** Weak speaker similarity (`0.27`), a short `0.22s` post-start window, 3-frame (`150 ms`) barge-in triggers, and raw silent-frame echo calibration caused speakers or room noise to cut off JARVIS (`NeuralSim ~0.28–0.35`). Once triggered, the full spoken sentence skipped `verify_speaker()` and `vad_filter=True`, and short `350 ms` pauses clipped speech mid-thought.
  - **After (how it works now):** While speaking, barge-in now requires at least `0.34` speaker match, `0.06` clearance above speaker echo, `250 ms` (`5` frames across an `8`-frame clip), and a `0.30s` start guard. While executing a command silently, an even stricter `0.42` match across `400 ms` (`8` frames) is required, end-of-speech pause tolerance is `600 ms` (`12` frames), echo calibration keeps only voiced frames, and every full clip still passes `verify_speaker()` and `vad_filter=True`. Also lowers chime volume to `0.12` in whisper mode and stamps end-of-speech timing cleanly.
  - **Verified by:** `voice_module.py --check`, `verify_batch2.py` (unit checks on `check_barge_in_fast()` strict/normal thresholds and whisper `play_ui_chime()`).

- **P0-4: Clean Barge-In Abort & No Leaked `STOPPED` Messages**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`
  - **Before (what went wrong):** Pressing panic-stop (`Esc x2`) inside `gmail_compose` or interrupting a slow turn could let `STOPPED:` fall into TTS/history or let an older background step commit after the next turn cleared `TURN_CANCEL_EVENT`.
  - **After (how it works now):** Lane 3 now short-circuits any tool result starting with `STOPPED` or `SIMULATED_SKIPPED` before logging or speaking, and every turn captures a unique `ACTIVE_TURN_ID` sequence (`turn_seq`) so stale steps abort cleanly even across back-to-back turns.
  - **Verified by:** `jarvis.py --check`, code inspection of `ACTIVE_TURN_ID` & `_execute_wall_step`, and `py_compile`.

- **P0-8: JEE Study Terms, Spoken Math/URLs & YouTube Queries**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\reflex_router.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\voice_module.py`
  - **Before (what went wrong):** Bare words like `pdf` or `py` blocked in-tab YouTube searches, explicit `"search how to solve ... on youtube"` queries missed Lane 1, stray leading `"and open ..."` phrases weren't stripped, learned phonetic fixes didn't run inside `normalize_spoken_goal()` or before `wall.submit()`, and TTS read raw URLs or LaTeX (`\frac`, `$x^2$`) literally.
  - **After (how it works now):** Explicit `"on youtube"` study queries work immediately in 0.0s, only file extensions like `.pdf`/`.py` trigger file-search deferral, stray leading `and`/`also` before action verbs is trimmed without breaking questions, learned phonetic fixes run on both Lane 1 and Intent Wall inputs, Whisper's prompt includes core JEE Physics/Chemistry/Maths terms, and `humanize_text_for_speech()` strips URLs and converts basic LaTeX (`\frac`, `\sqrt`, `^2`, `^3`) into natural English.
  - **Verified by:** `reflex_router.py`, `voice_module.py --check`, and `verify_batch1.py`.

- **P0-9: Sync Voice `"Stand By"` & Speak Confirmations**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\voice_module.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`
  - **Before (what went wrong):** Saying `"stand by"` by voice paused Whisper's live session but didn't set `state["standby"] = True` in `jarvis.py` (so idle companion banter could still fire), and memory/coach/overwrite yes-or-no prompts and confirmations only printed silently in the console.
  - **After (how it works now):** `JarvisVoicePlugin` notifies `jarvis.py` via `on_standby_callback` when `"stand by"` / `"standby"` is spoken, and yes/no confirmation questions and outcomes are spoken smoothly over voice when voice mode is active.
  - **Verified by:** `jarvis.py --check`, `voice_module.py --check`, and `verify_batch2.py` (`on_standby_callback` signature check).

- **P1-7: Never Speak Over Active TTS + Fail Fast Offline**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\voice_module.py`
  - **Before (what went wrong):** Due reminders and idle banter could trigger while JARVIS was already speaking, and offline Edge TTS waited through 2 tries x `6s` (`12s`) without clearing `is_waiting_for_brain` on failure.
  - **After (how it works now):** Reminders, memory prompts, and idle nudges check `not vp.mouth.is_speaking` (and nudges also check `not vp.is_executing_command`), while Edge TTS fails fast in `3.5s` on a single attempt and resets `is_waiting_for_brain = False` on synthesis failure.
  - **Verified by:** `jarvis.py --check`, `voice_module.py --check`.

---

### YouTube & Lane 4

- **P0-3: Block Right-Sidebar & Queue Decoy Vision Clicks**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\lane4_gui.py`
  - **Before (what went wrong):** When UIA missed a target and Gemini Vision (`Optic Nerve`) ran, it could still return click coordinates inside the right-hand recommended/Up Next sidebar (Zone `R`) or Spotify's bottom-bar `Queue` toggle (Zone `B`).
  - **After (how it works now):** `optic_nerve_locate()` rejects Zone `R` coordinates unless sidebar/Up Next is requested, and rejects Zone `B` hits on `"queue"` goals unless opening/viewing/clearing the queue is requested.
  - **Verified by:** `lane4_gui.py --check` and `verify_batch1.py` (mocked Gemini Vision bounding boxes in Zone `R` and Zone `B`).

- **P0-6: Sync Video Actions & Ignore Live HUD/Telemetry Windows**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\skills.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`
  - **Before (what went wrong):** `"fullscreen"`, `"theater_mode"`, and `"next_video"` were omitted from `WINDOW_LAYOUT_ACTIONS` (and the tool schema enum), `jarvis.py`'s paused-job reflex check omitted `active_window`, and `_find_app_windows_from_snapshot()` excluded only `"sandbox_brain"` instead of `"JARVIS Live Telemetry"` / `"JARVIS HUD"`.
  - **After (how it works now):** All three video actions are registered in `WINDOW_LAYOUT_ACTIONS` and `OS_TOOLS`, `active_window` is passed on paused-job clearing, and JARVIS telemetry/HUD windows are ignored when matching app windows.
  - **Verified by:** `skills.py`, `jarvis.py --check`, and `verify_batch1.py`.

- **P1-9: Better UI Change Detection, Shift+Enter & 8-Step Lane 4 Cap**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\lane4_gui.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`
  - **Before (what went wrong):** `_wait_for_ui_change()` waited at most `1.4s` and ignored same-title React/SPA screen transitions, embedded `\n` in `type_text()` pressed `Enter` (accidentally sending multi-line chat drafts early), and Lane 4 stopped at 6 steps.
  - **After (how it works now):** Click waits default to `2.2s` and emit `[UI CHANGED]` when at least 3 new UIA labels appear, multi-line `\n` characters type `Shift+Enter`, and Lane 4 allows up to 8 steps (`max_steps=8`).
  - **Verified by:** `lane4_gui.py --check`, `jarvis.py --check`, and `verify_batch1.py`.

- **P2-6: Focus-Safe Video Player Controls (CDP First)**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\skills.py`
  - **Before (what went wrong):** Fullscreen, theater mode, and next video always sent blind `F`, `T`, or `Shift+N` keystrokes even if focus hadn't reached a browser/media window.
  - **After (how it works now):** `_exec_window_layout()` tries CDP click on YouTube's player button first when a CDP tab is available, and otherwise requires a confirmed active browser/media window handle before sending playback hotkeys (while leaving Lane 4's working `Esc x2` panic listener untouched).
  - **Verified by:** `skills.py` and `verify_batch3.py` (mocked CDP tab & missing-window guard).

---

### Speed & RAM

- **P1-1: Fast Cloud Model Order, Shared 401/403 Disable & History Context**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\idle_coach.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\intent_wall.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\lane4_gui.py`
  - **Before (what went wrong):** Bad/401 keys only cleared locally inside `IntentWall`, slow `gemini-4-hydrogen` sat in hot-path lists, `gpt-oss` spent extra tokens reasoning, single-model errors overwrote prior ones, cloud Gemini chat lacked recent conversation history, and cloud fallback inside `jarvis.py` wasn't exception-guarded.
  - **After (how it works now):** All four cloud callers share a thread-safe `DISABLED_CLOUD_PROVIDERS` session lock on HTTP 401/403, `gemini-3.5-flash-lite` comes first (`gemini-4-hydrogen` removed), `gpt-oss` uses `reasoning_effort="low"`, timeouts cap at `5–8s`, per-model errors are joined cleanly, `call_cloud_gemini_text()` receives `chat_history[-6:]`, and both fallback paths inside `jarvis.py` catch errors safely.
  - **Verified by:** `dbms_sandbox\intent_wall.py`, `idle_coach.py`, `lane4_gui.py --check`, `jarvis.py --check`, and `verify_batch1.py`.

- **P1-2: Never Retry `"NOT_FOUND"` in Intent Wall**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\intent_wall.py`
  - **Before (what went wrong):** Because `"NOT_FOUND"` was inside `ERROR_PREFIXES`, an empty web/memory search caused Intent Wall to wait and retry the exact same failing step a second time.
  - **After (how it works now):** `"NOT_FOUND"` is removed from `ERROR_PREFIXES`, so Lane 3 receives it immediately and handles or reports it honestly without duplicate retries.
  - **Verified by:** `dbms_sandbox\intent_wall.py` and `verify_batch1.py`.

- **P1-3: Stronger DuckDuckGo Web Search & JSON Fallback**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\skills.py`
  - **Before (what went wrong):** Minimal headers and a strict `</a>`-only regex caused DuckDuckGo HTML scraping to fail silently with `"NOT_FOUND: No live web snippets returned."`.
  - **After (how it works now):** Uses browser-like headers, matches broader `<div/span/a class="result__snippet">` tags, falls back to DuckDuckGo's Instant Answer JSON endpoint, and reports non-200 HTTP status clearly when nothing returns.
  - **Verified by:** `skills.py` and `verify_batch2.py` (mocked HTTP 202 HTML -> JSON Instant Answer fallback).

- **P1-4: 10s CDP Negative Cache & Lighter Background Polling**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\skills.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\system_state.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`
  - **Before (what went wrong):** When Chrome/Brave didn't expose port 9222, `_cdp_get_tabs()` and `_cdp_tabs_if_available()` kept hitting localhost TCP timeout every scan, UIA rescanned browser tabs every 2s even when unchanged, and radio PowerShell checks ran every 30s.
  - **After (how it works now):** Failed CDP probes cache offline for `10s` (reset immediately when JARVIS launches a browser), unchanged browser windows skip redundant UIA tab walks for `12s`, and `jarvis.py` runs `SystemAwarenessDaemon` at `med_sec=4.0` and `radio_sec=120.0`.
  - **Verified by:** `test_system_state.py`, `skills.py`, `jarvis.py --check`, and `verify_batch2.py` (verified second offline `_cdp_get_tabs()` makes 0 network calls).

- **P1-5: Lazy-Load Heavy Libraries & Raise Headroom Threshold**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\lane4_gui.py`
  - **Before (what went wrong):** Startup eagerly imported `headroom` (~45 MB), `cv2`, `numpy`, and `mss`, and Headroom compressed short 600+ char tool outputs unnecessarily.
  - **After (how it works now):** `cv2`, `numpy`, and `mss` import only inside OCR/Optic Nerve calls, `headroom` uses fast `importlib.util.find_spec()` detection at boot and loads/compresses only when conversation size exceeds `7000` characters.
  - **Verified by:** `lane4_gui.py --check`, `jarvis.py --check`, and `verify_batch2.py` (clean subprocess confirmed `'cv2'`, `'mss'`, `'headroom'` absent from `sys.modules` on import).

---

### Idle Coach & Banter

- **P0-1: Read Live `session` & `charging` Telemetry Keys**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\idle_coach.py`
  - **Before (what went wrong):** `idle_coach.py` looked for `"temporal"` and `"ac_plugged"` while `system_state.py` publishes `"session"` and `"charging"`, leaving `idle_seconds` stuck at `0` so idle coach learning and companion banter never triggered automatically.
  - **After (how it works now):** Reads `snapshot["session"]` (falling back to `"temporal"`) and `health["charging"]` (falling back to `"ac_plugged"`), plus `maybe_companion_nudge()` now checks ALL open windows and browser tabs for media/calls (YouTube, Spotify, Netflix, Prime Video, Hotstar, VLC, Zoom, Meet, Teams, Discord, Twitch, WhatsApp Call) so banter stays quiet during playback or meetings.
  - **Verified by:** `idle_coach.py`, `verify_batch1.py`, and `verify_batch2.py`.

- **P1-6: Safer Background Memory Extractor**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\evidence_and_extractor.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`
  - **Before (what went wrong):** Scalar/non-list LLM output raised `ValueError` and tripped the extractor circuit-breaker, `"think": "none"` ran first without trying `False`, concurrent extractions lacked a lock, the heavy-app blocklist checked only `blender.exe`, and chat/error turns didn't always stamp `mark_user_active()`.
  - **After (how it works now):** Non-list JSON safely returns `[]`, Ollama tries `"think": False` first, `self._extract_lock` serializes extraction passes, the heavy-app blocklist includes OBS, Premiere, Resolve, After Effects, Unreal, and Android Studio, and `jarvis.py` marks the user active at every turn `finally:`.
  - **Verified by:** `test_upgrades_1_2.py`, `stress_test_phase5.py`, `verify_batch2.py`, and `jarvis.py --check`.

- **P2-2: Deduplicate Coach Queue & Suppress Ignored Prompts per Session**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\idle_coach.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`
  - **Before (what went wrong):** Coach runs could queue duplicate shortcut/playbook entries, and ignoring a queued prompt caused JARVIS to ask the exact same question on every subsequent turn.
  - **After (how it works now):** `_queue_proposals()` skips duplicates already in `coach_pending.json`, and ignoring a proposal calls `mark_session_deferred()` so it won't re-prompt for the rest of that session.
  - **Verified by:** `idle_coach.py`, `verify_batch3.py`.

---

### Safety & Reliability

- **P0-5: Protect Code/DB/.env Paths, PowerShell Cmdlets & Browser URL Launches**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\file_ops_test.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\skills.py`
  - **Before (what went wrong):** File tools didn't explicitly block modifying `jarvis-server\`, `.py`, `.bat`, `.env`, or live `.sqlite3` files, `DANGEROUS_CMD_PATTERN` missed common PowerShell aliases/cmdlets like `ri`, `Stop-Process`, `iex`, `Set-Content`, and URL launches used `subprocess.Popen(f'start "" ...', shell=True)`.
  - **After (how it works now):** `_check_safe_path()` blocks destructive writes/moves/trashes against the code folder, `.env`, `.py`, `.bat`, `.sqlite3`, and `.db` files; `DANGEROUS_CMD_PATTERN` catches PowerShell destructive aliases/cmdlets and registry/service/user changes; and `_launch_browser_url()` rejects non-HTTP(S) URLs or shell characters (`&|;`><\r\n"`), resolves actual browser `.exe` paths via PATH + Windows Registry `App Paths` + Program Files/LOCALAPPDATA, and launches directly with `shell=False` (falling back to `os.startfile` only on validated HTTP(S) URLs if no `.exe` is found).
  - **Verified by:** `skills.py` and `verify_batch2.py` (tested `file_ops_test._check_safe_path`, `DANGEROUS_CMD_PATTERN`, `_validate_http_url`, and mocked `_launch_browser_url`).

- **P2-1: Memory Content Fallback, Expiry Validation, Disputed Conflicts & Atomic Review**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\jarvis_memory_hub.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\memory_manager.py`
  - **Before (what went wrong):** `execute_memory_tool("remember_fact")` read only `"fact"` (ignoring `"content"`), malformed `expires_at` strings weren't rejected, conflict SQL skipped already-`'disputed'` rows, and `resolve_review()` committed across separate SQLite transactions.
  - **After (how it works now):** Accepts both `fact` and `content`, validates ISO-8601 `expires_at` timestamps, includes `'disputed'` in key conflict lookups, and performs approve/dismiss + supersede/restore atomically inside a single SQLite transaction.
  - **Verified by:** `stress_test_phase2.py`, `stress_test_phase5.py`, `test_upgrades_1_2.py`, and `verify_batch3.py`.

- **P2-3: SQL Retrieval, Stemming, Scheduler Validation & Safe SQLite Backups**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\retrieval_engine.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\scheduler_engine.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\db_engine.py`
  - **Before (what went wrong):** Empty `statuses=()` generated invalid `IN ()` SQL, `_rank_candidates()` dropped FTS5 Porter-stemmed hits when exact query tokens weren't literal substrings, scheduler didn't reject `NaN`/`Inf` or unsupported `schedule_type`, `cancel_schedule` only scanned 30 items, `verify_integrity()` created 0-byte DB files if a path didn't exist, and `create_backup()` could leave partial files on failure.
  - **After (how it works now):** Empty `statuses` returns `1 = 0` safely, FTS5 matches keep Porter-stemmed hits instead of dropping them cleanly, `compute_next_run()` enforces finite `in_minutes` (`math.isfinite`) and `"once"`/`"daily"` types, `cancel_schedule` queries up to 500 active reminders, `verify_integrity()` returns `missing_file` without touching disk if missing, and `create_backup()` cleans up handles and partial files on exception.
  - **Verified by:** `stress_test_phase5.py`, `verify_batch3.py`.

- **P2-5: Ask When Multiple Tracker Rows Match**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\skills.py`
  - **Before (what went wrong):** Completing or updating an exam, chapter, or task with a broad keyword could silently modify an unintended row or bulk-update multiple exams at once.
  - **After (how it works now):** `manage_sqlite_tracker()` narrows by subject/project or exact title first and returns `MULTIPLE_MATCHES:` (or `NOT_FOUND:` on exams) instead of guessing when more than one row matches.
  - **Verified by:** `skills.py` and `verify_batch3.py`.

- **P2-7: Throttled Background Warning Logs & Updated 4 Stale Tests**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\system_state.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\scheduler_engine.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\evidence_and_extractor.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\stress_test_phase2.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\stress_test_phase5.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\test_upgrades_1_2.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\dbms_sandbox\test_intent_wall.py`
  - **Before (what went wrong):** Background loops (`_LiveTee`, `awareness`, `scheduler`, `extractor`) swallowed exceptions silently, and 4 legacy test files wrote DBs directly into `D:\Jarvis_Files` or asserted outdated strings/thresholds (`0.78`, `fast_path`, `"taking more than expected"`).
  - **After (how it works now):** Critical daemon/IO loops print a throttled 60-second warning on exceptions (leaving intentional Win32/COM cleanup blocks quiet), and all 4 tests now run in self-cleaning `tempfile.mkdtemp()` directories aligned with current module contracts.
  - **Verified by:** `py_compile` + `stress_test_phase2.py` (6/6), `stress_test_phase5.py` (5/5), `test_upgrades_1_2.py` (4/4), and `test_intent_wall.py` (5/5).

---

### Storage & Shutdown

- **P0-7: Move Mutable Runtime Files & Voice Cache Off OneDrive**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\skills.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\voice_module.py`
  - **Before (what went wrong):** `jarvis_core.db`, `memory.json`, `schedules.json`, `workspace.md`, `pending_confirmation.json`, and `loading_voice_cache\` lived inside OneDrive (`jarvis-server\`), risking sync lock errors (`SQLite database is locked`) and OneDrive CPU/disk churn.
  - **After (how it works now):** When `D:\Jarvis_Files` exists, mutable runtime files route to `D:\Jarvis_Files\runtime\` and TTS cache routes to `D:\Jarvis_Files\runtime\voice_cache\`. Existing files are copied once if missing at the destination, keeping old copies in `jarvis-server\` untouched as backup. (`skills.py` check already seeded `jarvis_core.db`, `memory.json`, `schedules.json`, `workspace.md` into `D:\Jarvis_Files\runtime\`.)
  - **Verified by:** `verify_batch3.py` and observed `D:\Jarvis_Files\runtime\` directory listing.

- **P1-8: Graceful HUD Bar Quit, Ctrl+C Cleanup & Telemetry File Handle Close**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis_bar.py`, `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`
  - **Before (what went wrong):** Clicking quit in the tkinter bar destroyed the window in `1.5s` (before `hub.shutdown()` could finish), `_destroy_now()` detached `_LiveTee`, `Ctrl+C` in `run_with()` exited abruptly, and `_LIVE_LOG_FH` remained unclosed.
  - **After (how it works now):** `_on_quit()` gives the worker `4500 ms` to shut down cleanly, `_destroy_now()` preserves outer `_LiveTee` logging until `jarvis.py` closes `_LIVE_LOG_FH` in `finally:`, and `run_with()` catches `KeyboardInterrupt` cleanly.
  - **Verified by:** `jarvis_bar.py --check`, `jarvis.py --check`.

- **P2-4: Auto-Rotate `live_telemetry.log` & Native `/dump` Clipboard Copy**
  - **Files Changed:** `c:\Users\eduli\OneDrive\Desktop\jarvis\jarvis-server\jarvis.py`
  - **Before (what went wrong):** `live_telemetry.log` grew forever without rotation, and `/dump` spawned a slow PowerShell process with string interpolation to copy lines to the clipboard.
  - **After (how it works now):** Startup rotates `live_telemetry.log` to `live_telemetry.log.1` when larger than `2 MB`, and `/dump` reads the last 80 lines directly in Python and copies them with `skills._set_clipboard_text()`.
  - **Verified by:** `jarvis.py --check`, `verify_batch3.py` (tested >2 MB rotation in a temp directory).

---

## 3. Manual 1-Minute Steps Left for the Owner

1. **Fix or remove `CEREBRAS_API_KEY` in `.env`:** Earlier telemetry saw Cerebras returning `HTTP 401` ("Wrong API Key"). Although session auto-disable now limits that to one fast failure per launch, removing or updating `CEREBRAS_API_KEY` in `.env` saves even that first 401 round-trip.
2. **(Optional) Enable instant background Gmail sending:** Adding `GMAIL_USER` and `GMAIL_APP_PASSWORD` to `.env` lets `gmail_compose` send silently via SMTP in ~1 second instead of opening Chrome/Brave compose tabs.
3. **(Optional) Archive dead/legacy files later:** Legacy leftovers flagged in [AUDIT_REPORT.md](file:///c:/Users/eduli/OneDrive/Desktop/jarvis/jarvis-server/AUDIT_REPORT.md) (`skill_test.py`, `brain_adapter.py`, `sandbox_brain.py`, etc. — note `file_ops_test.py` MUST stay because `skills.py` imports it) were intentionally left untouched and can be moved to `archive/` whenever you wish.

---

## 4. Live Smoke Test Checklist

Close VS Code, launch `run_jarvis.bat`, and run these 6 everyday checks via voice or the floating bar:

1. **Instant YouTube Study Search (Lane 1):** Say `"Jarvis, search oscillation and wave on YouTube"` -> verify Brave opens/switches to YouTube immediately (`<0.1s` after STT) and plays a crisp HUD chime without reading the URL aloud.
2. **Video Playback & Window Distinction (Lane 1):** Say `"Maximize the video playing"` (should toggle YouTube player fullscreen, not resize the browser window) and `"Play the previous video"` (browser navigates back cleanly).
3. **Silent Web Search & Spoken Math (Lane 2/3):** Ask `"What is Lenz's law?"` or `"What is the current AQI in Kolkata?"` -> verify natural spoken English with no `$` or `\frac` artifacts and no bogus retries if offline.
4. **Companion & Whisper Behavior (Voice):** Wait at idle or run `/banter`, then say `"Stand by"` -> verify JARVIS pauses proactive banter; also confirm normal speaking doesn't cut JARVIS off mid-sentence.
5. **Safe File / Email Check (Security):** Ask `"Check my files on D drive"` or test a safe command confirmation prompt -> verify it stays inside `D:\Jarvis_Files`, refuses deleting `.py`/`.env`/`.sqlite3`, and speaks yes/no confirmation questions clearly.
6. **Telemetry Snapshot (`/dump`):** Type `/dump` in the bar or console -> verify last 80 lines copy instantaneously to your clipboard (`Ctrl+V` works anywhere) without spawning PowerShell, then type `/quit` to confirm clean shutdown.

---

## 5. Anything Skipped or Remaining Risks

- **No live hardware, mic/speaker, GUI, or network mutations executed:** Biometric barge-in tuning (`0.34` / `250 ms` / `600 ms`), live Edge TTS cloud audio over Wi-Fi, real UIA/Optic Nerve clicks on Brave/Spotify/Gmail, WinRT Bluetooth/Wi-Fi toggles, and real tkinter `/quit` timing could only be unit-verified with mocks or syntax checks; real-world confirmation requires the 6-step smoke test above.
- **Chromium 136+ CDP limitation unchanged:** Default-profile Brave/Chrome (`v159+`) ignores `--remote-debugging-port=9222`, so CDP features still depend on launching with a separate `--user-data-dir` or gracefully using the UIA fallback (which was sped up with the 10s negative cache).
- **`.env` & legacy cleanup intentionally skipped:** `.env` values were never read, printed, or edited, and dead legacy files were left on disk per safety rules.
- **Laptop baseline RAM remains tight (~86% measured with VS Code closed during tests):** Closing VS Code (`run_jarvis.bat`) plus lazy-loading `cv2`/`mss`/`headroom` frees headroom, but running heavy GPU/IDE apps alongside Spark 4B + Whisper can still push 15.7 GB RAM close to limit.
