"""Flow 11 (Settings) service implementing SRS v1.4 FR-SET-01..09 & AC-SET-01..04.

Core invariants:
- FR-SET-01 & NFR-ENC-06: Only wired settings are offered as live controls. Planned capabilities are
  returned explicitly as `state: "planned", enabled: false` with a one-line explanation. No control
  named for encryption exists while local at-rest encryption is not implemented.
- FR-SET-02: Notification preferences control ONLY the three interrupt classes (`checkup`, `closeout`,
  `hard_deadline`) stored in `notification_preferences` and read by `InterruptPolicy`.
- FR-SET-03: No setting is silently dropped — every accepted key persists to PostgreSQL and every
  unknown key is rejected with HTTP 422 (`extra="forbid"`).
- FR-SET-04 & FR-SET-07: One transparent storage view states where data lives, what leaves the device,
  and what is encrypted; changing storage states consequences and requires explicit confirmation.
- FR-SET-05: Every wired setting takes effect immediately (`requires_restart: false`).
- FR-SET-06: Focus Mode is server-persisted (`focus_modes`) and reflected on both Settings and Orb.
- FR-SET-08: Full account JSON export (without decrypted OAuth secrets) and confirmed account deletion
  stating exactly what it deletes and what it cannot delete.
- FR-SET-09: Person-describing settings (`assistant_tone`) live in `profile_fields` and are read by
  every surface (Assistant + Orb).
"""

from __future__ import annotations

import datetime
import hashlib
import json
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.config import settings as app_config
from app.models.assistant import AssistantConversation, AssistantProposal
from app.models.auth import AccountCredential, AccountSession
from app.models.day import DayRecord, DayResizeProposal, EnergyCalibrationLog, ProfileField
from app.models.integration import IntegrationToken
from app.models.interrupt import (
    ALLOWED_INTERRUPT_CLASSES,
    BubbleQueueItem,
    FocusModeRecord,
    InterruptEvent,
    NotificationPreference,
)
from app.models.memory import ChatHistoryMessage, PendingAgentAction, TaskDraft, UserMemory
from app.models.onboarding import OnboardingAnswer, OnboardingSession
from app.models.orb import ChecklistItem, DoorAlertLog, OrbDevice
from app.models.reward import Reward
from app.models.settings import (
    ALLOWED_ASSISTANT_TONES,
    ALLOWED_MATERIALS,
    ALLOWED_PALETTES,
    ALLOWED_STORAGE_MODES,
    ALLOWED_TEXT_SIZES,
    ALLOWED_THEMES,
    LEGACY_THEME_MAP,
    AccountAppearance,
    AccountSetting,
)
from app.models.state import StateLog
from app.models.storage import StorageMoveJournal
from app.models.sync import DismissalRecord, SourceLink, SyncQueueItem, SyncRun
from app.models.task import SubBlock, Task
from app.models.user import User
from app.models.work import PPLedgerEntry, PropagationJob, SpreadProposal, TaskMoveRecord
from app.services import day_service, focus_mode as legacy_focus_mode, interrupt_service, locale_service

ALLOWED_LANGUAGES: tuple[str, ...] = locale_service.SUPPORTED_LANGUAGE_CODES
DELETE_CONFIRMATION_PHRASE = "DELETE MY ACCOUNT"


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Appearance & Account Settings Helpers (ERD v1.4 Tables 23 & 26)
# ---------------------------------------------------------------------------

def normalize_theme_id(theme_id: Optional[str]) -> str:
    """Map legacy stored theme IDs (e.g. `paper-v12`) onto `purple-white` (Flow 8 §2A #8)."""
    raw = (theme_id or "").strip()
    if raw in LEGACY_THEME_MAP:
        return LEGACY_THEME_MAP[raw]
    return raw if raw in ALLOWED_THEMES else "purple-white"


def get_or_create_appearance(db: Session, account_id: int) -> AccountAppearance:
    row = (
        db.query(AccountAppearance)
        .filter(AccountAppearance.account_id == account_id)
        .first()
    )
    if row is None:
        row = AccountAppearance(
            account_id=account_id,
            theme_id="purple-white",
            material="gummy",
            palette="amber",
            text_size="standard",
            reduce_motion=False,
            orb_material_override=None,
            orb_palette_override=None,
            updated_at=_utcnow_naive(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    elif row.theme_id in LEGACY_THEME_MAP:
        row.theme_id = LEGACY_THEME_MAP[row.theme_id]
        row.updated_at = _utcnow_naive()
        db.commit()
        db.refresh(row)
    return row


def get_account_setting(db: Session, account_id: int, key: str, default: Any = None) -> Any:
    row = (
        db.query(AccountSetting)
        .filter(AccountSetting.account_id == account_id, AccountSetting.key == key)
        .first()
    )
    return row.value if row is not None else default


def set_account_setting(db: Session, account_id: int, key: str, value: Any) -> AccountSetting:
    now = _utcnow_naive()
    row = (
        db.query(AccountSetting)
        .filter(AccountSetting.account_id == account_id, AccountSetting.key == key)
        .first()
    )
    if row is None:
        row = AccountSetting(account_id=account_id, key=key[:64], value=value, updated_at=now)
        db.add(row)
    else:
        row.value = value
        row.updated_at = now
    db.commit()
    db.refresh(row)
    return row


def get_assistant_tone(db: Session, account_id: int) -> str:
    """FR-SET-09: person-level setting stored in `profile_fields` and read by every surface."""
    val = day_service.get_profile_facet(db, account_id, "assistant_tone", "warm")
    if isinstance(val, dict):
        val = val.get("tone") or val.get("value")
    tone = str(val or "warm").strip().lower()
    return tone if tone in ALLOWED_ASSISTANT_TONES else "warm"


def set_assistant_tone(db: Session, account_id: int, tone: str) -> str:
    norm = (tone or "").strip().lower()
    if norm not in ALLOWED_ASSISTANT_TONES:
        raise ValueError(f"assistant_tone must be one of {ALLOWED_ASSISTANT_TONES}")
    day_service.set_profile_facet(db, account_id, "assistant_tone", norm, source="edit")
    return norm


def serialize_appearance(row: AccountAppearance) -> dict[str, Any]:
    return {
        "theme": normalize_theme_id(row.theme_id),
        "orb_material": row.material,
        "orb_palette": row.palette,
        "text_size": row.text_size,
        "reduce_motion": bool(row.reduce_motion),
        "orb_material_override": row.orb_material_override,
        "orb_palette_override": row.orb_palette_override,
        "effective_orb_material": row.orb_material_override or row.material,
        "effective_orb_palette": row.orb_palette_override or row.palette,
    }


def _planned_controls() -> list[dict[str, Any]]:
    """FR-SET-01 / UC-SET-03: planned controls shown honestly as disabled with 1-line scope;
    NEVER includes any encryption toggle while encryption is unimplemented (NFR-ENC-06)."""
    return [
        {
            "id": "canvas_lms_sync",
            "label": "Canvas LMS integration",
            "state": "planned",
            "enabled": False,
            "description": "Planned: will stage Canvas assignments into your daily sync queue. Does not connect or read Canvas yet.",
        },
        {
            "id": "os_notification_channel",
            "label": "OS notification centre channel",
            "state": "planned",
            "enabled": False,
            "description": "Planned (TBD-08): may mirror the three interrupt classes to OS notifications later. Today all alerts stay in-app and on the Orb only.",
        },
    ]


# ---------------------------------------------------------------------------
# Unified Settings Read & Write (FR-SET-01..06, FR-SET-09)
# ---------------------------------------------------------------------------

def get_full_settings(db: Session, user: User) -> dict[str, Any]:
    storage = get_storage_transparency(db, user)
    if user.storage_mode == "device":
        # FR-ACC-07 / AC-ACC-04: NEVER lazily insert person-data rows (`account_appearances`,
        # `focus_modes`, `notification_preferences`) into PostgreSQL when account is in local mode.
        appearance_row = (
            db.query(AccountAppearance)
            .filter(AccountAppearance.account_id == user.id)
            .first()
        )
        appearance_dict = (
            serialize_appearance(appearance_row)
            if appearance_row is not None
            else {
                "theme": "purple-white",
                "orb_material": "gummy",
                "orb_palette": "amber",
                "text_size": "standard",
                "reduce_motion": False,
                "orb_material_override": None,
                "orb_palette_override": None,
                "effective_orb_material": "gummy",
                "effective_orb_palette": "amber",
            }
        )
        focus_row = (
            db.query(FocusModeRecord)
            .filter(FocusModeRecord.account_id == user.id)
            .first()
        )
        focus_dict = (
            interrupt_service.serialize_focus_mode(focus_row)
            if focus_row is not None
            else {
                "account_id": user.id,
                "on": False,
                "started_at": None,
                "ends_at": None,
                "priority_boost": 1.0,
            }
        )
        notif_prefs = interrupt_service.get_notification_preferences(db, user.id)
        tone = get_assistant_tone(db, user.id)
        eff_spoken = user.spoken_language or user.language
        return {
            "account_id": user.id,
            "name": user.name,
            "email": user.email,
            "language": user.language,
            "spoken_language": eff_spoken,
            "direction": locale_service.voice_for_language(user.language)["direction"],
            "voice": locale_service.voice_for_language(eff_spoken),
            "formatting": locale_service.locale_formatting_rules(user.language),
            "wake_time_pref": user.wake_time_pref.isoformat() if user.wake_time_pref else None,
            "theme": appearance_dict["theme"],
            "appearance": appearance_dict,
            "profile": {
                "assistant_tone": tone,
            },
            "notifications": notif_prefs,
            "focus_mode": focus_dict,
            "storage": storage,
            "planned_controls": _planned_controls(),
            "requires_restart": False,
        }

    appearance = get_or_create_appearance(db, user.id)
    notif_prefs = interrupt_service.get_notification_preferences(db, user.id)
    focus_row, _released = interrupt_service.get_focus_mode(db, user.id)
    tone = get_assistant_tone(db, user.id)
    eff_spoken = user.spoken_language or user.language

    return {
        "account_id": user.id,
        "name": user.name,
        "email": user.email,
        "language": user.language,
        "spoken_language": eff_spoken,
        "direction": locale_service.voice_for_language(user.language)["direction"],
        "voice": locale_service.voice_for_language(eff_spoken),
        "formatting": locale_service.locale_formatting_rules(user.language),
        "wake_time_pref": user.wake_time_pref.isoformat() if user.wake_time_pref else None,
        # Top-level theme kept for backward-compatible ThemeContext / `/user/settings` callers
        "theme": appearance.theme_id,
        "appearance": serialize_appearance(appearance),
        "profile": {
            "assistant_tone": tone,
        },
        "notifications": notif_prefs,
        "focus_mode": interrupt_service.serialize_focus_mode(focus_row),
        "storage": storage,
        "planned_controls": _planned_controls(),
        "requires_restart": False,
    }


def update_settings(
    db: Session,
    user: User,
    updates: dict[str, Any],
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    """Validate and persist every wired setting with ZERO silent drops (FR-SET-02, 03, 05, 06, 09)."""
    ws_events: list[tuple[str, dict[str, Any]]] = []
    now = _utcnow_naive()

    person_data_keys = (
        "theme",
        "orb_material",
        "orb_palette",
        "text_size",
        "reduce_motion",
        "orb_material_override",
        "orb_palette_override",
        "assistant_tone",
        "notifications",
        "focus_mode",
    )
    if user.storage_mode == "device":
        blocked = [k for k in person_data_keys if k in updates and updates[k] is not None]
        if blocked:
            raise ValueError(
                f"Account is in local device storage mode; preference keys {blocked} must be saved in the "
                "encrypted device database rather than on the server."
            )
        if "name" in updates and updates["name"] is not None:
            cleaned = str(updates["name"]).strip()
            if not cleaned:
                raise ValueError("Display name cannot be empty.")
            user.name = cleaned[:255]
        if "language" in updates and updates["language"] is not None:
            lang = str(updates["language"]).strip().lower()
            if lang not in ALLOWED_LANGUAGES:
                raise ValueError(f"Unsupported language '{lang}'. Supported: {ALLOWED_LANGUAGES}")
            prev_lang = user.language
            user.language = lang
            # FR-ONB-17: follow interface language into voice automatically unless spoken_language was explicitly decoupled
            if "spoken_language" not in updates and (user.spoken_language is None or user.spoken_language == prev_lang):
                user.spoken_language = lang
        if "spoken_language" in updates and updates["spoken_language"] is not None:
            sl = str(updates["spoken_language"]).strip().lower()
            if sl not in ALLOWED_LANGUAGES:
                raise ValueError(f"Unsupported spoken_language '{sl}'. Supported: {ALLOWED_LANGUAGES}")
            user.spoken_language = sl
        if "wake_time_pref" in updates and updates["wake_time_pref"] is not None:
            raw_wt = str(updates["wake_time_pref"]).strip()
            parts = raw_wt.split(":")
            if len(parts) not in (2, 3):
                raise ValueError("wake_time_pref must use HH:MM or HH:MM:SS format")
            try:
                hours = int(parts[0])
                minutes = int(parts[1])
                seconds = int(parts[2]) if len(parts) == 3 else 0
                user.wake_time_pref = datetime.time(hours, minutes, seconds)
            except Exception as exc:
                raise ValueError("wake_time_pref must use valid HH:MM or HH:MM:SS values") from exc
        db.commit()
        db.refresh(user)
        full = get_full_settings(db, user)
        ws_events.append(("settings_updated", {"account_id": user.id, "language": full["language"]}))
        return full, ws_events

    appearance = get_or_create_appearance(db, user.id)

    if "name" in updates and updates["name"] is not None:
        cleaned = str(updates["name"]).strip()
        if not cleaned:
            raise ValueError("Display name cannot be empty.")
        user.name = cleaned[:255]

    if "language" in updates and updates["language"] is not None:
        lang = str(updates["language"]).strip().lower()
        if lang not in ALLOWED_LANGUAGES:
            raise ValueError(f"Unsupported language '{lang}'. Supported: {ALLOWED_LANGUAGES}")
        prev_lang = user.language
        user.language = lang
        # FR-ONB-17: changing language in Settings updates words, voice, and direction together immediately
        if "spoken_language" not in updates and (user.spoken_language is None or user.spoken_language == prev_lang):
            user.spoken_language = lang

    if "spoken_language" in updates and updates["spoken_language"] is not None:
        sl = str(updates["spoken_language"]).strip().lower()
        if sl not in ALLOWED_LANGUAGES:
            raise ValueError(f"Unsupported spoken_language '{sl}'. Supported: {ALLOWED_LANGUAGES}")
        user.spoken_language = sl

    if "wake_time_pref" in updates and updates["wake_time_pref"] is not None:
        raw_wt = str(updates["wake_time_pref"]).strip()
        parts = raw_wt.split(":")
        if len(parts) not in (2, 3):
            raise ValueError("wake_time_pref must use HH:MM or HH:MM:SS format")
        try:
            hours = int(parts[0])
            minutes = int(parts[1])
            seconds = int(parts[2]) if len(parts) == 3 else 0
            user.wake_time_pref = datetime.time(hours, minutes, seconds)
        except Exception as exc:
            raise ValueError("wake_time_pref must use valid HH:MM or HH:MM:SS values") from exc

    if "theme" in updates and updates["theme"] is not None:
        th = str(updates["theme"]).strip()
        if th not in ALLOWED_THEMES:
            raise ValueError(f"Unsupported theme '{th}'. Allowed: {ALLOWED_THEMES}")
        appearance.theme_id = th
        appearance.updated_at = now

    if "orb_material" in updates and updates["orb_material"] is not None:
        mat = str(updates["orb_material"]).strip().lower()
        if mat not in ALLOWED_MATERIALS:
            raise ValueError(f"Unsupported orb_material '{mat}'. Allowed: {ALLOWED_MATERIALS}")
        appearance.material = mat
        appearance.updated_at = now

    if "orb_palette" in updates and updates["orb_palette"] is not None:
        pal = str(updates["orb_palette"]).strip().lower()
        if pal not in ALLOWED_PALETTES:
            raise ValueError(f"Unsupported orb_palette '{pal}'. Allowed: {ALLOWED_PALETTES}")
        appearance.palette = pal
        appearance.updated_at = now

    if "text_size" in updates and updates["text_size"] is not None:
        ts = str(updates["text_size"]).strip().lower()
        if ts not in ALLOWED_TEXT_SIZES:
            raise ValueError(f"Unsupported text_size '{ts}'. Allowed: {ALLOWED_TEXT_SIZES}")
        appearance.text_size = ts
        appearance.updated_at = now

    if "reduce_motion" in updates and updates["reduce_motion"] is not None:
        appearance.reduce_motion = bool(updates["reduce_motion"])
        appearance.updated_at = now

    if "orb_material_override" in updates:
        ov_m = updates["orb_material_override"]
        if ov_m is None or ov_m == "":
            appearance.orb_material_override = None
        else:
            mat = str(ov_m).strip().lower()
            if mat not in ALLOWED_MATERIALS:
                raise ValueError(f"Unsupported orb_material_override '{mat}'.")
            appearance.orb_material_override = mat
        appearance.updated_at = now

    if "orb_palette_override" in updates:
        ov_p = updates["orb_palette_override"]
        if ov_p is None or ov_p == "":
            appearance.orb_palette_override = None
        else:
            pal = str(ov_p).strip().lower()
            if pal not in ALLOWED_PALETTES:
                raise ValueError(f"Unsupported orb_palette_override '{pal}'.")
            appearance.orb_palette_override = pal
        appearance.updated_at = now

    db.commit()
    db.refresh(user)
    db.refresh(appearance)

    if "assistant_tone" in updates and updates["assistant_tone"] is not None:
        set_assistant_tone(db, user.id, str(updates["assistant_tone"]))

    if "notifications" in updates and updates["notifications"] is not None:
        notif_dict = dict(updates["notifications"])
        bad_keys = [k for k in notif_dict if k not in ALLOWED_INTERRUPT_CLASSES]
        if bad_keys:
            raise ValueError(
                f"Notification preferences only accept the three interrupt classes {ALLOWED_INTERRUPT_CLASSES}; got {bad_keys}"
            )
        interrupt_service.set_notification_preferences(db, user.id, notif_dict)

    if "focus_mode" in updates and updates["focus_mode"] is not None:
        fm = updates["focus_mode"]
        on = bool(fm.get("on"))
        dur = fm.get("duration_minutes")
        row, released = interrupt_service.set_focus_mode(
            db,
            account_id=user.id,
            is_active=on,
            duration_minutes=int(dur) if (on and dur) else None,
        )
        legacy_focus_mode.toggle_focus_mode(is_active=row.on, duration_minutes=int(dur) if (on and dur) else None)
        ws_events.append((
            "focus_mode_updated",
            {
                "is_active": row.on,
                "priority_boost": row.priority_boost,
                "released_count": len(released),
            },
        ))

    full = get_full_settings(db, user)
    ws_events.append((
        "settings_updated",
        {
            "account_id": user.id,
            "language": full["language"],
            "appearance": full["appearance"],
            "assistant_tone": full["profile"]["assistant_tone"],
            "notifications": full["notifications"],
            "focus_mode": full["focus_mode"],
        },
    ))
    return full, ws_events


# ---------------------------------------------------------------------------
# Storage Transparency & Confirmed Storage Move (FR-SET-04, FR-SET-07, AC-SET-03)
# ---------------------------------------------------------------------------

def _account_row_counts(db: Session, account_id: int) -> dict[str, int]:
    task_ids_q = db.query(Task.id).filter(Task.user_id == account_id)
    return {
        "tasks": db.query(Task).filter(Task.user_id == account_id).count(),
        "sub_blocks": db.query(SubBlock).filter(SubBlock.task_id.in_(task_ids_q)).count(),
        "task_drafts": db.query(TaskDraft).filter(TaskDraft.user_id == account_id).count(),
        "day_records": db.query(DayRecord).filter(DayRecord.account_id == account_id).count(),
        "profile_fields": db.query(ProfileField).filter(ProfileField.account_id == account_id).count(),
        "energy_calibration_logs": db.query(EnergyCalibrationLog).filter(EnergyCalibrationLog.account_id == account_id).count(),
        "notification_preferences": db.query(NotificationPreference).filter(NotificationPreference.account_id == account_id).count(),
        "interrupt_events": db.query(InterruptEvent).filter(InterruptEvent.account_id == account_id).count(),
        "bubble_queue_items": db.query(BubbleQueueItem).filter(BubbleQueueItem.account_id == account_id).count(),
        "sync_queue_items": db.query(SyncQueueItem).filter(SyncQueueItem.account_id == account_id).count(),
        "dismissal_records": db.query(DismissalRecord).filter(DismissalRecord.account_id == account_id).count(),
        "source_links": db.query(SourceLink).filter(SourceLink.account_id == account_id).count(),
        "assistant_proposals": db.query(AssistantProposal).filter(AssistantProposal.account_id == account_id).count(),
        "chat_messages": db.query(ChatHistoryMessage).filter(ChatHistoryMessage.user_id == account_id).count(),
        "integration_tokens": db.query(IntegrationToken).filter(IntegrationToken.user_id == account_id).count(),
        "orb_devices": db.query(OrbDevice).filter(OrbDevice.user_id == account_id).count(),
    }


def get_storage_transparency(db: Session, user: User) -> dict[str, Any]:
    """FR-SET-04 / AC-SET-03 / FR-ACC-05..09: live statement of where data lives, what leaves device, and what is encrypted."""
    from app.services import storage_service

    overview = storage_service.get_storage_overview(db, user)
    dialect = db.get_bind().dialect.name if db.get_bind() is not None else "unknown"
    is_local = user.storage_mode == "device"
    db_engine = (
        "Encrypted SQLite database on this device (AES-256-GCM; key in OS platform keystore)"
        if is_local
        else ("PostgreSQL (dopapal_db on backend server)" if dialect == "postgresql" else f"{dialect.upper()} database")
    )

    return {
        **overview,
        "current_mode": user.storage_mode,
        "database_location": db_engine,
        "record_counts": _account_row_counts(db, user.id),
        "what_is_not_encrypted": [
            "Server PostgreSQL row contents rely on host/volume encryption when using server mode (switch to local mode for client-held AES-256-GCM encryption at rest).",
            "UI convenience preferences in desktop renderer storage (such as language picker cache) are not encrypted.",
        ],
    }


def handle_storage_move(
    db: Session,
    user: User,
    *,
    target: str,
    confirm: bool = False,
    acknowledged_consequences: bool = False,
) -> dict[str, Any]:
    """FR-SET-07 / FR-ACC-08: requires explicit confirmation and delegates to verified copy->verify->flip->purge endpoints."""
    from app.services import storage_service

    if not confirm:
        raise ValueError("Storage move requires explicit confirmation (confirm=true) before any data is written.")
    if target == "device":
        return storage_service.start_move_server_to_device(
            db,
            user,
            confirm=True,
            acknowledged_consequences=acknowledged_consequences,
        )
    if target == "server":
        raise ValueError(
            "Moving from device to server must upload and verify the encrypted device snapshot via "
            "POST /api/v1/storage/move/device-to-server/start."
        )
    raise ValueError(
        "Unsupported storage move target. Use 'device' (via /api/v1/storage/move/server-to-device/start) "
        "or 'server' (via /api/v1/storage/move/device-to-server/start)."
    )


# ---------------------------------------------------------------------------
# Account Export & Deletion (FR-SET-08, AC-SET-04, FR-ACC-11, FR-ACC-13)
# ---------------------------------------------------------------------------

def export_account_data(db: Session, user: User) -> dict[str, Any]:
    """FR-SET-08 / FR-ACC-11: complete account export scoped strictly to `user.id`, never leaking OAuth secrets."""
    appearance = get_or_create_appearance(db, user.id)
    tasks = db.query(Task).filter(Task.user_id == user.id).order_by(Task.id.asc()).all()
    drafts = db.query(TaskDraft).filter(TaskDraft.user_id == user.id).order_by(TaskDraft.created_at.asc()).all()
    days = db.query(DayRecord).filter(DayRecord.account_id == user.id).order_by(DayRecord.day.asc()).all()
    profiles = db.query(ProfileField).filter(ProfileField.account_id == user.id).all()
    notifs = interrupt_service.get_notification_preferences(db, user.id)
    focus_row, _ = interrupt_service.get_focus_mode(db, user.id)
    queue_items = db.query(SyncQueueItem).filter(SyncQueueItem.account_id == user.id).all()
    dismissals = db.query(DismissalRecord).filter(DismissalRecord.account_id == user.id).all()
    links = db.query(SourceLink).filter(SourceLink.account_id == user.id).all()
    proposals = db.query(AssistantProposal).filter(AssistantProposal.account_id == user.id).all()
    chats = db.query(ChatHistoryMessage).filter(ChatHistoryMessage.user_id == user.id).order_by(ChatHistoryMessage.id.asc()).all()
    integrations = db.query(IntegrationToken).filter(IntegrationToken.user_id == user.id).all()
    settings_rows = db.query(AccountSetting).filter(AccountSetting.account_id == user.id).all()

    payload = {
        "schema_version": "dopapal-export-v1.4",
        "exported_at": _utcnow_naive().isoformat() + "Z",
        "account": {
            "account_id": user.id,
            "email": user.email,
            "name": user.name,
            "language": user.language,
            "wake_time_pref": user.wake_time_pref.isoformat() if user.wake_time_pref else None,
        },
        "appearance": serialize_appearance(appearance),
        "settings": {r.key: r.value for r in settings_rows},
        "profile_fields": [
            {"facet": p.facet, "value": p.value, "source": p.source, "recorded_at": p.recorded_at.isoformat() if p.recorded_at else None}
            for p in profiles
        ],
        "notification_preferences": notifs,
        "focus_mode": interrupt_service.serialize_focus_mode(focus_row),
        "connected_services": [
            {"provider": it.provider, "expires_at": it.expires_at.isoformat() if it.expires_at else None}
            for it in integrations
        ],
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "status": t.status,
                "source_type": t.source_type,
                "deadline": t.deadline.isoformat() if t.deadline else None,
                "hard_deadline": bool(t.hard_deadline),
                "estimated_hours": t.estimated_hours,
                "energy_price": t.energy_price,
                "intensity_class": t.intensity_class,
                "interest_tag": t.interest_tag,
                "external_provider": t.external_provider,
                "external_id": t.external_id,
                "sub_blocks": [
                    {
                        "id": sb.id,
                        "sequence": sb.sequence,
                        "title": sb.title,
                        "duration_minutes": sb.duration_minutes,
                        "scheduled_date": sb.scheduled_date.isoformat() if sb.scheduled_date else None,
                        "status": sb.status,
                        "actual_cost": sb.actual_cost,
                    }
                    for sb in sorted(t.sub_blocks or [], key=lambda b: b.sequence)
                ],
            }
            for t in tasks
        ],
        "task_drafts": [
            {"id": d.id, "title": d.title, "status": d.status, "deadline": d.deadline.isoformat() if d.deadline else None, "estimated_hours": d.estimated_hours}
            for d in drafts
        ],
        "day_records": [day_service.serialize_day_record(d) for d in days],
        "sync_queue_items": [
            {"item_id": q.item_id, "provider": q.provider, "external_id": q.external_id, "title": q.title, "state": q.state}
            for q in queue_items
        ],
        "dismissal_records": [
            {"provider": d.provider, "external_id": d.external_id, "reason": d.reason}
            for d in dismissals
        ],
        "source_links": [
            {"task_id": l.task_id, "provider": l.provider, "external_id": l.external_id}
            for l in links
        ],
        "assistant_proposals": [
            {"proposal_id": p.proposal_id, "tool_name": p.tool_name, "summary": p.summary, "state": p.state}
            for p in proposals
        ],
        "chat_messages": [
            {"id": m.id, "role": m.role, "content": m.content, "mode": m.mode, "created_at": m.created_at.isoformat() if m.created_at else None}
            for m in chats
        ],
    }
    raw_bytes = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    payload["counts"] = _account_row_counts(db, user.id)
    payload["sha256"] = digest
    return payload


def get_deletion_preview(db: Session, user: User) -> dict[str, Any]:
    """FR-SET-08 / FR-ACC-13: state explicitly what account deletion deletes and what it cannot delete."""
    counts = _account_row_counts(db, user.id)
    connected = sorted({
        r.provider
        for r in db.query(IntegrationToken.provider).filter(IntegrationToken.user_id == user.id).all()
    })
    return {
        "account_id": user.id,
        "email": user.email,
        "storage_mode": user.storage_mode,
        "confirmation_phrase": DELETE_CONFIRMATION_PHRASE,
        "backups_purged_within_days": 30,
        "device_copy_separate_step": {
            "required_if_local_copy_exists": True,
            "summary": (
                "Deleting your account removes the server record immediately (and encrypted server backups within 30 days). "
                "Your encrypted local device database and platform keystore key are NEVER silently erased by the server — "
                "use the separate 'Delete device copy' step on your desktop app if you want to remove the local file too (FR-ACC-11)."
            ),
        },
        "will_delete": {
            "summary": "Permanently deletes your DopaPal account record and every account-owned row stored in DopaPal.",
            "counts": counts,
            "categories": [
                f"Account record ({user.email}), appearance, profile facets, and settings",
                f"{counts['tasks']} task(s), {counts['sub_blocks']} sub-block(s), and {counts['task_drafts']} capture draft(s)",
                f"{counts['day_records']} day record(s) and {counts['energy_calibration_logs']} energy calibration log(s)",
                f"{counts['sync_queue_items']} sync queue item(s), {counts['dismissal_records']} dismissal record(s), and {counts['source_links']} source link(s)",
                f"{counts['assistant_proposals']} assistant proposal(s) and {counts['chat_messages']} conversation message(s)",
                f"{counts['integration_tokens']} stored OAuth token(s) and {counts['orb_devices']} paired Orb device record(s)",
            ],
        },
        "cannot_delete": [
            "Tasks, events, pages, or issues already stored inside external services ("
            + (", ".join(p.title() for p in connected) if connected else "Google, Notion, Jira")
            + ") — DopaPal never deletes your external workspace items when deleting your DopaPal account.",
            "Any JSON export files you already downloaded to your computer.",
            "External OAuth app grants on Google/Notion/Jira's own account security pages (revoke them there if desired).",
        ],
    }


def delete_account_permanently(
    db: Session,
    user: User,
    *,
    confirm: bool,
    confirmation_phrase: str,
) -> dict[str, Any]:
    """FR-SET-08 / FR-ACC-13: delete all account-owned rows atomically after explicit confirmation."""
    if not confirm or (confirmation_phrase or "").strip() != DELETE_CONFIRMATION_PHRASE:
        raise ValueError(
            f"Account deletion requires confirm=true and confirmation_phrase='{DELETE_CONFIRMATION_PHRASE}'."
        )

    aid = user.id
    preview = get_deletion_preview(db, user)
    task_ids = [r[0] for r in db.query(Task.id).filter(Task.user_id == aid).all()]

    # Delete account-scoped rows explicitly inside one transaction so both PostgreSQL and SQLite
    # clean every table deterministically regardless of foreign-key pragma settings.
    db.query(StorageMoveJournal).filter(StorageMoveJournal.account_id == aid).delete(synchronize_session=False)
    db.query(OnboardingAnswer).filter(OnboardingAnswer.account_id == aid).delete(synchronize_session=False)
    db.query(OnboardingSession).filter(OnboardingSession.account_id == aid).delete(synchronize_session=False)
    db.query(AccountSession).filter(AccountSession.account_id == aid).delete(synchronize_session=False)
    db.query(AccountCredential).filter(AccountCredential.account_id == aid).delete(synchronize_session=False)
    db.query(AccountSetting).filter(AccountSetting.account_id == aid).delete(synchronize_session=False)
    db.query(AccountAppearance).filter(AccountAppearance.account_id == aid).delete(synchronize_session=False)
    db.query(PPLedgerEntry).filter(PPLedgerEntry.account_id == aid).delete(synchronize_session=False)
    db.query(PropagationJob).filter(PropagationJob.account_id == aid).delete(synchronize_session=False)
    db.query(TaskMoveRecord).filter(TaskMoveRecord.account_id == aid).delete(synchronize_session=False)
    db.query(SpreadProposal).filter(SpreadProposal.account_id == aid).delete(synchronize_session=False)
    db.query(AssistantProposal).filter(AssistantProposal.account_id == aid).delete(synchronize_session=False)
    db.query(AssistantConversation).filter(AssistantConversation.account_id == aid).delete(synchronize_session=False)
    db.query(SourceLink).filter(SourceLink.account_id == aid).delete(synchronize_session=False)
    db.query(DismissalRecord).filter(DismissalRecord.account_id == aid).delete(synchronize_session=False)
    db.query(SyncQueueItem).filter(SyncQueueItem.account_id == aid).delete(synchronize_session=False)
    db.query(SyncRun).filter(SyncRun.account_id == aid).delete(synchronize_session=False)
    db.query(BubbleQueueItem).filter(BubbleQueueItem.account_id == aid).delete(synchronize_session=False)
    db.query(FocusModeRecord).filter(FocusModeRecord.account_id == aid).delete(synchronize_session=False)
    db.query(NotificationPreference).filter(NotificationPreference.account_id == aid).delete(synchronize_session=False)
    db.query(InterruptEvent).filter(InterruptEvent.account_id == aid).delete(synchronize_session=False)
    db.query(DayResizeProposal).filter(DayResizeProposal.account_id == aid).delete(synchronize_session=False)
    db.query(EnergyCalibrationLog).filter(EnergyCalibrationLog.account_id == aid).delete(synchronize_session=False)
    db.query(ProfileField).filter(ProfileField.account_id == aid).delete(synchronize_session=False)
    db.query(DayRecord).filter(DayRecord.account_id == aid).delete(synchronize_session=False)
    db.query(DoorAlertLog).filter(DoorAlertLog.user_id == aid).delete(synchronize_session=False)
    db.query(ChecklistItem).filter(ChecklistItem.user_id == aid).delete(synchronize_session=False)
    db.query(OrbDevice).filter(OrbDevice.user_id == aid).delete(synchronize_session=False)
    db.query(PendingAgentAction).filter(PendingAgentAction.user_id == aid).delete(synchronize_session=False)
    db.query(TaskDraft).filter(TaskDraft.user_id == aid).delete(synchronize_session=False)
    db.query(UserMemory).filter(UserMemory.user_id == aid).delete(synchronize_session=False)
    db.query(ChatHistoryMessage).filter(ChatHistoryMessage.user_id == aid).delete(synchronize_session=False)
    db.query(IntegrationToken).filter(IntegrationToken.user_id == aid).delete(synchronize_session=False)
    db.query(Reward).filter(Reward.user_id == aid).delete(synchronize_session=False)
    db.query(StateLog).filter(StateLog.user_id == aid).delete(synchronize_session=False)
    if task_ids:
        db.query(SubBlock).filter(SubBlock.task_id.in_(task_ids)).delete(synchronize_session=False)
    db.query(Task).filter(Task.user_id == aid).delete(synchronize_session=False)
    db.query(User).filter(User.id == aid).delete(synchronize_session=False)
    db.commit()

    return {
        "deleted": True,
        "deleted_account_id": aid,
        "deleted_counts": preview["will_delete"]["counts"],
        "cannot_delete": preview["cannot_delete"],
    }
