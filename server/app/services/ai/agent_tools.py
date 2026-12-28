"""Tool definitions, local/external CRUD executors, and confirmation queue for DopaPal Agent."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

import dateparser
from sqlalchemy.orm import Session

from app.models.assistant import AssistantProposal
from app.models.memory import PendingAgentAction
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import assistant_proposal_service, day_service, focus_mode, integration_service, reward_service, task_service
from app.services.ai.schemas import SegmentationInput, SourceType

logger = logging.getLogger(__name__)

# FR-AST-05: Every read-only tool answers immediately without asking permission and changes nothing.
READ_ONLY_TOOLS: frozenset[str] = frozenset({
    "query_tasks",
    "query_day_status",
    "list_connected_services",
    "query_external_items",
    "list_pending_proposals",
})

# FR-AST-01: Every structural mutation MUST produce a Proposal (ChangeSet) awaiting explicit confirmation.
CONFIRMATION_REQUIRED_TOOLS: frozenset[str] = frozenset({
    "edit_task",
    "edit_sub_block",
    "complete_task",
    "delete_task",
    "reschedule_day",
    "merge_tasks",
    "move_task",
    "propose_changes",
    "create_external_task",
    "update_external_task",
})


def tool_requires_confirmation(name: str, args: dict[str, Any]) -> bool:
    """SRS v1.4 FR-AST-01 & FR-AST-05: read tools never ask permission; every structural write proposes."""
    if name in READ_ONLY_TOOLS:
        return False
    if name in CONFIRMATION_REQUIRED_TOOLS:
        return True
    if name == "segment_task" and bool((args or {}).get("apply_to_task")):
        return True
    return False


def utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def parse_deadline_value(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        parsed = dateparser.parse(value, settings={"PREFER_DATES_FROM": "future"})
        return parsed.replace(tzinfo=None) if parsed and parsed.tzinfo else parsed


def serialize_pending_action(action: AssistantProposal | PendingAgentAction) -> dict[str, Any]:
    if isinstance(action, AssistantProposal):
        return assistant_proposal_service.serialize_proposal(action)
    return {
        "id": action.id,
        "proposal_id": action.id,
        "tool_name": action.tool_name,
        "summary": action.summary,
        "arguments": action.arguments_json or {},
        "preview": action.preview_json or {},
        "state": "accepted" if action.status == "executed" else action.status,
        "status": action.status,
        "result": action.result_json,
        "created_at": action.created_at.isoformat() if action.created_at else None,
        "expires_at": action.expires_at.isoformat() if action.expires_at else None,
        "resolved_at": action.resolved_at.isoformat() if action.resolved_at else None,
    }


AGENT_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "query_tasks",
            "description": "List, show, search, or check the user's local dopaPal tasks, deadlines, PINCH scores, and sub-blocks. Call this first whenever the user asks what their tasks are.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["pending", "completed", "all"], "default": "pending"},
                    "search": {"type": "string", "description": "Optional substring filter on task title."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 10},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_day_status",
            "description": "Read-only summary of today's energy balance remaining, next recommended task, its energy price, and what fits today. Answers 'what should I do now?' or 'what is left today?' without asking permission.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_pending_proposals",
            "description": "Read-only list of the user's currently waiting assistant proposals that have not expired.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "merge_tasks",
            "description": "Propose merging two or more open local tasks into a single task (requires confirmation before applying).",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_task_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "minItems": 2,
                        "description": "List of 2+ local task IDs to merge into the first task.",
                    },
                    "merged_title": {"type": "string", "description": "Optional combined title for the merged task."},
                    "target_deadline": {"type": "string", "description": "Optional ISO or natural-language deadline for the merged task."},
                },
                "required": ["source_task_ids"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move_task",
            "description": "Propose moving a local task's pending blocks or a single sub-block to another date (requires confirmation).",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer", "description": "Task ID to move."},
                    "sub_block_id": {"type": "integer", "description": "Optional specific sub-block ID to move."},
                    "target_date": {"type": "string", "description": "Target date YYYY-MM-DD (cannot be after the task deadline)."},
                },
                "required": ["target_date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_changes",
            "description": "Propose one atomic multi-item ChangeSet combining multiple structural changes (split, merge, move, reschedule, complete, delete, edit_task, edit_sub_block) that either apply all together or not at all.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "Concise human summary of the change set."},
                    "items": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "properties": {
                                "kind": {
                                    "type": "string",
                                    "enum": ["split", "merge", "move", "reschedule", "complete", "delete", "edit_task", "edit_sub_block"],
                                },
                                "arguments": {"type": "object"},
                            },
                            "required": ["kind", "arguments"],
                        },
                    },
                },
                "required": ["items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_task",
            "description": "Stage a new local task draft (for user confirmation) whenever the user says 'add task', 'create task', 'remind me to...', or 'remember to...'. Never auto-commits without draft confirmation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_text": {"type": "string", "description": "Natural-language task description including deadline/effort if mentioned."},
                },
                "required": ["task_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_task",
            "description": "Edit a local dopaPal task's title, deadline, estimated_hours, interest_tag, or status immediately.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer", "description": "ID of the task to edit."},
                    "title": {"type": "string"},
                    "deadline": {"type": "string", "description": "New deadline ISO date or natural language expression."},
                    "estimated_hours": {"type": "number", "minimum": 0.25, "maximum": 200},
                    "interest_tag": {"type": "string"},
                    "status": {"type": "string", "enum": ["pending", "completed", "failed"]},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_sub_block",
            "description": "Edit, complete, undo, or skip a specific sub-block step of a local task immediately.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sub_block_id": {"type": "integer"},
                    "action": {"type": "string", "enum": ["update", "complete", "undo", "skip"], "default": "update"},
                    "title": {"type": "string"},
                    "duration_minutes": {"type": "integer", "minimum": 5, "maximum": 480},
                    "scheduled_date": {"type": "string", "description": "ISO date YYYY-MM-DD"},
                },
                "required": ["sub_block_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_task",
            "description": "Mark a local task and all its pending sub-blocks completed immediately.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_task",
            "description": "Delete a local dopaPal task (requires user confirmation before executing).",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer", "description": "ID of the task to delete."},
                    "reason": {"type": "string"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "segment_task",
            "description": "Generate low-friction Fog-of-War micro-steps for an overwhelming task and optionally apply them to an existing task.",
            "parameters": {
                "type": "object",
                "properties": {
                    "raw_text": {"type": "string", "description": "Chaotic task description to break into concrete physical first steps."},
                    "task_id": {"type": "integer", "description": "Optional existing task ID to segment."},
                    "estimated_minutes": {"type": "integer", "minimum": 10, "maximum": 1200},
                    "apply_to_task": {"type": "boolean", "default": False, "description": "If true and task_id is given, replace pending sub-blocks with these steps."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reschedule_day",
            "description": "Reflow pending and missed sub-blocks failure-neutrally, optionally updating a task deadline.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer", "description": "Optional task ID whose deadline should change before reflowing."},
                    "new_deadline": {"type": "string", "description": "New deadline expression or ISO date if rescheduling a specific task."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "toggle_focus_mode",
            "description": "Turn Focus Mode on or off to prioritize deep-work tasks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "is_active": {"type": "boolean"},
                    "duration_minutes": {"type": "integer", "minimum": 5, "maximum": 240},
                },
                "required": ["is_active"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "activate_burnout_shield",
            "description": "Engage Burnout Shield (low-friction Focus Mode + calmer pacing) when user feels overwhelmed or tired.",
            "parameters": {
                "type": "object",
                "properties": {"reason": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_connected_services",
            "description": "Check ONLY OAuth connection status (connected or disconnected) for Google, Notion, Jira, and Canvas. Do NOT use this to list Notion pages, Jira issues, or Google tasks.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_external_items",
            "description": "List, show, or read live pages, issues, tasks, or calendar events directly from connected Notion, Jira, or Google without modifying them.",
            "parameters": {
                "type": "object",
                "properties": {
                    "provider": {"type": "string", "enum": ["notion", "jira", "google"]},
                    "jql": {"type": "string", "description": "Optional custom JQL filter when provider is jira."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
                },
                "required": ["provider"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_external_task",
            "description": "Create a new item in Notion, Jira, Google Tasks, or Google Calendar (requires user confirmation before executing).",
            "parameters": {
                "type": "object",
                "properties": {
                    "provider": {"type": "string", "enum": ["notion", "jira", "google_tasks", "google_calendar"]},
                    "title": {"type": "string"},
                    "due_date": {"type": "string", "description": "Optional deadline or start date/datetime (ISO or natural text)."},
                    "notes": {"type": "string", "description": "Optional description, notes, or Jira issue body."},
                    "tag": {"type": "string", "description": "Optional Notion tag/priority label."},
                    "project_key": {"type": "string", "description": "Optional Jira project key."},
                    "issue_type": {"type": "string", "description": "Jira issue type, defaults to Task."},
                    "also_save_local": {"type": "boolean", "default": True, "description": "Mirror newly created item into local dopaPal tasks."},
                },
                "required": ["provider", "title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_external_task",
            "description": "Edit or mark complete/transition an item in Notion, Jira, Google Tasks, or Google Calendar (requires user confirmation).",
            "parameters": {
                "type": "object",
                "properties": {
                    "provider": {"type": "string", "enum": ["notion", "jira", "google_tasks", "google_calendar"]},
                    "external_id": {"type": "string", "description": "External ID/key (optional if local task_id linked to that provider is supplied)."},
                    "task_id": {"type": "integer", "description": "Optional local dopaPal task_id whose linked external item should be updated."},
                    "title": {"type": "string"},
                    "due_date": {"type": "string"},
                    "notes": {"type": "string"},
                    "completed": {"type": "boolean"},
                    "status": {"type": "string", "description": "Target Jira workflow status (e.g. 'Done', 'In Progress')."},
                },
                "required": ["provider"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "trigger_sync",
            "description": "Pull new items from external integrations (Google, Notion, Jira, or all connected providers).",
            "parameters": {
                "type": "object",
                "properties": {
                    "provider": {"type": "string", "enum": ["google", "notion", "jira", "all"], "default": "all"},
                },
            },
        },
    },
]


def _resolve_task(db: Session, user_id: int, task_id: Any) -> Optional[Task]:
    if not task_id:
        return None
    return db.query(Task).filter(Task.id == int(task_id), Task.user_id == user_id).first()


def _build_action_summary(name: str, args: dict[str, Any], db: Session, user_id: int) -> tuple[str, dict[str, Any]]:
    if name == "delete_task":
        t = _resolve_task(db, user_id, args.get("task_id"))
        label = f"#{t.id} '{t.title}'" if t else f"task #{args.get('task_id')}"
        return (
            f"Delete local task {label}",
            {"action": "delete_task", "task_id": args.get("task_id"), "title": t.title if t else None},
        )
    if name == "edit_task":
        t = _resolve_task(db, user_id, args.get("task_id"))
        label = f"#{t.id} '{t.title}'" if t else f"task #{args.get('task_id')}"
        changes = [k for k in ("title", "deadline", "estimated_hours", "interest_tag", "status") if args.get(k) is not None]
        return f"Edit task {label} ({', '.join(changes) or 'fields'})", {**args, "current_title": t.title if t else None}
    if name == "edit_sub_block":
        action_verb = str(args.get("action") or "update")
        return f"{action_verb.title()} sub-block #{args.get('sub_block_id')}", dict(args)
    if name == "complete_task":
        t = _resolve_task(db, user_id, args.get("task_id"))
        label = f"#{t.id} '{t.title}'" if t else f"task #{args.get('task_id')}"
        return f"Mark task {label} completed", dict(args)
    if name == "segment_task":
        t = _resolve_task(db, user_id, args.get("task_id"))
        label = f"#{t.id} '{t.title}'" if t else "task"
        return f"Split {label} into micro-steps (replaces pending blocks)", dict(args)
    if name == "reschedule_day":
        if args.get("task_id") and args.get("new_deadline"):
            t = _resolve_task(db, user_id, args.get("task_id"))
            label = f"#{t.id} '{t.title}'" if t else f"task #{args.get('task_id')}"
            return f"Move {label} deadline to {args.get('new_deadline')} and reflow pending blocks", dict(args)
        return "Reflow pending and missed sub-blocks across upcoming days", dict(args)
    if name == "create_external_task":
        provider = args.get("provider", "external")
        title = args.get("title", "Untitled")
        due = args.get("due_date")
        summary = f"Create '{title}' in {provider}" + (f" (due {due})" if due else "")
        return summary, dict(args)
    if name == "update_external_task":
        provider = args.get("provider", "external")
        ext_id = args.get("external_id")
        if not ext_id and args.get("task_id"):
            t = _resolve_task(db, user_id, args["task_id"])
            if t:
                ext_id = t.external_id
        changes = [k for k in ("title", "due_date", "notes", "completed", "status") if args.get(k) is not None]
        change_desc = ", ".join(changes) if changes else "fields"
        return f"Update {provider} item {ext_id or ''} ({change_desc})".strip(), {**args, "external_id": ext_id}
    return f"Execute {name}", dict(args)


def create_pending_action(
    db: Session,
    user_id: int,
    tool_name: str,
    args: dict[str, Any],
    *,
    ai_service: Any = None,
    expires_in_hours: float = assistant_proposal_service.PROPOSAL_DEFAULT_TTL_HOURS,
) -> AssistantProposal:
    """Stage a structural mutation as an atomic Flow 5 `AssistantProposal` (FR-AST-01, 02, 06, 07, 09)."""
    if tool_name == "propose_changes":
        items_spec = list((args or {}).get("items") or [])
        summary = (args or {}).get("summary")
    else:
        items_spec = [{"kind": tool_name, "arguments": dict(args or {})}]
        summary = None

    return assistant_proposal_service.create_proposal(
        db,
        account_id=user_id,
        tool_name=tool_name,
        items_spec=items_spec,
        summary=summary,
        expires_in_hours=expires_in_hours,
        ai_service=ai_service,
    )


def is_action_expired(action: AssistantProposal | PendingAgentAction, now: Optional[datetime] = None) -> bool:
    if isinstance(action, AssistantProposal):
        return assistant_proposal_service.is_proposal_expired(action, now=now)
    if action.status != "pending" or not action.expires_at:
        return False
    ref = now or utcnow_naive()
    return action.expires_at <= ref


def expire_stale_pending_actions(db: Session, user_id: int) -> int:
    """Mark any pending proposals past expires_at as expired (SRS v1.4 FR-AST-06)."""
    count = assistant_proposal_service.expire_due_proposals(db, user_id)
    now = utcnow_naive()
    legacy_rows = (
        db.query(PendingAgentAction)
        .filter(
            PendingAgentAction.user_id == user_id,
            PendingAgentAction.status == "pending",
            PendingAgentAction.expires_at.isnot(None),
            PendingAgentAction.expires_at <= now,
        )
        .all()
    )
    for row in legacy_rows:
        row.status = "expired"
        row.resolved_at = now
    if legacy_rows:
        db.commit()
    return count + len(legacy_rows)


def get_latest_pending_action(db: Session, user_id: int) -> Optional[AssistantProposal]:
    return assistant_proposal_service.get_latest_pending_proposal(db, user_id)


async def execute_confirmed_action(
    db: Session,
    user: User,
    action: AssistantProposal | PendingAgentAction,
    ai_service: Any,
    ws_events: list[tuple[str, dict[str, Any]]],
) -> dict[str, Any]:
    """Execute a previously staged confirmation-gated proposal atomically (FR-AST-03, FR-AST-06)."""
    if isinstance(action, AssistantProposal):
        res = await assistant_proposal_service.accept_proposal(db, user, action.proposal_id)
        ws_events.extend(res.ws_events)
        if res.ok:
            return {
                "applied": True,
                "applied_count": res.applied_count,
                "item_results": res.item_results,
            }
        return {
            "applied": False,
            "applied_count": 0,
            "error": res.error or "Proposal could not be applied.",
            "failed_item": res.failed_item,
            "failed_item_index": res.failed_item_index,
            "http_status": res.http_status,
        }

    if is_action_expired(action):
        action.status = "expired"
        action.resolved_at = utcnow_naive()
        db.commit()
        db.refresh(action)
        return {"error": "Proposal has expired and cannot be applied."}
    args = dict(action.arguments_json or {})
    raw_out = await execute_tool_now(
        action.tool_name,
        args,
        db=db,
        user=user,
        ai_service=ai_service,
        ws_events=ws_events,
    )
    try:
        parsed = json.loads(raw_out)
    except json.JSONDecodeError:
        parsed = {"raw": raw_out}

    ok = not bool(parsed.get("error")) and parsed.get("success", True) is not False
    action.status = "executed" if ok else "failed"
    action.result_json = parsed
    action.resolved_at = utcnow_naive()
    db.commit()
    db.refresh(action)
    return parsed


def cancel_pending_action(db: Session, action: AssistantProposal | PendingAgentAction):
    if isinstance(action, AssistantProposal):
        prop, _err, _code = assistant_proposal_service.cancel_proposal(db, action.account_id, action.proposal_id)
        return prop or action
    action.status = "cancelled"
    action.resolved_at = utcnow_naive()
    db.commit()
    db.refresh(action)
    return action


async def execute_tool_now(
    name: str,
    args: dict[str, Any],
    db: Session,
    user: User,
    ai_service: Any,
    ws_events: list[tuple[str, dict[str, Any]]],
) -> str:
    """Execute a validated tool directly against local DB or connected external services."""
    if name == "query_tasks":
        status_filter = args.get("status", "pending")
        search = str(args.get("search") or "").strip().lower()
        limit = max(1, min(25, int(args.get("limit", 10))))
        query = db.query(Task).filter(Task.user_id == user.id, Task.deleted_at.is_(None))
        if status_filter in {"pending", "completed"}:
            query = query.filter(Task.status == status_filter)
        if search:
            query = query.filter(Task.title.ilike(f"%{search}%"))
        rows = query.order_by(Task.pinch_score.desc()).limit(limit).all()
        payload = [
            {
                "id": t.id,
                "title": t.title,
                "status": t.status,
                "deadline": t.deadline.isoformat() if t.deadline else None,
                "estimated_hours": t.estimated_hours,
                "energy_price": t.energy_price,
                "interest_tag": t.interest_tag,
                "pinch_score": t.pinch_score,
                "external_provider": t.external_provider,
                "external_id": t.external_id,
                "pending_blocks": sum(1 for sb in (t.sub_blocks or []) if sb.status == "pending"),
                "sub_blocks": [
                    {
                        "id": sb.id,
                        "sequence": sb.sequence,
                        "title": sb.title,
                        "duration_minutes": sb.duration_minutes,
                        "status": sb.status,
                        "scheduled_date": sb.scheduled_date.isoformat() if sb.scheduled_date else None,
                    }
                    for sb in sorted(t.sub_blocks or [], key=lambda b: b.sequence)[:6]
                ],
            }
            for t in rows
        ]
        return json.dumps({"tasks": payload})

    if name == "query_day_status":
        # FR-AST-05 / UC-AST-01: read-only answer from today's balance and ranked tasks (changes nothing).
        today_view = day_service.rank_tasks_for_day(
            db, account_id=user.id, language=user.language or "en"
        )
        ranked = today_view.get("ranked_tasks") or []
        top_task = ranked[0] if ranked else None
        affordable = [t for t in ranked if t.get("fits_today")]
        return json.dumps({
            "day": today_view.get("day"),
            "balance_set": today_view.get("balance_set"),
            "balance_spent": today_view.get("balance_spent"),
            "balance_remaining": today_view.get("balance_remaining"),
            "open_count": len(ranked),
            "affordable_count": len(affordable),
            "next_task": (
                {
                    "task_id": top_task["task_id"],
                    "title": top_task["title"],
                    "energy_price": top_task["energy_price"],
                    "estimated_hours": top_task["estimated_hours"],
                    "deadline": top_task["deadline"],
                    "fits_today": top_task["fits_today"],
                    "rank_reason": top_task["rank_reason"],
                }
                if top_task
                else None
            ),
            "affordable_tasks": [
                {"task_id": t["task_id"], "title": t["title"], "energy_price": t["energy_price"]}
                for t in affordable[:5]
            ],
        })

    if name == "list_pending_proposals":
        # FR-AST-05, FR-AST-06: read-only list of live waiting proposals.
        inbox = assistant_proposal_service.list_pending_proposals(db, user.id, include_history=False)
        return json.dumps({
            "count": inbox["count"],
            "proposals": [
                {
                    "proposal_id": p["proposal_id"],
                    "tool_name": p["tool_name"],
                    "summary": p["summary"],
                    "expires_at": p["expires_at"],
                }
                for p in inbox["proposals"]
            ],
        })

    if name == "create_task":
        raw_text = str(args.get("task_text") or "").strip()
        if not raw_text:
            return json.dumps({"error": "task_text is required"})
        from app.services.draft_service import create_draft, serialize_draft
        draft = create_draft(
            db=db,
            user_id=user.id,
            raw_text=raw_text,
            source_type=SourceType.ASSISTANT.value,
        )
        return json.dumps({
            "requires_confirmation": True,
            "draft_created": True,
            "draft_id": draft.id,
            "title": draft.title,
            "deadline": draft.deadline.isoformat() if draft.deadline else None,
            "needs_deadline": draft.deadline is None,
            "energy_price": draft.energy_price,
            "block_count": len(draft.blocks_json or []),
            "summary": f"Create task draft '{draft.title}'",
            "draft": serialize_draft(draft),
        })

    if name == "edit_task":
        task = _resolve_task(db, user.id, args.get("task_id"))
        if not task:
            return json.dumps({"error": f"Task #{args.get('task_id')} not found"})
        if args.get("title"):
            task.title = str(args["title"]).strip()[:255]
        if args.get("deadline"):
            dt = parse_deadline_value(str(args["deadline"]))
            if dt:
                task.deadline = dt
        if args.get("estimated_hours") is not None:
            task.estimated_hours = max(0.25, min(200.0, float(args["estimated_hours"])))
        if args.get("interest_tag") is not None:
            task.interest_tag = str(args["interest_tag"]).strip()[:100] or None
        if args.get("status") in {"pending", "completed", "failed"}:
            task.status = args["status"]
        db.commit()
        db.refresh(task)
        ws_events.append(("task_updated", {"task_id": task.id, "title": task.title, "status": task.status}))
        return json.dumps({
            "updated": True,
            "task_id": task.id,
            "title": task.title,
            "deadline": task.deadline.isoformat() if task.deadline else None,
            "estimated_hours": task.estimated_hours,
            "interest_tag": task.interest_tag,
            "status": task.status,
        })

    if name == "edit_sub_block":
        sb_id = args.get("sub_block_id")
        if not sb_id:
            return json.dumps({"error": "sub_block_id is required"})
        sub_block = (
            db.query(SubBlock)
            .join(Task)
            .filter(SubBlock.id == int(sb_id), Task.user_id == user.id)
            .first()
        )
        if not sub_block:
            return json.dumps({"error": f"Sub-block #{sb_id} not found"})

        action = str(args.get("action") or "update").lower()
        if action == "complete":
            res = reward_service.complete_sub_block(db, user.id, sub_block.id)
            if "error" in res:
                return json.dumps(res)
            ws_events.append(("block_completed", {
                "sub_block_id": sub_block.id,
                "task_completed": res.get("task_completed", False),
                "unlocked_theme": res.get("unlocked_theme"),
                "interest_vault_fact": res.get("interest_vault_fact"),
            }))
            return json.dumps(res)

        if action == "undo":
            sub_block.status = "pending"
            sub_block.completed_at = None
            if sub_block.task and sub_block.task.status == "completed":
                sub_block.task.status = "pending"
            db.commit()
            ws_events.append(("block_undone", {"sub_block_id": sub_block.id, "task_id": sub_block.task_id}))
            return json.dumps({"undone": True, "sub_block_id": sub_block.id})

        if action == "skip":
            sub_block.status = "skipped"
        if args.get("title"):
            sub_block.title = str(args["title"]).strip()[:255]
        if args.get("duration_minutes") is not None:
            sub_block.duration_minutes = max(5, min(480, int(args["duration_minutes"])))
        if args.get("scheduled_date"):
            parsed_d = parse_deadline_value(str(args["scheduled_date"]))
            if parsed_d:
                sub_block.scheduled_date = parsed_d.date()

        db.commit()
        db.refresh(sub_block)
        ws_events.append(("task_updated", {"task_id": sub_block.task_id, "sub_block_id": sub_block.id}))
        return json.dumps({
            "updated": True,
            "sub_block_id": sub_block.id,
            "title": sub_block.title,
            "duration_minutes": sub_block.duration_minutes,
            "scheduled_date": sub_block.scheduled_date.isoformat(),
            "status": sub_block.status,
        })

    if name == "complete_task":
        task = _resolve_task(db, user.id, args.get("task_id"))
        if not task:
            return json.dumps({"error": f"Task #{args.get('task_id')} not found"})
        now = utcnow_naive()
        task.status = "completed"
        for sb in task.sub_blocks or []:
            if sb.status == "pending":
                sb.status = "completed"
                sb.completed_at = now
        db.commit()
        ws_events.append(("task_updated", {"task_id": task.id, "title": task.title, "status": "completed"}))
        return json.dumps({
            "completed": True,
            "task_id": task.id,
            "title": task.title,
            "external_provider": task.external_provider,
            "external_id": task.external_id,
        })

    if name == "delete_task":
        task = _resolve_task(db, user.id, args.get("task_id"))
        if not task:
            return json.dumps({"error": f"Task #{args.get('task_id')} not found"})
        tid, title = task.id, task.title
        db.delete(task)
        db.commit()
        ws_events.append(("task_deleted", {"task_id": tid, "title": title}))
        return json.dumps({"deleted": True, "task_id": tid, "title": title})

    if name == "segment_task":
        raw_text = str(args.get("raw_text") or "").strip()
        deadline = None
        est_mins = args.get("estimated_minutes")
        existing = _resolve_task(db, user.id, args.get("task_id"))
        if not raw_text and existing:
            raw_text = existing.raw_source_text or existing.title
            deadline = existing.deadline
            est_mins = est_mins or int((existing.estimated_hours or 1.0) * 60)
        if not raw_text:
            return json.dumps({"error": "Provide raw_text or a valid task_id"})

        seg = ai_service.segment(
            SegmentationInput(
                raw_input=raw_text,
                deadline_timestamp=deadline,
                user_estimated_duration_minutes=int(est_mins) if est_mins else None,
                current_timestamp=datetime.now(),
            )
        )
        flat = seg.flattened_steps()[:6]
        applied = False
        if args.get("apply_to_task") and existing is not None:
            pending_blocks = [sb for sb in (existing.sub_blocks or []) if sb.status == "pending"]
            max_completed_seq = max(
                (sb.sequence for sb in (existing.sub_blocks or []) if sb.status != "pending"),
                default=0,
            )
            for sb in pending_blocks:
                db.delete(sb)
            db.flush()
            start_day = date.today()
            for offset, step in enumerate(flat, start=1):
                db.add(SubBlock(
                    task_id=existing.id,
                    sequence=max_completed_seq + offset,
                    title=step["action_title"][:255],
                    duration_minutes=step["estimated_minutes"],
                    scheduled_date=start_day,
                    status="pending",
                ))
            db.commit()
            applied = True
            ws_events.append(("task_updated", {"task_id": existing.id, "title": existing.title, "segmented": True}))

        return json.dumps({
            "task_title": seg.metadata.parsed_title,
            "total_duration_minutes": seg.metadata.total_estimated_minutes,
            "applied_to_task": applied,
            "steps": flat,
        })

    if name == "reschedule_day":
        task_id = args.get("task_id")
        new_deadline_str = args.get("new_deadline")
        updated_title = None
        if task_id and new_deadline_str:
            parsed_dt = parse_deadline_value(str(new_deadline_str))
            if parsed_dt:
                updated = task_service.update_task_deadline(db, int(task_id), user.id, parsed_dt)
                if updated:
                    updated_title = updated.title
        blocks_updated = task_service.recalculate_schedule(db, user.id, start_date=date.today())
        ws_events.append(("schedule_recalculated", {"blocks_updated": blocks_updated}))
        return json.dumps({
            "rescheduled": True,
            "updated_task": updated_title,
            "blocks_reflowed": blocks_updated,
        })

    if name == "toggle_focus_mode":
        from app.services import interrupt_service
        active = bool(args.get("is_active", True))
        duration = args.get("duration_minutes")
        row, _released = interrupt_service.set_focus_mode(
            db,
            account_id=user.id,
            is_active=active,
            duration_minutes=int(duration) if duration else None,
        )
        focus_mode.toggle_focus_mode(is_active=active, duration_minutes=int(duration) if duration else None)
        ws_events.append(("focus_mode_updated", {"is_active": row.on, "priority_boost": row.priority_boost}))
        return json.dumps({"is_active": row.on, "priority_boost": row.priority_boost})

    if name == "activate_burnout_shield":
        from app.services import interrupt_service
        row, _released = interrupt_service.set_focus_mode(
            db, account_id=user.id, is_active=True, duration_minutes=45
        )
        focus_mode.toggle_focus_mode(is_active=True, duration_minutes=45)
        ws_events.append(("focus_mode_updated", {"is_active": row.on, "burnout_shield": True}))
        return json.dumps({
            "burnout_shield_active": True,
            "focus_duration_minutes": 45,
            "priority_boost": row.priority_boost,
        })

    if name == "list_connected_services":
        statuses = {
            p: integration_service.get_integration_status(db, user.id, p)
            for p in ("google", "notion", "jira", "canvas")
        }
        return json.dumps({"services": statuses}, default=str)

    if name == "query_external_items":
        provider = str(args.get("provider") or "").lower()
        limit = max(1, min(20, int(args.get("limit", 8))))
        if provider == "notion":
            from app.services.notion_service import list_notion_pages_for_agent
            return json.dumps(await list_notion_pages_for_agent(db, user.id, limit=limit), default=str)
        if provider == "jira":
            from app.services.jira_service import search_jira_issues_for_agent
            return json.dumps(await search_jira_issues_for_agent(db, user.id, jql=args.get("jql"), limit=limit), default=str)
        if provider == "google":
            from app.services.google_service import list_google_items_for_agent
            return json.dumps(list_google_items_for_agent(db, user.id, limit=limit), default=str)
        return json.dumps({"error": f"Unsupported provider for live query: {provider}"})

    if name == "create_external_task":
        provider = str(args.get("provider") or "").lower()
        title = str(args.get("title") or "").strip()
        if not title:
            return json.dumps({"error": "title is required"})

        due_raw = args.get("due_date")
        due_dt = parse_deadline_value(str(due_raw)) if due_raw else None
        due_iso = due_dt.isoformat() if due_dt else (str(due_raw) if due_raw else None)
        notes = args.get("notes")

        if provider == "notion":
            from app.services.notion_service import create_notion_page
            res = await create_notion_page(db, user.id, title=title, due_iso=due_iso, tag=args.get("tag"))
        elif provider == "jira":
            from app.services.jira_service import create_jira_issue
            res = await create_jira_issue(
                db,
                user.id,
                summary=title,
                description=notes,
                due_iso=due_iso,
                project_key=args.get("project_key"),
                issue_type=args.get("issue_type") or "Task",
            )
        elif provider == "google_tasks":
            from app.services.google_service import create_google_task
            res = create_google_task(db, user.id, title=title, due_iso=due_iso, notes=notes)
        elif provider == "google_calendar":
            from app.services.google_service import create_google_calendar_event
            res = create_google_calendar_event(db, user.id, title=title, start_iso=due_iso, description=notes)
        else:
            return json.dumps({"error": f"Unsupported external provider: {provider}"})

        if res.get("success") and args.get("also_save_local", True):
            task = task_service.ingest_from_raw_text(
                db=db,
                user_id=user.id,
                raw_text=title,
                source_type=provider,
                deadline_override=due_dt,
                external_provider=provider,
                external_id=str(res.get("external_id") or "") or None,
                external_url=res.get("external_url"),
            )
            res["local_task_id"] = task.id
            ws_events.append((
                "task_ingested",
                {"task_id": task.id, "title": task.title, "pinch_score": task.pinch_score, "sub_block_count": len(task.sub_blocks)},
            ))
        return json.dumps(res, default=str)

    if name == "update_external_task":
        provider = str(args.get("provider") or "").lower()
        ext_id = str(args.get("external_id") or "").strip()
        linked_task = _resolve_task(db, user.id, args.get("task_id"))
        if not ext_id and linked_task:
            ext_id = str(linked_task.external_id or "")
        if not ext_id:
            return json.dumps({"error": "external_id or linked local task_id with external_id is required"})

        due_raw = args.get("due_date")
        due_dt = parse_deadline_value(str(due_raw)) if due_raw else None
        due_iso = due_dt.isoformat() if due_dt else (str(due_raw) if due_raw else None)

        if provider == "notion":
            from app.services.notion_service import update_notion_page
            res = await update_notion_page(
                db, user.id, page_id=ext_id,
                title=args.get("title"), due_iso=due_iso, completed=args.get("completed"),
            )
        elif provider == "jira":
            from app.services.jira_service import update_jira_issue
            target_status = args.get("status")
            if args.get("completed") is True and not target_status:
                target_status = "Done"
            res = await update_jira_issue(
                db, user.id, issue_key=ext_id,
                summary=args.get("title"), due_iso=due_iso, description=args.get("notes"), target_status=target_status,
            )
        elif provider == "google_tasks":
            from app.services.google_service import update_google_task
            res = update_google_task(
                db, user.id, external_id=ext_id,
                title=args.get("title"), due_iso=due_iso, notes=args.get("notes"), completed=args.get("completed"),
            )
        elif provider == "google_calendar":
            from app.services.google_service import update_google_calendar_event
            res = update_google_calendar_event(
                db, user.id, event_id=ext_id,
                title=args.get("title"), start_iso=due_iso, description=args.get("notes"),
            )
        else:
            return json.dumps({"error": f"Unsupported external provider: {provider}"})

        if res.get("success") and linked_task is not None:
            if args.get("title"):
                linked_task.title = str(args["title"]).strip()[:255]
            if due_dt:
                linked_task.deadline = due_dt
            if args.get("completed") is True or str(args.get("status") or "").lower() in {"done", "closed", "resolved"}:
                linked_task.status = "completed"
            db.commit()
            ws_events.append(("task_updated", {"task_id": linked_task.id, "title": linked_task.title, "status": linked_task.status}))

        return json.dumps(res, default=str)

    if name == "trigger_sync":
        provider = str(args.get("provider") or "all").lower()
        summary: dict[str, Any] = {}
        if provider in {"google", "all"}:
            try:
                from app.services.google_service import sync_google
                summary["google"] = sync_google(db, user.id)
            except Exception as exc:
                summary["google"] = {"success": False, "error": str(exc)}
        if provider in {"notion", "all"}:
            try:
                from app.services.notion_service import sync_notion
                summary["notion"] = await sync_notion(db, user.id)
            except Exception as exc:
                summary["notion"] = {"success": False, "error": str(exc)}
        if provider in {"jira", "all"}:
            try:
                from app.services.jira_service import sync_jira
                summary["jira"] = await sync_jira(db, user.id)
            except Exception as exc:
                summary["jira"] = {"success": False, "error": str(exc)}
        ws_events.append(("external_synced", {"provider": provider, "summary": summary}))
        return json.dumps(summary, default=str)

    return json.dumps({"error": f"Unknown tool: {name}"})
