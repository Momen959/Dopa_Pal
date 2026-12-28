"""Flow 7b (Storage) REST router: storage choice, transparency, verified copy->verify->flip->purge moves,
portable export/import, and stateless server-side compute for local mode (FR-ACC-05..09, 12, 13;
FR-SET-04, 07; NFR-PRIV-05; AC-ACC-03..05; AC-SET-03).
"""

from __future__ import annotations

import datetime
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.services import storage_service, task_service
from app.services.ai.rag import AskRAG
from app.services.draft_service import compute_draft_fields_stateless
from app.services.speech_to_text import speech_to_text_service

router = APIRouter(tags=["Storage & Local Compute"])
_stateless_rag = AskRAG()


# ── Schemas ──────────────────────────────────────────────────────────────


class StorageChoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    storage_mode: Literal["server", "device"]
    acknowledged_consequences: bool = False


class ServerToDeviceStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: bool = False
    acknowledged_consequences: bool = False
    available_device_bytes: Optional[int] = Field(default=None, ge=0)


class ServerToDeviceCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dest_counts: dict[str, int]
    dest_checksums: dict[str, str]


class DeviceToServerStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: bool = False
    source_counts: dict[str, int]
    source_checksums: dict[str, str]
    tables: dict[str, list[dict[str, Any]]]
    available_server_bytes: Optional[int] = Field(default=None, ge=0)


class MoveAbortRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(default="Aborted before flip", max_length=500)


class PortableImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bundle: dict[str, Any]


class LocalComputeDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_text: str = Field(..., min_length=1, max_length=4000)
    source_type: str = Field(default="manual", max_length=50)
    estimated_hours: Optional[float] = Field(default=None, ge=0.25, le=200.0)
    intensity_class: Optional[str] = Field(default=None, max_length=64)


class LocalComputeCheckupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer_text: Optional[str] = Field(default=None, max_length=2000)
    level: Optional[Literal["low", "medium", "high"]] = None
    balance_override: Optional[int] = Field(default=None, ge=10, le=150)
    open_tasks: list[dict[str, Any]] = Field(default_factory=list)


class LocalComputeRankRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    balance_remaining: int = Field(default=60, ge=0, le=300)
    weights: dict[str, float] = Field(default_factory=dict)
    tasks: list[dict[str, Any]] = Field(default_factory=list)


class LocalComputeAssistantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=4000)
    language: Optional[str] = Field(default=None, max_length=10)
    day_summary: Optional[dict[str, Any]] = None


# ── Storage Transparency, Initial Choice & Verified Move Endpoints ───────


@router.get("/storage/overview")
def api_storage_overview(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-SET-04 / AC-SET-03: single transparency view (where data lives, what leaves device, what is encrypted)."""
    return storage_service.get_storage_overview(db, user)


@router.post("/storage/choice")
def api_choose_storage_mode(
    payload: StorageChoiceRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-ACC-05 / AC-ACC-03: record initial storage mode after consequences are presented & acknowledged."""
    try:
        return storage_service.choose_initial_storage_mode(
            db,
            user,
            storage_mode=payload.storage_mode,
            acknowledged_consequences=payload.acknowledged_consequences,
        )
    except storage_service.StorageValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except storage_service.StorageConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/storage/move/server-to-device/start")
def api_start_move_server_to_device(
    payload: ServerToDeviceStartRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-ACC-08 / FR-SET-07: Phase 1 of server -> device move (space check + snapshot + journal)."""
    try:
        return storage_service.start_move_server_to_device(
            db,
            user,
            confirm=payload.confirm,
            acknowledged_consequences=payload.acknowledged_consequences,
            available_device_bytes=payload.available_device_bytes,
        )
    except storage_service.StorageSpaceError as exc:
        raise HTTPException(status_code=status.HTTP_507_INSUFFICIENT_STORAGE, detail=str(exc))
    except storage_service.StorageValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except storage_service.StorageConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/storage/move/{move_id}/commit-server-to-device")
def api_commit_move_server_to_device(
    move_id: str,
    payload: ServerToDeviceCommitRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-ACC-08: Phases 2-4 of server -> device move (verify counts+checksums -> flip in 1 tx -> purge server)."""
    try:
        return storage_service.commit_move_server_to_device(
            db,
            user,
            move_id=move_id,
            dest_counts=payload.dest_counts,
            dest_checksums=payload.dest_checksums,
        )
    except storage_service.StorageNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except storage_service.StorageConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/storage/move/device-to-server/start")
def api_start_move_device_to_server(
    payload: DeviceToServerStartRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-ACC-08 / AC-ACC-05: Phases 1-3 of device -> server move (space check -> copy -> verify -> flip in 1 tx)."""
    try:
        return storage_service.execute_move_device_to_server_copy_verify_flip(
            db,
            user,
            confirm=payload.confirm,
            source_counts=payload.source_counts,
            source_checksums=payload.source_checksums,
            tables=payload.tables,
            available_server_bytes=payload.available_server_bytes,
        )
    except storage_service.StorageSpaceError as exc:
        raise HTTPException(status_code=status.HTTP_507_INSUFFICIENT_STORAGE, detail=str(exc))
    except storage_service.StorageValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except storage_service.StorageConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/storage/move/{move_id}/complete-purge")
def api_complete_move_purge(
    move_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-ACC-08 / AC-ACC-05: Phase 4 of device -> server move (device confirms local copy removed post-flip)."""
    try:
        return storage_service.complete_move_device_to_server_purge(db, user, move_id=move_id)
    except storage_service.StorageNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except storage_service.StorageConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/storage/move/{move_id}/abort")
def api_abort_move(
    move_id: str,
    payload: MoveAbortRequest = MoveAbortRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Roll back an unflipped move, leaving source intact and storage_mode unchanged."""
    try:
        return storage_service.abort_move_before_flip(db, user, move_id=move_id, reason=payload.reason)
    except storage_service.StorageNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except storage_service.StorageConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/storage/export")
def api_storage_export(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-ACC-13: portable v2 export with per-table counts & SHA-256 checksums (zero secrets)."""
    return storage_service.export_portable_server_bundle(db, user)


@router.post("/storage/import")
def api_storage_import(
    payload: PortableImportRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-ACC-13: verify checksums & import portable export bundle into server storage."""
    try:
        return storage_service.import_portable_server_bundle(db, user, payload.bundle)
    except storage_service.StorageValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except storage_service.StorageConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


# ── Stateless Server-Side Compute for Local Mode (FR-ACC-06, FR-ACC-07, NFR-PRIV-05) ──
# CRITICAL INVARIANT: NONE of these endpoints write a single row to PostgreSQL!
# Request payloads are held strictly in request RAM and discarded when the response finishes.


@router.post("/local-compute/parse-draft")
def api_local_compute_parse_draft(
    payload: LocalComputeDraftRequest,
    _user: User = Depends(get_current_user),
):
    """FR-ACC-06 & FR-ACC-07: stateless Flow 1 capture parsing with ZERO server DB persistence."""
    ai = task_service.get_ai_service()
    llm_client = ai._llm_client if (ai._options.use_llm and ai._llm_client) else None
    draft_fields = compute_draft_fields_stateless(
        raw_text=payload.raw_text,
        source_type=payload.source_type,
        estimated_hours_override=payload.estimated_hours,
        intensity_class_override=payload.intensity_class,
        llm_client=llm_client,
    )
    return {"persisted_on_server": False, "draft": draft_fields}


@router.post("/local-compute/checkup")
def api_local_compute_checkup(
    payload: LocalComputeCheckupRequest,
    user: User = Depends(get_current_user),
):
    """FR-ACC-06, FR-ACC-07, AC-ACC-03: stateless morning/mid-day check-up computation; persists ZERO rows."""
    text = (payload.answer_text or "").lower()
    tier = payload.level
    if tier is None:
        if any(w in text for w in ("badly", "tired", "exhausted", "rough", "drained", "low", "تعبان", "مرهق")):
            tier = "low"
        elif any(w in text for w in ("great", "rested", "energized", "strong", "high", "نشيط", "كويس")):
            tier = "high"
        else:
            tier = "medium"

    default_balances = {"low": 35, "medium": 65, "high": 95}
    balance_set = int(payload.balance_override) if payload.balance_override is not None else default_balances[tier]
    day_str = datetime.date.today().isoformat()

    total_cost = sum(int(t.get("energy_price") or 10) for t in payload.open_tasks)
    proposed_moves: list[dict[str, Any]] = []
    if total_cost > balance_set and payload.open_tasks:
        running = total_cost
        for t in reversed(payload.open_tasks):
            if running <= balance_set:
                break
            proposed_moves.append({
                "task_id": t.get("id"),
                "title": t.get("title"),
                "action": "move_to_tomorrow",
                "energy_saved": int(t.get("energy_price") or 10),
            })
            running -= int(t.get("energy_price") or 10)

    return {
        "persisted_on_server": False,
        "day": day_str,
        "tier": tier,
        "balance_set": balance_set,
        "proposed_resize": {
            "needed": len(proposed_moves) > 0,
            "proposed_moves": proposed_moves,
        },
        "reply": (
            f"Got it — setting today's energy budget to {balance_set} ({tier} energy). "
            + (
                f"Your open load ({total_cost}) exceeds today's budget; consider moving {len(proposed_moves)} task(s) to tomorrow."
                if proposed_moves
                else "Your open tasks fit comfortably inside today's budget."
            )
        ),
    }


@router.post("/local-compute/rank-day")
def api_local_compute_rank_day(
    payload: LocalComputeRankRequest,
    _user: User = Depends(get_current_user),
):
    """FR-ACC-06 & FR-ACC-07: stateless day ranking over caller-supplied ephemeral task list; ZERO DB writes."""
    w_u = float(payload.weights.get("urgency", 1.0))
    w_f = float(payload.weights.get("feasibility", 1.0))
    w_e = float(payload.weights.get("effort", 0.5))
    w_i = float(payload.weights.get("interest", 0.5))
    today = datetime.date.today()

    ranked = []
    for t in payload.tasks:
        price = max(1, int(t.get("energy_price") or 10))
        fits = 1.0 if price <= payload.balance_remaining else max(0.1, payload.balance_remaining / float(price))
        dl_raw = t.get("deadline")
        urgency = 0.4
        if isinstance(dl_raw, str) and dl_raw:
            try:
                dl_date = datetime.date.fromisoformat(dl_raw[:10])
                days_left = max(0, (dl_date - today).days)
                urgency = 1.0 if days_left == 0 else max(0.15, 1.0 / (1.0 + days_left * 0.4))
            except ValueError:
                pass
        interest = float(t.get("interest_score") or 0.5)
        effort_inv = max(0.1, 1.0 / (1.0 + price / 25.0))
        score = round(w_u * urgency + w_f * fits + w_e * effort_inv + w_i * interest, 4)
        ranked.append({
            "task_id": t.get("id"),
            "title": t.get("title"),
            "energy_price": price,
            "fits_balance": price <= payload.balance_remaining,
            "score": score,
            "reason": "Fits remaining balance" if price <= payload.balance_remaining else "Above remaining balance",
        })

    ranked.sort(key=lambda x: x["score"], reverse=True)
    return {"persisted_on_server": False, "balance_remaining": payload.balance_remaining, "ranked": ranked}


@router.post("/local-compute/assistant")
def api_local_compute_assistant(
    payload: LocalComputeAssistantRequest,
    user: User = Depends(get_current_user),
):
    """FR-ACC-06, FR-ACC-07, AC-ACC-03, NFR-PRIV-05: stateless assistant reply with ZERO server persistence."""
    lang = (payload.language or user.language or "en").lower()
    ai = task_service.get_ai_service()
    llm_client = ai._llm_client if (ai._options.use_llm and ai._llm_client) else None

    context_note = ""
    if payload.day_summary:
        open_cnt = payload.day_summary.get("open_count")
        rem = payload.day_summary.get("balance_remaining")
        context_note = f"Current local-device day snapshot (ephemeral, not stored): open_tasks={open_cnt}, balance_remaining={rem}."

    rag_out = _stateless_rag.answer(
        query=payload.message,
        language=lang,
        llm_client=llm_client,
        memory_summary=context_note,
    )
    return {
        "persisted_on_server": False,
        "reply": rag_out["reply"],
        "sources": rag_out.get("sources", []),
    }


@router.post("/local-compute/transcribe")
async def api_local_compute_transcribe(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    """FR-ACC-06 & NFR-PRIV-05: stateless voice transcription; audio & transcript never persisted on server."""
    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=422, detail="Uploaded audio file is empty.")
    try:
        ai = task_service.get_ai_service()
        cleanup_llm = ai._llm_client if (ai._options.use_llm and ai._llm_client) else None
        transcript = await speech_to_text_service.audio_bytes_to_text_async(
            audio_bytes,
            language=user.language,
            cleanup_llm=cleanup_llm,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"persisted_on_server": False, "transcript": transcript}
