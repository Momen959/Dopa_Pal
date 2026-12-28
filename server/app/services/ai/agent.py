"""Autonomous Track-2 Tool-Calling Agent Mode for DopaPal."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.memory import TaskDraft
from app.models.state import StateLog
from app.models.task import Task
from app.models.user import User
from app.services import focus_mode, task_service
from app.services.ai.agent_tools import (
    AGENT_TOOLS,
    cancel_pending_action,
    create_pending_action,
    execute_confirmed_action,
    execute_tool_now,
    get_latest_pending_action,
    serialize_pending_action,
    tool_requires_confirmation,
)
from app.services.draft_service import confirm_draft, create_draft, discard_draft, serialize_draft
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
_KNOWN_TOOL_NAMES: frozenset[str] = frozenset(
    t["function"]["name"] for t in AGENT_TOOLS if isinstance(t, dict) and "function" in t
)
_INLINE_TOOL_JSON_RE = re.compile(
    r"```(?:json)?\s*(\{[\s\S]*?\"(?:name|tool)\"[\s\S]*?\})\s*```",
    re.IGNORECASE,
)
_CONTEXTUAL_TASK_REF_RE = re.compile(
    r"\b(?:this|that|it|above|previous)\b.*?\b(?:task|event|class|meeting|reminder|item|todo)\b"
    r"|\b(?:make|create|add|turn|convert|save|schedule)\s+(?:a\s+)?(?:task|reminder)\s+(?:for|from|of)\s+(?:this|that|it)\b"
    r"|\b(?:turn|convert)\s+(?:this|that|it)\s+into\s+a\s+task\b"
    r"|\b(?:أضف|اعمل|حوّل|حول)\s+(?:هذا|هذه|ذلك|ده|دي)\s+(?:كمهمة|إلى مهمة|مهمة)\b",
    re.IGNORECASE,
)
_GREETING_ONLY_RE = re.compile(
    r"^\s*(?:hi|hello|hey|yo|hiya|good\s+(?:morning|afternoon|evening)|thanks|thank\s+you|thx|bye|goodbye|how\s+are\s+you|who\s+are\s+you|what\s+can\s+you\s+do|مرحبا|مرحباً|أهلا|أهلاً|سلام|السلام\s+عليكم|شكرا|شكراً|كيف\s+حالك)\s*[!?.؟]*\s*$",
    re.IGNORECASE,
)
_EXPLICIT_CREATE_RE = re.compile(
    r"(?:"
    r"\b(?:add|create|make)\s+(?:(?:a|an|this|that|my|new)\s+)?(?:\w+\s+){0,2}task\b"
    r"|\b(?:make|turn|convert)\s+(?:that|this|it)\s+(?:a|into\s+a)\s+task\b"
    r"|\bnew\s+task\b"
    r"|\bremind\s+me\s+to\b"
    r"|\bremember\s+to\b"
    r"|\bremember\s+(?:a\s+)?task\b"
    r"|(?:^|[.!?]\s+)(?:please\s+)?(?:add|create)\s+(?!me\b|to\s+my\s+day\s+notes\b)(?=[A-Z0-9\u0600-\u06FF])"
    r"|أضف\s+مهمة|اعمل\s+مهمة|حوّلها\s+لمهمة|حولها\s+لمهمة|ضيف\s+مهمة|فكرني\s+ب"
    r")",
    re.IGNORECASE,
)
_EXPLICIT_ACTION_RE = re.compile(
    r"\b(?:"
    r"add\s+(?:a\s+)?task|create\s+(?:a\s+)?task|make\s+(?:a\s+)?task|new\s+task|remind\s+me|remember\s+to|remember\s+(?:a\s+)?task|"
    r"my\s+tasks|pending\s+tasks|show\s+tasks|list\s+tasks|what\s+(?:are|is)\s+my\s+tasks?|"
    r"what\s+should\s+i\s+(?:do|focus)|what(?:'s|\s+is)\s+left\s+today|how\s+much\s+energy|"
    r"edit\s+task|update\s+task|rename\s+task|change\s+task|"
    r"complete\s+task|finish\s+task|mark\s+task|"
    r"delete\s+task|remove\s+task|"
    r"split\s+task|break\s+down|segment\s+task|too\s+big|"
    r"merge\s+tasks?|combine\s+tasks?|"
    r"move\s+task|reschedule|reflow|recalculate|"
    r"pending\s+proposals?|"
    r"focus\s+mode|burnout\s+shield|overwhelmed|burned\s+out|burnt\s+out|"
    r"sync\s+(?:my\s+)?(?:notion|jira|google|calendar|tasks|all|services|integrations)|"
    r"connected\s+services|integration\s+status|"
    r"(?:create|add|new|schedule|list|show|check|update|complete|close)\s+(?:a\s+|my\s+)?(?:notion|jira|google\s+tasks?|google\s+calendar|calendar)|"
    r"أضف\s+مهمة|اعمل\s+مهمة|مهامي|ما\s+هي\s+مهامي|تعديل\s+مهمة|أنهِ\s+مهمة|أكمل\s+مهمة|"
    r"احذف\s+مهمة|حذف\s+المهمة|أعد\s+جدولة|إعادة\s+جدولة|وضع\s+التركيز|درع\s+الإرهاق|مزامنة|إيه\s+اللي\s+فاضل|كبير\s+قوي"
    r")\b",
    re.IGNORECASE,
)
_TOOL_LEAK_RE = re.compile(
    r"(?:`(?:" + "|".join(sorted(_KNOWN_TOOL_NAMES)) + r")`|using\s+the\s+(?:" + "|".join(sorted(_KNOWN_TOOL_NAMES)) + r")\s+(?:function|tool))",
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
    pending_drafts: list[dict[str, Any]] = field(default_factory=list)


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

    def _build_tool_system_prompt(self, db: Session, user: User) -> str:
        """Compact, action-first system prompt optimized for reliable tool_calls on both local & cloud LLMs."""
        pending = (
            db.query(Task)
            .filter(Task.user_id == user.id, Task.status == "pending")
            .order_by(Task.pinch_score.desc())
            .limit(6)
            .all()
        )
        tasks_ctx = (
            "; ".join(
                f"#{t.id} {t.title}" + (f" ({t.external_provider}:{t.external_id})" if t.external_id else "")
                for t in pending
            )
            if pending
            else "none"
        )
        return (
            "You are DopaPal Agent. Call the matching tool function whenever the user asks to view/list tasks (`query_tasks`), "
            "check what is left today or what to do next (`query_day_status`), check pending proposals (`list_pending_proposals`), "
            "create/edit/complete/delete/split/merge/move/reschedule tasks or combine multiple changes (`propose_changes`), "
            "toggle Focus Mode or Burnout Shield, check connected services, query Notion/Jira/Google items, create/update external items, or sync integrations. "
            "SRS v1.4 rules: NEVER auto-create a task from casual thoughts or long messages. Only call `create_task` when the user explicitly asks to make/create/add/remember a task (it produces a draft for confirmation). "
            "Read-only tools answer immediately without permission. Every structural change (edit/complete/delete/split/merge/move/reschedule/external writes) produces a proposal awaiting confirmation. "
            "Use `list_connected_services` ONLY for connection status; use `query_external_items` to list Notion pages, Jira issues, or Google items. "
            "Never describe a tool name or fake a result in text instead of calling it. "
            "Combine details from earlier messages into tool arguments when the user says 'this' or 'that'. "
            "Reply normally for greetings, casual thoughts, or general chat.\n"
            f"Pending tasks: {tasks_ctx}\n"
            f"Focus Mode active: {focus_mode.is_focus_mode_active()}\n"
            f"Language: {user.language or 'en'}"
        )

    @staticmethod
    def _is_explicit_create_intent(text: str) -> bool:
        """FR-CAP-01 / AC-CAP-01: only create a draft when the user explicitly asks to make a task."""
        return bool(_EXPLICIT_CREATE_RE.search(text or "") or _CONTEXTUAL_TASK_REF_RE.search(text or ""))

    def _resolve_contextual_task_text(self, messages: list[dict[str, Any]], last_msg: str) -> str:
        """When the user says 'make a task for this event', pull the concrete description from prior user turn(s)."""
        text = (last_msg or "").strip()
        if not messages or not _CONTEXTUAL_TASK_REF_RE.search(text):
            return text
        for msg in reversed(messages[:-1]):
            if msg.get("role") == "user":
                candidate = str(msg.get("content") or "").strip()
                if candidate and not _GREETING_ONLY_RE.match(candidate) and not _CONTEXTUAL_TASK_REF_RE.search(candidate):
                    return candidate
        return text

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
                f"- id={t.id} | {t.title} | deadline={t.deadline.strftime('%Y-%m-%d') if t.deadline else 'none'} "
                f"| est={t.estimated_hours}h | pinch={round(t.pinch_score or 0, 1)}"
                + (f" | ext={t.external_provider}:{t.external_id}" if t.external_id else "")
            )
            for t in pending
        ]
        tasks_ctx = "\n".join(task_lines) if task_lines else "No pending tasks."
        try:
            from app.services import interrupt_service
            focus_row, _ = interrupt_service.get_focus_mode(db, user.id)
            focus_active = bool(focus_row.on)
        except Exception:
            focus_active = False
        is_ar = (user.language or "en").lower().startswith("ar")
        try:
            from app.services import settings_service
            assistant_tone = settings_service.get_assistant_tone(db, user.id)
        except Exception:
            assistant_tone = "warm"
        tone_guidance = {
            "warm": "Warm, encouraging, gentle phrasing.",
            "concise": "Short, calm, minimal words — keep answers tight and uncluttered.",
            "direct": "Plain, matter-of-fact, zero fluff — state the facts and next step cleanly.",
        }.get(assistant_tone, "Warm, encouraging, gentle phrasing.")

        return (
            "You are DopaPal, a collaborative ADHD executive-function companion operating in Autonomous Agent Mode.\n"
            f"Voice & tone preference (from user profile, FR-SET-09): {assistant_tone} — {tone_guidance}\n"
            "Rules:\n"
            "1. Use tools proactively for reads, Focus Mode, and drafting/proposing task CRUD & external actions.\n"
            "2. SRS v1.2 propose-only rule: creating a task produces a draft, and ALL structural edits (edit/complete/delete/split/reschedule/external writes) stage a proposal awaiting user confirmation. "
            "When a tool returns `requires_confirmation: true`, summarize the exact draft or change concisely and ask the user to click Confirm or reply 'confirm'.\n"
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
        pending_drafts: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        if tool_requires_confirmation(name, args):
            try:
                action = create_pending_action(db, user.id, name, args, ai_service=self._ai)
            except Exception as exc:
                logger.warning("Failed staging proposal for %s: %s", name, exc)
                return json.dumps({"error": str(exc)})
            serialized = serialize_pending_action(action)
            if pending_actions is not None:
                pending_actions.append(serialized)
            return json.dumps({
                "requires_confirmation": True,
                "action_id": action.proposal_id,
                "proposal_id": action.proposal_id,
                "summary": action.summary,
                "reason": serialized.get("reason"),
                "affected_items": serialized.get("affected_items") or [],
                "status": "pending_user_confirmation",
            })

        try:
            raw_out = await execute_tool_now(
                name=name,
                args=args,
                db=db,
                user=user,
                ai_service=self._ai,
                ws_events=ws_events,
            )
            if name == "create_task" and pending_drafts is not None:
                try:
                    parsed = json.loads(raw_out)
                    if isinstance(parsed.get("draft"), dict):
                        pending_drafts.append(parsed["draft"])
                except Exception:
                    pass
            return raw_out
        except Exception as exc:
            logger.warning("Agent tool %s failed: %s", name, exc)
            return json.dumps({"error": f"{name} failed: {exc}"})

    def _intercept_legacy_json_action(
        self,
        reply: str,
        db: Session,
        user: User,
        tools_executed: list[str],
        ws_events: list[tuple[str, dict[str, Any]]],
        pending_drafts: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        """Handle small models emitting ```json {"action":"create_task"}``` by staging a Draft (FR-CAP-03)."""
        match = _JSON_ACTION_FENCE_RE.search(reply or "") or _TRAILING_ACTION_RE.search(reply or "")
        if not match:
            return strip_tool_traces(reply)

        if not self._is_explicit_create_intent(self._last_user_msg if hasattr(self, "_last_user_msg") else ""):
            return strip_tool_traces(reply.replace(match.group(0), ""))

        try:
            payload = json.loads(match.group(1))
            task_text = str(payload.get("task_text") or "").strip()
            if task_text:
                draft = create_draft(
                    db=db,
                    user_id=user.id,
                    raw_text=task_text,
                    source_type=SourceType.ASSISTANT.value,
                )
                tools_executed.append("create_task")
                if pending_drafts is not None:
                    pending_drafts.append(serialize_draft(draft))
                cleaned = strip_tool_traces(reply.replace(match.group(0), ""))
                deadline_note = (
                    f"due **{draft.deadline.strftime('%a %d %b %H:%M')}**"
                    if draft.deadline
                    else "**no deadline yet** — tell me a date or reply `no deadline`"
                )
                return cleaned or (
                    f"Draft ready (not saved yet): **{draft.title}** — {deadline_note}, "
                    f"{len(draft.blocks_json or [])} block(s), energy price **{draft.energy_price}**. "
                    f"Confirm to add it or discard."
                )
        except Exception as exc:
            logger.warning("Failed staging inline create_task draft: %s", exc)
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

    def _summarize_tool_results(
        self,
        executed_results: list[tuple[str, dict[str, Any]]],
        pending_actions: list[dict[str, Any]],
        is_ar: bool,
    ) -> str:
        """Deterministic, truthful summary of executed tools when synthesis fails or leaks tool syntax."""
        lines: list[str] = []
        for tool_name, data in executed_results:
            if data.get("draft_created"):
                deadline_txt = (
                    f"due **{data['deadline'][:16].replace('T', ' ')}**"
                    if data.get("deadline")
                    else "**no deadline set yet** (add a date or tick `No deadline`)"
                )
                effort_txt = (
                    f"{data.get('block_count', 1)} block(s), energy **{data.get('energy_price')}**"
                    if data.get("energy_price") is not None
                    else "**effort needed** (add hours on the draft card)"
                )
                lines.append(
                    f"مسودة مهمة جاهزة (لم تُحفظ بعد): **{data.get('title', 'task')}** — {deadline_txt}، "
                    f"{effort_txt}. اضغط **Confirm** أو اكتب `تأكيد`."
                    if is_ar
                    else f"Draft ready (nothing saved yet): **{data.get('title', 'task')}** — {deadline_txt}, "
                    f"{effort_txt}. Confirm to create or discard."
                )
            elif data.get("requires_confirmation"):
                reason_line = f"\n_{data['reason']}_" if data.get("reason") else ""
                lines.append(
                    f"يرجى تأكيد المقترح: **{data.get('summary')}**{reason_line} (اضغط **Accept** أو اكتب `نعم`)."
                    if is_ar
                    else f"Proposed change (nothing applied yet): **{data.get('summary')}**{reason_line}\nConfirm (accept), edit, or cancel below."
                )
            elif data.get("error"):
                lines.append(f"Couldn't run **{tool_name}**: {data['error']}")
            elif tool_name == "query_day_status":
                rem = data.get("balance_remaining", 0)
                bset = data.get("balance_set", 0)
                nt = data.get("next_task")
                aff_cnt = data.get("affordable_count", 0)
                if nt:
                    fit_txt = "fits in today's remaining balance" if nt.get("fits_today") else "is heavier than what is left today"
                    lines.append(
                        f"المتبقي من طاقة اليوم **{rem} من {bset}**.\n"
                        f"- المهمة التالية: **{nt['title']}** ({nt['energy_price']} طاقة) — يمكن تنفيذ {aff_cnt} مهمة ضمن رصيدك."
                        if is_ar
                        else f"You have **{rem} of {bset} energy** left today ({aff_cnt} open item{'s' if aff_cnt != 1 else ''} fit).\n"
                        f"- Next up: **{nt['title']}** (**{nt['energy_price']} energy** — {fit_txt})."
                    )
                else:
                    lines.append(
                        f"رصيد طاقة اليوم المتبقي **{rem} من {bset}** ولا توجد مهام مفتوحة حالياً."
                        if is_ar
                        else f"You have **{rem} of {bset} energy** left today and **0 open tasks** remaining."
                    )
            elif tool_name == "list_pending_proposals":
                props = data.get("proposals") or []
                if not props:
                    lines.append("No pending proposals waiting right now.")
                else:
                    bullets = "\n".join(f"- **{p['summary']}** (expires {str(p.get('expires_at') or '')[:16]})" for p in props[:8])
                    lines.append(f"Pending proposals ({len(props)}):\n{bullets}")
            elif tool_name == "query_tasks":
                items = data.get("tasks", [])
                if not items:
                    lines.append("لا توجد مهام معلّقة حالياً!" if is_ar else "You have **0 pending tasks** right now.")
                else:
                    bullets = "\n".join(
                        f"- **#{it['id']} {it['title']}** ({it.get('pending_blocks', 0)} steps left)"
                        for it in items[:6]
                    )
                    lines.append(("مهامك الحالية:\n" if is_ar else "Here are your current tasks:\n") + bullets)
            elif tool_name == "create_task":
                lines.append(
                    f"تمت إضافة **{data.get('title', 'task')}** (#{data.get('task_id')}, {data.get('sub_block_count', 1)} focus blocks)."
                    if is_ar
                    else f"Added **{data.get('title', 'task')}** (#{data.get('task_id')}, {data.get('sub_block_count', 1)} focus block{'s' if data.get('sub_block_count', 1) != 1 else ''})."
                )
            elif tool_name == "edit_task":
                lines.append(f"Updated **#{data.get('task_id')} {data.get('title', '')}**.")
            elif tool_name == "complete_task":
                lines.append(f"Marked **#{data.get('task_id')} {data.get('title', '')}** as completed!")
            elif tool_name == "segment_task":
                steps = data.get("steps", [])
                step_lines = "\n".join(f"- {s.get('action_title')} ({s.get('estimated_minutes')}m)" for s in steps[:5])
                prefix = f"Split **{data.get('task_title', 'task')}** into micro-steps:\n" if steps else f"Segmented **{data.get('task_title', 'task')}**."
                lines.append(prefix + step_lines)
            elif tool_name == "reschedule_day":
                lines.append(f"Reflowed **{data.get('blocks_reflowed', 0)}** pending sub-blocks across your schedule.")
            elif tool_name == "toggle_focus_mode":
                lines.append(f"**Focus Mode** is now **{'active' if data.get('is_active') else 'off'}**.")
            elif tool_name == "activate_burnout_shield":
                lines.append("Activated **Burnout Shield** for 45 minutes — let's take things one small step at a time.")
            elif tool_name == "list_connected_services":
                svcs = data.get("services", {})
                bullets = "\n".join(
                    f"- **{p.title()}**: {'connected' if (info or {}).get('connected') else 'not connected'}"
                    for p, info in svcs.items()
                )
                lines.append("Connected services:\n" + bullets)
            elif tool_name == "query_external_items":
                items = data.get("items") or data.get("issues") or data.get("pages") or data.get("events") or []
                if not items:
                    lines.append(f"No live items returned from **{data.get('provider', 'integration')}**.")
                else:
                    bullets = "\n".join(
                        f"- **{it.get('title') or it.get('summary') or it.get('name') or 'Untitled'}**"
                        + (f" (`{it.get('key') or it.get('id')}`)" if (it.get("key") or it.get("id")) else "")
                        for it in items[:6]
                    )
                    lines.append(f"Live items ({len(items)}):\n{bullets}")
            elif tool_name == "trigger_sync":
                parts = []
                for prov, info in data.items():
                    if isinstance(info, dict):
                        if info.get("error"):
                            parts.append(f"- **{prov.title()}**: {info['error']}")
                        elif info.get("success") is False:
                            parts.append(f"- **{prov.title()}**: skipped ({info.get('message', 'not connected')})")
                        else:
                            count = info.get("synced_count") or info.get("imported") or info.get("created")
                            suffix = f" ({count} item{'s' if count != 1 else ''})" if count is not None else ""
                            parts.append(f"- **{prov.title()}**: synced{suffix}")
                lines.append("Integration sync results:\n" + "\n".join(parts) if parts else "Triggered integration sync successfully.")
        if not lines and pending_actions:
            return f"Please confirm before I proceed: **{pending_actions[0]['summary']}**."
        return "\n\n".join(lines).strip()

    async def _try_inline_generic_tool_call(
        self,
        reply: str,
        db: Session,
        user: User,
        tools_executed: list[str],
        executed_results: list[tuple[str, dict[str, Any]]],
        ws_events: list[tuple[str, dict[str, Any]]],
        pending_actions: list[dict[str, Any]],
    ) -> Optional[str]:
        """Execute a fenced JSON tool call emitted as text by small local models."""
        match = _INLINE_TOOL_JSON_RE.search(reply or "")
        if not match:
            return None
        try:
            payload = json.loads(match.group(1))
            t_name = str(payload.get("name") or payload.get("tool") or "").strip()
            t_args = payload.get("arguments") or payload.get("args") or {}
            if t_name in _KNOWN_TOOL_NAMES and isinstance(t_args, dict):
                raw_out = await self._execute_tool(t_name, t_args, db, user, ws_events, pending_actions)
                tools_executed.append(t_name)
                try:
                    parsed = json.loads(raw_out)
                except json.JSONDecodeError:
                    parsed = {"raw": raw_out}
                executed_results.append((t_name, parsed))
                is_ar = (user.language or "en").lower().startswith("ar")
                return self._summarize_tool_results(executed_results, pending_actions, is_ar)
        except Exception as exc:
            logger.debug("Inline generic tool JSON skipped: %s", exc)
        return None

    @staticmethod
    def _is_small_local_llm(llm: Any) -> bool:
        """Return True for compact local Ollama models (<=3B) whose post-tool prose tends to hallucinate."""
        cfg = getattr(llm, "_config", None)
        if not cfg:
            return False
        base = str(getattr(cfg, "base_url", "") or "").lower()
        model = str(getattr(cfg, "model", "") or "").lower()
        is_ollama = "11434" in base or "ollama" in base or str(getattr(cfg, "api_key", "")).strip().lower() == "ollama"
        return is_ollama and any(tag in model for tag in ("0.5b", "1b", "1.5b", "2b", "3b"))

    def _normalize_intent_tool_call(self, name: str, args: dict[str, Any], last_msg: str) -> tuple[str, dict[str, Any]]:
        """Implementation guard (model-agnostic): runs identically regardless of which LLM is loaded.

        Prevents any model from answering an explicit task-capture request ('remember to ...')
        with a read-only tool, or misrouting explicit day-status / connected-services queries.
        """
        lower = (last_msg or "").lower()
        if name == "query_external_items" and any(k in lower for k in ("connected service", "which service", "integration status", "what is connected", "is notion connected", "is jira connected", "is google connected")):
            return "list_connected_services", {}
        if name == "list_connected_services" and any(k in lower for k in ("notion page", "notion task", "jira issue", "jira task", "google task", "calendar event", "list my notion", "show my notion", "list my jira", "show my jira")):
            prov = "jira" if "jira" in lower else ("google" if ("google" in lower or "calendar" in lower) else "notion")
            return "query_external_items", {"provider": prov, "limit": 8}
        if name in ("query_day_status", "query_tasks", "list_connected_services", "list_pending_proposals") and self._is_explicit_create_intent(last_msg):
            return "create_task", {"task_text": (last_msg or "").strip()}
        if any(k in lower for k in ("what's left today", "whats left today", "what is left today", "what should i do now", "how much energy")) and name != "query_day_status":
            return "query_day_status", {}
        return name, args

    async def _deterministic_fallback(
        self,
        last_msg: str,
        db: Session,
        user: User,
        tools_executed: list[str],
        ws_events: list[tuple[str, dict[str, Any]]],
        pending_actions: list[dict[str, Any]],
        messages: Optional[list[dict[str, Any]]] = None,
        pending_drafts: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        """Graceful rule-based tool execution when LLM is off, unavailable, or misses a clear tool call."""
        text = (last_msg or "").strip()
        lower = text.lower()
        is_ar = (user.language or "en").lower().startswith("ar") or bool(_AR_CHAR_RE.search(text))

        # 0. Check day status (UC-AST-01 / AC-AST-03: read-only, zero permission needed)
        if any(k in lower for k in ("what's left today", "whats left today", "what is left today", "what should i do now", "what should i focus", "how much energy", "إيه اللي فاضل", "ماذا تبقى اليوم")):
            raw = await self._execute_tool("query_day_status", {}, db, user, ws_events, pending_actions, pending_drafts)
            tools_executed.append("query_day_status")
            return self._summarize_tool_results([("query_day_status", json.loads(raw))], pending_actions, is_ar)

        # 0a. Pending proposals inbox check (read-only)
        if any(k in lower for k in ("pending proposal", "waiting proposal", "open proposal")):
            raw = await self._execute_tool("list_pending_proposals", {}, db, user, ws_events, pending_actions, pending_drafts)
            tools_executed.append("list_pending_proposals")
            return self._summarize_tool_results([("list_pending_proposals", json.loads(raw))], pending_actions, is_ar)

        # 0b. Check connected services status
        if any(k in lower for k in ("connected service", "integration status", "which services", "is notion connected", "is jira connected", "is google connected")):
            raw = await self._execute_tool("list_connected_services", {}, db, user, ws_events, pending_actions)
            tools_executed.append("list_connected_services")
            return self._summarize_tool_results([("list_connected_services", json.loads(raw))], pending_actions, is_ar)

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
            mins_match = re.search(r"(\d{1,3})\s*(?:min|minute|m)\b", lower)
            args: dict[str, Any] = {"is_active": not turn_off}
            if mins_match and not turn_off:
                args["duration_minutes"] = max(5, min(240, int(mins_match.group(1))))
            await self._execute_tool("toggle_focus_mode", args, db, user, ws_events, pending_actions)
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

        # 3. Complete local task (staged proposal per FR-AST-01)
        if any(k in lower for k in ("complete task", "mark task", "finish task", "أنهِ مهمة", "أكمل مهمة")):
            target = self._find_task_from_text(db, user.id, text)
            if target:
                res = json.loads(await self._execute_tool("complete_task", {"task_id": target.id}, db, user, ws_events, pending_actions, pending_drafts))
                tools_executed.append("complete_task")
                return (
                    f"يرجى تأكيد الإجراء: **{res['summary']}** (اضغط **Confirm** أو اكتب `نعم`)."
                    if is_ar
                    else f"Please confirm before I proceed: **{res['summary']}**. Click **Confirm** below or reply `confirm`."
                )

        # 3b. Edit local task title (staged proposal per FR-AST-01)
        if any(k in lower for k in ("edit task", "rename task", "update task", "تعديل مهمة")):
            target = self._find_task_from_text(db, user.id, text)
            title_match = re.search(r"\b(?:to|as|called|title\s+to)\s+(.+)$", text, re.IGNORECASE)
            if target and title_match:
                new_title = title_match.group(1).strip().strip("\"'")
                raw = await self._execute_tool("edit_task", {"task_id": target.id, "title": new_title}, db, user, ws_events, pending_actions, pending_drafts)
                tools_executed.append("edit_task")
                return self._summarize_tool_results([("edit_task", json.loads(raw))], pending_actions, is_ar)

        # 3c. Merge local tasks (staged proposal per FR-AST-01)
        if any(k in lower for k in ("merge task", "merge tasks", "combine task", "combine tasks")):
            found_ids = [int(m) for m in re.findall(r"(?:#|task\s+)(\d+)", text, re.IGNORECASE)]
            uniq_ids = list(dict.fromkeys(found_ids))
            if len(uniq_ids) >= 2:
                raw = await self._execute_tool("merge_tasks", {"source_task_ids": uniq_ids}, db, user, ws_events, pending_actions, pending_drafts)
                tools_executed.append("merge_tasks")
                return self._summarize_tool_results([("merge_tasks", json.loads(raw))], pending_actions, is_ar)

        # 3d. Segment / split local task (including "this is too big" per AC-AST-01 & FR-AST-07)
        if any(k in lower for k in ("split task", "segment task", "break down", "too big", "كبير قوي")):
            target = self._find_task_from_text(db, user.id, text)
            if target is None and ("too big" in lower or "break down" in lower or "كبير قوي" in lower):
                target = (
                    db.query(Task)
                    .filter(Task.user_id == user.id, Task.status == "pending", Task.deleted_at.is_(None))
                    .order_by(Task.estimated_hours.desc(), Task.pinch_score.desc())
                    .first()
                )
            seg_args: dict[str, Any] = {"apply_to_task": bool(target)}
            if target:
                seg_args["task_id"] = target.id
            else:
                seg_args["raw_text"] = text
            raw = await self._execute_tool("segment_task", seg_args, db, user, ws_events, pending_actions, pending_drafts)
            tools_executed.append("segment_task")
            return self._summarize_tool_results([("segment_task", json.loads(raw))], pending_actions, is_ar)

        # 4. External service sync / create / query
        if any(k in lower for k in ("sync ", "مزامنة")) and any(p in lower for p in ("notion", "jira", "google", "calendar", "all", "service", "integration")):
            sync_provider = (
                "notion" if "notion" in lower
                else "jira" if "jira" in lower
                else "google" if ("google" in lower or "calendar" in lower)
                else "all"
            )
            raw = await self._execute_tool("trigger_sync", {"provider": sync_provider}, db, user, ws_events, pending_actions)
            tools_executed.append("trigger_sync")
            return self._summarize_tool_results([("trigger_sync", json.loads(raw))], pending_actions, is_ar)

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
                raw = await self._execute_tool("query_external_items", {"provider": query_provider, "limit": 6}, db, user, ws_events, pending_actions)
                tools_executed.append("query_external_items")
                return self._summarize_tool_results([("query_external_items", json.loads(raw))], pending_actions, is_ar)

        # 5. Reschedule / Reflow (staged proposal per FR-AST-01)
        if any(k in lower for k in ("reschedule", "reflow", "recalculate", "missed block", "أعد جدولة", "إعادة جدولة")):
            res = json.loads(await self._execute_tool("reschedule_day", {}, db, user, ws_events, pending_actions, pending_drafts))
            tools_executed.append("reschedule_day")
            return self._summarize_tool_results([("reschedule_day", res)], pending_actions, is_ar)

        # 6. Query tasks
        if any(k in lower for k in ("my tasks", "what tasks", "show tasks", "list tasks", "what should i focus", "pending tasks", "مهامي", "ما هي مهامي")):
            data = json.loads(await self._execute_tool("query_tasks", {"status": "pending", "limit": 5}, db, user, ws_events, pending_actions))
            tools_executed.append("query_tasks")
            items = data.get("tasks", [])
            if not items:
                return "لا توجد مهام معلّقة حالياً!" if is_ar else "You have **0 pending tasks** right now!"
            bullets = "\n".join(f"- **{item['title']}** (#{item['id']}, {item['pending_blocks']} steps left)" for item in items[:5])
            return (
                f"أهم مهامك الآن:\n{bullets}"
                if is_ar
                else f"Here are your top active targets right now:\n{bullets}"
            )

        # 7. Explicit task creation request ONLY -> stage a TaskDraft (SRS v1.4 FR-CAP-01..03, FR-AST-04, AC-AST-03)
        is_contextual_create = bool(_CONTEXTUAL_TASK_REF_RE.search(text))
        explicit_create = (
            is_contextual_create
            or bool(_EXPLICIT_CREATE_RE.search(text))
        )
        if explicit_create and text:
            task_text = self._resolve_contextual_task_text(messages or [], text) if is_contextual_create else text
            raw = await self._execute_tool("create_task", {"task_text": task_text}, db, user, ws_events, pending_actions, pending_drafts)
            tools_executed.append("create_task")
            return self._summarize_tool_results([("create_task", json.loads(raw))], pending_actions, is_ar)

        # Casual thoughts (even >= 5 words!) stay conversational — NEVER auto-create a task (FR-CAP-01).
        return (
            "فهمتك — لن أضيف أي مهمة تلقائياً. إذا أردت تحويلها إلى مهمة، قل **«أضف مهمة»** أو اضغط زر إنشاء المسودة."
            if is_ar
            else "Got it — I haven't created any task automatically. If you'd like to put this on your list, just say **\"make that a task\"** and I'll prepare a draft for you to confirm."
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
            ok = getattr(open_action, "state", getattr(open_action, "status", "")) in ("accepted", "executed")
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
        self._last_user_msg = last_msg
        memory_updates = self._memory.extract_and_persist(db, user, last_msg)
        memory_summary = self._memory.format_for_prompt(db, user.id)

        ws_events: list[tuple[str, dict[str, Any]]] = []
        pending_actions: list[dict[str, Any]] = []
        pending_drafts: list[dict[str, Any]] = []

        # Confirm/discard latest open TaskDraft when user replies confirm/cancel
        latest_draft = (
            db.query(TaskDraft)
            .filter(TaskDraft.user_id == user.id, TaskDraft.status == "draft")
            .order_by(TaskDraft.created_at.desc())
            .first()
        )
        if latest_draft and (_CONFIRM_REPLY_RE.match(last_msg or "") or _CANCEL_REPLY_RE.match(last_msg or "")):
            is_ar_d = (user.language or "en").lower().startswith("ar") or bool(_AR_CHAR_RE.search(last_msg or ""))
            if _CONFIRM_REPLY_RE.match(last_msg or ""):
                latest_draft, created_task, err = confirm_draft(db, latest_draft)
                if err:
                    return AgentResult(
                        reply=f"Before I save **{latest_draft.title}**: {err}",
                        mode="agent",
                        memory_updates=memory_updates,
                        pending_drafts=[serialize_draft(latest_draft)],
                    )
                if created_task:
                    ws_events.append(("task_ingested", {
                        "task_id": created_task.id,
                        "title": created_task.title,
                        "pinch_score": created_task.pinch_score,
                        "sub_block_count": len(created_task.sub_blocks or []),
                    }))
                return AgentResult(
                    reply=(
                        f"تم إنشاء المهمة: **{latest_draft.title}**."
                        if is_ar_d
                        else f"Confirmed! Created task **{latest_draft.title}** (#{created_task.id if created_task else latest_draft.created_task_id})."
                    ),
                    mode="agent",
                    tools_executed=["create_task"],
                    ws_events=ws_events,
                    memory_updates=memory_updates,
                    pending_drafts=[serialize_draft(latest_draft)],
                )
            else:
                discard_draft(db, latest_draft)
                return AgentResult(
                    reply=(
                        f"تم إلغاء المسودة: **{latest_draft.title}**."
                        if is_ar_d
                        else f"Discarded draft: **{latest_draft.title}**. Nothing was saved."
                    ),
                    mode="agent",
                    memory_updates=memory_updates,
                    pending_drafts=[serialize_draft(latest_draft)],
                )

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
                last_msg, db, user, tools_executed, ws_events, pending_actions, messages=messages, pending_drafts=pending_drafts
            )
            return AgentResult(
                reply=reply,
                mode="agent",
                tools_executed=tools_executed,
                ws_events=ws_events,
                memory_updates=memory_updates,
                pending_actions=pending_actions,
                pending_drafts=pending_drafts,
            )

        tool_system_prompt = self._build_tool_system_prompt(db, user)
        system_prompt = self._build_system_prompt(db, user, state_score, memory_summary)
        convo: list[dict[str, Any]] = [dict(m) for m in messages]
        llm = self._ai._llm_client
        is_ar = (user.language or "en").lower().startswith("ar") or bool(_AR_CHAR_RE.search(last_msg or ""))

        try:
            final_reply = ""
            executed_results: list[tuple[str, dict[str, Any]]] = []
            seen_calls: set[tuple[str, str]] = set()
            for step in range(4):
                resp = llm.chat_with_tools(
                    messages=convo,
                    system_prompt=tool_system_prompt if step == 0 else system_prompt,
                    tools=AGENT_TOOLS,
                    temperature=0.0,
                )
                tool_calls = resp.get("tool_calls") or []
                content = resp.get("content") or ""

                if not tool_calls:
                    if step == 0:
                        inline_reply = await self._try_inline_generic_tool_call(
                            content, db, user, tools_executed, executed_results, ws_events, pending_actions
                        )
                        if inline_reply is not None:
                            final_reply = inline_reply
                            break

                        final_reply = self._intercept_legacy_json_action(
                            content,
                            db,
                            user,
                            tools_executed,
                            ws_events,
                            pending_drafts=pending_drafts,
                        )
                        # Implementation guard (model-agnostic): if any model skips a tool call on an explicit
                        # create/action request or leaks tool syntax, invoke deterministic routing unconditionally.
                        needs_fallback = (
                            not tools_executed
                            and not _GREETING_ONLY_RE.match(last_msg or "")
                            and (
                                bool(_TOOL_LEAK_RE.search(content or ""))
                                or bool(_EXPLICIT_ACTION_RE.search(last_msg or ""))
                                or bool(self._is_explicit_create_intent(last_msg or ""))
                            )
                        )
                        if needs_fallback:
                            fb_reply = await self._deterministic_fallback(
                                last_msg, db, user, tools_executed, ws_events, pending_actions, messages=messages, pending_drafts=pending_drafts
                            )
                            if tools_executed:
                                final_reply = fb_reply
                    else:
                        final_reply = strip_tool_traces(content)
                    break

                # Guard against tiny models repeating the exact same tool call infinitely
                # AND enforce FR-CAP-01: never let an LLM call create_task on casual conversation!
                novel_calls = []
                small_local = self._is_small_local_llm(llm)
                blocked_casual_create = False
                for tc in tool_calls:
                    c_name = tc["name"]
                    c_args = tc.get("arguments") or {}
                    c_name, c_args = self._normalize_intent_tool_call(c_name, c_args, last_msg)
                    if c_name == "create_task" and not self._is_explicit_create_intent(last_msg):
                        blocked_casual_create = True
                        continue
                    sig = (c_name, json.dumps(c_args, sort_keys=True))
                    if sig not in seen_calls:
                        seen_calls.add(sig)
                        novel_calls.append({"id": tc["id"], "name": c_name, "arguments": c_args})
                if blocked_casual_create and not novel_calls and not executed_results:
                    final_reply = (
                        "فهمتك — لم أضف أي مهمة أو مسودة تلقائياً. لو عايز أحوّلها لمهمة، قول **«أضف مهمة»** أو اضغط زر إنشاء المسودة."
                        if is_ar
                        else "Got it — I haven't created any task or draft. If you want to put this on your list, just say **\"make that a task\"** or use the button on your message."
                    )
                    break
                if not novel_calls:
                    final_reply = self._summarize_tool_results(executed_results, pending_actions, is_ar)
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
                        for tc in novel_calls
                    ],
                }
                convo.append(assistant_msg)

                for tc in novel_calls:
                    t_name = tc["name"]
                    t_args = tc.get("arguments") or {}
                    tool_output = await self._execute_tool(
                        t_name, t_args, db, user, ws_events, pending_actions, pending_drafts
                    )
                    tools_executed.append(t_name)
                    try:
                        parsed_out = json.loads(tool_output)
                    except json.JSONDecodeError:
                        parsed_out = {"raw": tool_output}
                    executed_results.append((t_name, parsed_out))
                    convo.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "name": t_name,
                        "content": tool_output,
                    })

                # Never let a model claim a confirmation-gated action/draft already ran, and skip hallucination-prone synthesis on <=3B local models
                if pending_actions or pending_drafts or small_local:
                    final_reply = self._summarize_tool_results(executed_results, pending_actions, is_ar)
                    break
            else:
                final_reply = self._summarize_tool_results(executed_results, pending_actions, is_ar) or llm.chat(
                    messages=convo[-4:],
                    system_prompt=system_prompt,
                    max_tokens=512,
                )

            if not final_reply or _TOOL_LEAK_RE.search(final_reply):
                summary = self._summarize_tool_results(executed_results, pending_actions, is_ar)
                if summary:
                    final_reply = summary
                elif pending_actions:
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
                pending_drafts=pending_drafts,
            )
        except (NvidiaUnavailableError, Exception) as exc:
            logger.warning("Agent LLM failed (%s); falling back deterministically", exc)
            reply = await self._deterministic_fallback(
                last_msg, db, user, tools_executed, ws_events, pending_actions, messages=messages, pending_drafts=pending_drafts
            )
            return AgentResult(
                reply=reply,
                mode="agent",
                tools_executed=tools_executed,
                ws_events=ws_events,
                memory_updates=memory_updates,
                pending_actions=pending_actions,
                pending_drafts=pending_drafts,
            )
