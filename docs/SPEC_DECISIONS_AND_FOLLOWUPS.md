# DopaPal v1.4 — Owner Product Decisions vs. Engineering Defaults

This record separates **decisions made by the owner** from **engineering defaults chosen by the coding agent**, so no default is ever presented as a product decision.

---

## 1. Owner Decisions (Recorded as Decided)

### 1.1 Storage Modes & Focus Orb Architecture (`FR-ACC-05..09`, `FR-ORB-*`)
- **Two storage modes only:** `local` (encrypted on-device database) and `server` (PostgreSQL). **No hybrid mode.**
- **Desk companion, not standalone:** The Focus Orb is a desk companion; the desktop app is the product.
- **Transport per storage mode:**
  - In **server mode**, the orb talks to the server.
  - In **local mode**, the orb talks to the laptop over **Bluetooth** — this is a **roadmap item**, not part of the current flow. Until the Bluetooth companion link lands, local mode operates without direct orb task access (stated plainly in the storage choice screen and Settings).
- **Read-only plan cache & queued intents (no merge):**
  - The orb holds a **read-only cache** of the plan and is **never** a source of truth.
  - Anything done on the orb while the laptop is away is stored as a **queued intent**, replayed in order when the laptop returns. There is **no merge**, because the orb never resolves anything.
- **Stale cache honesty:** A stale cache on the orb must **announce its age** rather than reading out an old plan as if it were today's.

### 1.2 Localization Scope & Human Review (`FR-ONB-16..18`, `FR-LOC-01..11`)
- **All eleven languages treated identically:** Every one of the eleven shipped languages (`ar`, `en`, `fr`, `es`, `de`, `tr`, `fa`, `ur`, `hi`, `ja`, `zh`) goes through one grid, one English fallback, one missing-key logger, and one lookup path with zero Arabic special-casing in code.
- **Human review gate:** Arabic is authored in Egyptian colloquial Arabic rather than machine-translated. The remaining non-English languages are translated in their native scripts and marked `awaiting_owner_review` until the owner reads and signs each one off. Coverage and review status are reported separately; a language is not marked complete until a human has signed it off.
- **Audio Lab & Spoken Audio:**
  - **Audio Lab** is **instrumental only** (no spoken clips inside Audio Lab), matching SRS §4.10.
  - **Spoken audio (`server_spoken_lines`)** uses **paid cloud TTS behind one provider interface with a server-side disk cache** so every fixed scripted line is synthesized once per language and served from disk thereafter. Human studio recordings plug into the same interface later. Unofficial Read-Aloud endpoints (such as `edge-tts`) are **forbidden** in the product.

### 1.3 Base Authentication (`TBD-07`)
- **Email and password (Argon2id)** is the base account credential; Google OAuth attaches later as an optional linked provider and is never the only way in.

---

## 2. Engineering Defaults (Chosen by Engineering — NOT Owner Decisions)

The following choices were made by engineering as interim/operational defaults and did **not** originate as owner product decisions. The owner may change any of them without reopening the SRS:

| Item | Current Engineering Default | Where Configured | Notes |
|---|---|---|---|
| **Per-IP login throttle ceiling** | `200` failed attempts per `300 s` window (while per-email stays `5 / 300 s`), backed by Redis | `server/app/services/auth_service.py` (`LOGIN_THROTTLE_MAX_IP_ATTEMPTS`) | Raised 10× from 20 to avoid CGNAT mobile carrier lockouts; tuneable via code/env. |
| **Managed hosting & backup target** | Docker Compose `db-backup` container (`AES-256-CBC` PBKDF2 + SHA-256 + 30-day retention) locally; Supabase Pro mentioned previously as a future hosting reference | `docker-compose.yml`, `deploy/backup_postgres.sh`, `deploy/restore_postgres.sh` | Supabase Pro was an engineering suggestion, not an owner hosting mandate. |
| **Four "shipped surfaces" grouping** | `bubble_lines`, `orb_panel`, `audio_lab`, `server_spoken_lines` | `server/app/services/locale_service.py`, `client/src/renderer/i18n/localeCatalog.js` | Grouping borrowed from SRS `FR-LOC-11` examples for the coverage report; actual renderer screens also include sidebar/dashboard, Tasks, Sync Queue, Day, Assistant, Settings, Auth, and Onboarding. |
| **Interim PP award formula & multiplier** | `max(20, energy_price)` with a `2.5×` daily streak multiplier cap | `server/app/services/work_service.py` | Interim engineering formula pending `TBD-01` / `TBD-02` owner tuning in Flow 9. |

---

## 3. Specification Sync Status

- **`DopaPal - ERD v1.4.pdf` in Google Drive (`1TRW412cCC84woreJPhua3i7VASYutBLZ`):** Updated **in place** (same file ID, link, and permissions) replacing pages 50–52 (Table 31 / Section 20) with the reconciled 62-table placement matrix (`18 server-only + 44 person-data = 62`, zero contradictions).
