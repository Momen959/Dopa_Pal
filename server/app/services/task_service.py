"""
Task persistence and scheduling service.

All NLP parsing, chunking, and scoring logic is delegated to the AI module
(``app.services.ai``).  This service owns **only** DB persistence and
schedule reflow — the boundary is intentional so that the AI module stays
pure (no SQLAlchemy dependency) and can be tested/iterated independently.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.state import StateLog
from app.models.task import Task, SubBlock
from app.services.ai.chunking import ChunkingEngine
from app.services.ai.schemas import IngestResult, PinchInput, SourceType
from app.services.ai.service import AIService, IngestOptions, resolve_llm_configs
from app.services.duration_parser import parse_duration

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Module-level AI service singleton — initialised once, reused across requests
# ---------------------------------------------------------------------------

def _build_ai_service() -> AIService:
    """Construct the AIService with resolved LLM provider settings from config."""
    use_llm, primary_cfg, fallback_cfgs = resolve_llm_configs(settings)
    options = IngestOptions(
        use_llm=use_llm,
        block_minutes=120,
    )
    return AIService(
        options=options,
        nvidia_config=primary_cfg,
        fallback_configs=fallback_cfgs,
    )


_ai_service: AIService | None = None


def get_ai_service() -> AIService:
    """Lazy singleton so the config is read after app startup."""
    global _ai_service
    if _ai_service is None:
        _ai_service = _build_ai_service()
    return _ai_service


# ---------------------------------------------------------------------------
# Ingestion: raw text → AI parsing → DB persistence
# ---------------------------------------------------------------------------

def ingest_from_raw_text(
    db: Session,
    user_id: int,
    raw_text: str,
    source_type: str,
    interest_tag_override: str | None = None,
    deadline_override: Optional[datetime] = None,
    external_provider: Optional[str] = None,
    external_id: Optional[str] = None,
    external_url: Optional[str] = None,
) -> Task:
    """
    Full NLP-powered ingestion: parse raw text through the AI pipeline,
    then persist the resulting task and sub-blocks to the database.

    If ``interest_tag_override`` is provided it replaces whatever tag the
    AI pipeline extracted (used by Google sync to honour user-configured tags).
    If ``deadline_override`` is provided it overrides the parsed deadline
    and redistributes sub-blocks onto the resulting window.
    """
    ai = get_ai_service()
    ingest_result = ai.ingest(raw_text=raw_text, source_type=source_type)
    if interest_tag_override:
        ingest_result.interest_tag = interest_tag_override
    if deadline_override is not None:
        norm_deadline = (
            deadline_override.replace(tzinfo=None)
            if deadline_override.tzinfo
            else deadline_override
        )
        ingest_result.deadline = norm_deadline
        existing_steps = [
            {"duration_minutes": b.duration_minutes, "title": b.title}
            for b in ingest_result.sub_blocks
        ]
        chunk_res = ChunkingEngine(block_minutes=120).plan_sub_blocks(
            estimated_hours=ingest_result.estimated_hours,
            deadline=norm_deadline,
            title=ingest_result.title,
            interest_tag=ingest_result.interest_tag or "",
            raw_source_text=raw_text,
            ai_sub_tasks=existing_steps or None,
        )
        ingest_result.sub_blocks = chunk_res.sub_blocks
        scored = ai.score_for_bubble(
            candidates={
                "override": PinchInput(
                    deadline=norm_deadline,
                    created_at=datetime.now(),
                    interest_tag=ingest_result.interest_tag,
                    estimated_hours=ingest_result.estimated_hours,
                    raw_source_text=raw_text,
                )
            },
            state_score=50.0,
        )
        if scored:
            ingest_result.pinch_score = scored[0][1].total
    return persist_ingested_task(
        db=db,
        user_id=user_id,
        ingest_result=ingest_result,
        raw_source_text=raw_text,
        source_type=source_type,
        external_provider=external_provider,
        external_id=external_id,
        external_url=external_url,
    )


def persist_ingested_task(
    db: Session,
    user_id: int,
    ingest_result: IngestResult,
    raw_source_text: Optional[str],
    source_type: str,
    external_provider: Optional[str] = None,
    external_id: Optional[str] = None,
    external_url: Optional[str] = None,
) -> Task:
    """
    Persist an ``IngestResult`` (produced by ``AIService.ingest()``) into
    the ``tasks`` and ``sub_blocks`` tables.  This is the single point
    where AI output meets the database.
    """
    task = Task(
        user_id=user_id,
        title=ingest_result.title,
        raw_source_text=raw_source_text,
        source_type=source_type,
        deadline=ingest_result.deadline,
        estimated_hours=ingest_result.estimated_hours,
        interest_tag=ingest_result.interest_tag,
        external_provider=external_provider,
        external_id=external_id,
        external_url=external_url,
        status="pending",
        pinch_score=ingest_result.pinch_score,
    )
    db.add(task)
    db.flush()  # get task.id before inserting sub_blocks

    for plan in ingest_result.sub_blocks:
        sub_block = SubBlock(
            task_id=task.id,
            sequence=plan.sequence,
            title=plan.title,
            duration_minutes=plan.duration_minutes,
            scheduled_date=plan.scheduled_date,
            status="pending",
        )
        db.add(sub_block)

    db.commit()
    db.refresh(task)
    return task


# ---------------------------------------------------------------------------
# Manual task creation (structured input, no NLP parsing needed)
# ---------------------------------------------------------------------------

def create_manual_task(
    db: Session,
    user_id: int,
    title: str,
    deadline: datetime,
    estimated_hours: float,
    interest_tag: Optional[str] = None,
    source_type: str = "manual",
    external_provider: Optional[str] = None,
    external_id: Optional[str] = None,
    external_url: Optional[str] = None,
) -> Task:
    """
    Create a task from structured input (e.g. the manual creation form).
    Still uses the AI module for chunking and PINCH scoring, but skips
    the NLP parsing step since the fields are already provided.
    """
    ai = get_ai_service()

    # Build a synthetic raw text for consistent PINCH scoring
    synthetic_text = f"{title}, deadline {deadline.isoformat()}, about {estimated_hours} hours"

    ingest_result = IngestResult(
        title=title,
        deadline=deadline,
        estimated_hours=estimated_hours,
        interest_tag=interest_tag,
        sub_blocks=[],
        pinch_score=0.0,
    )

    # Use the chunking engine directly via a full ingest call
    full_result = ai.ingest(
        raw_text=synthetic_text,
        source_type=source_type,
    )

    norm_deadline = deadline.replace(tzinfo=None) if deadline.tzinfo else deadline
    sub_blocks = full_result.sub_blocks
    planned_minutes = sum(b.duration_minutes for b in sub_blocks)
    expected_minutes = max(1, round(estimated_hours * 60))
    # Implementation guard (not an SRS requirement): ignore LLM sub-task splits
    # whose total drifts >15m from the caller's stated estimated_hours.
    ai_steps = (
        [{"duration_minutes": b.duration_minutes, "title": b.title} for b in sub_blocks]
        if sub_blocks and abs(planned_minutes - expected_minutes) <= 15
        else None
    )
    chunk_res = ChunkingEngine(block_minutes=120).plan_sub_blocks(
        estimated_hours=estimated_hours,
        deadline=norm_deadline,
        title=title,
        interest_tag=interest_tag or "",
        raw_source_text=synthetic_text,
        ai_sub_tasks=ai_steps,
    )
    scored = ai.score_for_bubble(
        candidates={
            "manual": PinchInput(
                deadline=norm_deadline,
                created_at=datetime.now(),
                interest_tag=interest_tag,
                estimated_hours=estimated_hours,
                raw_source_text=synthetic_text,
            )
        },
        state_score=50.0,
    )
    pinch_score = scored[0][1].total if scored else full_result.pinch_score

    # Preserve caller-provided structured title, deadline, hours, and tag
    ingest_result = IngestResult(
        title=title,
        deadline=norm_deadline,
        estimated_hours=estimated_hours,
        interest_tag=interest_tag,
        sub_blocks=chunk_res.sub_blocks,
        pinch_score=pinch_score,
    )

    return persist_ingested_task(
        db=db,
        user_id=user_id,
        ingest_result=ingest_result,
        raw_source_text=None,
        source_type=source_type,
        external_provider=external_provider,
        external_id=external_id,
        external_url=external_url,
    )


def update_task_deadline(
    db: Session,
    task_id: int,
    user_id: int,
    new_deadline: datetime,
) -> Optional[Task]:
    """Update a task's deadline safely (used by Agent & reflow helpers)."""
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == user_id).first()
    if not task:
        return None
    norm = new_deadline.replace(tzinfo=None) if new_deadline.tzinfo else new_deadline
    task.deadline = norm
    db.commit()
    db.refresh(task)
    return task


# ---------------------------------------------------------------------------
# Bubble endpoint support: ranked pending blocks via PINCH
# ---------------------------------------------------------------------------

def get_ranked_pending_blocks(
    db: Session,
    user_id: int,
    state_score: float,
) -> List[Tuple[SubBlock, float]]:
    """
    Fetch all pending sub-blocks for a user, score them using the AI module's
    PINCH engine, and return them ranked highest-priority-first.

    This is the function backing ``GET /api/v1/bubble/next``.
    """
    # Fetch pending sub-blocks with their parent tasks eagerly loaded
    raw_pending_blocks = (
        db.query(SubBlock)
        .join(Task)
        .filter(
            Task.user_id == user_id,
            Task.status == "pending",
            SubBlock.status == "pending",
        )
        .order_by(SubBlock.task_id, SubBlock.sequence)
        .all()
    )

    if not raw_pending_blocks:
        return []

    # Enforce strict sequence: only surface the FIRST pending step per task
    pending_blocks = []
    seen_tasks = set()
    for block in raw_pending_blocks:
        if block.task_id not in seen_tasks:
            pending_blocks.append(block)
            seen_tasks.add(block.task_id)

    ai = get_ai_service()
    now = datetime.now()

    # Build PinchInput for each sub-block's parent task
    candidates: dict[int, PinchInput] = {}
    block_map: dict[int, SubBlock] = {}

    for block in pending_blocks:
        task = block.task
        # Use the sub_block id as key to rank individual blocks
        block_map[block.id] = block

        # Determine created_at — use task.created_at if available, else now
        created_at = task.created_at if task.created_at else now

        candidates[block.id] = PinchInput(
            deadline=task.deadline,
            created_at=created_at,
            interest_tag=task.interest_tag,
            user_interest_tags=[],  # TODO: load from user profile when implemented
            user_passion_tags=[],   # TODO: load from user profile when implemented
            is_novel=False,
            challenge_hint=None,
            estimated_hours=task.estimated_hours,
            raw_source_text=task.raw_source_text,
        )

    # Score and rank
    ranked = ai.score_for_bubble(
        candidates=candidates,
        state_score=state_score,
        now=now,
    )

    # Map back to (SubBlock, score) pairs
    result: List[Tuple[SubBlock, float]] = []
    for block_id, breakdown in ranked:
        if block_id in block_map:
            result.append((block_map[block_id], breakdown.total))

    return result


# ---------------------------------------------------------------------------
# Schedule reflow (kept from original — this is a DB-level concern)
# ---------------------------------------------------------------------------

def recalculate_schedule(db: Session, user_id: int, start_date: date) -> int:
    """
    Reflow remaining sub-blocks for skipped or missed days without shame triggers.
    Spreads all pending subblocks of active tasks starting from start_date.
    """
    active_tasks = db.query(Task).filter(
        Task.user_id == user_id,
        Task.status == "pending"
    ).all()

    updated_count = 0
    for task in active_tasks:
        # Include missed blocks from earlier dates (< start_date) as well as upcoming blocks
        pending_blocks = db.query(SubBlock).filter(
            SubBlock.task_id == task.id,
            SubBlock.status == "pending",
        ).order_by(SubBlock.sequence).all()

        if not pending_blocks:
            continue

        deadline_date = (
            task.deadline.date() if isinstance(task.deadline, datetime) else task.deadline
        )
        total_days_remaining = (deadline_date - start_date).days if deadline_date else 0

        if total_days_remaining <= 1:
            # Shift everything to start_date
            for block in pending_blocks:
                block.scheduled_date = start_date
        else:
            interval = max(1, total_days_remaining // len(pending_blocks))
            for idx, block in enumerate(pending_blocks):
                offset_days = min(idx * interval, total_days_remaining - 1)
                block.scheduled_date = start_date + timedelta(days=offset_days)
        updated_count += len(pending_blocks)

    db.commit()
    return updated_count
