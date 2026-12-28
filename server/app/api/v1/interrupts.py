"""Flow 3 (Interruptions) API endpoints implementing SRS v1.4 FR-INT-01..10 & AC-INT-01..05.

Every endpoint is strictly scoped by `account_id = user.id` (FR-ACC-01).
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.services import interrupt_service
from app.services.websocket_manager import manager as ws_manager

router = APIRouter(prefix="/interrupts", tags=["Interrupts"])


class NotificationPreferencesPatch(BaseModel):
    checkup: Optional[bool] = None
    closeout: Optional[bool] = None
    hard_deadline: Optional[bool] = None


class FocusModeUpdateRequest(BaseModel):
    on: bool
    duration_minutes: Optional[int] = Field(default=None, ge=1, le=480)


class RouteEventRequest(BaseModel):
    kind: str = Field(..., min_length=1, max_length=48)
    title: str = Field(..., min_length=1, max_length=255)
    message: str = Field(default="", max_length=500)
    subject_id: Optional[int] = None
    dedup_key: Optional[str] = None
    payload: Optional[dict[str, Any]] = None


class InterruptActRequest(BaseModel):
    action: str = Field(default="dismiss", pattern="^(start_now|move|open|dismiss)$")


@router.get("/state")
def api_get_interrupt_state(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return interrupt_service.get_interrupt_state(db, account_id=user.id)


@router.post("/evaluate")
def api_evaluate_interrupts(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return interrupt_service.evaluate_interrupts(db, account_id=user.id, user=user)


@router.post("/route")
def api_route_event(
    payload: RouteEventRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Route any candidate event through the single InterruptPolicy gate (FR-INT-01..09)."""
    return interrupt_service.route_event(
        db,
        account_id=user.id,
        kind=payload.kind,
        title=payload.title,
        message=payload.message,
        subject_id=payload.subject_id,
        dedup_key=payload.dedup_key,
        payload=payload.payload,
    )


@router.get("/preferences")
def api_get_notification_preferences(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return {
        "account_id": user.id,
        "preferences": interrupt_service.get_notification_preferences(db, account_id=user.id),
    }


@router.patch("/preferences")
def api_update_notification_preferences(
    payload: NotificationPreferencesPatch,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    prefs = interrupt_service.set_notification_preferences(db, account_id=user.id, updates=updates)
    return {"account_id": user.id, "preferences": prefs}


@router.get("/focus-mode")
def api_get_focus_mode(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row, released = interrupt_service.get_focus_mode(db, account_id=user.id)
    return {
        "focus_mode": interrupt_service.serialize_focus_mode(row),
        "delivered_interrupts": [interrupt_service.serialize_interrupt_event(e) for e in released],
    }


@router.post("/focus-mode")
async def api_set_focus_mode(
    payload: FocusModeUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row, released = interrupt_service.set_focus_mode(
        db,
        account_id=user.id,
        is_active=payload.on,
        duration_minutes=payload.duration_minutes,
    )
    try:
        await ws_manager.publish(user.id, "focus_mode_updated", {
            "is_active": row.on,
            "ends_at": row.ends_at.isoformat() if row.ends_at else None,
            "priority_boost": row.priority_boost,
        })
    except Exception:
        pass
    return {
        "focus_mode": interrupt_service.serialize_focus_mode(row),
        "delivered_interrupts": [interrupt_service.serialize_interrupt_event(e) for e in released],
    }


@router.get("/queue")
def api_get_bubble_queue(
    status: str = "waiting",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items = interrupt_service.list_bubble_queue(db, account_id=user.id, status=status)
    return {
        "account_id": user.id,
        "count": len(items),
        "items": [interrupt_service.serialize_queue_item(it) for it in items],
    }


@router.post("/queue/{item_id}/dismiss")
def api_dismiss_bubble_queue_item(
    item_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    item = interrupt_service.dismiss_bubble_queue_item(db, account_id=user.id, item_id=item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Queue item not found")
    return {"item": interrupt_service.serialize_queue_item(item)}


@router.post("/queue/clear")
def api_clear_bubble_queue(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cleared = interrupt_service.clear_bubble_queue(db, account_id=user.id)
    return {"cleared": cleared}


@router.post("/events/{event_id}/act")
async def api_act_on_interrupt(
    event_id: str,
    payload: InterruptActRequest = InterruptActRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ev, err = interrupt_service.act_on_interrupt(
        db, account_id=user.id, event_id=event_id, action=payload.action
    )
    if err:
        raise HTTPException(status_code=404, detail=err)
    if payload.action == "move":
        try:
            await ws_manager.publish(user.id, "schedule_recalculated", {"interrupt_event_id": event_id})
        except Exception:
            pass
    return {"event": interrupt_service.serialize_interrupt_event(ev)}
