# ERD v1.4 Table 31 Reconciliation — Canonical Storage Placement Matrix

> **Purpose:** Reconciles the internal self-contradiction in `ERD v1.4` §20 Table 31 (pp. 47–49), where:
> 1. Six person-data tables (`integration_source`, `calendar_connection`, `calendar_event`, `block_write`, `focus_session`, `import_job`) had `Local mode = no` in the matrix while their **Why** column stated *"The person's own data: server in server mode, device in local mode."*
> 2. The closing paragraph claimed *"In local mode the server keeps fifteen of these tables"*, whereas the matrix marked 23 tables as `Local mode = no` (including the 6 contradicted tables above plus `language`, `translation_string`, `material`, and `theme`).
>
> **Authoritative implementation source:** [`server/app/services/storage_manifest.py`](../server/app/services/storage_manifest.py).
> **Google Drive status (Flow 7c Part 3):** `DopaPal - ERD v1.4.pdf` (Drive file ID `1TRW412cCC84woreJPhua3i7VASYutBLZ`) has been updated **in place** on Google Drive (pages 50–52 / Section 20 Table 31) so the Drive PDF and this matrix match exactly (`18` server-only + `44` person-data = `62` ERD tables).

---

## Rule Settled Across Code and Specification (`FR-ACC-06`, `FR-ACC-07`, `FR-ACC-09`, `NFR-ENC-02`, `NFR-ENC-03`)

Every table falls into **exactly one** of two placement classes:

1. **Server-only in both modes (`Server = yes`, `Local = no`):**
   - Authentication & account lifecycle (`account` / `users`, `credential` / `account_credentials`, `session` / `account_sessions`, `account_deletion`, `storage_move_journals`).
   - Third-party OAuth credentials that must never leave the server (`integration_token` / `integration_tokens`, `NFR-ENC-02`).
   - Cross-device permanent sync dismissals (`dismissal_record` / `dismissal_records`), so an item dismissed once is never re-offered.
   - Hardware Focus Orb pairing credentials (`orb_device` / `orb_devices`, `pairing`), because the orb connects directly to the server (`NFR-SEC-07`).
   - Server-rendered streaming state (`mix_session`).
   - Shared catalog/reference/platform tables that hold no per-person rows (`catalogue_item`, `vault_source`, `vault_entry`, `operational_log`, `migration` / `alembic_version`, `language`, `translation_string`, `material`, `theme`).
   - **Exact count in ERD v1.4 (62-table schema): 18 server-only tables** (plus 1 implementation safety table `storage_move_journals` in the live database).

2. **Person-data tables (`Server = yes` in server mode, `Device = yes` / `Server = no` in local mode):**
   - Every table carrying the person's own tasks, blocks, drafts, day records, energy history, profile, onboarding answers, interrupts, sync queue, source links, assistant conversations/proposals, progression ledger, vault responses, saved mixes, settings, appearance, calendar reads/writes, focus sessions, subtasks/recurrence, habits/routines, tags/notes/views/reminders, imports, offline writes, locale, and desktop surface preferences.
   - **Exact count in ERD v1.4 (62-table schema): 44 person-data tables** (`18 + 44 = 62`, zero contradictions between matrix, "Why" cells, and summary — matching the updated `DopaPal - ERD v1.4.pdf` in Google Drive).
   - **Exact count in currently shipped schema (38 tables in `dopapal_db` at Alembic `0011`):** **7 server-only tables** (including `storage_move_journals`) + **31 person-data tables** (`7 + 31 = 38`).

---

## Corrected ERD v1.4 Table 31 (All 62 Conceptual Tables)

| # | ERD Table | Server Mode | Local Mode (Device Encrypted DB) | Live Schema Table (`0011`) | Why |
|---|---|---|---|---|---|
| 1 | `account` | Server | Server (stays on server) | `users` | Account identity & auth root; server needs it to authenticate in both modes (`FR-ACC-07`). |
| 2 | `credential` | Server | Server (stays on server) | `account_credentials` | Argon2id password hash / Google link checked by the server in both modes (`FR-ACC-14`). |
| 3 | `session` | Server | Server (stays on server) | `account_sessions` | Revocable session token hashes checked by the server in both modes (`FR-ACC-04, 10`). |
| 4 | `account_deletion` | Server | Server (stays on server) | *(Flow 11/7b preview+delete)* | Deletion audit & 30-day backup purge deadline tracked on the server (`FR-ACC-11`). |
| 5 | `integration_token` | Server | Server (stays on server) | `integration_tokens` | Third-party OAuth credentials encrypted outside DB; never moved to a device (`NFR-ENC-02`). |
| 6 | `dismissal_record` | Server | Server (stays on server) | `dismissal_records` | Server keeps dismissals so a dismissed external item is not re-offered on sync (`FR-SYN-05, 09`). |
| 7 | `orb_device` | Server | Server (stays on server) | `orb_devices` | Hardware Focus Orb pairing & device credential hash (`NFR-SEC-07`). |
| 8 | `pairing` | Server | Server (stays on server) | *(Flow 6)* | One-time pairing codes issued and verified by the server. |
| 9 | `catalogue_item` | Server | Server (shared) | *(Flow 9)* | Shared product catalogue; holds no person-specific rows. |
| 10 | `vault_source` | Server | Server (shared) | *(Flow 9)* | Shared ADHD research citations; holds no person-specific rows. |
| 11 | `vault_entry` | Server | Server (shared) | *(Flow 9)* | Shared ADHD vault guidance; holds no person-specific rows. |
| 12 | `mix_session` | Server | Server (ephemeral) | *(Flow 10 Audio Lab)* | Server-side streaming playback cursor (`FR-ACC-06`). |
| 13 | `operational_log` | Server | Server (shared) | *(server logs)* | Content-free operational log (`NFR-PRIV-01`); holds no person text. |
| 14 | `migration` | Server | Server (schema) | `alembic_version` | Schema migration history. |
| 15 | `language` | Server | Server (shared) | *(Parity FR-LOC)* | Reference list of supported languages and surface coverage. |
| 16 | `translation_string` | Server | Server (shared) | *(Parity FR-LOC)* | Shared authored UI/spoken string dictionary. |
| 17 | `material` | Server | Server (shared) | *(Parity FR-THM)* | Shared orb material definitions (`gummy`, `jelly`, `putty`). |
| 18 | `theme` | Server | Server (shared) | *(Parity FR-THM)* | Shared palette definitions (`amber`, `plum`, `sage`, `rose`). |
| 19 | `storage_move_journal` *(impl)* | Server | Server (stays on server) | `storage_move_journals` | Durable copy->verify->flip->purge journal for crash recovery (extends `FR-ACC-08`). |
| 20 | `profile` | Server | **Device only** | `users` profile facets / `profile_fields` | Person's own data: server in server mode, encrypted device DB in local mode (`FR-ACC-07`). |
| 21 | `profile_field` | Server | **Device only** | `profile_fields` | Person's own data: server in server mode, encrypted device DB in local mode. |
| 22 | `onboarding_session` | Server | **Device only** | `onboarding_sessions` | Person's own data: server in server mode, encrypted device DB in local mode. |
| 23 | `onboarding_answer` | Server | **Device only** | `onboarding_answers` | Person's own data: server in server mode, encrypted device DB in local mode. |
| 24 | `task` | Server | **Device only** | `tasks` | Person's own data: server in server mode, encrypted device DB in local mode (`AC-ACC-04`). |
| 25 | `block` | Server | **Device only** | `sub_blocks` | Person's own data: server in server mode, encrypted device DB in local mode (`AC-ACC-04`). |
| 26 | `task_draft` *(Flow 1)* | Server | **Device only** | `task_drafts` | Person's own capture drafts: server in server mode, encrypted device DB in local mode. |
| 27 | `day_record` | Server | **Device only** | `day_records`, `energy_calibration_logs`, `day_resize_proposals`, `state_logs` | Person's own day/energy data: server in server mode, encrypted device DB in local mode (`AC-ACC-04`). |
| 28 | `spread_proposal` | Server | **Device only** | `spread_proposals`, `task_move_records`, `propagation_jobs` | Person's own work-move records: server in server mode, encrypted device DB in local mode. |
| 29 | `interrupt_event` | Server | **Device only** | `interrupt_events`, `bubble_queue_items` | Person's own interrupts & bubble queue: server in server mode, encrypted device DB in local mode. |
| 30 | `notification_preference` | Server | **Device only** | `notification_preferences` | Person's own interrupt preferences: server in server mode, encrypted device DB in local mode. |
| 31 | `focus_mode` | Server | **Device only** | `focus_modes` | Person's own focus block state: server in server mode, encrypted device DB in local mode. |
| 32 | `integration_source` | Server | **Device only** *(corrected from `no`)* | *(linked metadata; OAuth secret stays in `integration_tokens`)* | Person's own provider preferences/selection; secret token itself stays server-only in `integration_tokens`. |
| 33 | `sync_run` | Server | **Device only** | `sync_runs` | Person's own sync run summaries: server in server mode, encrypted device DB in local mode. |
| 34 | `queue_item` | Server | **Device only** | `sync_queue_items` | Person's own staged sync items: server in server mode, encrypted device DB in local mode. |
| 35 | `source_link` | Server | **Device only** | `source_links` | Person's own task-to-external links: server in server mode, encrypted device DB in local mode. |
| 36 | `conversation` | Server | **Device only** | `assistant_conversations` | Person's own assistant threads: server in server mode, encrypted device DB in local mode. |
| 37 | `message` | Server | **Device only** | `chat_messages`, `user_memories` | Person's own messages & extracted memories: server in server mode, encrypted device DB in local mode. |
| 38 | `proposal` | Server | **Device only** | `assistant_proposals`, `agent_pending_actions` | Person's own pending structural proposals: server in server mode, encrypted device DB in local mode. |
| 39 | `pp_ledger_entry` | Server | **Device only** | `pp_ledger_entries` | Person's own PP ledger: server in server mode, encrypted device DB in local mode. |
| 40 | `ownership` | Server | **Device only** | `rewards` | Person's own unlocked items: server in server mode, encrypted device DB in local mode. |
| 41 | `vault_response` | Server | **Device only** | *(Flow 9)* | Person's own ADHD vault feedback: server in server mode, encrypted device DB in local mode. |
| 42 | `mix` | Server | **Device only** | *(Flow 10)* | Person's own saved Audio Lab mixes: server in server mode, encrypted device DB in local mode. |
| 43 | `setting` | Server | **Device only** | `account_settings` | Person's own settings: server in server mode, encrypted device DB in local mode. |
| 44 | `appearance` | Server | **Device only** | `account_appearances` | Person's own theme/orb material & palette choices: server in server mode, encrypted device DB in local mode. |
| 45 | `calendar_connection` | Server | **Device only** *(corrected from `no`)* | *(Parity FR-CAL)* | Person's own calendar selection (OAuth token stays server-only in `integration_tokens`). |
| 46 | `calendar_event` | Server | **Device only** *(corrected from `no`)* | *(Parity FR-CAL)* | Person's own calendar events: server in server mode, encrypted device DB in local mode. |
| 47 | `block_write` | Server | **Device only** *(corrected from `no`)* | *(Parity FR-CAL)* | Person's own calendar write links: server in server mode, encrypted device DB in local mode. |
| 48 | `focus_session` | Server | **Device only** *(corrected from `no`)* | *(Parity FR-FOC)* | Person's own focus session logs: server in server mode, encrypted device DB in local mode. |
| 49–62 | `task_step`, `recurrence_rule`, `habit`, `habit_checkin`, `routine`, `routine_step`, `routine_run`, `tag`, `task_tag`, `task_note`, `saved_view`, `reminder`, `import_job` *(corrected from `no`)*, `offline_write`, `locale_profile`, `device_surface`, plus live `checklist_items` & `door_alert_logs` | Server | **Device only** | `checklist_items`, `door_alert_logs` *(others in Parity)* | Person's own data: server in server mode, encrypted device DB in local mode. |

### Corrected Closing Summary (Applied In-Place to `DopaPal - ERD v1.4.pdf` p. 49)
In local mode, the server keeps **only** the eighteen server-only authentication, pairing, OAuth-token, dismissal, and shared-reference tables in the 62-table v1.4 schema (7 server-only tables including `storage_move_journals` in the currently shipped `0011` schema) and **zero** rows of the person's own forty-four data tables (`tasks`, `sub_blocks`, `task_drafts`, `day_records`, `profile_fields`, `onboarding_sessions`, `onboarding_answers`, `assistant_proposals`, `sync_queue_items`, `interrupt_events`, `pp_ledger_entries`, etc.). Every person-data table is written exclusively to the device database encrypted at rest (AES-256-GCM) with a 256-bit key held only in the OS platform keystore — never sent to or held by the server.
