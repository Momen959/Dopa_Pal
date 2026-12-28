from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from datetime import datetime, date, timezone
from typing import Optional, List
from app.core.database import get_db
from app.models.state import StateLog
from app.models.user import User
from app.services import state_service, task_service
from app.services.websocket_manager import manager as ws_manager
from app.api.deps import get_current_user

router = APIRouter(tags=["State"])


class StateLogCreate(BaseModel):
    wake_time: Optional[datetime] = None
    startup_time: datetime = Field(default_factory=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
    mood_score: int = Field(..., ge=1, le=5)
    early_actions: int = 0


class StateLogResponse(BaseModel):
    id: int
    date: date
    wake_time: Optional[datetime]
    startup_time: datetime
    mood_score: int
    computed_state_score: float

    class Config:
        from_attributes = True


@router.post("/state/log", response_model=StateLogResponse)
async def log_user_state(payload: StateLogCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):

    today = date.today()
    existing = db.query(StateLog).filter(
        StateLog.user_id == user.id,
        StateLog.date == today
    ).first()
    if existing:
        # FR-DAY-13: a second check-up on the same day is accepted as a correction, never refused.
        from app.services.day_service import get_or_create_day_record
        existing.mood_score = payload.mood_score
        existing.startup_time = payload.startup_time
        if payload.wake_time is not None:
            existing.wake_time = payload.wake_time
        existing.computed_state_score = float(max(20, min(100, payload.mood_score * 20)))
        day_rec = get_or_create_day_record(db, account_id=user.id, day=today, user=user)
        day_rec.balance_set = int(round(existing.computed_state_score))
        day_rec.checkup_status = "done"
        db.commit()
        db.refresh(existing)
        state_log = existing
    else:
        state_log = state_service.log_morning_state(
            db=db,
            user_id=user.id,
            wake_time=payload.wake_time,
            startup_time=payload.startup_time,
            mood_score=payload.mood_score,
            early_actions=payload.early_actions
        )
        from app.services.day_service import get_or_create_day_record
        day_rec = get_or_create_day_record(db, account_id=user.id, day=today, user=user)
        day_rec.balance_set = int(round(state_log.computed_state_score))
        day_rec.checkup_status = "done"
        db.commit()

    # Failure-neutral reflow
    task_service.recalculate_schedule(db, user.id, today)

    # Broadcast state change to connected clients
    await ws_manager.publish(user.id, "state_updated", {
        "state_score": state_log.computed_state_score,
        "mood_score": state_log.mood_score,
        "date": str(state_log.date),
    })

    return state_log


@router.get("/state/logs", response_model=List[StateLogResponse])
def get_user_state_logs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    logs = db.query(StateLog).filter(
        StateLog.user_id == user.id
    ).order_by(StateLog.date.desc()).all()
    return logs
