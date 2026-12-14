"""Chat, Ask Mode RAG, Continuous Memory, and Ambient Extraction endpoints."""

from __future__ import annotations

import logging
import re
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.tasks import get_or_create_default_user
from app.core.database import get_db
from app.models.memory import PendingAgentAction
from app.services.ai.agent import AgentRunner
from app.services.ai.agent_tools import (
    cancel_pending_action,
    execute_confirmed_action,
    serialize_pending_action,
)
from app.services.ai.ambient_extractor import AmbientExtractor
from app.services.ai.memory import MemoryEngine, clear_chat_history, load_chat_history, save_chat_turn
from app.services.ai.rag import AskRAG
from app.services.task_service import get_ai_service
from app.services.websocket_manager import manager as ws_manager

router = APIRouter(tags=["Chat"])
logger = logging.getLogger(__name__)

_rag_engine = AskRAG()
_memory_engine = MemoryEngine()
_ASK_INTENT_RE = re.compile(
    r"^\s*(?:explain|what\s+is|why\s+do|how\s+does|how\s+can\s+i|tell\s+me\s+about|tips\s+for|what\s+are\s+adhd|ما\s+هو|ما\s+معنى|اشرح|كيف\s+أتعامل|لماذا\s+أسوف)\b",
    re.IGNORECASE,
)
_MUTATION_HINT_RE = re.compile(
    r"\b(add|create|edit|update|rename|complete|finish|delete|remove|remind|schedule|reschedule|reflow|segment|break down|focus mode|burnout shield|sync|notion|jira|google|calendar|my tasks|confirm|cancel|أضف|تعديل|حذف|جدول|مهامي|تركيز|درع|نعم|تأكيد|إلغاء)\b",
    re.IGNORECASE,
)


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage]
    mode: Literal["auto", "agent", "ask"] = "auto"


class ChatResponse(BaseModel):
    reply: str
    mode: str = "agent"
    tools_executed: list[str] = Field(default_factory=list)
    sources: list[dict[str, Any]] = Field(default_factory=list)
    memory_updates: list[dict[str, Any]] = Field(default_factory=list)
    pending_actions: list[dict[str, Any]] = Field(default_factory=list)


class AmbientExtractRequest(BaseModel):
    raw_text: str = Field(..., min_length=1)
    source_type: str = "highlight"
    subject: Optional[str] = None


def _resolve_chat_mode(requested_mode: str, last_msg: str) -> str:
    if requested_mode in {"agent", "ask"}:
        return requested_mode
    if _ASK_INTENT_RE.search(last_msg or "") and not _MUTATION_HINT_RE.search(last_msg or ""):
        return "ask"
    return "agent"


@router.post("/chat", response_model=ChatResponse)
async def api_chat(payload: ChatRequest, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    ai = get_ai_service()

    formatted_messages = [{"role": m.role, "content": m.content} for m in payload.messages]
    last_msg = payload.messages[-1].content.strip() if payload.messages else ""
    resolved_mode = _resolve_chat_mode(payload.mode, last_msg)

    if last_msg:
        save_chat_turn(db, user.id, role="user", content=last_msg, mode=resolved_mode)

    if resolved_mode == "ask":
        memory_updates = _memory_engine.extract_and_persist(db, user, last_msg)
        memory_summary = _memory_engine.format_for_prompt(db, user.id)
        llm_client = ai._llm_client if (ai._options.use_llm and ai._llm_client) else None
        rag_out = _rag_engine.answer(
            query=last_msg,
            language=user.language or "en",
            llm_client=llm_client,
            memory_summary=memory_summary,
        )
        reply = rag_out["reply"]
        save_chat_turn(db, user.id, role="assistant", content=reply, mode="ask")
        return ChatResponse(
            reply=reply,
            mode="ask",
            tools_executed=[],
            sources=rag_out["sources"],
            memory_updates=memory_updates,
        )

    runner = AgentRunner(ai_service=ai, memory_engine=_memory_engine)
    result = await runner.run(formatted_messages, db=db, user=user)

    for event_type, event_payload in result.ws_events:
        try:
            await ws_manager.publish(user.id, event_type, event_payload)
        except Exception as exc:
            logger.debug("WS broadcast skipped during chat (%s): %s", event_type, exc)

    save_chat_turn(
        db,
        user.id,
        role="assistant",
        content=result.reply,
        mode="agent",
        tools_used=result.tools_executed,
    )
    return ChatResponse(
        reply=result.reply,
        mode=result.mode,
        tools_executed=result.tools_executed,
        sources=result.sources,
        memory_updates=result.memory_updates,
        pending_actions=result.pending_actions,
    )


@router.get("/chat/actions/pending")
def api_get_pending_actions(db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    rows = (
        db.query(PendingAgentAction)
        .filter(PendingAgentAction.user_id == user.id, PendingAgentAction.status == "pending")
        .order_by(PendingAgentAction.created_at.desc())
        .all()
    )
    return {"actions": [serialize_pending_action(a) for a in rows]}


@router.post("/chat/actions/{action_id}/confirm")
async def api_confirm_pending_action(action_id: str, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    action = (
        db.query(PendingAgentAction)
        .filter(PendingAgentAction.id == action_id, PendingAgentAction.user_id == user.id)
        .first()
    )
    if not action:
        raise HTTPException(status_code=404, detail="Pending action not found")
    if action.status != "pending":
        return {"action": serialize_pending_action(action), "result": action.result_json or {}, "reply": f"Action already {action.status}."}

    ai = get_ai_service()
    ws_events: list[tuple[str, dict[str, Any]]] = []
    result_data = await execute_confirmed_action(db, user, action, ai_service=ai, ws_events=ws_events)
    for event_type, event_payload in ws_events:
        try:
            await ws_manager.publish(user.id, event_type, event_payload)
        except Exception as exc:
            logger.debug("WS broadcast skipped during confirm (%s): %s", event_type, exc)

    ok = action.status == "executed"
    reply = (
        f"Done! Executed: **{action.summary}**."
        if ok
        else f"Couldn't complete **{action.summary}**: {result_data.get('error', 'Unknown error')}"
    )
    save_chat_turn(
        db, user.id, role="assistant", content=reply, mode="agent",
        tools_used=[action.tool_name] if ok else [],
    )
    return {"action": serialize_pending_action(action), "result": result_data, "reply": reply}


@router.post("/chat/actions/{action_id}/cancel")
def api_cancel_pending_action(action_id: str, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    action = (
        db.query(PendingAgentAction)
        .filter(PendingAgentAction.id == action_id, PendingAgentAction.user_id == user.id)
        .first()
    )
    if not action:
        raise HTTPException(status_code=404, detail="Pending action not found")
    if action.status != "pending":
        return {"action": serialize_pending_action(action), "reply": f"Action already {action.status}."}

    cancel_pending_action(db, action)
    reply = f"Cancelled: **{action.summary}**."
    save_chat_turn(db, user.id, role="assistant", content=reply, mode="agent")
    return {"action": serialize_pending_action(action), "reply": reply}


@router.get("/chat/history")
def api_get_chat_history(limit: int = 30, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    rows = load_chat_history(db, user.id, limit=min(100, max(1, limit)))
    return {
        "messages": [
            {
                "id": r.id,
                "role": r.role,
                "content": r.content,
                "mode": r.mode,
                "tools_used": r.tools_used_json or [],
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.delete("/chat/history")
def api_clear_chat_history(db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    deleted = clear_chat_history(db, user.id)
    return {"deleted": deleted}


@router.get("/memory")
def api_get_user_memory(db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    rows = _memory_engine.list_memories(db, user.id, limit=20)
    return {
        "memories": [
            {
                "category": m.category,
                "fact_key": m.fact_key,
                "fact_value": m.fact_value,
                "confidence": m.confidence,
                "updated_at": m.updated_at.isoformat() if m.updated_at else None,
            }
            for m in rows
        ]
    }


@router.post("/ambient/extract")
def api_extract_ambient_candidate(payload: AmbientExtractRequest):
    ai = get_ai_service()
    extractor = AmbientExtractor(ai_service=ai)
    draft = extractor.extract(
        raw_text=payload.raw_text,
        source_type=payload.source_type,
        subject=payload.subject,
    )
    return draft.to_dict()
