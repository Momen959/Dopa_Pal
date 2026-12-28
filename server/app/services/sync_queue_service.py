"""Flow 4 (The Daily Sync Queue) service implementing SRS v1.4 FR-SYN-01..13 & AC-SYN-01..06.

Core invariants:
- FR-SYN-01: Items from Google, Notion, and Jira ALWAYS enter `sync_queue_items` and NEVER create tasks directly.
- FR-SYN-02..04: Grouped by service, ordered by deterministic parser confidence by default; user sort order persists
  across reopens on the same day via `profile_fields(account_id, 'sync_queue_order')`.
- FR-SYN-05, 06, 08: Dismissing permanently records `not_work` or `not_mine` in `dismissal_records`, down-ranks
  similar shapes on later queues, and NEVER writes back to Google, Notion, or Jira.
- FR-SYN-07: Keeping an item opens a Flow 1 `TaskDraft` via `draft_service.create_draft()` with zero tasks created
  until confirmed; confirming creates one `Task` plus its `SourceLink`.
- FR-SYN-09: An item deleted at its source is pruned from `sync_queue_items` on the next run with no ghost row and
  without writing a fake dismissal record (source deletion != user dismissal).
- FR-SYN-10, 13: Each connected provider runs independently inside a `SyncRun`; a revoked token or outage logs one
  failure line with `next_attempt_at` without stopping the other services.
- FR-SYN-11: Queue size is stated before opening via the quiet bubble queue count (`FR-INT-02`, `FR-INT-08`).
- FR-SYN-12: Building and ordering the queue NEVER requires the LLM.
"""

from __future__ import annotations

import datetime
import re
import uuid
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.day import ProfileField
from app.models.integration import IntegrationToken
from app.models.interrupt import BubbleQueueItem
from app.models.memory import TaskDraft
from app.models.sync import (
    ALLOWED_DISMISSAL_REASONS,
    ALLOWED_SYNC_PROVIDERS,
    DismissalRecord,
    SourceLink,
    SyncQueueItem,
    SyncRun,
)
from app.models.task import Task
from app.services import draft_service
from app.services.ai.parsers.date_parser import parse_deadline
from app.services.ai.parsers.effort_parser import parse_effort
from app.services.ai.parsers.interest_tagger import tag_interest
from app.services.ai.parsers.title_sanitizer import sanitize_title

SYNC_RETRY_MINUTES = 15
ALLOWED_QUEUE_ORDERS = ("confidence", "date", "service")
PROVIDER_LABELS = {
    "google": "Google",
    "notion": "Notion",
    "jira": "Jira",
}

_ACTION_VERBS = (
    "fix", "build", "write", "review", "submit", "send", "prepare", "finish",
    "complete", "update", "design", "test", "deploy", "implement", "ship",
    "study", "read", "call", "email", "draft", "create", "audit", "plan",
)
_NOISE_PATTERNS = re.compile(
    r"\b(out of office|ooo|lunch|birthday|holiday|optional|fyi|newsletter|standup|coffee)\b",
    re.IGNORECASE,
)


def _now_naive() -> datetime.datetime:
    return datetime.datetime.now()


def canonical_provider(raw_provider: Optional[str]) -> str:
    val = (raw_provider or "").strip().lower()
    if val in ("google", "google_tasks", "google_calendar", "calendar", "gmail"):
        return "google"
    if val == "notion":
        return "notion"
    if val == "jira":
        return "jira"
    return val or "google"


@dataclass
class QueueCandidate:
    provider: str
    sub_source: str
    external_id: str
    title: str
    raw_text: str
    deadline_at: Optional[datetime.datetime] = None
    item_date: Optional[datetime.date] = None
    interest_tag: Optional[str] = None
    external_url: Optional[str] = None


def compute_item_shape(
    sub_source: Optional[str],
    interest_tag: Optional[str],
    title: str,
) -> str:
    """Compact non-PII shape fingerprint used to down-rank refused item kinds (FR-SYN-06)."""
    sub = (sub_source or "unknown").strip().lower()[:32]
    tag = (interest_tag or "").strip().lower()[:40]
    if tag:
        return f"{sub}:tag:{tag}"
    words = re.findall(r"[a-zA-Z\u0600-\u06FF]+", (title or "").lower())
    head = words[0][:24] if words else "generic"
    return f"{sub}:head:{head}"


def compute_queue_confidence(
    db: Session,
    account_id: int,
    candidate: QueueCandidate,
    *,
    now: Optional[datetime.datetime] = None,
) -> tuple[float, Optional[datetime.datetime], Optional[datetime.date], Optional[str], str]:
    """Deterministic parser-only confidence scoring (FR-SYN-12, FR-CAP-12). NEVER calls the LLM."""
    ref = now or _now_naive()
    clean_title = (candidate.title or "").strip() or sanitize_title(candidate.raw_text or "")
    raw = (candidate.raw_text or clean_title).strip()

    date_res = parse_deadline(raw, reference=ref)
    effort_res = parse_effort(raw)
    tag_res = tag_interest(raw)

    resolved_deadline = candidate.deadline_at
    if resolved_deadline is not None and resolved_deadline.tzinfo is not None:
        resolved_deadline = resolved_deadline.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    elif resolved_deadline is None and date_res.deadline is not None:
        resolved_deadline = date_res.deadline

    resolved_date = candidate.item_date
    if resolved_date is None and resolved_deadline is not None:
        resolved_date = resolved_deadline.date()

    resolved_tag = (candidate.interest_tag or tag_res.tag or None)
    if resolved_tag:
        resolved_tag = resolved_tag.strip()[:100] or None

    score = 0.0
    # 1. Title signal
    if len(clean_title) >= 4:
        score += 0.30
    elif clean_title:
        score += 0.15

    # 2. Explicit or parsed date signal
    if candidate.deadline_at is not None or candidate.item_date is not None:
        score += 0.32
    elif date_res.deadline is not None:
        score += round(0.28 * float(date_res.confidence or 0.7), 3)

    # 3. Effort or clear work-action phrasing
    first_word = (clean_title.split()[0].lower() if clean_title.split() else "")
    if (effort_res.confidence or 0.0) >= 0.4:
        score += 0.18
    elif first_word in _ACTION_VERBS:
        score += 0.14
    else:
        score += 0.05

    # 4. Interest / category / provider work signal
    if resolved_tag:
        score += 0.14
    elif candidate.sub_source in ("jira", "google_tasks", "notion"):
        score += 0.10
    else:
        score += 0.04

    if _NOISE_PATTERNS.search(clean_title):
        score -= 0.25

    # 5. FR-SYN-06: down-rank item shapes previously dismissed as not_work or not_mine
    shape = compute_item_shape(candidate.sub_source, resolved_tag, clean_title)
    prior_dismissals = (
        db.query(DismissalRecord)
        .filter(
            DismissalRecord.account_id == account_id,
            DismissalRecord.provider == canonical_provider(candidate.provider),
        )
        .all()
    )
    if prior_dismissals:
        same_shape = sum(1 for d in prior_dismissals if d.item_shape == shape)
        same_provider = len(prior_dismissals)
        score -= min(0.35, same_shape * 0.12)
        score -= min(0.10, same_provider * 0.02)

    confidence = round(max(0.05, min(0.99, score)), 3)
    return confidence, resolved_deadline, resolved_date, resolved_tag, shape


def stage_provider_items(
    db: Session,
    account_id: int,
    provider: str,
    candidates: list[QueueCandidate],
    *,
    source_id: Optional[int] = None,
    sub_source: Optional[str] = None,
    reconcile_deleted: bool = True,
    now: Optional[datetime.datetime] = None,
) -> dict[str, int]:
    """Stage external items into `sync_queue_items` — NEVER creates rows in `tasks` (FR-SYN-01).

    Guarantees:
    - Permanently dismissed items (`dismissal_records`) never re-enter the queue (FR-SYN-05).
    - Items already confirmed into tasks (`source_links` / active `tasks.external_id`) are not duplicated.
    - When `reconcile_deleted=True`, any `state='queued'` item missing from the latest source snapshot is
      removed from `sync_queue_items` (leaving zero ghosts and zero fake dismissal records — FR-SYN-09).
    """
    current = now or _now_naive()
    canon_provider = canonical_provider(provider)

    dismissed_ids = {
        row.external_id
        for row in db.query(DismissalRecord.external_id)
        .filter(
            DismissalRecord.account_id == account_id,
            DismissalRecord.provider == canon_provider,
        )
        .all()
    }

    linked_ids = {
        row.external_id
        for row in db.query(SourceLink.external_id)
        .filter(
            SourceLink.account_id == account_id,
            SourceLink.provider == canon_provider,
        )
        .all()
    }

    # Also respect tasks linked prior to Flow 4 so already-imported active tasks aren't duplicated
    provider_aliases = {canon_provider}
    if canon_provider == "google":
        provider_aliases.update({"google_tasks", "google_calendar", "calendar"})
    existing_task_ext_ids = {
        row.external_id
        for row in db.query(Task.external_id)
        .filter(
            Task.user_id == account_id,
            Task.deleted_at.is_(None),
            Task.external_id.is_not(None),
            Task.external_provider.in_(provider_aliases),
        )
        .all()
        if row.external_id
    }
    linked_ids |= existing_task_ext_ids

    existing_rows = (
        db.query(SyncQueueItem)
        .filter(
            SyncQueueItem.account_id == account_id,
            SyncQueueItem.provider == canon_provider,
        )
        .all()
    )
    existing_by_ext = {r.external_id: r for r in existing_rows}

    seen_external_ids: set[str] = set()
    added = 0
    updated = 0
    skipped_dismissed = 0
    skipped_linked = 0

    for cand in candidates:
        ext_id = str(cand.external_id or "").strip()
        if not ext_id:
            continue
        seen_external_ids.add(ext_id)

        if ext_id in dismissed_ids:
            skipped_dismissed += 1
            continue
        if ext_id in linked_ids:
            skipped_linked += 1
            continue

        confidence, resolved_dl, resolved_date, resolved_tag, _shape = compute_queue_confidence(
            db, account_id, cand, now=current
        )
        clean_title = (cand.title or "").strip()[:500] or "Untitled item"

        existing = existing_by_ext.get(ext_id)
        if existing is not None:
            if existing.state == "dismissed":
                skipped_dismissed += 1
                continue
            existing.title = clean_title
            existing.raw_text = (cand.raw_text or clean_title)[:2000]
            existing.item_date = resolved_date
            existing.deadline_at = resolved_dl
            existing.interest_tag = resolved_tag
            existing.external_url = cand.external_url
            existing.source_id = source_id if source_id is not None else existing.source_id
            existing.sub_source = cand.sub_source or existing.sub_source
            existing.confidence = confidence
            existing.updated_at = current
            updated += 1
            continue

        row = SyncQueueItem(
            item_id=str(uuid.uuid4()),
            account_id=account_id,
            source_id=source_id,
            provider=canon_provider,
            sub_source=(cand.sub_source or canon_provider)[:48],
            external_id=ext_id[:255],
            external_url=cand.external_url[:500] if cand.external_url else None,
            title=clean_title,
            raw_text=(cand.raw_text or clean_title)[:2000],
            item_date=resolved_date,
            deadline_at=resolved_dl,
            interest_tag=resolved_tag,
            confidence=confidence,
            state="queued",
            draft_id=None,
            found_at=current,
            updated_at=current,
        )
        db.add(row)
        existing_by_ext[ext_id] = row
        added += 1

    # FR-SYN-09: prune queued items deleted at source without leaving ghosts or fake dismissals
    pruned = 0
    if reconcile_deleted:
        for row in list(existing_rows):
            if row.state != "queued":
                continue
            if sub_source and row.sub_source and row.sub_source != sub_source:
                continue
            if row.external_id not in seen_external_ids:
                db.delete(row)
                pruned += 1

    db.commit()
    refresh_sync_bubble_notice(db, account_id, now=current)
    return {
        "found": len(seen_external_ids),
        "added": added,
        "updated": updated,
        "pruned": pruned,
        "skipped_dismissed": skipped_dismissed,
        "skipped_linked": skipped_linked,
    }


def refresh_sync_bubble_notice(
    db: Session,
    account_id: int,
    *,
    now: Optional[datetime.datetime] = None,
) -> int:
    """Keep one quiet `sync_findings` entry in `bubble_queue_items` stating the queue size before opening
    (FR-SYN-11, FR-INT-02, FR-INT-08). Never opens a window, plays a sound, or speaks on the Orb."""
    current = now or _now_naive()
    queued_count = (
        db.query(SyncQueueItem)
        .filter(
            SyncQueueItem.account_id == account_id,
            SyncQueueItem.state == "queued",
        )
        .count()
    )
    existing = (
        db.query(BubbleQueueItem)
        .filter(
            BubbleQueueItem.account_id == account_id,
            BubbleQueueItem.kind == "sync_findings",
            BubbleQueueItem.status == "waiting",
        )
        .order_by(BubbleQueueItem.created_at.desc())
        .all()
    )

    if queued_count == 0:
        for row in existing:
            row.status = "seen"
            row.opened_at = current
        if existing:
            db.commit()
        return 0

    label = f"Sync queue · {queued_count} {'item' if queued_count == 1 else 'items'} found"
    body = "Review in Sync Queue — nothing has been added to your tasks."
    if existing:
        primary = existing[0]
        primary.title = label
        primary.body = body
        primary.payload_json = {"queued_count": queued_count}
        for dup in existing[1:]:
            dup.status = "seen"
            dup.opened_at = current
        db.commit()
    else:
        db.add(BubbleQueueItem(
            item_id=str(uuid.uuid4()),
            account_id=account_id,
            kind="sync_findings",
            title=label,
            body=body,
            subject_id="sync_queue",
            payload_json={"queued_count": queued_count},
            status="waiting",
            created_at=current,
        ))
        db.commit()
    return queued_count


# ---------------------------------------------------------------------------
# Sort preference persistence (FR-SYN-04, AC-SYN-02, UC-SYN-01 A2)
# ---------------------------------------------------------------------------

def get_queue_order_pref(
    db: Session,
    account_id: int,
    *,
    today: Optional[datetime.date] = None,
) -> str:
    day = today or datetime.date.today()
    row = (
        db.query(ProfileField)
        .filter(
            ProfileField.account_id == account_id,
            ProfileField.facet == "sync_queue_order",
        )
        .first()
    )
    if not row or not isinstance(row.value, dict):
        return "confidence"
    stored_day = row.value.get("date")
    stored_order = row.value.get("order")
    # UC-SYN-01 A2: persists across reopens today, resets to confidence default next day
    if stored_day == day.isoformat() and stored_order in ALLOWED_QUEUE_ORDERS:
        return stored_order
    return "confidence"


def set_queue_order_pref(
    db: Session,
    account_id: int,
    order: str,
    *,
    today: Optional[datetime.date] = None,
) -> str:
    norm = (order or "confidence").strip().lower()
    if norm not in ALLOWED_QUEUE_ORDERS:
        raise ValueError(f"Unsupported sync queue order: {order!r}. Must be one of {ALLOWED_QUEUE_ORDERS}.")
    day = today or datetime.date.today()
    row = (
        db.query(ProfileField)
        .filter(
            ProfileField.account_id == account_id,
            ProfileField.facet == "sync_queue_order",
        )
        .first()
    )
    payload = {"order": norm, "date": day.isoformat()}
    if row is None:
        db.add(ProfileField(
            account_id=account_id,
            facet="sync_queue_order",
            value=payload,
            source="user",
            recorded_at=_now_naive(),
        ))
    else:
        row.value = payload
        row.source = "user"
        row.recorded_at = _now_naive()
    db.commit()
    return norm


# ---------------------------------------------------------------------------
# Sync error classification & SyncRun orchestration (FR-SYN-10, 13, AC-SYN-06)
# ---------------------------------------------------------------------------

def _classify_provider_error(provider: str, raw_error: str) -> tuple[bool, str]:
    err = (raw_error or "Sync failed").strip()
    lowered = err.lower()
    needs_reconnect = any(
        tok in lowered
        for tok in (
            "401", "403", "invalid_grant", "revoked", "unauthorized",
            "token refresh failed", "no refresh token", "not valid", "expired",
        )
    )
    label = PROVIDER_LABELS.get(provider, provider.title())
    if needs_reconnect:
        return True, f"{label} needs reconnecting (access token was revoked or rejected)."
    one_line = err.splitlines()[0][:180]
    return False, f"{label} sync failed: {one_line}"


def _build_provider_failure_entry(
    provider: str,
    raw_error: str,
    *,
    now: Optional[datetime.datetime] = None,
) -> dict[str, Any]:
    current = now or _now_naive()
    needs_reconnect, msg = _classify_provider_error(provider, raw_error)
    next_attempt = (current + datetime.timedelta(minutes=SYNC_RETRY_MINUTES)).isoformat()
    return {
        "status": "failed",
        "provider": provider,
        "label": PROVIDER_LABELS.get(provider, provider.title()),
        "error": msg,
        "needs_reconnect": needs_reconnect,
        "next_attempt_at": next_attempt,
    }


def record_single_provider_run(
    db: Session,
    account_id: int,
    provider: str,
    provider_entry: dict[str, Any],
    *,
    trigger: str = "schedule",
    now: Optional[datetime.datetime] = None,
) -> SyncRun:
    """Record a single-provider scheduled/manual run while preserving other services' latest results."""
    current = now or _now_naive()
    prev = (
        db.query(SyncRun)
        .filter(SyncRun.account_id == account_id)
        .order_by(SyncRun.started_at.desc(), SyncRun.finished_at.desc())
        .first()
    )
    merged_results: dict[str, Any] = dict(prev.results) if (prev and isinstance(prev.results, dict)) else {}
    merged_results[canonical_provider(provider)] = provider_entry

    run = SyncRun(
        run_id=str(uuid.uuid4()),
        account_id=account_id,
        started_at=current,
        trigger=trigger if trigger in ("schedule", "manual") else "schedule",
        results=merged_results,
        finished_at=_now_naive(),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


async def run_daily_sync(
    db: Session,
    account_id: int,
    *,
    trigger: str = "manual",
) -> dict[str, Any]:
    """Run sync across all connected providers independently (FR-SYN-01, 10, 11, 13, AC-SYN-01, 06).

    If one provider fails (e.g. revoked token), records one failure line with `next_attempt_at`
    and continues syncing all other connected services without aborting or clearing their items.
    """
    from app.services.google_service import sync_google
    from app.services.notion_service import sync_notion
    from app.services.jira_service import sync_jira

    started = _now_naive()
    run = SyncRun(
        run_id=str(uuid.uuid4()),
        account_id=account_id,
        started_at=started,
        trigger=trigger if trigger in ("schedule", "manual") else "manual",
        results={},
        finished_at=None,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    tokens = (
        db.query(IntegrationToken)
        .filter(
            IntegrationToken.user_id == account_id,
            IntegrationToken.provider.in_(ALLOWED_SYNC_PROVIDERS),
        )
        .all()
    )
    connected = {t.provider for t in tokens}
    results: dict[str, Any] = {}

    for provider in ALLOWED_SYNC_PROVIDERS:
        if provider not in connected:
            continue
        try:
            if provider == "google":
                res = sync_google(db, account_id)
            elif provider == "notion":
                res = await sync_notion(db, account_id)
            else:
                res = await sync_jira(db, account_id)

            if not res.get("success"):
                results[provider] = _build_provider_failure_entry(
                    provider, str(res.get("error") or "Sync failed"), now=_now_naive()
                )
            else:
                # Google returns sub-results for tasks & events; surface partial failure cleanly if both failed
                if provider == "google":
                    t_res = res.get("tasks") or {}
                    e_res = res.get("events") or {}
                    t_err = t_res.get("error") if isinstance(t_res, dict) else None
                    e_err = e_res.get("error") if isinstance(e_res, dict) else None
                    if t_err and e_err:
                        results[provider] = _build_provider_failure_entry(
                            provider, f"{t_err}; {e_err}", now=_now_naive()
                        )
                    else:
                        found = int((t_res.get("found") or 0) if isinstance(t_res, dict) else 0) + int(
                            (e_res.get("found") or 0) if isinstance(e_res, dict) else 0
                        )
                        added = int((t_res.get("added") or 0) if isinstance(t_res, dict) else 0) + int(
                            (e_res.get("added") or 0) if isinstance(e_res, dict) else 0
                        )
                        pruned = int((t_res.get("pruned") or 0) if isinstance(t_res, dict) else 0) + int(
                            (e_res.get("pruned") or 0) if isinstance(e_res, dict) else 0
                        )
                        entry: dict[str, Any] = {
                            "status": "ok",
                            "provider": "google",
                            "label": "Google",
                            "found": found,
                            "added": added,
                            "pruned": pruned,
                        }
                        if t_err or e_err:
                            entry["partial_warning"] = str(t_err or e_err)[:180]
                        results[provider] = entry
                else:
                    results[provider] = {
                        "status": "ok",
                        "provider": provider,
                        "label": PROVIDER_LABELS.get(provider, provider.title()),
                        "found": int(res.get("found") or res.get("pages_fetched") or res.get("issues_fetched") or 0),
                        "added": int(res.get("added") or res.get("new") or 0),
                        "pruned": int(res.get("pruned") or 0),
                    }
        except Exception as exc:
            results[provider] = _build_provider_failure_entry(provider, str(exc), now=_now_naive())

    run.results = results
    run.finished_at = _now_naive()
    db.commit()
    db.refresh(run)
    refresh_sync_bubble_notice(db, account_id)

    return {
        "run": serialize_sync_run(run),
        "queue": get_sync_queue(db, account_id),
    }


# ---------------------------------------------------------------------------
# Queue reading, Keep -> Draft, and Dismiss -> Permanent Record
# ---------------------------------------------------------------------------

def _sort_items(items: list[SyncQueueItem], order: str) -> list[SyncQueueItem]:
    if order == "date":
        return sorted(
            items,
            key=lambda it: (
                it.item_date is None,
                it.item_date or datetime.date.max,
                -float(it.confidence or 0.0),
                it.title.lower(),
            ),
        )
    if order == "service":
        order_idx = {p: i for i, p in enumerate(ALLOWED_SYNC_PROVIDERS)}
        return sorted(
            items,
            key=lambda it: (
                order_idx.get(it.provider, 99),
                -float(it.confidence or 0.0),
                it.title.lower(),
            ),
        )
    # Default: confidence descending (FR-SYN-04)
    return sorted(
        items,
        key=lambda it: (
            -float(it.confidence or 0.0),
            it.item_date is None,
            it.item_date or datetime.date.max,
            it.title.lower(),
        ),
    )


def get_sync_queue_summary(db: Session, account_id: int) -> dict[str, Any]:
    """Lightweight pre-open summary stating queue size before the person opens it (FR-SYN-11)."""
    total_count = (
        db.query(SyncQueueItem)
        .filter(SyncQueueItem.account_id == account_id, SyncQueueItem.state == "queued")
        .count()
    )
    connected = [
        row.provider
        for row in db.query(IntegrationToken.provider)
        .filter(
            IntegrationToken.user_id == account_id,
            IntegrationToken.provider.in_(ALLOWED_SYNC_PROVIDERS),
        )
        .all()
    ]
    last_run = (
        db.query(SyncRun)
        .filter(SyncRun.account_id == account_id)
        .order_by(SyncRun.started_at.desc(), SyncRun.finished_at.desc())
        .first()
    )
    failures = _extract_failures(last_run)
    return {
        "account_id": account_id,
        "total_count": total_count,
        "connected_services": sorted(set(connected)),
        "last_run_at": last_run.finished_at.isoformat() if (last_run and last_run.finished_at) else None,
        "failure_count": len(failures),
    }


def _extract_failures(last_run: Optional[SyncRun]) -> list[dict[str, Any]]:
    if not last_run or not isinstance(last_run.results, dict):
        return []
    out: list[dict[str, Any]] = []
    for provider in ALLOWED_SYNC_PROVIDERS:
        entry = last_run.results.get(provider)
        if isinstance(entry, dict) and entry.get("status") == "failed":
            out.append({
                "provider": provider,
                "label": entry.get("label") or PROVIDER_LABELS.get(provider, provider.title()),
                "error": entry.get("error") or f"{PROVIDER_LABELS.get(provider, provider.title())} sync failed.",
                "needs_reconnect": bool(entry.get("needs_reconnect", False)),
                "next_attempt_at": entry.get("next_attempt_at"),
            })
    return out


def get_sync_queue(
    db: Session,
    account_id: int,
    *,
    order_override: Optional[str] = None,
    today: Optional[datetime.date] = None,
) -> dict[str, Any]:
    """Return the account's staged sync queue grouped by service and ordered by preference (FR-SYN-02..04, 10, 11)."""
    order = (
        order_override.strip().lower()
        if order_override and order_override.strip().lower() in ALLOWED_QUEUE_ORDERS
        else get_queue_order_pref(db, account_id, today=today)
    )

    queued_rows = (
        db.query(SyncQueueItem)
        .filter(
            SyncQueueItem.account_id == account_id,
            SyncQueueItem.state == "queued",
        )
        .all()
    )
    kept_rows = (
        db.query(SyncQueueItem)
        .filter(
            SyncQueueItem.account_id == account_id,
            SyncQueueItem.state == "kept",
            SyncQueueItem.draft_id.is_not(None),
        )
        .all()
    )

    # Filter kept rows to those whose draft is still unconfirmed (status == 'draft')
    open_kept: list[dict[str, Any]] = []
    if kept_rows:
        draft_ids = [r.draft_id for r in kept_rows if r.draft_id]
        open_drafts = {
            d.id: d
            for d in db.query(TaskDraft)
            .filter(
                TaskDraft.user_id == account_id,
                TaskDraft.id.in_(draft_ids),
                TaskDraft.status == "draft",
            )
            .all()
        }
        for kr in kept_rows:
            if kr.draft_id in open_drafts:
                s = serialize_queue_item(kr)
                s["draft"] = draft_service.serialize_draft(open_drafts[kr.draft_id])
                open_kept.append(s)

    sorted_rows = _sort_items(queued_rows, order)

    grouped: list[dict[str, Any]] = []
    for provider in ALLOWED_SYNC_PROVIDERS:
        p_rows = [r for r in sorted_rows if r.provider == provider]
        if p_rows:
            grouped.append({
                "provider": provider,
                "label": PROVIDER_LABELS.get(provider, provider.title()),
                "count": len(p_rows),
                "items": [serialize_queue_item(r) for r in p_rows],
            })

    connected = sorted({
        row.provider
        for row in db.query(IntegrationToken.provider)
        .filter(
            IntegrationToken.user_id == account_id,
            IntegrationToken.provider.in_(ALLOWED_SYNC_PROVIDERS),
        )
        .all()
    })

    last_run = (
        db.query(SyncRun)
        .filter(SyncRun.account_id == account_id)
        .order_by(SyncRun.started_at.desc(), SyncRun.finished_at.desc())
        .first()
    )
    failures = _extract_failures(last_run)

    empty_message = None
    if len(sorted_rows) == 0:
        if last_run is not None:
            empty_message = "Nothing new was found today."
        elif not connected:
            empty_message = "No external services are connected yet."
        else:
            empty_message = "No sync has run yet today. Run sync now to check connected services."

    return {
        "account_id": account_id,
        "order": order,
        "total_count": len(sorted_rows),
        "kept_pending_count": len(open_kept),
        "kept_pending": open_kept,
        "connected_services": connected,
        "groups": grouped,
        "items": [serialize_queue_item(r) for r in sorted_rows],
        "failures": failures,
        "last_run": serialize_sync_run(last_run) if last_run else None,
        "empty_message": empty_message,
    }


def keep_queue_item(
    db: Session,
    account_id: int,
    item_id: str,
) -> tuple[Optional[SyncQueueItem], Optional[TaskDraft], Optional[str]]:
    """FR-SYN-07 / AC-SYN-04: convert a queued item into a Flow 1 TaskDraft without creating a task."""
    row = (
        db.query(SyncQueueItem)
        .filter(SyncQueueItem.item_id == item_id, SyncQueueItem.account_id == account_id)
        .first()
    )
    if row is None:
        return None, None, "Sync queue item not found."
    if row.state == "dismissed":
        return None, None, "Item was already dismissed."

    # Idempotent if already kept with an active draft
    if row.state == "kept" and row.draft_id:
        existing_draft = (
            db.query(TaskDraft)
            .filter(TaskDraft.id == row.draft_id, TaskDraft.user_id == account_id)
            .first()
        )
        if existing_draft is not None:
            return row, existing_draft, None

    # Use explicit source deadline (or None — never invented!) and deterministic parsers (FR-SYN-07, FR-CAP-05)
    draft = draft_service.create_draft(
        db=db,
        user_id=account_id,
        raw_text=row.raw_text or row.title,
        source_type=(row.sub_source or row.provider)[:50],
        deadline_override=row.deadline_at,
        title_override=row.title,
        external_provider=(row.sub_source or row.provider)[:50],
        external_id=row.external_id,
        external_url=row.external_url,
        llm_client=None,
    )
    row.state = "kept"
    row.draft_id = draft.id
    row.updated_at = _now_naive()
    db.commit()
    db.refresh(row)
    refresh_sync_bubble_notice(db, account_id)
    return row, draft, None


def dismiss_queue_item(
    db: Session,
    account_id: int,
    item_id: str,
    *,
    reason: str,
) -> tuple[Optional[SyncQueueItem], Optional[DismissalRecord], Optional[str]]:
    """FR-SYN-05, 06, 08 / AC-SYN-03, 05: permanently dismiss item locally; NEVER touch source service."""
    norm_reason = (reason or "").strip().lower()
    if norm_reason not in ALLOWED_DISMISSAL_REASONS:
        return None, None, f"Invalid dismissal reason. Must be one of {ALLOWED_DISMISSAL_REASONS}."

    row = (
        db.query(SyncQueueItem)
        .filter(SyncQueueItem.item_id == item_id, SyncQueueItem.account_id == account_id)
        .first()
    )
    if row is None:
        return None, None, "Sync queue item not found."

    now = _now_naive()
    shape = compute_item_shape(row.sub_source, row.interest_tag, row.title)
    rec = (
        db.query(DismissalRecord)
        .filter(
            DismissalRecord.account_id == account_id,
            DismissalRecord.provider == row.provider,
            DismissalRecord.external_id == row.external_id,
        )
        .first()
    )
    if rec is None:
        rec = DismissalRecord(
            account_id=account_id,
            provider=row.provider,
            external_id=row.external_id,
            reason=norm_reason,
            item_shape=shape,
            recorded_at=now,
        )
        db.add(rec)
    else:
        rec.reason = norm_reason
        rec.item_shape = shape
        rec.recorded_at = now

    row.state = "dismissed"
    row.updated_at = now
    db.commit()
    db.refresh(row)
    db.refresh(rec)
    refresh_sync_bubble_notice(db, account_id, now=now)
    return row, rec, None


def serialize_queue_item(row: SyncQueueItem) -> dict[str, Any]:
    return {
        "item_id": row.item_id,
        "account_id": row.account_id,
        "source_id": row.source_id,
        "provider": row.provider,
        "provider_label": PROVIDER_LABELS.get(row.provider, row.provider.title()),
        "sub_source": row.sub_source,
        "external_id": row.external_id,
        "external_url": row.external_url,
        "title": row.title,
        "item_date": row.item_date.isoformat() if row.item_date else None,
        "deadline_at": row.deadline_at.isoformat() if row.deadline_at else None,
        "interest_tag": row.interest_tag,
        "confidence": float(row.confidence),
        "state": row.state,
        "draft_id": row.draft_id,
        "found_at": row.found_at.isoformat() if row.found_at else None,
    }


def serialize_sync_run(run: SyncRun) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "account_id": run.account_id,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "trigger": run.trigger,
        "results": dict(run.results or {}),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }
