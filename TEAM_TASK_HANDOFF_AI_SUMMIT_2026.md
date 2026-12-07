# dopaPal (Anchor) — AOU AI Summit 2026 Hackathon Task Handoff (5-Person Split)

> **Urgent Timeline & Branch Alert (As of Dec 7, 2026):**
> 1. **Application & Screening Deadline is Dec 10, 2026 (3 days away)** via [arabou.edu.kw/AI-summit-2026/hackathon.html](https://www.arabou.edu.kw/AI-summit-2026/hackathon.html). Registration requires a **live working Demo Link**, a **<= 5-minute working demo video**, a **Project Proposal**, and a **Faculty Endorsement Letter**—all submitted together.
> 2. **Git Divergence & Regressions:** Commit `cd7960a` (`features` prior head) had Notion & Jira OAuth/sync, sub-block `PATCH/undo`, and expanded `README.md` Future Plans (while local dev also had an uncommitted stray `ikm` token in `server/app/main.py`). Commit `3efde9f` (*"Merge Omar's final system into features"*) added synthesized `AudioLab` (`MixSlot.jsx`, `audioEngine.js`), `ThemeContext`, Bubble `mood`/`task`/`reward`/`empty` views, and Google env-var fallback—**but accidentally dropped Notion & Jira wiring, sub-block edit/undo endpoints, and `README.md` Future Plans**, and left a `setTab('audio-lab')` `ReferenceError` in `Bubble.jsx`.

---

## 1. Hackathon Qualification & Winning Strategy

### Official Requirements ([AI Summit 2026 Hackathon](https://www.arabou.edu.kw/AI-summit-2026/hackathon.html))
- **Primary Track:** **Track 2 — Agentic AI & Autonomous Intelligent Systems** (*autonomous decision-making, reasoning, planning, tool utilization, and collaboration to solve complex real-world problems*).
- **Key Milestones:**
  - **Dec 10, 2026 — Qualification Gate:** Submit working **Demo Link**, **Demo Video (<= 5 min)** showing live functionality, **Project Proposal** (form template), **Faculty Endorsement Letter** (3–5 members, >= 2 currently enrolled students from the applying university, 1 PhD/TA mentor, signed by Dean or delegate; no stamp required), and optional **GitHub Link**.
  - **Dec 18, 2026:** Qualified teams announced.
  - **Dec 28–29, 2026 — Final Stage (Triumph Luxury Hotel, Cairo):** Present the **final completed version** of the project.
- **Target Special Awards ($800 each alongside $1,200 / $1,000 / $800 Track Prizes):**
  - **Best Social Impact Project ($800):** Neurodivergent / ADHD cognitive accessibility and burnout protection.
  - **Best Arabic AI Solution ($800):** Making Arabic + RTL work natively across **both UI and AI/Whisper voice/NLP** (currently `/bubble/summary` is hardcoded Arabic mock and `speech_to_text.py` is hardcoded `en-US`).
  - **Best Generative AI Solution ($800) & Best Innovation Award ($800):** Autonomous Agent Mode + Ask Mode RAG + Interest-Based PINCH engine.

### Judging Criteria Alignment (100% Total)

| Criterion | Weight | What Exists in Codebase Today | What Must Be Shipped to Score High | Primary Owners |
|---|---:|---|---|---|
| **AI Methodology** | **20%** | 67/67 deterministic AI unit tests pass; `NvidiaClient` (`nemotron-3-super-120b`); `SegmentationEngine`; `chat.py` regex task creation is **broken** (`source_type="assistant"` error); `speech_to_text.py` blocks async routes with `en-US` Google Web Speech; no tool-calling, RAG, memory, or calibration | **Dec 10:** Fix chat auto-ingest & `NvidiaClient`, add true tool-calling Agent Mode, async multilingual Whisper STT (EN + AR), localized `/bubble/summary`, fix `service.py`/`pinch.py`/`segmentation.py` bugs.<br>**Dec 28:** Ask Mode RAG, Continuous Memory Engine, Adaptive Calibration, AI Evals | **Omar (AI)** & **Momen (AI)** |
| **Technical Excellence** | **20%** | FastAPI + Postgres/Redis Docker setup, Alembic folder empty, `enhanced_notification.py` coroutine crash, `main.js` `ReferenceError`, `3efde9f` dropped Notion/Jira/undo, **0** backend API or client tests | **Dec 10:** Fix startup & notification crashes, reconcile `3efde9f` + `cd7960a`, deploy hosted backend + web Demo Link.<br>**Dec 28:** Alembic migrations, multi-user JWT auth, Fernet token crypto, Redis locks/reconnects, full backend/client/E2E test suites | **Mostafa** & **Helmy** |
| **Innovation** | **20%** | PINCH framework, complexity chunking, Fog-of-War segmentation (`segmentation.py`), Audio Lab synth (`3efde9f`) | **Dec 10:** Wire Fog-of-War & Focus Mode end-to-end; fix missed-block reflow.<br>**Dec 28:** Continuous PINCH energy dial, Ambient Candidate Confirmation Chips, OS-level Dopamine Shield | **Omar (AI)**, **Kareem**, **Helmy** |
| **Real-world Impact** | **15%** | Failure-neutral framing in docs; Bubble `mood`/`task`/`reward`/`empty` views added in `3efde9f`; Dashboard tasks/shop | **Dec 10:** Real Mood/Pulse logging (`POST /state/log`), live missed-block reflow, working ADHD daily loop.<br>**Dec 28:** Full Onboarding, Passive Sync staging pool, Canvas LMS, offline SQLite | **Kareem**, **Mostafa**, **Helmy** |
| **Scalability** | **10%** | Hardcoded `user_id=1`, in-memory `focus_mode` & `_oauth_states`, `create_all()`, no pagination | **Dec 10:** Stable Postgres + Redis deployment.<br>**Dec 28:** JWT + WS auth, Alembic, Redis-backed focus/OAuth state, worker locks, pagination | **Mostafa** & **Helmy** |
| **User Experience** | **10%** | Bubble + Dashboard + `AudioLab` (`3efde9f`), 11-language RTL dictionary; broken `setTab`, missing `bubble.captureSub`, `localStorage` mocks, `postcss: null` | **Dec 10:** Deployed clean web + Electron demo, zero broken buttons/crashes, working Web Audio Lab, clean EN/AR UI.<br>**Dec 28:** Animated Aware Bubble expressions, AudioWorklet soundscape, pacing slider, full 11-lang i18n | **Kareem** & **Helmy** |
| **Presentation** | **5%** | `README.md` (truncated in `3efde9f`), `Anchor_Product_Vision_and_UX_Documentation.md` | **Dec 10:** Live Demo Link + <= 5-min working video + Proposal + Faculty Letter.<br>**Dec 28:** Final Cairo live pitch & live fallback safety | **All 5 Owners** |

---

## 2. Cross-Team Ownership & Interface Contracts

To eliminate merge conflicts across the two phases, each person owns distinct folders and respects four locked contracts:

| Owner | Side | Owned Directories / Files |
|---|---|---|
| **Mostafa** | Non-AI Backend & Infra | `server/app/core/`, `server/app/models/`, `server/migrations/`, `server/app/api/v1/{users,state,rewards,tasks}.py`, `server/app/services/{task,state,reward,focus_mode,websocket_manager}.py`, `server/Dockerfile`, `docker-compose.yml` |
| **Kareem** | Non-AI Frontend UI/UX | `client/src/renderer/`, `client/vite.config.js`, `client/index.html`, `client/src/renderer/assets/sounds/` |
| **Helmy** | Non-AI OS Shell & Integrations | `client/src/main/`, `server/app/api/v1/{auth_*,sync,integrations}.py`, `server/app/services/{google,notion,jira,canvas,integration,enhanced_notification}.py` |
| **Omar** | **AI Core & Calibration** | `server/app/services/ai/{schemas,service,chunking,pinch,segmentation}.py`, `server/app/services/ai/parsers/`, `client/src/main/ai.js`, `server/app/tests/services/ai/` |
| **Momen** | **AI Companion, STT & RAG** | `server/app/api/v1/chat.py`, `server/app/services/ai/{ingestion,llm/nvidia_client}.py`, `server/app/services/speech_to_text.py`, `GET /bubble/summary`, new `rag/` / `memory/` / `evals/` |

**Locked Contracts:**
1. **Auth & Identity (`Mostafa` -> `Kareem`/`Helmy`):** Support seamless Demo/Guest session for the Dec 10 public Demo Link, then enforce `Authorization: Bearer <JWT>` and WS `?token=<JWT>` across all routes for Dec 28.
2. **AI Contracts (`Omar` + `Momen` -> `Mostafa`/`Helmy`):** Add `assistant`, `notion`, `jira`, `canvas` to `SourceType`; add `difficulty` to `ParsedTask`; unify `SubBlockPlan` to `15–45m` complexity-aware blocks.
3. **Ambient Staging (`Helmy` + `Momen` -> `Kareem`):** Passive/low-confidence sync items stage in `ambient_candidates` for 1-tap confirmation chips rather than flooding `tasks`.
4. **Telemetry & WS (`Kareem`/`Helmy` -> `Mostafa` -> `Omar`):** Send `actual_seconds` on block completion and `reason` on skip; broadcast user-scoped WS events over Redis.

---

## 3. Separated Individual Task Handoffs

### Person 1: Mostafa — Backend Core, Auth, Database, Economy & Hosting

**Owns:** Backend stability, hosted Demo API, data model, missed-block reflow, Focus Mode & Rewards backend, multi-user scalability (**Technical Excellence 20% + Scalability 10%**).

#### Track A — Must Ship by Dec 9 (Dec 10 Qualification Gate)
- [ ] **[DEC 10 - P0] Unblock & Reconcile Branch `3efde9f`:** Ensure any stray uncommitted edits (like `ikm` in [server/app/main.py](server/app/main.py)) are gone. Reconcile `cd7960a` + `3efde9f`: restore `PATCH /sub-blocks/{id}` and `POST /sub-blocks/{id}/undo` in [server/app/api/v1/tasks.py](server/app/api/v1/tasks.py), restore [README.md](README.md) Future Plans, and coordinate with Helmy to restore Notion/Jira routers while preserving `3efde9f` updates.
- [ ] **[DEC 10 - P0] Fix Missed-Block Failure-Neutral Reflow:** In [server/app/services/task_service.py](server/app/services/task_service.py), `recalculate_schedule()` filters `SubBlock.scheduled_date >= start_date`, ignoring missed past blocks. Update it to gather pending blocks `<= today` and reflow them smoothly; add `POST /api/v1/sub-blocks/{sub_block_id}/skip` and persist `actual_seconds` on `POST /sub-blocks/{id}/complete`.
- [ ] **[DEC 10 - P0] Wire Focus Mode, Settings & Reward Safety:** Fix `PATCH /user/settings` in [server/app/api/v1/users.py](server/app/api/v1/users.py) to accept `HH:MM:SS` as well as `HH:MM`, persist `theme`, and auto-seed demo user/data on empty DB. Wire `focus_mode.py` `priority_boost` (e.g., `1.25` when active) into `GET /bubble/next`, and fix `reward_service.py` ownership check before mutating sub-block status + block duplicate completion farming.
- [ ] **[DEC 10 - P0] Host Live HTTPS Backend + DB + Redis for Demo Link:** Remove `--reload` from [server/Dockerfile](server/Dockerfile), sync [server/requirements.txt](server/requirements.txt) with [server/pyproject.toml](server/pyproject.toml) (add `openai` & resolve `numpy`), upgrade `GET /health` to verify Postgres + Redis, and deploy publicly over HTTPS so Kareem's web Demo Link works for judges.

#### Track B — Full Product & Final Stage (Dec 11 – Dec 26 for Cairo Dec 28–29)
- [ ] **[DEC 28 - P1] Real Alembic Migrations & Expanded Schema:** Create `alembic.ini`, `migrations/env.py`, and baseline + incremental migrations; retire `create_all()` in prod and broken `migrate_db.py`/`reset_db.py`; fix invalid `'ai'` `source_type` in `seed.py`/`seed.sql`. Add columns/tables: `User` (`password_hash`, `theme`, `domain`, `peak_hours`, `interest_tags`, `passion_tags`, `xp_balance`, `streak_count`, `onboarding_completed`), `Task` (`notes`, `external_id`, `external_source`), `SubBlock` (`actual_seconds`, `skip_reason`), `StateLog` (`energy_score`, `focus_score`, `overwhelm_score`, `low_state_reason` + unique `(user_id, date)`), `IntegrationToken` unique `(user_id, provider)`, `ambient_candidates`, `xp_transactions`, `chat_messages`, and `audio_presets`.
- [ ] **[DEC 28 - P1] Multi-User JWT Auth, Security & Distributed Stability:** Implement `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/me` with `passlib` + `python-jose`; enforce `Depends(get_current_user)` on all routes and JWT on `WS /api/v1/ws/{user_id}`; whitelist CORS origins; reject default `SECRET_KEY` in prod; move `focus_mode` to per-user Redis/DB; enforce XP cost checks & catalog validation in `POST /rewards/purchase` + `custom_mix` persistence; fix `state_service.py` 48h denominator (`<= today`) & tz normalization; add Redis reconnect/backoff in `websocket_manager.py`, Redis locks on periodic sync loops, and pagination on list endpoints.
- [ ] **[DEC 28 - P2] Backend Integration Test Suite:** Build `pytest` API + DB integration tests (`TestClient` + test DB) covering auth, tasks, reflow, state scoring, focus mode, rewards, and WebSockets.

---

### Person 2: Kareem — Frontend Web/Desktop UI, Aware Bubble, Audio Lab & i18n

**Owns:** The judge-facing web Demo Link, Electron renderer UX, Aware Bubble, Dashboard, Audio Lab, and 11-language Arabic/RTL polish (**UX 10% + Real-World Impact 15% + Best Arabic AI UI**).

#### Track A — Must Ship by Dec 9 (Dec 10 Qualification Gate)
- [ ] **[DEC 10 - P0] Build & Deploy Hosted Web Demo Link + Fix Vite/CSS:** Configure [client/vite.config.js](client/vite.config.js) so the React app builds cleanly as a standalone hosted web demo (`VITE_API_BASE_URL` pointing to Mostafa's hosted API) and guard every `window.electronAPI` call with `IS_ELECTRON` so browser mode never crashes. Fix `postcss: null` vs Tailwind in [client/src/renderer/components/Dashboard/InterestVault.jsx](client/src/renderer/components/Dashboard/InterestVault.jsx) and integrate Interest Vault into Dashboard.
- [ ] **[DEC 10 - P0] Fix `Bubble.jsx` Crashes & State Bugs (`cd7960a` + `3efde9f`):** In [client/src/renderer/components/Bubble/Bubble.jsx](client/src/renderer/components/Bubble/Bubble.jsx): fix the `setTab('audio-lab')` `ReferenceError` crash in the audio mini-control (route via Electron IPC to Dashboard); wire Focus Mode toggle to `POST /focus-mode/toggle` instead of `localStorage`-only; fix stale `view` closure on `setIgnoreMouse`; fix Play Mode `playSummary` bonus/penalty/net XP summation across all blocks + `try/catch` on `startPlayMode`; fix voice mic track leaks (`onMouseLeave` + stop tracks on `<500ms`); send `notes` and `actual_seconds`.
- [ ] **[DEC 10 - P0] Fix `Dashboard.jsx` Regressions, Sync Modals & EN/AR i18n:** In [client/src/renderer/components/Dashboard/Dashboard.jsx](client/src/renderer/components/Dashboard/Dashboard.jsx): fix relative `fetch('/api/v1/parse-duration')`; restore `api.undoSubBlock` (replacing local mocked uncheck); restore Notion & Jira UI cards/modals + fix Jira `parseChips` crash on `[]` arrays & `ignore_resolved` key mismatch; add `"Sync Now"` button; fix `"0 Up Next"` filter & stale `bubbleTask`; add missing `"bubble.captureSub"` in `en`/`ar` in [client/src/renderer/locales.js](client/src/renderer/locales.js); fix `themes.js` CSS keys and missing `--success`/`--bg-dim`/`--text-warning`/`@keyframes orbit-ring-spin`.
- [ ] **[DEC 10 - P0] Wire Live WebSockets & Agentic / Segmentation UX:** Connect `ws://.../api/v1/ws/{user_id}` in [client/src/renderer/services/api.js](client/src/renderer/services/api.js) (replacing 20s polling) and fix `onDashboardRefresh` listener leaks. Wire **Fog-of-War Micro-Step Mode** (`POST /tasks/segment`) and **Agent vs Ask Mode toggle** into Dashboard/Bubble so judges see autonomous planning live in the demo video.

#### Track B — Full Product & Final Stage (Dec 11 – Dec 26 for Cairo Dec 28–29)
- [ ] **[DEC 28 - P1] Auth UI, Onboarding & Full Morning Pulse Check:** Build Login/Register views + **"Get to Know You" Onboarding** (domain badges, toolkit checkboxes, wake time, peak hours, passion/interest tags) + JWT interceptor in `api.js`. Expand Bubble mood check into full Morning Pulse sliders (Energy/Focus/Overwhelm + optional low-state reason) -> `POST /state/log`.
- [ ] **[DEC 28 - P1] Aware Bubble Expressions, Drag-Drop & Ambient Chips:** Implement animated Bubble expressions (wake-up, focus glasses, burnout slow-breath, idle curiosity, music groove), drag-and-drop `"Feed the Bubble"` dropzone, and single-tap **Ambient Extraction Confirmation Chips** when queues run low.
- [ ] **[DEC 28 - P1] Pacing Slider, "Quietly Absorbed" Lane & AudioWorklet Lab:** Add per-task pacing slider, `"Quietly absorbed"` redistributed-block lane, and sub-block drag reordering. Upgrade `audioEngine.js` from deprecated `createScriptProcessor` to `AudioWorklet` + sound assets in `client/src/renderer/assets/sounds/`, add per-layer sliders + auto-fade hooks + server-synced mixes, and implement CSS for `visual-glass`/`visual-compact`.
- [ ] **[DEC 28 - P2] Complete 11-Language i18n, Self-Hosted Fonts & Tests:** Translate all remaining English strings (Bubble, Audio Lab, Shop, Assistant, Settings) across all 11 languages, self-host `Outfit`/`Inter` fonts, and add **Vitest + React Testing Library** component tests.

---

### Person 3: Helmy — Electron Shell, Notifications, Offline SQLite, Dopamine Shield & External Syncs

**Owns:** Bug-free Electron desktop app, OS hooks, real-time notifications, OAuth/sync pipelines, and cross-platform packaging (**Technical Excellence 20% + Real-World Impact 15%**).

#### Track A — Must Ship by Dec 9 (Dec 10 Qualification Gate)
- [ ] **[DEC 10 - P0] Fix Electron & Backend Notification Crashes:** Implement the missing notification module expected by [client/src/main/main.js](client/src/main/main.js) (fixing the silent `ReferenceError`) and match backend `TaskResponse` fields (`pinch_score`, `estimated_hours`). Fix [server/app/services/enhanced_notification.py](server/app/services/enhanced_notification.py) so `create_enhanced_notification` is properly `async`, remove Python 3.13 `audioop` & undeclared `numpy` blockers, and target `user_id` instead of `0`.
- [ ] **[DEC 10 - P0] Fix Preload, Single-Instance Lock & Voice IPC:** In [client/src/main/preload.js](client/src/main/preload.js): return unsubscribe closures on `onDashboardRefresh`/`onOpenAddMenu`, implement `stopBubbleDrag`, drop dead `resize-bubble`, restore `startNotionOAuth`/`startJiraOAuth`, and add `open-dashboard-tab` IPC. In `main.js`: call `app.requestSingleInstanceLock()`, unify `setAppUserModelId`, wrap OAuth IPC fetches in `try/catch`, and fix `ingest-voice-task` multipart `FormData`.
- [ ] **[DEC 10 - P0] Restore & Fix Google, Notion & Jira Integrations:** Restore Notion & Jira routers, `sync.py` endpoints, `integration_service.py` defaults, `config.py` settings, and `schemas.py` `SourceType`s wiped by `3efde9f` (keeping `auth_google.py` env-var fallback). Move `synced_task_ids`/`synced_event_ids` out of Google `sync_settings` so saves don't wipe dedup state; preserve parsed deadlines in Notion & Jira sync; align Jira filter keys (`ignore_resolved`) & JQL `'YYYY-MM-DD HH:mm'` formatting; add Jira OAuth refresh.

#### Track B — Full Product & Final Stage (Dec 11 – Dec 26 for Cairo Dec 28–29)
- [ ] **[DEC 28 - P1] Harden OAuth Crypto & Add Gmail + Canvas LMS Sync:** Replace Base64 in [server/app/services/integration_service.py](server/app/services/integration_service.py) with **Fernet / AES-GCM**; store `_oauth_states` in Redis with TTL; HTML-escape OAuth callbacks (XSS fix); convert `google_service.py` to `httpx.AsyncClient`. Implement **Gmail** actionable email sync and **Canvas LMS** (`canvas_service.py` + auth/sync routes).
- [ ] **[DEC 28 - P1] Two-Way Sync & Passive Candidate Staging Pool:** Write task/block completion back to Google Tasks, Notion, and Jira; route passive/low-confidence synced items into Mostafa's `ambient_candidates` table via Momen's LLM extractor.
- [ ] **[DEC 28 - P1] Wire Offline SQLite Cache & Reconciliation Queue:** Upgrade orphaned [client/src/main/db.js](client/src/main/db.js) & [client/src/main/taskService.js](client/src/main/taskService.js) to match the multi-user server schema, add an offline mutation outbox with reconnect sync, and wire Omar's `ai.js`.
- [ ] **[DEC 28 - P2] Cross-Platform OS Hooks, Dopamine Shield & Installer:** Replace Windows-only PowerShell `SendKeys('^c')` with cross-platform highlight capture and add a global **Voice Brain-Dump hotkey**. Implement the OS-level **Dopamine Shield** (blocking distracting apps/sites between wake time and Bubble open, lifting instantly on Bubble open). Configure `electron-builder` signed installers + E2E smoke tests.

---

### Person 4 (AI): Omar — AI Core, Bilingual Parsers, Chunking, Segmentation, PINCH & Adaptive ML

**Owns:** Task understanding, Arabic + English deterministic parsing, anti-procrastination chunking/segmentation, PINCH scoring, adaptive calibration, and offline AI parity (**AI Methodology 20% + Innovation 20% + Best Arabic AI Award**).

#### Track A — Must Ship by Dec 9 (Dec 10 Qualification Gate)
- [ ] **[DEC 10 - P0] Fix `AIService` Double LLM Call, Chunking Cap & `SourceType`:** In [server/app/services/ai/service.py](server/app/services/ai/service.py) & [server/app/services/ai/schemas.py](server/app/services/ai/schemas.py): add `difficulty` to `ParsedTask` so `AIService.ingest(use_llm=True)` calls `NvidiaClient.enrich_task()` once instead of twice; unify `IngestOptions.block_minutes` (`120` vs `ChunkingEngine.MAX_BLOCK_MINUTES = 45`) so blocks match the `15–45m` design; validate `ai_sub_tasks` totals in [server/app/services/ai/chunking.py](server/app/services/ai/chunking.py); add `assistant`, `notion`, `jira`, `canvas` to `SourceType`.
- [ ] **[DEC 10 - P0] Fix PINCH Weight Overflow & Segmentation Crashes:** In [server/app/services/ai/pinch.py](server/app/services/ai/pinch.py): fix `+ passion * weights.interest` pushing `LOW_ENERGY_WEIGHTS` to `1.50`; include `ai_ml`, `cybersecurity`, `language_learning` in `passion_keywords`; wire real user interest/passion tags instead of `[]`. In [server/app/services/ai/segmentation.py](server/app/services/ai/segmentation.py): fix Day-1 truncation when `effective_days == 1` & `total_minutes > 120`, fix `day_budget` `76..79` `ValidationError`, fix `< 10m` inflation, filter `day_index` in `_apply_quick_win`, and invoke `date_parser`/`effort_parser` when explicit fields are omitted.
- [ ] **[DEC 10 - P1] Harden English Parsers & Add Arabic Deterministic Parsing:** Fix [server/app/services/ai/parsers/date_parser.py](server/app/services/ai/parsers/date_parser.py) (`"tonight"` overriding later dates, `/`-`-`-`:` in `_DEADLINE_CLAUSE_RE`, `"next Friday"` vs `"Friday"`); add `\b` word boundaries in `effort_parser`, `interest_tagger`, and `challenge_estimator`; support `"2h"`/`"30m"`/`"half day"` + `[0.25, 200]` bounds; align `"language_learning"` vs `"languages"`. Add **Arabic date/effort/interest rules** (e.g., `غداً`, `بعد بكرة`, `ساعتين`, `نصف ساعة`) for deterministic bilingual Arabic + English ingestion.

#### Track B — Full Product & Final Stage (Dec 11 – Dec 26 for Cairo Dec 28–29)
- [ ] **[DEC 28 - P1] Continuous PINCH Energy Dial & Full State Signals:** Replace the binary `state_score < 50` cutoff in `pinch.py` with smooth continuous weight interpolation (Vision §5) using real user profile domains, peak hours, and 7-signal `StateContext` history.
- [ ] **[DEC 28 - P1] Adaptive Learning & Duration Calibration Engine:** Build a calibration service analyzing historical `SubBlock.actual_seconds` vs `estimated_hours` and `skip_reason` patterns per tag/source to personalize future estimates, chunk sizes, and PINCH avoidance weights.
- [ ] **[DEC 28 - P2] Offline AI Parity & Missing Unit Coverage:** Align [client/src/main/ai.js](client/src/main/ai.js) Gemini + local fallback with backend `ParsedTask`/`SubBlockPlan` contracts; add unit tests for all uncovered paths in `test_pinch.py`, `test_segmentation.py`, `test_service.py`, and Arabic parsing.

---

### Person 5 (AI): Momen — Autonomous Agent Mode, Ask Mode (RAG), Memory, Whisper STT & AI Evals

**Owns:** Autonomous Track-2 Agentic AI, Ask Mode research hub, multilingual Arabic/English Whisper STT, Continuous Memory, Ambient NLP Extraction, and AI Evaluation (**Track 2 Agentic AI Core 20% + Best GenAI + Best Arabic AI**).

#### Track A — Must Ship by Dec 9 (Dec 10 Qualification Gate)
- [ ] **[DEC 10 - P0] Fix Chat Auto-Ingest & `NvidiaClient` Bugs:** Fix [server/app/api/v1/chat.py](server/app/api/v1/chat.py) (`source_type="assistant"` crash) using `SourceType.ASSISTANT`; fix [server/app/services/ai/llm/nvidia_client.py](server/app/services/ai/llm/nvidia_client.py) JSON fence whitespace stripping, guard `None` content in `chat()`, separate fast chat/tool latency settings from `reasoning_budget=16384`; handle `AI_USE_LLM=False` gracefully without `503` crashes; persist chat history per user in DB.
- [ ] **[DEC 10 - P0] Ship Autonomous Tool-Calling Agent Mode (Track 2 Core):** Replace the JSON-fence regex in `chat.py` with structured OpenAI-style **function/tool calling** (`create_task`, `segment_task`, `reschedule_day`, `toggle_focus_mode`, `activate_burnout_shield`, `query_tasks`, `trigger_sync`). Inject live user tasks & state score into agent context, strip raw tool traces from replies, and showcase autonomous multi-step planning in the Dec 10 demo video.
- [ ] **[DEC 10 - P0] Upgrade Voice STT to Async Multilingual Whisper (AR + EN) + Real Summaries:** Replace blocking `en-US` `recognize_google()` in [server/app/services/speech_to_text.py](server/app/services/speech_to_text.py) with **async Whisper** (OpenAI Whisper API or `faster-whisper`) honoring `user.language` across **Arabic, English, and all 11 languages**, plus LLM cleanup for messy spoken dumps. Replace the hardcoded Arabic mock in `GET /api/v1/bubble/summary` with live localized, failure-neutral companion summaries.

#### Track B — Full Product & Final Stage (Dec 11 – Dec 26 for Cairo Dec 28–29)
- [ ] **[DEC 28 - P1] Ask Mode (ADHD Research Sanctuary RAG) & Streaming:** Build read-only Ask Mode backed by a curated RAG pipeline (trusted ADHD executive-function strategies, body doubling, 5-minute momentum starters, embedded in `pgvector` or local vector index) isolated from mutating Agent tools, with SSE/WS response streaming.
- [ ] **[DEC 28 - P1] Continuous Memory Engine (Dynamic Identity Tracking):** Build an async background memory evaluator inspecting chat turns for preference, peak-hour, or interest shifts (e.g., *"I work better at night now"*) and updating `User` profile fields safely.
- [ ] **[DEC 28 - P1] Ambient NLP Candidate Extractor:** Create an LLM + rule-based extractor turning noisy Gmail/Jira/Notion/Canvas items (stripping boilerplate/signatures) into structured unverified drafts for Helmy's `ambient_candidates` pool.
- [ ] **[DEC 28 - P2] AI Evaluation & Regression Suite:** Add unit tests for `NvidiaClient.chat()`, `generate_micro_steps()`, and `_try_enrich()` in [server/app/tests/services/ai/](server/app/tests/services/ai/), plus an automated golden-set eval suite measuring Arabic/English parser F1, tool-call accuracy, JSON parse reliability, and fallback latency.

---

## 4. Joint Submission & Timeline Checklist

### Non-Code Deliverables Due by December 10, 2026
- [ ] **Hosted Working Demo Link:** Public HTTPS web client (Kareem) + live FastAPI/Postgres/Redis backend (Mostafa) + optional packaged Electron release link (Helmy).
- [ ] **<= 5-Minute Working Demo Video:** Recorded from the live working app showing: (1) Morning Pulse Check -> single-focus Aware Bubble; (2) **Agentic AI** tool calling (conversational planning + Burnout Shield + task segmentation); (3) **Arabic & English** Voice-to-Task Whisper ingestion + RTL UI; (4) Audio Lab soundscape + completion reward + Interest Vault; (5) Live external sync (Google/Notion/Jira) + failure-neutral missed-block reflow.
- [ ] **Project Proposal:** Completed using the official template inside the [AOU AI Summit Application Form](https://docs.google.com/forms/d/e/1FAIpQLSfQ7GZfL1mZqYKy-LYN8MyczznJlRlxIzdZoLcGIi1RbyH1jQ/viewform).
- [ ] **Faculty Endorsement Letter:** Lists all 5 members + 1 PhD/TA supervisor; >= 2 currently enrolled students from applying university; signed by Dean or authorized delegate (no stamp required).
- [ ] **GitHub Repository Link:** Reconciled `features`/`main` branch on `Momen959/Dopa_Pal` with clean `README.md` and passing tests.
