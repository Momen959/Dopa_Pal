"""Capture draft endpoints implementing SRS v1.2 Flow 1 (FR-CAP-01..17)."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_server_storage
from app.core.database import get_db
from app.models.memory import TaskDraft
from app.models.user import User
from app.services import task_service
from app.services.draft_service import (
    confirm_draft,
    create_draft,
    discard_draft,
    serialize_draft,
    update_draft,
)
from app.services.speech_to_text import speech_to_text_service
from app.services.websocket_manager import manager as ws_manager

router = APIRouter(prefix="/drafts", tags=["Drafts"])


class DraftCreateRequest(BaseModel):
    raw_text: str = Field(..., min_length=1)
    source_type: str = "assistant"
    source_message_id: Optional[int] = None
    title: Optional[str] = None
    deadline: Optional[str] = None
    estimated_hours: Optional[float] = Field(default=None, ge=0.25, le=200.0)
    intensity_class: Optional[str] = None


class DraftUpdateRequest(BaseModel):
    title: Optional[str] = None
    deadline: Optional[str] = None
    no_deadline_confirmed: Optional[bool] = None
    estimated_hours: Optional[float] = Field(default=None, ge=0.25, le=200.0)
    energy_price: Optional[float] = Field(default=None, ge=1.0, le=5000.0)
    intensity_class: Optional[str] = None
    interest_tag: Optional[str] = None
    blocks: Optional[list[dict[str, Any]]] = None


class DraftConfirmRequest(BaseModel):
    allow_no_deadline: bool = False


@router.get("")
def api_list_drafts(
    status: str = "draft",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(TaskDraft).filter(TaskDraft.user_id == user.id)
    if status != "all":
        q = q.filter(TaskDraft.status == status)
    rows = q.order_by(TaskDraft.created_at.desc()).all()
    return {"drafts": [serialize_draft(d) for d in rows]}


@router.get("/{draft_id}")
def api_get_draft(
    draft_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return a single capture draft strictly scoped to the signed-in account (FR-ACC-01)."""
    draft = db.query(TaskDraft).filter(TaskDraft.id == draft_id, TaskDraft.user_id == user.id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    return {"draft": serialize_draft(draft)}


@router.post("")
def api_create_draft(
    payload: DraftCreateRequest,
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
    ai = task_service.get_ai_service()
    llm_client = ai._llm_client if (ai._options.use_llm and ai._llm_client) else None
    draft = create_draft(
        db=db,
        user_id=user.id,
        raw_text=payload.raw_text,
        source_type=payload.source_type,
        source_message_id=payload.source_message_id,
        title_override=payload.title,
        estimated_hours_override=payload.estimated_hours,
        intensity_class_override=payload.intensity_class,
        llm_client=llm_client,
    )
    if payload.deadline:
        draft = update_draft(db, draft, deadline_text=payload.deadline)
    return {"draft": serialize_draft(draft)}


@router.post("/voice")
async def api_create_voice_draft(
    file: UploadFile = File(..., description="Raw binary voice recording file"),
    source_type: str = Form("voice"),
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
    """FR-CAP-16: Voice capture door enters the exact same draft flow (never writes tasks directly)."""
    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=422, detail="Uploaded audio file is empty.")

    try:
        ai = task_service.get_ai_service()
        cleanup_llm = ai._llm_client if (ai._options.use_llm and ai._llm_client) else None
        transcribed = await speech_to_text_service.audio_bytes_to_text_async(
            audio_bytes,
            language=user.language,
            cleanup_llm=cleanup_llm,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    draft = create_draft(
        db=db,
        user_id=user.id,
        raw_text=transcribed,
        source_type=source_type or "voice",
    )
    return {"draft": serialize_draft(draft)}


@router.patch("/{draft_id}")
def api_update_draft(
    draft_id: str,
    payload: DraftUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    draft = db.query(TaskDraft).filter(TaskDraft.id == draft_id, TaskDraft.user_id == user.id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.status != "draft":
        raise HTTPException(status_code=409, detail=f"Draft is already {draft.status}")
    draft = update_draft(
        db,
        draft,
        title=payload.title,
        deadline_text=payload.deadline,
        no_deadline_confirmed=payload.no_deadline_confirmed,
        estimated_hours=payload.estimated_hours,
        energy_price=payload.energy_price,
        intensity_class=payload.intensity_class,
        interest_tag=payload.interest_tag,
        blocks=payload.blocks,
    )
    return {"draft": serialize_draft(draft)}


@router.post("/{draft_id}/confirm")
async def api_confirm_draft(
    draft_id: str,
    payload: DraftConfirmRequest = DraftConfirmRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    draft = db.query(TaskDraft).filter(TaskDraft.id == draft_id, TaskDraft.user_id == user.id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    was_confirmed = draft.status == "confirmed"
    draft, task, err = confirm_draft(db, draft, allow_no_deadline=payload.allow_no_deadline)
    if err:
        raise HTTPException(status_code=400, detail=err)

    if task is not None and not was_confirmed:
        try:
            await ws_manager.publish(user.id, "task_ingested", {
                "task_id": task.id,
                "title": task.title,
                "pinch_score": task.pinch_score,
                "sub_block_count": len(task.sub_blocks or []),
            })
        except Exception:
            pass

    return {
        "draft": serialize_draft(draft),
        "task_id": task.id if task else draft.created_task_id,
        "already_confirmed": was_confirmed,
    }


@router.post("/{draft_id}/discard")
def api_discard_draft(
    draft_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    draft = db.query(TaskDraft).filter(TaskDraft.id == draft_id, TaskDraft.user_id == user.id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.status == "confirmed":
        raise HTTPException(status_code=409, detail="Cannot discard an already-confirmed draft")
    draft = discard_draft(db, draft)
    return {"draft": serialize_draft(draft)}
