# DopaPal v1.4 — Architecture & Specification Follow-Up Decisions

This record tracks explicit architecture/product decisions surfaced during Flow 7b verification so they live in the specification record rather than only in code comments or error messages.

---

## 1. Focus Orb in Local Storage Mode (`FR-ACC-06`, `FR-ACC-07`)

**Current behaviour (implemented in Flow 7b Part 1):**
- The Focus Orb hardware connects directly to the DopaPal server over Wi-Fi (`X-Orb-Token` + WebSocket).
- In `device` (local) storage mode, the server stores zero tasks, blocks, day records, or profile fields (`FR-ACC-07`) and never receives the device encryption key (`FR-ACC-09`, `NFR-ENC-03`).
- Consequently, in local mode the Focus Orb **cannot reach or modify tasks, blocks, or day balance**. Both the API (`GET /api/v1/orb/state` -> `orb_data_access: "unavailable_in_local_mode"`, mutations -> HTTP `409`) and the UI (`StorageChoiceScreen.jsx`, `SettingsView.jsx`) state this up front before choosing local mode.

**Owner product decision required (to be written into SRS v1.5 §4.6 / §4.7):**
- **Option A — Accept local mode = no Focus Orb:** Keep the current rule as permanent product scope; users who want Focus Orb live task sync choose Server storage.
- **Option B — Local LAN Desktop-to-Orb Bridge (Roadmap):** Add an authenticated local-network bridge in the Electron desktop app so the Orb pairs with the desktop over local Wi-Fi/mDNS and reads/writes the unlocked local encrypted store directly when the desktop app is open (with the desktop app still routing STT/LLM through stateless server compute).

*Status:* **Open for owner sign-off.** Code currently enforces Option A honestly without silently disabling or pretending Orb sync works.

---

## 2. Encrypted Server Backups (`NFR-ENC-04`)

**Current status:**
- Local Docker development (`docker-compose.yml`) does **not** run automated off-box encrypted backups.
- Settings (`SettingsView.jsx` & `GET /api/v1/storage/overview` `backup_honesty_notice`) now states this plainly in **Egyptian Arabic** and English for both storage modes:
  - **Local mode:** Manual Export is the sole recovery path if the device is lost or wiped.
  - **Server mode:** Automated encrypted server backups are not yet active until production hosting / Supabase Pro; users are advised to download periodic Export files.
- **Deployment work added:** [`deploy/backup_postgres.sh`](../deploy/backup_postgres.sh) provides the production cron-ready `pg_dump | gzip | openssl enc -aes-256-cbc -pbkdf2` pipeline with 30-day retention pruning (matching `FR-ACC-11` / `NFR-ENC-04`), superseded automatically once deployed on Supabase Pro with encrypted daily backups / PITR enabled.

---

## 3. Shared Login Throttling & CGNAT IP Ceiling (Flow 7a Hardening Follow-up)

- `LoginThrottle` (`server/app/services/auth_service.py`) now stores sliding-window counters in **Redis** (`REDIS_URL`, sorted sets `dopapal:auth:throttle:*`) so multi-worker API deployments enforce one exact global budget. If Redis is unreachable, it logs an explicit warning and falls back to single-process memory.
- **Configured limits (300-second / 5-minute sliding window):**
  - Per-email / per-account limit: **5 failed attempts / 300 s** (tight brute-force protection).
  - Per-IP ceiling: **200 failed attempts / 300 s** (raised 10× from 20 so Egyptian mobile CGNAT carriers sharing a single public IP across thousands of users cannot trigger neighbourhood lockouts).

---

## 4. ERD v1.4 Table 31 Regeneration

- Reconciled table placement is authored in [`docs/ERD_TABLE_31_STORAGE_PLACEMENT.md`](./ERD_TABLE_31_STORAGE_PLACEMENT.md) and rendered as a standalone PDF [`docs/ERD_TABLE_31_RECONCILED_v1.4.pdf`](./ERD_TABLE_31_RECONCILED_v1.4.pdf).
- Because the master `erd_v1.4.pdf` source lives in the external Google Drive spec build pipeline, the spec maintainer should regenerate `erd_v1.4.pdf` in place on Drive using `docs/ERD_TABLE_31_STORAGE_PLACEMENT.md` so the team's primary PDF no longer contradicts itself.
