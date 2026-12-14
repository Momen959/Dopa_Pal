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
    "overtime_alarm",
    "voice_ingestion",
    "arcade_payout",
})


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
        "overtime_alarm": {"pattern": "amber_pulse", "color": "#f59e0b", "hz": 0.5, "strobe": False},
        "voice_ingestion": {"pattern": "violet_chase", "color": "#8b5cf6", "hz": 1.0, "strobe": False},
        "arcade_payout": {"pattern": "rainbow_spin", "color": "#51cf66", "hz": 1.2, "strobe": False},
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
    focus_active = focus_mode.is_focus_mode_active()

    scored_blocks = task_service.get_ranked_pending_blocks(db, user_id, state_score)
    focus_multiplier = focus_mode.focus_mode_service.get_focus_mode_priority_multiplier()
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
    elif orb.remaining_seconds_snapshot is not None and primary_payload:
        remaining_seconds = orb.remaining_seconds_snapshot
    elif primary_payload:
        remaining_seconds = int(primary_payload["duration_minutes"]) * 60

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
        "led_profile": compute_led_profile(orb_state, orb),
        "state_score": round(state_score, 1),
        "mode": "focused" if state_score >= 50.0 else "chill",
        "focus_mode_active": focus_active,
        "device": serialize_device(orb),
        "primary_block": primary_payload,
        "session": {
            "active_sub_block_id": orb.active_sub_block_id or (primary_payload["sub_block_id"] if primary_payload else None),
            "is_running": is_running,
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


def _cue_response(cue_name: str, text: str = "") -> dict[str, Any]:
    wav = synthesize_cue_wav(cue_name)
    clip_id = store_audio_clip(wav)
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
        "tts": _cue_response("wake_blip"),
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
        "tts": _cue_response("wake_blip"),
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
        "tts": None if (orb.alerts_muted or _is_quiet_hours_now(orb)) else _cue_response("overtime_chime"),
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
        else await synthesize_speech_wav(spoken, language=user.language or "en", fallback_cue="arcade_fanfare")
    )
    fanfare_cue = None if (orb.alerts_muted or _is_quiet_hours_now(orb)) else _cue_response("arcade_fanfare")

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


async def handle_physical_button(
    db: Session,
    user: User,
    button: str,
    device: Optional[OrbDevice] = None,
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    """Process physical Orb button events: Done / Next / Focus / Mode."""
    orb = device or get_or_create_primary_orb(db, user.id)
    btn = (button or "").strip().lower()
    events: list[tuple[str, dict[str, Any]]] = []

    if btn == "done":
        res = await complete_current_step(db, user, device=orb)
        if "reward" in res:
            events.append(("block_completed", {
                "sub_block_id": res["reward"].get("sub_block_id"),
                "task_completed": res["reward"].get("task_completed", False),
                "source": "focus_orb",
            }))
        events.append(("orb_state_updated", res["snapshot"]))
        return res, events

    if btn == "focus":
        cur = focus_mode.is_focus_mode_active()
        new_state = focus_mode.toggle_focus_mode(is_active=not cur, duration_minutes=45 if not cur else None)
        events.append(("focus_mode_updated", {"is_active": new_state.is_active, "priority_boost": new_state.priority_boost}))
        snap = get_orb_snapshot(db, user.id, orb)
        events.append(("orb_state_updated", snap))
        return {"snapshot": snap, "focus_mode_active": new_state.is_active}, events

    if btn in {"mode", "silence", "mute"}:
        orb.alerts_muted = not orb.alerts_muted
        db.commit()
        snap = get_orb_snapshot(db, user.id, orb)
        events.append(("orb_state_updated", snap))
        return {"snapshot": snap, "alerts_muted": orb.alerts_muted}, events

    if btn == "next":
        snap_before = get_orb_snapshot(db, user.id, orb)
        state_score = float(snap_before["state_score"])
        blocks = task_service.get_ranked_pending_blocks(db, user.id, state_score)
        if len(blocks) > 1:
            current_id = orb.active_sub_block_id or (snap_before["primary_block"]["sub_block_id"] if snap_before["primary_block"] else None)
            ids = [sb.id for sb, _s in blocks]
            idx = ids.index(current_id) if current_id in ids else 0
            next_sb, _ = blocks[(idx + 1) % len(blocks)]
            orb.active_sub_block_id = next_sb.id
            if orb.current_state == "surplus_focus":
                now = _utcnow_naive()
                orb.session_started_at = now
                orb.session_end_at = now + timedelta(minutes=next_sb.duration_minutes)
            db.commit()
        snap = get_orb_snapshot(db, user.id, orb)
        events.append(("orb_state_updated", snap))
        return {"snapshot": snap}, events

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
    if matched:
        matched.is_scanned = True
        matched.last_scanned_at = _utcnow_naive()
        db.commit()
        db.refresh(matched)
        summary_after = get_checklist_summary(db, user.id)
        cue = _cue_response("rfid_scan", f"Scanned {matched.name}")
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
        "tts": _cue_response("wake_blip", "Unknown RFID tag"),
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
    orb = get_or_create_primary_orb(db, user.id)
    if should_alert:
        spoken = (
            f"انتبه قبل المغادرة: لم تقم بمسح {names}."
            if is_ar
            else f"Wait! You haven't scanned: {names}."
        )
        tts_payload = await synthesize_speech_wav(spoken, language=user.language or "en", fallback_cue="door_alert")
    else:
        spoken = (
            "كل الأغراض الأساسية جاهزة. يوم سعيد!"
            if is_ar
            else "All essentials verified — have a great day!"
        )
        tts_payload = _cue_response("rfid_scan", spoken)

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
