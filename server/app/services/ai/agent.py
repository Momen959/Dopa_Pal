"""Autonomous Track-2 Tool-Calling Agent Mode for DopaPal."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Optional

import dateparser
from sqlalchemy.orm import Session

from app.models.state import StateLog
from app.models.task import Task
from app.models.user import User
from app.services import focus_mode, task_service
from app.services.ai.llm.nvidia_client import NvidiaUnavailableError
from app.services.ai.memory import MemoryEngine
from app.services.ai.schemas import SegmentationInput, SourceType

logger = logging.getLogger(__name__)

_JSON_ACTION_FENCE_RE = re.compile(
    r"```(?:json)?\s*(\{[\s\S]*?\"(?:action|create_task)\"[\s\S]*?\})\s*```",
    re.IGNORECASE,
)
_TRAILING_ACTION_RE = re.compile(
    r"(\{[\s\n]*\"action\"[\s\n]*:[\s\n]*\"create_task\"[\s\S]*?\})\s*$",
    re.IGNORECASE,
)
_AR_CHAR_RE = re.compile(r"[\u0600-\u06FF]")


AGENT_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "query_tasks",
            "description": "Inspect the user's current tasks, deadlines, PINCH scores, and sub-blocks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["pending", "completed", "all"], "default": "pending"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_task",
            "description": "Parse and create a new task with automatic sub-block chunking and PINCH scoring.",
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
            "name": "segment_task",
            "description": "Generate low-friction Fog-of-War micro-steps for an overwhelming or messy task.",
            "parameters": {
                "type": "object",
                "properties": {
                    "raw_text": {"type": "string", "description": "Chaotic task description to break into concrete physical first steps."},
                    "task_id": {"type": "integer", "description": "Optional existing task ID to segment."},
                    "estimated_minutes": {"type": "integer", "minimum": 10, "maximum": 1200},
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
                "properties": {
                    "reason": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "trigger_sync",
            "description": "Sync external integrations (Google, Notion, Jira, or all connected providers).",
            "parameters": {
                "type": "object",
                "properties": {
                    "provider": {"type": "string", "enum": ["google", "notion", "jira", "all"], "default": "all"},
                },
            },
        },
    },
]


@dataclass
class AgentResult:
    reply: str
    mode: str = "agent"
    tools_executed: list[str] = field(default_factory=list)
    ws_events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    memory_updates: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)


def strip_tool_traces(text: str) -> str:
    """Remove raw JSON fences or trailing action objects from user-facing replies."""
    cleaned = _JSON_ACTION_FENCE_RE.sub("", text or "")
    cleaned = _TRAILING_ACTION_RE.sub("", cleaned)
    return cleaned.strip()


def _parse_deadline_value(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return dateparser.parse(value, settings={"PREFER_DATES_FROM": "future"})


class AgentRunner:
    """Autonomous tool-calling agent executing real workspace actions over DopaPal services."""

    def __init__(self, ai_service: Any, memory_engine: Optional[MemoryEngine] = None):
        self._ai = ai_service
        self._memory = memory_engine or MemoryEngine()

    def _build_system_prompt(self, db: Session, user: User, state_score: float, memory_summary: str) -> str:
        pending = (
            db.query(Task)
            .filter(Task.user_id == user.id, Task.status == "pending")
            .order_by(Task.pinch_score.desc())
            .limit(6)
            .all()
        )
        task_lines = [
            f"- id={t.id} | {t.title} | deadline={t.deadline.strftime('%Y-%m-%d')} | est={t.estimated_hours}h | pinch={round(t.pinch_score or 0, 1)}"
            for t in pending
        ]
        tasks_ctx = "\n".join(task_lines) if task_lines else "No pending tasks."
        focus_active = focus_mode.is_focus_mode_active()
        is_ar = (user.language or "en").lower().startswith("ar")

        return (
            "You are DopaPal, a warm, collaborative ADHD executive-function companion operating in Track-2 Autonomous Agent Mode.\n"
            "Rules:\n"
            "1. Use tools proactively whenever the user asks to view tasks, create/segment tasks, reschedule/reflow, toggle Focus Mode / Burnout Shield, or sync Google/Notion/Jira.\n"
            "2. Reply concisely in warm Markdown bullets + bold highlights + gentle encouragement. NEVER output Markdown tables or raw JSON blocks.\n"
            "3. Never guilt-trip or scold for missed days — reframe failure-neutrally around the smallest next micro-step.\n"
            f"4. Preferred UI language: {'Arabic' if is_ar else user.language or 'English'} (mirror the user's message language naturally).\n\n"
            f"LIVE USER CONTEXT:\n"
            f"- Name: {user.name}\n"
            f"- Wake preference: {user.wake_time_pref}\n"
            f"- Current state_score: {round(state_score, 1)}/100 ({'focused' if state_score >= 50 else 'chill / low-energy'})\n"
            f"- Focus Mode active: {focus_active}\n"
            f"- Pending Tasks:\n{tasks_ctx}\n"
            f"- Long-term User Memory:\n{memory_summary}\n"
        )

    async def _execute_tool(
        self,
        name: str,
        args: dict[str, Any],
        db: Session,
        user: User,
        ws_events: list[tuple[str, dict[str, Any]]],
    ) -> str:
        if name == "query_tasks":
            status_filter = args.get("status", "pending")
            limit = max(1, min(20, int(args.get("limit", 8))))
            query = db.query(Task).filter(Task.user_id == user.id)
            if status_filter in {"pending", "completed"}:
                query = query.filter(Task.status == status_filter)
            rows = query.order_by(Task.pinch_score.desc()).limit(limit).all()
            payload = [
                {
                    "id": t.id,
                    "title": t.title,
                    "status": t.status,
                    "deadline": t.deadline.isoformat() if t.deadline else None,
                    "estimated_hours": t.estimated_hours,
                    "pinch_score": t.pinch_score,
                    "pending_blocks": sum(1 for sb in (t.sub_blocks or []) if sb.status == "pending"),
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

        if name == "segment_task":
            raw_text = str(args.get("raw_text") or "").strip()
            deadline = None
            est_mins = args.get("estimated_minutes")
            if not raw_text and args.get("task_id"):
                existing = db.query(Task).filter(Task.id == int(args["task_id"]), Task.user_id == user.id).first()
                if existing:
                    raw_text = existing.raw_source_text or existing.title
                    deadline = existing.deadline
                    est_mins = est_mins or int((existing.estimated_hours or 1.0) * 60)
            if not raw_text:
                return json.dumps({"error": "Provide raw_text or a valid task_id"})
            seg = self._ai.segment(
                SegmentationInput(
                    raw_input=raw_text,
                    deadline_timestamp=deadline,
                    user_estimated_duration_minutes=int(est_mins) if est_mins else None,
                    current_timestamp=datetime.now(),
                )
            )
            return json.dumps({
                "task_title": seg.task_title,
                "total_duration_minutes": seg.total_duration_minutes,
                "steps": [
                    {
                        "step_id": s.step_id,
                        "action_title": s.action_title,
                        "estimated_minutes": s.estimated_minutes,
                        "behavioral_tip": s.behavioral_tip,
                        "is_fogged": s.is_fogged,
                    }
                    for s in seg.micro_steps[:6]
                ],
            })

        if name == "reschedule_day":
            task_id = args.get("task_id")
            new_deadline_str = args.get("new_deadline")
            updated_title = None
            if task_id and new_deadline_str:
                parsed_dt = _parse_deadline_value(str(new_deadline_str))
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
            return json.dumps({
                "is_active": state.is_active,
                "priority_boost": state.priority_boost,
            })

        if name == "activate_burnout_shield":
            state = focus_mode.toggle_focus_mode(is_active=True, duration_minutes=45)
            ws_events.append(("focus_mode_updated", {"is_active": state.is_active, "burnout_shield": True}))
            return json.dumps({
                "burnout_shield_active": True,
                "focus_duration_minutes": 45,
                "priority_boost": state.priority_boost,
            })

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
            return json.dumps(summary, default=str)

        return json.dumps({"error": f"Unknown tool: {name}"})

    def _intercept_legacy_json_action(
        self,
        reply: str,
        db: Session,
        user: User,
        tools_executed: list[str],
        ws_events: list[tuple[str, dict[str, Any]]],
    ) -> str:
        """Handle small models that emit a ```json {"action":"create_task"}``` block instead of tool_calls."""
        match = _JSON_ACTION_FENCE_RE.search(reply or "") or _TRAILING_ACTION_RE.search(reply or "")
        if not match:
            return strip_tool_traces(reply)

        try:
            payload = json.loads(match.group(1))
            task_text = str(payload.get("task_text") or "").strip()
            if task_text:
                task = task_service.ingest_from_raw_text(
                    db=db,
                    user_id=user.id,
                    raw_text=task_text,
                    source_type=SourceType.ASSISTANT.value,
                )
                tools_executed.append("create_task")
                ws_events.append((
                    "task_ingested",
                    {
                        "task_id": task.id,
                        "title": task.title,
                        "pinch_score": task.pinch_score,
                        "sub_block_count": len(task.sub_blocks),
                    },
                ))
                cleaned = strip_tool_traces(reply.replace(match.group(0), ""))
                return cleaned or (
                    f"Got it! I added **{task.title}** "
                    f"({len(task.sub_blocks)} focus block{'s' if len(task.sub_blocks) != 1 else ''}) to your schedule."
                )
        except Exception as exc:
            logger.warning("Failed processing inline create_task block: %s", exc)
        return strip_tool_traces(reply)

    async def _deterministic_fallback(
        self,
        last_msg: str,
        db: Session,
        user: User,
        tools_executed: list[str],
        ws_events: list[tuple[str, dict[str, Any]]],
    ) -> str:
        """Graceful rule-based tool execution when LLM is off or temporarily unavailable."""
        text = (last_msg or "").strip()
        lower = text.lower()
        is_ar = (user.language or "en").lower().startswith("ar") or bool(_AR_CHAR_RE.search(text))

        # 1. Burnout Shield / Focus Mode
        if any(k in lower for k in ("burnout shield", "focus mode", "overwhelmed", "burned out", "burnt out", "درع الإرهاق", "وضع التركيز", "مضغوط")):
            turn_off = any(k in lower for k in ("turn off", "disable", "stop focus", "أوقف", "إيقاف"))
            if "burnout" in lower or "overwhelmed" in lower or "درع" in lower or "مضغوط" in lower:
                await self._execute_tool("activate_burnout_shield", {"reason": text}, db, user, ws_events)
                tools_executed.append("activate_burnout_shield")
                return (
                    "تم تفعيل **درع الإرهاق** لمدة ٤٥ دقيقة مع تقليل الضوضاء الذهنية. خذ نفساً عميقاً وركز على خطوة واحدة صغيرة الآن."
                    if is_ar
                    else "Activated **Burnout Shield** for 45 minutes. Take a breath — let's shrink things down to one gentle, low-friction step."
                )
            await self._execute_tool("toggle_focus_mode", {"is_active": not turn_off}, db, user, ws_events)
            tools_executed.append("toggle_focus_mode")
            if is_ar:
                return f"تم {'إيقاف' if turn_off else 'تفعيل'} **وضع التركيز** بنجاح."
            return f"**Focus Mode** is now **{'off' if turn_off else 'active'}**."

        # 2. Reschedule / Reflow
        if any(k in lower for k in ("reschedule", "reflow", "recalculate", "missed block", "أعد جدولة", "إعادة جدولة")):
            res = json.loads(await self._execute_tool("reschedule_day", {}, db, user, ws_events))
            tools_executed.append("reschedule_day")
            count = res.get("blocks_reflowed", 0)
            return (
                f"تمت إعادة توزيع **{count}** جلسات بهدوء دون أي ضغط."
                if is_ar
                else f"Quietly reflowed **{count}** sub-block{'s' if count != 1 else ''} across your upcoming days — zero guilt, clean slate."
            )

        # 3. Query tasks
        if any(k in lower for k in ("my tasks", "what tasks", "show tasks", "list tasks", "what should i focus", "pending tasks", "مهامي", "ما هي مهامي")):
            data = json.loads(await self._execute_tool("query_tasks", {"status": "pending", "limit": 5}, db, user, ws_events))
            tools_executed.append("query_tasks")
            items = data.get("tasks", [])
            if not items:
                return "لا توجد مهام معلّقة حالياً!" if is_ar else "You have **0 pending tasks** right now!"
            bullets = "\n".join(f"- **{item['title']}** ({item['pending_blocks']} steps left)" for item in items[:4])
            return (
                f"أهم مهامك الآن:\n{bullets}"
                if is_ar
                else f"Here are your top active targets right now:\n{bullets}"
            )

        # 4. Create task if message looks like an actionable obligation
        looks_like_task = (
            any(k in lower for k in ("add task", "create task", "remind me", "need to", "have to", "must ", "deadline", "by ", "ساعتين", "غداً", "أضف", "لازم"))
            or len(text.split()) >= 5
        )
        if looks_like_task and text:
            res = json.loads(await self._execute_tool("create_task", {"task_text": text}, db, user, ws_events))
            tools_executed.append("create_task")
            title = res.get("title", text)
            blocks = res.get("sub_block_count", 1)
            return (
                f"تمت إضافة **{title}** وتقسيمها إلى **{blocks}** جلسة تركيز."
                if is_ar
                else f"Got it! I added **{title}** ({blocks} focus block{'s' if blocks != 1 else ''}) to your schedule."
            )

        return (
            "أنا هنا لمساعدتك. أخبرني بأي مهمة تريد إضافتها أو قل: أعد جدولة يومي / فعّل وضع التركيز."
            if is_ar
            else "I'm ready whenever you are. Share a task + deadline to break it into steps, or ask me to reschedule or activate Focus Mode."
        )

    async def run(
        self,
        messages: list[dict[str, str]],
        db: Session,
        user: User,
    ) -> AgentResult:
        """Execute a multi-step agent turn with tool calling and continuous memory."""
        last_msg = messages[-1]["content"] if messages else ""
        memory_updates = self._memory.extract_and_persist(db, user, last_msg)
        memory_summary = self._memory.format_for_prompt(db, user.id)

        latest_state = (
            db.query(StateLog)
            .filter(StateLog.user_id == user.id)
            .order_by(StateLog.date.desc())
            .first()
        )
        state_score = float(latest_state.computed_state_score) if latest_state else 75.0

        tools_executed: list[str] = []
        ws_events: list[tuple[str, dict[str, Any]]] = []

        if not self._ai._options.use_llm or not self._ai._llm_client:
            reply = await self._deterministic_fallback(last_msg, db, user, tools_executed, ws_events)
            return AgentResult(
                reply=reply,
                mode="agent",
                tools_executed=tools_executed,
                ws_events=ws_events,
                memory_updates=memory_updates,
            )

        system_prompt = self._build_system_prompt(db, user, state_score, memory_summary)
        convo: list[dict[str, Any]] = [dict(m) for m in messages]
        llm = self._ai._llm_client

        try:
            final_reply = ""
            for _step in range(4):
                resp = llm.chat_with_tools(
                    messages=convo,
                    system_prompt=system_prompt,
                    tools=AGENT_TOOLS,
                )
                tool_calls = resp.get("tool_calls") or []
                content = resp.get("content") or ""

                if not tool_calls:
                    final_reply = self._intercept_legacy_json_action(
                        content,
                        db,
                        user,
                        tools_executed,
                        ws_events,
                    )
                    break

                # Append assistant message + execute each requested tool
                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": content or "",
                    "tool_calls": [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {
                                "name": tc["name"],
                                "arguments": json.dumps(tc.get("arguments", {})),
                            },
                        }
                        for tc in tool_calls
                    ],
                }
                convo.append(assistant_msg)

                for tc in tool_calls:
                    t_name = tc["name"]
                    t_args = tc.get("arguments") or {}
                    tool_output = await self._execute_tool(t_name, t_args, db, user, ws_events)
                    tools_executed.append(t_name)
                    convo.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "name": t_name,
                        "content": tool_output,
                    })
            else:
                final_reply = llm.chat(
                    messages=convo[-4:],
                    system_prompt=system_prompt,
                    max_tokens=512,
                )

            if not final_reply:
                final_reply = "Done! I updated your workspace."

            return AgentResult(
                reply=strip_tool_traces(final_reply),
                mode="agent",
                tools_executed=tools_executed,
                ws_events=ws_events,
                memory_updates=memory_updates,
            )
        except (NvidiaUnavailableError, Exception) as exc:
            logger.warning("Agent LLM failed (%s); falling back deterministically", exc)
            reply = await self._deterministic_fallback(last_msg, db, user, tools_executed, ws_events)
            return AgentResult(
                reply=reply,
                mode="agent",
                tools_executed=tools_executed,
                ws_events=ws_events,
                memory_updates=memory_updates,
            )
