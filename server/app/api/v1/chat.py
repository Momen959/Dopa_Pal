"""Chat, Ask Mode RAG, Continuous Memory, and Ambient Extraction endpoints."""

from __future__ import annotations

import logging
import re
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_server_storage
from app.core.database import get_db
from app.models.assistant import AssistantProposal
from app.models.memory import PendingAgentAction
from app.models.user import User
from app.services import assistant_proposal_service
from app.services.ai.agent import AgentRunner
from app.services.ai.agent_tools import (
    cancel_pending_action,
    execute_confirmed_action,
    expire_stale_pending_actions,
    is_action_expired,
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
    pending_drafts: list[dict[str, Any]] = Field(default_factory=list)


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
async def api_chat(
    payload: ChatRequest,
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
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
        pending_drafts=result.pending_drafts,
    )


class ProposalChangeItemInput(BaseModel):
    kind: Literal[
        "split",
        "merge",
        "move",
        "reschedule",
        "complete",
        "delete",
        "edit_task",
        "edit_sub_block",
        "create_external_task",
        "update_external_task",
    ]
    arguments: dict[str, Any] = Field(default_factory=dict)


class ProposalCreateRequest(BaseModel):
    items: list[ProposalChangeItemInput] = Field(..., min_length=1)
    summary: Optional[str] = None
    expires_in_hours: float = Field(default=24.0, gt=0.0, le=168.0)


class ProposalEditRequest(BaseModel):
    item_index: int = Field(default=0, ge=0)
    blocks: Optional[list[dict[str, Any]]] = None
    arguments: Optional[dict[str, Any]] = None
    summary: Optional[str] = None


# ── Flow 5 Assistant Proposal Inbox & Atomic Lifecycle (FR-AST-01..09) ───


@router.get("/assistant/proposals")
def api_list_assistant_proposals(
    include_history: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-AST-06 / AC-AST-04 / UC-AST-04: ProposalInbox — live waiting proposals (plus optional history)."""
    return assistant_proposal_service.list_pending_proposals(
        db, user.id, include_history=include_history
    )


@router.get("/assistant/proposals/{proposal_id}")
def api_get_assistant_proposal(
    proposal_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return a single assistant proposal strictly scoped to the signed-in account (FR-ACC-01)."""
    prop = (
        db.query(AssistantProposal)
        .filter(AssistantProposal.proposal_id == proposal_id, AssistantProposal.account_id == user.id)
        .first()
    )
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found.")
    return {"proposal": assistant_proposal_service.serialize_proposal(prop)}


@router.post("/assistant/proposals")
def api_create_assistant_proposal(
    body: ProposalCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-AST-01, FR-AST-02, FR-AST-07, FR-AST-09: stage a 1..N item atomic structural proposal."""
    ai = get_ai_service()
    tool_name = body.items[0].kind if len(body.items) == 1 else "change_set"
    try:
        prop = assistant_proposal_service.create_proposal(
            db,
            account_id=user.id,
            tool_name=tool_name,
            items_spec=[{"kind": it.kind, "arguments": it.arguments} for it in body.items],
            summary=body.summary,
            expires_in_hours=body.expires_in_hours,
            ai_service=ai,
        )
    except assistant_proposal_service.ProposalScopeError as exc:
        raise HTTPException(status_code=404, detail=exc.reason)
    except assistant_proposal_service.ProposalValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.reason)
    return {"proposal": assistant_proposal_service.serialize_proposal(prop)}


@router.post("/assistant/proposals/{proposal_id}/accept")
async def api_accept_assistant_proposal(
    proposal_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-AST-03, FR-AST-06, AC-AST-02, AC-AST-04: atomic accept with in-transaction staleness & expiry check."""
    try:
        res = await assistant_proposal_service.accept_proposal(db, user, proposal_id)
    except assistant_proposal_service.ProposalScopeError as exc:
        raise HTTPException(status_code=404, detail=exc.reason)

    if not res.ok:
        raise HTTPException(
            status_code=res.http_status,
            detail={
                "error": res.error,
                "applied": False,
                "applied_count": 0,
                "failed_item": res.failed_item,
                "failed_item_index": res.failed_item_index,
                "proposal": assistant_proposal_service.serialize_proposal(res.proposal),
            },
        )

    for event_type, event_payload in res.ws_events:
        try:
            await ws_manager.publish(user.id, event_type, event_payload)
        except Exception as exc:
            logger.debug("WS broadcast skipped during proposal accept (%s): %s", event_type, exc)

    reply = f"Applied: **{res.proposal.summary}**."
    save_chat_turn(db, user.id, role="assistant", content=reply, mode="agent", tools_used=[res.proposal.tool_name])
    return {
        "proposal": assistant_proposal_service.serialize_proposal(res.proposal),
        "applied": True,
        "applied_count": res.applied_count,
        "item_results": res.item_results,
        "reply": reply,
    }


@router.post("/assistant/proposals/{proposal_id}/edit")
def api_edit_assistant_proposal(
    proposal_id: str,
    body: ProposalEditRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-AST-08 / AC-AST-05 / UC-AST-03: edit a pending proposal -> re-presents a NEW pending proposal without applying."""
    ai = get_ai_service()
    new_prop, err, status_code = assistant_proposal_service.edit_proposal(
        db,
        account_id=user.id,
        proposal_id=proposal_id,
        item_index=body.item_index,
        blocks=body.blocks,
        arguments=body.arguments,
        summary=body.summary,
        ai_service=ai,
    )
    if err or new_prop is None:
        raise HTTPException(status_code=status_code, detail=err or "Could not edit proposal.")
    return {
        "previous_proposal_id": proposal_id,
        "proposal": assistant_proposal_service.serialize_proposal(new_prop),
        "reply": f"Updated proposal ready for confirmation: **{new_prop.summary}**.",
    }


@router.post("/assistant/proposals/{proposal_id}/cancel")
def api_cancel_assistant_proposal(
    proposal_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-AST-03 / UC-AST-03: cancel proposal, leave tasks unchanged, record refusal."""
    prop, err, status_code = assistant_proposal_service.cancel_proposal(db, user.id, proposal_id)
    if prop is None:
        raise HTTPException(status_code=status_code, detail=err or "Proposal not found.")
    if err:
        raise HTTPException(status_code=status_code, detail=err)
    reply = f"Cancelled: **{prop.summary}**. Nothing was changed."
    save_chat_turn(db, user.id, role="assistant", content=reply, mode="agent")
    return {
        "proposal": assistant_proposal_service.serialize_proposal(prop),
        "reply": reply,
    }


# ── Legacy /chat/actions/* endpoints (backed by Flow 5 `assistant_proposals`) ──


@router.get("/chat/actions/pending")
def api_get_pending_actions(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inbox = assistant_proposal_service.list_pending_proposals(db, user.id, include_history=False)
    return {"actions": inbox["proposals"]}


@router.post("/chat/actions/{action_id}/confirm")
async def api_confirm_pending_action(
    action_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    prop = (
        db.query(AssistantProposal)
        .filter(AssistantProposal.proposal_id == action_id, AssistantProposal.account_id == user.id)
        .first()
    )
    if prop is not None:
        res = await assistant_proposal_service.accept_proposal(db, user, prop.proposal_id)
        for event_type, event_payload in res.ws_events:
            try:
                await ws_manager.publish(user.id, event_type, event_payload)
            except Exception as exc:
                logger.debug("WS broadcast skipped during confirm (%s): %s", event_type, exc)
        if not res.ok:
            if res.http_status == 410:
                return {
                    "action": assistant_proposal_service.serialize_proposal(res.proposal),
                    "result": res.proposal.result_json or {"error": res.error},
                    "reply": f"Proposal expired: **{res.proposal.summary}**. {res.error}",
                }
            return {
                "action": assistant_proposal_service.serialize_proposal(res.proposal),
                "result": res.proposal.result_json or {"error": res.error},
                "reply": f"Couldn't apply **{res.proposal.summary}** (nothing was changed): {res.error}",
            }
        reply = f"Done! Executed: **{res.proposal.summary}**."
        save_chat_turn(
            db, user.id, role="assistant", content=reply, mode="agent",
            tools_used=[res.proposal.tool_name],
        )
        return {
            "action": assistant_proposal_service.serialize_proposal(res.proposal),
            "result": {"applied": True, "applied_count": res.applied_count, "item_results": res.item_results},
            "reply": reply,
        }

    # Legacy fallback for any pre-Flow-5 row in `agent_pending_actions`
    action = (
        db.query(PendingAgentAction)
        .filter(PendingAgentAction.id == action_id, PendingAgentAction.user_id == user.id)
        .first()
    )
    if not action:
        raise HTTPException(status_code=404, detail="Pending action not found")
    if is_action_expired(action):
        ai = get_ai_service()
        res_err = await execute_confirmed_action(db, user, action, ai_service=ai, ws_events=[])
        return {"action": serialize_pending_action(action), "result": res_err, "reply": f"Proposal expired: **{action.summary}**."}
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
def api_cancel_pending_action(
    action_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    prop = (
        db.query(AssistantProposal)
        .filter(AssistantProposal.proposal_id == action_id, AssistantProposal.account_id == user.id)
        .first()
    )
    if prop is not None:
        if prop.state != "pending":
            return {"action": assistant_proposal_service.serialize_proposal(prop), "reply": f"Action already {prop.state}."}
        prop, _err, _code = assistant_proposal_service.cancel_proposal(db, user.id, prop.proposal_id)
        reply = f"Cancelled: **{prop.summary}**. Nothing was changed."
        save_chat_turn(db, user.id, role="assistant", content=reply, mode="agent")
        return {"action": assistant_proposal_service.serialize_proposal(prop), "reply": reply}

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
def api_get_chat_history(
    limit: int = 30,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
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
def api_clear_chat_history(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    deleted = clear_chat_history(db, user.id)
    return {"deleted": deleted}


@router.get("/memory")
def api_get_user_memory(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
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
def api_extract_ambient_candidate(
    payload: AmbientExtractRequest,
    _user: User = Depends(get_current_user),
):
    ai = get_ai_service()
    extractor = AmbientExtractor(ai_service=ai)
    draft = extractor.extract(
        raw_text=payload.raw_text,
        source_type=payload.source_type,
        subject=payload.subject,
    )
    return draft.to_dict()
