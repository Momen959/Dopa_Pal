"""SRS v1.4 Flow 8 (Managing & Moving Work) service (FR-TSK-01..16, AC-TSK-01..08).

All queries and mutations are strictly scoped by `account_id` (FR-ACC-01).
"""

from __future__ import annotations

import datetime
import inspect
import logging
import math
import uuid
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.day import DayRecord
from app.models.sync import DismissalRecord, SourceLink, SyncQueueItem
from app.models.task import SubBlock, Task
from app.models.user import User
from app.models.work import (
    ALLOWED_PROPAGATION_PROVIDERS,
    PPLedgerEntry,
    PropagationJob,
    SpreadProposal,
    TaskMoveRecord,
)
from app.services import day_service, google_service, jira_service, locale_service, notion_service
from app.services.ai.chunking import ChunkingEngine

logger = logging.getLogger(__name__)

MAX_BLOCK_MINUTES = 120
MIN_BLOCK_MINUTES = 5
BASE_TASK_PP = 50


class WorkError(Exception):
    """Base error for Flow 8 task/block operations."""


class WorkNotFoundError(WorkError):
    """Raised when a task, block, or spread proposal does not exist for this account."""


class WorkValidationError(WorkError):
    """Raised when a deadline/block edit violates FR-TSK-07 (past deadline, out of order, invalid duration)."""


class WorkPropagationError(WorkError):
    """Raised when an external service refuses a chat-confirmed deletion or state change."""


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def _normalize_provider(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    low = str(raw).strip().lower()
    if low in ("google", "google_tasks", "google_calendar", "gmail"):
        return "google"
    if low in ("notion", "jira"):
        return low
    return None


def _is_google_calendar_link(raw_provider: Optional[str], external_id: str, external_url: Optional[str]) -> bool:
    low = str(raw_provider or "").strip().lower()
    if low == "google_calendar":
        return True
    if external_url and "calendar.google.com" in external_url.lower():
        return True
    return False


def collect_task_links(db: Session, account_id: int, task: Task) -> list[dict[str, Any]]:
    """Return every deduplicated external link for a task from `source_links` + `task.external_*`."""
    links: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    rows = (
        db.query(SourceLink)
        .filter(SourceLink.account_id == account_id, SourceLink.task_id == task.id)
        .all()
    )
    for row in rows:
        prov = _normalize_provider(row.provider)
        if not prov or not row.external_id:
            continue
        key = (prov, row.external_id)
        if key in seen:
            continue
        seen.add(key)
        links.append({
            "link_id": row.link_id,
            "provider": prov,
            "raw_provider": row.provider,
            "external_id": row.external_id,
            "external_url": row.external_url,
            "may_propagate": bool(row.may_propagate),
            "last_propagated_at": row.last_propagated_at.isoformat() if row.last_propagated_at else None,
        })

    if task.external_provider and task.external_id:
        prov = _normalize_provider(task.external_provider)
        if prov:
            key = (prov, task.external_id)
            if key not in seen:
                seen.add(key)
                links.append({
                    "link_id": None,
                    "provider": prov,
                    "raw_provider": task.external_provider,
                    "external_id": task.external_id,
                    "external_url": task.external_url,
                    "may_propagate": True,
                    "last_propagated_at": None,
                })
    return links


def _serialize_block(sb: SubBlock) -> dict[str, Any]:
    return {
        "id": sb.id,
        "task_id": sb.task_id,
        "sequence": sb.sequence,
        "title": sb.title or f"Block {sb.sequence}",
        "duration_minutes": int(sb.duration_minutes),
        "scheduled_date": sb.scheduled_date.isoformat() if sb.scheduled_date else None,
        "status": sb.status,
        "completed_at": sb.completed_at.isoformat() if sb.completed_at else None,
        "actual_cost": sb.actual_cost,
    }


def _serialize_spread_proposal(prop: SpreadProposal) -> dict[str, Any]:
    state = (
        "confirmed"
        if prop.confirmed_at is not None
        else ("cancelled" if prop.cancelled_at is not None else "pending")
    )
    return {
        "proposal_id": prop.proposal_id,
        "account_id": prop.account_id,
        "task_id": prop.task_id,
        "cause": prop.cause,
        "state": state,
        "old_deadline": prop.old_deadline.isoformat() if prop.old_deadline else None,
        "proposed_deadline": prop.proposed_deadline.isoformat() if prop.proposed_deadline else None,
        "old_blocks": prop.old_blocks or [],
        "blocks": prop.blocks or [],
        "created_at": prop.created_at.isoformat() if prop.created_at else None,
        "confirmed_at": prop.confirmed_at.isoformat() if prop.confirmed_at else None,
        "cancelled_at": prop.cancelled_at.isoformat() if prop.cancelled_at else None,
    }


def _serialize_propagation_job(job: PropagationJob) -> dict[str, Any]:
    return {
        "job_id": job.job_id,
        "task_id": job.task_id,
        "provider": job.provider,
        "external_id": job.external_id,
        "target_state": job.target_state,
        "status": job.status,
        "attempts": int(job.attempts),
        "last_error": job.last_error,
        "next_retry_at": job.next_retry_at.isoformat() if job.next_retry_at else None,
        "succeeded_at": job.succeeded_at.isoformat() if job.succeeded_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }


def _serialize_task_row(
    task: Task,
    *,
    links: list[dict[str, Any]],
    prop_jobs: list[PropagationJob],
    pp_awarded: int,
    open_proposals: Optional[list[SpreadProposal]] = None,
    move_history: Optional[list[TaskMoveRecord]] = None,
) -> dict[str, Any]:
    blocks = sorted(task.sub_blocks or [], key=lambda b: (b.sequence, b.id))
    total_blocks = len(blocks)
    completed_blocks = sum(1 for b in blocks if b.status == "completed")
    percent = int(round((completed_blocks / total_blocks) * 100)) if total_blocks > 0 else (100 if task.status == "completed" else 0)

    # FR-TSK-16: compute what the task actually cost (recorded block actual_cost, falling back to energy_price)
    recorded_costs = [int(b.actual_cost) for b in blocks if b.actual_cost is not None]
    actual_cost_total = sum(recorded_costs) if recorded_costs else (task.energy_price if task.status == "completed" else None)

    failed_jobs = [_serialize_propagation_job(j) for j in prop_jobs if j.status == "failed"]

    out: dict[str, Any] = {
        "id": task.id,
        "title": task.title,
        "status": task.status,
        "source_type": task.source_type,
        "raw_source_text": task.raw_source_text,
        "deadline": task.deadline.isoformat() if task.deadline else None,
        "hard_deadline": bool(task.hard_deadline),
        "estimated_hours": float(task.estimated_hours or 0.0),
        "energy_price": task.energy_price,
        "price": task.energy_price,
        "intensity_class": task.intensity_class,
        "interest_tag": task.interest_tag,
        "interest_score": task.interest_score,
        "pinch_score": task.pinch_score,
        "external_provider": task.external_provider,
        "external_id": task.external_id,
        "external_url": task.external_url,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "deleted_at": task.deleted_at.isoformat() if task.deleted_at else None,
        "moved_from_date": task.moved_from_date.isoformat() if task.moved_from_date else None,
        "moved_count": int(task.moved_count or 0),
        # FR-TSK-15: progress shown on every list row without opening the task
        "progress": {
            "completed_blocks": completed_blocks,
            "total_blocks": total_blocks,
            "percent": percent,
        },
        "actual_cost_total": actual_cost_total,
        "pp_awarded": pp_awarded,
        "linked_services": links,
        "propagation_jobs": [_serialize_propagation_job(j) for j in prop_jobs],
        "propagation_failures": failed_jobs,
        "has_propagation_divergence": len(failed_jobs) > 0,
        "sub_blocks": [_serialize_block(b) for b in blocks],
    }
    if open_proposals is not None:
        out["open_spread_proposals"] = [_serialize_spread_proposal(p) for p in open_proposals]
    if move_history is not None:
        out["move_history"] = [
            {
                "move_id": m.move_id,
                "from_date": m.from_date.isoformat(),
                "to_date": m.to_date.isoformat(),
                "reason": m.reason,
                "moved_at": m.moved_at.isoformat() if m.moved_at else None,
            }
            for m in move_history
        ]
    return out


# ---------------------------------------------------------------------------
# FR-TSK-01, FR-TSK-15, FR-TSK-16, AC-TSK-01: Paged & Filtered Task List + History
# ---------------------------------------------------------------------------

def list_tasks_paged(
    db: Session,
    account_id: int,
    *,
    status: str = "open",
    search: Optional[str] = None,
    provider: Optional[str] = None,
    hard_deadline: Optional[bool] = None,
    interest_tag: Optional[str] = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Filtered, paginated task list where completed tasks NEVER accumulate in the open list (AC-TSK-01)."""
    safe_page = max(1, int(page))
    safe_size = max(1, min(100, int(page_size)))
    norm_status = (status or "open").strip().lower()

    q = db.query(Task).filter(Task.user_id == account_id, Task.deleted_at.is_(None))
    if norm_status == "open":
        q = q.filter(Task.status != "completed", Task.status != "deleted")
    elif norm_status in ("completed", "done", "history"):
        q = q.filter(Task.status == "completed")
    elif norm_status != "all":
        q = q.filter(Task.status == norm_status)

    has_search = bool(search and search.strip())
    if provider and provider.strip():
        prov = _normalize_provider(provider)
        if prov:
            linked_ids = [
                r[0]
                for r in db.query(SourceLink.task_id)
                .filter(SourceLink.account_id == account_id, SourceLink.provider == prov)
                .all()
            ]
            conds = [Task.external_provider.ilike(f"{prov}%")]
            if linked_ids:
                conds.append(Task.id.in_(linked_ids))
            q = q.filter(or_(*conds))
    if hard_deadline is not None:
        q = q.filter(Task.hard_deadline.is_(bool(hard_deadline)))
    if interest_tag and interest_tag.strip():
        q = q.filter(Task.interest_tag == interest_tag.strip())

    if norm_status in ("completed", "done", "history"):
        q = q.order_by(Task.completed_at.desc().nullslast(), Task.id.desc())
    else:
        q = q.order_by(Task.deadline.asc().nullslast(), Task.created_at.desc(), Task.id.desc())

    if has_search:
        # FR-LOC-07 / AC-PAR-09: Arabic-normalized search across SQLite & PostgreSQL
        # (alef أ/إ/آ/ٱ -> ا, yeh ى -> ي, teh marbuta ة -> ه, stripping tashkeel/tatweel)
        all_candidates = q.all()
        matched = [
            t
            for t in all_candidates
            if locale_service.text_matches_normalized_query(t.title, search)
            or locale_service.text_matches_normalized_query(t.raw_source_text, search)
        ]
        total = len(matched)
        total_pages = max(1, math.ceil(total / safe_size)) if total > 0 else 1
        start = (safe_page - 1) * safe_size
        rows = matched[start : start + safe_size]
    else:
        total = q.count()
        total_pages = max(1, math.ceil(total / safe_size)) if total > 0 else 1
        rows = q.offset((safe_page - 1) * safe_size).limit(safe_size).all()
    task_ids = [t.id for t in rows]

    # Batch fetch links, propagation jobs, and PP awards for the page (zero N+1!)
    links_by_task: dict[int, list[SourceLink]] = {tid: [] for tid in task_ids}
    jobs_by_task: dict[int, list[PropagationJob]] = {tid: [] for tid in task_ids}
    pp_by_task: dict[int, int] = {tid: 0 for tid in task_ids}

    if task_ids:
        for sl in db.query(SourceLink).filter(
            SourceLink.account_id == account_id, SourceLink.task_id.in_(task_ids)
        ).all():
            links_by_task.setdefault(sl.task_id, []).append(sl)
        for pj in db.query(PropagationJob).filter(
            PropagationJob.account_id == account_id, PropagationJob.task_id.in_(task_ids)
        ).order_by(PropagationJob.updated_at.desc()).all():
            jobs_by_task.setdefault(pj.task_id, []).append(pj)
        for pp in db.query(PPLedgerEntry).filter(
            PPLedgerEntry.account_id == account_id, PPLedgerEntry.task_id.in_(task_ids)
        ).all():
            pp_by_task[pp.task_id] = pp_by_task.get(pp.task_id, 0) + int(pp.awarded_pp)

    items: list[dict[str, Any]] = []
    for t in rows:
        merged_links: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for sl in links_by_task.get(t.id, []):
            p = _normalize_provider(sl.provider)
            if p and (p, sl.external_id) not in seen:
                seen.add((p, sl.external_id))
                merged_links.append({
                    "link_id": sl.link_id,
                    "provider": p,
                    "raw_provider": sl.provider,
                    "external_id": sl.external_id,
                    "external_url": sl.external_url,
                    "may_propagate": bool(sl.may_propagate),
                    "last_propagated_at": sl.last_propagated_at.isoformat() if sl.last_propagated_at else None,
                })
        if t.external_provider and t.external_id:
            p = _normalize_provider(t.external_provider)
            if p and (p, t.external_id) not in seen:
                seen.add((p, t.external_id))
                merged_links.append({
                    "link_id": None,
                    "provider": p,
                    "raw_provider": t.external_provider,
                    "external_id": t.external_id,
                    "external_url": t.external_url,
                    "may_propagate": True,
                    "last_propagated_at": None,
                })

        items.append(
            _serialize_task_row(
                t,
                links=merged_links,
                prop_jobs=jobs_by_task.get(t.id, []),
                pp_awarded=pp_by_task.get(t.id, 0),
            )
        )

    return {
        "items": items,
        "status_filter": norm_status,
        "page": safe_page,
        "page_size": safe_size,
        "total": total,
        "total_pages": total_pages,
        "has_next": safe_page < total_pages,
        "has_prev": safe_page > 1,
    }


def get_task_detail(db: Session, account_id: int, task_id: int) -> dict[str, Any]:
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.user_id == account_id, Task.deleted_at.is_(None))
        .first()
    )
    if not task:
        raise WorkNotFoundError(f"Task #{task_id} not found.")
    links = collect_task_links(db, account_id, task)
    jobs = (
        db.query(PropagationJob)
        .filter(PropagationJob.account_id == account_id, PropagationJob.task_id == task.id)
        .order_by(PropagationJob.updated_at.desc())
        .all()
    )
    pp_total = sum(
        int(e.awarded_pp)
        for e in db.query(PPLedgerEntry)
        .filter(PPLedgerEntry.account_id == account_id, PPLedgerEntry.task_id == task.id)
        .all()
    )
    open_props = (
        db.query(SpreadProposal)
        .filter(
            SpreadProposal.account_id == account_id,
            SpreadProposal.task_id == task.id,
            SpreadProposal.confirmed_at.is_(None),
            SpreadProposal.cancelled_at.is_(None),
        )
        .order_by(SpreadProposal.created_at.desc())
        .all()
    )
    moves = (
        db.query(TaskMoveRecord)
        .filter(TaskMoveRecord.account_id == account_id, TaskMoveRecord.task_id == task.id)
        .order_by(TaskMoveRecord.moved_at.desc())
        .all()
    )
    return _serialize_task_row(
        task,
        links=links,
        prop_jobs=jobs,
        pp_awarded=pp_total,
        open_proposals=open_props,
        move_history=moves,
    )


# ---------------------------------------------------------------------------
# FR-TSK-02, FR-TSK-03, FR-TSK-06, FR-TSK-07, AC-TSK-02, AC-TSK-05: Spread Preview & Confirm
# ---------------------------------------------------------------------------

def _spread_dates_evenly(start_date: datetime.date, end_date: datetime.date, count: int) -> list[datetime.date]:
    """Distribute `count` blocks monotonically across `[start_date, end_date]` without ever exceeding `end_date`."""
    if count <= 0:
        return []
    if end_date < start_date:
        raise WorkValidationError(
            f"Cannot place blocks within deadline {end_date.isoformat()} because start date {start_date.isoformat()} is later."
        )
    span_days = (end_date - start_date).days
    if count == 1:
        return [start_date]
    if span_days == 0:
        return [start_date] * count
    out: list[datetime.date] = []
    for idx in range(count):
        offset = int(round((idx * span_days) / (count - 1)))
        d = start_date + datetime.timedelta(days=offset)
        if d > end_date:
            d = end_date
        if out and d < out[-1]:
            d = out[-1]
        out.append(d)
    return out


def propose_deadline_change(
    db: Session,
    account_id: int,
    task_id: int,
    new_deadline: datetime.datetime,
) -> dict[str, Any]:
    """FR-TSK-02 & FR-TSK-03: compute new block-by-block spread for a deadline change; apply NOTHING until confirmed."""
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.user_id == account_id, Task.deleted_at.is_(None))
        .first()
    )
    if not task:
        raise WorkNotFoundError(f"Task #{task_id} not found.")

    norm_dl = new_deadline.replace(tzinfo=None) if new_deadline.tzinfo else new_deadline
    today = datetime.date.today()
    if norm_dl.date() < today:
        raise WorkValidationError(
            f"New deadline {norm_dl.date().isoformat()} is in the past (before {today.isoformat()})."
        )

    blocks = sorted(task.sub_blocks or [], key=lambda b: (b.sequence, b.id))
    old_blocks = [_serialize_block(b) for b in blocks]
    pending = [b for b in blocks if b.status != "completed"]
    completed = [b for b in blocks if b.status == "completed"]

    # Ensure completed blocks do not violate the new deadline
    for cb in completed:
        if cb.scheduled_date and cb.scheduled_date > norm_dl.date():
            raise WorkValidationError(
                f"Cannot set deadline {norm_dl.date().isoformat()} before completed block #{cb.sequence} ({cb.scheduled_date.isoformat()})."
            )

    min_start = today
    if completed:
        last_completed_date = max(cb.scheduled_date for cb in completed if cb.scheduled_date)
        if last_completed_date > min_start:
            min_start = last_completed_date

    new_pending_dates = _spread_dates_evenly(min_start, norm_dl.date(), len(pending))
    pending_date_map = {b.id: new_pending_dates[i] for i, b in enumerate(pending)}

    proposed_blocks: list[dict[str, Any]] = []
    for b in blocks:
        entry = _serialize_block(b)
        if b.id in pending_date_map:
            entry["old_scheduled_date"] = entry["scheduled_date"]
            entry["scheduled_date"] = pending_date_map[b.id].isoformat()
            entry["changed"] = entry["scheduled_date"] != entry["old_scheduled_date"]
        else:
            entry["changed"] = False
        proposed_blocks.append(entry)

    prop = SpreadProposal(
        proposal_id=str(uuid.uuid4()),
        account_id=account_id,
        task_id=task.id,
        cause="deadline",
        old_deadline=task.deadline,
        proposed_deadline=norm_dl,
        old_blocks=old_blocks,
        blocks=proposed_blocks,
        created_at=_utcnow_naive(),
    )
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return _serialize_spread_proposal(prop)


def propose_block_change(
    db: Session,
    account_id: int,
    task_id: int,
    block_id: int,
    *,
    duration_minutes: Optional[int] = None,
    scheduled_date: Optional[datetime.date] = None,
    title: Optional[str] = None,
) -> dict[str, Any]:
    """FR-TSK-06 & FR-TSK-07 / AC-TSK-05:
    Validate block edit strictly (refuse past deadline or out of order — NEVER silently correct),
    re-spread remaining uncompleted blocks within the deadline, and preview before applying."""
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.user_id == account_id, Task.deleted_at.is_(None))
        .first()
    )
    if not task:
        raise WorkNotFoundError(f"Task #{task_id} not found.")

    blocks = sorted(task.sub_blocks or [], key=lambda b: (b.sequence, b.id))
    target_idx = next((i for i, b in enumerate(blocks) if b.id == block_id), None)
    if target_idx is None:
        raise WorkNotFoundError(f"Block #{block_id} not found on task #{task_id}.")

    target_block = blocks[target_idx]
    if target_block.status == "completed":
        raise WorkValidationError(f"Block #{block_id} is already completed and cannot be rescheduled.")

    new_dur = int(duration_minutes) if duration_minutes is not None else int(target_block.duration_minutes)
    if new_dur < MIN_BLOCK_MINUTES or new_dur > MAX_BLOCK_MINUTES:
        raise WorkValidationError(
            f"Block duration must be between {MIN_BLOCK_MINUTES} and {MAX_BLOCK_MINUTES} minutes; got {new_dur}."
        )

    new_date = scheduled_date if scheduled_date is not None else target_block.scheduled_date
    dl_date = task.deadline.date() if task.deadline else None

    # FR-TSK-07: refuse placing a block after the task's deadline (NEVER silently correct!)
    if dl_date is not None and new_date > dl_date:
        raise WorkValidationError(
            f"Refused: date {new_date.isoformat()} lands after task deadline {dl_date.isoformat()}."
        )

    # FR-TSK-07: refuse placing a block out of sequence order relative to earlier/later blocks
    if target_idx > 0:
        prev_block = blocks[target_idx - 1]
        if prev_block.scheduled_date and new_date < prev_block.scheduled_date:
            raise WorkValidationError(
                f"Refused: block #{target_block.sequence} date {new_date.isoformat()} is earlier than "
                f"previous block #{prev_block.sequence} ({prev_block.scheduled_date.isoformat()}); blocks cannot go out of order."
            )
    if scheduled_date is not None and target_idx + 1 < len(blocks):
        next_block = blocks[target_idx + 1]
        if next_block.scheduled_date and new_date > next_block.scheduled_date:
            raise WorkValidationError(
                f"Refused: block #{target_block.sequence} date {new_date.isoformat()} is later than "
                f"following block #{next_block.sequence} ({next_block.scheduled_date.isoformat()}); blocks cannot go out of order."
            )

    old_blocks = [_serialize_block(b) for b in blocks]
    proposed_blocks = [_serialize_block(b) for b in blocks]

    # Apply requested change on target block inside the proposal preview (NOT the DB row!)
    proposed_blocks[target_idx]["old_duration_minutes"] = int(target_block.duration_minutes)
    proposed_blocks[target_idx]["old_scheduled_date"] = target_block.scheduled_date.isoformat()
    proposed_blocks[target_idx]["duration_minutes"] = new_dur
    proposed_blocks[target_idx]["scheduled_date"] = new_date.isoformat()
    if title is not None and title.strip():
        proposed_blocks[target_idx]["title"] = title.strip()[:255]
    proposed_blocks[target_idx]["changed"] = True

    # FR-TSK-06: re-spread remaining uncompleted blocks AFTER target_idx within the deadline
    trailing_indices = [
        i for i in range(target_idx + 1, len(blocks)) if blocks[i].status != "completed"
    ]
    if trailing_indices:
        end_bound = dl_date or max(
            b.scheduled_date for b in blocks if b.scheduled_date
        )
        if end_bound < new_date:
            raise WorkValidationError(
                f"Refused: remaining blocks cannot fit between {new_date.isoformat()} and deadline {end_bound.isoformat()}."
            )
        # If target block was shortened and there is slack before the deadline, pull trailing blocks
        # evenly across `[start_bound, end_bound]` so the schedule compacts cleanly within deadline.
        start_bound = new_date
        if new_dur < int(target_block.duration_minutes) and (end_bound - new_date).days >= len(trailing_indices):
            start_bound = new_date
        elif (end_bound - new_date).days >= len(trailing_indices):
            start_bound = new_date + datetime.timedelta(days=1)

        respread_dates = _spread_dates_evenly(start_bound, end_bound, len(trailing_indices))
        for pos, b_idx in enumerate(trailing_indices):
            old_d = proposed_blocks[b_idx]["scheduled_date"]
            new_d = respread_dates[pos].isoformat()
            proposed_blocks[b_idx]["old_scheduled_date"] = old_d
            proposed_blocks[b_idx]["scheduled_date"] = new_d
            proposed_blocks[b_idx]["changed"] = (new_d != old_d)

    cause = "duration" if duration_minutes is not None else "move"
    prop = SpreadProposal(
        proposal_id=str(uuid.uuid4()),
        account_id=account_id,
        task_id=task.id,
        cause=cause,
        old_deadline=task.deadline,
        proposed_deadline=task.deadline,
        old_blocks=old_blocks,
        blocks=proposed_blocks,
        created_at=_utcnow_naive(),
    )
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return _serialize_spread_proposal(prop)


def confirm_spread_proposal(
    db: Session,
    account_id: int,
    proposal_id: str,
) -> dict[str, Any]:
    """FR-TSK-03 & FR-TSK-06: apply a pending SpreadProposal atomically on confirmation."""
    prop = (
        db.query(SpreadProposal)
        .filter(SpreadProposal.proposal_id == proposal_id, SpreadProposal.account_id == account_id)
        .first()
    )
    if not prop:
        raise WorkNotFoundError(f"Spread proposal '{proposal_id}' not found.")
    if prop.confirmed_at is not None:
        raise WorkValidationError("Spread proposal was already confirmed.")
    if prop.cancelled_at is not None:
        raise WorkValidationError("Spread proposal was already cancelled.")

    task = (
        db.query(Task)
        .filter(Task.id == prop.task_id, Task.user_id == account_id, Task.deleted_at.is_(None))
        .first()
    )
    if not task:
        raise WorkNotFoundError(f"Task #{prop.task_id} no longer exists.")

    effective_dl = prop.proposed_deadline or task.deadline
    dl_date = effective_dl.date() if effective_dl else None
    blocks_by_id = {b.id: b for b in (task.sub_blocks or [])}

    # Re-validate every block in the proposal against deadline & sequence order before writing
    prev_date: Optional[datetime.date] = None
    for entry in (prop.blocks or []):
        bid = entry.get("id")
        if bid not in blocks_by_id:
            raise WorkValidationError(f"Block #{bid} no longer exists on task #{task.id}.")
        dur = int(entry["duration_minutes"])
        if dur < MIN_BLOCK_MINUTES or dur > MAX_BLOCK_MINUTES:
            raise WorkValidationError(f"Invalid block duration {dur} minutes.")
        d = datetime.date.fromisoformat(str(entry["scheduled_date"])[:10])
        if dl_date is not None and d > dl_date:
            raise WorkValidationError(
                f"Block #{bid} date {d.isoformat()} exceeds deadline {dl_date.isoformat()}."
            )
        if prev_date is not None and d < prev_date:
            raise WorkValidationError(
                f"Block #{bid} date {d.isoformat()} is out of order (before {prev_date.isoformat()})."
            )
        prev_date = d

    # Apply atomically
    if prop.proposed_deadline is not None:
        task.deadline = prop.proposed_deadline
    total_mins = 0
    for entry in (prop.blocks or []):
        sb = blocks_by_id[entry["id"]]
        sb.duration_minutes = int(entry["duration_minutes"])
        sb.scheduled_date = datetime.date.fromisoformat(str(entry["scheduled_date"])[:10])
        if entry.get("title"):
            sb.title = str(entry["title"])[:255]
        total_mins += sb.duration_minutes

    if prop.cause == "duration" and total_mins > 0:
        task.estimated_hours = round(total_mins / 60.0, 2)
        new_price, _ = day_service.estimate_energy_price(
            db,
            account_id=account_id,
            estimated_hours=task.estimated_hours,
            intensity_class=task.intensity_class,
            title=task.title,
            interest_tag=task.interest_tag,
        )
        task.energy_price = new_price

    prop.confirmed_at = _utcnow_naive()
    db.commit()
    db.refresh(prop)
    return {
        "confirmed": True,
        "proposal": _serialize_spread_proposal(prop),
        "task": get_task_detail(db, account_id, task.id),
    }


def cancel_spread_proposal(
    db: Session,
    account_id: int,
    proposal_id: str,
) -> dict[str, Any]:
    """FR-TSK-03 / AC-TSK-02: cancel proposal, keeping both the old deadline and the old spread unchanged."""
    prop = (
        db.query(SpreadProposal)
        .filter(SpreadProposal.proposal_id == proposal_id, SpreadProposal.account_id == account_id)
        .first()
    )
    if not prop:
        raise WorkNotFoundError(f"Spread proposal '{proposal_id}' not found.")
    if prop.confirmed_at is not None:
        raise WorkValidationError("Spread proposal was already confirmed and cannot be cancelled.")
    if prop.cancelled_at is None:
        prop.cancelled_at = _utcnow_naive()
        db.commit()
        db.refresh(prop)
    return {
        "cancelled": True,
        "changed": False,
        "message": "Nothing changed — old deadline and block spread kept.",
        "proposal": _serialize_spread_proposal(prop),
    }


# ---------------------------------------------------------------------------
# FR-TSK-04, FR-TSK-05, FR-TSK-12, AC-TSK-03, AC-TSK-04: One Definition of Done & Idempotent PP
# ---------------------------------------------------------------------------

def _award_task_pp_once(db: Session, account_id: int, task: Task, *, block_id: Optional[int] = None) -> tuple[int, bool]:
    """Idempotently award PP once per completed task (AC-TSK-03: never double-awards)."""
    dedup = f"task_complete:{account_id}:{task.id}"
    existing = db.query(PPLedgerEntry).filter(PPLedgerEntry.dedup_key == dedup).first()
    if existing is not None:
        return int(existing.awarded_pp), False

    today_start = datetime.datetime.combine(datetime.date.today(), datetime.time.min)
    today_completed = (
        db.query(PPLedgerEntry)
        .filter(
            PPLedgerEntry.account_id == account_id,
            PPLedgerEntry.kind == "task_complete",
            PPLedgerEntry.created_at >= today_start,
        )
        .count()
    )
    multiplier = round(min(2.5, 1.0 + 0.1 * today_completed), 2)
    base_pp = max(20, int(task.energy_price or BASE_TASK_PP))
    awarded = int(round(base_pp * multiplier))

    entry = PPLedgerEntry(
        entry_id=str(uuid.uuid4()),
        account_id=account_id,
        task_id=task.id,
        block_id=block_id,
        kind="task_complete",
        dedup_key=dedup,
        base_pp=base_pp,
        multiplier=multiplier,
        awarded_pp=awarded,
        created_at=_utcnow_naive(),
    )
    db.add(entry)
    db.flush()
    return awarded, True


def _record_energy_spend(db: Session, account_id: int, cost: int) -> None:
    if cost <= 0:
        return
    day_rec = day_service.get_or_create_day_record(db, account_id, datetime.date.today())
    day_rec.balance_spent = int(day_rec.balance_spent or 0) + int(cost)


async def complete_block_unified(
    db: Session,
    user: User,
    block_id: int,
    *,
    actual_cost: Optional[int] = None,
) -> dict[str, Any]:
    """FR-TSK-04, FR-TSK-10, FR-TSK-12, AC-TSK-03:
    Completing the last uncompleted block completes the parent task in the same action,
    awards PP once, and propagates completion to every linked external service."""
    sb = (
        db.query(SubBlock)
        .join(Task)
        .filter(SubBlock.id == block_id, Task.user_id == user.id, Task.deleted_at.is_(None))
        .first()
    )
    if not sb:
        raise WorkNotFoundError(f"Sub-block #{block_id} not found.")
    task = db.query(Task).filter(Task.id == sb.task_id, Task.user_id == user.id).first()

    if sb.status == "completed":
        existing_pp = sum(
            int(e.awarded_pp)
            for e in db.query(PPLedgerEntry)
            .filter(PPLedgerEntry.account_id == user.id, PPLedgerEntry.task_id == task.id)
            .all()
        )
        return {
            "status": "already_completed",
            "sub_block_id": sb.id,
            "task_id": task.id,
            "task_completed": task.status == "completed",
            "pp_awarded": 0,
            "pp_total_for_task": existing_pp,
            "propagation": [],
        }

    now = _utcnow_naive()
    total_blocks = max(1, len(task.sub_blocks or []))
    derived_cost = int(actual_cost) if actual_cost is not None else max(
        1, int(round((task.energy_price or max(10, round((task.estimated_hours or 1.0) * 12))) / total_blocks))
    )
    sb.status = "completed"
    sb.completed_at = now
    sb.actual_cost = derived_cost
    _record_energy_spend(db, user.id, derived_cost)
    db.flush()

    remaining_pending = (
        db.query(SubBlock)
        .filter(SubBlock.task_id == task.id, SubBlock.status != "completed")
        .count()
    )
    task_completed_now = False
    pp_awarded = 0
    if remaining_pending == 0:
        task.status = "completed"
        task.completed_at = now
        task_completed_now = True
        pp_awarded, newly_awarded = _award_task_pp_once(db, user.id, task, block_id=sb.id)
        if not newly_awarded:
            pp_awarded = 0

    db.commit()
    db.refresh(task)

    propagation_results: list[dict[str, Any]] = []
    if task_completed_now:
        propagation_results = await propagate_task_state(db, user, task, target_state="completed")

    return {
        "status": "success",
        "sub_block_id": sb.id,
        "task_id": task.id,
        "actual_cost": derived_cost,
        "task_completed": task.status == "completed",
        "remaining_blocks": remaining_pending,
        "pp_awarded": pp_awarded,
        "propagation": propagation_results,
    }


async def complete_task_unified(
    db: Session,
    user: User,
    task_id: int,
    *,
    mark_remaining_blocks: Optional[bool] = None,
    actual_cost: Optional[int] = None,
) -> dict[str, Any]:
    """FR-TSK-05, FR-TSK-10, FR-TSK-12, AC-TSK-04, AC-TSK-08:
    One definition of done:
    - If unmarked blocks remain and `mark_remaining_blocks is None`, return prompt WITHOUT mutating anything!
    - If `mark_remaining_blocks is False`, cancel cleanly without mutating anything!
    - If `mark_remaining_blocks is True` (or 0 unmarked blocks), mark all remaining blocks done, complete
      the task, award PP once, and propagate completion automatically to all linked external services."""
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.user_id == user.id, Task.deleted_at.is_(None))
        .first()
    )
    if not task:
        raise WorkNotFoundError(f"Task #{task_id} not found.")

    if task.status == "completed":
        existing_pp = sum(
            int(e.awarded_pp)
            for e in db.query(PPLedgerEntry)
            .filter(PPLedgerEntry.account_id == user.id, PPLedgerEntry.task_id == task.id)
            .all()
        )
        return {
            "completed": True,
            "already_completed": True,
            "task_id": task.id,
            "pp_awarded": 0,
            "pp_total_for_task": existing_pp,
            "propagation": [],
        }

    pending_blocks = sorted(
        [b for b in (task.sub_blocks or []) if b.status != "completed"],
        key=lambda b: (b.sequence, b.id),
    )

    if pending_blocks and mark_remaining_blocks is None:
        return {
            "completed": False,
            "needs_confirmation": True,
            "action": "confirm_complete_with_remaining_blocks",
            "task_id": task.id,
            "task_title": task.title,
            "pending_block_count": len(pending_blocks),
            "pending_blocks": [_serialize_block(b) for b in pending_blocks],
            "prompt": (
                f"'{task.title}' still has {len(pending_blocks)} unmarked block(s). "
                "Mark those blocks done too, or cancel?"
            ),
            "options": ["mark_all_done", "cancel"],
        }

    if pending_blocks and mark_remaining_blocks is False:
        return {
            "completed": False,
            "cancelled": True,
            "task_id": task.id,
            "pending_block_count": len(pending_blocks),
            "message": "Cancelled — task and its remaining blocks were left unchanged.",
        }

    now = _utcnow_naive()
    total_blocks = max(1, len(task.sub_blocks or []))
    total_cost_to_allocate = (
        int(actual_cost)
        if actual_cost is not None
        else int(task.energy_price or max(10, round((task.estimated_hours or 1.0) * 12)))
    )
    per_block_cost = max(1, int(round(total_cost_to_allocate / max(1, len(pending_blocks) or total_blocks))))
    spent_delta = 0
    for sb in pending_blocks:
        sb.status = "completed"
        sb.completed_at = now
        sb.actual_cost = per_block_cost
        spent_delta += per_block_cost

    if not pending_blocks and actual_cost is not None:
        spent_delta = int(actual_cost)

    _record_energy_spend(db, user.id, spent_delta)
    task.status = "completed"
    task.completed_at = now
    pp_awarded, newly_awarded = _award_task_pp_once(db, user.id, task)
    if not newly_awarded:
        pp_awarded = 0

    db.commit()
    db.refresh(task)

    propagation = await propagate_task_state(db, user, task, target_state="completed")
    return {
        "completed": True,
        "needs_confirmation": False,
        "task_id": task.id,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "blocks_marked_done": len(pending_blocks),
        "pp_awarded": pp_awarded,
        "propagation": propagation,
    }


# ---------------------------------------------------------------------------
# FR-TSK-14: Move Task to Tomorrow (Preserving Blocks & Recording Move Origin)
# ---------------------------------------------------------------------------

def move_task_to_tomorrow(
    db: Session,
    account_id: int,
    task_id: int,
    *,
    reason: str = "moved_to_tomorrow",
) -> dict[str, Any]:
    """FR-TSK-14: move pending blocks scheduled today/earlier to tomorrow, keep history, record from_date."""
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.user_id == account_id, Task.deleted_at.is_(None))
        .first()
    )
    if not task:
        raise WorkNotFoundError(f"Task #{task_id} not found.")
    if task.status == "completed":
        raise WorkValidationError(f"Task #{task_id} is already completed.")

    today = datetime.date.today()
    tomorrow = today + datetime.timedelta(days=1)

    if task.hard_deadline and task.deadline and task.deadline.date() < tomorrow:
        raise WorkValidationError(
            f"Refused: '{task.title}' has a hard deadline on {task.deadline.date().isoformat()} and cannot move past it to {tomorrow.isoformat()}."
        )

    pending_blocks = sorted(
        [b for b in (task.sub_blocks or []) if b.status != "completed"],
        key=lambda b: (b.sequence, b.id),
    )
    origin_dates = [b.scheduled_date for b in pending_blocks if b.scheduled_date and b.scheduled_date <= today]
    from_date = min(origin_dates) if origin_dates else today

    moved_block_ids: list[int] = []
    for sb in pending_blocks:
        if sb.scheduled_date is None or sb.scheduled_date <= today:
            sb.scheduled_date = tomorrow
            moved_block_ids.append(sb.id)

    # Preserve non-hard deadline consistency only if soft deadline was earlier than tomorrow
    if task.deadline and not task.hard_deadline and task.deadline.date() < tomorrow:
        task.deadline = datetime.datetime.combine(tomorrow, task.deadline.time())

    now = _utcnow_naive()
    task.moved_from_date = from_date
    task.moved_count = int(task.moved_count or 0) + 1

    rec = TaskMoveRecord(
        move_id=str(uuid.uuid4()),
        account_id=account_id,
        task_id=task.id,
        from_date=from_date,
        to_date=tomorrow,
        reason=(reason or "moved_to_tomorrow")[:120],
        moved_at=now,
    )
    db.add(rec)

    # Also log on today's DayRecord.moved so close-out reflects it (FR-DAY-17)
    day_rec = day_service.get_or_create_day_record(db, account_id, today)
    moved_list = list(day_rec.moved or [])
    if not any(isinstance(m, dict) and m.get("task_id") == task.id for m in moved_list):
        moved_list.append({
            "task_id": task.id,
            "title": task.title,
            "from_date": from_date.isoformat(),
            "to_date": tomorrow.isoformat(),
        })
        day_rec.moved = moved_list

    db.commit()
    db.refresh(task)
    return {
        "moved": True,
        "task_id": task.id,
        "from_date": from_date.isoformat(),
        "to_date": tomorrow.isoformat(),
        "moved_block_ids": moved_block_ids,
        "moved_count": task.moved_count,
        "task": get_task_detail(db, account_id, task.id),
    }


# ---------------------------------------------------------------------------
# FR-TSK-08, FR-TSK-09, FR-TSK-13, AC-TSK-06, AC-TSK-07: Two Distinct Deletion Paths
# ---------------------------------------------------------------------------

def delete_task_in_app(db: Session, account_id: int, task_id: int) -> dict[str, Any]:
    """FR-TSK-09 & AC-TSK-07 (IN-APP DELETE):
    Removes ONLY the local DopaPal copy, NEVER calls any external service API, and records a
    permanent `DismissalRecord` for every linked source so the next sync never offers it again."""
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.user_id == account_id, Task.deleted_at.is_(None))
        .first()
    )
    if not task:
        raise WorkNotFoundError(f"Task #{task_id} not found.")

    now = _utcnow_naive()
    links = collect_task_links(db, account_id, task)
    dismissals_recorded: list[dict[str, Any]] = []

    for link in links:
        prov = link["provider"]
        ext_id = link["external_id"]
        existing = (
            db.query(DismissalRecord)
            .filter(
                DismissalRecord.account_id == account_id,
                DismissalRecord.provider == prov,
                DismissalRecord.external_id == ext_id,
            )
            .first()
        )
        if existing is None:
            db.add(
                DismissalRecord(
                    account_id=account_id,
                    provider=prov,
                    external_id=ext_id,
                    reason="not_work",
                    item_shape=f"deleted_in_app:{prov}",
                    recorded_at=now,
                )
            )
        dismissals_recorded.append({"provider": prov, "external_id": ext_id, "reason": "not_work"})

        # Mark any matching queue item dismissed so it cannot linger in the open queue
        q_row = (
            db.query(SyncQueueItem)
            .filter(
                SyncQueueItem.account_id == account_id,
                SyncQueueItem.provider == prov,
                SyncQueueItem.external_id == ext_id,
            )
            .first()
        )
        if q_row is not None:
            q_row.state = "dismissed"
            q_row.updated_at = now

    # Remove SourceLinks for this deleted local copy while leaving the external source 100% UNTOUCHED
    db.query(SourceLink).filter(
        SourceLink.account_id == account_id, SourceLink.task_id == task.id
    ).delete(synchronize_session=False)

    task.deleted_at = now
    task.status = "deleted"
    db.commit()

    return {
        "deleted": True,
        "scope": "local_only",
        "task_id": task.id,
        "title": task.title,
        "external_sources_untouched": [
            {"provider": l["provider"], "external_id": l["external_id"]} for l in links
        ],
        "dismissals_recorded": dismissals_recorded,
    }


async def _delete_single_external_source(
    db: Session,
    user_id: int,
    link: dict[str, Any],
) -> dict[str, Any]:
    prov = link["provider"]
    raw_prov = link.get("raw_provider") or prov
    ext_id = link["external_id"]
    ext_url = link.get("external_url")

    if prov == "jira":
        res = jira_service.delete_jira_issue(db, user_id, ext_id)
        return await res if inspect.isawaitable(res) else res
    if prov == "notion":
        res = notion_service.archive_notion_page(db, user_id, ext_id)
        return await res if inspect.isawaitable(res) else res
    if prov == "google":
        if _is_google_calendar_link(raw_prov, ext_id, ext_url):
            res = google_service.delete_google_calendar_event(db, user_id, ext_id)
        else:
            res = google_service.delete_google_task(db, user_id, ext_id)
        return await res if inspect.isawaitable(res) else res
    return {"success": False, "error": f"Unsupported provider '{prov}'"}


async def delete_task_from_chat(
    db: Session,
    user: User,
    task: Task,
) -> dict[str, Any]:
    """FR-TSK-08 & AC-TSK-06 (CHAT-CONFIRMED DELETE):
    Deletes the item in EVERY linked external source service AND removes the local DopaPal copy.
    If an external source refuses deletion, raises WorkPropagationError without silently diverging."""
    now = _utcnow_naive()
    links = collect_task_links(db, user.id, task)
    deleted_sources: list[dict[str, Any]] = []
    failed_sources: list[dict[str, Any]] = []

    for link in links:
        prov = link["provider"]
        ext_id = link["external_id"]
        try:
            res = await _delete_single_external_source(db, user.id, link)
        except Exception as exc:
            res = {"success": False, "error": str(exc)}

        if res.get("success"):
            deleted_sources.append({"provider": prov, "external_id": ext_id})
            db.add(
                PropagationJob(
                    job_id=str(uuid.uuid4()),
                    account_id=user.id,
                    task_id=task.id,
                    provider=prov,
                    external_id=ext_id,
                    target_state="deleted",
                    status="succeeded",
                    attempts=1,
                    created_at=now,
                    updated_at=now,
                    succeeded_at=now,
                )
            )
        else:
            err = str(res.get("error") or "Unknown external deletion error")
            failed_sources.append({"provider": prov, "external_id": ext_id, "error": err})
            db.add(
                PropagationJob(
                    job_id=str(uuid.uuid4()),
                    account_id=user.id,
                    task_id=task.id,
                    provider=prov,
                    external_id=ext_id,
                    target_state="deleted",
                    status="failed",
                    attempts=1,
                    last_error=err,
                    next_retry_at=now + datetime.timedelta(minutes=2),
                    created_at=now,
                    updated_at=now,
                )
            )

    if failed_sources:
        db.flush()
        msg = "; ".join(f"{f['provider']}:{f['external_id']} ({f['error']})" for f in failed_sources)
        raise WorkPropagationError(
            f"External source deletion failed for {msg}; local task #{task.id} was kept to avoid silent divergence."
        )

    db.query(SourceLink).filter(
        SourceLink.account_id == user.id, SourceLink.task_id == task.id
    ).delete(synchronize_session=False)

    # Remove any queued copy for deleted sources so no ghost remains
    for src in deleted_sources:
        db.query(SyncQueueItem).filter(
            SyncQueueItem.account_id == user.id,
            SyncQueueItem.provider == src["provider"],
            SyncQueueItem.external_id == src["external_id"],
        ).delete(synchronize_session=False)

    task.deleted_at = now
    task.status = "deleted"
    db.flush()

    return {
        "deleted": True,
        "scope": "source_and_local",
        "task_id": task.id,
        "title": task.title,
        "deleted_sources": deleted_sources,
        "deleted_local": True,
    }


# ---------------------------------------------------------------------------
# FR-TSK-10, FR-TSK-11, AC-TSK-08: Automatic State Propagation + Failure Reporting & Retry
# ---------------------------------------------------------------------------

async def _push_state_to_provider(
    db: Session,
    user_id: int,
    provider: str,
    external_id: str,
    target_state: str,
) -> dict[str, Any]:
    is_completed = target_state == "completed"
    if provider == "google":
        res = google_service.update_google_task(db, user_id, external_id, completed=is_completed)
        return await res if inspect.isawaitable(res) else res
    if provider == "notion":
        res = notion_service.update_notion_page(db, user_id, external_id, completed=is_completed)
        return await res if inspect.isawaitable(res) else res
    if provider == "jira":
        res = jira_service.update_jira_issue(
            db, user_id, external_id, target_status="Done" if is_completed else "To Do"
        )
        return await res if inspect.isawaitable(res) else res
    return {"success": False, "error": f"Unsupported provider '{provider}'"}


async def propagate_task_state(
    db: Session,
    user: User,
    task: Task,
    *,
    target_state: str = "completed",
) -> list[dict[str, Any]]:
    """FR-TSK-10 & FR-TSK-11 / AC-TSK-08:
    Propagate a task state change automatically to EVERY linked external service without asking.
    Failures are recorded durably in `propagation_jobs`, reported immediately, and scheduled for retry."""
    links = [l for l in collect_task_links(db, user.id, task) if l.get("may_propagate", True)]
    if not links:
        return []

    now = _utcnow_naive()
    results: list[dict[str, Any]] = []

    for link in links:
        prov = link["provider"]
        ext_id = link["external_id"]
        if prov not in ALLOWED_PROPAGATION_PROVIDERS:
            continue

        job = PropagationJob(
            job_id=str(uuid.uuid4()),
            account_id=user.id,
            task_id=task.id,
            provider=prov,
            external_id=ext_id,
            target_state=target_state,
            status="pending",
            attempts=1,
            created_at=now,
            updated_at=now,
        )
        db.add(job)

        try:
            res = await _push_state_to_provider(db, user.id, prov, ext_id, target_state)
        except Exception as exc:
            res = {"success": False, "error": str(exc)}

        if res.get("success"):
            job.status = "succeeded"
            job.succeeded_at = now
            job.last_error = None
            job.next_retry_at = None
            if link.get("link_id"):
                sl = db.query(SourceLink).filter(SourceLink.link_id == link["link_id"]).first()
                if sl:
                    sl.last_propagated_at = now
        else:
            err = str(res.get("error") or "External propagation failed")
            job.status = "failed"
            job.last_error = err
            job.next_retry_at = now + datetime.timedelta(minutes=2)
            logger.warning(
                "Flow 8 propagation failed for account=%s task=%s provider=%s ext=%s: %s",
                user.id,
                task.id,
                prov,
                ext_id,
                err,
            )

        db.commit()
        db.refresh(job)
        results.append(_serialize_propagation_job(job))

    return results


async def retry_failed_propagations(
    db: Session,
    user: User,
    *,
    task_id: Optional[int] = None,
    force: bool = True,
) -> dict[str, Any]:
    """FR-TSK-11 / AC-TSK-08: retry failed propagation jobs so divergence is resolved or transparently re-reported."""
    now = _utcnow_naive()
    q = db.query(PropagationJob).filter(
        PropagationJob.account_id == user.id,
        PropagationJob.status == "failed",
        PropagationJob.target_state.in_(("completed", "pending")),
    )
    if task_id is not None:
        q = q.filter(PropagationJob.task_id == task_id)
    if not force:
        q = q.filter(
            or_(PropagationJob.next_retry_at.is_(None), PropagationJob.next_retry_at <= now)
        )

    jobs = q.order_by(PropagationJob.created_at.asc()).all()
    retried: list[dict[str, Any]] = []
    succeeded_count = 0
    still_failed_count = 0

    for job in jobs:
        job.attempts = int(job.attempts or 0) + 1
        job.updated_at = now
        try:
            res = await _push_state_to_provider(
                db, user.id, job.provider, job.external_id, job.target_state
            )
        except Exception as exc:
            res = {"success": False, "error": str(exc)}

        if res.get("success"):
            job.status = "succeeded"
            job.succeeded_at = now
            job.last_error = None
            job.next_retry_at = None
            succeeded_count += 1
            sl = (
                db.query(SourceLink)
                .filter(
                    SourceLink.account_id == user.id,
                    SourceLink.task_id == job.task_id,
                    SourceLink.provider == job.provider,
                    SourceLink.external_id == job.external_id,
                )
                .first()
            )
            if sl:
                sl.last_propagated_at = now
        else:
            job.status = "failed"
            job.last_error = str(res.get("error") or "Retry failed")
            backoff_mins = min(60, 2 ** min(job.attempts, 5))
            job.next_retry_at = now + datetime.timedelta(minutes=backoff_mins)
            still_failed_count += 1

        db.commit()
        db.refresh(job)
        retried.append(_serialize_propagation_job(job))

    return {
        "retried_count": len(retried),
        "succeeded_count": succeeded_count,
        "still_failed_count": still_failed_count,
        "jobs": retried,
    }
