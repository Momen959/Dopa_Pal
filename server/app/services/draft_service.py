"""Shared single-gate capture draft service (SRS v1.2 Flow 1, FR-CAP-01..17).

Every capture door (chat, highlight, clipboard, orb voice, sync queue) must create
a TaskDraft here rather than writing directly to `tasks`. Raw capture text is NEVER
written to logs (FR-CAP-13).
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.memory import TaskDraft
from app.models.task import SubBlock, Task
from app.services.ai.chunking import ChunkingEngine
from app.services.ai.parsers.date_parser import parse_deadline
from app.services.ai.parsers.effort_parser import parse_effort
from app.services.ai.parsers.interest_tagger import tag_interest
from app.services.ai.parsers.title_sanitizer import sanitize_title
from app.services.ai.pinch import PinchEngine
from app.services.ai.schemas import PinchInput
from app.services.day_service import estimate_energy_price, normalize_intensity_class

MAX_BLOCK_MINUTES = 120


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def compute_energy_price(estimated_hours: float, difficulty: str = "medium") -> float:
    """Provisional energy-currency price (TBD-09): rises faster for higher attention cost."""
    mult = {"low": 8.0, "medium": 12.0, "high": 18.0}.get((difficulty or "medium").lower(), 12.0)
    return round(max(1.0, float(estimated_hours) * mult), 1)


def _normalize_blocks(
    raw_blocks: list[dict[str, Any]] | None,
    title: str,
    estimated_hours: float,
    deadline: Optional[datetime.datetime],
    interest_tag: Optional[str],
    raw_text: str,
) -> list[dict[str, Any]]:
    """Guarantee every block has a non-empty title and duration <= 120 min (FR-CAP-06..07)."""
    today = datetime.date.today()
    if raw_blocks:
        normalized: list[dict[str, Any]] = []
        seq = 1
        for blk in raw_blocks:
            blk_title = str(blk.get("title") or blk.get("action_title") or "").strip()
            if not blk_title:
                blk_title = f"{title} — Step {seq}"
            remaining = max(5, int(blk.get("duration_minutes") or blk.get("estimated_minutes") or 30))
            sched = blk.get("scheduled_date") or today.isoformat()
            # Split any single block exceeding the 120-minute cap (FR-CAP-07)
            part = 1
            while remaining > 0:
                chunk = min(MAX_BLOCK_MINUTES, remaining)
                label = blk_title if remaining == chunk and part == 1 else f"{blk_title} (part {part})"
                normalized.append({
                    "sequence": seq,
                    "title": label[:255],
                    "duration_minutes": chunk,
                    "scheduled_date": str(sched)[:10],
                })
                remaining -= chunk
                seq += 1
                part += 1
        if normalized:
            return normalized

    chunk_engine = ChunkingEngine(block_minutes=MAX_BLOCK_MINUTES)
    plan = chunk_engine.plan_sub_blocks(
        estimated_hours=max(0.25, float(estimated_hours or 1.0)),
        deadline=deadline or (datetime.datetime.now() + datetime.timedelta(days=1)),
        title=title or "Task",
        interest_tag=interest_tag or "",
        raw_source_text=raw_text or title or "Task",
    )
    out: list[dict[str, Any]] = []
    seq = 1
    for sb in plan.sub_blocks:
        sb_title = (sb.title or "").strip() or f"{title} — Step {seq}"
        remaining = max(5, int(sb.duration_minutes or 30))
        while remaining > 0:
            chunk = min(MAX_BLOCK_MINUTES, remaining)
            out.append({
                "sequence": seq,
                "title": sb_title[:255],
                "duration_minutes": chunk,
                "scheduled_date": (sb.scheduled_date or today).isoformat(),
            })
            remaining -= chunk
            seq += 1
    return out


def _format_deadline_display(dt: Optional[datetime.datetime]) -> Optional[str]:
    """Table 15 / FR-CAP-08..10: weekday, day, month, year and time in full."""
    if dt is None:
        return None
    return dt.strftime("%A, %d %b %Y · %H:%M")


def _build_suggested_deadlines(reference: Optional[datetime.datetime] = None) -> list[dict[str, str]]:
    """FR-CAP-05 / AC-CAP-03: selectable suggestions offered when a draft has no date (never applied automatically)."""
    ref = (reference or datetime.datetime.now()).replace(microsecond=0)
    today_dt = ref
    tomorrow_dt = ref + datetime.timedelta(days=1)
    # Next Friday (or next week if today is Friday)
    days_to_fri = (4 - ref.weekday()) % 7
    fri_dt = ref + datetime.timedelta(days=days_to_fri if days_to_fri > 0 else 7)
    return [
        {"label": f"Today ({today_dt.strftime('%a %d %b')})", "value": today_dt.isoformat()},
        {"label": f"Tomorrow ({tomorrow_dt.strftime('%a %d %b')})", "value": tomorrow_dt.isoformat()},
        {"label": f"{fri_dt.strftime('%A')} ({fri_dt.strftime('%d %b')})", "value": fri_dt.isoformat()},
    ]


def serialize_draft(draft: TaskDraft) -> dict[str, Any]:
    needs_deadline = draft.deadline is None and not bool(draft.no_deadline_confirmed)
    return {
        "id": draft.id,
        "source_type": draft.source_type,
        "source_message_id": draft.source_message_id,
        "title": draft.title,
        "deadline": draft.deadline.isoformat() if draft.deadline else None,
        "deadline_display": _format_deadline_display(draft.deadline),
        "deadline_matched_text": draft.deadline_matched_text,
        "deadline_ambiguous": bool(draft.deadline_ambiguous),
        "needs_deadline": needs_deadline,
        "suggested_deadlines": _build_suggested_deadlines(draft.created_at) if needs_deadline else [],
        "no_deadline_confirmed": bool(draft.no_deadline_confirmed),
        "estimated_hours": draft.estimated_hours,
        "needs_effort": draft.estimated_hours is None and not bool(draft.blocks_json),
        "energy_price": draft.energy_price,
        "intensity_class": draft.intensity_class,
        "interest_tag": draft.interest_tag,
        "external_provider": draft.external_provider,
        "external_id": draft.external_id,
        "external_url": draft.external_url,
        "blocks": list(draft.blocks_json or []),
        "parse_confidence": draft.parse_confidence,
        "status": draft.status,
        "created_task_id": draft.created_task_id,
        "created_at": draft.created_at.isoformat() if draft.created_at else None,
        "confirmed_at": draft.confirmed_at.isoformat() if draft.confirmed_at else None,
    }


def create_draft(
    db: Session,
    user_id: int,
    raw_text: str,
    source_type: str = "assistant",
    source_message_id: Optional[int] = None,
    deadline_override: Optional[datetime.datetime] = None,
    estimated_hours_override: Optional[float] = None,
    intensity_class_override: Optional[str] = None,
    title_override: Optional[str] = None,
    external_provider: Optional[str] = None,
    external_id: Optional[str] = None,
    external_url: Optional[str] = None,
    llm_client: Optional[Any] = None,
) -> TaskDraft:
    """Parse raw capture text into an unconfirmed TaskDraft with NO invented defaults (FR-CAP-03..07)."""
    src = (raw_text or "").strip()
    now = datetime.datetime.now()

    title_str = sanitize_title(src)
    date_res = parse_deadline(src, reference=now)
    effort_res = parse_effort(src)
    tag_res = tag_interest(src)

    title = (title_override or title_str or src or "Untitled task").strip()[:255]
    if deadline_override is not None:
        deadline = deadline_override.replace(tzinfo=None) if deadline_override.tzinfo else deadline_override
        matched_text = deadline.isoformat()
        ambiguous = False
        date_conf = 1.0
    else:
        deadline = date_res.deadline
        matched_text = date_res.matched_text
        ambiguous = date_res.ambiguous
        date_conf = date_res.confidence

    # Rule #5 / FR-CAP-04: never silently invent effort when the person didn't state one.
    if estimated_hours_override is not None:
        est_hours: Optional[float] = max(0.25, min(200.0, float(estimated_hours_override)))
        effort_conf = 1.0
    elif (effort_res.confidence or 0.0) >= 0.4 and effort_res.estimated_hours:
        est_hours = max(0.25, min(200.0, float(effort_res.estimated_hours)))
        effort_conf = float(effort_res.confidence)
    else:
        est_hours = None
        effort_conf = 0.0

    interest_tag = (tag_res.tag or None)
    llm_sub_tasks: list[dict[str, Any]] | None = None
    if est_hours is not None and llm_client is not None:
        # Implementation guard (not an SRS requirement): reject LLM sub-task splits whose
        # summed duration drifts >15m from the stated estimate (protects small local models
        # from truncating e.g. a 5h estimate); still enforces FR-CAP-06/07 (<= 120m & titled).
        expected_minutes = max(15, round(est_hours * 60))
        try:
            enrichment = llm_client.enrich_task(raw_text=src, deterministic_title=title)
            if isinstance(enrichment, dict):
                cand = enrichment.get("ai_sub_tasks")
                if isinstance(cand, list) and cand:
                    cand_total = sum(max(0, int(b.get("duration_minutes") or 0)) for b in cand if isinstance(b, dict))
                    if abs(cand_total - expected_minutes) <= 15:
                        llm_sub_tasks = cand
        except Exception:
            llm_sub_tasks = None

    if est_hours is not None:
        price_int, resolved_cls = estimate_energy_price(
            db,
            account_id=user_id,
            estimated_hours=est_hours,
            intensity_class=intensity_class_override,
            title=title,
            raw_text=src,
            interest_tag=interest_tag,
        )
        energy_price: Optional[float] = float(price_int)
        intensity_cls: Optional[str] = resolved_cls
        blocks = _normalize_blocks(llm_sub_tasks, title, est_hours, deadline, interest_tag, src)
    else:
        energy_price = None
        intensity_cls = (
            normalize_intensity_class(intensity_class_override, title=title, raw_text=src, interest_tag=interest_tag)
            if intensity_class_override
            else None
        )
        blocks = []

    # Combined parse confidence retained for sync queue ordering (FR-CAP-12)
    confidence = round((date_conf * 0.5 + effort_conf * 0.3 + (0.8 if title else 0.0) * 0.2), 3)

    draft = TaskDraft(
        id=str(uuid.uuid4()),
        user_id=user_id,
        source_type=(source_type or "assistant")[:50],
        source_message_id=source_message_id,
        title=title,
        deadline=deadline,
        deadline_matched_text=matched_text[:255] if matched_text else None,
        deadline_ambiguous=bool(ambiguous),
        no_deadline_confirmed=False,
        estimated_hours=est_hours,
        energy_price=energy_price,
        intensity_class=intensity_cls,
        interest_tag=interest_tag,
        external_provider=external_provider[:50] if external_provider else None,
        external_id=external_id[:255] if external_id else None,
        external_url=external_url[:500] if external_url else None,
        blocks_json=blocks,
        parse_confidence=confidence,
        status="draft",
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return draft


def compute_draft_fields_stateless(
    *,
    raw_text: str,
    source_type: str = "manual",
    estimated_hours_override: Optional[float] = None,
    intensity_class_override: Optional[str] = None,
    llm_client: Optional[Any] = None,
) -> dict[str, Any]:
    """FR-ACC-06 & FR-ACC-07 / NFR-PRIV-05: parse capture text into draft fields with ZERO DB persistence."""
    src = (raw_text or "").strip()
    now = datetime.datetime.now()

    title = (sanitize_title(src) or src or "Untitled task").strip()[:255]
    date_res = parse_deadline(src, reference=now)
    effort_res = parse_effort(src)
    tag_res = tag_interest(src)

    deadline = date_res.deadline
    matched_text = date_res.matched_text
    ambiguous = date_res.ambiguous
    date_conf = date_res.confidence

    if estimated_hours_override is not None:
        est_hours: Optional[float] = max(0.25, min(200.0, float(estimated_hours_override)))
        effort_conf = 1.0
    elif (effort_res.confidence or 0.0) >= 0.4 and effort_res.estimated_hours:
        est_hours = max(0.25, min(200.0, float(effort_res.estimated_hours)))
        effort_conf = float(effort_res.confidence)
    else:
        est_hours = None
        effort_conf = 0.0

    interest_tag = tag_res.tag or None
    llm_sub_tasks: list[dict[str, Any]] | None = None
    if est_hours is not None and llm_client is not None:
        expected_minutes = max(15, round(est_hours * 60))
        try:
            enrichment = llm_client.enrich_task(raw_text=src, deterministic_title=title)
            if isinstance(enrichment, dict):
                cand = enrichment.get("ai_sub_tasks")
                if isinstance(cand, list) and cand:
                    cand_total = sum(max(0, int(b.get("duration_minutes") or 0)) for b in cand if isinstance(b, dict))
                    if abs(cand_total - expected_minutes) <= 15:
                        llm_sub_tasks = cand
        except Exception:
            llm_sub_tasks = None

    if est_hours is not None:
        resolved_cls = normalize_intensity_class(
            intensity_class_override, title=title, raw_text=src, interest_tag=interest_tag
        )
        rate_map = {"deep_work": 10.0, "creative": 9.0, "moderate": 7.0, "coordination": 6.0, "routine": 4.0}
        energy_price: Optional[float] = float(max(1, int(round(est_hours * rate_map.get(resolved_cls, 7.0)))))
        blocks = _normalize_blocks(llm_sub_tasks, title, est_hours, deadline, interest_tag, src)
    else:
        resolved_cls = (
            normalize_intensity_class(intensity_class_override, title=title, raw_text=src, interest_tag=interest_tag)
            if intensity_class_override
            else None
        )
        energy_price = None
        blocks = []

    confidence = round((date_conf * 0.5 + effort_conf * 0.3 + (0.8 if title else 0.0) * 0.2), 3)
    return {
        "id": str(uuid.uuid4()),
        "source_type": (source_type or "manual")[:50],
        "title": title,
        "deadline": deadline.isoformat() if deadline else None,
        "deadline_display": _format_deadline_display(deadline),
        "deadline_matched_text": matched_text[:255] if matched_text else None,
        "deadline_ambiguous": bool(ambiguous),
        "needs_deadline": deadline is None,
        "needs_effort": est_hours is None,
        "suggested_deadlines": _build_suggested_deadlines(now) if deadline is None else [],
        "estimated_hours": est_hours,
        "energy_price": energy_price,
        "intensity_class": resolved_cls,
        "interest_tag": interest_tag,
        "blocks": blocks,
        "parse_confidence": confidence,
        "status": "draft",
    }


def update_draft(
    db: Session,
    draft: TaskDraft,
    *,
    title: Optional[str] = None,
    deadline_text: Optional[str] = None,
    no_deadline_confirmed: Optional[bool] = None,
    estimated_hours: Optional[float] = None,
    energy_price: Optional[float] = None,
    intensity_class: Optional[str] = None,
    interest_tag: Optional[str] = None,
    blocks: Optional[list[dict[str, Any]]] = None,
) -> TaskDraft:
    if draft.status != "draft":
        return draft

    if title is not None and title.strip():
        draft.title = title.strip()[:255]

    re_spread = False
    if no_deadline_confirmed is True:
        draft.deadline = None
        draft.deadline_matched_text = None
        draft.deadline_ambiguous = False
        draft.no_deadline_confirmed = True
        re_spread = True
    elif deadline_text is not None:
        raw_d = deadline_text.strip()
        if raw_d:
            try:
                dt = datetime.datetime.fromisoformat(raw_d.replace("Z", "+00:00"))
                draft.deadline = dt.replace(tzinfo=None) if dt.tzinfo else dt
                draft.deadline_matched_text = raw_d[:255]
                draft.deadline_ambiguous = False
                draft.no_deadline_confirmed = False
                re_spread = True
            except ValueError:
                parsed = parse_deadline(raw_d, reference=datetime.datetime.now())
                if parsed.deadline is not None:
                    draft.deadline = parsed.deadline
                    draft.deadline_matched_text = (parsed.matched_text or raw_d)[:255]
                    draft.deadline_ambiguous = bool(parsed.ambiguous)
                    draft.no_deadline_confirmed = False
                    re_spread = True

    if intensity_class is not None:
        draft.intensity_class = normalize_intensity_class(
            intensity_class, title=draft.title, interest_tag=draft.interest_tag
        )
        if draft.estimated_hours is not None:
            price_int, resolved_cls = estimate_energy_price(
                db,
                account_id=draft.user_id,
                estimated_hours=draft.estimated_hours,
                intensity_class=draft.intensity_class,
                title=draft.title,
                interest_tag=draft.interest_tag,
            )
            draft.energy_price = float(price_int)
            draft.intensity_class = resolved_cls

    if estimated_hours is not None:
        draft.estimated_hours = max(0.25, min(200.0, float(estimated_hours)))
        price_int, resolved_cls = estimate_energy_price(
            db,
            account_id=draft.user_id,
            estimated_hours=draft.estimated_hours,
            intensity_class=draft.intensity_class,
            title=draft.title,
            interest_tag=draft.interest_tag,
        )
        draft.energy_price = float(price_int)
        draft.intensity_class = resolved_cls
        re_spread = True

    if interest_tag is not None:
        draft.interest_tag = interest_tag.strip()[:100] or None

    if blocks is not None:
        normalized = _normalize_blocks(blocks, draft.title, draft.estimated_hours or 1.0, draft.deadline, draft.interest_tag, draft.title)
        draft.blocks_json = normalized
        if draft.estimated_hours is None and normalized:
            total_hrs = round(sum(int(b.get("duration_minutes") or 0) for b in normalized) / 60.0, 2)
            draft.estimated_hours = max(0.25, total_hrs)
            price_int, resolved_cls = estimate_energy_price(
                db,
                account_id=draft.user_id,
                estimated_hours=draft.estimated_hours,
                intensity_class=draft.intensity_class,
                title=draft.title,
                interest_tag=draft.interest_tag,
            )
            draft.energy_price = float(price_int)
            draft.intensity_class = resolved_cls
    elif re_spread and draft.estimated_hours is not None:
        draft.blocks_json = _normalize_blocks(None, draft.title, draft.estimated_hours, draft.deadline, draft.interest_tag, draft.title)

    # FR-CAP-04: explicit energy_price edit always wins over recomputed defaults
    if energy_price is not None:
        draft.energy_price = round(max(1.0, float(energy_price)), 1)

    db.commit()
    db.refresh(draft)
    return draft


def confirm_draft(db: Session, draft: TaskDraft, *, allow_no_deadline: bool = False) -> tuple[TaskDraft, Optional[Task], Optional[str]]:
    """
    Confirm a TaskDraft idempotently (FR-CAP-14).

    Returns (draft, task, error). If draft is already confirmed, returns existing task
    without creating a second one. Blocks creation when no deadline is set unless
    explicitly marked `no_deadline_confirmed` (FR-CAP-05).
    """
    if draft.status == "confirmed" and draft.created_task_id is not None:
        existing = db.query(Task).filter(Task.id == draft.created_task_id).first()
        return draft, existing, None
    if draft.status == "discarded":
        return draft, None, "Draft has already been discarded."

    if draft.deadline is None and not (draft.no_deadline_confirmed or allow_no_deadline):
        return draft, None, "Deadline required before confirming. Provide a deadline or confirm no deadline."

    if allow_no_deadline and draft.deadline is None:
        draft.no_deadline_confirmed = True

    if draft.estimated_hours is None:
        if draft.blocks_json:
            total_hrs = round(sum(int(b.get("duration_minutes") or 0) for b in draft.blocks_json) / 60.0, 2)
            draft.estimated_hours = max(0.25, total_hrs)
        else:
            return draft, None, "Effort estimate required before confirming (e.g. estimated_hours or blocks)."

    if draft.energy_price is None:
        price_int, resolved_cls = estimate_energy_price(
            db,
            account_id=draft.user_id,
            estimated_hours=draft.estimated_hours,
            intensity_class=draft.intensity_class,
            title=draft.title,
            interest_tag=draft.interest_tag,
        )
        draft.energy_price = float(price_int)
        draft.intensity_class = resolved_cls
    elif not draft.intensity_class:
        draft.intensity_class = normalize_intensity_class(
            None, title=draft.title, interest_tag=draft.interest_tag
        )

    blocks = _normalize_blocks(
        draft.blocks_json,
        draft.title,
        draft.estimated_hours,
        draft.deadline,
        draft.interest_tag,
        draft.title,
    )
    pinch_deadline = draft.deadline or (datetime.datetime.now() + datetime.timedelta(days=30))
    pinch = PinchEngine().score(
        PinchInput(
            deadline=pinch_deadline,
            created_at=datetime.datetime.now(),
            interest_tag=draft.interest_tag,
            estimated_hours=draft.estimated_hours,
            raw_source_text=draft.title,
        ),
        state_score=50.0,
    ).total

    # FR-CAP-05 / Rule #5 & FR-DAY-06/08: keep task.deadline as None when confirmed with no deadline,
    # and persist real calibrated energy_price + intensity_class (never placeholder 60).
    task = Task(
        user_id=draft.user_id,
        title=draft.title,
        raw_source_text=draft.title,
        source_type=draft.source_type,
        deadline=draft.deadline,
        estimated_hours=draft.estimated_hours,
        interest_tag=draft.interest_tag,
        external_provider=draft.external_provider,
        external_id=draft.external_id,
        external_url=draft.external_url,
        energy_price=max(1, int(round(draft.energy_price))),
        intensity_class=draft.intensity_class,
        status="pending",
        pinch_score=pinch,
    )
    db.add(task)
    db.flush()

    # UC-SYN-02 step 5: link a confirmed task back to its external source in `source_links`
    if draft.external_provider and draft.external_id:
        from app.models.sync import SourceLink
        from app.services.sync_queue_service import canonical_provider

        canon_prov = canonical_provider(draft.external_provider)
        existing_link = (
            db.query(SourceLink)
            .filter(
                SourceLink.account_id == draft.user_id,
                SourceLink.provider == canon_prov,
                SourceLink.external_id == draft.external_id,
            )
            .first()
        )
        if existing_link is None:
            db.add(SourceLink(
                link_id=str(uuid.uuid4()),
                account_id=draft.user_id,
                task_id=task.id,
                provider=canon_prov,
                external_id=draft.external_id[:255],
                external_url=draft.external_url[:500] if draft.external_url else None,
                may_propagate=True,
            ))
        else:
            existing_link.task_id = task.id
            existing_link.external_url = draft.external_url[:500] if draft.external_url else existing_link.external_url

    today = datetime.date.today()
    for idx, blk in enumerate(blocks, start=1):
        try:
            sched = datetime.date.fromisoformat(str(blk.get("scheduled_date") or today.isoformat())[:10])
        except ValueError:
            sched = today
        db.add(SubBlock(
            task_id=task.id,
            sequence=idx,
            title=str(blk.get("title") or f"{draft.title} — Step {idx}")[:255],
            duration_minutes=min(MAX_BLOCK_MINUTES, max(5, int(blk.get("duration_minutes") or 30))),
            scheduled_date=sched,
            status="pending",
        ))

    draft.status = "confirmed"
    draft.created_task_id = task.id
    draft.confirmed_at = _utcnow_naive()
    draft.blocks_json = blocks
    db.commit()
    db.refresh(draft)
    db.refresh(task)
    return draft, task, None


def discard_draft(db: Session, draft: TaskDraft) -> TaskDraft:
    if draft.status == "draft":
        draft.status = "discarded"
        # UC-SYN-02 A2: discarding a draft opened from the sync queue marks the queue item dismissed
        from app.models.sync import DismissalRecord, SyncQueueItem
        from app.services.sync_queue_service import compute_item_shape, refresh_sync_bubble_notice

        linked_q = (
            db.query(SyncQueueItem)
            .filter(
                SyncQueueItem.account_id == draft.user_id,
                SyncQueueItem.draft_id == draft.id,
            )
            .first()
        )
        if linked_q is not None and linked_q.state == "kept":
            linked_q.state = "dismissed"
            existing_rec = (
                db.query(DismissalRecord)
                .filter(
                    DismissalRecord.account_id == draft.user_id,
                    DismissalRecord.provider == linked_q.provider,
                    DismissalRecord.external_id == linked_q.external_id,
                )
                .first()
            )
            if existing_rec is None:
                db.add(DismissalRecord(
                    account_id=draft.user_id,
                    provider=linked_q.provider,
                    external_id=linked_q.external_id,
                    reason="not_work",
                    item_shape=compute_item_shape(linked_q.sub_source, linked_q.interest_tag, linked_q.title),
                ))
        db.commit()
        db.refresh(draft)
        if linked_q is not None:
            refresh_sync_bubble_notice(db, draft.user_id)
    return draft
