"""Focus Orb (Phase 1 & Phase 2) orchestration: 5-state engine, pairing auth, I'm Stuck re-router, RFID & Door Node."""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.orb import ChecklistItem, DoorAlertLog, OrbDevice
from app.models.state import StateLog
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import focus_mode, reward_service, task_service
from app.services.ai.schemas import SegmentationInput, SourceType
from app.services.speech_to_text import speech_to_text_service
from app.services.tts_service import store_audio_clip, synthesize_cue_wav, synthesize_speech_wav

logger = logging.getLogger(__name__)

VALID_ORB_STATES = frozenset({
    "idle",
    "surplus_focus",
    "paused",
    "overtime_alarm",
    "voice_ingestion",
    "arcade_payout",
    "session_complete",
})


def firmware_state_for(orb_state: str, is_running: bool = False) -> str:
    """Map backend Orb states cleanly to firmware OLED/state-machine states."""
    mapping = {
        "idle": "idle",
        "surplus_focus": "focusing",
        "overtime_alarm": "focusing",
        "paused": "paused",
        "arcade_payout": "step_complete",
        "session_complete": "session_complete",
        "voice_ingestion": "focusing" if is_running else "idle",
    }
    return mapping.get(orb_state or "idle", "idle")


_VOICE_COMMAND_PHRASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("more_time", ("more time", "add time", "five more", "5 more", "extend",
                   "وقت اكتر", "وقت أكثر", "زود وقت", "دقيقة كمان")),
    ("pause", ("pause", "hold on", "wait", "استنى", "استني", "وقف", "بريك")),
    ("resume", ("resume", "continue", "keep going", "كمل", "نكمل", "ارجع")),
    ("next", ("next step", "next", "skip", "بعده", "التالي", "عدي")),
    ("done", ("done", "finished", "complete", "خلصت", "تم", "انتهيت")),
    ("help", ("i'm stuck", "im stuck", "help me", "help", "stuck",
              "ساعدني", "مش عارف", "وقفت")),
    ("end", ("end session", "stop session", "finish session", "end", "stop",
             "اقفل", "انهي", "خلص الجلسة")),
    ("start", ("start", "begin", "focus", "let's go", "lets go",
               "ابدأ", "ابدا", "يلا", "نبدأ")),
)


def _normalize_command_text(raw: str) -> str:
    import re

    lowered = (raw or "").strip().lower()
    lowered = re.sub(r"[أإآ]", "ا", lowered)
    lowered = lowered.replace("ى", "ي").replace("ة", "ه")
    lowered = re.sub(r"[^\w\s\u0600-\u06FF']", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def recognize_voice_command(transcript: str) -> Optional[str]:
    """Match a short spoken/text transcript to one of the 8 Focus Orb voice commands."""
    import re

    text = _normalize_command_text(transcript)
    if not text:
        return None
    best: Optional[tuple[int, str]] = None
    for command, phrases in _VOICE_COMMAND_PHRASES:
        for phrase in phrases:
            needle = _normalize_command_text(phrase)
            if not needle:
                continue
            if re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", text):
                if best is None or len(needle) > best[0]:
                    best = (len(needle), command)
    return best[1] if best else None


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_device_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def normalize_rfid_uid(uid: Optional[str]) -> str:
    cleaned = "".join(ch for ch in (uid or "").upper() if ch.isalnum())
    if not cleaned:
        return ""
    if len(cleaned) % 2 == 0 and len(cleaned) >= 4:
        return ":".join(cleaned[i:i + 2] for i in range(0, len(cleaned), 2))
    return cleaned


def _is_quiet_hours_now(device: Optional[OrbDevice]) -> bool:
    if not device or not device.quiet_hours_enabled:
        return False
    now_hhmm = datetime.now().strftime("%H:%M")
    start = device.quiet_start or "22:00"
    end = device.quiet_end or "07:00"
    if start <= end:
        return start <= now_hhmm <= end
    return now_hhmm >= start or now_hhmm <= end


def compute_led_profile(orb_state: str, device: Optional[OrbDevice] = None) -> dict[str, Any]:
    """Build hardware/simulator LED parameters respecting non-strobe safety and quiet hours."""
    raw_cap = int(device.brightness_limit if device else 80)
    capped_brightness = max(5, min(100, raw_cap))
    quiet_now = _is_quiet_hours_now(device)
    muted = bool(device.alerts_muted) if device else False
    if quiet_now:
        capped_brightness = min(capped_brightness, 20)
    if device and not device.presence_active and orb_state == "idle":
        capped_brightness = min(capped_brightness, 10)

    profiles = {
        "idle": {"pattern": "off_dim", "color": "#1e293b", "hz": 0.0, "strobe": False},
        "surplus_focus": {"pattern": "cyan_breathing", "color": "#27dddf", "hz": 0.2, "strobe": False},
        "paused": {"pattern": "amber_soft", "color": "#fbbf24", "hz": 0.0, "strobe": False},
        "overtime_alarm": {"pattern": "amber_pulse", "color": "#f59e0b", "hz": 0.5, "strobe": False},
        "voice_ingestion": {"pattern": "violet_chase", "color": "#8b5cf6", "hz": 1.0, "strobe": False},
        "arcade_payout": {"pattern": "rainbow_spin", "color": "#51cf66", "hz": 1.2, "strobe": False},
        "session_complete": {"pattern": "rainbow_spin", "color": "#51cf66", "hz": 0.8, "strobe": False},
    }
    base = dict(profiles.get(orb_state, profiles["idle"]))
    base["brightness"] = capped_brightness
    base["quiet_hours_active"] = quiet_now
    base["alerts_muted"] = muted or quiet_now
    return base


def get_or_create_primary_orb(db: Session, user_id: int) -> OrbDevice:
    """Return user's primary Focus Orb device, provisioning a default virtual device if needed."""
    orb = (
        db.query(OrbDevice)
        .filter(OrbDevice.user_id == user_id, OrbDevice.device_type == "focus_orb")
        .order_by(OrbDevice.id.asc())
        .first()
    )
    if orb:
        return orb

    raw_tok = f"dopapal_orb_{secrets.token_urlsafe(24)}"
    orb = OrbDevice(
        user_id=user_id,
        name="Focus Orb #1",
        device_type="focus_orb",
        token_hash=hash_device_token(raw_tok),
        token_hint=f"...{raw_tok[-6:]}",
        is_online=False,
        current_state="idle",
    )
    db.add(orb)
    db.commit()
    db.refresh(orb)
    return orb


def pair_device(
    db: Session,
    user_id: int,
    name: str = "Focus Orb",
    device_type: str = "focus_orb",
) -> tuple[OrbDevice, str]:
    """Generate a new paired hardware token for an ESP32 Focus Orb or Door Node."""
    raw_token = f"dopapal_{'door' if device_type == 'door_node' else 'orb'}_{secrets.token_urlsafe(24)}"
    device = OrbDevice(
        user_id=user_id,
        name=(name or "Focus Orb").strip()[:120],
        device_type="door_node" if device_type == "door_node" else "focus_orb",
        token_hash=hash_device_token(raw_token),
        token_hint=f"...{raw_token[-6:]}",
        is_online=False,
        current_state="idle",
    )
    db.add(device)
    db.commit()
    db.refresh(device)
    return device, raw_token


def authenticate_device_token(db: Session, raw_token: Optional[str]) -> Optional[OrbDevice]:
    if not raw_token:
        return None
    token_clean = raw_token.removeprefix("Bearer ").strip()
    if not token_clean:
        return None
    digest = hash_device_token(token_clean)
    device = db.query(OrbDevice).filter(OrbDevice.token_hash == digest).first()
    if device:
        device.is_online = True
        device.last_seen_at = _utcnow_naive()
        db.commit()
        db.refresh(device)
    return device


def serialize_device(device: OrbDevice) -> dict[str, Any]:
    return {
        "id": device.id,
        "name": device.name,
        "device_type": device.device_type,
        "token_hint": device.token_hint,
        "is_online": device.is_online,
        "last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None,
        "current_state": device.current_state,
        "brightness_limit": device.brightness_limit,
        "quiet_hours_enabled": device.quiet_hours_enabled,
        "quiet_start": device.quiet_start,
        "quiet_end": device.quiet_end,
        "alerts_muted": device.alerts_muted,
        "presence_active": device.presence_active,
        "active_sub_block_id": device.active_sub_block_id,
        "last_spoken_tip": device.last_spoken_tip,
    }


def serialize_checklist_item(item: ChecklistItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "name": item.name,
        "rfid_uid": item.rfid_uid,
        "is_armed": item.is_armed,
        "is_scanned": item.is_scanned,
        "last_scanned_at": item.last_scanned_at.isoformat() if item.last_scanned_at else None,
    }


def get_checklist_summary(db: Session, user_id: int) -> dict[str, Any]:
    items = (
        db.query(ChecklistItem)
        .filter(ChecklistItem.user_id == user_id)
        .order_by(ChecklistItem.id.asc())
        .all()
    )
    armed = [i for i in items if i.is_armed]
    scanned = [i for i in armed if i.is_scanned]
    missing = [i for i in armed if not i.is_scanned]
    return {
        "items": [serialize_checklist_item(i) for i in items],
        "armed_count": len(armed),
        "scanned_count": len(scanned),
        "missing_items": [{"id": i.id, "name": i.name, "rfid_uid": i.rfid_uid} for i in missing],
        "all_clear": len(armed) == 0 or len(missing) == 0,
    }


def get_orb_snapshot(
    db: Session,
    user_id: int,
    device: Optional[OrbDevice] = None,
) -> dict[str, Any]:
    """Build the authoritative DB-backed Orb & Desktop mirror snapshot."""
    orb = device or get_or_create_primary_orb(db, user_id)

    last_log = (
        db.query(StateLog)
        .filter(StateLog.user_id == user_id)
        .order_by(StateLog.id.desc())
        .first()
    )
    state_score = float(last_log.computed_state_score) if last_log else 75.0
    # FR-INT-06/10 & FR-SET-06/09: read server-persisted focus mode, appearance, and profile tone authoritatively
    from app.services import interrupt_service, settings_service
    focus_row, _released = interrupt_service.get_focus_mode(db, account_id=user_id)
    focus_active = bool(focus_row.on)
    appearance_row = settings_service.get_or_create_appearance(db, user_id)
    assistant_tone = settings_service.get_assistant_tone(db, user_id)

    scored_blocks = task_service.get_ranked_pending_blocks(db, user_id, state_score)
    focus_multiplier = focus_row.priority_boost if focus_row.on else 1.0
    if focus_multiplier != 1.0 and scored_blocks:
        scored_blocks = sorted(
            [(sb, round(score * focus_multiplier, 4)) for sb, score in scored_blocks],
            key=lambda item: item[1],
            reverse=True,
        )

    primary_payload: Optional[dict[str, Any]] = None
    if scored_blocks:
        top_sb, top_score = scored_blocks[0]
        # Prefer explicitly active sub-block if still pending
        if orb.active_sub_block_id:
            for sb, score in scored_blocks:
                if sb.id == orb.active_sub_block_id:
                    top_sb, top_score = sb, score
                    break

        siblings = sorted(top_sb.task.sub_blocks or [], key=lambda b: b.sequence)
        step_index = next((idx + 1 for idx, b in enumerate(siblings) if b.id == top_sb.id), 1)
        primary_payload = {
            "sub_block_id": top_sb.id,
            "task_id": top_sb.task_id,
            "task_title": top_sb.task.title,
            "block_title": top_sb.title or top_sb.task.title,
            "duration_minutes": top_sb.duration_minutes,
            "pinch_score": round(top_score, 2),
            "interest_tag": top_sb.task.interest_tag,
            "step_index": step_index,
            "total_steps": max(1, len(siblings)),
        }

    # Compute real-time remaining seconds & auto overtime check
    now = _utcnow_naive()
    remaining_seconds: Optional[int] = None
    is_running = False
    is_overtime = False
    orb_state = orb.current_state or "idle"

    if orb_state in {"surplus_focus", "overtime_alarm"} and orb.session_end_at:
        is_running = True
        remaining_seconds = int((orb.session_end_at - now).total_seconds())
        if remaining_seconds < 0:
            is_overtime = True
            if orb_state != "overtime_alarm":
                orb.current_state = "overtime_alarm"
                orb_state = "overtime_alarm"
                db.commit()
    elif orb_state == "paused":
        is_running = False
        remaining_seconds = orb.remaining_seconds_snapshot
    elif orb.remaining_seconds_snapshot is not None and primary_payload:
        remaining_seconds = orb.remaining_seconds_snapshot
    elif primary_payload:
        remaining_seconds = int(primary_payload["duration_minutes"]) * 60

    fw_state = firmware_state_for(orb_state, is_running=bool(orb.session_end_at))
    total_sec = (int(primary_payload["duration_minutes"]) * 60) if primary_payload else (25 * 60)
    progress_pct = 0
    if remaining_seconds is not None and total_sec > 0:
        elapsed = max(0, total_sec - max(0, int(remaining_seconds)))
        progress_pct = min(100, int((elapsed * 100) / total_sec))

    recent_alerts = (
        db.query(DoorAlertLog)
        .filter(DoorAlertLog.user_id == user_id)
        .order_by(DoorAlertLog.created_at.desc())
        .limit(5)
        .all()
    )

    return {
        "user_id": user_id,
        "orb_state": orb_state,
        "firmware_state": fw_state,
        "led_profile": compute_led_profile(orb_state, orb),
        "state_score": round(state_score, 1),
        "mode": "focused" if state_score >= 50.0 else "chill",
        "focus_mode_active": focus_active,
        "appearance": settings_service.serialize_appearance(appearance_row),
        "assistant_tone": assistant_tone,
        "device": serialize_device(orb),
        "primary_block": primary_payload,
        "oled": {
            "screen": fw_state,
            "task": (primary_payload["task_title"] if primary_payload else "DOPAPAL")[:23],
            "step": (primary_payload["block_title"] if primary_payload else "Ready")[:23],
            "step_index": primary_payload["step_index"] if primary_payload else 0,
            "step_count": primary_payload["total_steps"] if primary_payload else 0,
            "remaining_seconds": remaining_seconds if remaining_seconds is not None else 0,
            "progress_pct": progress_pct,
            "presence": bool(orb.presence_active),
            "mic": orb_state == "voice_ingestion",
        },
        "session": {
            "active_sub_block_id": orb.active_sub_block_id or (primary_payload["sub_block_id"] if primary_payload else None),
            "is_running": is_running,
            "is_paused": orb_state == "paused",
            "is_overtime": is_overtime,
            "remaining_seconds": remaining_seconds,
            "session_end_at": orb.session_end_at.isoformat() if orb.session_end_at else None,
        },
        "last_spoken_tip": orb.last_spoken_tip,
        "checklist": get_checklist_summary(db, user_id),
        "recent_door_alerts": [
            {
                "id": a.id,
                "event_type": a.event_type,
                "missing_items": a.missing_items_json or [],
                "alert_triggered": a.alert_triggered,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in recent_alerts
        ],
    }


def _cue_response(
    cue_name: str,
    text: str = "",
    *,
    account_id: Optional[int] = None,
    device_id: Optional[int] = None,
) -> dict[str, Any]:
    wav = synthesize_cue_wav(cue_name)
    clip_id = store_audio_clip(wav, account_id=account_id, device_id=device_id)
    return {
        "clip_id": clip_id,
        "audio_url": f"/orb/audio/{clip_id}",
        "engine": "cue_synth",
        "cue": cue_name,
        "spoken_text": text,
    }


def start_focus_session(
    db: Session,
    user_id: int,
    device: Optional[OrbDevice] = None,
    sub_block_id: Optional[int] = None,
    duration_minutes: Optional[int] = None,
) -> dict[str, Any]:
    orb = device or get_or_create_primary_orb(db, user_id)
    snap = get_orb_snapshot(db, user_id, orb)
    target_block_id = sub_block_id or (snap["primary_block"]["sub_block_id"] if snap["primary_block"] else None)

    if not target_block_id:
        orb.current_state = "idle"
        orb.active_sub_block_id = None
        orb.session_started_at = None
        orb.session_end_at = None
        db.commit()
        return {"snapshot": get_orb_snapshot(db, user_id, orb), "tts": None}

    sb = db.query(SubBlock).join(Task).filter(SubBlock.id == target_block_id, Task.user_id == user_id).first()
    mins = max(1, int(duration_minutes or (sb.duration_minutes if sb else 25)))
    now = _utcnow_naive()

    orb.current_state = "surplus_focus"
    orb.presence_active = True
    orb.active_sub_block_id = target_block_id
    orb.session_started_at = now
    orb.session_end_at = now + timedelta(minutes=mins)
    orb.remaining_seconds_snapshot = mins * 60
    db.commit()
    db.refresh(orb)
    return {
        "snapshot": get_orb_snapshot(db, user_id, orb),
        "tts": _cue_response("wake_blip", account_id=user_id, device_id=orb.id),
    }


def extend_overtime_time(
    db: Session,
    user_id: int,
    device: Optional[OrbDevice] = None,
    extra_minutes: int = 5,
) -> dict[str, Any]:
    orb = device or get_or_create_primary_orb(db, user_id)
    now = _utcnow_naive()
    extra = max(1, min(60, int(extra_minutes)))
    base = orb.session_end_at if (orb.session_end_at and orb.session_end_at > now) else now
    orb.session_end_at = base + timedelta(minutes=extra)
    orb.current_state = "surplus_focus"
    orb.remaining_seconds_snapshot = int((orb.session_end_at - now).total_seconds())
    db.commit()
    return {
        "snapshot": get_orb_snapshot(db, user_id, orb),
        "tts": _cue_response("wake_blip", account_id=user_id, device_id=orb.id),
    }


def trigger_overtime_alarm(
    db: Session,
    user_id: int,
    device: Optional[OrbDevice] = None,
) -> dict[str, Any]:
    orb = device or get_or_create_primary_orb(db, user_id)
    now = _utcnow_naive()
    orb.current_state = "overtime_alarm"
    orb.session_end_at = now - timedelta(seconds=1)
    orb.remaining_seconds_snapshot = -1
    orb.last_spoken_tip = "Time check: tap to complete or hold +5 min with zero guilt."
    db.commit()
    return {
        "snapshot": get_orb_snapshot(db, user_id, orb),
        "tts": None if (orb.alerts_muted or _is_quiet_hours_now(orb)) else _cue_response("overtime_chime", account_id=user_id, device_id=orb.id),
    }


def pause_focus_session(
    db: Session,
    user_id: int,
    device: Optional[OrbDevice] = None,
) -> dict[str, Any]:
    """Pause the active Focus Orb session while preserving remaining countdown seconds."""
    orb = device or get_or_create_primary_orb(db, user_id)
    now = _utcnow_naive()
    if orb.session_end_at:
        orb.remaining_seconds_snapshot = max(0, int((orb.session_end_at - now).total_seconds()))
    orb.current_state = "paused"
    orb.session_end_at = None
    db.commit()
    db.refresh(orb)
    return {
        "snapshot": get_orb_snapshot(db, user_id, orb),
        "tts": None if (orb.alerts_muted or _is_quiet_hours_now(orb)) else _cue_response("wake_blip", "Session paused", account_id=user_id, device_id=orb.id),
    }


def resume_focus_session(
    db: Session,
    user_id: int,
    device: Optional[OrbDevice] = None,
) -> dict[str, Any]:
    """Resume a paused Focus Orb session from its saved remaining countdown."""
    orb = device or get_or_create_primary_orb(db, user_id)
    snap = get_orb_snapshot(db, user_id, orb)
    remaining = orb.remaining_seconds_snapshot
    if remaining is None or remaining <= 0:
        primary = snap.get("primary_block")
        remaining = int(primary["duration_minutes"]) * 60 if primary else 25 * 60
    now = _utcnow_naive()
    orb.current_state = "surplus_focus"
    orb.presence_active = True
    orb.session_started_at = orb.session_started_at or now
    orb.session_end_at = now + timedelta(seconds=remaining)
    orb.remaining_seconds_snapshot = remaining
    db.commit()
    db.refresh(orb)
    return {
        "snapshot": get_orb_snapshot(db, user_id, orb),
        "tts": None if (orb.alerts_muted or _is_quiet_hours_now(orb)) else _cue_response("wake_blip", "Session resumed", account_id=user_id, device_id=orb.id),
    }


def end_focus_session(
    db: Session,
    user_id: int,
    device: Optional[OrbDevice] = None,
) -> dict[str, Any]:
    """End the current Focus Orb session and transition to session_complete."""
    orb = device or get_or_create_primary_orb(db, user_id)
    orb.current_state = "session_complete"
    orb.active_sub_block_id = None
    orb.session_started_at = None
    orb.session_end_at = None
    orb.remaining_seconds_snapshot = None
    orb.last_spoken_tip = "Session ended cleanly."
    db.commit()
    db.refresh(orb)
    return {
        "snapshot": get_orb_snapshot(db, user_id, orb),
        "tts": None if (orb.alerts_muted or _is_quiet_hours_now(orb)) else _cue_response("arcade_fanfare", "Session ended", account_id=user_id, device_id=orb.id),
    }


async def complete_current_step(
    db: Session,
    user: User,
    device: Optional[OrbDevice] = None,
    sub_block_id: Optional[int] = None,
) -> dict[str, Any]:
    orb = device or get_or_create_primary_orb(db, user.id)
    snap = get_orb_snapshot(db, user.id, orb)
    target_id = sub_block_id or orb.active_sub_block_id or (
        snap["primary_block"]["sub_block_id"] if snap["primary_block"] else None
    )
    if not target_id:
        return {"error": "No pending step to complete", "snapshot": snap}

    reward = reward_service.complete_sub_block(db, user.id, int(target_id))
    if "error" in reward:
        return {"error": reward["error"], "snapshot": snap}

    orb.current_state = "arcade_payout"
    orb.active_sub_block_id = None
    orb.session_started_at = None
    orb.session_end_at = None
    orb.remaining_seconds_snapshot = None
    orb.last_spoken_tip = reward.get("interest_vault_fact") or "Nice step! +25 EXP earned."
    db.commit()

    is_ar = (user.language or "en").lower().startswith("ar")
    spoken = (
        "خطوة رائعة! تم احتساب النقاط وإعداد الخطوة التالية."
        if is_ar
        else "Step complete! Nice momentum — next micro-step is ready."
    )
    tts_payload = (
        None
        if (orb.alerts_muted or _is_quiet_hours_now(orb))
        else await synthesize_speech_wav(spoken, language=user.language or "en", fallback_cue="arcade_fanfare", account_id=user.id, device_id=orb.id)
    )
    fanfare_cue = None if (orb.alerts_muted or _is_quiet_hours_now(orb)) else _cue_response("arcade_fanfare", account_id=user.id, device_id=orb.id)

    return {
        "reward": reward,
        "xp_awarded": 25,
        "snapshot": get_orb_snapshot(db, user.id, orb),
        "fanfare": fanfare_cue,
        "tts": tts_payload,
    }


async def trigger_im_stuck_rerouter(
    db: Session,
    user: User,
    device: Optional[OrbDevice] = None,
    sub_block_id: Optional[int] = None,
) -> dict[str, Any]:
    """
    Double-tap 'I'm Stuck' Re-router (PDF p5):
    Splits a stalled SubBlock into 3 ultra-concrete, calmer shorter micro-steps + spoken coaching tip.
    """
    orb = device or get_or_create_primary_orb(db, user.id)
    snap = get_orb_snapshot(db, user.id, orb)
    target_id = sub_block_id or orb.active_sub_block_id or (
        snap["primary_block"]["sub_block_id"] if snap["primary_block"] else None
    )
    if not target_id:
        return {"error": "No active pending step to split", "snapshot": snap}

    stalled = (
        db.query(SubBlock)
        .join(Task)
        .filter(SubBlock.id == int(target_id), Task.user_id == user.id)
        .first()
    )
    if not stalled:
        return {"error": "Sub-block not found", "snapshot": snap}

    task = stalled.task
    ai = task_service.get_ai_service()
    stalled_title = stalled.title or task.title
    seg = ai.segment(
        SegmentationInput(
            raw_input=stalled_title,
            deadline_timestamp=task.deadline,
            user_estimated_duration_minutes=max(15, min(45, int(stalled.duration_minutes or 30))),
            current_timestamp=datetime.now(),
        )
    )

    is_ar = (user.language or "en").lower().startswith("ar")
    steps = seg.flattened_steps()[:3]
    if len(steps) < 3:
        fallback_titles = [
            f"Open workspace & inspect: {stalled_title[:50]}" if not is_ar else f"افتح مساحة العمل فقط: {stalled_title[:50]}",
            f"Draft tiny rough first piece of {stalled_title[:45]}" if not is_ar else f"اكتب أو جهّز أصغر جزء من {stalled_title[:45]}",
            f"Save progress & check result for {stalled_title[:45]}" if not is_ar else f"راجع واحفظ النتيجة المبدئية لـ {stalled_title[:45]}",
        ]
        while len(steps) < 3:
            idx = len(steps)
            steps.append({
                "action_title": fallback_titles[idx],
                "estimated_minutes": 10,
                "behavioral_tip": "Just one tiny physical action builds momentum.",
            })

    # Shift higher sequences forward by +2 so the 3 split micro-steps fit cleanly in order
    base_seq = stalled.sequence
    scheduled_day = stalled.scheduled_date
    for later in (
        db.query(SubBlock)
        .filter(SubBlock.task_id == task.id, SubBlock.sequence > base_seq)
        .order_by(SubBlock.sequence.desc())
        .all()
    ):
        later.sequence += 2

    per_step_mins = max(5, min(20, int((stalled.duration_minutes or 30) // 3)))
    created_blocks: list[SubBlock] = []
    # Reuse stalled row as step 1 of 3 so existing references stay tidy, insert 2 & 3
    stalled.title = steps[0]["action_title"][:255]
    stalled.duration_minutes = per_step_mins
    stalled.status = "pending"
    created_blocks.append(stalled)

    for offset in (1, 2):
        sb_new = SubBlock(
            task_id=task.id,
            sequence=base_seq + offset,
            title=steps[offset]["action_title"][:255],
            duration_minutes=per_step_mins,
            scheduled_date=scheduled_day,
            status="pending",
        )
        db.add(sb_new)
        created_blocks.append(sb_new)

    calm_tip = (
        steps[0].get("behavioral_tip")
        or (
            "توقف دقيقة وخفف الحمل: قسّمنا المهمة إلى ٣ خطوات صغيرة. ابدأ بأولى الخطوات الآن."
            if is_ar
            else f"No pressure — I split that into 3 tiny steps. First step ({per_step_mins}m): {stalled.title}"
        )
    )

    now = _utcnow_naive()
    orb.current_state = "surplus_focus"
    orb.active_sub_block_id = stalled.id
    orb.session_started_at = now
    orb.session_end_at = now + timedelta(minutes=per_step_mins)
    orb.remaining_seconds_snapshot = per_step_mins * 60
    orb.last_spoken_tip = calm_tip
    db.commit()

    tts_payload = await synthesize_speech_wav(
        calm_tip,
        language=user.language or "en",
        fallback_cue="stuck_calm",
        account_id=user.id,
        device_id=orb.id,
    )

    return {
        "rerouted": True,
        "new_steps": [
            {
                "sub_block_id": b.id,
                "sequence": b.sequence,
                "title": b.title,
                "duration_minutes": b.duration_minutes,
            }
            for b in created_blocks
        ],
        "spoken_tip": calm_tip,
        "tts": tts_payload,
        "snapshot": get_orb_snapshot(db, user.id, orb),
    }


def set_orb_presence(
    db: Session,
    user_id: int,
    detected: bool,
    device: Optional[OrbDevice] = None,
) -> dict[str, Any]:
    orb = device or get_or_create_primary_orb(db, user_id)
    orb.presence_active = bool(detected)
    orb.last_seen_at = _utcnow_naive()
    orb.is_online = True
    db.commit()
    return get_orb_snapshot(db, user_id, orb)


async def execute_orb_command(
    db: Session,
    user: User,
    command: str,
    device: Optional[OrbDevice] = None,
    sub_block_id: Optional[int] = None,
    duration_minutes: Optional[int] = None,
    extra_minutes: int = 5,
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    """Execute one of the 8 canonical Focus Orb commands and emit matching WS events."""
    orb = device or get_or_create_primary_orb(db, user.id)
    cmd = (command or "").strip().lower().replace(" ", "_")
    events: list[tuple[str, dict[str, Any]]] = []

    if cmd == "start":
        res = start_focus_session(db, user.id, device=orb, sub_block_id=sub_block_id, duration_minutes=duration_minutes)
        events.append(("orb_state_updated", res["snapshot"]))
        return {"command": "start", **res}, events

    if cmd == "pause":
        res = pause_focus_session(db, user.id, device=orb)
        events.append(("orb_state_updated", res["snapshot"]))
        return {"command": "pause", **res}, events

    if cmd == "resume":
        res = resume_focus_session(db, user.id, device=orb)
        events.append(("orb_state_updated", res["snapshot"]))
        return {"command": "resume", **res}, events

    if cmd == "done":
        res = await complete_current_step(db, user, device=orb, sub_block_id=sub_block_id)
        if "reward" in res:
            events.append(("block_completed", {
                "sub_block_id": res["reward"].get("sub_block_id"),
                "task_completed": res["reward"].get("task_completed", False),
                "source": "focus_orb",
            }))
        events.append(("orb_state_updated", res["snapshot"]))
        return {"command": "done", **res}, events

    if cmd == "next":
        snap_before = get_orb_snapshot(db, user.id, orb)
        state_score = float(snap_before["state_score"])
        blocks = task_service.get_ranked_pending_blocks(db, user.id, state_score)
        if len(blocks) > 1:
            current_id = orb.active_sub_block_id or (
                snap_before["primary_block"]["sub_block_id"] if snap_before["primary_block"] else None
            )
            ids = [sb.id for sb, _s in blocks]
            idx = ids.index(current_id) if current_id in ids else 0
            next_sb, _ = blocks[(idx + 1) % len(blocks)]
            orb.active_sub_block_id = next_sb.id
            if orb.current_state == "surplus_focus":
                now = _utcnow_naive()
                orb.session_started_at = now
                orb.session_end_at = now + timedelta(minutes=next_sb.duration_minutes)
                orb.remaining_seconds_snapshot = int(next_sb.duration_minutes) * 60
            db.commit()
        snap = get_orb_snapshot(db, user.id, orb)
        events.append(("orb_state_updated", snap))
        return {"command": "next", "snapshot": snap}, events

    if cmd == "help":
        res = await trigger_im_stuck_rerouter(db, user, device=orb, sub_block_id=sub_block_id)
        if "error" not in res:
            events.append(("orb_stuck_rerouted", {"new_steps": res["new_steps"], "spoken_tip": res["spoken_tip"]}))
        events.append(("orb_state_updated", res["snapshot"]))
        return {"command": "help", **res}, events

    if cmd == "more_time":
        res = extend_overtime_time(db, user.id, device=orb, extra_minutes=extra_minutes)
        events.append(("orb_state_updated", res["snapshot"]))
        return {"command": "more_time", **res}, events

    if cmd == "end":
        res = end_focus_session(db, user.id, device=orb)
        events.append(("orb_state_updated", res["snapshot"]))
        return {"command": "end", **res}, events

    snap = get_orb_snapshot(db, user.id, orb)
    return {"error": f"Unknown command: {command}", "snapshot": snap}, events


async def handle_physical_button(
    db: Session,
    user: User,
    button: str,
    device: Optional[OrbDevice] = None,
    action: str = "short",
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    """Process physical Orb button events: legacy 4-button + 7-button layout."""
    orb = device or get_or_create_primary_orb(db, user.id)
    btn = (button or "").strip().lower()
    act = (action or "short").strip().lower()
    events: list[tuple[str, dict[str, Any]]] = []

    if btn in {"start", "pause", "resume", "done", "next", "help", "more_time", "end"}:
        return await execute_orb_command(db, user, btn, device=orb)

    if btn == "ok":
        if act == "long":
            return await execute_orb_command(db, user, "end", device=orb)
        if orb.current_state == "surplus_focus":
            return await execute_orb_command(db, user, "pause", device=orb)
        if orb.current_state == "paused":
            return await execute_orb_command(db, user, "resume", device=orb)
        return await execute_orb_command(db, user, "start", device=orb)

    if btn == "left":
        return await execute_orb_command(db, user, "done", device=orb)

    if btn == "right":
        return await execute_orb_command(db, user, "next", device=orb)

    if btn == "up":
        return await execute_orb_command(db, user, "more_time", device=orb)

    if btn == "down":
        return await execute_orb_command(db, user, "help", device=orb)

    if btn == "menu":
        return await execute_orb_command(db, user, "end", device=orb)

    if btn == "back":
        orb.current_state = "idle"
        orb.session_started_at = None
        orb.session_end_at = None
        orb.remaining_seconds_snapshot = None
        db.commit()
        snap = get_orb_snapshot(db, user.id, orb)
        events.append(("orb_state_updated", snap))
        return {"snapshot": snap}, events

    if btn == "focus":
        from app.services import interrupt_service
        cur_row, _rel = interrupt_service.get_focus_mode(db, account_id=user.id)
        next_on = not bool(cur_row.on)
        row, _released = interrupt_service.set_focus_mode(
            db, account_id=user.id, is_active=next_on, duration_minutes=45 if next_on else None
        )
        focus_mode.toggle_focus_mode(is_active=row.on, duration_minutes=45 if row.on else None)
        events.append(("focus_mode_updated", {"is_active": row.on, "priority_boost": row.priority_boost}))
        snap = get_orb_snapshot(db, user.id, orb)
        events.append(("orb_state_updated", snap))
        return {"snapshot": snap, "focus_mode_active": row.on}, events

    if btn in {"mode", "silence", "mute"}:
        orb.alerts_muted = not orb.alerts_muted
        db.commit()
        snap = get_orb_snapshot(db, user.id, orb)
        events.append(("orb_state_updated", snap))
        return {"snapshot": snap, "alerts_muted": orb.alerts_muted}, events

    snap = get_orb_snapshot(db, user.id, orb)
    return {"error": f"Unknown button: {button}", "snapshot": snap}, events


async def process_voice_ingestion(
    db: Session,
    user: User,
    audio_bytes: bytes,
    audio_format: str = "auto",
    sample_rate: int = 16000,
    device: Optional[OrbDevice] = None,
) -> dict[str, Any]:
    """Transcribe binary Orb voice audio -> ingest & slice task -> synthesize TTS confirmation."""
    orb = device or get_or_create_primary_orb(db, user.id)
    ai = task_service.get_ai_service()
    cleanup_llm = ai._llm_client if (ai._options.use_llm and ai._llm_client) else None

    transcript = await speech_to_text_service.audio_bytes_to_text_async(
        audio_bytes,
        language=user.language or "en",
        cleanup_llm=cleanup_llm,
        audio_format=audio_format,
        sample_rate=sample_rate,
    )
    task = task_service.ingest_from_raw_text(
        db=db,
        user_id=user.id,
        raw_text=transcript,
        source_type=SourceType.VOICE.value,
    )

    is_ar = (user.language or "en").lower().startswith("ar")
    steps_count = len(task.sub_blocks or [])
    confirm_text = (
        f"تم تسجيل مهمة {task.title} وتقسيمها إلى {steps_count} خطوات."
        if is_ar
        else f"Added {task.title}, split into {steps_count} focus step{'s' if steps_count != 1 else ''}."
    )
    tts_payload = await synthesize_speech_wav(
        confirm_text,
        language=user.language or "en",
        fallback_cue="wake_blip",
        account_id=user.id,
        device_id=orb.id,
    )

    orb.current_state = "surplus_focus" if orb.session_end_at else "idle"
    orb.last_spoken_tip = confirm_text
    db.commit()

    return {
        "transcript": transcript,
        "task": {
            "id": task.id,
            "title": task.title,
            "deadline": task.deadline.isoformat() if task.deadline else None,
            "estimated_hours": task.estimated_hours,
            "pinch_score": task.pinch_score,
            "sub_block_count": steps_count,
        },
        "tts": tts_payload,
        "snapshot": get_orb_snapshot(db, user.id, orb),
    }


async def scan_rfid_tag(
    db: Session,
    user: User,
    rfid_uid: str,
    device: Optional[OrbDevice] = None,
) -> dict[str, Any]:
    """Phase 2 Smart Leave-Home Checklist: match scanned RFID tag and mark item verified."""
    norm = normalize_rfid_uid(rfid_uid)
    items = db.query(ChecklistItem).filter(ChecklistItem.user_id == user.id).all()
    matched = next((it for it in items if normalize_rfid_uid(it.rfid_uid) == norm and norm), None)

    summary_after: dict[str, Any]
    dev_id = device.id if device is not None else None
    if matched:
        matched.is_scanned = True
        matched.last_scanned_at = _utcnow_naive()
        db.commit()
        db.refresh(matched)
        summary_after = get_checklist_summary(db, user.id)
        cue = _cue_response("rfid_scan", f"Scanned {matched.name}", account_id=user.id, device_id=dev_id)
        return {
            "matched": True,
            "rfid_uid": norm,
            "item": serialize_checklist_item(matched),
            "checklist": summary_after,
            "tts": cue,
        }

    summary_after = get_checklist_summary(db, user.id)
    return {
        "matched": False,
        "rfid_uid": norm or rfid_uid,
        "item": None,
        "checklist": summary_after,
        "tts": _cue_response("wake_blip", "Unknown RFID tag", account_id=user.id, device_id=dev_id),
    }


def sync_orb_state(
    db: Session,
    user_id: int,
    orb_state: str,
    device: Optional[OrbDevice] = None,
    active_sub_block_id: Optional[int] = None,
    remaining_seconds: Optional[int] = None,
) -> dict[str, Any]:
    """Synchronize hardware-reported state changes without re-running rewards or tasks."""
    orb = device or get_or_create_primary_orb(db, user_id)
    normalized = orb_state if orb_state in VALID_ORB_STATES else "idle"
    orb.current_state = normalized
    orb.last_seen_at = _utcnow_naive()
    orb.is_online = True
    if normalized in {"idle", "arcade_payout", "session_complete"}:
        orb.session_end_at = None
        if normalized == "idle":
            orb.session_started_at = None
            orb.remaining_seconds_snapshot = None
    if active_sub_block_id is not None:
        orb.active_sub_block_id = active_sub_block_id
    if remaining_seconds is not None:
        orb.remaining_seconds_snapshot = remaining_seconds
    db.commit()
    db.refresh(orb)
    return {"snapshot": get_orb_snapshot(db, user_id, orb)}


def get_door_state_summary(db: Session, user_id: int) -> dict[str, Any]:
    """Return current door status, leave-home readiness, and recent door node alerts."""
    checklist = get_checklist_summary(db, user_id)
    recent_alerts = (
        db.query(DoorAlertLog)
        .filter(DoorAlertLog.user_id == user_id)
        .order_by(DoorAlertLog.created_at.desc())
        .limit(10)
        .all()
    )
    serialized = [
        {
            "id": a.id,
            "event_type": a.event_type,
            "missing_items": a.missing_items_json or [],
            "alert_triggered": a.alert_triggered,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in recent_alerts
    ]
    latest = serialized[0] if serialized else None
    return {
        "door_open": bool(latest and latest["event_type"] in {"door_opened", "opened", "open"}),
        "alert_active": bool(latest and latest["alert_triggered"] and not checklist["all_clear"]),
        "is_clear": checklist["all_clear"],
        "armed_count": checklist["armed_count"],
        "scanned_count": checklist["scanned_count"],
        "missing_items": checklist["missing_items"],
        "last_event": latest,
        "recent_events": serialized,
        "checklist": checklist,
    }


async def handle_door_event(
    db: Session,
    user: User,
    event_type: str = "door_opened",
    device: Optional[OrbDevice] = None,
) -> dict[str, Any]:
    """Phase 2 Wireless Door Node: verify armed leave-home checklist and alert if items missing."""
    summary = get_checklist_summary(db, user.id)
    missing = summary["missing_items"]
    is_open = event_type in {"door_opened", "opened", "open"}
    should_alert = is_open and len(missing) > 0

    log_entry = DoorAlertLog(
        user_id=user.id,
        device_id=device.id if device else None,
        event_type=event_type,
        missing_items_json=missing,
        alert_triggered=should_alert,
    )
    db.add(log_entry)
    db.commit()
    db.refresh(log_entry)

    is_ar = (user.language or "en").lower().startswith("ar")
    names = ", ".join(m["name"] for m in missing[:4])
    orb = device or get_or_create_primary_orb(db, user.id)
    if should_alert:
        spoken = (
            f"انتبه قبل المغادرة: لم تقم بمسح {names}."
            if is_ar
            else f"Wait! You haven't scanned: {names}."
        )
        tts_payload = await synthesize_speech_wav(spoken, language=user.language or "en", fallback_cue="door_alert", account_id=user.id, device_id=orb.id)
    else:
        spoken = (
            "كل الأغراض الأساسية جاهزة. يوم سعيد!"
            if is_ar
            else "All essentials verified — have a great day!"
        )
        tts_payload = _cue_response("rfid_scan", spoken, account_id=user.id, device_id=orb.id)

    orb.last_spoken_tip = spoken
    db.commit()

    return {
        "event_type": event_type,
        "alert_triggered": should_alert,
        "missing_items": missing,
        "message": spoken,
        "tts": tts_payload,
        "checklist": summary,
        "snapshot": get_orb_snapshot(db, user.id, orb),
        "log_id": log_entry.id,
    }
