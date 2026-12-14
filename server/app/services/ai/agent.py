"""Autonomous Track-2 Tool-Calling Agent Mode for DopaPal."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.state import StateLog
from app.models.task import Task
from app.models.user import User
from app.services import focus_mode, task_service
from app.services.ai.agent_tools import (
    AGENT_TOOLS,
    CONFIRMATION_REQUIRED_TOOLS,
    cancel_pending_action,
    create_pending_action,
    execute_confirmed_action,
    execute_tool_now,
    get_latest_pending_action,
    serialize_pending_action,
)
from app.services.ai.llm.nvidia_client import NvidiaUnavailableError
from app.services.ai.memory import MemoryEngine
from app.services.ai.schemas import SourceType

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
_CONFIRM_REPLY_RE = re.compile(
    r"^\s*(?:yes|y|yeah|yep|confirm|confirmed|approve|proceed|go ahead|do it|execute|ok|okay|sure|نعم|أكيد|اكيد|تأكيد|تاكيد|موافق|نفذ|نفّذ)\s*[!.]?\s*$",
    re.IGNORECASE,
)
_CANCEL_REPLY_RE = re.compile(
    r"^\s*(?:no|n|nope|cancel|abort|stop|nevermind|never mind|don't|dont|لا|إلغاء|الغاء|تراجع)\s*[!.]?\s*$",
    re.IGNORECASE,
)


@dataclass
class AgentResult:
    reply: str
    mode: str = "agent"
    tools_executed: list[str] = field(default_factory=list)
    ws_events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    memory_updates: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    pending_actions: list[dict[str, Any]] = field(default_factory=list)


def strip_tool_traces(text: str) -> str:
    """Remove raw JSON fences or trailing action objects from user-facing replies."""
    cleaned = _JSON_ACTION_FENCE_RE.sub("", text or "")
    cleaned = _TRAILING_ACTION_RE.sub("", cleaned)
    return cleaned.strip()


class AgentRunner:
    """Autonomous tool-calling agent executing workspace actions with safety confirmations."""

    def __init__(self, ai_service: Any, memory_engine: Optional[MemoryEngine] = None):
        self._ai = ai_service
        self._memory = memory_engine or MemoryEngine()

    def _build_system_prompt(self, db: Session, user: User, state_score: float, memory_summary: str) -> str:
        pending = (
            db.query(Task)
            .filter(Task.user_id == user.id, Task.status == "pending")
            .order_by(Task.pinch_score.desc())
            .limit(8)
            .all()
        )
        task_lines = [
            (
                f"- id={t.id} | {t.title} | deadline={t.deadline.strftime('%Y-%m-%d')} "
                f"| est={t.estimated_hours}h | pinch={round(t.pinch_score or 0, 1)}"
                + (f" | ext={t.external_provider}:{t.external_id}" if t.external_id else "")
            )
            for t in pending
        ]
        tasks_ctx = "\n".join(task_lines) if task_lines else "No pending tasks."
        focus_active = focus_mode.is_focus_mode_active()
        is_ar = (user.language or "en").lower().startswith("ar")

        return (
            "You are DopaPal, a warm, collaborative ADHD executive-function companion operating in Autonomous Agent Mode.\n"
            "Rules:\n"
            "1. Use tools proactively for task CRUD (query/create/edit/complete/segment/reschedule), Focus Mode / Burnout Shield, "
            "and connected services (Notion, Jira, Google Tasks & Calendar).\n"
            "2. Local edits/creations run immediately. Deleting tasks or creating/modifying external Notion/Jira/Google items triggers user confirmation: "
            "when a tool returns `requires_confirmation: true`, summarize the exact change concisely and ask the user to click Confirm or reply 'confirm'.\n"
            "3. Reply concisely in warm Markdown bullets + bold highlights + gentle encouragement. NEVER output Markdown tables or raw JSON blocks.\n"
            "4. Never guilt-trip or scold for missed days — reframe failure-neutrally around the smallest next micro-step.\n"
            f"5. Preferred UI language: {'Arabic' if is_ar else user.language or 'English'} (mirror the user's message language naturally).\n\n"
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
        pending_actions: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        if name in CONFIRMATION_REQUIRED_TOOLS:
            action = create_pending_action(db, user.id, name, args)
            serialized = serialize_pending_action(action)
            if pending_actions is not None:
                pending_actions.append(serialized)
            return json.dumps({
                "requires_confirmation": True,
                "action_id": action.id,
                "summary": action.summary,
                "status": "pending_user_confirmation",
            })

        return await execute_tool_now(
            name=name,
            args=args,
            db=db,
            user=user,
            ai_service=self._ai,
            ws_events=ws_events,
        )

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

    def _find_task_from_text(self, db: Session, user_id: int, text: str) -> Optional[Task]:
        id_match = re.search(r"(?:#|id\s*[=:]?\s*|task\s+)(\d+)", text, re.IGNORECASE)
        if id_match:
            task = db.query(Task).filter(Task.id == int(id_match.group(1)), Task.user_id == user_id).first()
            if task:
                return task
        lower = text.lower()
        for t in db.query(Task).filter(Task.user_id == user_id).order_by(Task.created_at.desc()).all():
            if t.title and t.title.lower() in lower:
                return t
        return None

    async def _deterministic_fallback(
        self,
        last_msg: str,
        db: Session,
        user: User,
        tools_executed: list[str],
        ws_events: list[tuple[str, dict[str, Any]]],
        pending_actions: list[dict[str, Any]],
    ) -> str:
        """Graceful rule-based tool execution when LLM is off or temporarily unavailable."""
        text = (last_msg or "").strip()
        lower = text.lower()
        is_ar = (user.language or "en").lower().startswith("ar") or bool(_AR_CHAR_RE.search(text))

        # 1. Burnout Shield / Focus Mode
        if any(k in lower for k in ("burnout shield", "focus mode", "overwhelmed", "burned out", "burnt out", "درع الإرهاق", "وضع التركيز", "مضغوط")):
            turn_off = any(k in lower for k in ("turn off", "disable", "stop focus", "أوقف", "إيقاف"))
            if "burnout" in lower or "overwhelmed" in lower or "درع" in lower or "مضغوط" in lower:
                await self._execute_tool("activate_burnout_shield", {"reason": text}, db, user, ws_events, pending_actions)
                tools_executed.append("activate_burnout_shield")
                return (
                    "تم تفعيل **درع الإرهاق** لمدة ٤٥ دقيقة مع تقليل الضوضاء الذهنية. خذ نفساً عميقاً وركز على خطوة واحدة صغيرة الآن."
                    if is_ar
                    else "Activated **Burnout Shield** for 45 minutes. Take a breath — let's shrink things down to one gentle, low-friction step."
                )
            await self._execute_tool("toggle_focus_mode", {"is_active": not turn_off}, db, user, ws_events, pending_actions)
            tools_executed.append("toggle_focus_mode")
            if is_ar:
                return f"تم {'إيقاف' if turn_off else 'تفعيل'} **وضع التركيز** بنجاح."
            return f"**Focus Mode** is now **{'off' if turn_off else 'active'}**."

        # 2. Delete task (staged for confirmation)
        if any(k in lower for k in ("delete task", "remove task", "احذف مهمة", "حذف المهمة")):
            target = self._find_task_from_text(db, user.id, text)
            if target:
                res = json.loads(await self._execute_tool(
                    "delete_task", {"task_id": target.id}, db, user, ws_events, pending_actions
                ))
                tools_executed.append("delete_task")
                return (
                    f"يرجى تأكيد إجراء الحذف: **{res['summary']}** (اضغط **Confirm** أو اكتب `نعم`)."
                    if is_ar
                    else f"Please confirm before I delete this: **{res['summary']}**. Click **Confirm** below or reply `confirm`."
                )

        # 3. Complete local task
        if any(k in lower for k in ("complete task", "mark task", "finish task", "أنهِ مهمة", "أكمل مهمة")):
            target = self._find_task_from_text(db, user.id, text)
            if target:
                await self._execute_tool("complete_task", {"task_id": target.id}, db, user, ws_events, pending_actions)
                tools_executed.append("complete_task")
                return (
                    f"تم إكمال **{target.title}** بنجاح! خطوة رائعة."
                    if is_ar
                    else f"Marked **{target.title}** as completed! Solid progress."
                )

        # 4. External service create / query
        if any(p in lower for p in ("notion", "jira", "google task", "calendar")):
            provider = (
                "notion" if "notion" in lower
                else "jira" if "jira" in lower
                else "google_calendar" if "calendar" in lower
                else "google_tasks"
            )
            if any(k in lower for k in ("create ", "add ", "new ", "schedule ")):
                cleaned_title = re.sub(
                    r"^(?:please\s+)?(?:create|add|new|schedule)\s+(?:a\s+)?(?:notion|jira|google\s+tasks?|google\s+calendar|calendar)\s+(?:task|issue|page|event|item)?\s*(?:called|named|for|:)?\s*",
                    "",
                    text,
                    flags=re.IGNORECASE,
                ).strip() or text
                res = json.loads(await self._execute_tool(
                    "create_external_task",
                    {"provider": provider, "title": cleaned_title},
                    db,
                    user,
                    ws_events,
                    pending_actions,
                ))
                tools_executed.append("create_external_task")
                return f"Ready to proceed when you are: **{res['summary']}**. Click **Confirm** below or reply `confirm`."

            if any(k in lower for k in ("list ", "show ", "check ", "what ", "query ")):
                query_provider = "google" if provider.startswith("google") else provider
                await self._execute_tool("query_external_items", {"provider": query_provider, "limit": 6}, db, user, ws_events, pending_actions)
                tools_executed.append("query_external_items")
                return f"Checked live items from **{query_provider.title()}**. Ask me if you'd like to import or update any item!"

        # 5. Reschedule / Reflow
        if any(k in lower for k in ("reschedule", "reflow", "recalculate", "missed block", "أعد جدولة", "إعادة جدولة")):
            res = json.loads(await self._execute_tool("reschedule_day", {}, db, user, ws_events, pending_actions))
            tools_executed.append("reschedule_day")
            count = res.get("blocks_reflowed", 0)
            return (
                f"تمت إعادة توزيع **{count}** جلسات بهدوء دون أي ضغط."
                if is_ar
                else f"Quietly reflowed **{count}** sub-block{'s' if count != 1 else ''} across your upcoming days — zero guilt, clean slate."
            )

        # 6. Query tasks
        if any(k in lower for k in ("my tasks", "what tasks", "show tasks", "list tasks", "what should i focus", "pending tasks", "مهامي", "ما هي مهامي")):
            data = json.loads(await self._execute_tool("query_tasks", {"status": "pending", "limit": 5}, db, user, ws_events, pending_actions))
            tools_executed.append("query_tasks")
            items = data.get("tasks", [])
            if not items:
                return "لا توجد مهام معلّقة حالياً!" if is_ar else "You have **0 pending tasks** right now!"
            bullets = "\n".join(f"- **{item['title']}** (#{item['id']}, {item['pending_blocks']} steps left)" for item in items[:4])
            return (
                f"أهم مهامك الآن:\n{bullets}"
                if is_ar
                else f"Here are your top active targets right now:\n{bullets}"
            )

        # 7. Create task if message looks like an actionable obligation
        looks_like_task = (
            any(k in lower for k in ("add task", "create task", "remind me", "need to", "have to", "must ", "deadline", "by ", "ساعتين", "غداً", "أضف", "لازم"))
            or len(text.split()) >= 5
        )
        if looks_like_task and text:
            res = json.loads(await self._execute_tool("create_task", {"task_text": text}, db, user, ws_events, pending_actions))
            tools_executed.append("create_task")
            title = res.get("title", text)
            blocks = res.get("sub_block_count", 1)
            return (
                f"تمت إضافة **{title}** وتقسيمها إلى **{blocks}** جلسة تركيز."
                if is_ar
                else f"Got it! I added **{title}** ({blocks} focus block{'s' if blocks != 1 else ''}) to your schedule."
            )

        return (
            "أنا هنا لمساعدتك. أخبرني بأي مهمة تريد إضافتها أو تعديلها أو مزامنتها مع Notion / Jira / Google."
            if is_ar
            else "I'm ready whenever you are. Ask me to add, edit, or delete tasks, split a task into steps, or manage items in Notion, Jira, and Google."
        )

    async def _handle_pending_confirmation_reply(
        self,
        last_msg: str,
        db: Session,
        user: User,
        ws_events: list[tuple[str, dict[str, Any]]],
        memory_updates: list[dict[str, Any]],
    ) -> Optional[AgentResult]:
        open_action = get_latest_pending_action(db, user.id)
        if not open_action:
            return None

        is_ar = (user.language or "en").lower().startswith("ar") or bool(_AR_CHAR_RE.search(last_msg or ""))
        if _CONFIRM_REPLY_RE.match(last_msg or ""):
            result_data = await execute_confirmed_action(
                db=db,
                user=user,
                action=open_action,
                ai_service=self._ai,
                ws_events=ws_events,
            )
            ok = open_action.status == "executed"
            if ok:
                reply = (
                    f"تم تنفيذ الإجراء بنجاح: **{open_action.summary}**."
                    if is_ar
                    else f"Done! Executed: **{open_action.summary}**."
                )
            else:
                err = result_data.get("error", "Unknown error")
                reply = (
                    f"تعذر تنفيذ الإجراء ({open_action.summary}): {err}"
                    if is_ar
                    else f"Couldn't complete **{open_action.summary}**: {err}"
                )
            return AgentResult(
                reply=reply,
                mode="agent",
                tools_executed=[open_action.tool_name],
                ws_events=ws_events,
                memory_updates=memory_updates,
                pending_actions=[serialize_pending_action(open_action)],
            )

        if _CANCEL_REPLY_RE.match(last_msg or ""):
            cancel_pending_action(db, open_action)
            reply = (
                f"تم إلغاء الإجراء: **{open_action.summary}**."
                if is_ar
                else f"Cancelled: **{open_action.summary}**. Nothing was changed."
            )
            return AgentResult(
                reply=reply,
                mode="agent",
                tools_executed=[],
                ws_events=[],
                memory_updates=memory_updates,
                pending_actions=[serialize_pending_action(open_action)],
            )

        return None

    async def run(
        self,
        messages: list[dict[str, str]],
        db: Session,
        user: User,
    ) -> AgentResult:
        """Execute a multi-step agent turn with tool calling, confirmations, and continuous memory."""
        last_msg = messages[-1]["content"] if messages else ""
        memory_updates = self._memory.extract_and_persist(db, user, last_msg)
        memory_summary = self._memory.format_for_prompt(db, user.id)

        ws_events: list[tuple[str, dict[str, Any]]] = []
        pending_actions: list[dict[str, Any]] = []

        handled_confirmation = await self._handle_pending_confirmation_reply(
            last_msg, db, user, ws_events, memory_updates
        )
        if handled_confirmation is not None:
            return handled_confirmation

        latest_state = (
            db.query(StateLog)
            .filter(StateLog.user_id == user.id)
            .order_by(StateLog.date.desc())
            .first()
        )
        state_score = float(latest_state.computed_state_score) if latest_state else 75.0
        tools_executed: list[str] = []

        if not self._ai._options.use_llm or not self._ai._llm_client:
            reply = await self._deterministic_fallback(
                last_msg, db, user, tools_executed, ws_events, pending_actions
            )
            return AgentResult(
                reply=reply,
                mode="agent",
                tools_executed=tools_executed,
                ws_events=ws_events,
                memory_updates=memory_updates,
                pending_actions=pending_actions,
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
                    tool_output = await self._execute_tool(
                        t_name, t_args, db, user, ws_events, pending_actions
                    )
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
                if pending_actions:
                    final_reply = f"Please confirm before I proceed: **{pending_actions[0]['summary']}**."
                else:
                    final_reply = "Done! I updated your workspace."

            return AgentResult(
                reply=strip_tool_traces(final_reply),
                mode="agent",
                tools_executed=tools_executed,
                ws_events=ws_events,
                memory_updates=memory_updates,
                pending_actions=pending_actions,
            )
        except (NvidiaUnavailableError, Exception) as exc:
            logger.warning("Agent LLM failed (%s); falling back deterministically", exc)
            reply = await self._deterministic_fallback(
                last_msg, db, user, tools_executed, ws_events, pending_actions
            )
            return AgentResult(
                reply=reply,
                mode="agent",
                tools_executed=tools_executed,
                ws_events=ws_events,
                memory_updates=memory_updates,
                pending_actions=pending_actions,
            )
