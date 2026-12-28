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
from app.api.deps import get_current_user, require_server_storage, resolve_ws_user
from app.core.database import get_db
from app.models.user import User
from app.models.task import Task, SubBlock
from app.models.state import StateLog
from app.services import task_service, reward_service, focus_mode, enhanced_notification, work_service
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
    completed_at: Optional[datetime] = None
    moved_from_date: Optional[date] = None
    moved_count: int = 0
    sub_blocks: List[SubBlockResponse]

    class Config:
        from_attributes = True


class DeadlineProposalRequest(BaseModel):
    deadline: datetime


class BlockProposalRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    duration_minutes: Optional[int] = None
    scheduled_date: Optional[date] = None


class TaskCompleteBody(BaseModel):
    mark_remaining_blocks: Optional[bool] = None
    actual_cost: Optional[int] = Field(None, ge=0, le=5000)


class BlockCompleteBody(BaseModel):
    actual_cost: Optional[int] = Field(None, ge=0, le=5000)


class MoveTomorrowBody(BaseModel):
    reason: str = "moved_to_tomorrow"


# ---------- Task Endpoints ----------

@router.post("/tasks/ingest", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def api_ingest_task(
    payload: TaskIngestRequest,
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
    """
    NLP-powered task ingestion: parses raw text through the AI pipeline.
    If the source_type is voice, it transcribes the base64 audio payload first.
    """
    # FR-CAP-13 / NFR-PRIV-01: log size and source only — never captured user text.
    logger.info("Task ingest request received: length=%d source_type=%s", len(payload.source_text or ""), payload.source_type)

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
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
    """
    Production-ready voice task ingestion endpoint.
    Streams raw binary media data directly, transcribes it, and routes to the NLP pipeline.
    """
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
async def api_segment_task(
    payload: SegmentationRequest,
    _user: User = Depends(get_current_user),
):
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
async def api_create_task(
    payload: TaskCreateRequest,
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
    """
    Structured task creation: accepts pre-filled fields (no NLP parsing),
    but still uses the AI module for chunking and PINCH scoring.
    """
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
def api_get_tasks(
    status: Optional[str] = None,
    search: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns non-deleted tasks for the current user (backward-compatible list endpoint; FR-TSK-01, FR-LOC-07)."""
    from app.services import locale_service

    q = db.query(Task).filter(Task.user_id == user.id, Task.deleted_at.is_(None))
    if status == "open":
        q = q.filter(Task.status != "completed", Task.status != "deleted")
    elif status in ("completed", "done", "history"):
        q = q.filter(Task.status == "completed")
    rows = q.order_by(Task.created_at.desc()).all()
    if search and search.strip():
        rows = [
            t
            for t in rows
            if locale_service.text_matches_normalized_query(t.title, search)
            or locale_service.text_matches_normalized_query(t.raw_source_text, search)
        ]
    return rows


@router.get("/tasks/paged")
def api_get_tasks_paged(
    status: str = "open",
    page: int = 1,
    page_size: int = 25,
    search: Optional[str] = None,
    provider: Optional[str] = None,
    hard_deadline: Optional[bool] = None,
    interest_tag: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-01, FR-TSK-15, FR-TSK-16, AC-TSK-01: filtered, paginated task list with deadline, price, progress."""
    return work_service.list_tasks_paged(
        db,
        user.id,
        status=status,
        search=search,
        provider=provider,
        hard_deadline=hard_deadline,
        interest_tag=interest_tag,
        page=page,
        page_size=page_size,
    )


@router.get("/tasks/history")
def api_get_tasks_history(
    page: int = 1,
    page_size: int = 25,
    search: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-16 / AC-TSK-01: completed tasks history with actual cost, PP awarded, and finished timestamp."""
    return work_service.list_tasks_paged(
        db,
        user.id,
        status="completed",
        search=search,
        page=page,
        page_size=page_size,
    )


@router.get("/tasks/{task_id}", response_model=TaskResponse)
def api_get_task(
    task_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return a single task strictly scoped to the signed-in account (FR-ACC-01)."""
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == user.id, Task.deleted_at.is_(None)).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.get("/tasks/{task_id}/detail")
def api_get_task_detail(
    task_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Flow 8 full task detail (blocks, move history, open spread proposals, linked services & propagation status)."""
    try:
        return work_service.get_task_detail(db, user.id, task_id)
    except work_service.WorkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/tasks/{task_id}/deadline-proposal")
def api_propose_deadline_change(
    task_id: int,
    payload: DeadlineProposalRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-02 & FR-TSK-03 / AC-TSK-02: compute new block spread for deadline change without applying yet."""
    try:
        return work_service.propose_deadline_change(db, user.id, task_id, payload.deadline)
    except work_service.WorkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except work_service.WorkValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/tasks/{task_id}/blocks/{block_id}/proposal")
def api_propose_block_change(
    task_id: int,
    block_id: int,
    payload: BlockProposalRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-06 & FR-TSK-07 / AC-TSK-05: validate block edit strictly (422 if past deadline or out of order) and preview re-spread."""
    try:
        return work_service.propose_block_change(
            db,
            user.id,
            task_id,
            block_id,
            duration_minutes=payload.duration_minutes,
            scheduled_date=payload.scheduled_date,
            title=payload.title,
        )
    except work_service.WorkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except work_service.WorkValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/spread-proposals/{proposal_id}/confirm")
async def api_confirm_spread_proposal(
    proposal_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-03 & FR-TSK-06: confirm and apply a pending deadline/block spread proposal."""
    try:
        res = work_service.confirm_spread_proposal(db, user.id, proposal_id)
    except work_service.WorkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except work_service.WorkValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    await ws_manager.publish(user.id, "task_updated", {"task_id": res["task"]["id"], "spread_confirmed": True})
    return res


@router.post("/spread-proposals/{proposal_id}/cancel")
def api_cancel_spread_proposal(
    proposal_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-03 / AC-TSK-02: cancel a pending spread proposal, keeping old deadline and spread intact."""
    try:
        return work_service.cancel_spread_proposal(db, user.id, proposal_id)
    except work_service.WorkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except work_service.WorkValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/tasks/{task_id}/move-tomorrow")
async def api_move_task_to_tomorrow(
    task_id: int,
    payload: MoveTomorrowBody = MoveTomorrowBody(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-14: move a task to tomorrow keeping its blocks & history and recording origin date."""
    try:
        res = work_service.move_task_to_tomorrow(db, user.id, task_id, reason=payload.reason)
    except work_service.WorkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except work_service.WorkValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    await ws_manager.publish(user.id, "task_updated", {"task_id": task_id, "moved_to": res["to_date"]})
    return res


@router.post("/tasks/{task_id}/retry-propagation")
async def api_retry_task_propagation(
    task_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-11 / AC-TSK-08: retry failed external state propagations for a task."""
    owned = db.query(Task.id).filter(Task.id == task_id, Task.user_id == user.id, Task.deleted_at.is_(None)).first()
    if not owned:
        raise HTTPException(status_code=404, detail="Task not found")
    res = await work_service.retry_failed_propagations(db, user, task_id=task_id, force=True)
    return res


@router.post("/tasks/{task_id}/complete")
async def api_complete_task(
    task_id: int,
    payload: Optional[TaskCompleteBody] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-05, FR-TSK-10, FR-TSK-12, AC-TSK-04, AC-TSK-08:
    One definition of done — prompts when unmarked blocks remain unless `mark_remaining_blocks` is answered."""
    body = payload or TaskCompleteBody()
    try:
        res = await work_service.complete_task_unified(
            db,
            user,
            task_id,
            mark_remaining_blocks=body.mark_remaining_blocks,
            actual_cost=body.actual_cost,
        )
    except work_service.WorkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if res.get("completed"):
        await ws_manager.publish(user.id, "task_updated", {"task_id": task_id, "status": "completed"})
    return res


@router.delete("/tasks/{task_id}")
async def api_delete_task(
    task_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-09 & AC-TSK-07 (IN-APP DELETE):
    Removes ONLY the local DopaPal copy, leaves external sources untouched, and records DismissalRecord."""
    try:
        res = work_service.delete_task_in_app(db, user.id, task_id)
    except work_service.WorkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    await ws_manager.publish(user.id, "task_deleted", {"task_id": task_id, "scope": "local_only"})
    return {"message": "Task deleted locally", **res}

@router.patch("/tasks/{task_id}", response_model=TaskResponse)
async def api_update_task(
    task_id: int,
    payload: TaskUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Updates a task."""
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == user.id, Task.deleted_at.is_(None)).first()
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
async def api_complete_sub_block(
    sub_block_id: int,
    payload: Optional[BlockCompleteBody] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-04, FR-TSK-10, FR-TSK-12, AC-TSK-03: completes block, completes parent task on last block, awards PP once, propagates."""
    body = payload or BlockCompleteBody()
    try:
        result = await work_service.complete_block_unified(
            db, user, sub_block_id, actual_cost=body.actual_cost
        )
    except work_service.WorkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    await ws_manager.publish(user.id, "block_completed", {
        "sub_block_id": sub_block_id,
        "task_completed": result.get("task_completed", False),
        "pp_awarded": result.get("pp_awarded", 0),
    })
    return result


class SubBlockUpdateRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    duration_minutes: Optional[int] = Field(None, gt=0, le=120)
    scheduled_date: Optional[date] = None


@router.get("/sub-blocks/{sub_block_id}", response_model=SubBlockResponse)
def api_get_sub_block(
    sub_block_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return a single sub-block strictly scoped to the signed-in account (FR-ACC-01)."""
    sub_block = (
        db.query(SubBlock)
        .join(Task)
        .filter(SubBlock.id == sub_block_id, Task.user_id == user.id, Task.deleted_at.is_(None))
        .first()
    )
    if not sub_block:
        raise HTTPException(status_code=404, detail="Sub-block not found")
    return sub_block


@router.patch("/sub-blocks/{sub_block_id}", response_model=SubBlockResponse)
async def api_update_sub_block(
    sub_block_id: int,
    payload: SubBlockUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-TSK-07: direct block edit refuses past-deadline or out-of-order dates with 422 (never silently corrects)."""
    sub_block = (
        db.query(SubBlock)
        .join(Task)
        .filter(SubBlock.id == sub_block_id, Task.user_id == user.id, Task.deleted_at.is_(None))
        .first()
    )
    if not sub_block:
        raise HTTPException(status_code=404, detail="Sub-block not found")

    task = sub_block.task
    if payload.scheduled_date is not None:
        if task.deadline is not None and payload.scheduled_date > task.deadline.date():
            raise HTTPException(
                status_code=422,
                detail=f"Refused: date {payload.scheduled_date.isoformat()} lands after task deadline {task.deadline.date().isoformat()}.",
            )
        siblings = sorted(task.sub_blocks or [], key=lambda b: (b.sequence, b.id))
        idx = next((i for i, b in enumerate(siblings) if b.id == sub_block.id), -1)
        if idx > 0 and siblings[idx - 1].scheduled_date and payload.scheduled_date < siblings[idx - 1].scheduled_date:
            raise HTTPException(
                status_code=422,
                detail=f"Refused: block #{sub_block.sequence} date {payload.scheduled_date.isoformat()} is earlier than previous block ({siblings[idx - 1].scheduled_date.isoformat()}).",
            )
        if idx >= 0 and idx + 1 < len(siblings) and siblings[idx + 1].scheduled_date and payload.scheduled_date > siblings[idx + 1].scheduled_date:
            raise HTTPException(
                status_code=422,
                detail=f"Refused: block #{sub_block.sequence} date {payload.scheduled_date.isoformat()} is later than following block ({siblings[idx + 1].scheduled_date.isoformat()}).",
            )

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
async def api_undo_sub_block(
    sub_block_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Undo a completed sub-block, reverting it to pending."""
    sub_block = (
        db.query(SubBlock)
        .join(Task)
        .filter(SubBlock.id == sub_block_id, Task.user_id == user.id, Task.deleted_at.is_(None))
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
def api_get_next_bubble(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Returns the next task bubble for the user, ranked by the PINCH engine
    using today's cognitive state score for energy-aware prioritisation.

    Response includes a primary block and optional bonus blocks (only shown
    when state_score >= 50, per Design Rule #1).
    """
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
def api_get_ai_summary(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Returns an AI-generated motivational summary of remaining tasks,
    localized to the user's configured language with failure-neutral calibration notes.
    """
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
async def toggle_focus_mode_endpoint(
    request: FocusModeToggleRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Toggle focus mode on or off — server-persisted in `focus_modes` (FR-INT-06, AC-INT-04)."""
    from app.services import interrupt_service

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
def get_focus_mode_state_endpoint(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get server-persisted focus mode state (FR-INT-06, AC-INT-04)."""
    from app.services import interrupt_service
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
async def create_enhanced_notification_endpoint(
    request: EnhancedNotificationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-INT-01/02/09: route all non-interrupt notifications quietly into the Bubble queue."""
    from app.services import interrupt_service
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
    """FR-ACC-01, FR-ACC-02: require an active session token matching `user_id` before accepting."""
    provider = websocket.app.dependency_overrides.get(get_db, get_db)
    gen = provider()
    db = next(gen)
    try:
        ws_user = resolve_ws_user(websocket, db)
    finally:
        try:
            gen.close()
        except Exception:
            try:
                db.close()
            except Exception:
                pass

    if ws_user is None or ws_user.id != user_id:
        await websocket.close(code=4001, reason="Authentication required or account mismatch")
        return

    await ws_manager.connect(websocket, user_id)
    try:
        while True:
            # Keep connection alive; client can send pings or commands
            data = await websocket.receive_text()
            # Echo acknowledgment — extensible for client-to-server commands
            await websocket.send_text(f'{{"event":"ack","data":{{"received":true}}}}')
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket, user_id)
