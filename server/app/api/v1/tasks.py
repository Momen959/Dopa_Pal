"""
Task and bubble API endpoints.

All NLP/AI logic is delegated to ``task_service`` → ``AIService``.
These routes handle HTTP concerns only: request validation, response
shaping, WebSocket broadcasting, and error mapping.
"""

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status, UploadFile, File, Form
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from datetime import datetime, date
from typing import List, Optional, Dict, Any
from app.core.database import get_db
from app.models.user import User
from app.models.task import Task, SubBlock
from app.models.state import StateLog
from app.services import task_service, reward_service, focus_mode, enhanced_notification
from app.services.speech_to_text import speech_to_text_service, convert_audio_to_text_async
from app.services.websocket_manager import manager as ws_manager
from app.services.duration_parser import parse_duration, format_duration
from app.services.ai.schemas import SegmentationInput, SegmentationOutput
import logging

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Tasks"])


# ---------- Schemas ----------

class TaskIngestRequest(BaseModel):
    source_text: str = Field(..., min_length=1, description="Raw text to parse via NLP pipeline")
    source_type: str = Field(..., description="'highlight', 'voice', 'manual', 'calendar'")


class SegmentationRequest(BaseModel):
    """Mirrors SegmentationInput but with server-defaulted timestamp."""
    raw_input: str = Field(..., min_length=1, description="Raw chaotic text to segment")
    deadline_timestamp: Optional[datetime] = Field(None, description="ISO deadline")
    user_estimated_duration_minutes: Optional[int] = Field(None, gt=0, description="Estimated minutes")


class TaskCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    deadline: datetime
    estimated_hours: float = Field(..., gt=0, le=200)
    interest_tag: Optional[str] = None
    source_type: str = "manual"


class TaskUpdateRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    deadline: Optional[datetime] = None
    estimated_hours: Optional[float] = None
    pinch_score: Optional[float] = None
    interest_tag: Optional[str] = None
    energy_price: Optional[int] = Field(None, ge=1, le=5000)
    intensity_class: Optional[str] = None
    hard_deadline: Optional[bool] = None
    interest_score: Optional[float] = Field(None, ge=0.0, le=1.0)
    status: Optional[str] = None


class SubBlockResponse(BaseModel):
    id: int
    sequence: int
    title: Optional[str] = None
    duration_minutes: int
    scheduled_date: date
    status: str

    class Config:
        from_attributes = True


class TaskResponse(BaseModel):
    id: int
    title: str
    deadline: Optional[datetime] = None
    estimated_hours: float
    interest_tag: Optional[str]
    status: str
    source_type: Optional[str] = None
    raw_source_text: Optional[str] = None
    pinch_score: Optional[float] = None
    energy_price: Optional[int] = None
    intensity_class: Optional[str] = None
    hard_deadline: bool = False
    interest_score: Optional[float] = None
    external_provider: Optional[str] = None
    external_id: Optional[str] = None
    external_url: Optional[str] = None
    sub_blocks: List[SubBlockResponse]

    class Config:
        from_attributes = True


def get_or_create_default_user(db: Session) -> User:
    """Mock/session default user for the ambient runner."""
    user = db.query(User).first()
    if not user:
        from datetime import time
        user = User(
            email="default_user@dopapal.app",
            name="Default User",
            wake_time_pref=time(7, 30)
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


# ---------- Task Endpoints ----------

@router.post("/tasks/ingest", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def api_ingest_task(payload: TaskIngestRequest, db: Session = Depends(get_db)):
    """
    NLP-powered task ingestion: parses raw text through the AI pipeline.
    If the source_type is voice, it transcribes the base64 audio payload first.
    """
    # FR-CAP-13 / NFR-PRIV-01: log size and source only — never captured user text.
    logger.info("Task ingest request received: length=%d source_type=%s", len(payload.source_text or ""), payload.source_type)

    user = get_or_create_default_user(db)
    
    text_to_parse = payload.source_text

    # If it's a voice note, intercept and run the async multilingual speech-to-text pipeline
    if payload.source_type == "voice":
        try:
            logger.info("Voice ingestion detected. Routing payload to async Speech-to-Text Service...")
            ai = task_service.get_ai_service()
            cleanup_llm = ai._llm_client if (ai._options.use_llm and ai._llm_client) else None
            text_to_parse = await convert_audio_to_text_async(
                payload.source_text,
                source_type="voice",
                language=user.language,
                cleanup_llm=cleanup_llm,
            )
        except ValueError as e:
            # Catch transcription failures (like UnknownValueError) and map to 422
            raise HTTPException(status_code=422, detail=str(e))

    try:
        task = task_service.ingest_from_raw_text(
            db=db,
            user_id=user.id,
            raw_text=text_to_parse,  # Passes the clean transcription string to NLP!
            source_type=payload.source_type,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # Broadcast task creation to connected clients
    await ws_manager.publish(user.id, "task_ingested", {
        "task_id": task.id,
        "title": task.title,
        "pinch_score": task.pinch_score,
        "sub_block_count": len(task.sub_blocks),
    })

    return task


@router.post("/tasks/ingest-voice", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def api_ingest_voice_task(
    file: UploadFile = File(..., description="Raw binary voice recording file"),
    source_type: str = Form("voice"),
    db: Session = Depends(get_db)
):
    """
    Production-ready voice task ingestion endpoint.
    Streams raw binary media data directly, transcribes it, and routes to the NLP pipeline.
    """
    user = get_or_create_default_user(db)
    
    try:
        # Read the binary stream data directly out of the incoming file payload
        audio_bytes = await file.read()
        logger.info(f"📥 Received streaming multipart file. Size: {len(audio_bytes)} bytes")
        
        if not audio_bytes:
            raise HTTPException(status_code=422, detail="Uploaded file is empty.")

        # Pass raw bytes straight to non-blocking multilingual Whisper/STT pipeline
        ai = task_service.get_ai_service()
        cleanup_llm = ai._llm_client if (ai._options.use_llm and ai._llm_client) else None
        transcribed_text = await speech_to_text_service.audio_bytes_to_text_async(
            audio_bytes,
            language=user.language,
            cleanup_llm=cleanup_llm,
        )
        
    except ValueError as val_err:
        raise HTTPException(status_code=422, detail=str(val_err))
    except Exception as err:
        logger.error(f"Failed to handle voice file stream processing: {str(err)}")
        raise HTTPException(status_code=500, detail="Internal server error handling media block.")

    # Route the transcribed clean string directly into your existing NLP service engine
    try:
        task = task_service.ingest_from_raw_text(
            db=db,
            user_id=user.id,
            raw_text=transcribed_text,
            source_type=source_type,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # Broadcast task creation updates over websockets
    await ws_manager.publish(user.id, "task_ingested", {
        "task_id": task.id,
        "title": task.title,
        "pinch_score": task.pinch_score,
        "sub_block_count": len(task.sub_blocks),
    })

    return task

# ---------- Task Segmentation Endpoint ----------

@router.post("/tasks/segment", response_model=SegmentationOutput)
async def api_segment_task(payload: SegmentationRequest):
    """
    Task Segmentation Agent endpoint.

    Accepts raw, chaotic task input and returns a structured, multi-day
    execution plan with micro-steps, behavioral tips, and fog-of-war masking.
    This endpoint is stateless — it does NOT persist anything to the database.
    """
    ai = task_service.get_ai_service()

    segmentation_input = SegmentationInput(
        raw_input=payload.raw_input,
        current_timestamp=datetime.now(),
        deadline_timestamp=payload.deadline_timestamp,
        user_estimated_duration_minutes=payload.user_estimated_duration_minutes,
    )

    return ai.segment(segmentation_input)


@router.post("/tasks/create", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def api_create_task(payload: TaskCreateRequest, db: Session = Depends(get_db)):
    """
    Structured task creation: accepts pre-filled fields (no NLP parsing),
    but still uses the AI module for chunking and PINCH scoring.
    """
    user = get_or_create_default_user(db)

    task = task_service.create_manual_task(
        db=db,
        user_id=user.id,
        title=payload.title,
        deadline=payload.deadline,
        estimated_hours=payload.estimated_hours,
        interest_tag=payload.interest_tag,
        source_type=payload.source_type,
    )

    await ws_manager.publish(user.id, "task_ingested", {
        "task_id": task.id,
        "title": task.title,
        "pinch_score": task.pinch_score,
        "sub_block_count": len(task.sub_blocks),
    })

    return task


@router.get("/tasks", response_model=List[TaskResponse])
def api_get_tasks(db: Session = Depends(get_db)):
    """Returns all tasks for the current user."""
    user = get_or_create_default_user(db)
    tasks = db.query(Task).filter(Task.user_id == user.id).order_by(Task.created_at.desc()).all()
    return tasks


@router.post("/tasks/{task_id}/complete")
async def api_complete_task(task_id: int, db: Session = Depends(get_db)):
    """Marks an entire task as completed."""
    user = get_or_create_default_user(db)
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == user.id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    task.status = "completed"
    db.commit()
    await ws_manager.publish(user.id, "task_updated", {"task_id": task.id, "status": "completed"})

    return {"message": "Task completed successfully"}

@router.delete("/tasks/{task_id}")
async def api_delete_task(task_id: int, db: Session = Depends(get_db)):
    """Deletes a task."""
    user = get_or_create_default_user(db)
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == user.id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    db.delete(task)
    db.commit()
    await ws_manager.publish(user.id, "task_deleted", {"task_id": task_id})

    return {"message": "Task deleted successfully"}

@router.patch("/tasks/{task_id}", response_model=TaskResponse)
async def api_update_task(task_id: int, payload: TaskUpdateRequest, db: Session = Depends(get_db)):
    """Updates a task."""
    user = get_or_create_default_user(db)
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == user.id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    if payload.title is not None:
        task.title = payload.title
    if payload.deadline is not None:
        task.deadline = payload.deadline
    if payload.estimated_hours is not None:
        task.estimated_hours = payload.estimated_hours
    if payload.pinch_score is not None:
        task.pinch_score = payload.pinch_score
    if payload.interest_tag is not None:
        task.interest_tag = payload.interest_tag
    if payload.energy_price is not None:
        task.energy_price = payload.energy_price
    if payload.intensity_class is not None:
        task.intensity_class = payload.intensity_class
    if payload.hard_deadline is not None:
        task.hard_deadline = payload.hard_deadline
    if payload.interest_score is not None:
        task.interest_score = payload.interest_score
    if payload.status is not None and payload.status in {"pending", "completed", "failed"}:
        task.status = payload.status

    db.commit()
    db.refresh(task)
    await ws_manager.publish(user.id, "task_updated", {"task_id": task.id, "title": task.title, "status": task.status})
    return task


@router.post("/sub-blocks/{sub_block_id}/complete")
async def api_complete_sub_block(sub_block_id: int, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    result = reward_service.complete_sub_block(db, user.id, sub_block_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    # Broadcast completion event
    await ws_manager.publish(user.id, "block_completed", {
        "sub_block_id": sub_block_id,
        "task_completed": result.get("task_completed", False),
        "unlocked_theme": result.get("unlocked_theme"),
        "interest_vault_fact": result.get("interest_vault_fact"),
    })

    return result


class SubBlockUpdateRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    duration_minutes: Optional[int] = Field(None, gt=0, le=480)
    scheduled_date: Optional[date] = None


@router.patch("/sub-blocks/{sub_block_id}", response_model=SubBlockResponse)
async def api_update_sub_block(sub_block_id: int, payload: SubBlockUpdateRequest, db: Session = Depends(get_db)):
    """Update a sub-block's title, duration, or scheduled date."""
    user = get_or_create_default_user(db)
    sub_block = (
        db.query(SubBlock)
        .join(Task)
        .filter(SubBlock.id == sub_block_id, Task.user_id == user.id)
        .first()
    )
    if not sub_block:
        raise HTTPException(status_code=404, detail="Sub-block not found")

    if payload.title is not None:
        sub_block.title = payload.title
    if payload.duration_minutes is not None:
        sub_block.duration_minutes = payload.duration_minutes
    if payload.scheduled_date is not None:
        sub_block.scheduled_date = payload.scheduled_date

    db.commit()
    db.refresh(sub_block)
    await ws_manager.publish(user.id, "task_updated", {"task_id": sub_block.task_id, "sub_block_id": sub_block.id})
    return sub_block


@router.post("/sub-blocks/{sub_block_id}/undo")
async def api_undo_sub_block(sub_block_id: int, db: Session = Depends(get_db)):
    """Undo a completed sub-block, reverting it to pending."""
    user = get_or_create_default_user(db)
    sub_block = (
        db.query(SubBlock)
        .join(Task)
        .filter(SubBlock.id == sub_block_id, Task.user_id == user.id)
        .first()
    )
    if not sub_block:
        raise HTTPException(status_code=404, detail="Sub-block not found")

    if sub_block.status != "completed":
        raise HTTPException(status_code=400, detail="Sub-block is not completed")

    sub_block.status = "pending"
    sub_block.completed_at = None

    # If parent task was marked completed, revert it to pending
    task = db.query(Task).filter(Task.id == sub_block.task_id).first()
    if task and task.status == "completed":
        task.status = "pending"

    db.commit()
    db.refresh(sub_block)

    await ws_manager.publish(user.id, "block_undone", {
        "sub_block_id": sub_block_id,
        "task_id": sub_block.task_id,
    })

    return {"status": "success", "sub_block_id": sub_block_id, "task_reverted": task.status == "pending" if task else False}


# ---------- Bubble Endpoint ----------

@router.get("/bubble/next")
def api_get_next_bubble(db: Session = Depends(get_db)):
    """
    Returns the next task bubble for the user, ranked by the PINCH engine
    using today's cognitive state score for energy-aware prioritisation.

    Response includes a primary block and optional bonus blocks (only shown
    when state_score >= 50, per Design Rule #1).
    """
    user = get_or_create_default_user(db)

    last_log = db.query(StateLog).filter(
        StateLog.user_id == user.id
    ).order_by(StateLog.id.desc()).first()
    state_score = last_log.computed_state_score if last_log else 75.0

    scored_blocks = task_service.get_ranked_pending_blocks(db, user.id, state_score)
    focus_multiplier = focus_mode.focus_mode_service.get_focus_mode_priority_multiplier()
    if focus_multiplier != 1.0 and scored_blocks:
        scored_blocks = sorted(
            [(sb, round(score * focus_multiplier, 4)) for sb, score in scored_blocks],
            key=lambda item: item[1],
            reverse=True,
        )

    if not scored_blocks:
        return {
            "state_score": state_score,
            "mode": "calm",
            "primary_block": None,
            "bonus_blocks": [],
        }

    primary_block, primary_score = scored_blocks[0]
    bonus_blocks = []

    if state_score >= 50.0 and len(scored_blocks) > 1:
        for sb, _score in scored_blocks[1:3]:
            bonus_blocks.append({
                "sub_block_id": sb.id,
                "task_title": sb.task.title,
                "block_title": sb.title,
                "duration_minutes": sb.duration_minutes,
                "pinch_score": round(_score, 2),
            })

    mode = "focused" if state_score >= 50.0 else "chill"

    return {
        "state_score": state_score,
        "mode": mode,
        "primary_block": {
            "sub_block_id": primary_block.id,
            "task_title": primary_block.task.title,
            "block_title": primary_block.title,
            "duration_minutes": primary_block.duration_minutes,
            "pinch_score": round(primary_score, 2),
            "interest_tag": primary_block.task.interest_tag,
        },
        "bonus_blocks": bonus_blocks,
    }


# ---------- AI Summary Endpoint ----------

_LANG_NAMES = {
    "en": "English",
    "ar": "Arabic",
    "fr": "French",
    "es": "Spanish",
    "de": "German",
    "tr": "Turkish",
    "fa": "Persian",
    "ur": "Urdu",
    "hi": "Hindi",
    "ja": "Japanese",
    "zh": "Chinese",
}


@router.get("/bubble/summary")
def api_get_ai_summary(db: Session = Depends(get_db)):
    """
    Returns an AI-generated motivational summary of remaining tasks,
    localized to the user's configured language with failure-neutral calibration notes.
    """
    user = get_or_create_default_user(db)
    raw_lang = (user.language or "en").lower()
    base_lang = raw_lang.split("-")[0].split("_")[0]
    is_ar = base_lang == "ar"
    target_lang = _LANG_NAMES.get(base_lang, "English")

    pending_tasks = db.query(Task).filter(
        Task.user_id == user.id,
        Task.status == "pending"
    ).order_by(Task.pinch_score.desc()).all()

    latest_state = db.query(StateLog).filter(StateLog.user_id == user.id).order_by(StateLog.date.desc()).first()
    state_score = float(latest_state.computed_state_score) if latest_state else 75.0
    low_energy = state_score < 50.0

    today = date.today()
    past_due_blocks = db.query(SubBlock).join(Task).filter(
        Task.user_id == user.id,
        SubBlock.status == "pending",
        SubBlock.scheduled_date < today,
    ).count()

    if not pending_tasks:
        return {
            "text": (
                "أنت بطل! 🌟 لقد أنهيت كل مهامك لليوم. استرح الآن واستمتع بجرعة الدوبامين! 🧠✨"
                if is_ar
                else "All clear! You've finished every pending task. Take a well-earned breather."
            )
        }

    task_count = len(pending_tasks)
    titles = [t.title for t in pending_tasks[:3]]

    ai = task_service.get_ai_service()
    if ai._options.use_llm and ai._llm_client is not None:
        try:
            task_lines = "; ".join(
                f"{t.title} (~{t.estimated_hours}h)" for t in pending_tasks[:4]
            )
            calibration_hint = (
                "Mention calmly that missed time can be absorbed with zero guilt."
                if past_due_blocks > 0 or low_energy
                else "Keep tone upbeat and effortless."
            )
            prompt = (
                f"Write 2 concise, warm, failure-neutral sentences in {target_lang} "
                f"summarizing {task_count} pending tasks: {task_lines}. "
                f"User energy score is {round(state_score)}/100. "
                f"Recommend starting with '{titles[0]}' as the smallest next step. "
                f"{calibration_hint} Do not output JSON or markdown tables."
            )
            summary_text = ai._llm_client.chat(
                messages=[{"role": "user", "content": prompt}],
                system_prompt="You are DopaPal, a warm, failure-neutral ADHD productivity coach.",
                max_tokens=220,
            ).strip()
            if summary_text:
                return {"text": summary_text}
        except Exception as exc:
            logger.debug("LLM summary fallback engaged: %s", exc)

    if is_ar:
        names_str = " و ".join(titles[:2])
        if task_count > 2:
            names_str += f" و {task_count - 2} مهام أخرى"
        calm_note = " لا بأس بتأخر أي جلسة، سنعيد توزيعها بهدوء دون ضغط." if (past_due_blocks > 0 or low_energy) else ""
        return {
            "text": f"وقت التركيز! ⚡ لديك {task_count} مهام متبقية، أهمها الآن: {names_str}.{calm_note} ابدأ بأول خطوة صغيرة الآن! 🎯"
        }

    names_str = ", ".join(titles[:2])
    if task_count > 2:
        names_str += f" (+{task_count - 2} more)"
    calm_note = " Any missed blocks can smoothly reflow into calmer slices." if (past_due_blocks > 0 or low_energy) else ""
    return {
        "text": f"You have {task_count} pending task{'s' if task_count != 1 else ''}, starting with {names_str}.{calm_note} Pick just the first micro-step and let momentum carry you."
    }

# ---------- Duration Parser Endpoint ----------

class DurationParseRequest(BaseModel):
    duration: str = Field(..., description="Duration string to parse (e.g., '1.5 hours', '45 minutes', 'quick')")

class DurationParseResponse(BaseModel):
    hours: float = Field(..., description="Duration in hours")
    formatted: str = Field(..., description="Human-readable formatted duration")

@router.post("/parse-duration", response_model=DurationParseResponse)
def parse_duration_endpoint(request: DurationParseRequest):
    """
    Parse a duration string and convert it to hours.
    
    This endpoint provides a robust duration parser that can handle various
    natural language inputs for task duration estimation, making it much
    more flexible and user-friendly than the rigid string-matching approach
    used in the current implementation.
    
    Args:
        request: Duration string to parse
        
    Returns:
        Parsed duration in hours and formatted human-readable string
    """
    hours = parse_duration(request.duration)
    
    # Format the duration for display
    formatted = format_duration(hours)
    
    return DurationParseResponse(hours=hours, formatted=formatted)

# ---------- Focus Mode Endpoint ----------

class FocusModeToggleRequest(BaseModel):
    is_active: bool = Field(..., description="Whether to activate focus mode")
    duration_minutes: Optional[int] = Field(None, description="Optional duration in minutes for focus mode")

class FocusModeStateResponse(BaseModel):
    is_active: bool = Field(..., description="Whether focus mode is active")
    start_time: Optional[float] = Field(None, description="Focus mode start timestamp")
    end_time: Optional[float] = Field(None, description="Focus mode end timestamp")
    priority_boost: float = Field(..., description="Priority boost multiplier during focus mode")

@router.post("/focus-mode/toggle", response_model=FocusModeStateResponse)
async def toggle_focus_mode_endpoint(request: FocusModeToggleRequest, db: Session = Depends(get_db)):
    """Toggle focus mode on or off — server-persisted in `focus_modes` (FR-INT-06, AC-INT-04)."""
    from app.services import interrupt_service
    user = get_or_create_default_user(db)

    row, _released = interrupt_service.set_focus_mode(
        db,
        account_id=user.id,
        is_active=request.is_active,
        duration_minutes=request.duration_minutes,
    )
    focus_mode.toggle_focus_mode(
        is_active=request.is_active,
        duration_minutes=request.duration_minutes,
    )
    await ws_manager.publish(user.id, "focus_mode_updated", {
        "is_active": row.on,
        "priority_boost": row.priority_boost,
    })

    return FocusModeStateResponse(
        is_active=bool(row.on),
        start_time=row.started_at.timestamp() if row.started_at else None,
        end_time=row.ends_at.timestamp() if row.ends_at else None,
        priority_boost=float(row.priority_boost),
    )

@router.get("/focus-mode/state", response_model=FocusModeStateResponse)
def get_focus_mode_state_endpoint(db: Session = Depends(get_db)):
    """Get server-persisted focus mode state (FR-INT-06, AC-INT-04)."""
    from app.services import interrupt_service
    user = get_or_create_default_user(db)
    row, _released = interrupt_service.get_focus_mode(db, account_id=user.id)

    return FocusModeStateResponse(
        is_active=bool(row.on),
        start_time=row.started_at.timestamp() if row.started_at else None,
        end_time=row.ends_at.timestamp() if row.ends_at else None,
        priority_boost=float(row.priority_boost),
    )

# ---------- Enhanced Notification Endpoint ----------

class EnhancedNotificationRequest(BaseModel):
    type: enhanced_notification.NotificationType = Field(..., description="Type of notification")
    title: str = Field(..., description="Notification title")
    body: str = Field(..., description="Notification body")
    icon: Optional[str] = Field(None, description="Notification icon")
    actions: Optional[List[Dict[str, Any]]] = Field(None, description="Notification actions")
    audio_type: Optional[str] = Field(None, description="Audio type for feedback")
    priority: str = Field("normal", description="Notification priority")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Notification metadata")

@router.post("/notifications/enhanced", response_model=dict)
async def create_enhanced_notification_endpoint(request: EnhancedNotificationRequest, db: Session = Depends(get_db)):
    """FR-INT-01/02/09: route all non-interrupt notifications quietly into the Bubble queue."""
    from app.services import interrupt_service
    user = get_or_create_default_user(db)
    routed = interrupt_service.route_event(
        db,
        account_id=user.id,
        kind=str(request.type.value if hasattr(request.type, "value") else request.type),
        title=request.title,
        message=request.body,
        payload=request.metadata,
    )
    return {
        "id": (routed.get("item") or {}).get("item_id") or (routed.get("event") or {}).get("event_id") or "routed",
        "title": request.title,
        "body": request.body,
        "audio_file": None,  # FR-INT-01/08/09: never play audio for non-interrupt queue items
        "decision": routed["decision"],
        "os_notification": False,
        "orb_speak": bool(routed.get("orb_speak", False)),
    }

# ---------- WebSocket Endpoint ----------

@router.websocket("/ws/{user_id}")
async def websocket_endpoint(websocket: WebSocket, user_id: int):
    await ws_manager.connect(websocket, user_id)
    try:
        while True:
            # Keep connection alive; client can send pings or commands
            data = await websocket.receive_text()
            # Echo acknowledgment — extensible for client-to-server commands
            await websocket.send_text(f'{{"event":"ack","data":{{"received":true}}}}')
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket, user_id)
