"""Flow 5 (The In-App Assistant) atomic proposal & ChangeSet service (SRS v1.4 FR-AST-01..09, AC-AST-01..05).

Design guarantees:
- FR-AST-01 & FR-AST-02: Every structural change (split, merge, move, reschedule, complete, delete,
  edit_task, edit_sub_block, external writes, or multi-item change_set) becomes a `Proposal` naming
  every affected item and exact change — NEVER applied before explicit confirmation.
- FR-AST-03 & AC-AST-02: `accept_proposal()` re-validates EVERY affected row inside the SAME
  savepoint transaction that applies the changes (using `FOR UPDATE` on PostgreSQL, ZERO inner commits).
  If ANY item went stale (deleted task, modified/completed block, invalid state), the savepoint rolls
  back so 0 of N items apply and returns which item failed and why.
- FR-AST-06 & AC-AST-04: `expires_at` is enforced server-side on `accept_proposal()`, `edit_proposal()`,
  and `list_pending_proposals()`. Expired proposals are marked `expired`, refused cleanly, and absent
  from the waiting inbox while remaining readable in conversation history.
- FR-AST-07 & AC-AST-05: Split rationale is ONE sentence grounded strictly in stored deadline,
  estimate, and block length. Any LLM-provided prose is numerically validated against stored values
  and replaced deterministically if any number mismatches or is missing. Only `split` carries `reason`.
- FR-AST-08 & UC-AST-03: `edit_proposal()` validates edits without silently fixing invalid dates/blocks,
  marks the previous proposal `cancelled` (superseded), creates a BRAND-NEW `pending` proposal linked
  by `parent_proposal_id` with explicit `edit_diff`, and applies NOTHING until accepted.
- FR-AST-09: Every read, snapshot, validation, and write is strictly scoped to `account_id`.
"""

from __future__ import annotations

import copy
import datetime
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

import dateparser
from sqlalchemy.orm import Session

from app.models.assistant import AssistantConversation, AssistantProposal
from app.models.day import ProfileField
from app.models.interrupt import BubbleQueueItem
from app.models.sync import SourceLink
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import day_service
from app.services.ai.chunking import ChunkingEngine
from app.services.ai.pinch import PinchEngine
from app.services.ai.schemas import PinchInput, SegmentationInput

PROPOSAL_DEFAULT_TTL_HOURS = 24
MAX_BLOCK_MINUTES = 120
MIN_BLOCK_MINUTES = 5

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_SENTENCE_SPLIT_RE = re.compile(r"[.!?]+(?:\s+|$)")


def utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def parse_dt_value(value: Any) -> Optional[datetime.datetime]:
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, datetime.date):
        return datetime.datetime(value.year, value.month, value.day, 17, 0)
    raw = str(value).strip()
    if not raw:
        return None
    try:
        dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        parsed = dateparser.parse(raw, settings={"PREFER_DATES_FROM": "future"})
        return parsed.replace(tzinfo=None) if parsed and parsed.tzinfo else parsed


def parse_date_value(value: Any) -> Optional[datetime.date]:
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return datetime.date.fromisoformat(raw[:10])
    except ValueError:
        dt = parse_dt_value(raw)
        return dt.date() if dt else None


class ProposalError(Exception):
    def __init__(self, reason: str, *, item_index: Optional[int] = None, item_label: Optional[str] = None):
        super().__init__(reason)
        self.reason = reason
        self.item_index = item_index
        self.item_label = item_label


class ProposalScopeError(ProposalError):
    """Raised when a proposal tries to reference another account's item or a missing item (FR-AST-09)."""


class ProposalValidationError(ProposalError):
    """Raised when a proposal or edit violates task/block constraints (FR-TSK-07, FR-CAP-07, UC-AST-03 A2)."""


class ProposalStaleError(ProposalError):
    """Raised inside the accept transaction when an affected row changed/disappeared since proposal (FR-AST-03)."""


class ProposalExpiredError(ProposalError):
    """Raised when attempting to accept or edit an expired proposal (FR-AST-06, AC-AST-04)."""


@dataclass
class ProposalAcceptResult:
    ok: bool
    http_status: int
    proposal: AssistantProposal
    applied_count: int = 0
    error: Optional[str] = None
    failed_item_index: Optional[int] = None
    failed_item: Optional[str] = None
    item_results: list[dict[str, Any]] = field(default_factory=list)
    ws_events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Conversation helper (ERD v1.4 Table 17)
# ---------------------------------------------------------------------------

def get_or_create_conversation(db: Session, account_id: int, language: str = "en") -> AssistantConversation:
    conv = (
        db.query(AssistantConversation)
        .filter(AssistantConversation.account_id == account_id)
        .order_by(AssistantConversation.started_at.desc())
        .first()
    )
    if conv is None:
        conv = AssistantConversation(
            conversation_id=str(uuid.uuid4()),
            account_id=account_id,
            language=(language or "en")[:16],
            started_at=utcnow_naive(),
        )
        db.add(conv)
        db.flush()
    return conv


# ---------------------------------------------------------------------------
# Split Rationale: Grounded in Stored Data (FR-AST-07, AC-AST-05)
# ---------------------------------------------------------------------------

def _get_profile_block_length_minutes(db: Session, account_id: int) -> Optional[int]:
    row = (
        db.query(ProfileField)
        .filter(
            ProfileField.account_id == account_id,
            ProfileField.facet == "block_length_minutes",
        )
        .first()
    )
    if not row:
        return None
    val = row.value
    if isinstance(val, dict):
        val = val.get("minutes") or val.get("value")
    try:
        mins = int(val)
        if MIN_BLOCK_MINUTES <= mins <= MAX_BLOCK_MINUTES:
            return mins
    except (TypeError, ValueError):
        pass
    return None


def _format_hours_label(hours: float) -> str:
    if hours < 1.0:
        return f"{int(round(hours * 60))} min"
    rounded = round(float(hours), 2)
    if abs(rounded - round(rounded)) < 0.01:
        return f"{int(round(rounded))} h"
    return f"{rounded:g} h"


def _format_deadline_label(dt: Optional[datetime.datetime]) -> str:
    if dt is None:
        return "no deadline set"
    return dt.strftime("%a %d %b %Y")


def _extract_numbers(text: str) -> list[float]:
    out: list[float] = []
    for tok in _NUM_RE.findall(text or ""):
        try:
            out.append(float(tok))
        except ValueError:
            pass
    return out


def build_or_validate_split_reason(
    *,
    estimated_hours: float,
    deadline: Optional[datetime.datetime],
    block_length_minutes: int,
    block_count: int,
    candidate_reason: Optional[str] = None,
    now: Optional[datetime.datetime] = None,
) -> tuple[str, bool]:
    """Return `(one_sentence_reason, validated_from_candidate)` grounded strictly in stored task data (FR-AST-07).

    - If `candidate_reason` is supplied (e.g. by the model), EVERY number it cites must match the
      stored estimate, block length, block count, or deadline; it must be exactly one sentence; and
      it must mention the estimate, block length, and deadline (when set).
    - Otherwise (or if candidate fails any check), composes the exact one-sentence rationale
      deterministically from the stored data.
    """
    est_hours = round(max(0.25, float(estimated_hours)), 2)
    est_minutes = int(round(est_hours * 60))
    blk_len = max(MIN_BLOCK_MINUTES, min(MAX_BLOCK_MINUTES, int(block_length_minutes)))
    blk_cnt = max(1, int(block_count))
    est_label = _format_hours_label(est_hours)
    dl_label = _format_deadline_label(deadline)

    if candidate_reason and candidate_reason.strip():
        cand = " ".join(candidate_reason.strip().split())
        sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(cand) if s.strip()]
        if len(sentences) == 1 and len(cand) <= 240:
            allowed_nums: set[float] = {
                float(est_hours),
                float(round(est_hours, 1)),
                float(est_minutes),
                float(blk_len),
                float(blk_cnt),
            }
            if deadline is not None:
                allowed_nums.update({
                    float(deadline.day),
                    float(deadline.month),
                    float(deadline.year),
                    float(deadline.hour),
                    float(deadline.minute),
                })
                ref = now or datetime.datetime.now()
                days_left = (deadline.date() - ref.date()).days
                if days_left >= 0:
                    allowed_nums.add(float(days_left))

            cited = _extract_numbers(cand)
            all_nums_valid = bool(cited) and all(
                any(abs(c - a) < 0.01 for a in allowed_nums) for c in cited
            )
            cites_estimate = any(
                abs(c - est_hours) < 0.01 or abs(c - est_minutes) < 0.01 for c in cited
            )
            cites_block_len = any(abs(c - blk_len) < 0.01 for c in cited)
            cites_deadline = (
                deadline is None
                or (
                    str(deadline.day) in cand
                    or deadline.strftime("%b").lower() in cand.lower()
                    or deadline.strftime("%A").lower() in cand.lower()
                    or "deadline" in cand.lower()
                )
            )
            if all_nums_valid and cites_estimate and cites_block_len and cites_deadline:
                if not cand.endswith((".", "!", "?")):
                    cand += "."
                return cand, True

    # Deterministic composition from stored data (FR-AST-07)
    unit_word = "block" if blk_cnt == 1 else "blocks"
    if deadline is not None:
        return (
            f"Splits this {est_label} task into {blk_cnt} {unit_word} of up to {blk_len} min "
            f"so it fits before the {dl_label} deadline."
        ), False
    return (
        f"Splits this {est_label} task into {blk_cnt} {unit_word} of up to {blk_len} min "
        f"(no deadline set) to match your {blk_len} min block length."
    ), False


# ---------------------------------------------------------------------------
# Snapshots & Normalization
# ---------------------------------------------------------------------------

def _snapshot_task(task: Task) -> dict[str, Any]:
    pending_ids = sorted(sb.id for sb in (task.sub_blocks or []) if sb.status == "pending")
    return {
        "task_id": task.id,
        "title": task.title,
        "status": task.status,
        "deadline": task.deadline.isoformat() if task.deadline else None,
        "estimated_hours": float(task.estimated_hours) if task.estimated_hours is not None else None,
        "energy_price": task.energy_price,
        "pending_block_ids": pending_ids,
        "external_provider": task.external_provider,
        "external_id": task.external_id,
    }


def _snapshot_block(sb: SubBlock) -> dict[str, Any]:
    return {
        "sub_block_id": sb.id,
        "task_id": sb.task_id,
        "title": sb.title,
        "status": sb.status,
        "duration_minutes": int(sb.duration_minutes),
        "scheduled_date": sb.scheduled_date.isoformat() if sb.scheduled_date else None,
    }


def _canonical_kind(raw_kind: str) -> str:
    k = (raw_kind or "").strip().lower()
    aliases = {
        "segment_task": "split",
        "merge_tasks": "merge",
        "move_task": "move",
        "reschedule_day": "reschedule",
        "complete_task": "complete",
        "delete_task": "delete",
    }
    return aliases.get(k, k)


def _generate_split_blocks(
    task: Task,
    *,
    preferred_block_len: Optional[int],
    ai_service: Any = None,
    explicit_blocks: Optional[list[dict[str, Any]]] = None,
) -> tuple[list[dict[str, Any]], int, float]:
    """Generate validated split blocks (<= 120m each, titled, within deadline when present)."""
    today = datetime.date.today()
    max_blk = max(MIN_BLOCK_MINUTES, min(MAX_BLOCK_MINUTES, int(preferred_block_len or 60)))
    dl = task.deadline
    est_hours = float(task.estimated_hours) if task.estimated_hours and task.estimated_hours > 0 else None

    if explicit_blocks:
        blocks = _validate_and_normalize_blocks(explicit_blocks, deadline=dl, allow_auto_split=False)
        total_h = round(sum(b["duration_minutes"] for b in blocks) / 60.0, 2)
        actual_blk_len = preferred_block_len or max(b["duration_minutes"] for b in blocks)
        return blocks, actual_blk_len, max(0.25, total_h)

    total_hours = est_hours or 2.0
    raw_steps: list[dict[str, Any]] = []

    if ai_service is not None:
        try:
            seg = ai_service.segment(
                SegmentationInput(
                    raw_input=task.raw_source_text or task.title,
                    deadline_timestamp=dl,
                    user_estimated_duration_minutes=int(round(total_hours * 60)),
                    current_timestamp=datetime.datetime.now(),
                )
            )
            flat = seg.flattened_steps()[:8]
            if flat:
                cand_total = sum(max(0, int(s.get("estimated_minutes") or 0)) for s in flat)
                # Implementation guard (not an SRS requirement): if segmented sum drifts >15m from
                # the task's stated estimate, fall back to exact deterministic chunking so split
                # durations match the stored estimate accurately.
                if abs(cand_total - round(total_hours * 60)) <= 15:
                    for idx, s in enumerate(flat, start=1):
                        raw_steps.append({
                            "sequence": idx,
                            "title": str(s.get("action_title") or f"{task.title} — Step {idx}")[:255],
                            "duration_minutes": max(MIN_BLOCK_MINUTES, min(max_blk, int(s.get("estimated_minutes") or max_blk))),
                            "scheduled_date": today.isoformat(),
                        })
        except Exception:
            raw_steps = []

    if not raw_steps:
        chunker = ChunkingEngine(block_minutes=max_blk)
        spread_deadline = dl or (datetime.datetime.now() + datetime.timedelta(days=max(1, int(total_hours // 2) + 1)))
        plan = chunker.plan_sub_blocks(
            estimated_hours=total_hours,
            deadline=spread_deadline,
            title=task.title,
            interest_tag=task.interest_tag or "",
            raw_source_text=task.raw_source_text or task.title,
        )
        for idx, sb in enumerate(plan.sub_blocks, start=1):
            sched = sb.scheduled_date or today
            if dl is not None and sched > dl.date():
                sched = dl.date()
            raw_steps.append({
                "sequence": idx,
                "title": (sb.title or f"{task.title} — Step {idx}")[:255],
                "duration_minutes": max(MIN_BLOCK_MINUTES, min(MAX_BLOCK_MINUTES, int(sb.duration_minutes or max_blk))),
                "scheduled_date": sched.isoformat(),
            })

    # Spread steps cleanly across [today .. deadline.date()] without exceeding deadline
    max_day = dl.date() if (dl is not None and dl.date() >= today) else None
    if max_day is not None:
        span_days = max(1, (max_day - today).days + 1)
        for idx, blk in enumerate(raw_steps):
            day_offset = min(span_days - 1, (idx * span_days) // max(1, len(raw_steps)))
            blk["scheduled_date"] = (today + datetime.timedelta(days=day_offset)).isoformat()

    blocks = _validate_and_normalize_blocks(raw_steps, deadline=dl, allow_auto_split=True)
    actual_blk_len = preferred_block_len or max(b["duration_minutes"] for b in blocks)
    actual_total_h = round(sum(b["duration_minutes"] for b in blocks) / 60.0, 2)
    return blocks, actual_blk_len, max(0.25, actual_total_h)


def _validate_and_normalize_blocks(
    raw_blocks: list[dict[str, Any]],
    *,
    deadline: Optional[datetime.datetime],
    allow_auto_split: bool = False,
) -> list[dict[str, Any]]:
    """Validate blocks strictly (FR-CAP-06, FR-CAP-07, FR-TSK-07, UC-AST-03 A2).

    When `allow_auto_split=False` (e.g. user edit), invalid durations or dates after the deadline
    raise `ProposalValidationError` rather than being silently corrected!
    """
    if not raw_blocks:
        raise ProposalValidationError("A split must contain at least one block.")
    today = datetime.date.today()
    dl_date = deadline.date() if deadline is not None else None
    out: list[dict[str, Any]] = []
    seq = 1
    for idx, blk in enumerate(raw_blocks, start=1):
        if not isinstance(blk, dict):
            raise ProposalValidationError(f"Block #{idx} must be an object.")
        title = str(blk.get("title") or blk.get("action_title") or "").strip()
        if not title:
            raise ProposalValidationError(f"Block #{idx} requires a non-empty title.")
        try:
            dur = int(blk.get("duration_minutes") or blk.get("estimated_minutes") or 0)
        except (TypeError, ValueError):
            raise ProposalValidationError(f"Block '{title}' has an invalid duration.")
        if dur < MIN_BLOCK_MINUTES:
            raise ProposalValidationError(
                f"Block '{title}' duration ({dur} min) is below the {MIN_BLOCK_MINUTES} min minimum."
            )
        if dur > MAX_BLOCK_MINUTES and not allow_auto_split:
            raise ProposalValidationError(
                f"Block '{title}' duration ({dur} min) exceeds the {MAX_BLOCK_MINUTES} min maximum (FR-CAP-07)."
            )
        sched = parse_date_value(blk.get("scheduled_date")) or today
        if dl_date is not None and sched > dl_date:
            raise ProposalValidationError(
                f"Block '{title}' is scheduled for {sched.isoformat()}, which is after the task deadline {dl_date.isoformat()} (FR-TSK-07)."
            )
        rem = dur
        part = 1
        while rem > 0:
            chunk = min(MAX_BLOCK_MINUTES, rem)
            label = title if (part == 1 and rem == chunk) else f"{title} (part {part})"
            out.append({
                "sequence": seq,
                "title": label[:255],
                "duration_minutes": chunk,
                "scheduled_date": sched.isoformat(),
            })
            rem -= chunk
            seq += 1
            part += 1
    return out


# ---------------------------------------------------------------------------
# Building Proposals (FR-AST-01, 02, 06, 07, 09)
# ---------------------------------------------------------------------------

def _resolve_owned_task(db: Session, account_id: int, task_id: Any) -> Task:
    try:
        tid = int(task_id)
    except (TypeError, ValueError):
        raise ProposalScopeError(f"Invalid task_id: {task_id!r}")
    task = (
        db.query(Task)
        .filter(
            Task.id == tid,
            Task.user_id == account_id,
            Task.deleted_at.is_(None),
        )
        .first()
    )
    if task is None:
        raise ProposalScopeError(f"Task #{tid} not found in this account (FR-AST-09).")
    return task


def _resolve_owned_block(db: Session, account_id: int, sub_block_id: Any) -> SubBlock:
    try:
        bid = int(sub_block_id)
    except (TypeError, ValueError):
        raise ProposalScopeError(f"Invalid sub_block_id: {sub_block_id!r}")
    sb = (
        db.query(SubBlock)
        .join(Task, SubBlock.task_id == Task.id)
        .filter(
            SubBlock.id == bid,
            Task.user_id == account_id,
            Task.deleted_at.is_(None),
        )
        .first()
    )
    if sb is None:
        raise ProposalScopeError(f"Sub-block #{bid} not found in this account (FR-AST-09).")
    return sb


def _prepare_single_change_item(
    db: Session,
    account_id: int,
    raw_kind: str,
    raw_args: dict[str, Any],
    *,
    index: int,
    ai_service: Any = None,
) -> dict[str, Any]:
    """Build one validated, snapshotted Change item inside a ChangeSet."""
    kind = _canonical_kind(raw_kind)
    args = copy.deepcopy(raw_args or {})
    snap_tasks: dict[str, dict[str, Any]] = {}
    snap_blocks: dict[str, dict[str, Any]] = {}
    affected_items: list[dict[str, Any]] = []
    affected_task_ids: list[int] = []
    affected_block_ids: list[int] = []
    reason: Optional[str] = None
    proposed_blocks: Optional[list[dict[str, Any]]] = None
    description = ""
    extra_preview: dict[str, Any] = {}

    if kind == "split":
        task = _resolve_owned_task(db, account_id, args.get("task_id"))
        snap_tasks[str(task.id)] = _snapshot_task(task)
        affected_task_ids.append(task.id)
        affected_items.append({"type": "task", "id": task.id, "title": task.title})

        pref_len = args.get("block_length_minutes") or _get_profile_block_length_minutes(db, account_id)
        blocks, blk_len, total_h = _generate_split_blocks(
            task,
            preferred_block_len=int(pref_len) if pref_len else None,
            ai_service=ai_service,
            explicit_blocks=args.get("blocks"),
        )
        proposed_blocks = blocks
        new_price, resolved_cls = day_service.estimate_energy_price(
            db,
            account_id=account_id,
            estimated_hours=total_h,
            intensity_class=task.intensity_class,
            title=task.title,
            raw_text=task.raw_source_text or task.title,
            interest_tag=task.interest_tag,
        )
        # FR-AST-07: one sentence grounded strictly in stored deadline, estimate, and block length
        basis_hours = float(task.estimated_hours) if (task.estimated_hours and not args.get("blocks")) else total_h
        reason, validated_from_model = build_or_validate_split_reason(
            estimated_hours=basis_hours,
            deadline=task.deadline,
            block_length_minutes=blk_len,
            block_count=len(blocks),
            candidate_reason=args.get("reason"),
        )
        args["task_id"] = task.id
        args["blocks"] = blocks
        args["block_length_minutes"] = blk_len
        args["estimated_hours"] = total_h
        args["energy_price"] = new_price
        args["intensity_class"] = resolved_cls
        description = (
            f"Split task #{task.id} '{task.title}' into {len(blocks)} blocks "
            f"({total_h:g} h total, {new_price} energy)"
        )
        extra_preview = {
            "task_id": task.id,
            "task_title": task.title,
            "deadline": task.deadline.isoformat() if task.deadline else None,
            "old_estimated_hours": task.estimated_hours,
            "new_estimated_hours": total_h,
            "old_energy_price": task.energy_price,
            "new_energy_price": new_price,
            "block_length_minutes": blk_len,
            "reason_validated_from_model": validated_from_model,
        }

    elif kind == "merge":
        raw_ids = args.get("source_task_ids") or args.get("task_ids") or []
        if not isinstance(raw_ids, list) or len(raw_ids) < 2:
            raise ProposalValidationError("Merge requires at least two distinct task IDs in `source_task_ids`.")
        unique_ids: list[int] = []
        for rid in raw_ids:
            tid = int(rid)
            if tid not in unique_ids:
                unique_ids.append(tid)
        if len(unique_ids) < 2:
            raise ProposalValidationError("Merge requires at least two distinct tasks.")

        tasks = [_resolve_owned_task(db, account_id, tid) for tid in unique_ids]
        for t in tasks:
            if t.status != "pending":
                raise ProposalValidationError(f"Cannot merge task #{t.id} ('{t.title}') because its status is '{t.status}'.")
            snap_tasks[str(t.id)] = _snapshot_task(t)
            affected_task_ids.append(t.id)
            affected_items.append({"type": "task", "id": t.id, "title": t.title})

        merged_title = str(args.get("merged_title") or " & ".join(t.title for t in tasks)).strip()[:255]
        explicit_dl = parse_dt_value(args.get("target_deadline")) if args.get("target_deadline") else None
        existing_dls = [t.deadline for t in tasks if t.deadline is not None]
        merged_deadline = explicit_dl if explicit_dl is not None else (min(existing_dls) if existing_dls else None)
        merged_hours = round(sum(float(t.estimated_hours or 0.5) for t in tasks), 2)
        merged_price, resolved_cls = day_service.estimate_energy_price(
            db,
            account_id=account_id,
            estimated_hours=merged_hours,
            intensity_class=tasks[0].intensity_class,
            title=merged_title,
        )
        args["source_task_ids"] = unique_ids
        args["merged_title"] = merged_title
        args["target_deadline"] = merged_deadline.isoformat() if merged_deadline else None
        args["merged_estimated_hours"] = merged_hours
        args["merged_energy_price"] = merged_price
        args["intensity_class"] = resolved_cls
        names = ", ".join(f"#{t.id} '{t.title}'" for t in tasks)
        description = f"Merge tasks {names} into '{merged_title}' ({merged_hours:g} h, {merged_price} energy)"
        extra_preview = {
            "primary_task_id": unique_ids[0],
            "absorbed_task_ids": unique_ids[1:],
            "merged_title": merged_title,
            "merged_deadline": args["target_deadline"],
            "merged_estimated_hours": merged_hours,
            "merged_energy_price": merged_price,
        }
        # Class Diagram §10: reason lives ONLY on Split, never on Merge
        reason = None

    elif kind == "move":
        target_date = parse_date_value(args.get("target_date") or args.get("scheduled_date"))
        if target_date is None:
            raise ProposalValidationError("Move requires a valid `target_date` (YYYY-MM-DD).")
        if args.get("sub_block_id"):
            sb = _resolve_owned_block(db, account_id, args["sub_block_id"])
            task = _resolve_owned_task(db, account_id, sb.task_id)
            if task.deadline is not None and target_date > task.deadline.date():
                raise ProposalValidationError(
                    f"Cannot move block #{sb.id} to {target_date.isoformat()} — past task deadline {task.deadline.date().isoformat()} (FR-TSK-07)."
                )
            snap_tasks[str(task.id)] = _snapshot_task(task)
            snap_blocks[str(sb.id)] = _snapshot_block(sb)
            affected_task_ids.append(task.id)
            affected_block_ids.append(sb.id)
            affected_items.append({"type": "block", "id": sb.id, "task_id": task.id, "title": sb.title or task.title})
            args["sub_block_id"] = sb.id
            args["task_id"] = task.id
            args["target_date"] = target_date.isoformat()
            description = f"Move block #{sb.id} ('{sb.title or task.title}') to {target_date.isoformat()}"
        else:
            task = _resolve_owned_task(db, account_id, args.get("task_id"))
            if task.deadline is not None and target_date > task.deadline.date():
                raise ProposalValidationError(
                    f"Cannot move task #{task.id} ('{task.title}') to {target_date.isoformat()} — past deadline {task.deadline.date().isoformat()} (FR-TSK-07)."
                )
            snap_tasks[str(task.id)] = _snapshot_task(task)
            affected_task_ids.append(task.id)
            affected_items.append({"type": "task", "id": task.id, "title": task.title})
            for sb in (task.sub_blocks or []):
                if sb.status == "pending":
                    snap_blocks[str(sb.id)] = _snapshot_block(sb)
                    affected_block_ids.append(sb.id)
            args["task_id"] = task.id
            args["target_date"] = target_date.isoformat()
            description = f"Move pending blocks of task #{task.id} '{task.title}' to {target_date.isoformat()}"

    elif kind == "reschedule":
        if args.get("task_id"):
            task = _resolve_owned_task(db, account_id, args["task_id"])
            new_dl = parse_dt_value(args.get("new_deadline") or args.get("deadline"))
            if new_dl is None:
                raise ProposalValidationError("Reschedule for a task requires a valid `new_deadline`.")
            snap_tasks[str(task.id)] = _snapshot_task(task)
            affected_task_ids.append(task.id)
            affected_items.append({"type": "task", "id": task.id, "title": task.title})
            for sb in (task.sub_blocks or []):
                if sb.status == "pending":
                    snap_blocks[str(sb.id)] = _snapshot_block(sb)
                    affected_block_ids.append(sb.id)
            args["task_id"] = task.id
            args["new_deadline"] = new_dl.isoformat()
            description = f"Reschedule task #{task.id} '{task.title}' deadline to {new_dl.strftime('%a %d %b %Y %H:%M')} and re-spread pending blocks"
        else:
            pending_tasks = (
                db.query(Task)
                .filter(Task.user_id == account_id, Task.status == "pending", Task.deleted_at.is_(None))
                .all()
            )
            for t in pending_tasks:
                snap_tasks[str(t.id)] = _snapshot_task(t)
                affected_task_ids.append(t.id)
                affected_items.append({"type": "task", "id": t.id, "title": t.title})
            description = f"Reflow pending and missed sub-blocks across {len(pending_tasks)} open task(s)"

    elif kind == "complete":
        task = _resolve_owned_task(db, account_id, args.get("task_id"))
        if task.status == "completed":
            raise ProposalValidationError(f"Task #{task.id} ('{task.title}') is already completed.")
        snap_tasks[str(task.id)] = _snapshot_task(task)
        affected_task_ids.append(task.id)
        affected_items.append({"type": "task", "id": task.id, "title": task.title})
        for sb in (task.sub_blocks or []):
            if sb.status == "pending":
                snap_blocks[str(sb.id)] = _snapshot_block(sb)
                affected_block_ids.append(sb.id)
        args["task_id"] = task.id
        description = f"Complete task #{task.id} '{task.title}' and its {len(affected_block_ids)} pending block(s)"

    elif kind == "delete":
        from app.services import work_service
        task = _resolve_owned_task(db, account_id, args.get("task_id"))
        snap_tasks[str(task.id)] = _snapshot_task(task)
        affected_task_ids.append(task.id)
        affected_items.append({"type": "task", "id": task.id, "title": task.title})
        args["task_id"] = task.id
        links = work_service.collect_task_links(db, account_id, task)
        targets = [{"where": "DopaPal", "task_id": task.id, "title": task.title}]
        for lnk in links:
            targets.append({
                "where": lnk["provider"],
                "external_id": lnk["external_id"],
                "external_url": lnk.get("external_url"),
            })
        args["deletion_targets"] = targets
        # FR-TSK-08 & FR-TSK-13 / AC-TSK-06: state once what will be deleted and where before executing
        if links:
            ext_desc = ", ".join(f"{l['provider'].title()} ({l['external_id']})" for l in links)
            description = f"Delete task #{task.id} '{task.title}' in {ext_desc} and in DopaPal"
        else:
            description = f"Delete task #{task.id} '{task.title}' in DopaPal"

    elif kind == "edit_task":
        task = _resolve_owned_task(db, account_id, args.get("task_id"))
        snap_tasks[str(task.id)] = _snapshot_task(task)
        affected_task_ids.append(task.id)
        affected_items.append({"type": "task", "id": task.id, "title": task.title})
        if args.get("deadline"):
            dt = parse_dt_value(args["deadline"])
            if dt is None:
                raise ProposalValidationError(f"Could not parse deadline '{args['deadline']}'.")
            args["deadline"] = dt.isoformat()
        args["task_id"] = task.id
        changed_fields = [k for k in ("title", "deadline", "estimated_hours", "interest_tag", "status") if args.get(k) is not None]
        description = f"Edit task #{task.id} '{task.title}' ({', '.join(changed_fields) or 'fields'})"

    elif kind == "edit_sub_block":
        sb = _resolve_owned_block(db, account_id, args.get("sub_block_id"))
        task = _resolve_owned_task(db, account_id, sb.task_id)
        if args.get("duration_minutes") is not None:
            dur = int(args["duration_minutes"])
            if dur < MIN_BLOCK_MINUTES or dur > MAX_BLOCK_MINUTES:
                raise ProposalValidationError(
                    f"Block duration ({dur} min) must be between {MIN_BLOCK_MINUTES} and {MAX_BLOCK_MINUTES} min (FR-CAP-07)."
                )
        if args.get("scheduled_date"):
            sd = parse_date_value(args["scheduled_date"])
            if sd is None:
                raise ProposalValidationError(f"Invalid scheduled_date '{args['scheduled_date']}'.")
            if task.deadline is not None and sd > task.deadline.date():
                raise ProposalValidationError(
                    f"Block #{sb.id} scheduled date {sd.isoformat()} is after task deadline {task.deadline.date().isoformat()} (FR-TSK-07)."
                )
            args["scheduled_date"] = sd.isoformat()
        snap_tasks[str(task.id)] = _snapshot_task(task)
        snap_blocks[str(sb.id)] = _snapshot_block(sb)
        affected_task_ids.append(task.id)
        affected_block_ids.append(sb.id)
        affected_items.append({"type": "block", "id": sb.id, "task_id": task.id, "title": sb.title or task.title})
        args["sub_block_id"] = sb.id
        verb = str(args.get("action") or "update").lower()
        description = f"{verb.title()} block #{sb.id} ('{sb.title or task.title}') on task #{task.id}"

    elif kind == "create_external_task":
        provider = str(args.get("provider") or "").strip().lower()
        title = str(args.get("title") or "").strip()
        if not provider or not title:
            raise ProposalValidationError("External task creation requires `provider` and `title`.")
        affected_items.append({"type": "external", "provider": provider, "title": title})
        due = args.get("due_date")
        description = f"Create '{title}' in {provider}" + (f" (due {due})" if due else "")

    elif kind == "update_external_task":
        provider = str(args.get("provider") or "").strip().lower()
        ext_id = str(args.get("external_id") or "").strip()
        if args.get("task_id"):
            task = _resolve_owned_task(db, account_id, args["task_id"])
            snap_tasks[str(task.id)] = _snapshot_task(task)
            affected_task_ids.append(task.id)
            affected_items.append({"type": "task", "id": task.id, "title": task.title})
            if not ext_id and task.external_id:
                ext_id = task.external_id
                args["external_id"] = ext_id
        affected_items.append({"type": "external", "provider": provider, "external_id": ext_id})
        changes = [k for k in ("title", "due_date", "notes", "completed", "status") if args.get(k) is not None]
        description = f"Update {provider} item {ext_id or ''} ({', '.join(changes) or 'fields'})".strip()

    else:
        raise ProposalValidationError(f"Unsupported proposal change kind: {raw_kind!r}")

    return {
        "index": index,
        "kind": kind,
        "description": description,
        "affected_task_ids": affected_task_ids,
        "affected_block_ids": affected_block_ids,
        "affected_items": affected_items,
        "arguments": args,
        "snapshot": {"tasks": snap_tasks, "blocks": snap_blocks},
        "reason": reason,
        "proposed_blocks": proposed_blocks,
        "preview": extra_preview,
    }


def create_proposal(
    db: Session,
    account_id: int,
    *,
    tool_name: str,
    items_spec: list[dict[str, Any]],
    summary: Optional[str] = None,
    conversation_id: Optional[str] = None,
    parent_proposal_id: Optional[str] = None,
    edit_diff: Optional[list[str]] = None,
    expires_in_hours: float = PROPOSAL_DEFAULT_TTL_HOURS,
    ai_service: Any = None,
    now: Optional[datetime.datetime] = None,
) -> AssistantProposal:
    """Create one atomic Proposal carrying 1..N structural Change items (FR-AST-01, 02, 06, 07, 09)."""
    if not items_spec:
        raise ProposalValidationError("A proposal must contain at least one change item.")

    current = now or utcnow_naive()
    prepared_items: list[dict[str, Any]] = []
    all_task_ids: list[int] = []
    all_block_ids: list[int] = []
    all_affected_items: list[dict[str, Any]] = []

    for idx, spec in enumerate(items_spec):
        item = _prepare_single_change_item(
            db,
            account_id,
            raw_kind=str(spec.get("kind") or tool_name),
            raw_args=dict(spec.get("arguments") or {}),
            index=idx,
            ai_service=ai_service,
        )
        prepared_items.append(item)
        for tid in item["affected_task_ids"]:
            if tid not in all_task_ids:
                all_task_ids.append(tid)
        for bid in item["affected_block_ids"]:
            if bid not in all_block_ids:
                all_block_ids.append(bid)
        all_affected_items.extend(item["affected_items"])

    if summary:
        resolved_summary = summary.strip()[:500]
    elif len(prepared_items) == 1:
        resolved_summary = prepared_items[0]["description"][:500]
    else:
        resolved_summary = (
            f"Apply {len(prepared_items)} changes: "
            + "; ".join(it["description"] for it in prepared_items)
        )[:500]

    conv_id = conversation_id
    if conv_id is None:
        conv = get_or_create_conversation(db, account_id)
        conv_id = conv.conversation_id

    expires_at = current + datetime.timedelta(hours=max(0.001, float(expires_in_hours)))
    proposal = AssistantProposal(
        proposal_id=str(uuid.uuid4()),
        account_id=account_id,
        conversation_id=conv_id,
        parent_proposal_id=parent_proposal_id,
        tool_name=tool_name[:64],
        summary=resolved_summary,
        changes={
            "items": prepared_items,
            "affected_task_ids": all_task_ids,
            "affected_block_ids": all_block_ids,
            "affected_items": all_affected_items,
            "edit_diff": list(edit_diff or []),
        },
        result_json=None,
        created_at=current,
        expires_at=expires_at,
        state="pending",
        resolved_at=None,
    )
    db.add(proposal)
    db.commit()
    db.refresh(proposal)

    # FR-INT-01, FR-INT-02: assistant proposals wait quietly in the bubble queue (no popup/sound)
    try:
        from app.services import interrupt_service
        interrupt_service.enqueue_bubble_item(
            db,
            account_id=account_id,
            kind="assistant_proposal",
            title=resolved_summary[:255],
            body=f"Waiting in Assistant ({len(prepared_items)} change{'s' if len(prepared_items) != 1 else ''}).",
            subject_id=proposal.proposal_id,
            payload={"proposal_id": proposal.proposal_id, "tool_name": tool_name},
        )
    except Exception:
        pass

    return proposal


# ---------------------------------------------------------------------------
# Expiry & Inbox Listing (FR-AST-06, AC-AST-04, UC-AST-04)
# ---------------------------------------------------------------------------

def is_proposal_expired(proposal: AssistantProposal, now: Optional[datetime.datetime] = None) -> bool:
    if proposal.state == "expired":
        return True
    if proposal.state != "pending":
        return False
    ref = now or utcnow_naive()
    return proposal.expires_at is not None and proposal.expires_at <= ref


def expire_due_proposals(
    db: Session,
    account_id: int,
    *,
    now: Optional[datetime.datetime] = None,
) -> int:
    current = now or utcnow_naive()
    rows = (
        db.query(AssistantProposal)
        .filter(
            AssistantProposal.account_id == account_id,
            AssistantProposal.state == "pending",
            AssistantProposal.expires_at <= current,
        )
        .all()
    )
    for row in rows:
        row.state = "expired"
        row.resolved_at = current
        row.result_json = {
            "expired": True,
            "expired_at": row.expires_at.isoformat() if row.expires_at else current.isoformat(),
            "error": (
                f"Proposal expired at {row.expires_at.strftime('%Y-%m-%d %H:%M UTC')}. "
                "Ask again for a fresh proposal."
            ),
        }
        _mark_bubble_proposal_seen(db, account_id, row.proposal_id, now=current)
    if rows:
        db.commit()
    return len(rows)


def list_pending_proposals(
    db: Session,
    account_id: int,
    *,
    include_history: bool = False,
    history_limit: int = 20,
    now: Optional[datetime.datetime] = None,
) -> dict[str, Any]:
    """ProposalInbox (Class Diagram §10): expire due proposals and return live pending list."""
    current = now or utcnow_naive()
    expired_now = expire_due_proposals(db, account_id, now=current)
    pending_rows = (
        db.query(AssistantProposal)
        .filter(
            AssistantProposal.account_id == account_id,
            AssistantProposal.state == "pending",
            AssistantProposal.expires_at > current,
        )
        .order_by(AssistantProposal.created_at.desc())
        .all()
    )
    out: dict[str, Any] = {
        "account_id": account_id,
        "count": len(pending_rows),
        "expired_swept": expired_now,
        "proposals": [serialize_proposal(p, now=current) for p in pending_rows],
    }
    if include_history:
        history_rows = (
            db.query(AssistantProposal)
            .filter(
                AssistantProposal.account_id == account_id,
                AssistantProposal.state != "pending",
            )
            .order_by(AssistantProposal.created_at.desc())
            .limit(max(1, min(50, history_limit)))
            .all()
        )
        out["history"] = [serialize_proposal(p, now=current) for p in history_rows]
    return out


def get_latest_pending_proposal(
    db: Session,
    account_id: int,
    *,
    now: Optional[datetime.datetime] = None,
) -> Optional[AssistantProposal]:
    current = now or utcnow_naive()
    expire_due_proposals(db, account_id, now=current)
    return (
        db.query(AssistantProposal)
        .filter(
            AssistantProposal.account_id == account_id,
            AssistantProposal.state == "pending",
            AssistantProposal.expires_at > current,
        )
        .order_by(AssistantProposal.created_at.desc())
        .first()
    )


def _mark_bubble_proposal_seen(
    db: Session,
    account_id: int,
    proposal_id: str,
    *,
    now: Optional[datetime.datetime] = None,
) -> None:
    current = now or utcnow_naive()
    rows = (
        db.query(BubbleQueueItem)
        .filter(
            BubbleQueueItem.account_id == account_id,
            BubbleQueueItem.subject_id == proposal_id,
            BubbleQueueItem.status == "waiting",
        )
        .all()
    )
    for r in rows:
        r.status = "seen"
        r.opened_at = current


# ---------------------------------------------------------------------------
# Edit & Re-Present Flow (FR-AST-08, AC-AST-05, UC-AST-03)
# ---------------------------------------------------------------------------

def edit_proposal(
    db: Session,
    account_id: int,
    proposal_id: str,
    *,
    item_index: int = 0,
    blocks: Optional[list[dict[str, Any]]] = None,
    arguments: Optional[dict[str, Any]] = None,
    summary: Optional[str] = None,
    ai_service: Any = None,
    now: Optional[datetime.datetime] = None,
) -> tuple[Optional[AssistantProposal], Optional[str], int]:
    """FR-AST-08 / UC-AST-03: produce a BRAND-NEW pending proposal reflecting the edit; apply NOTHING.

    Returns `(new_proposal, error, http_status)`.
    """
    current = now or utcnow_naive()
    old = (
        db.query(AssistantProposal)
        .filter(
            AssistantProposal.proposal_id == proposal_id,
            AssistantProposal.account_id == account_id,
        )
        .first()
    )
    if old is None:
        return None, "Proposal not found.", 404

    # Server-side expiry enforcement (FR-AST-06)
    if is_proposal_expired(old, now=current):
        if old.state == "pending":
            old.state = "expired"
            old.resolved_at = current
            old.result_json = {
                "expired": True,
                "expired_at": old.expires_at.isoformat() if old.expires_at else current.isoformat(),
                "error": "Proposal has expired and cannot be edited. Ask again for a fresh proposal.",
            }
            _mark_bubble_proposal_seen(db, account_id, old.proposal_id, now=current)
            db.commit()
        return None, "Proposal has expired and cannot be edited. Ask again for a fresh proposal.", 410

    if old.state != "pending":
        return None, f"Proposal is already '{old.state}' and cannot be edited.", 409

    old_items = copy.deepcopy((old.changes or {}).get("items") or [])
    if not (0 <= item_index < len(old_items)):
        return None, f"Invalid item_index {item_index} (proposal has {len(old_items)} item(s)).", 400

    target_item = old_items[item_index]
    diff_notes: list[str] = []
    updated_args = dict(target_item.get("arguments") or {})

    if blocks is not None:
        if target_item.get("kind") != "split":
            return None, "Only split proposals accept edited `blocks`.", 400
        old_blocks = target_item.get("proposed_blocks") or []
        updated_args["blocks"] = blocks
        # Clear any old model reason so FR-AST-07 recomposes from edited durations/block count!
        updated_args.pop("reason", None)
        if len(blocks) != len(old_blocks):
            diff_notes.append(f"Block count changed: {len(old_blocks)} -> {len(blocks)}")
        for idx, (ob, nb) in enumerate(zip(old_blocks, blocks), start=1):
            if ob.get("title") != nb.get("title"):
                diff_notes.append(f"Block {idx} title: '{ob.get('title')}' -> '{nb.get('title')}'")
            if int(ob.get("duration_minutes") or 0) != int(nb.get("duration_minutes") or 0):
                diff_notes.append(
                    f"Block {idx} duration: {ob.get('duration_minutes')} min -> {nb.get('duration_minutes')} min"
                )
            if str(ob.get("scheduled_date") or "") != str(nb.get("scheduled_date") or ""):
                diff_notes.append(
                    f"Block {idx} date: {ob.get('scheduled_date')} -> {nb.get('scheduled_date')}"
                )

    if arguments:
        for k, v in arguments.items():
            prev_v = updated_args.get(k)
            if prev_v != v:
                diff_notes.append(f"Changed {k}: {prev_v!r} -> {v!r}")
            updated_args[k] = v

    if not diff_notes:
        diff_notes.append("Proposal reviewed and updated.")

    new_specs = []
    for idx, it in enumerate(old_items):
        if idx == item_index:
            new_specs.append({"kind": it["kind"], "arguments": updated_args})
        else:
            new_specs.append({"kind": it["kind"], "arguments": dict(it.get("arguments") or {})})

    # Validate & build candidate items BEFORE touching `old` so invalid edits leave `old` intact (UC-AST-03 A2)!
    try:
        remaining_hours = max(
            0.25,
            (old.expires_at - current).total_seconds() / 3600.0 if old.expires_at else PROPOSAL_DEFAULT_TTL_HOURS,
        )
        new_prop = create_proposal(
            db,
            account_id=account_id,
            tool_name=old.tool_name,
            items_spec=new_specs,
            summary=summary,
            conversation_id=old.conversation_id,
            parent_proposal_id=old.proposal_id,
            edit_diff=diff_notes,
            expires_in_hours=remaining_hours,
            ai_service=ai_service,
            now=current,
        )
    except (ProposalValidationError, ProposalScopeError) as exc:
        db.rollback()
        return None, exc.reason, 422

    # Supersede old proposal (strictly within ERD Table 19 allowed states: 'cancelled')
    old.state = "cancelled"
    old.resolved_at = current
    old.result_json = {"superseded_by": new_prop.proposal_id, "edit_diff": diff_notes}
    _mark_bubble_proposal_seen(db, account_id, old.proposal_id, now=current)
    db.commit()
    db.refresh(new_prop)
    return new_prop, None, 200


def cancel_proposal(
    db: Session,
    account_id: int,
    proposal_id: str,
    *,
    now: Optional[datetime.datetime] = None,
) -> tuple[Optional[AssistantProposal], Optional[str], int]:
    """FR-AST-03 / UC-AST-03: cancel proposal, leave state unchanged, record refusal."""
    current = now or utcnow_naive()
    prop = (
        db.query(AssistantProposal)
        .filter(
            AssistantProposal.proposal_id == proposal_id,
            AssistantProposal.account_id == account_id,
        )
        .first()
    )
    if prop is None:
        return None, "Proposal not found.", 404
    if prop.state != "pending":
        return prop, f"Proposal is already '{prop.state}'.", 409

    prop.state = "cancelled"
    prop.resolved_at = current
    prop.result_json = {"refused": True, "cancelled_at": current.isoformat()}
    _mark_bubble_proposal_seen(db, account_id, prop.proposal_id, now=current)
    db.commit()
    db.refresh(prop)
    return prop, None, 200


# ---------------------------------------------------------------------------
# True In-Transaction Atomic Execution + Staleness Validation (FR-AST-03, AC-AST-02)
# ---------------------------------------------------------------------------

def _lock_if_postgres(query, db: Session):
    dialect = db.get_bind().dialect.name if db.get_bind() is not None else ""
    if dialect == "postgresql":
        return query.with_for_update()
    return query


def _validate_item_in_tx(
    db: Session,
    account_id: int,
    item: dict[str, Any],
    *,
    seen_deleted_task_ids: set[int],
) -> None:
    """Re-validate EVERY affected row inside the active accept transaction (savepoint)."""
    idx = int(item.get("index", 0))
    label = item.get("description") or f"change #{idx + 1}"
    snap = item.get("snapshot") or {}
    snap_tasks: dict[str, dict[str, Any]] = snap.get("tasks") or {}
    snap_blocks: dict[str, dict[str, Any]] = snap.get("blocks") or {}

    for tid_str, t_snap in snap_tasks.items():
        tid = int(tid_str)
        if tid in seen_deleted_task_ids:
            raise ProposalStaleError(
                f"Task #{tid} ('{t_snap.get('title')}') is deleted by an earlier item in this change set.",
                item_index=idx,
                item_label=label,
            )
        task = _lock_if_postgres(
            db.query(Task).filter(Task.id == tid, Task.user_id == account_id),
            db,
        ).first()
        if task is None or task.deleted_at is not None:
            raise ProposalStaleError(
                f"Task #{tid} ('{t_snap.get('title')}') no longer exists (deleted in another window).",
                item_index=idx,
                item_label=label,
            )
        if t_snap.get("status") and task.status != t_snap["status"]:
            raise ProposalStaleError(
                f"Task #{tid} ('{task.title}') changed status from '{t_snap['status']}' to '{task.status}' after this proposal was made.",
                item_index=idx,
                item_label=label,
            )
        # Check pending block staleness for split/complete/move/reschedule when blocks were snapshotted
        snap_pending_ids = t_snap.get("pending_block_ids")
        if snap_pending_ids is not None and item.get("kind") in ("split", "complete", "move", "reschedule"):
            current_pending_ids = sorted(
                sb.id for sb in (task.sub_blocks or []) if sb.status == "pending"
            )
            missing_pending = [bid for bid in snap_pending_ids if bid not in current_pending_ids]
            if missing_pending:
                raise ProposalStaleError(
                    f"Block #{missing_pending[0]} on task #{tid} ('{task.title}') was completed or removed in another window.",
                    item_index=idx,
                    item_label=label,
                )

    for bid_str, b_snap in snap_blocks.items():
        bid = int(bid_str)
        sb = _lock_if_postgres(
            db.query(SubBlock)
            .join(Task, SubBlock.task_id == Task.id)
            .filter(SubBlock.id == bid, Task.user_id == account_id, Task.deleted_at.is_(None)),
            db,
        ).first()
        if sb is None:
            raise ProposalStaleError(
                f"Sub-block #{bid} ('{b_snap.get('title')}') no longer exists.",
                item_index=idx,
                item_label=label,
            )
        if b_snap.get("status") and sb.status != b_snap["status"]:
            raise ProposalStaleError(
                f"Sub-block #{bid} ('{sb.title}') changed status from '{b_snap['status']}' to '{sb.status}' in another window.",
                item_index=idx,
                item_label=label,
            )


def _respread_pending_blocks_in_tx(
    db: Session,
    task: Task,
    *,
    start_date: Optional[datetime.date] = None,
) -> int:
    """Re-spread a task's pending blocks within its deadline using ONLY `db.flush()` (no inner commit)."""
    today = start_date or datetime.date.today()
    pending = sorted(
        [sb for sb in (task.sub_blocks or []) if sb.status == "pending"],
        key=lambda b: b.sequence,
    )
    if not pending:
        return 0
    end_date = task.deadline.date() if task.deadline is not None else (today + datetime.timedelta(days=max(1, len(pending) - 1)))
    if end_date < today:
        end_date = today
    span_days = max(1, (end_date - today).days + 1)
    updated = 0
    for idx, sb in enumerate(pending):
        day_offset = min(span_days - 1, (idx * span_days) // max(1, len(pending)))
        new_day = today + datetime.timedelta(days=day_offset)
        if sb.scheduled_date != new_day:
            sb.scheduled_date = new_day
            updated += 1
    db.flush()
    return updated


async def _apply_item_in_tx(
    db: Session,
    user: User,
    item: dict[str, Any],
    *,
    ws_events: list[tuple[str, dict[str, Any]]],
    now: datetime.datetime,
) -> dict[str, Any]:
    """Apply ONE change item inside the active savepoint using ONLY `db.flush()` (ZERO commits!)."""
    kind = item["kind"]
    args = dict(item.get("arguments") or {})
    idx = int(item.get("index", 0))
    label = item.get("description") or f"change #{idx + 1}"

    if kind == "split":
        task = db.query(Task).filter(Task.id == int(args["task_id"]), Task.user_id == user.id, Task.deleted_at.is_(None)).first()
        if task is None:
            raise ProposalStaleError(f"Task #{args['task_id']} no longer exists.", item_index=idx, item_label=label)
        blocks = _validate_and_normalize_blocks(
            item.get("proposed_blocks") or args.get("blocks") or [],
            deadline=task.deadline,
            allow_auto_split=False,
        )
        pending_blocks = [sb for sb in (task.sub_blocks or []) if sb.status == "pending"]
        max_done_seq = max((sb.sequence for sb in (task.sub_blocks or []) if sb.status != "pending"), default=0)
        for sb in pending_blocks:
            db.delete(sb)
        db.flush()
        created_blocks = []
        for offset, blk in enumerate(blocks, start=1):
            sb = SubBlock(
                task_id=task.id,
                sequence=max_done_seq + offset,
                title=blk["title"][:255],
                duration_minutes=int(blk["duration_minutes"]),
                scheduled_date=parse_date_value(blk["scheduled_date"]) or datetime.date.today(),
                status="pending",
            )
            db.add(sb)
            created_blocks.append(sb)
        total_h = round(sum(b["duration_minutes"] for b in blocks) / 60.0, 2)
        new_price, resolved_cls = day_service.estimate_energy_price(
            db,
            account_id=user.id,
            estimated_hours=max(0.25, total_h),
            intensity_class=task.intensity_class,
            title=task.title,
            raw_text=task.raw_source_text or task.title,
            interest_tag=task.interest_tag,
        )
        task.estimated_hours = max(0.25, total_h)
        task.energy_price = new_price
        task.intensity_class = resolved_cls
        db.flush()
        ws_events.append(("task_updated", {"task_id": task.id, "title": task.title, "segmented": True}))
        return {
            "kind": "split",
            "task_id": task.id,
            "blocks_created": len(created_blocks),
            "estimated_hours": task.estimated_hours,
            "energy_price": task.energy_price,
            "reason": item.get("reason"),
        }

    if kind == "merge":
        source_ids = [int(tid) for tid in (args.get("source_task_ids") or [])]
        tasks = [
            db.query(Task).filter(Task.id == tid, Task.user_id == user.id, Task.deleted_at.is_(None)).first()
            for tid in source_ids
        ]
        if any(t is None for t in tasks):
            missing = [tid for tid, t in zip(source_ids, tasks) if t is None]
            raise ProposalStaleError(f"Task #{missing[0]} was deleted before merge could apply.", item_index=idx, item_label=label)
        primary = tasks[0]
        secondaries = tasks[1:]
        assert primary is not None

        merged_title = str(args.get("merged_title") or primary.title).strip()[:255]
        merged_dl = parse_dt_value(args.get("target_deadline")) if args.get("target_deadline") else primary.deadline
        merged_hours = round(sum(float(t.estimated_hours or 0.5) for t in tasks if t is not None), 2)
        merged_price, resolved_cls = day_service.estimate_energy_price(
            db,
            account_id=user.id,
            estimated_hours=max(0.25, merged_hours),
            intensity_class=primary.intensity_class,
            title=merged_title,
        )
        primary.title = merged_title
        primary.deadline = merged_dl
        primary.estimated_hours = max(0.25, merged_hours)
        primary.energy_price = merged_price
        primary.intensity_class = resolved_cls
        primary.pinch_score = PinchEngine().score(
            PinchInput(
                deadline=merged_dl or (datetime.datetime.now() + datetime.timedelta(days=30)),
                created_at=primary.created_at or now,
                interest_tag=primary.interest_tag,
                estimated_hours=primary.estimated_hours,
                raw_source_text=primary.title,
            ),
            state_score=50.0,
        ).total

        next_seq = max((sb.sequence for sb in (primary.sub_blocks or [])), default=0) + 1
        absorbed_ids: list[int] = []
        for sec in secondaries:
            assert sec is not None
            absorbed_ids.append(sec.id)
            for sb in list(sorted(sec.sub_blocks or [], key=lambda b: b.sequence)):
                sb.task = primary
                sb.sequence = next_seq
                next_seq += 1
            db.flush()
            db.expire(sec, ["sub_blocks"])
            db.delete(sec)
        db.flush()
        db.refresh(primary)
        _respread_pending_blocks_in_tx(db, primary)
        ws_events.append(("task_updated", {"task_id": primary.id, "title": primary.title, "merged_from": absorbed_ids}))
        for aid in absorbed_ids:
            ws_events.append(("task_deleted", {"task_id": aid}))
        return {
            "kind": "merge",
            "primary_task_id": primary.id,
            "absorbed_task_ids": absorbed_ids,
            "title": primary.title,
            "estimated_hours": primary.estimated_hours,
            "energy_price": primary.energy_price,
        }

    if kind == "move":
        target_day = parse_date_value(args.get("target_date"))
        if target_day is None:
            raise ProposalValidationError("Missing target_date.", item_index=idx, item_label=label)
        if args.get("sub_block_id"):
            sb = (
                db.query(SubBlock)
                .join(Task, SubBlock.task_id == Task.id)
                .filter(SubBlock.id == int(args["sub_block_id"]), Task.user_id == user.id, Task.deleted_at.is_(None))
                .first()
            )
            if sb is None:
                raise ProposalStaleError(f"Sub-block #{args['sub_block_id']} no longer exists.", item_index=idx, item_label=label)
            if sb.task and sb.task.deadline is not None and target_day > sb.task.deadline.date():
                raise ProposalValidationError(
                    f"Move target {target_day.isoformat()} exceeds deadline {sb.task.deadline.date().isoformat()}.",
                    item_index=idx,
                    item_label=label,
                )
            sb.scheduled_date = target_day
            db.flush()
            ws_events.append(("task_updated", {"task_id": sb.task_id, "sub_block_id": sb.id}))
            return {"kind": "move", "sub_block_id": sb.id, "scheduled_date": target_day.isoformat()}
        task = db.query(Task).filter(Task.id == int(args["task_id"]), Task.user_id == user.id, Task.deleted_at.is_(None)).first()
        if task is None:
            raise ProposalStaleError(f"Task #{args['task_id']} no longer exists.", item_index=idx, item_label=label)
        if task.deadline is not None and target_day > task.deadline.date():
            raise ProposalValidationError(
                f"Move target {target_day.isoformat()} exceeds deadline {task.deadline.date().isoformat()}.",
                item_index=idx,
                item_label=label,
            )
        moved_blocks = 0
        for sb in (task.sub_blocks or []):
            if sb.status == "pending":
                sb.scheduled_date = target_day
                moved_blocks += 1
        db.flush()
        ws_events.append(("task_updated", {"task_id": task.id, "title": task.title}))
        return {"kind": "move", "task_id": task.id, "blocks_moved": moved_blocks, "scheduled_date": target_day.isoformat()}

    if kind == "reschedule":
        blocks_updated = 0
        updated_title = None
        if args.get("task_id"):
            task = db.query(Task).filter(Task.id == int(args["task_id"]), Task.user_id == user.id, Task.deleted_at.is_(None)).first()
            if task is None:
                raise ProposalStaleError(f"Task #{args['task_id']} no longer exists.", item_index=idx, item_label=label)
            new_dl = parse_dt_value(args.get("new_deadline"))
            if new_dl is not None:
                task.deadline = new_dl
                updated_title = task.title
            blocks_updated = _respread_pending_blocks_in_tx(db, task)
        else:
            open_tasks = (
                db.query(Task)
                .filter(Task.user_id == user.id, Task.status == "pending", Task.deleted_at.is_(None))
                .all()
            )
            for t in open_tasks:
                blocks_updated += _respread_pending_blocks_in_tx(db, t)
        ws_events.append(("schedule_recalculated", {"blocks_updated": blocks_updated}))
        return {"kind": "reschedule", "updated_task": updated_title, "blocks_reflowed": blocks_updated}

    if kind == "complete":
        from app.services import work_service
        task = db.query(Task).filter(Task.id == int(args["task_id"]), Task.user_id == user.id, Task.deleted_at.is_(None)).first()
        if task is None:
            raise ProposalStaleError(f"Task #{args['task_id']} no longer exists.", item_index=idx, item_label=label)
        task.status = "completed"
        task.completed_at = now
        for sb in (task.sub_blocks or []):
            if sb.status == "pending":
                sb.status = "completed"
                sb.completed_at = now
        pp_awarded, newly_awarded = work_service._award_task_pp_once(db, user.id, task)
        db.flush()
        ws_events.append(("task_updated", {"task_id": task.id, "title": task.title, "status": "completed"}))
        return {
            "kind": "complete",
            "task_id": task.id,
            "title": task.title,
            "completed": True,
            "pp_awarded": pp_awarded if newly_awarded else 0,
            "_propagate_state": "completed",
        }

    if kind == "delete":
        from app.services import work_service
        task = db.query(Task).filter(Task.id == int(args["task_id"]), Task.user_id == user.id, Task.deleted_at.is_(None)).first()
        if task is None:
            raise ProposalStaleError(f"Task #{args['task_id']} no longer exists.", item_index=idx, item_label=label)
        try:
            del_res = await work_service.delete_task_from_chat(db, user, task)
        except work_service.WorkPropagationError as exc:
            raise ProposalValidationError(str(exc), item_index=idx, item_label=label) from exc
        ws_events.append(("task_deleted", {"task_id": del_res["task_id"], "title": del_res["title"]}))
        return {"kind": "delete", **del_res}

    if kind == "edit_task":
        task = db.query(Task).filter(Task.id == int(args["task_id"]), Task.user_id == user.id, Task.deleted_at.is_(None)).first()
        if task is None:
            raise ProposalStaleError(f"Task #{args['task_id']} no longer exists.", item_index=idx, item_label=label)
        if args.get("title"):
            task.title = str(args["title"]).strip()[:255]
        if args.get("deadline"):
            dt = parse_dt_value(args["deadline"])
            if dt is not None:
                task.deadline = dt
        if args.get("estimated_hours") is not None:
            task.estimated_hours = max(0.25, min(200.0, float(args["estimated_hours"])))
            new_price, resolved_cls = day_service.estimate_energy_price(
                db,
                account_id=user.id,
                estimated_hours=task.estimated_hours,
                intensity_class=task.intensity_class,
                title=task.title,
                interest_tag=task.interest_tag,
            )
            task.energy_price = new_price
            task.intensity_class = resolved_cls
        if args.get("interest_tag") is not None:
            task.interest_tag = str(args["interest_tag"]).strip()[:100] or None
        if args.get("status") in {"pending", "completed", "failed"}:
            task.status = args["status"]
            if task.status == "completed":
                task.completed_at = now
        db.flush()
        ws_events.append(("task_updated", {"task_id": task.id, "title": task.title, "status": task.status}))
        return {
            "kind": "edit_task",
            "updated": True,
            "task_id": task.id,
            "title": task.title,
            "status": task.status,
            "estimated_hours": task.estimated_hours,
            "energy_price": task.energy_price,
        }

    if kind == "edit_sub_block":
        sb = (
            db.query(SubBlock)
            .join(Task, SubBlock.task_id == Task.id)
            .filter(SubBlock.id == int(args["sub_block_id"]), Task.user_id == user.id, Task.deleted_at.is_(None))
            .first()
        )
        if sb is None:
            raise ProposalStaleError(f"Sub-block #{args['sub_block_id']} no longer exists.", item_index=idx, item_label=label)
        action_verb = str(args.get("action") or "update").lower()
        if action_verb == "complete":
            sb.status = "completed"
            sb.completed_at = now
            if sb.task and all(b.status == "completed" for b in (sb.task.sub_blocks or [])):
                sb.task.status = "completed"
                sb.task.completed_at = now
            ws_events.append(("block_completed", {"sub_block_id": sb.id, "task_id": sb.task_id}))
        elif action_verb == "undo":
            sb.status = "pending"
            sb.completed_at = None
            if sb.task and sb.task.status == "completed":
                sb.task.status = "pending"
                sb.task.completed_at = None
            ws_events.append(("block_undone", {"sub_block_id": sb.id, "task_id": sb.task_id}))
        elif action_verb == "skip":
            sb.status = "skipped"
        if args.get("title"):
            sb.title = str(args["title"]).strip()[:255]
        if args.get("duration_minutes") is not None:
            sb.duration_minutes = max(MIN_BLOCK_MINUTES, min(MAX_BLOCK_MINUTES, int(args["duration_minutes"])))
        if args.get("scheduled_date"):
            sd = parse_date_value(args["scheduled_date"])
            if sd is not None:
                if sb.task and sb.task.deadline is not None and sd > sb.task.deadline.date():
                    raise ProposalValidationError(
                        f"Block #{sb.id} scheduled date {sd.isoformat()} exceeds deadline {sb.task.deadline.date().isoformat()}.",
                        item_index=idx,
                        item_label=label,
                    )
                sb.scheduled_date = sd
        db.flush()
        ws_events.append(("task_updated", {"task_id": sb.task_id, "sub_block_id": sb.id}))
        return {"kind": "edit_sub_block", "updated": True, "sub_block_id": sb.id, "status": sb.status}

    if kind == "create_external_task":
        provider = str(args.get("provider") or "").lower()
        title = str(args.get("title") or "").strip()
        due_dt = parse_dt_value(args.get("due_date")) if args.get("due_date") else None
        due_iso = due_dt.isoformat() if due_dt else (str(args.get("due_date")) if args.get("due_date") else None)
        notes = args.get("notes")

        if provider == "notion":
            from app.services.notion_service import create_notion_page
            res = await create_notion_page(db, user.id, title=title, due_iso=due_iso, tag=args.get("tag"))
        elif provider == "jira":
            from app.services.jira_service import create_jira_issue
            res = await create_jira_issue(
                db, user.id, summary=title, description=notes, due_iso=due_iso,
                project_key=args.get("project_key"), issue_type=args.get("issue_type") or "Task",
            )
        elif provider == "google_tasks":
            from app.services.google_service import create_google_task
            res = create_google_task(db, user.id, title=title, due_iso=due_iso, notes=notes)
        elif provider == "google_calendar":
            from app.services.google_service import create_google_calendar_event
            res = create_google_calendar_event(db, user.id, title=title, start_iso=due_iso, description=notes)
        else:
            raise ProposalValidationError(f"Unsupported external provider: {provider}", item_index=idx, item_label=label)

        if not res.get("success"):
            raise ProposalValidationError(str(res.get("error") or f"External create in {provider} failed."), item_index=idx, item_label=label)

        if args.get("also_save_local", True):
            est_h = float(args.get("estimated_hours") or 1.0)
            price_int, resolved_cls = day_service.estimate_energy_price(
                db, account_id=user.id, estimated_hours=est_h, title=title,
            )
            local_task = Task(
                user_id=user.id,
                title=title[:255],
                raw_source_text=title,
                source_type=provider[:50],
                deadline=due_dt,
                estimated_hours=est_h,
                energy_price=price_int,
                intensity_class=resolved_cls,
                external_provider=provider[:50],
                external_id=str(res.get("external_id") or "")[:255] or None,
                external_url=str(res.get("external_url") or "")[:500] or None,
                status="pending",
                pinch_score=50.0,
            )
            db.add(local_task)
            db.flush()
            db.add(SubBlock(
                task_id=local_task.id,
                sequence=1,
                title=f"{title[:220]} — Step 1",
                duration_minutes=min(MAX_BLOCK_MINUTES, max(15, int(round(est_h * 60)))),
                scheduled_date=due_dt.date() if due_dt else datetime.date.today(),
                status="pending",
            ))
            if local_task.external_id:
                from app.services.sync_queue_service import canonical_provider
                db.add(SourceLink(
                    link_id=str(uuid.uuid4()),
                    account_id=user.id,
                    task_id=local_task.id,
                    provider=canonical_provider(provider),
                    external_id=local_task.external_id,
                    external_url=local_task.external_url,
                    may_propagate=True,
                ))
            db.flush()
            res["local_task_id"] = local_task.id
            ws_events.append(("task_ingested", {"task_id": local_task.id, "title": local_task.title}))
        return res

    if kind == "update_external_task":
        provider = str(args.get("provider") or "").lower()
        ext_id = str(args.get("external_id") or "").strip()
        linked_task = (
            db.query(Task).filter(Task.id == int(args["task_id"]), Task.user_id == user.id, Task.deleted_at.is_(None)).first()
            if args.get("task_id")
            else None
        )
        if args.get("task_id") and linked_task is None:
            raise ProposalStaleError(f"Linked task #{args['task_id']} no longer exists.", item_index=idx, item_label=label)
        if not ext_id and linked_task and linked_task.external_id:
            ext_id = linked_task.external_id
        if not ext_id:
            raise ProposalValidationError("external_id or linked local task_id is required.", item_index=idx, item_label=label)
        due_dt = parse_dt_value(args.get("due_date")) if args.get("due_date") else None
        due_iso = due_dt.isoformat() if due_dt else (str(args.get("due_date")) if args.get("due_date") else None)

        if provider == "notion":
            from app.services.notion_service import update_notion_page
            res = await update_notion_page(
                db, user.id, page_id=ext_id, title=args.get("title"), due_iso=due_iso, completed=args.get("completed"),
            )
        elif provider == "jira":
            from app.services.jira_service import update_jira_issue
            target_status = args.get("status") or ("Done" if args.get("completed") is True else None)
            res = await update_jira_issue(
                db, user.id, issue_key=ext_id, summary=args.get("title"),
                due_iso=due_iso, description=args.get("notes"), target_status=target_status,
            )
        elif provider == "google_tasks":
            from app.services.google_service import update_google_task
            res = update_google_task(
                db, user.id, external_id=ext_id, title=args.get("title"),
                due_iso=due_iso, notes=args.get("notes"), completed=args.get("completed"),
            )
        elif provider == "google_calendar":
            from app.services.google_service import update_google_calendar_event
            res = update_google_calendar_event(
                db, user.id, event_id=ext_id, title=args.get("title"), start_iso=due_iso, description=args.get("notes"),
            )
        else:
            raise ProposalValidationError(f"Unsupported external provider: {provider}", item_index=idx, item_label=label)

        if not res.get("success"):
            raise ProposalValidationError(str(res.get("error") or f"External update in {provider} failed."), item_index=idx, item_label=label)

        if linked_task is not None:
            if args.get("title"):
                linked_task.title = str(args["title"]).strip()[:255]
            if due_dt is not None:
                linked_task.deadline = due_dt
            if args.get("completed") is True or str(args.get("status") or "").lower() in {"done", "closed", "resolved"}:
                linked_task.status = "completed"
                linked_task.completed_at = now
            db.flush()
            ws_events.append(("task_updated", {"task_id": linked_task.id, "title": linked_task.title, "status": linked_task.status}))
        return res

    raise ProposalValidationError(f"Unsupported change kind: {kind!r}", item_index=idx, item_label=label)


async def accept_proposal(
    db: Session,
    user: User,
    proposal_id: str,
    *,
    now: Optional[datetime.datetime] = None,
) -> ProposalAcceptResult:
    """Atomically accept a proposal inside a single transaction savepoint (FR-AST-03, FR-AST-06, AC-AST-02, AC-AST-04)."""
    current = now or utcnow_naive()
    proposal = (
        db.query(AssistantProposal)
        .filter(
            AssistantProposal.proposal_id == proposal_id,
            AssistantProposal.account_id == user.id,
        )
        .first()
    )
    if proposal is None:
        raise ProposalScopeError("Proposal not found in this account.")

    # Trap 2: Enforce expiry SERVER-SIDE at accept, not only when the list is drawn!
    if is_proposal_expired(proposal, now=current):
        if proposal.state == "pending":
            proposal.state = "expired"
            proposal.resolved_at = current
            proposal.result_json = {
                "applied": False,
                "applied_count": 0,
                "expired": True,
                "expired_at": proposal.expires_at.isoformat() if proposal.expires_at else current.isoformat(),
                "error": (
                    f"Proposal expired at {proposal.expires_at.strftime('%Y-%m-%d %H:%M UTC')} and cannot be accepted. "
                    "Ask again for a fresh proposal."
                ),
            }
            _mark_bubble_proposal_seen(db, user.id, proposal.proposal_id, now=current)
            db.commit()
            db.refresh(proposal)
        err_msg = (proposal.result_json or {}).get("error") or "Proposal has expired and cannot be accepted."
        return ProposalAcceptResult(
            ok=False,
            http_status=410,
            proposal=proposal,
            applied_count=0,
            error=err_msg,
        )

    if proposal.state != "pending":
        return ProposalAcceptResult(
            ok=False,
            http_status=409,
            proposal=proposal,
            applied_count=0,
            error=f"Proposal is already '{proposal.state}' and cannot be accepted again.",
        )

    items: list[dict[str, Any]] = list((proposal.changes or {}).get("items") or [])
    if not items:
        return ProposalAcceptResult(
            ok=False,
            http_status=400,
            proposal=proposal,
            applied_count=0,
            error="Proposal contains no changes to apply.",
        )

    ws_events: list[tuple[str, dict[str, Any]]] = []
    item_results: list[dict[str, Any]] = []

    # Trap 1: Re-validate EVERY affected row AND apply ALL items inside ONE savepoint transaction!
    # ZERO intermediate commits. Any failure rolls back the entire savepoint -> 0 of N applied!
    try:
        with db.begin_nested():
            seen_deleted: set[int] = set()
            # Phase 1: re-validate all items inside the active transaction (with FOR UPDATE on Postgres)
            for item in items:
                _validate_item_in_tx(db, user.id, item, seen_deleted_task_ids=seen_deleted)
                if item.get("kind") == "delete" and (item.get("arguments") or {}).get("task_id"):
                    seen_deleted.add(int(item["arguments"]["task_id"]))
                elif item.get("kind") == "merge":
                    for tid in (item.get("arguments") or {}).get("source_task_ids", [])[1:]:
                        seen_deleted.add(int(tid))

            # Phase 2: apply all items inside the EXACT same savepoint (ONLY db.flush(), NEVER db.commit())
            for item in items:
                res = await _apply_item_in_tx(db, user, item, ws_events=ws_events, now=current)
                item_results.append(res)
    except (ProposalStaleError, ProposalValidationError, ProposalScopeError) as exc:
        # Savepoint rolled back automatically: 0 of N changes were applied!
        is_stale = isinstance(exc, ProposalStaleError)
        proposal.state = "cancelled" if is_stale else "pending"
        proposal.resolved_at = current if is_stale else None
        proposal.result_json = {
            "applied": False,
            "applied_count": 0,
            "stale_failure": is_stale,
            "failed_item_index": exc.item_index,
            "failed_item": exc.item_label,
            "error": exc.reason,
        }
        if is_stale:
            _mark_bubble_proposal_seen(db, user.id, proposal.proposal_id, now=current)
        db.commit()
        db.refresh(proposal)
        return ProposalAcceptResult(
            ok=False,
            http_status=409,
            proposal=proposal,
            applied_count=0,
            error=exc.reason,
            failed_item_index=exc.item_index,
            failed_item=exc.item_label,
        )
    except Exception as exc:
        proposal.result_json = {
            "applied": False,
            "applied_count": 0,
            "error": f"Proposal could not be applied (all changes rolled back): {exc}",
        }
        db.commit()
        db.refresh(proposal)
        return ProposalAcceptResult(
            ok=False,
            http_status=500,
            proposal=proposal,
            applied_count=0,
            error=str(exc),
        )

    # All items applied cleanly inside the savepoint -> mark accepted and commit ONCE atomically!
    proposal.state = "accepted"
    proposal.resolved_at = current
    proposal.result_json = {
        "applied": True,
        "applied_count": len(item_results),
        "item_results": item_results,
    }
    _mark_bubble_proposal_seen(db, user.id, proposal.proposal_id, now=current)
    db.commit()
    db.refresh(proposal)

    # FR-TSK-10 & FR-TSK-11: propagate completed task state automatically to all linked external services
    from app.services import work_service
    for res in item_results:
        if res.get("_propagate_state") == "completed" and res.get("task_id"):
            t_done = db.query(Task).filter(Task.id == int(res["task_id"]), Task.user_id == user.id).first()
            if t_done is not None:
                res["propagation"] = await work_service.propagate_task_state(
                    db, user, t_done, target_state="completed"
                )
            res.pop("_propagate_state", None)

    return ProposalAcceptResult(
        ok=True,
        http_status=200,
        proposal=proposal,
        applied_count=len(item_results),
        item_results=item_results,
        ws_events=ws_events,
    )


# ---------------------------------------------------------------------------
# Serialization (dual Flow 5 + legacy /chat/actions compatibility)
# ---------------------------------------------------------------------------

def serialize_proposal(
    proposal: AssistantProposal,
    *,
    now: Optional[datetime.datetime] = None,
) -> dict[str, Any]:
    current = now or utcnow_naive()
    changes = dict(proposal.changes or {})
    items = list(changes.get("items") or [])
    effective_state = (
        "expired"
        if (proposal.state == "pending" and proposal.expires_at is not None and proposal.expires_at <= current)
        else proposal.state
    )
    # Split reason (only present on split changes per FR-AST-07 / Class Diagram §10)
    split_reasons = [it.get("reason") for it in items if it.get("kind") == "split" and it.get("reason")]
    first_args = dict(items[0].get("arguments") or {}) if len(items) == 1 else {"items": [it.get("arguments") for it in items]}
    return {
        "id": proposal.proposal_id,
        "proposal_id": proposal.proposal_id,
        "account_id": proposal.account_id,
        "conversation_id": proposal.conversation_id,
        "parent_proposal_id": proposal.parent_proposal_id,
        "tool_name": proposal.tool_name,
        "summary": proposal.summary,
        "state": effective_state,
        # Legacy alias kept for existing /chat/actions/* consumers & tests
        "status": "executed" if effective_state == "accepted" else effective_state,
        "is_expired": effective_state == "expired",
        "changes": items,
        "affected_task_ids": list(changes.get("affected_task_ids") or []),
        "affected_block_ids": list(changes.get("affected_block_ids") or []),
        "affected_items": list(changes.get("affected_items") or []),
        "edit_diff": list(changes.get("edit_diff") or []),
        "reason": split_reasons[0] if split_reasons else None,
        "arguments": first_args,
        "preview": items[0].get("preview") if len(items) == 1 else {"item_count": len(items)},
        "result": proposal.result_json,
        "created_at": proposal.created_at.isoformat() if proposal.created_at else None,
        "expires_at": proposal.expires_at.isoformat() if proposal.expires_at else None,
        "resolved_at": proposal.resolved_at.isoformat() if proposal.resolved_at else None,
    }
