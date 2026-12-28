"""Focus Orb REST & WebSocket (/api/v1/ws/orb) router covering Phase 1 & Phase 2 capabilities."""

from __future__ import annotations

from contextlib import contextmanager
import json
import logging
from typing import Any, Iterator, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Response, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.tasks import get_or_create_default_user
from app.core.database import get_db
from app.models.orb import ChecklistItem, OrbDevice
from app.models.user import User
from app.services import orb_service
from app.services.tts_service import get_audio_clip, synthesize_speech_wav, wav_to_pcm16
from app.services.websocket_manager import manager as ws_manager

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Focus Orb"])


# ---------- Schemas ----------

class PairDeviceRequest(BaseModel):
    name: str = Field(default="Focus Orb", min_length=1, max_length=120)
    device_type: str = Field(default="focus_orb", pattern="^(focus_orb|door_node)$")


class DeviceSettingsUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    brightness_limit: Optional[int] = Field(None, ge=10, le=100)
    quiet_hours_enabled: Optional[bool] = None
    quiet_start: Optional[str] = None
    quiet_end: Optional[str] = None
    alerts_muted: Optional[bool] = None
    presence_active: Optional[bool] = None


class StartSessionRequest(BaseModel):
    device_id: Optional[int] = None
    sub_block_id: Optional[int] = None
    duration_minutes: Optional[int] = Field(None, ge=1, le=240)


class StuckRequest(BaseModel):
    device_id: Optional[int] = None
    sub_block_id: Optional[int] = None


class ExtendTimeRequest(BaseModel):
    device_id: Optional[int] = None
    extra_minutes: int = Field(default=5, ge=1, le=60)


class PhysicalButtonRequest(BaseModel):
    button: str = Field(
        ...,
        pattern="^(done|next|focus|mode|silence|mute|ok|up|down|left|right|menu|back|start|pause|resume|end|help|more_time)$",
    )
    action: str = Field(default="short", pattern="^(short|long)$")
    device_id: Optional[int] = None


class VoiceCommandRequest(BaseModel):
    command: Optional[str] = None
    transcript: Optional[str] = None
    device_id: Optional[int] = None
    extra_minutes: int = Field(default=5, ge=1, le=60)


class PresenceRequest(BaseModel):
    detected: bool
    device_id: Optional[int] = None


class ChecklistItemCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    rfid_uid: Optional[str] = Field(None, max_length=64)
    is_armed: bool = True


class ChecklistItemUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    rfid_uid: Optional[str] = Field(None, max_length=64)
    is_armed: Optional[bool] = None
    is_scanned: Optional[bool] = None


class RfidScanRequest(BaseModel):
    rfid_uid: str = Field(..., min_length=1, max_length=64)
    device_id: Optional[int] = None


class DoorEventRequest(BaseModel):
    event_type: str = Field(default="door_opened", max_length=32)


class SyncOrbStateRequest(BaseModel):
    orb_state: str = Field(..., max_length=32)
    active_sub_block_id: Optional[int] = None
    remaining_seconds: Optional[int] = None
    device_id: Optional[int] = None


def _resolve_device_or_user(
    db: Session,
    x_orb_token: Optional[str] = None,
    authorization: Optional[str] = None,
    device_id: Optional[int] = None,
) -> tuple[User, Optional[OrbDevice]]:
    raw_tok = x_orb_token or authorization
    if raw_tok:
        device = orb_service.authenticate_device_token(db, raw_tok)
        if not device:
            raise HTTPException(status_code=401, detail="Invalid Focus Orb / Door Node token")
        user = db.query(User).filter(User.id == device.user_id).first()
        if not user:
            raise HTTPException(status_code=404, detail="Device owner not found")
        return user, device

    user = get_or_create_default_user(db)
    device = None
    if device_id:
        device = db.query(OrbDevice).filter(OrbDevice.id == device_id, OrbDevice.user_id == user.id).first()
    if device is None:
        device = orb_service.get_or_create_primary_orb(db, user.id)
    return user, device


async def _publish_events(user_id: int, events: list[tuple[str, dict[str, Any]]]) -> None:
    for event_type, payload in events:
        try:
            await ws_manager.publish(user_id, event_type, payload)
        except Exception as exc:
            logger.debug("WS broadcast skipped (%s): %s", event_type, exc)


@contextmanager
def _ws_db_session(websocket: WebSocket) -> Iterator[Session]:
    """Open a DB session honoring FastAPI dependency overrides (works in prod and tests)."""
    provider = websocket.app.dependency_overrides.get(get_db, get_db)
    gen = provider()
    db = next(gen)
    try:
        yield db
    finally:
        try:
            gen.close()
        except Exception:
            try:
                db.close()
            except Exception:
                pass


# ---------- Pairing & Device Management ----------

@router.post("/orb/devices/pair")
def api_pair_orb_device(payload: PairDeviceRequest, db: Session = Depends(get_db)):
    """Provision a Focus Orb or Wireless Door Node with a one-time device bearer token."""
    user = get_or_create_default_user(db)
    device, raw_token = orb_service.pair_device(db, user.id, name=payload.name, device_type=payload.device_type)
    return {
        "device": orb_service.serialize_device(device),
        "device_token": raw_token,
        "ws_path": f"/api/v1/ws/orb?token={raw_token}",
        "audio_spec": {"sample_rate": 16000, "channels": 1, "bits_per_sample": 16, "format": "pcm16"},
    }


@router.get("/orb/devices")
def api_list_orb_devices(db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    orb_service.get_or_create_primary_orb(db, user.id)
    devices = db.query(OrbDevice).filter(OrbDevice.user_id == user.id).order_by(OrbDevice.id.asc()).all()
    return {"devices": [orb_service.serialize_device(d) for d in devices]}


@router.patch("/orb/devices/{device_id}")
async def api_update_orb_device(device_id: int, payload: DeviceSettingsUpdate, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    device = db.query(OrbDevice).filter(OrbDevice.id == device_id, OrbDevice.user_id == user.id).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    if payload.name is not None:
        device.name = payload.name.strip()
    if payload.brightness_limit is not None:
        device.brightness_limit = payload.brightness_limit
    if payload.quiet_hours_enabled is not None:
        device.quiet_hours_enabled = payload.quiet_hours_enabled
    if payload.quiet_start is not None:
        device.quiet_start = payload.quiet_start
    if payload.quiet_end is not None:
        device.quiet_end = payload.quiet_end
    if payload.alerts_muted is not None:
        device.alerts_muted = payload.alerts_muted
    if payload.presence_active is not None:
        device.presence_active = payload.presence_active

    db.commit()
    db.refresh(device)
    snap = orb_service.get_orb_snapshot(db, user.id, device)
    await _publish_events(user.id, [("orb_state_updated", snap)])
    return {"device": orb_service.serialize_device(device), "snapshot": snap}


@router.delete("/orb/devices/{device_id}")
def api_delete_orb_device(device_id: int, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    device = db.query(OrbDevice).filter(OrbDevice.id == device_id, OrbDevice.user_id == user.id).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    db.delete(device)
    db.commit()
    return {"deleted": True, "device_id": device_id}


# ---------- Phase 1: Focus Orb State & Controls ----------

@router.get("/orb/state")
def api_get_orb_state(
    device_id: Optional[int] = None,
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Authoritative Focus Orb snapshot (also used after WebSocket reconnect)."""
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=device_id)
    return orb_service.get_orb_snapshot(db, user.id, device)


@router.post("/orb/session/start")
async def api_orb_start_session(
    payload: StartSessionRequest = StartSessionRequest(),
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res = orb_service.start_focus_session(
        db, user.id, device=device, sub_block_id=payload.sub_block_id, duration_minutes=payload.duration_minutes
    )
    await _publish_events(user.id, [("orb_state_updated", res["snapshot"])])
    return res


@router.post("/orb/session/complete")
async def api_orb_complete_step(
    payload: StuckRequest = StuckRequest(),
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res = await orb_service.complete_current_step(db, user, device=device, sub_block_id=payload.sub_block_id)
    if "error" in res:
        raise HTTPException(status_code=400, detail=res["error"])
    events_out: list[tuple[str, dict[str, Any]]] = [
        ("block_completed", {
            "sub_block_id": res["reward"].get("sub_block_id"),
            "task_completed": res["reward"].get("task_completed", False),
            "source": "focus_orb",
        }),
        ("orb_state_updated", res["snapshot"]),
    ]
    if res.get("tts"):
        events_out.append(("orb_tts", res["tts"]))
    await _publish_events(user.id, events_out)
    return res


@router.post("/orb/session/next")
async def api_orb_next_step(
    payload: StuckRequest = StuckRequest(),
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Cycle Focus Orb to the next ranked pending step."""
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res, events = await orb_service.execute_orb_command(db, user, "next", device=device)
    await _publish_events(user.id, events)
    return res


@router.post("/orb/session/stuck")
@router.post("/orb/session/help")
async def api_orb_im_stuck(
    payload: StuckRequest = StuckRequest(),
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Double-tap 'I'm Stuck' re-router: split stalled step into 3 gentle steps + TTS coaching."""
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res = await orb_service.trigger_im_stuck_rerouter(db, user, device=device, sub_block_id=payload.sub_block_id)
    if "error" in res:
        raise HTTPException(status_code=400, detail=res["error"])
    await _publish_events(user.id, [
        ("orb_stuck_rerouted", {"new_steps": res["new_steps"], "spoken_tip": res["spoken_tip"], "tts": res.get("tts")}),
        ("orb_state_updated", res["snapshot"]),
    ])
    return res


@router.post("/orb/session/extend")
async def api_orb_extend_time(
    payload: ExtendTimeRequest = ExtendTimeRequest(),
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res = orb_service.extend_overtime_time(db, user.id, device=device, extra_minutes=payload.extra_minutes)
    await _publish_events(user.id, [("orb_state_updated", res["snapshot"])])
    return res


@router.post("/orb/session/overtime")
async def api_orb_overtime(
    device_id: Optional[int] = None,
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=device_id)
    res = orb_service.trigger_overtime_alarm(db, user.id, device=device)
    await _publish_events(user.id, [("orb_state_updated", res["snapshot"])])
    return res


@router.post("/orb/session/pause")
async def api_orb_pause_session(
    payload: StuckRequest = StuckRequest(),
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res = orb_service.pause_focus_session(db, user.id, device=device)
    events_out: list[tuple[str, dict[str, Any]]] = [("orb_state_updated", res["snapshot"])]
    if res.get("tts"):
        events_out.append(("orb_tts", res["tts"]))
    await _publish_events(user.id, events_out)
    return res


@router.post("/orb/session/resume")
async def api_orb_resume_session(
    payload: StuckRequest = StuckRequest(),
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res = orb_service.resume_focus_session(db, user.id, device=device)
    events_out: list[tuple[str, dict[str, Any]]] = [("orb_state_updated", res["snapshot"])]
    if res.get("tts"):
        events_out.append(("orb_tts", res["tts"]))
    await _publish_events(user.id, events_out)
    return res


@router.post("/orb/session/end")
async def api_orb_end_session(
    payload: StuckRequest = StuckRequest(),
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res = orb_service.end_focus_session(db, user.id, device=device)
    events_out: list[tuple[str, dict[str, Any]]] = [("orb_state_updated", res["snapshot"])]
    if res.get("tts"):
        events_out.append(("orb_tts", res["tts"]))
    await _publish_events(user.id, events_out)
    return res


@router.post("/orb/session/sync")
async def api_orb_sync_state(
    payload: SyncOrbStateRequest,
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Synchronize hardware state snapshot without duplicate task/reward mutations."""
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res = orb_service.sync_orb_state(
        db,
        user.id,
        orb_state=payload.orb_state,
        device=device,
        active_sub_block_id=payload.active_sub_block_id,
        remaining_seconds=payload.remaining_seconds,
    )
    await _publish_events(user.id, [("orb_state_updated", res["snapshot"])])
    return res


@router.post("/orb/voice-command")
async def api_orb_voice_command(
    payload: VoiceCommandRequest,
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Map a spoken transcript or explicit command to Focus Orb session actions."""
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    cmd = (payload.command or "").strip().lower().replace(" ", "_")
    if not cmd and payload.transcript:
        cmd = orb_service.recognize_voice_command(payload.transcript) or ""
    if not cmd:
        raise HTTPException(status_code=400, detail="No valid voice command provided or recognized")
    res, events = await orb_service.execute_orb_command(
        db, user, cmd, device=device, extra_minutes=payload.extra_minutes
    )
    if "error" in res and "snapshot" in res and not events:
        raise HTTPException(status_code=400, detail=res["error"])
    if res.get("tts") and not any(evt == "orb_stuck_rerouted" for evt, _ in events):
        events.append(("orb_tts", res["tts"]))
    await _publish_events(user.id, events)
    return res


@router.post("/orb/button")
async def api_orb_physical_button(
    payload: PhysicalButtonRequest,
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res, events = await orb_service.handle_physical_button(
        db, user, payload.button, device=device, action=payload.action
    )
    await _publish_events(user.id, events)
    return res


@router.post("/orb/presence")
async def api_orb_presence(
    payload: PresenceRequest,
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    snap = orb_service.set_orb_presence(db, user.id, detected=payload.detected, device=device)
    await _publish_events(user.id, [("orb_state_updated", snap)])
    return {"snapshot": snap}


@router.post("/orb/voice")
async def api_orb_voice_upload(
    file: UploadFile = File(...),
    audio_format: str = Form(default="auto"),
    sample_rate: int = Form(default=16000),
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Accept raw PCM16 or encoded voice brain-dump from Orb/Simulator, ingest, and return TTS WAV."""
    user, device = _resolve_device_or_user(db, x_orb_token, authorization)
    raw = await file.read()
    try:
        res = await orb_service.process_voice_ingestion(
            db, user, audio_bytes=raw, audio_format=audio_format, sample_rate=sample_rate, device=device
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    await _publish_events(user.id, [
        ("task_ingested", res["task"]),
        ("orb_voice_processed", {"transcript": res["transcript"], "task": res["task"], "tts": res.get("tts")}),
        ("orb_state_updated", res["snapshot"]),
    ])
    return res


@router.get("/orb/audio/{clip_id}")
def api_get_orb_audio(clip_id: str, format: str = "wav"):
    """Serve synthesized 16kHz 16-bit mono WAV or raw PCM16 bytes for ESP32-S3 or browser playback."""
    found = get_audio_clip(clip_id)
    if not found:
        raise HTTPException(status_code=404, detail="Audio clip not found or expired")
    wav_bytes, mime = found
    if format.lower() == "pcm16":
        return Response(content=wav_to_pcm16(wav_bytes), media_type="application/octet-stream")
    return Response(content=wav_bytes, media_type=mime)


# ---------- Phase 2: Smart Leave-Home RFID Checklist & Door Sensing ----------

@router.get("/orb/checklist")
def api_get_checklist(
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, _dev = _resolve_device_or_user(db, x_orb_token, authorization)
    return orb_service.get_checklist_summary(db, user.id)


@router.post("/orb/checklist")
async def api_create_checklist_item(payload: ChecklistItemCreate, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    norm_uid = orb_service.normalize_rfid_uid(payload.rfid_uid) if payload.rfid_uid else None
    item = ChecklistItem(
        user_id=user.id,
        name=payload.name.strip(),
        rfid_uid=norm_uid,
        is_armed=payload.is_armed,
        is_scanned=False,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    summary = orb_service.get_checklist_summary(db, user.id)
    await _publish_events(user.id, [("checklist_updated", summary)])
    return {"item": orb_service.serialize_checklist_item(item), "checklist": summary}


@router.patch("/orb/checklist/{item_id}")
async def api_update_checklist_item(item_id: int, payload: ChecklistItemUpdate, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    item = db.query(ChecklistItem).filter(ChecklistItem.id == item_id, ChecklistItem.user_id == user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Checklist item not found")
    if payload.name is not None:
        item.name = payload.name.strip()
    if payload.rfid_uid is not None:
        item.rfid_uid = orb_service.normalize_rfid_uid(payload.rfid_uid) or None
    if payload.is_armed is not None:
        item.is_armed = payload.is_armed
    if payload.is_scanned is not None:
        item.is_scanned = payload.is_scanned
    db.commit()
    db.refresh(item)
    summary = orb_service.get_checklist_summary(db, user.id)
    await _publish_events(user.id, [("checklist_updated", summary)])
    return {"item": orb_service.serialize_checklist_item(item), "checklist": summary}


@router.delete("/orb/checklist/{item_id}")
async def api_delete_checklist_item(item_id: int, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    item = db.query(ChecklistItem).filter(ChecklistItem.id == item_id, ChecklistItem.user_id == user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Checklist item not found")
    db.delete(item)
    db.commit()
    summary = orb_service.get_checklist_summary(db, user.id)
    await _publish_events(user.id, [("checklist_updated", summary)])
    return {"deleted": True, "checklist": summary}


@router.post("/orb/checklist/reset")
async def api_reset_checklist(db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    items = db.query(ChecklistItem).filter(ChecklistItem.user_id == user.id).all()
    for it in items:
        it.is_scanned = False
        it.last_scanned_at = None
    db.commit()
    summary = orb_service.get_checklist_summary(db, user.id)
    await _publish_events(user.id, [("checklist_updated", summary)])
    return {"checklist": summary}


@router.post("/orb/rfid-scan")
async def api_orb_rfid_scan(
    payload: RfidScanRequest,
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization, device_id=payload.device_id)
    res = await orb_service.scan_rfid_tag(db, user, payload.rfid_uid, device=device)
    await _publish_events(user.id, [
        ("checklist_updated", res["checklist"]),
        ("rfid_scanned", {"matched": res["matched"], "rfid_uid": res["rfid_uid"], "item": res["item"]}),
    ])
    return res


@router.get("/orb/door-state")
def api_get_door_state(
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Return current Wireless Door Node status, leave-home readiness, and alert history."""
    user, _dev = _resolve_device_or_user(db, x_orb_token, authorization)
    return orb_service.get_door_state_summary(db, user.id)


@router.post("/orb/door-event")
async def api_door_node_event(
    payload: DoorEventRequest = DoorEventRequest(),
    x_orb_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user, device = _resolve_device_or_user(db, x_orb_token, authorization)
    res = await orb_service.handle_door_event(db, user, event_type=payload.event_type, device=device)
    event_name = "door_alert" if res["alert_triggered"] else "door_clear"
    await _publish_events(user.id, [(event_name, res), ("orb_state_updated", res["snapshot"])])
    return res


# ---------- Focus Orb Authenticated WebSocket (/api/v1/ws/orb) ----------

@router.websocket("/ws/orb")
async def orb_websocket_endpoint(websocket: WebSocket):
    """
    Bidirectional WebSocket for ESP32-S3 Focus Orb hardware & Virtual Simulator.
    Supports both JSON control frames and binary 16kHz mono PCM16 voice audio frames.
    """
    token = (
        websocket.query_params.get("token")
        or websocket.headers.get("x-orb-token")
        or websocket.headers.get("authorization")
    )
    user_id_param = websocket.query_params.get("user_id")

    device: Optional[OrbDevice] = None
    user: Optional[User] = None
    with _ws_db_session(websocket) as db:
        if token:
            device = orb_service.authenticate_device_token(db, token)
            if not device:
                await websocket.close(code=4001, reason="Invalid Orb token")
                return
            user = db.query(User).filter(User.id == device.user_id).first()
        else:
            if user_id_param and user_id_param.isdigit():
                user = db.query(User).filter(User.id == int(user_id_param)).first()
            if user is None:
                user = get_or_create_default_user(db)
            device = orb_service.get_or_create_primary_orb(db, user.id)
            device.is_online = True
            device.last_seen_at = orb_service._utcnow_naive()
            db.commit()

        user_id = user.id
        device_id = device.id

    await ws_manager.connect(websocket, user_id)
    audio_buffer = bytearray()
    voice_format = "pcm16"
    voice_sample_rate = 16000
    max_audio_bytes = 2 * 1024 * 1024  # ~64s @ 16kHz PCM16

    # Send authoritative DB state on connect / reconnect immediately
    with _ws_db_session(websocket) as db:
        dev = db.query(OrbDevice).filter(OrbDevice.id == device_id).first()
        init_snap = orb_service.get_orb_snapshot(db, user_id, dev)
    await websocket.send_text(json.dumps({"event": "orb_sync", "data": init_snap}))

    try:
        while True:
            packet = await websocket.receive()
            if packet.get("type") == "websocket.disconnect":
                break

            raw_bytes = packet.get("bytes")
            if raw_bytes is not None:
                if len(audio_buffer) + len(raw_bytes) <= max_audio_bytes:
                    audio_buffer.extend(raw_bytes)
                continue

            raw_text = packet.get("text")
            if not raw_text:
                continue

            try:
                msg = json.loads(raw_text)
            except json.JSONDecodeError:
                await websocket.send_text(json.dumps({"event": "error", "data": {"detail": "Invalid JSON"}}))
                continue

            msg_type = str(msg.get("type") or msg.get("event") or "").lower()
            payload = msg.get("data") if isinstance(msg.get("data"), dict) else msg

            with _ws_db_session(websocket) as db:
                user_obj = db.query(User).filter(User.id == user_id).first()
                dev = db.query(OrbDevice).filter(OrbDevice.id == device_id).first()
                if not user_obj or not dev:
                    break
                dev.last_seen_at = orb_service._utcnow_naive()

                if msg_type == "ping":
                    db.commit()
                    await websocket.send_text(json.dumps({"event": "pong", "data": {"ok": True}}))

                elif msg_type == "sync_request":
                    snap = orb_service.get_orb_snapshot(db, user_id, dev)
                    await websocket.send_text(json.dumps({"event": "orb_sync", "data": snap}))

                elif msg_type in {"tap_start", "session_start"}:
                    res = orb_service.start_focus_session(
                        db, user_id, dev,
                        sub_block_id=payload.get("sub_block_id"),
                        duration_minutes=payload.get("duration_minutes"),
                    )
                    await _publish_events(user_id, [("orb_state_updated", res["snapshot"])])

                elif msg_type in {"complete_step", "physical_done"}:
                    res = await orb_service.complete_current_step(db, user_obj, dev, sub_block_id=payload.get("sub_block_id"))
                    if "reward" in res:
                        await _publish_events(user_id, [
                            ("block_completed", {
                                "sub_block_id": res["reward"].get("sub_block_id"),
                                "task_completed": res["reward"].get("task_completed", False),
                                "source": "focus_orb",
                            }),
                            ("orb_state_updated", res["snapshot"]),
                        ])
                        await websocket.send_text(json.dumps({"event": "orb_reward", "data": res}))
                    else:
                        await websocket.send_text(json.dumps({"event": "error", "data": res}))

                elif msg_type == "im_stuck":
                    res = await orb_service.trigger_im_stuck_rerouter(db, user_obj, dev, sub_block_id=payload.get("sub_block_id"))
                    if "error" in res:
                        await websocket.send_text(json.dumps({"event": "error", "data": res}))
                    else:
                        await _publish_events(user_id, [
                            ("orb_stuck_rerouted", {"new_steps": res["new_steps"], "spoken_tip": res["spoken_tip"], "tts": res.get("tts")}),
                            ("orb_state_updated", res["snapshot"]),
                        ])
                        await websocket.send_text(json.dumps({"event": "orb_tts", "data": res["tts"]}))

                elif msg_type == "extend_time":
                    res = orb_service.extend_overtime_time(db, user_id, dev, extra_minutes=int(payload.get("minutes", 5)))
                    await _publish_events(user_id, [("orb_state_updated", res["snapshot"])])

                elif msg_type == "overtime":
                    res = orb_service.trigger_overtime_alarm(db, user_id, dev)
                    await _publish_events(user_id, [("orb_state_updated", res["snapshot"])])

                elif msg_type == "pir_presence":
                    snap = orb_service.set_orb_presence(db, user_id, detected=bool(payload.get("detected", True)), device=dev)
                    await _publish_events(user_id, [("orb_state_updated", snap)])

                elif msg_type == "physical_button":
                    res, events = await orb_service.handle_physical_button(
                        db,
                        user_obj,
                        str(payload.get("button") or ""),
                        device=dev,
                        action=str(payload.get("action") or "short"),
                    )
                    await _publish_events(user_id, events)

                elif msg_type in {"pause", "pause_session"}:
                    res = orb_service.pause_focus_session(db, user_id, dev)
                    await _publish_events(user_id, [("orb_state_updated", res["snapshot"])])

                elif msg_type in {"resume", "resume_session"}:
                    res = orb_service.resume_focus_session(db, user_id, dev)
                    await _publish_events(user_id, [("orb_state_updated", res["snapshot"])])

                elif msg_type in {"end_session", "end"}:
                    res = orb_service.end_focus_session(db, user_id, dev)
                    await _publish_events(user_id, [("orb_state_updated", res["snapshot"])])

                elif msg_type == "next_step":
                    res, events = await orb_service.execute_orb_command(db, user_obj, "next", device=dev)
                    await _publish_events(user_id, events)

                elif msg_type == "voice_command":
                    cmd = str(payload.get("command") or "")
                    if not cmd and payload.get("transcript"):
                        cmd = orb_service.recognize_voice_command(str(payload.get("transcript"))) or ""
                    res, events = await orb_service.execute_orb_command(db, user_obj, cmd, device=dev)
                    await _publish_events(user_id, events)
                    if "error" in res:
                        await websocket.send_text(json.dumps({"event": "error", "data": res}))
                    else:
                        await websocket.send_text(json.dumps({"event": "orb_command_result", "data": res}))

                elif msg_type == "rfid_scan":
                    res = await orb_service.scan_rfid_tag(db, user_obj, str(payload.get("rfid_uid") or ""), device=dev)
                    await _publish_events(user_id, [("checklist_updated", res["checklist"])])
                    await websocket.send_text(json.dumps({"event": "rfid_scanned", "data": res}))

                elif msg_type == "voice_start":
                    audio_buffer.clear()
                    voice_format = str(payload.get("format") or "pcm16")
                    voice_sample_rate = int(payload.get("sample_rate") or 16000)
                    dev.current_state = "voice_ingestion"
                    db.commit()
                    snap = orb_service.get_orb_snapshot(db, user_id, dev)
                    await _publish_events(user_id, [("orb_state_updated", snap)])

                elif msg_type == "voice_cancel":
                    audio_buffer.clear()
                    dev.current_state = "surplus_focus" if dev.session_end_at else "idle"
                    db.commit()
                    snap = orb_service.get_orb_snapshot(db, user_id, dev)
                    await _publish_events(user_id, [("orb_state_updated", snap)])

                elif msg_type == "voice_commit":
                    captured = bytes(audio_buffer)
                    audio_buffer.clear()
                    try:
                        res = await orb_service.process_voice_ingestion(
                            db,
                            user_obj,
                            audio_bytes=captured,
                            audio_format=voice_format,
                            sample_rate=voice_sample_rate,
                            device=dev,
                        )
                        await _publish_events(user_id, [
                            ("task_ingested", res["task"]),
                            ("orb_voice_processed", {"transcript": res["transcript"], "task": res["task"], "tts": res.get("tts")}),
                            ("orb_state_updated", res["snapshot"]),
                        ])
                        await websocket.send_text(json.dumps({"event": "orb_voice_result", "data": res}))
                    except ValueError as exc:
                        dev.current_state = "surplus_focus" if dev.session_end_at else "idle"
                        db.commit()
                        await websocket.send_text(json.dumps({"event": "error", "data": {"detail": str(exc)}}))

                elif msg_type == "tts_request":
                    text_to_speak = str(payload.get("text") or "").strip()
                    tts = await synthesize_speech_wav(text_to_speak, language=user_obj.language or "en")
                    await websocket.send_text(json.dumps({"event": "orb_tts", "data": tts}))

                else:
                    await websocket.send_text(json.dumps({"event": "ack", "data": {"received": msg_type}}))

    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.disconnect(websocket, user_id)
        with _ws_db_session(websocket) as db:
            dev = db.query(OrbDevice).filter(OrbDevice.id == device_id).first()
            if dev:
                dev.is_online = False
                db.commit()
