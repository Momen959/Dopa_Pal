"""Tool definitions, local/external CRUD executors, and confirmation queue for DopaPal Agent."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

import dateparser
from sqlalchemy.orm import Session

from app.models.memory import PendingAgentAction
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import focus_mode, integration_service, reward_service, task_service
from app.services.ai.schemas import SegmentationInput, SourceType

logger = logging.getLogger(__name__)

CONFIRMATION_REQUIRED_TOOLS: frozenset[str] = frozenset({
    "delete_task",
    "create_external_task",
    "update_external_task",
})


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


def serialize_pending_action(action: PendingAgentAction) -> dict[str, Any]:
    return {
        "id": action.id,
        "tool_name": action.tool_name,
        "summary": action.summary,
        "arguments": action.arguments_json or {},
        "preview": action.preview_json or {},
        "status": action.status,
        "result": action.result_json,
        "created_at": action.created_at.isoformat() if action.created_at else None,
        "resolved_at": action.resolved_at.isoformat() if action.resolved_at else None,
    }


AGENT_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "query_tasks",
            "description": "Inspect the user's current dopaPal tasks, deadlines, PINCH scores, external links, and sub-blocks.",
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
            "name": "create_task",
            "description": "Parse and create a new local task immediately with automatic sub-block chunking and PINCH scoring.",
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
            "description": "Check connection status and expiration for Google, Notion, Jira, and Canvas.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_external_items",
            "description": "Read live tasks/issues/events directly from connected Notion, Jira, or Google without modifying them.",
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
) -> PendingAgentAction:
    summary, preview = _build_action_summary(tool_name, args, db, user_id)
    action = PendingAgentAction(
        id=str(uuid.uuid4()),
        user_id=user_id,
        tool_name=tool_name,
        summary=summary[:500],
        arguments_json=dict(args),
        preview_json=preview,
        status="pending",
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return action


def get_latest_pending_action(db: Session, user_id: int) -> Optional[PendingAgentAction]:
    return (
        db.query(PendingAgentAction)
        .filter(PendingAgentAction.user_id == user_id, PendingAgentAction.status == "pending")
        .order_by(PendingAgentAction.created_at.desc())
        .first()
    )


async def execute_confirmed_action(
    db: Session,
    user: User,
    action: PendingAgentAction,
    ai_service: Any,
    ws_events: list[tuple[str, dict[str, Any]]],
) -> dict[str, Any]:
    """Execute a previously staged confirmation-gated tool and persist its resolution."""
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


def cancel_pending_action(db: Session, action: PendingAgentAction) -> PendingAgentAction:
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
        query = db.query(Task).filter(Task.user_id == user.id)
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

    if name == "create_task":
        raw_text = str(args.get("task_text") or "").strip()
        if not raw_text:
            return json.dumps({"error": "task_text is required"})
        task = task_service.ingest_from_raw_text(
            db=db,
            user_id=user.id,
            raw_text=raw_text,
            source_type=SourceType.ASSISTANT.value,
        )
        ws_events.append((
            "task_ingested",
            {
                "task_id": task.id,
                "title": task.title,
                "pinch_score": task.pinch_score,
                "sub_block_count": len(task.sub_blocks),
            },
        ))
        return json.dumps({
            "created": True,
            "task_id": task.id,
            "title": task.title,
            "deadline": task.deadline.isoformat(),
            "estimated_hours": task.estimated_hours,
            "sub_block_count": len(task.sub_blocks),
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
        active = bool(args.get("is_active", True))
        duration = args.get("duration_minutes")
        state = focus_mode.toggle_focus_mode(is_active=active, duration_minutes=int(duration) if duration else None)
        ws_events.append(("focus_mode_updated", {"is_active": state.is_active, "priority_boost": state.priority_boost}))
        return json.dumps({"is_active": state.is_active, "priority_boost": state.priority_boost})

    if name == "activate_burnout_shield":
        state = focus_mode.toggle_focus_mode(is_active=True, duration_minutes=45)
        ws_events.append(("focus_mode_updated", {"is_active": state.is_active, "burnout_shield": True}))
        return json.dumps({
            "burnout_shield_active": True,
            "focus_duration_minutes": 45,
            "priority_boost": state.priority_boost,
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
