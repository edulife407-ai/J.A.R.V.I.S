# J.A.R.V.I.S. Speed & Smoothness Upgrades (`CHANGES_REPORT_3.md`)

**Backup created before edits:** `D:\Jarvis_Files\code_backups\pre_speed_fix_20261229_1512SS` (22 root `.py` files and 18 `dbms_sandbox\*.py` files verified on disk).  
**Architecture preserved:** Local-first Ollama + `Spark-X2.6-4B` (`NUM_CTX = 3584`, `keep_alive = -1`), 4 lanes, `IntentWall` SQLite queue, 10-tool `OS_TOOLS` separation, capped playbooks + `idle_coach.py`, Groq Whisper STT + lazy local fallback, floating tkinter bar, and `run_jarvis.bat`.

---

## 1. Before vs. After (Everyday Impact)

| Area | Before | After | Files Involved |
| :--- | :--- | :--- | :--- |
| **Casual Voice Lead-Ins & Stutters** | Phrases like *"That's alright, can you please open YouTube from Brave for me?"* or Whisper stutters like *"Lest close the other tab, other tab, except this one"* missed instant matching and went to slower AI planning. `"Eduniti"` tuning was checked alongside `voice_vocab.txt`. | Lead-in filler (*"that's alright"*, *"all right"*, *"alright"*, *"okay so"*, *"let's"*, *"lest"*, *"now"*) and duplicate comma stutters are stripped up front so commands match instantly (`< 50 ms` across the full test suite). `"Eduniti"` was already present in `INDIAN_ACCENT_PROMPT` (`voice_module.py`) and kept intact. | `reflex_router.py`, `voice_module.py` (verified) |
| **YouTube & Browser Voice Shortcuts** | Speed changes, seeking/restarting, captions, reopening closed tabs, zooming, and picking the Nth video (*"tap on the first video and start it from the beginning"*) fell back to slow multi-step AI + screen clicking. Multi-word `"and"` split the video pick into two steps. | Active-window buckets handle browser controls (`reopen_tab`, `zoom_in`, `zoom_out`, `zoom_reset`) and YouTube controls (`set_speed`, `speed_up`, `speed_down`, `restart`, `seek`, `captions`, `play_nth_video`) locally at instant reflex speed. A question guard keeps real questions like *"what is 2x speed in physics?"* routed to chat. | `reflex_router.py` |
| **YouTube Fullscreen & Direct Browser Control** | Chrome/Brave DevTools (CDP) calls ran without a user-gesture flag, so fullscreen and certain player actions failed on first try or fell back to `~17-20s` screen-clicking loops. | `_cdp_eval_js(..., user_gesture=True)` sends `userGesture: true` to Brave/Chrome so fullscreen and YouTube player actions execute directly in milliseconds inside `window_layout` / `browser_tab_control` (keeping `OS_TOOLS` at 10 tools). Clicking the Nth video explicitly excludes the right-hand recommended sidebar, falls back to Lane 4 GUI if CDP is offline, and uses confirmed hotkeys (`f`, `t`, `c`, `Ctrl+Shift+T`, `Ctrl++`, `Ctrl+-`, `Ctrl+0`) when needed. | `skills.py` |
| **First-Turn Freeze & Double LLM Wait** | On startup, the first spoken request waited for Ollama to load Spark into GPU memory. After simple tool actions (like opening a tab or setting video speed), Lane 3 made an unnecessary second Spark call just to rephrase *"Done"* before playing a chime. | After detecting the local Spark model, `jarvis.py` launches a non-blocking background warmup ping (`num_ctx = 3584`, `keep_alive = -1`, `num_predict = 1`, 25s timeout) so Spark pre-loads without stalling startup. In Lane 3, `_should_early_exit_lane3()` skips the extra Spark turn whenever all executed batch tools are silent single-step actions with no error, pause, or skip. | `jarvis.py` |
| **Lane 4 Screen-Clicking Speed & Stopping Cleanly** | When screen automation (Lane 4) was genuinely needed, every click decision waited on local Spark, polled slowly after clicks, and on single-target clicks could trigger a bonus `Optic Nerve` Vision step even after the page had already changed. | `_ask_spark_gui()` tries Groq (`llama-3.3-70b-versatile`, `4.5s` timeout, JSON mode) first for fast decisions and logs which engine decided (`groq` vs `spark`). On HTTP `429`, it engages a 15-minute cooldown and falls back to local Spark immediately; on HTTP `401`/`403`, it disables Groq for the session via `mark_cloud_provider_disabled` and falls back to Spark. Click wait polling is tightened to `0.12s`, and single-target goals block unnecessary follow-up `vision` calls once `[PAGE CHANGED]` confirms navigation succeeded. | `lane4_gui.py` |

---

## 2. Verification Results (Run After Final Edit)

All checks below ran cleanly after the final edit with `python -B` (zero `.pyc` clutter, zero temp files added inside `jarvis-server\`, and no `.env` values modified or printed):

| Check / Test Command | Result | Key Observed Output |
| :--- | :--- | :--- |
| `python -B -m py_compile reflex_router.py skills.py lane4_gui.py jarvis.py voice_module.py` | PASS | Compiled all 5 modules cleanly |
| `python -B jarvis.py --check` | PASS | `ToolGroups=['os', 'file', 'web', 'tracker', 'memory', 'schedule'] \| Headroom=ON` |
| `python -B reflex_router.py` | PASS | Built-in reflex self-check passed |
| `python -B dbms_sandbox\intent_wall.py` | PASS | Router, migration & 401 short-circuit self-check passed |
| `python -B idle_coach.py` | PASS | Coach self-check passed (`+1 Whisper vocab`, `+1 phonetic fix`, `2` queued proposals) |
| `python -B lane4_gui.py --check` | PASS | Lane 4 GUI self-check passed |
| `python -B voice_module.py --check` | PASS | Biometric voice module self-check passed |
| `python -B jarvis_bar.py --check` | PASS | Floating companion bar self-check passed |
| `python -B skills.py` | PASS | Skills self-check passed (`RAM: 81%`, `CDP: ONLINE (9222)`) |
| `python -B test_system_state.py` | PASS | Deterministic `7/7` suites + live hardware check passed |
| `python -B dbms_sandbox\test_intent_wall.py` | PASS | `5/5` IntentWall queue/recovery/fallback tests passed |
| Offline speed & regression suites (`verify_speed_upgrades.py`, `verify_smooth_fixes.py`, `verify_batch1.py`, `verify_batch2.py`, `verify_batch3.py`) | PASS | All offline mocked tests passed (`ALL_SPEED_UPGRADE_TESTS_OK`, `ALL_SMOOTH_FIX_TESTS_OK`, `BATCH_1_ASSERTS_OK`, `BATCH_2_ASSERTS_OK`, `BATCH_3_ASSERTS_OK`) |

*(Note: All `verify_*.py` scripts were kept outside the repository in the session scratch folder so `jarvis-server\` stays clean.)*

---

## 3. Honest Limits (What Was Not Run Live)

- **Mocked cloud, browser WebSocket, and screen actions:** Groq (`429` cooldown / `401` session-disable), CDP `userGesture: true` WebSocket payloads, Ollama warmup HTTP requests, and Lane 4 single-target `[PAGE CHANGED]` step sequences were verified offline with Python mocks rather than burning live cloud credits or moving the live mouse cursor on YouTube.
- **Unedited runtime tests remaining:** End-to-end spoken timing with a live microphone, real YouTube DOM selectors on live pages, and real cold-start Ollama VRAM timing should be confirmed during a normal `run_jarvis.bat` session with VS Code closed.
